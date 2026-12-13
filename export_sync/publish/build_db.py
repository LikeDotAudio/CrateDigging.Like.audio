#!/usr/bin/env python3
"""
The published database for library.like.audio, built from export_sync/publish/out/data/*.json (run after build_snapshot.py).

  export_sync/publish/out/data/library.db        SQLite — published on the site (⬇ Database in the menu)
  export_sync/publish/db/library-pg-NNN.sql.gz   the same tables for PostgreSQL (cPanel), in chunks under 30 MB,
                                     kept at home until the hosted PostgreSQL is set up (docs/publish-plan.md §8)

Tables: songs (with local_path, drive_id, drive_url), albums, artists, shelves, records, charts, chart_entries, awards;
songs_fts (full-text search, SQLite only). No audio, no lyrics, no history, no credentials.
"""
import gzip
import json
import re
import math
import os
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "out", "data")
PGDIR = os.path.join(HERE, "db")

SCHEMA = [
    ("songs", ["id INTEGER PRIMARY KEY", "title TEXT", "artist TEXT", "album TEXT", "category TEXT", "format TEXT", "location TEXT",
               "local_path TEXT", "drive_path TEXT", "drive_id TEXT", "drive_url TEXT", "size_mb REAL", "added TEXT",
               "has_lyrics INTEGER", "awards TEXT", "vinyl TEXT"]),
    ("albums", ["id INTEGER PRIMARY KEY", "artist TEXT", "album TEXT", "songs INTEGER", "local_songs INTEGER", "drive_songs INTEGER", "vinyl TEXT", "added TEXT"]),
    ("artists", ["id INTEGER PRIMARY KEY", "artist TEXT", "songs INTEGER", "albums INTEGER"]),
    ("shelves", ["shelf TEXT PRIMARY KEY", "location TEXT", "unit TEXT", "records INTEGER", "photo TEXT"]),
    ("records", ["id INTEGER PRIMARY KEY", "shelf TEXT", "position TEXT", "artist TEXT", "title TEXT", "label TEXT", "catalog_number TEXT", "spine_text TEXT", "confidence TEXT"]),
    ("charts", ["id TEXT PRIMARY KEY", "source TEXT", "region TEXT", "region_code TEXT", "continent TEXT", "name TEXT", "chart_date TEXT", "fetched_at REAL", "entry_count INTEGER"]),
    ("chart_entries", ["chart_id TEXT", "rank INTEGER", "title TEXT", "artist TEXT", "url TEXT", "youtube_video_id TEXT", "local_path TEXT", "drive_id TEXT", "in_library INTEGER",
                       "album TEXT", "artwork TEXT", "extra TEXT", "skey TEXT"]),
    ("playlists", ["id TEXT PRIMARY KEY", "kind TEXT", "title TEXT", "url TEXT", "privacy TEXT", "tracks INTEGER", "on_youtube INTEGER", "updated TEXT"]),
    ("playlist_tracks", ["playlist_id TEXT", "position INTEGER", "video_id TEXT", "title TEXT", "artist TEXT", "in_library INTEGER", "local_path TEXT", "drive_id TEXT"]),
    ("awards", ["id INTEGER PRIMARY KEY", "award TEXT", "category TEXT", "year INTEGER", "kind TEXT", "title TEXT", "artist TEXT", "local_path TEXT", "drive_id TEXT", "in_library INTEGER", "result TEXT", "family TEXT"]),
]
LOC = {0: "", 1: "this computer", 2: "Google Drive", 3: "both"}
# hosted database only (too big for the downloadable library.db): every radio play, kept current by the host cron
RADIO = ("radio_plays", ["play_key VARCHAR(40) PRIMARY KEY", "station TEXT", "show_name TEXT", "play_date TEXT", "hour_played TEXT", "title TEXT",
                         "artist TEXT", "album TEXT", "is_cancon INTEGER", "broadcast_epoch DOUBLE", "in_library INTEGER", "local_path TEXT", "drive_id TEXT",
                         "added DOUBLE"])   # added: when the host cron saved it (NULL = from home) — home pulls the new ones by it

# every song heard on the radio and how many times (storage/radio_counts.py); outlives the 4-week prune of radio_plays
# the genre of every radio song (process/song_genre.py) — the Radio Weaver's genre filters on the site
RADIO_GENRES = ("radio_genres", ["song_key VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin PRIMARY KEY", "genre VARCHAR(32)"])

RADIO_COUNTS = ("radio_song_counts", ["song_key VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin PRIMARY KEY", "artist TEXT", "title TEXT", "plays BIGINT"])


