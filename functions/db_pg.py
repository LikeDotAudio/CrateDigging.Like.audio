#!/usr/bin/env python3
"""
PostgreSQL Unified Database Connection & Helper Module for CrateDigging.
Handles pooled/direct connections, transactions, and common helpers for all workers:
- Cover Art Worker
- MusicBrainz Library Crawler
- Pipeline Queue & Sort Worker
- Playlist Downloader

Connections come from a per-process psycopg2 ThreadedConnectionPool (D-05).
"""

import os
import re
import sys
import json
import logging
import threading
import time
from contextlib import contextmanager
import psycopg2
import psycopg2.extensions
from psycopg2 import pool as _pg_pool
from psycopg2.extras import RealDictCursor, execute_values

logger = logging.getLogger(__name__)

# Password comes from the environment. The literal default is a temporary
# fallback only, kept so the running app/workers don't break (audit B-01).
DB_CONFIG = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": int(os.environ.get("PGPORT", 5432)),
    "dbname": os.environ.get("PGDATABASE", "cratedigging"),
    "user": os.environ.get("PGUSER", "cratedigger"),
    "password": os.environ.get("CRATE_PG_PASSWORD") or os.environ.get("PGPASSWORD") or "musiccrate",
}

POOL_MINCONN = 1
POOL_MAXCONN = int(os.environ.get("CRATE_PG_POOL_MAX", 20))
# psycopg2 closes any returned connection once `minconn` are idle, so after creating the
# pool (which opens POOL_MINCONN) we raise that threshold to keep a few warm connections.
POOL_IDLE_KEEP = int(os.environ.get("CRATE_PG_POOL_IDLE", 5))

_pool = None
_pool_pid = None
_pool_lock = threading.Lock()
_last_exhausted_warning = 0.0


def _get_pool():
    """Returns this process's pool, creating it lazily (and again after fork)."""
    global _pool, _pool_pid
    pid = os.getpid()
    if _pool is not None and _pool_pid == pid:
        return _pool
    with _pool_lock:
        if _pool is None or _pool_pid != pid:
            # After a fork the parent's pool must not be closed or reused here.
            _pool = _pg_pool.ThreadedConnectionPool(POOL_MINCONN, POOL_MAXCONN, **DB_CONFIG)
            _pool.minconn = max(POOL_MINCONN, min(POOL_IDLE_KEEP, POOL_MAXCONN))
            _pool_pid = pid
    return _pool


def _acquire():
    """Returns (raw_connection, pooled_flag). Falls back to a direct connection if the pool is full."""
    p = _get_pool()
    for _ in range(3):
        try:
            conn = p.getconn()
        except _pg_pool.PoolError:
            global _last_exhausted_warning
            now = time.monotonic()
            if now - _last_exhausted_warning > 60:
                _last_exhausted_warning = now
                logger.warning("db_pg: connection pool exhausted (max %s); using direct connections", POOL_MAXCONN)
            return psycopg2.connect(**DB_CONFIG), False
        if conn.closed:
            p.putconn(conn, close=True)
            continue
        return conn, True
    return psycopg2.connect(**DB_CONFIG), False


def _release(conn, pooled, broken=False):
    """Returns a connection to the pool in a clean state (or closes it)."""
    if conn is None:
        return
    if not pooled:
        try:
            conn.close()
        except Exception:
            pass
        return
    p = _pool if _pool_pid == os.getpid() else None
    if p is None:
        try:
            conn.close()
        except Exception:
            pass
        return
    close = broken or bool(conn.closed)
    if close:
        _discard_idle()
    if not close:
        try:
            if conn.info.transaction_status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                conn.rollback()
            if conn.autocommit:
                conn.autocommit = False
        except Exception:
            close = True
    try:
        p.putconn(conn, close=close)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


def _discard_idle():
    """Closes every idle pooled connection (after one is found dead, e.g. a Postgres restart, the rest usually are too)."""
    p = _pool if _pool_pid == os.getpid() else None
    if p is None:
        return
    with p._lock:
        idle = list(p._pool)
        del p._pool[:]
    for c in idle:
        try:
            c.close()
        except Exception:
            pass


def _is_broken(exc):
    return isinstance(exc, (psycopg2.OperationalError, psycopg2.InterfaceError))


class PooledConnection:
    """
    Thin proxy around a pooled psycopg2 connection.
    - close() returns it to the pool (idempotent).
    - `with get_connection() as conn:` commits/rolls back like psycopg2 and then
      returns the connection to the pool at the end of the block.
    - Dropped without close(), it is returned when garbage-collected.
    """

    def __init__(self, conn, pooled):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_pooled", pooled)
        object.__setattr__(self, "_released", False)

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        setattr(self._conn, name, value)

    def close(self):
        if not self._released:
            object.__setattr__(self, "_released", True)
            _release(self._conn, self._pooled)

    @property
    def closed(self):
        return 1 if self._released else self._conn.closed

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        broken = False
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                try:
                    self._conn.rollback()
                except Exception:
                    broken = True  # keep the original exception; just discard this connection
        except Exception:
            broken = True
            raise
        finally:
            if not self._released:
                object.__setattr__(self, "_released", True)
                _release(self._conn, self._pooled, broken=broken or (exc is not None and _is_broken(exc)))
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def get_connection():
    """Returns a pooled PostgreSQL connection. Call close() (or use `with`) to return it to the pool."""
    conn, pooled = _acquire()
    return PooledConnection(conn, pooled)


