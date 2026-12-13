"""
Data Model tab: a live description of how the library is modelled and stored — read from the real files and
databases each time, so it never drifts from what the code actually does.
"""
import csv
import glob
import json
import os
import sqlite3

from flask import Blueprint, jsonify

import config

bp = Blueprint("data_model", __name__)
MUSIC = config.MUSIC_ROOT
LIBRARY = config.MUSIC_LIBRARY_DIR
DBS = os.path.join(config.PROJECT_ROOT, "data", "databases")

# What each piece is for (the live part below fills in columns, types and counts)
TABLE_NOTES = {
    "local_files": "Every audio file the scanners and downloads know about (path, format, size, duration, md5). Feeds lyrics / teleprompter file matching.",
    "cbc_playlogs": "Radio plays (CBC Music shows, CBC Radio 3, CBC Music Top 20, Indie88): one row per broadcast play; download_status / local_path link a play to its file.",
    "indie88_playlogs": "Indie88's own capture table (also mirrored into cbc_playlogs with station INDIE88).",
    "cbc_playlogs_case_backup": "Original ALL-CAPS titles / artists / albums before the Title Case pass (for undo).",
    "indie88_playlogs_case_backup": "Original ALL-CAPS Indie88 values before the Title Case pass (for undo).",
    "online_playlists": "YouTube / YouTube Music playlists in your account.",
    "online_playlist_tracks": "Tracks of those playlists (video id, title, uploader, downloaded flag, local MP3 path).",
    "genre_playlists": "Auto-generated genre crates (GENRE PLAYLISTS/*.m3u + *.json) and their YouTube CRATE.* copies.",
    "physical_records": "Vinyl records on the shelves (shelf, position, spine text, catalog #, label).",
    "physical_shelves": "The shelving units the records sit on.",
    "pristine_catalog": "Best ('mother') copy per work across vinyl, lossless, MP3, cloud and streams.",
    "cover_artwork": "Album / song artwork (dominant colours, file paths, image bytes).",
    "crawler_queue": "Songs waiting for the MusicBrainz crawler.",
    "pipeline_queue": "The old move-and-upload pipeline queue (superseded by Library Sync).",
    "playback_history": "Last songs played in the player.",
    "play_counts": "How many times each song was played (one per play: the 'Plays:' badge only reads it).",
    "skip_counts": "How many times each song was skipped — replaced before halfway (or within 30 s when its length is unknown) — with where it was.",
    "play_history": "Every play (artist, title, when). playback_history keeps only the last 100 for the player's list.",
    "skip_history": "Every skip (artist, title, position, length, when).",
    "user_ratings": "Thumbs up / down.",
    "youtube_search_cache": "Search text → YouTube video id, so a song is only searched once.",
    "worker_telemetry": "Background worker heartbeats.",
    "cart": "Download Cart: one row per song that needs a file (status, kind cbc / yt_track / song, folded radio plays in refs).",
    "plan": "Library Sync plan: one row per song — target folder (same on both sides), winner, actions, status.",
    "probe": "Library Sync quality cache: format, bit depth, sample rate, bitrate, length per local file.",
    "charts": "World Charts: one row per chart — Apple Music per country, YouTube Music, Deezer, Billboard Hot 100 weeks, CBC Top 20 weeks, #1 of each year, "
              "and the chart agents (Billboard Global 200 / Excl. US / 200, UK Official, Billboard Japan, Oricon, Spotify, Media Traffic, Circle, IFPI, Shazam) "
              "plus 🌐 World Composite (composite:world).",
    "chart_entries": "Positions on each chart (rank, title, artist, album, artwork, extra JSON: peak / weeks / genres).",
    "wins": "Awards: one row per win / nomination from Wikidata (family juno|grammy|vma|ama|brit|bbma|polaris|mercury|ccma, year, category, artist, song / album).",
    "fetched": "Awards: when each award family was last read from Wikidata.",
    "pushed": "YouTube crates: which crate went to which YouTube playlist (playlist id, target count, last push).",
    "site_counts": "YouTube crates: the playlist's real count on YouTube (count, unique_count, privacy, checked_at) — the number on the pill.",
    "site_items": "YouTube crates: the stored snapshot of every video on each playlist (read once, then only the delta is added).",
    "playlist_songs": "YouTube crates: songs noted as already on a playlist, so nothing is added twice (zero repeats).",
    "releases": "Discogs: every release / master / label / artist page loaded (raw JSON, kind, tracklist).",
    "saved": "Discogs: the recent list (releases you loaded and kept).",
    "appearances": "Discogs: song → compilation it appears on ('on this compilation').",
    "art": "Online covers crawler: artist + title/album → iTunes artwork URL (or UNKNOWN), so each cover is asked for once.",
    "liked": "👍 Thumbs-up → YouTube Music Liked Music: one row per song (video id, status queued/liked/error, liked_at). Add only.",
    "song_cues": "Song card radio cue points per song: cue_in, intro, fade_in, segue (crossfade start), fade_out, cue_out (ms).",
    "mb_priority": "MusicBrainz crawler: songs clicked in a song card jump to the front of the queue.",
    "work_queue": "Music sort queue (older sorter).",
    "lyrics_cache": "Lyrics from LRCLIB (plain + synced LRC), timing nudge (sync_offset) and the recording length the LRC was timed to.",
}

