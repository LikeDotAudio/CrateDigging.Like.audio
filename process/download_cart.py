"""
Download Cart (Enrichment): songs that need a playable file.

A song lands in the cart when you add it (🛒 buttons), or automatically when the player
had to download it because the online copy was missing or junk. "Checking out" runs in
parallel (CHECKOUT_WORKERS at a time). For each song it:
  1. looks for a copy you already have (library master CSV with an existing local file)
  2. otherwise downloads the best-matching version (duration-matched YouTube search) as MP3
  3. adds the new file to the library (master CSV row + cratedigging.local_files)
"Replace" does the same for a song that already has a (bad) file: the new MP3 goes next to
the old file and the old one is moved to Download Cart/_replaced/ (nothing is deleted).
"""
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, jsonify, request

import config

bp = Blueprint("download_cart", __name__)

CART_DIR = os.path.join(config.ONLINE_DOWNLOADS_DIR, "Download Cart")
REPLACED_DIR = os.path.join(CART_DIR, "_replaced")
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "download_cart.db")
# The master CSV is a symlink into data/archives; always write the real file so the link survives
MASTER_CSV = os.path.realpath(os.path.join(config.PROJECT_ROOT, "all_songs_master_library.csv"))
# every CSV read/write goes through the in-memory key index (B-12); its lock is the one CSV lock
from process import master_index# noqa: E402
CHECKOUT_WORKERS = 3
MUSIC_ROOT = "/home/anthony/Music"
SEARCH_ROOTS = [
    config.MUSIC_LIBRARY_DIR,
    config.ITUNES_DIR,
    "/media/anthony/ANTON_2TB/AudioArchive",
    config.ONLINE_DOWNLOADS_DIR,
]

_find_pool = ThreadPoolExecutor(max_workers=CHECKOUT_WORKERS, thread_name_prefix="cart-find")
_link_pool = ThreadPoolExecutor(max_workers=CHECKOUT_WORKERS, thread_name_prefix="cart-link")
_dl_pool = ThreadPoolExecutor(max_workers=CHECKOUT_WORKERS, thread_name_prefix="cart-dl")
_inflight = set()
_inflight_lock = threading.Lock()
_csv_lock = master_index.LOCK          # shared with Library Sync's repoint


# ---------------------------------------------------------------- storage
_schema_ready = False


class _Conn(sqlite3.Connection):
    """`with _db() as c:` commits (or rolls back) and then closes the connection, instead of leaking it."""
    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def _db():
    """Cart database. WAL mode lets the 9 pipeline workers write while the page reads; the schema is set up once."""
    global _schema_ready
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=60, factory=_Conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 60000")
    if _schema_ready:
        return conn
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cart (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE,
            artist TEXT, title TEXT, album TEXT,
            reason TEXT,
            action TEXT DEFAULT 'download',      -- download | replace
            existing_path TEXT,
            video_id TEXT, duration REAL,
            status TEXT DEFAULT 'queued',        -- queued | checking | downloading | done | have | error
            result_path TEXT, error TEXT,
            in_library INTEGER DEFAULT 0,
            created_at REAL, updated_at REAL
        )""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cart)")}
    for col, ddl in (("kind", "TEXT DEFAULT 'song'"),   # song | cbc (radio playlog id) | yt_track (YouTube video id)
                     ("ref", "TEXT"), ("group_name", "TEXT"), ("stacked", "INTEGER DEFAULT 0"),
                     ("submitted", "INTEGER DEFAULT 0"),    # 1 = checkout was started (survives a restart)
                     ("song_key", "TEXT"),                  # artist::title — one cart row per song
                     ("refs", "TEXT")):                     # other radio plays (playlog ids) folded into this row
        if col not in cols:
            conn.execute(f"ALTER TABLE cart ADD COLUMN {col} {ddl}")
    conn.commit()
    _schema_ready = True
    return conn


def _key(artist, title):
    n = lambda s: re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (s or "").lower())).strip()
    return f"{n(artist)}::{n(title)}"


def _update(item_id, **fields):
    fields["updated_at"] = time.time()
    if fields.get("status") in ("done", "have", "error"):
        fields["submitted"] = 0
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _db() as c:
        c.execute(f"UPDATE cart SET {cols} WHERE id = ?", (*fields.values(), item_id))


