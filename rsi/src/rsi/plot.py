"""Draw a strokes file with no model in the loop: the arm as a pen plotter.

For a Quick, Draw! doodle, a round's `strokes.json` drawn again, or the test card. The strokes go through
the same clean-up, drawing, camera crop and ink measure as a round of the loop, so a plot shows what the
arm and the marker do to a known drawing.
"""

import json
import math
from pathlib import Path

from rsi.arm import Arm, render_page
from rsi.console import Console
from rsi.loop import RoundLog
from rsi.page import ink_ratio, rectify
from rsi.strokes import Stroke, clip_strokes, stroke_length
from rsi.tidy import tidy


def load_strokes(path: Path) -> list[Stroke]:
    """A JSON list of strokes, each a list of [x, y] in drawing-area millimetres, +y up."""
    return [[(float(x), float(y)) for x, y in stroke] for stroke in json.loads(path.read_text())]


def _circle(cx: float, cy: float, diameter: float) -> Stroke:
    steps = max(12, round(diameter * math.pi / 2))  # a point about every 2 mm
    return [
        (round(cx + diameter / 2 * math.cos(2 * math.pi * i / steps), 2),
         round(cy + diameter / 2 * math.sin(2 * math.pi * i / steps), 2))
        for i in range(steps + 1)
    ]  # fmt: skip


def make_test_card(width_mm: float, height_mm: float) -> list[Stroke]:
    """One page that shows what this arm and marker can draw, and where on the page.

    Lines of 40, 20, 10, 5 and 2 mm, circles of 20, 10 and 5 mm, a square and a zigzag for sharp corners,
    an upright and a slanted line, and a cross near each corner for position across the page.
    Laid out as fractions of the area, for 140 x 90 mm or anything near it.
    """
    w, h = width_mm, height_mm
    top, middle, low = h - 20, h / 2 + 3, 20
    card: list[Stroke] = []
    x = 0.12 * w
    for length in (40, 20, 10, 5, 2):
        card.append([(x, top), (x + length, top)])
        x += length + 0.05 * w
    card += [_circle(0.16 * w, middle, 20), _circle(0.36 * w, middle, 10), _circle(0.48 * w, middle, 5)]
    left = 0.58 * w
    card.append([(left, middle - 10), (left + 20, middle - 10), (left + 20, middle + 10), (left, middle + 10),
                 (left, middle - 10)])  # fmt: skip
    zig = 0.78 * w
    card.append([(zig + 5 * i, middle - 10 + 20 * (i % 2)) for i in range(5)])
    card.append([(0.3 * w, low - 10), (0.3 * w, low + 10)])
    card.append([(0.45 * w, low - 10), (0.45 * w + 20, low + 10)])
    for cx, cy in ((8, 8), (w - 8, 8), (w - 8, h - 8), (8, h - 8)):
        card += [[(cx - 4, cy), (cx + 4, cy)], [(cx, cy - 4), (cx, cy + 4)]]
    return card


async def plot(strokes: list[Stroke], arm: Arm, console: Console, config: dict, run_dir: Path, clean_up: bool) -> dict:
    """Draw the strokes, photograph the page, and log both like a round of the loop."""
    drawing, loop = config["drawing"], config["loop"]
    longest = max((len(stroke) for stroke in strokes), default=0)
    planned = clip_strokes(strokes, drawing["width_mm"], drawing["height_mm"], len(strokes), longest)
    log = RoundLog(run_dir)
    log.write("strokes_planned.json", planned)
    drawn = tidy(planned, config["tidy"], drawing["corner_split_degrees"]) if clean_up else planned
    log.write("strokes.json", drawn)
    intended = render_page(drawn, config)
    log.write("plan.jpg", intended)
    console.show(f"{len(drawn)} strokes, {round(sum(map(stroke_length, drawn)))} mm of line.")

    if loop["new_sheet_pause"]:
        await console.wait_for_enter("Put a fresh sheet down, then press Enter.")
    arm.new_page()
    async with log.phase("draw"):
        for stroke in drawn:
            await arm.draw_polyline(stroke)
    async with log.phase("photograph"):
        page = await arm.photograph()
    if corners := loop.get("camera_corners"):
        log.write("camera.jpg", page)
        page = rectify(page, corners, drawing["width_mm"], drawing["height_mm"])
    log.write("page.jpg", page)
    ink = ink_ratio(intended, page)
    log.write("ink.json", ink)
    seconds = log.timings["draw"]["seconds"]
    console.show(f"Drawn in {seconds:.0f} s. Ink {ink['ink_ratio']}x the plan's. Page: {run_dir / 'page.jpg'}")
    return {"strokes": len(drawn), "draw_seconds": seconds, "ink_ratio": ink["ink_ratio"]}
