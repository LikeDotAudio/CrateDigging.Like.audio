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
Lyrics Service for MUSIC SORT
Fetches plain and synced lyrics via LRCLIB API (open-source, free, no API key).
Caches results persistently in SQLite.
"""

import os
import sys
import json
import sqlite3
import requests
import re
from typing import Optional, Dict, Any

DB_PATH = os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db")
USER_AGENT = "MusicSortApp/1.0.0 ( contact: anthony.kuzub@gmail.com )"
LRCLIB_URL = "https://lrclib.net/api"

def init_lyrics_table(db_path=DB_PATH):
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS lyrics_cache (
                query_key TEXT PRIMARY KEY,
                artist TEXT,
                title TEXT,
                album TEXT,
                plain_lyrics TEXT,
                synced_lyrics TEXT,
                found INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Per-song lyric timing nudge (seconds; + shows lines earlier), set from the teleprompter
        cols = [r[1] for r in cur.execute("PRAGMA table_info(lyrics_cache)")]
        if "sync_offset" not in cols:
            cur.execute("ALTER TABLE lyrics_cache ADD COLUMN sync_offset REAL DEFAULT 0")
        # Length of the recording the LRC was timed against (from LRCLIB), for the back-timing check
        if "lrc_duration" not in cols:
            cur.execute("ALTER TABLE lyrics_cache ADD COLUMN lrc_duration REAL")
        conn.commit()


def get_lrc_duration(artist: str, title: str, album: str = "") -> Optional[float]:
    """Length (s) of the recording the cached LRC was timed to. Looked up on LRCLIB once, then cached."""
    init_lyrics_table()
    query_key = f"{clean_key(artist or '')}::{clean_key(title or '')}"
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("SELECT lrc_duration, artist, title, album FROM lyrics_cache WHERE query_key = ?", (query_key,))
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT lrc_duration, artist, title, album, query_key FROM lyrics_cache WHERE LOWER(artist) = LOWER(?) AND LOWER(title) = LOWER(?)",
                        (artist or '', title or ''))
            r2 = cur.fetchone()
            if not r2:
                return None
            row, query_key = r2[:4], r2[4]
        if row[0]:
            return float(row[0])
        a, t, al = row[1] or artist, row[2] or title, row[3] or album
    headers = {"User-Agent": USER_AGENT}
    dur = None
    try:
        params = {"artist_name": a, "track_name": t}
        if al and al.lower() not in ("unknown", "unknown album", "singles"):
            params["album_name"] = al
        resp = requests.get(f"{LRCLIB_URL}/get", params=params, headers=headers, timeout=8)
        if resp.status_code == 200:
            dur = resp.json().get("duration")
        elif resp.status_code == 404:
            sr = requests.get(f"{LRCLIB_URL}/search", params={"q": f"{a} {t}"}, headers=headers, timeout=8)
            if sr.status_code == 200 and isinstance(sr.json(), list) and sr.json():
                dur = sr.json()[0].get("duration")
    except Exception as e:
        print(f"LRC duration lookup error: {e}")
    if dur:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("UPDATE lyrics_cache SET lrc_duration = ? WHERE query_key = ?", (float(dur), query_key))
            conn.commit()
        return float(dur)
    return None


def set_sync_offset(artist: str, title: str, offset: float) -> bool:
    """Store the teleprompter timing nudge with the cached lyrics. Returns False if the song isn't cached."""
    init_lyrics_table()
    query_key = f"{clean_key(artist or '')}::{clean_key(title or '')}"
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("UPDATE lyrics_cache SET sync_offset = ? WHERE query_key = ?", (float(offset), query_key))
        if cur.rowcount == 0:
            cur.execute("UPDATE lyrics_cache SET sync_offset = ? WHERE LOWER(artist) = LOWER(?) AND LOWER(title) = LOWER(?)",
                        (float(offset), artist or '', title or ''))
        conn.commit()
        return cur.rowcount > 0

def clean_key(s: str) -> str:
    s = s.lower()
    s = re.sub(r'^[0-9]+[-\s.]+', '', s).strip()
    s = re.sub(r'[^\w\s]', '', s)
    return re.sub(r'\s+', ' ', s).strip()

