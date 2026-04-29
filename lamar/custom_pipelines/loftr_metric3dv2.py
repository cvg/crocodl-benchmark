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

from hloc import match_dense as hloc_match_dense

from lamar import logger
from lamar.tasks.custom_pipeline import CustomPipeline, CustomPipelinePaths
from lamar.tasks.pair_selection import PairSelection
from lamar.tasks.feature_matching import FeatureMatching
from lamar.utils.capture import read_query_list

from scantools.capture import Trajectories, Pose
from scantools.proc.alignment.image_matching import get_keypoints, get_matches


# ---------------------------------------------------------------------------
# Metric3Dv2 helpers  (adapted from monodepth_absolute.py)
# ---------------------------------------------------------------------------

def _fix_metric3d_device(model):
    """Patch any decoder that hardcodes device='cuda' in get_bins / torch.linspace.

    The upstream RAFTDepthNormalDPTDecoder5 hardcodes device='cuda' in torch.linspace,
    which crashes when the model runs on CPU. Use hasattr duck-typing rather than
    a class-name check so the patch is robust across hub cache versions.
    """
    import types
    import math

    def _get_bins(self, bins_num):
        device = next(self.parameters()).device
        return torch.linspace(
            math.log(self.min_val), math.log(self.max_val), bins_num, device=device)

    patched = 0
    for module in model.modules():
        if (callable(getattr(module, 'get_bins', None))
                and hasattr(module, 'min_val')
                and hasattr(module, 'max_val')):
            module.get_bins = types.MethodType(_get_bins, module)
            patched += 1
    if patched == 0:
        logger.warning('_fix_metric3d_device: no get_bins decoder found — '
                       'the hardcoded device="cuda" patch was NOT applied.')


def _select_device() -> str:
    """Pick 'cuda' or 'cpu', disabling cuDNN globally if it fails to initialise.

    torch.cuda.is_available() can return True even when cuDNN fails
    (CUDNN_STATUS_NOT_INITIALIZED) because the NVIDIA driver is too old for
    the installed cuDNN build. We probe with an actual conv2d:
      - If cuDNN works: return 'cuda' (fastest path).
      - If cuDNN fails but raw CUDA works: disable cuDNN globally and return
        'cuda' (slower than cuDNN but still much faster than CPU).
      - If CUDA is unavailable or broken entirely: return 'cpu'.
    """
    if not torch.cuda.is_available():
        return 'cpu'
    try:
        x = torch.zeros(1, 1, 4, 4, device='cuda')
        w = torch.zeros(1, 1, 3, 3, device='cuda')
        torch.nn.functional.conv2d(x, w, padding=1)
        return 'cuda'
    except Exception:
        pass
    # cuDNN failed — try disabling it and use raw CUDA
    torch.backends.cudnn.enabled = False
    try:
        x = torch.zeros(1, 1, 4, 4, device='cuda')
        w = torch.zeros(1, 1, 3, 3, device='cuda')
        torch.nn.functional.conv2d(x, w, padding=1)
        logger.warning('cuDNN unavailable — running Metric3Dv2 on CUDA without cuDNN '
                       '(slower than cuDNN, but faster than CPU)')
        return 'cuda'
    except Exception:
        torch.backends.cudnn.enabled = True
        return 'cpu'


def _patch_torch_linspace_cuda_to_cpu():
    """Redirect torch.linspace(... device='cuda') → device='cpu'.

    Fallback for hardcoded device='cuda' inside hub model code that cannot be
    reached via instance-level monkey-patching (e.g. RAFTDepthNormalDPTDecoder5).
    """
    _orig = torch.linspace

    def _safe(*args, **kwargs):
        if kwargs.get('device') == 'cuda':
            kwargs['device'] = 'cpu'
        return _orig(*args, **kwargs)

    torch.linspace = _safe


