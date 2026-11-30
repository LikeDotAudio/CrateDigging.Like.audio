#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
while [ ! -f "$PROJECT_ROOT/app.py" ] && [ "$PROJECT_ROOT" != "/" ]; do PROJECT_ROOT="$(dirname "$PROJECT_ROOT")"; done   # the repo root

echo "============================================================"
echo "CrateDigging.Like.audio - Scan Dataset Delta vs Baseline"
echo "============================================================"

python3 "$PROJECT_ROOT/ingest/scan_dataset_manager.py" --compare "$@"
