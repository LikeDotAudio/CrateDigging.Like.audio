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
Artwork Manager & Dominant Color Analysis Engine (PostgreSQL Primary + CrateDigging NGS).
Indexes album and song .COVER.jpg files, extracts dominant color palettes,
and provides fast searching and sorting by Artist, Album, Song Name, and Album Colour.
Directly writes to and reads from PostgreSQL `cratedigging.cover_artwork` and `cratedigging.local_files`.
"""

import os
import sys
import glob
import json
import colorsys
import io
import time
import subprocess
import psycopg2
from collections import Counter
from typing import Dict, List, Any, Optional
from PIL import Image

try:
    from functions.db_pg import get_connection, query_all, query_one, execute_query, get_db_cursor
    PG_AVAILABLE = True
except Exception:
    PG_AVAILABLE = False

BASE_DIR = config.PROJECT_ROOT
DB_PATH = os.path.join(BASE_DIR, "cover_artwork.db")
SCANS_DIR = os.path.join(BASE_DIR, "scans")
import config as _config
ROOTS = [                                     # the real library folders (SORTED LIBRARY no longer exists)
    _config.MUSIC_LIBRARY_DIR,
    _config.ITUNES_DIR,
    os.path.join(_config.MUSIC_ROOT, "CBC Playlogs"),
    os.path.join(_config.MUSIC_ROOT, "ONLINE PLAYLISTS", "downloads"),
]

COLOR_FAMILIES = [
    "Red", "Orange", "Yellow", "Green", "Cyan", "Blue", "Purple", "Pink", "Brown", "Black", "Gray", "White"
]

def init_db():
    """Ensure PostgreSQL cratedigging.cover_artwork exists."""
    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=True) as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cratedigging.cover_artwork (
                        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
                        local_file_id UUID,
                        album_id INT,
                        release_id INT,
                        cover_path TEXT UNIQUE NOT NULL,
                        cover_type VARCHAR(50) DEFAULT 'album',
                        artist VARCHAR(500),
                        album VARCHAR(500),
                        song_title VARCHAR(500),
                        folder_path TEXT,
                        audio_file TEXT,
                        width INT,
                        height INT,
                        file_size_bytes BIGINT,
                        dominant_hex VARCHAR(10),
                        rgb_r SMALLINT,
                        rgb_g SMALLINT,
                        rgb_b SMALLINT,
                        hue REAL,
                        saturation REAL,
                        brightness REAL,
                        color_family VARCHAR(50),
                        palette JSONB,
                        image_blob BYTEA,
                        mime_type VARCHAR(50) DEFAULT 'image/jpeg',
                        indexed_at TIMESTAMPTZ DEFAULT NOW()
                    );
                    ALTER TABLE cratedigging.cover_artwork ADD COLUMN IF NOT EXISTS image_blob BYTEA;
                    ALTER TABLE cratedigging.cover_artwork ADD COLUMN IF NOT EXISTS album_id INT;
                    ALTER TABLE cratedigging.cover_artwork ADD COLUMN IF NOT EXISTS release_id INT;
                    ALTER TABLE cratedigging.cover_artwork ADD COLUMN IF NOT EXISTS mime_type VARCHAR(50) DEFAULT 'image/jpeg';
                    CREATE INDEX IF NOT EXISTS idx_ca_artist ON cratedigging.cover_artwork(artist);
                    CREATE INDEX IF NOT EXISTS idx_ca_album ON cratedigging.cover_artwork(album);
                    CREATE INDEX IF NOT EXISTS idx_ca_color_family ON cratedigging.cover_artwork(color_family);
                    CREATE INDEX IF NOT EXISTS idx_ca_hue ON cratedigging.cover_artwork(hue);
                    -- idx_ca_cover_path dropped: duplicates the UNIQUE(cover_path) index (D-07)
                    CREATE INDEX IF NOT EXISTS idx_ca_album_id ON cratedigging.cover_artwork(album_id);
                    CREATE INDEX IF NOT EXISTS idx_ca_release_id ON cratedigging.cover_artwork(release_id);
                """)
            return
        except Exception as e:
            print(f"[Warning] PostgreSQL init_db failed: {e}. Falling back to SQLite.")

    # SQLite fallback
    import sqlite3
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cover_artwork (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cover_type TEXT, artist TEXT, album TEXT, song_title TEXT, folder_path TEXT, audio_file TEXT,
                cover_path TEXT UNIQUE, file_size INTEGER, width INTEGER, height INTEGER,
                dominant_hex TEXT, rgb_r INTEGER, rgb_g INTEGER, rgb_b INTEGER, hue REAL, saturation REAL, brightness REAL,
                color_family TEXT, palette_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

def determine_color_family(h: float, s: float, v: float) -> str:
    """Classifies HSV values (h in [0, 360], s in [0, 1], v in [0, 1]) into human-readable families."""
    if v < 0.16:
        return "Black"
    if s < 0.14:
        return "White" if v > 0.85 else "Gray"
    if (h < 40 or h > 340) and s < 0.65 and v < 0.45:
        return "Brown"
    if h < 16 or h >= 345:
        return "Red"
    elif 16 <= h < 45:
        return "Orange"
    elif 45 <= h < 70:
        return "Yellow"
    elif 70 <= h < 165:
        return "Green"
    elif 165 <= h < 195:
        return "Cyan"
    elif 195 <= h < 255:
        return "Blue"
    elif 255 <= h < 290:
        return "Purple"
    elif 290 <= h < 345:
        return "Pink"
    return "Gray"

def analyze_image_color(cover_path: str) -> Optional[Dict[str, Any]]:
    """Extracts dominant color, HSV attributes, color family, and 5-swatch palette using PIL."""
    try:
        is_bytes = hasattr(cover_path, "read")          # a BytesIO (online covers) or a file path
        if not is_bytes and (not os.path.exists(cover_path) or os.path.getsize(cover_path) == 0):
            return None
        size = len(cover_path.getvalue()) if is_bytes else os.path.getsize(cover_path)
        with Image.open(cover_path) as im:
            im = im.convert("RGB")
            width, height = im.size
            thumb = im.resize((120, 120))
            paletted = thumb.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
            palette = paletted.getpalette()[:18]
            
            try:
                pixel_data = paletted.get_flattened_data()
            except AttributeError:
                pixel_data = paletted.getdata()
                
            counts = Counter(pixel_data)
            sorted_colors = counts.most_common(5)
            
            top_idx = sorted_colors[0][0]
            r = palette[top_idx * 3]
            g = palette[top_idx * 3 + 1]
            b = palette[top_idx * 3 + 2]
            
            h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            hue_deg = round(h * 360.0, 1)
            sat = round(s, 3)
            val = round(v, 3)
            hex_code = f"#{r:02x}{g:02x}{b:02x}"
            family = determine_color_family(hue_deg, sat, val)
            
            swatches = []
            for idx, _ in sorted_colors:
                sr = palette[idx * 3]
                sg = palette[idx * 3 + 1]
                sb = palette[idx * 3 + 2]
                swatches.append(f"#{sr:02x}{sg:02x}{sb:02x}")
                
            return {
                "width": width,
                "height": height,
                "file_size": size,
                "dominant_hex": hex_code,
                "r": r,
                "g": g,
                "b": b,
                "hue": hue_deg,
                "saturation": sat,
                "brightness": val,
                "color_family": family,
                "palette": swatches
            }
    except Exception:
        return None

def extract_metadata_for_cover(cover_path: str) -> Dict[str, str]:
    """Extracts Artist, Album, and Song Title associated with a cover or scan file."""
    folder = os.path.dirname(cover_path)
    base = os.path.basename(cover_path)
    
    if "/scans/" in cover_path:
        rel = os.path.relpath(cover_path, SCANS_DIR)
        parts = rel.split(os.sep)
        sub = parts[0] if parts else "inbox"
        cover_type = f"scan_{sub}"
        if sub == "shelves" and len(parts) >= 2:
            artist = "Vinyl Record Collection"
            album = parts[1]
            song_title = base
        else:
            artist = "Physical Media Scan"
            album = sub.capitalize()
            song_title = os.path.splitext(base)[0]
        return {
            "cover_type": cover_type,
            "artist": artist,
            "album": album,
            "song_title": song_title,
            "folder_path": folder,
            "audio_file": ""
        }

    artist = "Unknown Artist"
    album = os.path.basename(folder)
    song_title = ""
    audio_file = ""
    cover_type = "album" if (base.endswith(".Album.Cover.jpg") or base == "album.COVER.jpg") else "song"
    
    if cover_type == "song":
        audio_name = base[:-10]
        audio_file = audio_name
        audio_full = os.path.join(folder, audio_name)
        song_title = os.path.splitext(audio_name)[0]
        sidecar = audio_full + ".json"
        if os.path.exists(sidecar):
            try:
                with open(sidecar, "r", encoding="utf-8") as sf:
                    sc = json.load(sf)
                    mb = sc.get("musicbrainz", {})
                    tags = sc.get("tags", {})
                    artist = mb.get("canonical_artist") or tags.get("artist") or artist
                    album = mb.get("canonical_album") or tags.get("album") or album
                    song_title = mb.get("canonical_title") or tags.get("title") or song_title
            except Exception:
                pass
        elif os.path.exists(audio_full):
            try:
                from mutagen.easyid3 import EasyID3
                tags = EasyID3(audio_full)
                artist = tags.get("artist", [artist])[0]
                album = tags.get("album", [album])[0]
                song_title = tags.get("title", [song_title])[0]
            except Exception:
                pass
    else:
        if base.endswith(".Album.Cover.jpg"):
            prefix = base[:-16]
            parts = prefix.split(".", 1)
            if len(parts) == 2:
                artist = parts[0].strip() or artist
                album = parts[1].strip() or album
            elif len(parts) == 1:
                album = parts[0].strip() or album
        
        album_json = os.path.join(folder, "album.json")
        if os.path.exists(album_json):
            try:
                with open(album_json, "r", encoding="utf-8") as af:
                    aj = json.load(af)
                    mb = aj.get("musicbrainz", {})
                    artist = mb.get("canonical_artist") or aj.get("artist") or artist
                    album = mb.get("canonical_album") or aj.get("album") or album
            except Exception:
                pass
        
        if artist == "Unknown Artist":
            parts = folder.strip(os.sep).split(os.sep)
            if len(parts) >= 2:
                candidate_artist = parts[-2]
                if candidate_artist not in ("Music", "SORTED LIBRARY", "downloads", "itunes and wav files"):
                    artist = candidate_artist

    if " - " in song_title and (artist == "Unknown Artist" or not artist):
        pts = song_title.split(" - ")
        if len(pts) >= 3:
            artist = pts[0].strip()
            album = pts[1].strip()
            song_title = pts[2].strip()

    return {
        "cover_type": cover_type,
        "artist": artist.strip() or "Unknown Artist",
        "album": album.strip() or "Unknown Album",
        "song_title": song_title.strip(),
        "folder_path": folder,
        "audio_file": audio_file
    }

def index_all_covers(force: bool = False) -> Dict[str, int]:
    """Finds all .COVER.jpg files and populates PostgreSQL cratedigging.cover_artwork."""
    init_db()
    existing_paths = set()

    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=False) as cur:
                cur.execute("SELECT cover_path FROM cratedigging.cover_artwork")
                for row in cur.fetchall():
                    existing_paths.add(row[0])
        except Exception:
            pass

    found_covers = []
    for root in ROOTS:
        if os.path.exists(root):
            for r, _, files in os.walk(root, followlinks=True):
                # Skip any raw scan folders
                if "scans" in r.lower():
                    continue
                for f in files:
                    if f.endswith(".COVER.jpg") or f.endswith(".Album.Cover.jpg") or f.lower() in ("cover.jpg", "folder.jpg", "front.jpg"):
                        found_covers.append(os.path.join(r, f))

    indexed = 0
    updated = 0

    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=True) as cur:
                for cp in found_covers:
                    if cp in existing_paths and not force:
                        continue
                    color_data = analyze_image_color(cp)
                    if not color_data:
                        continue
                    meta = extract_metadata_for_cover(cp)

                    # Read binary image blob and mime type
                    blob_bytes = None
                    mime_type = "image/jpeg"
                    if os.path.exists(cp):
                        try:
                            with open(cp, "rb") as bf:
                                blob_bytes = bf.read()
                            ext = os.path.splitext(cp)[1].lower()
                            mime_type = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/gif" if ext == ".gif" else "image/jpeg"
                        except Exception:
                            pass

                    cur.execute("""
                        INSERT INTO cratedigging.cover_artwork (
                            cover_type, artist, album, song_title, folder_path, audio_file,
                            cover_path, file_size_bytes, width, height, dominant_hex,
                            rgb_r, rgb_g, rgb_b, hue, saturation, brightness,
                            color_family, palette, image_blob, mime_type, indexed_at
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()
                        ) ON CONFLICT (cover_path) DO UPDATE SET
                            artist = EXCLUDED.artist,
                            album = EXCLUDED.album,
                            song_title = EXCLUDED.song_title,
                            folder_path = EXCLUDED.folder_path,
                            audio_file = EXCLUDED.audio_file,
                            file_size_bytes = EXCLUDED.file_size_bytes,
                            width = EXCLUDED.width,
                            height = EXCLUDED.height,
                            dominant_hex = EXCLUDED.dominant_hex,
                            rgb_r = EXCLUDED.rgb_r,
                            rgb_g = EXCLUDED.rgb_g,
                            rgb_b = EXCLUDED.rgb_b,
                            hue = EXCLUDED.hue,
                            saturation = EXCLUDED.saturation,
                            brightness = EXCLUDED.brightness,
                            color_family = EXCLUDED.color_family,
                            palette = EXCLUDED.palette,
                            image_blob = COALESCE(EXCLUDED.image_blob, cratedigging.cover_artwork.image_blob),
                            mime_type = EXCLUDED.mime_type,
                            indexed_at = NOW()
                    """, (
                        meta["cover_type"], meta["artist"], meta["album"], meta["song_title"],
                        meta["folder_path"], meta["audio_file"], cp, color_data["file_size"],
                        color_data["width"], color_data["height"], color_data["dominant_hex"],
                        color_data["r"], color_data["g"], color_data["b"], color_data["hue"],
                        color_data["saturation"], color_data["brightness"], color_data["color_family"],
                        json.dumps(color_data["palette"]),
                        psycopg2.Binary(blob_bytes) if blob_bytes else None,
                        mime_type
                    ))

                    # Update local_files table with cover path
                    cover_url = f"/api/cover?path={cp}"
                    audio_full = os.path.join(meta["folder_path"], meta["audio_file"]) if meta["audio_file"] else ""
                    if audio_full:
                        cur.execute("""
                            UPDATE cratedigging.local_files
                            SET cover_art_path = %s, cover_art_url = %s
                            WHERE hdd_path = %s
                        """, (cp, cover_url, audio_full))
                    elif meta["artist"] != "Unknown Artist" and meta["album"] != "Unknown Album":
                        cur.execute("""
                            UPDATE cratedigging.local_files
                            SET cover_art_path = %s, cover_art_url = %s
                            WHERE artist_name = %s AND album_name = %s AND (cover_art_path IS NULL OR cover_art_path = '')
                        """, (cp, cover_url, meta["artist"], meta["album"]))

                    if cp in existing_paths:
                        updated += 1
                    else:
                        indexed += 1

            return {
                "total_on_disk": len(found_covers),
                "newly_indexed": indexed,
                "updated": updated
            }
        except Exception as e:
            print(f"[Warning] PostgreSQL indexing error: {e}")

    return {
        "total_on_disk": len(found_covers),
        "newly_indexed": indexed,
        "updated": updated
    }

