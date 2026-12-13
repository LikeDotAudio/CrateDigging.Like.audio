#!/usr/bin/env python3
"""
Interactive Web Application for MUSIC SORT
Serves real-time comparison tables, search, filters, deltas, and MusicBrainz enrichment.
"""

import os
import sys
import config
from process.core import module_aliases as _module_aliases
_module_aliases.install()   # B-04: bare `import library_view` etc. resolve to the functions.* package module (loaded once)
import threading
import time
import json
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_file, redirect
import faulthandler, signal as _signal
faulthandler.register(_signal.SIGUSR1, all_threads=True)   # `kill -USR1 <pid>` writes every thread's stack to the log
import functools as _functools


from process.core.caching import single_flight, TTLCache    # B-09/B-10: bounded TTL single-flight cache
from process.core import proc as _proc                          # B-05: subprocess runs with timeout + kill
from process.core.paths import is_under as _is_under           # B-01: commonpath containment checks
from process.core import logging_setup as _logging_setup       # B-11: quiet polling access logs
_logging_setup.quiet_polling_access_logs()
import pandas as pd
from ingest.musicbrainz.musicbrainz_enricher import MusicBrainzEnricher

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DIR = os.path.join(APP_DIR, "csv_deltas")
EXCEL_PATH = os.path.join(APP_DIR, "Music_Comparison_Library.xlsx")

app = Flask(__name__, template_folder=os.path.join(APP_DIR, "visualize", "templates"), static_folder=os.path.join(APP_DIR, "visualize", "static"),
            static_url_path="/static")
from process.core import read_only as _read_only     # CRATE_READONLY=1: the public, read-only, no-audio copy
_read_only.install(app)
app.config['TEMPLATES_AUTO_RELOAD'] = True
enricher = MusicBrainzEnricher()

import visualize.library_view as library_view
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

_DATA_FILES = {
    'summary': config.SUMMARY_CSV,
    'master': config.MASTER_CSV,          # D-03: the one live master CSV (realpath of the root symlink)
    'in_both': os.path.join(config.DELTAS_DATA_DIR, "in_both_collections.csv"),
    'exact_files': os.path.join(config.DELTAS_DATA_DIR, "exact_file_matches.csv"),
    'only_gdrive': os.path.join(config.DELTAS_DATA_DIR, "only_on_google_drive.csv"),
    'only_hdd': os.path.join(config.DELTAS_DATA_DIR, "only_on_hdd.csv"),
    'artists': os.path.join(config.MASTER_DATA_DIR, "all_artists.csv"),
    'duplicates': os.path.join(config.DELTAS_DATA_DIR, "internal_duplicates.csv"),
}
_data_mtimes = {}          # key -> (resolved path, mtime) of what is loaded in `datasets`
_data_check = {"t": 0.0, "busy": False}


def _resolve_data_path(path):
    if os.path.exists(path):
        return path
    fallback = os.path.join(APP_DIR, os.path.basename(path))
    return fallback if os.path.exists(fallback) else None


def _read_dataset(key):
    path = _resolve_data_path(_DATA_FILES[key])
    if not path:
        return None, None, pd.DataFrame()
    mtime = os.path.getmtime(path)
    return path, mtime, pd.read_csv(path).fillna("")


def load_data():
    print("Loading datasets into memory for instant searching...")
    for key in _DATA_FILES:
        path, mtime, df = _read_dataset(key)
        with data_lock:
            datasets[key] = df
            _data_mtimes[key] = (path, mtime)
        if path:
            print(f"  -> Loaded {key}: {len(df):,} rows")
    _data_check["t"] = time.time()


def _refresh_datasets_if_changed():
    """Reload any dataset whose CSV changed on disk. Checks at most every 60 s; the reload runs in a
    background thread so requests keep answering from the previous copy meanwhile."""
    now = time.time()
    if _data_check["busy"] or now - _data_check["t"] < 60:
        return
    _data_check["t"] = now
    changed = []
    for key, f in _DATA_FILES.items():
        path = _resolve_data_path(f)
        try:
            cur = (path, os.path.getmtime(path) if path else None)
        except OSError:
            continue
        if cur != _data_mtimes.get(key):
            changed.append(key)
    if not changed:
        return

    def _reload():
        try:
            for key in changed:
                path, mtime, df = _read_dataset(key)
                with data_lock:
                    datasets[key] = df
                    _data_mtimes[key] = (path, mtime)
                print(f"  -> Reloaded {key}: {len(df):,} rows (file changed)")
        except Exception as e:
            print(f"Dataset reload failed: {e}")
        finally:
            _data_check["busy"] = False
    _data_check["busy"] = True
    threading.Thread(target=_reload, daemon=True, name="DatasetReload").start()


# Static files carry a version stamp (?v=<mtime>) so the browser always loads the current JS / CSS
app.config['TEMPLATES_AUTO_RELOAD'] = True


@app.context_processor
def _asset_versioning():
    def asset(path):
        rel = path.lstrip('/')
        full = os.path.join(app.static_folder, rel[len('static/'):]) if rel.startswith('static/') else os.path.join(app.root_path, rel)
        try:
            return f"/{path.lstrip('/')}?v={int(os.path.getmtime(full))}"
        except OSError:
            return '/' + path.lstrip('/')
    return {"asset": asset}


@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/summary')
@single_flight(ttl=15)   # B-09: polled every 30 s
def get_summary():
    _refresh_datasets_if_changed()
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
    _refresh_datasets_if_changed()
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
    _refresh_datasets_if_changed()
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
    _refresh_datasets_if_changed()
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
    import ingest.musicbrainz.mb_library_crawler as mb_library_crawler
    return jsonify(mb_library_crawler.get_crawler_status())

