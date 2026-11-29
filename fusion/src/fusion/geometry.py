"""Pure numpy geometry: poses, depth to points, cropping and voxels."""

from dataclasses import dataclass

import numpy as np

TOP, WRIST, BOTH = 1, 2, 3


@dataclass(frozen=True)
class Intrinsics:
    fx: float
    fy: float
    cx: float
    cy: float


def rpy_matrix(roll: float, pitch: float, yaw: float) -> np.ndarray:
    """URDF convention: R = Rz(yaw) @ Ry(pitch) @ Rx(roll), radians."""
    cr, sr, cp, sp, cy, sy = np.cos(roll), np.sin(roll), np.cos(pitch), np.sin(pitch), np.cos(yaw), np.sin(yaw)
    return np.array([
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ])


def pose(rotation: np.ndarray, translation) -> np.ndarray:
    matrix = np.eye(4)
    matrix[:3, :3], matrix[:3, 3] = rotation, translation
    return matrix


def axis_angle_matrix(axis, angle: float) -> np.ndarray:
    x, y, z = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(angle) * skew + (1 - np.cos(angle)) * skew @ skew


def look_at_pose(position, target, up=(0.0, 0.0, 1.0)) -> np.ndarray:
    """An optical frame at `position` with +Z toward `target` and +Y pointing as far down as it can."""
    forward = np.subtract(target, position).astype(float)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    if np.linalg.norm(right) < 1e-6:  # looking straight up or down: any right will do
        right = np.cross(forward, (1.0, 0.0, 0.0))
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return pose(np.column_stack([right, down, forward]), position)


def deproject(depth_m: np.ndarray, intrinsics: Intrinsics, near: float, far: float, stride: int) -> np.ndarray:
    """Depth image in metres -> (N, 3) optical-frame points between near and far."""
    depth = depth_m[::stride, ::stride]
    rows, cols = np.indices(depth.shape)
    keep = (depth > near) & (depth < far)
    z = depth[keep]
    x = (cols[keep] * stride - intrinsics.cx) * z / intrinsics.fx
    y = (rows[keep] * stride - intrinsics.cy) * z / intrinsics.fy
    return np.column_stack([x, y, z])


def transform(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def crop(points: np.ndarray, low, high) -> np.ndarray:
    return points[np.all((points >= low) & (points <= high), axis=1)]


def voxel_keys(points: np.ndarray, size: float, min_points: int) -> np.ndarray:
    """(K, 3) integer keys of the voxels holding at least min_points points."""
    if len(points) == 0:
        return np.empty((0, 3), dtype=np.int64)
    keys, counts = np.unique(np.floor(points / size).astype(np.int64), axis=0, return_counts=True)
    return keys[counts >= min_points]


def fuse(top_keys: np.ndarray, wrist_keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Every voxel either camera saw, with a label: TOP, WRIST or BOTH."""
    labelled = np.vstack([top_keys, wrist_keys])
    labels = np.concatenate([np.full(len(top_keys), TOP), np.full(len(wrist_keys), WRIST)])
    if len(labelled) == 0:
        return np.empty((0, 3), dtype=np.int64), np.empty(0, dtype=np.int64)
    keys, inverse = np.unique(labelled, axis=0, return_inverse=True)
    merged = np.zeros(len(keys), dtype=np.int64)
    np.bitwise_or.at(merged, inverse.ravel(), labels)
    return keys, merged
