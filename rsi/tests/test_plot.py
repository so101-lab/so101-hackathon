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


def test_guess_asks_the_guessers_about_pictures_and_counts_the_subject(tmp_path, monkeypatch, capsys):
    import argparse

    from rsi import cli, models
    from rsi.strokes import render

    class FakeModels:
        def __init__(self, config, provider):
            self.asked = 0

        async def guess(self, photo_jpeg, votes):
            self.asked += 1
            return [["cat", "fox"], ["bear"], ["cat"]][:votes]

    monkeypatch.setattr(models, "Models", FakeModels)
    picture = tmp_path / "page.jpg"
    picture.write_bytes(render([[(10, 10), (60, 60)]], 140, 90, 2))
    out = tmp_path / "guesses.json"
    args = argparse.Namespace(images=[str(picture)], subject="Cat", votes=3, repeats=2, provider="openai", out=str(out))
    asyncio.run(cli.guess_pages(args))
    assert "4 of 6 first guesses name the cat." in capsys.readouterr().out
    assert [entry["first_guesses"] for entry in json.loads(out.read_text())] == [["cat", "bear", "cat"]] * 2
