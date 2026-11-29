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


def taught_page_size_mm(page: dict[str, list[float]]) -> tuple[float, float]:
    """Width (+x) and height (+y) in millimetres spanned by the three taught page corners."""
    origin = np.asarray(page["origin"], dtype=float)
    x_corner = np.asarray(page["x_corner"], dtype=float)
    y_corner = np.asarray(page["y_corner"], dtype=float)
    return (
        float(np.linalg.norm(x_corner - origin) * 1000.0),
        float(np.linalg.norm(y_corner - origin) * 1000.0),
    )


def fit_plane_z(
    samples: list[tuple[float, float, float]],
    corners: dict[str, list[float]],
    *,
    max_tilt_mm: float = 4.0,
) -> dict[str, list[float]]:
    """Fit a tilted Z plane `z(x, y) = a*x + b*y + c` to probed world points, clamping outlier tilt."""
    if not samples:
        raise ValueError("Need at least one Z contact sample")
    zs = np.array([z for _, _, z in samples], dtype=float)
    median_z = float(np.median(zs))
    max_tilt_m = max_tilt_mm * MM
    if len(samples) < 3:
        return {k: [p[0], p[1], median_z] for k, p in corners.items()}
    # Clamp outlier probe samples before fitting so one bad touch cannot create a steep Z cliff.
    clamped_zs = np.clip(zs, median_z - max_tilt_m, median_z + max_tilt_m)
    design = np.array([[x, y, 1.0] for x, y, _ in samples], dtype=float)
    if np.linalg.matrix_rank(design) < 3:
        return {k: [p[0], p[1], median_z] for k, p in corners.items()}
    coeffs, *_ = np.linalg.lstsq(design, clamped_zs, rcond=None)
    return {
        k: [
            p[0],
            p[1],
            float(np.clip(coeffs[0] * p[0] + coeffs[1] * p[1] + coeffs[2], median_z - max_tilt_m, median_z + max_tilt_m)),
        ]
        for k, p in corners.items()
    }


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
