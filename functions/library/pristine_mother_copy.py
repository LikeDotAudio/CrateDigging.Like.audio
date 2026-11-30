#!/usr/bin/env python3
"""
Pristine Mother Copy Resolver Engine for CrateDigging.Like.audio.

Implements deterministic provenance and audio fidelity resolution:
1. Provenance Champion: Physical Vinyl Record ALWAYS WINS if owned physically (shelf location, slot, spine).
2. Digital Mother Copy: Highest audio fidelity digital master copy:
   - Rank 1: Lossless Local (FLAC / ALAC / WAV / AIFF 24-bit or 16-bit) -> LOCAL_LOSSLESS
   - Rank 2: High-Bitrate Local MP3 (320 kbps CBR) -> LOCAL_HIGH_MP3
   - Rank 3: Medium Local MP3/AAC (256 kbps / V0) -> LOCAL_HIGH_MP3
   - Rank 4: Google Drive Verified Cloud Copy -> GDRIVE_CLOUD
   - Rank 5: Standard MP3 / M4A (192 kbps or 128 kbps) -> LOCAL_HIGH_MP3
   - Rank 6: Online YouTube Stream / Downloaded Stream -> ONLINE_STREAM
   - Rank 7: Physical Vinyl Only (not yet digitized) -> PHYSICAL_VINYL_ONLY
"""

import os
import sys
import re
import json
import time
import math
import logging
import threading
from datetime import datetime

# Adjust module path
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)

from functions.db_pg import get_db_cursor, query_all, query_one, execute_query
from psycopg2.extras import execute_values, Json

logger = logging.getLogger("pristine_resolver")   # B-11: module logger; the entry point configures handlers

MUSIC_ROOTS = [
    "/home/anthony/Music/itunes and wav files",
    "/home/anthony/Music/SORTED LIBRARY",
    "/home/anthony/Music/ONLINE PLAYLISTS/downloads",
    "/home/anthony/Music"
]

# Threading state for background analyzer run
analysis_state = {
    "running": False,
    "progress": 0,
    "total": 0,
    "current_stage": "IDLE",
    "stats": {},
    "last_run": None,
    "error": None
}
_state_lock = threading.Lock()


