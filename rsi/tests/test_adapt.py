import io
from types import SimpleNamespace

from PIL import Image, ImageDraw

from rsi.adapt import adapt_arm, crop_panel, panel_bounds, stray_ink_share
from rsi.arm import render_page
from rsi.config import load_config


def test_panel_bounds_splits_sheet_into_equal_panels():
    bounds = [panel_bounds(i, 3, 130.0, gutter_mm=4.0) for i in (1, 2, 3)]
    widths = [w for _, w in bounds]
    assert widths == [40.67, 40.67, 40.67]
    assert bounds[0][0] == 0.0
    assert bounds[1][0] > bounds[0][0] + widths[0]
    assert bounds[2][0] + widths[2] <= 130.05


def test_crop_panel_extracts_exact_panel_dimensions():
    cfg = load_config()
    cfg["drawing"]["width_mm"] = 130
    cfg["drawing"]["height_mm"] = 75
    sheet = render_page([[(10, 10), (120, 65)]], cfg)
    x0, pw = panel_bounds(2, 3, 130.0, gutter_mm=4.0)
    cropped = crop_panel(sheet, x0, pw, 75.0)
    img = Image.open(io.BytesIO(cropped))
    assert img.size == (round(pw * 3), round(75 * 3))


def test_stray_ink_and_adapt_arm_compensate_z_lift_and_speed():
    cfg = load_config()
    cfg["drawing"]["width_mm"] = 40
    cfg["drawing"]["height_mm"] = 75
    plan = render_page([[(10, 40), (30, 40)]], cfg)
    assert stray_ink_share(plan, plan) == 0.0

    # Add a stray drag line far from the planned stroke.
    img = Image.open(io.BytesIO(plan)).convert("RGB")
    ImageDraw.Draw(img).line([(10, 10), (110, 10)], fill="black", width=10)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    page_with_stray = buf.getvalue()
    assert stray_ink_share(plan, page_with_stray) > 0.012

    arm = SimpleNamespace(pen_longer_mm=0.0, drawing={"lift_mm": 12.0}, max_joint_speed=0.5)
    result = adapt_arm(arm, plan, page_with_stray, {"ink_ratio": 2.2}, {"mean_error_mm": 4.8})
    assert arm.pen_longer_mm == 1.2
    assert arm.drawing["lift_mm"] == 14.0
    assert arm.max_joint_speed == 0.42
    assert len(result["notes"]) == 3

    # Moderate excess pressure (1.5x ink) raises pen by +0.7 mm.
    arm_heavy = SimpleNamespace(pen_longer_mm=0.0, drawing={"lift_mm": 14.0}, max_joint_speed=0.5)
    adapt_arm(arm_heavy, plan, plan, {"ink_ratio": 1.5}, {"mean_error_mm": 1.0})
    assert arm_heavy.pen_longer_mm == 0.7

    # Faint ink lowers pen Z (-1.0 mm), and near-zero ink (0.05x) still lowers cautiously even after a stall.
    arm_faint = SimpleNamespace(pen_longer_mm=0.0, round_stalls=0, drawing={"lift_mm": 14.0}, max_joint_speed=0.5)
    adapt_arm(arm_faint, plan, plan, {"ink_ratio": 0.2}, {"mean_error_mm": 1.0})
    assert arm_faint.pen_longer_mm == -1.0

    arm_air = SimpleNamespace(pen_longer_mm=1.5, round_stalls=1, drawing={"lift_mm": 14.0}, max_joint_speed=0.5)
    adapt_arm(arm_air, plan, plan, {"ink_ratio": 0.05}, {"mean_error_mm": 1.0})
    assert arm_air.pen_longer_mm == 0.9
