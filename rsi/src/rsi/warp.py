"""Iterative learning control (ILC) in page space: learn and cancel the arm's physical drawing distortion between rounds.

Each round compares the planned ink (`plan.jpg`) against the rectified camera photo (`page.jpg`),
fits a trimmed affine error (shift, scale, rotation/shear), and composes its damped inverse onto
the pre-distortion warp applied to the next round's strokes.
"""

from dataclasses import dataclass

import numpy as np

from rsi.page import ink_mask
from rsi.strokes import PIXELS_PER_MM, Stroke

MAX_MATCH_DIST_MM = 18.0
ICP_ITERATIONS = 8
MAX_SAMPLE_POINTS = 400
PARK_SHADOW_MARGIN_MM = 8.0


@dataclass(frozen=True)
class Warp:
    """2D affine pre-distortion in drawing-area millimetres: p_cmd = matrix @ (p - center) + center + shift."""

    matrix: tuple[tuple[float, float], tuple[float, float]] = ((1.0, 0.0), (0.0, 1.0))
    shift: tuple[float, float] = (0.0, 0.0)

    @classmethod
    def identity(cls) -> "Warp":
        return cls()

    def apply_point(self, x: float, y: float, width_mm: float, height_mm: float) -> tuple[float, float]:
        cx, cy = width_mm / 2.0, height_mm / 2.0
        dx, dy = x - cx, y - cy
        m = self.matrix
        wx = m[0][0] * dx + m[0][1] * dy + cx + self.shift[0]
        wy = m[1][0] * dx + m[1][1] * dy + cy + self.shift[1]
        return (
            round(min(max(wx, 0.0), width_mm), 2),
            round(min(max(wy, 0.0), height_mm), 2),
        )

    def apply_strokes(self, strokes: list[Stroke], width_mm: float, height_mm: float) -> list[Stroke]:
        return [[self.apply_point(x, y, width_mm, height_mm) for x, y in stroke] for stroke in strokes]

    def to_dict(self) -> dict:
        return {"matrix": [list(row) for row in self.matrix], "shift_mm": list(self.shift)}


def _mask_points_mm(jpeg: bytes, width_mm: float, height_mm: float, *, drop_park_corner: bool = False) -> np.ndarray:
    """Ink pixel coordinates in drawing-area millimetres (+y up)."""
    mask = ink_mask(jpeg)
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return np.empty((0, 2), dtype=float)
    x_mm = xs.astype(float) / PIXELS_PER_MM
    y_mm = height_mm - ys.astype(float) / PIXELS_PER_MM
    pts = np.column_stack([x_mm, y_mm])
    if drop_park_corner:
        keep = ~((pts[:, 0] < PARK_SHADOW_MARGIN_MM) & (pts[:, 1] < PARK_SHADOW_MARGIN_MM))
        pts = pts[keep]
    if len(pts) > MAX_SAMPLE_POINTS:
        idx = np.linspace(0, len(pts) - 1, MAX_SAMPLE_POINTS, dtype=int)
        pts = pts[idx]
    return pts


