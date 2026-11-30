#!/usr/bin/env python3
"""
Archive & Merge Engine for CrateDigging.Like.audio.
1. Merges all disparate delta CSVs, manifests, shelf exports, and master libraries into a unified master archive CSV.
2. Creates a compressed tarball archive of all raw CSV datasets (data/archives/all_csvs_archive.tar.gz).
3. Creates a compressed tarball archive of all script helpers & tools (data/archives/script_helpers_archive.tar.gz).
"""

import os
import sys
import glob
import json
import tarfile
import pandas as pd
from datetime import datetime

BASE_DIR = "/home/anthony/Music/CrateDigging.Like.audio"
DATA_DIR = os.path.join(BASE_DIR, "data")
ARCHIVES_DIR = os.path.join(DATA_DIR, "archives")
os.makedirs(ARCHIVES_DIR, exist_ok=True)

def merge_all_csvs():
    print("=" * 60)
    print("STEP 1: MERGING ALL CSV DATASETS INTO UNIFIED ARCHIVE")
    print("=" * 60)

    master_path = os.path.join(DATA_DIR, "master", "all_songs_master_library.csv")
    if not os.path.exists(master_path):
        print(f"Error: Master CSV not found at {master_path}")
        return None

    print(f"Loading master library from {master_path}...")
    df = pd.read_csv(master_path).fillna("")
    print(f"  Master library contains {len(df):,} tracks.")

    # 1. Flag internal duplicates
    dup_path = os.path.join(DATA_DIR, "deltas", "internal_duplicates.csv")
    if os.path.exists(dup_path):
        try:
            dup_df = pd.read_csv(dup_path).fillna("")
            dup_keys = set()
            for _, r in dup_df.iterrows():
                dup_keys.add((str(r.get("Song Title", "")).strip().lower(), str(r.get("Artist", "")).strip().lower()))
            df["is_duplicate"] = df.apply(lambda r: (str(r.get("Song Title", "")).strip().lower(), str(r.get("Artist", "")).strip().lower()) in dup_keys, axis=1)
            print(f"  Tagged {df['is_duplicate'].sum():,} duplicates from {dup_path}.")
        except Exception as e:
            print(f"  [Warning] Dup merge error: {e}")
            df["is_duplicate"] = False
    else:
        df["is_duplicate"] = False

    # 2. Flag upload staging manifests
    manifest_path = os.path.join(DATA_DIR, "manifests", "manifest_songs_to_upload_to_gdrive.csv")
    if os.path.exists(manifest_path):
        try:
            m_df = pd.read_csv(manifest_path).fillna("")
            m_keys = set(m_df["track"].astype(str).str.strip().str.lower() + "::" + m_df["artist"].astype(str).str.strip().str.lower())
            df["staged_for_gdrive_upload"] = df.apply(lambda r: (str(r.get("Song Title", "")).strip().lower() + "::" + str(r.get("Artist", "")).strip().lower()) in m_keys, axis=1)
            print(f"  Tagged {df['staged_for_gdrive_upload'].sum():,} items staged for Google Drive upload.")
        except Exception as e:
            print(f"  [Warning] Manifest merge error: {e}")
            df["staged_for_gdrive_upload"] = False
    else:
        df["staged_for_gdrive_upload"] = False

    # 3. Merge Physical Vinyl Shelf mappings
    shelf_export = os.path.join(BASE_DIR, "record collection", "_exports", "record_collection_2026-11-28.csv")
    if os.path.exists(shelf_export):
        try:
            v_df = pd.read_csv(shelf_export).fillna("")
            vinyl_map = {}
            for _, r in v_df.iterrows():
                k = (str(r.get("artist", "")).strip().lower(), str(r.get("title", "")).strip().lower())
                shelf_info = f"{r.get('shelf_id', '')} Pos {r.get('position', '')}"
                vinyl_map[k] = shelf_info
            
            def get_vinyl(row):
                k = (str(row.get("Artist", "")).strip().lower(), str(row.get("Song Title", "")).strip().lower())
                return vinyl_map.get(k, "")
            
            df["physical_shelf_location"] = df.apply(get_vinyl, axis=1)
            has_vinyl = (df["physical_shelf_location"] != "").sum()
            print(f"  Tagged {has_vinyl:,} tracks with physical vinyl shelf coordinates.")
        except Exception as e:
            print(f"  [Warning] Vinyl shelf merge error: {e}")
            df["physical_shelf_location"] = ""
    else:
        df["physical_shelf_location"] = ""

    # 4. Merge lyrics library flag
    lyrics_path = os.path.join(BASE_DIR, "csv_deltas", "Lyrics_Library.csv")
    if os.path.exists(lyrics_path):
        try:
            lyr_df = pd.read_csv(lyrics_path).fillna("")
            lyr_keys = set(lyr_df["Song Title"].astype(str).str.strip().str.lower() + "::" + lyr_df["Artist"].astype(str).str.strip().str.lower())
            df["has_lyrics"] = df.apply(lambda r: (str(r.get("Song Title", "")).strip().lower() + "::" + str(r.get("Artist", "")).strip().lower()) in lyr_keys, axis=1)
            print(f"  Tagged {df['has_lyrics'].sum():,} tracks with available lyrics.")
        except Exception as e:
            print(f"  [Warning] Lyrics merge error: {e}")
            df["has_lyrics"] = False
    else:
        df["has_lyrics"] = False

    # Output merged CSV and compressed CSV
    out_csv = os.path.join(ARCHIVES_DIR, "merged_master_catalog.csv")
    out_gz = os.path.join(ARCHIVES_DIR, "merged_master_catalog.csv.gz")

    df.to_csv(out_csv, index=False)
    df.to_csv(out_gz, index=False, compression="gzip")

    print(f"✓ Saved unified master archive CSV: {out_csv} ({os.path.getsize(out_csv) / (1024*1024):.2f} MB)")
    print(f"✓ Saved gzip-compressed archive:    {out_gz} ({os.path.getsize(out_gz) / (1024*1024):.2f} MB)")
    return out_csv

