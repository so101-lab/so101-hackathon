"""Find moves the station froze, and each joint's resting error, in a RUA controller trace.

The station writes one line per 20 ms control cycle to <work directory>/traces/controller/*.jsonl
(/tmp/traces/controller/ under scripts/up-real.sh), with the commanded and measured joints.

    uv run python scripts/trace_freezes.py /tmp/traces/controller/controller-<start>-trace.jsonl --last 600

A hold longer than --hold seconds with a servo still loaded is a move that never finished: the pen
rests on the paper for that long. The resting-error table is what deadband.py learns while drawing.
"""

import argparse
import itertools
import json
import re
import subprocess
from pathlib import Path

import numpy as np

CYCLES_PER_SECOND = 50
SETTLE_CYCLES = 6  # read the resting error 0.12 s after the reference stops, as the station's settle dwell does
MIN_TRAVEL_RAD = 0.004
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")


def read_tail(trace: Path, seconds: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Wall-clock time, commanded joints and measured joints for the last `seconds` of the trace."""
    started_ns = int(re.search(r"controller-(\d+)-trace", trace.name).group(1))
    tail = subprocess.run(
        ["tail", "-n", str(int(seconds * CYCLES_PER_SECOND)), str(trace)], capture_output=True, text=True, check=True
    )
    rows = [json.loads(line) for line in tail.stdout.splitlines()[1:-1]]  # the first and last line may be cut
    wall = np.array([started_ns * 1e-9 + row["seconds"] for row in rows])
    return wall, np.array([row["command"] for row in rows]), np.array([row["positions"] for row in rows])


def holds(wall: np.ndarray, command: np.ndarray, longer_than: float) -> list[tuple[float, float]]:
    """(start, seconds) of every stretch where the commanded joints did not change."""
    moving = np.abs(np.diff(command, axis=0)).max(axis=1) > 1e-6
    edges = np.flatnonzero(np.diff(moving.astype(int))) + 1
    spans = zip([0, *edges], [*edges, len(moving)])
    return [(wall[a], wall[b] - wall[a]) for a, b in spans if not moving[a] and wall[b] - wall[a] > longer_than]


def resting_errors(command: np.ndarray, measured: np.ndarray) -> list[dict[str, list[float]]]:
    """Per joint, command minus measured (mrad) after each move, split by the way the joint travelled."""
    moving = np.abs(np.diff(command, axis=0)).max(axis=1) > 1e-6
    ends = [i for i in range(1, len(moving)) if moving[i - 1] and not moving[i]]
    at_rest = [min(i + SETTLE_CYCLES, len(command) - 1) for i in ends]
    errors = [{"forward": [], "backward": []} for _ in JOINTS]
    for before, after in itertools.pairwise(at_rest):
        travel = command[after] - command[before]
        for joint in np.flatnonzero(np.abs(travel) >= MIN_TRAVEL_RAD):
            way = "forward" if travel[joint] > 0 else "backward"
            errors[joint][way].append(1000 * (command[after, joint] - measured[after, joint]))
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("trace", type=Path)
    parser.add_argument("--last", type=float, default=600.0, help="seconds of the trace to read, from its end")
    parser.add_argument("--hold", type=float, default=5.0, help="list holds longer than this many seconds")
    args = parser.parse_args()
    wall, command, measured = read_tail(args.trace, args.last)
    print(f"Holds longer than {args.hold:.0f} s (a freeze if the pen was down; otherwise the arm was just waiting):")
    for start, seconds in holds(wall, command, args.hold):
        print(f"  {start:.1f} (unix)  {seconds:5.1f} s")
    print("Resting error, command minus measured, mrad (mean ± sd, moves):")
    for name, by_way in zip(JOINTS, resting_errors(command, measured)):
        cells = [f"{way} {np.mean(v):6.1f} ± {np.std(v):4.1f} ({len(v)})" for way, v in by_way.items() if v]
        print(f"  {name:14} {'   '.join(cells)}")


if __name__ == "__main__":
    main()
