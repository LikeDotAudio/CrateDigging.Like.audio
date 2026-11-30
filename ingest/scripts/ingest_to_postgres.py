#!/usr/bin/env python3
"""
High-Performance Ingestion Script for CrateDigging into PostgreSQL (MusicBrainz NGS + CrateDigging Assets).
Ingests:
1. 16 Physical Shelves & 952 Vinyl Records (Kallax Tower & Credenza)
2. 1,029 Extracted Cover Artwork Palettes & Metrics
3. 27 Online Playlists & Downloaded Tracks
4. 68,353 Master Library Tracks from CSV into cratedigging.local_files and musicbrainz.recording
5. Seeds cratedigging.crawler_queue for continuous MusicBrainz background enrichment
"""

import os
import sys
import csv
import json
import sqlite3
import time
import psycopg2
from psycopg2.extras import execute_values

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "cratedigging",
    "user": "cratedigger",
    "password": "musiccrate"
}

BASE_DIR = "/home/anthony/Music/CrateDigging.Like.audio"

def get_pg_conn():
    return psycopg2.connect(**DB_CONFIG)

def ingest_shelves_and_records(pg_conn):
    print("\n--- 3. Ingesting Physical Shelves & Records (16 Cubbies) ---")
    cur = pg_conn.cursor()
    shelves_dir = os.path.join(BASE_DIR, "record collection")
    
    shelves_data = []
    records_data = []
    
    # Tower: 01-08 (4 rows x 2 cols)
    # Credenza: 09-16 (2 rows x 4 cols: Top 09-12, Bottom 13-16)
    for i in range(1, 17):
        shelf_id = f"Shelf {i:02d}"
        if i <= 8:
            unit = "tower"
            # 01 left, 02 right, 03 left, 04 right...
            grid_row = (i - 1) // 2 + 1
            grid_col = ((i - 1) % 2) + 1
        else:
            unit = "credenza"
            # 09-12 top (row 1, cols 1-4), 13-16 bottom (row 2, cols 1-4)
            grid_row = 1 if i <= 12 else 2
            grid_col = ((i - 9) % 4) + 1
            
        shelf_file = os.path.join(shelves_dir, shelf_id, "shelf.json")
        photo_path = None
        needs_redo = False
        
        if os.path.exists(shelf_file):
            try:
                with open(shelf_file, "r", encoding="utf-8") as sf:
                    sd = json.load(sf)
                    photos = sd.get("photos", [])
                    photo_path = photos[0] if photos else None
                    albums = sd.get("albums", [])
                    for rec in albums:
                        pos = rec.get("position", 1)
                        spine = rec.get("spine_text") or ""
                        art = rec.get("artist")
                        tit = rec.get("title")
                        cat = rec.get("catalog_number")
                        lbl = rec.get("label")
                        notes = rec.get("notes")
                        conf = rec.get("confidence") or "unidentified"
                        user_edited = bool(rec.get("user_edited", False))
                        records_data.append((shelf_id, pos, spine, art, tit, cat, lbl, notes, conf, user_edited))
            except Exception as e:
                print(f"Error reading {shelf_file}: {e}")
                
        shelves_data.append((shelf_id, unit, grid_row, grid_col, photo_path, needs_redo))
        
    # cur.execute("TRUNCATE cratedigging.physical_records, cratedigging.physical_shelves CASCADE;")
    execute_values(
        cur,
        "INSERT INTO cratedigging.physical_shelves (id, unit, grid_row, grid_col, photo_path, needs_redo) VALUES %s",
        shelves_data
    )
    execute_values(
        cur,
        """INSERT INTO cratedigging.physical_records 
           (shelf_id, position, spine_text, artist, title, catalog_number, label, notes, confidence, user_edited) 
           VALUES %s""",
        records_data
    )
    pg_conn.commit()
    print(f"✓ Ingested {len(shelves_data)} shelves and {len(records_data)} physical vinyl records.")

