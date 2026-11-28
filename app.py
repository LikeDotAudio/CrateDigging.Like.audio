#!/usr/bin/env python3
"""
Interactive Web Application for MUSIC SORT
Serves real-time comparison tables, search, filters, deltas, and MusicBrainz enrichment.
"""

import os
import sys
import config
import threading
import time
import json
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_file, redirect
import pandas as pd
from musicbrainz_enricher import MusicBrainzEnricher

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DIR = os.path.join(APP_DIR, "csv_deltas")
EXCEL_PATH = os.path.join(APP_DIR, "Music_Comparison_Library.xlsx")

app = Flask(__name__, template_folder=os.path.join(APP_DIR, "templates"), static_folder=os.path.join(APP_DIR, "static"))
app.config['TEMPLATES_AUTO_RELOAD'] = True
enricher = MusicBrainzEnricher()

import library_view
app.register_blueprint(library_view.bp)

# In-memory datasets for instant search and pagination
datasets = {}
data_lock = threading.Lock()

batch_job = {
    "running": False,
    "total": 0,
    "completed": 0,
    "current_item": "",
    "errors": 0,
    "start_time": None
}

def load_data():
    with data_lock:
        print("Loading datasets into memory for instant searching...")
        files = {
            'summary': os.path.join(APP_DIR, "data", "master", "summary_metrics.csv"),
            'master': os.path.join(APP_DIR, "data", "master", "all_songs_master_library.csv"),
            'in_both': os.path.join(APP_DIR, "data", "deltas", "in_both_collections.csv"),
            'exact_files': os.path.join(APP_DIR, "data", "deltas", "exact_file_matches.csv"),
            'only_gdrive': os.path.join(APP_DIR, "data", "deltas", "only_on_google_drive.csv"),
            'only_hdd': os.path.join(APP_DIR, "data", "deltas", "only_on_hdd.csv"),
            'artists': os.path.join(APP_DIR, "data", "master", "all_artists.csv"),
            'duplicates': os.path.join(APP_DIR, "data", "deltas", "internal_duplicates.csv")
        }
        for key, path in files.items():
            if not os.path.exists(path):
                fallback = os.path.join(APP_DIR, os.path.basename(path))
                if os.path.exists(fallback):
                    path = fallback
        for key, path in files.items():
            if os.path.exists(path):
                df = pd.read_csv(path).fillna("")
                datasets[key] = df
                print(f"  -> Loaded {key}: {len(df):,} rows")
            else:
                datasets[key] = pd.DataFrame()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/summary')
def get_summary():
    with data_lock:
        if 'summary' in datasets and not datasets['summary'].empty:
            summary_dict = dict(zip(datasets['summary']['Metric'], datasets['summary']['Count']))
        else:
            summary_dict = {}
            
    mb_stats = enricher.get_cache_stats()
    
    total_lyrics = 0
    with sqlite3.connect(os.path.join(APP_DIR, "musicbrainz_cache.db")) as conn:
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM lyrics_cache WHERE found = 1")
            total_lyrics = cur.fetchone()[0]
        except Exception:
            pass

    return jsonify({
        "metrics": summary_dict,
        "musicbrainz_stats": mb_stats,
        "lyrics_stats": {"total_lyrics": total_lyrics},
        "batch_job": batch_job
    })

def _row_categories(df):
    """Category per row: the CSV's Category column, else derived from the path columns
    with the same rule music_sort_engine.py uses."""
    if 'Category' in df.columns:
        return df['Category'].fillna('Music').astype(str)
    path_cols = [c for c in df.columns if 'path' in c.lower() or c in ('Filenames',)]
    if not path_cols:
        return None
    paths = df[path_cols].astype(str).agg(' '.join, axis=1).str.lower()
    cat = pd.Series('Music', index=df.index)
    cat[paths.str.contains('sample library|sound effects', regex=True)] = 'Sound Effect / Sample'
    cat[paths.str.contains('podcast')] = 'Podcast'
    cat[paths.str.contains('audiobook')] = 'Audiobook'
    return cat


def _category_and_sort(df):
    """Apply ?category=A,B / ?exclude_category=A and ?sort=<column>&dir=asc|desc.
    Returns (df, category counts before the category filter)."""
    cats = _row_categories(df)
    counts = {}
    if cats is not None:
        excl = [c for c in request.args.get('exclude_category', '').split(',') if c]
        if excl:
            keep = ~cats.isin(excl)
            df, cats = df[keep], cats[keep]
        counts = {k: int(v) for k, v in cats.value_counts().items()}
        want = [c for c in request.args.get('category', '').split(',') if c]
        if want:
            df = df[cats.isin(want)]
    col = request.args.get('sort', '')
    if col in df.columns:
        asc = request.args.get('dir', 'asc') != 'desc'
        num = pd.to_numeric(df[col], errors='coerce')
        if num.notna().sum() >= max(1, df[col].notna().sum() // 2):
            key = num
        else:
            key = df[col].fillna('').astype(str).str.lower()
        df = df.iloc[key.reset_index(drop=True).sort_values(ascending=asc, kind='stable', na_position='last').index]
    return df, counts


@app.route('/api/songs')
def get_songs():
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 50))
    search = request.args.get('search', '').strip().lower()
    status_filter = request.args.get('status', 'all')
    artist_filter = request.args.get('artist', '').strip()

    with data_lock:
        df = datasets.get('master', pd.DataFrame())
        if df.empty:
            return jsonify({'items': [], 'total': 0, 'page': page, 'pages': 0})

        # Apply status filter
        if status_filter != 'all':
            df = df[df['Status'].str.lower() == status_filter.lower()]

        # Apply artist filter
        if artist_filter:
            df = df[df['Artist'].str.lower() == artist_filter.lower()]

        # Apply free-text search across Title, Artist, Album, and Filename/Path
        if search:
            mask = (
                df['Song Title'].astype(str).str.lower().str.contains(search, na=False) |
                df['Artist'].astype(str).str.lower().str.contains(search, na=False) |
                df['Album'].astype(str).str.lower().str.contains(search, na=False) |
                df['GDrive Path'].astype(str).str.lower().str.contains(search, na=False) |
                df['HDD Path'].astype(str).str.lower().str.contains(search, na=False)
            )
            df = df[mask]

        df, cats = _category_and_sort(df)
        total = len(df)
        if limit <= 0:  # limit=0 (or negative) = return every row
            page, limit = 1, max(total, 1)
        total_pages = (total + limit - 1) // limit if limit > 0 else 1
        start = (page - 1) * limit
        end = start + limit
        sliced = df.iloc[start:end].to_dict(orient='records')

    return jsonify({
        'items': sliced,
        'total': total,
        'page': page,
        'limit': limit,
        'pages': total_pages,
        'categories': cats
    })

@app.route('/api/artists')
def get_artists():
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 50))
    search = request.args.get('search', '').strip().lower()
    status_filter = request.args.get('status', 'all')

    with data_lock:
        df = datasets.get('artists', pd.DataFrame())
        if df.empty:
            return jsonify({'items': [], 'total': 0, 'page': page, 'pages': 0})

        if status_filter != 'all':
            df = df[df['Status'].str.lower() == status_filter.lower()]

        if search:
            mask = df['Artist'].astype(str).str.lower().str.contains(search, na=False)
            df = df[mask]

        df, cats = _category_and_sort(df)
        total = len(df)
        if limit <= 0:  # limit=0 (or negative) = return every row
            page, limit = 1, max(total, 1)
        total_pages = (total + limit - 1) // limit if limit > 0 else 1
        start = (page - 1) * limit
        end = start + limit
        sliced = df.iloc[start:end].to_dict(orient='records')

    return jsonify({
        'items': sliced,
        'total': total,
        'page': page,
        'limit': limit,
        'pages': total_pages,
        'categories': cats
    })

@app.route('/api/deltas/<name>')
def get_delta(name):
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 50))
    search = request.args.get('search', '').strip().lower()

    key_map = {
        'in_both': 'in_both',
        'exact_matches': 'exact_files',
        'only_gdrive': 'only_gdrive',
        'only_hdd': 'only_hdd',
        'duplicates': 'duplicates'
    }
    df_key = key_map.get(name)
    if not df_key:
        return jsonify({'error': 'Invalid delta name'}), 400

    with data_lock:
        df = datasets.get(df_key, pd.DataFrame())
        if df.empty:
            return jsonify({'items': [], 'total': 0, 'page': page, 'pages': 0})

        if search:
            match_mask = pd.Series(False, index=df.index)
            for col in df.select_dtypes(include=['object']).columns:
                match_mask |= df[col].astype(str).str.lower().str.contains(search, na=False)
            df = df[match_mask]

        df, cats = _category_and_sort(df)
        total = len(df)
        if limit <= 0:  # limit=0 (or negative) = return every row
            page, limit = 1, max(total, 1)
        total_pages = (total + limit - 1) // limit if limit > 0 else 1
        start = (page - 1) * limit
        end = start + limit
        sliced = df.iloc[start:end].to_dict(orient='records')

    return jsonify({
        'items': sliced,
        'total': total,
        'page': page,
        'limit': limit,
        'pages': total_pages,
        'categories': cats
    })

