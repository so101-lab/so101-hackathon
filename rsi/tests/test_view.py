import asyncio
import json
import threading
import urllib.error
import urllib.request

import pytest
from test_loop import FakeModels

from rsi.arm import MockArm
from rsi.config import load_config
from rsi.console import Console
from rsi.loop import run_loop
from rsi.plot import make_test_card, plot
from rsi.view import latest_run, make_server, run_state


def _run(tmp_path, rounds=2):
    config = load_config()
    config["loop"]["subject"] = "cat"
    console = Console()

    async def go():
        console.submit("draw a cat")
        arm = MockArm(console, config)
        await run_loop(
            arm, console, FakeModels(), config, tmp_path / "run", rounds=rounds, paste=False, first_goal=None
        )

    asyncio.run(go())
    return tmp_path / "run"


def test_the_viewer_reads_a_run_from_its_log_folder(tmp_path):
    state = run_state(_run(tmp_path))
    first, second = state["stages"]
    assert (first["title"], first["goal"], first["typed_by"]) == ("Round 1", "draw a cat", "human")
    assert first["guesses"] == ["fox", "fox", "fox"] and first["subject"] == "cat" and first["named_subject"] == 0
    assert first["failures"] == ["blot"] and first["next_prompt"] == "round 2 bold lines"
    assert second["goal"] == "round 2 bold lines" and second["typed_by"] == "arm"
    assert first["plan"].startswith("/file/run/round_1/plan.jpg?t=") and first["doing"] is None
    assert "draw" in first["seconds"] and "type" in first["seconds"]
    assert state["typing"] == "" and state["side_by_side"]


def test_the_viewer_shows_what_a_round_is_doing_and_the_line_as_it_is_typed(tmp_path):
    seen = []

    class WatchedArm(MockArm):
        async def type_text(self, text):
            await super().type_text(text)
            state = run_state(tmp_path / "run")
            seen.append((state["stages"][0]["doing"], state["typing"]))

    config = load_config()
    console = Console()

    async def go():
        console.submit("draw a cat")
        await run_loop(
            WatchedArm(console, config),
            console,
            FakeModels(),
            config,
            tmp_path / "run",
            rounds=2,
            paste=False,
            first_goal=None,
        )

    asyncio.run(go())
    assert seen[0] == ("type", "r") and seen[4] == ("type", "round")  # key by key, while the round says it is typing
    assert seen[-1] == ("type", "")  # Enter: the line is the next goal now


def test_a_plot_run_shows_as_one_stage(tmp_path):
    config = load_config()
    console = Console()
    asyncio.run(
        plot(make_test_card(140, 90), MockArm(console, config), console, config, tmp_path / "plot", clean_up=True)
    )
    (stage,) = run_state(tmp_path / "plot")["stages"]
    assert stage["title"] == "Plot" and stage["page"] and stage["ink_ratio"] and stage["goal"] is None


def test_the_server_serves_the_page_the_state_and_only_files_inside_the_runs_folder(tmp_path):
    run_dir = _run(tmp_path / "runs", rounds=1)
    (tmp_path / "secret.txt").write_text("not for the page")
    assert latest_run(tmp_path / "runs") == run_dir
    server = make_server(tmp_path / "runs", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        assert b"the arm that prompts itself" in opener.open(base + "/").read()
        state = json.loads(opener.open(base + "/api/state").read())
        assert state["run"] == "run" and state["stages"][0]["goal"] == "draw a cat"
        assert opener.open(base + state["stages"][0]["page"]).read()[:2] == b"\xff\xd8"
        for outside in ("/file/../secret.txt", "/file/run/../../secret.txt", "/file/%2e%2e/secret.txt"):
            with pytest.raises(urllib.error.HTTPError):
                opener.open(base + outside)
    finally:
        server.shutdown()
