import tomllib
from pathlib import Path

import mujoco
import numpy as np
import pytest

from fusion import geometry as geo
from fusion import mujoco_view as view

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT / "config.toml").read_text())
URDF = ROOT / CONFIG["urdf"]


def test_draw_fills_scene_and_reports_overflow(capsys):
    scene = mujoco.MjvScene(mujoco.MjModel.from_xml_string("<mujoco/>"), 5)
    keys = np.arange(30).reshape(10, 3)
    view.draw(scene, {"top": np.eye(4)}, keys, np.full(10, geo.BOTH), 0.01)
    assert scene.ngeom == 5
    assert np.allclose(scene.geoms[1].pos, (keys[0] + 0.5) * 0.01)
    assert "6 voxels not drawn" in capsys.readouterr().out


@pytest.mark.skipif(not URDF.exists(), reason="vendor/rua not set up")
def test_wrist_link_moves_with_shoulder_pan():
    model = view.build_model(URDF)
    data = mujoco.MjData(model)
    view.set_joints(model, data, CONFIG["arm"]["start_joints_rad"])
    mujoco.mj_forward(model, data)
    before = view.body_pose(data, CONFIG["wrist"]["link"])[:3, 3].copy()
    view.set_joints(model, data, {"shoulder_pan": 0.5})
    mujoco.mj_forward(model, data)
    after = view.body_pose(data, CONFIG["wrist"]["link"])[:3, 3]
    axis = data.joint("shoulder_pan").xanchor[:2]  # the pan axis is not at the base origin
    assert np.isclose(np.hypot(*(before[:2] - axis)), np.hypot(*(after[:2] - axis)))
    assert not np.allclose(before, after)
