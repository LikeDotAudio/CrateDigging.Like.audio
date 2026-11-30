#!/usr/bin/env python3
"""
CBC Playlogs Integration for CrateDigging.Like.audio.
Inspired by https://github.com/LikeDotAudio/PlaylogRipper.
Imports, indexes, and manages CBC Music radio playlogs (Mornings, Drive, Nightstream, After Dark, etc.).
Allows browsing shows and broadcast dates, streaming tracks, and downloading offline high-quality MP3s via YouTube Music.
Tracks are explicitly tagged as CBC playlogs and isolated from core library crawlers to prevent recursive data feedback.
"""

import os
import sys
import re
import csv
import json
import time
import logging
import threading
import subprocess
from datetime import datetime, timedelta, date
from typing import Dict, List, Any, Optional, Tuple, Union

for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)

from psycopg2.extras import execute_values
from storage.db_pg import get_db_cursor, execute_query, query_all, query_one
from storage.db_schema import ensure_schema_once
from process.dates import season_for_date
from process.text_case import smart_title
import config

logger = logging.getLogger("cbc_playlogs")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [CBCPlaylogs] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

CBC_DOWNLOADS_DIR = getattr(config, "CBC_DOWNLOADS_DIR", "/home/anthony/Music/CBC Playlogs")
os.makedirs(CBC_DOWNLOADS_DIR, exist_ok=True)

from ingest.radio.radio_fetch import SHOWS_CONFIG, CANADIAN_ARTISTS, fetch_cbc_day   # noqa: E402  (one fetcher, also on the host)

IMPORT_STATUS = {
    "running": False,
    "current_file": None,
    "processed_rows": 0,
    "total_rows": 0,
    "inserted_count": 0,
    "error": None,
    "started_at": None,
    "finished_at": None
}

BATCH_DOWNLOAD_STATUS = {
    "running": False,
    "current_track": None,
    "downloaded_count": 0,
    "failed_count": 0,
    "total_count": 0,
    "error": None,
    "started_at": None,
    "finished_at": None
}




def init_cbc_playlogs_table():
    """Ensures the cbc_playlogs table and indexes exist (DDL runs once per process)."""
    ensure_schema_once("cbc_playlogs", _create_cbc_playlogs_schema)


def _create_cbc_playlogs_schema():
    """Creates the cbc_playlogs table, MAPL rich columns, and performance indexes."""
    execute_query("""
        CREATE TABLE IF NOT EXISTS cratedigging.cbc_playlogs (
            id BIGSERIAL PRIMARY KEY,
            show_name VARCHAR(150) NOT NULL,
            play_date DATE,
            date_played_raw VARCHAR(200),
            hour_played VARCHAR(50),
            song_title VARCHAR(500) NOT NULL,
            artist VARCHAR(500) NOT NULL,
            album VARCHAR(500),
            composers TEXT,
            broadcast_epoch BIGINT,
            web_url TEXT,
            is_cancon BOOLEAN DEFAULT FALSE,
            mapl_status VARCHAR(50),
            raw_json JSONB,
            season VARCHAR(20),
            play_year INT,
            play_month INT,
            video_id VARCHAR(50),
            download_status VARCHAR(50) DEFAULT 'Not downloaded',
            local_path TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            CONSTRAINT uq_cbc_playlog UNIQUE (show_name, play_date, hour_played, song_title, artist)
        );
        CREATE INDEX IF NOT EXISTS idx_cbc_show ON cratedigging.cbc_playlogs(show_name);
        CREATE INDEX IF NOT EXISTS idx_cbc_date ON cratedigging.cbc_playlogs(play_date);
        CREATE INDEX IF NOT EXISTS idx_cbc_season ON cratedigging.cbc_playlogs(season);
        CREATE INDEX IF NOT EXISTS idx_cbc_year ON cratedigging.cbc_playlogs(play_year);
        CREATE INDEX IF NOT EXISTS idx_cbc_cancon ON cratedigging.cbc_playlogs(is_cancon);
        CREATE INDEX IF NOT EXISTS idx_cbc_artist_title ON cratedigging.cbc_playlogs(artist, song_title);
        CREATE INDEX IF NOT EXISTS idx_cbc_dl_status ON cratedigging.cbc_playlogs(download_status);
        CREATE INDEX IF NOT EXISTS idx_cbc_local_path ON cratedigging.cbc_playlogs(local_path) WHERE local_path IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_cbc_lower_artist_title ON cratedigging.cbc_playlogs(lower(artist), lower(song_title));
        CREATE INDEX IF NOT EXISTS idx_cbc_artist_trgm ON cratedigging.cbc_playlogs USING gin (artist gin_trgm_ops);
        CREATE INDEX IF NOT EXISTS idx_cbc_title_trgm ON cratedigging.cbc_playlogs USING gin (song_title gin_trgm_ops);
    """)


