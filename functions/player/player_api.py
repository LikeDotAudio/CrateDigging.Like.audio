"""Player routes: ratings (thumbs up/down), Thumbs Up bin, playback history, play counts.
Moved out of app.py unchanged (same URLs); D-01: the play-count upsert commits."""
from flask import Blueprint, current_app, jsonify, request

bp = Blueprint("player", __name__)


@bp.route('/api/player/rate', methods=['POST'])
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
        if rating == 1:                                    # 👍 → liked on YouTube Music (Liked Music), in the background
            try:
                from functions.online import likes_sync
                likes_sync.push(artist, title, stream_url)
            except Exception as e:
                current_app.logger.warning(f"Liked Music push failed to queue: {e}")
        return jsonify({"success": True, "rating": rating, "message": "Rating saved"})
    except Exception as e:
        current_app.logger.error(f"Error rating track: {e}")
        return jsonify({"error": str(e)}), 500

@bp.route('/api/player/ratings')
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

@bp.route('/api/crates/thumbs_up')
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

@bp.route('/api/player/history', methods=['GET', 'POST'])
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
            current_app.logger.warning(f"Error logging playback history: {e}")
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

@bp.route('/api/player/play_count', methods=['POST'])
def increment_play_count():
    """Increments the persistent play counter for a song in PostgreSQL."""
    data = request.json or {}
    artist = (data.get('artist') or '').strip()
    title = (data.get('title') or '').strip()
    if not title:
        return jsonify({"error": "Missing title"}), 400
    if data.get('peek'):                                   # just the numbers (the "Plays:" badge) — no play is added
        from functions.db_pg import query_one
        r = query_one("SELECT play_count FROM cratedigging.play_counts WHERE artist = %s AND title = %s", (artist, title))
        return jsonify({"success": True, "artist": artist, "title": title, "play_count": int((r or {}).get('play_count') or 0),
                        "skip_count": skips_for(artist, title)})

    try:
        from functions.db_pg import get_db_cursor
        # D-01: a write must go through a committing cursor (query_one never commits)
        ensure_listen_tables()
        with get_db_cursor(commit=True, dict_cursor=True) as cur:
            cur.execute("INSERT INTO cratedigging.play_history (artist, title) VALUES (%s, %s) RETURNING id, played_at", (artist, title))
            ev = cur.fetchone()
            cur.execute("""
                INSERT INTO cratedigging.play_counts (artist, title, play_count, last_played_at)
                VALUES (%s, %s, 1, NOW())
                ON CONFLICT (artist, title) DO UPDATE
                SET play_count = cratedigging.play_counts.play_count + 1, last_played_at = NOW()
                RETURNING play_count;
            """, (artist, title))
            row = cur.fetchone()
        count = row['play_count'] if row else 1
        try:                                               # the live site's database too (as it happens)
            from functions.online import hosted_db
            hosted_db.push_listen("play", artist, title, at=ev["played_at"].isoformat(), home_id=f"p{ev['id']}")
        except Exception:
            pass
        return jsonify({"success": True, "artist": artist, "title": title, "play_count": count, "skip_count": skips_for(artist, title)})
    except Exception as e:
        current_app.logger.warning(f"Error updating play count: {e}")
        return jsonify({"error": str(e)}), 500


