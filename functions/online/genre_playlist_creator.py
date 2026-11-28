#!/usr/bin/env python3
"""
Genre Cloud & Local Playlist Auto-Creator for CrateDigging.Like.audio.
Auto-generates 1 playlist per genre combining local audio files and cloud/online tracks.
Generates .m3u playlists and companion .json files into /home/anthony/Music/GENRE PLAYLISTS/
and indexes them in cratedigging.genre_playlists.
"""

import os
import sys
import json
import re
import time
import logging
import threading
import urllib.parse
from datetime import datetime, timezone

# Path resolution
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)

import config
from functions.db_pg import get_db_cursor, execute_query, query_all, query_one

logger = logging.getLogger("genre_playlist_creator")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [GenreCreator] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

GENRE_PLAYLISTS_DIR = getattr(config, "GENRE_PLAYLISTS_DIR", "/home/anthony/Music/GENRE PLAYLISTS")

# Candidate base directories on disk for local audio files
BASE_SEARCH_DIRS = [
    "/home/anthony/Music",
    "/home/anthony/Music/SORTED LIBRARY",
    "/home/anthony/Music/itunes and wav files",
    "/home/anthony/Music/STAGED FOR DELETION",
    "/home/anthony/Music/ONLINE PLAYLISTS/downloads"
]

