#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi

echo "============================================================"
echo "CrateDigging.Like.audio - Scan Dataset Delta vs Baseline"
echo "============================================================"

python3 "$PROJECT_ROOT/functions/pipeline/scan_dataset_manager.py" --compare "$@"
