#!/usr/bin/env bash
# Continuous sidecar & secondary lyrics generator daemon
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
LOG_FILE="$PROJECT_ROOT/sidecars_daemon.log"

exec 1>>"$LOG_FILE"
exec 2>&1

echo "[$(date)] Sidecar and Lyrics generator daemon started."

dirs=(
    "/home/anthony/Music/SORTED LIBRARY"
    "/home/anthony/Music/itunes and wav files/iTunes_Library_Anthony"
    "/home/anthony/Music/itunes and wav files/Audio_Masters_Music_Folder"
    "/home/anthony/Music/itunes and wav files/iTunes_Library_MacPro_Archive"
    "/home/anthony/Music/itunes and wav files/All_MP3_Files"
)

for d in "${dirs[@]}"; do
    if [ -d "$d" ]; then
        echo "[$(date)] Starting batch on: $d"
        python3 -u "$PROJECT_ROOT/functions/enrichment/batch_generate_sidecars.py" "$d"
    fi
done

echo "[$(date)] Sidecar and Lyrics generator daemon finished."