ENTITIES = [
    {"name": "Song", "key": "artist + album + title (normalised)", "source": "all_songs_master_library.csv — one row per copy",
     "fields": "Song Title, Artist, Album, Category, Status (In Both / HDD Only / Google Drive Only / …), HDD Path, GDrive Path, sizes, "
               "copies, duplicate / staged flags, shelf location, has_lyrics; computed: Format, Exact Match, Sidecar, Cover, Date Added",
     "notes": "Several rows can be the same song (local + Drive copies, playlist / radio entries). Library Sync groups them by the key."},
    {"name": "Artist", "key": "artist key (person / band: 'The Beatles' = 'Beatles', 'Greene, Robert' = 'Robert Greene')",
     "source": "derived from Song rows (All Artists tab) + vinyl records", "fields": "Tracks, Albums, Cloud, Local, Both, Exact, Sidecars, Lyrics, Vinyl, Size",
     "notes": "Artist card = every Song row with that key, grouped into albums with covers."},
    {"name": "Album", "key": "artist key + normalised album", "source": "derived from Song rows (All Albums tab) + vinyl",
     "fields": "same counts as Artist, per album", "notes": "Songs with no album are filed under 'Singles'."},
    {"name": "Playlist", "key": "YouTube playlist id / crate id / show name / chart id", "source": "online_playlists + online_playlist_tracks, "
     "GENRE PLAYLISTS/*.json, cbc_playlogs (shows), charts.db", "fields": "see Playlists below", "notes": "Playlists point at songs by artist + title (and video id)."},
    {"name": "Chart placement", "key": "chart id + rank", "source": "charts.db (local history) + hosted MariaDB (current charts)",
     "fields": "rank, title, artist, album, artwork, extra (peak, weeks, last week, points, label, composite score / places)",
     "notes": "Matched to Songs by artist + title. The 🌐 World Composite clusters the same recording across charts."},
    {"name": "Award", "key": "family + year + category + artist (+ work)", "source": "awards.db ← Wikidata SPARQL",
     "fields": "family, year, category, artist, song / album, won or nominated", "notes": "Songs and artists in the library get award badges."},
    {"name": "Discogs release", "key": "Discogs release / master / label / artist id", "source": "discogs.db ← api.discogs.com",
     "fields": "title, artists, year, label, tracklist, compilation flag", "notes": "Becomes a Discogs crate; compilations are noted on each song (appearances)."},
    {"name": "Cue points", "key": "song path (or artist + title)", "source": "song_cues.db", "fields": "cue_in, intro, fade_in, segue, fade_out, cue_out",
     "notes": "Set on the song card waveform; the player crossfades from segue to cue_out."},
    {"name": "Physical record", "key": "shelf + position", "source": "physical_records + record collection/Shelf NN/shelf.json",
     "fields": "artist, title, label, catalog #, spine text, confidence", "notes": "Shows as 'Physical Vinyl' rows in the library."},
]


