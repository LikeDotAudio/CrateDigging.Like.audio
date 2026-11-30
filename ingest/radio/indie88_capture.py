#!/usr/bin/env python3
"""
Indie88 (CIND-FM 88.1 Toronto) Online Stream Capture Agent.
Captures recently played track logs daily from:
  1. Primary: https://www.indie88.com/recently-played/ (SoCast BroadcastHistory API)
  2. Secondary / Archive: https://onlineradiobox.com/ca/cind/?cs=ca.cind (OnlineRadioBox Archive)

Stores track logs in cratedigging.indie88_playlogs and cratedigging.cbc_playlogs (station='INDIE88').
Allows on-demand streaming and downloading offline high-quality MP3s via YouTube Music into /home/anthony/Music/Indie88 Playlogs/.
"""

import os
import sys
import re
import json
import time
import logging
import threading
import datetime
import urllib.request
from typing import Dict, List, Any, Optional

for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)

from flask import Blueprint, jsonify, request
from storage.db_pg import execute_query, query_all, query_one, get_db_cursor
from storage.db_schema import ensure_schema_once
from process.dates import season_for_date
import config

logger = logging.getLogger("indie88_capture")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [Indie88Capture] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

indie88_bp = Blueprint("indie88", __name__)

INDIE88_DOWNLOADS_DIR = os.path.join("/home/anthony/Music", "Indie88 Playlogs")
os.makedirs(INDIE88_DOWNLOADS_DIR, exist_ok=True)

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
SOCAST_API_URL = "https://www.indie88.com/api/v1/music/broadcastHistory"
SOCAST_PLAYER_ID = "3446"
ORB_BASE_URL = "https://onlineradiobox.com/ca/cind/playlist"

AGENT_STATUS = {
    "running": False,
    "last_run": None,
    "total_captured": 0,
    "last_error": None,
    "scheduler_active": False
}


def init_indie88_table():
    """Ensures the indie88 tables exist (DDL runs once per process)."""
    ensure_schema_once("indie88_playlogs", _create_indie88_schema)


def _create_indie88_schema():
    """Initializes dedicated indie88_playlogs table and ensures cbc_playlogs supports INDIE88."""
    execute_query("""
        CREATE TABLE IF NOT EXISTS cratedigging.indie88_playlogs (
            id BIGSERIAL PRIMARY KEY,
            station VARCHAR(50) DEFAULT 'INDIE88',
            show_name VARCHAR(150) DEFAULT 'Indie88 Broadcast',
            play_date DATE NOT NULL,
            hour_played VARCHAR(50) NOT NULL,
            song_title VARCHAR(500) NOT NULL,
            artist VARCHAR(500) NOT NULL,
            album VARCHAR(500) DEFAULT '',
            itunes_url TEXT,
            cover_url TEXT,
            broadcast_epoch BIGINT,
            source VARCHAR(50) DEFAULT 'indie88.com',
            video_id VARCHAR(50),
            download_status VARCHAR(50) DEFAULT 'Not downloaded',
            local_path TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            CONSTRAINT uq_indie88_playlog UNIQUE (play_date, hour_played, song_title, artist)
        );
        CREATE INDEX IF NOT EXISTS idx_indie88_date ON cratedigging.indie88_playlogs(play_date);
        CREATE INDEX IF NOT EXISTS idx_indie88_artist_title ON cratedigging.indie88_playlogs(artist, song_title);
        CREATE INDEX IF NOT EXISTS idx_indie88_dl_status ON cratedigging.indie88_playlogs(download_status);

        ALTER TABLE cratedigging.cbc_playlogs ADD COLUMN IF NOT EXISTS station VARCHAR(50) DEFAULT 'CBC';
        CREATE INDEX IF NOT EXISTS idx_cbc_station ON cratedigging.cbc_playlogs(station);
    """)
    logger.info("Indie88 playlog tables and indexes verified.")


from ingest.radio.radio_fetch import rip_indie88_socast, rip_onlineradiobox_day   # noqa: E402  (one fetcher, also on the host)


