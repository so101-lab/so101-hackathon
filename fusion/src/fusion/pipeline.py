"""Shared by both viewers: open the cameras, and turn one camera's frame into base_link voxel keys."""

import sys
import tomllib
from pathlib import Path

import numpy as np

from fusion import geometry as geo
from fusion.cameras import OrbbecDepth, RealSenseDepth

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config.toml"


def load_config(path: Path) -> tuple[dict, Path]:
    return tomllib.loads(path.read_text()), path.resolve().parent


def open_camera(name: str, factory, settings: dict):
    if not settings["enabled"]:
        return None
    try:
        return factory(settings["near_m"], settings["far_m"], settings["stride"])
    except Exception as error:  # one camera failing should not stop the other
        print(f"{name} camera not opened: {error}", file=sys.stderr)
        return None


def open_cameras(config: dict) -> tuple:
    top = open_camera("top", OrbbecDepth, config["top"])
    wrist = open_camera("wrist", RealSenseDepth, config["wrist"])
    if top is None and wrist is None:
        sys.exit("No camera opened.")
    return top, wrist


def close_cameras(*cameras) -> None:
    for camera in cameras:
        if camera is not None:
            camera.close()


def top_pose(config: dict) -> np.ndarray:
    return geo.look_at_pose(config["top"]["position"], config["top"]["look_at"])


def wrist_mount(config: dict) -> np.ndarray:
    settings = config["wrist"]
    return geo.pose(geo.rpy_matrix(*np.radians(settings["rpy_deg"])), settings["xyz"])


def camera_keys(camera, camera_pose: np.ndarray | None, config: dict) -> np.ndarray:
    empty = np.empty((0, 3), dtype=np.int64)
    if camera is None or camera_pose is None:
        return empty
    points = camera.points()
    if points is None:
        return empty
    in_base = geo.crop(geo.transform(points, camera_pose), config["workspace"]["min"], config["workspace"]["max"])
    return geo.voxel_keys(in_base, config["voxel_m"], config["min_points_per_voxel"])