def parse_play_date(raw_date_str: str) -> Optional[date]:
    """Parses various date formats from CBC playlog dumps."""
    if not raw_date_str:
        return None
    s = raw_date_str.strip()
    formats = [
        "%A, %B %d, %Y",  # Friday, January 01, 2021
        "%B %d, %Y",      # January 01, 2021
        "%Y-%m-%d",       # 2021-01-01
        "%Y%m%d",         # 20210101
        "%m/%d/%Y"        # 01/01/2021
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return None


def find_column(fieldnames, candidates):
    if not fieldnames:
        return None
    fn_map = {f.strip().lower(): f for f in fieldnames}
    for c in candidates:
        if c.strip().lower() in fn_map:
            return fn_map[c.strip().lower()]
    return None

def parse_flexible_date(d_str: str) -> Optional[date]:
    if not d_str:
        return None
    d_str = str(d_str).strip()
    if len(d_str) == 8 and d_str.isdigit():
        try:
            return datetime.strptime(d_str, "%Y%m%d").date()
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(d_str[:19], fmt).date()
        except ValueError:
            pass
    return None

def get_season_for_date(d: Optional[date]) -> Optional[str]:
    return season_for_date(d)


def import_csv_file(
    csv_path: str,
    max_records: Optional[int] = None,
    default_show: Optional[str] = None,
    default_station: Optional[str] = None,
    is_cancon: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Imports radio/CBC playlogs from any CSV file into cratedigging.cbc_playlogs
    using flexible column mapping and high-speed ON CONFLICT safe batching.
    """
    global IMPORT_STATUS
    if not os.path.exists(csv_path):
        return {"success": False, "error": f"File not found: {csv_path}"}

    init_cbc_playlogs_table()

    IMPORT_STATUS["running"] = True
    IMPORT_STATUS["current_file"] = os.path.basename(csv_path)
    IMPORT_STATUS["processed_rows"] = 0
    IMPORT_STATUS["inserted_count"] = 0
    IMPORT_STATUS["error"] = None
    IMPORT_STATUS["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    IMPORT_STATUS["finished_at"] = None

    try:
        total_inserted = 0
        batch = []
        batch_size = 2000

        with open(csv_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []

            art_col = find_column(fieldnames, ["Artist", "artist", "ARTIST", "Band", "Performer"])
            tit_col = find_column(fieldnames, ["Song", "Song Title", "song", "title", "Title", "Track", "Track Name"])
            alb_col = find_column(fieldnames, ["Album", "album", "Record", "Release"])
            date_col = find_column(fieldnames, ["Date", "Date Played", "date", "play_date", "Broadcast Date", "Timestamp"])
            hour_col = find_column(fieldnames, ["Time", "Hour Played", "time", "hour"])
            show_col = find_column(fieldnames, ["Channel", "Show", "channel", "show", "Station"])
            label_col = find_column(fieldnames, ["Label", "label", "Record Label"])
            cat_col = find_column(fieldnames, ["Catalog#", "Catalog", "catalog_no", "cat#"])
            isrc_col = find_column(fieldnames, ["ISRC", "isrc"])
            dur_col = find_column(fieldnames, ["Duration", "duration", "Length", "length"])
            dir_lic_col = find_column(fieldnames, ["Direct_License", "direct_license"])
            rad_txt_col = find_column(fieldnames, ["Radio_Text", "radio_text"])
            chan_col = find_column(fieldnames, ["Channel", "channel"])

            if not art_col or not tit_col:
                return {
                    "success": False,
                    "error": f"Could not detect Artist and Title columns in CSV. Found headers: {fieldnames}"
                }

            for row in reader:
                artist = (row.get(art_col) or "").strip()
                title = (row.get(tit_col) or "").strip()
                album = (row.get(alb_col) or "").strip() if alb_col else ""
                d_raw = (row.get(date_col) or "").strip() if date_col else ""
                h_played = (row.get(hour_col) or "").strip() if hour_col else ""

                label = (row.get(label_col) or "").strip() if label_col else ""
                catalog_no = (row.get(cat_col) or "").strip() if cat_col else ""
                isrc = (row.get(isrc_col) or "").strip() if isrc_col else ""
                duration = (row.get(dur_col) or "").strip() if dur_col else ""
                direct_license = (row.get(dir_lic_col) or "").strip() if dir_lic_col else ""
                radio_text = (row.get(rad_txt_col) or "").strip() if rad_txt_col else ""
                channel = (row.get(chan_col) or "").strip() if chan_col else ""

                if not artist or not title:
                    continue

                p_date = parse_flexible_date(d_raw)
                py = p_date.year if p_date else None
                pm = p_date.month if p_date else None
                sea = get_season_for_date(p_date)

                # Show name and station resolution
                show = default_show or (row.get(show_col) if show_col else None) or "CBC Music"
                show = show.strip()
                if not default_station:
                    if "R3" in show or "Radio 3" in show:
                        station = "CBC_R3"
                    elif "Indie88" in show or "88.1" in show:
                        station = "INDIE88"
                    elif "CBC" in show:
                        station = "CBC"
                    else:
                        station = "RADIO"
                else:
                    station = default_station

                # CanCon resolution
                cancon_val = is_cancon if is_cancon is not None else (
                    True if (station in ("CBC", "CBC_R3") or is_canadian_artist(artist)) else False
                )
                # No playlog source reports MAPL certification; don't infer it from CanCon (D-04).
                mapl_status = None

                # Full row preserved in raw_json
                raw_json_str = json.dumps(row)

                # Playlogs arrive in ALL CAPS: store titles / artists / albums in Title Case
                title, artist, album = smart_title(title), smart_title(artist), smart_title(album)
                batch.append((
                    show, p_date, d_raw, h_played, title, artist, album,
                    station, py, pm, sea, cancon_val, mapl_status, raw_json_str,
                    label, catalog_no, isrc, duration, direct_license, radio_text, channel
                ))
                IMPORT_STATUS["processed_rows"] += 1

                if len(batch) >= batch_size:
                    with get_db_cursor() as cur:
                        execute_values(cur, """
                            INSERT INTO cratedigging.cbc_playlogs 
                            (show_name, play_date, date_played_raw, hour_played, song_title, artist, album,
                             station, play_year, play_month, season, is_cancon, mapl_status, raw_json,
                             label, catalog_no, isrc, duration, direct_license, radio_text, channel)
                            VALUES %s
                            ON CONFLICT (show_name, play_date, hour_played, song_title, artist) 
                            DO UPDATE SET 
                                label = EXCLUDED.label,
                                catalog_no = EXCLUDED.catalog_no,
                                isrc = EXCLUDED.isrc,
                                duration = EXCLUDED.duration,
                                direct_license = EXCLUDED.direct_license,
                                radio_text = EXCLUDED.radio_text,
                                channel = EXCLUDED.channel,
                                raw_json = EXCLUDED.raw_json,
                                album = CASE WHEN cratedigging.cbc_playlogs.album IS NULL OR cratedigging.cbc_playlogs.album = '' THEN EXCLUDED.album ELSE cratedigging.cbc_playlogs.album END;
                        """, batch)
                    total_inserted += len(batch)
                    IMPORT_STATUS["inserted_count"] = total_inserted
                    batch = []

                if max_records and IMPORT_STATUS["processed_rows"] >= max_records:
                    break

            if batch:
                with get_db_cursor() as cur:
                    execute_values(cur, """
                        INSERT INTO cratedigging.cbc_playlogs 
                        (show_name, play_date, date_played_raw, hour_played, song_title, artist, album,
                         station, play_year, play_month, season, is_cancon, mapl_status, raw_json,
                         label, catalog_no, isrc, duration, direct_license, radio_text, channel)
                        VALUES %s
                        ON CONFLICT (show_name, play_date, hour_played, song_title, artist) 
                        DO UPDATE SET 
                            label = EXCLUDED.label,
                            catalog_no = EXCLUDED.catalog_no,
                            isrc = EXCLUDED.isrc,
                            duration = EXCLUDED.duration,
                            direct_license = EXCLUDED.direct_license,
                            radio_text = EXCLUDED.radio_text,
                            channel = EXCLUDED.channel,
                            raw_json = EXCLUDED.raw_json,
                            album = CASE WHEN cratedigging.cbc_playlogs.album IS NULL OR cratedigging.cbc_playlogs.album = '' THEN EXCLUDED.album ELSE cratedigging.cbc_playlogs.album END;
                    """, batch)
                total_inserted += len(batch)
                IMPORT_STATUS["inserted_count"] = total_inserted

        IMPORT_STATUS["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return {
            "success": True,
            "processed": IMPORT_STATUS["processed_rows"],
            "inserted": total_inserted,
            "file": csv_path,
            "show_name": default_show or "CBC Radio 3"
        }
    except Exception as e:
        logger.error(f"Error importing playlog CSV {csv_path}: {e}")
        IMPORT_STATUS["error"] = str(e)
        return {"success": False, "error": str(e)}
    finally:
        IMPORT_STATUS["running"] = False


def preview_csv_file(csv_path: str, max_rows: int = 5) -> Dict[str, Any]:
    """
    Inspects and previews a CSV file, returning header mappings, sample rows, and total row count.
    """
    if not os.path.exists(csv_path):
        return {"success": False, "error": f"File not found: {csv_path}"}
    try:
        with open(csv_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            art_col = find_column(fieldnames, ["Artist", "artist", "ARTIST", "Band", "Performer"])
            tit_col = find_column(fieldnames, ["Song", "Song Title", "song", "title", "Title", "Track", "Track Name"])
            alb_col = find_column(fieldnames, ["Album", "album", "Record", "Release"])
            date_col = find_column(fieldnames, ["Date", "Date Played", "date", "play_date", "Broadcast Date", "Timestamp"])
            hour_col = find_column(fieldnames, ["Time", "Hour Played", "time", "hour"])
            show_col = find_column(fieldnames, ["Channel", "Show", "channel", "show", "Station"])

            sample_rows = []
            total_count = 0
            for row in reader:
                total_count += 1
                if len(sample_rows) < max_rows:
                    sample_rows.append({
                        "artist": (row.get(art_col) or "").strip() if art_col else "",
                        "title": (row.get(tit_col) or "").strip() if tit_col else "",
                        "album": (row.get(alb_col) or "").strip() if alb_col else "",
                        "date": (row.get(date_col) or "").strip() if date_col else "",
                        "time": (row.get(hour_col) or "").strip() if hour_col else "",
                        "show": (row.get(show_col) or "").strip() if show_col else ""
                    })
            return {
                "success": True,
                "fieldnames": fieldnames,
                "mapping": {
                    "artist": art_col,
                    "title": tit_col,
                    "album": alb_col,
                    "date": date_col,
                    "time": hour_col,
                    "show": show_col
                },
                "sample_rows": sample_rows,
                "total_estimated": total_count,
                "suggested_show": "CBC Radio 3" if any("R3" in str(x) for x in (fieldnames, sample_rows)) else "Radio Broadcast"
            }
    except Exception as e:
        return {"success": False, "error": str(e)}


def start_import_background(
    csv_path: str = "/home/anthony/GoogleDrive/combined_playlogs.csv",
    max_records: Optional[int] = None,
    default_show: Optional[str] = None,
    default_station: Optional[str] = None,
    is_cancon: Optional[bool] = None
) -> bool:
    """Launches playlog CSV import in a background thread."""
    global IMPORT_STATUS
    if IMPORT_STATUS.get("running"):
        return False
    t = threading.Thread(
        target=import_csv_file,
        args=(csv_path, max_records, default_show, default_station, is_cancon),
        daemon=True
    )
    t.start()
    return True


def rip_cbc_live_day(show_name: str, target_date: Optional[date] = None) -> Dict[str, Any]:
    """
    Rips playlog songs directly from CBC Listen API for a given show and day,
    inspired by PlaylogRipper/MusicExtract.py.
    """
    import requests
    if target_date is None:
        target_date = date.today()

    show_cfg = SHOWS_CONFIG.get(show_name)
    show_id = show_cfg["id"] if show_cfg else "280"
    date_str = target_date.strftime("%Y%m%d")
    pretty_date = target_date.strftime("%A, %B %d, %Y")

    # time lock: past years are never fetched; past days already in the DB are never fetched again
    from ingest.charts import time_lock
    in_db = 0
    try:
        with get_db_cursor() as cur:
            cur.execute("SELECT count(*) FROM cratedigging.cbc_playlogs WHERE show_name = %s AND play_date = %s", (show_name, target_date))
            in_db = cur.fetchone()[0]
    except Exception:
        pass
    if time_lock.locked(target_date, in_db):
        why = "before this year" if time_lock.before_this_year(target_date) else "already in the database"
        return {"success": True, "count": 0, "locked": True, "tracks_ripped": 0,
                "message": f"🔒 {show_name} on {pretty_date} is locked ({why}) — not fetched"}

    try:
        got = fetch_cbc_day(show_name, target_date)
        if got["status"] == 404:
            return {"success": True, "count": 0, "message": f"No broadcast data for {show_name} on {pretty_date}"}
        if got["status"] != 200:
            return {"success": False, "error": f"CBC API returned HTTP {got['status']}"}
        if not got["plays"]:
            return {"success": True, "count": 0, "message": f"0 tracks found for {show_name} on {pretty_date}"}
        web_url = got["web_url"]
        batch = [(p["show_name"], p["play_date"], p["date_played_raw"], p["hour_played"], p["song_title"], p["artist"], p["album"],
                  p["composers"], p["broadcast_epoch"], web_url, p["is_cancon"], p["season"], p["play_year"], p["play_month"],
                  json.dumps(p["raw"])) for p in got["plays"]]

        init_cbc_playlogs_table()
        with get_db_cursor() as cur:
            execute_values(cur, """
                INSERT INTO cratedigging.cbc_playlogs 
                (show_name, play_date, date_played_raw, hour_played, song_title, artist, album,
                 composers, broadcast_epoch, web_url, is_cancon, season, play_year, play_month, raw_json)
                VALUES %s
                ON CONFLICT (show_name, play_date, hour_played, song_title, artist) 
                DO UPDATE SET
                    composers = EXCLUDED.composers,
                    broadcast_epoch = EXCLUDED.broadcast_epoch,
                    web_url = EXCLUDED.web_url,
                    is_cancon = EXCLUDED.is_cancon,
                    season = EXCLUDED.season,
                    play_year = EXCLUDED.play_year,
                    play_month = EXCLUDED.play_month,
                    raw_json = EXCLUDED.raw_json;
            """, batch)

        logger.info(f"Ripped {len(batch)} songs for {show_name} on {pretty_date} from CBC API.")
        return {
            "success": True,
            "show": show_name,
            "date": str(target_date),
            "tracks_ripped": len(batch)
        }
    except Exception as e:
        logger.error(f"Error ripping live CBC day for {show_name}: {e}")
        return {"success": False, "error": str(e)}


def get_shows_summary() -> Dict[str, Any]:
    """
    Returns aggregated statistics across all CBC shows, broadcast date ranges, and download statuses.
    """
    init_cbc_playlogs_table()
    try:
        rows = query_all("""
            SELECT 
                show_name,
                COUNT(*) as total_tracks,
                MIN(play_date) as earliest_date,
                MAX(play_date) as latest_date,
                COUNT(CASE WHEN download_status = 'Downloaded' THEN 1 END) as downloaded_tracks,
                COUNT(DISTINCT artist) as unique_artists
            FROM cratedigging.cbc_playlogs
            GROUP BY show_name
            ORDER BY total_tracks DESC;
        """, as_dict=True)

        total_tracks = sum(r["total_tracks"] for r in rows)
        total_downloaded = sum(r["downloaded_tracks"] for r in rows)

        # Enhance with UI metadata (icon, accent color)
        enhanced_shows = []
        for r in rows:
            name = r["show_name"]
            cfg = SHOWS_CONFIG.get(name, {"color": "#f4902c", "icon": "📻"})
            enhanced_shows.append({
                "show_name": name,
                "total_tracks": r["total_tracks"],
                "earliest_date": str(r["earliest_date"]) if r.get("earliest_date") else "-",
                "latest_date": str(r["latest_date"]) if r.get("latest_date") else "-",
                "downloaded_tracks": r["downloaded_tracks"],
                "unique_artists": r["unique_artists"],
                "color": cfg.get("color", "#f4902c"),
                "icon": cfg.get("icon", "📻")
            })

        return {
            "success": True,
            "total_tracks": total_tracks,
            "total_downloaded": total_downloaded,
            "total_shows": len(enhanced_shows),
            "shows": enhanced_shows
        }
    except Exception as e:
        logger.error(f"Error fetching shows summary: {e}")
        return {"success": False, "error": str(e), "shows": []}


def query_playlog_tracks(
    show_name: Optional[str] = None,
    station: Optional[str] = None,
    date_str: Optional[str] = None,
    search: Optional[str] = None,
    download_status: Optional[str] = None,
    season: Optional[str] = None,
    play_year: Optional[Union[int, str]] = None,
    play_month: Optional[Union[int, str]] = None,
    cancon_only: bool = False,
    sort_by: str = "date_desc",
    limit: int = 50,
    offset: int = 0,
    hide_noise: bool = True
) -> Dict[str, Any]:
    """
    Returns paginated tracks from CBC playlogs with comprehensive filtering (Season, Year, Month, MAPL / CanCon).
    """
    import urllib.parse
    init_cbc_playlogs_table()
    where_clauses = ["1=1"]
    params = []
    if hide_noise:                                         # station IDs, ads and jingles logged as if they were songs
        from ingest.radio.radio_fetch import _NOISE
        pg = _NOISE.pattern.replace("\\b", "\\y")              # PostgreSQL's word boundary
        where_clauses.append("NOT (coalesce(song_title, '') ~* %s OR coalesce(artist, '') ~* %s "
                             "OR (show_name IS NOT NULL AND length(show_name) > 3 AND (artist ILIKE '%%' || show_name || '%%' OR song_title ILIKE '%%' || show_name || '%%')))")
        params += [pg, pg]
        # and anything one station airs more than 12 times a day on average
        where_clauses.append("""NOT EXISTS (SELECT 1 FROM (SELECT show_name s, lower(artist) a, lower(song_title) t
                                FROM cratedigging.cbc_playlogs GROUP BY 1, 2, 3
                                HAVING count(*) > 12 * GREATEST(1, count(DISTINCT play_date))) loud
                                WHERE loud.s = cbc_playlogs.show_name AND loud.a = lower(cbc_playlogs.artist) AND loud.t = lower(cbc_playlogs.song_title))""")

    if show_name and show_name.lower() != "all":
        where_clauses.append("show_name = %s")
        params.append(show_name)

    if station and station.lower() != "all":
        where_clauses.append("station = %s")
        params.append(station.upper())

    if date_str:
        p_date = parse_play_date(date_str)
        if p_date:
            where_clauses.append("play_date = %s")
            params.append(p_date)
        else:
            where_clauses.append("date_played_raw ILIKE %s")
            params.append(f"%{date_str}%")

    if season and season.lower() != "all":
        where_clauses.append("season ILIKE %s")
        params.append(season)

    if play_year and str(play_year).lower() != "all":
        try:
            where_clauses.append("play_year = %s")
            params.append(int(play_year))
        except (ValueError, TypeError):
            pass

    if play_month and str(play_month).lower() != "all":
        try:
            where_clauses.append("play_month = %s")
            params.append(int(play_month))
        except (ValueError, TypeError):
            pass

    if cancon_only:
        where_clauses.append("is_cancon = TRUE")

    if search:
        where_clauses.append("(song_title ILIKE %s OR artist ILIKE %s OR album ILIKE %s OR composers ILIKE %s)")
        p_term = f"%{search.strip()}%"
        params.extend([p_term, p_term, p_term, p_term])

    if download_status and download_status.lower() != "all":
        if download_status.lower() == "downloaded":
            where_clauses.append("download_status = 'Downloaded'")
        elif download_status.lower() == "failed":
            where_clauses.append("download_status = 'Failed'")
        elif download_status.lower() == "not_downloaded":
            where_clauses.append("(download_status IS NULL OR download_status != 'Downloaded')")

    where_sql = " AND ".join(where_clauses)

    # Sorting options
    if sort_by == "date_asc":
        order_sql = "play_date ASC NULLS LAST, hour_played ASC NULLS LAST, id ASC"
    elif sort_by == "season":
        order_sql = "season ASC, play_date DESC NULLS LAST"
    elif sort_by == "month":
        order_sql = "play_month ASC, play_date DESC NULLS LAST"
    elif sort_by == "year_desc":
        order_sql = "play_year DESC NULLS LAST, play_date DESC NULLS LAST"
    elif sort_by == "title_asc":
        order_sql = "song_title ASC, artist ASC"
    elif sort_by == "artist_asc":
        order_sql = "artist ASC, song_title ASC"
    else:
        order_sql = "play_date DESC NULLS LAST, hour_played DESC NULLS LAST, id DESC"

    try:
        count_row = query_one(f"SELECT COUNT(*) as total FROM cratedigging.cbc_playlogs WHERE {where_sql};", tuple(params), as_dict=True)
        total_count = count_row["total"] if count_row else 0

        tracks_query = f"""
            SELECT id, show_name, play_date, date_played_raw, hour_played, song_title, artist, album,
                   composers, broadcast_epoch, web_url, is_cancon, mapl_status, season, play_year, play_month,
                   video_id, download_status, local_path, created_at, cover_url
            FROM cratedigging.cbc_playlogs
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT %s OFFSET %s;
        """
        query_params = list(params) + [limit, offset]
        rows = query_all(tracks_query, tuple(query_params), as_dict=True)

        tracks = []
        for r in rows:
            cfg = SHOWS_CONFIG.get(r["show_name"], {"color": "#f4902c", "icon": "📻"})
            # Format dates nicely
            dt_display = str(r["play_date"]) if r.get("play_date") else (r.get("date_played_raw") or "-")
            clean_art = r["artist"] or "Unknown Artist"
            clean_alb = r["album"] or ""
            clean_tit = r["song_title"] or ""
            # If cover_url is stored and points to valid HTTP image, use it directly!
            if r.get("cover_url") and str(r["cover_url"]).startswith("http"):
                cover_url = r["cover_url"]
            else:
                cover_url = f"/api/cover?artist={urllib.parse.quote(clean_art)}&title={urllib.parse.quote(clean_tit)}&album={urllib.parse.quote(clean_alb)}"

            tracks.append({
                "id": r["id"],
                "show_name": r["show_name"],
                "show_color": cfg.get("color", "#f4902c"),
                "show_icon": cfg.get("icon", "📻"),
                "play_date": dt_display,
                "hour_played": r["hour_played"] or "",
                "song_title": r["song_title"],
                "artist": clean_art,
                "album": clean_alb,
                "composers": r.get("composers") or "",
                "broadcast_epoch": r.get("broadcast_epoch"),
                "web_url": r.get("web_url") or "",
                "is_cancon": bool(r.get("is_cancon")),
                "mapl_status": r.get("mapl_status"),
                "season": r.get("season") or "",
                "play_year": r.get("play_year") or "",
                "play_month": r.get("play_month") or "",
                "video_id": r.get("video_id"),
                "download_status": r.get("download_status") or "Not downloaded",
                "local_path": r.get("local_path"),
                "has_local_file": bool(r.get("local_path") and os.path.exists(r["local_path"])),
                "label": r.get("label") or "",
                "catalog_no": r.get("catalog_no") or "",
                "isrc": r.get("isrc") or "",
                "duration": r.get("duration") or "",
                "direct_license": r.get("direct_license") or "",
                "radio_text": r.get("radio_text") or "",
                "channel": r.get("channel") or "",
                "raw_json": r.get("raw_json"),
                "stream_url": (
                    f"/api/audio/stream?path={urllib.parse.quote(r['local_path'])}&title={urllib.parse.quote(r['song_title'])}&artist={urllib.parse.quote(clean_art)}"
                    if (r.get("local_path") and os.path.exists(r["local_path"]))
                    else f"/api/audio/stream?id={r['id']}&title={urllib.parse.quote(r['song_title'])}&artist={urllib.parse.quote(clean_art)}" + (f"&video_id={r['video_id']}" if r.get("video_id") else "")
                ),
                "cover_url": cover_url
            })

        return {
            "success": True,
            "total": total_count,
            "limit": limit,
            "offset": offset,
            "tracks": tracks
        }
    except Exception as e:
        logger.error(f"Error querying playlog tracks: {e}")
        return {"success": False, "error": str(e), "tracks": [], "total": 0}


def get_playlog_track(track_id: int) -> Optional[Dict[str, Any]]:
    """
    Returns full metadata for a single playlog track to power the Card per Track inspector view.
    """
    import urllib.parse
    init_cbc_playlogs_table()
    rows = query_all("SELECT * FROM cratedigging.cbc_playlogs WHERE id = %s LIMIT 1;", (track_id,), as_dict=True)
    if not rows:
        return None
    r = rows[0]
    cfg = SHOWS_CONFIG.get(r["show_name"], {"color": "#f4902c", "icon": "📻"})
    clean_art = r["artist"] or "Unknown Artist"
    clean_alb = r["album"] or ""
    clean_tit = r["song_title"] or ""
    if r.get("cover_url") and str(r["cover_url"]).startswith("http"):
        cover_url = r["cover_url"]
    else:
        cover_url = f"/api/cover?artist={urllib.parse.quote(clean_art)}&title={urllib.parse.quote(clean_tit)}&album={urllib.parse.quote(clean_alb)}"

    return {
        "id": r["id"],
        "show_name": r["show_name"],
        "show_color": cfg.get("color", "#f4902c"),
        "show_icon": cfg.get("icon", "📻"),
        "play_date": str(r["play_date"]) if r.get("play_date") else (r.get("date_played_raw") or "-"),
        "hour_played": r["hour_played"] or "",
        "song_title": clean_tit,
        "artist": clean_art,
        "album": clean_alb,
        "label": r.get("label") or "",
        "catalog_no": r.get("catalog_no") or "",
        "isrc": r.get("isrc") or "",
        "duration": r.get("duration") or "",
        "direct_license": r.get("direct_license") or "",
        "radio_text": r.get("radio_text") or "",
        "channel": r.get("channel") or "",
        "station": r.get("station") or "",
        "composers": r.get("composers") or "",
        "is_cancon": bool(r.get("is_cancon")),
        "mapl_status": r.get("mapl_status"),
        "season": r.get("season") or "",
        "play_year": r.get("play_year") or "",
        "play_month": r.get("play_month") or "",
        "video_id": r.get("video_id"),
        "download_status": r.get("download_status") or "Not downloaded",
        "local_path": r.get("local_path"),
        "has_local_file": bool(r.get("local_path") and os.path.exists(r["local_path"])),
        "cover_url": cover_url,
        "raw_json": r.get("raw_json"),
        "stream_url": (
            f"/api/audio/stream?path={urllib.parse.quote(r['local_path'])}&title={urllib.parse.quote(clean_tit)}&artist={urllib.parse.quote(clean_art)}"
            if (r.get("local_path") and os.path.exists(r["local_path"]))
            else f"/api/audio/stream?id={r['id']}&title={urllib.parse.quote(clean_tit)}&artist={urllib.parse.quote(clean_art)}" + (f"&video_id={r['video_id']}" if r.get("video_id") else "")
        )
    }


_WORDS = lambda x: [w for w in re.sub(r"[^a-z0-9 ]+", " ", (x or "").lower()).split() if len(w) > 1]
_NOT_ONE_SONG = re.compile(r"\b(best (christmas )?songs?|greatest hits|full album|playlist|compilation|non ?stop|mix 20\d\d|top \d+|hours?|medley|"
                           r"songs of all time|collection|nonstop|mega ?mix)\b", re.I)


def video_match_score(d, artist, title):
    """0…1: is this YouTube result really this song? The song's words in the video title, the artist in the title or
    channel, a song's length (1–15 min), and not a compilation / mix / 'best songs' video."""
    vt = " ".join(str(d.get(k) or "") for k in ("title", "track"))
    ch = " ".join(str(d.get(k) or "") for k in ("uploader", "channel", "artist"))
    tw = set(_WORDS(re.sub(r"\s*[\(\[].*?[\)\]]", "", title)))
    vw = set(_WORDS(vt))
    compact = lambda x: re.sub(r"[^a-z0-9]+", "", (x or "").lower())
    ct = compact(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))
    if ct and ct in compact(vt):                           # "P.I.M.P.", "E.T.", "S&M": the whole title, spelled together
        title_hit = 1.0
    elif not tw:
        return 0.0
    else:
        title_hit = len(tw & vw) / len(tw)
    aw = set(_WORDS(re.split(r",| & | feat\.? | ft\.? | and ", artist or "", flags=re.I)[0])) - {"the"}
    artist_hit = (len(aw & (vw | set(_WORDS(ch)))) / len(aw)) if aw else 0.5
    dur = d.get("duration")
    length_ok = 1.0 if (dur is None or 60 <= float(dur) <= 900) else 0.0
    score = 0.55 * title_hit + 0.35 * artist_hit + 0.10 * length_ok
    if _NOT_ONE_SONG.search(vt) and not _NOT_ONE_SONG.search(title):
        score -= 0.5                                       # "Best Christmas Songs of All Time" is not "Among My Souvenirs"
    if dur is not None and float(dur) < 45:
        score -= 0.4                                       # a 29-second clip is not the song
    return score


def search_youtube_video_id(artist: str, title: str, duration: Optional[float] = None) -> Optional[str]:
    """
    Finds YouTube video ID for a CBC track via cache, database, or InnerTube.
    With `duration` (seconds), picks the result whose length is closest, so synced lyrics
    timed to the album version land on the same edit (not a radio edit or a music video).
    """
    clean_artist = (artist or "").strip()
    clean_title = (title or "").strip()
    if not clean_title:
        return None
    if duration:
        try:
            return _search_youtube_by_duration(clean_artist, clean_title, float(duration))
        except Exception as e:
            print(f"Duration-matched YouTube search failed, falling back: {e}")

    query_str = f"{clean_artist} - {clean_title}".strip(" -").lower()

    # 1. Search cache
    try:
        row = query_one(
            "SELECT video_id FROM cratedigging.youtube_search_cache WHERE search_query = %s LIMIT 1;",
            (query_str,), as_dict=True
        )
        if row and row.get("video_id"):
            return row["video_id"]
    except Exception:
        pass

    # 2. Search YouTube: the top 5 results, the one that really is this song (title, artist, a song's length) — or none
    try:
        from ingest.youtube.playlist_downloader import get_ytdlp_cmd
        cmd = get_ytdlp_cmd() + ["--flat-playlist", "--dump-json", "--no-playlist", f"ytsearch5:{clean_artist} - {clean_title}"]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
        if res.returncode == 0 and res.stdout.strip():
            cands = [json.loads(l) for l in res.stdout.strip().splitlines() if l.strip()]
            best = max(cands, key=lambda d: video_match_score(d, clean_artist, clean_title), default=None)
            vid = best.get("id") if best and video_match_score(best, clean_artist, clean_title) >= 0.5 else None
            if not vid:
                logger.info(f"No YouTube result is really '{clean_artist} - {clean_title}' (best: {best and best.get('title')!r})")
            if vid:
                # Cache result
                try:
                    execute_query("""
                        INSERT INTO cratedigging.youtube_search_cache (search_query, video_id, title)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (search_query) DO UPDATE SET video_id = EXCLUDED.video_id;
                    """, (query_str, vid, f"{clean_artist} - {clean_title}"))
                except Exception:
                    pass
                return vid
    except Exception as e:
        logger.warning(f"Error searching video_id for '{query_str}': {e}")

    return None


def download_playlog_track(playlog_id: int) -> Dict[str, Any]:
    """
    Downloads a CBC playlog track from YouTube Music in high-fidelity MP3 format.
    Stores into /home/anthony/Music/CBC Playlogs/{Show}/{Artist} - {Title}.mp3
    and updates the database record.
    """
    init_cbc_playlogs_table()
    row = query_one("""
        SELECT id, show_name, play_date, song_title, artist, album, video_id, local_path, download_status
        FROM cratedigging.cbc_playlogs
        WHERE id = %s;
    """, (playlog_id,), as_dict=True)

    if not row:
        return {"success": False, "error": f"Playlog track ID {playlog_id} not found."}

    # Check if already downloaded
    if row.get("local_path") and os.path.exists(row["local_path"]):
        return {
            "success": True,
            "status": "already_downloaded",
            "local_path": row["local_path"],
            "message": "Track already downloaded."
        }

    show_name = row["show_name"]
    artist = row["artist"]
    title = row["song_title"]
    album = row.get("album") or "CBC Music Broadcast"

    vid = row.get("video_id")
    if not vid:
        vid = search_youtube_video_id(artist, title)
        if vid:
            execute_query("UPDATE cratedigging.cbc_playlogs SET video_id = %s WHERE id = %s;", (vid, playlog_id))

    if not vid:
        execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Failed' WHERE id = %s;", (playlog_id,))
        return {"success": False, "error": f"Could not find a YouTube video match for '{artist} - {title}'."}

    # Prepare target directory
    safe_show = "".join(c for c in show_name if c.isalnum() or c in " ._-").strip() or "General"
    target_dir = os.path.join(CBC_DOWNLOADS_DIR, safe_show)
    os.makedirs(target_dir, exist_ok=True)

    safe_artist = "".join(c for c in artist if c.isalnum() or c in " ._-").strip()
    safe_title = "".join(c for c in title if c.isalnum() or c in " ._-").strip()
    out_filename = f"{safe_artist} - {safe_title}.mp3"
    target_filepath = os.path.join(target_dir, out_filename)

    from ingest.youtube.playlist_downloader import get_ytdlp_cmd
    yt_url = f"https://www.youtube.com/watch?v={vid}"

    out_tmpl = os.path.join(target_dir, f"{safe_artist} - {safe_title}.%(ext)s")
    cmd = get_ytdlp_cmd() + [
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--add-metadata",
        "--embed-thumbnail",
        "-o", out_tmpl,
        yt_url
    ]

    logger.info(f"Downloading CBC track: '{artist} - {title}' to {target_filepath}...")
    execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Downloading' WHERE id = %s;", (playlog_id,))

    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=90)
        if os.path.exists(target_filepath):
            # Auto-sync to Google Drive
            gdrive_target = os.path.join("/home/anthony/GoogleDrive/CBC Playlogs", safe_show)
            try:
                import shutil
                os.makedirs(gdrive_target, exist_ok=True)
                shutil.copy2(target_filepath, os.path.join(gdrive_target, os.path.basename(target_filepath)))
                logger.info(f"Auto-synced CBC track to Google Drive: {gdrive_target}")
            except Exception as ge:
                logger.warning(f"Google Drive auto-sync skipped: {ge}")

            execute_query("""
                UPDATE cratedigging.cbc_playlogs 
                SET download_status = 'Downloaded', local_path = %s, video_id = %s
                WHERE id = %s;
            """, (target_filepath, vid, playlog_id))
            return {
                "success": True,
                "status": "downloaded",
                "local_path": target_filepath,
                "video_id": vid,
                "message": f"Successfully downloaded '{artist} - {title}' (Synced to Google Drive)"
            }
        else:
            # Check if saved with different name
            cand = [f for f in os.listdir(target_dir) if f.startswith(safe_artist[:10]) and f.endswith(".mp3")]
            if cand:
                found_path = os.path.join(target_dir, cand[0])
                gdrive_target = os.path.join("/home/anthony/GoogleDrive/CBC Playlogs", safe_show)
                try:
                    import shutil
                    os.makedirs(gdrive_target, exist_ok=True)
                    shutil.copy2(found_path, os.path.join(gdrive_target, os.path.basename(found_path)))
                    logger.info(f"Auto-synced CBC track to Google Drive: {gdrive_target}")
                except Exception as ge:
                    logger.warning(f"Google Drive auto-sync skipped: {ge}")

                execute_query("""
                    UPDATE cratedigging.cbc_playlogs 
                    SET download_status = 'Downloaded', local_path = %s, video_id = %s
                    WHERE id = %s;
                """, (found_path, vid, playlog_id))
                return {
                    "success": True,
                    "status": "downloaded",
                    "local_path": found_path,
                    "video_id": vid,
                    "message": f"Successfully downloaded '{artist} - {title}' (Synced to Google Drive)"
                }

            execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Failed' WHERE id = %s;", (playlog_id,))
            return {"success": False, "error": f"Download finished but audio file was not found: {proc.stderr[:200]}"}
    except Exception as e:
        logger.error(f"Download exception for CBC track {playlog_id}: {e}")
        execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Failed' WHERE id = %s;", (playlog_id,))
        return {"success": False, "error": str(e)}