def save_indie88_tracks(tracks: List[Dict[str, Any]]) -> int:
    """Inserts tracks into both cratedigging.indie88_playlogs and cratedigging.cbc_playlogs."""
    if not tracks:
        return 0

    inserted_count = 0
    from process.text_case import smart_title
    with get_db_cursor(commit=True) as cur:
        for t in tracks:
            # Savepoint per row: one bad row must not abort the whole batch's transaction.
            cur.execute("SAVEPOINT indie88_row;")
            try:
                # Playlogs arrive in ALL CAPS: store them in Title Case
                for f in ("song_title", "artist", "album"):
                    t[f] = smart_title(t.get(f) or "")
                # 1. Insert into dedicated indie88_playlogs
                cur.execute("""
                    INSERT INTO cratedigging.indie88_playlogs
                    (station, show_name, play_date, hour_played, song_title, artist, album, itunes_url, cover_url, broadcast_epoch, source)
                    VALUES ('INDIE88', 'Indie88 Broadcast', %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (play_date, hour_played, song_title, artist) DO UPDATE SET
                        cover_url = COALESCE(NULLIF(EXCLUDED.cover_url, ''), cratedigging.indie88_playlogs.cover_url),
                        itunes_url = COALESCE(NULLIF(EXCLUDED.itunes_url, ''), cratedigging.indie88_playlogs.itunes_url)
                    WHERE COALESCE(NULLIF(EXCLUDED.cover_url, ''), cratedigging.indie88_playlogs.cover_url)
                              IS DISTINCT FROM cratedigging.indie88_playlogs.cover_url
                       OR COALESCE(NULLIF(EXCLUDED.itunes_url, ''), cratedigging.indie88_playlogs.itunes_url)
                              IS DISTINCT FROM cratedigging.indie88_playlogs.itunes_url;
                """, (t["play_date"], t["hour_played"], t["song_title"], t["artist"], t["album"], t.get("itunes_url", ""), t.get("cover_url", ""), t.get("broadcast_epoch"), t["source"]))

                # 2. Insert into unified cbc_playlogs table with station='INDIE88' and show_name='Indie88'.
                # Neither source reports CanCon or MAPL, so both stay NULL (unknown); season comes from the date.
                cur.execute("""
                    INSERT INTO cratedigging.cbc_playlogs
                    (show_name, play_date, hour_played, song_title, artist, album, station, is_cancon, mapl_status, season, play_year, play_month, cover_url)
                    VALUES ('Indie88', %s, %s, %s, %s, %s, 'INDIE88', NULL, NULL, %s, %s, %s, %s)
                    ON CONFLICT (show_name, play_date, hour_played, song_title, artist) DO UPDATE SET
                        cover_url = COALESCE(NULLIF(EXCLUDED.cover_url, ''), cratedigging.cbc_playlogs.cover_url)
                    WHERE COALESCE(NULLIF(EXCLUDED.cover_url, ''), cratedigging.cbc_playlogs.cover_url)
                              IS DISTINCT FROM cratedigging.cbc_playlogs.cover_url;
                """, (t["play_date"], t["hour_played"], t["song_title"], t["artist"], t["album"],
                      season_for_date(t["play_date"]), t["play_date"].year, t["play_date"].month, t.get("cover_url", "")))
                cur.execute("RELEASE SAVEPOINT indie88_row;")
                inserted_count += 1
            except Exception as ex:
                cur.execute("ROLLBACK TO SAVEPOINT indie88_row;")
                logger.warning(f"Skipping Indie88 row {t.get('artist')!r} - {t.get('song_title')!r}: {ex}")
                continue

    return inserted_count


