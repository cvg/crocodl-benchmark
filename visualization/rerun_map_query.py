"""
Visualize map/query split stages (original / pruned / subsampled) using Rerun.

Shows all three keyframe pruning stages side-by-side in a shared 3D world so you
can compare coverage and density across the pipeline steps.

Usage:
    python visualization/rerun_map_query.py \
        --capture_path /media/plukovic/crocodl2/capture/ARCHE_GRANDE \
        --ios --hl --spot \
        [--mesh] \
        [--navvis_session 2023-07-12_20.16.03] \
        [--save path/to/output.rrd]
"""
import argparse
from pathlib import Path
from typing import Optional

import numpy as np
from scipy.spatial.transform import Rotation

from scantools import logger
from scantools.capture import Capture, Session
from scantools.capture.trajectories import Trajectories

import sys
sys.path.insert(0, str(Path(__file__).parent))
from rerun_utils import (
    DEVICE_COLORS,
    find_navvis_ref_id, log_mesh, log_trajectory, init_rerun,
    parse_keyframes, load_subsession_trajectories, resolve_keyframe_positions,
)

import rerun as rr

# Per-stage colors: map stages are blue tones, query stages are warm tones
STAGE_COLORS = {
    'map': {
        'original':          [0x08, 0x51, 0x9B, 0xFF],
        'pruned_subsampled': [0x6B, 0xAE, 0xD6, 0xFF],
    },
    'query': {
        'original':          [0xA5, 0x00, 0x26, 0xFF],
        'pruned':            [0xF4, 0x6D, 0x43, 0xFF],
        'pruned_subsampled': [0xFD, 0xAE, 0x61, 0xFF],
    },
}

KEYFRAME_FILES = {
    'map':   ['original'],
    'query': ['original', 'pruned', 'pruned_subsampled'],
}

KEYFRAME_FILENAMES = {
    'original':          'keyframes_original.txt',
    'pruned':            'keyframes_pruned.txt',
    'pruned_subsampled': 'keyframes_pruned_subsampled.txt',
}


def load_stage_poses(
    capture: Capture,
    combined_session_id: str,
    stage: str,
) -> tuple:
    proc_dir = capture.proc_path(combined_session_id)
    kf_file = proc_dir / KEYFRAME_FILENAMES[stage]
    if not kf_file.exists():
        logger.warning('Keyframe file missing: %s', kf_file)
        return np.zeros((0, 3)), np.zeros((0, 4))

    keys = parse_keyframes(kf_file)

    # Try combined session's alignment_trajectories first
    combined_traj: Optional[Trajectories] = None
    combined_traj_path = proc_dir / 'alignment_trajectories.txt'
    if combined_traj_path.exists():
        combined_traj = Trajectories.load(combined_traj_path)

    # Load subsession trajectories as fallback
    subsession_trajs = {}
    subsessions_path = proc_dir / 'subsessions.txt'
    if subsessions_path.exists():
        with open(subsessions_path) as f:
            subsession_ids = [l.strip() for l in f if l.strip() and not l.startswith('#')]
        subsession_trajs = load_subsession_trajectories(capture, subsession_ids)

    translations, quaternions = resolve_keyframe_positions(keys, combined_traj, subsession_trajs)
    return translations, quaternions


def run(
    capture: Capture,
    ios: bool = False,
    hl: bool = False,
    spot: bool = False,
    mesh: bool = False,
    navvis_session: str = None,
    augmentation: bool = False,
) -> None:
    save_path = capture.viz_path() / 'rerun' / 'map_query.rrd'
    init_rerun('crocodl/map_query', save_path=save_path)

    if mesh:
        ref_id = navvis_session or find_navvis_ref_id(capture)
        if ref_id:
            log_mesh(capture, ref_id)

    devices = []
    if ios:
        devices.append('ios')
    if hl:
        devices.append('hl')
    if spot:
        devices.append('spot')

    for device in devices:
        for role in ('map', 'query'):
            combined_id = f'{device}_{role}'
            combined_path = capture.sessions_path() / combined_id
            if not combined_path.exists():
                logger.warning('Combined session not found: %s — skipping', combined_id)
                continue

            stages = KEYFRAME_FILES[role]
            for stage in stages:
                translations, quaternions = load_stage_poses(capture, combined_id, stage)
                if len(translations) == 0:
                    logger.info('No poses for %s/%s/%s', device, role, stage)
                    continue

                color = STAGE_COLORS[role][stage]
                entity = f'world/{device}/{role}/{stage}'
                log_trajectory(entity, translations, quaternions, color)
                logger.info('Logged %d poses → %s', len(translations), entity)

    if augmentation:
        log_map_augmentation(capture, devices)

    logger.info('Done.')


