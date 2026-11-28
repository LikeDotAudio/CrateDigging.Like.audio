#!/usr/bin/env python3
"""
YouTube & Google Music Crate Playlist Pusher for CrateDigging.Like.audio.
Pushes crate playlists directly to YouTube / Google Music under the user's account
with naming convention: CRATE.<PLAYLISTNAME> (e.g. CRATE.ROCK, CRATE.BLUES, CRATE.JAZZ).
Powered by YouTube InnerTube API authenticated with active Chrome session.
"""

import os
import sys
import re
import json
import time
import logging
import threading
from typing import Dict, List, Any, Optional, Tuple

for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)

# Include yt-dlp executable path if needed
if "/home/anthony/.local/bin/yt-dlp" not in sys.path:
    sys.path.insert(0, "/home/anthony/.local/bin/yt-dlp")

import requests
from functions.db_pg import get_db_cursor, execute_query, query_all, query_one
import config

logger = logging.getLogger("youtube_crate_pusher")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [YTPusher] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

GENRE_PLAYLISTS_DIR = getattr(config, "GENRE_PLAYLISTS_DIR", "/home/anthony/Music/GENRE PLAYLISTS")

# Global background status
PUSH_STATUS = {
    "running": False,
    "current_crate": None,
    "current_playlist_title": None,
    "completed_crates": 0,
    "successful_crates": 0,
    "failed_crates": 0,
    "total_crates": 0,
    "progress_percent": 0.0,
    "synced_playlists": [],
    "error": None,
    "started_at": None,
    "last_updated": None
}

_session_lock = threading.Lock()
_cached_session = None
_cached_ytcfg = None
_cached_headers = None
_session_expiry = 0


def get_authenticated_innertube() -> Tuple[requests.Session, Dict[str, Any], Dict[str, str]]:
    """
    Returns an authenticated requests.Session, ytcfg config, and InnerTube headers
    extracted from the user's Chrome session via yt-dlp.
    """
    global _cached_session, _cached_ytcfg, _cached_headers, _session_expiry
    with _session_lock:
        now = time.time()
        if _cached_session is not None and _cached_ytcfg is not None and now < _session_expiry:
            return _cached_session, _cached_ytcfg, _cached_headers

        logger.info("Initializing authenticated YouTube InnerTube session from Chrome cookies...")
        import yt_dlp
        from yt_dlp.extractor.youtube import YoutubeTabIE

        # Prefer live Chrome cookies, fallback to yt_cookies.txt
        ydl_opts = {'quiet': True, 'no_warnings': True}
        cookie_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yt_cookies.txt")
        try:
            ydl_opts['cookiesfrombrowser'] = ('chrome',)
            ydl = yt_dlp.YoutubeDL(ydl_opts)
            ie = YoutubeTabIE(ydl)
            html = ie._download_webpage('https://www.youtube.com', None, note='session_init')
            ytcfg = ie.extract_ytcfg('', html)
        except Exception as e:
            logger.warning(f"Chrome cookie extract failed ({e}); falling back to yt_cookies.txt...")
            ydl_opts.pop('cookiesfrombrowser', None)
            ydl_opts['cookiefile'] = cookie_file
            ydl = yt_dlp.YoutubeDL(ydl_opts)
            ie = YoutubeTabIE(ydl)
            html = ie._download_webpage('https://www.youtube.com', None, note='session_fallback')
            ytcfg = ie.extract_ytcfg('', html)

        headers = ie.generate_api_headers(ytcfg=ytcfg)
        headers = {k: str(v) for k, v in headers.items()}
        headers['Content-Type'] = 'application/json'

        session = requests.Session()
        for cookie in ydl.cookiejar:
            session.cookies.set(cookie.name, cookie.value, domain=cookie.domain, path=cookie.path)

        _cached_session = session
        _cached_ytcfg = ytcfg
        _cached_headers = headers
        _session_expiry = now + 1800 # 30 min cache

        logger.info(f"InnerTube session ready. Logged in: {ytcfg.get('LOGGED_IN')}, AuthUser: {ytcfg.get('SESSION_INDEX')}")
        return _cached_session, _cached_ytcfg, _cached_headers


