#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
while [ ! -f "$PROJECT_ROOT/app.py" ] && [ "$PROJECT_ROOT" != "/" ]; do PROJECT_ROOT="$(dirname "$PROJECT_ROOT")"; done   # the repo root
cd "$PROJECT_ROOT"

PORT="${PORT:-33333}"
echo "Starting MUSIC SORT Interactive Web App on http://localhost:$PORT ..."
python3 "$PROJECT_ROOT/app.py"