@app.route('/api/musicbrainz/lookup', methods=['POST'])
def mb_lookup():
    req_data = request.json or {}
    artist = req_data.get('artist', '')
    title = req_data.get('title', '')
    album = req_data.get('album', '')
    
    if not title:
        return jsonify({'error': 'Title is required'}), 400

    rec_result = enricher.lookup_recording(artist, title, album)
    art_result = enricher.lookup_artist(artist) if artist else {}

    return jsonify({
        'recording': rec_result,
        'artist_details': art_result
    })

def run_batch_enrichment(limit=50):
    global batch_job
    with data_lock:
        df = datasets.get('master', pd.DataFrame())
        if df.empty:
            batch_job["running"] = False
            return
        # Find candidates missing albums or unknown artists
        candidates = df[df['Album'].isin(['Unknown', '', 'Singles / Unknown']) | (df['Status'] == 'In Both Collections')]
        subset = candidates.head(limit).to_dict(orient='records')

    batch_job["running"] = True
    batch_job["total"] = len(subset)
    batch_job["completed"] = 0
    batch_job["errors"] = 0
    batch_job["start_time"] = time.time()

    for idx, item in enumerate(subset):
        artist = item.get('Artist', '')
        title = item.get('Song Title', '')
        batch_job["current_item"] = f"{artist} - {title}"
        try:
            enricher.lookup_recording(artist, title)
            batch_job["completed"] += 1
        except Exception as e:
            batch_job["errors"] += 1
        time.sleep(1.15)

    batch_job["running"] = False
    batch_job["current_item"] = "Completed"

@app.route('/api/musicbrainz/batch_enrich', methods=['POST'])
def start_batch():
    global batch_job
    if batch_job["running"]:
        return jsonify({'status': 'already_running', 'job': batch_job})

    limit = int((request.json or {}).get('limit', 25))
    thread = threading.Thread(target=run_batch_enrichment, args=(limit,), daemon=True)
    thread.start()
    return jsonify({'status': 'started', 'limit': limit})

@app.route('/api/musicbrainz/batch_status')
def get_batch_status():
    return jsonify({
        "batch_job": batch_job,
        "cache_stats": enricher.get_cache_stats()
    })

@app.route('/api/musicbrainz/crawler_status')
def get_crawler_status_route():
    import mb_library_crawler
    return jsonify(mb_library_crawler.get_crawler_status())

@app.route('/api/musicbrainz/start_crawler', methods=['POST'])
def start_crawler_route():
    import subprocess
    script = os.path.join(APP_DIR, "start_mb_crawler.sh")
    subprocess.run([script], check=True)
    return jsonify({"status": "started"})

@app.route('/api/musicbrainz/stop_crawler', methods=['POST'])
def stop_crawler_route():
    import subprocess
    script = os.path.join(APP_DIR, "stop_mb_crawler.sh")
    subprocess.run([script], check=True)
    return jsonify({"status": "stopped"})

@app.route('/api/discoveries')
def get_discoveries():
    limit = int(request.args.get('limit', 100))
    if limit <= 0:
        limit = -1  # SQLite: LIMIT -1 = no limit
    search = request.args.get('search', '').strip().lower()
    db_file = os.path.join(APP_DIR, "musicbrainz_cache.db")
    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM mb_song_analysis WHERE match_found = 1")
        total_found = cur.fetchone()[0]

        if search:
            query = """
                SELECT * FROM mb_song_analysis 
                WHERE match_found = 1 AND (
                    lower(canonical_artist) LIKE ? OR 
                    lower(canonical_title) LIKE ? OR 
                    lower(canonical_album) LIKE ?
                )
                ORDER BY id DESC LIMIT ?
            """
            s = f"%{search}%"
            cur.execute(query, (s, s, s, limit))
        else:
            cur.execute("SELECT * FROM mb_song_analysis WHERE match_found = 1 ORDER BY id DESC LIMIT ?", (limit,))
        
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            if r.get('genres'):
                try:
                    r['genres'] = json.loads(r['genres'])
                except Exception:
                    r['genres'] = []
            else:
                r['genres'] = []
    index = _sidecar_index()
    for r in rows:
        hit = (index.get((_norm_key(r.get('canonical_artist')), _norm_key(r.get('canonical_title'))))
               or index.get((_norm_key(r.get('raw_artist')), _norm_key(r.get('raw_title')))))
        r['sidecar_path'] = hit['path'] if hit else None
        r['lyrics_sidecar_path'] = hit['lyrics_path'] if hit and hit['lyrics_found'] else None
    return jsonify({
        "total_found": total_found,
        "items": rows
    })

def _norm_key(s):
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


def _sidecar_index():
    """(artist, title) -> sidecar path / lyrics path, for the song sidecars on disk."""
    index = {}
    for s_dir in ("/home/anthony/Music/SORTED LIBRARY", "/home/anthony/Music/itunes and wav files"):
        for root, dirs, files in os.walk(s_dir):
            for f in files:
                if not f.endswith('.json') or f.endswith('.lyrics.json') or f == 'album.json':
                    continue
                fpath = os.path.join(root, f)
                try:
                    with open(fpath, 'r', encoding='utf-8') as sf:
                        data = json.load(sf)
                except Exception:
                    continue
                if data.get('metadata_sidecar', {}).get('schema') != 'antigravity.musicsort.sidecar':
                    continue
                lyrics_path = fpath[:-5] + ".lyrics.json"
                lyrics_found = False
                if os.path.exists(lyrics_path):
                    try:
                        with open(lyrics_path, 'r', encoding='utf-8') as lf:
                            lyrics_found = bool(json.load(lf).get('lyrics_found'))
                    except Exception:
                        pass
                entry = {"path": fpath, "lyrics_path": lyrics_path, "lyrics_found": lyrics_found}
                tags, mb = data.get('tags', {}), data.get('musicbrainz', {})
                for a, t in ((tags.get('artist'), tags.get('title')),
                             (mb.get('canonical_artist'), mb.get('canonical_title'))):
                    if a and t:
                        index.setdefault((_norm_key(a), _norm_key(t)), entry)
    return index


@app.route('/api/sidecars')
def get_sidecars():
    search = request.args.get('search', '').strip().lower()
    sidecar_dirs = [
        os.path.join("/home/anthony/Music", "SORTED LIBRARY"),
        os.path.join("/home/anthony/Music", "itunes and wav files"),
        os.path.join("/home/anthony/Music", "ONLINE PLAYLISTS", "downloads")
    ]
    results = []
    total_lyrics_sidecars = 0
    total_album_sidecars = 0
    for s_dir in sidecar_dirs:
        if not os.path.exists(s_dir):
            continue
        for root, dirs, files in os.walk(s_dir):
            if "album.json" in files:
                total_album_sidecars += 1
            for f in files:
                if f.endswith('.json') and not f.endswith('.lyrics.json') and f != 'album.json' and not f.endswith('manifest.json') and not f in ('folder and files.json', 'FROM HDD.json', 'crawler_state.json'):
                    fpath = os.path.join(root, f)
                    try:
                        with open(fpath, 'r', encoding='utf-8') as sf:
                            data = json.load(sf)
                        if data.get('metadata_sidecar', {}).get('schema') == 'antigravity.musicsort.sidecar':
                            rel_p = os.path.relpath(fpath, "/home/anthony/Music")
                            if search and search not in rel_p.lower():
                                continue

                            lyrics_fpath = fpath[:-5] + ".lyrics.json"
                            has_lyrics = os.path.exists(lyrics_fpath)
                            lyrics_data = {}
                            if has_lyrics:
                                total_lyrics_sidecars += 1
                                try:
                                    with open(lyrics_fpath, 'r', encoding='utf-8') as lf:
                                        lyrics_data = json.load(lf)
                                except Exception:
                                    pass

                            results.append({
                                "filename": f,
                                "path": fpath,
                                "rel_path": rel_p,
                                "audio_file": f[:-5],
                                "size_mb": data.get('file_info', {}).get('size_mb', 0),
                                "duration": data.get('audio_properties', {}).get('duration_formatted', '-'),
                                "bitrate": data.get('audio_properties', {}).get('bitrate_kbps', '-'),
                                "artist": data.get('tags', {}).get('artist', '') or data.get('musicbrainz', {}).get('canonical_artist', ''),
                                "album": data.get('tags', {}).get('album', '') or data.get('musicbrainz', {}).get('canonical_album', ''),
                                "title": data.get('tags', {}).get('title', '') or data.get('musicbrainz', {}).get('canonical_title', ''),
                                "created_at": data.get('file_info', {}).get('created_at', ''),
                                "has_lyrics_sidecar": has_lyrics,
                                "lyrics_sidecar_path": lyrics_fpath if has_lyrics else None,
                                "lyrics_found": lyrics_data.get('lyrics_found', False),
                                "lyrics_format": lyrics_data.get('format', 'none')
                            })
                    except Exception:
                        pass
    return jsonify({
        "total_sidecars": len(results),
        "total_lyrics_sidecars": total_lyrics_sidecars,
        "total_album_sidecars": total_album_sidecars,
        "items": results
    })