def _sqlite_tables(path):
    out = []
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5) as c:
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
                cols = [{"name": r[1], "type": r[2] or "", "pk": bool(r[5])} for r in c.execute(f"PRAGMA table_info('{t}')")]
                try:
                    n = c.execute(f"SELECT count(*) FROM '{t}'").fetchone()[0]
                except Exception:
                    n = None
                out.append({"table": t, "rows": n, "columns": cols, "note": TABLE_NOTES.get(t, "")})
    except Exception as e:
        out.append({"table": "(unreadable)", "rows": None, "columns": [], "note": str(e)})
    return out


def _pg_tables():
    try:
        from storage.db_pg import query_all
        cols = query_all("""SELECT table_name, column_name, data_type, ordinal_position FROM information_schema.columns
                            WHERE table_schema = 'cratedigging' ORDER BY table_name, ordinal_position""", (), as_dict=True)
        counts = {r["relname"]: r["n"] for r in query_all("""SELECT c.relname, c.reltuples::bigint n FROM pg_class c
                  JOIN pg_namespace s ON s.oid = c.relnamespace WHERE s.nspname = 'cratedigging' AND c.relkind = 'r'""", (), as_dict=True)}
        pk = {(r["table_name"], r["column_name"]) for r in query_all("""SELECT kcu.table_name, kcu.column_name FROM information_schema.table_constraints tc
                  JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                  WHERE tc.table_schema = 'cratedigging' AND tc.constraint_type = 'PRIMARY KEY'""", (), as_dict=True)}
    except Exception as e:
        return [{"table": "(PostgreSQL unreachable)", "rows": None, "columns": [], "note": str(e)}]
    tables = {}
    for r in cols:
        tables.setdefault(r["table_name"], []).append({"name": r["column_name"], "type": r["data_type"], "pk": (r["table_name"], r["column_name"]) in pk})
    return [{"table": t, "rows": counts.get(t) if (counts.get(t) or 0) >= 0 else None, "columns": c, "note": TABLE_NOTES.get(t, "")}
            for t, c in sorted(tables.items())]


def _keys_tree(obj, depth=0):
    """Shape of a JSON document: keys with value types (lists show their first element's shape)."""
    if isinstance(obj, dict):
        return {k: _keys_tree(v, depth + 1) if depth < 3 else type(v).__name__ for k, v in obj.items()}
    if isinstance(obj, list):
        return [_keys_tree(obj[0], depth + 1)] if obj else []
    if isinstance(obj, str):
        return "text" if len(obj) < 120 else "long text"
    return type(obj).__name__


_walk_cache = {"gen": None, "counts": None, "samples": None}


def _walk_library():
    """Decoration counts + one example of each sidecar under LIBRARY, from the shared sidecar index (B-03).
    Re-shaped only when the index changed."""
    from process.sidecars import sidecar_index
    snap = sidecar_index.get_index()
    if _walk_cache["counts"] is not None and _walk_cache["gen"] == snap.gen:
        return _walk_cache["counts"], _walk_cache["samples"]
    counts, samples = sidecar_index.library_counts(LIBRARY, snap)
    shaped = {}
    for k, p in samples.items():
        try:
            with open(p, encoding="utf-8") as fh:
                shaped[k] = (p, _keys_tree(json.load(fh)))
        except Exception:
            shaped[k] = (p, None)
    _walk_cache.update(gen=snap.gen, counts=counts, samples=shaped)
    return counts, shaped


