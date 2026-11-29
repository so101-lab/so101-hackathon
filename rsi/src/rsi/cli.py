import argparse
import asyncio
import contextlib
import io
import json
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from rsi.arm import MockArm
from rsi.config import ROOT, load_config
from rsi.console import Console
from rsi.keyboard import typeable_text
from rsi.loop import run_loop
from rsi.page import CORNER_ORDER, load_corners
from rsi.pen import MEASURED, apply_pen, describe, measure, report

BACKENDS = ("mock", "rua-sim", "real")


@contextlib.asynccontextmanager
async def open_arm(
    backend: str, config: dict, console: Console, *, require_keys: bool = True, check_reach: bool = True
):
    if backend == "mock":
        yield MockArm(console, config)
        return
    from rsi.rua_arm import RuaArm  # needs the rua extra

    async with RuaArm.connect(
        config, config["backends"][backend], console, require_keys=require_keys, check_reach=check_reach
    ) as arm:
        yield arm


def backend_config(backend: str, pen: str | None = None, camera: str | None = None) -> dict:
    """The config with the pen applied, the backend's own loop settings and its camera corners, if it has any."""
    config = load_config()
    print(describe(apply_pen(config, ROOT, pen)), flush=True)
    settings = config["backends"].get(backend, {})
    if camera is not None and backend in config["backends"]:
        settings["camera"] = camera
    for section in ("loop", "drawing", "pen", "tidy"):
        config[section] |= settings.get(section, {})
    if cal_file := settings.get("calibration"):
        cal_path = ROOT / cal_file
        if cal_path.is_file():
            cal_data = json.loads(cal_path.read_text())
            if cal_drawing := cal_data.get("drawing"):
                config["drawing"] |= cal_drawing
    if corners_file := settings.get("camera_corners"):
        config["loop"]["camera_corners"] = load_corners(ROOT / corners_file)
        if config["loop"]["camera_corners"] is None:
            print(
                f"No {corners_file}: the critic and scorer will see the whole camera frame. Run `rsi corners`.",
                flush=True,
            )
    return config


async def mark_corners(args: argparse.Namespace) -> None:
    """Draw a tick at each corner of the drawing area and save the camera frame to click them on."""
    config = backend_config(args.backend, args.pen, args.camera)
    width, height, tick = config["drawing"]["width_mm"], config["drawing"]["height_mm"], 10
    ticks = [
        [(tick, 0), (0, 0), (0, tick)],
        [(width - tick, 0), (width, 0), (width, tick)],
        [(width, height - tick), (width, height), (width - tick, height)],
        [(0, height - tick), (0, height), (tick, height)],
    ]
    console = Console()
    console.listen_to_stdin()
    await console.wait_for_enter("Put a sheet down, then press Enter. The arm draws a tick at each corner.")
    async with open_arm(args.backend, config, console, require_keys=False) as arm:
        for stroke in ticks:
            await arm.draw_polyline(stroke)
        frame = await arm.photograph()
    out = ROOT / "calibration" / "camera_frame.jpg"
    out.write_bytes(frame)
    downloads_out = Path.home() / "Downloads" / "camera_frame.jpg"
    if downloads_out.parent.is_dir():
        downloads_out.write_bytes(frame)
    console.show(
        f"Saved {out} (and {downloads_out}). Open scripts/page_corners.html, load that frame, click the four tick corners "
        f"({', '.join(CORNER_ORDER)}), and save the result as calibration/camera.json."
    )