def radio_count_rows():
    from storage.db_pg import query_all
    # keys compare byte for byte on the site (utf8mb4_bin: "Mélissa" ≠ "Melissa"); keys cut at 255 characters merge
    out = {}
    for r in query_all("SELECT song_key, artist, title, plays FROM cratedigging.radio_song_counts", as_dict=True):
        k = r["song_key"][:255]
        if k in out:
            out[k][3] += int(r["plays"])
        else:
            out[k] = [k, r["artist"], r["title"], int(r["plays"])]
    return [tuple(v) for v in out.values()]


def playlist_rows(songs):
    """Your YouTube playlists, the crates pushed to YouTube and 👍 Liked Music — names, links, tracks (read-only copy;
    the syncing itself stays on the home computer)."""
    import sqlite3 as _sq
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    lib = {}
    for r in songs:
        lib.setdefault(((r[1] or "").lower(), (r[2] or "").lower()), (r[7], r[9]))
    dbs = os.path.join(os.path.dirname(os.path.dirname(HERE)), "data", "databases")
    pls, tracks, names = {}, [], {}
    def add(pid, kind, title, url, privacy, n, on_yt, updated):
        pls[pid] = (pid, kind, title, url, privacy, n, on_yt, updated)
    def track(pid, pos, vid, title, artist):
        hit = lib.get(((title or "").lower(), (artist or "").lower()))
        tracks.append((pid, pos, vid or None, title or None, artist or None, 1 if hit else 0, (hit or (None, None))[0] or None, (hit or (None, None))[1] or None))
    try:                                                   # the account's playlists (YouTube / YouTube Music) + their tracks
        from storage.db_pg import query_all
        music = set()                                      # the crates the app made (your own YouTube lists stay private)
        for p in query_all("SELECT id, title, url, total_items, is_crate_derived, updated_at FROM cratedigging.online_playlists"):
            if not p["is_crate_derived"]:                  # only what the app created or tracks — never your own lists
                continue
            music.add(str(p["id"]))
            add(str(p["id"]), "crate" if p["is_crate_derived"] else "account", p["title"], p["url"], None, p["total_items"], 1, str(p["updated_at"] or "")[:19])
        for i, t in enumerate(query_all("SELECT playlist_id, video_id, title, uploader FROM cratedigging.online_playlist_tracks ORDER BY playlist_id, id")):
            if str(t["playlist_id"]) not in music:
                continue
            names.setdefault(t["video_id"], (t["title"], t["uploader"]))
            track(str(t["playlist_id"]), i, t["video_id"], t["title"], t["uploader"])
    except Exception as e:
        print(f"⚠ account playlists not exported: {e}")
    try:                                                   # crates pushed to YouTube: counts, privacy, the stored snapshot
        c = _sq.connect(os.path.join(dbs, "crates.db"))
        for vid, a, t in c.execute("SELECT video_id, artist, title FROM playlist_songs"):
            names[vid] = (t, a)
        have = {x[3].split("list=")[-1] for x in pls.values() if x[3] and "list=" in x[3]}
        done = set()
        for crate, pid, url, cnt, uniq, priv, at in c.execute("SELECT p.crate, p.playlist_id, p.url, s.count, s.unique_count, s.privacy, s.checked_at "
                                                                "FROM pushed p LEFT JOIN site_counts s USING (playlist_id)"):
            if not pid:
                continue
            key = next((k for k, v in pls.items() if v[3] and v[3].endswith("list=" + pid)), pid)
            add(key, "crate", crate, url or f"https://music.youtube.com/playlist?list={pid}", priv, uniq or cnt, 1,
                time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else None)
            if pid in have and key != pid:
                tracks[:] = [x for x in tracks if x[0] != key]    # the stored site snapshot is newer
            if key in done:
                continue
            done.add(key)
            for pos, vid in c.execute("SELECT position, video_id FROM site_items WHERE playlist_id = ? ORDER BY position", (pid,)):
                t, a = names.get(vid, (None, None))
                track(key, pos, vid, t, a)
    except Exception as e:
        print(f"⚠ crate playlists not exported: {e}")
    try:                                                   # 👍 Thumbs-up → Liked Music
        c = _sq.connect(os.path.join(dbs, "likes.db"))
        rows = c.execute("SELECT artist, title, video_id, status FROM liked ORDER BY at DESC").fetchall()
        add("thumbs-up", "likes", "👍 Thumbs Up → Liked Music", "https://music.youtube.com/playlist?list=LM", "PRIVATE", len(rows), 1, None)
        for i, (a, t, vid, st) in enumerate(rows):
            track("thumbs-up", i, vid, t, a)
    except Exception as e:
        print(f"⚠ liked songs not exported: {e}")
    for pid in list(pls):                                  # the real track count we hold
        n = sum(1 for x in tracks if x[0] == pid)
        if n:
            pls[pid] = pls[pid][:5] + (max(n, pls[pid][5] or 0),) + pls[pid][6:]
    return list(pls.values()), tracks


