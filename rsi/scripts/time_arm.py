"""Time one square, one circle and a typed phrase on a RUA backend, optionally idling on the lease first.

uv run scripts/time_arm.py rua-sim --speed 1.0 --hover 5 --idle 150
"""

import argparse
import asyncio
import math
import time

from rsi.config import load_config
from rsi.console import Console
from rsi.rua_arm import RuaArm

PHRASE = "cat, 6 bold\n"


async def main(args: argparse.Namespace) -> None:
    config = load_config()
    config["rua"]["max_joint_speed"] = args.speed or config["rua"]["max_joint_speed"]
    config["typing"]["hover_mm"] = args.hover or config["typing"]["hover_mm"]
    print(f"max_joint_speed {config['rua']['max_joint_speed']} rad/s, hover {config['typing']['hover_mm']} mm")
    console = Console()
    async with RuaArm.connect(config, config["backends"][args.backend], console) as arm:
        square = [(20, 20), (60, 20), (60, 60), (20, 60), (20, 20)]
        circle = [(100 + 25 * math.cos(i * math.pi / 10), 45 + 25 * math.sin(i * math.pi / 10)) for i in range(21)]
        for name, stroke in (("square, 4 corner stops", square), ("circle, one continuous move", circle)):
            start = time.time()
            await arm.draw_polyline(stroke)
            print(f"{name}: {time.time() - start:.1f} s")
        if args.idle:
            print(f"holding the lease idle for {args.idle} s (a long critique call)")
            await asyncio.sleep(args.idle)
        start = time.time()
        await arm.type_text(PHRASE)
        seconds = time.time() - start
        print(f"typed {len(PHRASE)} keys in {seconds:.1f} s ({seconds / len(PHRASE):.2f} s/key)")


parser = argparse.ArgumentParser()
parser.add_argument("backend", nargs="?", default="rua-sim", choices=["rua-sim", "real"])
parser.add_argument("--speed", type=float, help="max_joint_speed in rad/s")
parser.add_argument("--hover", type=float, help="hover height above keys in mm")
parser.add_argument("--idle", type=float, default=0, help="seconds to hold the lease before typing")
asyncio.run(main(parser.parse_args()))
