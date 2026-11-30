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
Batch Sidecar JSON Generator
Recursively traverses audio folders and creates `<filename>.json` sidecars
for all audio files, pulling audio properties and MusicBrainz data from cache.
"""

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
import time
import sqlite3
import json
from process.sidecars.sidecar_utility import write_sidecar, write_lyrics_sidecar, write_album_sidecar, AUDIO_EXTS

DB_PATH = os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db")

def load_mb_cache_index():
    cache_map = {}
    if os.path.exists(DB_PATH):
        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT raw_artist, raw_title, canonical_artist, canonical_album, canonical_title, release_date, recording_mbid, release_mbid, genres
                FROM mb_song_analysis WHERE match_found = 1
            """)
            for row in cur.fetchall():
                key = f"{str(row[0]).strip().lower()}::{str(row[1]).strip().lower()}"
                cache_map[key] = {
                    "artist": row[2],
                    "album": row[3],
                    "title": row[4],
                    "release_date": row[5],
                    "recording_mbid": row[6],
                    "release_mbid": row[7],
                    "genres": json.loads(row[8]) if row[8] else []
                }
    return cache_map

def process_directory(target_dir: str, generate_lyrics: bool = True):
    if not os.path.exists(target_dir):
        print(f"Directory not found: {target_dir}")
        return

    print("=" * 60)
    print(f"BATCH SIDECAR & LYRICS GENERATOR")
    print(f"Target Directory: {target_dir}")
    print(f"Generate Lyrics Sidecars: {generate_lyrics}")
    print("=" * 60)

    print("Loading MusicBrainz cache index...")
    mb_cache = load_mb_cache_index()
    print(f"Loaded {len(mb_cache):,} cached MusicBrainz entries.")

    audio_files = []
    for root, dirs, files in os.walk(target_dir):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in AUDIO_EXTS:
                audio_files.append(os.path.join(root, f))

    total = len(audio_files)
    print(f"Found {total:,} audio files to process.")

    created_sidecars = 0
    created_lyrics = 0
    start_time = time.time()

    for idx, fpath in enumerate(audio_files):
        sidecar_path = fpath + ".json"
        lyrics_path = fpath + ".lyrics.json"

        # 1. Primary Sidecar
        if not os.path.exists(sidecar_path):
            fname = os.path.basename(fpath)
            stem = os.path.splitext(fname)[0]
            mb_match = None
            for k, v in mb_cache.items():
                if k.endswith(f"::{stem.lower()}"):
                    mb_match = v
                    break
            try:
                write_sidecar(fpath, mb_data=mb_match)
                created_sidecars += 1
            except Exception:
                pass

        # 2. Secondary Lyrics Sidecar
        if generate_lyrics and not os.path.exists(lyrics_path):
            try:
                write_lyrics_sidecar(fpath)
                created_lyrics += 1
            except Exception:
                pass

        if (idx + 1) % 50 == 0 or (idx + 1) == total:
            print(f"  Processed {idx + 1:,} / {total:,} files (New sidecars: {created_sidecars:,}, New lyrics: {created_lyrics:,})...", flush=True)

    # 3. Generate album.json for all folders with associated albums
    unique_dirs = set(os.path.dirname(p) for p in audio_files)
    created_albums = 0
    for ad in unique_dirs:
        try:
            alb_out = write_album_sidecar(ad)
            if alb_out:
                created_albums += 1
        except Exception:
            pass

    elapsed = round(time.time() - start_time, 2)
    print("\n" + "=" * 60)
    print("SIDECAR GENERATION COMPLETE")
    print(f"Total Audio Files:           {total:,}")
    print(f"New Primary Sidecars:        {created_sidecars:,}")
    print(f"New Secondary Lyrics Files:  {created_lyrics:,}")
    print(f"Album Sidecars (album.json): {created_albums:,}")
    print(f"Time Taken:                  {elapsed} seconds")
    print("=" * 60)

if __name__ == "__main__":
    dirs = [
        "/home/anthony/Music/SORTED LIBRARY",
        "/home/anthony/Music/itunes and wav files/iTunes_Library_Anthony",
        "/home/anthony/Music/itunes and wav files/iTunes_Library_MacPro_Archive",
        "/home/anthony/Music/itunes and wav files/Audio_Masters_Music_Folder"
    ]
    if len(sys.argv) > 1:
        dirs = [sys.argv[1]]

    for d in dirs:
        process_directory(d)
