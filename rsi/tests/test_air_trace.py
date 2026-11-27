import argparse
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from rsi import cli, models
from rsi.models import Plan
from rsi.plot import load_strokes

TESTS = Path(__file__).parent


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page's logic")
def test_the_air_trace_logic_turns_a_pinching_hand_into_strokes():
    result = subprocess.run(["node", str(TESTS / "air_trace_check.js")], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_refine_sends_the_sketch_to_the_planner_and_writes_strokes_plot_can_draw(tmp_path, monkeypatch, capsys):
    seen = {}

    class FakeModels:
        def __init__(self, config, provider):
            pass

        async def refine(self, sketch_jpeg, strokes, note):
            seen.update(picture=sketch_jpeg[:2], strokes=strokes, note=note)
            plan = Plan.model_validate(
                {"strokes": [{"points": [{"x": 20, "y": 20}, {"x": 60, "y": 20}, {"x": 999, "y": 60}]}]}
            )
            return plan, plan.model_dump_json()

    monkeypatch.setattr(models, "Models", FakeModels)
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps([[[21.04, 19.5], [58, 22.3]], [[60, 21], [61, 58]]]))
    args = argparse.Namespace(strokes=str(trace), note="a corner", out=None, pen="sharpie-fine", provider="openai")
    asyncio.run(cli.refine_sketch(args))
    assert seen["picture"] == b"\xff\xd8" and seen["note"] == "a corner"  # a JPEG of the sketch, and the note
    assert seen["strokes"][0][0] == (21.0, 19.5)
    refined = load_strokes(tmp_path / "trace_refined.json")
    assert refined == [[(20, 20), (60, 20), (140, 60)]]  # kept inside the drawing area
    assert (tmp_path / "trace_refined.jpg").exists()
    assert "rsi plot" in capsys.readouterr().out
