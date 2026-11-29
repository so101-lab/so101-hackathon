"""Check our forward kinematics against Rerun's own per-joint transforms on the SO-101 model."""

import tomllib
from pathlib import Path

import numpy as np
import pytest
import rerun.urdf as rru

from fusion.geometry import pose
from fusion.kinematics import Chain

ROOT = Path(__file__).resolve().parents[1]
URDF = ROOT / tomllib.loads((ROOT / "config.toml").read_text())["urdf"]
pytestmark = pytest.mark.skipif(not URDF.exists(), reason="vendor/rua not set up")


def quaternion_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def test_each_joint_matches_rerun():
    tree = rru.UrdfTree.from_file_path(URDF)
    rng = np.random.default_rng(0)
    for joint in tree.joints():
        angle = float(rng.uniform(-1.0, 1.0))
        transform = joint._inner.compute_transform(angle, clamp=False)
        expected = pose(quaternion_matrix(*transform["quaternion_xyzw"]), transform["translation"])
        assert np.allclose(Chain._joint_matrix(joint, {joint.name: angle}), expected, atol=1e-6), joint.name


def test_link_pose_is_product_along_chain():
    tree = rru.UrdfTree.from_file_path(URDF)
    chain = Chain(tree)
    joints = {"shoulder_pan": 0.3, "shoulder_lift": -0.5, "elbow_flex": 0.7, "wrist_flex": 0.2, "wrist_roll": -0.4}
    upper = chain.link_pose("upper_arm_link", joints)
    step = Chain._joint_matrix(tree.get_joint_by_name("elbow_flex"), joints)
    assert np.allclose(chain.link_pose("lower_arm_link", joints), upper @ step)