def search_video_id(artist: str, title: str, session: requests.Session, ytcfg: Dict[str, Any], headers: Dict[str, str]) -> Optional[str]:
    """
    Finds a YouTube video ID for a given artist and track title.
    Checks PostgreSQL cache, online playlist tracks table, and InnerTube search.
    """
    clean_artist = (artist or "").strip()
    clean_title = (title or "").strip()
    if not clean_title:
        return None

    query_str = f"{clean_artist} - {clean_title}".strip(" -").lower()

    # 1. Check youtube_search_cache table
    try:
        row = query_one(
            "SELECT video_id FROM cratedigging.youtube_search_cache WHERE search_query = %s LIMIT 1;",
            (query_str,), as_dict=True
        )
        if row and row.get("video_id"):
            return row["video_id"]
    except Exception:
        pass

    # 2. Check if already in cratedigging.online_playlist_tracks
    try:
        row = query_one("""
            SELECT video_id FROM cratedigging.online_playlist_tracks 
            WHERE lower(title) = lower(%s) OR (lower(title) LIKE %s AND lower(uploader) LIKE %s)
            LIMIT 1;
        """, (clean_title, f"%{clean_title}%", f"%{clean_artist}%"), as_dict=True)
        if row and row.get("video_id"):
            vid = row["video_id"]
            _cache_search(query_str, vid, f"{clean_artist} - {clean_title}")
            return vid
    except Exception:
        pass

    # 3. InnerTube Search API
    try:
        api_key = ytcfg.get("INNERTUBE_API_KEY")
        search_url = f"https://www.youtube.com/youtubei/v1/search?key={api_key}&prettyPrint=false"
        payload = {
            "context": ytcfg.get("INNERTUBE_CONTEXT"),
            "query": f"{clean_artist} {clean_title}"
        }
        res = session.post(search_url, headers=headers, json=payload, timeout=10)
        if res.status_code == 200:
            vids = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', res.text)
            if vids:
                chosen_vid = vids[0]
                _cache_search(query_str, chosen_vid, f"{clean_artist} - {clean_title}")
                return chosen_vid
    except Exception as e:
        logger.warning(f"InnerTube search failed for '{query_str}': {e}")

    return None


def _cache_search(query_str: str, video_id: str, title: str):
    """Saves a resolved search query to cratedigging.youtube_search_cache."""
    try:
        execute_query("""
            INSERT INTO cratedigging.youtube_search_cache (search_query, video_id, video_title)
            VALUES (%s, %s, %s)
            ON CONFLICT (search_query) DO UPDATE SET video_id = EXCLUDED.video_id;
        """, (query_str, video_id, title))
    except Exception:
        pass