def norm(s):
    """Normalize text for cross-catalog fuzzy matching: lowercase, strip punctuation and articles."""
    s = str(s or "").lower().strip()
    s = re.sub(r"^(the|a|an)\s+", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def clean_track_title(title):
    """Clean track title by removing track numbers, quotes, etc."""
    t = str(title or "").strip()
    t = re.sub(r"^\d{1,2}[-._\s]+\d{0,2}[-._\s]+", "", t)
    t = re.sub(r"^\d{1,3}[\s._-]+", "", t)
    t = re.sub(r'^["\']|["\']$', '', t)
    return t.strip() or str(title or "").strip()


def resolve_disk_path(hdd_path):
    """Resolves relative HDD path to absolute disk path if file exists."""
    if not hdd_path:
        return None
    if os.path.isabs(hdd_path) and os.path.exists(hdd_path):
        return hdd_path
    for root in MUSIC_ROOTS:
        cand = os.path.join(root, hdd_path)
        if os.path.exists(cand):
            return cand
    return None


def init_pristine_table():
    """Initializes the cratedigging.pristine_catalog table and indices in PostgreSQL."""
    with get_db_cursor(commit=True) as cur:
        cur.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";')
        cur.execute("""
            CREATE SCHEMA IF NOT EXISTS cratedigging;
            CREATE TABLE IF NOT EXISTS cratedigging.pristine_catalog (
                id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
                canonical_artist VARCHAR(500) NOT NULL,
                canonical_album VARCHAR(500) NOT NULL,
                canonical_title VARCHAR(500) NOT NULL,
                recording_mbid UUID,
                has_physical_vinyl BOOLEAN DEFAULT FALSE,
                vinyl_shelf_id VARCHAR(50),
                vinyl_position INT,
                mother_copy_source VARCHAR(50),
                mother_copy_format VARCHAR(20),
                mother_copy_path TEXT,
                mother_copy_bitrate INT,
                mother_copy_size_mb REAL,
                total_copies_found INT DEFAULT 1,
                copies_breakdown JSONB,
                analyzed_at TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE(canonical_artist, canonical_album, canonical_title)
            );
            CREATE INDEX IF NOT EXISTS idx_pristine_vinyl ON cratedigging.pristine_catalog(has_physical_vinyl);
            CREATE INDEX IF NOT EXISTS idx_pristine_source ON cratedigging.pristine_catalog(mother_copy_source);
            CREATE INDEX IF NOT EXISTS idx_pristine_artist ON cratedigging.pristine_catalog(canonical_artist);
            CREATE INDEX IF NOT EXISTS idx_pristine_title ON cratedigging.pristine_catalog(canonical_title);
        """)
        logger.info("pristine_catalog table and indices verified in PostgreSQL.")


def sanitize_format(fmt):
    """Sanitizes format strings, e.g. 'mp3', 'flac', 'm4a', 'wav'."""
    f = str(fmt or "").lower().strip()
    if not f:
        return "mp3"
    # Extract extension if contains dot
    if "." in f:
        f = f.split(".")[-1]
    f = re.sub(r"[^a-z0-9]", "", f)
    if len(f) > 10 or not f:
        return "mp3"
    return f[:15]


def evaluate_digital_candidate(fmt, hdd_path, full_path, gdrive_path, size_mb, duration_seconds, is_stream=False, stream_url=None, stream_title=None, uploader=None):
    """
    Evaluates a candidate digital copy, calculates bitrate, and scores fidelity.
    Higher score wins.
    """
    fmt = sanitize_format(fmt)
    size_mb = float(size_mb or 0.0)
    dur = float(duration_seconds or 0.0)
    has_local = bool(full_path and os.path.exists(full_path))

    if is_stream:
        return {
            "source_type": "ONLINE_STREAM",
            "format": "stream",
            "path": stream_url or "",
            "bitrate": 160,
            "size_mb": 0.0,
            "score": 200,
            "is_mother": False,
            "description": f"YouTube Music Stream ({uploader or 'Online'})"
        }

    if has_local:
        # 1. Lossless Local
        if fmt in ('flac', 'wav', 'alac', 'aif', 'aiff'):
            bitrate = 1411 if fmt in ('wav', 'aiff', 'aif') else 960
            if dur > 0 and size_mb > 0:
                calc_br = int((size_mb * 8 * 1024) / dur)
                if calc_br > 500:
                    bitrate = calc_br
            score = 1000 + min(bitrate, 3000)
            return {
                "source_type": "LOCAL_LOSSLESS",
                "format": fmt,
                "path": full_path,
                "rel_path": hdd_path,
                "bitrate": bitrate,
                "size_mb": round(size_mb, 2),
                "score": score,
                "is_mother": False,
                "description": f"Lossless Master ({fmt.upper()} {bitrate} kbps)"
            }

        # 2. Local Compressed (MP3 / M4A / AAC / OGG / WMA)
        bitrate = 256
        if dur > 0 and size_mb > 0:
            calc_br = int((size_mb * 8 * 1024) / dur)
            if calc_br >= 300:
                bitrate = 320
            elif calc_br >= 230:
                bitrate = 256
            elif calc_br >= 170:
                bitrate = 192
            else:
                bitrate = 128
        elif size_mb > 0:
            if size_mb >= 8.0:
                bitrate = 320
            elif size_mb >= 5.0:
                bitrate = 256
            elif size_mb >= 3.5:
                bitrate = 192
            else:
                bitrate = 128
        elif fmt == 'm4a':
            bitrate = 256

        if bitrate >= 320:
            score = 850
            src = "LOCAL_HIGH_MP3"
            desc = "Local High-Bitrate (320 kbps CBR)"
        elif bitrate >= 256:
            score = 750
            src = "LOCAL_HIGH_MP3"
            desc = f"Local Medium Audio ({fmt.upper()} 256 kbps)"
        elif bitrate >= 192:
            score = 650
            src = "LOCAL_HIGH_MP3"
            desc = f"Local Standard Audio ({fmt.upper()} 192 kbps)"
        else:
            score = 550
            src = "LOCAL_HIGH_MP3"
            desc = f"Local Audio ({fmt.upper()} {bitrate} kbps)"

        return {
            "source_type": src,
            "format": fmt,
            "path": full_path,
            "rel_path": hdd_path,
            "bitrate": bitrate,
            "size_mb": round(size_mb, 2),
            "score": score,
            "is_mother": False,
            "description": desc
        }

    # 3. Google Drive Cloud Copy
    if gdrive_path:
        fmt_clean = fmt or "mp3"
        bitrate = 960 if fmt_clean in ('flac', 'wav', 'alac') else 256
        score = 450 if fmt_clean in ('flac', 'wav', 'alac') else 400
        return {
            "source_type": "GDRIVE_CLOUD",
            "format": fmt_clean,
            "path": gdrive_path,
            "bitrate": bitrate,
            "size_mb": round(size_mb, 2),
            "score": score,
            "is_mother": False,
            "description": f"Google Drive Cloud Copy ({fmt_clean})"
        }

    return None


def resolve_pristine_catalog(limit=None):
    """
    Executes the Pristine Clean / Mother Copy resolution across all collections:
    1. Loads physical vinyl records from cratedigging.physical_records.
    2. Loads local and cloud files from cratedigging.local_files.
    3. Loads online stream items from cratedigging.online_playlist_tracks.
    4. Evaluates Provenance Champion (physical vinyl always wins) and Digital Mother Copy (highest fidelity).
    5. Saves resolved works to cratedigging.pristine_catalog.
    """
    global analysis_state
    init_pristine_table()
    start_time = time.time()

    with _state_lock:
        analysis_state["running"] = True
        analysis_state["current_stage"] = "FETCHING_DATA"
        analysis_state["progress"] = 5
        analysis_state["error"] = None

    try:
        # 1. Fetch physical records
        logger.info("Fetching physical records...")
        phys_rows = query_all("""
            SELECT shelf_id, position, artist, title, spine_text, catalog_number, label
            FROM cratedigging.physical_records
            WHERE artist IS NOT NULL AND artist != ''
            ORDER BY shelf_id, position
        """)
        
        # Build physical record lookups
        phys_by_album = {}      # (norm_artist, norm_album) -> record
        phys_by_title = {}      # (norm_artist, norm_title) -> record
        all_phys_records = []
        for p in phys_rows:
            all_phys_records.append(p)
            na = norm(p["artist"])
            nt = norm(p["title"])
            if na and nt:
                phys_by_album[(na, nt)] = p
                phys_by_title[(na, nt)] = p

        with _state_lock:
            analysis_state["current_stage"] = "FETCHING_LOCAL_FILES"
            analysis_state["progress"] = 15

        # 2. Fetch local and cloud audio files
        logger.info("Fetching local and cloud files from cratedigging.local_files...")
        local_files = query_all("""
            SELECT id, song_title, artist_name, album_name, status, exact_match,
                   hdd_path, gdrive_path, format, duration_seconds, hdd_size_mb, gdrive_size_mb
            FROM cratedigging.local_files
        """)

        with _state_lock:
            analysis_state["current_stage"] = "FETCHING_ONLINE_TRACKS"
            analysis_state["progress"] = 25

        # 3. Fetch online stream tracks
        logger.info("Fetching online streaming tracks from cratedigging.online_playlist_tracks...")
        online_tracks = query_all("""
            SELECT id, playlist_id, video_id, title, uploader, duration_seconds, url, downloaded, local_path, stream_url
            FROM cratedigging.online_playlist_tracks
        """)

        # Parse and index online tracks by (norm_artist, norm_title)
        online_by_work = {}
        for ot in online_tracks:
            raw_title = ot["title"] or ""
            raw_uploader = ot["uploader"] or ""
            # parse artist/title
            parts = raw_title.split(" - ", 1) if " - " in raw_title else [raw_uploader, raw_title]
            art = re.sub(r"\s*-\s*Topic$", "", parts[0].strip(), flags=re.I)
            tit = parts[1].strip() if len(parts) > 1 else raw_title
            key = (norm(art), norm(clean_track_title(tit)))
            if key not in online_by_work:
                online_by_work[key] = []
            online_by_work[key].append(ot)

        with _state_lock:
            analysis_state["current_stage"] = "GROUPING_WORKS"
            analysis_state["progress"] = 35

        # 4. Group local files into distinct works: (norm_artist, norm_title)
        logger.info(f"Grouping {len(local_files)} local files...")
        works_grouped = {}
        matched_phys_keys = set()

        for lf in local_files:
            art = (lf["artist_name"] or "Unknown Artist").strip()
            alb = (lf["album_name"] or "Unknown Album").strip()
            tit = clean_track_title(lf["song_title"] or "Unknown Title").strip()

            norm_art = norm(art)
            norm_tit = norm(tit)
            norm_alb = norm(alb)

            # Group key: (norm_artist, norm_album, norm_title)
            # This preserves album distinctions while grouping duplicates of the same track
            group_key = (norm_art, norm_alb, norm_tit)

            if group_key not in works_grouped:
                works_grouped[group_key] = {
                    "raw_artist": art,
                    "raw_album": alb,
                    "raw_title": tit,
                    "norm_art": norm_art,
                    "norm_alb": norm_alb,
                    "norm_tit": norm_tit,
                    "local_files": []
                }
            works_grouped[group_key]["local_files"].append(lf)

        logger.info(f"Constructed {len(works_grouped)} distinct musical works.")

        # If a limit is set for testing/quick run
        work_items = list(works_grouped.values())
        if limit and limit > 0:
            work_items = work_items[:limit]

        with _state_lock:
            analysis_state["current_stage"] = "RESOLVING_MOTHER_COPIES"
            analysis_state["total"] = len(work_items)
            analysis_state["progress"] = 45

        # 5. Resolve each work
        resolved_rows = []
        vinyl_wins_count = 0
        lossless_count = 0
        high_mp3_count = 0
        cloud_count = 0
        stream_count = 0
        multi_copy_count = 0

        for idx, work in enumerate(work_items):
            canonical_artist = work["raw_artist"]
            canonical_album = work["raw_album"]
            canonical_title = work["raw_title"]

            norm_art = work["norm_art"]
            norm_alb = work["norm_alb"]
            norm_tit = work["norm_tit"]

            copies_breakdown = []
            digital_candidates = []

            # Check Physical Vinyl Match (Album-level or Song-level match)
            vinyl_match = phys_by_album.get((norm_art, norm_alb)) or phys_by_title.get((norm_art, norm_tit))
            has_vinyl = False
            shelf_id = None
            pos = None

            if vinyl_match:
                has_vinyl = True
                shelf_id = vinyl_match["shelf_id"]
                pos = vinyl_match["position"]
                vinyl_wins_count += 1
                matched_phys_keys.add((norm(vinyl_match["artist"]), norm(vinyl_match["title"])))

                copies_breakdown.append({
                    "source_type": "PHYSICAL_VINYL",
                    "provenance_winner": True,
                    "shelf_id": shelf_id,
                    "position": pos,
                    "catalog_number": vinyl_match.get("catalog_number"),
                    "label": vinyl_match.get("label"),
                    "spine_text": vinyl_match.get("spine_text"),
                    "description": f"Physical Vinyl Record ({shelf_id}, Slot {pos})"
                })

            # Evaluate each local / cloud file
            for lf in work["local_files"]:
                full_path = resolve_disk_path(lf["hdd_path"])
                # Local HDD copy
                if lf["hdd_path"] and full_path:
                    cand = evaluate_digital_candidate(
                        fmt=lf["format"],
                        hdd_path=lf["hdd_path"],
                        full_path=full_path,
                        gdrive_path=None,
                        size_mb=lf["hdd_size_mb"],
                        duration_seconds=lf["duration_seconds"]
                    )
                    if cand:
                        digital_candidates.append(cand)
                        copies_breakdown.append(cand)

                # Google Drive cloud copy
                if lf["gdrive_path"]:
                    cand_gd = evaluate_digital_candidate(
                        fmt=lf["format"],
                        hdd_path=None,
                        full_path=None,
                        gdrive_path=lf["gdrive_path"],
                        size_mb=lf["gdrive_size_mb"],
                        duration_seconds=lf["duration_seconds"]
                    )
                    if cand_gd:
                        digital_candidates.append(cand_gd)
                        copies_breakdown.append(cand_gd)

            # Check matching online streaming tracks
            matching_online = online_by_work.get((norm_art, norm_tit), [])
            for ot in matching_online:
                cand_stream = evaluate_digital_candidate(
                    fmt="stream",
                    hdd_path=None,
                    full_path=None,
                    gdrive_path=None,
                    size_mb=0,
                    duration_seconds=ot["duration_seconds"],
                    is_stream=True,
                    stream_url=ot["stream_url"] or ot["url"],
                    stream_title=ot["title"],
                    uploader=ot["uploader"]
                )
                if cand_stream:
                    digital_candidates.append(cand_stream)
                    copies_breakdown.append(cand_stream)

            # Determine Digital Mother Copy Winner
            if digital_candidates:
                # Sort by score descending, then by size_mb descending
                digital_candidates.sort(key=lambda c: (c["score"], c.get("size_mb", 0)), reverse=True)
                winner = digital_candidates[0]
                winner["is_mother"] = True

                mother_source = winner["source_type"]
                mother_fmt = winner["format"]
                mother_path = winner["path"]
                mother_bitrate = winner["bitrate"]
                mother_size_mb = winner["size_mb"]

                if mother_source == "LOCAL_LOSSLESS":
                    lossless_count += 1
                elif mother_source == "LOCAL_HIGH_MP3":
                    high_mp3_count += 1
                elif mother_source == "GDRIVE_CLOUD":
                    cloud_count += 1
                elif mother_source == "ONLINE_STREAM":
                    stream_count += 1
            elif has_vinyl:
                # Physical vinyl only work
                mother_source = "PHYSICAL_VINYL_ONLY"
                mother_fmt = "VINYL"
                mother_path = f"{shelf_id}, Slot {pos}"
                mother_bitrate = None
                mother_size_mb = None
            else:
                mother_source = "UNKNOWN"
                mother_fmt = None
                mother_path = None
                mother_bitrate = None
                mother_size_mb = None

            total_copies = len(copies_breakdown)
            if total_copies > 1:
                multi_copy_count += 1

            resolved_rows.append((
                canonical_artist[:500],
                canonical_album[:500],
                canonical_title[:500],
                None, # recording_mbid
                has_vinyl,
                shelf_id,
                pos,
                mother_source,
                mother_fmt,
                mother_path,
                mother_bitrate,
                mother_size_mb,
                total_copies,
                Json(copies_breakdown)
            ))

            if idx % 10000 == 0 and idx > 0:
                pct = 45 + int((idx / len(work_items)) * 40)
                with _state_lock:
                    analysis_state["progress"] = pct

        # 6. Deduplicate & Merge by unique key (canonical_artist, canonical_album, canonical_title)
        # to ensure no duplicate keys within the same upsert batch.
        deduped_works = {}
        for r in resolved_rows:
            key = (r[0], r[1], r[2]) # (artist, album, title)
            if key not in deduped_works:
                deduped_works[key] = r
            else:
                existing = deduped_works[key]
                # Merge logic:
                # r: (art, alb, tit, mbid, has_vinyl, shelf, pos, src, fmt, path, br, size, total, breakdown)
                has_vinyl = existing[4] or r[4]
                shelf_id = existing[5] or r[5]
                pos = existing[6] if existing[6] is not None else r[6]
                
                # Compare mother copies
                # Pick whichever has higher fidelity or is not PHYSICAL_VINYL_ONLY / UNKNOWN
                pick_new = False
                if existing[7] in ('UNKNOWN', 'PHYSICAL_VINYL_ONLY') and r[7] not in ('UNKNOWN', 'PHYSICAL_VINYL_ONLY'):
                    pick_new = True
                elif r[7] == 'LOCAL_LOSSLESS' and existing[7] != 'LOCAL_LOSSLESS':
                    pick_new = True
                elif r[7] == 'LOCAL_HIGH_MP3' and existing[7] not in ('LOCAL_LOSSLESS', 'LOCAL_HIGH_MP3'):
                    pick_new = True
                elif (r[10] or 0) > (existing[10] or 0):
                    pick_new = True

                chosen_src = r[7] if pick_new else existing[7]
                chosen_fmt = r[8] if pick_new else existing[8]
                chosen_path = r[9] if pick_new else existing[9]
                chosen_br = r[10] if pick_new else existing[10]
                chosen_size = r[11] if pick_new else existing[11]

                # Combine breakdowns
                existing_breakdown = existing[13].adapted if hasattr(existing[13], 'adapted') else existing[13]
                new_breakdown = r[13].adapted if hasattr(r[13], 'adapted') else r[13]
                combined_breakdown = list(existing_breakdown or []) + list(new_breakdown or [])
                total_copies = len(combined_breakdown)

                deduped_works[key] = (
                    r[0], r[1], r[2], None,
                    has_vinyl, shelf_id, pos,
                    chosen_src, chosen_fmt, chosen_path,
                    chosen_br, chosen_size,
                    total_copies,
                    Json(combined_breakdown)
                )

        final_rows = list(deduped_works.values())

        # Also handle unmatched physical vinyl records
        # Every physical record owned is part of the catalog!
        for p in all_phys_records:
            k = (norm(p["artist"]), norm(p["title"]))
            if k not in matched_phys_keys:
                art = (p["artist"] or "Unknown Artist").strip()[:500]
                tit = (p["title"] or "Vinyl Album").strip()[:500]
                alb = tit[:500]
                shelf = p["shelf_id"]
                pos = p["position"]
                key = (art, alb, tit)
                
                if key in deduped_works:
                    continue

                vinyl_wins_count += 1
                cb = [{
                    "source_type": "PHYSICAL_VINYL",
                    "provenance_winner": True,
                    "shelf_id": shelf,
                    "position": pos,
                    "catalog_number": p.get("catalog_number"),
                    "label": p.get("label"),
                    "spine_text": p.get("spine_text"),
                    "description": f"Physical Vinyl Record ({shelf}, Slot {pos}) - Not yet digitized"
                }]

                deduped_works[key] = (
                    art, alb, tit, None,
                    True, shelf, pos,
                    "PHYSICAL_VINYL_ONLY", "VINYL",
                    f"{shelf}, Slot {pos}", None, None,
                    1, Json(cb)
                )

        final_rows = list(deduped_works.values())

        with _state_lock:
            analysis_state["current_stage"] = "SAVING_TO_DATABASE"
            analysis_state["progress"] = 90

        # 7. Batch upsert into PostgreSQL
        logger.info(f"Upserting {len(final_rows):,} resolved works into cratedigging.pristine_catalog...")
        upsert_sql = """
            INSERT INTO cratedigging.pristine_catalog (
                canonical_artist, canonical_album, canonical_title,
                recording_mbid, has_physical_vinyl, vinyl_shelf_id, vinyl_position,
                mother_copy_source, mother_copy_format, mother_copy_path,
                mother_copy_bitrate, mother_copy_size_mb, total_copies_found,
                copies_breakdown
            ) VALUES %s
            ON CONFLICT (canonical_artist, canonical_album, canonical_title) DO UPDATE
            SET has_physical_vinyl = EXCLUDED.has_physical_vinyl,
                vinyl_shelf_id = EXCLUDED.vinyl_shelf_id,
                vinyl_position = EXCLUDED.vinyl_position,
                mother_copy_source = EXCLUDED.mother_copy_source,
                mother_copy_format = EXCLUDED.mother_copy_format,
                mother_copy_path = EXCLUDED.mother_copy_path,
                mother_copy_bitrate = EXCLUDED.mother_copy_bitrate,
                mother_copy_size_mb = EXCLUDED.mother_copy_size_mb,
                total_copies_found = EXCLUDED.total_copies_found,
                copies_breakdown = EXCLUDED.copies_breakdown,
                analyzed_at = NOW();
        """

        # Chunk into slices of 3,000 for peak throughput
        chunk_size = 3000
        with get_db_cursor(commit=True) as cur:
            for i in range(0, len(final_rows), chunk_size):
                chunk = final_rows[i:i + chunk_size]
                execute_values(cur, upsert_sql, chunk)

        elapsed = round(time.time() - start_time, 2)
        summary_stats = {
            "total_resolved": len(final_rows),
            "vinyl_wins": vinyl_wins_count,
            "lossless_mothers": lossless_count,
            "high_mp3_mothers": high_mp3_count,
            "cloud_mothers": cloud_count,
            "stream_mothers": stream_count,
            "multi_copy_count": multi_copy_count,
            "duration_seconds": elapsed,
            "timestamp": datetime.now().isoformat()
        }

        with _state_lock:
            analysis_state["running"] = False
            analysis_state["progress"] = 100
            analysis_state["current_stage"] = "COMPLETED"
            analysis_state["stats"] = summary_stats
            analysis_state["last_run"] = datetime.now().isoformat()

        logger.info(f"Pristine resolution complete in {elapsed}s: {summary_stats}")
        return summary_stats

    except Exception as e:
        logger.exception("Error during pristine catalog resolution")
        with _state_lock:
            analysis_state["running"] = False
            analysis_state["error"] = str(e)
            analysis_state["current_stage"] = "FAILED"
        raise e


def get_pristine_summary():
    """
    Returns aggregated metrics from cratedigging.pristine_catalog:
    - Total unique works
    - Works with physical vinyl (Provenance Wins)
    - Mother copy format distribution (FLAC vs 320k vs GDrive vs stream)
    - Multi-copy count
    """
    init_pristine_table()
    stats_query = """
        SELECT
            COUNT(*) AS total_works,
            COUNT(*) FILTER (WHERE has_physical_vinyl = TRUE) AS vinyl_wins,
            COUNT(*) FILTER (WHERE mother_copy_source = 'LOCAL_LOSSLESS') AS lossless_mothers,
            COUNT(*) FILTER (WHERE mother_copy_source = 'LOCAL_HIGH_MP3') AS high_mp3_mothers,
            COUNT(*) FILTER (WHERE mother_copy_source = 'GDRIVE_CLOUD') AS cloud_mothers,
            COUNT(*) FILTER (WHERE mother_copy_source = 'ONLINE_STREAM') AS stream_mothers,
            COUNT(*) FILTER (WHERE mother_copy_source = 'PHYSICAL_VINYL_ONLY') AS vinyl_only_mothers,
            COUNT(*) FILTER (WHERE total_copies_found > 1) AS multi_copy_count,
            COUNT(*) FILTER (WHERE mother_copy_bitrate = 320) AS bitrate_320_count
        FROM cratedigging.pristine_catalog;
    """
    stats = query_one(stats_query) or {}

    # Format breakdown distribution
    format_query = """
        SELECT COALESCE(mother_copy_format, 'unknown') AS format, COUNT(*) AS count
        FROM cratedigging.pristine_catalog
        GROUP BY format
        ORDER BY count DESC
        LIMIT 15;
    """
    fmt_rows = query_all(format_query) or []
    format_distribution = {r["format"]: r["count"] for r in fmt_rows}

    # Bitrate breakdown
    bitrate_query = """
        SELECT mother_copy_bitrate, COUNT(*) AS count
        FROM cratedigging.pristine_catalog
        WHERE mother_copy_bitrate IS NOT NULL
        GROUP BY mother_copy_bitrate
        ORDER BY count DESC
        LIMIT 10;
    """
    br_rows = query_all(bitrate_query) or []
    bitrate_distribution = {str(r["mother_copy_bitrate"]) + "k": r["count"] for r in br_rows}

    return {
        "metrics": {
            "total_works": stats.get("total_works", 0),
            "vinyl_wins": stats.get("vinyl_wins", 0),
            "lossless_mothers": stats.get("lossless_mothers", 0),
            "high_mp3_mothers": stats.get("high_mp3_mothers", 0),
            "bitrate_320_count": stats.get("bitrate_320_count", 0),
            "cloud_mothers": stats.get("cloud_mothers", 0),
            "stream_mothers": stats.get("stream_mothers", 0),
            "vinyl_only_mothers": stats.get("vinyl_only_mothers", 0),
            "multi_copy_count": stats.get("multi_copy_count", 0)
        },
        "format_distribution": format_distribution,
        "bitrate_distribution": bitrate_distribution,
        "analysis_state": get_analysis_status()
    }


def get_pristine_catalog(page=1, limit=50, filter_mode="all", search=""):
    """
    Fetches paginated, filterable list of works from cratedigging.pristine_catalog.
    """
    init_pristine_table()
    page = max(1, int(page or 1))
    limit = max(1, min(500, int(limit or 50)))
    offset = (page - 1) * limit

    where_clauses = []
    params = []

    # Filter logic
    if filter_mode == "vinyl":
        where_clauses.append("has_physical_vinyl = TRUE")
    elif filter_mode == "lossless":
        where_clauses.append("mother_copy_source = 'LOCAL_LOSSLESS'")
    elif filter_mode == "high_mp3" or filter_mode == "320k":
        where_clauses.append("(mother_copy_source = 'LOCAL_HIGH_MP3' AND mother_copy_bitrate >= 320)")
    elif filter_mode == "multi_copy":
        where_clauses.append("total_copies_found > 1")
    elif filter_mode == "cloud":
        where_clauses.append("mother_copy_source = 'GDRIVE_CLOUD'")
    elif filter_mode == "stream":
        where_clauses.append("mother_copy_source = 'ONLINE_STREAM'")

    # Search filter
    if search and search.strip():
        term = f"%{search.strip()}%"
        where_clauses.append("""
            (canonical_artist ILIKE %s 
             OR canonical_title ILIKE %s 
             OR canonical_album ILIKE %s 
             OR vinyl_shelf_id ILIKE %s
             OR mother_copy_format ILIKE %s)
        """)
        params.extend([term, term, term, term, term])

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    count_sql = f"SELECT COUNT(*) AS total FROM cratedigging.pristine_catalog {where_sql};"
    count_res = query_one(count_sql, tuple(params))
    total_count = count_res["total"] if count_res else 0

    order_by_sql = """
        ORDER BY has_physical_vinyl DESC, 
                 CASE 
                    WHEN mother_copy_source = 'LOCAL_LOSSLESS' THEN 1
                    WHEN mother_copy_source = 'LOCAL_HIGH_MP3' THEN 2
                    WHEN mother_copy_source = 'GDRIVE_CLOUD' THEN 3
                    WHEN mother_copy_source = 'ONLINE_STREAM' THEN 4
                    ELSE 5
                 END,
                 canonical_artist ASC, canonical_title ASC
    """

    data_sql = f"""
        SELECT id, canonical_artist, canonical_album, canonical_title, recording_mbid,
               has_physical_vinyl, vinyl_shelf_id, vinyl_position,
               mother_copy_source, mother_copy_format, mother_copy_path,
               mother_copy_bitrate, mother_copy_size_mb, total_copies_found,
               copies_breakdown, analyzed_at
        FROM cratedigging.pristine_catalog
        {where_sql}
        {order_by_sql}
        LIMIT %s OFFSET %s;
    """
    query_params = list(params) + [limit, offset]
    rows = query_all(data_sql, tuple(query_params))

    # Serialize items
    items = []
    for r in rows:
        item = dict(r)
        item["id"] = str(item["id"])
        if item.get("recording_mbid"):
            item["recording_mbid"] = str(item["recording_mbid"])
        if item.get("analyzed_at"):
            item["analyzed_at"] = item["analyzed_at"].isoformat()
        items.append(item)

    total_pages = math.ceil(total_count / limit) if total_count > 0 else 1

    return {
        "items": items,
        "total": total_count,
        "page": page,
        "limit": limit,
        "pages": total_pages
    }


def get_analysis_status():
    """Returns current status of the background analysis."""
    with _state_lock:
        return dict(analysis_state)


def trigger_background_analysis(limit=None):
    """Launches analysis in a separate background daemon thread."""
    with _state_lock:
        if analysis_state["running"]:
            return False, "Analysis is already running."

    t = threading.Thread(target=resolve_pristine_catalog, kwargs={"limit": limit}, daemon=True)
    t.start()
    return True, "Analysis started in background."


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    import argparse
    parser = argparse.ArgumentParser(description="Pristine Mother Copy Resolver CLI")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of works for testing")
    parser.add_argument("--summary", action="store_true", help="Print summary metrics")
    args = parser.parse_args()

    if args.summary:
        print(json.dumps(get_pristine_summary(), indent=2))
    else:
        print("Starting Pristine Mother Copy resolution run...")
        stats = resolve_pristine_catalog(limit=args.limit)
        print("Done!")
        print(json.dumps(stats, indent=2))
