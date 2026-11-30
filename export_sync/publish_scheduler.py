"""
Auto updates for library.like.audio — the app keeps the published site current by itself.

  every day     the world charts are fetched again from their APIs (Apple Music per country, YouTube Music,
                Billboard, Deezer, CBC Top 20 — world_charts.refresh_all; past years stay locked in time)
  every week    the award winners (awards.refresh; Wikidata)
  then          publish: export_sync/publish/deploy.py rebuilds the site's data + library.db and uploads only what changed

Checked once an hour; publishes only when something changed since the last publish (charts / awards / library).
GET  /api/publish/status      POST /api/publish/run  (now)
"""
import json
import os
import subprocess
import sys
import threading
import time

from flask import Blueprint, jsonify

import config

bp = Blueprint("publish_scheduler", __name__)
APP_DIR = config.PROJECT_ROOT
STATE = os.path.join(APP_DIR, "data", "databases", "publish_schedule.json")
CHARTS_EVERY = 24 * 3600
AWARDS_EVERY = 7 * 24 * 3600
CHECK_EVERY = 3600
_st = {"running": False, "step": "", "last": {}, "log": []}
_lock = threading.Lock()


def _load():
    try:
        with open(STATE) as fh:
            _st["last"] = json.load(fh)
    except Exception:
        _st["last"] = {}


def _save():
    try:
        with open(STATE, "w") as fh:
            json.dump(_st["last"], fh)
    except Exception:
        pass


def _log(m):
    _st["log"] = (_st["log"] + [f"{time.strftime('%H:%M:%S')} {m}"])[-60:]


def _due(key, every):
    return time.time() - (_st["last"].get(key) or 0) >= every


def _wait(flag, timeout=1800):
    t0 = time.time()
    while flag() and time.time() - t0 < timeout:
        time.sleep(5)


def _library_stamp():
    """Something that changes when the library / charts / awards change (cheap)."""
    parts = []
    for p in ("data/databases/charts.db", "data/databases/awards.db", "data/databases/discogs.db", "data/databases/library_sync.db"):
        f = os.path.join(APP_DIR, p)
        parts.append(str(int(os.path.getmtime(f))) if os.path.exists(f) else "0")
    try:
        from visualize import library_view as lv
        t, _ = lv.get_tracks()
        parts.append(str(len(t)))
    except Exception:
        pass
    return "|".join(parts)


def run_once(force=False):
    with _lock:
        if _st["running"]:
            return False
        _st["running"] = True
    try:
        from ingest.charts import world_charts
        from ingest.awards import awards
        if force or _due("charts", CHARTS_EVERY):
            _st["step"] = "fetching the world charts"
            _log("🌍 fetching the world charts from their APIs")
            if world_charts.refresh_all():
                _wait(lambda: world_charts._status.get("running"))
            _st["last"]["charts"] = time.time()
            _log(f"🌍 charts done ({world_charts._status.get('done')}/{world_charts._status.get('total')}, {len(world_charts._status.get('errors') or [])} errors)")
        if force or _due("awards", AWARDS_EVERY):
            _st["step"] = "fetching the award winners"
            _log("🏆 fetching the award winners")
            if awards.refresh():
                _wait(lambda: awards._status.get("running"), timeout=3600)
            _st["last"]["awards"] = time.time()
        stamp = _library_stamp()
        if force or stamp != _st["last"].get("stamp"):
            _st["step"] = "publishing library.like.audio"
            _log("🌐 publishing library.like.audio")
            r = subprocess.run([sys.executable, os.path.join(APP_DIR, "export_sync", "publish", "deploy.py")], cwd=APP_DIR,
                               capture_output=True, text=True, timeout=3600)
            tail = (r.stdout or r.stderr or "").strip().splitlines()[-3:]
            _log("🌐 " + (" · ".join(tail) if r.returncode == 0 else "publish failed: " + " · ".join(tail)))
            if r.returncode == 0:
                _st["last"]["stamp"] = stamp
                _st["last"]["published"] = time.time()
        _save()
        return True
    except Exception as e:
        _log(f"✗ {e}")
        return False
    finally:
        _st.update(running=False, step="")


def start(delay=300):
    """Starts with the app; checks once an hour."""
    _load()

    def loop():
        time.sleep(delay)
        while True:
            try:
                run_once()
            except Exception as e:
                _log(f"✗ {e}")
            time.sleep(CHECK_EVERY)
    threading.Thread(target=loop, daemon=True, name="PublishScheduler").start()


@bp.route("/api/publish/status")
def api_status():
    last = {k: (time.strftime("%Y-%m-%d %H:%M", time.localtime(v)) if isinstance(v, (int, float)) else v) for k, v in _st["last"].items() if k != "stamp"}
    return jsonify(dict(_st, last=last))


@bp.route("/api/publish/run", methods=["POST"])
def api_run():
    started = not _st["running"]
    if started:
        threading.Thread(target=run_once, kwargs={"force": True}, daemon=True).start()
    return jsonify({"started": started})
