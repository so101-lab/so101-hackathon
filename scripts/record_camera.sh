#!/usr/bin/env bash
# Record a station camera to MP4 until Ctrl-C (or SIGTERM): scripts/record_camera.sh [CAMERA] [OUT.mp4]
set -euo pipefail
camera="${1:-sim_overview}"
out="${2:-runs/$(date +%Y%m%d-%H%M%S)-${camera}.mp4}"
station="${HEBBIAN_STATION_URL:-http://127.0.0.1:8792}"
frames="$(mktemp -d)"
i=0  # frames saved; with SECONDS it sets the real frame rate
trap 'ffmpeg -loglevel error -y -framerate "$i/$((SECONDS > 0 ? SECONDS : 1))" -i "$frames/%06d.jpg" -pix_fmt yuv420p "$out" && echo "$out"; rm -rf "$frames"' EXIT
trap 'exit 0' INT TERM
mkdir -p "$(dirname "$out")"
for ((i = 0; ; i++)); do
  curl -sf -m 2 "$station/cameras/$camera" -o "$(printf '%s/%06d.jpg' "$frames" "$i")" || ((i--)) || true
  sleep 0.1
done
