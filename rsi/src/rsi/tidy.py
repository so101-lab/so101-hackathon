"""Clean up planned strokes the way pen-plotter tools do, in plain code, before the arm draws them.

The planner says what to draw. This makes it drawable: fewer pen lifts and less travel in the air.
The same ideas as vpype's linemerge, reloop and linesort, on our stroke lists.

Rounding corners is here too, but off by default (`corner_cut_mm = 0`). RUA plans a stop at any waypoint
where every joint turns back, and a small arc is full of those: on the MuJoCo arm (2026-11-26) one cat
face took 132 s with rounded corners and 12 stops RUA added, against 70 s and 10 corner stops without.
"""

import itertools
import math

from rsi.strokes import Point, Stroke, stroke_length

CLOSED_MM = 0.5  # a stroke that ends this close to its start is a closed shape
REVERSAL_DEGREES = 170  # the pen doubles back: no arc fits, so the stop stays
ARC_STEP_DEGREES = 25  # each step of a rounded corner turns less than the arm's corner-stop angle


def _unit(a: Point, b: Point) -> Point:
    length = math.dist(a, b)
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def _without_repeats(stroke: Stroke) -> Stroke:
    return [point for point, _ in itertools.groupby(stroke)]


def collapse_short_segments(stroke: Stroke, min_segment_mm: float) -> Stroke:
    """Drop intermediate waypoints closer than `min_segment_mm` so the pen never stalls on minute corrections."""
    if min_segment_mm <= 0 or len(stroke) <= 2:
        return stroke
    closed = math.dist(stroke[0], stroke[-1]) <= CLOSED_MM
    kept = [stroke[0]]
    for point in stroke[1:-1]:
        if math.dist(kept[-1], point) >= min_segment_mm:
            kept.append(point)
    end = stroke[0] if closed else stroke[-1]
    if len(kept) >= 2 and math.dist(kept[-1], end) < min_segment_mm:
        kept[-1] = end
    elif math.dist(kept[-1], end) > 0:
        kept.append(end)
    return kept


def drop_short_strokes(strokes: list[Stroke], min_stroke_mm: float) -> list[Stroke]:
    """Drop strokes shorter than `min_stroke_mm` (which only blot in place), keeping the longest if all are short."""
    if min_stroke_mm <= 0 or not strokes:
        return strokes
    kept = [s for s in strokes if stroke_length(s) >= min_stroke_mm]
    return kept if kept else [max(strokes, key=stroke_length)]


def merge(strokes: list[Stroke], gap_mm: float) -> list[Stroke]:
    """Join strokes whose ends are within `gap_mm`, closest pair first: one pen-down in place of two."""
    strokes = [list(s) for s in strokes]
    while True:
        best = None
        for (i, a), (j, b) in itertools.combinations(enumerate(strokes), 2):
            for a_end, b_end in itertools.product((0, -1), repeat=2):
                gap = math.dist(a[a_end], b[b_end])
                if gap <= gap_mm and (best is None or gap < best[0]):
                    best = (gap, i, j, a_end, b_end)
        if best is None:
            return strokes
        _, i, j, a_end, b_end = best
        first = strokes[i] if a_end == -1 else strokes[i][::-1]  # ends at the joint
        second = strokes[j] if b_end == 0 else strokes[j][::-1]  # starts at the joint
        joint = ((first[-1][0] + second[0][0]) / 2, (first[-1][1] + second[0][1]) / 2)
        strokes[i] = [*first[:-1], joint, *second[1:]]
        del strokes[j]


def reloop(stroke: Stroke) -> Stroke:
    """Start a closed shape in the middle of its longest side, so its start and stop are not at a corner."""
    if len(stroke) < 4 or math.dist(stroke[0], stroke[-1]) > CLOSED_MM:
        return stroke
    ring = stroke[:-1]
    longest = max(range(len(ring)), key=lambda i: math.dist(ring[i], ring[(i + 1) % len(ring)]))
    a, b = ring[longest], ring[(longest + 1) % len(ring)]
    seam = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return [seam, *ring[longest + 1 :], *ring[: longest + 1], seam]


def round_corners(stroke: Stroke, sharper_than_degrees: float, cut_mm: float) -> Stroke:
    """Replace each sharp corner with a small arc, so the pen turns without stopping.

    The arc passes within `cut_mm` of the corner, and uses at most a little under half of each side.
    """
    rounded = [stroke[0]]
    for a, b, c in zip(stroke, stroke[1:], stroke[2:]):
        u, v = _unit(b, a), _unit(b, c)  # from the corner back along the way in, and on along the way out
        turn = math.pi - math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))
        if not math.radians(sharper_than_degrees) < turn < math.radians(REVERSAL_DEGREES):
            rounded.append(b)
            continue
        half = turn / 2
        radius = cut_mm / (1 / math.cos(half) - 1)
        tangent = min(radius * math.tan(half), 0.45 * math.dist(a, b), 0.45 * math.dist(b, c))
        radius = tangent / math.tan(half)
        bisector = _unit((0.0, 0.0), (u[0] + v[0], u[1] + v[1]))
        to_centre = radius / math.cos(half)
        centre = (b[0] + bisector[0] * to_centre, b[1] + bisector[1] * to_centre)
        start = (b[0] + u[0] * tangent, b[1] + u[1] * tangent)
        angle = math.atan2(start[1] - centre[1], start[0] - centre[0])
        left_turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) > 0
        steps = math.ceil(math.degrees(turn) / ARC_STEP_DEGREES)
        for i in range(steps + 1):
            at = angle + (turn if left_turn else -turn) * i / steps
            rounded.append((centre[0] + radius * math.cos(at), centre[1] + radius * math.sin(at)))
    rounded.append(stroke[-1])
    return rounded


def sort(strokes: list[Stroke]) -> list[Stroke]:
    """Draw each stroke from whichever end is nearest the last pen-up, nearest stroke first."""
    remaining, ordered, pen = list(strokes), [], (0.0, 0.0)
    while remaining:
        index, flip = min(
            ((i, end == -1) for i in range(len(remaining)) for end in (0, -1)),
            key=lambda choice: math.dist(pen, remaining[choice[0]][-1 if choice[1] else 0]),
        )
        stroke = remaining.pop(index)
        ordered.append(stroke[::-1] if flip else stroke)
        pen = ordered[-1][-1]
    return ordered


def tidy(strokes: list[Stroke], settings: dict, corner_stop_degrees: float) -> list[Stroke]:
    """The planned strokes, made drawable. `settings` is the config's `[tidy]` table."""
    if not settings["enabled"]:
        return strokes
    strokes = [s for s in map(_without_repeats, strokes) if len(s) >= 2 and stroke_length(s) > 0]
    strokes = merge(strokes, settings["merge_mm"])
    if (min_seg := settings.get("min_segment_mm", 0.0)) > 0:
        strokes = [s for s in (collapse_short_segments(s, min_seg) for s in strokes) if len(s) >= 2 and stroke_length(s) > 0]
    if (min_len := settings.get("min_stroke_mm", 0.0)) > 0:
        strokes = drop_short_strokes(strokes, min_len)
    if settings["corner_cut_mm"] > 0:  # moving a seam off its corner only pays when that corner is then rounded
        strokes = [round_corners(reloop(s), corner_stop_degrees, settings["corner_cut_mm"]) for s in strokes]
    return sort(strokes) if settings["sort"] else strokes