@app.route('/api/albums')
def get_albums():
    search = request.args.get('search', '').strip().lower()
    sidecar_dirs = [
        os.path.join("/home/anthony/Music", "SORTED LIBRARY"),
        os.path.join("/home/anthony/Music", "itunes and wav files"),
        os.path.join("/home/anthony/Music", "ONLINE PLAYLISTS", "downloads")
    ]
    albums = []
    for s_dir in sidecar_dirs:
        if not os.path.exists(s_dir):
            continue
        for root, dirs, files in os.walk(s_dir):
            if "album.json" in files:
                fpath = os.path.join(root, "album.json")
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    rel_p = os.path.relpath(fpath, "/home/anthony/Music")
                    alb_name = data.get("album_name", "")
                    artist = data.get("artist", "")
                    if search and (search not in alb_name.lower() and search not in artist.lower() and search not in rel_p.lower()):
                        continue
                    albums.append({
                        "album_name": alb_name,
                        "artist": artist,
                        "path": fpath,
                        "rel_path": rel_p,
                        "folder_path": data.get("folder_path", root),
                        "total_tracks": data.get("total_tracks_in_folder", 0),
                        "total_duration": data.get("total_duration", "-"),
                        "total_size_mb": data.get("total_size_mb", 0),
                        "release_date": data.get("release_date", "-"),
                        "generated_at": data.get("metadata_sidecar", {}).get("generated_at", "")
                    })
                except Exception:
                    pass
    return jsonify({
        "total_albums": len(albums),
        "items": albums
    })

@app.route('/api/sidecar/content')
def get_sidecar_content():
    path = request.args.get('path', '').strip()
    if not path or not os.path.exists(path) or not path.endswith('.json'):
        return jsonify({"error": "Invalid sidecar file path"}), 400
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/queue')
def get_queue():
    import queue_manager
    summary = queue_manager.get_queue_summary()
    recent = []
    try:
        from functions.db_pg import query_all
        rows = query_all("SELECT * FROM cratedigging.pipeline_queue ORDER BY id DESC LIMIT 50")
        recent = [dict(r) for r in rows]
    except Exception:
        with sqlite3.connect(os.path.join(APP_DIR, "music_sort_queue.db")) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT * FROM work_queue ORDER BY id DESC LIMIT 50")
            recent = [dict(r) for r in cur.fetchall()]
    return jsonify({
        "summary": summary,
        "recent_items": recent
    })

@app.route('/api/queue/enqueue_itunes', methods=['POST'])
def enqueue_itunes():
    import queue_manager
    count = queue_manager.add_items_from_csv()
    return jsonify({"status": "ok", "added": count})

@app.route('/api/queue/worker_status')
def get_worker_status():
    pid_file = os.path.join(APP_DIR, "worker.pid")
    is_running = False
    pid = None
    if os.path.exists(pid_file):
        try:
            with open(pid_file, 'r') as f:
                pid = int(f.read().strip())
            os.kill(pid, 0)
            is_running = True
        except (OSError, ValueError):
            is_running = False
    return jsonify({"running": is_running, "pid": pid})

@app.route('/api/queue/start_worker', methods=['POST'])
def start_worker():
    script = os.path.join(APP_DIR, "start_worker.sh")
    import subprocess
    subprocess.run([script], check=True)
    return jsonify({"status": "started"})

@app.route('/api/queue/stop_worker', methods=['POST'])
def stop_worker():
    script = os.path.join(APP_DIR, "stop_worker.sh")
    import subprocess
    subprocess.run([script], check=True)
    return jsonify({"status": "stopped"})

@app.route('/api/lyrics')
def get_lyrics_route():
    import lyrics_service
    artist = request.args.get('artist', '').strip()
    title = request.args.get('title', '').strip()
    album = request.args.get('album', '').strip()
    duration = request.args.get('duration')
    dur_val = float(duration) if duration and duration.replace('.','',1).isdigit() else None
    if not title:
        return jsonify({"found": False, "error": "Title is required"}), 400
    res = lyrics_service.get_lyrics(artist, title, album, dur_val)
    return jsonify(res)

@app.route('/api/lyrics/library')
def get_lyrics_library():
    import lyrics_service
    search = request.args.get('search', '').strip()
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 50))
    res = lyrics_service.list_cached_lyrics(search, page, limit)
    return jsonify(res)

@app.route('/api/lyrics/audio_match')
def lyrics_audio_match():
    """Finds matching local audio file or downloaded playlist MP3 for synced teleprompter playback."""
    from functions.db_pg import get_db_cursor
    import urllib.parse
    artist = request.args.get('artist', '').strip()
    title = request.args.get('title', '').strip()
    album = request.args.get('album', '').strip()
    if not title:
        return jsonify({"found": False, "error": "Title required"}), 400

    def resolve_audio_path(p):
        if not p:
            return None
        if os.path.exists(p):
            return p
        search_roots = [
            "/home/anthony/Music/SORTED LIBRARY",
            "/home/anthony/Music/itunes and wav files",
            "/media/anthony/ANTON_2TB/AudioArchive",
            "/home/anthony/Music/ONLINE PLAYLISTS/downloads"
        ]
        for root in search_roots:
            cand = os.path.join(root, p)
            if os.path.exists(cand):
                return cand
        return p  # return path as registered

    match = None
    try:
        with get_db_cursor(dict_cursor=True) as cur:
            # 1. Search cratedigging.local_files
            cur.execute("""
                SELECT song_title, artist_name, album_name, hdd_path, format, duration_seconds
                FROM cratedigging.local_files
                WHERE hdd_path IS NOT NULL
                  AND (LOWER(song_title) = LOWER(%s) OR song_title ILIKE %s)
                  AND (artist_name ILIKE %s OR %s = '')
                ORDER BY (LOWER(song_title) = LOWER(%s)) DESC, duration_seconds DESC NULLS LAST
                LIMIT 1;
            """, (title, f"%{title}%", f"%{artist}%", artist, title))
            row = cur.fetchone()
            if row and row['hdd_path']:
                resolved = resolve_audio_path(row['hdd_path'])
                match = {
                    "source": "local_files",
                    "title": row['song_title'] or title,
                    "artist": row['artist_name'] or artist,
                    "album": row['album_name'] or album,
                    "path": resolved,
                    "format": row['format'],
                    "duration": row['duration_seconds'],
                    "stream_url": f"/api/audio/stream?path={urllib.parse.quote(resolved)}&title={urllib.parse.quote(row['song_title'] or title)}&artist={urllib.parse.quote(row['artist_name'] or artist)}"
                }

            # 2. Search downloaded online playlist MP3s
            if not match:
                cur.execute("""
                    SELECT track_title, artist_name, local_mp3_path
                    FROM cratedigging.online_playlist_tracks
                    WHERE downloaded = TRUE AND local_mp3_path IS NOT NULL
                      AND (LOWER(track_title) = LOWER(%s) OR track_title ILIKE %s)
                    LIMIT 1;
                """, (title, f"%{title}%"))
                p_row = cur.fetchone()
                if p_row and p_row['local_mp3_path']:
                    resolved_p = resolve_audio_path(p_row['local_mp3_path'])
                    match = {
                        "source": "online_playlists",
                        "title": p_row['track_title'] or title,
                        "artist": p_row['artist_name'] or artist,
                        "path": resolved_p,
                        "format": "mp3",
                        "stream_url": f"/api/audio/stream?path={urllib.parse.quote(resolved_p)}&title={urllib.parse.quote(p_row['track_title'] or title)}&artist={urllib.parse.quote(p_row['artist_name'] or artist)}"
                    }
    except Exception as e:
        print(f"Error matching audio for lyrics: {e}")

    if match:
        return jsonify({"found": True, "match": match})
    return jsonify({"found": False, "message": "No local audio file mapped yet"})

