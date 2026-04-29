import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from tqdm import tqdm

from . import logger
from .capture import (
    Camera, Capture, Pose, RecordsCamera, Sensors, Session, Trajectories,
)
from .utils.io import write_csv


MAST3R_PATH = Path(__file__).resolve().parents[1] / 'external' / 'hloc' / 'third_party' / 'mast3r'
MAST3R_MODEL_NAME = 'naver/MASt3R_ViTLarge_BaseDecoder_512_catmlpdpt_metric'

# DJI Mini 4 Pro sensor: 1/1.3-inch CMOS
# Physical width ≈ 9.33 mm; crop factor = 43.27 / 12.31 ≈ 3.515
_SENSOR_WIDTH_MM = 9.33
_CROP_FACTOR = 3.515

# WGS84 ellipsoid constants
_WGS84_A = 6_378_137.0          # semi-major axis, metres
_WGS84_F = 1 / 298.257_223_563
_WGS84_B = _WGS84_A * (1 - _WGS84_F)
_WGS84_E2 = 1 - (_WGS84_B / _WGS84_A) ** 2


# ─────────────────────────────────────────────────────────────────────────────
# SRT parsing
# ─────────────────────────────────────────────────────────────────────────────

def _parse_datetime_us(s: str) -> int:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1e6)


def parse_srt(srt_path: Path) -> List[dict]:
    """Parse a DJI SRT file into per-frame telemetry dicts."""
    datetime_re = re.compile(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+)')
    field_re = re.compile(r'\[(\w+): ([^\]]+)\]')

    frames = []
    content = srt_path.read_text(errors='replace')

    for block in re.split(r'\n\s*\n', content.strip()):
        m = datetime_re.search(block)
        if not m:
            continue
        timestamp_us = _parse_datetime_us(m.group(1))

        raw_fields = dict(field_re.findall(block))
        if not raw_fields:
            continue

        try:
            lat = float(raw_fields.get('latitude', 0))
            lon = float(raw_fields.get('longitude', 0))
            if lat == 0.0 and lon == 0.0:
                continue  # GPS lock loss

            # rel_alt field contains "0.000 abs_alt: 336.971"
            rel_alt_raw = raw_fields.get('rel_alt', '0.0').strip()
            parts = rel_alt_raw.split()
            rel_alt = float(parts[0])
            abs_alt_match = re.search(r'abs_alt:\s*([\d.]+)', rel_alt_raw)
            abs_alt = float(abs_alt_match.group(1)) if abs_alt_match else float(raw_fields.get('abs_alt', 0))

            shutter_str = raw_fields.get('shutter', '1/1000')
            if '/' in shutter_str:
                num, den = shutter_str.split('/', 1)
                shutter_s = float(num) / float(den)
            else:
                shutter_s = float(shutter_str)

            frames.append({
                'timestamp_us': timestamp_us,
                'lat': lat,
                'lon': lon,
                'rel_alt': rel_alt,
                'abs_alt': abs_alt,
                'iso': int(float(raw_fields.get('iso', 0))),
                'shutter': shutter_s,
                'fnum': float(raw_fields.get('fnum', 1.7)),
                'focal_len_mm': float(raw_fields.get('focal_len', 24.0)),
                'color_temp': int(float(raw_fields.get('ct', 0))),
            })
        except (ValueError, AttributeError) as e:
            logger.debug('Skipping SRT block: %s', e)

    return frames


# ─────────────────────────────────────────────────────────────────────────────
# Camera intrinsics
# ─────────────────────────────────────────────────────────────────────────────