@contextmanager
def get_db_cursor(commit=True, dict_cursor=False):
    """
    Context manager that yields a cursor and automatically commits (or rolls back on error)
    and returns the connection to the pool.
    """
    conn, pooled = _acquire()
    broken = False
    cursor_factory = RealDictCursor if dict_cursor else None
    cur = None
    try:
        cur = conn.cursor(cursor_factory=cursor_factory)
        yield cur
        if commit:
            conn.commit()
    except Exception as e:
        broken = _is_broken(e) or bool(conn.closed)
        try:
            conn.rollback()
        except Exception:
            broken = True
        raise
    finally:
        if cur is not None:
            try:
                cur.close()
            except Exception:
                pass
        _release(conn, pooled, broken=broken)


_LEADING_JUNK = re.compile(r"^(\s+|--[^\n]*\n?|/\*.*?\*/|\()+", re.S)
_DML_IN_CTE = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+[\w.\"]+\s+SET|DELETE\s+FROM|MERGE\s+INTO)\b", re.I)


def _assert_read_only(sql):
    """query_one/query_all never commit, so refuse anything that would write (audit D-01)."""
    text = sql.decode() if isinstance(sql, bytes) else str(sql)
    body = _LEADING_JUNK.sub("", text)
    head = body.split(None, 1)[0].upper() if body.strip() else ""
    if head == "SELECT" or (head == "WITH" and not _DML_IN_CTE.search(body)):
        return
    raise ValueError(
        "query_one/query_all are read-only (SELECT/WITH only) and never commit; "
        "use get_db_cursor(commit=True) or execute_query() for writes. Got: %r" % text.strip()[:80]
    )


def execute_query(sql, params=None, commit=True):
    """Executes a single SQL query."""
    with get_db_cursor(commit=commit) as cur:
        cur.execute(sql, params or ())
        return cur.rowcount

def _read(sql, params, as_dict, fetch):
    """Runs a read-only query; retries once if a pooled connection turned out to be dead."""
    _assert_read_only(sql)
    for attempt in (1, 2):
        try:
            with get_db_cursor(commit=False, dict_cursor=as_dict) as cur:
                cur.execute(sql, params or ())
                return fetch(cur)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            if attempt == 2:
                raise
            logger.info("db_pg: retrying read on a fresh connection after a dropped one")

def query_all(sql, params=None, as_dict=True):
    """Fetches all rows for a given read-only (SELECT/WITH) SQL query."""
    return _read(sql, params, as_dict, lambda cur: cur.fetchall())

def query_one(sql, params=None, as_dict=True):
    """Fetches a single row for a given read-only (SELECT/WITH) SQL query."""
    return _read(sql, params, as_dict, lambda cur: cur.fetchone())

def init_all_tables():
    """Ensures all worker tables and extensions are present (DDL runs once per process)."""
    from functions.db_schema import ensure_schema_once
    ensure_schema_once("db_pg.worker_tables", _create_all_tables)


def _create_all_tables():
    """Creates all worker tables and extensions in PostgreSQL."""
    with get_db_cursor(commit=True) as cur:
        # 1. Pipeline Queue Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cratedigging.pipeline_queue (
                id SERIAL PRIMARY KEY,
                src_path TEXT UNIQUE,
                raw_artist TEXT,
                raw_album TEXT,
                raw_title TEXT,
                canonical_artist TEXT,
                canonical_album TEXT,
                canonical_title TEXT,
                release_year TEXT,
                track_num TEXT,
                dest_rel_path TEXT,
                status TEXT DEFAULT 'PENDING',
                error_message TEXT,
                size_bytes BIGINT,
                gdrive_verified_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_pipe_queue_status ON cratedigging.pipeline_queue(status);
            -- src_path is already indexed by its UNIQUE constraint (idx_pipe_queue_src dropped, D-07)
        """)

        # 2. Worker State Key-Value Table for persistent heartbeat / telemetry
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cratedigging.worker_telemetry (
                worker_name VARCHAR(100) PRIMARY KEY,
                pid INT,
                status VARCHAR(50),
                current_job JSONB,
                last_heartbeat TIMESTAMPTZ DEFAULT NOW(),
                metrics JSONB DEFAULT '{}'::jsonb
            );
        """)

        # 3. Compatibility View for work_queue
        cur.execute("""
            CREATE OR REPLACE VIEW public.v_work_queue AS
            SELECT * FROM cratedigging.pipeline_queue;
        """)

if __name__ == "__main__":
    init_all_tables()
    print("PostgreSQL worker tables and telemetry schema verified.")
