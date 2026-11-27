"""RUA's MuJoCo sim with a keyboard in the scene: `scripts/up.sh` runs this in place of the example's run.py.

Run it with the example's own Python, from anywhere:
    vendor/rua/examples/mujoco_sim/.venv/bin/python rsi/scripts/sim_with_keyboard.py --socket-directory DIR

What it adds to the example (examples/mujoco_sim at RUA 0.1.5, which it wraps without editing):
- A keyboard where `calibration/sim.json` says the keys were taught, with the layout in `config.toml`.
  Every key is a body on a spring. It registers when pushed past its actuation point, and not before.
- A stylus nub on the tool axis, `sim_keyboard.nub_mm` past the tool point, so one key is pressed at a time.
  The real nub is taped beside the fixed jaw; this one is on the axis, which is simpler and close enough.
- A white pad under the drawing area, to see where the page is. It has no collision and takes no ink.

Key events go to the rsi console as UDP datagrams on localhost (`sim_keyboard.events_port`), and to stdout.
"""

import json
import math
import socket
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

RSI = Path(__file__).resolve().parents[1]
RUA_SIM = RSI.parent / "vendor/rua/examples/mujoco_sim"
sys.path[:0] = [str(RUA_SIM), str(RSI / "src")]

import mujoco_runtime  # noqa: F401  (first: it picks the GL backend before MuJoCo loads)
import numpy as np
import run as rua_run
import scene as rua_scene
from settings import MujocoSettings

from rsi.calibration import key_positions, paper_plane
from rsi.keyboard import layout

MM = 1e-3
CAP_MM = 4.0  # keycap thickness
GAP_MM = 3.0  # between neighbouring keycaps
BEZEL_MM = 4.0
RELEASE_MM = 0.3  # a key lets go this far above its actuation point


def _numbers(*values: float) -> str:
    return " ".join(f"{value:.6g}" for value in values)


def keyboard_xml(config: dict, calibration: dict) -> tuple[list[ET.Element], list[str]]:
    """The keyboard's bodies for the scene, and the key name behind each `key_<n>` joint."""
    settings, keys = config["sim_keyboard"], layout(config["typing"]["layout"])
    keymap = key_positions(calibration["keys"], {name: (key.x, key.y) for name, key in keys.items()})
    pitch, row_pitch = float(np.linalg.norm(keymap.u_step)), float(np.linalg.norm(keymap.row_step))
    yaw = math.atan2(keymap.u_step[1], keymap.u_step[0])
    travel, nub = settings["travel_mm"] * MM, settings["nub_mm"] * MM
    # The taught height is the tool point with the nub resting on the key, so the keytop is a nub below it.
    # A plain spring from the rest position: a preload held by the joint's stop made the keys sit high.
    stiffness = settings["press_force_n"] / (settings["actuation_mm"] * MM)
    elements, names = [], []
    for index, key in enumerate(keys.values()):
        x, y, z = keymap.centres[key.name]
        body = ET.Element("body", name=f"key_body_{index}", pos=_numbers(x, y, z - nub - CAP_MM * MM / 2))
        body.set("euler", _numbers(0, 0, math.degrees(yaw)))
        ET.SubElement(
            body, "joint", name=f"key_{index}", type="slide", axis="0 0 -1", limited="true",
            range=_numbers(-travel, travel), stiffness=_numbers(stiffness), damping="2.5",
        )  # fmt: skip
        ET.SubElement(
            body, "geom", type="box", mass="0.008", rgba="0.16 0.17 0.19 1",
            size=_numbers((key.width * pitch - GAP_MM * MM) / 2, (row_pitch - GAP_MM * MM) / 2, CAP_MM * MM / 2),
        )  # fmt: skip
        elements.append(body)
        names.append(key.name)
    # The case: one box under all the keys, low enough that a key at full travel does not touch it.
    left = min(key.x - key.width / 2 for key in keys.values())
    right = max(key.x + key.width / 2 for key in keys.values())
    top, bottom = min(key.y for key in keys.values()) - 0.5, max(key.y for key in keys.values()) + 0.5
    origin = np.array(keymap.centres["1"]) - keys["1"].x * keymap.u_step - keys["1"].y * keymap.row_step
    centre = origin + (left + right) / 2 * keymap.u_step + (top + bottom) / 2 * keymap.row_step
    case_top = centre[2] - nub - CAP_MM * MM - travel - 1 * MM
    elements.append(
        ET.Element(
            "geom", name="keyboard_case", type="box", rgba="0.35 0.36 0.38 1",
            pos=_numbers(centre[0], centre[1], case_top / 2), euler=_numbers(0, 0, math.degrees(yaw)),
            size=_numbers((right - left) * pitch / 2 + BEZEL_MM * MM, (bottom - top) * row_pitch / 2 + BEZEL_MM * MM,
                          case_top / 2),
        )
    )  # fmt: skip
    return elements, names