def ingest_cover_artwork(pg_conn):
    print("\n--- 2. Ingesting Cover Artwork & Dominant Color Palettes ---")
    sqlite_path = os.path.join(BASE_DIR, "data/databases/cover_artwork.db")
    if not os.path.exists(sqlite_path):
        sqlite_path = os.path.join(BASE_DIR, "cover_artwork.db")
        
    sq_conn = sqlite3.connect(sqlite_path)
    sq_conn.row_factory = sqlite3.Row
    rows = sq_conn.execute("SELECT * FROM cover_artwork").fetchall()
    
    art_data = []
    for r in rows:
        pal = r["palette_json"]
        if not pal:
            pal = "[]"
        art_data.append((
            r["cover_path"], r["cover_type"], r["artist"], r["album"], r["song_title"],
            r["width"], r["height"], r["file_size"], r["dominant_hex"],
            r["rgb_r"], r["rgb_g"], r["rgb_b"], r["hue"], r["saturation"], r["brightness"],
            r["color_family"], pal
        ))
        
    cur = pg_conn.cursor()
    # cur.execute("TRUNCATE cratedigging.cover_artwork CASCADE;")
    execute_values(
        cur,
        """INSERT INTO cratedigging.cover_artwork (
            cover_path, cover_type, artist, album, song_title,
            width, height, file_size_bytes, dominant_hex,
            rgb_r, rgb_g, rgb_b, hue, saturation, brightness,
            color_family, palette
        ) VALUES %s ON CONFLICT (cover_path) DO NOTHING""",
        art_data
    )
    pg_conn.commit()
    sq_conn.close()
    print(f"✓ Ingested {len(art_data)} cover artwork records with color palettes.")

def ingest_online_playlists(pg_conn):
    print("\n--- 3. Ingesting Online Playlists & Tracks ---")
    cur = pg_conn.cursor()
    # cur.execute("TRUNCATE cratedigging.online_playlist_tracks, cratedigging.online_playlists CASCADE;")
    
    meta_dir = "/home/anthony/Music/ONLINE PLAYLISTS/metadata"
    pl_data = []
    track_data = []
    
    if os.path.exists(meta_dir):
        for f in os.listdir(meta_dir):
            if not f.endswith(".json"):
                continue
            fpath = os.path.join(meta_dir, f)
            try:
                with open(fpath, "r", encoding="utf-8") as fh:
                    d = json.load(fh)
                    title = d.get("playlist_title") or os.path.splitext(f)[0]
                    url = d.get("url") or ""
                    channel = d.get("uploader") or d.get("channel") or ""
                    tracks = d.get("tracks", [])
                    pid = d.get("playlist_id") or os.path.splitext(f)[0]
                    pl_data.append((pid, title, url, channel, len(tracks), fpath))
                    
                    for t in tracks:
                        vid = t.get("id") or ""
                        ttitle = t.get("title") or "Untitled"
                        up = t.get("uploader") or channel
                        dur = t.get("duration") or 0
                        turl = t.get("url") or f"https://www.youtube.com/watch?v={vid}"
                        dl = bool(t.get("downloaded", False))
                        loc = t.get("local_path")
                        surl = t.get("stream_url")
                        curl = t.get("cover_url")
                        track_data.append((pid, vid, ttitle, up, dur, turl, dl, loc, surl, curl))
            except Exception as e:
                print(f"Error parsing playlist {f}: {e}")
                
    if pl_data:
        execute_values(
            cur,
            "INSERT INTO cratedigging.online_playlists (id, title, url, channel, total_items, metadata_path) VALUES %s ON CONFLICT (id) DO UPDATE SET total_items=excluded.total_items",
            pl_data
        )
    if track_data:
        execute_values(
            cur,
            """INSERT INTO cratedigging.online_playlist_tracks 
               (playlist_id, video_id, title, uploader, duration_seconds, url, downloaded, local_path, stream_url, cover_url) 
               VALUES %s""",
            track_data
        )
    pg_conn.commit()
    print(f"✓ Ingested {len(pl_data)} online playlists and {len(track_data)} playlist tracks.")