@app.route('/api/musicbrainz/start_crawler', methods=['POST'])
def start_crawler_route():
    import subprocess
    from process.core.crawler_supervisor import _pid_alive
    if _pid_alive(os.path.join(APP_DIR, "mb_crawler.pid")):     # one crawler only
        return jsonify({"status": "already running"})
    script = os.path.join(APP_DIR, "ingest", "scripts", "start_mb_crawler.sh")
    subprocess.run([script], check=True, timeout=60,   # B-05: bounded, no pipes to fill
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify({"status": "started"})

@app.route('/api/musicbrainz/stop_crawler', methods=['POST'])
def stop_crawler_route():
    import subprocess
    script = os.path.join(APP_DIR, "ingest", "scripts", "stop_mb_crawler.sh")
    subprocess.run([script], check=True, timeout=60,   # B-05: bounded, no pipes to fill
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify({"status": "stopped"})

@app.route('/api/discoveries')
@single_flight(ttl=30)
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


_sidecar_index_cache = {"t": 0, "index": None}


def _sidecar_index():
    """(artist, title) -> sidecar path / lyrics path, for the song sidecars on disk (rebuilt at most every 5 minutes)."""
    if _sidecar_index_cache["index"] is not None and time.time() - _sidecar_index_cache["t"] < 300:
        return _sidecar_index_cache["index"]
    index = _sidecar_index_build()
    _sidecar_index_cache.update(t=time.time(), index=index)
    return index


def _sidecar_index_build():
    """From the shared mtime-incremental sidecar index (B-03; process/sidecars/sidecar_index.py)."""
    from process.sidecars import sidecar_index
    return {k: {"path": e["path"], "lyrics_path": e["lyrics_path"], "lyrics_found": bool(e["lyrics_found"])}
            for k, e in sidecar_index.song_map(_norm_key).items()}


def _page(items):
    """Optional ?offset=&limit= paging (default: everything, as before)."""
    try:
        off = max(0, int(request.args.get('offset', 0) or 0))
        lim = request.args.get('limit')
        lim = int(lim) if lim not in (None, '') else None
    except ValueError:
        off, lim = 0, None
    if lim is None or lim < 0:
        return items[off:] if off else items
    return items[off:off + lim]


@app.route('/api/sidecars')
def get_sidecars():
    """Song sidecars from the shared index (B-03): no disk walk per request. Optional ?offset=&limit=."""
    from process.sidecars import sidecar_index
    search = request.args.get('search', '').strip().lower()
    snap = sidecar_index.get_index()
    skip = ('folder and files.json', 'FROM HDD.json', 'crawler_state.json')
    results = []
    total_lyrics_sidecars = 0
    for e in snap.songs:
        f = e["filename"]
        if f.endswith('manifest.json') or f in skip:
            continue
        if search and search not in e["rel_path"].lower():
            continue
        if e["has_lyrics_sidecar"]:
            total_lyrics_sidecars += 1
        results.append({
            "filename": f,
            "path": e["path"],
            "rel_path": e["rel_path"],
            "audio_file": e["audio_file"],
            "size_mb": e["size_mb"],
            "duration": e["duration"],
            "bitrate": e["bitrate"],
            "artist": e["artist"],
            "album": e["album"],
            "title": e["title"],
            "created_at": e["created_at"],
            "has_lyrics_sidecar": e["has_lyrics_sidecar"],
            "lyrics_sidecar_path": e["lyrics_path"] if e["has_lyrics_sidecar"] else None,
            "lyrics_found": e["lyrics_found"],
            "lyrics_format": e["lyrics_format"]
        })
    total_album_sidecars = sum(1 for d in snap.dirs.values() if "album.json" in d.files)
    return jsonify({
        "total_sidecars": len(results),
        "total_lyrics_sidecars": total_lyrics_sidecars,
        "total_album_sidecars": total_album_sidecars,
        "items": _page(results)
    })

@app.route('/api/albums')
def get_albums():
    """album.json sidecars from the shared index (B-03). Optional ?offset=&limit=."""
    from process.sidecars import sidecar_index
    search = request.args.get('search', '').strip().lower()
    albums = []
    for a in sidecar_index.get_index().albums:
        alb_name, artist = a["album_name"], a["artist"]
        try:
            if search and (search not in alb_name.lower() and search not in artist.lower() and search not in a["rel_path"].lower()):
                continue
        except AttributeError:
            continue
        albums.append({
            "album_name": alb_name,
            "artist": artist,
            "path": a["path"],
            "rel_path": a["rel_path"],
            "folder_path": a["folder_path"],
            "total_tracks": a["total_tracks"],
            "total_duration": a["total_duration"],
            "total_size_mb": a["total_size_mb"],
            "release_date": a["release_date"],
            "generated_at": a["generated_at"]
        })
    return jsonify({
        "total_albums": len(albums),
        "items": _page(albums)
    })

# Folders /api/sidecars lists from; /api/sidecar/content serves nothing outside them (B-01)
SIDECAR_ROOTS = [
    config.MUSIC_LIBRARY_DIR,
    config.ITUNES_DIR,
    os.path.join(config.MUSIC_ROOT, "CBC Playlogs"),
    os.path.join(config.MUSIC_ROOT, "ONLINE PLAYLISTS", "downloads"),
]

@app.route('/api/sidecar/content')
def get_sidecar_content():
    path = request.args.get('path', '').strip()
    if not path or not os.path.exists(path) or not path.endswith('.json'):
        return jsonify({"error": "Invalid sidecar file path"}), 400
    if not _is_under(path, SIDECAR_ROOTS):     # B-01: only sidecars inside the library roots
        return jsonify({"error": "Forbidden: Path outside music library"}), 403
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/queue')
def get_queue():
    import process.queue_manager as queue_manager
    summary = queue_manager.get_queue_summary()
    recent = []
    try:
        from storage.db_pg import query_all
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
    import process.queue_manager as queue_manager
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
    script = os.path.join(APP_DIR, "process", "scripts", "start_worker.sh")
    import subprocess
    subprocess.run([script], check=True, timeout=60,   # B-05: bounded, no pipes to fill
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify({"status": "started"})

@app.route('/api/queue/stop_worker', methods=['POST'])
def stop_worker():
    script = os.path.join(APP_DIR, "process", "scripts", "stop_worker.sh")
    import subprocess
    subprocess.run([script], check=True, timeout=60,   # B-05: bounded, no pipes to fill
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify({"status": "stopped"})

@app.route('/api/lyrics')
def get_lyrics_route():
    import ingest.lyrics_service as lyrics_service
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
    import ingest.lyrics_service as lyrics_service
    search = request.args.get('search', '').strip()
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 50))
    res = lyrics_service.list_cached_lyrics(search, page, limit)
    return jsonify(res)

@app.route('/api/lyrics/offset', methods=['POST'])
def set_lyrics_offset():
    """Save the teleprompter timing nudge (seconds) with the song's cached lyrics."""
    import ingest.lyrics_service as lyrics_service
    d = request.get_json(silent=True) or {}
    try:
        offset = max(-600.0, min(600.0, float(d.get('offset', 0))))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "offset must be a number"}), 400
    ok = lyrics_service.set_sync_offset(d.get('artist', ''), d.get('title', ''), offset)
    return jsonify({"success": ok, "offset": offset})

