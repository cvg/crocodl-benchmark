"""
Visualize individual aligned sessions over the NavVis mesh using Rerun.

Usage:
    python visualization/rerun_sessions.py \
        --capture_path /media/plukovic/crocodl2/capture/ARCHE_GRANDE \
        --ios --hl --spot \
        [--sessions ios_foo ios_bar] \
        [--mesh] \
        [--navvis_session 2023-07-12_20.16.03] \
        [--save path/to/output.rrd]
"""
import argparse
import os
from pathlib import Path

import colorsys
import numpy as np
import rerun as rr

from scantools import logger
from scantools.capture import Capture
from scantools.utils.io import read_sequence_list
from scantools.utils.trajectory_pose_extraction import extract_pose_data

import sys
sys.path.insert(0, str(Path(__file__).parent))
from rerun_utils import (
    DEVICE_COLORS, DEVICE_SUFFIX,
    find_navvis_ref_id, log_mesh, log_trajectory, init_rerun,
)


def run(
    capture: Capture,
    ios: bool = False,
    hl: bool = False,
    spot: bool = False,
    sessions: list = None,
    mesh: bool = False,
    navvis_session: str = None,
) -> None:
    save_path = capture.viz_path() / 'rerun' / 'sessions.rrd'
    init_rerun('crocodl/sessions', save_path=save_path)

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

    location = capture.path.name

    for device in devices:
        suffix = DEVICE_SUFFIX[device]
        session_list_path = capture.path.parent / f'{location}_{suffix}.txt'

        if not session_list_path.exists():
            logger.warning('Session list not found: %s', session_list_path)
            continue

        all_ids = [f'{device}_{s}' for s in read_sequence_list(session_list_path)]

        if sessions:
            all_ids = [s for s in all_ids if s in sessions]

        logger.info('Visualizing %d %s sessions', len(all_ids), device)
        n = max(len(all_ids), 1)

        for idx, session_id in enumerate(all_ids):
            hue = idx / n
            r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 0.95)
            color = [int(r * 255), int(g * 255), int(b * 255), 255]

            logger.info('  Loading %s', session_id)
            data = extract_pose_data(capture, session_id)

            if data['translation'] is None or len(data['translation']) == 0:
                logger.warning('  No aligned poses for %s — skipping', session_id)
                continue

            translations = data['translation'].astype(np.float32)
            quaternions = data['rotation'].astype(np.float32)

            entity = f'world/{device}/{session_id.replace("/", "_")}'
            log_trajectory(entity, translations, quaternions, color)
            logger.info('  Logged %d poses for %s', len(translations), session_id)

    logger.info('Done.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Visualize aligned sessions with Rerun.')
    parser.add_argument('--capture_path', type=Path, required=True,
                        help='Path to the location capture directory (e.g. .../ARCHE_GRANDE)')
    parser.add_argument('--ios', action='store_true', help='Show iOS sessions')
    parser.add_argument('--hl', action='store_true', help='Show HoloLens sessions')
    parser.add_argument('--spot', action='store_true', help='Show Spot sessions')
    parser.add_argument('--sessions', nargs='+', default=None,
                        help='Restrict to these session IDs (e.g. ios_2023-07-12_11.20.43_000)')
    parser.add_argument('--mesh', action='store_true',
                        help='Load and display the NavVis mesh (can be slow for large meshes)')
    parser.add_argument('--navvis_session', type=str, default=None,
                        help='Explicit NavVis session ID to use for the mesh')
    args = parser.parse_args()

    if not args.ios and not args.hl and not args.spot:
        parser.error('At least one of --ios, --hl, --spot is required.')

    capture = Capture.load(args.capture_path, session_ids=[])

    run(
        capture=capture,
        ios=args.ios,
        hl=args.hl,
        spot=args.spot,
        sessions=args.sessions,
        mesh=args.mesh,
        navvis_session=args.navvis_session,
    )
