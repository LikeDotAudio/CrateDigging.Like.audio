"""Bounded caches for the web server (B-09 / B-10).

single_flight(ttl)  - Flask GET decorator: identical requests share one computation, concurrent callers get the
                      last answer while it refreshes. The per-endpoint cache is bounded (max_keys, oldest evicted)
                      and entries past their TTL are dropped.
TTLCache            - thread-safe LRU dict with a per-entry TTL (used for STREAM_CACHE).
"""
import functools
import threading
import time
from collections import OrderedDict

from flask import current_app, jsonify, request


def single_flight(ttl=30, max_keys=256):
    def deco(fn):
        cache, lock = OrderedDict(), threading.Lock()

        def _sweep(now):
            # drop expired idle entries, then the oldest idle ones beyond max_keys
            for k in [k for k, e in cache.items() if not e.get("busy") and now - e["t"] >= ttl and "data" in e]:
                del cache[k]
            if len(cache) > max_keys:
                for k in [k for k, e in cache.items() if not e.get("busy")][: len(cache) - max_keys]:
                    del cache[k]

        @functools.wraps(fn)
        def wrapper(*a, **kw):
            key = request.full_path
            now = time.time()
            with lock:
                hit = cache.get(key)
                fresh = hit and now - hit["t"] < ttl
                busy = hit and hit.get("busy")
                if fresh or (hit and busy and "data" in hit):
                    cache.move_to_end(key)
                    return current_app.response_class(hit["data"], mimetype="application/json")
                _sweep(now)
                entry = cache.setdefault(key, {"t": 0})
                cache.move_to_end(key)
                if entry.get("busy"):
                    ev = entry["ev"]
                else:
                    entry.update(busy=True, ev=threading.Event())
                    ev = None
            if ev is not None:              # first computation still running and nothing cached yet: wait for it
                ev.wait(120)
                d = entry.get("data")
                return current_app.response_class(d, mimetype="application/json") if d is not None else (jsonify({"error": "busy"}), 503)
            try:
                resp = fn(*a, **kw)
                data = resp.get_data() if hasattr(resp, "get_data") else None
                if data is not None and getattr(resp, "status_code", 200) == 200:
                    with lock:
                        entry.update(data=data, t=time.time())
                return resp
            finally:
                with lock:
                    entry["busy"] = False
                    entry["ev"].set()
                    if "data" not in entry and cache.get(key) is entry:
                        del cache[key]      # failed computation: don't keep an empty slot
        return wrapper
    return deco


class TTLCache:
    """Thread-safe LRU mapping with a TTL per entry. get() returns None for missing/expired keys."""

    def __init__(self, max_entries=500, ttl=6 * 3600):
        self.max_entries, self.ttl = max_entries, ttl
        self._d, self._lock = OrderedDict(), threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._d.get(key)
            if hit is None:
                return None
            exp, val = hit
            if exp <= time.time():
                del self._d[key]
                return None
            self._d.move_to_end(key)
            return val

    def set(self, key, value, ttl=None):
        with self._lock:
            self._d[key] = (time.time() + min(ttl or self.ttl, self.ttl), value)
            self._d.move_to_end(key)
            while len(self._d) > self.max_entries:
                self._d.popitem(last=False)

    def __len__(self):
        return len(self._d)
