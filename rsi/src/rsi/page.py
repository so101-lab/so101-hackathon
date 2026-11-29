"""The page as plain image processing: crop the camera frame to the drawing area, and measure the ink.

No model call here. The scorer and the critic get the cropped page, the same size as the plan render.
"""

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from rsi.strokes import PIXELS_PER_MM

CORNER_ORDER = ("bottom-left", "bottom-right", "top-right", "top-left")  # of the drawing area, +y up
INK_DARKNESS = 0.6  # ink is darker than this share of the paper around it
PAPER_NEIGHBOURHOOD_MM = 15  # wider than any blot, so a blot cannot pass for dark paper


def load_corners(path: Path) -> dict | None:
    """The drawing area's corners in camera pixels, as `scripts/page_corners.html` writes them."""
    if not path.is_file():
        return None
    corners = json.loads(path.read_text())
    if len(corners["corners_px"]) != 4:
        raise ValueError(f"{path}: need 4 corners in the order {', '.join(CORNER_ORDER)}")
    return corners


def _perspective(target: list[tuple[float, float]], source: list[tuple[float, float]]) -> list[float]:
    """Pillow's 8 coefficients: where each output pixel (target) comes from in the camera frame (source)."""
    rows, values = [], []
    for (x, y), (u, v) in zip(target, source):
        rows += [[x, y, 1, 0, 0, 0, -x * u, -y * u], [0, 0, 0, x, y, 1, -x * v, -y * v]]
        values += [u, v]
    return np.linalg.solve(np.array(rows, dtype=float), np.array(values, dtype=float)).tolist()


def rectify(camera_jpeg: bytes, corners: dict, width_mm: float, height_mm: float) -> bytes:
    """The drawing area seen straight on, at the plan render's size."""
    frame = Image.open(io.BytesIO(camera_jpeg)).convert("RGB")
    # Corners clicked on a frame of another size still apply: the camera did not move, only its resolution.
    clicked_width, clicked_height = corners.get("image_size", frame.size)
    scale_x, scale_y = frame.width / clicked_width, frame.height / clicked_height
    source = [(x * scale_x, y * scale_y) for x, y in corners["corners_px"]]
    width, height = round(width_mm * PIXELS_PER_MM), round(height_mm * PIXELS_PER_MM)
    target = [(0, height), (width, height), (width, 0), (0, 0)]  # image y runs down, the page's +y runs up
    page = frame.transform(
        (width, height), Image.Transform.PERSPECTIVE, _perspective(target, source), Image.Resampling.BICUBIC
    )
    buffer = io.BytesIO()
    page.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def crop_overlay(camera_jpeg: bytes, corners: dict, panels: int = 1) -> bytes:
    """Draw the configured camera crop polygon (and optional panel dividers) onto the camera frame for debugging."""
    frame = Image.open(io.BytesIO(camera_jpeg)).convert("RGB")
    clicked_width, clicked_height = corners.get("image_size", frame.size)
    scale_x, scale_y = frame.width / clicked_width, frame.height / clicked_height
    pts = [(x * scale_x, y * scale_y) for x, y in corners["corners_px"]]
    draw = ImageDraw.Draw(frame)
    draw.polygon(pts, outline=(0, 220, 120), width=3)
    if panels > 1:
        bl, br, tr, tl = pts
        for i in range(1, panels):
            frac = i / panels
            bot = (bl[0] + frac * (br[0] - bl[0]), bl[1] + frac * (br[1] - bl[1]))
            top = (tl[0] + frac * (tr[0] - tl[0]), tl[1] + frac * (tr[1] - tl[1]))
            draw.line([bot, top], fill=(255, 180, 50), width=2)
    buffer = io.BytesIO()
    frame.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def ink_mask(jpeg: bytes) -> np.ndarray:
    """True where there is ink. Each pixel is compared with the paper around it, so shadows are not ink.

    Each pixel's darkest colour channel is used, so a red, green or blue marker counts as ink like a black one.
    """
    grey = Image.fromarray(np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).min(axis=2))
    size = round(PAPER_NEIGHBOURHOOD_MM * PIXELS_PER_MM) | 1  # the filter needs an odd size
    paper = grey.filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.GaussianBlur(size / 4))
    return np.asarray(grey, dtype=float) < INK_DARKNESS * np.asarray(paper, dtype=float)


def new_ink_pixels(
    before_jpeg: bytes,
    after_jpeg: bytes,
    *,
    margin_frac: float = 0.2,
    drop: int = 65,
    min_paper: int = 135,
    max_ink: int = 85,
) -> int:
    """Count pixels in the central region that turned from bright paper into genuine dark ink (ignoring grey shadows)."""
    before = np.asarray(Image.open(io.BytesIO(before_jpeg)).convert("RGB")).min(axis=2).astype(np.int16)
    after = np.asarray(Image.open(io.BytesIO(after_jpeg)).convert("RGB")).min(axis=2).astype(np.int16)
    height, width = before.shape
    my, mx = int(height * margin_frac), int(width * margin_frac)
    b_roi = before[my : height - my, mx : width - mx]
    a_roi = after[my : height - my, mx : width - mx]
    fresh = (b_roi > min_paper) & (a_roi < max_ink) & ((b_roi - a_roi) > drop)
    return int(np.count_nonzero(fresh))


def ink_ratio(plan_jpeg: bytes, page_jpeg: bytes) -> dict:
    """Ink on the page as a multiple of the ink the plan asked for.

    1.0 is the plan's ink exactly. Blots and wobble add ink; gaps and missing strokes remove it.
    It compares areas, not positions, so a few millimetres of camera or page misalignment do not move it.
    A real marker narrower or wider than `marker_width_mm` shifts every round by the same factor:
    compare rounds with each other, not with 1.0.
    """
    plan, page = ink_mask(plan_jpeg), ink_mask(page_jpeg)
    planned = float(plan.mean())
    return {
        "ink_ratio": round(float(page.mean()) / planned, 3) if planned else None,
        "plan_ink_share": round(planned, 5),
        "page_ink_share": round(float(page.mean()), 5),
    }