@app.route('/api/lyrics/timing')
def get_lyrics_timing():
    """Length of the recording the LRC was timed against, for back-timing the teleprompter to the audio."""
    import ingest.lyrics_service as lyrics_service
    dur = lyrics_service.get_lrc_duration(request.args.get('artist', ''), request.args.get('title', ''), request.args.get('album', ''))
    return jsonify({"lrc_duration": dur})

@app.route('/api/lyrics/audio_match')
def lyrics_audio_match():
    """Finds matching local audio file or downloaded playlist MP3 for synced teleprompter playback."""
    from storage.db_pg import get_db_cursor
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
@single_flight(ttl=3)   # B-08: polled every 5 s
def get_live_activity():
    import ingest.musicbrainz.mb_library_crawler as mb_library_crawler
    crawler_status = mb_library_crawler.get_crawler_status()

    # B-08: this GET only reports. Restarting the crawler is the job of the startup CrawlerSupervisorThread.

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
        from storage.db_pg import query_one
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
            
    from process.core.logtail import tail_lines     # B-08: read only the last ~64 KB of each log
    crawler_lines = tail_lines(os.path.join(APP_DIR, "mb_crawler.log"), 15)
    worker_lines = tail_lines(os.path.join(APP_DIR, "worker.log"), 15)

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
        from ingest.radio import cbc_playlogs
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
            import ingest.youtube.playlist_downloader as playlist_downloader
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

    # Artwork live status (album_artwork_fetcher no longer exists; the fields stay for the UI)
    artwork_status = {"running": False, "done_folders": 0, "total_folders": 0, "current": None, "total_covers": 0}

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
import ingest.youtube.playlist_downloader as playlist_downloader
import threading

active_downloads = {}

_PLAYLISTS_CACHE = os.path.join(playlist_downloader.METADATA_DIR, "_account_playlists.json")
_collect_status = {"running": False, "done": 0, "total": 0, "current": "", "errors": [], "finished_at": None}


def _collect_playlist_tracks(playlists, max_age_h=12):
    """Store every playlist's tracklist locally (one at a time) so tracklists open instantly from the stored copy."""
    if _collect_status["running"]:
        return
    def run():
        _collect_status.update(running=True, done=0, total=len(playlists), errors=[])
        try:
            for pl in playlists:
                pid, title = pl.get("id"), pl.get("title", "")
                _collect_status["current"] = title
                try:
                    cp = playlist_downloader._tracks_cache_path(pid)
                    if not (os.path.exists(cp) and time.time() - os.path.getmtime(cp) < max_age_h * 3600):
                        if download_cart.paused():          # YouTube is limiting us: leave the stored copies alone
                            break
                        playlist_downloader.get_cached_or_live_playlist_tracks(pid, title, mode="live")
                        time.sleep(45)                       # gentle on YouTube between playlists
                except Exception as e:
                    _collect_status["errors"].append(f"{title}: {str(e)[:100]}")
                _collect_status["done"] += 1
        finally:
            _collect_status.update(running=False, current="", finished_at=time.time())
    threading.Thread(target=run, daemon=True).start()


@app.route('/api/online_playlists/collect_status')
def online_playlists_collect_status():
    return jsonify(_collect_status)


def _refresh_account_playlists():
    """Ask YouTube for the account's playlists (slow), store them locally and start the tracklist collector."""
    playlists = playlist_downloader.fetch_online_playlists()
    if playlists:
        try:
            os.makedirs(os.path.dirname(_PLAYLISTS_CACHE), exist_ok=True)
            tmp = _PLAYLISTS_CACHE + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(playlists, fh)
            os.replace(tmp, _PLAYLISTS_CACHE)
        except Exception as e:
            app.logger.warning(f"Could not cache playlists: {e}")
        _collect_playlist_tracks(playlists)   # keep every tracklist stored locally, refreshed every 12 h
    return playlists


