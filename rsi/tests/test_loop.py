import asyncio
import json

import pytest

from rsi.arm import MockArm
from rsi.config import load_config
from rsi.console import Console
from rsi.loop import run_loop
from rsi.models import Critique, Plan, Score


class FakeModels:
    def __init__(self, fail_critique_in_round: int | None = None) -> None:
        self.goals: list[str] = []
        self.events: list[str] = []
        self.seen: list[tuple] = []
        self.fail_critique_in_round = fail_critique_in_round

    async def plan(self, goal):
        self.goals.append(goal)
        plan = Plan.model_validate({"strokes": [{"points": [{"x": 10, "y": 10}, {"x": 900, "y": 40}]}]})
        return plan, plan.model_dump_json()

    async def critique(self, goal, intended, photo, history):
        self.seen.append(history)
        if len(self.goals) == self.fail_critique_in_round:
            raise TimeoutError("the critic did not answer")
        failures = [f"blot in round {len(self.goals)}", "ears too small"]
        critique = Critique(failures=failures, revised_prompt=f"Round {len(self.goals) + 1}:\nBOLD lines!")
        return critique, critique.model_dump_json()

    async def score(self, reference, mime, photo):
        score = Score(likeness=len(self.goals), line_quality=4, reason="ok")
        self.events.append("score starts")
        await asyncio.sleep(0.05)
        self.events.append("score ends")
        return score, score.model_dump_json()


class SlowTypingArm(MockArm):
    def __init__(self, console, config, events) -> None:
        super().__init__(console, config)
        self.events = events

    async def type_text(self, text):
        await asyncio.sleep(0.01)
        await super().type_text(text)
        self.events.append("typing ends")


def _config():
    config = load_config()
    config["loop"] |= {"reference_image": "reference/cat.png"}
    return config


def _run(tmp_path, paste):
    config = _config()
    console, models = Console(), FakeModels()
    arm = MockArm(console, config)

    async def go():
        console.submit("draw a cat")
        return await run_loop(arm, console, models, config, tmp_path / "run", rounds=3, paste=paste, first_goal=None)

    return asyncio.run(go()), models, tmp_path / "run"


def test_three_mock_rounds_feed_typed_goals_and_log_everything(tmp_path):
    results, models, run_dir = _run(tmp_path, paste=False)
    assert models.goals == ["draw a cat", "round 2 bold lines", "round 3 bold lines"]
    assert [r["likeness"] for r in results] == [1, 2, 3]
    for number in (1, 2, 3):
        round_dir = run_dir / f"round_{number}"
        for name in (
            "goal.txt",
            "strokes.json",
            "plan.jpg",
            "page.jpg",
            "critique.json",
            "score.json",
            "ink.json",
            "strokes_planned.json",
            "timings.json",
            "next_prompt.txt",
        ):
            assert (round_dir / name).exists(), name
        assert max(x for x, _ in json.loads((round_dir / "strokes.json").read_text())[0]) <= 140
    assert (run_dir / "round_1" / "input_mode.txt").read_text() == "human"
    assert (run_dir / "round_2" / "input_mode.txt").read_text() == "arm"
    assert "type" in json.loads((run_dir / "round_1" / "timings.json").read_text())
    assert (run_dir / "side_by_side.jpg").exists() and (run_dir / "config.toml").exists()


def test_the_critics_prompt_reaches_the_planner_whole_when_it_is_not_typed(tmp_path):
    results, models, run_dir = _run(tmp_path, paste=True)
    assert models.goals[1] == "Round 2: BOLD lines!"  # no length cap, no character set; line breaks become spaces
    assert results[0]["next_prompt"] == "Round 2: BOLD lines!"
    assert (run_dir / "round_2" / "input_mode.txt").read_text() == "paste"


def test_a_long_prompt_is_not_cut(tmp_path):
    config = _config()
    console, models = Console(), FakeModels()
    long_prompt = "Cat. " + "Draw a big round head across the middle third of the page. " * 30

    async def long_critique(goal, intended, photo, history):
        critique = Critique(failures=["blot"], revised_prompt=long_prompt)
        return critique, critique.model_dump_json()

    models.critique = long_critique

    async def go():
        console.submit("draw a cat")
        arm = MockArm(console, config)
        return await run_loop(arm, console, models, config, tmp_path / "run", rounds=2, paste=True, first_goal=None)

    asyncio.run(go())
    assert models.goals[1] == long_prompt.strip() and len(models.goals[1]) > 1500


def test_the_arm_types_while_the_score_is_still_running(tmp_path):
    config = _config()
    console, models = Console(), FakeModels()
    arm = SlowTypingArm(console, config, models.events)

    async def go():
        console.submit("draw a cat")
        return await run_loop(arm, console, models, config, tmp_path / "run", rounds=2, paste=False, first_goal=None)

    results = asyncio.run(go())
    events = models.events  # the arm presses its first keys before the score comes back
    assert events.index("score starts") < events.index("typing ends") < events.index("score ends")
    assert [r["likeness"] for r in results] == [1, 2]
    assert results[0]["ink_ratio"] > 1  # the fake marker's blots add ink to the plan's


def test_resume_keeps_finished_rounds_and_does_not_retype_a_goal_already_received(tmp_path):
    config, run_dir = _config(), tmp_path / "run"

    async def go(models, resume):
        console = Console()
        if not resume:
            console.submit("draw a cat")
        arm = MockArm(console, config)
        return await run_loop(
            arm, console, models, config, run_dir, rounds=3, paste=False, first_goal=None, resume=resume
        )

    with pytest.raises(TimeoutError):
        asyncio.run(go(FakeModels(fail_critique_in_round=2), resume=False))
    assert not (run_dir / "round_2" / "next_prompt.txt").exists()

    models = FakeModels()
    models.goals = ["draw a cat"]  # so the fake critic numbers its prompts as it did in the first run
    results = asyncio.run(go(models, resume=True))
    assert models.goals == ["draw a cat", "round 2 bold lines", "round 3 bold lines"]  # round 1 was not planned again
    assert [r["round"] for r in results] == [1, 2, 3]
    assert (run_dir / "interrupted_round_2_1" / "plan.jpg").exists()
    assert (run_dir / "round_2" / "input_mode.txt").read_text() == "arm"
    summary = json.loads((run_dir / "summary.json").read_text())
    assert [row["likeness"] for row in summary] == [1, 2, 3]


def test_the_critic_is_told_the_earlier_rounds_goals_and_failures(tmp_path):
    _, models, run_dir = _run(tmp_path, paste=True)
    assert models.seen[0] == []
    assert models.seen[2] == [
        'round 1: the goal was "draw a cat". What was wrong with its drawing: blot in round 1; ears too small',
        'round 2: the goal was "Round 2: BOLD lines!". What was wrong with its drawing: blot in round 2; ears too small',
    ]
    assert not (run_dir / "round_1" / "guess.json").exists()
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary[0]["failures"] == ["blot in round 1", "ears too small"] and "first_guesses" not in summary[0]


def test_without_a_reference_picture_there_is_no_score_call(tmp_path):
    config = load_config()
    console, models = Console(), FakeModels()

    async def go():
        console.submit("draw a house")
        return await run_loop(
            MockArm(console, config), console, models, config, tmp_path / "run", rounds=2, paste=False, first_goal=None
        )

    results = asyncio.run(go())
    assert models.events == [] and results[0]["likeness"] is None
    assert (tmp_path / "run" / "side_by_side.jpg").exists()
