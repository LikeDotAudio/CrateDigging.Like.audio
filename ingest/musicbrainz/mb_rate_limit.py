import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""
Shared MusicBrainz rate limiter for every MUSIC SORT process on this machine.

MusicBrainz allows about 1 request per second per IP address. The crawler, the web app and
record collection/xref_musicbrainz.py all share one IP, so they also share this limiter.
It uses a lock file, so the limit holds across threads AND separate processes.

acquire() only spaces out the moment each request is *sent*; the caller does the HTTP call
after acquire() returns, so several requests can be waiting for replies at once (overlap).
"""

import fcntl
import os
import time

LOCK_PATH = os.path.join(config.PROJECT_ROOT, ".mb_rate_limit.lock")

# Minimum gap between ANY two MusicBrainz requests from this machine (seconds).
GLOBAL_MIN_INTERVAL = 1.05


def _read(f):
    f.seek(0)
    try:
        return float(f.read().strip() or 0)
    except ValueError:
        return 0.0


def _write(f, value):
    f.seek(0)
    f.truncate()
    f.write(repr(value))
    f.flush()


def acquire(min_interval=GLOBAL_MIN_INTERVAL):
    """Block until this process may send its next MusicBrainz request."""
    interval = max(GLOBAL_MIN_INTERVAL, float(min_interval or 0))
    with open(LOCK_PATH, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)       # waiters queue here, so callers take turns (round robin)
        try:
            next_slot = _read(f)
            now = time.time()
            if next_slot > now:
                time.sleep(next_slot - now)
            _write(f, time.time() + interval)
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def penalize(seconds):
    """MusicBrainz said slow down (HTTP 503/429): push everyone's next slot back."""
    with open(LOCK_PATH, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            _write(f, max(_read(f), time.time() + seconds))
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
