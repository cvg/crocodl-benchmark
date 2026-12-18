"""
Visualize CAB spot sessions colored by assignment group to aid map/query split decisions.

Groups:
  - existing map   (blue)
  - existing query (red)
  - new 11-07      (yellow)
  - new 13-37      (green)

Usage:
    python visualization/rerun_cab_split_preview.py \
        --capture_path /media/HD18TB/armadillo/capture/CAB \
        [--mesh]
"""
import argparse
import sys
from pathlib import Path

import numpy as np

from scantools import logger
from scantools.capture import Capture
from scantools.utils.trajectory_pose_extraction import extract_pose_data

sys.path.insert(0, str(Path(__file__).parent))
from rerun_utils import log_mesh, log_trajectory, init_rerun, find_navvis_ref_id


GROUPS = {
    'map': {
        'color': [0x37, 0x7E, 0xB8, 0xFF],  # blue
        'sessions': [
            'spot_2023-04-03-10-48_000', 'spot_2023-04-03-10-48_001',
            'spot_2023-04-03-10-48_005', 'spot_2023-04-03-10-48_006',
            'spot_2023-04-03-10-48_007', 'spot_2023-04-03-10-48_008',
            'spot_2023-04-03-10-48_009', 'spot_2023-04-03-10-48_010',
            'spot_2023-04-03-13-48_000', 'spot_2023-04-03-13-48_001',
            'spot_2023-04-03-13-48_003', 'spot_2023-04-03-13-48_004',
            'spot_2023-07-25-10-53_004', 'spot_2023-07-25-10-53_005',
            'spot_2023-07-25-11-07_001', 'spot_2023-07-25-11-07_002',
            'spot_2023-07-25-11-07_003', 'spot_2023-07-25-11-07_004',
            'spot_2023-07-25-11-19_002',
            'spot_2023-07-25-11-30_000', 'spot_2023-07-25-11-30_001',
            'spot_2023-07-25-11-30_003', 'spot_2023-07-25-11-30_004',
            'spot_2023-07-25-11-30_005',
            'spot_2023-07-25-13-37_000', 'spot_2023-07-25-13-37_001',
            'spot_2023-07-25-13-37_002', 'spot_2023-07-25-13-37_003',
            'spot_2023-07-25-13-37_004', 'spot_2023-07-25-13-37_005',
            'spot_2023-07-25-13-37_006',
            'spot_2023-07-25-13-50_001', 'spot_2023-07-25-13-50_002',
            'spot_2023-07-25-13-50_003',
        ],
    },
    'query': {
        'color': [0xE4, 0x1A, 0x1C, 0xFF],  # red
        'sessions': [
            'spot_2023-07-25-10-53_000', 'spot_2023-07-25-10-53_001',
            'spot_2023-07-25-10-53_002', 'spot_2023-07-25-10-53_003',
            'spot_2023-07-25-11-19_000', 'spot_2023-07-25-11-19_001',
            'spot_2023-07-25-13-27_000', 'spot_2023-07-25-13-27_002',
            'spot_2023-07-25-13-27_003',
            'spot_2023-07-25-13-50_000',
            'spot_2023-07-25-13-59_002', 'spot_2023-07-25-13-59_003',
            'spot_2023-07-25-13-59_004',
        ],
    },
}


def run(capture: Capture, mesh: bool = False, navvis_session: str = None) -> None:
    save_path = capture.viz_path() / 'rerun' / 'split_preview.rrd'
    init_rerun('crocodl/cab_split_preview', save_path=save_path)

    if mesh:
        ref_id = navvis_session or find_navvis_ref_id(capture)
        if ref_id:
            log_mesh(capture, ref_id)

    for group_name, group in GROUPS.items():
        color = group['color']
        sessions = group['sessions']
        logger.info('Group [%s]: %d sessions', group_name, len(sessions))
        for session_id in sessions:
            data = extract_pose_data(capture, session_id)
            if data['translation'] is None or len(data['translation']) == 0:
                logger.warning('  No poses for %s — skipping', session_id)
                continue
            translations = data['translation'].astype(np.float32)
            quaternions = data['rotation'].astype(np.float32)
            entity = f'world/{group_name}/{session_id}'
            log_trajectory(entity, translations, quaternions, color)
            logger.info('  Logged %d poses for %s', len(translations), session_id)

    logger.info('Done.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture_path', type=Path, required=True)
    parser.add_argument('--mesh', action='store_true')
    parser.add_argument('--navvis_session', type=str, default=None)
    args = parser.parse_args()

    capture = Capture.load(args.capture_path, session_ids=[])
    run(capture, mesh=args.mesh, navvis_session=args.navvis_session)
