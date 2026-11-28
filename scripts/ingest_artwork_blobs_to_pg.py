#!/usr/bin/env python3
"""
Ingest Cover Artwork Blobs directly into PostgreSQL cratedigging.cover_artwork.
Reads cover files from disk, populates BYTEA image_blob, mime_type, album_id, and release_id.
"""

import os
import sys
import glob
import json
import time
import psycopg2
from psycopg2.extras import RealDictCursor

# Connect configuration
DB_CONFIG = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": int(os.environ.get("PGPORT", 5432)),
    "dbname": os.environ.get("PGDATABASE", "cratedigging"),
    "user": os.environ.get("PGUSER", "cratedigger"),
    "password": os.environ.get("PGPASSWORD", "musiccrate")
}

def resolve_cover_path(cp):
    """Resolve file path on disk, handling normalized or renamed cover art files."""
    if os.path.exists(cp):
        return cp
    folder = os.path.dirname(cp)
    base = os.path.basename(cp)
    if not os.path.exists(folder):
        return None
        
    # Check album cover pattern
    if "album.COVER.jpg" in base:
        album_covers = glob.glob(os.path.join(folder, "*.Album.Cover.jpg"))
        if album_covers:
            return album_covers[0]
            
    # Check song cover pattern
    clean_name = base.replace(".mp3.COVER.jpg", "").replace(".COVER.jpg", "")
    candidates = [f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    for c in candidates:
        if clean_name.lower() in c.lower() or c.lower().endswith(base.lower()):
            return os.path.join(folder, c)
            
    if candidates:
        for c in candidates:
            if "album.cover" in c.lower() or "cover" in c.lower():
                return os.path.join(folder, c)
        return os.path.join(folder, candidates[0])
        
    return None

def get_mime_type(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".png":
        return "image/png"
    elif ext == ".webp":
        return "image/webp"
    elif ext == ".gif":
        return "image/gif"
    return "image/jpeg"

def ingest_artwork_blobs():
    print("=" * 70)
    print("PostgreSQL Artwork Blob Ingestion Engine")
    print("=" * 70)
    start_time = time.time()
    
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    # 1. Fetch all records from cratedigging.cover_artwork
    cur.execute("""
        SELECT id, cover_path, artist, album, song_title, folder_path, audio_file,
               local_file_id, album_id, release_id
        FROM cratedigging.cover_artwork
        ORDER BY artist, album, id
    """)
    records = cur.fetchall()
    total_records = len(records)
    print(f"Found {total_records} records in cratedigging.cover_artwork.")
    
    # 2. Build album_id mapping for all unique (artist, album) pairs
    # Assign deterministic integer IDs (1..N)
    cur.execute("""
        SELECT DISTINCT artist, album 
        FROM cratedigging.cover_artwork 
        WHERE album IS NOT NULL AND album != ''
        ORDER BY artist, album
    """)
    album_pairs = cur.fetchall()
    album_id_map = {}
    for idx, row in enumerate(album_pairs, start=1):
        album_id_map[(row["artist"] or "", row["album"] or "")] = idx
    print(f"Mapped {len(album_id_map)} distinct album groupings to integer album_ids.")

    # 3. Read local_files lookup map by hdd_path and (artist, album)
    cur.execute("SELECT id, release_id, hdd_path, artist_name, album_name FROM cratedigging.local_files")
    local_files = cur.fetchall()
    lf_by_hdd = {}
    lf_by_album = {}
    for lf in local_files:
        if lf["hdd_path"]:
            lf_by_hdd[lf["hdd_path"]] = lf
        key = (lf["artist_name"] or "", lf["album_name"] or "")
        if key not in lf_by_album:
            lf_by_album[key] = lf

    # 4. Ingest blobs
    updated_count = 0
    total_bytes = 0
    batch_size = 50
    update_batch = []
    
    for r in records:
        rec_id = r["id"]
        cp = r["cover_path"]
        real_path = resolve_cover_path(cp)
        
        if not real_path or not os.path.exists(real_path):
            print(f"[Warning] Cannot resolve image for ID {rec_id}: {cp}")
            continue
            
        try:
            with open(real_path, "rb") as img_file:
                blob_bytes = img_file.read()
        except Exception as e:
            print(f"[Error] Failed reading {real_path}: {e}")
            continue
            
        byte_len = len(blob_bytes)
        total_bytes += byte_len
        mime_type = get_mime_type(real_path)
        
        # Determine album_id
        album_id = r["album_id"]
        if not album_id:
            album_id = album_id_map.get((r["artist"] or "", r["album"] or ""))
            
        # Determine release_id and local_file_id
        release_id = r["release_id"]
        local_file_id = r["local_file_id"]
        
        # Check audio_file match
        audio_path = os.path.join(r["folder_path"], r["audio_file"]) if (r["folder_path"] and r["audio_file"]) else None
        if audio_path and audio_path in lf_by_hdd:
            matched_lf = lf_by_hdd[audio_path]
            if not local_file_id:
                local_file_id = matched_lf["id"]
            if not release_id and matched_lf["release_id"]:
                release_id = matched_lf["release_id"]
        elif (r["artist"], r["album"]) in lf_by_album:
            matched_lf = lf_by_album[(r["artist"], r["album"])]
            if not local_file_id:
                local_file_id = matched_lf["id"]
            if not release_id and matched_lf["release_id"]:
                release_id = matched_lf["release_id"]
                
        # Check album.json if release_id still empty
        if not release_id and r["folder_path"]:
            album_json_path = os.path.join(r["folder_path"], "album.json")
            if os.path.exists(album_json_path):
                try:
                    with open(album_json_path, "r", encoding="utf-8") as ajf:
                        aj_data = json.load(ajf)
                        mb_info = aj_data.get("musicbrainz", {})
                        mbid = mb_info.get("release_mbid")
                        if mbid:
                            # If musicbrainz.release has it or can be looked up
                            cur.execute("SELECT id FROM musicbrainz.release WHERE gid = %s::uuid LIMIT 1", (mbid,))
                            row_mb = cur.fetchone()
                            if row_mb:
                                release_id = row_mb["id"]
                except Exception:
                    pass
                    
        update_batch.append((
            psycopg2.Binary(blob_bytes),
            mime_type,
            album_id,
            release_id,
            local_file_id,
            rec_id
        ))
        
        if len(update_batch) >= batch_size:
            cur.executemany("""
                UPDATE cratedigging.cover_artwork
                SET image_blob = %s,
                    mime_type = %s,
                    album_id = COALESCE(%s, album_id),
                    release_id = COALESCE(%s, release_id),
                    local_file_id = COALESCE(%s, local_file_id)
                WHERE id = %s
            """, update_batch)
            conn.commit()
            updated_count += len(update_batch)
            update_batch = []
            mb_ingested = total_bytes / (1024 * 1024)
            print(f"  -> Ingested {updated_count}/{total_records} covers ({mb_ingested:.2f} MB)...")
            
    if update_batch:
        cur.executemany("""
            UPDATE cratedigging.cover_artwork
            SET image_blob = %s,
                mime_type = %s,
                album_id = COALESCE(%s, album_id),
                release_id = COALESCE(%s, release_id),
                local_file_id = COALESCE(%s, local_file_id)
            WHERE id = %s
        """, update_batch)
        conn.commit()
        updated_count += len(update_batch)
        
    elapsed = time.time() - start_time
    total_mb = total_bytes / (1024 * 1024)
    print("=" * 70)
    print(f"✓ INGESTION COMPLETE:")
    print(f"  Total records updated: {updated_count} / {total_records}")
    print(f"  Total binary data ingested: {total_mb:.2f} MB ({total_bytes:,} bytes)")
    print(f"  Elapsed time: {elapsed:.2f} seconds ({total_mb / max(0.1, elapsed):.2f} MB/s)")
    print("=" * 70)
    
    # Verification query
    cur.execute("""
        SELECT 
            count(*) as total_rows,
            count(image_blob) as populated_blobs,
            count(album_id) as populated_album_ids,
            round(sum(length(image_blob)) / (1024.0 * 1024.0), 2) as total_blob_mb
        FROM cratedigging.cover_artwork;
    """)
    stats = cur.fetchone()
    print("PostgreSQL Database Verification Stats:")
    print(f"  Total Rows: {stats['total_rows']}")
    print(f"  Populated Blobs: {stats['populated_blobs']}")
    print(f"  Populated Album IDs: {stats['populated_album_ids']}")
    print(f"  Total In-DB Blob Size: {stats['total_blob_mb']} MB")
    
    cur.close()
    conn.close()

if __name__ == "__main__":
    ingest_artwork_blobs()
