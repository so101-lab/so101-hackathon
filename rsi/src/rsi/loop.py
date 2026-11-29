"""The loop: plan → tidy → draw → photograph → guess → critique → type the next goal, logged per round.

Models do the judging: the plan, the blind guesses and the critique. Plain code does the rest: the stroke
clean-up, the camera crop and the ink measure. An optional reference score runs in the background.
"""

import asyncio
import io
import json
import mimetypes
import re
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

from PIL import Image, ImageDraw

from rsi.adapt import adapt_arm, crop_panel, panel_bounds
from rsi.arm import Arm, render_page
from rsi.config import PROMPTS, ROOT
from rsi.console import Console
from rsi.keyboard import BACKSPACE, ENTER, typeable_text
from rsi.models import Score
from rsi.page import crop_overlay, ink_ratio, rectify
from rsi.picture import as_png, trace
from rsi.strokes import Stroke, clip_strokes
from rsi.tidy import tidy
from rsi.warp import Warp, update_warp


class RoundLog:
    """One round's files. Timings are wall-clock start and end, to line up with the phone footage."""

    def __init__(self, directory: Path, *, existing: bool = False) -> None:
        directory.mkdir(parents=True, exist_ok=existing)
        self.directory = directory
        timings = directory / "timings.json"
        self.timings: dict[str, dict[str, float]] = json.loads(timings.read_text()) if timings.exists() else {}

    def write(self, name: str, data: str | bytes | dict) -> None:
        path = self.directory / name
        if isinstance(data, bytes):
            path.write_bytes(data)
            return
        path.write_text(data if isinstance(data, str) else json.dumps(data, indent=2))

    @asynccontextmanager
    async def phase(self, name: str):
        start = time.time()
        self.write("phase.txt", name)  # what the round is doing now, for the viewer
        try:
            yield
        finally:
            end = time.time()
            self.write("phase.txt", "")
            self.timings[name] = {"start": start, "end": end, "seconds": round(end - start, 3)}
            self.write("timings.json", self.timings)


async def _key_arrives(console: Console, was: tuple[str, int]) -> None:
    """Give a pressed key a moment to reach the console."""
    for _ in range(20):
        if (console.line, console.lines_waiting) != was:
            return
        await asyncio.sleep(0.025)


DEAD_KEYBOARD_PRESSES = 4  # this many presses in a row with nothing received: no key events are arriving


async def type_checked(console: Console, arm: Arm, text: str) -> bool:
    """Type `text` and Enter, checking after every press what the console received.

    A key that did not register is pressed again. A wrong or repeated character is taken back with
    Backspace. False when nothing arrives at all, or the line still is not right after about three
    presses per character.
    """
    presses, silent, budget = 0, 0, 3 * len(text) + 10
    while presses < budget and silent < DEAD_KEYBOARD_PRESSES:
        if console.lines_waiting:
            return True
        if console.line == text:
            key = ENTER
        elif text.startswith(console.line):
            key = text[len(console.line)]
        else:
            key = BACKSPACE
        was = (console.line, console.lines_waiting)
        await arm.type_text(key)
        presses += 1
        await _key_arrives(console, was)
        silent = silent + 1 if (console.line, console.lines_waiting) == was else 0
    return bool(console.lines_waiting)


async def next_goal(console: Console, arm: Arm, text: str, paste: bool, check_keys: bool = True) -> tuple[str, str]:
    """The goal as the console receives it, and how it got there."""
    if not text:
        raise ValueError("The revised prompt has nothing the arm can type")
    console.clear()
    if paste:
        console.submit(text)
        return await console.read_goal(), "paste"
    console.show("The arm is typing the next goal:")
    blind = getattr(arm, "types_on_real_keyboard", False) and not console.reads_single_keys
    if blind or not check_keys:
        await arm.type_text(text + ENTER)
        return await console.read_goal(), "arm"
    if await type_checked(console, arm, text):
        goal = await console.read_goal()
        # A wrong key entered together with Enter can still slip through; the log says so.
        return goal, "arm" if goal == text else "arm, mistyped"
    console.clear()
    console.show("Typing did not land. Pasting the goal instead.")
    console.submit(text)
    return await console.read_goal(), "paste after typing failed"


async def score_page(log: RoundLog, models, config: dict, page: bytes) -> Score:
    reference = ROOT / config["loop"]["reference_image"]
    async with log.phase("score"):
        score, raw_score = await models.score(reference.read_bytes(), mimetypes.guess_type(reference)[0], page)
    log.write("score.json", raw_score)
    return score


def names_subject(guess: str, subject: str) -> bool:
    return re.search(rf"\b{re.escape(subject)}s?\b", guess) is not None