def archive_all_csvs():
    print("\n" + "=" * 60)
    print("STEP 2: PACKAGING ALL CSV FILES INTO TARBALL ARCHIVE")
    print("=" * 60)

    csv_files = []
    # Collect all CSVs across data/, csv_deltas/, record collection/_exports
    search_dirs = [
        os.path.join(DATA_DIR, "master"),
        os.path.join(DATA_DIR, "deltas"),
        os.path.join(DATA_DIR, "manifests"),
        os.path.join(BASE_DIR, "csv_deltas"),
        os.path.join(BASE_DIR, "record collection", "_exports"),
        ARCHIVES_DIR
    ]

    for d in search_dirs:
        if os.path.exists(d):
            for f in os.listdir(d):
                if f.endswith(".csv") and not os.path.islink(os.path.join(d, f)):
                    full_p = os.path.join(d, f)
                    if os.path.getsize(full_p) > 0:
                        csv_files.append(full_p)

    csv_files = sorted(list(set(csv_files)))
    archive_tar = os.path.join(ARCHIVES_DIR, "all_csvs_archive.tar.gz")

    print(f"Found {len(csv_files)} non-empty CSV files to package...")
    with tarfile.open(archive_tar, "w:gz") as tar:
        for f in csv_files:
            rel = os.path.relpath(f, BASE_DIR)
            tar.add(f, arcname=rel)
            print(f"  + {rel} ({os.path.getsize(f) / 1024:.1f} KB)")

    print(f"✓ Created CSV tarball archive: {archive_tar} ({os.path.getsize(archive_tar) / (1024*1024):.2f} MB)")
    return archive_tar

def archive_script_helpers():
    print("\n" + "=" * 60)
    print("STEP 3: PACKAGING SCRIPT HELPERS (SORT, MODIFY, CREATE)")
    print("=" * 60)

    helper_files = []
    # 1. Scripts in scripts/
    scripts_dir = os.path.join(BASE_DIR, "scripts")
    for f in os.listdir(scripts_dir):
        fp = os.path.join(scripts_dir, f)
        if (f.endswith(".sh") or f.endswith(".py")) and not os.path.islink(fp):
            helper_files.append(fp)

    # 2. Functional engines in functions/
    for sub in ["pipeline", "enrichment", "cratedigging", "library", "online", "spoken"]:
        sub_dir = os.path.join(BASE_DIR, "functions", sub)
        if os.path.exists(sub_dir):
            for f in os.listdir(sub_dir):
                fp = os.path.join(sub_dir, f)
                if (f.endswith(".py") or f.endswith(".sh")) and not f.startswith("__") and not os.path.islink(fp):
                    helper_files.append(fp)

    helper_files = sorted(list(set(helper_files)))
    scripts_tar = os.path.join(ARCHIVES_DIR, "script_helpers_archive.tar.gz")

    print(f"Found {len(helper_files)} helper scripts to package...")
    with tarfile.open(scripts_tar, "w:gz") as tar:
        for f in helper_files:
            rel = os.path.relpath(f, BASE_DIR)
            tar.add(f, arcname=rel)
            print(f"  + {rel}")

    print(f"✓ Created Script Helpers archive: {scripts_tar} ({os.path.getsize(scripts_tar) / 1024:.1f} KB)")
    return scripts_tar

if __name__ == "__main__":
    merge_all_csvs()
    archive_all_csvs()
    archive_script_helpers()
    print("\n✓ Full archiving and merging completed successfully.")