def execute_full_rip(days: int = 7) -> Dict[str, Any]:
    """Rips today and up to N past days of Indie88 playlogs across SoCast and OnlineRadioBox."""
    AGENT_STATUS["running"] = True
    total_found = 0
    total_saved = 0
    start_t = time.time()

    try:
        init_indie88_table()
        logger.info(f"Starting Indie88 stream capture for past {days} days...")

        # 1. SoCast API (Primary)
        for d in range(0, -days, -1):
            tracks = rip_indie88_socast(d)
            if tracks:
                saved = save_indie88_tracks(tracks)
                total_found += len(tracks)
                total_saved += saved
                logger.info(f"SoCast offset {d}: found {len(tracks)}, stored {saved}")
            time.sleep(0.5)

        # 2. OnlineRadioBox (Fallback / supplemental)
        for d in range(0, days):
            orb_tracks = rip_onlineradiobox_day(d)
            if orb_tracks:
                saved = save_indie88_tracks(orb_tracks)
                total_found += len(orb_tracks)
                total_saved += saved
                logger.info(f"OnlineRadioBox day {d}: found {len(orb_tracks)}, stored {saved}")
            time.sleep(0.5)

        AGENT_STATUS["last_run"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        AGENT_STATUS["total_captured"] += total_saved
        AGENT_STATUS["last_error"] = None
        duration = round(time.time() - start_t, 2)
        logger.info(f"Indie88 capture complete in {duration}s! Stored {total_saved} tracks.")
        return {
            "success": True,
            "total_found": total_found,
            "total_saved": total_saved,
            "duration_seconds": duration,
            "last_run": AGENT_STATUS["last_run"]
        }
    except Exception as e:
        logger.error(f"Fatal error during Indie88 capture: {e}")
        AGENT_STATUS["last_error"] = str(e)
        return {"success": False, "error": str(e)}
    finally:
        AGENT_STATUS["running"] = False


def capture_stations(days: int = 2, only=None) -> Dict[str, int]:
    """The other stations with public playlists (Boom 97.3, Q107, CHUM 104.5, QC Indie …) → cbc_playlogs, one show each."""
    from ingest.radio import radio_fetch as rf
    from process.text_case import smart_title
    out = {}
    known = None
    names = [n for n in rf.STATIONS if n != "Indie88" and (only is None or n in only)]
    if any(rf.STATIONS[n].get("ads_in_log") for n in names):    # artists heard on the other stations (CFOX lists its ads too)
        try:
            with get_db_cursor() as cur:
                cur.execute("SELECT DISTINCT artist FROM cratedigging.cbc_playlogs WHERE play_date > current_date - 180 AND show_name <> ALL(%s)",
                            ([k for k, v in rf.STATIONS.items() if v.get("ads_in_log")],))
                known = {rf.artist_tag(r["artist"] if isinstance(r, dict) else r[0]) for r in cur.fetchall()}
        except Exception as e:
            logger.warning(f"known artists: {e}")
    for name in names:                                     # (Indie88 has its own capture and tables)
        n = 0
        for d in range(days):
            try:
                plays = rf.station_day(name, d, known=known)
            except Exception as e:
                logger.warning(f"{name} day {d}: {e}")
                continue
            if not plays:
                continue
            with get_db_cursor(commit=True) as cur:
                for t in plays:
                    cur.execute("""
                        INSERT INTO cratedigging.cbc_playlogs
                        (show_name, play_date, hour_played, song_title, artist, album, station, is_cancon, mapl_status, season, play_year,
                         play_month, cover_url, broadcast_epoch)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, NULL, %s, %s, %s, %s, %s)
                        ON CONFLICT (show_name, play_date, hour_played, song_title, artist) DO NOTHING""",
                        (name, t["play_date"], rf.norm_hour(t["hour_played"], t.get("broadcast_epoch")) or t["hour_played"],
                         smart_title(t["song_title"]), smart_title(t["artist"]), t["album"], t["station"], season_for_date(t["play_date"]),
                         t["play_date"].year, t["play_date"].month, t.get("cover_url", ""), t.get("broadcast_epoch")))
                    n += cur.rowcount
            time.sleep(1)
        out[name] = n
        logger.info(f"{name}: {n} new plays")
    return out


def _daily_scheduler_loop():
    """Home doesn't grab the station playlists any more — the site's cron does (every station every 30 minutes, round robin).
    Every 10 minutes home pulls the plays the site collected into its own play log (storage/radio_pull.py); once an hour
    the 4-weekly prune check (a person approves it)."""
    logger.info("Radio pull thread started (the site grabs; home pulls).")
    n = 0
    while True:
        try:
            from storage import radio_pull
            r = radio_pull.pull()
            if r and r["read"]:
                logger.info(f"radio pull: {r['read']} plays from the site, {r['new']} new here")
            if n % 6 == 0:
                try:                                       # every 4 weeks: a prune of the play log, for a person to approve
                    from storage import radio_counts
                    if radio_counts.propose_if_due():
                        logger.info("radio prune proposed — waiting for approval (Radio Playlogs)")
                except Exception as e:
                    logger.warning(f"radio prune check: {e}")
        except Exception as e:
            logger.error(f"Error in radio pull: {e}")
        n += 1
        time.sleep(600)


def start_daily_agent_if_needed():
    if not AGENT_STATUS["scheduler_active"]:
        AGENT_STATUS["scheduler_active"] = True
        t = threading.Thread(target=_daily_scheduler_loop, daemon=True, name="Indie88DailyAgent")
        t.start()


# --- API Routes ---

@indie88_bp.route("/api/indie88/rip_today", methods=["POST", "GET"])
def api_rip_today():
    """Manually triggers extraction of today's Indie88 playlog."""
    from ingest.radio import radio_fetch as rf
    tracks = rf.station_day("Indie88", 0)                  # its own history + OnlineRadioBox, merged
    saved = save_indie88_tracks(tracks)
    others = capture_stations(days=1)                      # and every other live station
    return jsonify({
        "success": True,
        "tracks_found": len(tracks),
        "tracks_saved": saved,
        "stations": others,
        "sample": tracks[:3] if tracks else []
    })


@indie88_bp.route("/api/indie88/rip_archive", methods=["POST", "GET"])
def api_rip_archive():
    """Triggers extraction of past week archive."""
    days = int(request.args.get("days", 7))
    t = threading.Thread(target=execute_full_rip, args=(days,), daemon=True)
    t.start()
    return jsonify({
        "success": True,
        "message": f"Indie88 past {days}-day archive capture initiated in background.",
        "status": AGENT_STATUS
    })


@indie88_bp.route("/api/indie88/status")
def api_status():
    """Returns capture metrics and station stats."""
    count_row = query_one("SELECT count(*) as cnt FROM cratedigging.indie88_playlogs;", as_dict=True)
    dl_row = query_one("SELECT count(*) as cnt FROM cratedigging.indie88_playlogs WHERE download_status = 'Downloaded';", as_dict=True)
    return jsonify({
        "success": True,
        "agent_status": AGENT_STATUS,
        "total_tracks": count_row["cnt"] if count_row else 0,
        "downloaded_offline": dl_row["cnt"] if dl_row else 0,
        "target_directory": INDIE88_DOWNLOADS_DIR,
        "stations": ["INDIE88", "CBC"]
    })


@indie88_bp.route("/api/indie88/tracks")
def api_indie88_tracks():
    """Returns paginated Indie88 tracks with offline presence status."""
    page = int(request.args.get("page", 1))
    limit = int(request.args.get("limit", 50))
    offset = (page - 1) * limit
    search = request.args.get("search", "").strip()

    where_clauses = ["1=1"]
    params = []
    if search:
        where_clauses.append("(LOWER(artist) LIKE %s OR LOWER(song_title) LIKE %s)")
        params.extend([f"%{search.lower()}%", f"%{search.lower()}%"])

    where_sql = " AND ".join(where_clauses)
    total_row = query_one(f"SELECT count(*) as cnt FROM cratedigging.indie88_playlogs WHERE {where_sql};", params, as_dict=True)
    total = total_row["cnt"] if total_row else 0

    rows = query_all(f"""
        SELECT id, station, show_name, play_date, hour_played, song_title, artist, album, itunes_url, cover_url, download_status, local_path
        FROM cratedigging.indie88_playlogs
        WHERE {where_sql}
        ORDER BY play_date DESC, id DESC
        LIMIT %s OFFSET %s;
    """, params + [limit, offset])

    items = []
    for r in rows:
        loc_path = r.get("local_path")
        has_file = bool(loc_path and os.path.exists(loc_path)) or (r.get("download_status") == "Downloaded")
        items.append({
            "id": r["id"],
            "station": r.get("station", "INDIE88"),
            "show_name": r.get("show_name", "Indie88"),
            "play_date": str(r["play_date"]) if r.get("play_date") else "",
            "hour_played": r.get("hour_played", ""),
            "song_title": r.get("song_title", ""),
            "artist": r.get("artist", ""),
            "album": r.get("album", "Indie88 Broadcast"),
            "cover_url": r.get("cover_url", ""),
            "itunes_url": r.get("itunes_url", ""),
            "download_status": "Downloaded" if has_file else "Not downloaded",
            "has_local_file": has_file,
            "local_path": loc_path if has_file else None,
            "stream_url": f"/api/audio/stream?path={urllib.parse.quote(loc_path)}&title={urllib.parse.quote(r.get('song_title',''))}&artist={urllib.parse.quote(r.get('artist',''))}" if has_file else f"/api/audio/stream?title={urllib.parse.quote(r.get('song_title',''))}&artist={urllib.parse.quote(r.get('artist',''))}"
        })

    return jsonify({
        "success": True,
        "page": page,
        "limit": limit,
        "total": total,
        "pages": max(1, (total + limit - 1) // limit),
        "items": items
    })
