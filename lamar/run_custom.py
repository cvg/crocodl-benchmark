import argparse

from pprint import pformat
from pathlib import Path

from lamar import logger
from lamar.tasks import CustomPipeline, FeatureExtraction, FeatureMatching, PairSelection, Mapping
from lamar.utils.capture import read_query_list

from scantools.capture import Capture


def run(outputs: Path,
        capture: Capture,
        ref_id: str,
        query_id: str,
        pipeline: str,
        query_filename: str = 'keyframes_original.txt',
        is_rig: bool = False):

    pipeline_obj = CustomPipeline.create(name=pipeline)

    # Build COLMAP map only when the pipeline requires it
    mapping = None
    if pipeline_obj.mapping_config is not None:
        mc = pipeline_obj.mapping_config
        filter_pairs_mapping = {
            'filter_frustum': {'do': True},
            'filter_pose': {'do': True, 'num_pairs_filter': 250},
        }
        pairs_map_config = {
            'method': PairSelection.methods[mc['retrieval']],
            'num_pairs': mc['num_pairs_map'],
            **filter_pairs_mapping,
        }
        extraction_config = FeatureExtraction.methods[mc['feature']]
        matcher_config = FeatureMatching.methods[mc['matcher']]

        pairs_map = PairSelection(outputs, capture, ref_id, ref_id, pairs_map_config)
        extraction_map = FeatureExtraction(outputs, capture, ref_id, extraction_config)
        matching_map = FeatureMatching(
            outputs, capture, ref_id, ref_id,
            {'extraction': extraction_config, 'matching': matcher_config},
            pairs_map)
        mapping = Mapping(Mapping.methods['triangulation'], outputs, capture, ref_id,
                          extraction_map, matching_map)

    query_list = read_query_list(capture.session_path(query_id) / 'proc' / query_filename)
    poses = pipeline_obj.run(capture, ref_id, query_id, query_filename, outputs, mapping)

    T_c2w_gt = capture.sessions[query_id].proc.alignment_trajectories
    if T_c2w_gt:
        return pipeline_obj.evaluate(poses, T_c2w_gt, query_list)
    return str(pipeline_obj.paths.poses)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument(
        '--ref_id', type=str, required=True)
    parser.add_argument(
        '--query_id', type=str, required=True)
    parser.add_argument(
        '--captures', type=Path, default=Path("./data/"), help="Path to captures directory")
    parser.add_argument(
        '--outputs', type=Path, default=Path("./outputs/"), help="Path to outputs directory")
    parser.add_argument(
        '--pipeline', type=str, required=True, choices=list(CustomPipeline.pipelines))
    parser.add_argument(
        '--query_filename', type=str, 
        choices=['keyframes_original.txt', 'keyframes_pruned.txt', 'keyframes_pruned_subsampled.txt'],
        default='keyframes_original.txt')
    parser.add_argument(
        '--is_rig', action='store_true', help="If the session is a rigs-based one")

    args = parser.parse_args().__dict__
    args['capture'] = Capture.load(args.pop('captures'))
    results_ = run(**args)

    if isinstance(results_, str):
        logger.info('%s is a test sequence. Submit %s to the benchmark to obtain the results.',
                    args['query_id'], results_)
    else:
        logger.info('Results:\n%s', pformat(results_))


