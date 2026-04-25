import sys
import logging
from pathlib import Path

import numpy as np
import torch
import torchvision.transforms as tvt
from PIL import Image

from lamar import logger
from lamar.tasks.custom_pipeline import CustomPipeline, CustomPipelinePaths
from lamar.tasks.pair_selection import PairSelection
from lamar.utils.capture import read_query_list

from scantools.capture import Trajectories, Pose

HLOC_PATH = Path(__file__).resolve().parents[2] / 'external' / 'hloc'
MAST3R_PATH = HLOC_PATH / 'third_party' / 'mast3r'

_normalize = tvt.Normalize((0.5, 0.5, 0.5), (0.5, 0.5, 0.5))


class Mast3rPaths(CustomPipelinePaths):
    def __init__(self, root, config, query_id, ref_id):
        super().__init__(root, config, query_id, ref_id)
        self.retrieval = root / 'pair_selection' / query_id / ref_id / 'overlap-1'


@CustomPipeline.register("Mast3r")
class Mast3r(CustomPipeline):

    config = {
        'name': 'Mast3r',
        'model_name': 'naver/MASt3R_ViTLarge_BaseDecoder_512_catmlpdpt_metric',
        'image_size': 518,
        'subsample': 8,
        'border': 3,
        'block_size': 2**13,
        'pnp_error_multiplier': 3.0,
    }
    mapping_config = None  # uses MASt3R pointmaps directly — no COLMAP map needed

    def _create_paths(self, outputs, config, query_id, ref_id):
        self.paths = Mast3rPaths(outputs, config, query_id, ref_id)
        return self.paths

    # ------------------------------------------------------------------
    # Image preprocessing (adapted from external/hloc/hloc/matchers/mast3r.py)
    # ------------------------------------------------------------------

    def _prepare_image(self, path, image_size, device):
        """Load and preprocess an image to MASt3R input format.

        Returns:
            img_dict: dict with 'img' tensor and 'true_shape'
            meta: dict with scale, crop offsets, original and processed sizes
        """
        img = Image.open(path).convert('RGB')
        W_orig, H_orig = img.size

        scale = image_size / max(H_orig, W_orig)
        new_h = int(round(H_orig * scale))
        new_w = int(round(W_orig * scale))
        img = img.resize((new_w, new_h), Image.BICUBIC)

        x = torch.from_numpy(np.array(img)).permute(2, 0, 1).float() / 255.0

        H, W = x.shape[1:]
        cx, cy = W // 2, H // 2
        p = 16  # ViT patch size

        halfw = ((2 * cx) // p) * p // 2
        halfh = ((2 * cy) // p) * p // 2
        if W == H:
            halfh = (3 * halfw) // 4
            halfh = (halfh // (p // 2)) * (p // 2)
        halfw = max(halfw, p // 2)
        halfh = max(halfh, p // 2)

        x0, y0 = cx - halfw, cy - halfh
        x = x[:, y0:cy + halfh, x0:cx + halfw]
        H2, W2 = x.shape[1:]

        x = _normalize(x).to(device)
        img_dict = {
            'img': x.unsqueeze(0),
            'true_shape': torch.tensor([[H2, W2]], dtype=torch.int32),
        }
        meta = {
            'scale': scale,
            'x0': x0, 'y0': y0,
            'orig_hw': (H_orig, W_orig),
            'proc_hw': (H2, W2),
        }
        return img_dict, meta

    def _map_to_original(self, xy, meta):
        """Map (x, y) coords from processed-image space to original-image space."""
        xy = np.array(xy, dtype=np.float64)
        xy[:, 0] = (xy[:, 0] + meta['x0']) / meta['scale']
        xy[:, 1] = (xy[:, 1] + meta['y0']) / meta['scale']
        return xy

    def _sample_pts3d(self, pts3d, xy):
        """Sample pts3d [H, W, 3] at integer (x, y) positions."""
        H, W = pts3d.shape[:2]
        x = np.round(xy[:, 0]).astype(int).clip(0, W - 1)
        y = np.round(xy[:, 1]).astype(int).clip(0, H - 1)
        return pts3d[y, x]  # [N, 3]

    # ------------------------------------------------------------------
    # MASt3R imports (deferred to avoid loading at import time)
    # ------------------------------------------------------------------

    def _load_mast3r(self):
        sys.path.insert(0, str(MAST3R_PATH))
        import mast3r.utils.path_to_dust3r  # noqa: F401
        from mast3r.model import AsymmetricMASt3R
        from mast3r.fast_nn import fast_reciprocal_NNs
        from dust3r.inference import inference
        return AsymmetricMASt3R, fast_reciprocal_NNs, inference

    # ------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------

    def _run(self, capture, ref_id, query_id, query_filename, outputs, mapping):
        import pycolmap

        AsymmetricMASt3R, fast_reciprocal_NNs, inference = self._load_mast3r()

        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        logger.info('Loading MASt3R model on %s', device)
        model = AsymmetricMASt3R.from_pretrained(
            self.config['model_name']).to(device).eval()

        query_list = read_query_list(
            capture.session_path(query_id) / 'proc' / query_filename)

        # Overlap-based top-1 retrieval.
        # PairSelection uses session.trajectories when poses_q=None, but for a query
        # session those are raw device-local poses, not world-frame poses.  Pass
        # alignment_trajectories (world-frame pseudo-GT) so the mesh-visibility
        # overlap is computed in a consistent coordinate system.
        q_poses = capture.sessions[query_id].proc.alignment_trajectories
        overlap_method = {**PairSelection.methods['overlap'], '_uses_aligned_poses': True}
        pairs_loc = PairSelection(
            outputs, capture, query_id, ref_id,
            {'method': overlap_method, 'num_pairs': 1},
            query_list, query_poses=q_poses)

        session_q = capture.sessions[query_id]
        session_ref = capture.sessions[ref_id]
        image_root = capture.sessions_path()
        ref_prefix = capture.data_path(ref_id).relative_to(image_root)
        q_prefix = capture.data_path(query_id).relative_to(image_root)

        cfg = self.config
        poses = Trajectories()

        for key in query_list:
            ref_keys = pairs_loc.retrieval.get(key, [])
            if not ref_keys:
                logger.debug('No reference image found for query %s, skipping.', key)
                continue
            ref_key = ref_keys[0]

            try:
                T_ref2world = session_ref.get_pose(*ref_key)
            except ValueError:
                logger.debug('No pseudo-GT pose for ref key %s, skipping.', ref_key)
                continue

            ref_path = image_root / ref_prefix / session_ref.images[ref_key]
            q_path = image_root / q_prefix / session_q.images[key]

            # Reference = view1, query = view2.
            # pred1["pts3d"] will be in the reference camera frame.
            p_ref, meta_ref = self._prepare_image(ref_path, cfg['image_size'], device)
            p_q, meta_q = self._prepare_image(q_path, cfg['image_size'], device)
            p_ref.update({'idx': 0, 'instance': '0'})
            p_q.update({'idx': 1, 'instance': '1'})

            with torch.inference_mode():
                out = inference([(p_ref, p_q)], model, device, batch_size=1, verbose=False)

            # pts3d: reference pixels' 3D positions in reference camera frame [H, W, 3]
            pts3d_ref = out['pred1']['pts3d'][0].cpu().numpy()
            desc0 = out['pred1']['desc'][0]   # [H, W, C]
            desc1 = out['pred2']['desc'][0]   # [H, W, C]

            # Dense reciprocal matching — returns numpy (x, y) arrays in processed space
            m_ref_xy, m_q_xy = fast_reciprocal_NNs(
                desc0, desc1,
                subsample_or_initxy1=cfg['subsample'],
                device=device, dist='dot',
                block_size=cfg['block_size'])

            if len(m_ref_xy) == 0:
                continue

            # Border filtering in processed-image space
            b = cfg['border']
            H_r, W_r = meta_ref['proc_hw']
            H_q, W_q = meta_q['proc_hw']
            valid = (
                (m_ref_xy[:, 0] >= b) & (m_ref_xy[:, 0] < W_r - b) &
                (m_ref_xy[:, 1] >= b) & (m_ref_xy[:, 1] < H_r - b) &
                (m_q_xy[:, 0] >= b) & (m_q_xy[:, 0] < W_q - b) &
                (m_q_xy[:, 1] >= b) & (m_q_xy[:, 1] < H_q - b))
            m_ref_xy = m_ref_xy[valid]
            m_q_xy = m_q_xy[valid]

            if len(m_ref_xy) == 0:
                continue

            # Sample reference 3D points at matched positions
            pts3d_matched = self._sample_pts3d(pts3d_ref, m_ref_xy)  # [N, 3] in ref cam frame

            # Transform to world frame using pseudo-GT reference pose
            pts3d_world = T_ref2world.transform_points(pts3d_matched)  # [N, 3]

            # Map query matches to original image coordinates
            kp_q = self._map_to_original(m_q_xy, meta_q)  # [N, 2] (x, y) in original space

            # PnP: solve for query camera pose
            camera = session_q.sensors[key[1]]
            ret = pycolmap.absolute_pose_estimation(
                kp_q, pts3d_world, camera.asdict,
                cfg['pnp_error_multiplier'],
                return_covariance=False)

            if ret['success']:
                # pycolmap returns world-to-camera; invert to camera-to-world
                poses[key] = Pose(ret['qvec'], ret['tvec']).inv

        logger.info('Localized %d / %d query images.', len(list(poses.key_pairs())), len(query_list))
        return poses
