"""RUA backend for both the MuJoCo sim and the real SO-101: same station API, different calibration.

Needs the `rua` extra (`uv sync --extra rua`). The station owns the serial port, so all motion
goes through a RUA lease; LeRobot cannot drive the arm while the station runs.
"""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from rsi.arm import render_page
from rsi.calibration import KeyMap, PageFrame, fit_plane_z, key_positions, paper_plane, taught_page_size_mm
from rsi.config import ROOT
from rsi.console import Console
from rsi.deadband import JointDeadband
from rsi.keyboard import BACKSPACE, ENTER, key_centres
from rsi.strokes import Stroke, densify, split_at_corners

PAGE_CORNERS = ("origin", "x_corner", "y_corner")
PAGE_CORNER_HINTS = {
    "origin": "the page corner that is the drawing's bottom-left",
    "x_corner": "the corner along the page's bottom edge (+x)",
    "y_corner": "the corner along the page's left edge (+y)",
}
KEY_RESIDUAL_WARNING_M = 0.003
MAX_SEQUENCE_ATTEMPTS = 40
MAX_EXEC_RETRIES = 4
SEQUENCE_TIMEOUT_S = 40.0
# The station (0.1.5) can freeze a move mid-way on the real arm: when a joint trails its command it
# re-plans the move at a lower speed, and a re-planned move may never count as arrived. Seen as the
# pen resting in one spot for 27 s (runs/20261129-160222). It only re-plans for joints measured
# above 0.1 rad/s, so `draw_joint_speed` stays under that; the watchdog below covers the rest.
MOVE_GRACE_S = 3.0  # on top of the travel time: the station itself allows 2 s to settle
MAX_MOVE_ATTEMPTS = 4
JAM_EASE_MM = 0.5
MAX_AUTO_EASE_MM = 3.0
WARM_UP_MM = 8.0
WARM_UP_LIFT_MM = 6.0
NEEDS_STOP = re.compile(r"Waypoint (\d+) requires a stop or reversal")


@dataclass(frozen=True)
class Calibration:
    page: PageFrame
    keys: KeyMap | None
    key_quaternion: list[float] | None


def load_calibration(path: Path, layout_name: str) -> Calibration:
    taught = json.loads(path.read_text())
    raw_keys = taught.get("keys")
    return Calibration(
        page=paper_plane(*(taught["page"][corner] for corner in PAGE_CORNERS)),
        keys=key_positions(raw_keys, key_centres(layout_name)) if raw_keys else None,
        key_quaternion=taught.get("key_quaternion"),
    )


class PenJammed(RuntimeError):
    """The arm settled well short of a pen-down target: the paper is holding the pen back."""


def _orientation_model(orientation: dict):
    from hebbian_rua.client.contract.station_api import GraspOrientation, QuaternionOrientation
    from pydantic import TypeAdapter

    return TypeAdapter(GraspOrientation | QuaternionOrientation).validate_python(orientation)


def _reachable(preview) -> bool:
    from hebbian_rua.client.contract.station_api import PreviewRefused, ProjectedPoseOutcome

    if isinstance(preview, PreviewRefused):
        return False
    return isinstance(preview.outcome, ProjectedPoseOutcome) and preview.outcome.within_tolerance


