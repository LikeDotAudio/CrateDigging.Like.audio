#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
while [ ! -f "$PROJECT_ROOT/app.py" ] && [ "$PROJECT_ROOT" != "/" ]; do PROJECT_ROOT="$(dirname "$PROJECT_ROOT")"; done   # the repo root
PID_FILE="$PROJECT_ROOT/worker.pid"

if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    if kill -0 "$PID" 2>/dev/null; then
        echo "Stopping worker PID $PID..."
        kill "$PID"
        sleep 1
    fi
    rm -f "$PID_FILE"
    echo "Worker stopped."
else
    echo "Worker PID file not found."
fi
