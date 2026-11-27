"""Calibration math: pure functions from taught points to world positions.

World positions are in metres (RUA's frame); page and key offsets are in millimetres.
"""

from dataclasses import dataclass

import numpy as np

MM = 1e-3


def _unit(vector: np.ndarray) -> np.ndarray:
    length = np.linalg.norm(vector)
    if length < 1e-9:
        raise ValueError("Taught points coincide; teach them again further apart")
    return vector / length


def _upward(normal: np.ndarray) -> np.ndarray:
    return normal if normal[2] >= 0 else -normal


@dataclass(frozen=True)
class PageFrame:
    """A page's corner and orthonormal axes in world metres; `normal` points up, away from the paper."""

    origin: np.ndarray
    x_axis: np.ndarray
    y_axis: np.ndarray
    normal: np.ndarray

    def to_world(self, x_mm: float, y_mm: float, height_mm: float = 0.0) -> list[float]:
        offset = x_mm * self.x_axis + y_mm * self.y_axis + height_mm * self.normal
        return (self.origin + MM * offset).tolist()


def paper_plane(origin, x_corner, y_corner) -> PageFrame:
    """Page frame from three touched corners: the origin, one along +x and one along +y.

    Hand-touched corners are never square, so +y is made orthogonal to +x (Gram-Schmidt).
    """
    origin, x_corner, y_corner = (np.asarray(p, dtype=float) for p in (origin, x_corner, y_corner))
    x_axis = _unit(x_corner - origin)
    y_raw = y_corner - origin
    y_axis = _unit(y_raw - (y_raw @ x_axis) * x_axis)
    return PageFrame(origin, x_axis, y_axis, _upward(np.cross(x_axis, y_axis)))


@dataclass(frozen=True)
class KeyMap:
    """World centre of every layout key, the keytop normal, and the teach fit's RMS error in metres.

    `u_step` and `row_step` are the world displacement of one key unit to the right and one row down.
    """

    centres: dict[str, list[float]]
    normal: np.ndarray
    residual_m: float
    u_step: np.ndarray
    row_step: np.ndarray


def key_positions(taught: dict[str, list[float]], layout_centres: dict[str, tuple[float, float]]) -> KeyMap:
    """Every key's world centre from taught keys (4 corners recommended) and the layout's key centres in u.

    A flat keyboard maps layout units to the world by an affine map; least squares over
    more than 3 keys gives a residual that flags a bad teach.
    """
    if len(taught) < 3:
        raise ValueError("Teach at least 3 keys (4 corner keys recommended)")
    unknown = set(taught) - set(layout_centres)
    if unknown:
        raise ValueError(f"Not on the layout: {sorted(unknown)}")
    layout = np.array([[*layout_centres[key], 1.0] for key in taught])
    world = np.array([taught[key] for key in taught], dtype=float)
    if np.linalg.matrix_rank(layout) < 3:
        raise ValueError("Taught keys are collinear; teach keys from different rows")
    affine, *_ = np.linalg.lstsq(layout, world, rcond=None)
    residual = float(np.sqrt(np.mean(np.sum((layout @ affine - world) ** 2, axis=1))))
    centres = {key: (np.array([*u, 1.0]) @ affine).tolist() for key, u in layout_centres.items()}
    normal = _upward(_unit(np.cross(affine[0], affine[1])))
    return KeyMap(centres, normal, residual, affine[0], affine[1])