def _load_metric3d_no_xformers(device: str):
    """Load Metric3Dv2 with xformers hidden so ViT_DINO uses plain PyTorch attention.

    ViT_DINO.py uses try/except ImportError to gate xformers usage via XFORMERS_AVAILABLE.
    By blocking xformers in sys.modules during hub.load, XFORMERS_AVAILABLE is set to
    False and MemEffAttention falls back to standard dot-product attention, and
    SwiGLUFFNFused falls back to SwiGLUFFN — neither requires cuDNN or xformers CUDA
    kernels. xformers is restored afterward so LoFTR is unaffected.
    """
    import sys
    xformers_saved = {k: sys.modules.pop(k) for k in list(sys.modules)
                      if k == 'xformers' or k.startswith('xformers.')}
    sys.modules['xformers'] = None  # causes ModuleNotFoundError on any xformers import
    try:
        logger.info('Loading Metric3Dv2 model on %s (xformers disabled)', device)
        model = torch.hub.load('yvanyin/metric3d', 'metric3d_vit_large',
                               pretrain=True).to(device).eval()
    finally:
        del sys.modules['xformers']
        sys.modules.update(xformers_saved)
    return model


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
        'num_pairs': 10,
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
        # Use _cuda_works() instead of is_available(): cuDNN can fail to initialise
        # (CUDNN_STATUS_NOT_INITIALIZED) even when CUDA appears available, e.g. when
        # the NVIDIA driver is too old for the installed PyTorch/cuDNN build.
        device = _select_device()

        # ---------- 1. Retrieval ----------------------------------------
        query_list = read_query_list(
            capture.session_path(query_id) / 'proc' / query_filename)

        pairs_loc = PairSelection(
            outputs, capture, query_id, ref_id,
            {'method': PairSelection.methods[cfg['retrieval']],
             'num_pairs': cfg['num_pairs']},
            query_list)

        session_ref = capture.sessions[ref_id]
        image_root = capture.sessions_path()
        ref_prefix = capture.data_path(ref_id).relative_to(image_root)
        q_prefix = capture.data_path(query_id).relative_to(image_root)

        # ---------- 2. LoFTR dense matching --------------------------------
        # Call match_dense directly (features_ref=None) so both sessions' features
        # land in a single h5 file. FeatureMatching's wrapper passes a non-existent
        # features_ref path for cross-session dense matching, which fails on startup.
        loftr_hloc_conf = FeatureMatching.methods['loftr']['hloc']
        features_path = outputs / 'extraction' / query_id / 'anypoint' / 'features.h5'
        matches_path = outputs / 'matching' / query_id / ref_id / 'anypoint' / 'loftr' / 'matches.h5'
        features_path.parent.mkdir(parents=True, exist_ok=True)
        matches_path.parent.mkdir(parents=True, exist_ok=True)
        hloc_match_dense.main(
            loftr_hloc_conf,
            pairs_loc.paths.pairs_hloc,
            image_root,
            matches=matches_path,
            features=features_path,
            features_ref=None,  # both sessions' features in one file
        )

        # ---------- 3. Metric3Dv2 depth for all reference images -----------
        import gc
        gc.collect()
        if device == 'cuda':
            torch.cuda.empty_cache()
            logger.info('GPU memory before Metric3Dv2 load: %.0f MiB free / %.0f MiB total',
                        torch.cuda.mem_get_info()[0] / 2**20,
                        torch.cuda.mem_get_info()[1] / 2**20)
        if device == 'cpu':
            _patch_torch_linspace_cuda_to_cpu()  # redirect hardcoded device='cuda' to cpu
        metric3d = _load_metric3d_no_xformers(device)
        logger.info('Metric3Dv2 loaded. GPU memory: %.0f MiB used',
                    torch.cuda.memory_allocated() / 2**20 if device == 'cuda' else 0)
        _fix_metric3d_device(metric3d)

        # Collect unique reference keys and precompute depth
        all_ref_keys = {
            rk
            for key in query_list
            for rk in pairs_loc.retrieval.get(key, [])
        }
        logger.info('Running Metric3Dv2 depth on %d unique reference images.', len(all_ref_keys))

        from tqdm import tqdm
        depth_cache: dict = {}
        for ref_key in tqdm(all_ref_keys, desc='Metric3Dv2 depth', unit='img'):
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
                    (kp_q,), _ = get_keypoints(features_path, [query_name])
                    (kp_ref,), _ = get_keypoints(features_path, [ref_name])
                    [matches] = get_matches(matches_path, [(query_name, ref_name)])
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
                pts3d_world = T_ref2world.transform_points(p3d_ref)  # [N, 3]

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
