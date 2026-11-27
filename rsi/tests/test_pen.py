import io
import json

import pytest
from PIL import Image, ImageDraw

from rsi import models as models_module
from rsi.config import load_config
from rsi.models import Models
from rsi.page import ink_mask
from rsi.pen import MEASURED, apply_pen, measure, report, rules
from rsi.plot import make_test_card
from rsi.strokes import render


def _card(line_mm):
    return render(make_test_card(140, 90), 140, 90, line_mm)


def test_every_listed_pen_sets_what_depends_on_it(tmp_path):
    for name in load_config()["pens"]:
        config = load_config()
        pen = apply_pen(config, tmp_path, name)
        assert config["drawing"]["marker_width_mm"] == pen["line_mm"] > 0
        assert config["tidy"]["merge_mm"] >= pen["line_mm"]  # a gap narrower than the line is no gap
        assert pen["min_feature_mm"] > pen["min_gap_mm"] > pen["line_mm"]
    fat, fine = rules(4.0), rules(1.0)
    assert fat["min_feature_mm"] > fine["min_feature_mm"]


def test_a_measured_width_replaces_the_listed_one_for_that_pen_only(tmp_path):
    (tmp_path / "calibration").mkdir()
    (tmp_path / MEASURED).write_text(json.dumps({"name": "whiteboard-bullet", "line_mm": 3.4}))
    assert apply_pen(load_config(), tmp_path, "whiteboard-bullet")["line_mm"] == 3.4
    assert apply_pen(load_config(), tmp_path, "sharpie-fine")["line_mm"] == 1.0


def test_a_pen_that_is_not_listed_works_once_measured(tmp_path):
    with pytest.raises(SystemExit, match="rsi pen --measure"):
        apply_pen(load_config(), tmp_path, "crayon")
    (tmp_path / "calibration").mkdir()
    (tmp_path / MEASURED).write_text(json.dumps({"name": "crayon", "line_mm": 2.8}))
    pen = apply_pen(load_config(), tmp_path, "crayon")
    assert (pen["line_mm"], pen["press_mm"]) == (2.8, 0.0)


@pytest.mark.parametrize("line_mm", [0.8, 1.0, 2.0, 3.5, 5.0])
def test_measure_reads_the_line_width_off_a_test_card(line_mm):
    found = measure(_card(line_mm), 140, 90)
    assert abs(found["line_mm"] - line_mm) <= 0.4
    assert found["circles_open"]["20 mm"]


def test_measure_says_which_circles_a_fat_pen_fills_in():
    assert measure(_card(1.0), 140, 90)["circles_open"] == {"20 mm": True, "10 mm": True, "5 mm": True}
    assert measure(_card(5.0), 140, 90)["circles_open"] == {"20 mm": True, "10 mm": True, "5 mm": False}


def test_measure_still_works_when_the_page_sits_a_few_millimetres_off():
    shifted = [[(x + 3, y - 3) for x, y in stroke] for stroke in make_test_card(140, 90)]
    found = measure(render(shifted, 140, 90, 2.5), 140, 90)
    assert abs(found["line_mm"] - 2.5) <= 0.4 and all(found["circles_open"].values())


def test_measure_refuses_a_page_that_is_not_the_drawing_area():
    with pytest.raises(SystemExit, match="rsi corners"):
        measure(render(make_test_card(140, 90), 200, 120, 2), 140, 90)


def test_report_names_a_chisel_tip():
    found = {"line_mm": 3.0, "line_left_to_right_mm": 1.5, "line_bottom_to_top_mm": 4.5, "circles_open": {}}
    assert "chisel" in report(found)


def test_coloured_ink_counts_as_ink():
    image = Image.new("RGB", (300, 200), "white")
    ImageDraw.Draw(image).line([(50, 100), (250, 100)], fill=(220, 30, 30), width=9)  # a red whiteboard marker
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    mask = ink_mask(buffer.getvalue())
    assert mask[100, 150] and not mask[30, 150]
    assert 6 <= mask[:, 150].sum() <= 12


def test_the_planner_and_the_critic_are_told_what_the_pen_can_show(tmp_path, monkeypatch):
    monkeypatch.setitem(models_module.PROVIDERS, "none", lambda timeout_seconds: None)
    config = load_config()
    config["models"]["none"] = {}
    apply_pen(config, tmp_path, "whiteboard-chisel")
    prompts = Models(config, "none").prompts
    assert "about 4.0 mm wide" in prompts["plan"] and "smaller than 11 mm" in prompts["plan"]
    assert "about 4.0 mm wide" in prompts["critique"]


def test_pen_length_and_press_set_the_drawing_height():
    pytest.importorskip("hebbian_rua", reason="needs the RUA SDK: uv sync --extra rua")
    from rsi.rua_arm import RuaArm

    class Page:
        def to_world(self, x_mm, y_mm, height_mm=0.0):
            return [x_mm, y_mm, height_mm]

    arm = object.__new__(RuaArm)
    arm.drawing = {"offset_mm": [10, 10]}
    arm.calibration = type("Calibration", (), {"page": Page()})()
    arm.draw_orientation = {}
    arm.pen_longer_mm, arm.pen_press_mm = 6.0, 1.0
    assert arm._page_pose((5, 5))["position"] == [
        15,
        15,
        5.0,
    ]  # on the paper: 6 mm higher for the longer pen, 1 mm of press
    assert arm._page_pose((5, 5), 15)["position"] == [15, 15, 21.0]  # lifted: the press does not apply