def ensure_listen_tables():
    """Plays and skips in PostgreSQL: totals per song (play_counts / skip_counts) and every event
    (playback_history for plays, skip_history for skips). Created at start, not on the first skip."""
    from functions.db_pg import get_db_cursor
    with get_db_cursor(commit=True) as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS cratedigging.skip_counts (artist TEXT NOT NULL, title TEXT NOT NULL,
                        skip_count INTEGER NOT NULL DEFAULT 0, last_skipped_at TIMESTAMP, last_position REAL, last_duration REAL,
                        PRIMARY KEY (artist, title))""")
        cur.execute("""CREATE TABLE IF NOT EXISTS cratedigging.skip_history (id BIGSERIAL PRIMARY KEY, artist TEXT NOT NULL, title TEXT NOT NULL,
                        album TEXT, position REAL, duration REAL, skipped_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        cur.execute("CREATE INDEX IF NOT EXISTS skip_history_song ON cratedigging.skip_history (lower(artist), lower(title))")
        cur.execute("""CREATE TABLE IF NOT EXISTS cratedigging.play_history (id BIGSERIAL PRIMARY KEY, artist TEXT NOT NULL, title TEXT NOT NULL,
                        played_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")       # every play (playback_history keeps only the last 100)
        cur.execute("CREATE INDEX IF NOT EXISTS play_history_song ON cratedigging.play_history (lower(artist), lower(title))")


try:
    ensure_listen_tables()
except Exception as _e:                                    # PostgreSQL not up yet: the first skip creates them
    print(f"[player] skip tables not ready yet: {_e}")
try:                                                       # anything queued for the live site goes out now
    import config as _cfg
    if not _cfg.READ_ONLY:
        from functions.online import hosted_db as _hdb
        _hdb._start_sender()
except Exception:
    pass


@bp.route('/api/player/skip', methods=['POST'])
def record_skip():
    """⏭ A skip: the song was replaced before it was halfway through (or within 30 s when its length is unknown).
    Logged like plays: cratedigging.skip_counts, one row per song, plus when and how far in."""
    data = request.json or {}
    artist = (data.get('artist') or '').strip()
    title = (data.get('title') or '').strip()
    if not title:
        return jsonify({"error": "Missing title"}), 400
    from functions.db_pg import get_db_cursor
    ensure_listen_tables()
    with get_db_cursor(commit=True, dict_cursor=True) as cur:
        cur.execute("""INSERT INTO cratedigging.skip_history (artist, title, album, position, duration) VALUES (%s, %s, %s, %s, %s)
                       RETURNING id, skipped_at""", (artist, title, data.get('album') or None, data.get('position'), data.get('duration')))
        ev = cur.fetchone()
        cur.execute("""INSERT INTO cratedigging.skip_counts (artist, title, skip_count, last_skipped_at, last_position, last_duration)
                       VALUES (%s, %s, 1, NOW(), %s, %s)
                       ON CONFLICT (artist, title) DO UPDATE SET skip_count = cratedigging.skip_counts.skip_count + 1,
                           last_skipped_at = NOW(), last_position = EXCLUDED.last_position, last_duration = EXCLUDED.last_duration
                       RETURNING skip_count""", (artist, title, data.get('position'), data.get('duration')))
        row = cur.fetchone()
    try:                                                   # the live site's database too (as it happens)
        from functions.online import hosted_db
        hosted_db.push_listen("skip", artist, title, at=ev["skipped_at"].isoformat(), home_id=f"s{ev['id']}",
                              position=data.get('position'), duration=data.get('duration'))
    except Exception:
        pass
    return jsonify({"success": True, "artist": artist, "title": title, "skip_count": row['skip_count'] if row else 1})


def skips_for(artist, title):
    try:
        from functions.db_pg import query_one
        r = query_one("SELECT skip_count FROM cratedigging.skip_counts WHERE lower(artist) = lower(%s) AND lower(title) = lower(%s)", (artist, title))
        return int((r or {}).get('skip_count') or 0)
    except Exception:
        return 0


@bp.route('/api/player/play_counts', methods=['POST'])
def play_counts_bulk():
    """Play counts for many songs at once: {songs: [{artist, title}]} -> {counts: {"artist|title": n}} (lower-cased keys)."""
    songs = (request.get_json(silent=True) or {}).get('songs') or []
    pairs = [((s.get('artist') or '').strip().lower(), (s.get('title') or '').strip().lower()) for s in songs[:5000] if s.get('title')]
    if not pairs:
        return jsonify({"counts": {}})
    try:
        from functions.db_pg import query_all
        rows = query_all("SELECT lower(artist) a, lower(title) t, play_count n FROM cratedigging.play_counts "
                         "WHERE (lower(artist), lower(title)) IN (SELECT * FROM unnest(%s::text[], %s::text[]))",
                         ([p[0] for p in pairs], [p[1] for p in pairs]), as_dict=True)
        return jsonify({"counts": {f"{r['a']}|{r['t']}": r['n'] for r in rows}})
    except Exception as e:
        current_app.logger.warning(f"Error reading play counts: {e}")
        return jsonify({"counts": {}, "error": str(e)[:120]})
