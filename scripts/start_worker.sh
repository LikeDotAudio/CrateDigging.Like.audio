#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
PID_FILE="$PROJECT_ROOT/worker.pid"
LOG_FILE="$PROJECT_ROOT/worker.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "Worker is already running with PID $(cat "$PID_FILE")"
    exit 0
fi

echo "Starting Music Pipeline Worker in background..."
nohup python3 -u "$PROJECT_ROOT/functions/pipeline/music_pipeline_worker.py" --loop > "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Worker started with PID $(cat "$PID_FILE"). Logs: $LOG_FILE"
