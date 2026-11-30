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
Analyzes every song in the library (read live, re-read every 10 minutes so new songs are picked up as they arrive).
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
import logging
import pandas as pd
from ingest.musicbrainz.musicbrainz_enricher import MusicBrainzEnricher

logger = logging.getLogger("mb_library_crawler")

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

def init_priority_table(db_path=DB_PATH):
    """Songs someone just opened (song card): the crawler looks them up next, before the catalog order."""
    with sqlite3.connect(db_path, timeout=60) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS mb_priority (artist TEXT, title TEXT, album TEXT,
                        requested_at REAL, PRIMARY KEY (artist, title))""")


def request_priority(artist, title, album="", db_path=DB_PATH):
    init_priority_table(db_path)
    with sqlite3.connect(db_path, timeout=60) as conn:
        conn.execute("INSERT OR REPLACE INTO mb_priority VALUES (?,?,?,?)", (artist or "", title or "", album or "", time.time()))


def take_priority(db_path=DB_PATH, limit=5):
    try:
        with sqlite3.connect(db_path, timeout=10) as conn:
            rows = conn.execute("SELECT artist, title, album FROM mb_priority ORDER BY requested_at DESC LIMIT ?", (limit,)).fetchall()
            conn.executemany("DELETE FROM mb_priority WHERE artist = ? AND title = ?", [(r[0], r[1]) for r in rows])
        return rows
    except sqlite3.OperationalError:
        return []


def init_analysis_table(db_path=DB_PATH):
    with sqlite3.connect(db_path, timeout=60) as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 60000;")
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
    try:
        from storage.db_pg import execute_query
        cur_job = json.dumps({"current_track": state.get("current_track", "")})
        metrics = json.dumps({
            "total_songs": state.get("total_songs", 0),
            "analyzed": state.get("analyzed", 0),
            "found": state.get("found", 0),
            "percent": state.get("percent", 0)
        })
        status_str = "running" if state.get("running") else "idle"
        execute_query("""
            INSERT INTO cratedigging.worker_telemetry (worker_name, pid, status, current_job, last_heartbeat, metrics)
            VALUES ('mb_library_crawler', %s, %s, %s, NOW(), %s)
            ON CONFLICT (worker_name) DO UPDATE SET
                pid = EXCLUDED.pid,
                status = EXCLUDED.status,
                current_job = EXCLUDED.current_job,
                last_heartbeat = NOW(),
                metrics = EXCLUDED.metrics;
        """, (state.get("pid"), status_str, cur_job, metrics))
    except Exception:
        pass

def sync_result_to_postgres(artist, title, album, res, err):
    """Contributes enriched metadata directly into PostgreSQL MusicBrainz NGS and CrateDigging tables."""
    try:
        from storage.db_pg import get_db_cursor
        with get_db_cursor(commit=True) as cur:
            if err is None and res and res.get("found"):
                c_art = (res.get("artist") or artist).strip()
                c_alb = (res.get("album") or album).strip()
                c_tit = (res.get("title") or title).strip()
                rec_mbid = res.get("recording_mbid")
                rel_mbid = res.get("release_mbid")
                raw_year = res.get("release_date") or ""
                year_val = int(raw_year[:4]) if (raw_year and len(raw_year) >= 4 and raw_year[:4].isdigit()) else None

                # 1. Recording in musicbrainz.recording
                if rec_mbid:
                    cur.execute("""
                        INSERT INTO musicbrainz.recording (gid, name)
                        VALUES (%s::uuid, %s)
                        ON CONFLICT (gid) DO UPDATE SET name = EXCLUDED.name;
                    """, (rec_mbid, c_tit))

                # 2. Release in musicbrainz.release
                if rel_mbid:
                    cur.execute("""
                        INSERT INTO musicbrainz.release (gid, name, date_year)
                        VALUES (%s::uuid, %s, %s)
                        ON CONFLICT (gid) DO UPDATE SET
                            name = EXCLUDED.name,
                            date_year = COALESCE(EXCLUDED.date_year, musicbrainz.release.date_year);
                    """, (rel_mbid, c_alb, year_val))

                # 3. Update local_files table
                if rec_mbid:
                    cur.execute("""
                        UPDATE cratedigging.local_files
                        SET canonical_title = %s,
                            artist_name = COALESCE(NULLIF(%s, ''), artist_name),
                            album_name = COALESCE(NULLIF(%s, ''), album_name),
                            status = 'ENRICHED',
                            recording_id = (SELECT id FROM musicbrainz.recording WHERE gid = %s::uuid LIMIT 1)
                        WHERE LOWER(song_title) = LOWER(%s) AND LOWER(artist_name) = LOWER(%s);
                    """, (c_tit, c_art, c_alb, rec_mbid, title, artist))
                else:
                    cur.execute("""
                        UPDATE cratedigging.local_files
                        SET canonical_title = %s,
                            artist_name = COALESCE(NULLIF(%s, ''), artist_name),
                            album_name = COALESCE(NULLIF(%s, ''), album_name),
                            status = 'ENRICHED'
                        WHERE LOWER(song_title) = LOWER(%s) AND LOWER(artist_name) = LOWER(%s);
                    """, (c_tit, c_art, c_alb, title, artist))

                # 4. Update crawler queue
                cur.execute("""
                    UPDATE cratedigging.crawler_queue
                    SET status = 'completed', processed_at = NOW()
                    WHERE query_payload->>'artist' = %s AND query_payload->>'title' = %s;
                """, (artist, title))
            else:
                err_msg = str(err) if err else "Not found in MusicBrainz"
                cur.execute("""
                    UPDATE cratedigging.crawler_queue
                    SET status = 'failed', processed_at = NOW(), last_error = %s
                    WHERE query_payload->>'artist' = %s AND query_payload->>'title' = %s;
                """, (err_msg, artist, title))
    except Exception:
        # Was `pass`: a failing UPDATE (e.g. the missing canonical_title column, D-02) went unnoticed.
        logger.exception("sync_result_to_postgres failed for %r - %r", artist, title)

RELOAD_EVERY = 600      # the live library is read again every 10 minutes: songs added since are queued as they come


def load_catalog():
    """Every song in the library as the app sees it now (all sources, 110k+), music first; the master CSV if that fails."""
    try:
        from visualize.library_view import get_tracks
        df = get_tracks()[0][["Artist", "Song Title", "Album", "Status", "Category"]].copy()
    except Exception as e:
        print(f"[catalog] live library unavailable ({e}); using the master CSV", flush=True)
        df = pd.read_csv(MASTER_CSV).fillna("")
    df = df.fillna("").astype(str)

    def sort_priority(row):
        score = 0
        if row['Status'] == 'In Both Collections': score += 10
        if row['Category'] == 'Music': score += 5
        if row['Artist'] and row['Artist'].lower() not in ('unknown', 'various artists', 'unknown artist'): score += 5
        return -score
    df['priority'] = df.apply(sort_priority, axis=1)
    return df.sort_values('priority', kind='stable').reset_index(drop=True)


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

    total = int(state.get("total_songs") or 0) or max(total_analyzed, 1)
    return {
        "running": is_running,
        "pid": pid,
        "total_songs": total,
        "analyzed": total_analyzed,
        "found": total_found,
        "not_found": total_not_found,
        "cached_recordings": cached_recordings,
        "percent": min(100.0, round((total_analyzed / total) * 100, 2)),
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
        if title is None:                       # an artist entry (interleaved with the songs)
            return remote_mb.lookup_artist(local.enricher, artist)
        return local.enricher.lookup_recording(artist, title, album)

    from storage import remote_mb               # every song + artist entry goes to the site's database as it is found
    try:
        artists_done = remote_mb.remote_keys("artists")
    except Exception as e:
        print(f"[remote] artist keys unavailable ({e}); artists start from scratch", flush=True)
        artists_done = set()

    print("=" * 60)
    print("MUSICBRAINZ FULL LIBRARY CRAWLER")
    print(f"Master Library: {MASTER_CSV}")
    print(f"Database:       {DB_PATH}")
    print(f"Workers:        {WORKERS} overlapping, {WORKER_INTERVAL}s per call each, shared cap ~1 req/s")
    print("=" * 60)

    # Save PID
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))

    print("Loading the library (live)...")
    df = load_catalog()
    total_songs = len(df)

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

    def catalog_items():
        """The catalog, then forever: every 10 minutes the live library again, and any song not looked up yet.
        Yields None while there is nothing new (the loop keeps serving song-card requests meanwhile)."""
        nonlocal df, total_songs
        while True:
            for _, row in df.iterrows():
                artist = str(row['Artist']).strip()
                title = str(row['Song Title']).strip()
                if not artist or not title:
                    continue
                album = str(row['Album']).strip()
                pair_key = f"{artist}::{title}"
                norm_key = normalize_song_key(artist, title)
                if pair_key in already_analyzed or norm_key in already_analyzed:
                    continue
                already_analyzed.add(pair_key)
                already_analyzed.add(norm_key)
                yield artist, title, album
            t_end = time.time()
            while time.time() - t_end < RELOAD_EVERY:
                yield None
            try:
                df = load_catalog()
                total_songs = len(df)
            except Exception as e:
                print(f"[catalog] reload failed: {e}", flush=True)

    def artist_items():
        """Every library artist without an entry on the site, music artists first (one per song, interleaved)."""
        seen = set(artists_done)
        while True:
            for name in list(dict.fromkeys(df["Artist"].astype(str).str.strip())):
                k = remote_mb.norm(name)[:190]
                if not k or k in seen or k in ("unknown", "unknown artist", "various artists"):
                    continue
                seen.add(k)
                yield name
            yield None                                  # all done for now (the catalog reload brings new ones)

    def pending_items():
        """Songs asked for from a song card first (mb_priority), then the catalog in order, with one artist between songs."""
        init_priority_table()
        cat = catalog_items()
        arts = artist_items()
        turn = 0
        while True:
            turn += 1
            if turn % 2 == 0:
                a = next(arts)
                if a is not None:
                    yield a, None, ""
                    continue
            for a, t, al in take_priority():
                already_analyzed.add(f"{a}::{t}")
                already_analyzed.add(normalize_song_key(a, t))
                yield a, t, al
            try:
                nxt = next(cat)
            except StopIteration:
                return
            if nxt is None:                                # nothing new in the library right now
                time.sleep(5)
                if stop_requested:
                    return
                continue
            yield nxt

    def record_result(artist, title, album, res, err):
        nonlocal found_count
        if err is None:
            found = 1 if res.get("found") else 0
            status = "FOUND" if found else "NOT_FOUND"
            if found:
                found_count += 1
            for attempt in range(6):
                try:
                    with sqlite3.connect(DB_PATH, timeout=60) as conn:
                        conn.execute("PRAGMA journal_mode = WAL;")
                        conn.execute("PRAGMA busy_timeout = 60000;")
                        conn.execute("""
                            INSERT OR REPLACE INTO mb_song_analysis
                            (raw_artist, raw_title, raw_album, canonical_artist, canonical_album, canonical_title,
                             release_date, recording_mbid, release_mbid, genres, match_found, status, analyzed_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                        """, (artist, title, album, res.get("artist") or artist, res.get("album") or album,
                              res.get("title") or title, res.get("release_date") or "", res.get("recording_mbid") or "",
                              res.get("release_mbid") or "", json.dumps(res.get("genres") or []), found, status))
                        conn.commit()
                    break
                except sqlite3.OperationalError as op_err:
                    if "locked" in str(op_err).lower() and attempt < 5:
                        time.sleep(0.4 * (1.5 ** attempt))
                        continue
                    raise
        else:
            print(f"    [Error] {err}")
            for attempt in range(6):
                try:
                    with sqlite3.connect(DB_PATH, timeout=60) as conn:
                        conn.execute("PRAGMA journal_mode = WAL;")
                        conn.execute("PRAGMA busy_timeout = 60000;")
                        conn.execute("""
                            INSERT OR REPLACE INTO mb_song_analysis
                            (raw_artist, raw_title, raw_album, status, match_found, analyzed_at)
                            VALUES (?, ?, ?, 'ERROR', 0, CURRENT_TIMESTAMP)
                        """, (artist, title, album))
                        conn.commit()
                    break
                except sqlite3.OperationalError as op_err:
                    if "locked" in str(op_err).lower() and attempt < 5:
                        time.sleep(0.4 * (1.5 ** attempt))
                        continue
                    raise

        # Synchronize directly to PostgreSQL MusicBrainz NGS and CrateDigging tables
        try:
            sync_result_to_postgres(artist, title, album, res, err)
        except Exception as pg_err:
            print(f"    [Postgres Sync Warning] {pg_err}")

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
                    current_desc = f"{artist} - {title}" if title is not None else f"artist: {artist}"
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
                    if title is None:                      # artist entry → the site
                        if res:
                            remote_mb.add("artists", res)
                        continue
                    record_result(artist, title, album, res, err)
                    try:
                        remote_mb.add("songs", remote_mb.song_from_cache(artist, title, album))
                    except Exception as e:
                        print(f"    [remote] {e}", flush=True)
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
        try:
            remote_mb.flush()                              # what is still waiting goes to the site
        except Exception:
            pass
        mine = False
        try:
            with open(PID_FILE) as fh:
                mine = fh.read().strip() == str(os.getpid())   # only remove the file if it names this crawler
        except OSError:
            pass
        if mine:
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
