#!/usr/bin/env python3
import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""
MusicBrainz Full Library Background Crawler
Analyzes all 62,521 tracks across Google Drive and Local HDD.
WORKERS lookups overlap (round robin): each worker waits WORKER_INTERVAL s between its own calls,
and mb_rate_limit keeps the whole machine at ~1 request/s to MusicBrainz.
Saves all canonical metadata, release dates, albums, MBIDs, and genre tags into SQLite.
Resumes automatically from where it left off.
"""

import os
import sys
import time
import json
import sqlite3
import signal
import re
import pandas as pd
from musicbrainz_enricher import MusicBrainzEnricher

BASE_DIR = config.PROJECT_ROOT
DB_PATH = os.path.join(BASE_DIR, "musicbrainz_cache.db")
MASTER_CSV = os.path.join(BASE_DIR, "all_songs_master_library.csv")
STATE_FILE = os.path.join(BASE_DIR, "crawler_state.json")
PID_FILE = os.path.join(BASE_DIR, "mb_crawler.pid")

WORKERS = 2             # lookups in flight at once
WORKER_INTERVAL = 1.5   # seconds between calls of one worker

def normalize_song_key(artist: str, title: str) -> str:
    clean_a = re.sub(r'[^\w\s]', '', (artist or "").lower()).strip()
    clean_t = re.sub(r'^[0-9]+[-\s.]+', '', (title or "").lower()).strip()
    clean_t = re.sub(r'[^\w\s]', '', clean_t).strip()
    return f"{clean_a}::{clean_t}"

import threading

stop_requested = False

def sig_handler(signum, frame):
    global stop_requested
    print("\n[Crawler] Stop signal received. Finishing current item and saving state...")
    stop_requested = True

if threading.current_thread() is threading.main_thread():
    try:
        signal.signal(signal.SIGINT, sig_handler)
        signal.signal(signal.SIGTERM, sig_handler)
    except (ValueError, AttributeError):
        pass

def init_analysis_table(db_path=DB_PATH):
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS mb_song_analysis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                raw_artist TEXT,
                raw_title TEXT,
                raw_album TEXT,
                canonical_artist TEXT,
                canonical_album TEXT,
                canonical_title TEXT,
                release_date TEXT,
                recording_mbid TEXT,
                release_mbid TEXT,
                genres TEXT,
                match_found INTEGER,
                status TEXT,
                analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(raw_artist, raw_title)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_mb_analysis_artist ON mb_song_analysis(raw_artist)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_mb_analysis_status ON mb_song_analysis(status)")
        conn.commit()

def save_state(state):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass

def get_crawler_status():
    init_analysis_table()
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM mb_song_analysis")
        total_analyzed = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM mb_song_analysis WHERE match_found = 1")
        total_found = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM mb_song_analysis WHERE match_found = 0")
        total_not_found = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM recording_cache")
        cached_recordings = cur.fetchone()[0]

    # Check if process is alive
    is_running = False
    pid = None
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                pid = int(f.read().strip())
            os.kill(pid, 0)
            is_running = True
        except (OSError, ValueError):
            is_running = False

    # Load state file if present
    state = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
        except Exception:
            pass

    return {
        "running": is_running,
        "pid": pid,
        "total_songs": 62521,
        "analyzed": total_analyzed,
        "found": total_found,
        "not_found": total_not_found,
        "cached_recordings": cached_recordings,
        "percent": round((total_analyzed / 62521) * 100, 2) if 62521 else 0,
        "current_track": state.get("current_track", "Idle"),
        "last_updated": state.get("last_updated", "")
    }

def run_crawler():
    global stop_requested
    init_analysis_table()
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    local = threading.local()

    def worker_lookup(artist, title, album):
        if not hasattr(local, "enricher"):      # one enricher (own session + own pace) per worker
            local.enricher = MusicBrainzEnricher(db_path=DB_PATH, min_interval=WORKER_INTERVAL)
        return local.enricher.lookup_recording(artist, title, album)

    print("=" * 60)
    print("MUSICBRAINZ FULL LIBRARY CRAWLER")
    print(f"Master Library: {MASTER_CSV}")
    print(f"Database:       {DB_PATH}")
    print(f"Workers:        {WORKERS} overlapping, {WORKER_INTERVAL}s per call each, shared cap ~1 req/s")
    print("=" * 60)

    # Save PID
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))

    print("Loading master song catalog...")
    df = pd.read_csv(MASTER_CSV).fillna("")
    total_songs = len(df)

    # Sort prioritisation:
    # 1. 'In Both Collections' first
    # 2. Known artists (excluding 'Unknown', 'Various Artists')
    # 3. Category 'Music'
    def sort_priority(row):
        score = 0
        if row['Status'] == 'In Both Collections': score += 10
        if row['Category'] == 'Music': score += 5
        if row['Artist'] and row['Artist'].lower() not in ('unknown', 'various artists', 'unknown artist'): score += 5
        return -score

    df['priority'] = df.apply(sort_priority, axis=1)
    df = df.sort_values('priority').reset_index(drop=True)

    # Check already analyzed songs in database (mb_song_analysis + recording_cache)
    already_analyzed = set()
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        # 1. From mb_song_analysis (both raw and canonical forms)
        cur.execute("SELECT raw_artist, raw_title, canonical_artist, canonical_title FROM mb_song_analysis")
        for r in cur.fetchall():
            if r[0] and r[1]:
                already_analyzed.add(f"{str(r[0]).strip()}::{str(r[1]).strip()}")
                already_analyzed.add(normalize_song_key(r[0], r[1]))
            if r[2] and r[3]:
                already_analyzed.add(f"{str(r[2]).strip()}::{str(r[3]).strip()}")
                already_analyzed.add(normalize_song_key(r[2], r[3]))
                
        # 2. From recording_cache (all queries previously made to MusicBrainz)
        cur.execute("SELECT query_key, artist, title FROM recording_cache")
        for r in cur.fetchall():
            if r[0]:
                already_analyzed.add(r[0])
            if r[1] and r[2]:
                already_analyzed.add(f"{str(r[1]).strip()}::{str(r[2]).strip()}")
                already_analyzed.add(normalize_song_key(r[1], r[2]))

    print(f"Total songs in catalog:     {total_songs:,}")
    print(f"Already analyzed/cached:   {len(already_analyzed):,} known keys")

    analyzed_count = 0
    found_count = 0
    start_time = time.time()
    last_save_time = time.time()

    def pending_items():
        for idx, row in df.iterrows():
            artist = str(row['Artist']).strip()
            title = str(row['Song Title']).strip()
            album = str(row['Album']).strip()
            pair_key = f"{artist}::{title}"
            norm_key = normalize_song_key(artist, title)
            if pair_key in already_analyzed or norm_key in already_analyzed:
                continue
            # mark now so a duplicate later in the list is not queued while this one is in flight
            already_analyzed.add(pair_key)
            already_analyzed.add(norm_key)
            yield artist, title, album

    def record_result(artist, title, album, res, err):
        nonlocal found_count
        if err is None:
            found = 1 if res.get("found") else 0
            status = "FOUND" if found else "NOT_FOUND"
            if found:
                found_count += 1
            with sqlite3.connect(DB_PATH, timeout=30) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO mb_song_analysis
                    (raw_artist, raw_title, raw_album, canonical_artist, canonical_album, canonical_title,
                     release_date, recording_mbid, release_mbid, genres, match_found, status, analyzed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (artist, title, album, res.get("artist") or artist, res.get("album") or album,
                      res.get("title") or title, res.get("release_date") or "", res.get("recording_mbid") or "",
                      res.get("release_mbid") or "", json.dumps(res.get("genres") or []), found, status))
                conn.commit()
        else:
            print(f"    [Error] {err}")
            with sqlite3.connect(DB_PATH, timeout=30) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO mb_song_analysis
                    (raw_artist, raw_title, raw_album, status, match_found, analyzed_at)
                    VALUES (?, ?, ?, 'ERROR', 0, CURRENT_TIMESTAMP)
                """, (artist, title, album))
                conn.commit()

    current_desc = ""
    try:
        items = pending_items()
        in_flight = {}
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            exhausted = False
            while True:
                # keep WORKERS lookups in flight (round robin through the shared limiter)
                while not stop_requested and not exhausted and len(in_flight) < WORKERS:
                    try:
                        artist, title, album = next(items)
                    except StopIteration:
                        exhausted = True
                        break
                    current_desc = f"{artist} - {title}"
                    print(f"[{analyzed_count + len(in_flight) + 1:,}/{total_songs:,}] Querying: {current_desc[:50]}...", flush=True)
                    in_flight[pool.submit(worker_lookup, artist, title, album)] = (artist, title, album)
                if not in_flight:
                    break
                done, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
                for fut in done:
                    artist, title, album = in_flight.pop(fut)
                    try:
                        res, err = fut.result(), None
                    except Exception as e:
                        res, err = None, e
                    record_result(artist, title, album, res, err)
                    analyzed_count += 1

                now = time.time()
                if now - last_save_time >= 5:
                    save_state({
                        "running": True,
                        "pid": os.getpid(),
                        "total_songs": total_songs,
                        "analyzed": analyzed_count,
                        "current_track": current_desc,
                        "percent": round((analyzed_count / total_songs) * 100, 2),
                        "last_updated": time.strftime("%Y-%m-%d %H:%M:%S")
                    })
                    last_save_time = now

    finally:
        if os.path.exists(PID_FILE):
            try:
                os.remove(PID_FILE)
            except OSError:
                pass
        state_data = {
            "running": False,
            "pid": None,
            "total_songs": total_songs,
            "analyzed": analyzed_count,
            "current_track": "Idle / Stopped",
            "percent": round((analyzed_count / total_songs) * 100, 2),
            "last_updated": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        save_state(state_data)
        print(f"\nCrawler stopped. Total analyzed in this session: {analyzed_count:,}")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--run"
    if cmd == "status":
        s = get_crawler_status()
        print("=" * 50)
        print("MUSICBRAINZ BACKGROUND CRAWLER STATUS")
        print("=" * 50)
        print(f"Status:             {'RUNNING (PID ' + str(s['pid']) + ')' if s['running'] else 'STOPPED'}")
        print(f"Total Songs:        {s['total_songs']:,}")
        print(f"Analyzed So Far:    {s['analyzed']:,} ({s['percent']}%)")
        print(f"Matches Found:      {s['found']:,}")
        print(f"Not Found:          {s['not_found']:,}")
        print(f"Cache Hits/Stored:  {s['cached_recordings']:,}")
        print(f"Current Activity:   {s['current_track']}")
        print(f"Last Updated:       {s['last_updated']}")
        print("=" * 50)
    elif cmd == "--run":
        run_crawler()
    else:
        print("Usage: python3 mb_library_crawler.py [--run | status]")