def _get_video_resolution(mp4_path: Path) -> Tuple[int, int]:
    cmd = [
        'ffprobe', '-hide_banner', '-loglevel', 'warning',
        '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height',
        '-of', 'json',
        mp4_path.as_posix(),
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    data = json.loads(result.stdout)
    s = data['streams'][0]
    return int(s['width']), int(s['height'])


def get_camera(srt_frames: List[dict], mp4_path: Path) -> Camera:
    """Compute PINHOLE camera from DJI Mini 4 Pro specs + actual video resolution."""
    width, height = _get_video_resolution(mp4_path)
    focal_len_equiv = srt_frames[0]['focal_len_mm']  # 35mm-equivalent (e.g. 24.0)
    fnum = srt_frames[0]['fnum']
    focal_len_actual = focal_len_equiv / _CROP_FACTOR
    pixel_pitch = _SENSOR_WIDTH_MM / width
    fx = fy = focal_len_actual / pixel_pitch
    cx, cy = width / 2, height / 2
    # Nominal values from DJI specs — calibrate with COLMAP for precision.
    # focal_len_mm_equiv and fnum encoded in name since PINHOLE has no extra param slots.
    name = f'DJI Mini 4 Pro | {focal_len_equiv}mm equiv f/{fnum}'
    return Camera('PINHOLE', [width, height, fx, fy, cx, cy], name=name)


# ─────────────────────────────────────────────────────────────────────────────
# Frame extraction
# ─────────────────────────────────────────────────────────────────────────────

def keyframe_selection(timestamps: List[int], target_framerate: float,
                       slack: float = 0.99) -> List[int]:
    keyframes = [timestamps[0]]
    for t in timestamps[1:]:
        if (t - keyframes[-1]) > (1e6 / target_framerate) * slack:
            keyframes.append(t)
    return keyframes


def extract_frames(mp4_path: Path, output_dir: Path, srt_frames: List[dict],
                   framerate: float) -> List[int]:
    """Extract keyframes at target framerate using SRT timestamps for naming."""
    all_timestamps = [f['timestamp_us'] for f in srt_frames]
    selected_timestamps = keyframe_selection(all_timestamps, framerate)
    ts_to_idx = {f['timestamp_us']: i for i, f in enumerate(srt_frames)}
    selected_indices = [ts_to_idx[ts] for ts in selected_timestamps]

    output_dir.mkdir(parents=True, exist_ok=True)

    # ffmpeg select filter picks exactly the SRT-aligned frame indices (0-based)
    select_expr = '+'.join(f'eq(n\\,{idx})' for idx in selected_indices)
    tmp_pattern = output_dir / 'tmp_%06d.jpg'

    cmd = [
        'ffmpeg', '-hide_banner', '-loglevel', 'warning', '-nostats',
        '-i', mp4_path.as_posix(),
        '-vf', f'select={select_expr},format=yuv420p',
        '-fps_mode', 'passthrough',
        '-qmin', '1', '-q:v', '2',
        tmp_pattern.as_posix(),
    ]
    logger.info('Extracting %d frames from %s', len(selected_indices), mp4_path.name)
    subprocess.run(cmd, check=True)

    tmp_files = sorted(output_dir.glob('tmp_*.jpg'))
    if len(tmp_files) != len(selected_timestamps):
        logger.warning('Expected %d frames, got %d — truncating timestamp list.',
                       len(selected_timestamps), len(tmp_files))
        selected_timestamps = selected_timestamps[:len(tmp_files)]

    for tmp_file, ts in zip(tmp_files, selected_timestamps):
        tmp_file.rename(output_dir / f'{ts}.jpg')

    return selected_timestamps


# ─────────────────────────────────────────────────────────────────────────────
# Sidecar files
# ─────────────────────────────────────────────────────────────────────────────

def write_sidecar_files(session_path: Path, srt_frames: List[dict],
                        selected_timestamps: List[int]) -> None:
    ts_set = set(selected_timestamps)
    rows_gps, rows_cam = [], []
    for f in srt_frames:
        if f['timestamp_us'] not in ts_set:
            continue
        ts = str(f['timestamp_us'])
        rows_gps.append([ts, str(f['lat']), str(f['lon']),
                         str(f['abs_alt']), str(f['rel_alt'])])
        rows_cam.append([ts, str(f['iso']), f'{f["shutter"]:.6f}', str(f['color_temp'])])

    write_csv(session_path / 'gps.txt', rows_gps,
              columns=['timestamp', 'latitude', 'longitude', 'abs_alt_m', 'rel_alt_m'])
    write_csv(session_path / 'camera_settings.txt', rows_cam,
              columns=['timestamp', 'iso', 'shutter_s', 'color_temp_K'])


# ─────────────────────────────────────────────────────────────────────────────
# GPS → ENU trajectory
# ─────────────────────────────────────────────────────────────────────────────

def _geodetic_to_ecef(lat_deg: float, lon_deg: float, alt_m: float) -> np.ndarray:
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)
    N = _WGS84_A / np.sqrt(1 - _WGS84_E2 * np.sin(lat) ** 2)
    x = (N + alt_m) * np.cos(lat) * np.cos(lon)
    y = (N + alt_m) * np.cos(lat) * np.sin(lon)
    z = (N * (1 - _WGS84_E2) + alt_m) * np.sin(lat)
    return np.array([x, y, z])


