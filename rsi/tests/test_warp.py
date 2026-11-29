import io

import numpy as np
from PIL import Image

from rsi.arm import render_page
from rsi.config import load_config
from rsi.warp import Warp, update_warp

STAR = [[(65.0, 65.0), (81.0, 15.0), (38.0, 46.0), (92.0, 46.0), (48.0, 15.0), (65.0, 65.0)]]


def _distorted_arm(strokes, width_mm, height_mm):
    """Simulate a real arm that shifts (+6, -5) mm and squishes to (0.82, 0.85) scale."""
    cx, cy = width_mm / 2.0, height_mm / 2.0
    out = []
    for stroke in strokes:
        out.append([(0.82 * (x - cx) + cx + 6.0, 0.85 * (y - cy) + cy - 5.0) for x, y in stroke])
    return out


def test_warp_learns_to_cancel_shift_and_squish_across_rounds():
    config = load_config()
    config["drawing"]["width_mm"] = 130
    config["drawing"]["height_mm"] = 75
    w, h = 130.0, 75.0
    plan_jpeg = render_page(STAR, config)

    warp = Warp.identity()
    errors = []
    for _ in range(3):
        commanded = warp.apply_strokes(STAR, w, h)
        actual = _distorted_arm(commanded, w, h)
        page_jpeg = render_page(actual, config)
        warp, metrics = update_warp(warp, plan_jpeg, page_jpeg, w, h)
        assert metrics["updated"] is True
        errors.append(metrics["mean_error_mm"])

    assert errors[0] > 2.5
    assert errors[1] < errors[0] * 0.6
    assert errors[2] < 1.2


def test_warp_skips_update_on_faint_or_partial_ink():
    config = load_config()
    config["drawing"]["width_mm"] = 130
    config["drawing"]["height_mm"] = 75
    plan_jpeg = render_page(STAR, config)
    warp = Warp.identity()

    unchanged, metrics = update_warp(warp, plan_jpeg, plan_jpeg, 130.0, 75.0, ink_ratio_value=0.35)
    assert unchanged == warp
    assert metrics["updated"] is False
    assert "partial ink" in metrics["reason"]