def log_map_augmentation(capture: Capture, devices: list) -> None:
    AUG_COLORS = {
        'original':  [0x08, 0x51, 0x9B, 0xFF],
        'augmented': [0xA5, 0x00, 0x26, 0xFF],
        'restored':  [0x1A, 0x85, 0x24, 0xFF],
    }

    for device in devices:
        map_id = f'{device}_map'
        session_dir = capture.session_path(map_id)

        traj_path = session_dir / 'trajectories.txt'
        aug_path = session_dir / 'trajectories_augumented.txt'
        transform_path = session_dir / 'transforms.txt'

        if not traj_path.exists() or not aug_path.exists() or not transform_path.exists():
            logger.warning('Augmentation files missing for %s — skipping', map_id)
            continue

        from scantools.capture.trajectories import Trajectories
        from scantools.utils.io import read_csv

        orig_traj = Trajectories.load(traj_path)
        aug_traj = Trajectories.load(aug_path)

        transform_rows = read_csv(transform_path)
        row = transform_rows[0]
        qw, qx, qy, qz = float(row[1]), float(row[2]), float(row[3]), float(row[4])
        tx, ty, tz = float(row[5]), float(row[6]), float(row[7])
        T = np.eye(4)
        T[:3, :3] = Rotation.from_quat([qx, qy, qz, qw]).as_matrix()
        T[:3, 3] = [tx, ty, tz]
        T_inv = np.linalg.inv(T)

        orig_t = np.array([p.t for p in (orig_traj[k] for k in orig_traj.key_pairs())], dtype=np.float32)
        orig_q = np.array([p.qvec for p in (orig_traj[k] for k in orig_traj.key_pairs())], dtype=np.float32)
        aug_t = np.array([p.t for p in (aug_traj[k] for k in aug_traj.key_pairs())], dtype=np.float32)
        aug_q = np.array([p.qvec for p in (aug_traj[k] for k in aug_traj.key_pairs())], dtype=np.float32)

        ones = np.ones((len(aug_t), 1))
        restored_t = (T_inv @ np.hstack([aug_t, ones]).T).T[:, :3].astype(np.float32)

        log_trajectory(f'world/{device}/augmentation/original', orig_t, orig_q, AUG_COLORS['original'])
        log_trajectory(f'world/{device}/augmentation/augmented', aug_t, aug_q, AUG_COLORS['augmented'])
        log_trajectory(f'world/{device}/augmentation/restored', restored_t, orig_q, AUG_COLORS['restored'])
        logger.info('Logged augmentation view for %s', map_id)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Visualize map/query pruning stages with Rerun.')
    parser.add_argument('--capture_path', type=Path, required=True,
                        help='Path to the location capture directory (e.g. .../ARCHE_GRANDE)')
    parser.add_argument('--ios', action='store_true', help='Show iOS map/query')
    parser.add_argument('--hl', action='store_true', help='Show HoloLens map/query')
    parser.add_argument('--spot', action='store_true', help='Show Spot map/query')
    parser.add_argument('--mesh', action='store_true',
                        help='Load and display the NavVis mesh')
    parser.add_argument('--navvis_session', type=str, default=None,
                        help='Explicit NavVis session ID for the mesh')
    parser.add_argument('--augmentation', action='store_true',
                        help='Show original / augmented / restored map poses (4DOF transform sanity check)')
    args = parser.parse_args()

    if not args.ios and not args.hl and not args.spot:
        parser.error('At least one of --ios, --hl, --spot is required.')

    capture = Capture.load(args.capture_path, session_ids=[])

    run(
        capture=capture,
        ios=args.ios,
        hl=args.hl,
        spot=args.spot,
        mesh=args.mesh,
        navvis_session=args.navvis_session,
        augmentation=args.augmentation,
    )