def tally(votes: list[list[str]], subject: str) -> dict:
    """Each viewer's best guess, and how many of those name the subject (None when no subject is set)."""
    first = [vote[0] for vote in votes]
    named = sum(names_subject(guess, subject) for guess in first) if subject and first else None
    return {"votes": votes, "first_guesses": first, "subject": subject, "named_subject": named}


def history_line(result: dict) -> str:
    guessed = ", ".join(result["first_guesses"]) or "not guessed"
    return f'round {result["round"]}: the goal "{result["goal"]}" was guessed as: {guessed}'


async def planned_strokes(goal: str, models, config: dict, log: RoundLog) -> list[Stroke]:
    """The goal as strokes inside the drawing area, by whichever planner the config names."""
    drawing, loop = config["drawing"], config["loop"]
    if loop.get("planner", "strokes") == "picture":
        # A picture model draws line art, and plain code traces it into strokes.
        picture = await models.picture(goal)
        log.write("picture.png", as_png(picture))
        strokes, traced = trace(
            picture, drawing["width_mm"], drawing["height_mm"], drawing["marker_width_mm"], loop["max_strokes"]
        )
        log.write("trace.json", traced)
        return strokes
    plan, raw_plan = await models.plan(goal)
    log.write("plan_raw.json", raw_plan)
    return clip_strokes(
        [[(p.x, p.y) for p in stroke.points] for stroke in plan.strokes],
        drawing["width_mm"],
        drawing["height_mm"],
        loop["max_strokes"],
        loop["max_points_per_stroke"],
    )


async def run_round(
    number: int,
    goal: str,
    input_mode: str,
    run_dir: Path,
    arm: Arm,
    console: Console,
    models,
    config: dict,
    history: list[str],
    *,
    warp: Warp | None = None,
    panels: bool = False,
    total_rounds: int = 1,
) -> dict:
    """Everything up to the critique. A reference score may still be running on return: see `finish_round`."""
    drawing, loop = config["drawing"], config["loop"]
    full_width, height = drawing["width_mm"], drawing["height_mm"]
    x_offset, panel_width = panel_bounds(number, total_rounds, full_width) if panels else (0.0, full_width)
    round_config = {**config, "drawing": {**drawing, "width_mm": panel_width}} if panels else config

    log = RoundLog(run_dir / f"round_{number}")
    log.write("goal.txt", goal)
    log.write("input_mode.txt", input_mode)

    async with log.phase("plan"):
        strokes = await planned_strokes(goal, models, round_config, log)
    log.write("strokes_planned.json", strokes)
    strokes = tidy(strokes, config["tidy"], drawing["corner_split_degrees"])
    log.write("strokes.json", strokes)
    intended = render_page(strokes, round_config)
    log.write("plan.jpg", intended)

    commanded = warp.apply_strokes(strokes, panel_width, height) if warp else strokes
    if warp and warp != Warp.identity():
        log.write("strokes_commanded.json", commanded)
    sheet_strokes = [[(x + x_offset, y) for x, y in stroke] for stroke in commanded] if panels else commanded

    if loop["new_sheet_pause"] and (not panels or number == 1):
        await console.wait_for_enter("Put a fresh sheet down, then press Enter.")
    if not panels or number == 1:
        arm.new_page()
    prev_z_mm = getattr(arm, "pen_longer_mm", 0.0)
    if start_round := getattr(arm, "start_round", None):
        start_round()
    async with log.phase("draw"):
        for stroke in sheet_strokes:
            await arm.draw_polyline(stroke)
    arm_report = arm.round_report() if hasattr(arm, "round_report") else {}
    if arm_report:
        log.write("arm.json", arm_report)
    # A page with strokes missing says nothing about the pen height or the arm's geometry.
    complete = not arm_report.get("abandoned_strokes")
    if not complete:
        console.show(f"{arm_report['abandoned_strokes']} stroke(s) were abandoned: not adapting from this page.")
    if panels and hasattr(arm, "calibration"):
        arm.photo_park_xy = (float(full_width), 0.0) if x_offset + panel_width / 2 < full_width / 2 else (0.0, 0.0)
    async with log.phase("photograph"):
        page = await arm.photograph()
    if corners := loop.get("camera_corners"):
        log.write("camera.jpg", page)
        log.write("crop_debug.jpg", crop_overlay(page, corners, total_rounds if panels else 1))
        page = rectify(page, corners, full_width, height)
    if panels:
        log.write("sheet.jpg", page)
        page = crop_panel(page, x_offset, panel_width, height)
    log.write("page.jpg", page)
    ink = ink_ratio(intended, page)
    log.write("ink.json", ink)
    next_warp, warp_metrics = warp, None
    if corners and warp is not None and complete:
        next_warp, warp_metrics = update_warp(
            warp, intended, page, panel_width, height, ink_ratio_value=ink["ink_ratio"]
        )
        log.write("warp.json", warp_metrics)
        if warp_metrics.get("updated"):
            console.show(
                f"Arm kinematics learned: mean ink error {warp_metrics['mean_error_mm']:.1f} mm "
                f"(scale {warp_metrics['measured_scale']}, shift {warp_metrics['measured_shift_mm']} mm) "
                f"-> compensating next round."
            )
    if corners and complete:
        adapt = adapt_arm(arm, intended, page, ink, warp_metrics)
        log.write("adapt.json", adapt)
        if hasattr(arm, "persist_z_shift"):
            arm.persist_z_shift(getattr(arm, "pen_longer_mm", 0.0) - prev_z_mm)
        if adapt["notes"]:
            console.show("Physical self-correction: " + "; ".join(adapt["notes"]))
    scoring = asyncio.create_task(score_page(log, models, config, page)) if loop["reference_image"] else None

    try:
        async with log.phase("guess"):
            votes = await models.guess(page, loop["guess_votes"]) if loop["guess_votes"] else []
        guesses = tally(votes, loop["subject"])
        log.write("guess.json", guesses)
        async with log.phase("critique"):
            critique, raw_critique = await models.critique(goal, intended, page, votes, history)
    except BaseException:
        if scoring:
            scoring.cancel()
        raise
    log.write("critique.json", raw_critique)
    next_prompt = typeable_text(critique.revised_prompt, loop["max_prompt_chars"], config["typing"]["typeable"])
    log.write("next_prompt.txt", next_prompt)
    console.show(f"\nRound {number}: {_guessed(guesses)} Ink {_times(ink['ink_ratio'])} the plan's.")
    console.show("Failures seen: " + "; ".join(critique.failures))
    return {
        "round": number,
        "goal": goal,
        "first_guesses": guesses["first_guesses"],
        "named_subject": guesses["named_subject"],
        "ink_ratio": ink["ink_ratio"],
        "next_prompt": next_prompt,
        "photo": page,
        "log": log,
        "scoring": scoring,
        "warp": next_warp,
    }


