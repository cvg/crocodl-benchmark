"""
LoFTR + Metric3Dv2 custom localization pipeline.

Idea:
  1. NetVLAD retrieval: for each query image find top-K reference images.
  2. LoFTR dense matching (via existing FeatureMatching task): query ↔ reference 2D-2D.
  3. Metric3Dv2 metric depth on each *reference* image (cached across queries).
     Using reference depth (not query depth) lets us anchor 3D points directly in
     world frame via the pseudo-GT reference pose — no relative-pose step needed.
  4. Back-project reference keypoints to 3D in reference camera frame, then transform
     to world frame using the pseudo-GT reference pose.
  5. PnP (pycolmap): (query 2D, world 3D) → query camera pose.
"""

import cv2
import numpy as np
import torch
from pathlib import Path
from scipy.ndimage import map_coordinates

from lamar import logger
from lamar.tasks.custom_pipeline import CustomPipeline, CustomPipelinePaths
from lamar.tasks.pair_selection import PairSelection
from lamar.tasks.feature_extraction import FeatureExtraction
from lamar.tasks.feature_matching import FeatureMatching
from lamar.utils.capture import read_query_list, list_images_for_session

from scantools.capture import Trajectories, Pose
from scantools.proc.alignment.image_matching import get_keypoints, get_matches


# ---------------------------------------------------------------------------
# Metric3Dv2 helpers  (adapted from monodepth_absolute.py)
# ---------------------------------------------------------------------------

def _metric3d_inference(rgb: np.ndarray, intrinsic: list, model) -> tuple:
    """Run Metric3Dv2 on an RGB uint8 image.

    Args:
        rgb: [H, W, 3] uint8 RGB image.
        intrinsic: [fx, fy, cx, cy] camera intrinsics.
        model: loaded Metric3Dv2 torch model.

    Returns:
        depth [H, W] float32 metric depth in metres.
        conf  [H, W] float32 confidence.
    """
    input_size = (616, 1064)  # ViT model canonical input size
    h, w = rgb.shape[:2]
    scale = min(input_size[0] / h, input_size[1] / w)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    # Scale intrinsics to match resized image
    fx, fy, cx, cy = [v * scale for v in intrinsic]

    # Pad to canonical input size
    padding = [123.675, 116.28, 103.53]
    rh, rw = resized.shape[:2]
    pad_h = input_size[0] - rh
    pad_w = input_size[1] - rw
    pad_h_half, pad_w_half = pad_h // 2, pad_w // 2
    resized = cv2.copyMakeBorder(
        resized,
        pad_h_half, pad_h - pad_h_half,
        pad_w_half, pad_w - pad_w_half,
        cv2.BORDER_CONSTANT, value=padding)

    pad_info = [pad_h_half, pad_h - pad_h_half, pad_w_half, pad_w - pad_w_half]

    mean = torch.tensor([123.675, 116.28, 103.53]).float()[:, None, None]
    std  = torch.tensor([58.395,  57.12,  57.375]).float()[:, None, None]
    rgb_t = torch.from_numpy(resized.transpose(2, 0, 1)).float()
    rgb_t = (rgb_t - mean) / std
    device = next(model.parameters()).device
    rgb_t = rgb_t[None].to(device)

    with torch.inference_mode():
        pred_depth, confidence, _ = model.inference({'input': rgb_t})

    def _unpad_upsample(t):
        t = t.squeeze()
        t = t[pad_info[0]: t.shape[0] - pad_info[1],
              pad_info[2]: t.shape[1] - pad_info[3]]
        t = torch.nn.functional.interpolate(
            t[None, None], (h, w), mode='bicubic').squeeze()
        return t.cpu().numpy()

    depth = _unpad_upsample(pred_depth)
    conf  = _unpad_upsample(confidence)

    # Scale to metric depth (canonical focal = 1000 px)
    depth = depth * (fx / 1000.0)
    depth = np.clip(depth, 0, 300).astype(np.float32)
    conf  = conf.astype(np.float32)

    return depth, conf


# ---------------------------------------------------------------------------
# Pipeline paths
# ---------------------------------------------------------------------------

class LoFTRMetric3Dv2Paths(CustomPipelinePaths):
    pass  # default layout is sufficient


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

