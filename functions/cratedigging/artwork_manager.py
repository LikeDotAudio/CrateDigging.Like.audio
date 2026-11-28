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
Artwork Manager & Dominant Color Analysis Engine
Indexes album and song .COVER.jpg files, extracts dominant color palettes,
and provides fast searching and sorting by Artist, Album, Song Name, and Album Colour.
"""

import os
import sys
import glob
import json
import sqlite3
import colorsys
import io
import time
import subprocess
from collections import Counter
from typing import Dict, List, Any, Optional
from PIL import Image

BASE_DIR = config.PROJECT_ROOT
DB_PATH = os.path.join(BASE_DIR, "cover_artwork.db")
SCANS_DIR = os.path.join(BASE_DIR, "scans")
ROOTS = [
    "/home/anthony/Music/SORTED LIBRARY",
    "/home/anthony/Music/itunes and wav files",
    "/home/anthony/Music/ONLINE PLAYLISTS/downloads",
    SCANS_DIR
]

COLOR_FAMILIES = [
    "Red", "Orange", "Yellow", "Green", "Cyan", "Blue", "Purple", "Pink", "Brown", "Black", "Gray", "White"
]

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cover_artwork (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cover_type TEXT, -- 'album' or 'song'
                artist TEXT,
                album TEXT,
                song_title TEXT,
                folder_path TEXT,
                audio_file TEXT,
                cover_path TEXT UNIQUE,
                file_size INTEGER,
                width INTEGER,
                height INTEGER,
                dominant_hex TEXT,
                rgb_r INTEGER,
                rgb_g INTEGER,
                rgb_b INTEGER,
                hue REAL,
                saturation REAL,
                brightness REAL,
                color_family TEXT,
                palette_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_artist ON cover_artwork(artist)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_album ON cover_artwork(album)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_song ON cover_artwork(song_title)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_family ON cover_artwork(color_family)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_hue ON cover_artwork(hue)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cover_type ON cover_artwork(cover_type)")
        conn.commit()

def determine_color_family(h: float, s: float, v: float) -> str:
    """
    Classifies HSV values (h in [0, 360], s in [0, 1], v in [0, 1]) into human-readable families.
    """
    if v < 0.16:
        return "Black"
    if s < 0.14:
        return "White" if v > 0.85 else "Gray"
    
    # Check for Earthy/Brown (low saturation orange/red with moderate brightness)
    if (h < 40 or h > 340) and s < 0.65 and v < 0.45:
        return "Brown"

    # Chromatic hues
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
    """
    Extracts dominant color, HSV attributes, color family, and 5-swatch palette using PIL.
    """
    try:
        if not os.path.exists(cover_path) or os.path.getsize(cover_path) == 0:
            return None
        with Image.open(cover_path) as im:
            im = im.convert("RGB")
            width, height = im.size
            # Downsample for rapid palette extraction
            thumb = im.resize((120, 120))
            
            # Median-cut quantization to 6 colors
            paletted = thumb.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
            palette = paletted.getpalette()[:18] # 6 RGB triplets
            
            try:
                pixel_data = paletted.get_flattened_data()
            except AttributeError:
                pixel_data = paletted.getdata()
                
            counts = Counter(pixel_data)
            sorted_colors = counts.most_common(5)
            
            # Dominant color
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
            
            # Build full 5-swatch palette
            swatches = []
            for idx, _ in sorted_colors:
                sr = palette[idx * 3]
                sg = palette[idx * 3 + 1]
                sb = palette[idx * 3 + 2]
                swatches.append(f"#{sr:02x}{sg:02x}{sb:02x}")
                
            return {
                "width": width,
                "height": height,
                "file_size": os.path.getsize(cover_path),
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
    except Exception as e:
        return None

def extract_metadata_for_cover(cover_path: str) -> Dict[str, str]:
    """
    Extracts Artist, Album, and Song Title associated with a cover or scan file.
    """
    folder = os.path.dirname(cover_path)
    base = os.path.basename(cover_path)
    
    # Handle files inside scans/ directory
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
        # Remove .COVER.jpg
        audio_name = base[:-10]
        audio_file = audio_name
        audio_full = os.path.join(folder, audio_name)
        song_title = os.path.splitext(audio_name)[0]
        
        # Check if audio has sidecar JSON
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
        # Album cover: parse artist & album from <Artist>.<Album>.Album.Cover.jpg
        if base.endswith(".Album.Cover.jpg"):
            prefix = base[:-16]  # strip .Album.Cover.jpg
            parts = prefix.split(".", 1)
            if len(parts) == 2:
                artist = parts[0].strip() or artist
                album = parts[1].strip() or album
            elif len(parts) == 1:
                album = parts[0].strip() or album
        
        # Check folder's album.json for enrichment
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
        
        # Fallback: check parent folder structure (e.g. /Music/Artist/Album/)
        if artist == "Unknown Artist":
            parts = folder.strip(os.sep).split(os.sep)
            if len(parts) >= 2:
                candidate_artist = parts[-2]
                if candidate_artist not in ("Music", "SORTED LIBRARY", "downloads", "itunes and wav files"):
                    artist = candidate_artist

    # Parse Artist from standard "Artist - Album - Song" if in filename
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
    """
    Finds all .COVER.jpg files and scan images on disk and populates cover_artwork.db with dominant colors.
    """
    init_db()
    existing_paths = set()
    with get_db() as conn:
        for row in conn.execute("SELECT cover_path FROM cover_artwork"):
            existing_paths.add(row["cover_path"])
            
    found_covers = []
    for root in ROOTS:
        if os.path.exists(root):
            is_scans = ("scans" in root)
            for r, _, files in os.walk(root, followlinks=True):
                for f in files:
                    ext = os.path.splitext(f)[1].lower()
                    if is_scans:
                        if ext in (".jpg", ".jpeg", ".png", ".webp") and not f.startswith("."):
                            found_covers.append(os.path.join(r, f))
                    else:
                        if f.endswith(".COVER.jpg") or f.endswith(".Album.Cover.jpg"):
                            found_covers.append(os.path.join(r, f))
                        
    indexed = 0
    updated = 0
    with get_db() as conn:
        for cp in found_covers:
            if cp in existing_paths and not force:
                continue
                
            color_data = analyze_image_color(cp)
            if not color_data:
                continue
                
            meta = extract_metadata_for_cover(cp)
            conn.execute("""
                INSERT INTO cover_artwork (
                    cover_type, artist, album, song_title, folder_path, audio_file,
                    cover_path, file_size, width, height, dominant_hex,
                    rgb_r, rgb_g, rgb_b, hue, saturation, brightness,
                    color_family, palette_json, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP
                ) ON CONFLICT(cover_path) DO UPDATE SET
                    artist=excluded.artist,
                    album=excluded.album,
                    song_title=excluded.song_title,
                    file_size=excluded.file_size,
                    width=excluded.width,
                    height=excluded.height,
                    dominant_hex=excluded.dominant_hex,
                    rgb_r=excluded.rgb_r,
                    rgb_g=excluded.rgb_g,
                    rgb_b=excluded.rgb_b,
                    hue=excluded.hue,
                    saturation=excluded.saturation,
                    brightness=excluded.brightness,
                    color_family=excluded.color_family,
                    palette_json=excluded.palette_json,
                    updated_at=CURRENT_TIMESTAMP
            """, (
                meta["cover_type"], meta["artist"], meta["album"], meta["song_title"],
                meta["folder_path"], meta["audio_file"], cp, color_data["file_size"],
                color_data["width"], color_data["height"], color_data["dominant_hex"],
                color_data["r"], color_data["g"], color_data["b"], color_data["hue"],
                color_data["saturation"], color_data["brightness"], color_data["color_family"],
                json.dumps(color_data["palette"])
            ))
            if cp in existing_paths:
                updated += 1
            else:
                indexed += 1
                
        conn.commit()
        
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
    Query cover artwork with filters, grouping, and multi-mode sorting (artist, album, song, colour, tracks).
    When group_by_album is True, repeating album covers across songs are collapsed into a single album card.
    """
    init_db()

    # Normalize limit
    is_all = False
    if limit in ("all", "-1", -1, None, 0):
        is_all = True
        actual_limit = None
    else:
        try:
            actual_limit = max(1, int(limit))
        except (ValueError, TypeError):
            actual_limit = 48

    with get_db() as conn:
        where_clauses = []
        params = []
        
        if cover_type in ("album", "song"):
            where_clauses.append("cover_type = ?")
            params.append(cover_type)
        elif cover_type == "scans":
            where_clauses.append("cover_type LIKE 'scan_%'")
            
        if color_family and color_family.lower() != "all":
            where_clauses.append("LOWER(color_family) = LOWER(?)")
            params.append(color_family)
            
        if search:
            s = f"%{search.strip().lower()}%"
            where_clauses.append("(LOWER(artist) LIKE ? OR LOWER(album) LIKE ? OR LOWER(song_title) LIKE ? OR LOWER(dominant_hex) LIKE ? OR LOWER(color_family) LIKE ?)")
            params.extend([s, s, s, s, s])
            
        where_str = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        
        # Determine sorting column and direction
        dir_clean = "DESC" if sort_dir.lower() == "desc" else "ASC"
        
        if sort_by == "album":
            order_clause = f"album COLLATE NOCASE {dir_clean}, artist COLLATE NOCASE ASC"
        elif sort_by == "song":
            order_clause = f"song_title COLLATE NOCASE {dir_clean}, artist COLLATE NOCASE ASC"
        elif sort_by == "tracks":
            order_clause = f"track_count {dir_clean}, artist COLLATE NOCASE ASC, album COLLATE NOCASE ASC"
        elif sort_by in ("colour", "color"):
            # Color sorting: Chroma order (hue spectrum) -> saturation -> brightness
            if dir_clean == "ASC":
                order_clause = """
                    CASE 
                        WHEN color_family IN ('Black', 'Gray', 'White') THEN 2 
                        ELSE 1 
                    END ASC,
                    hue ASC,
                    saturation DESC,
                    brightness DESC
                """
            else:
                order_clause = """
                    CASE 
                        WHEN color_family IN ('Black', 'Gray', 'White') THEN 1 
                        ELSE 2 
                    END ASC,
                    hue DESC,
                    saturation ASC,
                    brightness ASC
                """
        elif sort_by == "size":
            order_clause = f"file_size {dir_clean}"
        elif sort_by == "recent":
            order_clause = f"updated_at {dir_clean}"
        else: # Default: artist
            order_clause = f"artist COLLATE NOCASE {dir_clean}, album COLLATE NOCASE ASC"

        group_expr = """
            CASE 
                WHEN album IS NOT NULL AND TRIM(album) != '' AND TRIM(LOWER(album)) != 'unknown album' 
                    THEN LOWER(TRIM(artist)) || '|||' || LOWER(TRIM(album))
                ELSE cover_path
            END
        """
            
        if group_by_album:
            # Total count of grouped albums
            count_sql = f"SELECT COUNT(*) as total FROM (SELECT 1 FROM cover_artwork {where_str} GROUP BY {group_expr})"
            total = conn.execute(count_sql, params).fetchone()["total"]

            query_params = list(params)
            limit_clause = ""
            if not is_all and actual_limit:
                offset = (max(1, page) - 1) * actual_limit
                limit_clause = "LIMIT ? OFFSET ?"
                query_params.extend([actual_limit, offset])

            sql = f"""
                SELECT 
                    MIN(id) as id,
                    CASE WHEN SUM(CASE WHEN cover_type = 'album' THEN 1 ELSE 0 END) > 0 THEN 'album' ELSE MAX(cover_type) END as cover_type,
                    artist,
                    album,
                    COALESCE(
                        MAX(CASE WHEN cover_type = 'album' THEN cover_path ELSE NULL END),
                        MIN(cover_path)
                    ) as cover_path,
                    MAX(file_size) as file_size,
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
                    COALESCE(MAX(CASE WHEN cover_type = 'album' THEN palette_json ELSE NULL END), MAX(palette_json)) as palette_json,
                    COUNT(*) as track_count,
                    GROUP_CONCAT(NULLIF(song_title, ''), ' ||| ') as song_titles,
                    MAX(updated_at) as updated_at
                FROM cover_artwork
                {where_str}
                GROUP BY {group_expr}
                ORDER BY {order_clause}
                {limit_clause}
            """
            rows = conn.execute(sql, query_params).fetchall()
        else:
            # Individual tracks / covers
            count_sql = f"SELECT COUNT(*) as total FROM cover_artwork {where_str}"
            total = conn.execute(count_sql, params).fetchone()["total"]

            query_params = list(params)
            limit_clause = ""
            if not is_all and actual_limit:
                offset = (max(1, page) - 1) * actual_limit
                limit_clause = "LIMIT ? OFFSET ?"
                query_params.extend([actual_limit, offset])

            sql = f"""
                SELECT *, 1 as track_count, song_title as song_titles
                FROM cover_artwork
                {where_str}
                ORDER BY {order_clause}
                {limit_clause}
            """
            rows = conn.execute(sql, query_params).fetchall()
        
        items = []
        for r in rows:
            d = dict(r)
            d["palette"] = json.loads(d.get("palette_json") or "[]")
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
                    FROM cover_artwork
                    GROUP BY {group_expr}
                )
                WHERE color_family IS NOT NULL AND color_family != ''
                GROUP BY color_family
                ORDER BY c DESC
            """
        else:
            color_query = """
                SELECT color_family, COUNT(*) as c 
                FROM cover_artwork 
                WHERE color_family IS NOT NULL AND color_family != ''
                GROUP BY color_family 
                ORDER BY c DESC
            """
        for fam_row in conn.execute(color_query):
            color_counts[fam_row["color_family"]] = fam_row["c"]
                
        total_albums = conn.execute(f"SELECT COUNT(*) as c FROM (SELECT 1 FROM cover_artwork GROUP BY {group_expr})").fetchone()["c"]
        total_songs = conn.execute("SELECT COUNT(*) as c FROM cover_artwork WHERE cover_type='song'").fetchone()["c"]
        total_raw_covers = conn.execute("SELECT COUNT(*) as c FROM cover_artwork").fetchone()["c"]
        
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
    print("Initializing Artwork Database & Running Indexer...")
    res = index_all_covers(force=True)
    print("Indexing Complete:", json.dumps(res, indent=2))
    
    # Test query
    sample = get_covers(limit=5, sort_by="colour")
    print(f"\nTotal Indexed Covers: {sample['total']}")
    print("Color Distribution:", json.dumps(sample["color_counts"], indent=2))
    for item in sample["items"]:
        print(f"[{item['dominant_hex']}] {item['color_family']} (Hue {item['hue']}°) | {item['artist']} - {item['album']} ({item['cover_type']})")
