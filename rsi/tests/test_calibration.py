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


def test_typeable_text_keeps_only_unshifted_keys_at_any_length():
    assert typeable_text("Cat, 6 BOLD strokes!  No pauses?", ALLOWED) == "cat, 6 bold strokes no pauses"
    assert typeable_text("draw a large friendly cat " * 20, ALLOWED) == ("draw a large friendly cat " * 20).strip()
    assert typeable_text("cat; 1cm-min", "abcdefghijklmnopqrstuvwxyz ") == "cat cmmin"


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


def test_fit_plane_z_recovers_tilted_page_and_falls_back_to_flat():
    from rsi.calibration import fit_plane_z

    corners = {
        "origin": [0.10, 0.00, 0.05],
        "x_corner": [0.24, 0.00, 0.05],
        "y_corner": [0.10, 0.08, 0.05],
    }
    # True plane: z = 0.060 + 0.02 * x - 0.03 * y
    samples = [
        (0.12, 0.02, 0.060 + 0.02 * 0.12 - 0.03 * 0.02),
        (0.22, 0.02, 0.060 + 0.02 * 0.22 - 0.03 * 0.02),
        (0.15, 0.07, 0.060 + 0.02 * 0.15 - 0.03 * 0.07),
    ]
    fitted = fit_plane_z(samples, corners)
    for name, pt in corners.items():
        expected_z = 0.060 + 0.02 * pt[0] - 0.03 * pt[1]
        assert fitted[name][2] == pytest.approx(expected_z, abs=1e-6)

    flat = fit_plane_z([(0.15, 0.04, 0.065)], corners)
    assert all(flat[name][2] == pytest.approx(0.065) for name in corners)

    # An outlier probe 17 mm too low is clamped instead of creating a steep Z cliff.
    outlier = fit_plane_z([(0.12, 0.02, 0.064), (0.22, 0.02, 0.063), (0.15, 0.07, 0.047)], corners, max_tilt_mm=4.0)
    assert all(0.059 <= outlier[name][2] <= 0.067 for name in corners)


def test_taught_page_size_and_fit_reachable_area(tmp_path):
    import asyncio
    import json
    from types import SimpleNamespace

    from rsi.calibration import taught_page_size_mm
    from rsi.config import load_config
    from rsi.console import Console
    from rsi.rua_arm import RuaArm, load_calibration

    page = {"origin": [0.10, 0.00, 0.05], "x_corner": [0.28, 0.00, 0.05], "y_corner": [0.10, 0.12, 0.05]}
    w_mm, h_mm = taught_page_size_mm(page)
    assert (w_mm, h_mm) == (pytest.approx(180.0), pytest.approx(120.0))

    cal_path = tmp_path / "real.json"
    cal_path.write_text(json.dumps({"page": page}))
    cal = load_calibration(cal_path, "ansi-75")
    config = load_config()
    backend = config["backends"]["real"]

    # Fake RUA arm whose reach ends at x <= 0.255 m (155 mm from origin) and y <= 0.095 m (95 mm from origin).
    from hebbian_rua.client.contract.station_api import PreviewRefused, ProjectedPoseOutcome

    class FakeArm:
        async def preview_pose(self, position, _orientation):
            if position[0] <= 0.255 + 1e-6 and position[1] <= 0.095 + 1e-6:
                return SimpleNamespace(outcome=ProjectedPoseOutcome.model_construct(within_tolerance=True))
            return PreviewRefused.model_construct()

    station = SimpleNamespace(arm=lambda _name: FakeArm())
    arm = RuaArm(station, None, "arm", cal, config, backend, Console(), require_keys=False)
    fitted = asyncio.run(arm.fit_reachable_area(w_mm, h_mm, margin_mm=5.0))
    assert fitted == {"width_mm": 150, "height_mm": 90, "offset_mm": [5, 5]}
