import math

from rsi.strokes import marker_faults, split_at_corners
from rsi.tidy import merge, reloop, round_corners, sort, tidy

SETTINGS = {"enabled": True, "merge_mm": 2.0, "corner_cut_mm": 1.5, "sort": True}


def test_merge_joins_strokes_with_touching_ends_and_flips_when_needed():
    merged = merge([[(0, 0), (10, 0)], [(20, 0), (11, 0)], [(50, 50), (60, 50)]], gap_mm=2)
    assert merged == [[(0, 0), (10.5, 0), (20, 0)], [(50, 50), (60, 50)]]


def test_round_corners_leaves_no_corner_stop_and_stays_close_to_the_corner():
    ear = [(0, 0), (20, 40), (40, 0)]  # a pointed ear: a 127 degree turn at the tip
    rounded = round_corners(ear, sharper_than_degrees=60, cut_mm=1.5)
    assert len(split_at_corners(rounded, 60)) == 1
    assert rounded[0] == ear[0] and rounded[-1] == ear[-1]
    assert min(math.dist(point, (20, 40)) for point in rounded) <= 1.5 + 1e-6


def test_round_corners_keeps_gentle_turns_and_reversals():
    gentle = [(0, 0), (10, 0), (20, 3)]
    there_and_back = [(0, 0), (10, 0), (0, 0.1)]
    assert round_corners(gentle, 60, 1.5) == gentle
    assert round_corners(there_and_back, 60, 1.5) == there_and_back


def test_reloop_moves_a_closed_shapes_seam_off_its_corner():
    square = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
    looped = reloop(square)
    assert looped[0] == looped[-1] == (5, 0)
    assert len(split_at_corners(round_corners(looped, 60, 1.5), 60)) == 1


def test_sort_shortens_the_travel_in_the_air():
    far_first = [[(100, 80), (120, 80)], [(30, 10), (5, 5)], [(125, 80), (130, 60)]]
    ordered = sort(far_first)
    assert ordered == [[(5, 5), (30, 10)], [(100, 80), (120, 80)], [(125, 80), (130, 60)]]


def test_tidy_removes_the_fault_models_corner_blots():
    cat = [
        [(40, 20), (100, 20), (110, 50), (100, 70), (40, 70), (30, 50), (40, 20)],  # head, a coarse polygon
        [(40, 70), (45, 88), (58, 70)],  # ear, starting where the head has a corner
        [(60, 40), (80, 40)],
        [(80.5, 40.5), (95, 35)],  # nearly touches the stroke before it
    ]
    tidied = tidy(cat, SETTINGS, 60)

    def blots(strokes):
        return len(marker_faults(strokes, 60, 4, 8, 0.4, 0)[1])

    assert len(tidied) == 3
    assert blots(cat) == 12 and blots(tidied) == 2 * len(tidied)  # only the stroke ends are left
    assert tidy(cat, SETTINGS | {"enabled": False}, 60) == cat


def test_tidy_collapses_minute_segments_and_drops_stub_strokes():
    from rsi.tidy import collapse_short_segments, drop_short_strokes

    jittery = [(0, 0), (2, 1), (4, 0), (20, 0), (22, 1), (20, 20)]
    cleaned = collapse_short_segments(jittery, min_segment_mm=6.0)
    assert cleaned == [(0, 0), (20, 0), (20, 20)]

    # Closed shapes stay closed even when tiny near-end points are collapsed.
    closed = [(0, 0), (20, 0), (20, 20), (2, 1), (0, 0)]
    cleaned_closed = collapse_short_segments(closed, min_segment_mm=6.0)
    assert cleaned_closed == [(0, 0), (20, 0), (20, 20), (0, 0)]

    # Stub strokes shorter than min_stroke_mm are dropped, unless every stroke is short.
    assert drop_short_strokes([[(0, 0), (3, 0)], [(0, 0), (20, 0)]], min_stroke_mm=8.0) == [[(0, 0), (20, 0)]]
    assert drop_short_strokes([[(0, 0), (2, 0)], [(0, 0), (5, 0)]], min_stroke_mm=8.0) == [[(0, 0), (5, 0)]]

    tidied = tidy(
        [[(0, 0), (3, 0)], [(10, 10), (12, 11), (30, 10)]],
        SETTINGS | {"corner_cut_mm": 0.0, "min_segment_mm": 6.0, "min_stroke_mm": 8.0},
        60,
    )
    assert tidied == [[(10, 10), (30, 10)]]
