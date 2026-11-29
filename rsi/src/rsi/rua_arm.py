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
STALL_EASE_MM = 0.7
MAX_AUTO_EASE_MM = 6.0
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
        self.max_joint_speed = config["rua"]["max_joint_speed"]
        # Drawing points straight down at a fixed jaw yaw: a 5-joint SO-101 cannot hold one taught
        # orientation across the page, and a downward marker's tip stays on the approach axis at any yaw.
        yaw = config["rua"]["jaw_yaw_degrees"]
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
        self._auto_ease_mm = 0.0  # automatic Z lift added if pen friction stalls a stroke
        self.round_stalls = 0  # friction stalls / timeouts observed in the current round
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
        from hebbian_rua.client.contract.station_api import GraspOrientation, QuaternionOrientation
        from pydantic import TypeAdapter

        orientation = TypeAdapter(GraspOrientation | QuaternionOrientation)
        unreachable = [
            label
            for label, pose in self._reach_targets().items()
            if not _reachable(
                await arm.preview_pose(pose["position"], orientation.validate_python(pose["orientation"]))
            )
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

    def _raise_step_z(self, step: tuple[dict, list[dict]], delta_mm: float) -> tuple[dict, list[dict]]:
        """Shift a step's goal and waypoints upward along the page normal by delta_mm."""
        delta = [1e-3 * delta_mm * n for n in self.calibration.page.normal]

        def shift(pose: dict) -> dict:
            return {**pose, "position": [p + d for p, d in zip(pose["position"], delta)]}

        goal, waypoints = step
        return shift(goal), [shift(w) for w in waypoints]

    async def _run(self, steps: list[tuple[dict, list[dict]]], *, allow_ease: bool = False) -> None:
        """Run moves as one action sequence, self-correcting joint reversals and execution stalls."""
        from hebbian_rua.client.contract.station_api import ActionSequenceCompleted

        steps, exec_retries, same_step_fails = list(steps), 0, 0
        for _ in range(MAX_SEQUENCE_ATTEMPTS):
            try:
                record = await asyncio.wait_for(
                    self.lease.arm(self.arm_name).run_action_sequence([self._move(step) for step in steps]),
                    timeout=SEQUENCE_TIMEOUT_S,
                )
            except TimeoutError:
                try:
                    await self.lease.stop_arm(self.arm_name)
                    await asyncio.sleep(0.3)
                except Exception:
                    pass
                self.round_stalls += 2
                if allow_ease and self._auto_ease_mm + STALL_EASE_MM <= MAX_AUTO_EASE_MM:
                    self.pen_longer_mm += STALL_EASE_MM
                    self._auto_ease_mm += STALL_EASE_MM
                    print(
                        f"Action sequence timed out (pen pressure?): stopped arm and easing pen height +{STALL_EASE_MM:.1f} mm "
                        f"(total longer_mm={self.pen_longer_mm:.1f} mm)",
                        flush=True,
                    )
                else:
                    print(f"Action sequence timed out after {SEQUENCE_TIMEOUT_S:.0f}s; stopped arm and skipping remaining step.", flush=True)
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
            same_step_fails = same_step_fails + 1 if step == 0 else 1
            exec_retries += 1
            if exec_retries > MAX_EXEC_RETRIES:
                if len(steps) > 1:
                    print(f"Skipping stuck step after {MAX_EXEC_RETRIES} retries; continuing stroke.", flush=True)
                    steps = steps[step + 1 :]
                    exec_retries, same_step_fails = 0, 0
                    continue
                return
            steps = steps[step:]
            steps[0] = (steps[0][0], [])
            if allow_ease and same_step_fails >= 2 and self._auto_ease_mm + STALL_EASE_MM <= MAX_AUTO_EASE_MM:
                self.round_stalls += 1
                self.pen_longer_mm += STALL_EASE_MM
                self._auto_ease_mm += STALL_EASE_MM
                steps = [self._raise_step_z(s, STALL_EASE_MM) for s in steps]
                print(
                    f"Pen friction detected: easing pen height +{STALL_EASE_MM:.1f} mm "
                    f"(total longer_mm={self.pen_longer_mm:.1f} mm)",
                    flush=True,
                )
            else:
                print(f"Resuming stroke from step {step} ({exec_retries}/{MAX_EXEC_RETRIES}): {failure}", flush=True)
            await asyncio.sleep(0.3)
        raise RuntimeError(f"Action sequence did not complete: {record.phase}")

    async def draw_polyline(self, points_mm: Stroke) -> None:
        lift = self.drawing["lift_mm"]
        start, end = points_mm[0], points_mm[-1]
        steps = [(self._page_pose(start, lift), []), (self._page_pose(start), [])]
        point_to_point = self.drawing.get("point_to_point", False)
        for piece in split_at_corners(points_mm, self.drawing["corner_split_degrees"]):
            dense = densify(piece, self.drawing["waypoint_spacing_mm"])
            if point_to_point:
                steps.extend((self._page_pose(p), []) for p in dense[1:])
            else:
                steps.append((self._page_pose(dense[-1]), [self._page_pose(p) for p in dense[1:-1]]))
        steps.append((self._page_pose(end, lift), []))
        try:
            await self._run(steps, allow_ease=True)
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