_playlists_refresh = {"running": False, "last": 0.0, "lock": threading.Lock()}
PLAYLISTS_REFRESH_EVERY = 600     # B-05: ask YouTube for the list at most every 10 min


def _maybe_refresh_playlists_bg():
    st = _playlists_refresh
    with st["lock"]:
        try:
            age = time.time() - os.path.getmtime(_PLAYLISTS_CACHE)
        except OSError:
            age = float("inf")
        if st["running"] or time.time() - st["last"] < PLAYLISTS_REFRESH_EVERY or age < PLAYLISTS_REFRESH_EVERY:
            return
        if download_cart.paused():          # YouTube is rate-limiting us: keep the stored list
            return
        st.update(running=True, last=time.time())

    def run():
        try:
            _refresh_account_playlists()
        except Exception as e:
            app.logger.warning(f"Background playlist refresh failed: {e}")
        finally:
            st["running"] = False
    threading.Thread(target=run, daemon=True, name="PlaylistsRefresh").start()


@app.route('/api/online_playlists')
def get_online_playlists():
    """Account playlists, answered from the locally stored list (B-05: the request never waits on YouTube);
    the stored list is refreshed from YouTube in the background at most every 10 min.
    ?refresh=1 asks YouTube synchronously (slow). With no stored list yet, the first call asks YouTube."""
    cached_at = None
    playlists = None
    if request.args.get('refresh') != '1' and os.path.exists(_PLAYLISTS_CACHE):
        try:
            with open(_PLAYLISTS_CACHE) as fh:
                playlists = json.load(fh)
            cached_at = os.path.getmtime(_PLAYLISTS_CACHE)
        except Exception:
            playlists = None
    if playlists is None:
        playlists = _refresh_account_playlists()
    else:
        _maybe_refresh_playlists_bg()
    playlists = [pl for pl in playlists if not playlist_downloader._hidden(pl)]   # removed ones (videos) stay gone
    try:                                                   # the real count YouTube reported for each crate playlist
        import sqlite3 as _sq
        with _sq.connect(os.path.join(config.DATABASES_DIR, "crates.db")) as _c:
            site_n = {r[0]: (r[2] if r[2] is not None else r[1]) for r in _c.execute("SELECT playlist_id, count, unique_count FROM site_counts")}
    except Exception:
        site_n = {}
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

        # the listing gives every playlist the same "count" (the size of the whole list): use the real number we hold
        cp0 = playlist_downloader._tracks_cache_path(pl['id'])
        stored_n = None
        if os.path.exists(cp0):
            try:
                with open(cp0, encoding='utf-8') as fh:
                    stored_n = len(json.load(fh).get('tracks', []))
            except Exception:
                stored_n = None
        lid = str(pl.get('id') or '').split('list=')[-1]
        real = site_n.get(lid) if site_n.get(lid) is not None else stored_n
        pl['count'] = real if real is not None else None
        total_items = pl.get('count') or 0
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
        cp = playlist_downloader._tracks_cache_path(pl['id'])          # locally stored tracklist (collector)
        pl['tracks_stored'], pl['tracks_stored_at'] = 0, None
        if os.path.exists(cp):
            try:
                with open(cp, encoding='utf-8') as fh:
                    pl['tracks_stored'] = len(json.load(fh).get('tracks', []))
                pl['tracks_stored_at'] = os.path.getmtime(cp)
            except Exception:
                pass
        pl['is_crate_derived'] = bool(pl.get('is_crate_derived')) or pl['title'].startswith('CRATE.')
        pl['is_downloading'] = active_downloads.get(pl['id'], {}).get('status') == 'downloading'
    return jsonify({"playlists": playlists, "total": len(playlists), "cached_at": cached_at})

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

def _cart_playlist(pid, title=None, checkout_now=True, only_missing=False):
    """Put every track of a YouTube playlist in the Download Cart (one item per track), optionally start them."""
    tracks = playlist_downloader.get_cached_or_live_playlist_tracks(pid, title or "")
    if only_missing:
        tracks = [t for t in tracks if not t.get("downloaded")]
    pl_title = title or pid
    items = [dict(artist=t.get("uploader") or t.get("artist") or "", title=t.get("title") or t.get("id"), album=pl_title,
                  kind="yt_track", ref=t.get("id"), group_name=pl_title, duration=t.get("duration"),
                  reason=f"Playlist: {pl_title}")
             for t in tracks if t.get("id")]
    return {"ids": download_cart.enqueue(items, checkout_now=checkout_now) if items else []}


@app.route('/api/download_cart/add_playlist', methods=['POST'])
def cart_add_playlist():
    """Add a playlist's tracks (by default only the ones not downloaded yet) to the cart without downloading."""
    d = request.get_json(silent=True) or {}
    if not d.get('playlist_id'):
        return jsonify({"success": False, "error": "Missing playlist_id"}), 400
    r = _cart_playlist(d['playlist_id'], d.get('title'), checkout_now=False, only_missing=d.get('only_missing', True))
    return jsonify({"success": True, "added": len(r["ids"])})


_cart_all_status = {"running": False, "added": 0, "playlists": 0, "done": 0}