def get_lyrics(artist: str, title: str, album: Optional[str] = None, duration: Optional[float] = None) -> Dict[str, Any]:
    init_lyrics_table()
    
    clean_a = clean_key(artist or "")
    clean_t = clean_key(title or "")
    query_key = f"{clean_a}::{clean_t}"

    # 1. Check Cache
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("SELECT artist, title, album, plain_lyrics, synced_lyrics, found, sync_offset FROM lyrics_cache WHERE query_key = ?", (query_key,))
        row = cur.fetchone()
        if row:
            return {
                "artist": row[0],
                "title": row[1],
                "album": row[2],
                "plain_lyrics": row[3],
                "synced_lyrics": row[4],
                "found": bool(row[5]),
                "sync_offset": row[6] or 0,
                "cached": True
            }

    # 2. Call LRCLIB API
    headers = {"User-Agent": USER_AGENT}
    params = {
        "artist_name": artist,
        "track_name": title
    }
    if album and album.lower() not in ("unknown", "unknown album", "singles"):
        params["album_name"] = album
    if duration:
        params["duration"] = int(duration)

    result = {
        "artist": artist,
        "title": title,
        "album": album or "",
        "plain_lyrics": "",
        "synced_lyrics": "",
        "found": False,
        "cached": False
    }

    definitive = False   # only cache a "not found" when LRCLIB really answered (not on 429 / errors / timeouts)
    try:
        resp = requests.get(f"{LRCLIB_URL}/get", params=params, headers=headers, timeout=8)
        if resp.status_code == 200:
            definitive = True
        if resp.status_code == 200:
            data = resp.json()
            result["found"] = True
            result["artist"] = data.get("artistName", artist)
            result["title"] = data.get("trackName", title)
            result["album"] = data.get("albumName", album or "")
            result["plain_lyrics"] = data.get("plainLyrics") or ""
            result["synced_lyrics"] = data.get("syncedLyrics") or ""
            result["lrc_duration"] = data.get("duration")
        elif resp.status_code == 404:
            # Fallback to search endpoint
            search_resp = requests.get(f"{LRCLIB_URL}/search", params={"q": f"{artist} {title}"}, headers=headers, timeout=8)
            if search_resp.status_code == 200:
                definitive = True
                s_data = search_resp.json()
                if isinstance(s_data, list) and len(s_data) > 0:
                    best = s_data[0]
                    result["found"] = True
                    result["artist"] = best.get("artistName", artist)
                    result["title"] = best.get("trackName", title)
                    result["album"] = best.get("albumName", album or "")
                    result["plain_lyrics"] = best.get("plainLyrics") or ""
                    result["synced_lyrics"] = best.get("syncedLyrics") or ""
                    result["lrc_duration"] = best.get("duration")
    except Exception as e:
        print(f"Lyrics lookup error: {e}")

    if not definitive:
        result["error"] = "lyrics service unavailable or rate-limited; not cached, try again later"
        return result

    # 3. Save to Cache
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO lyrics_cache (query_key, artist, title, album, plain_lyrics, synced_lyrics, found, lrc_duration)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            query_key,
            result["artist"],
            result["title"],
            result["album"],
            result["plain_lyrics"],
            result["synced_lyrics"],
            1 if result["found"] else 0,
            result.get("lrc_duration")
        ))
        conn.commit()

    return result

def list_cached_lyrics(search: str = "", page: int = 1, limit: int = 50) -> Dict[str, Any]:
    init_lyrics_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        
        where_clauses = ["found = 1"]
        params = []
        if search:
            search_pattern = f"%{search}%"
            where_clauses.append("(artist LIKE ? OR title LIKE ? OR album LIKE ? OR plain_lyrics LIKE ?)")
            params.extend([search_pattern, search_pattern, search_pattern, search_pattern])
            
        where_sql = " WHERE " + " AND ".join(where_clauses)
        
        # Total count
        cur.execute(f"SELECT COUNT(*) FROM lyrics_cache {where_sql}", params)
        total = cur.fetchone()[0]
        
        import math
        pages = math.ceil(total / limit) if limit > 0 and total > 0 else 1
        offset = max(0, (page - 1) * limit)
        
        cur.execute(f"""
            SELECT artist, title, album, plain_lyrics, synced_lyrics, created_at, sync_offset, lrc_duration
            FROM lyrics_cache
            {where_sql}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """, params + [limit, offset])
        
        items = []
        for row in cur.fetchall():
            plain = row["plain_lyrics"] or ""
            synced = row["synced_lyrics"] or ""
            snippet = plain[:140].replace('\n', ' ') if plain else (synced[:140].replace('\n', ' ') if synced else '')
            items.append({
                "artist": row["artist"],
                "title": row["title"],
                "album": row["album"] or "",
                "has_synced": bool(synced),
                "plain_lyrics": plain,
                "synced_lyrics": synced,
                "snippet": snippet,
                "sync_offset": row["sync_offset"] or 0,
                "lrc_duration": row["lrc_duration"],
                "created_at": str(row["created_at"])
            })
            
        return {
            "total": total,
            "page": page,
            "limit": limit,
            "pages": pages,
            "items": items
        }

if __name__ == "__main__":
    if len(sys.argv) > 2:
        a = sys.argv[1]
        t = sys.argv[2]
        res = get_lyrics(a, t)
        print(f"Found: {res['found']} (Cached: {res['cached']})")
        if res['found']:
            print("Preview:\n", (res['plain_lyrics'] or '')[:300])
    else:
        print("Usage: python3 lyrics_service.py <artist> <title>")
