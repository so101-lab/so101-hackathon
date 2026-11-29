# fusion

Depth from the top camera (Orbbec Dabai DC1) and the wrist camera (Intel RealSense D405), fused into 1 cm voxels around the SO-101 in [Rerun](https://rerun.io). The arm model moves with the station's joint readings.

Voxel colours: **blue** = top camera only, **red** = wrist only, **magenta** = both.

```sh
cd fusion
uv sync
uv run fusion          # opens the Rerun viewer
uv run pytest          # geometry, and our kinematics against Rerun's on the SO-101 model
```

## Before the first run

- **Orbbec USB access.** The Dabai's depth sensor is a plain USB device, so it needs the SDK's udev rules once per machine:
  `sudo cp .venv/lib/python3.12/site-packages/pyorbbecsdk/shared/99-obsensor-libusb.rules /etc/udev/rules.d/ && sudo udevadm control --reload-rules && sudo udevadm trigger`
- **Don't give the station the D405.** Its colour and depth come from one sensor, and depth won't start while `rua serve` streams its colour. Start the kit with the top camera only, e.g. `scripts/up.sh --camera top=<Dabai colour index>` (list them: `rua camera-devices`).
- **The station is optional.** Without it the top camera still works; the wrist camera needs joint readings to be placed.

## What is not done

- **Camera poses are hand guesses** in `config.toml`. The top camera is placed by `position` and `look_at` in `base_link`; move them until the table lies flat at z = 0 and objects sit where they are. The wrist camera is an offset on `gripper_link`. There is no calibration routine yet.
- **On the sim, the wrist cloud means nothing.** The joints are the simulated arm's, not where the real camera is.
- **No arm self-filter.** Voxels on the arm's own body stay in.