# Classification regex patterns for normalized genre assignment
# Order matters: Spoken/Podcast & Soundtracks are prioritized to prevent generic word matches
GENRE_RULES = [
    ("Spoken/Podcast", [
        r"\bpodcasts?\b", r"\baudiobooks?\b", r"\bspoken\b", r"\bspeech(es)?\b", r"\binterview\b",
        r"\bcomedy\b", r"\bhumor\b", r"\blecture\b", r"\bmonologue\b", r"\bstand-up\b",
        r"\bchapter\s*\d+", r"daniel kahneman", r"thinking,\s*fast and slow", r"99%?\s*invisible",
        r"audible", r"michael brooks", r"michio kaku", r"floyd toole"
    ]),
    ("Soundtrack", [
        r"\bsoundtracks?\b", r"\bfilm scores?\b", r"\bost\b", r"\bfilm\b", r"\bmovie\b",
        r"\bmusical\b", r"\btheatre\b", r"\bstage\b", r"\btheme song\b", r"austin powers",
        r"broadway", r"motion picture", r"video game", r"original score"
    ]),
    ("Classical", [
        r"\bclassical\b", r"\borchestr", r"\bsymphon", r"\bchamber music\b", r"\bconcerto\b",
        r"\bbaroque\b", r"\bopera\b", r"\bchoral\b", r"\brenaissance\b", r"virsky",
        r"\bbach\b", r"\bbeethoven\b", r"\bmozart\b", r"\bchopin\b", r"\btchaikovsky\b",
        r"\bvivaldi\b", r"\bbrahms\b", r"\bhandel\b", r"\bphilharmonic\b"
    ]),
    ("Ambient", [
        r"\bambient\b", r"\bdrone\b", r"\bchillout\b", r"\bdowntempo\b", r"\bmeditation\b",
        r"\bnew age\b", r"\bfield recording\b", r"\bspace music\b", r"\bsoundscape\b",
        r"\binstrumental\b", r"impulse respon", r"study music", r"white noise", r"sleep"
    ]),
    ("Hip-Hop", [
        r"\bhip[- ]?hop\b", r"\braps?\b", r"\btrap\b", r"\bg-funk\b", r"\bgangsta\b",
        r"\bboom bap\b", r"dr\.?\s*dre", r"eminem", r"snoop", r"tupac", r"2pac",
        r"notorious b\.?i\.?g", r"jay-z", r"kendrick", r"kanye", r"outkast"
    ]),
    ("Jazz", [
        r"\bjazz\b", r"\bbebop\b", r"\bswing\b", r"\bjazz[- ]fusion\b", r"\bbig band\b",
        r"\bdixieland\b", r"\bhard bop\b", r"\bcool jazz\b", r"duke ellington",
        r"django reinhardt", r"miles davis", r"coltrane", r"thelonious monk",
        r"charlie parker", r"bill evans", r"dave brubeck", r"chet baker", r"ahmad jamal",
        r"stan getz", r"wynton marsalis"
    ]),
    ("Soul/R&B", [
        r"\bsoul\b", r"\br[&n]b\b", r"\brhythm and blues\b", r"\bfunk\b", r"\bmotown\b",
        r"\bneo[- ]soul\b", r"\bcontemporary r&b\b", r"\bgospel\b", r"\bdisco\b",
        r"erykah badu", r"nat king cole", r"soultime", r"aretha franklin", r"stevie wonder",
        r"marvin gaye", r"otis redding", r"ray charles", r"al green", r"sam cooke"
    ]),
    ("Blues", [
        r"\bblues\b", r"\bdelta blues\b", r"\bchicago blues\b", r"\belectric blues\b",
        r"eric clapton", r"b\.?b\.?\s*king", r"muddy waters", r"howlin'? wolf", r"john lee hooker",
        r"robert johnson", r"buddy guy", r"stevie ray vaughan"
    ]),
    ("Folk/Country", [
        r"\bfolk\b", r"\bcountry\b", r"\bbluegrass\b", r"\bamericana\b",
        r"\bsinger[- ]songwriter\b", r"\bacoustic\b", r"kingston trio", r"mark heard",
        r"sara evans", r"johnny cash", r"bob dylan", r"willie nelson", r"joni mitchell",
        r"neil young", r"townes van zandt", r"dolly parton", r"hank williams"
    ]),
    ("Electronic", [
        r"\belectronic\b", r"\belectronica\b", r"\bhouse\b", r"\btechno\b", r"\btrance\b",
        r"\bidm\b", r"\bedm\b", r"\bdance\b", r"\bdrum and bass\b", r"\bd&b\b",
        r"\bsynth\b", r"\bsynthwave\b", r"\belectro\b", r"\bdubstep\b", r"\bbreakbeat\b",
        r"meute", r"jamiroquai", r"daft punk", r"kraftwerk", r"aphex twin", r"the chemical brothers",
        r"prodigy", r"fatboy slim", r"moby"
    ]),
    ("Metal", [
        r"\bmetal\b", r"\bheavy metal\b", r"\bdoom metal\b", r"\bthrash\b",
        r"\bblack metal\b", r"\bdeath metal\b", r"\bpower metal\b", r"\bsludge\b",
        r"black sabbath", r"iron maiden", r"metallica", r"judas priest", r"slayer",
        r"megadeth", r"pantera", r"system of a down"
    ]),
    ("Punk", [
        r"\bpunk\b", r"\bhardcore punk\b", r"\bpop punk\b", r"\bpost-punk\b",
        r"\bemo\b", r"\bskate punk\b", r"the clash", r"ramones", r"sex pistols",
        r"bad religion", r"green day", r"blink-182", r"fugazi"
    ]),
    ("Reggae/Ska", [
        r"\breggae\b", r"\bska\b", r"\bdub\b", r"\bdancehall\b", r"\brocksteady\b",
        r"\bcalypso\b", r"bob marley", r"jimmy cliff", r"peter tosh", r"the specials",
        r"sublime", r"toots", r"lee \"?scratch\"? perry"
    ]),
    ("World/International", [
        r"\bworld\b", r"\blatin\b", r"\bbossa\b", r"\bsalsa\b", r"\bcumbia\b",
        r"\bflamenco\b", r"\bafrobeat\b", r"\bafrican\b", r"\bceltic\b", r"\btango\b",
        r"moğollar", r"louise attaque", r"fela kuti", r"buena vista social club",
        r"astor piazzolla", r"cesaria evora"
    ]),
    ("Rock", [
        r"\brock\b", r"\balternative rock\b", r"\bindie rock\b", r"\bclassic rock\b",
        r"\bhard rock\b", r"\bgrunge\b", r"\bindie\b", r"\balternative\b", r"\bprog\b",
        r"\bpsychedelic\b", r"\bgarage rock\b", r"\bglam\b", r"radiohead", r"beatles",
        r"pink floyd", r"muse", r"ac/?dc", r"stone temple pilots", r"the black keys",
        r"white stripes", r"dion", r"culpeper", r"led zeppelin", r"the rolling stones",
        r"the who", r"queen", r"david bowie", r"nirvana", r"pearl jam", r"soundgarden",
        r"foo fighters", r"u2", r"the doors", r"fleetwood mac"
    ]),
    ("Pop", [
        r"\bpop\b", r"\bsynthpop\b", r"\bdance-pop\b", r"\belectropop\b", r"\bindie pop\b",
        r"\bbritpop\b", r"scatman", r"madonna", r"michael jackson", r"prince", r"elton john",
        r"abba", r"lady gaga", r"taylor swift", r"dualipa", r"ed sheeran"
    ])
]

