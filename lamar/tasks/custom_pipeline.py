from pathlib import Path
from abc import ABC, abstractmethod

import numpy as np

from lamar import logger
from scantools.capture import Capture, Trajectories


class CustomPipelinePaths:

    def __init__(self, root, config, query_id, ref_id):
        self.root = root
        self.workdir = root / 'poses' / query_id / ref_id / config['name']
        self.poses = self.workdir / 'poses.txt'
        self.config = self.workdir / 'configuration.json'

    def save_poses(self, config, poses):
        from lamar.utils.misc import write_config
        self.workdir.mkdir(parents=True, exist_ok=True)
        if hasattr(poses, 'save'):
            poses.save(self.poses)
        write_config(config, self.config)
        logger.info('Poses saved to %s', self.poses)
        logger.info('Configuration saved to %s', self.config)


class CustomPipeline(ABC):

    pipelines = {}
    config = {}
    mapping_config = None  # None means no COLMAP map needed
    paths = None

    def __init__(self, *args, **kwargs):
        return

    def run(self, capture, ref_id, query_id, query_filename, outputs, mapping=None):
        """
        Do NOT override this method.
        Ensures paths are created, poses are validated and saved.
        """
        self._create_paths(outputs, self.config, query_id, ref_id)
        poses = self._run(capture, ref_id, query_id, query_filename, outputs, mapping)
        self.validate_poses(poses)
        self.paths.save_poses(self.config, poses)
        return poses

    def _create_paths(self, outputs, config, query_id, ref_id):
        self.paths = CustomPipelinePaths(outputs, self.config, query_id, ref_id)
        return self.paths

    @abstractmethod
    def _run(self, capture, ref_id, query_id, query_filename, outputs, mapping):
        """
        Subclasses implement this.
        Args:
            capture: Capture object
            ref_id:  reference session ID string
            query_id: query session ID string
            query_filename: keyframes list filename
            outputs: output root Path
            mapping: Mapping object (or None if not needed)
        Returns:
            Trajectories of estimated camera poses
        """
        raise NotImplementedError

    def evaluate(self, poses, T_c2w_gt, query_keys=None):
        """Evaluate estimated poses against GT. Mirrors PoseEstimation.evaluate()."""
        from lamar.utils.localization import compute_pose_errors
        Rt_thresholds = [(5, 0.5), (5, 1.0), (1, 0.1), (10, 1.0)]
        if query_keys:
            T_c2w_gt_filtered = Trajectories()
            for k in query_keys:
                if k in T_c2w_gt:
                    T_c2w_gt_filtered[k] = T_c2w_gt[k]
            T_c2w_gt = T_c2w_gt_filtered
        keys = list(T_c2w_gt.key_pairs())
        err_r, err_t = compute_pose_errors(keys, poses, T_c2w_gt)
        recalls = [float(np.mean((err_r < tr) & (err_t < tt))) for tr, tt in Rt_thresholds]
        return {'recall': recalls, 'Rt_thresholds': Rt_thresholds}

    @staticmethod
    def validate_poses(poses):
        if poses is None:
            raise ValueError("Pipeline returned poses=None")
        if not isinstance(poses, (list, dict, Trajectories)):
            raise ValueError(
                f"Pipeline must return a list, dict, or Trajectories of poses, got: {type(poses)}")

    @classmethod
    def register(cls, name: str):
        """Class decorator to register a pipeline class by name."""
        def decorator(pipeline_cls):
            if name in cls.pipelines:
                raise ValueError(
                    f"Pipeline '{name}' already registered "
                    f"by {cls.pipelines[name]}"
                )
            cls.pipelines[name] = pipeline_cls
            return pipeline_cls
        return decorator

    @classmethod
    def create(cls, name):
        """Creates an instance of a registered pipeline by name."""
        if name not in cls.pipelines:
            available = ", ".join(sorted(cls.pipelines.keys()))
            raise ValueError(f"Unknown pipeline '{name}'. Available: {available}")
        return cls.pipelines[name]()