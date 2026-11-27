import json

from rsi.config import load_config
from rsi.plot import load_strokes
from rsi.quickdraw import fetch, pick, to_strokes


def _doodle(key, recognised, strokes):
    return json.dumps(
        {"word": "cat", "countrycode": "SG", "recognized": recognised, "key_id": str(key), "drawing": strokes}
    )


TALL = [[[0, 0], [0, 255]], [[0, 100], [255, 255]]]  # 100 wide, 255 tall, +y down
WIDE = [[[0, 255, 255], [0, 0, 50]]]


def test_a_doodle_fills_the_area_inside_the_margin_the_right_way_up():
    strokes = to_strokes(TALL, 140, 90, 8)
    points = [point for stroke in strokes for point in stroke]
    assert min(y for _, y in points) == 8 and max(y for _, y in points) == 82  # the height limits a tall doodle
    xs = [x for x, _ in points]
    assert abs((min(xs) + max(xs)) / 2 - 70) < 0.01  # centred
    assert strokes[0][0][1] == 82 and strokes[0][1][1] == 8  # the dataset's top (y = 0) is the page's top


def test_a_wide_doodle_is_limited_by_the_width():
    points = [point for stroke in to_strokes(WIDE, 140, 90, 8) for point in stroke]
    assert min(x for x, _ in points) == 8 and max(x for x, _ in points) == 132
    assert 8 < min(y for _, y in points) and max(y for _, y in points) < 82


def test_one_point_strokes_are_dropped():
    assert to_strokes([[[5], [5]], [[0, 10], [0, 10]]], 140, 90, 8) == [[(33.0, 82.0), (107.0, 8.0)]]


def test_pick_takes_each_kind_within_the_stroke_limit_and_stops_early():
    lines = [
        _doodle(1, True, TALL),
        _doodle(2, True, [WIDE[0]] * 30),  # too many strokes
        _doodle(3, False, WIDE),
        _doodle(4, True, WIDE),
        _doodle(5, True, WIDE),
        "this line is never read",
    ]
    picked = pick(lines, recognised=2, unrecognised=1, max_strokes=20)
    assert [doodle["key_id"] for doodle in picked] == ["1", "4", "3"]  # recognised first
    assert [doodle["key_id"] for doodle in pick(lines[:5], 1, 0, 20, skip=1)] == ["4"]


def test_fetch_writes_strokes_that_plot_can_load(tmp_path):
    source = tmp_path / "cat.ndjson"
    source.write_text("\n".join([_doodle(1, True, TALL), _doodle(2, False, WIDE)]) + "\n")
    index = fetch(
        "cat", tmp_path / "out", load_config(), recognised=3, unrecognised=3, max_strokes=20, margin_mm=8, file=source
    )
    folder = tmp_path / "out" / "cat"
    assert [entry["recognised"] for entry in index] == [True, False]
    assert load_strokes(folder / index[0]["file"]) == to_strokes(TALL, 140, 90, 8)
    assert (folder / index[1]["page"]).stat().st_size > 0 and (folder / "sheet.jpg").exists()
    assert "CC BY 4.0" in json.loads((folder / "index.json").read_text())["attribution"]
