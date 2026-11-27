"""Copy a run's compact results into a versioned folder: `uv run scripts/export_run.py runs/<ts> <out_dir>`.

Writes results.json (per round: goal, input mode, stroke count, scores, ink ratio, failures, next prompt,
phase seconds), each round's strokes, and the side-by-side image. Full logs stay in runs/, which is git-ignored.
"""

import json
import shutil
import sys
from pathlib import Path


def round_result(directory: Path) -> dict:
    def read_json(name: str) -> dict:
        return json.loads((directory / name).read_text())

    score, critique = read_json("score.json"), read_json("critique.json")
    return {
        "round": int(directory.name.removeprefix("round_")),
        "goal": (directory / "goal.txt").read_text(),
        "input_mode": (directory / "input_mode.txt").read_text(),
        "strokes": len(read_json("strokes.json")),
        "likeness": score["likeness"],
        "line_quality": score["line_quality"],
        "ink_ratio": read_json("ink.json")["ink_ratio"] if (directory / "ink.json").exists() else None,
        "score_reason": score["reason"],
        "failures": critique["failures"],
        "next_prompt": (directory / "next_prompt.txt").read_text(),
        "seconds": {phase: t["seconds"] for phase, t in read_json("timings.json").items()},
    }


def main(run_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rounds = [round_result(d) for d in sorted(run_dir.glob("round_*"))]
    (out_dir / "results.json").write_text(json.dumps({"run": run_dir.name, "rounds": rounds}, indent=2))
    shutil.copy(run_dir / "side_by_side.jpg", out_dir / "side_by_side.jpg")
    for round_dir in sorted(run_dir.glob("round_*")):
        shutil.copy(round_dir / "plan.jpg", out_dir / f"{round_dir.name}_plan.jpg")
        shutil.copy(round_dir / "strokes.json", out_dir / f"{round_dir.name}_strokes.json")
    print(f"{len(rounds)} rounds → {out_dir}")


main(Path(sys.argv[1]), Path(sys.argv[2]))