async def run(args: argparse.Namespace) -> None:
    config = backend_config(args.backend, args.pen, args.camera)
    if args.subject is not None:
        config["loop"]["subject"] = args.subject.lower()
    if args.reference is not None:
        config["loop"]["reference_image"] = args.reference
    if args.planner is not None:
        config["loop"]["planner"] = args.planner
    from rsi.adapt import panel_bounds
    from rsi.models import Models

    rounds = args.rounds or config["loop"]["rounds"]
    model_config = config
    if args.panels and rounds > 1:
        _, panel_width = panel_bounds(1, rounds, config["drawing"]["width_mm"])
        model_config = {**config, "drawing": {**config["drawing"], "width_mm": panel_width}}
    models = Models(model_config, args.provider or config["models"]["provider"])
    console = Console()
    console.listen_to_stdin()
    first_goal = None
    if args.type_first:
        first_goal = typeable_text(
            Path(args.type_first).read_text(), config["loop"]["max_prompt_chars"], config["typing"]["typeable"]
        )
    paste = args.paste or config["typing"]["paste_instead_of_type"]
    run_dir = Path(args.resume).resolve() if args.resume else _run_dir(config, args.name)
    async with open_arm(args.backend, config, console, require_keys=not paste or bool(first_goal)) as arm:
        await run_loop(
            arm,
            console,
            models,
            config,
            run_dir,
            rounds=args.rounds or config["loop"]["rounds"],
            paste=paste,
            first_goal=first_goal,
            resume=bool(args.resume),
            panels=args.panels,
        )
    console.show(f"Logs: {run_dir}")


