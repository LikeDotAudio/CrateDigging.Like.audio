#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
GDRIVE_INDEX="/home/anthony/Music/folder and files.json"
HDD_INDEX="/home/anthony/Music/FROM HDD.json"
OUTPUT_DIR="$SCRIPT_DIR"

echo "Running Music Sort Comparison Engine..."
python3 "$PROJECT_ROOT/functions/pipeline/music_sort_engine.py" "$GDRIVE_INDEX" "$HDD_INDEX" "$OUTPUT_DIR"
