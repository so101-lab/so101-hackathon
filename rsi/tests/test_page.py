import io

from PIL import Image

from rsi.arm import render_page
from rsi.config import load_config
from rsi.page import _perspective, ink_ratio, new_ink_pixels, rectify

STROKES = [[(20, 20), (120, 20), (120, 70), (20, 70), (20, 20)], [(40, 45), (100, 45)]]


def test_ink_ratio_is_one_for_the_plan_and_rises_with_blots():
    config = load_config()
    plan = render_page(STROKES, config)
    page = render_page(STROKES, config, with_faults=True)
    assert ink_ratio(plan, plan)["ink_ratio"] == 1
    assert 1.02 < ink_ratio(plan, page)["ink_ratio"] < 1.6


def test_rectify_recovers_the_page_from_a_slanted_camera_frame():
    config = load_config()
    drawing = config["drawing"]
    plan = render_page(STROKES, config)
    page = Image.open(io.BytesIO(plan))
    width, height = page.size
    # The page as a camera off to one side sees it: its corners land on a skewed quadrilateral in a larger frame.
    corners = [(150, 520), (640, 470), (590, 190), (200, 160)]  # bottom-left, bottom-right, top-right, top-left
    page_corners = [(0, height), (width, height), (width, 0), (0, 0)]
    frame = page.transform(
        (800, 600),
        Image.Transform.PERSPECTIVE,
        _perspective(corners, page_corners),
        Image.Resampling.BICUBIC,
        fillcolor="grey",
    )
    buffer = io.BytesIO()
    frame.save(buffer, "JPEG", quality=90)

    flat = rectify(buffer.getvalue(), {"corners_px": corners}, drawing["width_mm"], drawing["height_mm"])
    assert Image.open(io.BytesIO(flat)).size == page.size
    assert 0.9 < ink_ratio(plan, flat)["ink_ratio"] < 1.1
    # The same corners clicked on a frame twice the size still crop the same page.
    doubled = {"corners_px": [(2 * x, 2 * y) for x, y in corners], "image_size": [1600, 1200]}
    again = rectify(buffer.getvalue(), doubled, drawing["width_mm"], drawing["height_mm"])
    assert 0.9 < ink_ratio(plan, again)["ink_ratio"] < 1.1


def test_new_ink_pixels_detects_dark_mark_in_center():
    from PIL import ImageDraw

    blank = Image.new("RGB", (200, 200), "white")
    marked = blank.copy()
    ImageDraw.Draw(marked).line([(80, 100), (120, 100)], fill="black", width=6)
    b1, b2 = io.BytesIO(), io.BytesIO()
    blank.save(b1, "JPEG", quality=90)
    marked.save(b2, "JPEG", quality=90)
    assert new_ink_pixels(b1.getvalue(), b1.getvalue()) == 0
    assert new_ink_pixels(b1.getvalue(), b2.getvalue()) > 100


def test_crop_overlay_draws_polygon_without_changing_frame_size():
    from rsi.page import crop_overlay

    frame = Image.new("RGB", (640, 360), "white")
    buf = io.BytesIO()
    frame.save(buf, "JPEG", quality=90)
    corners = {"corners_px": [[400, 100], [100, 100], [100, 300], [400, 300]], "image_size": [640, 360]}
    overlaid = crop_overlay(buf.getvalue(), corners, panels=3)
    out = Image.open(io.BytesIO(overlaid))
    assert out.size == (640, 360)
