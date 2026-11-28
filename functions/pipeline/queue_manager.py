#!/usr/bin/env python3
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
Work Queue Manager for MUSIC SORT (PostgreSQL Primary + CrateDigging Unified DB).
Manages PostgreSQL `cratedigging.pipeline_queue` for background processing.
"""

import os
import sys
import sqlite3
import pandas as pd
import json

try:
    from functions.db_pg import get_connection, query_all, query_one, execute_query, get_db_cursor, init_all_tables
    PG_AVAILABLE = True
except Exception:
    PG_AVAILABLE = False

DB_PATH = os.path.join(config.PROJECT_ROOT, "music_sort_queue.db")

def init_db(db_path=DB_PATH):
    if PG_AVAILABLE:
        try:
            init_all_tables()
            return
        except Exception:
            pass

    # SQLite fallback
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS work_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                size_bytes INTEGER,
                gdrive_verified_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

def add_items_from_csv(csv_path=None, db_path=DB_PATH):
    if csv_path is None:
        csv_path = os.path.join(config.PROJECT_ROOT, "missing_itunes_songs_to_upload.csv")
    init_db(db_path)
    if not os.path.exists(csv_path):
        print(f"Error: CSV {csv_path} does not exist.")
        return 0

    df = pd.read_csv(csv_path)
    added = 0

    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=True) as cur:
                for _, row in df.iterrows():
                    src_path = row['src_path']
                    if not os.path.exists(src_path):
                        continue
                    sz = int(row.get('size_bytes', os.path.getsize(src_path)))
                    cur.execute("""
                        INSERT INTO cratedigging.pipeline_queue (src_path, raw_artist, raw_album, raw_title, size_bytes, status)
                        VALUES (%s, %s, %s, %s, %s, 'PENDING')
                        ON CONFLICT (src_path) DO NOTHING;
                    """, (src_path, row['artist'], row['album'], row['title'], sz))
                    if cur.rowcount > 0:
                        added += 1
            print(f"Added {added} new items to PostgreSQL pipeline_queue from {csv_path}.")
            return added
        except Exception as e:
            print(f"[Warning] PostgreSQL queue insert error: {e}")

    # Fallback to SQLite
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        for _, row in df.iterrows():
            src_path = row['src_path']
            if not os.path.exists(src_path):
                continue
            sz = int(row.get('size_bytes', os.path.getsize(src_path)))
            cur.execute("""
                INSERT OR IGNORE INTO work_queue (src_path, raw_artist, raw_album, raw_title, size_bytes, status)
                VALUES (?, ?, ?, ?, ?, 'PENDING')
            """, (src_path, row['artist'], row['album'], row['title'], sz))
            if cur.rowcount > 0:
                added += 1
        conn.commit()
    print(f"Added {added} new items to work queue from {csv_path}.")
    return added

def add_custom_track(src_path, artist="", album="", title="", db_path=DB_PATH):
    init_db(db_path)
    if not os.path.exists(src_path):
        print(f"File not found: {src_path}")
        return False
    sz = os.path.getsize(src_path)

    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=True) as cur:
                cur.execute("""
                    INSERT INTO cratedigging.pipeline_queue (src_path, raw_artist, raw_album, raw_title, size_bytes, status)
                    VALUES (%s, %s, %s, %s, %s, 'PENDING')
                    ON CONFLICT (src_path) DO UPDATE SET
                        raw_artist = EXCLUDED.raw_artist,
                        raw_album = EXCLUDED.raw_album,
                        raw_title = EXCLUDED.raw_title,
                        size_bytes = EXCLUDED.size_bytes,
                        status = 'PENDING';
                """, (src_path, artist, album, title, sz))
            print(f"Enqueued in PostgreSQL: {src_path}")
            return True
        except Exception as e:
            print(f"[Warning] PostgreSQL enqueue error: {e}")

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO work_queue (src_path, raw_artist, raw_album, raw_title, size_bytes, status)
            VALUES (?, ?, ?, ?, ?, 'PENDING')
        """, (src_path, artist, album, title, sz))
        conn.commit()
    print(f"Enqueued: {src_path}")
    return True

def get_queue_summary(db_path=DB_PATH):
    init_db(db_path)
    if PG_AVAILABLE:
        try:
            with get_db_cursor(commit=False, dict_cursor=True) as cur:
                cur.execute("SELECT status, count(*) as c FROM cratedigging.pipeline_queue GROUP BY status")
                counts = {r["status"]: r["c"] for r in cur.fetchall()}
                cur.execute("SELECT count(*) as total FROM cratedigging.pipeline_queue")
                total = cur.fetchone()["total"]
            return {
                "total": total,
                "pending": counts.get("PENDING", 0),
                "processing": counts.get("PROCESSING", 0),
                "completed": counts.get("VERIFIED_DELETED", 0) + counts.get("COMPLETED", 0),
                "failed": counts.get("FAILED", 0),
                "counts_by_status": counts
            }
        except Exception:
            pass

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT status, count(*) FROM work_queue GROUP BY status")
        counts = dict(cur.fetchall())
        cur.execute("SELECT count(*) FROM work_queue")
        total = cur.fetchone()[0]
    return {
        "total": total,
        "pending": counts.get("PENDING", 0),
        "processing": counts.get("PROCESSING", 0),
        "completed": counts.get("VERIFIED_DELETED", 0) + counts.get("COMPLETED", 0),
        "failed": counts.get("FAILED", 0),
        "counts_by_status": counts
    }

def print_status(db_path=DB_PATH):
    s = get_queue_summary(db_path)
    print("=" * 50)
    print("MUSIC SORT - WORK QUEUE STATUS (PostgreSQL + Unified DB)")
    print("=" * 50)
    print(f"Total Work Items:   {s['total']:,}")
    print(f"Pending:            {s['pending']:,}")
    print(f"Processing:         {s['processing']:,}")
    print(f"Verified & Deleted: {s['completed']:,}")
    print(f"Failed:             {s['failed']:,}")
    print("-" * 50)
    print("Status Breakdown:", s['counts_by_status'])
    print("=" * 50)

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print_status()
    elif cmd == "add-missing-itunes":
        add_items_from_csv()
        print_status()
    elif cmd == "add-file" and len(sys.argv) > 2:
        add_custom_track(sys.argv[2])
    else:
        print("Usage: python3 queue_manager.py [status | add-missing-itunes | add-file <path>]")