# Track progress and state of background generation
GENERATION_STATUS = {
    "running": False,
    "last_run": None,
    "total_playlists": 0,
    "total_tracks": 0,
    "progress_message": "Idle",
    "error": None
}


def genre_to_id(name: str) -> str:
    """Generate a clean slug identifier for a genre, e.g. 'Rock' -> 'genre-rock'."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"genre-{slug}"


def init_table():
    """Creates table cratedigging.genre_playlists if not exists."""
    sql = """
    CREATE TABLE IF NOT EXISTS cratedigging.genre_playlists (
        id VARCHAR(100) PRIMARY KEY,
        genre_name VARCHAR(100) NOT NULL UNIQUE,
        total_tracks INT DEFAULT 0,
        local_tracks_count INT DEFAULT 0,
        cloud_tracks_count INT DEFAULT 0,
        playlist_m3u_path TEXT,
        playlist_json_path TEXT,
        sample_artists TEXT[],
        sample_cover_urls TEXT[],
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_genre_pl_tracks ON cratedigging.genre_playlists(total_tracks DESC);
    CREATE INDEX IF NOT EXISTS idx_genre_pl_name ON cratedigging.genre_playlists(genre_name);
    """
    with get_db_cursor(commit=True) as cur:
        cur.execute(sql)
    logger.info("Table cratedigging.genre_playlists verified.")


def resolve_local_path(raw_path: str) -> str:
    """Resolves local path against known Music directory bases."""
    if not raw_path:
        return ""
    if os.path.isabs(raw_path) and os.path.exists(raw_path):
        return raw_path
    clean_p = raw_path.lstrip("/")
    for b in BASE_SEARCH_DIRS:
        cand = os.path.join(b, clean_p)
        if os.path.exists(cand):
            return cand
    return ""


def classify_text(text: str) -> str:
    """Classifies arbitrary text string into one of the canonical genres."""
    if not text:
        return ""
    tl = text.lower()
    for genre, patterns in GENRE_RULES:
        for pat in patterns:
            if re.search(pat, tl):
                return genre
    return ""


def classify_genre_list(genres_list) -> str:
    """Classifies a list of genre tags into a canonical genre."""
    if not genres_list:
        return ""
    if isinstance(genres_list, str):
        try:
            genres_list = json.loads(genres_list)
        except Exception:
            genres_list = [genres_list]
    for g in genres_list:
        if isinstance(g, str):
            c = classify_text(g)
            if c:
                return c
    return ""


def _load_musicbrainz_genre_caches():
    """Loads track-level and artist-level genres from SQLite musicbrainz_cache.db."""
    import sqlite3
    mb_track_genres = {}
    mb_artist_genres = {}

    mb_cache_path = getattr(config, "MB_CACHE_DB", "/home/anthony/Music/CrateDigging.Like.audio/data/databases/musicbrainz_cache.db")
    if not os.path.exists(mb_cache_path):
        logger.warning(f"MB Cache DB not found at {mb_cache_path}")
        return mb_track_genres, mb_artist_genres

    try:
        conn = sqlite3.connect(mb_cache_path)
        cur = conn.cursor()

        # 1. From mb_song_analysis
        cur.execute("SELECT lower(trim(raw_artist)), lower(trim(raw_title)), genres FROM mb_song_analysis WHERE genres IS NOT NULL AND genres != '[]' AND genres != '';")
        for a, t, g in cur.fetchall():
            try:
                mb_track_genres[(a, t)] = json.loads(g)
            except Exception:
                pass

        cur.execute("SELECT lower(trim(raw_artist)), genres FROM mb_song_analysis WHERE genres IS NOT NULL AND genres != '[]' AND genres != '';")
        for a, g in cur.fetchall():
            if a and a not in mb_artist_genres:
                try:
                    mb_artist_genres[a] = json.loads(g)
                except Exception:
                    pass

        # 2. From recording_cache
        cur.execute("SELECT lower(trim(artist)), lower(trim(title)), genres FROM recording_cache WHERE genres IS NOT NULL AND genres != '[]' AND genres != '';")
        for a, t, g in cur.fetchall():
            if (a, t) not in mb_track_genres:
                try:
                    mb_track_genres[(a, t)] = json.loads(g)
                except Exception:
                    pass

        conn.close()
        logger.info(f"Loaded {len(mb_track_genres)} MB track genres and {len(mb_artist_genres)} MB artist genres.")
    except Exception as e:
        logger.error(f"Error loading MB genre cache: {e}")

    return mb_track_genres, mb_artist_genres


def _load_cover_art_lookup():
    """Preloads cover art paths by artist and album from cratedigging.cover_artwork."""
    artist_covers = {}
    try:
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT lower(trim(artist)) as artist, cover_path 
                FROM cratedigging.cover_artwork 
                WHERE cover_path IS NOT NULL AND cover_path != '' 
                ORDER BY width DESC;
            """)
            for r in cur.fetchall():
                a = r.get("artist")
                cp = r.get("cover_path")
                if a and a not in artist_covers and os.path.exists(cp):
                    artist_covers[a] = cp
        logger.info(f"Loaded {len(artist_covers)} artist cover lookups.")
    except Exception as e:
        logger.error(f"Error preloading cover artwork lookup: {e}")
    return artist_covers


