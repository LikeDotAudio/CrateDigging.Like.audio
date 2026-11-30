#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
while [ ! -f "$PROJECT_ROOT/app.py" ] && [ "$PROJECT_ROOT" != "/" ]; do PROJECT_ROOT="$(dirname "$PROJECT_ROOT")"; done   # the repo root
GDRIVE_INDEX="/home/anthony/Music/folder and files.json"
HDD_INDEX="/home/anthony/Music/FROM HDD.json"
OUTPUT_DIR="$SCRIPT_DIR"

echo "Running Music Sort Comparison Engine..."
python3 "$PROJECT_ROOT/process/music_sort_engine.py" "$GDRIVE_INDEX" "$HDD_INDEX" "$OUTPUT_DIR"