def add_item(artist, title, album="", reason="", existing_path="", video_id="", duration=None,
             action=None, status="queued", result_path=None, in_library=0, kind="song", ref=None, group_name=None):
    """Add (or refresh) a song in the cart. Returns its row as a dict."""
    if not (artist or title or ref):
        raise ValueError("artist or title required")
    action = action or ("replace" if existing_path else "download")
    now = time.time()
    k = f"{kind}:{ref}" if kind != "song" and ref else _key(artist, title)
    sk = _key(artist, title)
    with _db() as c:
        row = c.execute("SELECT * FROM cart WHERE key = ?", (k,)).fetchone()
        if not row and (artist or title):
            # the queue rejects a second copy of a song: the extra play is folded into the existing row
            twin = c.execute("SELECT * FROM cart WHERE song_key = ? ORDER BY id LIMIT 1", (sk,)).fetchone()
            if twin:
                if kind == "cbc" and ref:
                    refs = set(json.loads(twin["refs"] or "[]")) | {str(ref)}
                    c.execute("UPDATE cart SET refs = ? WHERE id = ?", (json.dumps(sorted(refs)), twin["id"]))
                    if twin["status"] in ("done", "have") and twin["result_path"]:
                        _mark_playlogs_downloaded([ref], twin["result_path"])
                out = dict(c.execute("SELECT * FROM cart WHERE id = ?", (twin["id"],)).fetchone())
                out["duplicate"] = True
                return out
        if row:
            # re-queue finished/failed rows only when asked again for a new action
            upd = {"reason": reason or row["reason"], "updated_at": now}
            if existing_path:
                upd["existing_path"] = existing_path
            if action != row["action"] or row["status"] == "error":
                upd.update(action=action, status=status, error=None)
            if status in ("done", "have"):
                upd.update(status=status, result_path=result_path, in_library=in_library)
            c.execute(f"UPDATE cart SET {', '.join(f'{x} = ?' for x in upd)} WHERE id = ?", (*upd.values(), row["id"]))
            return dict(c.execute("SELECT * FROM cart WHERE id = ?", (row["id"],)).fetchone())
        c.execute("""INSERT INTO cart (key, artist, title, album, reason, action, existing_path, video_id, duration,
                                       status, result_path, in_library, created_at, updated_at, kind, ref, group_name, song_key)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (k, artist, title, album or "", reason, action, existing_path or "", video_id or "", duration,
                   status, result_path, in_library, now, now, kind, ref, group_name, sk))
        return dict(c.execute("SELECT * FROM cart WHERE key = ?", (k,)).fetchone())


def _mark_playlogs_downloaded(refs, path):
    """Radio plays folded into one cart row all point at its file."""
    refs = [int(r) for r in refs if str(r).isdigit()]
    if not refs or not path:
        return
    try:
        from storage.db_pg import execute_query
        execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Downloaded', local_path = %s WHERE id = ANY(%s);", (path, refs))
    except Exception as e:
        print(f"download_cart: could not mark folded plays: {e}")


def merge_duplicates():
    """One-time tidy: fold rows of the same song into one (keeps the most finished row; skips songs in progress)."""
    rank = {"done": 0, "have": 1, "downloading": 2, "linking": 3, "checking": 4, "queued": 5, "error": 6}
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM cart")]
        for r in rows:
            if not r.get("song_key"):
                r["song_key"] = _key(r["artist"], r["title"])
                c.execute("UPDATE cart SET song_key = ? WHERE id = ?", (r["song_key"], r["id"]))
        groups = {}
        for r in rows:
            groups.setdefault(r["song_key"], []).append(r)
        removed = 0
        for k, g in groups.items():
            if len(g) < 2:
                continue
            g.sort(key=lambda r: (rank.get(r["status"], 9), r["id"]))
            keep, rest = g[0], g[1:]
            refs = set(json.loads(keep.get("refs") or "[]"))
            drop = []
            for r in rest:
                if r["status"] in ("checking", "linking", "downloading"):
                    continue                     # leave anything in progress alone
                if r.get("kind") == "cbc" and r.get("ref"):
                    refs.add(str(r["ref"]))
                refs |= set(json.loads(r.get("refs") or "[]"))
                drop.append(r["id"])
            if drop:
                c.execute("UPDATE cart SET refs = ? WHERE id = ?", (json.dumps(sorted(refs)), keep["id"]))
                c.execute(f"DELETE FROM cart WHERE id IN ({','.join('?' * len(drop))})", drop)
                removed += len(drop)
                if keep["status"] in ("done", "have") and keep.get("result_path"):
                    _mark_playlogs_downloaded(refs, keep["result_path"])
        c.execute("CREATE INDEX IF NOT EXISTS cart_song_key ON cart(song_key)")
    return removed


# ---------------------------------------------------------------- library
def _resolve(path):
    if not path:
        return None
    if os.path.isabs(path) and os.path.exists(path):
        return path
    for root in SEARCH_ROOTS:
        cand = os.path.join(root, path)
        if os.path.exists(cand):
            return cand
    return None


def find_existing_copy(artist, title):
    """A local file you already have for this song (from the library master CSV), or None."""
    try:
        for hp in master_index.lookup(artist, title):      # in-memory index, reloaded only when the CSV changes
            p = _resolve(hp or "")
            if p:
                return p
    except Exception:
        pass
    return None


def add_to_library(path, artist, title, album="", category="Music", replaces=None):
    """Register a downloaded file in the library: master CSV row (or path swap) + local_files."""
    size_mb = round(os.path.getsize(path) / 1048576, 2) if os.path.exists(path) else 0
    backup = ".bak-before-download-cart"
    with _csv_lock:
        if master_index.has_hdd_path(path):
            return False  # already listed
        swapped = bool(replaces) and master_index.swap_path(replaces, path, size_mb=size_mb, resolve=_resolve,
                                                             backup_suffix=backup) > 0
        if not swapped:
            master_index.add_row({
                "Song Title": title, "Artist": artist, "Album": album or "Singles", "Status": "HDD Only",
                "GDrive Copies": "0", "HDD Copies": "1", "Category": category, "HDD Path": path,
                "GDrive Size (MB)": "0.0", "HDD Size (MB)": str(size_mb), "is_duplicate": "False",
                "staged_for_gdrive_upload": "False", "has_lyrics": "False",
            }, backup_suffix=backup)
    try:  # lets the lyrics teleprompter find the local file too
        from storage.db_pg import get_db_cursor
        with get_db_cursor() as cur:
            cur.execute("""INSERT INTO cratedigging.local_files (song_title, artist_name, album_name, status, hdd_path, format, hdd_size_mb)
                           SELECT %s, %s, %s, 'HDD Only', %s, 'mp3', %s
                           WHERE NOT EXISTS (SELECT 1 FROM cratedigging.local_files WHERE hdd_path = %s)""",
                        (title, artist, album or "Singles", path, size_mb, path))
    except Exception as e:
        print(f"download_cart: local_files insert skipped: {e}")
    return True


# ---------------------------------------------------------------- download
def _safe(x):
    return "".join(c for c in (x or "") if c.isalnum() or c in " ._-&()',").strip()[:120]


def target_path(artist, title):
    a = _safe(artist) or "Unknown Artist"
    return os.path.join(CART_DIR, a, f"{a} - {_safe(title) or 'Untitled'}.mp3")


def download_mp3(artist, title, video_id=None, duration=None, target=None):
    """Download the best-matching version as MP3. Returns (path, error)."""
    from ingest.radio import cbc_playlogs
    from ingest.youtube.playlist_downloader import get_ytdlp_cmd
    target = target or target_path(artist, title)
    if os.path.exists(target):
        return target, None
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if not video_id:
        try:
            video_id = cbc_playlogs.search_youtube_video_id(artist, title, duration)
        except Exception:
            video_id = None
    if not video_id:                                       # no YouTube result is really this song: don't guess
        return None, "No YouTube video matches this song (title / artist / length) — not downloaded"
    source = f"https://www.youtube.com/watch?v={video_id}"
    cmd = get_ytdlp_cmd() + YT_SLOW + ["--extract-audio", "--audio-format", "mp3", "--audio-quality", "0",
                             "--add-metadata", "--embed-thumbnail", "--no-playlist",
                             "-o", target[:-4] + ".%(ext)s", source]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except Exception as e:
        return None, str(e)
    if os.path.exists(target):
        try:                                               # a clip, an intro or a compilation isn't the song
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=title,artist", "-of", "json", target],
                                 capture_output=True, text=True, timeout=30).stdout
            fmt = json.loads(out or "{}").get("format", {})
            dur = float(fmt.get("duration") or 0)
            from ingest.radio.cbc_playlogs import video_match_score
            tags = fmt.get("tags") or {}
            ok = video_match_score({"title": tags.get("title", ""), "uploader": tags.get("artist", ""), "duration": dur}, artist, title) >= 0.5
            if dur and (dur < 45 or not ok):
                os.remove(target)
                return None, f"The download wasn't this song ({tags.get('title', '?')!r}, {int(dur)} s) — removed"
        except Exception:
            pass
        return target, None
    err = next((l for l in (p.stderr or "").splitlines() if "ERROR" in l), (p.stderr or "download failed")[-300:])
    return None, err


# ---- Three-stage pipeline, 3 slots each (up to 9 songs moving at once):
#   1. find      — do we already have it? (library copy, or the same song already downloaded in the cart)
#   2. link      — find / verify a working YouTube link (dead playlist videos get a replacement by search)
#   3. download  — fetch the MP3, add it to the library
# ---- YouTube rate limit: pause the whole cart instead of failing songs
RATE_LIMIT_RE = re.compile(r"rate-limit|rate limit|try again later|Too Many Requests|HTTP Error 429|Sign in to confirm", re.I)
_pause = {"until": 0.0, "reason": ""}
YT_SLOW = ["--sleep-requests", "1.5", "--sleep-interval", "3", "--max-sleep-interval", "8"]   # yt-dlp's advice


PAUSE_FILE = os.path.join(config.PROJECT_ROOT, "data", "databases", "download_cart_pause.json")
try:                                   # a pause survives server restarts
    import json as _json
    _pause.update(_json.load(open(PAUSE_FILE)))
except Exception:
    pass


def _save_pause():
    try:
        import json as _json
        with open(PAUSE_FILE, "w") as fh:
            _json.dump(_pause, fh)
    except Exception:
        pass


def paused():
    return time.time() < _pause["until"]


def pause_for_rate_limit(msg="", minutes=65):
    _pause.update(until=max(_pause["until"], time.time() + minutes * 60), reason=(msg or "YouTube rate limit")[:200])
    _save_pause()
    print(f"download_cart: YouTube rate limit — pausing until {time.strftime('%H:%M', time.localtime(_pause['until']))}")


# ---- Pace: every YouTube request (search or download) goes through one gate, one at a time, with gaps and an hourly cap
PACES = {
    "gentle": {"gap": (20, 60), "hourly": 40, "label": "Gentle — 1 at a time, 20–60 s apart, ≤40 requests/hour"},
    "normal": {"gap": (3, 8), "hourly": 240, "label": "Normal — 1 at a time, 3–8 s apart, ≤240 requests/hour"},
}
PACE_FILE = os.path.join(config.PROJECT_ROOT, "data", "databases", "download_cart_pace.txt")
try:
    _pace_name = open(PACE_FILE).read().strip() or "gentle"
except Exception:
    _pace_name = "gentle"
if _pace_name not in PACES:
    _pace_name = "gentle"
_gate_lock = threading.Lock()
_gate = {"next_at": 0.0, "recent": []}


def _yt_gate():
    """Wait for our turn to talk to YouTube. Returns False if the cart got paused while waiting."""
    import random
    while True:
        if paused():
            return False
        with _gate_lock:
            now = time.time()
            pace = PACES[_pace_name]
            _gate["recent"] = [t for t in _gate["recent"] if now - t < 3600]
            if len(_gate["recent"]) >= pace["hourly"]:
                wait = 3600 - (now - _gate["recent"][0]) + 1
            else:
                wait = _gate["next_at"] - now
                if wait <= 0:
                    _gate["recent"].append(now)
                    _gate["next_at"] = now + random.uniform(*pace["gap"])
                    return True
        time.sleep(max(1, min(wait, 20)))


def _defer(item_id, stage_fn, pool):
    """Put a song back in line (not failed) and retry it when the pause ends."""
    _update(item_id, status="queued", error=f"Waiting: YouTube rate limit, resumes {time.strftime('%H:%M', time.localtime(_pause['until']))}")
    delay = max(5, _pause["until"] - time.time() + 5)
    threading.Timer(delay, lambda: pool.submit(stage_fn, item_id)).start()


def _is_rate_limited(text):
    return bool(text and RATE_LIMIT_RE.search(text))


def _load(item_id):
    with _db() as c:
        r = c.execute("SELECT * FROM cart WHERE id = ?", (item_id,)).fetchone()
    return dict(r) if r else None


# One song at a time: rows of the same song (e.g. many weekly Top 20 plays) wait for the first one, then reuse its file
_song_busy = {}            # song key -> item id holding it
_item_song = {}            # item id -> song key


def _song_key(it):
    return _key(it.get("artist"), it.get("title"))


def _release(item_id):
    with _inflight_lock:
        _inflight.discard(item_id)
        k = _item_song.pop(item_id, None)
        if k and _song_busy.get(k) == item_id:
            _song_busy.pop(k, None)


def _stage_find(item_id):
    try:
        if paused():
            return _defer(item_id, _stage_find, _find_pool)
        it = _load(item_id)
        if not it:
            return _release(item_id)
        k = _song_key(it)
        with _inflight_lock:
            holder = _song_busy.get(k)
            if holder and holder != item_id:
                busy = True
            else:
                busy = False
                _song_busy[k] = item_id
                _item_song[item_id] = k
        if busy:   # the same song is already on its way: wait, then this row reuses that file
            _update(item_id, status="queued")
            threading.Timer(10, lambda: _find_pool.submit(_stage_find, item_id)).start()
            return
        if it["action"] != "replace":
            _update(item_id, status="checking", error=None)
            with _db() as c:
                twin = c.execute("""SELECT result_path FROM cart WHERE id != ? AND status IN ('done', 'have') AND result_path IS NOT NULL
                                    AND lower(artist) = lower(?) AND lower(title) = lower(?) LIMIT 1""",
                                 (item_id, it["artist"], it["title"])).fetchone()
            have = twin["result_path"] if twin and twin["result_path"] and os.path.exists(twin["result_path"]) else None
            if not have and (it.get("kind") or "song") == "song":
                have = find_existing_copy(it["artist"], it["title"])
            if have:
                if it.get("kind") == "cbc":
                    try:
                        from storage.db_pg import execute_query
                        execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Downloaded', local_path = %s WHERE id = %s;",
                                      (have, int(it["ref"])))
                    except Exception:
                        pass
                _update(item_id, status="have", result_path=have, in_library=1, error=None)
                _mark_playlogs_downloaded(json.loads(it.get("refs") or "[]"), have)
                return _release(item_id)
        _update(item_id, status="queued")          # waiting for a free "check link" slot
        _link_pool.submit(_stage_link, item_id)
    except Exception as e:
        _update(item_id, status="error", error=str(e)[:300])
        _release(item_id)


def _video_ok(vid):
    """Is this YouTube video still playable? (quick metadata probe, no download)"""
    from ingest.youtube.playlist_downloader import get_ytdlp_cmd
    try:
        p = subprocess.run(get_ytdlp_cmd() + YT_SLOW + ["--simulate", "--skip-download", "--no-playlist", "-q",
                                              f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True, timeout=45)
        if _is_rate_limited(p.stderr):
            pause_for_rate_limit(p.stderr.strip()[-200:])
        return p.returncode == 0, (p.stderr or "").strip()[-200:]
    except Exception as e:
        return False, str(e)


def _stage_link(item_id):
    try:
        if paused():
            return _defer(item_id, _stage_link, _link_pool)
        _update(item_id, status="linking")
        it = _load(item_id)
        from ingest.radio import cbc_playlogs
        kind = it.get("kind") or "song"
        vid, err = it.get("video_id") or "", None
        if kind == "yt_track":
            vid = it["ref"]          # no separate probe: the download finds out if the video is gone (saves a request)
        elif kind == "cbc":
            row = cbc_playlogs.query_one("SELECT video_id FROM cratedigging.cbc_playlogs WHERE id = %s;", (int(it["ref"]),), as_dict=True) or {}
            vid = row.get("video_id") or ""
            if not vid:
                if not _yt_gate():
                    return _defer(item_id, _stage_link, _link_pool)
                vid = cbc_playlogs.search_youtube_video_id(it["artist"], it["title"]) or ""
            if vid and not row.get("video_id"):
                cbc_playlogs.execute_query("UPDATE cratedigging.cbc_playlogs SET video_id = %s WHERE id = %s;", (vid, int(it["ref"])))
            # no id here is not fatal: the download stage falls back to a direct search
        else:
            if not vid:
                if not _yt_gate():
                    return _defer(item_id, _stage_link, _link_pool)
                vid = cbc_playlogs.search_youtube_video_id(it["artist"], it["title"], it.get("duration")) or ""
            # no id is fine here: the download falls back to a direct search
        if err and (paused() or _is_rate_limited(err)):
            pause_for_rate_limit(err)
            return _defer(item_id, _stage_link, _link_pool)
        if err:
            _update(item_id, status="error", error=err)
            _flag_source_error(it)
            return _release(item_id)
        _update(item_id, video_id=vid, status="queued", error=None)   # waiting for a free download slot
        _dl_pool.submit(_stage_download, item_id)
    except Exception as e:
        _update(item_id, status="error", error=str(e)[:300])
        _release(item_id)


def _stage_download(item_id):
    release = True
    try:
        if paused():
            release = False
            return _defer(item_id, _stage_download, _dl_pool)
        it = _load(item_id)
        artist, title, album = it["artist"], it["title"], it["album"]
        kind = it.get("kind") or "song"
        old = _resolve(it["existing_path"]) if it["action"] == "replace" else None
        _update(item_id, status="queued", error="Waiting for a quiet moment to download (gentle pace)")
        if not _yt_gate():
            release = False
            return _defer(item_id, _stage_download, _dl_pool)
        _update(item_id, status="downloading", error=None)
        if kind == "cbc" and not old and it.get("video_id"):
            path, err, category = _run_source_downloader(it)          # radio folder + playlog row, as before
        elif kind == "yt_track" and not old and it.get("video_id") == it.get("ref"):
            path, err, category = _run_source_downloader(it)          # playlist folder + sidecars, as before
        else:
            dest = None
            if old:  # new MP3 sits next to the old file, same name
                dest = os.path.splitext(old)[0] + ".mp3"
                if os.path.exists(dest) and os.path.samefile(dest, old):
                    dest = os.path.splitext(old)[0] + " (replacement).mp3"
            path, err = download_mp3(artist, title, it.get("video_id") or None, it.get("duration"), dest)
            category = "CBC Playlog" if kind == "cbc" else "Music"
            if path and kind == "cbc":
                try:
                    from storage.db_pg import execute_query
                    execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Downloaded', local_path = %s WHERE id = %s;",
                                  (path, int(it["ref"])))
                except Exception:
                    pass
        if not path and _is_rate_limited(err or ""):
            pause_for_rate_limit(err)
            release = False
            return _defer(item_id, _stage_download, _dl_pool)
        if not path and kind == "yt_track" and err and re.search(r"unavailable|not available|private|removed", err, re.I):
            # the playlist's video is gone: one search for another copy of the same song, at the gentle pace
            from ingest.radio import cbc_playlogs
            if _yt_gate():
                a2 = _clean_uploader(artist)
                vid2 = cbc_playlogs.search_youtube_video_id(a2, title, it.get("duration"))
                if vid2 and _yt_gate():
                    path, err2 = download_mp3(a2, title, vid2, it.get("duration"))
                    if path:
                        artist, err, category = a2, None, "Online Playlist"
                    else:
                        err = f"{err} | replacement: {err2}"
        if not path:
            _update(item_id, status="error", error=err)
            _flag_source_error(it)
            return
        a, t = _tags(path, artist, title) if kind != "song" else (artist, title)
        if not old:   # new arrivals go straight into LIBRARY/<Artist>/<Album>/ like the rest of the library
            try:
                from process import library_sync
                placed = library_sync.place_new_file(path, a, album if kind != "yt_track" else "", t)
                if placed != path:
                    path = placed
                    if kind == "cbc" and it.get("ref"):
                        _mark_playlogs_downloaded([it["ref"]], path)
            except Exception as e:
                print(f"download_cart: could not place {path} in LIBRARY: {e}")
        add_to_library(path, a, t, album or it.get("group_name") or "", category=category, replaces=old)
        if old and os.path.exists(old) and os.path.abspath(old) != os.path.abspath(path):
            os.makedirs(REPLACED_DIR, exist_ok=True)
            shutil.move(old, os.path.join(REPLACED_DIR, f"{int(time.time())}-{os.path.basename(old)}"))
        _update(item_id, status="done", result_path=path, in_library=1, error=None, artist=a, title=t)
        _mark_playlogs_downloaded(json.loads(it.get("refs") or "[]"), path)
    except Exception as e:
        _update(item_id, status="error", error=str(e)[:300])
    finally:
        if release:
            _release(item_id)


def _clean_uploader(name):
    """YouTube channel names aren't artists: "Chilliwack - Topic" -> "Chilliwack", "BigSugarBand" stays."""
    n = re.sub(r"\s*-\s*Topic$", "", name or "", flags=re.I)
    n = re.sub(r"(VEVO|Official|Music)$", "", n, flags=re.I).strip(" -")
    return n or (name or "")


def _flag_source_error(it):
    """Give the song the download-error flag at its source too (radio playlogs show it as Failed)."""
    if it.get("kind") == "cbc" and it.get("ref"):
        try:
            from storage.db_pg import execute_query
            execute_query("UPDATE cratedigging.cbc_playlogs SET download_status = 'Failed' WHERE id = %s;", (int(it["ref"]),))
        except Exception:
            pass


def _tags(path, artist, title):
    """Artist / title from the MP3's tags (YouTube uploaders aren't artists), falling back to what we had."""
    try:
        from mutagen.easyid3 import EasyID3
        tg = EasyID3(path)
        return (tg.get("artist", [artist])[0] or artist), (tg.get("title", [title])[0] or title)
    except Exception:
        return artist, title


def _run_source_downloader(it):
    """Use the source's own downloader so its folders / database / sidecars stay as before. -> (path, error, category)"""
    if it["kind"] == "cbc":
        from ingest.radio import cbc_playlogs
        res = cbc_playlogs.download_playlog_track(int(it["ref"]))
        return res.get("local_path"), res.get("error"), "CBC Playlog"
    from ingest.youtube import playlist_downloader
    res = playlist_downloader.download_single_track(it["ref"], playlist_title=it.get("group_name") or "Liked Music")
    path = res.get("file")
    if not path and res.get("status") == "already_downloaded":
        return None, "Already in the playlist's download archive (file not found to add)", "Music"
    return path, (res.get("error") if not path else None), "Online Playlist"


def enqueue(items, checkout_now=True):
    """Add many items (dicts of add_item kwargs) and start them. Returns their ids."""
    ids = [add_item(**it)["id"] for it in items]
    if checkout_now:
        checkout(ids)
    return ids


def wait_for(ids, timeout=300):
    """Block until the given cart rows finish (or timeout). Returns the rows."""
    end = time.time() + timeout
    while True:
        with _db() as c:
            rows = [dict(r) for r in c.execute(f"SELECT * FROM cart WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()]
        if all(r["status"] in ("done", "have", "error") for r in rows) or time.time() > end:
            return rows
        time.sleep(1)


def status_counts(ids):
    with _db() as c:
        rows = c.execute(f"SELECT status, title, artist FROM cart WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    counts, working = {}, []
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        if r["status"] in ("checking", "downloading"):
            working.append(f"{r['artist']} - {r['title']}")
    return counts, working


def checkout(ids=None, only_failed=False):
    """Queue cart rows for parallel checkout. ids=None means every queued / failed row (only_failed: just the failed ones)."""
    with _db() as c:
        if ids:
            rows = c.execute(f"SELECT id FROM cart WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        elif only_failed:
            rows = c.execute("SELECT id FROM cart WHERE status = 'error'").fetchall()
        else:
            rows = c.execute("SELECT id FROM cart WHERE status IN ('queued', 'error')").fetchall()
    started = 0
    for r in rows:
        with _inflight_lock:
            if r["id"] in _inflight:
                continue
            _inflight.add(r["id"])
        _update(r["id"], status="queued", error=None, stacked=0, submitted=1)
        _find_pool.submit(_stage_find, r["id"])
        started += 1
    return started


def record_stream_download(artist, title, path, album=""):
    """The player downloaded this because the online copy was missing/junk: log it and add to library."""
    try:
        add_to_library(path, artist, title, album)
        add_item(artist, title, album, reason="Online copy missing / junk (auto)", status="done",
                 result_path=path, in_library=1)
    except Exception as e:
        print(f"download_cart: could not record stream download: {e}")


# ---------------------------------------------------------------- API
@bp.route("/api/download_cart")
def api_cart_list():
    """Totals for everything; rows for one page (filtered and ordered on the server — the cart can hold tens of thousands)."""
    a = request.args
    limit = max(1, min(2000, int(a.get("limit", 500) or 500)))
    st, q = a.get("status", "all"), (a.get("q") or "").strip().lower()
    where, args = [], []
    if st == "working":
        where.append("status IN ('checking', 'linking', 'downloading')")
    elif st == "waiting":
        where.append("status = 'queued' AND submitted = 1")
    elif st and st != "all":
        where.append("status = ?"); args.append(st)
    if q:
        where.append("(lower(artist) LIKE ? OR lower(title) LIKE ? OR lower(album) LIKE ? OR lower(coalesce(reason,'')) LIKE ? OR lower(coalesce(error,'')) LIKE ?)")
        args += [f"%{q}%"] * 5
    sql_where = (" WHERE " + " AND ".join(where)) if where else ""
    order = """ORDER BY CASE WHEN status = 'downloading' THEN 0 WHEN status = 'linking' THEN 1 WHEN status = 'checking' THEN 2
                     WHEN status = 'queued' AND submitted = 1 THEN 3 WHEN status = 'done' THEN 4 WHEN status = 'have' THEN 5
                     WHEN status = 'queued' THEN 6 ELSE 7 END, updated_at DESC"""
    with _db() as c:
        counts = {r[0]: r[1] for r in c.execute("SELECT status, count(*) FROM cart GROUP BY status")}
        matching = c.execute(f"SELECT count(*) FROM cart{sql_where}", args).fetchone()[0]
        rows = [dict(r) for r in c.execute(f"SELECT * FROM cart{sql_where} {order} LIMIT ?", args + [limit]).fetchall()]
    with _inflight_lock:
        working = len(_inflight)
    return jsonify({"items": rows, "counts": counts, "total": sum(counts.values()), "matching": matching, "shown": len(rows), "working": working,
                    "paused_until": _pause["until"] if paused() else None, "pause_reason": _pause["reason"] if paused() else "",
                    "pace": _pace_name, "pace_label": PACES[_pace_name]["label"], "requests_last_hour": len([t for t in _gate["recent"] if time.time() - t < 3600]),
                    "pending": sum(counts.get(s, 0) for s in ("queued", "checking", "linking", "downloading")),
                    "stages": {"finding": counts.get("checking", 0), "linking": counts.get("linking", 0), "downloading": counts.get("downloading", 0)},
                    "workers": CHECKOUT_WORKERS})


@bp.route("/api/download_cart/add", methods=["POST"])
def api_cart_add():
    d = request.get_json(silent=True) or {}
    items = d.get("items") or [d]
    out = []
    for it in items:
        try:
            out.append(add_item(it.get("artist", ""), it.get("title", ""), it.get("album", ""), it.get("reason", "Added by you"),
                                it.get("existing_path", ""), it.get("video_id", ""), it.get("duration"), it.get("action"),
                                kind=it.get("kind") or "song", ref=it.get("ref"), group_name=it.get("group_name")))
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400
    if d.get("checkout"):
        checkout([o["id"] for o in out])
    return jsonify({"success": True, "items": out})


@bp.route("/api/download_cart/video_ids")
def api_cart_video_ids():
    """Every YouTube video already in the cart (any status) — so lists can show "✓ In cart"."""
    with _db() as c:
        rows = c.execute("SELECT video_id, ref, kind FROM cart").fetchall()
    vids = {r[0] for r in rows if r[0]} | {r[1] for r in rows if r[2] == "yt_track" and r[1]}   # playlist songs keep theirs in ref
    return jsonify({"video_ids": sorted(vids)})


@bp.route("/api/download_cart/checkout", methods=["POST"])
def api_cart_checkout():
    d = request.get_json(silent=True) or {}
    ids = d.get("ids")
    if d.get("action") and ids:
        for i in ids:
            _update(int(i), action=d["action"])
    return jsonify({"success": True, "started": checkout([int(i) for i in ids] if ids else None,
                                                         only_failed=bool(d.get("only_failed")))})


@bp.route("/api/download_cart/pace", methods=["POST"])
def api_cart_pace():
    global _pace_name
    p = (request.get_json(silent=True) or {}).get("pace", "gentle")
    if p not in PACES:
        return jsonify({"success": False, "error": "pace must be gentle or normal"}), 400
    _pace_name = p
    try:
        open(PACE_FILE, "w").write(p)
    except Exception:
        pass
    return jsonify({"success": True, "pace": p, "label": PACES[p]["label"]})


@bp.route("/api/download_cart/resume", methods=["POST"])
def api_cart_resume():
    """End a rate-limit pause early (songs waiting for it start again within a few seconds)."""
    _pause.update(until=0, reason="")
    _save_pause()
    with _db() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM cart WHERE status = 'queued' AND submitted = 1 AND error LIKE 'Waiting: YouTube rate limit%'")]
    with _inflight_lock:
        for i in ids:
            _inflight.discard(i)
    return jsonify({"success": True, "restarted": checkout(ids) if ids else 0})


@bp.route("/api/download_cart/stacked", methods=["POST"])
def api_cart_stacked():
    """The page put these finished downloads on the player's stack of new records."""
    ids = [int(i) for i in ((request.get_json(silent=True) or {}).get("ids") or [])]
    if ids:
        with _db() as c:
            c.execute(f"UPDATE cart SET stacked = 1 WHERE id IN ({','.join('?' * len(ids))})", ids)
    return jsonify({"success": True})


@bp.route("/api/download_cart/remove", methods=["POST"])
def api_cart_remove():
    d = request.get_json(silent=True) or {}
    with _db() as c:
        if d.get("finished"):
            n = c.execute("DELETE FROM cart WHERE status IN ('done', 'have')").rowcount
        else:
            ids = [int(i) for i in (d.get("ids") or [])]
            n = c.execute(f"DELETE FROM cart WHERE id IN ({','.join('?' * len(ids))}) AND status NOT IN ('checking', 'linking', 'downloading')", ids).rowcount if ids else 0
    return jsonify({"success": True, "removed": n})


def _recover_after_restart():
    """Songs that were mid-checkout when the server stopped go back in the pool and continue."""
    try:
        with _db() as c:
            ids = [r["id"] for r in c.execute("SELECT id FROM cart WHERE status IN ('checking', 'linking', 'downloading') "
                                               "OR (status = 'queued' AND submitted = 1)").fetchall()]
            if ids:
                c.execute(f"UPDATE cart SET status = 'queued' WHERE id IN ({','.join('?' * len(ids))})", ids)
        if ids:
            threading.Timer(5, checkout, args=(ids,)).start()
    except Exception as e:
        print(f"download_cart: recovery skipped: {e}")

