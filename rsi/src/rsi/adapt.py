"""Physical self-correction between rounds: adapt pen Z, travel lift, and joint speed from actual drawing failures.

Works alongside `warp.py` (which learns the 2D XY kinematic distortion). Each round measures:
- ink ratio (too faint -> lower Z; too heavy/blotted -> raise Z),
- stray ink outside the dilated plan (travel drags -> raise lift_mm),
- geometric tracking error (wobble/overshoot -> reduce max_joint_speed).
"""

import io

import numpy as np
from PIL import Image, ImageFilter

from rsi.page import ink_mask
from rsi.strokes import PIXELS_PER_MM

MAX_Z_SHIFT_MM = 8.0
MAX_LIFT_MM = 18.0
MIN_JOINT_SPEED = 0.30


def panel_bounds(round_number: int, total_rounds: int, full_width_mm: float, gutter_mm: float = 3.0) -> tuple[float, float]:
    """Return (x_offset_mm, panel_width_mm) for round `round_number` (1-indexed) in an N-panel horizontal strip."""
    if total_rounds <= 1:
        return 0.0, full_width_mm
    panel_width = (full_width_mm - gutter_mm * (total_rounds - 1)) / total_rounds
    x_offset = (round_number - 1) * (panel_width + gutter_mm)
    return round(x_offset, 2), round(panel_width, 2)


def crop_panel(sheet_jpeg: bytes, x_offset_mm: float, panel_width_mm: float, full_height_mm: float) -> bytes:
    """Crop a single round's panel from the rectified full-sheet JPEG so it matches the panel's plan.jpg size."""
    sheet = Image.open(io.BytesIO(sheet_jpeg)).convert("RGB")
    target_w = round(panel_width_mm * PIXELS_PER_MM)
    target_h = round(full_height_mm * PIXELS_PER_MM)
    x0 = max(0, min(sheet.width - target_w, round(x_offset_mm * PIXELS_PER_MM)))
    panel = sheet.crop((x0, 0, x0 + target_w, min(sheet.height, target_h)))
    if panel.size != (target_w, target_h):
        panel = panel.resize((target_w, target_h), Image.Resampling.BICUBIC)
    buf = io.BytesIO()
    panel.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def stray_ink_share(plan_jpeg: bytes, page_jpeg: bytes, *, margin_mm: float = 5.0) -> float:
    """Share of page pixels that have ink more than `margin_mm` away from any planned stroke (drag lines / blots)."""
    plan = ink_mask(plan_jpeg)
    page = ink_mask(page_jpeg)
    if plan.shape != page.shape:
        return 0.0
    size = max(3, round(margin_mm * 2 * PIXELS_PER_MM) | 1)
    dilated = np.asarray(Image.fromarray(plan.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(size))) > 0
    stray = page & ~dilated
    return round(float(stray.mean()), 5)


def adapt_arm(arm, plan_jpeg: bytes, page_jpeg: bytes, ink: dict, warp_metrics: dict | None) -> dict:
    """Adjust pen height (Z), travel lift, and joint speed on `arm` based on this round's measured physical failures."""
    stray = stray_ink_share(plan_jpeg, page_jpeg)
    ratio = ink.get("ink_ratio")
    mean_err = (warp_metrics or {}).get("mean_error_mm")
    notes: list[str] = []
    changes: dict[str, float] = {}

    if hasattr(arm, "pen_longer_mm") and ratio is not None:
        dz = 0.0
        stalls = getattr(arm, "round_stalls", 0)
        if ratio > 1.85:
            dz = 1.2
            notes.append(f"heavy ink/blotting ({ratio:.2f}x) -> raise pen {dz:+.1f} mm")
        elif ratio > 1.38 or (stalls >= 1 and ratio > 1.05) or (stray > 0.03 and ratio > 1.15):
            dz = 0.7
            notes.append(f"excess pen pressure ({ratio:.2f}x ink) -> raise pen {dz:+.1f} mm")
        elif ratio < 0.15:
            dz = -1.2 if stalls == 0 else -0.6
            notes.append(f"almost no ink ({ratio:.2f}x) -> lower pen {dz:+.1f} mm")
        elif ratio < 0.45:
            dz = -1.0 if stalls == 0 else -0.4
            notes.append(f"faint/missing ink ({ratio:.2f}x) -> lower pen {dz:+.1f} mm")
        elif ratio < 0.72 and stalls == 0:
            dz = -0.5
            notes.append(f"light ink ({ratio:.2f}x) -> lower pen {dz:+.1f} mm")
        if dz != 0.0:
            new_z = round(max(-MAX_Z_SHIFT_MM, min(MAX_Z_SHIFT_MM, arm.pen_longer_mm + dz)), 2)
            changes["pen_longer_mm"] = new_z
            arm.pen_longer_mm = new_z

    if hasattr(arm, "drawing") and stray > 0.012:
        new_lift = min(MAX_LIFT_MM, float(arm.drawing["lift_mm"]) + 2.0)
        if new_lift > arm.drawing["lift_mm"]:
            arm.drawing["lift_mm"] = new_lift
            changes["lift_mm"] = new_lift
            notes.append(f"stray drag ink ({stray * 100:.1f}%) -> raise lift to {new_lift:.0f} mm")

    if hasattr(arm, "max_joint_speed") and mean_err is not None and mean_err > 3.5:
        new_speed = round(max(MIN_JOINT_SPEED, arm.max_joint_speed - 0.08), 2)
        if new_speed < arm.max_joint_speed:
            arm.max_joint_speed = new_speed
            changes["max_joint_speed"] = new_speed
            notes.append(f"shape tracking error ({mean_err:.1f} mm) -> slow joints to {new_speed:.2f} rad/s")

    return {
        "ink_ratio": ratio,
        "stray_ink_share": stray,
        "mean_error_mm": mean_err,
        "changes": changes,
        "notes": notes,
    }