def ingest_master_library(pg_conn):
    print("\n--- 4. Ingesting Master Library CSV (68,353 Tracks) ---")
    csv_path = os.path.join(BASE_DIR, "all_songs_master_library.csv")
    exact_path = os.path.join(BASE_DIR, "exact_file_matches.csv")
    
    exact_paths = set()
    if os.path.exists(exact_path):
        with open(exact_path, "r", encoding="utf-8", errors="replace") as ef:
            reader = csv.DictReader(ef)
            for row in reader:
                gp = row.get("GDrive Path")
                hp = row.get("HDD Path")
                if gp: exact_paths.add(gp)
                if hp: exact_paths.add(hp)
    print(f"Loaded {len(exact_paths)} exact match reference paths.")
    
    cur = pg_conn.cursor()
    # cur.execute("TRUNCATE cratedigging.local_files CASCADE;")
    
    batch = []
    total = 0
    start_time = time.time()
    
    with open(csv_path, "r", encoding="utf-8", errors="replace") as cf:
        reader = csv.DictReader(cf)
        for row in reader:
            song = (row.get("Song Title") or "").strip()
            artist = (row.get("Artist") or "Unknown Artist").strip()
            album = (row.get("Album") or "").strip()
            status = (row.get("Status") or "HDD Only").strip().lower().replace(" ", "_")
            gpath = row.get("GDrive Path") or None
            hpath = row.get("HDD Path") or None
            
            try:
                gmb = float(row.get("GDrive Size (MB)") or 0.0)
            except ValueError:
                gmb = 0.0
            try:
                hmb = float(row.get("HDD Size (MB)") or 0.0)
            except ValueError:
                hmb = 0.0
                
            fmt = None
            sample_p = hpath or gpath or ""
            if "." in sample_p:
                fmt = sample_p.split(".")[-1].lower()[:30]
                
            is_exact = (gpath in exact_paths or hpath in exact_paths or status in ("in_both", "both"))
            
            batch.append((
                song, artist, album, status, is_exact, hpath, gpath, fmt, gmb, hmb
            ))
            total += 1
            
            if len(batch) >= 5000:
                execute_values(
                    cur,
                    """INSERT INTO cratedigging.local_files 
                       (song_title, artist_name, album_name, status, exact_match, hdd_path, gdrive_path, format, gdrive_size_mb, hdd_size_mb) 
                       VALUES %s ON CONFLICT (hdd_path) DO NOTHING""",
                    batch
                )
                pg_conn.commit()
                print(f"  -> Ingested {total:,} tracks ({time.time() - start_time:.1f}s)...")
                batch = []
                
        if batch:
            execute_values(
                cur,
                """INSERT INTO cratedigging.local_files 
                   (song_title, artist_name, album_name, status, exact_match, hdd_path, gdrive_path, format, gdrive_size_mb, hdd_size_mb) 
                   VALUES %s ON CONFLICT (hdd_path) DO NOTHING""",
                batch
            )
            pg_conn.commit()
            
    elapsed = time.time() - start_time
    print(f"✓ Ingested {total:,} master library tracks in {elapsed:.1f}s ({total/elapsed:.0f} rows/sec).")

def seed_crawler_queue(pg_conn):
    print("\n--- 5. Seeding MusicBrainz Crawler Queue for Background Workers ---")
    cur = pg_conn.cursor()
    # cur.execute("TRUNCATE cratedigging.crawler_queue CASCADE;")
    
    # Queue distinct artist/title combinations that need MB lookup
    seed_sql = """
        INSERT INTO cratedigging.crawler_queue (entity_type, entity_id, query_payload, priority, status)
        SELECT 
            'recording' AS entity_type,
            id AS entity_id,
            jsonb_build_object('artist', artist_name, 'title', song_title, 'album', album_name) AS query_payload,
            CASE WHEN status = 'in_both' THEN 1 ELSE 5 END AS priority,
            'pending' AS status
        FROM cratedigging.local_files
        WHERE song_title != '' AND artist_name NOT IN ('', 'Unknown Artist')
        LIMIT 5000;
    """
    cur.execute(seed_sql)
    pg_conn.commit()
    
    cur.execute("SELECT COUNT(*) FROM cratedigging.crawler_queue;")
    cnt = cur.fetchone()[0]
    print(f"✓ Seeded {cnt:,} pending enrichment items in cratedigging.crawler_queue.")

if __name__ == "__main__":
    print("==================================================================")
    print("Starting Bulk Migration to PostgreSQL (MusicBrainz NGS Structure)")
    print("==================================================================")
    conn = get_pg_conn()
    try:
        cur = conn.cursor()
        print("Clearing tables for fresh ingestion...")
        cur.execute("""
            TRUNCATE cratedigging.physical_records, cratedigging.physical_shelves,
                     cratedigging.online_playlist_tracks, cratedigging.online_playlists,
                     cratedigging.cover_artwork, cratedigging.crawler_queue,
                     cratedigging.local_files CASCADE;
        """)
        conn.commit()

        ingest_master_library(conn)
        ingest_cover_artwork(conn)
        ingest_shelves_and_records(conn)
        ingest_online_playlists(conn)
        seed_crawler_queue(conn)
        print("\n==================================================================")
        print("MIGRATION COMPLETED SUCCESSFULLY!")
        print("==================================================================")
    finally:
        conn.close()