async def finish_round(result: dict, console: Console) -> None:
    """Wait for the round's reference score, if it has one, and show it.

    Called after the typing, so it never prints into the typed line.
    """
    scoring = result.pop("scoring")
    score = await scoring if scoring else None
    result |= {"likeness": score and score.likeness, "line_quality": score and score.line_quality}
    if score:
        console.show(
            f"Round {result['round']}: likeness {score.likeness}/10, lines {score.line_quality}/10. {score.reason}"
        )


def _times(ratio: float | None) -> str:
    return "?" if ratio is None else f"{ratio:.2f}x"


def _guessed(guesses: dict) -> str:
    if not guesses["first_guesses"]:
        return ""
    said = f"fresh viewers say {', '.join(guesses['first_guesses'])}."
    if guesses["named_subject"] is None:
        return said
    return f"{said} {guesses['named_subject']} of {len(guesses['first_guesses'])} name the {guesses['subject']}."


def load_round(directory: Path, models, config: dict) -> dict | None:
    """A round that got as far as its critique in an earlier run, read back from its files."""
    if not (directory / "next_prompt.txt").exists():
        return None
    log = RoundLog(directory, existing=True)
    page = (directory / "page.jpg").read_bytes()

    async def stored_or_new_score() -> Score:
        stored = directory / "score.json"
        return (
            Score.model_validate_json(stored.read_text())
            if stored.exists()
            else await score_page(log, models, config, page)
        )

    guesses = json.loads((directory / "guess.json").read_text())
    return {
        "round": int(directory.name.removeprefix("round_")),
        "goal": (directory / "goal.txt").read_text(),
        "first_guesses": guesses["first_guesses"],
        "named_subject": guesses["named_subject"],
        "ink_ratio": ink_ratio((directory / "plan.jpg").read_bytes(), page)["ink_ratio"],
        "next_prompt": (directory / "next_prompt.txt").read_text(),
        "photo": page,
        "log": log,
        "scoring": asyncio.create_task(stored_or_new_score()) if config["loop"]["reference_image"] else None,
    }


def _set_aside(directory: Path) -> None:
    """Keep an interrupted round's files, out of the way of its rerun."""
    attempt = 1
    while (target := directory.with_name(f"interrupted_{directory.name}_{attempt}")).exists():
        attempt += 1
    directory.rename(target)


