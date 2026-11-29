import asyncio
import json

from rsi.arm import MockArm
from rsi.config import load_config
from rsi.console import Console
from rsi.plot import make_test_card, plot
from rsi.strokes import stroke_length


def test_the_test_card_fits_the_drawing_area():
    drawing = load_config()["drawing"]
    card = make_test_card(drawing["width_mm"], drawing["height_mm"])
    assert all(0 <= x <= drawing["width_mm"] and 0 <= y <= drawing["height_mm"] for stroke in card for x, y in stroke)
    assert sorted(round(stroke_length(stroke)) for stroke in card[:5]) == [2, 5, 10, 20, 40]
    assert len(card) <= load_config()["loop"]["max_strokes"]


def test_plot_draws_a_file_with_no_model_and_logs_it_like_a_round(tmp_path):
    config = load_config()
    console = Console()
    arm = MockArm(console, config)
    strokes = [[(10, 10), (50, 10)], [(51, 10), (90, 40)], [(100, 100), (500, 20)]]  # two that join; one off the page
    result = asyncio.run(plot(strokes, arm, console, config, tmp_path / "run", clean_up=True))
    assert result["strokes"] == 2 and len(arm.drawn) == 2  # the first two were merged by the clean-up
    assert max(x for stroke in arm.drawn for x, _ in stroke) <= config["drawing"]["width_mm"]
    assert len(json.loads((tmp_path / "run" / "strokes_planned.json").read_text())) == 3
    for name in ("plan.jpg", "page.jpg", "ink.json", "timings.json"):
        assert (tmp_path / "run" / name).exists()

    arm = MockArm(console, config)
    asyncio.run(plot(strokes, arm, console, config, tmp_path / "as_is", clean_up=False))
    assert len(arm.drawn) == 3
