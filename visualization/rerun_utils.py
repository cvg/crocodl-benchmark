from pathlib import Path
from typing import List, Optional, Tuple
import numpy as np
from scipy.spatial.transform import Rotation

import rerun as rr
import rerun.blueprint as rrb

from scantools import logger
from scantools.capture import Capture, Session
from scantools.capture.trajectories import Trajectories
from scantools.utils.io import read_sequence_list


DEVICE_COLORS = {
    'ios':  [0x42, 0x8B, 0xCA, 0xFF],
    'hl':   [0x4D, 0xAF, 0x4A, 0xFF],
    'spot': [0xFF, 0x7F, 0x00, 0xFF],
}

STAGE_COLORS = {
    'original':            [0xE4, 0x1A, 0x1C, 0xFF],
    'pruned':              [0xFF, 0x7F, 0x00, 0xFF],
    'pruned_subsampled':   [0x37, 0x7E, 0xB8, 0xFF],
}

DEVICE_SUFFIX = {
    'ios':  'phone',
    'hl':   'hololens',
    'spot': 'spot',
}


def find_navvis_ref_id(capture: Capture) -> Optional[str]:
    navvis_txt = capture.path / 'navvis_sessions.txt'
    if navvis_txt.exists():
        sessions = read_sequence_list(navvis_txt)
        if sessions:
            return '+'.join(sessions)

    # Check loaded sessions first
    for session_id, session in capture.sessions.items():
        if Session.Device.from_id(session_id) == Session.Device.UNDEFINED:
            meshes_dir = capture.proc_path(session_id) / 'meshes'
            if meshes_dir.exists():
                logger.info('Auto-detected NavVis session: %s', session_id)
                return session_id

    # Fallback: scan sessions directory on disk (works even if sessions not loaded)
    sessions_dir = capture.sessions_path()
    if sessions_dir.exists():
        for d in sorted(sessions_dir.iterdir()):
            if not d.is_dir():
                continue
            if Session.Device.from_id(d.name) == Session.Device.UNDEFINED:
                if (capture.proc_path(d.name) / 'meshes').exists():
                    logger.info('Auto-detected NavVis session from disk: %s', d.name)
                    return d.name

    logger.warning('Could not find NavVis session — mesh loading disabled.')
    return None


def find_mesh_path(capture: Capture, navvis_session_id: str) -> Optional[Path]:
    proc_dir = capture.proc_path(navvis_session_id)
    simplified = proc_dir / 'meshes' / 'mesh_simplified.ply'
    full = proc_dir / 'meshes' / 'mesh.ply'
    if simplified.exists():
        return simplified
    if full.exists():
        return full
    logger.warning('No mesh found for session %s', navvis_session_id)
    return None


def log_mesh(capture: Capture, navvis_session_id: str, target_triangles: int = 300_000, chunk_triangles: int = 75_000) -> None:
    mesh_path = find_mesh_path(capture, navvis_session_id)
    if mesh_path is None:
        return
    logger.info('Loading mesh from %s', mesh_path)
    import open3d as o3d
    mesh = o3d.io.read_triangle_mesh(str(mesh_path))
    # vertex_clustering is O(N) memory vs quadric_decimation which can use 20-30x mesh size
    voxel_size = max(mesh.get_axis_aligned_bounding_box().get_extent()) / 300
    logger.info('  Simplifying with vertex clustering (voxel_size=%.3f)...', voxel_size)
    mesh = mesh.simplify_vertex_clustering(voxel_size=voxel_size)
    verts = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.triangles, dtype=np.uint32)
    has_colors = mesh.has_vertex_colors()
    colors = np.asarray(mesh.vertex_colors, dtype=np.float32) if has_colors else None

    # split into spatial chunks along x-axis to stay within Rerun file size limits
    n_chunks = max(1, int(np.ceil(len(faces) / chunk_triangles)))
    logger.info('  Logging mesh in %d chunks (%d tri each)...', n_chunks, chunk_triangles)

    x_vals = verts[faces[:, 0], 0]
    order = np.argsort(x_vals)
    face_chunks = np.array_split(order, n_chunks)

    for i, chunk_idx in enumerate(face_chunks):
        chunk_faces = faces[chunk_idx]
        used_verts, inverse = np.unique(chunk_faces, return_inverse=True)
        local_verts = verts[used_verts]
        local_faces = inverse.reshape(-1, 3).astype(np.uint32)
        local_colors = (colors[used_verts] * 255).astype(np.uint8) if has_colors else None
        rr.log(f'world/mesh/chunk_{i:03d}', rr.Mesh3D(
            vertex_positions=local_verts,
            triangle_indices=local_faces,
            vertex_colors=local_colors,
        ))
    logger.info('  Mesh logged.')