APP_ROWS = ("app_rows", ["rid VARCHAR(40) PRIMARY KEY", "json MEDIUMTEXT", "hay MEDIUMTEXT"])
APP_VIEW = ("app_view", ["view VARCHAR(24)", "pos INTEGER", "rid VARCHAR(40)", "category VARCHAR(64)", "status VARCHAR(64)",
                         "artist_k VARCHAR(120)", "album_k VARCHAR(160)", "added VARCHAR(16)"])


def _key_of(s):
    """Same as key_of() in gateway/app.php: lower case, letters and digits, no leading 'the'."""
    s = re.sub(r"^the\s+", "", str(s or "").strip().lower())
    return re.sub(r"[^a-z0-9]+", "", s)


def app_rows():
    """The app's own library rows (export_sync/publish/build_app.py) → app_rows + app_view for _api/app.php."""
    p = os.path.join(HERE, "work", "app_rows.json.gz")
    if not os.path.exists(p):
        return None
    d = json.load(gzip.open(p, "rt", encoding="utf-8"))
    rows = []
    for rid, js in d["rows"].items():
        it = json.loads(js)
        hay = " ".join(str(it.get(k) or "") for k in ("Song Title", "Artist", "Album", "GDrive Path", "HDD Path", "Title", "Subtitle",
                                                          "Authors", "Narrators", "Series")).lower()
        rows.append((rid, js, hay))
    views = [(v, pos, rid, (cat or "")[:64] or None, (st or "")[:64] or None, _key_of(a)[:120], _key_of(al)[:160], added or None)
             for v, pos, rid, cat, st, a, al, added in d["views"]]
    return rows, views


HISTORY_STATE = os.path.expanduser("~/.config/cratedigging/history-uploaded.json")


