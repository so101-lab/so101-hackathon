"""Map where the tool can point straight down, to place the page and keyboard: a grid of Y (reachable) and ."""

import argparse
import asyncio

from hebbian_rua import StationClient
from hebbian_rua.client.contract.station_api import GraspOrientation

from rsi.rua_arm import _reachable


def metres(start: float, stop: float, step: float) -> list[float]:
    return [round(start + step * i, 3) for i in range(round((stop - start) / step) + 1)]


async def main(args: argparse.Namespace) -> None:
    orientation = GraspOrientation(approach="down", jaw_yaw_degrees=args.yaw)
    ys = metres(-0.3, 0.3, 0.02)
    async with StationClient() as station:
        arm = station.arm(await station.resolve_arm_name(None))
        print(f"columns: y {ys[0]} .. {ys[-1]} m, step 0.02; rows: x in m (the arm also reaches beside its base)")
        for z in args.z:
            for x in metres(-0.04, 0.32, 0.02):
                cells = [_reachable(await arm.preview_pose([x, y, z], orientation)) for y in ys]
                print(f"z={z} x={x:.2f} " + "".join("Y" if ok else "." for ok in cells))


parser = argparse.ArgumentParser()
parser.add_argument("--yaw", type=float, default=90.0, help="Jaw yaw in degrees")
parser.add_argument("--z", type=float, nargs="+", default=[0.03, 0.045], help="Tool heights in metres")
asyncio.run(main(parser.parse_args()))
