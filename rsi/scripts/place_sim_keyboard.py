"""Write the sim keyboard's "taught" keys into calibration/sim.json for a keyboard of a given size and place.

    uv run scripts/place_sim_keyboard.py --azimuth -60 --radius 0.205 --pitch 19.05 --keytop 26

The keyboard sits square to the arm: the middle of the keys the arm must reach is `--radius` metres from
the base axis, `--azimuth` degrees to the left of straight ahead (negative is to the arm's right).
`--number-row near` faces the keyboard to a person sitting opposite the arm; `far` makes the arm the typist.
The taught height is the keytop plus the sim's nub (`sim_keyboard.nub_mm`).

Keep the keyboard out from under the arm's rest pose, which lowers the gripper to the table about 15 cm
straight ahead of the base. `rsi run --backend rua-sim` checks on connect that every needed key is in reach.
Try a laptop-style keyboard with --pitch 18 --keytop 8, or a tall mechanical one with --keytop 35.
"""

import argparse
import json
import math

from rsi.config import ROOT, load_config
from rsi.keyboard import BACKSPACE, ENTER, layout

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--azimuth", type=float, default=-60.0, help="Degrees left of straight ahead")
parser.add_argument("--radius", type=float, default=0.205, help="Metres from the base axis")
parser.add_argument("--number-row", choices=["near", "far"], default="near", help="Which row is nearest the arm")
parser.add_argument("--pitch", type=float, default=19.05, help="Key pitch in mm")
parser.add_argument("--keytop", type=float, default=26.0, help="Height of the keytops above the table in mm")
args = parser.parse_args()

config = load_config()
keys = layout(config["typing"]["layout"])
needed = [keys[name] for name in set(config["typing"]["typeable"]) | {ENTER, BACKSPACE}]
middle_u = (min(key.x for key in needed) + max(key.x for key in needed)) / 2
middle_row = (min(key.y for key in needed) + max(key.y for key in needed)) / 2

outward = (math.cos(math.radians(args.azimuth)), math.sin(math.radians(args.azimuth)))
down_the_rows = outward if args.number_row == "near" else (-outward[0], -outward[1])
to_the_right = (-down_the_rows[1], down_the_rows[0])  # of a person at the keyboard
height = (args.keytop + config["sim_keyboard"]["nub_mm"]) / 1000
pitch = args.pitch / 1000


def taught(name: str) -> list[float]:
    u, row = (keys[name].x - middle_u) * pitch, (keys[name].y - middle_row) * pitch
    return [
        round(args.radius * outward[0] + u * to_the_right[0] + row * down_the_rows[0], 5),
        round(args.radius * outward[1] + u * to_the_right[1] + row * down_the_rows[1], 5),
        round(height, 5),
    ]


path = ROOT / config["backends"]["rua-sim"]["calibration"]
calibration = json.loads(path.read_text())
calibration["keys"] = {name: taught(name) for name in config["typing"]["taught_keys"]}
path.write_text(json.dumps(calibration, indent=2) + "\n")
print(f"{path}: {calibration['keys']}")
