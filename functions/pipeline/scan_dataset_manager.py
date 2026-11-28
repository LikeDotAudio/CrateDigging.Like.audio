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
Scan Dataset Manager & Baseline Delta Tracker
Maintains timestamped drive/cloud scans and computes relative deltas against baseline.
"""

import os
import sys
import json
import re
import time
import hashlib
from datetime import datetime
from collections import defaultdict

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


DATASETS_DIR = os.path.join(config.DATA_DIR, "datasets")
BASELINE_DIR = os.path.join(DATASETS_DIR, "baseline")
DELTAS_DIR = os.path.join(config.DATA_DIR, "deltas")

AUDIO_EXTS = {'.mp3', '.m4a', '.wav', '.wma', '.flac', '.aiff', '.aif', '.m4p', '.ogg', '.aac'}

def normalize_str(s):
    if not s:
        return ''
    s = s.lower()
    s = re.sub(r'^(the|a|an)\s+', '', s)
    s = re.sub(r'[^\w\s]', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s

def extract_audio_map(items, source_label=""):
    """
    Given a list of file dictionaries from folder and files.json or FROM HDD.json,
    extract a map of file_key (filename::size) and song_key (artist::title).
    """
    track_map = {}
    for x in items:
        name = x.get('Name', '')
        ext = os.path.splitext(name)[1].lower()
        if ext not in AUDIO_EXTS:
            continue
        path = x.get('Path', '')
        size = x.get('Size', 0)
        file_key = f"{name.lower()}::{size}"
        
        # Parse artist and title from path/name
        stem = os.path.splitext(name)[0]
        clean_title = re.sub(r'^[0-9]+[-\s.]+', '', stem).strip() or stem
        parts = [p for p in path.split('/') if p]
        artist = 'Unknown'
        album = 'Unknown'
        music_idx = -1
        for i, p in enumerate(parts):
            if p.lower() in ('music', 'apk music', 'old itunes music - archive'):
                music_idx = i
                break
        if music_idx != -1 and music_idx + 2 < len(parts):
            artist = parts[music_idx + 1]
            album = parts[music_idx + 2]
        elif len(parts) >= 4:
            artist = parts[-3]
            album = parts[-2]
        elif ' - ' in clean_title:
            p_title = clean_title.split(' - ', 1)
            artist = p_title[0].strip()
            clean_title = p_title[1].strip()
            
        a_norm = normalize_str(artist)
        t_norm = normalize_str(clean_title)
        song_key = f"{a_norm}::{t_norm}" if a_norm and a_norm not in ('unknown', 'music', 'mp3') else t_norm

        track_map[file_key] = {
            'path': path,
            'name': name,
            'size': size,
            'artist': artist,
            'album': album,
            'title': clean_title,
            'song_key': song_key,
            'source': source_label
        }
    return track_map

def parse_missing_manifest_songs(md_path):
    """
    Parses the 83 missing songs table from the markdown file.
    """
    songs = []
    if not os.path.exists(md_path):
        return songs
    with open(md_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    in_table = False
    for line in lines:
        line = line.strip()
        if line.startswith('| # | Artist | Album |'):
            in_table = True
            continue
        if in_table and line.startswith('|') and not line.startswith('|---'):
            parts = [p.strip() for p in line.split('|')[1:-1]]
            if len(parts) >= 7:
                artist = parts[1]
                album = parts[2]
                title = parts[3]
                target_path = parts[6].strip('`')
                songs.append({
                    'artist': artist,
                    'album': album,
                    'title': title,
                    'target_path': target_path,
                    'song_key': f"{normalize_str(artist)}::{normalize_str(title)}"
                })
    return songs

def compute_delta_vs_baseline(new_gdrive_json=None, new_hdd_json=None):
    """
    Computes differences between a new scan (or current disk state) and the baseline dataset.
    """
    baseline_gdrive_file = os.path.join(BASELINE_DIR, "folder_and_files.json")
    baseline_hdd_file = os.path.join(BASELINE_DIR, "FROM_HDD.json")
    baseline_manifest_file = os.path.join(BASELINE_DIR, "list_of_things_to_go_to_google_drive.md")

    if not os.path.exists(baseline_gdrive_file) or not os.path.exists(baseline_hdd_file):
        raise FileNotFoundError("Baseline dataset not found in data/datasets/baseline")

    print(f"Loading baseline Google Drive scan: {baseline_gdrive_file}")
    with open(baseline_gdrive_file, 'r', encoding='utf-8') as f:
        base_gdrive_raw = json.load(f)
    print(f"Loading baseline Local HDD scan:    {baseline_hdd_file}")
    with open(baseline_hdd_file, 'r', encoding='utf-8') as f:
        base_hdd_raw = json.load(f)

    base_gdrive_map = extract_audio_map(base_gdrive_raw, "Base Google Drive")
    base_hdd_map = extract_audio_map(base_hdd_raw, "Base HDD")
    baseline_manifest = parse_missing_manifest_songs(baseline_manifest_file)

    # Load new scans (or fallback to baseline if comparing against self)
    cmp_gdrive_file = new_gdrive_json or baseline_gdrive_file
    cmp_hdd_file = new_hdd_json or baseline_hdd_file

    with open(cmp_gdrive_file, 'r', encoding='utf-8') as f:
        cmp_gdrive_raw = json.load(f)
    with open(cmp_hdd_file, 'r', encoding='utf-8') as f:
        cmp_hdd_raw = json.load(f)

    cmp_gdrive_map = extract_audio_map(cmp_gdrive_raw, "New Google Drive")
    cmp_hdd_map = extract_audio_map(cmp_hdd_raw, "New HDD")

    # 1. Google Drive Deltas
    gdrive_added_keys = set(cmp_gdrive_map.keys()) - set(base_gdrive_map.keys())
    gdrive_removed_keys = set(base_gdrive_map.keys()) - set(cmp_gdrive_map.keys())

    # 2. HDD Deltas
    hdd_added_keys = set(cmp_hdd_map.keys()) - set(base_hdd_map.keys())
    hdd_removed_keys = set(base_hdd_map.keys()) - set(cmp_hdd_map.keys())

    # 3. Check progress on the 83 missing songs manifest
    cmp_gdrive_song_keys = set(t['song_key'] for t in cmp_gdrive_map.values())
    manifest_progress = []
    uploaded_count = 0
    for item in baseline_manifest:
        is_on_gdrive = item['song_key'] in cmp_gdrive_song_keys
        if is_on_gdrive:
            uploaded_count += 1
        manifest_progress.append({
            'artist': item['artist'],
            'album': item['album'],
            'title': item['title'],
            'target_path': item['target_path'],
            'uploaded_to_gdrive': is_on_gdrive
        })

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = {
        'comparison_timestamp': datetime.now().isoformat(),
        'baseline_dataset': 'baseline_20261127_221949',
        'scans_compared': {
            'gdrive_scan': cmp_gdrive_file,
            'hdd_scan': cmp_hdd_file
        },
        'summary': {
            'baseline_gdrive_audio_count': len(base_gdrive_map),
            'baseline_hdd_audio_count': len(base_hdd_map),
            'current_gdrive_audio_count': len(cmp_gdrive_map),
            'current_hdd_audio_count': len(cmp_hdd_map),
            'gdrive_newly_added': len(gdrive_added_keys),
            'gdrive_removed': len(gdrive_removed_keys),
            'hdd_newly_added': len(hdd_added_keys),
            'hdd_removed': len(hdd_removed_keys),
            'missing_manifest_total': len(baseline_manifest),
            'missing_manifest_uploaded': uploaded_count,
            'missing_manifest_pending': len(baseline_manifest) - uploaded_count,
            'missing_manifest_percent_done': round((uploaded_count / len(baseline_manifest) * 100) if baseline_manifest else 100.0, 1)
        },
        'manifest_progress': manifest_progress,
        'gdrive_new_samples': [cmp_gdrive_map[k] for k in list(gdrive_added_keys)[:25]],
        'hdd_new_samples': [cmp_hdd_map[k] for k in list(hdd_added_keys)[:25]],
        'hdd_removed_samples': [base_hdd_map[k] for k in list(hdd_removed_keys)[:25]]
    }

    # Save JSON report
    os.makedirs(DELTAS_DIR, exist_ok=True)
    out_json = os.path.join(DELTAS_DIR, f"scan_delta_vs_baseline_{timestamp}.json")
    with open(out_json, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)

    # Save Markdown report
    out_md = os.path.join(DELTAS_DIR, f"scan_delta_vs_baseline_{timestamp}.md")
    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(f"# Scan Delta Report Relative to Baseline (2026-11-27)\n\n")
        f.write(f"> **Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"> **Baseline**: `data/datasets/baseline_20261127_221949`\n\n")
        f.write(f"## Delta Summary\n\n")
        f.write(f"| Metric | Baseline (Nov 27) | Current Scan | Delta |\n")
        f.write(f"|---|---|---|---|\n")
        f.write(f"| **Google Drive Audio Tracks** | {len(base_gdrive_map):,} | {len(cmp_gdrive_map):,} | **+{len(gdrive_added_keys):,} / -{len(gdrive_removed_keys):,}** |\n")
        f.write(f"| **Local HDD Audio Tracks** | {len(base_hdd_map):,} | {len(cmp_hdd_map):,} | **+{len(hdd_added_keys):,} / -{len(hdd_removed_keys):,}** |\n")
        f.write(f"| **Missing Songs Uploaded** | 0 / {len(baseline_manifest)} | {uploaded_count} / {len(baseline_manifest)} | **{report['summary']['missing_manifest_percent_done']}% Done** |\n\n")

    # Update latest symlinks
    latest_json = os.path.join(DELTAS_DIR, "latest_scan_delta.json")
    latest_md = os.path.join(DELTAS_DIR, "latest_scan_delta.md")
    for link, target in [(latest_json, os.path.basename(out_json)), (latest_md, os.path.basename(out_md))]:
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(target, link)

    print(f"\nDelta calculation complete!")
    print(f"-> JSON Report: {out_json}")
    print(f"-> MD Report:   {out_md}")
    return report

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Scan Dataset Manager & Baseline Delta Tracker")
    parser.add_argument("--gdrive", help="Path to new Google Drive scan JSON")
    parser.add_argument("--hdd", help="Path to new Local HDD scan JSON")
    parser.add_argument("--compare", action="store_true", help="Compare against baseline scan dataset")
    args = parser.parse_args()

    compute_delta_vs_baseline(args.gdrive, args.hdd)
