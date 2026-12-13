#!/usr/bin/env python3
import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""
MUSIC SORT - Background Pipeline Worker
Automated workflow:
1. Fetch pending items from work_queue (SQLite)
2. Run MusicBrainz enrichment for canonical artist, album, title, release year
3. Write proper audio tags (ID3 / MP4) via mutagen
4. Sort and rename file into clean standardized structure:
   /home/anthony/Music/SORTED LIBRARY/<Artist>/[<Year>] <Album>/<Track Title>.<ext>
5. Upload to Google Drive (#Music/APK Music) via rclone
6. Verify upload existence and exact size on Google Drive
7. Once confirmed on Google Drive, DELETE local source file ("when confirmed moved, gone")
8. Record success or failure in database
"""

import os
import sys
import re
import time
import json
import sqlite3
import shutil
import subprocess
import mutagen
from mutagen.easyid3 import EasyID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from ingest.musicbrainz.musicbrainz_enricher import MusicBrainzEnricher
from process.sidecars.sidecar_utility import write_sidecar, write_lyrics_sidecar, write_album_sidecar

try:
    from storage.db_pg import get_connection, query_all, query_one, execute_query, get_db_cursor
    PG_AVAILABLE = True
except Exception:
    PG_AVAILABLE = False

BASE_DIR = config.PROJECT_ROOT
DB_PATH = os.path.join(BASE_DIR, "music_sort_queue.db")
SORTED_LOCAL_ROOT = "/home/anthony/Music/SORTED LIBRARY"
GDRIVE_REMOTE = "APK Google Drive:Collections/780 Music/Library/APK Music"
RESOURCE_KEY = "0-YTqRZaSEDDH7CQc8rJlkkQ"

enricher = MusicBrainzEnricher()

def update_pg_pipeline_status(item_id, status, error_message=None, canonical_artist=None, canonical_album=None, canonical_title=None, release_year=None, dest_rel_path=None, size_bytes=None, src_path=None):
    """Syncs pipeline state directly to PostgreSQL cratedigging.pipeline_queue, local_files, and worker_telemetry."""
    if not PG_AVAILABLE:
        return
    try:
        with get_db_cursor(commit=True) as cur:
            cur.execute("""
                UPDATE cratedigging.pipeline_queue SET
                    status = %s,
                    error_message = COALESCE(%s, error_message),
                    canonical_artist = COALESCE(%s, canonical_artist),
                    canonical_album = COALESCE(%s, canonical_album),
                    canonical_title = COALESCE(%s, canonical_title),
                    release_year = COALESCE(%s, release_year),
                    dest_rel_path = COALESCE(%s, dest_rel_path),
                    gdrive_verified_at = CASE WHEN %s = 'VERIFIED_DELETED' THEN NOW() ELSE gdrive_verified_at END,
                    updated_at = NOW()
                WHERE id = %s
            """, (status, error_message, canonical_artist, canonical_album, canonical_title, release_year, dest_rel_path, status, item_id))

            if status == 'VERIFIED_DELETED' and dest_rel_path:
                sz_mb = round((size_bytes or 0) / (1024 * 1024), 2)
                cur.execute("""
                    UPDATE cratedigging.local_files SET
                        gdrive_path = %s,
                        gdrive_size_mb = %s,
                        status = 'GDRIVE_CONFIRMED'
                    WHERE hdd_path = %s OR (artist_name = %s AND song_title = %s)
                """, (dest_rel_path, sz_mb, src_path or '', canonical_artist or '', canonical_title or ''))

            cur.execute("""
                INSERT INTO cratedigging.worker_telemetry (worker_name, pid, status, current_job, last_heartbeat)
                VALUES ('music_pipeline_worker', %s, %s, %s, NOW())
                ON CONFLICT (worker_name) DO UPDATE SET
                    pid = EXCLUDED.pid,
                    status = EXCLUDED.status,
                    current_job = EXCLUDED.current_job,
                    last_heartbeat = NOW()
            """, (os.getpid(), 'running' if status == 'PROCESSING' else 'idle', json.dumps({"job_id": item_id, "status": status, "title": canonical_title or src_path})))
    except Exception as e:
        print(f"    [PostgreSQL Telemetry Warning] {e}")

def sanitize_filename(name: str) -> str:
    if not name:
        return "Unknown"
    # Replace characters not allowed in filenames
    s = re.sub(r'[\\/*?:"<>|]', "-", name)
    s = re.sub(r'\s+', " ", s).strip(". ")
    return s or "Unknown"

def clean_empty_parents(filepath: str, stop_dir: str = "/home/anthony/Music/itunes and wav files"):
    curr = os.path.dirname(filepath)
    while curr and os.path.abspath(curr) != os.path.abspath(stop_dir) and curr.startswith(stop_dir):
        try:
            if not os.listdir(curr):
                os.rmdir(curr)
                curr = os.path.dirname(curr)
            else:
                break
        except OSError:
            break

def apply_audio_tags(filepath: str, artist: str, album: str, title: str, year: str) -> bool:
    ext = filepath.split(".")[-1].lower()
    try:
        if ext == "mp3":
            try:
                audio = EasyID3(filepath)
            except Exception:
                try:
                    mp3 = MP3(filepath)
                    mp3.add_tags()
                    mp3.save()
                    audio = EasyID3(filepath)
                except Exception:
                    audio = None
            if audio is not None:
                if artist: audio["artist"] = artist
                if album: audio["album"] = album
                if title: audio["title"] = title
                if year: audio["date"] = str(year)
                audio.save()
                return True
        elif ext in ("m4a", "mp4"):
            audio = MP4(filepath)
            if artist: audio["\xa9ART"] = [artist]
            if album: audio["\xa9alb"] = [album]
            if title: audio["\xa9nam"] = [title]
            if year: audio["\xa9day"] = [str(year)]
            audio.save()
            return True
    except Exception as e:
        print(f"    [Warning] Could not update tags on {filepath}: {e}")
    return False

def verify_on_gdrive(rel_dest_path: str, expected_size: int) -> bool:
    remote_path = f"{GDRIVE_REMOTE}/{rel_dest_path}"
    cmd = [
        "rclone", "lsjson", remote_path,
        "--drive-resource-key", RESOURCE_KEY,
        "--timeout", "15s"
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if proc.returncode == 0:
            # Parse json stdout, filtering out any NOTICE lines if present
            stdout = proc.stdout.strip()
            # Find the JSON array brackets [ ... ]
            start = stdout.find('[')
            end = stdout.rfind(']')
            if start != -1 and end != -1:
                data = json.loads(stdout[start:end+1])
                if isinstance(data, list) and len(data) >= 1:
                    item = data[0]
                    if item.get("Size") == expected_size:
                        return True
    except Exception as e:
        print(f"    [Verify Error] {e}")
    return False

def upload_to_gdrive(local_path: str, rel_dest_path: str) -> bool:
    remote_path = f"{GDRIVE_REMOTE}/{rel_dest_path}"
    cmd = [
        "rclone", "copyto", local_path, remote_path,
        "--drive-resource-key", RESOURCE_KEY,
        "--timeout", "60s"
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        return proc.returncode == 0
    except Exception as e:
        print(f"    [Upload Error] {e}")
        return False

def process_single_item(item_id: int) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM work_queue WHERE id = ?", (item_id,))
        row = cur.fetchone()
        if not row:
            return False

        src_path = row["src_path"]
        raw_artist = row["raw_artist"] or "Unknown"
        raw_album = row["raw_album"] or "Unknown Album"
        raw_title = row["raw_title"] or os.path.splitext(os.path.basename(src_path))[0]

        # Check source file existence
        if not os.path.exists(src_path):
            cur.execute("UPDATE work_queue SET status = 'FAILED', error_message = 'Source file missing', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (item_id,))
            conn.commit()
            return False

        cur.execute("UPDATE work_queue SET status = 'PROCESSING', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (item_id,))
        conn.commit()

    update_pg_pipeline_status(item_id, 'PROCESSING', src_path=src_path)
    print(f"\n[Job #{item_id}] Processing: {raw_artist} - {raw_title}")

    # 1. MusicBrainz Enrichment (Check existing sidecar / cache first to avoid re-querying)
    mb_data = None
    sidecar_candidate = src_path + ".json"
    if os.path.exists(sidecar_candidate):
        try:
            with open(sidecar_candidate, "r", encoding="utf-8") as sf:
                sc = json.load(sf)
                if sc.get("musicbrainz", {}).get("canonical_artist") or sc.get("musicbrainz", {}).get("recording_mbid"):
                    mb_data = sc["musicbrainz"]
                    print("  Step 1: Using existing MusicBrainz data from sidecar (skipped redundant query).")
        except Exception:
            pass

    if not mb_data:
        print("  Step 1: MusicBrainz Lookup...")
        mb_data = enricher.lookup_recording(raw_artist, raw_title)
    
    canonical_artist = sanitize_filename(mb_data.get("artist") or raw_artist)
    canonical_title = sanitize_filename(mb_data.get("title") or raw_title)
    
    raw_year = mb_data.get("release_date") or ""
    release_year = raw_year[:4] if (raw_year and len(raw_year) >= 4 and raw_year[:4].isdigit()) else ""
    
    raw_mb_album = mb_data.get("album") or ""
    if raw_mb_album:
        canonical_album = sanitize_filename(raw_mb_album)
    elif raw_album and raw_album.lower() not in ("unknown", "unknown album"):
        canonical_album = sanitize_filename(raw_album)
    else:
        canonical_album = "Singles"

    # Construct album folder name
    album_folder = f"[{release_year}] {canonical_album}" if release_year else canonical_album

    # Ext and filename
    ext = os.path.splitext(src_path)[1].lower()
    new_filename = f"{canonical_title}{ext}"
    rel_dest_path = f"{canonical_artist}/{album_folder}/{new_filename}"
    sorted_local_path = os.path.join(SORTED_LOCAL_ROOT, rel_dest_path)

    print(f"    Canonical: {canonical_artist} -> {album_folder} -> {new_filename}")

    # 2. Local Tagging & Sorting
    print("  Step 2: Local Sorting & Tagging...")
    os.makedirs(os.path.dirname(sorted_local_path), exist_ok=True)
    try:
        shutil.copy2(src_path, sorted_local_path)
        apply_audio_tags(sorted_local_path, canonical_artist, canonical_album, canonical_title, release_year)
        sidecar_path = write_sidecar(sorted_local_path, mb_data, extra_meta={"source_path": src_path, "job_id": item_id})
        print(f"    Created JSON sidecar: {os.path.basename(sidecar_path)}")
        
        # Secondary lyrics sidecar
        try:
            write_lyrics_sidecar(sorted_local_path, artist=canonical_artist, title=canonical_title, album=canonical_album)
        except Exception:
            pass

        # Album sidecar if associated
        if canonical_album and canonical_album.lower() not in ("singles", "unknown", "unknown album"):
            try:
                write_album_sidecar(os.path.dirname(sorted_local_path), album_name=canonical_album, artist=canonical_artist, mb_data=mb_data, overwrite=True)
                print(f"    Created/Updated album.json for: {canonical_album}")
            except Exception:
                pass
    except Exception as e:
        print(f"    [Error] Failed sorting local file: {e}")
        with sqlite3.connect(DB_PATH) as conn:
            conn.cursor().execute("UPDATE work_queue SET status = 'FAILED', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (str(e), item_id))
            conn.commit()
        return False

    file_size = os.path.getsize(sorted_local_path)

    # 3. Upload to Google Drive
    print(f"  Step 3: Uploading to Google Drive ({file_size / (1024*1024):.2f} MB) + JSON sidecar...")
    upload_ok = upload_to_gdrive(sorted_local_path, rel_dest_path)
    if not upload_ok:
        print("    [Error] Upload command failed.")
        with sqlite3.connect(DB_PATH) as conn:
            conn.cursor().execute("UPDATE work_queue SET status = 'FAILED', error_message = 'Upload failed', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (item_id,))
            conn.commit()
        return False

    # Also upload sidecar JSON
    sidecar_rel_dest = rel_dest_path + ".json"
    upload_to_gdrive(sidecar_path, sidecar_rel_dest)

    # 4. Verify on Google Drive
    print("  Step 4: Verifying on Google Drive...")
    verified = verify_on_gdrive(rel_dest_path, file_size)
    if not verified:
        print("    [Error] Upload verification mismatch or file not found on Google Drive.")
        with sqlite3.connect(DB_PATH) as conn:
            conn.cursor().execute("UPDATE work_queue SET status = 'FAILED', error_message = 'Verification failed', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (item_id,))
            conn.commit()
        return False

    # 5. Delete local source file (confirmed moved, now gone!)
    print("  Step 5: Confirmed on Google Drive! Deleting local source file...")
    try:
        if os.path.exists(src_path):
            os.remove(src_path)
            clean_empty_parents(src_path)
            print(f"    Deleted original: {src_path}")
    except OSError as e:
        print(f"    [Warning] Could not delete original source: {e}")

    # 6. Update database record
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE work_queue SET
                canonical_artist = ?,
                canonical_album = ?,
                canonical_title = ?,
                release_year = ?,
                dest_rel_path = ?,
                status = 'VERIFIED_DELETED',
                gdrive_verified_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (canonical_artist, canonical_album, canonical_title, release_year, rel_dest_path, item_id))
        conn.commit()

    update_pg_pipeline_status(
        item_id, 'VERIFIED_DELETED',
        canonical_artist=canonical_artist, canonical_album=canonical_album, canonical_title=canonical_title,
        release_year=release_year, dest_rel_path=rel_dest_path, size_bytes=file_size, src_path=src_path
    )

    print(f"  -> [SUCCESS] Job #{item_id} fully processed, uploaded, verified, and source deleted.")
    return True

def run_worker_loop(once=False, max_items=None):
    print("=" * 60)
    print("MUSIC SORT BACKGROUND PIPELINE WORKER STARTED")
    print(f"Queue DB:      {DB_PATH}")
    print(f"Sorted Local:  {SORTED_LOCAL_ROOT}")
    print(f"Google Drive:  {GDRIVE_REMOTE}")
    print("=" * 60)

    processed = 0
    while True:
        row = None
        if PG_AVAILABLE:
            try:
                with get_db_cursor(commit=False, dict_cursor=True) as cur:
                    cur.execute("SELECT id FROM cratedigging.pipeline_queue WHERE status = 'PENDING' ORDER BY id ASC LIMIT 1")
                    r = cur.fetchone()
                    if r:
                        row = (r["id"],)
            except Exception:
                pass

        if not row:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                cur.execute("SELECT id FROM work_queue WHERE status = 'PENDING' ORDER BY id ASC LIMIT 1")
                row = cur.fetchone()

        if row:
            item_id = row[0]
            process_single_item(item_id)
            processed += 1
            if max_items and processed >= max_items:
                print(f"Reached max limit of {max_items} items.")
                break
        else:
            if once:
                print("No more pending items in queue. Exiting.")
                break
            # Idle wait
            time.sleep(5)

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--once"
    if mode == "--loop":
        run_worker_loop(once=False)
    elif mode == "--batch" and len(sys.argv) > 2:
        limit = int(sys.argv[2])
        run_worker_loop(once=True, max_items=limit)
    else:
        run_worker_loop(once=True)
