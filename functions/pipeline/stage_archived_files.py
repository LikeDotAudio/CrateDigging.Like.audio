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
STAGING SCRIPT FOR ARCHIVED FILES
Moves exact-match files (already backed up in Google Drive) from:
/home/anthony/Music/itunes and wav files/
to:
/home/anthony/Music/STAGED FOR DELETION/

Maintains exact folder hierarchy and writes a rollback manifest.
Supports:
  --run      : Execute staging move
  --restore  : Undo and restore all staged files back to original locations
  --purge    : Permanently delete staged folder after final review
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
import json
import shutil
import time
import pandas as pd

SOURCE_DIR = "/home/anthony/Music/itunes and wav files"
STAGING_DIR = "/home/anthony/Music/STAGED FOR DELETION"
EXACT_MATCHES_CSV = os.path.join(config.PROJECT_ROOT, "exact_file_matches.csv")
MANIFEST_PATH = os.path.join(config.PROJECT_ROOT, "staged_files_manifest.json")

def clean_empty_dirs(root_dir):
    cleaned = 0
    for dirpath, dirnames, filenames in os.walk(root_dir, topdown=False):
        if not dirnames and not filenames and dirpath != root_dir:
            try:
                os.rmdir(dirpath)
                cleaned += 1
            except OSError:
                pass
    return cleaned

def stage_files():
    print("=" * 60)
    print("STAGING ARCHIVED GOOGLE DRIVE FILES")
    print(f"Source:  {SOURCE_DIR}")
    print(f"Staging: {STAGING_DIR}")
    print("=" * 60)

    if not os.path.exists(EXACT_MATCHES_CSV):
        print(f"Error: {EXACT_MATCHES_CSV} not found!")
        sys.exit(1)

    df = pd.read_csv(EXACT_MATCHES_CSV)
    total_target = len(df)
    print(f"Loaded {total_target:,} exact-match candidate files from CSV.")

    os.makedirs(STAGING_DIR, exist_ok=True)
    manifest = []
    moved_count = 0
    moved_bytes = 0
    skipped_count = 0
    start_time = time.time()

    for idx, row in df.iterrows():
        rel_path = row['HDD Path']
        expected_size = row['File Size (Bytes)']
        src_file = os.path.join(SOURCE_DIR, rel_path)
        dst_file = os.path.join(STAGING_DIR, rel_path)

        if not os.path.exists(src_file):
            skipped_count += 1
            continue

        actual_size = os.path.getsize(src_file)
        if actual_size != expected_size:
            # File modified or mismatch - skip for safety!
            skipped_count += 1
            continue

        os.makedirs(os.path.dirname(dst_file), exist_ok=True)
        try:
            os.rename(src_file, dst_file)
            moved_count += 1
            moved_bytes += actual_size
            manifest.append({
                "rel_path": rel_path,
                "src": src_file,
                "staged": dst_file,
                "size_bytes": actual_size,
                "gdrive_path": row.get('GDrive Path', '')
            })
        except OSError as e:
            # If across filesystems fallback to shutil.move
            shutil.move(src_file, dst_file)
            moved_count += 1
            moved_bytes += actual_size
            manifest.append({
                "rel_path": rel_path,
                "src": src_file,
                "staged": dst_file,
                "size_bytes": actual_size,
                "gdrive_path": row.get('GDrive Path', '')
            })

        if moved_count % 2000 == 0:
            print(f"  Progress: {moved_count:,} / {total_target:,} files moved...")

    # Save rollback manifest
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    # Clean leftover empty folders in source
    empty_cleaned = clean_empty_dirs(SOURCE_DIR)

    elapsed = round(time.time() - start_time, 2)
    print("\n" + "=" * 60)
    print("STAGING COMPLETE")
    print(f"Files Moved to Staging:  {moved_count:,}")
    print(f"Space Staged Reclaimed: {moved_bytes / (1024**3):.2f} GB")
    print(f"Skipped / Missing:       {skipped_count:,}")
    print(f"Empty Folders Pruned:    {empty_cleaned:,}")
    print(f"Manifest written to:     {MANIFEST_PATH}")
    print(f"Time Taken:              {elapsed} seconds")
    print("=" * 60)

def restore_files():
    print("Restoring files from staging back to source...")
    if not os.path.exists(MANIFEST_PATH):
        print(f"Error: Manifest {MANIFEST_PATH} not found!")
        sys.exit(1)

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    restored = 0
    for item in manifest:
        staged = item["staged"]
        src = item["src"]
        if os.path.exists(staged):
            os.makedirs(os.path.dirname(src), exist_ok=True)
            try:
                os.rename(staged, src)
            except OSError:
                shutil.move(staged, src)
            restored += 1

    clean_empty_dirs(STAGING_DIR)
    print(f"Restored {restored:,} files back to {SOURCE_DIR}")

def purge_staging():
    print(f"PERMANENTLY PURGING {STAGING_DIR} ...")
    if os.path.exists(STAGING_DIR):
        shutil.rmtree(STAGING_DIR)
        print("Staging directory permanently deleted.")
    else:
        print("Staging directory does not exist.")

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--run"
    if mode == "--run":
        stage_files()
    elif mode == "--restore":
        restore_files()
    elif mode == "--purge":
        purge_staging()
    else:
        print("Usage: python3 stage_archived_files.py [--run | --restore | --purge]")