def build_history(songs, chunk_bytes=4_000_000):
    """Chart history (every past week: Billboard Hot 100, CBC Top 20) → chart_archive + chart_archive_entries on the
    hosted database. Past weeks never change, so these tables are never dropped: only weeks the host does not have yet
    are written (INSERT IGNORE), as library-my-h###.sql.gz after the main chunks. db_sync marks them as uploaded."""
    import sqlite3 as _sq
    done = set(json.load(open(HISTORY_STATE))) if os.path.exists(HISTORY_STATE) else set()
    c = _sq.connect(os.path.join(os.path.dirname(os.path.dirname(HERE)), "data", "databases", "charts.db"))
    c.row_factory = _sq.Row
    hist = [dict(r) for r in c.execute("SELECT * FROM charts") if re.search(r":\d{4}-\d{2}-\d{2}$", r["chart_id"]) or re.match(r"cbc:top20:\d+$", r["chart_id"])]
    new = [h for h in hist if h["chart_id"] not in done]
    for f in os.listdir(PGDIR):
        if f.startswith("library-my-h"):
            os.remove(os.path.join(PGDIR, f))
    pend = os.path.join(PGDIR, "history-pending.json")
    if not new:
        if os.path.exists(pend):
            os.remove(pend)
        return 0, len(hist)
    lib = {}
    for r in songs:
        lib.setdefault(((r[1] or "").lower(), (r[2] or "").lower()), r[7])
    parts, cur, size = [], [], 0
    def emit(sql):
        nonlocal cur, size
        cur.append(sql + ";" + SEP); size += len(sql)
        if size >= chunk_bytes:
            parts.append(cur); cur, size = [], 0
    emit("SET NAMES utf8mb4")
    emit("CREATE TABLE IF NOT EXISTS `chart_archive` (`id` VARCHAR(191) PRIMARY KEY, `source` TEXT, `region` TEXT, `region_code` TEXT, "
         "`continent` TEXT, `name` TEXT, `chart_date` TEXT, `fetched_at` DOUBLE, `entry_count` INTEGER) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    emit("CREATE TABLE IF NOT EXISTS `chart_archive_entries` (`chart_id` VARCHAR(100), `rank` INTEGER, `title` TEXT, `artist` TEXT, `album` TEXT, "
         "`url` TEXT, `artwork` TEXT, `extra` TEXT, `in_library` INTEGER, `local_path` TEXT, `skey` VARCHAR(255), PRIMARY KEY (`chart_id`, `rank`)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    emit("ALTER TABLE `chart_archive_entries` ADD COLUMN IF NOT EXISTS `skey` VARCHAR(255)")
    emit("ALTER TABLE `chart_archive_entries` ADD INDEX IF NOT EXISTS `cae_skey` (`skey`(120))")
    for i in range(0, len(new), 200):
        b = new[i:i + 200]
        emit("INSERT IGNORE INTO `chart_archive` VALUES\n" + ",\n".join("(" + ",".join(my_literal(h[k]) for k in (
            "chart_id", "source", "region", "region_code", "continent", "name", "chart_date", "fetched_at", "entry_count")) + ")" for h in b))
    ids = [h["chart_id"] for h in new]
    for i in range(0, len(ids), 40):
        q = ",".join("?" * len(ids[i:i + 40]))
        rows = c.execute(f"SELECT chart_id, rank, title, artist, album, url, artwork, extra FROM chart_entries WHERE chart_id IN ({q})", ids[i:i + 40]).fetchall()
        for j in range(0, len(rows), 400):
            vals = []
            for e in rows[j:j + 400]:
                hit = lib.get(((e["title"] or "").lower(), (e["artist"] or "").lower()))
                vals.append("(" + ",".join(my_literal(v) for v in (e["chart_id"], e["rank"], e["title"], e["artist"], e["album"], e["url"], e["artwork"],
                                                                   e["extra"], 1 if hit else 0, hit or None, chart_song_key(e["artist"], e["title"]))) + ")")
            emit("INSERT INTO `chart_archive_entries` (chart_id, `rank`, title, artist, album, url, artwork, extra, in_library, local_path, skey) VALUES\n"
                 + ",\n".join(vals) + "\nON DUPLICATE KEY UPDATE skey = VALUES(skey)")
    if cur:
        parts.append(cur)
    for n, part in enumerate(parts, 1):
        with gzip.open(os.path.join(PGDIR, f"library-my-h{n:03d}.sql.gz"), "wt", encoding="utf-8") as fh:
            fh.write("".join(part))
    json.dump(ids, open(pend, "w"))
    return len(new), len(hist)


def build_listens(chunk_bytes=4_000_000):
    """▶ plays and ⏭ skips → the live site (listen_events, listen_counts). Never dropped: events are added once
    (home_id), the per-song totals are set to home's (home is the truth; events also arrive live between publishes)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from storage.db_pg import query_all
    for f in os.listdir(PGDIR):
        if f.startswith("library-my-l"):
            os.remove(os.path.join(PGDIR, f))
    try:
        from visualize.player.player_api import ensure_listen_tables
        ensure_listen_tables()
        plays = query_all("SELECT id, artist, title, played_at FROM cratedigging.play_history ORDER BY id")
        skips = query_all("SELECT id, artist, title, skipped_at, position, duration FROM cratedigging.skip_history ORDER BY id")
        pc = query_all("SELECT artist, title, play_count, last_played_at FROM cratedigging.play_counts")
        sc = query_all("SELECT artist, title, skip_count, last_skipped_at FROM cratedigging.skip_counts")
    except Exception as e:
        print(f"⚠ plays / skips not exported: {e}")
        return 0, 0
    counts = {}
    k = lambda a, t: (str(a or "").strip().lower() + "|" + str(t or "").strip().lower())[:191]
    for r in pc:
        x = counts.setdefault(k(r["artist"], r["title"]), [r["artist"], r["title"], 0, 0, None, None])
        x[2] += int(r["play_count"] or 0); x[4] = str(r["last_played_at"] or "") or None
    for r in sc:
        x = counts.setdefault(k(r["artist"], r["title"]), [r["artist"], r["title"], 0, 0, None, None])
        x[3] += int(r["skip_count"] or 0); x[5] = str(r["last_skipped_at"] or "") or None
    parts, cur, size = [], [], 0
    def emit(sql):
        nonlocal cur, size
        cur.append(sql + ";" + SEP); size += len(sql)
        if size >= chunk_bytes:
            parts.append(cur); cur, size = [], 0
    emit("SET NAMES utf8mb4")
    emit("CREATE TABLE IF NOT EXISTS listen_events (home_id VARCHAR(40) PRIMARY KEY, kind VARCHAR(8) NOT NULL, artist TEXT, title TEXT, "
         "at VARCHAR(40), position DOUBLE NULL, duration DOUBLE NULL, KEY le_kind (kind)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    emit("CREATE TABLE IF NOT EXISTS listen_counts (song_key VARCHAR(191) PRIMARY KEY, artist TEXT, title TEXT, plays INT NOT NULL DEFAULT 0, "
         "skips INT NOT NULL DEFAULT 0, last_played VARCHAR(40) NULL, last_skipped VARCHAR(40) NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    ev = [(f"p{r['id']}", "play", r["artist"], r["title"], r["played_at"].isoformat() if r["played_at"] else None, None, None) for r in plays] + \
         [(f"s{r['id']}", "skip", r["artist"], r["title"], r["skipped_at"].isoformat() if r["skipped_at"] else None, r["position"], r["duration"]) for r in skips]
    for i in range(0, len(ev), 400):
        emit("INSERT IGNORE INTO listen_events (home_id, kind, artist, title, at, position, duration) VALUES\n"
             + ",\n".join("(" + ",".join(my_literal(v) for v in e) + ")" for e in ev[i:i + 400]))
    rows = [(key, *v) for key, v in counts.items()]
    for i in range(0, len(rows), 400):
        emit("REPLACE INTO listen_counts (song_key, artist, title, plays, skips, last_played, last_skipped) VALUES\n"
             + ",\n".join("(" + ",".join(my_literal(v) for v in r) + ")" for r in rows[i:i + 400]))
    if cur:
        parts.append(cur)
    for n, part in enumerate(parts, 1):
        with gzip.open(os.path.join(PGDIR, f"library-my-l{n:03d}.sql.gz"), "wt", encoding="utf-8") as fh:
            fh.write("".join(part))
    return len(ev), len(rows)


def radio_rows(songs):
    """Every radio play from PostgreSQL cratedigging.cbc_playlogs, matched to the library by artist + title."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from storage.db_pg import get_db_cursor
    from ingest.radio.radio_fetch import play_key, norm_hour, clean_text, is_noise, RepeatFilter
    try:                                                   # first the plays the site collected since the last pull: the
        from storage import radio_pull                     # reload replaces the site's table with this copy
        r = radio_pull.pull()
        print(f"· radio: pulled {r['read']} plays from the site ({r['new']} new)" if r else "· radio: site not reachable for the pull")
    except Exception as e:
        print(f"· radio pull: {e}")
    lib = {}
    for r in songs:
        lib.setdefault(((r[1] or "").lower(), (r[2] or "").lower()), (r[7], r[9]))
    out, seen, rep = [], set(), RepeatFilter()
    with get_db_cursor() as cur:
        cur.execute("SELECT station, show_name, play_date, hour_played, song_title, artist, album, is_cancon, broadcast_epoch "
                    "FROM cratedigging.cbc_playlogs ORDER BY play_date, broadcast_epoch NULLS LAST")
        for st, show, day, hour, title, artist, album, cancon, epoch in cur.fetchall():
            title, artist, album = clean_text(title), clean_text(artist), clean_text(album)
            if is_noise(title, artist, show):
                continue                                   # ads and station IDs are not songs
            k = play_key(show, day, hour, title, artist, epoch)
            hour = norm_hour(hour, epoch) or hour
            if k in seen or not rep.keep(show, day, artist, title, hour, epoch):   # one play read twice a minute off
                continue
            seen.add(k)
            hit = lib.get(((title or "").lower(), (artist or "").lower()))
            out.append((k, st or "CBC", show, str(day) if day else None, hour, title, artist, album or None,
                        None if cancon is None else int(bool(cancon)), float(epoch) if epoch else None,
                        1 if hit else 0, (hit or (None, None))[0] or None, (hit or (None, None))[1] or None, None))
    return out


def radio_genre_rows(radio):
    """song_key (lower artist|lower title, like the PHP side) → genre, with the formats of the stations that played it."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from process.song_genre import genre
    from ingest.radio.radio_fetch import STATIONS
    styles = {}
    for r in radio:
        st = (STATIONS.get(r[2]) or {}).get("style")
        if st:
            d = styles.setdefault((r[6] or "", r[5] or ""), {})
            d[st] = d.get(st, 0) + 1
    out, seen = [], set()
    for r in radio:
        a, t = r[6] or "", r[5] or ""
        k = f"{a.strip().lower()}|{t.strip().lower()}"[:255]
        if k in seen or k == "|":
            continue
        seen.add(k)
        out.append((k, genre(a, t, styles.get((a, t)))))
    return out


def chart_song_key(artist, title):
    """The same recording on different charts (process/song_keys.py) — stored so the site's chart Venn needs no rules of its own."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from process.song_keys import chart_song_key as k
    return k(artist, title)


def rows():
    S = json.load(open(os.path.join(DATA, "songs.json"), encoding="utf-8"))
    C = json.load(open(os.path.join(DATA, "charts.json"), encoding="utf-8"))
    A = json.load(open(os.path.join(DATA, "awards.json"), encoding="utf-8"))
    R = json.load(open(os.path.join(DATA, "records.json"), encoding="utf-8"))
    out = {k: [] for k, _ in SCHEMA}
    albums, artists = {}, {}
    for i, r in enumerate(S["rows"], 1):
        artist, album = S["artists"][r[1]], S["albums"][r[2]]
        did = r[8] or None
        out["songs"].append((i, r[0], artist, album, S["categories"][r[3]], S["formats"][r[4]], LOC.get(r[5], ""), r[6] or None, r[7] or None, did,
                             f"https://drive.google.com/file/d/{did}/view" if did else None, r[9], r[10] or None, r[11],
                             "; ".join(r[12]) if r[12] else None, r[13] or None))
        if album:
            a = albums.setdefault((artist, album), [0, 0, 0, None, ""])
            a[0] += 1; a[1] += 1 if r[5] & 1 else 0; a[2] += 1 if r[5] & 2 else 0
            a[3] = a[3] or (r[13] or None); a[4] = max(a[4], r[10] or "")
        x = artists.setdefault(artist, [0, set()])
        x[0] += 1
        if album:
            x[1].add(album)
    out["albums"] = [(i, a, al, v[0], v[1], v[2], v[3], v[4] or None) for i, ((a, al), v) in enumerate(sorted(albums.items()), 1)]
    out["artists"] = [(i, a, v[0], len(v[1])) for i, (a, v) in enumerate(sorted(artists.items()), 1)]
    out["shelves"] = [(s["shelf"], s.get("where"), s.get("unit"), s.get("count"), s.get("photo")) for s in R["shelves"]]
    out["records"] = [(i, *r) for i, r in enumerate(R["records"], 1)]
    for c in C["charts"]:
        out["charts"].append((c["id"], c["source"], c["region"], c.get("region_code"), c["continent"], c["name"], c["date"], c.get("fetched_at"), len(c["entries"])))
        out["chart_entries"] += [(c["id"], *e[:5], e[5] or None, e[6] or None, e[7], (e[8] if len(e) > 8 else "") or None,
                                  (e[9] if len(e) > 9 else "") or None, (e[10] if len(e) > 10 else "{}"), chart_song_key(e[2], e[1]))
                                 for e in c["entries"]]
    out["playlists"], out["playlist_tracks"] = playlist_rows(out["songs"])
    fam = A["families"]
    out["awards"] = [(i, fam[w[0]][0], w[1], w[2], w[3], w[4] or None, w[5] or None, w[6] or None, w[7] or None, w[8], (w[9] if len(w) > 9 else "won"), w[0]) for i, w in enumerate(A["wins"], 1)]
    return out


def build_sqlite(data):
    path = os.path.join(DATA, "library.db")
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    c = sqlite3.connect(tmp)
    c.execute("PRAGMA page_size = 4096")
    for name, cols in SCHEMA:
        c.execute(f"CREATE TABLE {name} ({', '.join(cols)})")
        c.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(cols))})", data[name])
    c.executescript("""
        CREATE INDEX songs_artist ON songs(artist); CREATE INDEX songs_album ON songs(album);
        CREATE INDEX entries_chart ON chart_entries(chart_id, rank); CREATE INDEX awards_award ON awards(award, year);
        CREATE INDEX records_shelf ON records(shelf, position);
        CREATE VIRTUAL TABLE songs_fts USING fts5(title, artist, album, content='songs', content_rowid='id');
        INSERT INTO songs_fts(rowid, title, artist, album) SELECT id, title, artist, album FROM songs;
        CREATE TABLE about (key TEXT PRIMARY KEY, value TEXT);
    """)
    c.executemany("INSERT INTO about VALUES (?, ?)", [("site", "https://library.like.audio"), ("built", time.strftime("%Y-%m-%d %H:%M")),
                  ("drive_url", "https://drive.google.com/file/d/<drive_id>/view"), ("open_at_home", "http://localhost:33333/#/play?path=<local_path>")])
    c.commit()
    c.execute("VACUUM")
    c.close()
    os.replace(tmp, path)
    return path