@app.route('/api/download_cart/add_all_playlists', methods=['POST'])
def cart_add_all_playlists():
    """Add the not-yet-downloaded tracks of every online playlist to the cart (in the background)."""
    if _cart_all_status["running"]:
        return jsonify({"status": "already_running", **_cart_all_status})

    def run():
        _cart_all_status.update(running=True, added=0, done=0)
        try:
            pls = playlist_downloader.fetch_online_playlists()
            _cart_all_status["playlists"] = len(pls)
            for pl in pls:
                try:
                    _cart_all_status["added"] += len(_cart_playlist(pl["id"], pl.get("title"), checkout_now=False, only_missing=True)["ids"])
                except Exception as e:
                    app.logger.warning(f"Adding playlist {pl.get('title')} to cart failed: {e}")
                _cart_all_status["done"] += 1
        finally:
            _cart_all_status["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"status": "started"})


@app.route('/api/download_cart/add_all_playlists/status')
def cart_add_all_playlists_status():
    return jsonify(_cart_all_status)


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
            n = _cart_playlist(pid, title)
            ids = n["ids"]
            while ids:
                counts, working = download_cart.status_counts(ids)
                done = counts.get("done", 0) + counts.get("have", 0) + counts.get("error", 0)
                active_downloads[pid].update(progress=f"{done}/{len(ids)}", current=" · ".join(working))
                if done >= len(ids):
                    break
                time.sleep(2)
            active_downloads[pid] = {"status": "completed", "result": {"total_mp3s": len(ids), "via": "download_cart"}}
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
        st = playlist_downloader.BATCH_STATUS
        st.update(running=True, action="download_all", errors=[])
        try:
            playlists = playlist_downloader.fetch_online_playlists()
            st["total_playlists"] = len(playlists)
            all_ids = []
            for idx, pl in enumerate(playlists, 1):
                st.update(current_index=idx, current_title=f"Adding to cart: {pl.get('title', '')}")
                try:
                    all_ids += _cart_playlist(pl["id"], pl.get("title"))["ids"]
                except Exception as e:
                    st["errors"].append(f"{pl.get('title')}: {e}")
            while all_ids:
                counts, working = download_cart.status_counts(all_ids)
                done = counts.get("done", 0) + counts.get("have", 0) + counts.get("error", 0)
                st.update(total_mp3s=counts.get("done", 0), current_title=f"{done}/{len(all_ids)} · " + " · ".join(working))
                if done >= len(all_ids):
                    break
                time.sleep(3)
        finally:
            st["running"] = False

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
    mode = request.args.get('mode', 'auto')   # cached | live | auto
    tracks = playlist_downloader.get_cached_or_live_playlist_tracks(pid, title, mode=mode)
    return jsonify({"playlist_id": pid, "tracks": tracks, "total": len(tracks), "mode": mode})

@app.route('/api/online_playlists/download_track', methods=['POST'])
def download_single_online_track():
    data = request.json or {}
    vid = data.get('video_id') or data.get('id')
    pl_title = data.get('playlist_title') or "Liked Music"
    if not vid:
        return jsonify({"error": "Missing video_id"}), 400
    ids = download_cart.enqueue([dict(artist=data.get('artist', ''), title=data.get('title', '') or vid, kind="yt_track", ref=vid,
                                      group_name=pl_title, album=pl_title, reason=f"Playlist: {pl_title}")])
    row = download_cart.wait_for(ids, timeout=300)[0]
    ok = row["status"] in ("done", "have")
    return jsonify({"status": "downloaded" if ok else "error", "success": ok, "file": row.get("result_path"),
                    "playlist": pl_title, "error": row.get("error"), "cart_id": row["id"]})

# -------------------------------------------------------------
# CBC Music Playlogs Routes (Inspired by PlaylogRipper)
# -------------------------------------------------------------
import ingest.radio.cbc_playlogs as cbc_playlogs

@app.route('/api/cbc_playlogs/summary')
@single_flight(ttl=120)   # B-09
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
        limit = min(5000, max(1, int(request.args.get('limit', 50))))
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
        offset=offset,
        hide_noise=request.args.get('noise', '') != 'show'      # station IDs & ads hidden unless asked for
    )
    res['page'] = page
    return jsonify(res)


@app.route('/api/cbc_playlogs/add_filtered_to_cart', methods=['POST'])
def cbc_add_filtered_to_cart():
    """Every playlog row the current filters show (all pages) goes into the Download Cart — n visible, n added."""
    d = request.get_json(silent=True) or {}
    g = lambda k, default='all': (d.get(k) or default)
    res = cbc_playlogs.query_playlog_tracks(
        show_name=g('show') if g('show') != 'all' else None,
        station=g('station') if g('station') != 'all' else None,
        date_str=d.get('date') or None,
        search=d.get('search') or None,
        download_status=g('download_status') if g('download_status') != 'all' else None,
        season=g('season') if g('season') != 'all' else None,
        play_year=g('year') if g('year') != 'all' else None,
        play_month=g('month') if g('month') != 'all' else None,
        cancon_only=str(d.get('cancon', '')).lower() in ('true', '1'),
        sort_by=d.get('sort_by') or 'date_desc',
        limit=200000, offset=0)
    rows = res.get('tracks') or []
    ids = download_cart.enqueue([dict(artist=t.get('artist', ''), title=t.get('song_title', ''), album=t.get('album', ''),
                                      kind="cbc", ref=str(t['id']), group_name=t.get('show_name'),
                                      reason=f"Radio: {t.get('show_name') or 'playlog'} {t.get('play_date') or ''}".strip())
                                 for t in rows], checkout_now=False)
    unique = len(set(ids))
    return jsonify({"success": True, "visible": res.get('total', len(rows)), "added": unique,
                    "already_in_cart": len(ids) - unique})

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
    # Every download goes through the Download Cart (parallel pool, library add, stack of new records)
    row0 = cbc_playlogs.query_one("SELECT artist, song_title, show_name, video_id FROM cratedigging.cbc_playlogs WHERE id = %s;",
                                  (int(track_id),), as_dict=True) or {}
    ids = download_cart.enqueue([dict(artist=row0.get("artist", ""), title=row0.get("song_title", ""), album=row0.get("show_name", ""),
                                      reason=f"Radio: {row0.get('show_name', 'playlog')}", kind="cbc", ref=str(track_id),
                                      group_name=row0.get("show_name"))])
    row = download_cart.wait_for(ids, timeout=300)[0]
    ok = row["status"] in ("done", "have")
    return jsonify({"success": ok, "status": "downloaded" if ok else row["status"], "local_path": row.get("result_path"),
                    "error": row.get("error"), "cart_id": row["id"]})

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
# Player routes (/api/player/*, /api/crates/thumbs_up) live in visualize/player/player_api.py
from visualize.player.player_api import bp as player_bp
app.register_blueprint(player_bp)
from visualize.player import drive_cache   # ☁ songs from Google Drive on demand; the last 100 played stay here
app.register_blueprint(drive_cache.bp)

