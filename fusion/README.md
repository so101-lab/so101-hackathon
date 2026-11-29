# fusion

Depth from the top camera (Orbbec Dabai DC1) and the wrist camera (Intel RealSense D405), fused into 1 cm voxels around the SO-101. Two viewers share one pipeline (`src/fusion/pipeline.py`):

- **MuJoCo** (`uv run fusion-mujoco`): MuJoCo's own viewer, no RUA station. The arm starts at `[arm] start_joints_rad` in `config.toml`; move it with the Joint sliders in the right panel, and the wrist camera follows the gripper.
- **Rerun** (`uv run fusion`): the arm model follows the RUA station's joint readings.

Voxel colours: **blue** = top camera only, **red** = wrist only, **magenta** = both.

```sh
cd fusion
uv sync
uv run fusion-mujoco   # MuJoCo viewer, no station needed
uv run fusion          # Rerun viewer, joints from the RUA station
uv run pytest          # geometry, kinematics against Rerun's, and the MuJoCo drawing
```

## Before the first run

- **Orbbec USB access.** The Dabai's depth sensor is a plain USB device, so it needs the SDK's udev rules once per machine:
  `sudo cp .venv/lib/python3.12/site-packages/pyorbbecsdk/shared/99-obsensor-libusb.rules /etc/udev/rules.d/ && sudo udevadm control --reload-rules && sudo udevadm trigger`
- **Rerun viewer only: don't give the station the D405.** Its colour and depth come from one sensor, and depth won't start while `rua serve` streams its colour. Start the kit with the top camera only, e.g. `scripts/up.sh --camera top=<Dabai colour index>` (list them: `rua camera-devices`).
- **Rerun viewer only: the station is optional.** Without it the top camera still works; the wrist camera needs joint readings to be placed.

## What is not done

- **Camera poses are hand guesses** in `config.toml`. The top camera is placed by `position` and `look_at` in `base_link`; move them until the table lies flat at z = 0 and objects sit where they are. The wrist camera is an offset on `gripper_link`. There is no calibration routine yet.
- **Nothing reads the real arm's joints without the station.** In MuJoCo the wrist voxels follow the model's pose, so they line up only when the sliders match the real arm. A Feetech servo reader would close that gap.
- **No arm self-filter.** Voxels on the arm's own body stay in.