def _run_dir(config: dict, name: str | None) -> Path:
    return ROOT / config["loop"]["runs_dir"] / (datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{name}" if name else ""))


async def plot_file(args: argparse.Namespace) -> None:
    """The arm as a pen plotter: draw a strokes file, or the test card, with no model."""
    from rsi.plot import load_strokes, make_test_card, plot

    config = backend_config(args.backend, args.pen, args.camera)
    drawing = config["drawing"]
    if args.test_card:
        strokes, name = make_test_card(drawing["width_mm"], drawing["height_mm"]), "test-card"
    elif args.strokes:
        strokes, name = load_strokes(Path(args.strokes)), Path(args.strokes).stem
    else:
        raise SystemExit("Give a strokes file, or --test-card.")
    console = Console()
    console.listen_to_stdin()
    run_dir = _run_dir(config, f"plot-{args.name or name}")
    async with open_arm(args.backend, config, console, require_keys=False) as arm:
        await plot(strokes, arm, console, config, run_dir, clean_up=not args.as_is)
    if args.test_card:
        try:
            found = measure((run_dir / "page.jpg").read_bytes(), drawing["width_mm"], drawing["height_mm"])
        except SystemExit as cannot:
            console.show(f"Pen not measured: {cannot}")
            return
        console.show(report(found))
        console.show(f"To use this width: rsi pen --measure {run_dir} --pen {config['pen']['name']}")


def fetch_quickdraw(args: argparse.Namespace) -> None:
    """Download Quick, Draw! doodles as strokes files for `rsi plot` and pages for `rsi guess`."""
    from rsi.quickdraw import ATTRIBUTION, fetch

    config = load_config()
    apply_pen(config, ROOT, args.pen)
    for category in args.categories:
        index = fetch(
            category,
            ROOT / args.out,
            config,
            recognised=args.recognised,
            unrecognised=args.unrecognised,
            max_strokes=args.max_strokes or config["loop"]["max_strokes"],
            margin_mm=args.margin,
            skip=args.skip,
            file=Path(args.file) if args.file else None,
        )
        recognised = sum(entry["recognised"] for entry in index)
        folder = ROOT / args.out / category.replace(" ", "_")
        print(f"{category}: {recognised} recognised and {len(index) - recognised} unrecognised doodles in {folder}")
    print(f"Credit: {ATTRIBUTION}")


async def screen_subjects(args: argparse.Namespace) -> None:
    """Which subjects leave the loop room to improve? Round 1 only, with no arm: plan, render, guess.

    A subject every viewer names at once has nowhere to go. One that viewers take for the same look-alike
    gives the critic something to say. The page is the mock's render, so real ink will be harder to read.
    """
    from collections import Counter

    from rsi.arm import render_page
    from rsi.loop import RoundLog, names_subject, planned_strokes, tally
    from rsi.models import Models
    from rsi.quickdraw import contact_sheet
    from rsi.tidy import tidy

    config = load_config()
    print(describe(apply_pen(config, ROOT, args.pen)))
    if args.planner is not None:
        config["loop"]["planner"] = args.planner
    subjects = args.subjects or [
        line.strip()
        for line in (ROOT / "reference" / "subjects.txt").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    models = Models(config, args.provider or config["models"]["provider"])
    votes = args.votes or config["loop"]["guess_votes"]
    run_dir = _run_dir(config, "screen")
    results, pages = [], []
    for subject in subjects:
        named, wrong = 0, Counter()
        for repeat in range(1, args.repeats + 1):
            log = RoundLog(run_dir / f"{subject.replace(' ', '_')}_{repeat}")
            strokes = await planned_strokes(f"draw a {subject}", models, config, log)
            strokes = tidy(strokes, config["tidy"], config["drawing"]["corner_split_degrees"])
            page = render_page(strokes, config, with_faults=True)
            log.write("page.jpg", page)
            guesses = tally(await models.guess(page, votes), subject.lower())
            log.write("guess.json", guesses)
            named += guesses["named_subject"]
            wrong.update(g for g in guesses["first_guesses"] if not names_subject(g, subject.lower()))
            if repeat == 1:
                pages.append((page, f"{subject}: {', '.join(guesses['first_guesses'])}"[:48]))
        asked = votes * args.repeats
        results.append({"subject": subject, "named": named, "asked": asked, "taken_for": wrong.most_common(3)})
        taken = ", ".join(f"{guess} x{count}" for guess, count in wrong.most_common(3)) or "nothing else"
        print(f"{subject:14} named {named} of {asked}; taken for: {taken}", flush=True)
    (run_dir / "screen.json").write_text(json.dumps(sorted(results, key=lambda r: r["named"] / r["asked"]), indent=2))
    (run_dir / "sheet.jpg").write_bytes(contact_sheet(pages))
    print(f"Pages and guesses: {run_dir}. Look for subjects named by few, and taken for the same thing each time.")


async def picture_to_strokes(args: argparse.Namespace) -> None:
    """A picture, from the picture model or a file, traced into a strokes file for `rsi plot`."""
    from PIL import Image

    from rsi.arm import render_page
    from rsi.picture import as_png, trace

    config = load_config()
    print(describe(apply_pen(config, ROOT, args.pen)))
    drawing = config["drawing"]
    if args.from_file:
        picture, name = Path(args.from_file).read_bytes(), Path(args.from_file).stem
    elif args.goal:
        from rsi.models import Models

        models = Models(config, args.provider or config["models"]["provider"])
        picture, name = await models.picture(args.goal), "-".join(args.goal.lower().split())[:40]
    else:
        raise SystemExit('Give a goal, e.g. rsi picture "a cat", or a picture file with --from.')
    strokes, traced = trace(
        picture,
        drawing["width_mm"],
        drawing["height_mm"],
        drawing["marker_width_mm"],
        args.max_strokes or config["loop"]["max_strokes"],
    )
    # With no --out, the files go under runs/, which git ignores.
    out = Path(args.out) if args.out else ROOT / config["loop"]["runs_dir"] / "pictures" / f"{name}_strokes.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(strokes))
    if not args.from_file:
        out.with_name(f"{name}_picture.png").write_bytes(as_png(picture))
    # The picture and its trace side by side, at the page's size.
    drawn = Image.open(io.BytesIO(render_page(strokes, config)))
    source = Image.open(io.BytesIO(picture)).convert("RGB")
    source.thumbnail(drawn.size)
    both = Image.new("RGB", (drawn.width * 2 + 12, drawn.height), "white")
    both.paste(source, ((drawn.width - source.width) // 2, (drawn.height - source.height) // 2))
    both.paste(drawn, (drawn.width + 12, 0))
    both.save(out.with_suffix(".jpg"), quality=90)
    print(f"{traced['kept']} strokes kept of {traced['paths']} paths; {traced['left_out_mm']} mm of line left out.")
    print(f"Picture and trace side by side: {out.with_suffix('.jpg')}")
    print(f"Draw it with: rsi plot {out}")


def view(args: argparse.Namespace) -> None:
    """Serve the viewer page: the newest run as it happens, read from its log folder."""
    from rsi.view import make_server

    runs_dir = ROOT / load_config()["loop"]["runs_dir"]
    server = make_server(runs_dir, args.port, Path(args.run).resolve() if args.run else None)
    print(f"Viewer: http://127.0.0.1:{args.port}  (Ctrl-C to stop). It follows {args.run or 'the newest run'}.")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


async def refine_sketch(args: argparse.Namespace) -> None:
    """A person's sketch (a strokes file from scripts/air_trace.html) redrawn cleanly by the planner model."""
    from PIL import Image

    from rsi.arm import render_page
    from rsi.models import Models
    from rsi.plot import load_strokes
    from rsi.strokes import clip_strokes

    config = load_config()
    print(describe(apply_pen(config, ROOT, args.pen)))
    drawing, loop = config["drawing"], config["loop"]
    source = Path(args.strokes)
    sketch = [[(round(x, 1), round(y, 1)) for x, y in stroke] for stroke in load_strokes(source)]
    before = render_page(sketch, config)
    models = Models(config, args.provider or config["models"]["provider"])
    plan, _ = await models.refine(before, sketch, args.note or "")
    refined = clip_strokes(
        [[(p.x, p.y) for p in stroke.points] for stroke in plan.strokes],
        drawing["width_mm"],
        drawing["height_mm"],
        loop["max_strokes"],
        loop["max_points_per_stroke"],
    )
    out = Path(args.out) if args.out else source.with_name(f"{source.stem}_refined.json")
    out.write_text(json.dumps(refined))
    pages = [Image.open(io.BytesIO(jpeg)) for jpeg in (before, render_page(refined, config))]
    both = Image.new("RGB", (pages[0].width * 2 + 12, pages[0].height), "lightgray")
    both.paste(pages[0], (0, 0))
    both.paste(pages[1], (pages[0].width + 12, 0))
    both.save(out.with_suffix(".jpg"), quality=90)
    print(f"{len(sketch)} strokes in, {len(refined)} out. Sketch and redraw side by side: {out.with_suffix('.jpg')}")
    print(f"Draw it with: rsi plot {out}")


def show_or_measure_pen(args: argparse.Namespace) -> None:
    """Show the pen in use, or read a pen's line width off a plotted test card and save it."""
    config = load_config()
    if not args.measure:
        print(describe(apply_pen(config, ROOT, args.pen)))
        print(f"Listed pens: {', '.join(config['pens'])}")
        return
    name = args.pen or config["pen"]["name"]
    run = Path(args.measure)
    page = run / "page.jpg" if run.is_dir() else run
    found = measure(page.read_bytes(), config["drawing"]["width_mm"], config["drawing"]["height_mm"])
    print(report(found))
    (ROOT / MEASURED).write_text(json.dumps({"name": name, "measured_from": str(page)} | found, indent=2))
    print(f'Saved to {MEASURED} for the pen "{name}".')
    print(describe(apply_pen(config, ROOT, name)))
    if name not in config["pens"]:
        print(f'"{name}" is not listed in config.toml, so it draws with press_mm 0. Use it with --pen {name}.')


async def guess_pages(args: argparse.Namespace) -> None:
    """Show pictures to the blind guessers, with no arm: what do they say, and do they say it every time?"""
    from PIL import Image

    from rsi.loop import tally
    from rsi.models import Models

    config = load_config()
    models = Models(config, args.provider or config["models"]["provider"])
    votes = args.votes or config["loop"]["guess_votes"]
    subject = (args.subject or "").lower()
    results = []
    for image in args.images:
        buffer = io.BytesIO()
        Image.open(image).convert("RGB").save(buffer, "JPEG", quality=90)
        for repeat in range(1, args.repeats + 1):
            guesses = tally(await models.guess(buffer.getvalue(), votes), subject)
            named = (
                "" if guesses["named_subject"] is None else f"  [{guesses['named_subject']} of {votes} say {subject}]"
            )
            print(f"{Path(image).name}  #{repeat}: {', '.join(guesses['first_guesses'])}{named}", flush=True)
            results.append({"image": str(image), "repeat": repeat} | guesses)
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=2))
    if subject and results:
        total = sum(result["named_subject"] for result in results)
        print(f"{total} of {votes * len(results)} first guesses name the {subject}.")


async def find_pen_contact(args: argparse.Namespace) -> None:
    """Lower the pen in small steps until the camera detects fresh ink, and save that flat Z to calibration."""
    config = backend_config(args.backend, args.pen, args.camera)
    console = Console()
    console.listen_to_stdin()
    cam = args.camera or "wrist"
    cal_path = ROOT / config["backends"][args.backend]["calibration"]
    await console.wait_for_enter(
        f"Put paper under the arm, then press Enter. Stepping down {args.step_mm:.0f} mm at a time using camera '{cam}'."
    )
    async with open_arm(args.backend, config, console, require_keys=False, check_reach=False) as arm:
        await arm.find_contact(
            cal_path,
            camera=cam,
            start_mm=args.start_mm,
            step_mm=args.step_mm,
            max_drop_mm=args.max_drop_mm,
            ink_threshold_px=args.threshold,
            plane=args.plane,
        )


async def setup_real(args: argparse.Namespace) -> None:
    """All-in-one real-arm paper registration: teach corners -> auto-fit reachable area -> level Z -> mark camera crop."""
    import webbrowser

    from rsi.calibration import taught_page_size_mm
    from rsi.page import crop_overlay
    from rsi.rua_arm import teach

    backend = args.backend
    config = backend_config(backend, args.pen, args.camera)
    cal_path = ROOT / config["backends"][backend]["calibration"]
    cam = args.camera or config["backends"][backend].get("camera") or "overhead"
    typing = config["typing"]

    if not args.skip_teach:
        print("\n=== Step 1/4: Teach 3 corners of the paper ===", flush=True)
        await teach(cal_path, typing["taught_keys"], typing["layout"], page_only=True)

    raw = json.loads(cal_path.read_text())
    taught_w, taught_h = taught_page_size_mm(raw["page"])
    print(f"\n=== Step 2/4: Auto-fitting reachable drawing area (taught {taught_w:.0f} x {taught_h:.0f} mm) ===", flush=True)
    console = Console()
    console.listen_to_stdin()
    async with open_arm(backend, config, console, require_keys=False, check_reach=False) as arm:
        fitted = await arm.fit_reachable_area(taught_w, taught_h, margin_mm=args.margin_mm)
    raw["drawing"] = fitted
    cal_path.write_text(json.dumps(raw, indent=2))
    print(
        f"Fitted reachable area: {fitted['width_mm']} x {fitted['height_mm']} mm "
        f"(offset {fitted['offset_mm']} mm) -> saved to {cal_path}",
        flush=True,
    )

    config = backend_config(backend, args.pen, args.camera)
    if not args.skip_touch:
        print("\n=== Step 3/4: Auto-leveling Z plane (3-point touch probe) ===", flush=True)
        await console.wait_for_enter("Put a sheet down for the 3-point Z probe, then press Enter.")
        async with open_arm(backend, config, console, require_keys=False, check_reach=False) as arm:
            await arm.find_contact(
                cal_path,
                camera=cam,
                start_mm=args.start_mm,
                step_mm=args.step_mm,
                max_drop_mm=args.max_drop_mm,
                ink_threshold_px=args.threshold,
                plane=True,
                use_corners=False,
            )
        # Re-fit reachable area at the newly leveled Z plane so lift_mm stays in reach.
        raw = json.loads(cal_path.read_text())
        config = backend_config(backend, args.pen, args.camera)
        async with open_arm(backend, config, console, require_keys=False, check_reach=False) as arm:
            fitted = await arm.fit_reachable_area(taught_w, taught_h, margin_mm=args.margin_mm)
        raw["drawing"] = fitted
        cal_path.write_text(json.dumps(raw, indent=2))
        print(
            f"Confirmed reachable area at leveled Z: {fitted['width_mm']} x {fitted['height_mm']} mm "
            f"(offset {fitted['offset_mm']} mm)",
            flush=True,
        )

    print("\n=== Step 4/4: Marking 4 drawing-area corners for camera crop ===", flush=True)
    config = backend_config(backend, args.pen, args.camera)
    width, height, tick = config["drawing"]["width_mm"], config["drawing"]["height_mm"], 10
    ticks = [
        [(tick, 0), (0, 0), (0, tick)],
        [(width - tick, 0), (width, 0), (width, tick)],
        [(width, height - tick), (width, height), (width - tick, height)],
        [(0, height - tick), (0, height), (tick, height)],
    ]
    await console.wait_for_enter("Put a fresh sheet down (or keep this one), then press Enter to mark the 4 corners.")
    async with open_arm(backend, config, console, require_keys=False) as arm:
        for stroke in ticks:
            await arm.draw_polyline(stroke)
        frame = await arm.photograph()

    out = ROOT / "calibration" / "camera_frame.jpg"
    out.write_bytes(frame)
    downloads_out = Path.home() / "Downloads" / "camera_frame.jpg"
    if downloads_out.parent.is_dir():
        downloads_out.write_bytes(frame)

    corners_html = ROOT / "scripts" / "page_corners.html"
    webbrowser.open(corners_html.as_uri())
    console.show(
        f"Saved {out} (and {downloads_out}).\n"
        f"In the browser ({corners_html}), load camera_frame.jpg, click the 4 drawn corner ticks "
        f"({', '.join(CORNER_ORDER)}), and save as calibration/camera.json."
    )
    await console.wait_for_enter("Press Enter after saving calibration/camera.json to verify the crop.")
    corners = load_corners(ROOT / config["backends"][backend]["camera_corners"])
    if corners:
        debug_path = ROOT / "calibration" / "crop_debug.jpg"
        debug_path.write_bytes(crop_overlay(frame, corners, panels=config["loop"]["rounds"]))
        console.show(f"Verified calibration/camera.json! Saved crop preview to {debug_path}. Ready for `rsi run`.")
    else:
        console.show("calibration/camera.json not found yet — save it from page_corners.html before running `rsi run`.")


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(prog="rsi")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="Run the draw → critique → type loop")
    run_parser.add_argument("--backend", choices=BACKENDS, default="mock")
    run_parser.add_argument("--rounds", type=int, help="Default: loop.rounds in config.toml")
    run_parser.add_argument("--provider", choices=["gemini", "openai"], help="Default: models.provider in config.toml")
    run_parser.add_argument("--name", help="Suffix for the run's log folder, e.g. a condition label")
    run_parser.add_argument(
        "--subject", help='What the round 1 goal asks for, e.g. "cat": counts the guesses naming it'
    )
    run_parser.add_argument("--reference", metavar="IMAGE", help="Also score each page against this picture")
    run_parser.add_argument("--pen", help="The pen in the gripper. Default: pen.name in config.toml")
    run_parser.add_argument(
        "--planner", choices=["strokes", "picture"], help="picture: a picture model draws, code traces it"
    )
    run_parser.add_argument("--paste", action="store_true", help="Paste each next goal instead of typing it")
    run_parser.add_argument(
        "--panels",
        action="store_true",
        help="Split the sheet into N equal side-by-side panels (1 per round) on a single page",
    )
    run_parser.add_argument("--camera", help="Override the backend's RUA camera name (pass '' to skip camera)")
    run_parser.add_argument(
        "--type-first", metavar="FILE", help="The arm types this file's text as round 1's goal (stage version)"
    )
    run_parser.add_argument(
        "--resume", metavar="RUN_DIR", help="Carry on a run that stopped: keeps its finished rounds, redoes the rest"
    )
    corners_parser = commands.add_parser("corners", help="Mark the drawing area's corners for the camera crop")
    corners_parser.add_argument("--backend", choices=BACKENDS, default="real")
    corners_parser.add_argument("--pen")
    corners_parser.add_argument("--camera", help="Override the backend's RUA camera name")
    teach_parser = commands.add_parser("teach", help="Teach the page corners (and optionally keys) on the real arm")
    teach_parser.add_argument("--out", default="calibration/real.json")
    teach_parser.add_argument("--page-only", action="store_true", help="Teach only the 3 page corners (no keyboard)")
    touch_parser = commands.add_parser(
        "touch", help="Auto-find pen contact height using camera ink feedback and save flat Z"
    )
    touch_parser.add_argument("--backend", choices=("real", "rua-sim"), default="real")
    touch_parser.add_argument("--camera", default="overhead", help="RUA camera to watch for fresh ink (default: overhead)")
    touch_parser.add_argument("--start-mm", type=float, default=8.0, help="Starting Z offset above current page Z (mm)")
    touch_parser.add_argument("--step-mm", type=float, default=2.0, help="Step downward per probe (mm)")
    touch_parser.add_argument("--max-drop-mm", type=float, default=30.0, help="Maximum total drop before stopping (mm)")
    touch_parser.add_argument("--threshold", type=int, default=12, help="New dark pixels required to detect ink")
    touch_parser.add_argument(
        "--plane",
        action="store_true",
        help="Probe 3 spaced points on the sheet and fit a tilted Z plane instead of a single flat Z",
    )
    touch_parser.add_argument("--pen", help="The pen in the gripper. Default: pen.name in config.toml")
    setup_parser = commands.add_parser(
        "setup", help="All-in-one paper calibration: teach corners, auto-fit reach, level Z plane, mark camera corners"
    )
    setup_parser.add_argument("--backend", choices=("real", "rua-sim"), default="real")
    setup_parser.add_argument("--camera", help="Override the backend's RUA camera name")
    setup_parser.add_argument("--pen", help="The pen in the gripper. Default: pen.name in config.toml")
    setup_parser.add_argument("--margin-mm", type=float, default=5.0, help="Margin inside the taught corners (mm)")
    setup_parser.add_argument("--skip-teach", action="store_true", help="Reuse existing taught corners in calibration")
    setup_parser.add_argument("--skip-touch", action="store_true", help="Skip the 3-point Z plane probe")
    setup_parser.add_argument("--start-mm", type=float, default=8.0, help="Starting Z offset for touch probe (mm)")
    setup_parser.add_argument("--step-mm", type=float, default=2.0, help="Step downward per probe (mm)")
    setup_parser.add_argument("--max-drop-mm", type=float, default=30.0, help="Maximum total drop (mm)")
    setup_parser.add_argument("--threshold", type=int, default=12, help="New dark pixels required to detect ink")
    plot_parser = commands.add_parser("plot", help="Draw a strokes file or the test card, with no model")
    plot_parser.add_argument(
        "strokes", nargs="?", help="JSON list of strokes, each a list of [x, y] in drawing-area mm"
    )
    plot_parser.add_argument("--test-card", action="store_true", help="Lines, circles, corners and corner crosses")
    plot_parser.add_argument("--backend", choices=BACKENDS, default="mock")
    plot_parser.add_argument("--as-is", action="store_true", help="Skip the stroke clean-up (tidy)")
    plot_parser.add_argument("--pen", help="The pen in the gripper. Default: pen.name in config.toml")
    plot_parser.add_argument("--camera", help="Override the backend's RUA camera name (pass '' to skip camera)")
    plot_parser.add_argument("--name", help="Suffix for the log folder. Default: the file's name")
    quickdraw_parser = commands.add_parser("quickdraw", help="Download Quick, Draw! doodles as strokes and pages")
    quickdraw_parser.add_argument("categories", nargs="+", help='Quick, Draw! words, e.g. cat house "hot air balloon"')
    quickdraw_parser.add_argument("--recognised", type=int, default=6, help="Doodles Google's classifier named")
    quickdraw_parser.add_argument("--unrecognised", type=int, default=6, help="Doodles it did not name")
    quickdraw_parser.add_argument("--max-strokes", type=int, help="Default: loop.max_strokes in config.toml")
    quickdraw_parser.add_argument("--margin", type=float, default=8.0, help="White space round the doodle, in mm")
    quickdraw_parser.add_argument(
        "--skip", type=int, default=0, help="Pass over this many doodles first, for a new set"
    )
    quickdraw_parser.add_argument("--out", default="reference/quickdraw")
    quickdraw_parser.add_argument("--file", help="Read a local .ndjson in place of downloading (one category)")
    quickdraw_parser.add_argument("--pen", help="Render the pages with this pen's line width")
    pen_parser = commands.add_parser("pen", help="Show the pen in use, or measure one from a plotted test card")
    pen_parser.add_argument("--pen", help="Default: pen.name in config.toml")
    pen_parser.add_argument("--measure", metavar="RUN", help="A `rsi plot --test-card` run folder, or its page.jpg")
    screen_parser = commands.add_parser("screen", help="Round 1 only, no arm: which subjects leave room to improve?")
    screen_parser.add_argument("subjects", nargs="*", help="Default: the list in reference/subjects.txt")
    screen_parser.add_argument("--votes", type=int, help="Guessers per page. Default: loop.guess_votes")
    screen_parser.add_argument("--repeats", type=int, default=1, help="Plan each subject this many times")
    screen_parser.add_argument("--planner", choices=["strokes", "picture"])
    screen_parser.add_argument("--pen")
    screen_parser.add_argument("--provider", choices=["gemini", "openai"])
    picture_parser = commands.add_parser(
        "picture", help="Trace a picture, from the picture model or a file, into strokes"
    )
    picture_parser.add_argument("goal", nargs="?", help='What the picture model should draw, e.g. "a cat"')
    picture_parser.add_argument("--from", dest="from_file", metavar="FILE", help="Trace this picture file; no model")
    picture_parser.add_argument("--max-strokes", type=int, help="Default: loop.max_strokes in config.toml")
    picture_parser.add_argument("--out", help="The strokes file to write")
    picture_parser.add_argument("--pen")
    picture_parser.add_argument("--provider", choices=["gemini", "openai"])
    view_parser = commands.add_parser("view", help="Serve the viewer page for the screen beside the arm")
    view_parser.add_argument("--port", type=int, default=8778)
    view_parser.add_argument("--run", metavar="RUN_DIR", help="Show this run. Default: follow the newest run")
    refine_parser = commands.add_parser("refine", help="Have the planner model redraw a person's sketch cleanly")
    refine_parser.add_argument("strokes", help="A strokes file, e.g. trace.json from scripts/air_trace.html")
    refine_parser.add_argument("--note", help='What the sketch shows, e.g. "a cat"')
    refine_parser.add_argument("--out", help="Default: <strokes>_refined.json next to the sketch")
    refine_parser.add_argument("--pen")
    refine_parser.add_argument("--provider", choices=["gemini", "openai"])
    guess_parser = commands.add_parser("guess", help="Ask the blind guessers what pictures show, with no arm")
    guess_parser.add_argument("images", nargs="+")
    guess_parser.add_argument("--subject", help="Count the first guesses that name it")
    guess_parser.add_argument("--votes", type=int, help="Default: loop.guess_votes in config.toml")
    guess_parser.add_argument(
        "--repeats", type=int, default=1, help="Ask this many times per picture, to see the noise"
    )
    guess_parser.add_argument("--provider", choices=["gemini", "openai"])
    guess_parser.add_argument("--out", help="Also write the guesses to this JSON file")
    args = parser.parse_args()
    if args.command == "run":
        asyncio.run(run(args))
        return
    if args.command == "plot":
        asyncio.run(plot_file(args))
        return
    if args.command == "quickdraw":
        fetch_quickdraw(args)
        return
    if args.command == "pen":
        show_or_measure_pen(args)
        return
    if args.command == "screen":
        asyncio.run(screen_subjects(args))
        return
    if args.command == "picture":
        asyncio.run(picture_to_strokes(args))
        return
    if args.command == "view":
        view(args)
        return
    if args.command == "refine":
        asyncio.run(refine_sketch(args))
        return
    if args.command == "guess":
        asyncio.run(guess_pages(args))
        return
    if args.command == "corners":
        asyncio.run(mark_corners(args))
        return
    if args.command == "touch":
        asyncio.run(find_pen_contact(args))
        return
    if args.command == "setup":
        asyncio.run(setup_real(args))
        return
    from rsi.rua_arm import teach

    typing = load_config()["typing"]
    asyncio.run(teach(ROOT / args.out, typing["taught_keys"], typing["layout"], page_only=args.page_only))
