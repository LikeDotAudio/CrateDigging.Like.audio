#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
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