def _fit_affine_icp(
    source: np.ndarray, target: np.ndarray, center: np.ndarray
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Fit `target ≈ M @ (source - center) + center + t` using trimmed ICP.

    Returns (M, t, initial_mean_err_mm, inlier_ratio).
    """
    src = source - center
    tgt = target - center
    mat = np.eye(2)
    shift = np.zeros(2)
    initial_err = float("inf")
    inlier_ratio = 0.0

    for iteration in range(ICP_ITERATIONS):
        warped = src @ mat.T + shift
        dists = np.linalg.norm(warped[:, None, :] - tgt[None, :, :], axis=2)
        nearest = np.argmin(dists, axis=1)
        min_d = dists[np.arange(len(warped)), nearest]
        if iteration == 0:
            initial_err = float(np.mean(min_d))
        inliers = min_d < MAX_MATCH_DIST_MM
        inlier_count = int(np.count_nonzero(inliers))
        inlier_ratio = inlier_count / len(src)
        if inlier_count < 12:
            return np.eye(2), np.zeros(2), initial_err, inlier_ratio
        a = np.column_stack([src[inliers], np.ones(inlier_count)])
        b = tgt[nearest[inliers]]
        # Ridge regularization toward identity keeps the fit well-conditioned even on compact drawings.
        reg = 1e-2 * len(a)
        ata = a.T @ a + np.diag([reg, reg, 1e-6])
        atb = a.T @ b + np.array([[reg, 0.0], [0.0, reg], [0.0, 0.0]])
        sol = np.linalg.solve(ata, atb)
        mat = sol[:2, :].T
        shift = sol[2, :]

    return mat, shift, initial_err, inlier_ratio


def _clamp_warp(mat: np.ndarray, shift: np.ndarray, max_shift_mm: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    """Keep learned compensation within safe physical bounds so it can never blow up or clip panels."""
    u, s, vt = np.linalg.svd(mat)
    s = np.clip(s, 0.80, 1.25)
    clamped_mat = u @ np.diag(s) @ vt
    clamped_shift = np.clip(shift, -max_shift_mm, max_shift_mm)
    return clamped_mat, clamped_shift


def update_warp(
    current: Warp,
    plan_jpeg: bytes,
    page_jpeg: bytes,
    width_mm: float,
    height_mm: float,
    *,
    damping: float = 0.65,
    ink_ratio_value: float | None = None,
) -> tuple[Warp, dict]:
    """Measure plan-vs-paper geometric error and return an updated pre-distortion Warp + metrics."""
    plan_pts = _mask_points_mm(plan_jpeg, width_mm, height_mm)
    page_pts = _mask_points_mm(page_jpeg, width_mm, height_mm, drop_park_corner=True)
    if len(plan_pts) < 12 or len(page_pts) < 12:
        return current, {"updated": False, "reason": "not enough ink pixels", "warp": current.to_dict()}

    center = np.array([width_mm / 2.0, height_mm / 2.0])
    measured_m, measured_t, mean_err_mm, inlier_ratio = _fit_affine_icp(plan_pts, page_pts, center)
    scales = np.linalg.svd(measured_m, compute_uv=False)

    if ink_ratio_value is not None and ink_ratio_value < 0.50:
        return current, {
            "updated": False,
            "reason": "partial ink (too faint to fit geometry)",
            "mean_error_mm": round(mean_err_mm, 2),
            "inlier_ratio": round(inlier_ratio, 3),
        }
    if inlier_ratio < 0.45 or abs(np.linalg.det(measured_m)) < 0.25 or float(scales.min()) < 0.65 or float(scales.max()) > 1.50:
        return current, {
            "updated": False,
            "reason": "degenerate or partial fit",
            "mean_error_mm": round(mean_err_mm, 2),
            "inlier_ratio": round(inlier_ratio, 3),
            "measured_scale": [round(float(scales[0]), 3), round(float(scales[1]), 3)],
        }

    # Invert the measured error (plan -> actual) and damp it so each round converges smoothly.
    inv_m = np.linalg.inv(measured_m)
    inv_t = -inv_m @ measured_t
    step_m = np.eye(2) + damping * (inv_m - np.eye(2))
    step_t = damping * inv_t

    cur_m = np.array(current.matrix)
    cur_t = np.array(current.shift)
    new_m, new_t = _clamp_warp(cur_m @ step_m, cur_m @ step_t + cur_t)
    updated = Warp(
        matrix=((round(float(new_m[0, 0]), 4), round(float(new_m[0, 1]), 4)),
                (round(float(new_m[1, 0]), 4), round(float(new_m[1, 1]), 4))),
        shift=(round(float(new_t[0]), 2), round(float(new_t[1]), 2)),
    )
    metrics = {
        "updated": True,
        "mean_error_mm": round(mean_err_mm, 2),
        "inlier_ratio": round(inlier_ratio, 3),
        "measured_shift_mm": [round(float(measured_t[0]), 2), round(float(measured_t[1]), 2)],
        "measured_scale": [round(float(scales[0]), 3), round(float(scales[1]), 3)],
        "warp": updated.to_dict(),
    }
    return updated, metrics