def pg_literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def build_pg(data, chunk_bytes=28_000_000):
    """PostgreSQL SQL (schema library), gzip chunks < 30 MB each (the host's upload limit is 32 MB)."""
    os.makedirs(PGDIR, exist_ok=True)
    for f in os.listdir(PGDIR):
        if f.startswith("library-pg-"):
            os.remove(os.path.join(PGDIR, f))
    parts, cur, size = [], [], 0
    def emit(line):
        nonlocal cur, size
        cur.append(line); size += len(line)
        if size >= chunk_bytes:
            parts.append(cur); cur, size = [], 0
    emit("CREATE SCHEMA IF NOT EXISTS library;\n")
    for name, cols in SCHEMA:
        pgcols = [c.replace("INTEGER PRIMARY KEY", "INTEGER PRIMARY KEY").replace(" REAL", " DOUBLE PRECISION") for c in cols]
        emit(f"DROP TABLE IF EXISTS library.{name};\nCREATE TABLE library.{name} ({', '.join(pgcols)});\n")
    for name, cols in SCHEMA:
        rs = data[name]
        for i in range(0, len(rs), 500):
            vals = ",\n".join("(" + ",".join(pg_literal(v) for v in r) + ")" for r in rs[i:i + 500])
            emit(f"INSERT INTO library.{name} VALUES\n{vals};\n")
    emit("CREATE INDEX ON library.songs(artist); CREATE INDEX ON library.songs(album); CREATE INDEX ON library.chart_entries(chart_id, rank);\n")
    if cur:
        parts.append(cur)
    names = []
    for n, p in enumerate(parts, 1):
        fn = os.path.join(PGDIR, f"library-pg-{n:03d}.sql.gz")
        with gzip.open(fn, "wt", encoding="utf-8") as fh:
            fh.write("".join(p))
        names.append(fn)
    return names