def scan_and_generate_genre_playlists():
    """
    Main execution workflow:
    1. Initializes table.
    2. Loads MB song analysis and cover lookups.
    3. Scans local_files and online_playlist_tracks.
    4. Groups tracks into normalized genre buckets.
    5. Writes .m3u and companion .json playlists to GENRE_PLAYLISTS_DIR.
    6. Updates cratedigging.genre_playlists with track counts, sample artists, cover art URLs.
    """
    global GENERATION_STATUS
    GENERATION_STATUS["running"] = True
    GENERATION_STATUS["error"] = None
    GENERATION_STATUS["progress_message"] = "Initializing tables and directories..."

    try:
        init_table()
        os.makedirs(GENRE_PLAYLISTS_DIR, exist_ok=True)

        GENERATION_STATUS["progress_message"] = "Loading MusicBrainz and artwork cache..."
        mb_track_genres, mb_artist_genres = _load_musicbrainz_genre_caches()
        artist_covers = _load_cover_art_lookup()

        # Genre buckets: genre_name -> list of track dicts
        genre_buckets = {g[0]: [] for g in GENRE_RULES}

        GENERATION_STATUS["progress_message"] = "Scanning cratedigging.local_files..."
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT id, hdd_path, song_title, artist_name, album_name, duration_seconds, raw_metadata
                FROM cratedigging.local_files
                WHERE hdd_path IS NOT NULL AND hdd_path != '';
            """)
            local_rows = cur.fetchall()

        logger.info(f"Processing {len(local_rows)} local files...")

        # Process local files
        seen_local_keys = set()
        for row in local_rows:
            p = row.get("hdd_path") or ""
            artist = (row.get("artist_name") or "").strip()
            title = (row.get("song_title") or "").strip()
            album = (row.get("album_name") or "").strip()
            dur = row.get("duration_seconds") or 0

            # Deduplication key
            file_key = (artist.lower(), title.lower(), p)
            if file_key in seen_local_keys:
                continue
            seen_local_keys.add(file_key)

            # Genre detection order:
            # 1. MB track-level genre
            # 2. MB artist-level genre
            # 3. Path / Album / Artist keyword pattern
            # 4. raw_metadata tags if present
            assigned_genre = None
            mb_key = (artist.lower(), title.lower())
            if mb_key in mb_track_genres:
                assigned_genre = classify_genre_list(mb_track_genres[mb_key])
            if not assigned_genre and artist.lower() in mb_artist_genres:
                assigned_genre = classify_genre_list(mb_artist_genres[artist.lower()])
            if not assigned_genre:
                combined_text = f"{p} {artist} {album} {title}"
                assigned_genre = classify_text(combined_text)
            if not assigned_genre and row.get("raw_metadata"):
                meta = row["raw_metadata"]
                if isinstance(meta, dict) and meta.get("genre"):
                    assigned_genre = classify_text(str(meta.get("genre")))

            if not assigned_genre or assigned_genre not in genre_buckets:
                continue

            # Resolve local audio path on disk
            real_local_path = resolve_local_path(p)
            stream_url = ""
            if real_local_path:
                stream_url = f"/api/audio/stream?path={urllib.parse.quote(real_local_path)}&title={urllib.parse.quote(title)}&artist={urllib.parse.quote(artist)}"

            # Resolve cover url
            cover_url = ""
            if artist.lower() in artist_covers:
                cover_url = f"/api/cover?path={artist_covers[artist.lower()]}"

            genre_buckets[assigned_genre].append({
                "source": "local",
                "title": title or os.path.basename(p),
                "artist": artist or "Unknown Artist",
                "album": album or "",
                "duration": int(dur) if dur else 0,
                "local_path": real_local_path or p,
                "stream_url": stream_url or f"/api/audio/stream?title={urllib.parse.quote(title)}&artist={urllib.parse.quote(artist)}",
                "cover_url": cover_url
            })

        GENERATION_STATUS["progress_message"] = "Scanning cratedigging.online_playlist_tracks..."
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT opt.id, opt.playlist_id, opt.video_id, opt.title, opt.uploader, 
                       opt.duration_seconds, opt.url, opt.downloaded, opt.local_path, 
                       opt.stream_url, opt.cover_url, op.title as playlist_title
                FROM cratedigging.online_playlist_tracks opt
                LEFT JOIN cratedigging.online_playlists op ON opt.playlist_id = op.id
                WHERE (op.title IS NULL OR (op.title NOT LIKE 'CRATE.%%' AND (op.is_crate_derived IS FALSE OR op.is_crate_derived IS NULL)));
            """)
            online_rows = cur.fetchall()

        logger.info(f"Processing {len(online_rows)} online tracks...")

        # Process online tracks
        for row in online_rows:
            title = (row.get("title") or "").strip()
            uploader = (row.get("uploader") or "").strip()
            pl_title = (row.get("playlist_title") or row.get("playlist_id") or "").strip()
            vid = row.get("video_id") or ""
            dur = row.get("duration_seconds") or 0
            url = row.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
            local_p = row.get("local_path") or ""
            stream_u = row.get("stream_url") or ""
            cover_u = row.get("cover_url") or ""

            assigned_genre = None
            mb_key = (uploader.lower(), title.lower())
            if mb_key in mb_track_genres:
                assigned_genre = classify_genre_list(mb_track_genres[mb_key])
            if not assigned_genre and uploader.lower() in mb_artist_genres:
                assigned_genre = classify_genre_list(mb_artist_genres[uploader.lower()])
            if not assigned_genre:
                combined_text = f"{pl_title} {uploader} {title}"
                assigned_genre = classify_text(combined_text)

            if not assigned_genre or assigned_genre not in genre_buckets:
                continue

            # Verify local path if downloaded
            real_local_path = resolve_local_path(local_p) if local_p else ""
            if not stream_u:
                if real_local_path:
                    stream_u = f"/api/audio/stream?path={urllib.parse.quote(real_local_path)}&title={urllib.parse.quote(title)}&artist={urllib.parse.quote(uploader)}"
                elif vid:
                    stream_u = f"/api/audio/stream?video_id={urllib.parse.quote(vid)}&title={urllib.parse.quote(title)}&artist={urllib.parse.quote(uploader)}"

            if not cover_u and uploader.lower() in artist_covers:
                cover_u = f"/api/cover?path={artist_covers[uploader.lower()]}"

            genre_buckets[assigned_genre].append({
                "source": "local" if real_local_path else "cloud",
                "title": title,
                "artist": uploader or "Online Artist",
                "album": pl_title or "Online Playlist",
                "duration": int(dur) if dur else 0,
                "local_path": real_local_path,
                "stream_url": stream_u or url,
                "cover_url": cover_u
            })

        GENERATION_STATUS["progress_message"] = "Writing playlist files and updating database..."
        total_playlists_generated = 0
        total_tracks_processed = 0
        results_summary = []

        now_iso = datetime.now(timezone.utc).isoformat()

        for genre_name, tracks in genre_buckets.items():
            if not tracks:
                continue

            gid = genre_to_id(genre_name)
            local_count = sum(1 for t in tracks if t.get("source") == "local" or (t.get("local_path") and os.path.exists(t.get("local_path"))))
            cloud_count = len(tracks) - local_count
            total_count = len(tracks)

            # Sample artists (top 6 most frequent artists, filtering generic labels)
            from collections import Counter
            art_counts = Counter(
                t.get("artist") for t in tracks 
                if t.get("artist") and t.get("artist") not in ("Unknown Artist", "Online Artist", "Audiobooks", "Sound Effects")
            )
            sample_artists = [a for a, _ in art_counts.most_common(6)]
            if not sample_artists:
                sample_artists = [t.get("artist", "") for t in tracks[:3] if t.get("artist")]

            # Sample covers (up to 4 unique non-empty cover URLs)
            sample_covers = []
            for t in tracks:
                cu = t.get("cover_url")
                if cu and cu not in sample_covers:
                    sample_covers.append(cu)
                    if len(sample_covers) >= 4:
                        break

            # If not enough sample covers from tracks, try from sample artists
            if len(sample_covers) < 4:
                for a in sample_artists:
                    if a.lower() in artist_covers:
                        cu = f"/api/cover?path={artist_covers[a.lower()]}"
                        if cu not in sample_covers:
                            sample_covers.append(cu)
                            if len(sample_covers) >= 4:
                                break

            # Write .m3u playlist
            m3u_filename = f"{gid}.m3u"
            m3u_path = os.path.join(GENRE_PLAYLISTS_DIR, m3u_filename)
            try:
                with open(m3u_path, "w", encoding="utf-8") as m3u_file:
                    m3u_file.write(f"#EXTM3U\n#PLAYLIST:{genre_name} - CrateDigging Cloud & Local Auto Playlist\n\n")
                    for t in tracks:
                        dur = t.get("duration", 0)
                        art = t.get("artist", "")
                        tit = t.get("title", "")
                        loc = t.get("local_path")
                        uri = loc if (loc and os.path.exists(loc)) else t.get("stream_url") or ""
                        m3u_file.write(f"#EXTINF:{dur},{art} - {tit}\n{uri}\n\n")
            except Exception as e:
                logger.error(f"Error writing M3U for {genre_name}: {e}")

            # Write companion .json playlist
            json_filename = f"{gid}.json"
            json_path = os.path.join(GENRE_PLAYLISTS_DIR, json_filename)
            playlist_payload = {
                "id": gid,
                "genre_name": genre_name,
                "total_tracks": total_count,
                "local_tracks_count": local_count,
                "cloud_tracks_count": cloud_count,
                "playlist_m3u_path": m3u_path,
                "playlist_json_path": json_path,
                "sample_artists": sample_artists,
                "sample_cover_urls": sample_covers,
                "updated_at": now_iso,
                "tracks": tracks
            }
            try:
                with open(json_path, "w", encoding="utf-8") as jf:
                    json.dump(playlist_payload, jf, indent=2)
            except Exception as e:
                logger.error(f"Error writing JSON for {genre_name}: {e}")

            # Upsert into PostgreSQL table cratedigging.genre_playlists
            upsert_sql = """
            INSERT INTO cratedigging.genre_playlists (
                id, genre_name, total_tracks, local_tracks_count, cloud_tracks_count,
                playlist_m3u_path, playlist_json_path, sample_artists, sample_cover_urls,
                updated_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (id) DO UPDATE SET
                genre_name = EXCLUDED.genre_name,
                total_tracks = EXCLUDED.total_tracks,
                local_tracks_count = EXCLUDED.local_tracks_count,
                cloud_tracks_count = EXCLUDED.cloud_tracks_count,
                playlist_m3u_path = EXCLUDED.playlist_m3u_path,
                playlist_json_path = EXCLUDED.playlist_json_path,
                sample_artists = EXCLUDED.sample_artists,
                sample_cover_urls = EXCLUDED.sample_cover_urls,
                updated_at = NOW();
            """
            with get_db_cursor(commit=True) as cur:
                cur.execute(upsert_sql, (
                    gid, genre_name, total_count, local_count, cloud_count,
                    m3u_path, json_path, sample_artists, sample_covers
                ))

            total_playlists_generated += 1
            total_tracks_processed += total_count
            results_summary.append({
                "id": gid,
                "genre_name": genre_name,
                "total_tracks": total_count,
                "local_tracks_count": local_count,
                "cloud_tracks_count": cloud_count,
                "sample_artists": sample_artists,
                "sample_cover_urls": sample_covers,
                "m3u_path": m3u_path
            })

        GENERATION_STATUS["total_playlists"] = total_playlists_generated
        GENERATION_STATUS["total_tracks"] = total_tracks_processed
        GENERATION_STATUS["last_run"] = now_iso
        GENERATION_STATUS["progress_message"] = f"Complete: {total_playlists_generated} playlists generated ({total_tracks_processed} tracks)."
        logger.info(GENERATION_STATUS["progress_message"])

        return results_summary

    except Exception as e:
        logger.error(f"Fatal error during genre playlist generation: {e}", exc_info=True)
        GENERATION_STATUS["error"] = str(e)
        GENERATION_STATUS["progress_message"] = f"Failed: {str(e)}"
        raise e
    finally:
        GENERATION_STATUS["running"] = False


