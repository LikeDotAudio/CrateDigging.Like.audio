#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
while [ ! -f "$PROJECT_ROOT/app.py" ] && [ "$PROJECT_ROOT" != "/" ]; do PROJECT_ROOT="$(dirname "$PROJECT_ROOT")"; done   # the repo root
PID_FILE="$PROJECT_ROOT/mb_crawler.pid"

if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    if kill -0 "$PID" 2>/dev/null; then
        echo "Stopping MusicBrainz crawler PID $PID..."
        kill -TERM "$PID"
        sleep 2
    fi
    rm -f "$PID_FILE"
    echo "MusicBrainz crawler stopped."
else
    echo "Crawler PID file not found."
fi
