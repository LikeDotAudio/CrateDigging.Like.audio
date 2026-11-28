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
MUSIC SORT ENGINE
Compares Google Drive and Local HDD music indexes, generates:
1. Multi-sheet Excel workbook (Music_Comparison_Library.xlsx)
2. Individual CSV delta files
"""

import os
import sys
import json
import re
import time
from collections import defaultdict, Counter
import pandas as pd

AUDIO_EXTS = {'.mp3', '.m4a', '.wav', '.wma', '.flac', '.aiff', '.aif', '.m4p', '.ogg', '.aac'}

def normalize_str(s):
    if not s:
        return ''
    s = s.lower()
    s = re.sub(r'^(the|a|an)\s+', '', s)
    s = re.sub(r'[^\w\s]', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s

def parse_entry(item, source_type):
    path = item.get('Path', '')
    name = item.get('Name', '')
    size = item.get('Size', 0)
    ext = os.path.splitext(name)[1].lower()
    if ext not in AUDIO_EXTS:
        return None
        
    parts = [p for p in path.split('/') if p]
    stem = os.path.splitext(name)[0]
    
    # Strip leading track numbers e.g. "01 - ", "01. ", "01 ", "1-01 "
    clean_title = re.sub(r'^[0-9]+[-\s.]+', '', stem).strip()
    if not clean_title:
        clean_title = stem

    artist = 'Unknown'
    album = 'Unknown'
    category = 'Music'
    
    lower_path = path.lower()
    if 'audiobook' in lower_path:
        category = 'Audiobook'
    elif 'podcast' in lower_path:
        category = 'Podcast'
    elif 'sample library' in lower_path or 'sound effects' in lower_path:
        category = 'Sound Effect / Sample'
    
    # iTunes / standard hierarchy lookup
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
    elif len(parts) >= 3:
        artist = parts[-2]
        album = 'Singles / Unknown'
    elif ' - ' in clean_title:
        parts_title = clean_title.split(' - ', 1)
        artist = parts_title[0].strip()
        clean_title = parts_title[1].strip()

    artist_norm = normalize_str(artist)
    title_norm = normalize_str(clean_title)
    
    # Song key for cross-drive matching
    if artist_norm and artist_norm not in ('unknown', 'music', 'mp3', 'tracks'):
        song_key = f"{artist_norm}::{title_norm}"
    else:
        song_key = title_norm
    
    return {
        'source_type': source_type,
        'path': path,
        'filename': name,
        'size': size,
        'size_mb': round(size / (1024 * 1024), 2),
        'artist': artist,
        'album': album,
        'title': clean_title,
        'category': category,
        'ext': ext,
        'file_key': f"{name.lower()}::{size}",
        'song_key': song_key,
        'artist_norm': artist_norm,
        'title_norm': title_norm
    }

def run_music_sort(gdrive_json, hdd_json, output_dir):
    start_time = time.time()
    print("=" * 60)
    print("MUSIC SORT ENGINE - STARTING COMPARISON")
    print("=" * 60)
    print(f"Loading Google Drive index: {gdrive_json}")
    with open(gdrive_json, 'r', encoding='utf-8') as f:
        gdrive_raw = json.load(f)
        
    print(f"Loading Local HDD index:    {hdd_json}")
    with open(hdd_json, 'r', encoding='utf-8') as f:
        hdd_raw = json.load(f)

    os.makedirs(output_dir, exist_ok=True)
    csv_dir = os.path.join(output_dir, "csv_deltas")
    os.makedirs(csv_dir, exist_ok=True)

    print("Parsing and normalizing audio entries...")
    gdrive_tracks = [parse_entry(x, 'Google Drive') for x in gdrive_raw]
    gdrive_tracks = [t for t in gdrive_tracks if t]

    hdd_tracks = [parse_entry(x, 'HDD') for x in hdd_raw]
    hdd_tracks = [t for t in hdd_tracks if t]

    print(f"-> Parsed Google Drive audio tracks: {len(gdrive_tracks):,}")
    print(f"-> Parsed Local HDD audio tracks:    {len(hdd_tracks):,}")

    # Map tracks by file_key and song_key
    gdrive_by_file = defaultdict(list)
    gdrive_by_song = defaultdict(list)
    for t in gdrive_tracks:
        gdrive_by_file[t['file_key']].append(t)
        if t['song_key']:
            gdrive_by_song[t['song_key']].append(t)

    hdd_by_file = defaultdict(list)
    hdd_by_song = defaultdict(list)
    for t in hdd_tracks:
        hdd_by_file[t['file_key']].append(t)
        if t['song_key']:
            hdd_by_song[t['song_key']].append(t)

    # 1. Exact File Matches (Same Name & Size)
    print("\nComputing exact file matches...")
    exact_match_keys = set(gdrive_by_file.keys()) & set(hdd_by_file.keys())
    exact_file_rows = []
    for fk in sorted(exact_match_keys):
        g_item = gdrive_by_file[fk][0]
        h_item = hdd_by_file[fk][0]
        exact_file_rows.append({
            'Filename': g_item['filename'],
            'Artist': g_item['artist'],
            'Album': g_item['album'],
            'Song Title': g_item['title'],
            'File Size (Bytes)': g_item['size'],
            'Size (MB)': g_item['size_mb'],
            'GDrive Path': g_item['path'],
            'HDD Path': h_item['path'],
            'GDrive Duplicate Count': len(gdrive_by_file[fk]),
            'HDD Duplicate Count': len(hdd_by_file[fk])
        })
    df_exact_files = pd.DataFrame(exact_file_rows)
    print(f"-> Exact identical files found: {len(df_exact_files):,}")

    # 2. Songs in Both Collections (by song key)
    print("Computing songs in both collections (doubles / shared library)...")
    both_song_keys = set(gdrive_by_song.keys()) & set(hdd_by_song.keys())
    in_both_rows = []
    for sk in sorted(both_song_keys):
        g_items = gdrive_by_song[sk]
        h_items = hdd_by_song[sk]
        g0 = g_items[0]
        h0 = h_items[0]
        exact_match = (g0['file_key'] == h0['file_key'])
        in_both_rows.append({
            'Artist': g0['artist'] if g0['artist'] != 'Unknown' else h0['artist'],
            'Song Title': g0['title'],
            'Exact File Match': exact_match,
            'GDrive Copies': len(g_items),
            'HDD Copies': len(h_items),
            'GDrive Album': g0['album'],
            'HDD Album': h0['album'],
            'GDrive Filename': g0['filename'],
            'HDD Filename': h0['filename'],
            'GDrive Size (MB)': g0['size_mb'],
            'HDD Size (MB)': h0['size_mb'],
            'GDrive Path': g0['path'],
            'HDD Path': h0['path']
        })
    df_in_both = pd.DataFrame(in_both_rows)
    print(f"-> Songs in both collections: {len(df_in_both):,}")

    # 3. Only on Google Drive (Missing from HDD)
    print("Computing songs only on Google Drive (missing from HDD)...")
    only_gdrive_keys = set(gdrive_by_song.keys()) - set(hdd_by_song.keys())
    only_gdrive_rows = []
    for sk in sorted(only_gdrive_keys):
        for item in gdrive_by_song[sk]:
            only_gdrive_rows.append({
                'Artist': item['artist'],
                'Song Title': item['title'],
                'Album': item['album'],
                'Category': item['category'],
                'Filename': item['filename'],
                'Size (MB)': item['size_mb'],
                'Format': item['ext'],
                'GDrive Path': item['path']
            })
    df_only_gdrive = pd.DataFrame(only_gdrive_rows)
    print(f"-> Tracks only on Google Drive: {len(df_only_gdrive):,}")

    # 4. Only on HDD (Missing from Google Drive)
    print("Computing songs only on HDD (missing from Google Drive)...")
    only_hdd_keys = set(hdd_by_song.keys()) - set(gdrive_by_song.keys())
    only_hdd_rows = []
    for sk in sorted(only_hdd_keys):
        for item in hdd_by_song[sk]:
            only_hdd_rows.append({
                'Artist': item['artist'],
                'Song Title': item['title'],
                'Album': item['album'],
                'Category': item['category'],
                'Filename': item['filename'],
                'Size (MB)': item['size_mb'],
                'Format': item['ext'],
                'HDD Path': item['path']
            })
    df_only_hdd = pd.DataFrame(only_hdd_rows)
    print(f"-> Tracks only on Local HDD: {len(df_only_hdd):,}")

    # 5. All Artists Summary
    print("Aggregating artist statistics...")
    all_artists_map = defaultdict(lambda: {'gdrive_songs': set(), 'hdd_songs': set()})
    for t in gdrive_tracks:
        if t['artist'] and t['artist'] != 'Unknown':
            all_artists_map[t['artist']]['gdrive_songs'].add(t['song_key'])
    for t in hdd_tracks:
        if t['artist'] and t['artist'] != 'Unknown':
            all_artists_map[t['artist']]['hdd_songs'].add(t['song_key'])

    artist_rows = []
    for artist, data in sorted(all_artists_map.items()):
        g_count = len(data['gdrive_songs'])
        h_count = len(data['hdd_songs'])
        shared = len(data['gdrive_songs'] & data['hdd_songs'])
        total_unique = len(data['gdrive_songs'] | data['hdd_songs'])
        status = 'In Both' if (g_count > 0 and h_count > 0) else ('GDrive Only' if g_count > 0 else 'HDD Only')
        artist_rows.append({
            'Artist': artist,
            'Status': status,
            'Total Unique Songs': total_unique,
            'Songs in Both': shared,
            'Songs in GDrive': g_count,
            'Songs in HDD': h_count
        })
    df_artists = pd.DataFrame(artist_rows)
    print(f"-> Total unique artists cataloged: {len(df_artists):,}")

    # 6. Master Library (All Songs across both drives)
    print("Building master all-songs library...")
    all_song_keys = set(gdrive_by_song.keys()) | set(hdd_by_song.keys())
    master_rows = []
    for sk in sorted(all_song_keys):
        g_items = gdrive_by_song.get(sk, [])
        h_items = hdd_by_song.get(sk, [])
        in_g = len(g_items) > 0
        in_h = len(h_items) > 0
        
        if in_g and in_h:
            status = 'In Both Collections'
        elif in_g:
            status = 'Google Drive Only'
        else:
            status = 'HDD Only'
            
        rep = g_items[0] if in_g else h_items[0]
        master_rows.append({
            'Song Title': rep['title'],
            'Artist': rep['artist'],
            'Album': rep['album'],
            'Status': status,
            'GDrive Copies': len(g_items),
            'HDD Copies': len(h_items),
            'Category': rep['category'],
            'GDrive Path': g_items[0]['path'] if in_g else '',
            'HDD Path': h_items[0]['path'] if in_h else '',
            'GDrive Size (MB)': g_items[0]['size_mb'] if in_g else 0.0,
            'HDD Size (MB)': h_items[0]['size_mb'] if in_h else 0.0
        })
    df_master = pd.DataFrame(master_rows)
    print(f"-> Master Library unique songs: {len(df_master):,}")

    # 7. Internal Duplicates (Multiple copies on same drive)
    print("Scanning internal duplicates on each drive...")
    internal_dup_rows = []
    for sk, items in gdrive_by_song.items():
        if len(items) > 1:
            internal_dup_rows.append({
                'Drive': 'Google Drive',
                'Artist': items[0]['artist'],
                'Song Title': items[0]['title'],
                'Duplicate Copies': len(items),
                'Filenames': " | ".join(i['filename'] for i in items[:5]),
                'Paths': " | ".join(i['path'] for i in items[:3]),
                'Sizes (MB)': " | ".join(str(i['size_mb']) for i in items[:5])
            })
    for sk, items in hdd_by_song.items():
        if len(items) > 1:
            internal_dup_rows.append({
                'Drive': 'HDD',
                'Artist': items[0]['artist'],
                'Song Title': items[0]['title'],
                'Duplicate Copies': len(items),
                'Filenames': " | ".join(i['filename'] for i in items[:5]),
                'Paths': " | ".join(i['path'] for i in items[:3]),
                'Sizes (MB)': " | ".join(str(i['size_mb']) for i in items[:5])
            })
    df_internal_dups = pd.DataFrame(internal_dup_rows)
    print(f"-> Internal duplicate song groups: {len(df_internal_dups):,}")

    # 8. Summary KPI Overview
    summary_data = [
        {'Metric': 'Total Google Drive Audio Files', 'Count': len(gdrive_tracks)},
        {'Metric': 'Total Local HDD Audio Files', 'Count': len(hdd_tracks)},
        {'Metric': 'Exact Identical Files (Same Name & Size)', 'Count': len(df_exact_files)},
        {'Metric': 'Master Unique Songs (Across Both)', 'Count': len(df_master)},
        {'Metric': 'Songs Present in Both Collections', 'Count': len(df_in_both)},
        {'Metric': 'Songs Only on Google Drive (Missing from HDD)', 'Count': len(df_only_gdrive)},
        {'Metric': 'Songs Only on Local HDD (Missing from GDrive)', 'Count': len(df_only_hdd)},
        {'Metric': 'Total Unique Artists', 'Count': len(df_artists)},
        {'Metric': 'Internal Duplicate Groups (Drive-level)', 'Count': len(df_internal_dups)}
    ]
    df_summary = pd.DataFrame(summary_data)

    # -------------------------------------------------------------
    # EXPORT CSV FILES
    # -------------------------------------------------------------
    print("\nExporting individual CSV delta files...")
    csv_exports = {
        'all_artists.csv': df_artists,
        'all_songs_master_library.csv': df_master,
        'in_both_collections.csv': df_in_both,
        'exact_file_matches.csv': df_exact_files,
        'only_on_google_drive.csv': df_only_gdrive,
        'only_on_hdd.csv': df_only_hdd,
        'internal_duplicates.csv': df_internal_dups,
        'summary_metrics.csv': df_summary
    }

    for fname, df in csv_exports.items():
        csv_path = os.path.join(csv_dir, fname)
        df.to_csv(csv_path, index=False, encoding='utf-8')
        print(f"  -> Saved CSV: {csv_path} ({len(df):,} rows)")

    # Also symlink or copy primary CSVs directly in output_dir for convenience
    for fname in csv_exports.keys():
        src = os.path.join(csv_dir, fname)
        dst = os.path.join(output_dir, fname)
        if not os.path.exists(dst):
            try:
                os.link(src, dst)
            except OSError:
                pass

    # -------------------------------------------------------------
    # EXPORT COMPILED EXCEL WORKBOOK
    # -------------------------------------------------------------
    excel_path = os.path.join(output_dir, "Music_Comparison_Library.xlsx")
    print(f"\nWriting compiled Excel workbook: {excel_path} ...")
    
    with pd.ExcelWriter(excel_path, engine='xlsxwriter') as writer:
        workbook = writer.book
        
        # Styles
        header_fmt = workbook.add_format({
            'bold': True,
            'bg_color': '#1F4E79',
            'font_color': '#FFFFFF',
            'border': 1
        })
        num_fmt = workbook.add_format({'num_format': '#,##0'})
        
        sheets = [
            ('Summary', df_summary),
            ('In_Both_Collections', df_in_both),
            ('Exact_File_Matches', df_exact_files),
            ('All_Artists', df_artists),
            ('Only_Google_Drive', df_only_gdrive),
            ('Only_HDD', df_only_hdd),
            ('Internal_Duplicates', df_internal_dups),
            ('All_Songs_Master', df_master)
        ]
        
        for sheet_name, df in sheets:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            # Set columns widths and header formats
            for col_num, col_name in enumerate(df.columns):
                max_len = max(df[col_name].astype(str).str.len().max() if len(df) > 0 else 0, len(str(col_name))) + 3
                col_width = min(max(max_len, 12), 50)
                ws.set_column(col_num, col_num, col_width)
            ws.freeze_panes(1, 0)

    elapsed = round(time.time() - start_time, 2)
    print(f"\nSUCCESS! Completed in {elapsed} seconds.")
    print(f"Excel Workbook: {excel_path}")
    print(f"CSV Directory:  {csv_dir}")
    print("=" * 60)
    return {
        'excel_path': excel_path,
        'csv_dir': csv_dir,
        'summary': summary_data
    }

if __name__ == '__main__':
    gdrive_file = sys.argv[1] if len(sys.argv) > 1 else '/home/anthony/Music/folder and files.json'
    hdd_file = sys.argv[2] if len(sys.argv) > 2 else '/home/anthony/Music/FROM HDD.json'
    out_dir = sys.argv[3] if len(sys.argv) > 3 else '/home/anthony/Music/MUSIC SORT'

    run_music_sort(gdrive_file, hdd_file, out_dir)
