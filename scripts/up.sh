#!/usr/bin/env bash
# Start the whole kit in one tmux session, `so101`, one window per service:
#   livekit (if .env has LIVEKIT_URL), station, mujoco, viewer, and perception when PERCEPTION=1.
# The sim has a keyboard in it (rsi/scripts/sim_with_keyboard.py). KEYBOARD=0 runs RUA's plain example instead;
# then set virtual_keyboard = true and sim_keyboard = false under [backends.rua-sim] in rsi/config.toml.
# Extra arguments go to `rua serve`, e.g. scripts/up.sh --camera laptop=0 (list devices: rua camera-devices).
# Watch: tmux attach -t so101 (Ctrl-b n / p to switch windows, Ctrl-b d to detach). Stop: scripts/down.sh
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
R="$KIT/vendor/rua"
W=/tmp/hebbian-station   # short on purpose: Unix socket paths must stay under 108 bytes
SESSION=so101

"$KIT/scripts/down.sh"
if [ -f "$KIT/.env" ]; then set -a; . "$KIT/.env"; set +a; fi
rm -rf "$W" /tmp/hebbian-station.log && mkdir -p "$W"

# Every window runs with the .env values: tmux gives new windows the server's environment, not this script's.
env_flags=()
while IFS='=' read -r name _; do
  [[ "$name" =~ ^[A-Z_][A-Z0-9_]*$ ]] && env_flags+=(-e "$name=${!name}")
done < <(grep -E '^[A-Z_][A-Z0-9_]*=' "$KIT/.env" 2>/dev/null || true)

window() {  # window NAME DIRECTORY COMMAND: the first call creates the session
  local name="$1" directory="$2" command="$3 2>&1 | tee /tmp/so101-$1.log"
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    tmux new-window -d -t "$SESSION" -n "$name" -c "$directory" "${env_flags[@]}" "$command"
  else
    tmux new-session -d -s "$SESSION" -n "$name" -c "$directory" "${env_flags[@]}" "$command"
  fi
}

station_flags=()
if [ -n "${LIVEKIT_URL:-}" ]; then
  # Local only; at the venue, add --bind for the cable address so the Mac's browser can reach it.
  env_flags+=(-e "LIVEKIT_KEYS=$LIVEKIT_API_KEY: $LIVEKIT_API_SECRET")
  window livekit "$KIT" "$HOME/.local/bin/livekit-server --bind 127.0.0.1"
  until curl -s -o /dev/null http://127.0.0.1:7880; do sleep 0.5; done
  mkdir -p "$KIT/runs/recordings"
  station_flags=(--room so101 --enable-recording --recordings-directory "$KIT/runs/recordings")
fi

# Run from /tmp: inside the checkout, its source hebbian_rua/ shadows the installed wheel.
window station /tmp "$R/examples/python/.venv/bin/rua serve --profile $R/examples/mujoco_sim/profiles/single.toml \
  --work-directory $W --simulator-connect-seconds 120 ${station_flags[*]}${*:+$(printf ' %q' "$@")}"
until grep -q 'plant sockets are ready' /tmp/so101-station.log 2>/dev/null; do sleep 1; done
if [ "${KEYBOARD:-1}" = 1 ]; then SIM="$KIT/rsi/scripts/sim_with_keyboard.py"; else SIM="$R/examples/mujoco_sim/run.py"; fi
window mujoco /tmp "MUJOCO_GL=${MUJOCO_GL:-egl} $R/examples/mujoco_sim/.venv/bin/python $SIM --socket-directory $W"
window viewer "$R" "fnm exec --using 24 -- pnpm start:viewer"
if [ "${PERCEPTION:-0}" = 1 ]; then
  window perception "$KIT/perception" ".venv/bin/uvicorn server:app --host 0.0.0.0 --port 8800"
fi

for _ in $(seq 1 90); do
  if curl -s http://127.0.0.1:8792/state | grep -q '"measured_joints": *\[[-0-9]'; then
    echo "up: station http://127.0.0.1:8792/state, viewer http://127.0.0.1:8793/viewer/ (tmux attach -t $SESSION)"
    [ "${PERCEPTION:-0}" = 1 ] && echo "perception loading (~1 min): http://127.0.0.1:8800/health"
    exit 0
  fi
  sleep 1
done
echo "no joint feedback after 90 s; see /tmp/so101-station.log and /tmp/so101-mujoco.log" >&2
exit 1
