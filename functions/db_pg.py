#!/usr/bin/env python3
"""
PostgreSQL Unified Database Connection & Helper Module for CrateDigging.
Handles pooled/direct connections, transactions, and common helpers for all workers:
- Cover Art Worker
- MusicBrainz Library Crawler
- Pipeline Queue & Sort Worker
- Playlist Downloader
"""

import os
import sys
import json
import logging
from contextlib import contextmanager
import psycopg2
from psycopg2.extras import RealDictCursor, execute_values

DB_CONFIG = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": int(os.environ.get("PGPORT", 5432)),
    "dbname": os.environ.get("PGDATABASE", "cratedigging"),
    "user": os.environ.get("PGUSER", "cratedigger"),
    "password": os.environ.get("PGPASSWORD", "musiccrate")
}

def get_connection():
    """Returns a raw psycopg2 connection to PostgreSQL."""
    return psycopg2.connect(**DB_CONFIG)

@contextmanager
def get_db_cursor(commit=True, dict_cursor=False):
    """
    Context manager that yields a cursor and automatically commits (or rolls back on error)
    and closes the connection.
    """
    conn = get_connection()
    cursor_factory = RealDictCursor if dict_cursor else None
    cur = conn.cursor(cursor_factory=cursor_factory)
    try:
        yield cur
        if commit:
            conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

def execute_query(sql, params=None, commit=True):
    """Executes a single SQL query."""
    with get_db_cursor(commit=commit) as cur:
        cur.execute(sql, params or ())
        return cur.rowcount

def query_all(sql, params=None, as_dict=True):
    """Fetches all rows for a given SQL query."""
    with get_db_cursor(commit=False, dict_cursor=as_dict) as cur:
        cur.execute(sql, params or ())
        return cur.fetchall()

def query_one(sql, params=None, as_dict=True):
    """Fetches a single row for a given SQL query."""
    with get_db_cursor(commit=False, dict_cursor=as_dict) as cur:
        cur.execute(sql, params or ())
        return cur.fetchone()

def init_all_tables():
    """Ensures all worker tables and extensions are present in PostgreSQL."""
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
            CREATE INDEX IF NOT EXISTS idx_pipe_queue_src ON cratedigging.pipeline_queue(src_path);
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
