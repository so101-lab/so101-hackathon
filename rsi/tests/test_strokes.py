import itertools
import math

from rsi.strokes import clip_strokes, densify, split_at_corners


def test_clip_keeps_points_in_area_and_caps_counts():
    strokes = [[(-5, 10), (200, 300), (float("nan"), 1)], [(1, 1)], [(1, 1), (2, 2)], [(3, 3), (4, 4)]]
    clipped = clip_strokes(strokes, 150, 150, max_strokes=3, max_points=3)
    assert clipped == [[(0, 10), (150, 150)], [(1, 1), (2, 2)]]


def test_densify_bounds_spacing_and_keeps_ends():
    dense = densify([(0, 0), (10, 0), (10, 3)], spacing_mm=4)
    assert dense[0] == (0, 0) and dense[-1] == (10, 3)
    assert max(math.dist(a, b) for a, b in itertools.pairwise(dense)) <= 4


def test_split_at_sharp_corner_only():
    square_corner = [(0, 0), (10, 0), (10, 10)]
    gentle = [(0, 0), (10, 0), (20, 3)]
    assert split_at_corners(square_corner, 60) == [[(0, 0), (10, 0)], [(10, 0), (10, 10)]]
    assert split_at_corners(gentle, 60) == [gentle]


def test_marker_faults_blot_stops_dot_tiny_strokes_and_stay_deterministic():
    from rsi.strokes import marker_faults

    corner = [(0, 0), (40, 0), (40, 40)]
    tiny = [(80, 80), (83, 80)]
    faults = marker_faults([corner, tiny], 60, blot_mm=4, min_feature_mm=8, wobble_mm=0.4, seed=1)
    lines, blots = faults
    assert len(lines) == 1
    assert [p for p, _ in blots] == [(0, 0), (40, 0), (40, 40), (81.5, 80)]
    assert max(math.dist(a, b) for a, b in zip(lines[0][::5], densify(corner, 2.0)[::5])) < 3
    assert faults == marker_faults([corner, tiny], 60, blot_mm=4, min_feature_mm=8, wobble_mm=0.4, seed=1)
