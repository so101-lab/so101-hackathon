"""A picture turned into pen strokes, in plain code: the second planner.

The first planner has a model write stroke coordinates. Here a picture model draws line art and code
traces it, the way pen-plotter tools do with a centre-line trace: find the ink, thin every line to one
pixel, walk the thinned lines into paths, and simplify them. Any picture works, from a model or a file.

The arm takes 7 to 19 s per stroke (sim), so only the longest `max_strokes` paths are kept.
"""

import io
import math

import numpy as np
from PIL import Image

from rsi.strokes import Stroke, stroke_length
from rsi.tidy import merge

PIXELS_PER_MM = 4  # the trace works on a finer grid than the page renders
SPUR_MM = 2.0  # a side branch shorter than this is a thinning artefact, not a line
DOT_MM = 1.5  # a blob with no length (an eye, a full stop) is drawn as a stroke this long
MOST_PATHS = 400  # a busier picture than this is cut to its longest paths before they are joined
NEIGHBOURS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]  # clockwise from above


def ink(picture: bytes) -> np.ndarray:
    """True where the picture is ink: darker than midway between its paper and its darkest lines."""
    image = Image.open(io.BytesIO(picture))
    if image.mode in ("RGBA", "LA", "P"):  # a transparent background is paper
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    grey = np.asarray(image.convert("L"), dtype=float)
    dark, light = np.percentile(grey, 1), np.percentile(grey, 99)
    mask = grey < (dark + light) / 2 if light - dark > 30 else np.zeros(grey.shape, dtype=bool)
    return ~mask if mask.mean() > 0.5 else mask  # white lines on black: the lines are still the ink