@app.route('/api/cbc_playlogs/track/<int:track_id>')
def get_single_cbc_track(track_id):
    tr = cbc_playlogs.get_playlog_track(track_id)
    if not tr:
        return jsonify({"success": False, "error": "Track not found"}), 404
    return jsonify({"success": True, "track": tr})

STREAM_CACHE = TTLCache(max_entries=500, ttl=6 * 3600)   # B-06: bounded LRU (resolved stream URLs)
from process import download_cart
app.register_blueprint(download_cart.bp)
print(f"Download Cart: folded {download_cart.merge_duplicates()} duplicate song rows")   # one row per song
download_cart._recover_after_restart()   # songs that were mid-checkout when the server stopped carry on
from ingest.charts import world_charts
app.register_blueprint(world_charts.bp)
from visualize import chart_overlap# Venn view: songs that cross over between charts
app.register_blueprint(chart_overlap.bp)
from ingest import discogs_stream# 💿 Discogs: a Discogs link → a playlist
app.register_blueprint(discogs_stream.bp)
from ingest.awards import awards# 🏆 Awards: Juno, Grammy, VMA … winners (Wikidata)
app.register_blueprint(awards.bp)
from visualize import radio_views# 📻 Radio Venn + 🧵 Radio Weaver (play logs over a time window)
app.register_blueprint(radio_views.bp)
from export_sync import likes_sync# 👍 Thumbs Up bin → ❤ YouTube Music Liked Music
app.register_blueprint(likes_sync.bp)
from export_sync import publish_scheduler# 🌐 auto updates: charts daily, awards weekly → republish library.like.audio
app.register_blueprint(publish_scheduler.bp)
if not config.READ_ONLY:
    publish_scheduler.start()
from process import library_sync_api
app.register_blueprint(library_sync_api.bp)
from visualize import data_model
app.register_blueprint(data_model.bp)
from export_sync import crate_builder
app.register_blueprint(crate_builder.bp)
if not config.READ_ONLY:
    threading.Timer(20, crate_builder.resume_queue).start()   # queued playlist submits carry on after a restart
STREAMED_DOWNLOADS_DIR = download_cart.CART_DIR
_stream_dl_locks = {}
_stream_dl_locks_guard = threading.Lock()


def _streamed_file_path(artist, title):
    return download_cart.target_path(artist, title)


def _download_for_stream(artist, title, video_id, want_duration):
    """Download the song as MP3 when the remote stream is missing or broken, add it to the library and the
    Download Cart log. Returns the file path or None."""
    target = _streamed_file_path(artist, title)
    if os.path.exists(target):
        return target
    with _stream_dl_locks_guard:
        lock = _stream_dl_locks.setdefault(target, threading.Lock())
    with lock:  # one download per song even if the player retries
        if os.path.exists(target):
            return target
        app.logger.info(f"Remote stream unavailable; sending {artist} - {title} through the Download Cart")
        ids = download_cart.enqueue([dict(artist=artist, title=title, video_id=video_id or "", duration=want_duration,
                                          reason="Online copy missing / junk (auto)")])
        row = download_cart.wait_for(ids, timeout=300)[0]
        if row["status"] in ("done", "have") and row.get("result_path") and os.path.exists(row["result_path"]):
            return row["result_path"]
        app.logger.warning(f"Download for stream failed ({artist} - {title}): {row.get('error')}")
        return None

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
    try:
        want_duration = float(request.args.get('duration', '') or 0) or None
    except ValueError:
        want_duration = None

    target_file = None
    if path and os.path.exists(path):
        target_file = path
    else:
        # Fast DB check for local file without freezing on disk walks
        from storage.db_pg import get_connection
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
        if not _is_under(real_path, [config.MUSIC_ROOT]):   # B-01: commonpath, not startswith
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

    # ☁ No local file: the song's Google Drive copy, fetched on demand (the last 100 played stay here)
    if (path or artist or title) and not config.READ_ONLY:
        from visualize.player import drive_cache
        got = drive_cache.fetch(drive_cache.find(path, artist, title))
        if got:
            mime, _ = mimetypes.guess_type(got)
            return send_file(got, mimetype=mime or 'audio/mpeg', conditional=True)

    # Already downloaded once because the remote copy was missing / junk: play that
    want_download = request.args.get('download', '') in ('1', 'true', 'yes')
    if artist or title:
        prev = _streamed_file_path(artist, title)
        if os.path.exists(prev):
            return send_file(prev, mimetype='audio/mpeg', conditional=True)
        if want_download:
            got = _download_for_stream(artist, title, video_id, want_duration)
            if got:
                return send_file(got, mimetype='audio/mpeg', conditional=True)
            return jsonify({"error": "Could not find or download this song"}), 404

    # Remote streaming fallback (YouTube Music / Web Audio)
    cache_key = f"{artist}:{title}:{video_id}:{int(want_duration or 0)}".lower()
    cached_url = STREAM_CACHE.get(cache_key)
    if cached_url:
        return redirect(cached_url, code=302)

    # B-06: one YouTube budget shared with the download cart; refuse (fast) while it is rate-limit paused
    from process.core import yt_budget
    if not yt_budget.try_acquire():
        return jsonify({"error": "YouTube is rate-limiting us; try again later"}), 503

    if not video_id and (artist or title):
        video_id = cbc_playlogs.search_youtube_video_id(artist, title, want_duration)

    if video_id:
        try:
            cmd = playlist_downloader.get_ytdlp_cmd() + ['-f', 'bestaudio/best', '-g', f'https://www.youtube.com/watch?v={video_id}']
            res = _proc.run(cmd, timeout=12)   # B-05: killed on timeout, stderr discarded
            if res.returncode == 0 and res.stdout.strip():
                stream_url = res.stdout.strip().splitlines()[0]
                STREAM_CACHE.set(cache_key, stream_url, ttl=1800)   # 30 min cache
                return redirect(stream_url, code=302)
        except Exception as e:
            app.logger.warning(f"Error resolving remote audio stream for {video_id}: {e}")

    # Remote copy isn't there: download it and play the file
    if artist or title:
        got = _download_for_stream(artist, title, video_id, want_duration)
        if got:
            return send_file(got, mimetype='audio/mpeg', conditional=True)

    return jsonify({"error": "Audio stream could not be resolved"}), 404

