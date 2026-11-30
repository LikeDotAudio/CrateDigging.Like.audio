"""
Sync all — one button that runs every update job, in order, through the app's own endpoints.

  1. Radio: today's CBC shows + every live station (Indie88, Q107, CHUM 104.5 …)        (the time lock keeps past years out)
  2. Charts: Apple, Deezer, Billboard, CBC Top 20 (this week only)
  3. YouTube: refresh the account playlist list
  4. Genre playlists, then Show / Chart / Records crates (local)
  5. Submit every crate to YouTube (the whole crate each, gentle pace; full ones are skipped by the online count)
  6. Chart playlists → public
  7. Background workers on: MusicBrainz crawler, cover art, record augmenter
  8. Artwork browser: index local covers, save every online cover once (charts, radio, iTunes)
  9. Publish: library.like.audio rebuilt and uploaded (charts / awards fetched again first when due)

Not included: Library Sync file moves (they stay a deliberate step on their own tab).
Each step is a call to an existing endpoint, so this module owns no job logic of its own.
"""
import threading
import time

from flask import Blueprint, current_app, jsonify

bp = Blueprint("sync_all", __name__)
_status = {"running": False, "step": "", "done": 0, "total": 0, "results": [], "started_at": None, "finished_at": None}
_lock = threading.Lock()

CBC_SHOWS = ["Mornings", "Drive", "Nightstream", "After Dark", "CBC Music Top 20"]


def _wait(flag, label, timeout=1800):
    """Wait until a job's own 'running' flag drops (local jobs that must finish before the next step)."""
    t0 = time.time()
    while flag() and time.time() - t0 < timeout:
        _status["step"] = f"{label} (waiting to finish…)"
        time.sleep(3)


def _steps():
    from ingest.charts import world_charts
    from export_sync import crate_builder
    from process import genre_playlist_creator
    s = [(f"CBC {sh} — today", "POST", "/api/cbc_playlogs/rip_live", {"show_name": sh}, None) for sh in CBC_SHOWS]
    s += [
        ("Stations — today (Indie88, Q107, CHUM 104.5 …)", "POST", "/api/indie88/rip_today", None, None),
        ("World charts", "POST", "/api/charts/refresh", {}, lambda: world_charts._status.get("running")),
        ("YouTube playlist list", "GET", "/api/online_playlists?refresh=1", None, None),
        ("Genre playlists", "POST", "/api/genre_playlists/generate", None, lambda: genre_playlist_creator.GENERATION_STATUS.get("running")),
        ("Build crates", "POST", "/api/crates/build", None, lambda: crate_builder._status.get("building")),
    ]
    s += [(f"Submit {g} crates", "POST", "/api/crates/push", {"group": g}, None) for g in ("genres", "records", "shows", "stations", "charts")]
    s += [
        ("Chart playlists → public", "POST", "/api/crates/charts_public", None, None),
        ("MusicBrainz crawler", "POST", "/api/musicbrainz/start_crawler", None, None),
        ("Cover art", "POST", "/api/covers/start", None, None),
        ("Artwork browser: local covers", "POST", "/api/artwork/scan", None, None),
        ("Artwork browser: online covers", "POST", "/api/artwork/online_backfill", None, None),
        ("Publish library.like.audio", "POST", "/api/publish/run", None,
         lambda: __import__("export_sync.publish_scheduler", fromlist=["x"])._st.get("running")),
        ("Record augmenter", "POST", "/api/records/start_augmenter", None, None),
    ]
    return s


def start(app):
    with _lock:
        if _status["running"]:
            return False
        steps = _steps()
        _status.update(running=True, step="", done=0, total=len(steps), results=[], started_at=time.time(), finished_at=None)

    def run():
        client = app.test_client()
        try:
            for label, method, path, body, busy in steps:
                _status["step"] = label
                t0 = time.time()
                try:
                    r = client.open(path, method=method, json=body) if body is not None else client.open(path, method=method)
                    ok = r.status_code < 400
                    msg = ""
                    try:
                        j = r.get_json(silent=True) or {}
                        msg = str(j.get("message") or j.get("error") or j.get("status") or "")[:140]
                    except Exception:
                        pass
                    if busy:
                        _wait(busy, label)
                    _status["results"].append({"step": label, "ok": ok, "code": r.status_code, "message": msg, "secs": round(time.time() - t0, 1)})
                except Exception as e:
                    _status["results"].append({"step": label, "ok": False, "code": 0, "message": str(e)[:140], "secs": round(time.time() - t0, 1)})
                _status["done"] += 1
        finally:
            _status.update(running=False, step="", finished_at=time.time())
    threading.Thread(target=run, daemon=True, name="SyncAll").start()
    return True


@bp.route("/api/sync_all", methods=["POST"])
def api_sync_all():
    return jsonify({"started": start(current_app._get_current_object()), "status": _status})


@bp.route("/api/sync_all/status")
def api_sync_all_status():
    return jsonify(_status)