def pad_xml(config: dict, calibration: dict) -> ET.Element:
    """A white pad under the drawing area, its top where the nub's tip draws. Seen, not touched."""
    drawing, nub = config["drawing"], config["sim_keyboard"]["nub_mm"]
    page = paper_plane(*(calibration["page"][corner] for corner in ("origin", "x_corner", "y_corner")))
    offset_x, offset_y = drawing["offset_mm"]
    centre = page.to_world(offset_x + drawing["width_mm"] / 2, offset_y + drawing["height_mm"] / 2, -nub)
    return ET.Element(
        "geom", name="drawing_pad", type="box", contype="0", conaffinity="0", rgba="1 1 1 1",
        pos=_numbers(centre[0], centre[1], centre[2] / 2),
        euler=_numbers(0, 0, math.degrees(math.atan2(page.x_axis[1], page.x_axis[0]))),
        size=_numbers(drawing["width_mm"] * MM / 2 + 0.01, drawing["height_mm"] * MM / 2 + 0.01, centre[2] / 2),
    )  # fmt: skip


def arm_with_nub(arm_model: Path, settings: dict) -> Path:
    """A copy of the arm model with a stylus on the tool axis, reaching `nub_mm` past the tool point."""
    tree = ET.parse(arm_model)
    site = tree.find(".//site[@name='gripper_frame']")
    gripper = next(body for body in tree.iter("body") if site in list(body))
    position = np.array([float(v) for v in site.get("pos").split()])
    w, x, y, z = (float(v) for v in site.get("quat").split())
    out = np.array([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)])  # the tool's +z: the approach
    radius = settings["nub_radius_mm"] * MM
    tip = position + out * (settings["nub_mm"] * MM - radius)
    ET.SubElement(
        gripper, "geom", name="typing_nub", type="capsule", size=_numbers(radius), mass="0.003",
        fromto=_numbers(*(position - out * 0.02), *tip), rgba="0.9 0.2 0.2 1",
    )  # fmt: skip
    patched = arm_model.with_name(arm_model.stem + ".nub.xml")
    tree.write(patched)
    return patched


class SimKeyboard:
    """Watches the key joints and reports each key going down and coming up."""

    def __init__(self, model, data, names: list[str], settings: dict) -> None:
        self.data, self.names, self.settings = data, names, settings
        self.addresses = [int(model.joint(f"key_{index}").qposadr[0]) for index in range(len(names))]
        self.down_since: dict[int, float] = {}
        self.next_repeat: dict[int, float] = {}
        self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.target = ("127.0.0.1", settings["events_port"])

    def emit(self, event: str, key: str, **more) -> None:
        message = {"event": event, "key": key, "sim_seconds": round(float(self.data.time), 3), **more}
        print(json.dumps(message), flush=True)
        self.out.sendto(json.dumps(message).encode(), self.target)

    def poll(self) -> None:
        now, actuation = float(self.data.time), self.settings["actuation_mm"] * MM
        delay, rate = self.settings["repeat_delay_s"], self.settings["repeat_per_s"]
        for index, address in enumerate(self.addresses):
            depth = float(self.data.qpos[address])
            if index not in self.down_since and depth >= actuation:
                self.down_since[index] = now
                self.next_repeat[index] = now + delay if delay > 0 else math.inf
                self.emit("down", self.names[index])
            elif index in self.down_since and depth <= actuation - RELEASE_MM * MM:
                self.emit("up", self.names[index], held_seconds=round(now - self.down_since.pop(index), 3))
            elif index in self.down_since and now >= self.next_repeat[index]:
                self.next_repeat[index] = now + 1 / rate
                self.emit("down", self.names[index], repeat=True)


def main(socket_directory: Path) -> None:
    config = tomllib.loads((RSI / "config.toml").read_text())
    calibration = json.loads((RSI / config["backends"]["rua-sim"]["calibration"]).read_text())
    bodies, names = keyboard_xml(config, calibration)

    environment = ET.parse(MujocoSettings().environment)
    world = environment.find("worldbody")
    world.extend([*bodies, pad_xml(config, calibration)])
    environment_path = socket_directory / "environment_with_keyboard.xml"
    environment.write(environment_path)

    # The example builds its scene and loop inside main(); these three names are where it lets us in.
    stock_arm_model, stock_serve = rua_scene.simulated_arm_model, rua_run.serve_plants

    def arm_model_with_nub(profile_urdf):
        arm_model, camera_frame = stock_arm_model(profile_urdf)
        return arm_with_nub(arm_model, config["sim_keyboard"]), camera_frame

    def serve_with_keyboard(model, data, arms, directory, *, after_step=None, **options):
        keyboard = SimKeyboard(model, data, names, config["sim_keyboard"])
        print(
            f"keyboard: {len(names)} keys ({config['typing']['layout']}), events to UDP {keyboard.target}", flush=True
        )

        def step() -> None:
            if after_step is not None:
                after_step()
            keyboard.poll()

        return stock_serve(model, data, arms, directory, after_step=step, **options)

    rua_scene.simulated_arm_model = arm_model_with_nub
    rua_run.serve_plants = serve_with_keyboard
    rua_run.MujocoSettings = lambda **fields: MujocoSettings(environment=environment_path, **fields)
    rua_run.main(socket_directory)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--socket-directory":
        sys.exit(__doc__)
    main(Path(sys.argv[2]))
