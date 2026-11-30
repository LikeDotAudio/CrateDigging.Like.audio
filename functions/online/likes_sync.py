"""
👍 → ❤ Liked Music: every song in the Thumbs Up bin is liked on YouTube Music, one like per song
(that is what puts it in https://music.youtube.com/playlist?list=LM). The bin is the master and keeps growing
locally; songs are only ever added to Liked Music, never removed from it.

  push(artist, title, stream_url)   queue one song (the thumbs-up button does this)
  sync()                            queue every song in the bin that isn't liked yet
  status()

One like at a time through the playlist submitter's gentle YouTube gate; the video is the song's own when known
(stream link / search cache / stored playlists), otherwise one YouTube search. Done likes are noted in
data/databases/likes.db so a song is never liked twice.
"""
import os
import queue
import re
import sqlite3
import threading
import time

from flask import Blueprint, jsonify

import config

bp = Blueprint("likes_sync", __name__)
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "likes.db")
_q = queue.Queue()
_queued = set()
_lock = threading.Lock()
_st = {"running": False, "liked": 0, "failed": 0, "current": "", "last_error": ""}


def _db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS liked (artist TEXT, title TEXT, video_id TEXT, status TEXT, error TEXT, at REAL,
                 PRIMARY KEY (artist, title))""")
    return c


def _key(a, t):
    return ((a or "").strip().lower(), (t or "").strip().lower())


def liked_map():
    with _db() as c:
        return {_key(r["artist"], r["title"]): dict(r) for r in c.execute("SELECT * FROM liked")}


def _video_for(artist, title, stream_url, session, ytcfg, headers):
    m = re.search(r"[?&]video_id=([\w-]{11})", stream_url or "")
    if m:
        return m.group(1)
    from functions.online import crate_builder as cb
    vid = cb._local_vid(artist, title)
    if vid:
        return vid
    from functions.online import youtube_crate_pusher as yp
    cb._gate()
    return yp.search_video_id(artist, title, session, ytcfg, headers)


def _worker():
    from functions.online import youtube_crate_pusher as yp
    from functions.online import crate_builder as cb
    from functions.enrichment import download_cart as cart
    while True:
        artist, title, stream_url = _q.get()
        _st["current"] = f"{artist} — {title}"
        try:
            if cart.paused():                              # YouTube is rate-limiting us: wait, then carry on
                time.sleep(max(30, cart._pause["until"] - time.time()))
            session, ytcfg, headers = yp.get_authenticated_innertube()
            vid = _video_for(artist, title, stream_url, session, ytcfg, headers)
            if not vid:
                raise RuntimeError("no YouTube video found for this song")
            cb._gate()
            r = session.post(f"https://www.youtube.com/youtubei/v1/like/like?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false",
                             headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "target": {"videoId": vid}})
            if r.status_code == 429:
                cart.pause_for_rate_limit("YouTube rate limit while liking a song")
                raise RuntimeError("YouTube rate limit — will try again")
            if r.status_code != 200:
                raise RuntimeError(f"like failed: HTTP {r.status_code}")
            with _db() as c:
                c.execute("INSERT OR REPLACE INTO liked VALUES (?,?,?,?,?,?)", (artist, title, vid, "liked", None, time.time()))
            _st["liked"] += 1
        except Exception as e:
            _st["failed"] += 1
            _st["last_error"] = f"{artist} — {title}: {e}"
            with _db() as c:
                c.execute("INSERT OR REPLACE INTO liked VALUES (?,?,?,?,?,?)", (artist, title, None, "error", str(e)[:200], time.time()))
            if "rate limit" in str(e):
                _q.put((artist, title, stream_url))        # back of the line, after the pause
        finally:
            with _lock:
                _queued.discard(_key(artist, title))
            _st["current"] = ""


def _ensure_worker():
    with _lock:
        if not _st["running"]:
            _st["running"] = True
            threading.Thread(target=_worker, daemon=True, name="LikedMusicSync").start()


def push(artist, title, stream_url=""):
    """Queue one song to be liked on YouTube Music (no-op when it already is)."""
    k = _key(artist, title)
    if not k[1]:
        return False
    with _db() as c:
        row = c.execute("SELECT status FROM liked WHERE lower(artist) = ? AND lower(title) = ?", k).fetchone()
    if row and row["status"] == "liked":
        return False
    with _lock:
        if k in _queued:
            return False
        _queued.add(k)
    _q.put((artist, title, stream_url))
    _ensure_worker()
    return True


def sync():
    """Every song in the Thumbs Up bin that isn't liked yet → the queue."""
    from functions.db_pg import query_all
    rows = query_all("SELECT artist, title, stream_url FROM cratedigging.user_ratings WHERE rating = 1 ORDER BY updated_at", (), as_dict=True)
    return sum(1 for r in rows if push(r["artist"], r["title"], r.get("stream_url") or ""))


def status():
    return dict(_st, waiting=_q.qsize())


@bp.route("/api/likes/sync", methods=["POST"])
def api_sync():
    return jsonify({"queued": sync(), "status": status()})


@bp.route("/api/likes/status")
def api_status():
    m = liked_map()
    return jsonify({"status": status(), "liked": [{"artist": v["artist"], "title": v["title"], "status": v["status"], "error": v["error"]} for v in m.values()]})
