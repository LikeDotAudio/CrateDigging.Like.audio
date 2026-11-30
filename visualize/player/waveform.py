"""
Waveform peaks on the server — for songs the browser can't read itself (YouTube streams are cross-origin; very large
WAV/FLAC files are too big to decode in the page). ffmpeg decodes once; the result is cached on disk.

peaks(source, key)  source = a local file path or a stream URL; key = a stable id for the cache
Returns {"dur": seconds, "rate": bins per second, "L", "Ln", "R", "Rn"} — each a base64 string of uint8 (0–255):
the biggest positive (L, R) and negative (Ln, Rn) swing of each channel per bin.
"""
import base64
import hashlib
import json
import os
import subprocess
import threading

import numpy as np

import config

RATE = 60                       # bins per second (same as the page's own decoder)
SAMPLE_HZ = 6000                # decode at a low rate: plenty for a 60-per-second envelope
CACHE_DIR = os.path.join(config.PROJECT_ROOT, "data", "cache", "waveforms")
_locks = {}
_guard = threading.Lock()


def _path(key):
    return os.path.join(CACHE_DIR, hashlib.sha1(key.encode("utf-8", "ignore")).hexdigest() + ".json")


def cached(key):
    try:
        with open(_path(key)) as fh:
            return json.load(fh)
    except Exception:
        return None


def peaks(source, key, timeout=90):
    hit = cached(key)
    if hit:
        return hit
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:                                  # two requests for the same song decode it once
        hit = cached(key)
        if hit:
            return hit
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", source, "-vn", "-ac", "2", "-ar", str(SAMPLE_HZ), "-f", "s16le", "-"]
        out = subprocess.run(cmd, capture_output=True, timeout=timeout).stdout
        if not out:
            raise RuntimeError("could not decode the audio")
        pcm = np.frombuffer(out[: len(out) // 4 * 4], dtype="<i2").reshape(-1, 2).astype(np.float32) / 32768.0
        step = SAMPLE_HZ // RATE
        n = len(pcm) // step
        blocks = pcm[: n * step].reshape(n, step, 2)
        pos = np.clip(blocks.max(axis=1), 0, 1)
        neg = np.clip(-blocks.min(axis=1), 0, 1)
        enc = lambda a: base64.b64encode((a * 255).astype(np.uint8).tobytes()).decode()
        data = {"dur": len(pcm) / SAMPLE_HZ, "rate": RATE, "L": enc(pos[:, 0]), "Ln": enc(neg[:, 0]),
                "R": enc(pos[:, 1]), "Rn": enc(neg[:, 1])}
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = _path(key) + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, _path(key))
        return data
