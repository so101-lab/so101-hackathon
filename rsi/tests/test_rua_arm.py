"""The real arm's stepwise drawing against a fake station: freezes, jams and abandoned strokes."""

import asyncio
from types import SimpleNamespace

import pytest

from rsi import rua_arm
from rsi.calibration import paper_plane
from rsi.config import load_config
from rsi.console import Console
from rsi.rua_arm import Calibration, RuaArm

LIFT_MM = 14.0


class FakeStation:
    """Joint moves land exactly on their command, except where a test scripts a fault."""

    def __init__(self) -> None:
        self.joints = [0.0, 0.0, 0.0]
        self.sent: list[list[float]] = []
        self.speeds: list[float] = []
        self.faults: list[str] = []  # one per move, in order: "freeze" or "stopped_short"; then all complete
        self.stops = 0
        self.joint_limit = 1.0

    def arm(self, _name: str) -> "FakeStation":
        return self

    async def state(self) -> SimpleNamespace:
        return SimpleNamespace(measured_joints=list(self.joints))

    async def stop_arm(self, _name: str) -> None:
        self.stops += 1

    async def move_to_joints(self, joints: list[float], *, max_joint_speed: float) -> SimpleNamespace:
        self.sent.append(list(joints))
        self.speeds.append(max_joint_speed)
        fault = self.faults.pop(0) if self.faults else "completed"
        if any(abs(angle) > self.joint_limit for angle in joints):
            return SimpleNamespace(outcome="rejected", detail="outside the joint limits", record=SimpleNamespace())
        if fault == "freeze":
            await asyncio.sleep(3600)
        if fault == "completed":
            self.joints = list(joints)
        achieved = SimpleNamespace(joints=list(self.joints))
        return SimpleNamespace(outcome=fault, detail=None, record=SimpleNamespace(phase=SimpleNamespace(achieved=achieved)))


@pytest.fixture
def arm(monkeypatch) -> RuaArm:
    config = load_config()
    config["drawing"] |= {"point_to_point": True, "waypoint_spacing_mm": 30, "lift_mm": LIFT_MM, "offset_mm": [0, 0]}
    config["rua"]["deadband_compensation"] = False  # the compensator has its own tests
    station = FakeStation()
    calibration = Calibration(paper_plane([0, 0, 0], [0.2, 0, 0], [0, 0.2, 0]), None, None)
    backend = {"camera": "", "virtual_keyboard": False}
    made = RuaArm(station, station, "arm", calibration, config, backend, Console(), require_keys=False)

    async def solve(pose: dict) -> list[float]:
        return list(pose["position"])  # joints stand in for the page position, in metres

    monkeypatch.setattr(made, "_solve", solve)
    monkeypatch.setattr(rua_arm, "MOVE_GRACE_S", 0.02)
    return made


def pen_path(station: FakeStation) -> list[tuple[float, float, float]]:
    """Every move sent, as page millimetres."""
    return [tuple(round(1000 * v, 3) for v in joints) for joints in station.sent]


def test_stroke_is_one_slow_move_per_waypoint_between_a_fast_approach_and_a_slow_lift(arm):
    asyncio.run(arm.draw_polyline([(10, 10), (50, 10), (50, 30)]))
    assert pen_path(arm.station) == [
        (10, 10, LIFT_MM),
        (10, 10, 0),
        (30, 10, 0),
        (50, 10, 0),
        (50, 30, 0),
        (50, 30, LIFT_MM),
    ]
    assert arm.station.speeds == [arm.max_joint_speed] + [arm.draw_joint_speed] * 5
    assert arm.round_report() | {"deadband_mrad": None} == {
        "pen_jams": 0,
        "station_freezes": 0,
        "abandoned_strokes": 0,
        "pen_longer_mm": 0.0,
        "deadband_mrad": None,
    }


def test_frozen_move_is_stopped_and_sent_again_so_no_segment_is_lost(arm):
    arm.station.faults = ["completed", "completed", "freeze"]
    asyncio.run(arm.draw_polyline([(10, 10), (30, 10)]))
    assert pen_path(arm.station)[2:4] == [(30, 10, 0), (30, 10, 0)]
    assert pen_path(arm.station)[-1] == (30, 10, LIFT_MM)
    assert (arm.station.stops, arm.round_freezes, arm.round_abandoned) == (1, 1, 0)
    assert arm.pen_longer_mm == 0.0  # a station freeze is not pen pressure: the pen height stays


def test_paper_holding_the_pen_back_raises_it_and_carries_on(arm):
    arm.station.faults = ["completed", "completed", "stopped_short"]
    asyncio.run(arm.draw_polyline([(10, 10), (30, 10)]))
    assert pen_path(arm.station)[2:] == [(30, 10, 0), (30, 10, 0.5), (30, 10, LIFT_MM + 0.5)]
    assert (arm.round_stalls, arm.pen_longer_mm, arm.round_abandoned) == (1, 0.5, 0)


def test_stroke_that_cannot_continue_is_abandoned_with_the_pen_lifted(arm):
    arm.station.faults = ["completed", "completed", "completed"] + ["freeze"] * rua_arm.MAX_MOVE_ATTEMPTS
    asyncio.run(arm.draw_polyline([(10, 10), (30, 10), (30, 40)]))
    assert pen_path(arm.station)[-1] == (30, 10, LIFT_MM)  # lifted where it got to, not left on the paper
    assert arm.round_abandoned == 1
    arm.start_round()
    assert (arm.round_abandoned, arm.round_freezes) == (0, 0)


def test_lead_that_would_pass_a_joint_limit_falls_back_to_the_plain_target(arm):
    lead = lambda target: [angle + 0.5 for angle in target]  # noqa: E731
    arm.deadband = SimpleNamespace(start_from=lambda _: None, command=lead, observe=lambda *_: None)
    arm.station.joint_limit = 0.3
    asyncio.run(arm._goto({"position": [0.05, 0.05, 0.0], "orientation": {}}))
    assert arm.station.sent == [[0.55, 0.55, 0.5], [0.05, 0.05, 0.0]]  # refused with the lead, then sent plain
    assert arm.station.joints == [0.05, 0.05, 0.0]
