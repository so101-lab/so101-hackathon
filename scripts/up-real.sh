#!/usr/bin/env bash
# Start the station for the REAL SO-101 arm and cameras in tmux `so101` (no MuJoCo):
#   livekit (if .env has LIVEKIT_URL), station (`rua serve --profile auto`), viewer.
#
# Pass USB cameras as `--camera name=device`, e.g.:
#   scripts/up-real.sh --camera overhead=/dev/video4 --camera wrist=/dev/video10
# List devices: vendor/rua/examples/python/.venv/bin/rua camera-devices
# Override profile: PROFILE=$HOME/.config/rua/so101.toml scripts/up-real.sh ...
# Watch: tmux attach -t so101 (Ctrl-b n / p to switch windows, Ctrl-b d to detach). Stop: scripts/down.sh
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
R="$KIT/vendor/rua"
W=/tmp/hebbian-station
SESSION=so101

"$KIT/scripts/down.sh"
if [ -f "$KIT/.env" ]; then set -a; . "$KIT/.env"; set +a; fi
rm -rf "$W" /tmp/hebbian-station.log && mkdir -p "$W"

env_flags=()
while IFS='=' read -r name _; do
  [[ "$name" =~ ^[A-Z_][A-Z0-9_]*$ ]] && env_flags+=(-e "$name=${!name}")
done < <(grep -E '^[A-Z_][A-Z0-9_]*=' "$KIT/.env" 2>/dev/null || true)

window() {
  local name="$1" directory="$2" command="$3 2>&1 | tee /tmp/so101-$1.log"
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    tmux new-window -d -t "$SESSION" -n "$name" -c "$directory" "${env_flags[@]}" "$command"
  else
    tmux new-session -d -s "$SESSION" -n "$name" -c "$directory" "${env_flags[@]}" "$command"
  fi
}

station_flags=()
if [ -n "${LIVEKIT_URL:-}" ]; then
  env_flags+=(-e "LIVEKIT_KEYS=$LIVEKIT_API_KEY: $LIVEKIT_API_SECRET")
  window livekit "$KIT" "$HOME/.local/bin/livekit-server --bind 127.0.0.1"
  until curl -s -o /dev/null http://127.0.0.1:7880; do sleep 0.5; done
  mkdir -p "$KIT/runs/recordings"
  station_flags=(--room so101 --enable-recording --recordings-directory "$KIT/runs/recordings")
else
  station_flags=(--local-cameras-only)
fi

window station /tmp "$R/examples/python/.venv/bin/rua serve --profile ${PROFILE:-auto} \
  --work-directory $W --manual-control ${station_flags[*]}${*:+$(printf ' %q' "$@")}"
window viewer "$R" "fnm exec --using 24 -- pnpm start:viewer"
if [ "${PERCEPTION:-0}" = 1 ]; then
  window perception "$KIT/perception" ".venv/bin/uvicorn server:app --host 0.0.0.0 --port 8800"
fi

for _ in $(seq 1 30); do
  if curl -s http://127.0.0.1:8792/state | grep -q '"measured_joints": *\[[-0-9]'; then
    echo "up (real arm): station http://127.0.0.1:8792/state, viewer http://127.0.0.1:8793/viewer/ (tmux attach -t $SESSION)"
    echo "cameras: $(curl -s http://127.0.0.1:8792/cameras)"
    exit 0
  fi
  sleep 1
done
echo "no joint feedback after 30 s; see /tmp/so101-station.log (did you run 'so101 setup' for this arm?)" >&2
exit 1
