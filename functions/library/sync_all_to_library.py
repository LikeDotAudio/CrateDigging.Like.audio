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
Sync All Songs, Albums, and Artists to Master Library List
Merges:
1. All Online Playlists (from ONLINE PLAYLISTS/metadata/*.json)
2. All Sorted Library audio tracks (from SORTED LIBRARY/)
3. All existing tracks in all_songs_master_library.csv

Rebuilds artists, albums, summary deltas, and updates Music_Comparison_Library.xlsx.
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
import glob
import json
import re
import pandas as pd
from mutagen import File as MutagenFile

APP_DIR = config.PROJECT_ROOT
MUSIC_DIR = "/home/anthony/Music"
MASTER_CSV = os.path.join(APP_DIR, "all_songs_master_library.csv")
EXCEL_PATH = os.path.join(APP_DIR, "Music_Comparison_Library.xlsx")
ONLINE_META_DIR = os.path.join(MUSIC_DIR, "ONLINE PLAYLISTS", "metadata")
ONLINE_DL_DIR = os.path.join(MUSIC_DIR, "ONLINE PLAYLISTS", "downloads")
SORTED_DIR = os.path.join(MUSIC_DIR, "SORTED LIBRARY")

def clean_str(val):
    if pd.isna(val) or val is None:
        return ""
    return str(val).strip()

def parse_artist_title(raw_title, uploader=""):
    title = clean_str(raw_title)
    uploader = clean_str(uploader)
    
    # Strip common YouTube official channel suffixes
    uploader = re.sub(r"\s*-\s*Topic$", "", uploader, flags=re.I)
    uploader = re.sub(r"\s*Official\s*(YouTube\s*)?Channel$", "", uploader, flags=re.I)
    uploader = re.sub(r"\s*VEVO$", "", uploader, flags=re.I)
    uploader = uploader.strip()

    # Check for "Artist - Title" format in the song title
    if " - " in title:
        parts = title.split(" - ", 1)
        artist = parts[0].strip()
        song_title = parts[1].strip()
        # Clean quotes
        song_title = re.sub(r'^["\']|["\']$', '', song_title)
        return artist or uploader or "Unknown Artist", song_title or title

    return uploader or "Unknown Artist", title

def sync_library():
    print("=" * 60)
    print("SYNC ALL SONGS, ALBUMS & ARTISTS TO MASTER LIBRARY")
    print("=" * 60)

    # 1. Load existing master library
    if os.path.exists(MASTER_CSV):
        print(f"Loading existing master library: {MASTER_CSV}...")
        df_master = pd.read_csv(MASTER_CSV, low_memory=False)
        print(f"Loaded {len(df_master):,} existing rows.")
    else:
        df_master = pd.DataFrame(columns=[
            'Song Title', 'Artist', 'Album', 'Status', 'GDrive Copies',
            'HDD Copies', 'Category', 'GDrive Path', 'HDD Path',
            'GDrive Size (MB)', 'HDD Size (MB)'
        ])

    existing_gdrive = set(df_master['GDrive Path'].dropna().astype(str))
    existing_hdd = set(df_master['HDD Path'].dropna().astype(str))
    existing_songs = set(
        df_master['Artist'].str.lower().str.strip() + "::" + df_master['Song Title'].str.lower().str.strip()
    )

    new_rows = []

    # 2. Add all tracks from Online Playlists
    print("\nScanning Online Playlists metadata...")
    meta_files = glob.glob(os.path.join(ONLINE_META_DIR, "*.json"))
    print(f"Found {len(meta_files)} playlist metadata files.")

    for mf in sorted(meta_files):
        try:
            with open(mf, "r", encoding="utf-8") as f:
                pl_data = json.load(f)
        except Exception as e:
            continue

        pl_title = pl_data.get("playlist_title") or os.path.splitext(os.path.basename(mf))[0]
        tracks = pl_data.get("tracks", [])

        # Determine category based on playlist title
        category = "Music"
        low_pl = pl_title.lower()
        if "podcast" in low_pl:
            category = "Podcast"
        elif "sound" in low_pl or "sfx" in low_pl or "sample" in low_pl:
            category = "Sound Effect / Sample"
        elif "audiobook" in low_pl:
            category = "Audiobook"

        for t in tracks:
            url = t.get("url") or f"https://www.youtube.com/watch?v={t.get('id')}"
            raw_title = t.get("title") or "Unknown Title"
            uploader = t.get("uploader") or ""

            artist, title = parse_artist_title(raw_title, uploader)
            song_key = f"{artist.lower().strip()}::{title.lower().strip()}"

            if url in existing_gdrive:
                continue

            # Check if downloaded locally
            clean_pl = "".join(c for c in pl_title if c.isalnum() or c in " ._-").strip()
            local_dir = os.path.join(ONLINE_DL_DIR, clean_pl)
            local_path = ""
            status = "Online Playlist (Google / YouTube)"
            hdd_copies = 0
            hdd_size = 0.0

            if os.path.exists(local_dir):
                # Check for matching mp3
                for f in os.listdir(local_dir):
                    if f.endswith(".mp3") and (title.lower() in f.lower() or raw_title.lower() in f.lower()):
                        local_path = os.path.join(local_dir, f)
                        status = "In Both Collections" if local_path else "HDD Only"
                        hdd_copies = 1
                        try:
                            hdd_size = round(os.path.getsize(local_path) / (1024 * 1024), 2)
                        except Exception:
                            pass
                        break

            new_rows.append({
                'Song Title': title,
                'Artist': artist,
                'Album': pl_title,
                'Status': status,
                'GDrive Copies': 1,
                'HDD Copies': hdd_copies,
                'Category': category,
                'GDrive Path': url,
                'HDD Path': local_path,
                'GDrive Size (MB)': 0.0,
                'HDD Size (MB)': hdd_size
            })
            existing_gdrive.add(url)
            existing_songs.add(song_key)

    print(f"Prepared {len(new_rows):,} online playlist tracks to add.")

    # 3. Add audio files from SORTED LIBRARY
    print("\nScanning SORTED LIBRARY for newly moved/tagged files...")
    sorted_added = 0
    if os.path.exists(SORTED_DIR):
        for root, _, files in os.walk(SORTED_DIR):
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext in ('.mp3', '.m4a', '.wav', '.flac', '.aac', '.ogg'):
                    fpath = os.path.join(root, f)
                    if fpath in existing_hdd:
                        continue

                    # Read mutagen / sidecar tags
                    artist = "Unknown Artist"
                    album = "Unknown Album"
                    title = os.path.splitext(f)[0]
                    category = "Music"

                    sidecar = fpath + ".json"
                    if os.path.exists(sidecar):
                        try:
                            with open(sidecar, "r", encoding="utf-8") as sf:
                                sc = json.load(sf)
                                mb = sc.get("musicbrainz", {})
                                tags = sc.get("tags", {})
                                artist = mb.get("canonical_artist") or tags.get("artist") or artist
                                album = mb.get("canonical_album") or tags.get("album") or album
                                title = mb.get("canonical_title") or tags.get("title") or title
                        except Exception:
                            pass
                    else:
                        try:
                            audio = MutagenFile(fpath, easy=True)
                            if audio:
                                artist = audio.get("artist", [artist])[0]
                                album = audio.get("album", [album])[0]
                                title = audio.get("title", [title])[0]
                        except Exception:
                            pass

                    size_mb = 0.0
                    try:
                        size_mb = round(os.path.getsize(fpath) / (1024 * 1024), 2)
                    except Exception:
                        pass

                    new_rows.append({
                        'Song Title': title,
                        'Artist': artist,
                        'Album': album,
                        'Status': 'HDD Only',
                        'GDrive Copies': 0,
                        'HDD Copies': 1,
                        'Category': category,
                        'GDrive Path': '',
                        'HDD Path': fpath,
                        'GDrive Size (MB)': 0.0,
                        'HDD Size (MB)': size_mb
                    })
                    existing_hdd.add(fpath)
                    sorted_added += 1

    print(f"Added {sorted_added:,} files from SORTED LIBRARY.")

    # 3.5 Sync Physical Vinyl Records from record collection/
    print("\nScanning record collection/ for physical vinyl albums...")
    rec_dir = os.path.join(APP_DIR, "record collection")
    vinyl_added = 0
    if os.path.exists(rec_dir):
        for p in sorted(glob.glob(os.path.join(rec_dir, "Shelf */shelf.json"))):
            shelf = os.path.basename(os.path.dirname(p))
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            for a in d.get("albums", []):
                artist = a.get("artist") or "Unknown Artist"
                title = a.get("title") or "Unknown Title"
                pos = a.get("position", 0)
                hdd_path = f"record collection/{shelf}/#{pos:02d} - {artist} - {title}"
                if hdd_path in existing_hdd:
                    continue
                cat = "Music"
                if shelf in ("Shelf 14", "Shelf 16"):
                    cat = "Classical"
                elif shelf == "Shelf 10":
                    cat = "Children / Soundtracks"
                elif shelf == "Shelf 12":
                    cat = "Box Sets"

                new_rows.append({
                    'Song Title': title,
                    'Artist': artist,
                    'Album': title,
                    'Status': 'Physical Vinyl (Record Collection)',
                    'GDrive Copies': 0,
                    'HDD Copies': 1,
                    'Category': cat,
                    'GDrive Path': '',
                    'HDD Path': hdd_path,
                    'GDrive Size (MB)': 0.0,
                    'HDD Size (MB)': 0.0
                })
                existing_hdd.add(hdd_path)
                vinyl_added += 1

    print(f"Added {vinyl_added:,} vinyl albums from record collection.")

    # 4. Concatenate and save master library
    if new_rows:
        df_new = pd.DataFrame(new_rows)
        df_combined = pd.concat([df_master, df_new], ignore_index=True)
        print(f"\nNew total rows in Master Library: {len(df_combined):,} (+{len(new_rows):,} new tracks)")
        df_combined.to_csv(MASTER_CSV, index=False)
        print(f"Saved updated master library CSV: {MASTER_CSV}")
    else:
        df_combined = df_master
        print("No new tracks to append.")

    # 5. Re-generate All Artists comparison
    print("\nRebuilding All Artists dataset...")
    artists_records = []
    grouped_artists = df_combined.groupby('Artist')

    for artist_name, grp in grouped_artists:
        if not str(artist_name).strip():
            continue
        total_songs = len(grp)
        gdrive_songs = len(grp[grp['Status'].isin(['Google Drive Only', 'In Both Collections'])])
        hdd_songs = len(grp[grp['Status'].isin(['HDD Only', 'In Both Collections'])])
        albums_count = grp['Album'].nunique()
        
        status = "In Both Collections"
        if gdrive_songs > 0 and hdd_songs == 0:
            status = "Google Drive Only"
        elif hdd_songs > 0 and gdrive_songs == 0:
            status = "HDD Only"

        artists_records.append({
            'Artist': artist_name,
            'Total Songs': total_songs,
            'Albums Count': albums_count,
            'Google Drive Songs': gdrive_songs,
            'Local HDD Songs': hdd_songs,
            'Status': status
        })

    df_artists = pd.DataFrame(artists_records)
    df_artists.sort_values(by=['Total Songs'], ascending=False, inplace=True)
    artists_csv = os.path.join(APP_DIR, "all_artists_comparison.csv")
    df_artists.to_csv(artists_csv, index=False)
    # Also update all_artists.csv for legacy endpoints
    df_artists.to_csv(os.path.join(APP_DIR, "all_artists.csv"), index=False)
    print(f"Saved All Artists CSV: {artists_csv} ({len(df_artists):,} artists)")

    # 6. Rebuild delta CSVs
    print("\nUpdating delta CSVs...")
    deltas_dir = os.path.join(APP_DIR, "csv_deltas")
    os.makedirs(deltas_dir, exist_ok=True)
    
    in_both = df_combined[df_combined['Status'] == 'In Both Collections']
    in_both.to_csv(os.path.join(deltas_dir, "in_both_collections.csv"), index=False)

    only_gdrive = df_combined[df_combined['Status'] == 'Google Drive Only']
    only_gdrive.to_csv(os.path.join(deltas_dir, "only_in_google_drive.csv"), index=False)

    only_hdd = df_combined[df_combined['Status'] == 'HDD Only']
    only_hdd.to_csv(os.path.join(deltas_dir, "only_on_hdd.csv"), index=False)

    # 7. Update Excel file
    print(f"\nUpdating Excel comparison library: {EXCEL_PATH}...")
    try:
        with pd.ExcelWriter(EXCEL_PATH, engine='openpyxl') as writer:
            # Summary Overview
            summary_data = [
                {"Metric": "Total Master Songs Tracked", "Value": f"{len(df_combined):,}"},
                {"Metric": "Total Unique Artists", "Value": f"{df_combined['Artist'].nunique():,}"},
                {"Metric": "Total Unique Albums", "Value": f"{df_combined['Album'].nunique():,}"},
                {"Metric": "Online Playlist Tracks", "Value": f"{len(df_combined[df_combined['Status'].str.contains('Online Playlist', na=False)]):,}"},
                {"Metric": "Google Drive Only Tracks", "Value": f"{len(only_gdrive):,}"},
                {"Metric": "Local HDD Only Tracks", "Value": f"{len(only_hdd):,}"},
                {"Metric": "In Both Collections", "Value": f"{len(in_both):,}"}
            ]
            pd.DataFrame(summary_data).to_excel(writer, sheet_name="Summary_Overview", index=False)
            df_combined.head(30000).to_excel(writer, sheet_name="All_Songs_Master", index=False)
            df_artists.head(5000).to_excel(writer, sheet_name="All_Artists", index=False)
            in_both.head(10000).to_excel(writer, sheet_name="In_Both_Collections", index=False)
            only_gdrive.head(10000).to_excel(writer, sheet_name="Only_In_Google_Drive", index=False)
            only_hdd.head(10000).to_excel(writer, sheet_name="Only_On_HDD", index=False)
        print("Excel workbook successfully updated!")
    except Exception as e:
        print(f"Excel write warning: {e}")

    print("\n" + "=" * 60)
    print("SYNC COMPLETE!")
    print(f"Master Songs: {len(df_combined):,}")
    print(f"All Artists:  {df_combined['Artist'].nunique():,}")
    print(f"All Albums:   {df_combined['Album'].nunique():,}")
    print("=" * 60)

if __name__ == "__main__":
    sync_library()
