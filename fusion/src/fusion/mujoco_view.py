"""Fuse the top and wrist depth cameras into voxels around the SO-101 in MuJoCo's own viewer. No RUA station.

    uv run fusion-mujoco
    uv run fusion-mujoco --config my.toml

The arm starts at `[arm] start_joints_rad`; move it with the Joint sliders in the viewer's right panel.
The wrist camera rides on the gripper, so its voxels follow the model's pose, not the real arm's.
Voxel colours: blue = top camera only, red = wrist only, magenta = both.
"""

import argparse
import time
from pathlib import Path

import mujoco
import mujoco.viewer
import numpy as np

from fusion import geometry as geo
from fusion import pipeline

COLOURS = {geo.TOP: (0.0, 0.47, 1.0, 1.0), geo.WRIST: (1.0, 0.16, 0.16, 1.0), geo.BOTH: (0.9, 0.0, 0.9, 1.0)}
MARKER_RGBA = np.array([1.0, 0.85, 0.0, 1.0], dtype=np.float32)
AXIS_LENGTH_M = 0.08
AXIS_WIDTH_M = 0.004
IDENTITY = np.eye(3).ravel()


def build_model(urdf: Path) -> mujoco.MjModel:
    """The SO-101 from its URDF, on a floor with a light. Its base_link becomes the world origin."""
    spec = mujoco.MjSpec.from_file(str(urdf))
    world = spec.worldbody
    world.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1.0, 1.0, 0.01], rgba=[0.3, 0.32, 0.35, 1.0],
                   contype=0, conaffinity=0)
    world.add_light(pos=[0.3, 0.3, 1.5], dir=[-0.2, -0.2, -1.0])
    return spec.compile()


def set_joints(model: mujoco.MjModel, data: mujoco.MjData, joints: dict[str, float]) -> None:
    for name, value in joints.items():
        data.qpos[model.joint(name).qposadr[0]] = value


def body_pose(data: mujoco.MjData, body: str) -> np.ndarray:
    return geo.pose(data.body(body).xmat.reshape(3, 3), data.body(body).xpos)


def add_arrow(scene: mujoco.MjvScene, camera_pose: np.ndarray, label: str) -> None:
    geom = scene.geoms[scene.ngeom]
    mujoco.mjv_initGeom(geom, mujoco.mjtGeom.mjGEOM_ARROW, np.zeros(3), np.zeros(3), IDENTITY, MARKER_RGBA)
    start = camera_pose[:3, 3]
    mujoco.mjv_connector(geom, mujoco.mjtGeom.mjGEOM_ARROW, AXIS_WIDTH_M, start, start + camera_pose[:3, 2] * AXIS_LENGTH_M)
    geom.label = label
    scene.ngeom += 1


def add_voxels(scene: mujoco.MjvScene, keys: np.ndarray, labels: np.ndarray, size: float) -> int:
    """Draws as many voxels as the scene has room for; returns how many it dropped."""
    room = scene.maxgeom - scene.ngeom
    half = np.full(3, size / 2)
    for key, label in zip(keys[:room], labels[:room]):
        rgba = np.array(COLOURS[label], dtype=np.float32)
        mujoco.mjv_initGeom(scene.geoms[scene.ngeom], mujoco.mjtGeom.mjGEOM_BOX, half, (key + 0.5) * size, IDENTITY, rgba)
        scene.ngeom += 1
    return max(0, len(keys) - room)


def draw(scene: mujoco.MjvScene, markers: dict[str, np.ndarray], keys: np.ndarray, labels: np.ndarray,
         size: float) -> None:
    scene.ngeom = 0
    for label, camera_pose in markers.items():
        add_arrow(scene, camera_pose, label)
    dropped = add_voxels(scene, keys, labels, size)
    if dropped:
        print(f"{dropped} voxels not drawn: the viewer's scene is full; raise voxel_m")


def run(config: dict, config_dir: Path) -> None:
    model = build_model(config_dir / config["urdf"])
    data = mujoco.MjData(model)
    set_joints(model, data, config["arm"]["start_joints_rad"])
    top, wrist = pipeline.open_cameras(config)
    top_pose, mount = pipeline.top_pose(config), pipeline.wrist_mount(config)
    period = 1.0 / config["rate_hz"]
    try:
        with mujoco.viewer.launch_passive(model, data) as viewer:
            while viewer.is_running():
                started = time.monotonic()
                with viewer.lock():
                    mujoco.mj_forward(model, data)  # kinematics only: the arm holds whatever pose the sliders set
                    wrist_pose = body_pose(data, config["wrist"]["link"]) @ mount
                keys, labels = geo.fuse(pipeline.camera_keys(top, top_pose, config),
                                        pipeline.camera_keys(wrist, wrist_pose, config))
                with viewer.lock():
                    draw(viewer.user_scn, {"top": top_pose, "wrist": wrist_pose}, keys, labels, config["voxel_m"])
                viewer.sync()
                time.sleep(max(0.0, period - (time.monotonic() - started)))
    finally:
        pipeline.close_cameras(top, wrist)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=pipeline.DEFAULT_CONFIG)
    run(*pipeline.load_config(parser.parse_args().config))