def _sample(pattern, root=LIBRARY):
    for p in glob.iglob(os.path.join(root, "**", pattern), recursive=True):
        if "/_replaced/" in p:
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                return p, _keys_tree(json.load(fh))
        except Exception:
            continue
    return None, None


def _count(pattern, root=LIBRARY):
    return sum(1 for p in glob.iglob(os.path.join(root, "**", pattern), recursive=True) if "/_replaced/" not in p)


def _t(label, t0):
    import time as _tm
    print(f"[data_model] {label}: {_tm.time() - t0:.1f}s", flush=True)


def _sources():
    """Where the outside data comes from — the chart agents (live list) and the APIs the app reads."""
    out = []
    try:
        from ingest.charts import chart_agents
        with sqlite3.connect(os.path.join(DBS, "charts.db")) as c:
            have = {r[0]: (r[1], r[2]) for r in c.execute("SELECT chart_id, chart_date, entry_count FROM charts")}
        for a in chart_agents.AGENTS:
            d, n = have.get(a.id, (None, None))
            out.append({"kind": "chart agent", "name": a.name, "id": a.id, "where": getattr(a, "url", "") or a.source,
                        "region": a.region, "date": d, "entries": n})
    except Exception as e:
        out.append({"kind": "chart agent", "name": f"(could not list: {e})"})
    try:
        from ingest.awards import awards as aw
        with sqlite3.connect(os.path.join(DBS, "awards.db")) as c:
            n = {r[0]: r[1] for r in c.execute("SELECT family, COUNT(*) FROM wins GROUP BY family")}
        for k, v in aw.FAMILIES.items():
            out.append({"kind": "awards agent", "name": f"{v[2]} {v[0]}", "id": k, "where": f"wikidata {v[1]}" + (" + Wikipedia shortlists" if k in ("polaris", "mercury") else ""),
                        "region": aw.REGION.get(k, "") + (" · " + aw.COUNTRY[k] if aw.COUNTRY.get(k) else ""), "date": None, "entries": n.get(k)})
    except Exception as e:
        out.append({"kind": "awards agent", "name": f"(could not list: {e})"})
    for name, where in [
        ("Apple Music RSS (per country)", "rss.applemarketingtools.com"), ("YouTube Music charts", "music.youtube.com InnerTube browse"),
        ("Deezer worldwide", "api.deezer.com/chart"), ("Billboard Hot 100 history", "GitHub billboard-hot-100 archive"),
        ("CBC Music Top 20", "cbc.ca"), ("🌐 World Composite", "built here: Jaro-Winkler + Jaccard Φ ≥ 0.86, union-find, Ψ = Σ w·s·(1 + 0.25·ln n)"),
        ("Awards", "query.wikidata.org SPARQL + wbgetentities"), ("Discogs", "api.discogs.com"),
        ("MusicBrainz", "musicbrainz.org/ws/2 (1 request / s crawler)"), ("Lyrics", "lrclib.net"),
        ("Covers", "iTunes Search (crawler, cached in itunes_art_cache.db)"), ("Artist / album text", "Wikipedia REST summary"),
        ("YouTube playlists + likes", "youtubei/v1 (browse, edit_playlist, like/like)"), ("Waveforms", "ffmpeg peaks → data/cache/waveforms"),
    ]:
        out.append({"kind": "api", "name": name, "where": where})
    return out


