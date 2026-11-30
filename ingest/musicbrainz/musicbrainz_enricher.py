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
MusicBrainz API Enrichment Utility for MUSIC SORT
Queries MusicBrainz WS/2 API to fill in metadata (Canonical Artist, Album, Year, MBIDs, Genres).
Includes SQLite persistent cache, strict rate limiting (1.1s interval), and exponential backoff.
"""

import os
import sys
import time
import json
import sqlite3
import requests
import re
from typing import Optional, Dict, Any, List

from ingest.musicbrainz import mb_rate_limit
DB_PATH = os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db")
USER_AGENT = "MusicSortApp/1.0.0 ( contact: anthony.kuzub@gmail.com )"
BASE_URL = "https://musicbrainz.org/ws/2"

class MusicBrainzEnricher:
    def __init__(self, db_path: str = DB_PATH, min_interval: float = 1.15):
        self.db_path = db_path
        self.min_interval = min_interval
        self.last_request_time = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json"
        })
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS recording_cache (
                    query_key TEXT PRIMARY KEY,
                    artist TEXT,
                    title TEXT,
                    album TEXT,
                    release_date TEXT,
                    recording_mbid TEXT,
                    release_mbid TEXT,
                    genres TEXT,
                    found INTEGER,
                    raw_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS artist_cache (
                    artist_key TEXT PRIMARY KEY,
                    canonical_name TEXT,
                    artist_mbid TEXT,
                    country TEXT,
                    artist_type TEXT,
                    disambiguation TEXT,
                    genres TEXT,
                    found INTEGER,
                    raw_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _rate_limit(self):
        # 1) this worker's own pace (min_interval between its own calls)
        now = time.time()
        elapsed = now - self.last_request_time
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        # 2) machine-wide limit shared by every worker and process (~1 req/s to MusicBrainz)
        mb_rate_limit.acquire()
        self.last_request_time = time.time()

    def _make_request(self, endpoint: str, params: Dict[str, Any], max_retries: int = 3) -> Optional[Dict[str, Any]]:
        url = f"{BASE_URL}/{endpoint}"
        params["fmt"] = "json"
        
        for attempt in range(max_retries):
            self._rate_limit()
            try:
                resp = self.session.get(url, params=params, timeout=12)
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code in (429, 503):
                    wait = (attempt + 1) * 2.0
                    mb_rate_limit.penalize(wait)   # slow every worker down, not just this one
                    time.sleep(wait)
                elif resp.status_code == 404:
                    return None
                else:
                    return None
            except requests.RequestException:
                time.sleep((attempt + 1) * 1.5)
        return None

    def lookup_recording(self, artist: str, title: str, album: Optional[str] = None) -> Dict[str, Any]:
        """Look up recording information on MusicBrainz with SQLite caching."""
        clean_artist = (artist or "").strip()
        clean_title = (title or "").strip()
        
        # Normalize key for cache
        norm_artist = re.sub(r'[^\w\s]', '', clean_artist.lower()).strip()
        norm_title = re.sub(r'[^\w\s]', '', clean_title.lower()).strip()
        query_key = f"{norm_artist}::{norm_title}"

        # 1. Check Cache
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("SELECT artist, title, album, release_date, recording_mbid, release_mbid, genres, found FROM recording_cache WHERE query_key = ?", (query_key,))
            row = cur.fetchone()
            if row:
                return {
                    "artist": row[0],
                    "title": row[1],
                    "album": row[2],
                    "release_date": row[3],
                    "recording_mbid": row[4],
                    "release_mbid": row[5],
                    "genres": json.loads(row[6]) if row[6] else [],
                    "found": bool(row[7]),
                    "cached": True
                }

        # 2. Build Query
        # Build query string
        clean_query_title = clean_title.replace('"', '\\"')
        clean_query_artist = clean_artist.replace('"', '\\"')
        
        if clean_artist and clean_artist.lower() not in ('unknown', 'various artists', 'unknown artist'):
            lucene_query = f'recording:"{clean_query_title}" AND artist:"{clean_query_artist}"'
        else:
            lucene_query = f'recording:"{clean_query_title}"'

        data = self._make_request("recording", {"query": lucene_query, "limit": 3})
        
        result = {
            "artist": clean_artist,
            "title": clean_title,
            "album": album or "",
            "release_date": "",
            "recording_mbid": "",
            "release_mbid": "",
            "genres": [],
            "found": False,
            "cached": False
        }

        if data and data.get("recordings"):
            rec = data["recordings"][0]
            result["found"] = True
            result["recording_mbid"] = rec.get("id", "")
            result["title"] = rec.get("title", clean_title)
            
            # Artist credits
            credits = rec.get("artist-credit", [])
            if credits and isinstance(credits[0], dict) and "name" in credits[0]:
                result["artist"] = credits[0]["name"]

            # Releases
            releases = rec.get("releases", [])
            if releases:
                rel = releases[0]
                result["album"] = rel.get("title", "")
                result["release_mbid"] = rel.get("id", "")
                result["release_date"] = rel.get("date", "") or rec.get("first-release-date", "")
            else:
                result["release_date"] = rec.get("first-release-date", "")

            # Tags / Genres
            tags = [t.get("name") for t in rec.get("tags", []) if isinstance(t, dict)]
            result["genres"] = tags[:5]

        # 3. Save to Cache
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT OR REPLACE INTO recording_cache 
                (query_key, artist, title, album, release_date, recording_mbid, release_mbid, genres, found, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                query_key,
                result["artist"],
                result["title"],
                result["album"],
                result["release_date"],
                result["recording_mbid"],
                result["release_mbid"],
                json.dumps(result["genres"]),
                1 if result["found"] else 0,
                json.dumps(data) if data else "{}"
            ))
            conn.commit()

        return result

    def lookup_artist(self, artist_name: str) -> Dict[str, Any]:
        """Look up artist metadata (MBID, country, type, genres) with caching."""
        clean_name = (artist_name or "").strip()
        norm_key = re.sub(r'[^\w\s]', '', clean_name.lower()).strip()
        if not norm_key or norm_key in ('unknown', 'unknown artist'):
            return {"found": False, "canonical_name": clean_name}

        # Check Cache
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("SELECT canonical_name, artist_mbid, country, artist_type, disambiguation, genres, found FROM artist_cache WHERE artist_key = ?", (norm_key,))
            row = cur.fetchone()
            if row:
                return {
                    "canonical_name": row[0],
                    "artist_mbid": row[1],
                    "country": row[2],
                    "artist_type": row[3],
                    "disambiguation": row[4],
                    "genres": json.loads(row[5]) if row[5] else [],
                    "found": bool(row[6]),
                    "cached": True
                }

        # Query API
        escaped_artist = clean_name.replace('"', '\\"')
        query = f'artist:"{escaped_artist}"'
        data = self._make_request("artist", {"query": query, "limit": 2})

        result = {
            "canonical_name": clean_name,
            "artist_mbid": "",
            "country": "",
            "artist_type": "",
            "disambiguation": "",
            "genres": [],
            "found": False,
            "cached": False
        }

        if data and data.get("artists"):
            art = data["artists"][0]
            result["found"] = True
            result["canonical_name"] = art.get("name", clean_name)
            result["artist_mbid"] = art.get("id", "")
            result["country"] = art.get("country", "")
            result["artist_type"] = art.get("type", "")
            result["disambiguation"] = art.get("disambiguation", "")
            tags = [t.get("name") for t in art.get("tags", []) if isinstance(t, dict)]
            result["genres"] = tags[:5]

        # Save to Cache
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT OR REPLACE INTO artist_cache
                (artist_key, canonical_name, artist_mbid, country, artist_type, disambiguation, genres, found, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                norm_key,
                result["canonical_name"],
                result["artist_mbid"],
                result["country"],
                result["artist_type"],
                result["disambiguation"],
                json.dumps(result["genres"]),
                1 if result["found"] else 0,
                json.dumps(data) if data else "{}"
            ))
            conn.commit()

        return result

    def get_cache_stats(self) -> Dict[str, int]:
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            cur = conn.cursor()
            cur.execute("SELECT count(*) FROM recording_cache")
            recordings_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM artist_cache")
            artists_count = cur.fetchone()[0]
        return {
            "cached_recordings": recordings_count,
            "cached_artists": artists_count
        }

if __name__ == "__main__":
    enricher = MusicBrainzEnricher()
    if len(sys.argv) > 2:
        artist_arg = sys.argv[1]
        title_arg = sys.argv[2]
        print(f"Testing lookup: {artist_arg} - {title_arg}")
        res = enricher.lookup_recording(artist_arg, title_arg)
        print(json.dumps(res, indent=2))
    else:
        print("MusicBrainz Enricher initialized.")
        print("Cache stats:", enricher.get_cache_stats())
