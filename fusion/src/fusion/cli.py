"""Fuse the top and wrist depth cameras into voxels around the SO-101 and show them in Rerun.

    uv run fusion                    # spawns the Rerun viewer
    uv run fusion --config my.toml

Voxel colours: blue = top camera only, red = wrist only, magenta = both.
"""

import argparse
import json
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

import numpy as np
import rerun as rr
import rerun.urdf as rru

from fusion import geometry as geo
from fusion.cameras import OrbbecDepth, RealSenseDepth
from fusion.kinematics import Chain

ROOT = Path(__file__).resolve().parents[2]
BASE_FRAME = "base_link"
COLOURS = {geo.TOP: (0, 120, 255), geo.WRIST: (255, 40, 40), geo.BOTH: (230, 0, 230)}
AXIS_LENGTH_M = 0.08


def read_joints(station: str) -> dict[str, float] | None:
    try:
        with urllib.request.urlopen(f"{station}/state", timeout=0.5) as response:
            state = json.load(response)
    except (OSError, ValueError):
        return None
    return dict(zip(state["joint_names"], state["arms"][0]["measured_joints"]))


def open_camera(name: str, factory, settings: dict):
    if not settings["enabled"]:
        return None
    try:
        return factory(settings["near_m"], settings["far_m"], settings["stride"])
    except Exception as error:  # one camera failing should not stop the other
        print(f"{name} camera not opened: {error}", file=sys.stderr)
        return None


def wrist_mount(settings: dict) -> np.ndarray:
    return geo.pose(geo.rpy_matrix(*np.radians(settings["rpy_deg"])), settings["xyz"])


def log_arm(tree: rru.UrdfTree, joints: dict[str, float]) -> None:
    for joint in tree.joints():
        if joint.name in joints:
            rr.log(f"transforms/{joint.name}", joint.compute_transform(joints[joint.name], clamp=False))


def log_camera(name: str, camera_pose: np.ndarray) -> None:
    origin = camera_pose[:3, 3]
    rr.log(
        f"cameras/{name}",
        rr.Arrows3D(origins=[origin], vectors=[camera_pose[:3, 2] * AXIS_LENGTH_M], labels=[name]),
        rr.CoordinateFrame(BASE_FRAME),
    )


def log_voxels(keys: np.ndarray, labels: np.ndarray, size: float) -> None:
    colours = np.array([COLOURS[label] for label in labels], dtype=np.uint8).reshape(-1, 3)
    rr.log(
        "voxels",
        rr.Boxes3D(centers=(keys + 0.5) * size, half_sizes=np.full((len(keys), 3), size / 2), colors=colours,
                   fill_mode="solid"),
        rr.CoordinateFrame(BASE_FRAME),
    )


def camera_keys(camera, camera_pose: np.ndarray | None, config: dict) -> np.ndarray:
    empty = np.empty((0, 3), dtype=np.int64)
    if camera is None or camera_pose is None:
        return empty
    points = camera.points()
    if points is None:
        return empty
    in_base = geo.crop(geo.transform(points, camera_pose), config["workspace"]["min"], config["workspace"]["max"])
    return geo.voxel_keys(in_base, config["voxel_m"], config["min_points_per_voxel"])


def run(config: dict, config_dir: Path) -> None:
    rr.init("so101_fusion", spawn=True)
    tree = rru.UrdfTree.from_file_path(config_dir / config["urdf"])
    tree.log_to_recording()
    chain = Chain(tree)
    top = open_camera("top", OrbbecDepth, config["top"])
    wrist = open_camera("wrist", RealSenseDepth, config["wrist"])
    if top is None and wrist is None:
        sys.exit("No camera opened.")
    top_pose = geo.look_at_pose(config["top"]["position"], config["top"]["look_at"])
    mount = wrist_mount(config["wrist"])
    period = 1.0 / config["rate_hz"]
    try:
        while True:
            started = time.monotonic()
            joints = read_joints(config["station"])
            wrist_pose = chain.link_pose(config["wrist"]["link"], joints) @ mount if joints else None
            if joints:
                log_arm(tree, joints)
                log_camera("wrist", wrist_pose)
            log_camera("top", top_pose)
            keys, labels = geo.fuse(camera_keys(top, top_pose, config), camera_keys(wrist, wrist_pose, config))
            log_voxels(keys, labels, config["voxel_m"])
            time.sleep(max(0.0, period - (time.monotonic() - started)))
    finally:
        for camera in (top, wrist):
            if camera is not None:
                camera.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    args = parser.parse_args()
    run(tomllib.loads(args.config.read_text()), args.config.resolve().parent)
