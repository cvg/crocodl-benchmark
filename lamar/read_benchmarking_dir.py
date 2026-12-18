import argparse
from pathlib import Path

import numpy as np

from scantools.capture import Capture, Trajectories
from lamar.tasks.pose_estimation import rig_to_image_trajectory
from lamar.utils.capture import read_query_list
from lamar.utils.localization import compute_pose_errors

Rt_thresholds = [(5, 0.5), (5, 1.0), (1, 0.1), (10, 1.0)]


def compute_recall(query_id, ref_id, poses_path, capture, query_filename):
    session_q = capture.sessions[query_id]
    T_c2w_gt = session_q.proc.alignment_trajectories
    if not T_c2w_gt:
        print(f'  No GT for {query_id}, skipping.')
        return None

    query_list_path = capture.session_path(query_id) / 'proc' / query_filename
    if query_list_path.exists():
        query_keys = read_query_list(query_list_path)
        T_c2w_gt_eval = Trajectories()
        for key in query_keys:
            if key in T_c2w_gt:
                T_c2w_gt_eval[key] = T_c2w_gt[key]
    else:
        T_c2w_gt_eval = T_c2w_gt

    poses = Trajectories().load(poses_path)
    method = poses_path.parent.name  # 'rig' or 'single_image'

    if method == 'rig':
        rigs = session_q.rigs
        T_c2w_gt_eval = rig_to_image_trajectory(T_c2w_gt_eval, rigs)
        poses_eval = rig_to_image_trajectory(poses, rigs)
    else:
        poses_eval = poses

    query_eval_keys = list(T_c2w_gt_eval.key_pairs())
    err_r, err_t = compute_pose_errors(query_eval_keys, poses_eval, T_c2w_gt_eval)
    recalls = [float(np.mean((err_r < tr) & (err_t < tt))) for tr, tt in Rt_thresholds]
    return {'recall': recalls, 'Rt_thresholds': Rt_thresholds}


def print_confusion_matrix(results):
    queries = sorted({r['query_id'] for r in results})
    refs = sorted({r['ref_id'] for r in results})
    refs = [r for r in refs if not r[0].isdigit()] + [r for r in refs if r[0].isdigit()]

    col_w = 15
    print(' ' * col_w, end='')
    for ref in refs:
        print(f"{ref:<{col_w}}", end='')
    print()

    recall_lookup = {(r['ref_id'], r['query_id']): r['recall'] for r in results}
    for query in queries:
        print(f"{query:<{col_w}}", end='')
        for ref in refs:
            val = recall_lookup.get((ref, query))
            cell = f'{round(val, 3)}' if val is not None else 'None'
            print(f"{cell:<{col_w}}", end='')
        print()


def read_benchmarking_dir(benchmarking_dir: Path, capture_path: Path, query_filename: str, conf_matrix: bool):
    pose_est_dir = benchmarking_dir / 'pose_estimation'
    if not pose_est_dir.exists():
        print(f'Error: {pose_est_dir} does not exist.')
        return

    capture = Capture.load(capture_path)
    results_by_config = {}

    for query_dir in sorted(pose_est_dir.iterdir()):
        if not query_dir.is_dir():
            continue
        query_id = query_dir.name
        if query_id not in capture.sessions:
            print(f'  Session {query_id} not in capture, skipping.')
            continue

        for ref_dir in sorted(query_dir.iterdir()):
            if not ref_dir.is_dir():
                continue
            ref_id = ref_dir.name

            for poses_path in sorted(ref_dir.rglob('poses.txt')):
                config_key = poses_path.parent.parent.parent.parent.name  # pairs name, e.g. netvlad-10
                print(f'{query_id} <- {ref_id}  [{poses_path.parent.name}]', end='  ')

                result = compute_recall(query_id, ref_id, poses_path, capture, query_filename)
                if result is None:
                    continue

                recalls = [round(r, 3) for r in result['recall']]
                print(recalls)

                entry = {'ref_id': ref_id, 'query_id': query_id, 'recall': result['recall']}
                results_by_config.setdefault(config_key, []).append(entry)

    if conf_matrix and results_by_config:
        print()
        for config_key, results in results_by_config.items():
            print(f'----------------- {Rt_thresholds} | {config_key} -----------------')
            # print one sub-table per threshold
            for i, thresh in enumerate(Rt_thresholds):
                thresh_results = [
                    {**r, 'recall': round(r['recall'][i], 3)} for r in results
                ]
                print(f'  R={thresh[0]}deg  t={thresh[1]}m')
                print_confusion_matrix(thresh_results)
            print()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Compute recall from a benchmarking output directory.')
    parser.add_argument('--benchmarking_dir', type=Path, required=True,
                        help='Path to benchmarking output dir (contains pose_estimation/)')
    parser.add_argument('--capture_path', type=Path, required=True,
                        help='Path to the capture location dir (contains sessions/)')
    parser.add_argument('--query_filename', type=str, default='keyframes_pruned_subsampled.txt',
                        choices=['keyframes_original.txt', 'keyframes_pruned.txt', 'keyframes_pruned_subsampled.txt'])
    parser.add_argument('--conf_matrix', action='store_true', default=True)
    args = parser.parse_args().__dict__
    read_benchmarking_dir(**args)
