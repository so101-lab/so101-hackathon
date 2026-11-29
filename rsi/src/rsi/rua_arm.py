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
from rsi.calibration import KeyMap, PageFrame, key_positions, paper_plane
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

    @classmethod
    @asynccontextmanager
    async def connect(cls, config: dict, backend: dict, console: Console, *, require_keys: bool = True):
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

    def _move(self, step: tuple[dict, list[dict]]):
        from hebbian_rua.client.contract.station_api import ActionSequenceMove

        goal, waypoints = step
        return ActionSequenceMove.model_validate(
            {"goal": goal, "waypoints": [{"at": at} for at in waypoints], "max_joint_speed": self.max_joint_speed}
        )

    async def _run(self, steps: list[tuple[dict, list[dict]]]) -> None:
        """Run moves as one action sequence. Each step is a goal pose and the waypoints passed on the way to it."""
        from hebbian_rua.client.contract.station_api import ActionSequenceCompleted

        steps, retried = list(steps), False
        for _ in range(MAX_SEQUENCE_ATTEMPTS):
            record = await self.lease.arm(self.arm_name).run_action_sequence([self._move(step) for step in steps])
            if isinstance(record.phase, ActionSequenceCompleted):
                return
            failure = getattr(record.phase, "failure", None)
            step, stage = getattr(failure, "step", None), getattr(failure, "stage", None)
            # RUA plans the whole sequence before moving. It refuses a waypoint where every joint must stop
            # or turn back, and asks for a separate step there. Nothing has moved yet, so split and plan again.
            needs_stop = NEEDS_STOP.search(getattr(failure, "detail", "") or "") if stage == "preparation" else None
            if needs_stop:
                at = int(needs_stop.group(1))
                goal, waypoints = steps[step]
                steps[step : step + 1] = [(waypoints[at], waypoints[:at]), (goal, waypoints[at + 1 :])]
                self.extra_stops += 1
                continue
            # Step 0 is always the move in the air above a stroke or key, so retrying cannot ink twice.
            # The sim's first move after enable once stopped short of target (2026-11-26) and passed on replay.
            if step == 0 and not retried:
                retried = True
                print(f"Retrying after a failed approach move: {failure}", flush=True)
                await asyncio.sleep(1)
                continue
            break
        raise RuntimeError(f"Action sequence did not complete: {record.phase}")

    async def draw_polyline(self, points_mm: Stroke) -> None:
        lift = self.drawing["lift_mm"]
        start, end = points_mm[0], points_mm[-1]
        steps = [(self._page_pose(start, lift), []), (self._page_pose(start), [])]
        for piece in split_at_corners(points_mm, self.drawing["corner_split_degrees"]):
            dense = densify(piece, self.drawing["waypoint_spacing_mm"])
            steps.append((self._page_pose(dense[-1]), [self._page_pose(p) for p in dense[1:-1]]))
        steps.append((self._page_pose(end, lift), []))
        await self._run(steps)
        self.drawn.append(list(points_mm))

    async def type_text(self, text: str) -> None:
        hover, press = self.typing["hover_mm"], -self.typing["press_mm"]
        for char in text:
            await self._run([(self._key_pose(char, h), []) for h in (hover, press, hover)])
            if self.virtual_keyboard:
                self.virtual_keyboard.key(char)

    async def photograph(self) -> bytes:
        if not self.camera:
            return render_page(self.drawn, self.config, with_faults=True)
        if self.config["rua"].get("rehome_for_photo", False):
            await self.lease.arm(self.arm_name).rehome()
        return (await self.station.camera_jpeg(self.camera)).jpeg

    def new_page(self) -> None:
        self.drawn = []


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
