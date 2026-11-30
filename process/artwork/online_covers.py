"""
Online covers — artwork the app shows from the web (iTunes search, radio playlog cover links, chart artwork)
saved ONCE into cratedigging.cover_artwork, colour-indexed, so:
  • the Album Artwork & Colour browser shows every cover the app shows (cover_type = 'online'),
  • /api/cover serves them from the database next time (no repeat iTunes lookups or redirects).

remember(url, artist, album, title, source)   queue a cover (non-blocking, deduped, gentle background fetch)
itunes_cached(term)                           cache only — never calls the web ("unknown" when not asked yet)
want(term, artist, album, title)              queue an iTunes lookup for the crawler (paced for iTunes' ~20/min limit)
itunes_art(term)                              the lookup itself (crawler thread only; hits AND misses cached)
backfill()                                    queue every chart + playlog cover link already in the databases
status()                                      queue / saved / failed counts
"""
import io
import json
import queue
import sqlite3
import threading
import time
import urllib.parse
import urllib.request

import config

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) CrateDigging"}
FETCH_GAP = 0.25                  # each fetcher waits between images (image CDNs, not YouTube)
FETCHERS = 3
_q = queue.Queue(maxsize=50000)
_seen = set()                     # urls queued or saved this process
_lock = threading.Lock()
_st = {"queued": 0, "saved": 0, "failed": 0, "skipped": 0, "running": False, "backfill": None}
_itunes = {}                      # term -> url | None (process cache, see also the sqlite cache below)
_ITUNES_DB = f"{config.PROJECT_ROOT}/data/databases/itunes_art_cache.db"


# ---------------------------------------------------------------- iTunes search (cached)
def _idb():
    c = sqlite3.connect(_ITUNES_DB, timeout=30)
    c.execute("CREATE TABLE IF NOT EXISTS art (term TEXT PRIMARY KEY, url TEXT, at REAL)")
    return c


