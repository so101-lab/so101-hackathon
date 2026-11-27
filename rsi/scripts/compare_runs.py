"""Compare mock runs by condition: `uv run scripts/compare_runs.py SUBJECT RUN_DIR... > comparison.json`.

A run's condition is its folder suffix without the repeat number (`...-B2` → B). For each
condition and round: mean likeness, mean line quality, strokes, simulated blots, ink ratio, and the share of
goals that still contain SUBJECT (e.g. "face").
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from rsi.config import load_config
from rsi.strokes import marker_faults


def blot_count(strokes: list, config: dict) -> int:
    marker = config["fake_marker"]
    _, blots = marker_faults(
        strokes,
        config["drawing"]["corner_split_degrees"],
        marker["blot_mm"],
        marker["min_feature_mm"],
        marker["wobble_mm"],
        marker["seed"],
    )
    return len(blots)


def main(subject: str, run_dirs: list[Path]) -> None:
    config = load_config()
    rows = defaultdict(list)
    for run_dir in run_dirs:
        condition = re.sub(r"\d+$", "", run_dir.name.rsplit("-", 1)[-1])
        for round_dir in sorted(run_dir.glob("round_*")):
            score = json.loads((round_dir / "score.json").read_text())
            strokes = json.loads((round_dir / "strokes.json").read_text())
            goal = (round_dir / "goal.txt").read_text()
            ink = round_dir / "ink.json"
            rows[(condition, round_dir.name)].append(
                {
                    "likeness": score["likeness"],
                    "line_quality": score["line_quality"],
                    "strokes": len(strokes),
                    "blots": blot_count(strokes, config),
                    "ink_ratio": json.loads(ink.read_text())["ink_ratio"] if ink.exists() else None,
                    "subject_kept": subject in goal,
                    "goal": goal,
                }
            )
    table = [
        {
            "condition": condition,
            "round": int(round_name.removeprefix("round_")),
            "runs": len(runs),
            **{key: round(mean(r[key] for r in runs), 2) for key in ("likeness", "line_quality", "strokes", "blots")},
            "ink_ratio": round(mean(inks), 3) if (inks := [r["ink_ratio"] for r in runs if r["ink_ratio"]]) else None,
            "subject_kept": round(mean(r["subject_kept"] for r in runs), 2),
            "per_run": runs,
        }
        for (condition, round_name), runs in sorted(rows.items())
    ]
    print(json.dumps(table, indent=2))


main(sys.argv[1], [Path(p) for p in sys.argv[2:]])