def log_trajectory(
    entity_path: str,
    translations: np.ndarray,
    quaternions: np.ndarray,
    color: List[int],
    arrow_stride: int = 20,
) -> None:
    if len(translations) == 0:
        return
    rr.log(f'{entity_path}/positions', rr.Points3D(translations, colors=[color] * len(translations), radii=0.15))

    # Split into continuous segments — break where consecutive poses jump more than 2m
    dists = np.linalg.norm(np.diff(translations, axis=0), axis=1)
    split_at = np.where(dists > 2.0)[0] + 1
    segments = np.split(translations, split_at)
    strips = [s for s in segments if len(s) >= 2]
    if strips:
        rr.log(f'{entity_path}/lines', rr.LineStrips3D(strips, colors=[color] * len(strips)))

    origins = translations[::arrow_stride]
    quats_sub = quaternions[::arrow_stride]
    rotations = Rotation.from_quat(quats_sub[:, [1, 2, 3, 0]])  # qw,qx,qy,qz → xyzw
    vectors = rotations.apply([0.3, 0, 0])
    rr.log(f'{entity_path}/orientations', rr.Arrows3D(origins=origins, vectors=vectors, colors=[color] * len(origins)))


def parse_keyframes(keyframes_path: Path) -> List[Tuple[int, str]]:
    keys = []
    with open(keyframes_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split(',', 1)
            if len(parts) != 2:
                continue
            ts = int(parts[0].strip())
            sensor_id = parts[1].strip()
            keys.append((ts, sensor_id))
    return keys


def load_subsession_trajectories(capture: Capture, subsession_ids: List[str]) -> dict:
    traj_by_session = {}
    for sid in subsession_ids:
        traj_path = capture.proc_path(sid) / 'alignment_trajectories.txt'
        if traj_path.exists():
            traj_by_session[sid] = Trajectories.load(traj_path)
        else:
            logger.warning('No alignment_trajectories for subsession %s — skipping', sid)
    return traj_by_session


def resolve_keyframe_positions(
    keys: List[Tuple[int, str]],
    combined_traj: Optional[Trajectories],
    subsession_trajs: dict,
) -> Tuple[np.ndarray, np.ndarray]:
    translations = []
    quaternions = []

    for ts, sensor_id in keys:
        pose = None

        if combined_traj is not None and (ts, sensor_id) in combined_traj:
            pose = combined_traj[ts, sensor_id]
        elif '/' in sensor_id:
            subsession_id, actual_sensor = sensor_id.split('/', 1)
            sub_traj = subsession_trajs.get(subsession_id)
            if sub_traj is not None and (ts, actual_sensor) in sub_traj:
                pose = sub_traj[ts, actual_sensor]

        if pose is None:
            continue

        translations.append(pose.t)
        quaternions.append(pose.qvec)  # [qw, qx, qy, qz]

    if not translations:
        return np.zeros((0, 3)), np.zeros((0, 4))
    return np.array(translations, dtype=np.float32), np.array(quaternions, dtype=np.float32)


def init_rerun(app_id: str, save_path: Path) -> None:
    save_path.parent.mkdir(parents=True, exist_ok=True)
    view_kwargs = dict(origin='/')
    try:
        view_kwargs['background'] = rrb.archetypes.Background(
            kind=rrb.components.BackgroundKind.SolidColor,
            color=[255, 255, 255],
        )
        view_kwargs['line_grid'] = rrb.archetypes.LineGrid3D(visible=False)
    except AttributeError:
        pass  # older rerun versions don't support these kwargs
    blueprint = rrb.Blueprint(rrb.Spatial3DView(**view_kwargs))
    rr.init(app_id)
    rr.save(str(save_path))
    logger.info('Saving recording to %s', save_path)
    rr.log('world', rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
