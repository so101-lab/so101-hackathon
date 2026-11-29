"""The viewer: a read-only web page of a run as it happens, for the screen beside the arm and for the video.

It only reads the run's log folder. The loop does not know it exists, so it cannot slow or break a take.
`rsi view` serves the page (scripts/viewer.html), the newest run's state as JSON, and the run's pictures.
"""

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from rsi.config import ROOT

PAGE = ROOT / "scripts" / "viewer.html"


def _text(path: Path) -> str | None:
    return path.read_text().strip() if path.is_file() else None


def _json(path: Path):
    """A JSON file, or None while it is missing or half-written."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return json.loads(data) if isinstance(data, str) else data


def _picture(run_dir: Path, path: Path) -> str | None:
    """The picture's address, changing whenever the file does so the browser reloads it."""
    if not path.is_file():
        return None
    return f"/file/{run_dir.name}/{path.relative_to(run_dir).as_posix()}?t={path.stat().st_mtime_ns}"


def _stage(run_dir: Path, directory: Path) -> dict:
    """One round's folder, or a plot's, as the page shows it. Missing files are simply not there yet."""
    guesses, critique, ink = (_json(directory / name) or {} for name in ("guess.json", "critique.json", "ink.json"))
    score = _json(directory / "score.json") or {}
    timings = _json(directory / "timings.json") or {}
    adapt = _json(directory / "adapt.json") or {}
    warp = _json(directory / "warp.json") or {}
    return {
        "goal": _text(directory / "goal.txt"),
        "typed_by": _text(directory / "input_mode.txt"),
        "doing": _text(directory / "phase.txt") or None,
        "plan": _picture(run_dir, directory / "plan.jpg"),
        "page": _picture(run_dir, directory / "page.jpg"),
        "picture": _picture(run_dir, directory / "picture.png"),
        "guesses": guesses.get("first_guesses"),
        "named_subject": guesses.get("named_subject"),
        "subject": guesses.get("subject"),
        "failures": critique.get("failures"),
        "adapt_notes": adapt.get("notes") or [],
        "warp_updated": bool(warp.get("updated")),
        "warp_error_mm": warp.get("mean_error_mm"),
        "next_prompt": _text(directory / "next_prompt.txt"),
        "ink_ratio": ink.get("ink_ratio"),
        "likeness": score.get("likeness"),
        "seconds": {name: phase["seconds"] for name, phase in timings.items()},
    }


def run_state(run_dir: Path) -> dict:
    """Everything the page shows for one run, read from its log folder."""
    rounds = sorted(
        (d for d in run_dir.glob("round_*") if d.name.removeprefix("round_").isdigit()),
        key=lambda d: int(d.name.removeprefix("round_")),
    )
    stages = [{"title": f"Round {d.name.removeprefix('round_')}"} | _stage(run_dir, d) for d in rounds]
    if not stages and (run_dir / "plan.jpg").is_file():  # `rsi plot` logs straight into the run folder
        stages = [{"title": "Plot"} | _stage(run_dir, run_dir)]
    return {
        "run": run_dir.name,
        "pen": _json(run_dir / "pen.json"),
        "typing": _text(run_dir / "typing.txt") or "",
        "stages": stages,
        "side_by_side": _picture(run_dir, run_dir / "side_by_side.jpg"),
    }


def latest_run(runs_dir: Path) -> Path | None:
    runs = [d for d in runs_dir.iterdir() if d.is_dir()] if runs_dir.is_dir() else []
    return max(runs, key=lambda d: d.stat().st_mtime_ns, default=None)


def make_server(runs_dir: Path, port: int, run: Path | None = None) -> ThreadingHTTPServer:
    """A server on this machine only. With no `run`, the page follows the newest run."""
    runs_dir = run.resolve().parent if run else runs_dir.resolve()  # a named run may live outside the runs folder

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = unquote(urlparse(self.path).path)
            if path == "/":
                self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/state":
                shown = run or latest_run(runs_dir)
                state = run_state(shown) if shown else {"run": None, "stages": [], "typing": ""}
                self._send(json.dumps(state).encode(), "application/json")
            elif path.startswith("/file/"):
                target = (runs_dir / path.removeprefix("/file/")).resolve()
                if target.is_relative_to(runs_dir) and target.is_file():  # nothing outside the runs folder
                    self._send(target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream")
                else:
                    self._send(b"not found", "text/plain", 404)
            else:
                self._send(b"not found", "text/plain", 404)

        def log_message(self, *args) -> None:  # the page asks every second: keep the terminal quiet
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