def get_crate_tracks(crate_id_or_name: str) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Loads all tracks associated with a given crate (genre crate, physical shelf, or digital).
    Returns (genre_or_crate_name, track_list).
    """
    clean_id = (crate_id_or_name or "").strip()

    # 1. Check if it's a genre crate in GENRE PLAYLISTS dir
    cand_json = os.path.join(GENRE_PLAYLISTS_DIR, f"{clean_id}.json")
    if not os.path.exists(cand_json) and not clean_id.startswith("genre-"):
        cand_json = os.path.join(GENRE_PLAYLISTS_DIR, f"genre-{clean_id.lower().replace('/', '-').replace(' ', '-')}.json")

    if os.path.exists(cand_json):
        try:
            with open(cand_json, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("genre_name", clean_id), data.get("tracks", [])
        except Exception as e:
            logger.warning(f"Error reading crate json {cand_json}: {e}")

    # 2. Check cratedigging.genre_playlists DB
    row = query_one("""
        SELECT genre_name, playlist_json_path 
        FROM cratedigging.genre_playlists 
        WHERE id = %s OR lower(genre_name) = lower(%s) 
        LIMIT 1;
    """, (clean_id, clean_id), as_dict=True)

    if row and row.get("playlist_json_path") and os.path.exists(row["playlist_json_path"]):
        try:
            with open(row["playlist_json_path"], "r", encoding="utf-8") as f:
                data = json.load(f)
                return row["genre_name"], data.get("tracks", [])
        except Exception:
            pass

    # 3. Check if it's an online playlist (op_*)
    op_row = query_one("""
        SELECT id, title FROM cratedigging.online_playlists
        WHERE id = %s OR lower(title) = lower(%s) LIMIT 1;
    """, (clean_id, clean_id), as_dict=True)
    if op_row:
        tracks = query_all("""
            SELECT video_id, title, uploader as artist, duration_seconds as duration, stream_url
            FROM cratedigging.online_playlist_tracks
            WHERE playlist_id = %s;
        """, (op_row["id"],), as_dict=True)
        return op_row["title"], tracks

    return clean_id, []


def push_crate_to_youtube(
    crate_id_or_name: str,
    custom_name: Optional[str] = None,
    max_tracks: int = 100,
    privacy: str = "PRIVATE"
) -> Dict[str, Any]:
    """
    Pushes a crate playlist to YouTube / Google Music under the name:
    CRATE.<PLAYLISTNAME> (e.g., CRATE.ROCK, CRATE.BLUES, CRATE.JAZZ).
    
    If playlist already exists, appends new tracks.
    Returns details on created/updated playlist.
    """
    session, ytcfg, headers = get_authenticated_innertube()
    api_key = ytcfg.get("INNERTUBE_API_KEY")

    crate_name, raw_tracks = get_crate_tracks(crate_id_or_name)
    if not raw_tracks:
        raise ValueError(f"No tracks found for crate '{crate_id_or_name}'")

    # Format destination title: CRATE.<PLAYLISTNAME>
    display_title = custom_name or crate_name
    # Strip any existing prefix if present to standardize
    if display_title.upper().startswith("CRATE."):
        clean_name = display_title[6:]
    else:
        clean_name = display_title
    
    # Capitalize / clean format: e.g. CRATE.Rock or CRATE.ROCK
    playlist_title = f"CRATE.{clean_name.strip()}"
    playlist_desc = (
        f"Auto-generated crate playlist from CrateDigging.Like.audio. "
        f"Synchronized with master lossless files, local archives, and YouTube Music streams. "
        f"Genre: {crate_name}. Total archive records: {len(raw_tracks)}."
    )

    logger.info(f"Target YouTube playlist: '{playlist_title}' ({len(raw_tracks)} candidates, cap={max_tracks})")

    # Collect video IDs
    video_ids = []
    seen_vids = set()

    for t in raw_tracks[:max_tracks * 2]:
        vid = t.get("video_id")
        if not vid and t.get("stream_url"):
            # Check for video_id in stream_url
            m = re.search(r"[?&]video_id=([a-zA-Z0-9_-]{11})", t["stream_url"])
            if m:
                vid = m.group(1)

        if not vid:
            # Resolve via search
            artist = t.get("artist") or ""
            title = t.get("title") or ""
            vid = search_video_id(artist, title, session, ytcfg, headers)

        if vid and vid not in seen_vids:
            seen_vids.add(vid)
            video_ids.append(vid)

        if len(video_ids) >= max_tracks:
            break

    if not video_ids:
        raise ValueError(f"Could not resolve any valid YouTube video IDs for crate '{crate_name}'")

    logger.info(f"Resolved {len(video_ids)} video IDs for '{playlist_title}'. Creating / updating on YouTube...")

    # Check if we already created this playlist previously in DB
    existing_pl_row = query_one("""
        SELECT youtube_playlist_id FROM cratedigging.genre_playlists
        WHERE id = %s OR lower(genre_name) = lower(%s) LIMIT 1;
    """, (crate_id_or_name, crate_name), as_dict=True)

    target_playlist_id = existing_pl_row.get("youtube_playlist_id") if existing_pl_row else None

    if not target_playlist_id:
        # Create new playlist with initial batch (up to 50 videoIds)
        create_url = f"https://www.youtube.com/youtubei/v1/playlist/create?key={api_key}&prettyPrint=false"
        initial_batch = video_ids[:50]
        remaining_vids = video_ids[50:]

        create_payload = {
            "context": ytcfg.get("INNERTUBE_CONTEXT"),
            "title": playlist_title,
            "description": playlist_desc,
            "privacyStatus": privacy, # PRIVATE, UNLISTED, PUBLIC
            "videoIds": initial_batch
        }

        r = session.post(create_url, headers=headers, json=create_payload, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"Failed to create playlist on YouTube: HTTP {r.status_code} - {r.text[:200]}")

        res_json = r.json()
        target_playlist_id = res_json.get("playlistId")
        if not target_playlist_id:
            raise RuntimeError(f"InnerTube returned no playlistId: {res_json}")

        logger.info(f"Successfully created YouTube playlist '{playlist_title}' (ID: {target_playlist_id}) with {len(initial_batch)} tracks.")
    else:
        logger.info(f"Found existing YouTube playlist ID: {target_playlist_id}. Appending tracks...")
        remaining_vids = video_ids

    # Append any remaining tracks in chunks of 50
    if remaining_vids:
        edit_url = f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={api_key}&prettyPrint=false"
        for i in range(0, len(remaining_vids), 50):
            chunk = remaining_vids[i:i + 50]
            actions = [{"action": "ACTION_ADD_VIDEO", "addedVideoId": v} for v in chunk]
            edit_payload = {
                "context": ytcfg.get("INNERTUBE_CONTEXT"),
                "playlistId": target_playlist_id,
                "actions": actions
            }
            try:
                res_edit = session.post(edit_url, headers=headers, json=edit_payload, timeout=20).json()
                logger.info(f"Appended chunk of {len(chunk)} tracks: {res_edit.get('status')}")
            except Exception as e:
                logger.warning(f"Error appending chunk to playlist {target_playlist_id}: {e}")

    # Generate public URLs
    yt_web_url = f"https://www.youtube.com/playlist?list={target_playlist_id}"
    yt_music_url = f"https://music.youtube.com/playlist?list={target_playlist_id}"

    # Record in cratedigging.genre_playlists
    try:
        execute_query("""
            UPDATE cratedigging.genre_playlists
            SET youtube_playlist_id = %s,
                youtube_playlist_url = %s,
                youtube_pushed_at = NOW()
            WHERE id = %s OR lower(genre_name) = lower(%s);
        """, (target_playlist_id, yt_music_url, crate_id_or_name, crate_name))
    except Exception as e:
        logger.warning(f"Error updating genre_playlists in PostgreSQL: {e}")

    # Record in cratedigging.online_playlists so it displays across online crate views
    try:
        execute_query("""
            INSERT INTO cratedigging.online_playlists (id, title, url, channel, total_items, is_crate_derived, updated_at)
            VALUES (%s, %s, %s, %s, %s, TRUE, NOW())
            ON CONFLICT (id) DO UPDATE SET
                title = EXCLUDED.title,
                url = EXCLUDED.url,
                total_items = EXCLUDED.total_items,
                is_crate_derived = TRUE,
                updated_at = NOW();
        """, (target_playlist_id, playlist_title, yt_music_url, "Google / YouTube Music", len(video_ids)))
    except Exception as e:
        logger.warning(f"Error updating online_playlists in PostgreSQL: {e}")

    return {
        "success": True,
        "playlist_id": target_playlist_id,
        "playlist_title": playlist_title,
        "genre_name": crate_name,
        "tracks_synced": len(video_ids),
        "youtube_url": yt_web_url,
        "music_url": yt_music_url,
        "privacy": privacy
    }


def start_push_all_crates_background(max_tracks_per_crate: int = 50, privacy: str = "PRIVATE") -> bool:
    """
    Launches a background worker pushing every genre crate to YouTube as CRATE.<GENRE>.
    Updates PUSH_STATUS live.
    """
    global PUSH_STATUS
    if PUSH_STATUS.get("running"):
        return False

    def _worker():
        global PUSH_STATUS
        PUSH_STATUS["running"] = True
        PUSH_STATUS["error"] = None
        PUSH_STATUS["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        PUSH_STATUS["synced_playlists"] = []

        try:
            # Query all available genre playlists
            crates = query_all("""
                SELECT id, genre_name, total_tracks 
                FROM cratedigging.genre_playlists 
                ORDER BY total_tracks DESC, genre_name ASC;
            """, as_dict=True)

            if not crates:
                crates = [
                    {"id": "genre-rock", "genre_name": "Rock"},
                    {"id": "genre-blues", "genre_name": "Blues"},
                    {"id": "genre-jazz", "genre_name": "Jazz"},
                    {"id": "genre-ambient", "genre_name": "Ambient"},
                    {"id": "genre-electronic", "genre_name": "Electronic"},
                    {"id": "genre-classical", "genre_name": "Classical"},
                    {"id": "genre-soundtrack", "genre_name": "Soundtrack"},
                    {"id": "genre-soul-r-b", "genre_name": "Soul/R&B"},
                    {"id": "genre-pop", "genre_name": "Pop"},
                    {"id": "genre-hip-hop", "genre_name": "Hip-Hop"}
                ]

            PUSH_STATUS["total_crates"] = len(crates)
            PUSH_STATUS["completed_crates"] = 0
            PUSH_STATUS["successful_crates"] = 0
            PUSH_STATUS["failed_crates"] = 0

            for idx, c in enumerate(crates):
                c_id = c["id"]
                c_name = c["genre_name"]
                PUSH_STATUS["current_crate"] = c_name
                PUSH_STATUS["current_playlist_title"] = f"CRATE.{c_name.upper()}"
                PUSH_STATUS["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")

                logger.info(f"[{idx+1}/{len(crates)}] Pushing crate '{c_name}' to YouTube...")
                try:
                    res = push_crate_to_youtube(
                        crate_id_or_name=c_id,
                        custom_name=f"CRATE.{c_name}",
                        max_tracks=max_tracks_per_crate,
                        privacy=privacy
                    )
                    PUSH_STATUS["synced_playlists"].append(res)
                    PUSH_STATUS["successful_crates"] += 1
                except Exception as e:
                    logger.error(f"Failed to push crate '{c_name}': {e}")
                    PUSH_STATUS["synced_playlists"].append({
                        "success": False,
                        "genre_name": c_name,
                        "error": str(e)
                    })
                    PUSH_STATUS["failed_crates"] += 1

                PUSH_STATUS["completed_crates"] = idx + 1
                PUSH_STATUS["progress_percent"] = round(((idx + 1) / len(crates)) * 100, 1)
                time.sleep(1) # Graceful pacing

            logger.info("Batch push of all genre crates to YouTube completed successfully.")

        except Exception as e:
            logger.error(f"Fatal error in batch crate push worker: {e}")
            PUSH_STATUS["error"] = str(e)
        finally:
            PUSH_STATUS["running"] = False
            PUSH_STATUS["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")

    t = threading.Thread(target=_worker, daemon=True, name="YouTubeCratePusher")
    t.start()
    return True