def itunes_art(term, timeout=1.8):
    """600×600 artwork url for a search term, or None. Each term is asked once (misses are re-asked after 30 days)."""
    term = (term or "").strip().lower()
    if not term:
        return None
    if term in _itunes:
        return _itunes[term]
    try:
        with _idb() as c:
            row = c.execute("SELECT url, at FROM art WHERE term = ?", (term,)).fetchone()
        if row and (row[0] or time.time() - row[1] < 30 * 86400):
            _itunes[term] = row[0]
            return row[0]
    except Exception:
        pass
    url = None
    try:
        q = f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&limit=1"
        with urllib.request.urlopen(urllib.request.Request(q, headers=UA), timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
        if d.get("resultCount"):
            a = d["results"][0].get("artworkUrl100", "")
            url = a.replace("100x100bb", "600x600bb") if a else None
    except Exception:
        return None                                   # network trouble: don't cache, ask again later
    _itunes[term] = url
    try:
        with _idb() as c:
            c.execute("INSERT OR REPLACE INTO art VALUES (?,?,?)", (term, url, time.time()))
    except Exception:
        pass
    return url


UNKNOWN = object()


def itunes_cached(term):
    """Answer from the cache only: url, None (asked, nothing found), or UNKNOWN (never asked)."""
    term = (term or "").strip().lower()
    if not term:
        return None
    if term in _itunes:
        return _itunes[term]
    try:
        with _idb() as c:
            row = c.execute("SELECT url, at FROM art WHERE term = ?", (term,)).fetchone()
    except Exception:
        row = None
    if row and (row[0] or time.time() - row[1] < 30 * 86400):
        _itunes[term] = row[0]
        return row[0]
    return UNKNOWN


# ---------------------------------------------------------------- the cover crawler (iTunes lookups in the background)
ITUNES_GAP = 3.5                  # iTunes Search allows ~20 calls a minute
_wq = queue.Queue(maxsize=100000)
_wanted = set()
_crawl = {"running": False, "asked": 0, "found": 0, "missed": 0}


def _crawler():
    while True:
        term, artist, album, title = _wq.get()
        try:
            if itunes_cached(term) is UNKNOWN:
                url = itunes_art(term, timeout=8)
                _crawl["asked"] += 1
                if url:
                    _crawl["found"] += 1
                    remember(url, artist, album, title, "itunes")
                else:
                    _crawl["missed"] += 1
                time.sleep(ITUNES_GAP)
        except Exception:
            pass
        finally:
            with _lock:
                _wanted.discard(term)


def want(term, artist="", album="", title=""):
    """Ask the crawler to find a cover for this term (returns at once; deduped)."""
    if config.READ_ONLY:
        return
    term = (term or "").strip().lower()
    if not term:
        return
    with _lock:
        if term in _wanted:
            return
        _wanted.add(term)
        if not _crawl["running"]:
            _crawl["running"] = True
            threading.Thread(target=_crawler, daemon=True, name="CoverCrawler").start()
    try:
        _wq.put_nowait((term, artist, album, title))
    except queue.Full:
        with _lock:
            _wanted.discard(term)


# ---------------------------------------------------------------- save into cover_artwork
def _known(url):
    from storage.db_pg import query_one
    try:
        return bool(query_one("SELECT 1 FROM cratedigging.cover_artwork WHERE cover_path = %s", (url,)))
    except Exception:
        return False


def _save(url, artist, album, title, source):
    from process.artwork import artwork_manager
    from storage.db_pg import get_db_cursor
    if _known(url):
        _st["skipped"] += 1
        return
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
        data = r.read()
        mime = (r.headers.get("Content-Type") or "image/jpeg").split(";")[0]
    if not data or not mime.startswith("image/"):
        raise ValueError("not an image")
    col = artwork_manager.analyze_image_color(io.BytesIO(data))
    if not col:
        raise ValueError("could not read colours")
    with get_db_cursor(commit=True) as cur:
        cur.execute("""
            INSERT INTO cratedigging.cover_artwork (
                cover_type, artist, album, song_title, folder_path, cover_path, file_size_bytes, width, height,
                dominant_hex, rgb_r, rgb_g, rgb_b, hue, saturation, brightness, color_family, palette,
                image_blob, mime_type, indexed_at)
            VALUES ('online', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (cover_path) DO NOTHING""",
            ((artist or "")[:500], (album or "")[:500], (title or "")[:500], f"online:{source}", url, len(data),
             col["width"], col["height"], col["dominant_hex"], col["r"], col["g"], col["b"], col["hue"],
             col["saturation"], col["brightness"], col["color_family"], json.dumps(col["palette"]), data, mime))
    _st["saved"] += 1


def _worker():
    while True:
        url, artist, album, title, source = _q.get()
        try:
            _save(url, artist, album, title, source)
        except Exception:
            _st["failed"] += 1
        time.sleep(FETCH_GAP)


def _ensure_worker():
    with _lock:
        if not _st["running"]:
            _st["running"] = True
            for i in range(FETCHERS):
                threading.Thread(target=_worker, daemon=True, name=f"OnlineCovers{i}").start()


def remember(url, artist="", album="", title="", source="web"):
    """Queue a web cover to be saved (returns at once)."""
    if config.READ_ONLY:
        return
    if not url or not str(url).startswith("http"):
        return
    with _lock:
        if url in _seen:
            return
        _seen.add(url)
    try:
        _q.put_nowait((url, artist, album, title, source))
        _st["queued"] += 1
        _ensure_worker()
    except queue.Full:
        pass


# ---------------------------------------------------------------- backfill from what the databases already hold
def backfill():
    """Queue every cover link the app already knows: chart entries (charts.db) and radio playlogs."""
    if _st.get("backfill") == "running":
        return False
    _st["backfill"] = "running"

    def run():
        n = 0
        try:
            try:
                c = sqlite3.connect(f"{config.PROJECT_ROOT}/data/databases/charts.db", timeout=30)
                cols = [r[1] for r in c.execute("PRAGMA table_info(chart_entries)")]
                if "artwork" in cols:
                    alb = "album" if "album" in cols else "''"
                    for url, artist, title, album in c.execute(
                            f"SELECT DISTINCT artwork, artist, title, {alb} FROM chart_entries WHERE artwork LIKE 'http%'"):
                        remember(url, artist, album, title, "charts"); n += 1
            except Exception:
                pass
            from storage.db_pg import query_all
            for table, src in (("cbc_playlogs", "cbc"), ("indie88_playlogs", "indie88")):
                try:
                    for r in query_all(f"SELECT DISTINCT ON (cover_url) cover_url, artist, album, song_title "
                                       f"FROM cratedigging.{table} WHERE cover_url LIKE 'http%%'", (), as_dict=True):
                        remember(r["cover_url"], r["artist"], r["album"], r["song_title"], src); n += 1
                except Exception:
                    pass
        finally:
            _st["backfill"] = f"queued {n}"
    threading.Thread(target=run, daemon=True, name="OnlineCoversBackfill").start()
    return True


# ---------------------------------------------------------------- collect album covers for everything
_lib = {"state": None, "albums": 0, "have": 0, "queued": 0, "at": None}
JUNK_ALBUM = ("", "unknown", "unknown album", "broadcast", "cbc broadcast", "indie88 broadcast", "singles")


def crawl_library():
    """Every album in the library without a cover → the cover crawler (cached misses are skipped)."""
    if _lib["state"] == "running":
        return False
    _lib["state"] = "running"

    def run():
        try:
            from visualize.library_view import get_tracks
            from storage.db_pg import query_all
            tracks, _ = get_tracks()
            have = {(r["a"] or "") + "|" + (r["b"] or "") for r in query_all(
                "SELECT DISTINCT lower(artist) a, lower(album) b FROM cratedigging.cover_artwork", (), as_dict=True)}
            seen, n, h = set(), 0, 0
            for artist, album in tracks[["Artist", "Album"]].itertuples(index=False):
                artist, album = str(artist or "").strip(), str(album or "").strip()
                if not artist or album.lower() in JUNK_ALBUM:
                    continue
                k = artist.lower() + "|" + album.lower()
                if k in seen:
                    continue
                seen.add(k)
                if k in have:
                    h += 1
                    continue
                term = f"{artist} {album}"
                if itunes_cached(term) is UNKNOWN:
                    want(term, artist, album, "")
                    n += 1
            _lib.update(albums=len(seen), have=h, queued=n)
        finally:
            _lib.update(state="done", at=time.time())
    threading.Thread(target=run, daemon=True, name="CoverCrawlLibrary").start()
    return True


def start_background(delay=60, every=12 * 3600):
    """Like the MusicBrainz crawler: starts with the app, re-checks the library every 12 h."""
    def loop():
        time.sleep(delay)
        while True:
            try:
                backfill()
                crawl_library()
            except Exception:
                pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="CoverCrawlerSchedule").start()


def status():
    return dict(_st, waiting=_q.qsize(), crawler=dict(_crawl, waiting=_wq.qsize()), library=dict(_lib))