@app.route('/api/audio/peaks')
def audio_peaks():
    """Waveform peaks for the waterfall when the page can't read the song itself (same query as /api/audio/stream).
    Uses what the stream already resolved (local file, earlier download, or the cached stream link) — it never
    starts a new YouTube lookup."""
    from visualize.player import waveform
    import urllib.parse
    a = request.args
    path = urllib.parse.unquote(a.get('path', '')) if a.get('path') else ''
    artist, title, video_id = a.get('artist', '').strip(), a.get('title', '').strip(), a.get('video_id', '').strip()
    try:
        want_duration = float(a.get('duration', '') or 0) or None
    except ValueError:
        want_duration = None
    source = None
    if path and os.path.exists(path) and _is_under(os.path.realpath(path), [config.MUSIC_ROOT]):
        source = os.path.realpath(path)
    elif (artist or title) and os.path.exists(_streamed_file_path(artist, title)):
        source = _streamed_file_path(artist, title)
    else:
        source = STREAM_CACHE.get(f"{artist}:{title}:{video_id}:{int(want_duration or 0)}".lower())
    if not source:
        return jsonify({"error": "not resolved yet"}), 404
    key = source if not source.startswith('http') else f"yt:{video_id or artist + '|' + title}"
    try:
        return jsonify(waveform.peaks(source, key))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 500


# Record Collection tab: routes live in record_collection.py
from ingest.records.record_collection import records_bp
app.register_blueprint(records_bp)

# Record Store 3D Visualizer tab: routes live in visualize/record_store_api.py
from visualize.record_store_api import record_store_bp
app.register_blueprint(record_store_bp)

# Vinyl Exclusives (Undigitized Physical Vinyl Collection)
from visualize.vinyl_exclusives import vinyl_exclusives_bp
app.register_blueprint(vinyl_exclusives_bp)

# Dual-Pass Vinyl Metadata Augmenter (Pass 1: Z->A, Pass 2: A->Z)
from ingest.records.record_augmenter import record_augmenter_bp
app.register_blueprint(record_augmenter_bp)

# Indie88 Online Stream Capture Agent
from ingest.radio.indie88_capture import indie88_bp, start_daily_agent_if_needed
app.register_blueprint(indie88_bp)
if not config.READ_ONLY:
    start_daily_agent_if_needed()

# GET /api/status: one status feed for the page (F-04/F-06), built from the endpoints above
from visualize import status_api
app.register_blueprint(status_api.bp)

# POST /api/sync_all: one button that runs every update job in order (export_sync/sync_all.py)
from export_sync import sync_all
app.register_blueprint(sync_all.bp)

# Song card: library + MusicBrainz + lyrics + radio cue points for one song (visualize/player/song_card.py)
from visualize.player import song_card
app.register_blueprint(song_card.bp)

from process.artwork import online_covers
if not config.READ_ONLY:
    online_covers.start_background()          # cover crawler: charts, radio, then every library album without a cover


@app.route('/api/artwork/online_backfill', methods=['POST'])
def api_artwork_online_backfill():
    """Save every chart + playlog cover link into the artwork browser (gentle background fetch)."""
    return jsonify({"started": online_covers.backfill(), "status": online_covers.status()})


@app.route('/api/artwork/crawl_library', methods=['POST'])
def api_artwork_crawl_library():
    return jsonify({"started": online_covers.crawl_library(), "status": online_covers.status()})


