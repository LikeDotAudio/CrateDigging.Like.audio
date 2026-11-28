#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/mb_crawler.pid"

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
