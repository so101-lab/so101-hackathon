#!/usr/bin/env bash
# Stop everything scripts/up.sh started (and the older separate rua_* sessions, if any).
# The station finalizes an active recording on shutdown, so stop it before LiveKit.
for target in so101:viewer so101:perception so101:mujoco so101:station; do
  tmux send-keys -t "$target" C-c 2>/dev/null || true
done
sleep 3
for session in so101 rua_viewer rua_mujoco rua_station rua_livekit; do
  tmux kill-session -t "$session" 2>/dev/null || true
done