def get_covers(
    page: int = 1,
    limit: Any = 48,
    search: str = "",
    sort_by: str = "artist",
    sort_dir: str = "asc",
    color_family: str = "",
    cover_type: str = "all",
    group_by_album: bool = True
) -> Dict[str, Any]:
    """
    Query cover artwork from PostgreSQL cratedigging.cover_artwork with filters, grouping,
    and multi-mode sorting (artist, album, song, colour, tracks).
    """
    init_db()

    is_all = False
    if limit in ("all", "-1", -1, None, 0):
        is_all = True
        actual_limit = None
    else:
        try:
            actual_limit = max(1, int(limit))
        except (ValueError, TypeError):
            actual_limit = 48

    where_clauses = []
    params = []

    if cover_type in ("album", "song", "online"):
        where_clauses.append("cover_type = %s")
        params.append(cover_type)
    elif cover_type == "scans":
        where_clauses.append("cover_type LIKE 'scan_%'")

    if color_family and color_family.lower() != "all":
        where_clauses.append("LOWER(color_family) = LOWER(%s)")
        params.append(color_family)

    if search:
        s = f"%{search.strip().lower()}%"
        where_clauses.append("(LOWER(artist) LIKE %s OR LOWER(album) LIKE %s OR LOWER(song_title) LIKE %s OR LOWER(dominant_hex) LIKE %s OR LOWER(color_family) LIKE %s)")
        params.extend([s, s, s, s, s])

    where_str = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    dir_clean = "DESC" if sort_dir.lower() == "desc" else "ASC"

    if group_by_album:
        if sort_by == "album":
            order_clause = f"LOWER(album) {dir_clean}, LOWER(artist) ASC"
        elif sort_by == "song":
            order_clause = f"MIN(LOWER(song_title)) {dir_clean}, LOWER(artist) ASC"
        elif sort_by == "tracks":
            order_clause = f"track_count {dir_clean}, LOWER(artist) ASC, LOWER(album) ASC"
        elif sort_by in ("colour", "color"):
            if dir_clean == "ASC":
                order_clause = """
                    CASE WHEN MAX(color_family) IN ('Black', 'Gray', 'White') THEN 2 ELSE 1 END ASC,
                    MAX(hue) ASC, MAX(saturation) DESC, MAX(brightness) DESC
                """
            else:
                order_clause = """
                    CASE WHEN MAX(color_family) IN ('Black', 'Gray', 'White') THEN 1 ELSE 2 END ASC,
                    MAX(hue) DESC, MAX(saturation) ASC, MAX(brightness) ASC
                """
        elif sort_by == "size":
            order_clause = f"MAX(file_size_bytes) {dir_clean}"
        elif sort_by == "recent":
            order_clause = f"MAX(indexed_at) {dir_clean}"
        else:
            order_clause = f"LOWER(artist) {dir_clean}, LOWER(album) ASC"
    else:
        if sort_by == "album":
            order_clause = f"LOWER(album) {dir_clean}, LOWER(artist) ASC"
        elif sort_by == "song":
            order_clause = f"LOWER(song_title) {dir_clean}, LOWER(artist) ASC"
        elif sort_by == "tracks":
            order_clause = f"track_count {dir_clean}, LOWER(artist) ASC, LOWER(album) ASC"
        elif sort_by in ("colour", "color"):
            if dir_clean == "ASC":
                order_clause = """
                    CASE WHEN color_family IN ('Black', 'Gray', 'White') THEN 2 ELSE 1 END ASC,
                    hue ASC, saturation DESC, brightness DESC
                """
            else:
                order_clause = """
                    CASE WHEN color_family IN ('Black', 'Gray', 'White') THEN 1 ELSE 2 END ASC,
                    hue DESC, saturation ASC, brightness ASC
                """
        elif sort_by == "size":
            order_clause = f"file_size_bytes {dir_clean}"
        elif sort_by == "recent":
            order_clause = f"indexed_at {dir_clean}"
        else:
            order_clause = f"LOWER(artist) {dir_clean}, LOWER(album) ASC"

    group_expr = """
        CASE 
            WHEN album IS NOT NULL AND TRIM(album) != '' AND TRIM(LOWER(album)) != 'unknown album' 
                THEN LOWER(TRIM(artist)) || '|||' || LOWER(TRIM(album))
            ELSE cover_path
        END
    """

    with get_db_cursor(commit=False, dict_cursor=True) as cur:
        if group_by_album:
            count_sql = f"SELECT COUNT(*) as total FROM (SELECT 1 FROM cratedigging.cover_artwork {where_str} GROUP BY {group_expr}) sub"
            cur.execute(count_sql, tuple(params))
            total = cur.fetchone()["total"]

            query_params = list(params)
            limit_clause = ""
            if not is_all and actual_limit:
                offset = (max(1, page) - 1) * actual_limit
                limit_clause = "LIMIT %s OFFSET %s"
                query_params.extend([actual_limit, offset])

            sql = f"""
                SELECT 
                    MIN(id::text) as id,
                    CASE WHEN SUM(CASE WHEN cover_type = 'album' THEN 1 ELSE 0 END) > 0 THEN 'album' ELSE MAX(cover_type) END as cover_type,
                    artist,
                    album,
                    COALESCE(
                        MAX(CASE WHEN cover_type = 'album' THEN cover_path ELSE NULL END),
                        MIN(cover_path)
                    ) as cover_path,
                    MAX(file_size_bytes) as file_size,
                    MAX(width) as width,
                    MAX(height) as height,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN dominant_hex ELSE NULL END), MAX(dominant_hex)) as dominant_hex,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN rgb_r ELSE NULL END), MAX(rgb_r)) as rgb_r,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN rgb_g ELSE NULL END), MAX(rgb_g)) as rgb_g,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN rgb_b ELSE NULL END), MAX(rgb_b)) as rgb_b,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN hue ELSE NULL END), MAX(hue)) as hue,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN saturation ELSE NULL END), MAX(saturation)) as saturation,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN brightness ELSE NULL END), MAX(brightness)) as brightness,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN color_family ELSE NULL END), MAX(color_family)) as color_family,
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN palette::text ELSE NULL END), MAX(palette::text))::jsonb as palette,
                    COUNT(*) as track_count,
                    STRING_AGG(DISTINCT NULLIF(song_title, ''), ' ||| ') as song_titles,
                    MAX(indexed_at) as indexed_at
                FROM cratedigging.cover_artwork
                {where_str}
                GROUP BY {group_expr}, artist, album
                ORDER BY {order_clause}
                {limit_clause}
            """
            cur.execute(sql, tuple(query_params))
            rows = cur.fetchall()
        else:
            count_sql = f"SELECT COUNT(*) as total FROM cratedigging.cover_artwork {where_str}"
            cur.execute(count_sql, tuple(params))
            total = cur.fetchone()["total"]

            query_params = list(params)
            limit_clause = ""
            if not is_all and actual_limit:
                offset = (max(1, page) - 1) * actual_limit
                limit_clause = "LIMIT %s OFFSET %s"
                query_params.extend([actual_limit, offset])

            sql = f"""
                SELECT 
                    id::text, cover_type, artist, album, song_title, cover_path,
                    file_size_bytes as file_size, width, height, dominant_hex,
                    rgb_r, rgb_g, rgb_b, hue, saturation, brightness, color_family,
                    palette, indexed_at,
                    1 as track_count, song_title as song_titles
                FROM cratedigging.cover_artwork
                {where_str}
                ORDER BY {order_clause}
                {limit_clause}
            """
            cur.execute(sql, tuple(query_params))
            rows = cur.fetchall()

        items = []
        for r in rows:
            d = dict(r)
            raw_pal = d.get("palette")
            if isinstance(raw_pal, str):
                try: d["palette"] = json.loads(raw_pal)
                except Exception: d["palette"] = []
            elif not isinstance(raw_pal, list):
                d["palette"] = []
            d["cover_url"] = f"/api/cover?path={r['cover_path']}"
            raw_titles = d.get("song_titles") or ""
            d["songs_list"] = [s.strip() for s in raw_titles.split(" ||| ") if s.strip()] if raw_titles else []
            items.append(d)

        # Color distribution summary
        color_counts = {}
        if group_by_album:
            color_query = f"""
                SELECT color_family, COUNT(*) as c FROM (
                    SELECT 
                        COALESCE(MAX(CASE WHEN cover_type = 'album' THEN color_family ELSE NULL END), MAX(color_family)) as color_family
                    FROM cratedigging.cover_artwork
                    GROUP BY {group_expr}
                ) sub
                WHERE color_family IS NOT NULL AND color_family != ''
                GROUP BY color_family
                ORDER BY c DESC
            """
        else:
            color_query = """
                SELECT color_family, COUNT(*) as c 
                FROM cratedigging.cover_artwork 
                WHERE color_family IS NOT NULL AND color_family != ''
                GROUP BY color_family 
                ORDER BY c DESC
            """
        cur.execute(color_query)
        for fam_row in cur.fetchall():
            color_counts[fam_row["color_family"]] = fam_row["c"]

        cur.execute(f"SELECT COUNT(*) as c FROM (SELECT 1 FROM cratedigging.cover_artwork GROUP BY {group_expr}) sub")
        total_albums = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) as c FROM cratedigging.cover_artwork WHERE cover_type='song'")
        total_songs = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) as c FROM cratedigging.cover_artwork")
        total_raw_covers = cur.fetchone()["c"]

        pages = 1 if (is_all or not actual_limit) else max(1, (total + actual_limit - 1) // actual_limit)

        return {
            "items": items,
            "total": total,
            "page": 1 if is_all else page,
            "limit": "all" if is_all else actual_limit,
            "pages": pages,
            "is_all": is_all,
            "grouped": group_by_album,
            "color_counts": color_counts,
            "total_album_covers": total_albums,
            "total_song_covers": total_songs,
            "total_raw_covers": total_raw_covers
        }

if __name__ == "__main__":
    print("Testing PostgreSQL Artwork Manager...")
    sample = get_covers(limit=5, sort_by="colour")
    print(f"Total Grouped Albums in PostgreSQL: {sample['total']}")
    print("Color Distribution:", json.dumps(sample["color_counts"], indent=2))
    for item in sample["items"]:
        print(f"[{item['dominant_hex']}] {item['color_family']} (Hue {item['hue']}°) | {item['artist']} - {item['album']} ({item['track_count']} tracks)")
