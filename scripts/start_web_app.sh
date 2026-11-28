#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
cd "$SCRIPT_DIR"

PORT="${PORT:-33333}"
echo "Starting MUSIC SORT Interactive Web App on http://localhost:$PORT ..."
python3 "$PROJECT_ROOT/app.py"