@app.route('/api/live_activity')
def get_live_activity():
    import mb_library_crawler
    crawler_status = mb_library_crawler.get_crawler_status()

    # Auto-supervise: if crawler is stopped while pending songs remain, resurrect it immediately!
    if not crawler_status.get("running"):
        try:
            total_songs = crawler_status.get("total_songs", 0)
            analyzed = crawler_status.get("analyzed", 0)
            if (total_songs > 0 and analyzed < total_songs) or crawler_status.get("pending", 0) > 0:
                crawler_script = os.path.join(APP_DIR, "start_mb_crawler.sh")
                if os.path.exists(crawler_script):
                    import subprocess
                    subprocess.Popen(["/bin/bash", crawler_script], cwd=APP_DIR)
                    time.sleep(0.3)
                    crawler_status = mb_library_crawler.get_crawler_status()
        except Exception as sup_err:
            print(f"[Supervisor] Crawler auto-restart check: {sup_err}")
    
    pid_file = os.path.join(APP_DIR, "worker.pid")
    worker_running = False
    worker_pid = None
    if os.path.exists(pid_file):
        try:
            with open(pid_file, 'r') as f:
                worker_pid = int(f.read().strip())
            os.kill(worker_pid, 0)
            worker_running = True
        except (OSError, ValueError):
            worker_running = False
    
    active_worker_job = None
    try:
        from functions.db_pg import query_one
        row = query_one("SELECT * FROM cratedigging.pipeline_queue WHERE status = 'PROCESSING' LIMIT 1")
        if row:
            active_worker_job = dict(row)
    except Exception:
        with sqlite3.connect(os.path.join(APP_DIR, "music_sort_queue.db")) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT * FROM work_queue WHERE status = 'PROCESSING' LIMIT 1")
            row = cur.fetchone()
            if row:
                active_worker_job = dict(row)
            
    crawler_lines = []
    c_log = os.path.join(APP_DIR, "mb_crawler.log")
    if os.path.exists(c_log):
        try:
            with open(c_log, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
                crawler_lines = [l.strip() for l in lines[-15:] if l.strip()]
        except Exception:
            pass

    worker_lines = []
    w_log = os.path.join(APP_DIR, "worker.log")
    if os.path.exists(w_log):
        try:
            with open(w_log, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
                worker_lines = [l.strip() for l in lines[-15:] if l.strip()]
        except Exception:
            pass

    # Downloader live status across CBC & YouTube playlists
    downloader_status = {
        "running": False,
        "current_track": None,
        "downloaded_count": 0,
        "total_count": 0,
        "percent": 0.0,
        "source": None
    }
    try:
        from functions.online import cbc_playlogs
        if hasattr(cbc_playlogs, 'BATCH_DOWNLOAD_STATUS') and cbc_playlogs.BATCH_DOWNLOAD_STATUS.get("running"):
            bst = cbc_playlogs.BATCH_DOWNLOAD_STATUS
            dl_cnt = bst.get("downloaded_count", 0)
            tot_cnt = bst.get("total_count", 0)
            pct = round((dl_cnt / tot_cnt * 100), 1) if tot_cnt > 0 else 0.0
            downloader_status = {
                "running": True,
                "current_track": bst.get("current_track") or "Downloading CBC song...",
                "downloaded_count": dl_cnt,
                "total_count": tot_cnt,
                "percent": pct,
                "source": "CBC Radio Show"
            }
        else:
            import playlist_downloader
            if hasattr(playlist_downloader, 'BATCH_STATUS') and playlist_downloader.BATCH_STATUS.get("running"):
                pst = playlist_downloader.BATCH_STATUS
                curr_idx = pst.get("current_index", 0)
                tot_pl = pst.get("total_playlists", 0)
                pct = round((curr_idx / tot_pl * 100), 1) if tot_pl > 0 else 0.0
                downloader_status = {
                    "running": True,
                    "current_track": pst.get("current_title") or f"Playlist #{curr_idx + 1}",
                    "downloaded_count": curr_idx,
                    "total_count": tot_pl,
                    "percent": pct,
                    "source": "YouTube Music"
                }
            else:
                act = globals().get("active_downloads", {})
                active_items = [v for v in act.values() if isinstance(v, dict) and v.get("status") == "downloading"]
                if active_items:
                    downloader_status = {
                        "running": True,
                        "current_track": active_items[0].get("title") or "Downloading track...",
                        "downloaded_count": 1,
                        "total_count": len(active_items),
                        "percent": 50.0,
                        "source": "Direct Download"
                    }
    except Exception:
        pass

    # Artwork live status
    artwork_status = {"running": False, "done_folders": 0, "total_folders": 0, "current": None, "total_covers": 0}
    try:
        from album_artwork_fetcher import get_status as get_art_status
        art_st = get_art_status()
        artwork_status = {
            "running": bool(art_st.get("running")),
            "done_folders": art_st.get("done_folders", 0),
            "total_folders": art_st.get("total_folders", 0),
            "current": art_st.get("current"),
            "total_covers": (art_st.get("album_covers_on_disk", 0) + art_st.get("song_covers_on_disk", 0))
        }
    except Exception:
        pass

    return jsonify({
        "crawler": crawler_status,
        "worker": {
            "running": worker_running,
            "pid": worker_pid,
            "current_job": active_worker_job
        },
        "downloader": downloader_status,
        "artwork": artwork_status,
        "crawler_log": "\n".join(crawler_lines),
        "worker_log": "\n".join(worker_lines)
    })

# Online Playlists Manager routes
import playlist_downloader
import threading

active_downloads = {}

@app.route('/api/online_playlists')
def get_online_playlists():
    playlists = playlist_downloader.fetch_online_playlists()
    for pl in playlists:
        clean_title = "".join(c for c in pl['title'] if c.isalnum() or c in " ._-").strip() or "Playlist"
        json_meta = os.path.join(playlist_downloader.METADATA_DIR, f"{clean_title}.json")
        csv_meta = os.path.join(playlist_downloader.METADATA_DIR, f"{clean_title}.csv")
        m3u_meta = os.path.join(playlist_downloader.METADATA_DIR, f"{clean_title}.m3u")
        dl_dir = os.path.join(playlist_downloader.DOWNLOADS_DIR, clean_title)

        candidate_dirs = [
            os.path.join(playlist_downloader.DOWNLOADS_DIR, clean_title),
            os.path.join(playlist_downloader.DOWNLOADS_DIR, "Liked Music YouTube Music") if pl['id'] == 'LM' else None,
            os.path.join(playlist_downloader.DOWNLOADS_DIR, "Liked Music") if pl['id'] == 'LM' else None
        ]
        mp3_count = 0
        for cd in candidate_dirs:
            if cd and os.path.exists(cd):
                try:
                    c = len([f for f in os.listdir(cd) if f.endswith('.mp3')])
                    if c > mp3_count:
                        mp3_count = c
                except OSError:
                    pass

        total_items = pl.get('count', 0) or 0
        pl['exported'] = os.path.exists(json_meta)
        pl['meta_files'] = {
            'json': os.path.exists(json_meta),
            'csv': os.path.exists(csv_meta),
            'm3u': os.path.exists(m3u_meta)
        }
        pl['downloaded_count'] = mp3_count
        pl['is_complete'] = (total_items > 0) and (mp3_count >= total_items)
        pl['is_partial'] = (mp3_count > 0) and not pl['is_complete']
        pl['remaining_count'] = max(0, total_items - mp3_count) if total_items else 0
        pl['downloaded'] = pl['is_complete']
        pl['is_crate_derived'] = bool(pl.get('is_crate_derived')) or pl['title'].startswith('CRATE.')
        pl['is_downloading'] = active_downloads.get(pl['id'], {}).get('status') == 'downloading'
    return jsonify({"playlists": playlists, "total": len(playlists)})

@app.route('/api/online_playlists/export', methods=['POST'])
def export_online_playlist():
    data = request.json or {}
    pid = data.get('playlist_id')
    if not pid:
        return jsonify({"error": "Missing playlist_id"}), 400
    try:
        res = playlist_downloader.export_playlist_metadata(pid)
        return jsonify({"status": "success", "result": res})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/online_playlists/download', methods=['POST'])
def download_online_playlist():
    data = request.json or {}
    pid = data.get('playlist_id')
    title = data.get('title')
    if not pid:
        return jsonify({"error": "Missing playlist_id"}), 400
    
    if active_downloads.get(pid, {}).get('status') == 'downloading':
        return jsonify({"status": "already_running"})

    active_downloads[pid] = {"status": "downloading", "title": title or pid, "started_at": datetime.utcnow().isoformat()}

    def run_dl():
        try:
            res = playlist_downloader.download_playlist_audio(pid, custom_name=title)
            active_downloads[pid] = {"status": "completed", "result": res}
        except Exception as e:
            active_downloads[pid] = {"status": "error", "error": str(e)}

    t = threading.Thread(target=run_dl, daemon=True)
    t.start()
    return jsonify({"status": "started", "playlist_id": pid})

@app.route('/api/online_playlists/download_all', methods=['POST'])
def download_all_online_playlists():
    if playlist_downloader.BATCH_STATUS.get("running"):
        return jsonify({"status": "already_running", "batch": playlist_downloader.BATCH_STATUS})
    
    def run_all():
        playlist_downloader.download_all_playlists()

    t = threading.Thread(target=run_all, daemon=True)
    t.start()
    return jsonify({"status": "started"})

@app.route('/api/online_playlists/export_all', methods=['POST'])
def export_all_online_playlists():
    if playlist_downloader.BATCH_STATUS.get("running"):
        return jsonify({"status": "already_running", "batch": playlist_downloader.BATCH_STATUS})
    
    def run_all():
        playlist_downloader.export_all_playlists()

    t = threading.Thread(target=run_all, daemon=True)
    t.start()
    return jsonify({"status": "started"})

@app.route('/api/online_playlists/status')
def get_download_status():
    return jsonify({
        "active_downloads": active_downloads,
        "batch": playlist_downloader.BATCH_STATUS
    })

@app.route('/api/online_playlists/tracks')
def get_online_playlist_tracks():
    pid = request.args.get('id', '')
    title = request.args.get('title', '')
    if not pid:
        return jsonify({"error": "Missing playlist id"}), 400
    tracks = playlist_downloader.get_cached_or_live_playlist_tracks(pid, title)
    return jsonify({"playlist_id": pid, "tracks": tracks, "total": len(tracks)})

@app.route('/api/online_playlists/download_track', methods=['POST'])
def download_single_online_track():
    data = request.json or {}
    vid = data.get('video_id') or data.get('id')
    pl_title = data.get('playlist_title') or "Liked Music"
    if not vid:
        return jsonify({"error": "Missing video_id"}), 400
    try:
        res = playlist_downloader.download_single_track(vid, playlist_title=pl_title)
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# -------------------------------------------------------------
# CBC Music Playlogs Routes (Inspired by PlaylogRipper)
# -------------------------------------------------------------
import functions.online.cbc_playlogs as cbc_playlogs

@app.route('/api/cbc_playlogs/summary')
def get_cbc_playlogs_summary():
    return jsonify(cbc_playlogs.get_shows_summary())

@app.route('/api/cbc_playlogs/tracks')
def get_cbc_playlogs_tracks():
    show = request.args.get('show', 'all')
    station = request.args.get('station', 'all')
    date_str = request.args.get('date', '')
    search = request.args.get('search', '')
    download_status = request.args.get('download_status', 'all')
    season = request.args.get('season', 'all')
    year = request.args.get('year', 'all')
    month = request.args.get('month', 'all')
    cancon = request.args.get('cancon', '').lower() in ('true', '1')
    sort_by = request.args.get('sort_by', 'date_desc')
    try:
        page = max(1, int(request.args.get('page', 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        limit = min(200, max(1, int(request.args.get('limit', 50))))
    except (ValueError, TypeError):
        limit = 50
    offset = (page - 1) * limit
    res = cbc_playlogs.query_playlog_tracks(
        show_name=show if show != 'all' else None,
        station=station if station != 'all' else None,
        date_str=date_str or None,
        search=search or None,
        download_status=download_status if download_status != 'all' else None,
        season=season if season != 'all' else None,
        play_year=year if year != 'all' else None,
        play_month=month if month != 'all' else None,
        cancon_only=cancon,
        sort_by=sort_by,
        limit=limit,
        offset=offset
    )
    res['page'] = page
    return jsonify(res)

@app.route('/api/cbc_playlogs/import', methods=['POST'])
def trigger_cbc_import():
    data = request.json or {}
    csv_p = data.get('csv_path') or "/home/anthony/GoogleDrive/combined_playlogs.csv"
    max_rec = data.get('max_records')
    show = data.get('show_name')
    station = data.get('station')
    cancon = data.get('is_cancon')
    started = cbc_playlogs.start_import_background(csv_p, max_rec, default_show=show, default_station=station, is_cancon=cancon)
    return jsonify({"started": started, "status": cbc_playlogs.IMPORT_STATUS})

@app.route('/api/playlogs/preview_csv', methods=['POST'])
def preview_playlog_csv():
    target_path = None
    if 'file' in request.files:
        f = request.files['file']
        if f.filename:
            save_path = os.path.join('/tmp', f'upload_{int(time.time())}_{f.filename}')
            f.save(save_path)
            target_path = save_path
    elif request.json and request.json.get('file_path'):
        target_path = request.json.get('file_path')

    if not target_path or not os.path.exists(target_path):
        return jsonify({"success": False, "error": "No valid file or file_path provided"}), 400

    res = cbc_playlogs.preview_csv_file(target_path)
    res['file_path'] = target_path
    return jsonify(res)

@app.route('/api/playlogs/import_csv', methods=['POST'])
def import_playlog_csv():
    target_path = None
    show_name = None
    station = None
    is_cancon = None

    if 'file' in request.files:
        f = request.files['file']
        show_name = request.form.get('show_name') or "CBC Radio 3"
        station = request.form.get('station') or "CBC_R3"
        is_cancon = request.form.get('is_cancon', 'true').lower() in ('true', '1', 'yes')
        if f.filename:
            save_path = os.path.join('/tmp', f'upload_{int(time.time())}_{f.filename}')
            f.save(save_path)
            target_path = save_path
    else:
        data = request.json or {}
        target_path = data.get('file_path')
        show_name = data.get('show_name') or "CBC Radio 3"
        station = data.get('station') or "CBC_R3"
        is_cancon = data.get('is_cancon', True)

    if not target_path or not os.path.exists(target_path):
        return jsonify({"success": False, "error": f"File not found: {target_path}"}), 400

    res = cbc_playlogs.import_csv_file(
        csv_path=target_path,
        default_show=show_name,
        default_station=station,
        is_cancon=is_cancon
    )
    return jsonify(res)

@app.route('/api/cbc_playlogs/import_status')
def get_cbc_import_status():
    return jsonify(cbc_playlogs.IMPORT_STATUS)

@app.route('/api/cbc_playlogs/rip_live', methods=['POST'])
def rip_cbc_live():
    data = request.json or {}
    show = data.get('show_name') or "Mornings"
    dt_str = data.get('date')
    target_dt = None
    if dt_str:
        try:
            target_dt = datetime.strptime(dt_str, '%Y-%m-%d').date()
        except Exception:
            pass
    res = cbc_playlogs.rip_cbc_live_day(show, target_dt)
    return jsonify(res)

@app.route('/api/cbc_playlogs/download_track', methods=['POST'])
def download_cbc_track():
    data = request.json or {}
    track_id = data.get('track_id') or data.get('id')
    if not track_id:
        return jsonify({"error": "Missing track id"}), 400
    res = cbc_playlogs.download_playlog_track(int(track_id))
    return jsonify(res)

@app.route('/api/cbc_playlogs/download_show', methods=['POST'])
def download_cbc_show():
    data = request.json or {}
    show = data.get('show_name') or "all"
    dt_str = data.get('date')
    try:
        max_tracks = int(data.get('max_tracks', 50))
    except (ValueError, TypeError):
        max_tracks = 50
    started = cbc_playlogs.start_download_show_background(show, dt_str, max_tracks)
    return jsonify({"started": started, "status": cbc_playlogs.BATCH_DOWNLOAD_STATUS})

@app.route('/api/cbc_playlogs/download_status')
def get_cbc_download_status():
    return jsonify(cbc_playlogs.BATCH_DOWNLOAD_STATUS)

# -------------------------------------------------------------
# Player State, Thumbs Up / Down Ratings, and History Routes
# -------------------------------------------------------------
@app.route('/api/player/rate', methods=['POST'])
def rate_track():
    """
    Rates a track: 1 (Thumbs Up), -1 (Thumbs Down), or 0 (Clear).
    Saves to cratedigging.user_ratings so it appears in Crate Digging Thumbs Up Bin.
    """
    data = request.json or {}
    artist = (data.get('artist') or '').strip()
    title = (data.get('title') or '').strip()
    rating = int(data.get('rating', 1))
    cover_url = data.get('cover_url') or ''
    stream_url = data.get('stream_url') or ''
    source = data.get('source') or 'player'

    if not title:
        return jsonify({"error": "Missing title"}), 400

    try:
        from functions.db_pg import execute_query
        if rating == 0:
            execute_query("DELETE FROM cratedigging.user_ratings WHERE LOWER(artist) = LOWER(%s) AND LOWER(title) = LOWER(%s);", (artist, title))
            return jsonify({"success": True, "rating": 0, "message": "Rating removed"})

        execute_query("""
            INSERT INTO cratedigging.user_ratings (title, artist, rating, source, cover_url, stream_url, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (artist, title) DO UPDATE
            SET rating = EXCLUDED.rating, cover_url = EXCLUDED.cover_url, stream_url = EXCLUDED.stream_url, updated_at = NOW();
        """, (title, artist, rating, source, cover_url, stream_url))
        return jsonify({"success": True, "rating": rating, "message": "Rating saved"})
    except Exception as e:
        app.logger.error(f"Error rating track: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/player/ratings')
def get_player_ratings():
    """Returns mapping of 'artist - title' -> rating."""
    try:
        from functions.db_pg import query_all
        rows = query_all("SELECT title, artist, rating FROM cratedigging.user_ratings;", as_dict=True)
        ratings_map = {}
        for r in rows:
            key = f"{r['artist'].strip().lower()} - {r['title'].strip().lower()}"
            ratings_map[key] = r['rating']
        return jsonify({"success": True, "ratings": ratings_map})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "ratings": {}})

@app.route('/api/crates/thumbs_up')
def get_thumbs_up_bin():
    """Returns all tracks marked with Thumbs Up (rating = 1) for Crate Digging."""
    try:
        from functions.db_pg import query_all
        import urllib.parse
        rows = query_all("""
            SELECT id, title, artist, cover_url, stream_url, created_at, updated_at
            FROM cratedigging.user_ratings
            WHERE rating = 1
            ORDER BY updated_at DESC;
        """, as_dict=True)
        tracks = []
        for r in rows:
            clean_art = r['artist'] or 'Unknown Artist'
            clean_tit = r['title'] or 'Unknown Track'
            c_url = r['cover_url'] or f"/api/cover?artist={urllib.parse.quote(clean_art)}&album="
            s_url = r['stream_url'] or f"/api/audio/stream?title={urllib.parse.quote(clean_tit)}&artist={urllib.parse.quote(clean_art)}"
            tracks.append({
                "id": r['id'],
                "title": clean_tit,
                "artist": clean_art,
                "cover_url": c_url,
                "stream_url": s_url,
                "rating": 1,
                "rated_at": str(r['updated_at'])
            })
        return jsonify({"success": True, "total": len(tracks), "tracks": tracks})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "tracks": []})

@app.route('/api/player/history', methods=['GET', 'POST'])
def player_history():
    """
    GET: Returns the last 100 played songs.
    POST: Records a played track into playback history and trims to 100 entries.
    """
    from functions.db_pg import execute_query, query_all
    if request.method == 'POST':
        data = request.json or {}
        title = (data.get('title') or '').strip()
        artist = (data.get('artist') or '').strip()
        album = (data.get('album') or '').strip()
        cover_url = data.get('cover_url') or ''
        stream_url = data.get('stream_url') or ''
        duration = float(data.get('duration_seconds') or 0.0)
        deck = data.get('deck') or 'A'

        if not title:
            return jsonify({"error": "Missing title"}), 400

        try:
            execute_query("""
                INSERT INTO cratedigging.playback_history 
                (title, artist, album, cover_url, stream_url, duration_seconds, deck, played_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW());
            """, (title, artist, album, cover_url, stream_url, duration, deck))

            # Trim to retain only last 100
            execute_query("""
                DELETE FROM cratedigging.playback_history
                WHERE id NOT IN (
                    SELECT id FROM cratedigging.playback_history ORDER BY played_at DESC LIMIT 100
                );
            """)
            return jsonify({"success": True})
        except Exception as e:
            app.logger.warning(f"Error logging playback history: {e}")
            return jsonify({"error": str(e)}), 500
    else:
        try:
            rows = query_all("""
                SELECT id, title, artist, album, cover_url, stream_url, duration_seconds, deck, played_at
                FROM cratedigging.playback_history
                ORDER BY played_at DESC
                LIMIT 100;
            """, as_dict=True)
            for r in rows:
                r['played_at'] = str(r['played_at'])
            return jsonify({"success": True, "total": len(rows), "history": rows})
        except Exception as e:
            return jsonify({"success": False, "error": str(e), "history": []})

@app.route('/api/player/play_count', methods=['POST'])
def increment_play_count():
    """Increments the persistent play counter for a song in PostgreSQL."""
    data = request.json or {}
    artist = (data.get('artist') or '').strip()
    title = (data.get('title') or '').strip()
    if not title:
        return jsonify({"error": "Missing title"}), 400

    try:
        from functions.db_pg import execute_query, query_one
        row = query_one("""
            INSERT INTO cratedigging.play_counts (artist, title, play_count, last_played_at)
            VALUES (%s, %s, 1, NOW())
            ON CONFLICT (artist, title) DO UPDATE
            SET play_count = cratedigging.play_counts.play_count + 1, last_played_at = NOW()
            RETURNING play_count;
        """, (artist, title), as_dict=True)
        count = row['play_count'] if row else 1
        return jsonify({"success": True, "artist": artist, "title": title, "play_count": count})
    except Exception as e:
        app.logger.warning(f"Error updating play count: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/cbc_playlogs/track/<int:track_id>')
def get_single_cbc_track(track_id):
    tr = cbc_playlogs.get_playlog_track(track_id)
    if not tr:
        return jsonify({"success": False, "error": "Track not found"}), 404
    return jsonify({"success": True, "track": tr})

STREAM_CACHE = {}

@app.route('/api/audio/stream')
def stream_audio():
    """
    Streams local audio file with HTTP Range support (206 Partial Content) 
    for instant HTML5 playback and seeking, or falls back to direct YouTube streaming with zero-hang caching.
    """
    from flask import request, send_file, abort, redirect
    import mimetypes, urllib.parse, time, subprocess

    raw_path = request.args.get('path', '')
    path = urllib.parse.unquote(raw_path) if raw_path else ''
    artist = request.args.get('artist', '').strip()
    title = request.args.get('title', '').strip()
    video_id = request.args.get('video_id', '').strip()
    track_id = request.args.get('id', '').strip()

    target_file = None
    if path and os.path.exists(path):
        target_file = path
    else:
        # Fast DB check for local file without freezing on disk walks
        from functions.db_pg import get_connection
        try:
            with get_connection() as conn:
                with conn.cursor() as cur:
                    if track_id and track_id.isdigit():
                        cur.execute("SELECT local_path, video_id FROM cratedigging.cbc_playlogs WHERE id = %s;", (int(track_id),))
                        row = cur.fetchone()
                        if row:
                            if row[0] and os.path.exists(row[0]):
                                target_file = row[0]
                            if row[1] and not video_id:
                                video_id = row[1]
                    if not target_file and (artist or title):
                        cur.execute("SELECT local_path FROM cratedigging.cbc_playlogs WHERE artist ILIKE %s AND song_title ILIKE %s AND local_path IS NOT NULL LIMIT 1;", (artist, title))
                        row = cur.fetchone()
                        if row and row[0] and os.path.exists(row[0]):
                            target_file = row[0]
        except Exception as e:
            app.logger.warning(f"Error querying DB for track: {e}")

    # If local file is available, stream with Range support
    if target_file and os.path.exists(target_file):
        real_path = os.path.realpath(target_file)
        if not real_path.startswith('/home/anthony/Music'):
            return jsonify({"error": "Forbidden: Path outside music library"}), 403

        mime, _ = mimetypes.guess_type(real_path)
        if not mime:
            ext = os.path.splitext(real_path)[1].lower()
            mime = ('audio/mpeg' if ext == '.mp3' else
                    'audio/mp4' if ext in ('.m4a', '.mp4') else
                    'audio/wav' if ext == '.wav' else
                    'audio/flac' if ext == '.flac' else
                    'audio/ogg' if ext in ('.ogg', '.opus') else
                    'application/octet-stream')

        return send_file(real_path, mimetype=mime, conditional=True)

    # Remote streaming fallback (YouTube Music / Web Audio)
    cache_key = f"{artist}:{title}:{video_id}".lower()
    if cache_key in STREAM_CACHE and STREAM_CACHE[cache_key]['expire'] > time.time():
        return redirect(STREAM_CACHE[cache_key]['url'], code=302)

    if not video_id and (artist or title):
        video_id = cbc_playlogs.search_youtube_video_id(artist, title)

    if video_id:
        try:
            cmd = playlist_downloader.get_ytdlp_cmd() + ['-f', 'bestaudio/best', '-g', f'https://www.youtube.com/watch?v={video_id}']
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
            if res.returncode == 0 and res.stdout.strip():
                stream_url = res.stdout.strip().splitlines()[0]
                STREAM_CACHE[cache_key] = {
                    'url': stream_url,
                    'expire': time.time() + 1800 # 30 min cache
                }
                return redirect(stream_url, code=302)
        except Exception as e:
            app.logger.warning(f"Error resolving remote audio stream for {video_id}: {e}")

    return jsonify({"error": "Audio stream could not be resolved"}), 404

# Record Collection tab: routes live in record_collection.py
from record_collection import records_bp
app.register_blueprint(records_bp)

# Record Store 3D Visualizer tab: routes live in functions/cratedigging/record_store_api.py
from functions.cratedigging.record_store_api import record_store_bp
app.register_blueprint(record_store_bp)

# Vinyl Exclusives (Undigitized Physical Vinyl Collection)
from functions.library.vinyl_exclusives import vinyl_exclusives_bp
app.register_blueprint(vinyl_exclusives_bp)

# Dual-Pass Vinyl Metadata Augmenter (Pass 1: Z->A, Pass 2: A->Z)
from functions.cratedigging.record_augmenter import record_augmenter_bp
app.register_blueprint(record_augmenter_bp)

# Indie88 Online Stream Capture Agent
from functions.online.indie88_capture import indie88_bp, start_daily_agent_if_needed
app.register_blueprint(indie88_bp)
start_daily_agent_if_needed()

@app.route('/api/cover')
def api_cover():
    """
    Serve cover artwork directly from PostgreSQL BYTEA blob with disk file fallback.
    Accepts ?path=..., ?id=..., ?album_id=..., ?artist=..., or ?album=...
    Falls back to a sleek dark vinyl record SVG with orange (#f4902c) core.
    """
    import io
    import uuid
    from flask import request, send_file, make_response

    raw_path = request.args.get('path', '').strip()
    raw_id = request.args.get('id', '').strip()
    raw_album_id = request.args.get('album_id', '').strip()
    raw_artist = request.args.get('artist', '').strip()
    raw_album = request.args.get('album', '').strip()
    raw_title = request.args.get('title', '').strip()

    valid_uuid = None
    target_id = raw_id or (raw_path if '-' in raw_path and len(raw_path) == 36 else None)
    if target_id:
        try:
            valid_uuid = str(uuid.UUID(target_id))
        except ValueError:
            valid_uuid = None

    # 1. Query PostgreSQL BYTEA
    try:
        from functions.db_pg import get_db_cursor
        with get_db_cursor(commit=False) as cur:
            row = None
            if raw_album_id and raw_album_id.isdigit():
                cur.execute(
                    "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE album_id = %s AND image_blob IS NOT NULL LIMIT 1",
                    (int(raw_album_id),)
                )
                row = cur.fetchone()

            if not row and (raw_path or valid_uuid):
                cur.execute(
                    "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE cover_path = %s OR id = %s::uuid LIMIT 1",
                    (raw_path, valid_uuid)
                )
                row = cur.fetchone()

            if not row and raw_path:
                real_p = os.path.realpath(raw_path)
                cur.execute(
                    "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE cover_path = %s LIMIT 1",
                    (real_p,)
                )
                row = cur.fetchone()
                if not row:
                    folder = os.path.dirname(real_p)
                    cur.execute(
                        "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE folder_path = %s AND image_blob IS NOT NULL LIMIT 1",
                        (folder,)
                    )
                    row = cur.fetchone()

            if not row and (raw_artist or raw_album):
                if raw_artist and raw_album:
                    cur.execute(
                        "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE artist ILIKE %s AND album ILIKE %s AND (image_blob IS NOT NULL OR cover_path IS NOT NULL) LIMIT 1",
                        (f"%{raw_artist}%", f"%{raw_album}%")
                    )
                    row = cur.fetchone()
                if not row and raw_album:
                    cur.execute(
                        "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE album ILIKE %s AND (image_blob IS NOT NULL OR cover_path IS NOT NULL) LIMIT 1",
                        (f"%{raw_album}%",)
                    )
                    row = cur.fetchone()
                if not row and raw_artist:
                    cur.execute(
                        "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE artist ILIKE %s AND (image_blob IS NOT NULL OR cover_path IS NOT NULL) LIMIT 1",
                        (f"%{raw_artist}%",)
                    )
                    row = cur.fetchone()

            if row:
                if row[0]:
                    blob_data = bytes(row[0])
                    mime = row[1] or 'image/jpeg'
                    resp = make_response(send_file(
                        io.BytesIO(blob_data),
                        mimetype=mime,
                        as_attachment=False
                    ))
                    resp.headers['Content-Type'] = mime
                    resp.headers['Cache-Control'] = 'public, max-age=86400'
                    resp.headers['X-Cover-Source'] = 'PostgreSQL-BYTEA'
                    return resp
                elif len(row) > 2 and row[2] and os.path.exists(row[2]):
                    raw_path = row[2]
    except Exception as e:
        app.logger.warning(f"Error querying cover blob from PostgreSQL: {e}")

    # 2. Fallback to disk file if blob is not yet present
    if raw_path:
        real_p = os.path.realpath(raw_path)
        is_cover = real_p.endswith('.COVER.jpg') or real_p.endswith('.Album.Cover.jpg')
        is_scan = real_p.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')) and ('/scans/' in real_p or '/record collection/' in real_p)
        if (is_cover or is_scan) and os.path.exists(real_p):
            mime = 'image/png' if real_p.lower().endswith('.png') else 'image/webp' if real_p.lower().endswith('.webp') else 'image/jpeg'
            resp = make_response(send_file(real_p, mimetype=mime))
            resp.headers['Content-Type'] = mime
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            resp.headers['X-Cover-Source'] = 'Disk-Fallback'
            return resp

    # 2.5 Dynamic online artwork resolution (iTunes / Remote Cover)
    if raw_artist or raw_album:
        try:
            from functions.db_pg import get_db_cursor
            with get_db_cursor(commit=False) as cur:
                # 1. Check if cbc or indie88 playlogs has a verified remote cover
                cur.execute(
                    "SELECT cover_url FROM cratedigging.cbc_playlogs WHERE artist ILIKE %s AND cover_url IS NOT NULL AND cover_url != '' LIMIT 1",
                    (f"%{raw_artist}%",)
                )
                c_row = cur.fetchone()
                if not c_row:
                    cur.execute(
                        "SELECT cover_url FROM cratedigging.indie88_playlogs WHERE artist ILIKE %s AND cover_url IS NOT NULL AND cover_url != '' LIMIT 1",
                        (f"%{raw_artist}%",)
                    )
                    c_row = cur.fetchone()
                if c_row and c_row[0] and str(c_row[0]).startswith("http"):
                    from flask import redirect
                    resp = redirect(c_row[0], code=302)
                    resp.headers['Cache-Control'] = 'public, max-age=604800'
                    return resp
        except Exception:
            pass

        # 2. Fast iTunes Search API lookup (cached with 7-day client cache)
        try:
            import urllib.request
            import urllib.parse
            import json
            clean_alb = raw_album
            for ignore in ['indie88 broadcast', 'cbc broadcast', 'broadcast', 'live', 'mornings', 'after dark', 'drive', 'nightstream']:
                if clean_alb.lower().startswith(ignore) or clean_alb.lower() == ignore:
                    clean_alb = ''
                    break
            term = f"{raw_artist} {clean_alb or raw_title}".strip()
            if not term:
                term = raw_artist
            if term:
                q_url = f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&limit=1"
                req = urllib.request.Request(q_url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
                with urllib.request.urlopen(req, timeout=1.8) as it_resp:
                    if it_resp.status == 200:
                        it_data = json.loads(it_resp.read().decode('utf-8'))
                        if it_data.get('resultCount', 0) > 0:
                            art_url = it_data['results'][0].get('artworkUrl100', '')
                            if art_url:
                                high_res = art_url.replace('100x100bb', '600x600bb')
                                from flask import redirect
                                resp = redirect(high_res, code=302)
                                resp.headers['Cache-Control'] = 'public, max-age=604800'
                                return resp
        except Exception:
            pass

    # 3. Clean SVG placeholder fallback with orange vinyl label
    vinyl_svg = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <rect width="100" height="100" fill="#0c0d12"/>
  <circle cx="50" cy="50" r="46" fill="#14151b" stroke="#252632" stroke-width="2"/>
  <circle cx="50" cy="50" r="34" fill="none" stroke="#20212a" stroke-width="1.5"/>
  <circle cx="50" cy="50" r="22" fill="none" stroke="#2b2d38" stroke-width="1"/>
  <circle cx="50" cy="50" r="14" fill="#f4902c"/>
  <circle cx="50" cy="50" r="4.5" fill="#0c0d12"/>
</svg>'''
    resp = make_response(vinyl_svg)
    resp.headers['Content-Type'] = 'image/svg+xml'
    resp.headers['Cache-Control'] = 'public, max-age=86400'
    resp.headers['X-Cover-Source'] = 'Placeholder-SVG'
    return resp

# ==============================================================================
# Pristine Mother Copy & Audio Provenance API Endpoints
# ==============================================================================
import functions.library.pristine_mother_copy as pristine_engine

@app.route('/api/pristine/summary')
def get_pristine_summary():
    """Returns catalog metrics, physical vinyl wins, and fidelity format distribution."""
    try:
        summary = pristine_engine.get_pristine_summary()
        return jsonify(summary)
    except Exception as e:
        app.logger.error(f"Error fetching pristine summary: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/pristine/catalog')
def get_pristine_catalog():
    """Returns paginated, searchable, filterable list of pristine mother copies."""
    page = request.args.get('page', 1, type=int)
    limit = request.args.get('limit', 50, type=int)
    filter_mode = request.args.get('filter_mode') or request.args.get('filter', 'all')
    search = request.args.get('search', '').strip()

    try:
        catalog = pristine_engine.get_pristine_catalog(
            page=page,
            limit=limit,
            filter_mode=filter_mode,
            search=search
        )
        return jsonify(catalog)
    except Exception as e:
        app.logger.error(f"Error fetching pristine catalog: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/pristine/analyze', methods=['POST'])
def trigger_pristine_analyze():
    """Triggers background resolution run for all works across physical & digital collections."""
    try:
        limit = request.args.get('limit', type=int)
        started, msg = pristine_engine.trigger_background_analysis(limit=limit)
        return jsonify({
            "status": "started" if started else "already_running",
            "message": msg
        })
    except Exception as e:
        app.logger.error(f"Error triggering pristine analysis: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/pristine/analyze/status')
def get_pristine_analyze_status():
    """Returns real-time status/progress of background pristine catalog resolution."""
    return jsonify(pristine_engine.get_analysis_status())

# ==============================================================================
# Auto-Generated Genre Cloud & Local Playlists API Endpoints
# ==============================================================================
import re
from functions.online import genre_playlist_creator

@app.route('/api/genre_playlists')
def get_genre_playlists():
    try:
        playlists = genre_playlist_creator.get_all_genre_playlists()
        return jsonify({
            "playlists": playlists,
            "total": len(playlists),
            "status": genre_playlist_creator.GENERATION_STATUS
        })
    except Exception as e:
        app.logger.error(f"Error fetching genre playlists: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/genre_playlists/generate', methods=['POST'])
def generate_genre_playlists_endpoint():
    try:
        if genre_playlist_creator.GENERATION_STATUS.get("running"):
            return jsonify({
                "status": "already_running",
                "message": "Genre playlist generation is already running.",
                "generation_status": genre_playlist_creator.GENERATION_STATUS
            })
        started = genre_playlist_creator.start_background_scan()
        return jsonify({
            "status": "started" if started else "already_running",
            "message": "Background genre playlist generation started.",
            "generation_status": genre_playlist_creator.GENERATION_STATUS
        })
    except Exception as e:
        app.logger.error(f"Error starting genre playlist generation: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/genre_playlists/status')
def get_genre_playlists_status():
    return jsonify(genre_playlist_creator.GENERATION_STATUS)

@app.route('/api/genre_playlists/<genre_id>/tracks')
def get_genre_playlist_tracks_endpoint(genre_id):
    try:
        tracks = genre_playlist_creator.get_genre_playlist_tracks(genre_id)
        return jsonify({
            "genre_id": genre_id,
            "tracks": tracks,
            "total": len(tracks)
        })
    except Exception as e:
        app.logger.error(f"Error fetching genre tracks for {genre_id}: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/genre_playlists/<genre_id>/download_m3u')
def download_genre_playlist_m3u_endpoint(genre_id):
    try:
        row = genre_playlist_creator.query_one(
            "SELECT id, genre_name, playlist_m3u_path FROM cratedigging.genre_playlists WHERE id = %s OR lower(genre_name) = lower(%s) LIMIT 1;",
            (genre_id, genre_id), as_dict=True
        )
        m3u_path = row.get("playlist_m3u_path") if row else None
        genre_name = row.get("genre_name") if row else genre_id
        
        if not m3u_path or not os.path.exists(m3u_path):
            cand = os.path.join(genre_playlist_creator.GENRE_PLAYLISTS_DIR, f"{genre_id}.m3u")
            if os.path.exists(cand):
                m3u_path = cand
            else:
                return jsonify({"error": f"M3U playlist not found for {genre_id}"}), 404

        clean_name = re.sub(r'[^a-zA-Z0-9_\-]+', '_', genre_name)
        return send_file(m3u_path, as_attachment=True, download_name=f"{clean_name}.m3u", mimetype="audio/x-mpegurl")
    except Exception as e:
        app.logger.error(f"Error downloading M3U for {genre_id}: {e}")
        return jsonify({"error": str(e)}), 500

# -------------------------------------------------------------
# YouTube & Google Music Crate Playlist Push Endpoints
# -------------------------------------------------------------
@app.route('/api/youtube/push_crate', methods=['POST'])
def youtube_push_crate_endpoint():
    """Pushes a single crate to YouTube as CRATE.<PLAYLISTNAME>."""
    from functions.online.youtube_crate_pusher import push_crate_to_youtube
    try:
        data = request.get_json(silent=True) or {}
        crate_id = data.get('crate_id') or request.args.get('crate_id')
        if not crate_id:
            return jsonify({"error": "Missing crate_id parameter"}), 400
        custom_name = data.get('custom_name') or request.args.get('custom_name')
        max_tracks = int(data.get('max_tracks', 100))
        privacy = data.get('privacy', 'PRIVATE').upper()

        res = push_crate_to_youtube(crate_id, custom_name=custom_name, max_tracks=max_tracks, privacy=privacy)
        return jsonify(res)
    except Exception as e:
        app.logger.error(f"Error pushing crate to YouTube: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/youtube/push_all_crates', methods=['POST'])
def youtube_push_all_crates_endpoint():
    """Launches background worker to push all genre crates to YouTube."""
    from functions.online.youtube_crate_pusher import start_push_all_crates_background, PUSH_STATUS
    try:
        data = request.get_json(silent=True) or {}
        max_tracks = int(data.get('max_tracks_per_crate', 50))
        privacy = data.get('privacy', 'PRIVATE').upper()

        started = start_push_all_crates_background(max_tracks_per_crate=max_tracks, privacy=privacy)
        return jsonify({
            "status": "started" if started else "already_running",
            "push_status": PUSH_STATUS
        })
    except Exception as e:
        app.logger.error(f"Error starting push all crates to YouTube: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/youtube/push_status')
def youtube_push_status_endpoint():
    """Returns current live status of background crate push to YouTube."""
    from functions.online.youtube_crate_pusher import PUSH_STATUS
    return jsonify(PUSH_STATUS)

@app.route('/api/analytics/comprehensive')
def get_comprehensive_analytics():
    """Returns multi-dimensional dataset analytics: Vinyl -> Hi-Res -> Digital, spatial, and chronological."""
    from functions.library.collection_analytics import get_comprehensive_stats
    try:
        data = get_comprehensive_stats()
        return jsonify({"status": "ok", "analytics": data})
    except Exception as e:
        app.logger.error(f"Error computing comprehensive analytics: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500

@app.route('/api/timeline')
def get_timeline():
    """Returns chronologically indexed release & pressing timeline dataset."""
    from functions.library.timeline_engine import get_timeline_data
    try:
        era_id = request.args.get('era', 'all')
        filter_type = request.args.get('filter', '')
        search = request.args.get('search', '')
        limit = request.args.get('limit', 300, type=int)
        data = get_timeline_data(era_id=era_id, filter_type=filter_type, search=search, limit=limit)
        return jsonify({"status": "ok", "timeline": data})
    except Exception as e:
        app.logger.error(f"Error generating timeline: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500

@app.route('/api/download/<file_type>')
def download_file(file_type):
    if file_type == 'excel':
        return send_file(EXCEL_PATH, as_attachment=True, download_name="Music_Comparison_Library.xlsx")
    elif file_type.endswith('.csv'):
        csv_path = os.path.join(APP_DIR, file_type)
        if os.path.exists(csv_path):
            return send_file(csv_path, as_attachment=True, download_name=file_type)
    return jsonify({'error': 'File not found'}), 404

def start_artwork_supervisor():
    """Artwork Worker Supervisor: Ensures the artwork worker is ALWAYS running in the background."""
    import time
    import subprocess
    import cover_art_worker

    def supervisor_loop():
        time.sleep(2)  # initial brief delay on server boot
        while True:
            try:
                st = cover_art_worker.status()
                if not st.get("running"):
                    log_file = open(os.path.join(APP_DIR, "cover_worker.log"), "a")
                    proc = subprocess.Popen(
                        [sys.executable, "-u", os.path.join(APP_DIR, "cover_art_worker.py"), "--run"],
                        stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
                    )
                    app.logger.info(f"Artwork Supervisor: Started cover_art_worker (PID {proc.pid})")
            except Exception as e:
                app.logger.error(f"Artwork Supervisor Error: {e}")
            time.sleep(12)  # Check every 12 seconds to guarantee artwork worker is always active

    sup_thread = threading.Thread(target=supervisor_loop, daemon=True, name="ArtworkSupervisorThread")
    sup_thread.start()

if __name__ == '__main__':
    load_data()
    start_artwork_supervisor()
    port = int(os.environ.get('PORT', 33333))
    print(f"\n============================================================")
    print(f"CrateDigging.Like.audio — INTERACTIVE MUSIC PLATFORM")
    print(f"Open your browser at: http://localhost:{port}")
    print(f"============================================================\n")
    app.run(host='0.0.0.0', port=port, debug=False)