def start_download_show_background(show_name: str, date_str: Optional[str] = None, max_tracks: int = 50) -> bool:
    """
    Downloads all songs from a selected show / date in background.
    """
    global BATCH_DOWNLOAD_STATUS
    if BATCH_DOWNLOAD_STATUS.get("running"):
        return False

    def _worker():
        global BATCH_DOWNLOAD_STATUS
        BATCH_DOWNLOAD_STATUS["running"] = True
        BATCH_DOWNLOAD_STATUS["downloaded_count"] = 0
        BATCH_DOWNLOAD_STATUS["failed_count"] = 0
        BATCH_DOWNLOAD_STATUS["error"] = None
        BATCH_DOWNLOAD_STATUS["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

        try:
            where_clauses = ["(download_status IS NULL OR download_status != 'Downloaded')"]
            params = []
            if show_name and show_name.lower() != "all":
                where_clauses.append("show_name = %s")
                params.append(show_name)
            if date_str:
                p_date = parse_play_date(date_str)
                if p_date:
                    where_clauses.append("play_date = %s")
                    params.append(p_date)

            rows = query_all(f"""
                SELECT id, song_title, artist, show_name
                FROM cratedigging.cbc_playlogs 
                WHERE {' AND '.join(where_clauses)}
                ORDER BY id ASC
                LIMIT %s;
            """, tuple(params + [max_tracks]), as_dict=True)

            BATCH_DOWNLOAD_STATUS["total_count"] = len(rows)

            # Bulk downloads only fill the Download Cart; press "Download all" there to start them
            from process import download_cart
            ids = download_cart.enqueue([dict(artist=r["artist"], title=r["song_title"], album=r.get("show_name") or "",
                                              kind="cbc", ref=str(r["id"]), group_name=r.get("show_name"),
                                              reason=f"Radio batch: {r.get('show_name') or show_name}") for r in rows],
                                        checkout_now=False)
            BATCH_DOWNLOAD_STATUS["downloaded_count"] = len(ids)
            BATCH_DOWNLOAD_STATUS["current_track"] = f"Added {len(ids)} songs to the Download Cart"

        except Exception as e:
            logger.error(f"Batch show download failed: {e}")
            BATCH_DOWNLOAD_STATUS["error"] = str(e)
        finally:
            BATCH_DOWNLOAD_STATUS["running"] = False
            BATCH_DOWNLOAD_STATUS["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return True


def _search_youtube_by_duration(clean_artist: str, clean_title: str, duration: float) -> Optional[str]:
    query_str = f"{clean_artist} - {clean_title} @{int(round(duration))}s".lower()
    try:
        row = query_one("SELECT video_id FROM cratedigging.youtube_search_cache WHERE search_query = %s LIMIT 1;",
                        (query_str,), as_dict=True)
        if row and row.get("video_id"):
            return row["video_id"]
    except Exception:
        pass
    from ingest.youtube.playlist_downloader import get_ytdlp_cmd
    cmd = get_ytdlp_cmd() + ["--flat-playlist", "--dump-json", f"ytsearch8:{clean_artist} - {clean_title} audio"]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
    best, best_gap = None, None
    for line in res.stdout.strip().splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        dur = d.get("duration")
        if not d.get("id") or not dur:
            continue
        if video_match_score(d, clean_artist, clean_title) < 0.5:
            continue                                       # the right length but not this song
        gap = abs(float(dur) - duration)
        if best_gap is None or gap < best_gap:
            best, best_gap = d["id"], gap
    if not best or best_gap > 8:   # nothing close enough to the timed version
        return search_youtube_video_id(clean_artist, clean_title)
    try:
        execute_query("""
            INSERT INTO cratedigging.youtube_search_cache (search_query, video_id, title)
            VALUES (%s, %s, %s)
            ON CONFLICT (search_query) DO UPDATE SET video_id = EXCLUDED.video_id;
        """, (query_str, best, f"{clean_artist} - {clean_title}"))
    except Exception:
        pass
    return best