@bp.route("/api/data_model")
def api_data_model():
    from process import download_cart as cart
    master = cart.MASTER_CSV
    with open(master, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        header = next(rd)
        sample = next(rd, [])
        n_rows = sum(1 for _ in rd) + 1
    counts, samples = _walk_library()
    song_json, song_shape = samples.get("song", (None, None))
    lyr_json, lyr_shape = samples.get("lyrics", (None, None))
    alb_json, alb_shape = samples.get("album", (None, None))
    pl_meta = sorted(glob.glob(os.path.join(MUSIC, "ONLINE PLAYLISTS", "metadata", "*.json")))
    pl_shape = None
    for p in pl_meta:
        try:
            pl_shape = _keys_tree(json.load(open(p, encoding="utf-8"))); pl_file = p; break
        except Exception:
            continue
    crate = sorted(glob.glob(os.path.join(MUSIC, "GENRE PLAYLISTS", "*.json")))
    crate_shape = _keys_tree(json.load(open(crate[0], encoding="utf-8"))) if crate else None
    m3u_head = ""
    m3us = sorted(glob.glob(os.path.join(MUSIC, "GENRE PLAYLISTS", "*.m3u")))
    if m3us:
        with open(m3us[0], encoding="utf-8", errors="ignore") as fh:
            m3u_head = "".join(fh.readlines()[:5])
    local_dbs = {}
    for p in sorted(glob.glob(os.path.join(DBS, "*.db"))):
        local_dbs[os.path.basename(p)] = _sqlite_tables(p)
    pg = _pg_tables()
    return jsonify({
        "entities": ENTITIES,
        "master_csv": {"path": master, "link": os.path.join(config.PROJECT_ROOT, "all_songs_master_library.csv"),
                       "rows": n_rows, "columns": header, "sample": dict(zip(header, sample))},
        "storage": {
            "layout": "LIBRARY/<Artist>/<Album>/<NN Title>.<ext>   (disc 2+: '2-01 Title'; no album: 'Singles')",
            "local_root": LIBRARY, "drive_root": "Google Drive: Collections/780 Music/Library/LIBRARY (same relative paths)",
            "archive": "LIBRARY/_replaced/<date>/… on each side (worse or identical copies — never deleted)",
            "per_song_files": "<song>.<ext>  +  <song>.<ext>.json (metadata sidecar)  +  <song>.<ext>.lyrics.json  +  <song>.<ext>.COVER.jpg",
            "per_album_files": "album.json  +  <Artist>.<Album>.Album.Cover.jpg",
            "counts": counts,
            "other_roots": {"Radio downloads (before sorting)": os.path.join(MUSIC, "CBC Playlogs"),
                            "Playlist downloads": os.path.join(MUSIC, "ONLINE PLAYLISTS", "downloads"),
                            "Playlist metadata exports": os.path.join(MUSIC, "ONLINE PLAYLISTS", "metadata"),
                            "Genre crates": os.path.join(MUSIC, "GENRE PLAYLISTS"),
                            "Vinyl shelves": os.path.join(config.PROJECT_ROOT, "record collection", "Shelf NN", "shelf.json")},
        },
        "sidecars": [
            {"file": "<song>.<ext>.json", "what": "Metadata sidecar: file info (size, md5), audio properties, tags, MusicBrainz match, provenance",
             "sample_path": song_json, "shape": song_shape},
            {"file": "<song>.<ext>.lyrics.json", "what": "Lyrics sidecar: query, plain lyrics, synced LRC",
             "sample_path": lyr_json, "shape": lyr_shape},
            {"file": "album.json", "what": "Album sidecar (one per album folder): album, artist, tracks, MusicBrainz release",
             "sample_path": alb_json, "shape": alb_shape},
        ],
        "playlists": [
            {"name": "YouTube / YouTube Music playlist (export)", "where": os.path.join(MUSIC, "ONLINE PLAYLISTS", "metadata", "<Playlist>.json / .m3u / .csv"),
             "count": len(pl_meta), "shape": pl_shape},
            {"name": "Stored tracklist (collector)", "where": os.path.join(MUSIC, "ONLINE PLAYLISTS", "metadata", "_tracks", "<playlist id>.json"),
             "count": len(glob.glob(os.path.join(MUSIC, "ONLINE PLAYLISTS", "metadata", "_tracks", "*.json"))),
             "shape": {"playlist_title": "text", "tracks": [{"id": "video id", "title": "text", "uploader": "text", "duration": "int", "url": "text"}]}},
            {"name": "Genre crate", "where": os.path.join(MUSIC, "GENRE PLAYLISTS", "genre-<name>.json + .m3u"), "count": len(crate),
             "shape": crate_shape, "m3u_head": m3u_head},
            {"name": "Radio show (playlog)", "where": "PostgreSQL cratedigging.cbc_playlogs — a show is a playlist of plays",
             "shape": {"show_name": "text", "play_date": "date", "hour_played": "text", "song_title": "text", "artist": "text", "album": "text",
                       "station": "CBC | CBC_R3 | INDIE88", "download_status": "text", "local_path": "text", "video_id": "text"}},
            {"name": "Chart", "where": "data/databases/charts.db — charts + chart_entries",
             "shape": {"chart_id": "apple:<cc> | ytmusic:<cc>:<chart> | deezer:world | billboard:hot100[:date] | cbc:top20[:date] | billboard:year-number-ones | "
                                   "billboard:<slug> | uk:singles-chart | uk:albums-chart | billboard-japan:hot100 | oricon:singles-weekly | spotify:global-weekly | "
                                   "mediatraffic:tracks | circle:digital-weekly | ifpi:singles-year | ifpi:albums-year | ifpi:artists-year | shazam:world-200 | composite:world",
                       "entries": [{"rank": "int", "title": "text", "artist": "text", "album": "text", "artwork": "url", "extra": "peak / weeks / genres / release_date"}]}},
            {"name": "Discogs crate", "where": "data/databases/discogs.db — releases + saved + appearances",
             "shape": {"url": "discogs.com/release | master | label | artist", "tracks": [{"position": "A1", "title": "text", "artists": "text", "compilation": "bool"}]}},
            {"name": "YouTube crate (online copy)", "where": "data/databases/crates.db — pushed, site_counts, site_items, playlist_songs",
             "shape": {"playlist_id": "YouTube id", "site_counts": {"count": "int", "unique_count": "int", "privacy": "PUBLIC | UNLISTED | PRIVATE"},
                       "site_items": [{"video_id": "id", "set_video_id": "id"}]}},
            {"name": "Liked Music (👍)", "where": "data/databases/likes.db — liked → music.youtube.com/playlist?list=LM",
             "shape": {"video_id": "id", "artist": "text", "title": "text", "status": "queued | liked | error"}},
            {"name": "Download Cart", "where": "data/databases/download_cart.db — cart",
             "shape": {"kind": "song | cbc | yt_track", "status": "queued → checking → linking → downloading → done / have / error",
                       "refs": "other radio plays folded into the row", "result_path": "file in LIBRARY"}},
        ],
        "sources": _sources(),
        "hosted": {
            "site": "https://library.like.audio (read-only, zero audio) — deployed over FTPS by export_sync/publish/deploy.py",
            "database": "MariaDB 10.11 on the host (tandapho_MusicLibrary) — the one shared copy; reloaded each publish by export_sync/publish/db_sync.py",
            "tables": "songs, albums, artists, shelves, records, charts, chart_entries, awards (+ FULLTEXT search), radio_plays, playlists, "
                      "app_rows / app_view (the app's library views), chart_archive (history, loaded once), "
                      "listen_events + listen_counts (▶ plays and ⏭ skips, sent from home as they happen, never reloaded)",
            "gateway": "/_api/charts.php — token-only reads (list, entries); localhost World Charts reads current charts through it",
            "schedule": "export_sync/publish_scheduler.py — charts + agents daily, awards weekly, then publish when something changed",
            "downloads": "out/data/library.db (SQLite + FTS5) offered as ⬇ Database on the site",
        },
        "databases": {"postgresql (cratedigging)": pg, **{f"sqlite: {k}": v for k, v in local_dbs.items()}},
    })
