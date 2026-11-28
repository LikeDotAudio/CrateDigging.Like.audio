#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/worker.pid"
LOG_FILE="$SCRIPT_DIR/worker.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "Worker is already running with PID $(cat "$PID_FILE")"
    exit 0
fi

echo "Starting Music Pipeline Worker in background..."
nohup python3 -u "$SCRIPT_DIR/music_pipeline_worker.py" --loop > "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Worker started with PID $(cat "$PID_FILE"). Logs: $LOG_FILE"
