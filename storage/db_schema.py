#!/usr/bin/env python3
"""
One-time schema initialisation helpers (audit D-05 / P12).

Modules that own DDL (CREATE TABLE / CREATE INDEX IF NOT EXISTS ...) wrap it with
ensure_schema_once(name, fn) so the DDL runs at most once per process instead of
on every request. Thread-safe; if fn raises, it is retried on the next call.
"""

import os
import threading

_done = set()
_lock = threading.Lock()
_pid = os.getpid()


def ensure_schema_once(name, fn, *args, **kwargs):
    """Runs fn(*args, **kwargs) the first time `name` is requested in this process. Returns True if it ran."""
    global _pid
    if os.getpid() != _pid:  # forked child: re-run DDL lazily in the new process
        with _lock:
            if os.getpid() != _pid:
                _done.clear()
                _pid = os.getpid()
    if name in _done:
        return False
    with _lock:
        if name in _done:
            return False
        fn(*args, **kwargs)
        _done.add(name)
        return True


def reset_schema_flag(name=None):
    """Forgets that `name` (or everything) ran, e.g. after a DB reset in tests."""
    with _lock:
        if name is None:
            _done.clear()
        else:
            _done.discard(name)
