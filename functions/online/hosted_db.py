"""The hosted database (cPanel MariaDB on library.like.audio) — the shared copy the app reads.

The host blocks MySQL (port 3306) from outside, so the app asks the read-only gateway /_api/charts.php over HTTPS
(token in publish.env: GATEWAY_TOKEN). Answers are cached briefly; any failure returns None so callers fall back to
the local copy. Once port 3306 is opened for this computer, this module can talk to MariaDB directly (pymysql).
"""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

ENV_FILE = os.path.expanduser("~/.config/cratedigging/publish.env")
_cache, _lock = {}, threading.Lock()
_env = {"t": 0, "v": None}
_down = {"until": 0.0}                                     # after a failure, don't wait on the host for a minute


def _settings():
    if _env["v"] is not None and time.time() - _env["t"] < 300:
        return _env["v"]
    v = {}
    try:
        for line in open(ENV_FILE, encoding="utf-8"):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, x = line.split("=", 1)
                x = x.strip()
                if x[:1] in "'\"":
                    x = x[1:x.index(x[0], 1)]
                v[k.strip()] = x
    except OSError:
        pass
    _env.update(t=time.time(), v=v)
    return v


def charts_call(action, ttl=60, **params):
    """GET /_api/charts.php?action=… → dict, or None (not configured / host unreachable)."""
    s = _settings()
    if not s.get("GATEWAY_TOKEN") or time.time() < _down["until"]:
        return None
    key = (action, tuple(sorted(params.items())))
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    url = f"{(s.get('SITE_URL') or 'https://library.like.audio').rstrip('/')}/_api/charts.php?" + urllib.parse.urlencode(dict(params, action=action))
    try:
        req = urllib.request.Request(url, headers={"X-Crate-Token": s["GATEWAY_TOKEN"], "User-Agent": "CrateDigging-app"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        _down["until"] = time.time() + 60
        return None
    with _lock:
        _cache[key] = (time.time(), data)
    return data


def forget():
    """After a publish reloads the hosted database: read it fresh."""
    with _lock:
        _cache.clear()
