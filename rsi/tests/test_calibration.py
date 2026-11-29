import numpy as np
import pytest

from rsi.calibration import key_positions, paper_plane
from rsi.keyboard import BACKSPACE, ENTER, key_centres, layout, typeable_text

KEY_CENTRES_U = key_centres("ansi-60")
ALLOWED = "abcdefghijklmnopqrstuvwxyz0123456789 ,."

KEY_PITCH_M = 0.01905


def test_paper_plane_round_trip_on_tilted_page():
    tilt = np.radians(10)
    x_dir = np.array([np.cos(tilt), np.sin(tilt), 0.0])
    y_dir = np.array([-np.sin(tilt), np.cos(tilt), 0.0])
    origin = np.array([0.15, -0.1, 0.02])
    frame = paper_plane(origin, origin + 0.21 * x_dir, origin + 0.297 * y_dir)
    expected = origin + 0.1 * x_dir + 0.05 * y_dir + 0.015 * np.array([0, 0, 1])
    assert np.allclose(frame.to_world(100, 50, 15), expected)


def test_paper_plane_orthogonalises_skewed_corners_and_points_up():
    # Corners touched with the +y corner 5 mm off square, and in an order whose cross product points down.
    frame = paper_plane([0, 0, 0], [0, 0.2, 0], [0.3, 0.005, 0])
    assert abs(frame.x_axis @ frame.y_axis) < 1e-12
    assert np.isclose(np.linalg.norm(frame.y_axis), 1)
    assert frame.normal[2] > 0


def test_paper_plane_rejects_repeated_corner():
    with pytest.raises(ValueError):
        paper_plane([0, 0, 0], [0, 0, 0], [0, 1, 0])


def _flat_keyboard(origin, key_names):
    """World centres of a flat keyboard, rows running toward -x (toward the user), keys along +y."""

    def world(key):
        u, row = KEY_CENTRES_U[key]
        return [origin[0] - row * KEY_PITCH_M, origin[1] + u * KEY_PITCH_M, origin[2]]

    return {key: world(key) for key in key_names}, world


def test_key_positions_exact_on_perfect_teach():
    taught, world = _flat_keyboard([0.25, -0.12, 0.03], ["1", "0", "z", "/"])
    keys = key_positions(taught, KEY_CENTRES_U)
    assert keys.residual_m < 1e-9
    for key in ("a", "p", "m", " ", ENTER):
        assert np.allclose(keys.centres[key], world(key))
    assert np.allclose(keys.normal, [0, 0, 1])


def test_key_positions_residual_flags_a_bad_teach():
    taught, _ = _flat_keyboard([0.25, -0.12, 0.03], ["1", "0", "z", "/"])
    taught["/"][1] += 0.008
    assert key_positions(taught, KEY_CENTRES_U).residual_m > 0.001


def test_key_positions_rejects_collinear_keys():
    taught, _ = _flat_keyboard([0.25, -0.12, 0.03], ["1", "5", "0"])
    with pytest.raises(ValueError):
        key_positions(taught, KEY_CENTRES_U)


def test_typeable_text_keeps_only_unshifted_keys_and_caps_length():
    assert typeable_text("Cat, 6 BOLD strokes!  No pauses?", 60, ALLOWED) == "cat, 6 bold strokes no pauses"
    assert typeable_text("draw a large friendly cat", 12, ALLOWED) == "draw a large"
    assert typeable_text("cat; 1cm-min", 60, "abcdefghijklmnopqrstuvwxyz ") == "cat cmmin"


def test_layouts_share_the_letter_block_and_have_their_key_counts():
    counts = {name: len(layout(name)) for name in ("ansi-60", "ansi-75", "ansi-tkl", "ansi-full")}
    assert counts == {"ansi-60": 61, "ansi-75": 84, "ansi-tkl": 87, "ansi-full": 104}
    for name in counts:
        keys = layout(name)
        assert (keys["q"].x, keys["q"].y) == (2.0, 1.0) and (keys["/"].x, keys["/"].y) == (11.75, 3.0)
        assert (keys[" "].x, keys[ENTER].x, keys[BACKSPACE].x) == (6.875, 13.875, 14.0)
    assert layout("ansi-75")["esc"].y == -1 and layout("ansi-60").get("esc") is None


def test_load_calibration_allows_page_only_and_skips_key_reach(tmp_path):
    import json
    from rsi.config import load_config
    from rsi.console import Console
    from rsi.rua_arm import RuaArm, load_calibration

    cal_path = tmp_path / "real.json"
    cal_path.write_text(json.dumps({"page": {"origin": [0.12, 0.03, 0.0], "x_corner": [0.26, 0.03, 0.0], "y_corner": [0.12, 0.12, 0.0]}}))
    cal = load_calibration(cal_path, "ansi-75")
    assert cal.keys is None

    config = load_config()
    backend = config["backends"]["real"]
    arm = RuaArm(None, None, "arm", cal, config, backend, Console(), require_keys=False)
    targets = arm._reach_targets()
    assert len(targets) == 8
    assert all(k.startswith("page ") for k in targets)

    with pytest.raises(RuntimeError, match="No keyboard keys"):
        RuaArm(None, None, "arm", cal, config, backend, Console(), require_keys=True)