def thin(mask: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning: peel each line from both sides until it is one pixel wide."""
    image = np.pad(mask, 1)
    while True:
        removed = False
        for step in (0, 1):
            p2, p3, p4 = image[:-2, 1:-1], image[:-2, 2:], image[1:-1, 2:]
            p5, p6, p7 = image[2:, 2:], image[2:, 1:-1], image[2:, :-2]
            p8, p9 = image[1:-1, :-2], image[:-2, :-2]
            ring = [p2, p3, p4, p5, p6, p7, p8, p9, p2]
            neighbours = sum(p.astype(np.uint8) for p in ring[:8])
            crossings = sum((~ring[i] & ring[i + 1]).astype(np.uint8) for i in range(8))
            if step == 0:
                sides = ~(p2 & p4 & p6) & ~(p4 & p6 & p8)
            else:
                sides = ~(p2 & p4 & p8) & ~(p2 & p6 & p8)
            peel = image[1:-1, 1:-1] & (neighbours >= 2) & (neighbours <= 6) & (crossings == 1) & sides
            if peel.any():
                image[1:-1, 1:-1] &= ~peel
                removed = True
        if not removed:
            return image[1:-1, 1:-1]


def _links(skeleton: np.ndarray) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Each skeleton pixel's neighbours. A diagonal step is dropped when a square step reaches the same place,
    so a staircase corner is one path and not a false junction."""
    pixels = set(zip(*np.nonzero(skeleton)))
    links = {}
    for row, col in pixels:
        near = [(row + dr, col + dc) for dr, dc in NEIGHBOURS if (row + dr, col + dc) in pixels]
        square = [p for p in near if p[0] == row or p[1] == col]
        links[(row, col)] = square + [
            p for p in near if p[0] != row and p[1] != col and (p[0], col) not in pixels and (row, p[1]) not in pixels
        ]
    return links


def paths(skeleton: np.ndarray) -> list[tuple[list[tuple[int, int]], bool]]:
    """The skeleton as pixel paths, each from one end or junction to the next, with how many lines meet
    at its two ends: 1 is an open end, 3 or more a junction, 2 a closed loop, 0 a lone pixel."""
    links = _links(skeleton)
    nodes = {p for p, near in links.items() if len(near) != 2}
    walked: set[frozenset] = set()
    found = []

    def walk(start, step):
        path = [start, step]
        walked.add(frozenset((start, step)))
        while path[-1] not in nodes:
            onward = [p for p in links[path[-1]] if p != path[-2]]
            if not onward or frozenset((path[-1], onward[0])) in walked:
                break
            walked.add(frozenset((path[-1], onward[0])))
            path.append(onward[0])
        return path

    for node in nodes:
        if not links[node]:  # a lone pixel: a dot
            found.append(([node], (0, 0)))
        for step in links[node]:
            if frozenset((node, step)) not in walked:
                path = walk(node, step)
                found.append((path, (len(links[path[0]]), len(links[path[-1]]))))
    for pixel in links:  # what is left has no ends: closed loops
        if pixel not in nodes and all(frozenset((pixel, p)) not in walked for p in links[pixel]):
            loop = walk(pixel, links[pixel][0])
            found.append(([*loop, pixel] if loop[-1] != pixel else loop, (2, 2)))
    return found


def _simplify(stroke: Stroke, tolerance: float) -> Stroke:
    """Ramer-Douglas-Peucker: drop points within `tolerance` of the line through their neighbours."""
    if len(stroke) < 3:
        return stroke
    (ax, ay), (bx, by) = stroke[0], stroke[-1]
    span = math.dist(stroke[0], stroke[-1])
    offsets = [
        abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / span if span else math.dist((px, py), (ax, ay))
        for px, py in stroke[1:-1]
    ]
    worst = max(range(len(offsets)), key=offsets.__getitem__)
    if offsets[worst] <= tolerance:
        return [stroke[0], stroke[-1]]
    return _simplify(stroke[: worst + 2], tolerance)[:-1] + _simplify(stroke[worst + 1 :], tolerance)


def trace(
    picture: bytes, width_mm: float, height_mm: float, line_mm: float, max_strokes: int, margin_mm: float = 6.0
) -> tuple[list[Stroke], dict]:
    """The picture's lines as strokes fitted to the drawing area (mm, +y up), longest first, and what was left out."""
    mask = ink(picture)
    rows, cols = np.nonzero(mask)
    if not len(rows):
        return [], {"paths": 0, "kept": 0, "left_out": 0, "left_out_mm": 0}
    mask = mask[rows.min() : rows.max() + 1, cols.min() : cols.max() + 1]
    # Fit the ink to the area inside the margin, on the working grid, before thinning.
    scale = min((width_mm - 2 * margin_mm) / mask.shape[1], (height_mm - 2 * margin_mm) / mask.shape[0])
    size = (max(2, round(mask.shape[1] * scale * PIXELS_PER_MM)), max(2, round(mask.shape[0] * scale * PIXELS_PER_MM)))
    fitted = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize(size, Image.Resampling.LANCZOS)) > 127
    x0 = (width_mm - size[0] / PIXELS_PER_MM) / 2
    y0 = (height_mm - size[1] / PIXELS_PER_MM) / 2

    def to_mm(pixel: tuple[int, int]) -> tuple[float, float]:
        row, col = pixel
        return (round(x0 + (col + 0.5) / PIXELS_PER_MM, 2), round(height_mm - y0 - (row + 0.5) / PIXELS_PER_MM, 2))

    strokes = []
    for path, ends in paths(thin(fitted)):
        stroke = [to_mm(pixel) for pixel in path]
        length = stroke_length(stroke)
        at_junction = max(ends) >= 3
        if at_junction and min(ends) == 1 and length < max(SPUR_MM, line_mm):
            continue  # a short side branch: thinning leaves these on thick lines
        if length < DOT_MM:
            if at_junction:
                continue  # a step between two junction pixels: the paths either side still meet
            (x, y) = stroke[len(stroke) // 2]  # a blob on its own: keep it as a dot the pen can make
            stroke = [(x - DOT_MM / 2, y), (x + DOT_MM / 2, y)]
        strokes.append(_simplify(stroke, 0.3))
    strokes = sorted(strokes, key=stroke_length, reverse=True)[:MOST_PATHS]
    strokes = merge(strokes, 2.5 / PIXELS_PER_MM)  # paths that meet at a junction become one stroke
    strokes.sort(key=stroke_length, reverse=True)
    kept, left_out = strokes[:max_strokes], strokes[max_strokes:]
    return kept, {
        "paths": len(strokes),
        "kept": len(kept),
        "left_out": len(left_out),
        "left_out_mm": round(sum(map(stroke_length, left_out))),
    }


def as_png(picture: bytes) -> bytes:
    """The picture as a PNG, whatever format the model sent."""
    buffer = io.BytesIO()
    Image.open(io.BytesIO(picture)).save(buffer, "PNG")
    return buffer.getvalue()
