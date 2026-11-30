"""GET /api/status — one small JSON with every live status the sidebar and panels show (F-04/F-05/F-06).

Replaces the page's always-on polls of /api/live_activity, /api/musicbrainz/crawler_status, /api/summary,
/api/library/counts, /api/covers/status, /api/records/augmentation_status, the 500-row /api/download_cart and the
4 MB /api/discoveries?limit=-1 that only fed sidebar badges.

Each section reuses the existing endpoint by dispatching to its view function in a nested request context
(so there is one implementation of every number), and is cached for its own TTL. The whole answer is cached
for 2 s and carries an ETag, so an idle tab revalidates with 304s.

Query: ?logs=1 adds the crawler / worker log tails (only while the console panel is open).
"""
import hashlib
import json
import os
import sqlite3
import threading
import time

from flask import Blueprint, current_app, request

bp = Blueprint("status_api", __name__)

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# section -> (url to dispatch to, ttl seconds)
_SECTIONS = {
    "live": ("/api/live_activity", 2),
    "covers": ("/api/covers/status", 2),
    "augmenter": ("/api/records/augmentation_status", 3),
    "cart": ("/api/download_cart?limit=1", 2),
    "counts": ("/api/library/counts", 30),
    "summary": ("/api/summary", 30),
    "crates": ("/api/crates", 60),
    "sync_all": ("/api/sync_all/status", 2),
    "online_covers": ("/api/artwork/online_status", 5),
}
_cache = {}                      # section -> (t, value)
_locks = {k: threading.Lock() for k in list(_SECTIONS) + ["discoveries", "cart_extra", "queue", "_all"]}
_whole = {}                      # logs flag -> (t, body, etag)


def _dispatch(url):
    """Call the view function that serves `url` and return its JSON (None on any failure)."""
    adapter = current_app.url_map.bind("localhost")
    path, _, qs = url.partition("?")
    endpoint, args = adapter.match(path, method="GET")
    with current_app.test_request_context(url):
        rv = current_app.view_functions[endpoint](**args)
        resp = current_app.make_response(rv)
        if resp.status_code != 200:
            return None
        return json.loads(resp.get_data())


def _cached(name, ttl, compute):
    hit = _cache.get(name)
    now = time.time()
    if hit and now - hit[0] < ttl:
        return hit[1]
    lock = _locks[name]
    if not lock.acquire(blocking=bool(hit is None)):   # someone is refreshing: serve the last value
        return hit[1] if hit else None
    try:
        hit = _cache.get(name)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        try:
            val = compute()
        except Exception as e:                          # one broken section must not break the feed
            current_app.logger.warning(f"/api/status: {name} failed: {e}")
            val = None
        if not val and hit:                             # e.g. library/counts answers {} while it is recounting
            val = hit[1]
        _cache[name] = (time.time(), val)
        return val
    finally:
        lock.release()


def _discoveries_total():
    with sqlite3.connect(os.path.join(APP_DIR, "musicbrainz_cache.db"), timeout=5) as conn:
        cur = conn.execute("SELECT count(*), max(id) FROM mb_song_analysis WHERE match_found = 1")
        total, last_id = cur.fetchone()
    return {"total": total or 0, "last_id": last_id or 0}


def _queue_summary():
    import functions.pipeline.queue_manager as queue_manager
    return queue_manager.get_queue_summary()


def _cart_extra():
    """Unstacked downloads (the page stacks new records on the player) and the newest change, so the page only
    fetches cart rows when something it cares about changed."""
    from functions.enrichment import download_cart as dc
    with dc._db() as c:
        unstacked = c.execute("SELECT count(*) FROM cart WHERE status = 'done' AND result_path IS NOT NULL "
                              "AND result_path != '' AND coalesce(stacked, 0) = 0").fetchone()[0]
        last = c.execute("SELECT max(updated_at) FROM cart").fetchone()[0]
    return {"unstacked": unstacked, "updated_at": last or 0}


def _build(with_logs):
    out = {}
    for name, (url, ttl) in _SECTIONS.items():
        val = _cached(name, ttl, lambda u=url: _dispatch(u))
        if val is None:
            out[name] = None
            continue
        if name == "live":
            val = dict(val)
            logs = {"crawler_log": val.pop("crawler_log", ""), "worker_log": val.pop("worker_log", "")}
            if with_logs:
                out["logs"] = logs
        elif name == "cart":
            val = {k: v for k, v in val.items() if k != "items"}
        elif name == "augmenter":
            val = val.get("state") if isinstance(val, dict) else None
        elif name == "crates":
            crates = val.get("crates") or []
            st = val.get("status") or {}
            val = {"total": len(crates), "on_youtube": len([c for c in crates if c.get("youtube_url")]),
                   "building": bool(st.get("building")), "pushing": bool(st.get("pushing"))}
        out[name] = val
    out["discoveries"] = _cached("discoveries", 10, _discoveries_total)
    out["queue"] = _cached("queue", 10, _queue_summary)
    extra = _cached("cart_extra", 2, _cart_extra)
    if out.get("cart") is not None and extra:
        out["cart"].update(extra)
    return out


@bp.route("/api/status")
def api_status():
    with_logs = request.args.get("logs") == "1"
    now = time.time()
    hit = _whole.get(with_logs)
    if not hit or now - hit[0] >= 2:
        with _locks["_all"]:
            hit = _whole.get(with_logs)
            if not hit or time.time() - hit[0] >= 2:
                body = json.dumps(_build(with_logs), default=str, separators=(",", ":"), sort_keys=True)
                hit = (time.time(), body, '"' + hashlib.md5(body.encode()).hexdigest()[:16] + '"')
                _whole[with_logs] = hit
    _, body, etag = hit
    if request.headers.get("If-None-Match") == etag:
        resp = current_app.response_class(status=304)
    else:
        resp = current_app.response_class(body, mimetype="application/json")
    resp.headers["ETag"] = etag
    resp.headers["Cache-Control"] = "no-cache"
    return resp