def start_background_scan():
    """Starts genre playlist generation in a background daemon thread."""
    if GENERATION_STATUS["running"]:
        return False
    t = threading.Thread(target=scan_and_generate_genre_playlists, daemon=True)
    t.start()
    return True


def get_all_genre_playlists():
    """Returns list of all genre playlists with track counts, paths, sample artists and covers."""
    init_table()
    sql = """
        SELECT id, genre_name, total_tracks, local_tracks_count, cloud_tracks_count,
               playlist_m3u_path, playlist_json_path, sample_artists, sample_cover_urls,
               youtube_playlist_id, youtube_playlist_url, youtube_pushed_at,
               created_at, updated_at
        FROM cratedigging.genre_playlists
        ORDER BY total_tracks DESC, genre_name ASC;
    """
    rows = query_all(sql, as_dict=True)
    playlists = []
    for r in rows:
        playlists.append({
            "id": r["id"],
            "genre_name": r["genre_name"],
            "total_tracks": r["total_tracks"] or 0,
            "local_tracks_count": r["local_tracks_count"] or 0,
            "cloud_tracks_count": r["cloud_tracks_count"] or 0,
            "playlist_m3u_path": r["playlist_m3u_path"],
            "playlist_json_path": r["playlist_json_path"],
            "sample_artists": r["sample_artists"] or [],
            "sample_cover_urls": r["sample_cover_urls"] or [],
            "youtube_playlist_id": r.get("youtube_playlist_id"),
            "youtube_playlist_url": r.get("youtube_playlist_url"),
            "youtube_pushed_at": r["youtube_pushed_at"].isoformat() if r.get("youtube_pushed_at") else None,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            "m3u_exists": bool(r["playlist_m3u_path"] and os.path.exists(r["playlist_m3u_path"])),
            "json_exists": bool(r["playlist_json_path"] and os.path.exists(r["playlist_json_path"]))
        })
    return playlists


def get_genre_playlist_tracks(genre_identifier: str):
    """
    Returns tracks in that genre with local_path, stream_url, artist, title, album, duration.
    Accepts either genre_id (e.g. 'genre-rock') or genre_name (e.g. 'Rock').
    """
    init_table()
    row = query_one("""
        SELECT id, genre_name, playlist_json_path 
        FROM cratedigging.genre_playlists 
        WHERE id = %s OR lower(genre_name) = lower(%s)
        LIMIT 1;
    """, (genre_identifier, genre_identifier), as_dict=True)

    if not row:
        return []

    json_path = row.get("playlist_json_path")
    if json_path and os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as jf:
                data = json.load(jf)
                return data.get("tracks", [])
        except Exception as e:
            logger.error(f"Error reading JSON playlist {json_path}: {e}")

    return []


if __name__ == "__main__":
    print("Testing Genre Playlist Creator scan...")
    summary = scan_and_generate_genre_playlists()
    print(f"Generated {len(summary)} genre playlists:")
    for s in summary:
        print(f" - {s['genre_name']} ({s['id']}): {s['total_tracks']} tracks ({s['local_tracks_count']} local, {s['cloud_tracks_count']} cloud)")