def my_literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v) if math.isfinite(v) else "NULL"           # NaN / inf are not SQL
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''").replace(SEP.strip(), "/* ; */") + "'"


SEP = "\n/*;;*/\n"                                              # statement separator: the importer runs (and checks) each one


def build_mysql(data, chunk_bytes=4_000_000, schema=None):
    schema = schema or SCHEMA
    """MySQL / MariaDB SQL (the hosted cPanel database), small chunks: each loads within the host's 30 s limit."""
    os.makedirs(PGDIR, exist_ok=True)
    for f in os.listdir(PGDIR):
        if f.startswith("library-my-"):
            os.remove(os.path.join(PGDIR, f))
    def coltype(c):
        name, rest = c.split(" ", 1)
        rest = rest.replace("TEXT PRIMARY KEY", "VARCHAR(191) PRIMARY KEY").replace("REAL", "DOUBLE")
        return f"`{name}` {rest}"
    parts, cur, size = [], [], 0
    def emit(sql):
        nonlocal cur, size
        stmts = [x.strip() for x in re.split(r";\n(?=(?:INSERT|DROP|CREATE|ALTER|REPLACE|SET|RENAME) )", sql.strip()) if x.strip()] \
            if not sql.startswith("INSERT") else [sql.strip()]
        sql = "".join(x.rstrip(";") + ";" + SEP for x in stmts)
        cur.append(sql); size += len(sql)
        if size >= chunk_bytes:
            parts.append(cur); cur, size = [], 0
    emit("SET NAMES utf8mb4;\n")
    # load into <table>__new while the live tables keep answering (and the host cron keeps writing); swap at the end
    for name, cols in schema:
        emit(f"DROP TABLE IF EXISTS `{name}__new`;\nCREATE TABLE `{name}__new` ({', '.join(coltype(c) for c in cols)}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;\n")
    for name, cols in schema:
        rs = data[name]
        for i in range(0, len(rs), 400):
            emit(f"INSERT INTO `{name}__new` VALUES\n" + ",\n".join("(" + ",".join(my_literal(v) for v in r) + ")" for r in rs[i:i + 400]) + ";\n")
    emit("ALTER TABLE playlist_tracks__new ADD INDEX pl_tracks (playlist_id(64), position);\n")
    emit("ALTER TABLE chart_entries__new ADD INDEX entries_skey (skey(120));\nALTER TABLE awards__new ADD INDEX awards_family (family(64), year);\n")
    if "app_view" in data:
        emit("ALTER TABLE app_view__new ADD INDEX av_view (view, pos), ADD INDEX av_artist (view, artist_k), ADD INDEX av_album (view, album_k), ADD INDEX av_cat (view, category);\n")
    emit("ALTER TABLE songs__new ADD INDEX songs_artist (artist(100)), ADD INDEX songs_album (album(100)), ADD FULLTEXT songs_ft (title, artist, album);\n"
         "ALTER TABLE chart_entries__new ADD INDEX entries_chart (chart_id(64), `rank`);\nALTER TABLE awards__new ADD INDEX awards_award (award(64), year);\n"
         "ALTER TABLE records__new ADD INDEX records_shelf (shelf(32));\n"
         + ("ALTER TABLE radio_plays__new ADD INDEX radio_show_day (show_name(64), play_date(10)), ADD INDEX radio_day (play_date(10)), ADD INDEX radio_added (added);\n"
            if "radio_plays" in data else ""))
    # the swap: one atomic RENAME (a table that does not exist yet gets an empty stand-in first)
    emit("".join(f"CREATE TABLE IF NOT EXISTS `{n}` LIKE `{n}__new`;\nDROP TABLE IF EXISTS `{n}__old`;\n" for n, _ in schema)
         + "RENAME TABLE " + ", ".join(f"`{n}` TO `{n}__old`, `{n}__new` TO `{n}`" for n, _ in schema) + ";\n"
         + "".join(f"DROP TABLE IF EXISTS `{n}__old`;\n" for n, _ in schema) +
         "CREATE TABLE IF NOT EXISTS about (`key` VARCHAR(64) PRIMARY KEY, value TEXT) DEFAULT CHARSET=utf8mb4;\n"
         f"REPLACE INTO about VALUES ('site', 'https://library.like.audio'), ('built', '{time.strftime('%Y-%m-%d %H:%M')}');\n")
    if cur:
        parts.append(cur)
    names = []
    for n, p in enumerate(parts, 1):
        fn = os.path.join(PGDIR, f"library-my-{n:03d}.sql.gz")
        with gzip.open(fn, "wt", encoding="utf-8") as fh:
            fh.write("".join(p))
        names.append(fn)
    return names


