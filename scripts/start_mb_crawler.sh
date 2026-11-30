#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
PID_FILE="$PROJECT_ROOT/mb_crawler.pid"
LOG_FILE="$PROJECT_ROOT/mb_crawler.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "MusicBrainz crawler is already running with PID $(cat "$PID_FILE")"
    exit 0
fi

echo "Starting MusicBrainz Full Library Background Crawler at 1 req/sec..."
nohup setsid python3 -u "$PROJECT_ROOT/functions/enrichment/mb_library_crawler.py" --run </dev/null > "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Crawler started with PID $(cat "$PID_FILE"). Logs: $LOG_FILE"
