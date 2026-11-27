"""The pen: which one is in the gripper, how wide a line it draws, and what follows from that.

A Sharpie, a fat whiteboard marker and a felt-tip differ in three ways the loop cares about: the width
of the line, how far the tip reaches out of the gripper, and how hard the tip may be pressed. Name the
pen in `[pen]` (or `--pen`), and the renders, the prompts, the stroke clean-up and the pen height follow.

For a pen that is not listed, or to replace a listed width with the real one, plot the test card and run
`rsi pen --measure <run>`: plain image code reads the line width off the page.
"""

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from rsi.page import ink_mask
from rsi.strokes import PIXELS_PER_MM

MEASURED = "calibration/pen.json"
WINDOW_MM = 6  # how far a line or circle may sit from its planned place and still be measured


def rules(line_mm: float) -> dict:
    """What a line this wide can show. Rules of thumb for an arm that wobbles by about half a millimetre."""
    return {
        "line_mm": round(line_mm, 1),
        "min_feature_mm": round(2 * line_mm + 3),  # a smaller closed shape fills in; a shorter stroke is a dot
        "min_gap_mm": round(line_mm + 2),  # lines closer than this, centre to centre, run together
    }


def apply_pen(config: dict, root: Path, name: str | None = None) -> dict:
    """Set everything that depends on the pen, in place. Returns the pen as used.

    The line width is the measured one when `calibration/pen.json` was measured with this pen,
    and the listed one otherwise.
    """
    name = name or config["pen"]["name"]
    measured = root / MEASURED
    found = json.loads(measured.read_text()) if measured.is_file() else {}
    if name not in config["pens"] and found.get("name") != name:
        raise SystemExit(
            f'No pen "{name}" in config.toml, and none measured under that name. Listed: {", ".join(config["pens"])}. '
            f"For any other pen: `rsi plot --test-card --pen felt-tip`, then `rsi pen --measure <run> --pen {name}`."
        )
    pen = {"name": name, "press_mm": 0.0, "source": "listed"} | config["pens"].get(name, {})
    if found.get("name") == name:  # a pen that is not listed is used as measured
        pen |= {"line_mm": found["line_mm"], "source": f"measured, {MEASURED}"}
    pen |= rules(pen["line_mm"])
    pen["longer_mm"] = config["pen"].get("longer_mm", 0.0)
    config["pen"] |= pen
    config["drawing"]["marker_width_mm"] = pen["line_mm"]
    # A gap narrower than the line cannot be seen, so strokes that close are one stroke.
    config["tidy"]["merge_mm"] = max(config["tidy"]["merge_mm"], pen["line_mm"])
    # The mock's faults scale with the pen: a fat tip leaves a fat blot.
    config["fake_marker"] |= {"blot_mm": 2 * pen["line_mm"], "min_feature_mm": pen["min_feature_mm"]}
    return pen


def describe(pen: dict) -> str:
    return (
        f"Pen: {pen['name']}, line {pen['line_mm']} mm ({pen['source']}). "
        f"Smallest feature {pen['min_feature_mm']} mm, lines at least {pen['min_gap_mm']} mm apart."
    )


def _window(mask: np.ndarray, height_mm: float, left: float, right: float, bottom: float, top: float) -> np.ndarray:
    """The part of the page between these drawing-area millimetres (+y up)."""
    rows = slice(max(0, round((height_mm - top) * PIXELS_PER_MM)), round((height_mm - bottom) * PIXELS_PER_MM))
    return mask[rows, max(0, round(left * PIXELS_PER_MM)) : round(right * PIXELS_PER_MM)]


def _width_across(ink: np.ndarray, axis: int) -> float | None:
    """The line's width in mm: the usual count of ink pixels across it. The median ignores blots at the ends."""
    counts = ink.sum(axis=axis)
    counts = counts[counts > 0]
    return round(float(np.median(counts)) / PIXELS_PER_MM, 2) if len(counts) else None


def _has_open_middle(ink: np.ndarray) -> bool:
    """True when the ink closes round some paper: paper that cannot be reached from the window's edge."""
    paper = ~ink
    reached = np.zeros_like(paper)
    reached[0, :], reached[-1, :], reached[:, 0], reached[:, -1] = paper[0, :], paper[-1, :], paper[:, 0], paper[:, -1]
    while True:
        spread = reached.copy()
        spread[1:, :] |= reached[:-1, :]
        spread[:-1, :] |= reached[1:, :]
        spread[:, 1:] |= reached[:, :-1]
        spread[:, :-1] |= reached[:, 1:]
        spread &= paper
        if (spread == reached).all():
            break
        reached = spread
    return int((paper & ~reached).sum()) >= PIXELS_PER_MM**2  # at least a square millimetre of paper inside


def measure(page_jpeg: bytes, width_mm: float, height_mm: float) -> dict:
    """Read the pen off a plotted test card (`plot.make_test_card`): line width both ways, and which circles stay open.

    The page must be the drawing area at the plan render's size, as `rsi plot` saves it once the camera is
    cropped. Each line and circle is looked for within `WINDOW_MM` of where it was planned.
    """
    size = Image.open(io.BytesIO(page_jpeg)).size
    expected = (round(width_mm * PIXELS_PER_MM), round(height_mm * PIXELS_PER_MM))
    if size != expected:
        raise SystemExit(
            f"The page is {size[0]} x {size[1]} px, not the drawing area's {expected[0]} x {expected[1]}. "
            "Crop the camera to the page first (`rsi corners`), then plot the test card again."
        )
    mask = ink_mask(page_jpeg)
    w, h, m = width_mm, height_mm, WINDOW_MM
    middle = h / 2 + 3
    # The 40 mm line runs left to right, the upright line bottom to top (see make_test_card).
    sideways = _width_across(_window(mask, h, 0.12 * w + 4, 0.12 * w + 36, h - 20 - m, h - 20 + m), axis=0)
    upright = _width_across(_window(mask, h, 0.3 * w - m, 0.3 * w + m, 14, 26), axis=1)
    widths = [value for value in (sideways, upright) if value]
    if not widths:
        raise SystemExit("No ink where the test card's lines should be. Is this a plotted test card?")
    circles = {}
    for diameter, cx in ((20, 0.16 * w), (10, 0.36 * w), (5, 0.48 * w)):
        reach = diameter / 2 + m
        circles[diameter] = _has_open_middle(_window(mask, h, cx - reach, cx + reach, middle - reach, middle + reach))
    return {
        "line_mm": round(sum(widths) / len(widths), 1),
        "line_left_to_right_mm": sideways,
        "line_bottom_to_top_mm": upright,
        "circles_open": {f"{diameter} mm": is_open for diameter, is_open in circles.items()},
    }


def report(found: dict) -> str:
    lines = [f"Line width: {found['line_mm']} mm."]
    sideways, upright = found["line_left_to_right_mm"], found["line_bottom_to_top_mm"]
    if sideways and upright and max(sideways, upright) > 1.5 * min(sideways, upright):
        lines.append(
            f"It is {sideways} mm on a left-to-right stroke and {upright} mm on an upright one: "
            "a chisel tip, or a tilted pen. The drawing will look heavier one way."
        )
    stay_open = [size for size, is_open in found["circles_open"].items() if is_open]
    closed = [size for size, is_open in found["circles_open"].items() if not is_open]
    if stay_open:
        lines.append(f"Circles with an open middle: {', '.join(stay_open)}.")
    if closed:
        lines.append(f"Filled in, or not joined up: {', '.join(closed)}.")
    return "\n".join(lines)
