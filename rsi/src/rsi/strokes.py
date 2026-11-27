"""Stroke geometry in drawing-area millimetres: validation, path shaping and rendering."""

import io
import itertools
import math
import random

from PIL import Image, ImageDraw

type Point = tuple[float, float]
type Stroke = list[Point]

PIXELS_PER_MM = 3


def clip_strokes(
    strokes: list[Stroke], width_mm: float, height_mm: float, max_strokes: int, max_points: int
) -> list[Stroke]:
    """Model output becomes motion: keep every point inside the drawing area and cap the counts."""
    clipped = []
    for stroke in strokes[:max_strokes]:
        points = [
            (min(max(x, 0.0), width_mm), min(max(y, 0.0), height_mm))
            for x, y in stroke[:max_points]
            if math.isfinite(x) and math.isfinite(y)
        ]
        if len(points) >= 2:
            clipped.append(points)
    return clipped


def densify(stroke: Stroke, spacing_mm: float) -> Stroke:
    """Add points so no gap exceeds `spacing_mm`: RUA moves in joint space between waypoints, not straight lines."""
    dense = [stroke[0]]
    for (x0, y0), (x1, y1) in itertools.pairwise(stroke):
        steps = max(1, math.ceil(math.dist((x0, y0), (x1, y1)) / spacing_mm))
        dense += [(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps) for i in range(1, steps + 1)]
    return dense


def _turn_degrees(a: Point, b: Point, c: Point) -> float:
    heading_in = math.atan2(b[1] - a[1], b[0] - a[0])
    heading_out = math.atan2(c[1] - b[1], c[0] - b[0])
    return abs(math.degrees((heading_out - heading_in + math.pi) % (2 * math.pi) - math.pi))


def split_at_corners(stroke: Stroke, max_turn_degrees: float) -> list[Stroke]:
    """Pieces that each turn gently; RUA needs a separate step to stop at a sharp corner."""
    pieces, current = [], [stroke[0]]
    for previous, point, following in zip(stroke, stroke[1:], stroke[2:]):
        current.append(point)
        if _turn_degrees(previous, point, following) > max_turn_degrees:
            pieces.append(current)
            current = [point]
    current.append(stroke[-1])
    return [*pieces, current]


type Blot = tuple[Point, float]


def stroke_length(stroke: Stroke) -> float:
    return sum(math.dist(a, b) for a, b in itertools.pairwise(stroke))


def marker_faults(
    strokes: list[Stroke], corner_degrees: float, blot_mm: float, min_feature_mm: float, wobble_mm: float, seed: int
) -> tuple[list[Stroke], list[Blot]]:
    """What a felt-tip on a cheap arm puts down, for pages the sim cannot photograph.

    The pen blots wherever it stops (stroke ends and corner stops), a stroke shorter than
    `min_feature_mm` comes out as one dot, and lines wobble. Fewer, longer, smoother strokes
    therefore draw cleaner, which is what the critique has to discover.
    """
    rng = random.Random(seed)
    lines: list[Stroke] = []
    blots: list[Blot] = []
    for stroke in strokes:
        if stroke_length(stroke) < min_feature_mm:
            centre = (sum(x for x, _ in stroke) / len(stroke), sum(y for _, y in stroke) / len(stroke))
            blots.append((centre, min_feature_mm / 2))
            continue
        pieces = split_at_corners(stroke, corner_degrees)
        stops = [stroke[0], *(piece[-1] for piece in pieces)]
        blots += [(stop, blot_mm / 2) for stop in stops]
        drift_x = drift_y = 0.0
        wobbly = []
        for x, y in densify(stroke, 2.0):
            # Smoothed noise: a servo wobbles over centimetres, not per point.
            drift_x = 0.7 * drift_x + rng.gauss(0, wobble_mm)
            drift_y = 0.7 * drift_y + rng.gauss(0, wobble_mm)
            wobbly.append((x + drift_x, y + drift_y))
        lines.append(wobbly)
    return lines, blots


def render(strokes: list[Stroke], width_mm: float, height_mm: float, line_mm: float, blots: list[Blot] = ()) -> bytes:
    """A JPEG of the strokes in black on white, +y up, as the overhead camera would see the page."""
    size = (round(width_mm * PIXELS_PER_MM), round(height_mm * PIXELS_PER_MM))
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)

    def pixel(x: float, y: float) -> tuple[float, float]:
        return x * PIXELS_PER_MM, (height_mm - y) * PIXELS_PER_MM

    for stroke in strokes:
        draw.line(
            [pixel(x, y) for x, y in stroke], fill="black", width=max(1, round(line_mm * PIXELS_PER_MM)), joint="curve"
        )
    for (x, y), radius_mm in blots:
        draw.circle(pixel(x, y), radius_mm * PIXELS_PER_MM, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()
