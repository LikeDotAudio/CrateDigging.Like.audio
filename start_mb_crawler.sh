#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/mb_crawler.pid"
LOG_FILE="$SCRIPT_DIR/mb_crawler.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "MusicBrainz crawler is already running with PID $(cat "$PID_FILE")"
    exit 0
fi

echo "Starting MusicBrainz Full Library Background Crawler at 1 req/sec..."
nohup setsid python3 -u "$SCRIPT_DIR/mb_library_crawler.py" --run </dev/null > "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Crawler started with PID $(cat "$PID_FILE"). Logs: $LOG_FILE"
