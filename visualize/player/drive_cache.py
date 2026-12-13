"""
☁ Songs play from Google Drive, on demand; this computer keeps only the last 100 songs played (asked for 2026-12-12).

The player asks /api/audio/stream for a song. When there is no local file, the song's Drive copy is fetched by its Drive
file id (rclone, under your own Google login: nothing is shared, no link is made public) into data/drive_cache/, and
played from there. Every play touches the file; past KEEP songs the least recently played are removed. Fetching by id
keeps working after the Drive sort moves a file.

  find(path, artist, title)   → the song's Drive path relative to #Music, or ""
  fetch(rel)                  → the local cached copy (downloaded now if needed), or None
"""
import hashlib
import json
import os
import subprocess
import threading
import time

import config
from process import library_sync as ls

KEEP = 100                                                     # songs kept on this computer (the last ones played)
CACHE_DIR = os.path.join(config.DATA_DIR, "drive_cache")
_locks, _guard = {}, threading.Lock()
_idx = {"of": None, "by_path": {}, "by_song": {}}
_ids = {"t": 0, "map": {}}


def _ids_map():
    """{relative Drive path: file id}: the library sync's listing, else the publish's older one."""
    if time.time() - _ids["t"] < 600 and _ids["map"]:
        return _ids["map"]
    m = {}
    old = os.path.join(config.EXPORT_DIR, "publish", "cache", "drive_ids.json")
    for p in (old, ls.DRIVE_IDS):                              # newest last: it wins
        try:
            with open(p) as fh:
                d = json.load(fh)
            m.update({x["Path"]: x["ID"] for x in d if x.get("ID")} if isinstance(d, list) else d)
        except Exception:
            pass
    _ids.update(t=time.time(), map=m)
    return m


def _index():
    from visualize import library_view as lv
    tracks, _ = lv.get_tracks()
    if _idx["of"] is not tracks:
        by_path, by_song = {}, {}
        g = tracks["GDrive Path"].fillna("").astype(str)
        h = tracks["HDD Path"].fillna("").astype(str)
        a = tracks["Artist"].fillna("").astype(str).str.lower().str.strip()
        t = tracks["Song Title"].fillna("").astype(str).str.lower().str.strip()
        for gp, hp, ar, ti in zip(g, h, a, t):
            if not gp:
                continue
            if hp:
                by_path.setdefault(hp, gp)
            by_song.setdefault((ar, ti), gp)
        _idx.update(of=tracks, by_path=by_path, by_song=by_song)
    return _idx


def find(path="", artist="", title=""):
    try:
        ix = _index()
    except Exception:
        return ""
    return ix["by_path"].get(path or "") or ix["by_song"].get(((artist or "").lower().strip(), (title or "").lower().strip()), "")


def _rel(gp):
    gp = gp.replace("\\", "/")
    return gp[len(ls.DRIVE_MOUNT) + 1:] if gp.startswith(ls.DRIVE_MOUNT + "/") else gp.lstrip("/")


def _trim():
    files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if not f.endswith(".part")]
    files.sort(key=lambda f: os.path.getmtime(f), reverse=True)
    for f in files[KEEP:]:
        try:
            os.remove(f)
        except OSError:
            pass


def fetch(gp):
    """The cached copy of this Drive song, fetched now when it isn't here. Touching it marks it as just played."""
    if not gp:
        return None
    rel = _rel(gp)
    os.makedirs(CACHE_DIR, exist_ok=True)
    dest = os.path.join(CACHE_DIR, hashlib.sha1(rel.encode()).hexdigest()[:16] + (os.path.splitext(rel)[1].lower() or ".mp3"))
    with _guard:
        lock = _locks.setdefault(dest, threading.Lock())
    with lock:                                                 # one download per song, however often the player asks
        if not os.path.exists(dest):
            part = dest + ".part"
            fid = _ids_map().get(rel)
            try:
                if fid:                                        # by id: works after the file was moved on Drive
                    tmp = part + ".d"
                    os.makedirs(tmp, exist_ok=True)
                    subprocess.run(["rclone", "backend", "copyid", ls.DRIVE_REMOTE.split(":")[0] + ":", fid, tmp + "/"] + ls.RCLONE_FLAGS,
                                   capture_output=True, timeout=300)
                    got = [os.path.join(tmp, f) for f in os.listdir(tmp)]
                    if got:
                        os.replace(got[0], part)
                    for f in os.listdir(tmp):
                        os.remove(os.path.join(tmp, f))
                    os.rmdir(tmp)
                if not os.path.exists(part):                   # by path
                    subprocess.run(["rclone", "copyto", f"{ls.DRIVE_REMOTE}/{rel}", part] + ls.RCLONE_FLAGS, capture_output=True, timeout=300)
            except Exception:
                pass
            if not os.path.exists(part) or os.path.getsize(part) == 0:
                return None
            os.replace(part, dest)
        os.utime(dest)                                         # just played: the newest of the 100
    _trim()
    return dest


def status():
    files = [f for f in os.listdir(CACHE_DIR) if not f.endswith(".part")] if os.path.isdir(CACHE_DIR) else []
    return {"keep": KEEP, "cached": len(files), "mb": round(sum(os.path.getsize(os.path.join(CACHE_DIR, f)) for f in files) / 1e6, 1)}


# ---------------------------------------------------------------- /api/drive/id: the song's Drive file, for Google's own player
from flask import Blueprint, jsonify, request  # noqa: E402

bp = Blueprint("drive_cache", __name__)


@bp.route("/api/drive/id")
def api_drive_id():
    """{id, path}: the song's Google Drive file id (Drive's player plays it only for a Google account that can open it)."""
    a = request.args
    gp = find(a.get("path", ""), a.get("artist", ""), a.get("title", ""))
    rel = _rel(gp) if gp else ""
    return jsonify({"id": _ids_map().get(rel, "") if rel else "", "path": rel})


@bp.route("/api/drive/cache")
def api_drive_cache():
    return jsonify(status())
