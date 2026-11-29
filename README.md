# so101-hackathon

Team 1's entry for the Hebbian x Gemini Robotics and Physical AI Hackathon, Sun 29 Nov 2026: **RSI, the arm that prompts itself.**

An SO-101 draws a picture. Gemini compares the page with the plan, says what makes it hard to recognise, and writes art direction for the next attempt. Then the arm draws again.

Read `docs/brief.md` first: the idea, the plan for the day, what is settled and what is open.

**Changed on 29 Nov:** the loop no longer asks blind guessers what the page shows, and the critic's prompt has no length limit, because the arm no longer types it. `rsi screen`, `rsi guess`, `--subject` and `loop.max_prompt_chars` are gone. The dated sections below and `docs/brief.md` describe the plan as it stood; `rsi/README.md` describes the loop as it is.

## Start here (10 minutes, no arm)

You need [uv](https://docs.astral.sh/uv/) (`brew install uv`). It fetches Python 3.12 itself.

```sh
git clone https://github.com/so101-lab/so101-hackathon && cd so101-hackathon/rsi
uv sync
cp .env.example .env         # add GEMINI_API_KEY, or the stand-in provider's two lines
uv run pytest                # the tests; no key needed
uv run rsi run               # the loop on a mock arm: type a goal such as "draw a cat" and press Enter
uv run rsi view              # in a second terminal, then open http://127.0.0.1:8778
```

`rsi/README.md` has every command, with what was checked and what was not.

## Where things are

| Path | What |
|---|---|
| `docs/brief.md` | The brief: idea, loop, day plan, stage version, options, and what to do before Sunday |
| `rsi/` | The loop and its tools. `rsi/README.md` is the manual |
| `rsi/config.toml`, `rsi/prompts/` | Model names, limits, pens, keyboard; the prompts each model gets |
| `docs/results/` | The first runs on the mock and the MuJoCo arm (26 Nov), and their analysis |
| `docs/sessions/` | Dated notes of what was built and measured |
| `scripts/`, `perception/`, `vendor/rua` | The kit: station, MuJoCo sim, cameras, GPU perception server (below) |

## State on 27 Nov

- **Runs end to end:** the loop on the mock arm and on the MuJoCo arm with a keyboard in the scene, with stand-in models.
- **Has not run:** any Gemini model, any picture model, hand tracking on a real camera, and anything on a real arm, marker or keyboard.
- **So the first job with a Gemini key** is one mock run of `rsi run`, then `rsi screen` to pick the subject.

## What needs the team and the arm

1. **Tool mount.** The marker and the typing nub share one gripper, and pointing straight down the lower one touches first. Try it on the real gripper (`docs/brief.md`, section 2).
2. **Teach and check:** `rsi teach`, then `rsi plot --test-card`, `rsi pen --measure`, and `rsi corners` for the camera crop.
3. **Keyboard:** key repeat off, the terminal in focus, one typed sentence.
4. **Timing:** one stroke and one phrase on the real arm (`rsi/scripts/time_arm.py`), then set `loop.max_strokes` and `loop.max_prompt_chars`.
5. **Entry:** four names, a public repo, the 1-minute video.

Roles for the day are in `docs/brief.md`: arm, agent, props, story.

## Things to bring

The event provides one SO-101 per team and nothing else.

**To draw**
- [ ] Pens: felt-tip markers, a Sharpie, a fat whiteboard marker, and spares of each. Black reads best for the camera.
- [ ] A4 paper, at least 40 sheets: every round uses a fresh sheet.
- [ ] A clipboard, and a backing sheet under the page: Sharpie ink goes through paper.
- [ ] For the pen mount: foam, rubber bands, masking tape, double-sided tape, cable ties.

**To type**
- [ ] The keyboard: Logitech MX Mechanical Mini, charged, with its Logi Bolt receiver. It is wireless only: its USB-C port charges and carries no keys. Pair it with the Mac before the day; the receiver is steadier than Bluetooth in a crowded room.
- [ ] Typing tips: rubber stylus nubs or pencil-eraser nubs, several.
- [ ] Tape or a non-slip mat to hold the keyboard still.
- [ ] A clear keyboard cover or cling film, for the tool-mount option where the marker itself presses the keys.

**To see and film**
- [ ] An overhead USB webcam with a mount, clamp or small tripod that looks straight down at the page.
- [ ] A phone and a tripod for the video.
- [ ] A desk lamp: steady light keeps the camera crop and the ink measure steady.
- [ ] A screen or a second laptop for the viewer (`rsi view`), and an HDMI or USB-C display adapter for the stage.

**Machines and power**
- [ ] The controller laptop, set up before leaving: repo cloned, `uv sync --extra rua` done, `.env` filled in, and one mock run finished.
- [ ] A GPU host (optional, for the perception server) and chargers.
- [ ] An Ethernet cable and USB-C Ethernet adapter (see "Direct Ethernet link" below).
- [ ] A USB hub, spare USB-C and USB-A cables, a power strip and an extension cord.
- [ ] For air tracing without Wi-Fi: MediaPipe saved beside `rsi/scripts/air_trace.html` (its first comment says how).

**Small things**
- [ ] A ruler or calipers: key travel, pen length, line width.
- [ ] Scissors, a cutter, and wipes for ink on the table or the keys.

## The kit: station, sim and perception

The controller machine runs the RUA agent loop and drives the arm. An optional CUDA GPU host runs the perception
server.

### Layout

| Path | What |
|---|---|
| `scripts/up.sh`, `scripts/down.sh` | Start / stop everything in one tmux session `so101` (LiveKit, station, MuJoCo, viewer; perception with `PERCEPTION=1`) |
| `scripts/watch.html`, `scripts/record_camera.sh` | Watch the station cameras live in a browser; record one to MP4 |
| `perception/server.py` | `POST /perceive`: image + task → GraspMolmo grasp point + SAM2 object mask |
| `perception/perceive_agent.py` | RUA's agent quickstart plus a `perceive` tool: camera frame → server → grasp point, mask box and an overlay image for the model |
| `perception/time_call.py` | Time calls to the server from any machine (standard library only) |
| `perception/MODEL_REVISIONS.txt` | Pinned Hugging Face revisions of both models |
| `rsi/` | The RSI drawing loop (own uv project; see `rsi/README.md`). Its `scripts/sim_with_keyboard.py` is the sim `up.sh` starts: the arm, a keyboard and a drawing pad |
| `vendor/rua` | `Hebbian-Robotics/rua` checkout (git-ignored, see setup) |

### Setup (Linux x86-64; RUA wheels need glibc 2.39+)

```sh
# RUA checkout for the examples, pinned
git clone https://github.com/Hebbian-Robotics/rua.git vendor/rua && git -C vendor/rua checkout cd768fd
uv sync --project vendor/rua/examples/mujoco_sim --locked
uv sync --project vendor/rua/examples/python --locked
# Without Rust, skip `rua-dev setup`: point the checkout at the wheel's copy of the SO-101 models
ln -s ../examples/python/.venv/share/hebbian-robot-use/robots/so101 vendor/rua/robots/so101

# Perception env. transformers 4.52.4 as GraspMolmo's own setup.py pins; 4.57 breaks Molmo's KV cache.
# SAM2 pulls PyPI torch (2.15.0+cu132 on 2026-11-24): fine on driver 580. On driver 570 add
#   --index-url https://download.pytorch.org/whl/cu128 --reinstall-package torch --reinstall-package torchvision torch torchvision
cd perception && uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python "transformers==4.52.4" accelerate einops pillow fastapi "uvicorn[standard]" \
  python-multipart huggingface_hub pytest "git+https://github.com/facebookresearch/sam2.git"
```

LiveKit (live USB/phone camera video in the viewer, and recordings): a local server, started by `scripts/up.sh`
when `.env` has `LIVEKIT_URL=ws://127.0.0.1:7880`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` (any random pair).

```sh
gh release download v1.13.11 --repo livekit/livekit -p 'livekit_1.13.11_linux_amd64.tar.gz' -p checksums.txt
grep linux_amd64 checksums.txt | sha256sum -c - && tar -xzf livekit_1.13.11_linux_amd64.tar.gz livekit-server
install -m 755 livekit-server ~/.local/bin/
```

The sim's cameras are snapshot-only (RUA doesn't publish them to LiveKit). Real cameras do: `scripts/up.sh --camera laptop=0`
(the built-in webcam; `rua camera-devices` lists devices) publishes it live to the viewer and into recordings. Recordings land in `runs/recordings/<id>/recording.mcap`
(joint states, station state; video only from LiveKit cameras) and open in Foxglove.

Copy `.env.example` to `.env` (git-ignored) and fill it in: `GEMINI_API_KEY=...`. RUA reads it from the directory you run from.
Without a Gemini key, Neuralwatt works through RUA's OpenAI provider as is (checked 2026-11-24):
`OPENAI_BASE_URL=https://api.neuralwatt.com/v1`, `OPENAI_API_KEY=<Neuralwatt key>`, `OPENAI_MODEL=deepseek-v4.1-flash`.

### Run

```sh
scripts/up.sh                                       # LiveKit, station, sim arm, viewer in tmux `so101`
PERCEPTION=1 scripts/up.sh --camera laptop=0        # plus the GPU perception server and the webcam
tmux attach -t so101                                # watch logs; Ctrl-b n/p switches windows, Ctrl-b d detaches
scripts/down.sh                                     # stop everything
cd /tmp && ~/repos/so101-hackathon/vendor/rua/examples/python/.venv/bin/python \
  ~/repos/so101-hackathon/vendor/rua/examples/python/hello_robot.py   # no LLM; moves the arm
cd perception && .venv/bin/uvicorn server:app --host 0.0.0.0 --port 8800
python3 perception/time_call.py frame.jpg "pick up the red cup" http://10.42.0.1:8800 5
vendor/rua/examples/python/.venv/bin/python vendor/rua/examples/python/agent_quickstart.py \
  "Wave hello" --camera sim_overview --provider openai --max-turns 10   # LLM agent, from the repo root
vendor/rua/examples/python/.venv/bin/python perception/perceive_agent.py \
  "Pick up the mug" --camera laptop --provider openai --max-turns 15   # same agent with the perceive tool
```

RUA's viewer (3D arm from live joint state, manual control, agent, recordings): build once with Node 24 and
pnpm 12.16.1 (`cd vendor/rua && pnpm install --frozen-lockfile && pnpm build`), then in tmux
`cd vendor/rua && set -a && . ../../.env && set +a && pnpm start:viewer` and open <http://127.0.0.1:8793/viewer/>
(or via SSH tunnel: `ssh -N -L 8793:127.0.0.1:8793 <station-host>`). Live video in it needs LiveKit; snapshots don't.

Watch the cameras live: open `scripts/watch.html` in a browser on the station machine; remotely, first
`ssh -N -L 8792:127.0.0.1:8792 <station-host>` (the station only listens on localhost). Record a run:
`scripts/record_camera.sh [sim_overview|sim_wrist] [out.mp4]` (into `runs/`), then Ctrl-C, or `kill` if it runs in the background.

Run RUA scripts from outside `vendor/rua`: inside it, the source `hebbian_rua/` shadows the installed wheel.
After a few hours idle the station drops the simulated arm (`ArmRecoveryEnded`): rerun `scripts/up.sh`.

### Direct Ethernet link without venue Wi-Fi

Direct Ethernet cable between the controller and GPU host. On the GPU host, once:

```sh
sudo nmcli connection add type ethernet ifname enp131s0 con-name hackathon-direct \
  ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled
sudo nmcli connection up hackathon-direct
```

The controller gets a 10.42.0.x address by DHCP. Server: `http://10.42.0.1:8800`. Travel router instead: both join
its network and use the GPU host's address from `ip -br addr`. Tailscale needs internet to set up connections,
so don't rely on it at the venue.

On the controller, set `PERCEPTION_URL=http://10.42.0.1:8800` in `.env` so `perceive_agent.py` reaches the server.
The perception server has no authentication. Run it only on the direct link or the travel router.
