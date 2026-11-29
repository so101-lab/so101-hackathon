import argparse
import asyncio
import io
import json

from PIL import Image, ImageDraw
from test_loop import FakeModels

from rsi import cli
from rsi.arm import MockArm
from rsi.config import load_config
from rsi.console import Console
from rsi.loop import run_loop
from rsi.picture import ink, thin, trace
from rsi.plot import load_strokes
from rsi.strokes import stroke_length
from rsi.view import run_state


def _picture(lines, dots=(), size=(600, 400), width=12, background="white", fill="black", mode="RGB"):
    image = Image.new(mode, size, background)
    draw = ImageDraw.Draw(image)
    for line in lines:
        draw.line(line, fill=fill, width=width, joint="curve")
    for x, y in dots:
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=fill)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


SQUARE = [(100, 100), (500, 100), (500, 300), (100, 300), (100, 100)]


def test_thinning_leaves_a_line_one_pixel_wide():
    skeleton = thin(ink(_picture([[(50, 200), (550, 200)]], width=15)))
    assert skeleton.sum(axis=0).max() == 1 and skeleton.any(axis=0).sum() > 450  # one pixel thick, nearly full length


def test_a_closed_shape_traces_to_one_stroke_that_fills_the_area_inside_the_margin():
    strokes, traced = trace(_picture([SQUARE]), 140, 90, 2.0, 20)
    assert traced == {"paths": 1, "kept": 1, "left_out": 0, "left_out_mm": 0}
    (stroke,) = strokes
    xs, ys = [x for x, _ in stroke], [y for _, y in stroke]
    assert 5 <= min(xs) <= 8 and 132 <= max(xs) <= 135  # the width limits it: a 6 mm margin, less half the line
    assert abs((min(ys) + max(ys)) / 2 - 45) < 1  # centred
    assert abs(stroke_length(stroke) - 2 * ((max(xs) - min(xs)) + (max(ys) - min(ys)))) < 6  # once round the square
    assert len(stroke) <= 12  # simplified to its corners


def test_lines_that_meet_are_joined_and_a_blob_stays_as_a_dot():
    tee = [[(100, 100), (500, 100)], [(300, 100), (300, 320)]]
    strokes, traced = trace(_picture(tee, dots=[(120, 280)]), 140, 90, 2.0, 20)
    assert traced["kept"] == 3  # the bar with one arm joined on, the other arm, and the dot
    dot = min(strokes, key=stroke_length)
    assert stroke_length(dot) == 1.5 and len(dot) == 2
    assert all(stroke_length(stroke) > 20 for stroke in strokes if stroke is not dot)  # no stubs from thinning


def test_only_the_longest_strokes_are_kept_and_the_rest_is_reported():
    rungs = [[(60, y), (60 + 40 * i, y)] for i, y in enumerate(range(40, 400, 40), start=1)]
    strokes, traced = trace(_picture(rungs), 140, 90, 1.0, 4)
    assert traced["paths"] == 9 and traced["kept"] == 4 and traced["left_out"] == 5 and traced["left_out_mm"] > 0
    assert [round(stroke_length(s)) for s in strokes] == sorted(
        (round(stroke_length(s)) for s in strokes), reverse=True
    )
    assert min(stroke_length(s) for s in strokes) > 50  # the four longest rungs; the fifth is about 47 mm


def test_white_on_black_and_transparent_pictures_trace_the_same_lines():
    plain, _ = trace(_picture([SQUARE]), 140, 90, 2.0, 20)
    inverted, _ = trace(_picture([SQUARE], background="black", fill="white"), 140, 90, 2.0, 20)
    clear, _ = trace(_picture([SQUARE], background=(0, 0, 0, 0), fill=(0, 0, 0, 255), mode="RGBA"), 140, 90, 2.0, 20)
    for other in (inverted, clear):
        assert len(other) == 1 and abs(stroke_length(other[0]) - stroke_length(plain[0])) < 2
    assert trace(_picture([]), 140, 90, 2.0, 20)[0] == []  # a blank picture is no strokes, not an error


class PictureModels(FakeModels):
    async def plan(self, goal):
        raise AssertionError("the stroke planner must not be asked when the planner is the picture model")

    async def picture(self, goal):
        self.goals.append(goal)
        return _picture([SQUARE, [(200, 200), (400, 200)]])


def test_the_loop_draws_the_traced_picture_when_the_planner_is_the_picture_model(tmp_path):
    config = load_config()
    config["loop"]["planner"] = "picture"
    console, models = Console(), PictureModels()
    arm = MockArm(console, config)

    async def go():
        console.submit("draw a box")
        await run_loop(arm, console, models, config, tmp_path / "run", rounds=2, paste=False, first_goal=None)

    asyncio.run(go())
    assert models.goals == ["draw a box", "round 2 bold lines"]  # the typed prompt is the picture model's prompt
    first = tmp_path / "run" / "round_1"
    assert Image.open(first / "picture.png").format == "PNG"
    assert json.loads((first / "trace.json").read_text())["kept"] == 2
    assert len(load_strokes(first / "strokes.json")) == 2 and not (first / "plan_raw.json").exists()
    assert run_state(tmp_path / "run")["stages"][0]["picture"].startswith("/file/run/round_1/picture.png")


def test_the_picture_command_traces_a_file_with_no_model(tmp_path, capsys):
    source = tmp_path / "box.png"
    source.write_bytes(_picture([SQUARE]))
    out = tmp_path / "box.json"
    args = argparse.Namespace(
        goal=None, from_file=str(source), max_strokes=None, out=str(out), pen="sharpie-fine", provider=None
    )
    asyncio.run(cli.picture_to_strokes(args))
    assert len(load_strokes(out)) == 1 and (tmp_path / "box.jpg").exists()
    assert "1 strokes kept of 1 paths" in capsys.readouterr().out