@app.route('/api/artwork/online_status')
def api_artwork_online_status():
    return jsonify(online_covers.status())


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
    pending = False          # True when the cover crawler was asked to find this one (placeholder cached briefly)
    valid_uuid = None
    target_id = raw_id or (raw_path if '-' in raw_path and len(raw_path) == 36 else None)
    if target_id:
        try:
            valid_uuid = str(uuid.UUID(target_id))
        except ValueError:
            valid_uuid = None

    # 1. Query PostgreSQL BYTEA
    try:
        from storage.db_pg import get_db_cursor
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

            # "Singles" / radio placeholders / Unknown are not albums: match the song (artist + title) instead
            from process.library_sync import is_placeholder_album
            if raw_album and (raw_album.strip().lower() in ("singles", "single") or is_placeholder_album(raw_album)):
                raw_album = ''
            if not row and raw_artist and raw_title:
                cur.execute(
                    "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE lower(artist) = lower(%s) AND lower(song_title) = lower(%s) AND (image_blob IS NOT NULL OR cover_path IS NOT NULL) LIMIT 1",
                    (raw_artist, raw_title)
                )
                row = cur.fetchone()
            if not row and (raw_artist or raw_album):
                if raw_artist and raw_album:
                    cur.execute(
                        "SELECT image_blob, mime_type, cover_path FROM cratedigging.cover_artwork WHERE artist ILIKE %s AND album ILIKE %s AND (image_blob IS NOT NULL OR cover_path IS NOT NULL) LIMIT 1",
                        (f"%{raw_artist}%", f"%{raw_album}%")
                    )
                    row = cur.fetchone()
                # (no "album name alone" / "any album by this artist" guesses: they showed another record's cover)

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
            from storage.db_pg import get_db_cursor
            with get_db_cursor(commit=False) as cur:
                # 1. Check if cbc or indie88 playlogs has a verified remote cover
                c_row = None
                if raw_title:                                   # the song itself first, then the artist
                    cur.execute(
                        "SELECT cover_url FROM cratedigging.cbc_playlogs WHERE artist ILIKE %s AND song_title ILIKE %s AND cover_url IS NOT NULL AND cover_url != '' LIMIT 1",
                        (raw_artist, raw_title))
                    c_row = cur.fetchone()
                if not c_row:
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
                    online_covers.remember(c_row[0], raw_artist, raw_album, raw_title, "playlog")   # saved once → DB next time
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
            # Like the crawler: never ask the web while a page waits. Cached answer, or queue it for the cover crawler.
            high_res = online_covers.itunes_cached(term) if term else None
            if high_res is online_covers.UNKNOWN:
                online_covers.want(term, raw_artist, raw_album, raw_title)
                high_res = None
                pending = True
            if high_res:
                from flask import redirect
                online_covers.remember(high_res, raw_artist, raw_album, raw_title, "itunes")    # saved once → DB next time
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
    resp.headers['Cache-Control'] = 'public, max-age=600' if pending else 'public, max-age=86400'
    resp.headers['X-Cover-Source'] = 'Placeholder-SVG'
    return resp

# ==============================================================================
# Pristine Mother Copy & Audio Provenance API Endpoints
# ==============================================================================
import process.pristine_mother_copy as pristine_engine

@app.route('/api/pristine/summary')
@single_flight(ttl=60)   # B-09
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
from process import genre_playlist_creator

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
    from export_sync.youtube_crate_pusher import push_crate_to_youtube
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
    from export_sync.youtube_crate_pusher import start_push_all_crates_background, PUSH_STATUS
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
    from export_sync.youtube_crate_pusher import PUSH_STATUS
    return jsonify(PUSH_STATUS)

@app.route('/api/analytics/comprehensive')
@single_flight(ttl=120)   # B-09
def get_comprehensive_analytics():
    """Returns multi-dimensional dataset analytics: Vinyl -> Hi-Res -> Digital, spatial, and chronological."""
    from visualize.collection_analytics import get_comprehensive_stats
    try:
        data = get_comprehensive_stats()
        return jsonify({"status": "ok", "analytics": data})
    except Exception as e:
        app.logger.error(f"Error computing comprehensive analytics: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500

@app.route('/api/timeline')
def get_timeline():
    """Returns chronologically indexed release & pressing timeline dataset."""
    from visualize.timeline_engine import get_timeline_data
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
    import process.artwork.cover_art_worker as cover_art_worker

    def supervisor_loop():
        time.sleep(2)  # initial brief delay on server boot
        while True:
            try:
                st = cover_art_worker.status()
                if not st.get("running"):
                    log_file = open(os.path.join(APP_DIR, "cover_worker.log"), "a")
                    proc = subprocess.Popen(
                        [sys.executable, "-u", os.path.join(APP_DIR, "process", "artwork", "cover_art_worker.py"), "--run"],
                        stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
                    )
                    app.logger.info(f"Artwork Supervisor: Started cover_art_worker (PID {proc.pid})")
            except Exception as e:
                app.logger.error(f"Artwork Supervisor Error: {e}")
            time.sleep(12)  # Check every 12 seconds to guarantee artwork worker is always active

    sup_thread = threading.Thread(target=supervisor_loop, daemon=True, name="ArtworkSupervisorThread")
    sup_thread.start()

if __name__ == '__main__':
    _logging_setup.configure_server_logging()   # B-11
    load_data()
    if not config.READ_ONLY:                        # the public, read-only copy runs no background jobs
        start_artwork_supervisor()
        from process.core import crawler_supervisor
        crawler_supervisor.start(APP_DIR, app.logger)   # B-08: crawler auto-start moved out of GET /api/live_activity
    port = int(os.environ.get('PORT', 33333))
    print(f"\n============================================================")
    print(f"CrateDigging.Like.audio — INTERACTIVE MUSIC PLATFORM")
    print(f"Open your browser at: http://localhost:{port}")
    print(f"============================================================\n")
    # B-01: loopback only by default; CRATE_HOST=0.0.0.0 visualize/scripts/start_web_app.sh opens it to the LAN
    app.run(host=os.environ.get('CRATE_HOST', '127.0.0.1'), port=port, debug=False)