@CustomPipeline.register("LoFTRMetric3Dv2")
class LoFTRMetric3Dv2(CustomPipeline):

    config = {
        'name': 'LoFTRMetric3Dv2',
        'retrieval': 'netvlad',
        'num_pairs': 5,
        'min_depth': 0.1,   # metres
        'max_depth': 100.0,  # metres
        'min_conf': 0.0,
        'pnp_error_multiplier': 3.0,
    }
    mapping_config = None  # no COLMAP map — uses Metric3Dv2 depth instead

    def _create_paths(self, outputs, config, query_id, ref_id):
        self.paths = LoFTRMetric3Dv2Paths(outputs, config, query_id, ref_id)
        return self.paths

    # ------------------------------------------------------------------
    # Main pipeline
    # ------------------------------------------------------------------

    def _run(self, capture, ref_id, query_id, query_filename, outputs, mapping):
        import pycolmap

        cfg = self.config
        device = 'cuda' if torch.cuda.is_available() else 'cpu'

        # ---------- 1. Retrieval ----------------------------------------
        query_list = read_query_list(
            capture.session_path(query_id) / 'proc' / query_filename)

        pairs_loc = PairSelection(
            outputs, capture, query_id, ref_id,
            {'method': PairSelection.methods[cfg['retrieval']],
             'num_pairs': cfg['num_pairs']},
            query_list)

        # ---------- 2. LoFTR dense matching --------------------------------
        feature_config = FeatureExtraction.methods['anypoint']
        matching = FeatureMatching(
            outputs, capture, query_id, ref_id,
            {'extraction': feature_config,
             'matching': FeatureMatching.methods['loftr']},
            pairs_loc)

        # ---------- 3. Metric3Dv2 depth for all reference images -----------
        logger.info('Loading Metric3Dv2 model on %s', device)
        metric3d = torch.hub.load(
            'yvanyin/metric3d', 'metric3d_vit_large', pretrain=True
        ).to(device).eval()

        session_ref = capture.sessions[ref_id]
        image_root = capture.sessions_path()
        ref_prefix = capture.data_path(ref_id).relative_to(image_root)
        q_prefix = capture.data_path(query_id).relative_to(image_root)

        # Collect unique reference keys and precompute depth
        all_ref_keys = {
            rk
            for key in query_list
            for rk in pairs_loc.retrieval.get(key, [])
        }

        depth_cache: dict = {}
        for ref_key in all_ref_keys:
            try:
                T_ref2world = session_ref.get_pose(*ref_key)
            except ValueError:
                continue
            camera_ref = session_ref.sensors[ref_key[1]]
            ref_path = image_root / ref_prefix / session_ref.images[ref_key]
            ref_img = cv2.cvtColor(
                cv2.imread(str(ref_path)), cv2.COLOR_BGR2RGB)
            fx, fy, cx, cy = camera_ref.projection_params
            depth, conf = _metric3d_inference(ref_img, [fx, fy, cx, cy], metric3d)
            depth_cache[ref_key] = (depth, conf, T_ref2world, camera_ref)
            logger.debug('Depth computed for ref %s  (median=%.2f m)', ref_key, np.median(depth))

        # ---------- 4 & 5. Per-query: lift + PnP -------------------------
        session_q = capture.sessions[query_id]
        poses = Trajectories()

        for key in query_list:
            ref_keys = pairs_loc.retrieval.get(key, [])
            if not ref_keys:
                continue

            query_name = str(q_prefix / session_q.images[key])
            camera_q = session_q.sensors[key[1]]

            all_kp_q: list = []
            all_pts3d_world: list = []

            for ref_key in ref_keys:
                if ref_key not in depth_cache:
                    continue
                depth, conf, T_ref2world, camera_ref = depth_cache[ref_key]
                ref_name = str(ref_prefix / session_ref.images[ref_key])

                # Read LoFTR keypoints and matches for this pair
                try:
                    (kp_q,), _ = get_keypoints(
                        matching.extraction.paths.features, [query_name])
                    (kp_ref,), _ = get_keypoints(
                        matching.extraction_ref.paths.features, [ref_name])
                    [matches] = get_matches(
                        matching.paths.matches, [(query_name, ref_name)])
                except Exception:
                    continue

                if len(matches) == 0:
                    continue

                kp_q_m = kp_q[matches[:, 0]]    # [N, 2] query pixels
                kp_ref_m = kp_ref[matches[:, 1]] # [N, 2] reference pixels

                # Sample depth at reference keypoint positions (bilinear)
                coords = np.vstack([kp_ref_m[:, 1], kp_ref_m[:, 0]])  # (row, col)
                depth_vals = map_coordinates(depth, coords, order=1, mode='nearest')
                conf_vals  = map_coordinates(conf,  coords, order=1, mode='nearest')

                # Filter by depth validity
                valid = (
                    np.isfinite(depth_vals) &
                    (depth_vals >= cfg['min_depth']) &
                    (depth_vals <= cfg['max_depth']) &
                    (conf_vals >= cfg['min_conf']))

                if valid.sum() < 4:
                    continue

                kp_q_v   = kp_q_m[valid]
                kp_ref_v  = kp_ref_m[valid]
                depth_v   = depth_vals[valid]

                # Back-project to 3D in reference camera frame
                K_ref = camera_ref.K  # [3, 3]
                K_ref_inv = np.linalg.inv(K_ref)
                uv1 = np.column_stack([kp_ref_v, np.ones(len(kp_ref_v))])  # [N, 3]
                rays = (K_ref_inv @ uv1.T).T  # [N, 3] normalised
                p3d_ref = rays * depth_v[:, None]  # [N, 3] in ref cam frame

                # Transform to world frame
                pts3d_world = T_ref2world.apply(p3d_ref)  # [N, 3]

                all_kp_q.append(kp_q_v)
                all_pts3d_world.append(pts3d_world)

            if not all_kp_q:
                continue

            kp_q_all = np.vstack(all_kp_q).astype(np.float64)
            pts3d_world_all = np.vstack(all_pts3d_world).astype(np.float64)

            ret = pycolmap.absolute_pose_estimation(
                kp_q_all, pts3d_world_all, camera_q.asdict,
                cfg['pnp_error_multiplier'],
                return_covariance=False)

            if ret['success']:
                poses[key] = Pose(ret['qvec'], ret['tvec']).inv

        n_loc = len(list(poses.key_pairs()))
        logger.info('Localized %d / %d query images.', n_loc, len(query_list))
        return poses
