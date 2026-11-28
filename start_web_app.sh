#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${PORT:-8080}"
echo "Starting MUSIC SORT Interactive Web App on http://localhost:$PORT ..."
python3 "$SCRIPT_DIR/app.py"