def main():
    t0 = time.time()
    data = rows()
    db = build_sqlite(data)
    pg = build_pg(data)
    try:
        radio = radio_rows(data["songs"])
    except Exception as e:                               # PostgreSQL not reachable: the hosted radio table is left out
        print(f"⚠ radio plays not exported: {e}")
        radio = None
    extra, schema = {}, list(SCHEMA)
    if radio:
        extra["radio_plays"] = radio; schema.append(RADIO)
        try:
            extra["radio_genres"] = radio_genre_rows(radio); schema.append(RADIO_GENRES)
            print(f"  radio genres: {len(extra['radio_genres']):,} songs (hosted database only)")
        except Exception as e:
            print(f"⚠ radio genres not exported: {e}")
        try:
            extra["radio_song_counts"] = radio_count_rows(); schema.append(RADIO_COUNTS)
            print(f"  radio song counters: {len(extra['radio_song_counts']):,} songs (hosted database only)")
        except Exception as e:
            print(f"⚠ radio counters not exported: {e}")
    app = app_rows()
    if app:
        extra["app_rows"], extra["app_view"] = app; schema += [APP_ROWS, APP_VIEW]
        print(f"  app library rows: {len(app[0]):,} rows in {len(app[1]):,} view places (hosted database only)")
    my = build_mysql(dict(data, **extra), schema=schema)
    if radio:
        print(f"  radio plays: {len(radio):,} (hosted database only)")
    print(f"  MySQL / MariaDB (hosted): {len(my)} chunk(s) in export_sync/publish/db")
    le, lc = build_listens()
    print(f"  plays & skips: {le:,} events, {lc:,} songs with totals (the live site's listen tables)")
    hn, ht = build_history(data["songs"])
    print(f"  chart history: {hn:,} new of {ht:,} past charts to append (already on the host: {ht - hn:,})")
    counts = ", ".join(f"{k} {len(v):,}" for k, v in data.items())
    meta_p = os.path.join(DATA, "meta.json")
    meta = json.load(open(meta_p))
    meta["database"] = {"file": "data/library.db", "mb": round(os.path.getsize(db) / 1e6, 1), "tables": {k: len(v) for k, v in data.items()}}
    json.dump(meta, open(meta_p, "w"))
    print(f"✓ library.db {os.path.getsize(db) / 1e6:.1f} MB ({counts}) · PostgreSQL: {len(pg)} chunk(s) in export_sync/publish/db · {time.time() - t0:.1f} s")


if __name__ == "__main__":
    main()
