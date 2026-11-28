"""
Dual-Pass Vinyl Metadata Augmenter
===================================
Enriches physical vinyl records (Shelves 01–16) with deep release metadata,
tracklists, barcodes, pressing years, and genre styles.

Multi-Directional Architecture:
  * Pass 1 (MusicBrainz Engine): Traverses physical records Z to A (Reverse Alphabetical / Middle-Out).
  * Pass 2 (Discogs Engine): Traverses physical records A to Z (Forward Alphabetical).
Both passes converge to cross-reference and verify every physical vinyl LP in the shop.
"""

import os
import sys
import time
import json
import sqlite3
import logging
import threading
import urllib.parse
import urllib.request
from datetime import datetime
from flask import Blueprint, jsonify, request

logger = logging.getLogger("cratedigging.record_augmenter")

record_augmenter_bp = Blueprint("record_augmenter", __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MB_CACHE_DB = os.path.join(BASE_DIR, "musicbrainz_cache.db")
DISCOGS_CACHE_DB = os.path.join(BASE_DIR, "discogs_cache.db")

# State & Telemetry
augmenter_state = {
    "running": False,
    "pass1_mb_z_to_a": {
        "status": "idle",
        "current_record": None,
        "processed": 0,
        "enriched": 0,
        "last_updated": None
    },
    "pass2_discogs_a_to_z": {
        "status": "idle",
        "current_record": None,
        "processed": 0,
        "enriched": 0,
        "last_updated": None
    },
    "total_records": 952,
    "total_enriched": 661,
    "start_time": None
}

_worker_thread = None
_stop_event = threading.Event()


def init_db_schema():
    """Ensures augmentation columns and cache tables exist."""
    try:
        from functions.db_pg import get_db_cursor
        with get_db_cursor() as cur:
            cur.execute("""
                ALTER TABLE cratedigging.physical_records
                ADD COLUMN IF NOT EXISTS mb_release_id VARCHAR(64),
                ADD COLUMN IF NOT EXISTS mb_metadata JSONB,
                ADD COLUMN IF NOT EXISTS discogs_id INTEGER,
                ADD COLUMN IF NOT EXISTS discogs_metadata JSONB,
                ADD COLUMN IF NOT EXISTS enrichment_pass VARCHAR(32),
                ADD COLUMN IF NOT EXISTS augmented_at TIMESTAMPTZ;
            """)
    except Exception as e:
        logger.warning(f"Error ensuring physical_records schema: {e}")

    # Ensure SQLite caches
    try:
        with sqlite3.connect(DISCOGS_CACHE_DB) as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS discogs_releases (
                    artist TEXT,
                    title TEXT,
                    discogs_id INTEGER,
                    year TEXT,
                    genres TEXT,
                    styles TEXT,
                    thumb TEXT,
                    raw_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (artist, title)
                );
            """)
    except Exception as e:
        logger.warning(f"Error ensuring discogs cache db: {e}")


def query_musicbrainz_release(artist, title, cat_num=None):
    """Politely searches MusicBrainz for release information."""
    if not title or title.lower() in ('unknown', 'unknown title', '[no text]'):
        return None

    clean_artist = (artist or '').strip()
    clean_title = (title or '').strip()

    # Check local SQLite cache first
    try:
        if os.path.exists(MB_CACHE_DB):
            with sqlite3.connect(MB_CACHE_DB) as con:
                c = con.cursor()
                c.execute("""
                    CREATE TABLE IF NOT EXISTS mb_release_cache (
                        artist TEXT, title TEXT, mbid TEXT, raw_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (artist, title)
                    );
                """)
                c.execute("SELECT raw_json FROM mb_release_cache WHERE LOWER(artist) = LOWER(?) AND LOWER(title) = LOWER(?);", (clean_artist, clean_title))
                row = c.fetchone()
                if row and row[0]:
                    return json.loads(row[0])
    except Exception:
        pass

    # MusicBrainz query
    query_parts = []
    if clean_title:
        query_parts.append(f'release:"{clean_title}"')
    if clean_artist and clean_artist.lower() != 'unknown artist':
        query_parts.append(f'artist:"{clean_artist}"')
    if cat_num and cat_num.strip():
        query_parts.append(f'catno:"{cat_num.strip()}"')

    if not query_parts:
        return None

    q_str = " AND ".join(query_parts)
    url = f"https://musicbrainz.org/ws/2/release/?query={urllib.parse.quote(q_str)}&fmt=json&limit=1"
    headers = {
        "User-Agent": "CrateDiggingApp/2.0 ( contact@like.audio )",
        "Accept": "application/json"
    }

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            releases = data.get("releases", [])
            if not releases:
                return None
            rel = releases[0]
            result = {
                "mbid": rel.get("id"),
                "title": rel.get("title"),
                "artist": rel.get("artist-credit", [{}])[0].get("name") if rel.get("artist-credit") else clean_artist,
                "date": rel.get("date"),
                "country": rel.get("country"),
                "barcode": rel.get("barcode"),
                "track_count": rel.get("track-count"),
                "status": rel.get("status")
            }

            # Cache to SQLite
            try:
                with sqlite3.connect(MB_CACHE_DB) as con:
                    con.execute("INSERT OR REPLACE INTO mb_release_cache (artist, title, mbid, raw_json) VALUES (?, ?, ?, ?);",
                                (clean_artist, clean_title, result["mbid"], json.dumps(result)))
            except Exception:
                pass

            return result
    except Exception as e:
        logger.debug(f"MusicBrainz search error for {artist} - {title}: {e}")
        return None


def query_discogs_release(artist, title, cat_num=None):
    """Politely queries Discogs database for genres, styles, and pressing details."""
    if not title or title.lower() in ('unknown', 'unknown title', '[no text]'):
        return None

    clean_artist = (artist or '').strip()
    clean_title = (title or '').strip()

    # Check SQLite cache
    try:
        with sqlite3.connect(DISCOGS_CACHE_DB) as con:
            c = con.cursor()
            c.execute("SELECT raw_json FROM discogs_releases WHERE LOWER(artist) = LOWER(?) AND LOWER(title) = LOWER(?);", (clean_artist, clean_title))
            row = c.fetchone()
            if row and row[0]:
                return json.loads(row[0])
    except Exception:
        pass

    params = {"type": "release", "per_page": "1"}
    if clean_title:
        params["release_title"] = clean_title
    if clean_artist and clean_artist.lower() != 'unknown artist':
        params["artist"] = clean_artist
    if cat_num and cat_num.strip():
        params["catno"] = cat_num.strip()

    query_str = urllib.parse.urlencode(params)
    url = f"https://api.discogs.com/database/search?{query_str}"
    headers = {
        "User-Agent": "CrateDiggingDiscogsEngine/2.0 ( +https://like.audio )",
        "Accept": "application/json"
    }

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            results = data.get("results", [])
            if not results:
                return None
            res = results[0]
            res_obj = {
                "discogs_id": res.get("id"),
                "title": res.get("title"),
                "year": res.get("year"),
                "genres": res.get("genre", []),
                "styles": res.get("style", []),
                "country": res.get("country"),
                "thumb": res.get("thumb"),
                "format": res.get("format", [])
            }

            # Cache to SQLite
            try:
                with sqlite3.connect(DISCOGS_CACHE_DB) as con:
                    con.execute("""
                        INSERT OR REPLACE INTO discogs_releases (artist, title, discogs_id, year, genres, styles, thumb, raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """, (
                        clean_artist, clean_title, res_obj["discogs_id"], str(res_obj.get("year") or ""),
                        ", ".join(res_obj.get("genres", [])), ", ".join(res_obj.get("styles", [])),
                        res_obj.get("thumb", ""), json.dumps(res_obj)
                    ))
            except Exception:
                pass

            return res_obj
    except Exception as e:
        logger.debug(f"Discogs API query note for {artist} - {title}: {e}")
        return None


def run_augmentation_worker():
    """Background orchestrator executing Pass 1 (Z->A) and Pass 2 (A->Z)."""
    global augmenter_state
    init_db_schema()

    augmenter_state["running"] = True
    augmenter_state["start_time"] = datetime.utcnow().isoformat()
    logger.info("Starting dual-pass vinyl metadata augmentation engine...")

    from functions.db_pg import get_db_cursor

    while not _stop_event.is_set():
        # Fetch physical records from PostgreSQL
        records_z_to_a = []
        records_a_to_z = []
        try:
            with get_db_cursor(dict_cursor=True) as cur:
                cur.execute("""
                    SELECT id, shelf_id, position, artist, title, catalog_number, label,
                           mb_release_id, discogs_id
                    FROM cratedigging.physical_records
                    ORDER BY COALESCE(artist, '') DESC, title DESC;
                """)
                records_z_to_a = cur.fetchall()

                cur.execute("""
                    SELECT id, shelf_id, position, artist, title, catalog_number, label,
                           mb_release_id, discogs_id
                    FROM cratedigging.physical_records
                    ORDER BY COALESCE(artist, '') ASC, title ASC;
                """)
                records_a_to_z = cur.fetchall()
        except Exception as e:
            logger.error(f"Error fetching physical records for augmenter: {e}")
            time.sleep(5)
            continue

        augmenter_state["total_records"] = len(records_z_to_a)

        # ----------------------------------------------------
        # PASS 1: MusicBrainz (Z to A)
        # ----------------------------------------------------
        augmenter_state["pass1_mb_z_to_a"]["status"] = "running"
        for rec in records_z_to_a:
            if _stop_event.is_set():
                break

            art = rec.get("artist")
            tit = rec.get("title")
            cat = rec.get("catalog_number")
            augmenter_state["pass1_mb_z_to_a"]["current_record"] = f"{art or '?'} — {tit or '?'}"

            # Only enrich if not yet enriched by MB
            if not rec.get("mb_release_id") and tit and tit.lower() != 'unknown title':
                mb_res = query_musicbrainz_release(art, tit, cat)
                if mb_res:
                    try:
                        with get_db_cursor() as cur:
                            cur.execute("""
                                UPDATE cratedigging.physical_records
                                SET mb_release_id = %s,
                                    mb_metadata = %s,
                                    enrichment_pass = 'Pass1_MB_ZtoA',
                                    augmented_at = NOW()
                                WHERE id = %s;
                            """, (mb_res.get("mbid"), json.dumps(mb_res), rec["id"]))
                        augmenter_state["pass1_mb_z_to_a"]["enriched"] += 1
                    except Exception as e:
                        logger.error(f"Error updating MB record in DB: {e}")
                time.sleep(1.1) # 1 req/sec rate limit

            augmenter_state["pass1_mb_z_to_a"]["processed"] += 1
            augmenter_state["pass1_mb_z_to_a"]["last_updated"] = datetime.utcnow().isoformat()

        augmenter_state["pass1_mb_z_to_a"]["status"] = "idle"

        # ----------------------------------------------------
        # PASS 2: Discogs / Secondary (A to Z)
        # ----------------------------------------------------
        augmenter_state["pass2_discogs_a_to_z"]["status"] = "running"
        for rec in records_a_to_z:
            if _stop_event.is_set():
                break

            art = rec.get("artist")
            tit = rec.get("title")
            cat = rec.get("catalog_number")
            augmenter_state["pass2_discogs_a_to_z"]["current_record"] = f"{art or '?'} — {tit or '?'}"

            if not rec.get("discogs_id") and tit and tit.lower() != 'unknown title':
                disc_res = query_discogs_release(art, tit, cat)
                if disc_res:
                    try:
                        with get_db_cursor() as cur:
                            cur.execute("""
                                UPDATE cratedigging.physical_records
                                SET discogs_id = %s,
                                    discogs_metadata = %s,
                                    augmented_at = NOW()
                                WHERE id = %s;
                            """, (disc_res.get("discogs_id"), json.dumps(disc_res), rec["id"]))
                        augmenter_state["pass2_discogs_a_to_z"]["enriched"] += 1
                    except Exception as e:
                        logger.error(f"Error updating Discogs record in DB: {e}")
                time.sleep(1.3) # Respect Discogs limits

            augmenter_state["pass2_discogs_a_to_z"]["processed"] += 1
            augmenter_state["pass2_discogs_a_to_z"]["last_updated"] = datetime.utcnow().isoformat()

        augmenter_state["pass2_discogs_a_to_z"]["status"] = "idle"

        # Update total enriched count
        try:
            with get_db_cursor(dict_cursor=True) as cur:
                cur.execute("""
                    SELECT COUNT(*) as cnt 
                    FROM cratedigging.physical_records 
                    WHERE mb_release_id IS NOT NULL OR discogs_id IS NOT NULL;
                """)
                r = cur.fetchone()
                if r:
                    augmenter_state["total_enriched"] = r["cnt"]
        except Exception:
            pass

        # Nap before repeating cycle
        for _ in range(60):
            if _stop_event.is_set():
                break
            time.sleep(1)

    augmenter_state["running"] = False
    logger.info("Vinyl metadata augmenter stopped.")


def start_augmenter_background():
    global _worker_thread, _stop_event
    if _worker_thread and _worker_thread.is_alive():
        return False
    _stop_event.clear()
    _worker_thread = threading.Thread(target=run_augmentation_worker, daemon=True, name="RecordAugmenterThread")
    _worker_thread.start()
    return True


@record_augmenter_bp.route("/api/records/augmentation_status")
def augmentation_status():
    """Returns telemetry on Pass 1 (Z->A) and Pass 2 (A->Z)."""
    return jsonify({
        "status": "success",
        "state": augmenter_state
    })


@record_augmenter_bp.route("/api/records/start_augmenter", methods=["POST"])
def start_augmenter_route():
    started = start_augmenter_background()
    return jsonify({
        "status": "success",
        "started": started,
        "message": "Dual-pass vinyl metadata augmenter active (Pass 1: Z->A, Pass 2: A->Z)"
    })


@record_augmenter_bp.route("/api/records/stop_augmenter", methods=["POST"])
def stop_augmenter_route():
    global _stop_event
    _stop_event.set()
    return jsonify({
        "status": "success",
        "message": "Stopping augmenter gracefully..."
    })