def contact_sheet(rounds: list[dict]) -> bytes:
    """The rounds' pages side by side, each captioned with what it was guessed as and its measures."""
    photos = [Image.open(io.BytesIO(r["photo"])).convert("RGB") for r in rounds]
    height = max(p.height for p in photos)
    sheet = Image.new("RGB", (sum(p.width for p in photos), height + 64), "white")
    draw, x = ImageDraw.Draw(sheet), 0
    for result, photo in zip(rounds, photos):
        sheet.paste(photo, (x, 64))
        guessed = ", ".join(result["first_guesses"])
        measures = [f"ink {_times(result['ink_ratio'])}"]
        if result["likeness"] is not None:
            measures += [f"likeness {result['likeness']}", f"lines {result['line_quality']}"]
        font_sz = 14 if photo.width < 220 else 22
        sub_sz = 12 if photo.width < 220 else 18
        max_chars = max(12, int((photo.width - 14) / (font_sz * 0.55)))
        headline = f"R{result['round']}: {guessed}" if photo.width < 220 else f"Round {result['round']}: {guessed}"
        if len(headline) > max_chars:
            headline = headline[: max_chars - 1] + "…"
        draw.text((x + 6, 8), headline, fill="black", font_size=font_sz)
        draw.text((x + 6, 34), ", ".join(measures), fill="black", font_size=sub_sz)
        x += photo.width
    buffer = io.BytesIO()
    sheet.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


async def run_loop(
    arm: Arm,
    console: Console,
    models,
    config: dict,
    run_dir: Path,
    *,
    rounds: int,
    paste: bool,
    first_goal: str | None,
    resume: bool = False,
    panels: bool = False,
) -> list[dict]:
    """Round 1's goal comes from a human at the keyboard, or is typed by the arm when `first_goal` is given.

    With `resume`, `run_dir` is an earlier run that stopped part-way. Rounds that reached their critique
    are kept, and the run carries on from the first round that did not.
    """
    results: list[dict] = []
    goal = input_mode = None
    check_keys = config["typing"]["check_keys"]
    console.mirror = run_dir / "typing.txt"  # the line as typed so far, for the viewer
    if resume:
        for number in range(1, rounds + 1):
            if (kept := load_round(run_dir / f"round_{number}", models, config)) is None:
                break
            await finish_round(kept, console)
            results.append(kept)
        interrupted = run_dir / f"round_{len(results) + 1}"
        if (interrupted / "goal.txt").exists():
            # This round's goal had already reached the console, so it is not typed again.
            goal = (interrupted / "goal.txt").read_text()
            mode_file = interrupted / "input_mode.txt"
            input_mode = mode_file.read_text() if mode_file.exists() else "arm"
            console.show(f"Resuming round {len(results) + 1} with its goal: {goal}")
        if interrupted.exists():
            _set_aside(interrupted)
    else:
        run_dir.mkdir(parents=True)
        shutil.copy(ROOT / "config.toml", run_dir / "config.toml")
        if "line_mm" in config.get("pen", {}):  # the pen as used: `--pen` and a measured width are not in config.toml
            (run_dir / "pen.json").write_text(json.dumps(config["pen"], indent=2))
        shutil.copytree(PROMPTS, run_dir / "prompts")

    warp = Warp.identity()
    for number in range(len(results) + 1, rounds + 1):
        if goal is None and results:
            previous = results[-1]
            async with previous["log"].phase("type"):
                goal, input_mode = await next_goal(console, arm, previous["next_prompt"], paste, check_keys)
        elif goal is None and first_goal is None:
            console.show("Type the goal and press Enter.")
            goal, input_mode = await console.read_goal(), "human"
        elif goal is None:
            goal, input_mode = await next_goal(console, arm, first_goal, paste, check_keys)

        history = [history_line(earlier) for earlier in results]
        result = await run_round(
            number,
            goal,
            input_mode,
            run_dir,
            arm,
            console,
            models,
            config,
            history,
            warp=warp,
            panels=panels,
            total_rounds=rounds,
        )
        if result.get("warp") is not None:
            warp = result["warp"]
        results.append(result)
        goal = None
        try:
            if number < rounds:
                # The arm types while a reference score, if there is one, is still being worked out.
                async with result["log"].phase("type"):
                    goal, input_mode = await next_goal(console, arm, result["next_prompt"], paste, check_keys)
        except BaseException:
            if result["scoring"]:
                result["scoring"].cancel()
            raise
        await finish_round(result, console)

    (run_dir / "side_by_side.jpg").write_bytes(contact_sheet(results))
    keys = ("round", "goal", "first_guesses", "named_subject", "ink_ratio", "likeness", "line_quality", "next_prompt")
    (run_dir / "summary.json").write_text(json.dumps([{key: r[key] for key in keys} for r in results], indent=2))
    return results
