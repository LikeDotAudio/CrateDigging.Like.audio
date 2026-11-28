#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/worker.pid"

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