def _ecef_to_enu(ecef: np.ndarray, ref_ecef: np.ndarray,
                 ref_lat_deg: float, ref_lon_deg: float) -> np.ndarray:
    lat = np.radians(ref_lat_deg)
    lon = np.radians(ref_lon_deg)
    R = np.array([
        [-np.sin(lon),               np.cos(lon),              0.0         ],
        [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
        [ np.cos(lat) * np.cos(lon),  np.cos(lat) * np.sin(lon), np.sin(lat)],
    ])
    return R @ (ecef - ref_ecef)


# Nadir rotation: camera Z (optical axis) points world −Z (down),
# camera X (right) → world East, camera Y (down in image) → world South.
# This is the cam-to-world rotation stored in trajectories.txt.
_R_NADIR = np.array([
    [1.,  0.,  0.],
    [0., -1.,  0.],
    [0.,  0., -1.],
])


def gps_to_trajectories(srt_frames: List[dict],
                         selected_timestamps: List[int]) -> Trajectories:
    """Build camera-to-world poses from GPS coordinates.

    Position: WGS84 lat/lon/alt converted to local ENU, centred at the first frame.
    Orientation: fixed nadir (camera pointing straight down, heading north).
    Accuracy is limited by GPS (~1–5 m) — sufficient as initial odometry for 2GO.
    """
    ts_set = set(selected_timestamps)
    selected = [f for f in srt_frames if f['timestamp_us'] in ts_set]
    if not selected:
        return Trajectories()

    ref = selected[0]
    ref_ecef = _geodetic_to_ecef(ref['lat'], ref['lon'], ref['abs_alt'])

    trajectories = Trajectories()
    for f in selected:
        ecef = _geodetic_to_ecef(f['lat'], f['lon'], f['abs_alt'])
        enu = _ecef_to_enu(ecef, ref_ecef, ref['lat'], ref['lon'])

        pose_mat = np.eye(4)
        pose_mat[:3, :3] = _R_NADIR
        pose_mat[:3, 3] = enu
        trajectories[f['timestamp_us'], 'drone-camera'] = Pose.from_4x4mat(pose_mat)

    logger.info('GPS trajectory: %d poses (ENU, centred at first frame).', len(trajectories))
    return trajectories


# ─────────────────────────────────────────────────────────────────────────────
# MASt3R trajectory generation
# ─────────────────────────────────────────────────────────────────────────────

def run_mast3r_slam(session_path: Path, image_paths: List[Path],
                    timestamps: List[int], device: str = 'cuda') -> Trajectories:
    """Run MASt3R sparse global alignment to produce camera-to-world trajectories."""
    import torch

    sys.path.insert(0, str(MAST3R_PATH))
    import mast3r.utils.path_to_dust3r  # noqa: F401
    from mast3r.model import AsymmetricMASt3R
    from mast3r.cloud_opt.sparse_ga import sparse_global_alignment
    from dust3r.inference import inference
    from dust3r.utils.image import load_images

    if device == 'cuda' and not torch.cuda.is_available():
        logger.warning('CUDA not available, falling back to CPU.')
        device = 'cpu'
    logger.info('Loading MASt3R model on %s', device)
    model = AsymmetricMASt3R.from_pretrained(MAST3R_MODEL_NAME).to(device).eval()

    img_path_strs = [str(p) for p in image_paths]
    imgs = load_images(img_path_strs, size=512, verbose=False)

    n = len(imgs)
    pairs = [(imgs[i], imgs[i + 1]) for i in range(n - 1)]

    logger.info('Running MASt3R inference on %d pairs for %d images...', len(pairs), n)
    pairs_out = inference(pairs, model, device, batch_size=4)

    # Free GPU memory before the global aligner (sparse_ga is CPU-heavy).
    model.cpu()
    torch.cuda.empty_cache()

    cache_path = str(session_path / 'proc' / 'mast3r_cache')
    logger.info('Running MASt3R sparse global alignment...')
    scene = sparse_global_alignment(img_path_strs, pairs_out, cache_path, model, device=device)

    cam2w = scene.get_im_poses().detach().cpu().numpy()  # [N, 4, 4]

    trajectories = Trajectories()
    for ts, pose_mat in zip(timestamps, cam2w):
        trajectories[ts, 'drone-camera'] = Pose.from_4x4mat(pose_mat)

    logger.info('MASt3R generated %d camera poses.', len(trajectories))
    return trajectories


# ─────────────────────────────────────────────────────────────────────────────
# Main conversion
# ─────────────────────────────────────────────────────────────────────────────

def drone_to_capture(raw_session_path: Path, session_id: str, out_sessions_root: Path,
                     mp4_path: Path, srt_frames: List[dict],
                     framerate: float, run_slam: bool = False,
                     slam_device: str = 'cuda') -> None:
    out_session_path = out_sessions_root / session_id
    image_dir = out_session_path / Session.data_dirname / 'drone-camera'
    image_dir.mkdir(parents=True, exist_ok=True)

    selected_timestamps = extract_frames(mp4_path, image_dir, srt_frames, framerate)

    camera = get_camera(srt_frames, mp4_path)
    sensors = Sensors()
    sensors['drone-camera'] = camera

    images = RecordsCamera()
    for ts in selected_timestamps:
        images[ts, 'drone-camera'] = f'drone-camera/{ts}.jpg'

    if run_slam and len(selected_timestamps) >= 2:
        image_paths = [image_dir / f'{ts}.jpg' for ts in selected_timestamps]
        try:
            trajectories = run_mast3r_slam(out_session_path, image_paths, selected_timestamps, slam_device)
        except Exception as e:
            logger.error('MASt3R SLAM failed for %s: %s — falling back to GPS.', session_id, e)
            trajectories = gps_to_trajectories(srt_frames, selected_timestamps)
    else:
        trajectories = gps_to_trajectories(srt_frames, selected_timestamps)

    session = Session(sensors=sensors, trajectories=trajectories, images=images)
    session.save(out_session_path)

    write_sidecar_files(out_session_path, srt_frames, selected_timestamps)
    logger.info('Saved session %s (%d frames).', session_id, len(selected_timestamps))


def run(input_path: Path, capture_path: Path,
        output_path: Optional[Path] = None,
        framerate: float = 2.0, run_slam: bool = False,
        slam_device: str = 'cuda') -> None:
    """Convert all drone sessions under input_path into the capture format."""
    # output_path is the sessions root directly; default is capture_path/sessions/
    out_sessions_root = output_path if output_path is not None \
        else capture_path / Capture.sessions_dirname
    out_sessions_root.mkdir(parents=True, exist_ok=True)

    session_dirs = sorted(d for d in input_path.iterdir() if d.is_dir())
    if not session_dirs:
        logger.warning('No session subdirectories found in %s', input_path)
        return

    for session_dir in tqdm(session_dirs, desc='Drone sessions'):
        name = session_dir.name  # e.g. "2024-07-02_20.25.55"
        session_id = 'drone_' + name.replace('.', '-').replace('_', '-', 1)
        if (out_sessions_root / session_id).exists():
            logger.info('Session %s already exists, skipping.', session_id)
            continue

        srt_files = list(session_dir.glob('*.SRT')) + list(session_dir.glob('*.srt'))
        mp4_files = list(session_dir.glob('*.MP4')) + list(session_dir.glob('*.mp4'))
        if not srt_files or not mp4_files:
            logger.warning('Skipping %s: no SRT/MP4 pair found.', session_dir.name)
            continue
        srt_frames = parse_srt(srt_files[0])
        if not srt_frames:
            logger.warning('No valid SRT frames in %s, skipping.', srt_files[0].name)
            continue

        logger.info('Processing session %s from %s', session_id, session_dir.name)
        drone_to_capture(session_dir, session_id, out_sessions_root,
                         mp4_files[0], srt_frames, framerate, run_slam, slam_device)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--input_path', type=Path, required=True,
                        help='Path to raw/drone/ directory containing flight subdirectories.')
    parser.add_argument('--capture_path', type=Path, required=True,
                        help='Source capture root (raw/drone/ lives here).')
    parser.add_argument('--output_path', type=Path, default=None,
                        help='Sessions root — sessions are written directly here as output_path/drone_*/. '
                             'Defaults to capture_path/sessions/.')
    parser.add_argument('--framerate', type=float, default=2.0,
                        help='Frames per second to extract from video.')
    parser.add_argument('--run_slam', action='store_true',
                        help='Run MASt3R global alignment to generate trajectories.')
    parser.add_argument('--slam_device', type=str, default='cuda', choices=['cuda', 'cpu'],
                        help='Device to run MASt3R on.')
    args = parser.parse_args()
    run(args.input_path, args.capture_path, args.output_path, args.framerate, args.run_slam, args.slam_device)