class RuaArm:
    def __init__(
        self,
        station,
        lease,
        arm_name: str,
        calibration: Calibration,
        config: dict,
        backend: dict,
        console: Console,
        *,
        require_keys: bool = True,
    ):
        if require_keys and calibration.keys is None:
            raise RuntimeError(
                "No keyboard keys in calibration. Pass --paste to run without typing, or run `rsi teach` with keys."
            )
        self.station = station
        self.lease = lease
        self.arm_name = arm_name
        self.calibration = calibration
        self.require_keys = require_keys
        self.config = config
        self.drawing = config["drawing"]
        self.typing = config["typing"]
        pen = config.get("pen", {})
        self.pen_longer_mm = pen.get("longer_mm", 0.0)  # the tip reaches further than the pen the page was taught with
        self.pen_press_mm = pen.get("press_mm", 0.0)  # drive this far below contact while drawing
        rua = config["rua"]
        self.max_joint_speed = rua["max_joint_speed"]
        self.draw_joint_speed = rua.get("draw_joint_speed", self.max_joint_speed)  # pen on or leaving the paper
        # The real arm draws one joint move per waypoint, so every move can be watched, retried and learned from.
        self.stepwise = bool(self.drawing.get("point_to_point", False))
        self.deadband = JointDeadband() if self.stepwise and rua.get("deadband_compensation", True) else None
        self._joints: list[float] | None = None  # as last measured; None when something else moved the arm
        # Drawing points straight down at a fixed jaw yaw: a 5-joint SO-101 cannot hold one taught
        # orientation across the page, and a downward marker's tip stays on the approach axis at any yaw.
        yaw = rua["jaw_yaw_degrees"]
        self.draw_orientation = {"kind": "grasp", "approach": "down", "jaw_yaw_degrees": yaw}
        # The nub sits off that axis, so typing repeats the orientation held while teaching the keys.
        quaternion = calibration.key_quaternion
        self.key_orientation = {"kind": "quaternion", "quaternion": quaternion} if quaternion else self.draw_orientation
        self.camera = backend["camera"]
        # With no keyboard at all (the plain sim), echo keypresses into the console as a keyboard would.
        self.virtual_keyboard = console if backend["virtual_keyboard"] else None
        # On the real keyboard the keys reach the console through the terminal, not through this process.
        self.types_on_real_keyboard = not backend["virtual_keyboard"] and not backend.get("sim_keyboard", False)
        self.needed_keys = set(self.typing["typeable"]) | {ENTER, BACKSPACE}
        self.drawn: list[Stroke] = []
        self.extra_stops = 0  # waypoints RUA would not pass through, made into stops
        self._auto_ease_mm = 0.0  # pen height added because the paper held the pen back
        self.round_stalls = 0  # times the paper held the pen back this round (adapt.py reads it)
        self.round_freezes = 0  # moves the station froze this round; each was stopped and sent again
        self.round_abandoned = 0  # strokes given up part-way this round: the page is not the plan
        self._cal_path = ROOT / backend["calibration"] if backend.get("calibration") else None

    @classmethod
    @asynccontextmanager
    async def connect(
        cls,
        config: dict,
        backend: dict,
        console: Console,
        *,
        require_keys: bool = True,
        check_reach: bool = True,
    ):
        from hebbian_rua import StationClient
        from hebbian_rua.client.contract.station_api import ArmMode

        calibration = load_calibration(ROOT / backend["calibration"], config["typing"]["layout"])
        if require_keys and calibration.keys is None:
            raise RuntimeError(
                "No keyboard keys in calibration. Pass --paste to run without typing, or run `rsi teach` with keys."
            )
        if backend.get("sim_keyboard"):
            await console.listen_to_sim_keyboard(config["sim_keyboard"]["events_port"])
        if require_keys and calibration.keys is not None and calibration.keys.residual_m > KEY_RESIDUAL_WARNING_M:
            console.show(
                f"Warning: key teach fits to {calibration.keys.residual_m * 1000:.1f} mm RMS; reteach the keys"
            )
        async with StationClient() as station:
            arm_name = await station.resolve_arm_name(config["rua"]["arm"] or None)
            async with station.holding_lease("rsi drawing loop") as lease:
                arm = station.arm(arm_name)
                if (await arm.state()).mode != ArmMode.holding:
                    enabled = await arm.enable()
                    if not enabled.completed:
                        raise RuntimeError(f"Could not enable the arm: {enabled}")
                rua_arm = cls(station, lease, arm_name, calibration, config, backend, console, require_keys=require_keys)
                if check_reach:
                    await rua_arm.check_reach(arm)
                yield rua_arm

    def _page_pose(self, point: tuple[float, float], height_mm: float = 0.0) -> dict:
        x_offset, y_offset = self.drawing["offset_mm"]
        # Height 0 is the pen on the paper: there the tip is pressed. Above it, only the pen's length counts.
        height_mm += self.pen_longer_mm - (self.pen_press_mm if height_mm == 0 else 0.0)
        position = self.calibration.page.to_world(x_offset + point[0], y_offset + point[1], height_mm)
        return self._pose(position, self.draw_orientation)

    def _key_pose(self, char: str, height_mm: float) -> dict:
        if self.calibration.keys is None:
            raise RuntimeError("No keyboard keys in calibration; run `rsi teach` with keys or pass --paste.")
        centre = self.calibration.keys.centres[char]
        position = [c + 1e-3 * height_mm * n for c, n in zip(centre, self.calibration.keys.normal)]
        return self._pose(position, self.key_orientation)

    @staticmethod
    def _pose(position: list[float], orientation: dict) -> dict:
        return {"kind": "pose", "position": position, "orientation": orientation}

    def _reach_targets(self) -> dict[str, dict]:
        width, height, lift = self.drawing["width_mm"], self.drawing["height_mm"], self.drawing["lift_mm"]
        corners = [(0, 0), (width, 0), (0, height), (width, height)]
        targets = {f"page {c} +{h} mm": self._page_pose(c, h) for c in corners for h in (0, lift)}
        if not self.require_keys or self.calibration.keys is None:
            return targets
        heights = (self.typing["hover_mm"], -self.typing["press_mm"])
        return targets | {f"key {k!r} {h:+} mm": self._key_pose(k, h) for k in self.needed_keys for h in heights}

    async def check_reach(self, arm) -> None:
        """Fail before moving if any drawing-area corner or key pose is out of reach."""
        unreachable = [
            label
            for label, pose in self._reach_targets().items()
            if not _reachable(await arm.preview_pose(pose["position"], _orientation_model(pose["orientation"])))
        ]
        if unreachable:
            raise RuntimeError(f"Out of reach in this orientation: {', '.join(sorted(unreachable))}")

    async def fit_reachable_area(
        self,
        taught_w_mm: float,
        taught_h_mm: float,
        *,
        margin_mm: float = 5.0,
        step_mm: float = 5.0,
        min_mm: float = 40.0,
    ) -> dict[str, float | list[float]]:
        """Find the largest reachable (width_mm, height_mm, offset_mm) inside the taught page corners."""
        from hebbian_rua.client.contract.station_api import GraspOrientation

        arm = self.station.arm(self.arm_name)
        ori = GraspOrientation.model_validate(self.draw_orientation)
        lift = float(self.drawing["lift_mm"])
        ox, oy = margin_mm, margin_mm
        w = max(min_mm, float(int((taught_w_mm - 2 * margin_mm) // step_mm) * step_mm))
        h = max(min_mm, float(int((taught_h_mm - 2 * margin_mm) // step_mm) * step_mm))

        async def ok(x: float, y: float) -> bool:
            for z in (0.0, lift):
                pos = self.calibration.page.to_world(ox + x, oy + y, z + self.pen_longer_mm)
                if not _reachable(await arm.preview_pose(pos, ori)):
                    return False
            return True

        while w >= min_mm and h >= min_mm:
            c00, cw0, c0h, cwh = await ok(0, 0), await ok(w, 0), await ok(0, h), await ok(w, h)
            if c00 and cw0 and c0h and cwh:
                return {"width_mm": int(round(w)), "height_mm": int(round(h)), "offset_mm": [int(round(ox)), int(round(oy))]}
            if not c00:
                ox += step_mm
                oy += step_mm
                w -= step_mm
                h -= step_mm
            else:
                if not cw0 or (not cwh and w >= h):
                    w -= step_mm
                if not c0h or (not cwh and h > w):
                    h -= step_mm
        raise RuntimeError(
            f"Could not find a reachable area >= {min_mm:.0f}x{min_mm:.0f} mm inside the taught corners "
            f"({taught_w_mm:.0f}x{taught_h_mm:.0f} mm). Move the paper closer to the arm and reteach."
        )

    def _move(self, step: tuple[dict, list[dict]]):
        from hebbian_rua.client.contract.station_api import ActionSequenceMove

        goal, waypoints = step
        return ActionSequenceMove.model_validate(
            {"goal": goal, "waypoints": [{"at": at} for at in waypoints], "max_joint_speed": self.max_joint_speed}
        )

    def start_round(self) -> None:
        self.round_stalls = self.round_freezes = self.round_abandoned = 0

    def round_report(self) -> dict:
        """What the arm itself noticed while drawing this round, for the round's log."""
        return {
            "pen_jams": self.round_stalls,
            "station_freezes": self.round_freezes,
            "abandoned_strokes": self.round_abandoned,
            "pen_longer_mm": round(self.pen_longer_mm, 2),
            "deadband_mrad": self.deadband.table_mrad() if self.deadband else None,
        }

    async def _run(self, steps: list[tuple[dict, list[dict]]]) -> None:
        """Run moves in order: one watched joint move each on the real arm, one action sequence in the sim."""
        if not self.stepwise:
            await self._run_sequence(steps)
            return
        for goal, waypoints in steps:
            for pose in (*waypoints, goal):
                await self._goto(pose)

    async def _run_sequence(self, steps: list[tuple[dict, list[dict]]]) -> None:
        """Run moves as one action sequence, self-correcting joint reversals and execution failures."""
        from hebbian_rua.client.contract.station_api import ActionSequenceCompleted

        steps, exec_retries = list(steps), 0
        for _ in range(MAX_SEQUENCE_ATTEMPTS):
            try:
                record = await asyncio.wait_for(
                    self.lease.arm(self.arm_name).run_action_sequence([self._move(step) for step in steps]),
                    timeout=SEQUENCE_TIMEOUT_S,
                )
            except TimeoutError:
                # Stop first: the station refuses the next sequence while this one still counts as running.
                await self.lease.stop_arm(self.arm_name)
                print(f"Action sequence timed out after {SEQUENCE_TIMEOUT_S:.0f}s; skipping its remaining steps.", flush=True)
                return
            if isinstance(record.phase, ActionSequenceCompleted):
                return
            failure = getattr(record.phase, "failure", None)
            step, stage = getattr(failure, "step", None), getattr(failure, "stage", None)
            needs_stop = NEEDS_STOP.search(getattr(failure, "detail", "") or "") if stage == "preparation" else None
            if needs_stop:
                at = int(needs_stop.group(1))
                goal, waypoints = steps[step]
                steps[step : step + 1] = [(waypoints[at], waypoints[:at]), (goal, waypoints[at + 1 :])]
                self.extra_stops += 1
                continue
            if stage != "execution" or not isinstance(step, int) or not (0 <= step < len(steps)):
                break
            exec_retries += 1
            if exec_retries > MAX_EXEC_RETRIES:
                break
            print(f"Resuming from step {step} ({exec_retries}/{MAX_EXEC_RETRIES}): {failure}", flush=True)
            steps = steps[step:]
            steps[0] = (steps[0][0], [])
            await asyncio.sleep(0.3)
        raise RuntimeError(f"Action sequence did not complete: {record.phase}")

    async def _solve(self, pose: dict) -> list[float]:
        """The joint angles the station's own solver gives for `pose`."""
        arm = self.station.arm(self.arm_name)
        preview = await arm.preview_pose(pose["position"], _orientation_model(pose["orientation"]))
        if not _reachable(preview):
            raise RuntimeError(f"Out of reach: {[round(1000 * p) for p in pose['position']]} mm")
        return list(preview.outcome.pose.joints)

    async def _measured_joints(self) -> list[float]:
        if self._joints is None:
            measured = (await self.station.arm(self.arm_name).state()).measured_joints
            if measured is None:
                raise RuntimeError("The station reports no joint angles; is the arm connected?")
            self._joints = list(measured)
            if self.deadband:
                self.deadband.start_from(self._joints)
        return self._joints

    async def _goto(self, pose: dict, *, speed: float | None = None, pen_down: bool = False) -> None:
        """One joint move to `pose`, sent again if the station freezes it or the arm settles short."""
        target = await self._solve(pose)
        for _ in range(MAX_MOVE_ATTEMPTS):
            outcome = await self._move_joints(target, speed or self.max_joint_speed)
            if outcome == "completed":
                return
            if outcome == "stopped_short" and pen_down:
                raise PenJammed(f"the pen stuck short of {[round(1000 * p) for p in pose['position']]} mm")
        raise RuntimeError(f"The arm did not reach {[round(1000 * p) for p in pose['position']]} mm")

    async def _move_joints(self, target: list[float], speed: float) -> str:
        """Send one move and report how it ended: "completed", "stopped_short" or "frozen"."""
        start = await self._measured_joints()
        command = self.deadband.command(target) if self.deadband else target
        result = await self._send(command, start, speed)
        if result is not None and result.outcome == "rejected" and command != target:
            # At the edge of reach the lead can push a joint past its limit; the plain target is still valid.
            command = target
            result = await self._send(command, start, speed)
        if result is None:
            await self._unfreeze()
            return "frozen"
        achieved = getattr(getattr(result.record, "phase", None), "achieved", None)
        if result.outcome not in ("completed", "stopped_short") or achieved is None:
            self._joints = None
            raise RuntimeError(f"Move ended {result.outcome}: {result.detail}")
        self._joints = list(achieved.joints)
        if self.deadband and result.outcome == "completed":
            self.deadband.observe(command, self._joints)
        return str(result.outcome)

    async def _send(self, command: list[float], start: list[float], speed: float):
        """The station's answer to one joint move, or None if it has not answered within the move's time budget."""
        travel = max(abs(to - at) for to, at in zip(command, start))
        try:
            return await asyncio.wait_for(
                self.lease.arm(self.arm_name).move_to_joints(command, max_joint_speed=speed),
                timeout=MOVE_GRACE_S + 1.5 * travel / speed,
            )
        except TimeoutError:
            return None

    async def _unfreeze(self) -> None:
        """End a move the station has frozen, leaving the arm ready for the same move again."""
        await self.lease.stop_arm(self.arm_name)
        await asyncio.sleep(0.3)
        self._joints = None
        self.round_freezes += 1
        print("The station froze a move part-way; stopped it and sending it again.", flush=True)

    async def _warm_up(self) -> None:
        """Swing every joint both ways above the page, so the dead-band is known before the pen touches down."""
        if self.deadband is None or self.deadband.learned():
            return
        x, y = self.drawing["width_mm"] / 2, self.drawing["height_mm"] / 2
        lift, side, rise = self.drawing["lift_mm"], WARM_UP_MM, WARM_UP_LIFT_MM
        across = [((x + side, y + side), lift), ((x - side, y - side), lift)]
        up_down = [((x, y), lift + rise), ((x, y), lift - rise)]
        try:
            for xy, height in (*across, across[0], *up_down, up_down[0]):
                await self._goto(self._page_pose(xy, height), speed=self.draw_joint_speed)
        except RuntimeError as error:
            print(f"Dead-band warm-up cut short ({error}); it is learned while drawing instead.", flush=True)

    def _ease_pen(self) -> None:
        self.pen_longer_mm += JAM_EASE_MM
        self._auto_ease_mm += JAM_EASE_MM
        self.round_stalls += 1
        print(f"The paper held the pen back: raising it {JAM_EASE_MM:.1f} mm (now {self.pen_longer_mm:+.1f} mm).", flush=True)

    async def _pen_to(self, point: tuple[float, float]) -> None:
        """Slide the pen to `point` on the paper, raising it a little each time the paper holds it back."""
        while True:
            try:
                await self._goto(self._page_pose(point), speed=self.draw_joint_speed, pen_down=True)
                return
            except PenJammed:
                if self._auto_ease_mm + JAM_EASE_MM > MAX_AUTO_EASE_MM:
                    raise
                self._ease_pen()

    async def _draw_stepwise(self, points_mm: Stroke) -> None:
        """Pen down at the first point, one watched move to each waypoint, pen up wherever it got to."""
        lift, reached = self.drawing["lift_mm"], points_mm[0]
        await self._warm_up()
        await self._goto(self._page_pose(reached, lift))
        try:
            for point in densify(points_mm, self.drawing["waypoint_spacing_mm"]):
                await self._pen_to(point)
                reached = point
        except RuntimeError as error:
            self.round_abandoned += 1
            print(f"Stroke abandoned at {reached}: {error}", flush=True)
        finally:
            # Slow, like the drawing: a frozen fast lift would leave the pen resting on the paper.
            await self._goto(self._page_pose(reached, lift), speed=self.draw_joint_speed)

    def _sequence_steps(self, points_mm: Stroke) -> list[tuple[dict, list[dict]]]:
        """One continuous move per gently turning piece, with a stop at each sharp corner."""
        lift = self.drawing["lift_mm"]
        start, end = points_mm[0], points_mm[-1]
        steps = [(self._page_pose(start, lift), []), (self._page_pose(start), [])]
        for piece in split_at_corners(points_mm, self.drawing["corner_split_degrees"]):
            dense = densify(piece, self.drawing["waypoint_spacing_mm"])
            steps.append((self._page_pose(dense[-1]), [self._page_pose(p) for p in dense[1:-1]]))
        steps.append((self._page_pose(end, lift), []))
        return steps

    async def draw_polyline(self, points_mm: Stroke) -> None:
        try:
            if self.stepwise:
                await self._draw_stepwise(points_mm)
            else:
                await self._run(self._sequence_steps(points_mm))
        finally:
            self.drawn.append(list(points_mm))

    async def type_text(self, text: str) -> None:
        hover, press = self.typing["hover_mm"], -self.typing["press_mm"]
        for char in text:
            await self._run([(self._key_pose(char, h), []) for h in (hover, press, hover)])
            if self.virtual_keyboard:
                self.virtual_keyboard.key(char)

    async def _park_for_photo(self) -> None:
        """Move the gripper to a high corner away from the active drawing so the overhead camera has a clear view."""
        from hebbian_rua.client.contract.station_api import GraspOrientation

        arm = self.station.arm(self.arm_name)
        ori = GraspOrientation.model_validate(self.draw_orientation)
        park_xy = getattr(self, "photo_park_xy", (0.0, 0.0))
        for xy in (park_xy, (0.0, 0.0)):
            for height_mm in (25.0, 15.0, float(self.drawing["lift_mm"])):
                pose = self._page_pose(xy, height_mm)
                if _reachable(await arm.preview_pose(pose["position"], ori)):
                    await self._run([(pose, [])])
                    return

    async def photograph(self) -> bytes:
        if not self.camera:
            return render_page(self.drawn, self.config, with_faults=True)
        if self.config["rua"].get("rehome_for_photo", False):
            await self.lease.arm(self.arm_name).rehome()
            self._joints = None
        else:
            await self._park_for_photo()
        await asyncio.sleep(0.25)
        return (await self.station.camera_jpeg(self.camera)).jpeg

    def new_page(self) -> None:
        self.drawn = []

    def persist_z_shift(self, dz_mm: float) -> None:
        """Save an incremental Z adjustment (in mm) to the calibration file on disk so future runs start in the sweet spot."""
        if not self._cal_path or not self._cal_path.is_file() or abs(dz_mm) < 1e-6:
            return
        raw = json.loads(self._cal_path.read_text())
        if "page" not in raw:
            return
        for corner in PAGE_CORNERS:
            if corner in raw["page"]:
                raw["page"][corner][2] = round(float(raw["page"][corner][2]) + dz_mm * 1e-3, 6)
        self._cal_path.write_text(json.dumps(raw, indent=2))

    async def _probe_contact_at(
        self,
        xy: tuple[float, float],
        *,
        camera: str,
        start_mm: float,
        step_mm: float,
        max_drop_mm: float,
        ink_threshold_px: int,
        use_corners: bool = True,
    ) -> tuple[float, float, float]:
        """Step downward at page point `xy` until fresh ink appears; return world (x, y, z) at contact."""
        from hebbian_rua.client.contract.station_api import GraspOrientation

        from rsi.page import load_corners, new_ink_pixels, rectify

        corners = (
            load_corners(ROOT / self.config["backends"].get("real", {}).get("camera_corners", ""))
            if use_corners
            else None
        )
        width_mm, height_mm = self.drawing["width_mm"], self.drawing["height_mm"]
        cx, cy = xy
        arm = self.station.arm(self.arm_name)
        ori = GraspOrientation.model_validate(self.draw_orientation)
        obs_xy = (float(width_mm), 0.0) if (camera == "overhead" and cx < width_mm / 2.0) else (0.0, 0.0) if camera == "overhead" else (cx, cy)
        observe = self._page_pose(obs_xy, 10.0)
        for h_mm in (max(start_mm + 10.0, 14.0), 14.0, 10.0, 6.0):
            cand = self._page_pose(obs_xy, h_mm)
            if _reachable(await arm.preview_pose(cand["position"], ori)):
                observe = cand
                break
        await self._run([(observe, [])])
        await asyncio.sleep(0.5)

        def snap_page(raw_jpeg: bytes) -> bytes:
            if corners and camera == "overhead":
                return rectify(raw_jpeg, corners, width_mm, height_mm)
            return raw_jpeg

        dz = start_mm
        while dz >= start_mm - max_drop_mm - 1e-6:
            p_start = self._page_pose((cx, cy), dz)
            p_end = self._page_pose((min(width_mm, cx + 10.0), cy), dz)
            if not _reachable(await arm.preview_pose(p_start["position"], ori)) or not _reachable(
                await arm.preview_pose(p_end["position"], ori)
            ):
                raise RuntimeError(f"Reached arm lower limit at z={p_start['position'][2] * 1000:.1f} mm before contact.")
            before = snap_page((await self.station.camera_jpeg(camera)).jpeg)
            try:
                await self._run([(p_start, []), (p_end, []), (observe, [])])
            except RuntimeError:
                # A stall during downward probing means the pen hit the table: back off gently and record contact.
                wx, wy, world_z = p_start["position"]
                relieved_z = world_z + 0.002
                print(
                    f"({cx:.0f}, {cy:.0f}) resistance at z = {world_z * 1000:.1f} mm -> backing off +2.0 mm",
                    flush=True,
                )
                return (wx, wy, relieved_z)
            await asyncio.sleep(0.5)
            after = snap_page((await self.station.camera_jpeg(camera)).jpeg)
            ink_px = new_ink_pixels(before, after, margin_frac=0.05, drop=65)
            wx, wy, world_z = p_start["position"]
            print(f"({cx:.0f}, {cy:.0f}) z = {world_z * 1000:.1f} mm (dz={dz:+.1f} mm): {ink_px} new dark px", flush=True)
            if ink_px >= ink_threshold_px:
                # Back off half a step (at least 0.5 mm) so the saved Z is a light kiss rather than buried in the paper.
                relief_m = max(0.0005, 0.5e-3 * step_mm)
                return (wx, wy, world_z + relief_m)
            dz -= step_mm
        raise RuntimeError(f"No ink seen at ({cx:.0f}, {cy:.0f}) after dropping {max_drop_mm:.0f} mm.")

    async def find_contact(
        self,
        cal_path: Path,
        *,
        camera: str = "wrist",
        start_mm: float = 0.0,
        step_mm: float = 3.0,
        max_drop_mm: float = 42.0,
        ink_threshold_px: int = 100,
        plane: bool = False,
        use_corners: bool = True,
    ) -> float:
        """Step downward until the camera sees fresh ink on the paper, then save flat or 3-point tilted Z."""
        width_mm, height_mm = self.drawing["width_mm"], self.drawing["height_mm"]
        if plane:
            probe_points = [
                (round(width_mm * 0.15, 1), round(height_mm * 0.2, 1)),
                (round(width_mm * 0.78, 1), round(height_mm * 0.2, 1)),
                (round(width_mm * 0.45, 1), round(height_mm * 0.8, 1)),
            ]
        else:
            probe_points = [(width_mm / 2.0 - 5.0, height_mm / 2.0)]

        samples: list[tuple[float, float, float]] = []
        for xy in probe_points:
            samples.append(
                await self._probe_contact_at(
                    xy,
                    camera=camera,
                    start_mm=start_mm,
                    step_mm=step_mm,
                    max_drop_mm=max_drop_mm,
                    ink_threshold_px=ink_threshold_px,
                    use_corners=use_corners,
                )
            )
        raw = json.loads(cal_path.read_text())
        raw["page"] = fit_plane_z(samples, raw["page"])
        cal_path.write_text(json.dumps(raw, indent=2))
        zs_mm = [round(raw["page"][c][2] * 1000, 1) for c in PAGE_CORNERS]
        kind = "tilted plane" if plane else "flat"
        print(f"Contact found! Saved {kind} Z = {zs_mm} mm to {cal_path}", flush=True)
        return float(sum(s[2] for s in samples) / len(samples))


async def teach(path: Path, key_names: list[str], layout_name: str, *, page_only: bool = False) -> None:
    """Record tool poses with torque off while a person holds the tool on each point.

    Hold the marker pointing straight down on the page corners, and (unless page_only) the nub as it will type on the keys.
    """
    from hebbian_rua import StationClient

    async def ask(prompt: str) -> None:
        await asyncio.to_thread(input, f"{prompt}, then press Enter ")

    async with StationClient() as station:
        arm = station.arm(await station.resolve_arm_name(None))
        await ask("Support the arm: torque goes off next")
        await arm.disable()

        async def record(prompt: str):
            await ask(prompt)
            tool = (await arm.state()).tool
            if tool is None:
                raise RuntimeError("The station reports no tool pose; is the arm connected?")
            return tool

        page = {
            c: list((await record(f"Touch the marker tip to {PAGE_CORNER_HINTS[c]}")).position) for c in PAGE_CORNERS
        }
        key_tools = (
            {}
            if page_only
            else {k: await record(f"Rest the stylus nub on the {k!r} key without pressing") for k in key_names}
        )
    data: dict = {"page": page}
    if page_only:
        if path.is_file():
            existing = json.loads(path.read_text())
            for field in ("keys", "key_quaternion"):
                if field in existing:
                    data[field] = existing[field]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2))
        print(f"Saved page corners to {path} (no keys taught). Next: rsi plot --test-card --backend real")
        return
    keys = {k: list(tool.position) for k, tool in key_tools.items()}
    # shortcut: typing repeats the first key's orientation; hold the nub the same way on every key.
    key_quaternion = list(next(iter(key_tools.values())).quaternion)
    data["keys"] = keys
    data["key_quaternion"] = key_quaternion
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
    print(f"Key fit RMS: {key_positions(keys, key_centres(layout_name)).residual_m * 1000:.2f} mm")
