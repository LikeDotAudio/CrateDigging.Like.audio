"""
Show & Chart crates — playlists built from the library's own data, then (optionally) submitted to YouTube.

  CRATE.Show.<show>     every song a radio show played, most-played first
                        (Mornings, Drive, Nightstream, After Dark, CBC Music Top 20 … plus whole stations:
                         CRATE.Show.CBC Music, CRATE.Show.CBC Radio 3, CRATE.Show.Indie88)
  APK <year>            every song on the Billboard Hot 100 that year, best position first, then weeks on the chart

Building is local only (no YouTube): /home/anthony/Music/CRATES/{Show,Chart}/<name>.json + .m3u (same shape as genre crates).
Submitting goes through the Download Cart's gentle YouTube gate (one request at a time, spaced, hourly cap; pauses on a
rate limit) and reuses the playlist on later submits, so it never makes duplicates.
"""
import glob
import json
import os
import re
import sqlite3
import threading
import time

from flask import Blueprint, jsonify, request

import config

bp = Blueprint("crate_builder", __name__)
CRATES_DIR = "/home/anthony/Music/CRATES"
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "crates.db")
CHARTS_DB = os.path.join(config.PROJECT_ROOT, "data", "databases", "charts.db")
STATIONS = {"CBC": "CBC Music", "CBC_R3": "CBC Radio 3", "INDIE88": "Indie88"}
_status = {"building": False, "build_step": "", "pushing": False, "queue": [], "current": "", "current_crate": "",
           "found": 0, "target": 0, "searched": 0, "waiting": "", "next_request_at": 0, "done": [], "errors": [], "log": []}
# Playlist submits have their own pace: searches and playlist edits are light web requests (not downloads),
# so 4–8 s apart and ≤300/hour; they still stop when YouTube rate-limits (shared pause with the Download Cart).
PL_GAP = (1, 2)              # light requests: ~1–2 s apart, up to 3 searches side by side
PL_HOURLY = 1500
SEARCH_THREADS = 3
_pl_gate = {"next_at": 0.0, "recent": []}
_pl_lock = threading.Lock()


def _db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS pushed (crate TEXT PRIMARY KEY, playlist_id TEXT, url TEXT,
                 video_ids TEXT, pushed_count INTEGER, updated_at REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS site_counts (playlist_id TEXT PRIMARY KEY, count INTEGER, checked_at REAL, privacy TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS site_items (playlist_id TEXT, video_id TEXT, position INTEGER,
                 PRIMARY KEY (playlist_id, video_id))""")
    # noted locally: this song of this crate is in the playlist as this video (no search needed next time)
    c.execute("""CREATE TABLE IF NOT EXISTS playlist_songs (crate TEXT, song_key TEXT, artist TEXT, title TEXT,
                 video_id TEXT, playlist_id TEXT, noted_at REAL, PRIMARY KEY (crate, song_key))""")
    try:
        c.execute("ALTER TABLE site_counts ADD COLUMN unique_count INTEGER")   # different songs (count can include repeats)
    except sqlite3.OperationalError:
        pass
    return c


def _log(msg):
    _status["log"] = (_status["log"] + [f"{time.strftime('%H:%M:%S')} {msg}"])[-80:]


def _safe(n):
    return re.sub(r'[\\/:*?"<>|]+', "-", n).strip()


def _step(msg):
    _status["build_step"] = msg


NAMES_FILE = os.path.join(config.PROJECT_ROOT, "data", "databases", "crate_names.json")
CHART_PREFIX = "APK "              # Billboard year crates are "APK 1985" on YouTube (were CRATE.Chart.1985); set in Playlist Sync


def chart_prefix():
    try:
        with open(NAMES_FILE) as fh:
            return json.load(fh).get("chart_prefix", CHART_PREFIX)
    except Exception:
        return CHART_PREFIX


# Station playlists are "APK <frequency> <city>" — "APK 107.1 Toronto". The dial position and city of each station
# (names like "Q107" or "Z100" round the frequency or leave it out); online-only stations keep their name.
STATION_DIAL = {
    "Indie88": ("88.1", "Toronto"),                     # CIND-FM: kept as a Show crate (its playlist predates stations)
    "Boom 97.3": ("97.3", "Toronto"), "Q107": ("107.1", "Toronto"), "CHUM 104.5": ("104.5", "Toronto"),
    "Rock 102": ("102.1", "Saskatoon"), "101.3 Giant FM": ("101.3", "Tillsonburg"), "X 92.9": ("92.9", "Calgary"),
    "Mix 97.1": ("97.1", "Belleville"), "The Fox 99.9": ("99.9", "Sarnia"), "CHOM 97.7": ("97.7", "Montreal"),
    "CFOX 99.3": ("99.3", "Vancouver"), "CJAY 92": ("92.1", "Calgary"), "97.7 HTZ-FM": ("97.7", "St. Catharines"),
    "Virgin Radio 99.9": ("99.9", "Toronto"), "Virgin Radio 94.5": ("94.5", "Vancouver"), "Move 103.5": ("103.5", "Vancouver"),
    "CKUA": ("94.9", "Edmonton"), "Magic 106.7": ("106.7", "Boston"), "Easy 93.1": ("93.1", "Miami"),
    "KOSI 101.1": ("101.1", "Denver"), "Q99.7": ("99.7", "Atlanta"), "95.5 KLOS": ("95.5", "Los Angeles"),
    "106.7 KROQ": ("106.7", "Los Angeles"), "101 WKQX": ("101.1", "Chicago"), "KISW 99.9": ("99.9", "Seattle"),
    "KEXP 90.3": ("90.3", "Seattle"), "Q104.3": ("104.3", "New York"), "93.3 WMMR": ("93.3", "Philadelphia"),
    "101 WRIF": ("101.1", "Detroit"), "106.7 Lite FM": ("106.7", "New York"), "KOST 103.5": ("103.5", "Los Angeles"),
    "B101 Philly": ("101.1", "Philadelphia"), "96.5 KOIT": ("96.5", "San Francisco"), "Z100": ("100.3", "New York"),
    "102.7 KIIS FM": ("102.7", "Los Angeles"), "106.1 Kiss FM": ("106.1", "Dallas"), "Channel 95.5": ("95.5", "Detroit"),
    "Q102": ("102.1", "Philadelphia"), "104.1 KRBE": ("104.1", "Houston"), "100.7 WZLX": ("100.7", "Boston"),
    "102.9 MGK": ("102.9", "Philadelphia"), "102.3 WBAB": ("102.3", "Long Island"), "102.5 KZOK": ("102.5", "Seattle"),
    "92 KQRS": ("92.5", "Minneapolis"), "98 Rock": ("97.9", "Baltimore"), "93XRT": ("93.1", "Chicago"),
    "89.3 The Current": ("89.3", "Minneapolis"), "KSHE 95": ("94.7", "St. Louis"),
}


def crate_title(kind, name, station=None):
    """The playlist's name: APK 1985 · APK 107.1 Toronto · APK CBC Mornings · CRATE.<kind>.<name> for the rest."""
    if kind == "Chart":
        return f"{chart_prefix()}{name}"
    if kind == "Station" or (kind == "Show" and name in STATION_DIAL):
        freq, city = STATION_DIAL.get(name, (None, None))
        return f"{chart_prefix()}{freq} {city}" if freq else f"{chart_prefix()}{name}"
    if kind == "Show" and (station or "CBC").startswith("CBC"):      # CBC Music's shows: APK CBC <show>
        return f"{chart_prefix()}{name}" if name.startswith("CBC") else f"{chart_prefix()}CBC {name}"
    return f"CRATE.{kind}.{name}"


def _chart_titles():
    """Every chart crate's current name (from its crate file), whatever prefix it was given."""
    out = set()
    for f in glob.glob(os.path.join(CRATES_DIR, "Chart", "*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                out.add(json.load(fh).get("crate_name"))
        except Exception:
            pass
    return out


def _is_chart(title):
    t = title or ""
    return t.startswith("CRATE.Chart.") or (t.startswith(chart_prefix()) and t[len(chart_prefix()):].isdigit()) or t in _chart_titles()


def _write_crate(kind, name, tracks, source, station=None):
    folder = os.path.join(CRATES_DIR, kind)
    os.makedirs(folder, exist_ok=True)
    title = crate_title(kind, name, station)
    data = {"crate_name": title, "kind": kind.lower(), "name": name, "station": station, "source": source, "track_count": len(tracks),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "tracks": tracks}
    base = os.path.join(folder, _safe(name))
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    with open(base + ".m3u", "w", encoding="utf-8") as fh:            # plays locally: only songs you have a file for
        fh.write(f"#EXTM3U\n#PLAYLIST:{title}\n")
        for t in tracks:
            if t.get("path"):
                fh.write(f"#EXTINF:-1,{t['artist']} - {t['title']}\n{t['path']}\n")
    return title


def _known_video_ids():
    """artist - title -> video id we already know (search cache), so submitting doesn't search again."""
    try:
        from storage.db_pg import query_all
        return {r["search_query"]: r["video_id"] for r in
                query_all("SELECT search_query, video_id FROM cratedigging.youtube_search_cache WHERE video_id IS NOT NULL", (), as_dict=True)}
    except Exception:
        return {}


def build_show_crates():
    from storage.db_pg import query_all
    known = _known_video_ids()
    built = []

    _step("reading radio playlogs…")

    def tracks_for(where, args):
        rows = query_all(f"""
            SELECT min(artist) artist, min(song_title) title, max(album) album, count(*) plays,
                   max(video_id) video_id, max(play_date)::text last_played, max(CASE WHEN download_status = 'Downloaded' THEN local_path END) path
            FROM cratedigging.cbc_playlogs WHERE {where}
            GROUP BY lower(artist), lower(song_title) ORDER BY plays DESC, min(play_date) ASC""", args, as_dict=True)
        for r in rows:
            r["video_id"] = r["video_id"] or known.get(f"{r['artist']} - {r['title']}".lower())
            if r["path"] and not os.path.exists(r["path"]):
                r["path"] = None
        return rows

    shows = query_all("SELECT show_name, station, count(*) n FROM cratedigging.cbc_playlogs GROUP BY show_name, station ORDER BY n DESC", (), as_dict=True)
    for s in shows:
        if not s["show_name"] or s["n"] < 20:
            continue
        name = s["show_name"]
        try:                                               # live stations (Q107, CHUM 104.5 …) are crates of their own kind
            from ingest.radio.radio_fetch import STATIONS as _LIVE
        except Exception:
            _LIVE = {}
        kind = "Station" if name in _LIVE and name != "Indie88" else "Show"   # Indie88 keeps its existing playlist
        _step(f"radio {kind.lower()}: {name}")
        t = tracks_for("show_name = %s AND station IS NOT DISTINCT FROM %s", (name, s["station"]))
        built.append((_write_crate(kind, name, t, f"radio playlogs — {kind.lower()} {name}", s["station"]), len(t)))
        _log(f"built {crate_title(kind, name, s['station'])}: {len(t):,} songs")
    for st, label in STATIONS.items():
        t = tracks_for("station = %s", (st,))
        if t:
            built.append((_write_crate("Show", label, t, f"radio playlogs — all of {label}", st), len(t)))
            _log(f"built {crate_title('Show', label, st)}: {len(t):,} songs")
    return built


def build_chart_crates():
    known = _known_video_ids()
    built = []
    with sqlite3.connect(CHARTS_DB, timeout=30) as c:
        years = [r[0] for r in c.execute("""SELECT DISTINCT substr(chart_date, 1, 4) FROM charts
                                             WHERE chart_id LIKE 'billboard:hot100:%' ORDER BY 1""")]
        for y in years:
            _step(f"Billboard Hot 100 {y}")
            rows = c.execute("""
                SELECT e.title, e.artist, MIN(e.rank) peak, COUNT(*) weeks, MIN(ch.chart_date) first
                FROM chart_entries e JOIN charts ch ON ch.chart_id = e.chart_id
                WHERE e.chart_id IN (SELECT chart_id FROM charts WHERE chart_id LIKE 'billboard:hot100:%' AND substr(chart_date, 1, 4) = ?)
                GROUP BY lower(e.title), lower(e.artist) ORDER BY peak ASC, weeks DESC, first ASC""", (y,)).fetchall()
            tracks = [{"artist": r[1], "title": r[0], "album": "", "peak": r[2], "weeks": r[3], "first_week": r[4],
                       "video_id": known.get(f"{r[1]} - {r[0]}".lower())} for r in rows]
            built.append((_write_crate("Chart", y, tracks, f"Billboard Hot 100 — every song that charted in {y}"), len(tracks)))
    _log(f"built {len(built)} {CHART_PREFIX}<year> chart crates")
    return built


def build_records_crate():
    """CRATE.RECORDS — the albums on your record shelves (one entry per identified record, in shelf order)."""
    from storage.db_pg import query_all
    known = _known_video_ids()
    rows = query_all("""SELECT DISTINCT ON (lower(artist), lower(title)) artist, title, label, catalog_number, shelf_id, position
                        FROM cratedigging.physical_records
                        WHERE coalesce(artist, '') <> '' AND coalesce(title, '') <> ''
                        ORDER BY lower(artist), lower(title), shelf_id, position""", (), as_dict=True)
    rows.sort(key=lambda r: (r["shelf_id"] or "", r["position"] or 0))
    tracks = [{"artist": r["artist"], "title": r["title"], "album": r["title"], "kind": "album",
               "shelf": f"{r['shelf_id']} #{r['position']}", "label": r.get("label") or "", "catalog_number": r.get("catalog_number") or "",
               "video_id": known.get(f"{r['artist']} - {r['title']}".lower())} for r in rows]
    folder = os.path.join(CRATES_DIR, "Records")
    os.makedirs(folder, exist_ok=True)
    data = {"crate_name": "CRATE.RECORDS", "kind": "records", "name": "RECORDS", "source": "the record collection (physical shelves)",
            "track_count": len(tracks), "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "tracks": tracks}
    with open(os.path.join(folder, "RECORDS.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    _log(f"built CRATE.RECORDS: {len(tracks):,} albums")
    return [("CRATE.RECORDS", len(tracks))]


GENRE_DIR = "/home/anthony/Music/GENRE PLAYLISTS"


def _genre_playlist_ids():
    try:
        from storage.db_pg import query_all
        return {r["genre_name"]: r["youtube_playlist_id"] for r in query_all(
            "SELECT genre_name, youtube_playlist_id FROM cratedigging.genre_playlists WHERE youtube_playlist_id IS NOT NULL", (), as_dict=True)}
    except Exception:
        return {}


# ---------------------------------------------------------------- how many are online (YouTube's own count)
SITE_RECHECK = 1800            # background re-check of each playlist at most every 30 min
_site_lock = threading.Lock()
_site_thread = {"t": None}


def _pid_of(url_or_id):
    m = re.search(r"list=([\w-]+)", url_or_id or "")
    return m.group(1) if m else (url_or_id or None)


def _yt_post(session, ytcfg, headers, body, what="reading a playlist"):
    from process import download_cart as cart
    _gate()
    r = session.post(f"https://www.youtube.com/youtubei/v1/browse?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false",
                     headers=headers, timeout=30, json=dict(body, context=ytcfg.get("INNERTUBE_CONTEXT")))
    if r.status_code == 429:
        cart.pause_for_rate_limit(f"YouTube rate limit while {what}")
        raise RuntimeError("YouTube rate limit — paused")
    if r.status_code != 200:
        raise RuntimeError(f"{what} failed: HTTP {r.status_code}")
    return r.text


_VID = re.compile(r'"playlistVideoRenderer":\{"videoId":"([\w-]{11})"')
_CONT = re.compile(r'"continuationCommand":\{"token":"([^"]+)"')


def site_playlist(playlist_id, session=None, ytcfg=None, headers=None, full=True):
    """Read the playlist as it is on YouTube — every page (100 videos a page) — and store it:
    site_counts (how many, privacy, when) and site_items (which videos). Returns (count, set of video ids).
    A page we can't make sense of raises instead of pretending the playlist is empty."""
    from export_sync import youtube_crate_pusher as yp
    if session is None:
        session, ytcfg, headers = yp.get_authenticated_innertube()
    t = _yt_post(session, ytcfg, headers, {"browseId": "VL" + playlist_id})
    m = re.search(r'"content":"([\d,]+) videos?"', t) or re.search(r'"text":"([\d,]+) videos?"', t)
    ids = list(dict.fromkeys(_VID.findall(t)))
    if m:
        count = int(m.group(1).replace(",", ""))
    elif '"No videos"' in t or '"content":"0 videos"' in t:
        count = 0
    elif ids:
        count = len(ids)
    else:
        raise RuntimeError(f"could not read playlist {playlist_id} (YouTube sent a page without the list)")
    pm = re.search(r'\{"text":\{"content":"(Private|Public|Unlisted)"', t)
    privacy = pm.group(1).upper() if pm else None
    pages, seen = 1, len(ids)                               # seen counts places (a song can be in a playlist twice)
    tok = _CONT.search(t)
    while full and tok and seen < count and pages < 40:      # the rest, one continuation page at a time
        t = _yt_post(session, ytcfg, headers, {"continuation": tok.group(1)})
        page = list(dict.fromkeys(_VID.findall(t)))
        if not page:
            break
        seen += len(page)
        ids += [v for v in page if v not in ids]
        pages += 1
        tok = _CONT.search(t)
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO site_counts (playlist_id, count, checked_at, privacy, unique_count) VALUES (?,?,?,?,?)",
                  (playlist_id, count, time.time(), privacy, len(ids) if full else None))
        if full or len(ids) >= count:
            c.execute("DELETE FROM site_items WHERE playlist_id = ?", (playlist_id,))
            c.executemany("INSERT OR IGNORE INTO site_items VALUES (?,?,?)", [(playlist_id, v, i) for i, v in enumerate(ids)])
    return count, set(ids)


def _walk(o, key):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from _walk(x, key)


def _items_with_set_ids(playlist_id, session, ytcfg, headers):
    """Every place in the playlist, in order: (video id, setVideoId = YouTube's id for that place)."""
    t = _yt_post(session, ytcfg, headers, {"browseId": "VL" + playlist_id})
    out, pages = [], 0
    while t and pages < 40:
        j = json.loads(t)
        for r in _walk(j, "playlistVideoRenderer"):
            if r.get("videoId") and r.get("setVideoId"):
                out.append((r["videoId"], r["setVideoId"]))
        m = _CONT.search(t)                          # the first continuation is the playlist's next page
        tok = m.group(1) if m else None
        pages += 1
        t = _yt_post(session, ytcfg, headers, {"continuation": tok}) if tok else None
    seen, uniq = set(), []
    for v, sv in out:                                 # a page can list a place twice: keep places unique
        if sv not in seen:
            seen.add(sv)
            uniq.append((v, sv))
    return uniq


def remove_repeats(playlist_id):
    """Zero repeats: keep the first place of every song, remove the later ones. Returns how many were removed."""
    from export_sync import youtube_crate_pusher as yp
    from process import download_cart as cart
    session, ytcfg, headers = yp.get_authenticated_innertube()
    places = _items_with_set_ids(playlist_id, session, ytcfg, headers)
    first, extra = set(), []
    for v, sv in places:
        if v in first:
            extra.append((v, sv))
        else:
            first.add(v)
    for i in range(0, len(extra), 50):
        _gate()
        r = session.post(f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false",
                         headers=headers, timeout=30,
                         json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": playlist_id,
                               "actions": [{"action": "ACTION_REMOVE_VIDEO", "setVideoId": sv, "removedVideoId": v} for v, sv in extra[i:i + 50]]})
        if r.status_code == 429:
            cart.pause_for_rate_limit("YouTube rate limit while removing repeats")
            raise RuntimeError("YouTube rate limit — paused")
        if r.status_code != 200 or r.json().get("status") != "STATUS_SUCCEEDED":
            raise RuntimeError(f"remove repeats failed: HTTP {r.status_code} {r.text[:120]}")
    site_playlist(playlist_id, session, ytcfg, headers)          # read back and store
    return len(extra)


_dedupe = {"running": False, "done": 0, "total": 0, "removed": 0, "errors": []}


def remove_all_repeats():
    """Every crate playlist on YouTube → zero repeats (one playlist at a time, gentle)."""
    if _dedupe["running"]:
        return False
    with _db() as c:
        rows = [(r[0], r[1]) for r in c.execute("SELECT crate, playlist_id FROM pushed WHERE playlist_id IS NOT NULL")]
    _dedupe.update(running=True, done=0, total=len(rows), removed=0, errors=[])

    def run():
        try:
            for title, pid in rows:
                while _status.get("pushing") and _status.get("current_crate") == title:
                    time.sleep(5)                          # don't edit a playlist while it is being filled
                try:
                    n = remove_repeats(pid)
                    _dedupe["removed"] += n
                    if n:
                        _log(f"🧹 {title}: removed {n} repeats")
                except Exception as e:
                    _dedupe["errors"].append(f"{title}: {e}")
                    if "rate limit" in str(e):
                        break
                _dedupe["done"] += 1
        finally:
            _dedupe["running"] = False
            _log(f"🧹 repeats removed from the crate playlists: {_dedupe['removed']}")
    threading.Thread(target=run, daemon=True, name="CrateRemoveRepeats").start()
    return True


SNAPSHOT_FRESH = 6 * 3600       # a stored copy of a playlist younger than this is used instead of reading it again


def stored_playlist(playlist_id):
    """(count, ids, checked_at) from the database, or None."""
    with _db() as c:
        row = c.execute("SELECT count, checked_at FROM site_counts WHERE playlist_id = ?", (playlist_id,)).fetchone()
        if not row:
            return None
        ids = {r[0] for r in c.execute("SELECT video_id FROM site_items WHERE playlist_id = ?", (playlist_id,))}
    if row["count"] and not ids:                            # only the count was stored (older check): not a full copy
        return None
    return row["count"], ids, row["checked_at"]


def snapshot_playlists(pids, label="reading playlists"):
    """Read many playlists in one go (gently) and store them; skips ones stored recently."""
    from export_sync import youtube_crate_pusher as yp
    session, ytcfg, headers = yp.get_authenticated_innertube()
    todo = [p for p in dict.fromkeys(pids) if p and not ((stored_playlist(p) or (0, 0, 0))[2] > time.time() - SNAPSHOT_FRESH)]
    for i, pid in enumerate(todo):
        _status["current"] = f"{label}: {i + 1}/{len(todo)}"
        try:
            site_playlist(pid, session, ytcfg, headers)
        except Exception as e:
            _log(f"✗ read {pid}: {e}")
            if "rate limit" in str(e):
                raise
    return len(todo)


def privacy_for(title, asked="PRIVATE"):
    """Chart years, stations and shows (every "APK …" playlist and its parts) are always public; the rest as asked."""
    return "PUBLIC" if (title or "").startswith(chart_prefix()) or (title or "").startswith("CRATE.Chart.") else asked


def set_privacy(playlist_id, privacy, session=None, ytcfg=None, headers=None):
    from export_sync import youtube_crate_pusher as yp
    from process import download_cart as cart
    if session is None:
        session, ytcfg, headers = yp.get_authenticated_innertube()
    _gate()
    r = session.post(f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false",
                     headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": playlist_id,
                     "actions": [{"action": "ACTION_SET_PLAYLIST_PRIVACY", "playlistPrivacy": privacy}]})
    if r.status_code == 429:
        cart.pause_for_rate_limit("YouTube rate limit while changing playlist privacy")
        raise RuntimeError("YouTube rate limit — paused")
    j = r.json() if r.status_code == 200 else {}
    if j.get("status") != "STATUS_SUCCEEDED":
        detail = j.get("statusDetail") or f"HTTP {r.status_code}"
        if "RESOURCE_EXHAUSTED" in detail:           # YouTube's own cap on publishing playlists: wait, don't retry
            raise RuntimeError("publish limit")
        raise RuntimeError(f"privacy change failed: {detail}")
    with _db() as c:
        c.execute("UPDATE site_counts SET privacy = ? WHERE playlist_id = ?", (privacy, playlist_id))


_public_job = {"running": False, "done": 0, "total": 0, "errors": [], "blocked_until": 0}
PUBLISH_WAIT = 6 * 3600        # YouTube limits how many playlists may be made public in a while


def make_charts_public():
    """Every APK playlist already on YouTube — chart years, stations, shows and their parts — → Public (skips the
    ones already public)."""
    if _public_job["running"] or time.time() < _public_job["blocked_until"]:
        return False
    with _db() as c:
        rows = [(r["crate"], r["playlist_id"]) for r in c.execute("SELECT crate, playlist_id FROM pushed WHERE playlist_id IS NOT NULL")
                if privacy_for(r["crate"]) == "PUBLIC"]
        known = {r["playlist_id"]: r["privacy"] for r in c.execute("SELECT playlist_id, privacy FROM site_counts")}
    todo = [(t, p) for t, p in rows if known.get(p) != "PUBLIC"]
    _public_job.update(running=True, done=0, total=len(todo), errors=[])

    def run():
        try:
            for title, pid in todo:
                try:
                    set_privacy(pid, "PUBLIC")
                    _log(f"🌐 {title} is public")
                except Exception as e:
                    if "publish limit" in str(e):
                        _public_job["blocked_until"] = time.time() + PUBLISH_WAIT
                        _log(f"🌐 YouTube's limit on making playlists public reached — {len(todo) - _public_job['done']} left, trying again after {time.strftime('%H:%M', time.localtime(_public_job['blocked_until']))}")
                        break
                    _public_job["errors"].append(f"{title}: {e}")
                    if "rate limit" in str(e):
                        break
                _public_job["done"] += 1
        finally:
            _public_job["running"] = False
    threading.Thread(target=run, daemon=True, name="ChartsPublic").start()
    return True


def _site_checker():
    """Background: keep the online counts fresh, one playlist at a time, gently; never while YouTube is pausing us
    or while a submit is busy (it reads its own playlist anyway)."""
    from process import download_cart as cart
    while True:
        try:
            if not cart.paused() and not _status["pushing"]:
                with _db() as c:
                    pids = [_pid_of(r["url"]) for r in c.execute("SELECT url FROM pushed WHERE url IS NOT NULL")]
                    seen = {r["playlist_id"]: r["checked_at"] for r in c.execute("SELECT * FROM site_counts")}
                stale = sorted((p for p in set(pids) if p and time.time() - (seen.get(p) or 0) > SITE_RECHECK), key=lambda p: seen.get(p) or 0)
                for pid in stale[:10]:
                    if cart.paused() or _status["pushing"]:
                        break
                    site_playlist(pid)                    # full read, stored (feeds the delta)
                    time.sleep(3)
            if not cart.paused() and not _public_job["running"] and time.time() >= _public_job["blocked_until"] \
                    and time.time() - _public_job.get("last_try", 0) > PUBLISH_WAIT:
                _public_job["last_try"] = time.time()
                make_charts_public()                  # charts are always public: retry after YouTube's publish limit
        except Exception as e:
            _log(f"online count check: {e}")
        time.sleep(60)


def _ensure_site_checker():
    with _site_lock:
        if _site_thread["t"] is None or not _site_thread["t"].is_alive():
            _site_thread["t"] = threading.Thread(target=_site_checker, daemon=True, name="CrateSiteCounts")
            _site_thread["t"].start()


def list_crates():
    out = []
    with _db() as c:
        pushed = {r["crate"]: dict(r) for r in c.execute("SELECT * FROM pushed")}
        site = {r["playlist_id"]: dict(r) for r in c.execute("SELECT * FROM site_counts")}
    _ensure_site_checker()
    gids = _genre_playlist_ids()
    for f in sorted(glob.glob(os.path.join(GENRE_DIR, "genre-*.json"))):          # CRATE.<Genre>
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        title = f"CRATE.{d.get('genre_name', '')}"
        p = pushed.get(title, {})
        url = p.get("url") or (f"https://www.youtube.com/playlist?list={gids[d['genre_name']]}" if d.get("genre_name") in gids else None)
        tr = d.get("tracks", [])
        out.append({"crate": title, "kind": "Genre", "name": d.get("genre_name"), "songs": len(tr),
                    "known_links": sum(1 for t in tr if t.get("video_id") or "video_id=" in (t.get("stream_url") or "")),
                    "local_files": sum(1 for t in tr if t.get("local_path")), "file": f, "generated_at": d.get("updated_at"),
                    "youtube_url": url, "pushed_count": p.get("pushed_count") or 0})
    for kind in ("Records", "Show", "Station", "Chart", "Discogs", "Part"):
        folder = os.path.join(CRATES_DIR, kind)
        if not os.path.isdir(folder):
            continue
        for f in sorted(os.listdir(folder)):
            if not f.endswith(".json") or f.startswith("_"):     # _plans.json is bookkeeping, not a crate
                continue
            try:
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    d = json.load(fh)
            except Exception:
                continue
            if "crate_name" not in d:
                continue
            p = pushed.get(d["crate_name"], {})
            ids = sum(1 for t in d["tracks"] if t.get("video_id"))
            out.append({"crate": d["crate_name"], "kind": kind, "name": d["name"], "songs": d["track_count"], "playlist_id": p.get("playlist_id"),
                        "known_links": ids, "local_files": sum(1 for t in d["tracks"] if t.get("path")),
                        "file": os.path.join(folder, f), "generated_at": d.get("generated_at"),
                        "youtube_url": p.get("url"), "pushed_count": p.get("pushed_count") or 0})
    for o in out:
        sc = site.get(_pid_of(o.get("youtube_url")) or "") if o.get("youtube_url") else None
        o["online_count"] = sc["count"] if sc else None
        o["online_checked_at"] = sc["checked_at"] if sc else None
        o["privacy"] = sc.get("privacy") if sc else None
        o["online_unique"] = sc.get("unique_count") if sc else None
    return out


# ---------------------------------------------------------------- submit to YouTube (gentle)
def _gate():
    """Wait for our turn to talk to YouTube (playlist pace), showing why we wait."""
    import random
    from process import download_cart as cart
    while True:
        if cart.paused():
            _status["waiting"] = f"YouTube rate limit — paused until {time.strftime('%H:%M', time.localtime(cart._pause['until']))}"
            raise RuntimeError("YouTube rate limit — paused")
        with _pl_lock:
            now = time.time()
            _pl_gate["recent"] = [t for t in _pl_gate["recent"] if now - t < 3600]
            if len(_pl_gate["recent"]) >= PL_HOURLY:
                wait = 3600 - (now - _pl_gate["recent"][0]) + 1
                _status["waiting"] = f"hourly limit reached ({PL_HOURLY} requests) — next request at {time.strftime('%H:%M', time.localtime(now + wait))}"
            else:
                wait = _pl_gate["next_at"] - now
                if wait <= 0:
                    _pl_gate["recent"].append(now)
                    _pl_gate["next_at"] = now + random.uniform(*PL_GAP)
                    _status["next_request_at"] = _pl_gate["next_at"]
                    _status["waiting"] = ""
                    return
                _status["waiting"] = f"next YouTube request in {wait:.0f}s"
            _status["next_request_at"] = now + wait
        time.sleep(max(0.5, min(wait, 20)))


def _local_vid(artist, title):
    """A YouTube id we already know (search cache / playlist tracks) — no YouTube request, no waiting."""
    from storage.db_pg import query_one
    q = f"{(artist or '').strip()} - {(title or '').strip()}".strip(" -").lower()
    try:
        r = query_one("SELECT video_id FROM cratedigging.youtube_search_cache WHERE search_query = %s LIMIT 1", (q,), as_dict=True)
        if r and r.get("video_id"):
            return r["video_id"]
        r = query_one("""SELECT video_id FROM cratedigging.online_playlist_tracks
                         WHERE lower(title) = lower(%s) OR (lower(title) LIKE %s AND lower(uploader) LIKE %s) LIMIT 1""",
                      (title or "", f"%{(title or '').lower()}%", f"%{(artist or '').lower()}%"), as_dict=True)
        return r["video_id"] if r and r.get("video_id") else None
    except Exception:
        return None


def _trim_rolling(title, playlist_id, tracks, session, ytcfg, headers):
    """A rotating playlist (NEWEST) keeps only the songs its crate holds now: the videos of songs no longer in it are
    removed from YouTube. Returns the removed video ids."""
    skey = lambda a, t: f"{(a or '').strip().lower()}|{(t or '').strip().lower()}"
    with _db() as c:
        noted = {r[0]: r[1] for r in c.execute("SELECT song_key, video_id FROM playlist_songs WHERE crate = ?", (title,))}
    now = {skey(t.get("artist"), t.get("title")) for t in tracks}
    keep = {t.get("video_id") for t in tracks if t.get("video_id")} | {v for k, v in noted.items() if k in now}
    old_keys = {v: k for k, v in noted.items() if k not in now}
    out = [(v, sv) for v, sv in _items_with_set_ids(playlist_id, session, ytcfg, headers) if v in old_keys and v not in keep]
    url = f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false"
    for i in range(0, len(out), 50):
        _gate()
        r = session.post(url, headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": playlist_id,
                         "actions": [{"action": "ACTION_REMOVE_VIDEO", "setVideoId": sv, "removedVideoId": v} for v, sv in out[i:i + 50]]})
        if r.status_code != 200 or r.json().get("status") != "STATUS_SUCCEEDED":
            raise RuntimeError(f"taking aged-out songs off {title} failed: HTTP {r.status_code}")
    gone = {v for v, _ in out}
    if gone:
        with _db() as c:
            c.executemany("DELETE FROM playlist_songs WHERE crate = ? AND song_key = ?", [(title, old_keys[v]) for v in gone])
            c.executemany("DELETE FROM site_items WHERE playlist_id = ? AND video_id = ?", [(playlist_id, v) for v in gone])
        _log(f"↻ {title}: {len(gone)} songs aged out, taken off")
    return gone


def push_crate(json_file, max_tracks=5000, privacy="PRIVATE"):
    from export_sync import youtube_crate_pusher as yp
    from process import download_cart as cart
    from concurrent.futures import ThreadPoolExecutor
    with open(json_file, encoding="utf-8") as fh:
        d = json.load(fh)
    title = d.get("crate_name") or f"CRATE.{d.get('genre_name', '')}"          # genre crates use their own schema
    for t in d.get("tracks", []):
        if not t.get("video_id"):
            m = re.search(r"[?&]video_id=([\w-]{11})", t.get("stream_url") or "")
            if m:
                t["video_id"] = m.group(1)
    with _db() as c:
        row = c.execute("SELECT * FROM pushed WHERE crate = ?", (title,)).fetchone()
    target = min(max_tracks, len(d["tracks"]))
    session, ytcfg, headers = yp.get_authenticated_innertube()
    api_key = ytcfg.get("INNERTUBE_API_KEY")
    # The check for "is it there" is YouTube's own playlist, read once and stored (snapshot_playlists):
    # only the songs that are missing from it get added (the delta).
    already = set()
    online0 = 0
    if row and row["playlist_id"]:
        snap = stored_playlist(row["playlist_id"])
        if snap and snap[2] > time.time() - SNAPSHOT_FRESH:
            online, already = snap[0], snap[1]
        else:
            online, already = site_playlist(row["playlist_id"], session, ytcfg, headers)
        online0 = online
        if d.get("rolling") and already:                         # NEWEST: songs that aged out of the crate come off first
            gone = _trim_rolling(title, row["playlist_id"], d["tracks"], session, ytcfg, headers)
            if gone:
                already = already - gone
                online = online0 = max(0, online - len(gone))
        if (len(already) if already else online) >= target:     # enough different songs online: nothing to add
            with _db() as c:
                c.execute("UPDATE pushed SET pushed_count = ?, updated_at = ? WHERE crate = ?", (online, time.time(), title))
            return {"crate": title, "added": 0, "url": row["url"], "skipped": True, "online": online}
    vids = []
    misses = [0]
    _status.update(current_crate=title, target=target, found=len(already), searched=0)
    lock = threading.Lock()

    skey = lambda t: f"{(t.get('artist') or '').strip().lower()}|{(t.get('title') or '').strip().lower()}"
    with _db() as c:
        noted = {r[0]: r[1] for r in c.execute("SELECT song_key, video_id FROM playlist_songs WHERE crate = ?", (title,))}
    found = {}                                       # song_key -> video id (what gets noted locally afterwards)

    def resolve(t):
        vid = t.get("video_id") or noted.get(skey(t)) or _local_vid(t.get("artist"), t.get("title"))
        if vid:
            return vid
        _gate()                                      # only real YouTube searches wait their turn
        vid = yp.search_video_id(t.get("artist", ""), t.get("title", ""), session, ytcfg, headers)
        with lock:
            _status["searched"] += 1
            misses[0] = 0 if vid else misses[0] + 1
            if misses[0] >= 10:                      # YouTube quietly refusing searches looks like this
                cart.pause_for_rate_limit("10 YouTube searches in a row found nothing")
                raise RuntimeError("YouTube rate limit — paused (searches stopped returning results)")
        return vid

    # songs already noted as in the playlist (and still there) need nothing — not even a lookup
    pending = []
    for t in d["tracks"]:
        v = t.get("video_id") or noted.get(skey(t))
        if v and v in already:
            found[skey(t)] = (t, v)
        else:
            pending.append(t)
    with ThreadPoolExecutor(max_workers=SEARCH_THREADS) as pool:
        while pending and len(vids) + len(already) < target and len(vids) < PUSH_BATCH:
            n = SEARCH_THREADS * 2                           # small batches: progress shows as it goes
            batch, pending = pending[:n], pending[n:]
            for t, vid in zip(batch, pool.map(resolve, batch)):
                if vid and vid in already:
                    found[skey(t)] = (t, vid)
                if vid and vid not in already and vid not in vids and len(vids) + len(already) < target and len(vids) < PUSH_BATCH:
                    vids.append(vid)
                    found[skey(t)] = (t, vid)
            _status["found"] = len(vids) + len(already)
            _status["current"] = f"{title}: {_status['found']}/{target} songs found"
    def note(pid):
        if not (pid and found):
            return
        with _db() as c:
            c.executemany("INSERT OR REPLACE INTO playlist_songs VALUES (?,?,?,?,?,?,?)",
                          [(title, k, t.get("artist", ""), t.get("title", ""), v, pid, time.time()) for k, (t, v) in found.items()])
    if not vids:
        note(row["playlist_id"] if row else None)
        return {"crate": title, "added": 0, "url": row["url"] if row else None}

    playlist_id = row["playlist_id"] if row else None
    if not playlist_id and d.get("genre_name"):                 # pushed earlier by the old genre pusher
        playlist_id = _genre_playlist_ids().get(d["genre_name"])
    if not playlist_id:                          # an existing playlist with this name in the account is reused
        try:
            with open(os.path.join("/home/anthony/Music/ONLINE PLAYLISTS/metadata", "_account_playlists.json")) as fh:
                for pl in json.load(fh):
                    if (pl.get("title") or "").strip().lower() == title.lower():
                        playlist_id = pl.get("id")
        except Exception:
            pass
    if not playlist_id:
        _gate()
        r = session.post(f"https://www.youtube.com/youtubei/v1/playlist/create?key={api_key}&prettyPrint=false", headers=headers, timeout=30,
                         json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "title": title, "privacyStatus": privacy_for(title, privacy), "videoIds": vids[:50],
                               "description": f"{d.get('source', '')}. Built by CrateDigging from your library data."})
        if r.status_code == 429:
            cart.pause_for_rate_limit("YouTube rate limit while creating a playlist")
            raise RuntimeError("YouTube rate limit — paused")
        if r.status_code != 200:
            raise RuntimeError(f"create playlist failed: HTTP {r.status_code}")
        playlist_id = r.json().get("playlistId")
        rest = vids[50:]
    else:
        rest = vids
    for i in range(0, len(rest), 50):
        _gate()
        r = session.post(f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={api_key}&prettyPrint=false", headers=headers, timeout=30,
                         json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": playlist_id,
                               "actions": [{"action": "ACTION_ADD_VIDEO", "addedVideoId": v} for v in rest[i:i + 50]]})
        if r.status_code == 429:
            cart.pause_for_rate_limit("YouTube rate limit while adding to a playlist")
            raise RuntimeError("YouTube rate limit — paused")
        if r.status_code != 200:
            raise RuntimeError(f"add to playlist failed: HTTP {r.status_code}")
    url = f"https://www.youtube.com/playlist?list={playlist_id}"
    # keep the stored copy current without reading it again (the background check re-reads it later)
    on_site = already | set(vids)
    online = max(len(on_site), online0 + len(vids))
    with _db() as c:
        n0 = c.execute("SELECT COUNT(*) FROM site_items WHERE playlist_id = ?", (playlist_id,)).fetchone()[0]
        c.executemany("INSERT OR IGNORE INTO site_items VALUES (?,?,?)", [(playlist_id, v, n0 + i) for i, v in enumerate(vids)])
        uniq = c.execute("SELECT COUNT(*) FROM site_items WHERE playlist_id = ?", (playlist_id,)).fetchone()[0]
        c.execute("INSERT OR IGNORE INTO site_counts (playlist_id) VALUES (?)", (playlist_id,))
        c.execute("UPDATE site_counts SET count = ?, unique_count = ?, checked_at = ? WHERE playlist_id = ?",
                  (online, uniq, time.time(), playlist_id))
    allv = sorted(on_site)
    note(playlist_id)
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO pushed VALUES (?,?,?,?,?,?)", (title, playlist_id, url, json.dumps(allv), online, time.time()))
    return {"crate": title, "added": len(vids), "url": url, "online": online}


QUEUE_FILE = os.path.join(config.PROJECT_ROOT, "data", "databases", "crates_queue.json")


def _save_queue(max_tracks, privacy):
    try:
        with open(QUEUE_FILE, "w") as fh:
            json.dump({"queue": _status["queue"] + ([_status["current_file"]] if _status.get("current_file") else []),
                       "max_tracks": max_tracks, "privacy": privacy}, fh)
    except Exception:
        pass


def resume_queue():
    """After a restart, carry on with the playlists that were waiting."""
    try:
        q = json.load(open(QUEUE_FILE))
    except Exception:
        return
    if q.get("queue"):
        _log(f"resuming {len(q['queue'])} queued playlists after restart")
        start_push(q["queue"], q.get("max_tracks", PLAYLIST_SIZE), q.get("privacy", "PRIVATE"))


def create_playlist_only(json_file, privacy="PRIVATE"):
    """Pass 1: make sure the YouTube playlist exists — created empty (0 songs); songs are added in pass 2."""
    from export_sync import youtube_crate_pusher as yp
    from process import download_cart as cart
    with open(json_file, encoding="utf-8") as fh:
        d = json.load(fh)
    title = d.get("crate_name") or f"CRATE.{d.get('genre_name', '')}"
    with _db() as c:
        row = c.execute("SELECT * FROM pushed WHERE crate = ?", (title,)).fetchone()
    if row and row["playlist_id"]:
        return {"crate": title, "created": False, "url": row["url"]}
    pid = _genre_playlist_ids().get(d.get("genre_name")) if d.get("genre_name") else None
    if not pid:
        try:
            with open(os.path.join("/home/anthony/Music/ONLINE PLAYLISTS/metadata", "_account_playlists.json")) as fh:
                pid = next((pl.get("id") for pl in json.load(fh) if (pl.get("title") or "").strip().lower() == title.lower()), None)
        except Exception:
            pid = None
    known = []                 # created empty (0 songs); pass 2 adds everything
    created = False
    if not pid:
        session, ytcfg, headers = yp.get_authenticated_innertube()
        _gate()
        r = session.post(f"https://www.youtube.com/youtubei/v1/playlist/create?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false",
                         headers=headers, timeout=30,
                         json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "title": title, "privacyStatus": privacy_for(title, privacy), "videoIds": known,
                               "description": f"{d.get('source', '')}. Built by CrateDigging from your library data."})
        if r.status_code == 429:
            cart.pause_for_rate_limit("YouTube rate limit while creating a playlist")
            raise RuntimeError("YouTube rate limit — paused")
        if r.status_code != 200 or not r.json().get("playlistId"):
            raise RuntimeError(f"create playlist failed: HTTP {r.status_code}")
        pid = r.json()["playlistId"]
        created = True
    url = f"https://www.youtube.com/playlist?list={pid}"
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO pushed VALUES (?,?,?,?,?,?)",
                  (title, pid, url, json.dumps(known if created else []), len(known) if created else 0, time.time()))
    return {"crate": title, "created": created, "url": url, "songs": len(known) if created else 0}


PLAYLIST_SIZE = 5000           # a playlist holds the whole crate (YouTube allows 5,000 videos per playlist)
PUSH_BATCH = 100               # … sent 100 songs at a time; a playlist with more to go goes back in the queue


def _artist_letter(artist):
    """The letter a song files under: its artist's sort name ("The Who" → W); "#" for numbers and symbols."""
    import unicodedata
    a = re.sub(r"^(the|a|an)\s+", "", (artist or "").strip(), flags=re.I)
    a = unicodedata.normalize("NFKD", a).encode("ascii", "ignore").decode().upper()
    return a[0] if a[:1].isalpha() else "#"


def part_plan(tracks, letters=None):
    """A crate bigger than one YouTube playlist (5,000) → parts by artist: "#" (numbers / symbols), then letter ranges
    each ≤ 5,000 songs, as even as whole letters allow. Returns [(label, set of letters)], e.g. [("#", {"#"}), ("A–K", …)]."""
    count = {}
    for t in tracks:
        L = _artist_letter(t.get("artist"))
        count[L] = count.get(L, 0) + 1
    letters = letters or [chr(c) for c in range(ord("A"), ord("Z") + 1)]
    total = sum(count.get(L, 0) for L in letters)
    parts = [("#", {"#"})] if count.get("#") else []
    k = max(1, -(-total // PLAYLIST_SIZE))
    while True:                                          # k even ranges; one more if a range still overflows
        ranges, cur, acc, done = [], [], 0, 0
        for L in letters:
            n = count.get(L, 0)
            if cur and len(ranges) < k - 1 and (acc + n > PLAYLIST_SIZE or done + acc + n / 2 > total * (len(ranges) + 1) / k):
                ranges.append(cur); done += acc; cur, acc = [], 0
            cur.append(L); acc += n
        ranges.append(cur)
        if all(sum(count.get(L, 0) for L in r) <= PLAYLIST_SIZE for r in ranges) or k >= 26:
            break
        k += 1
    parts += [(r[0] if len(r) == 1 else f"{r[0]}–{r[-1]}", set(r)) for r in ranges]
    return parts


GENRE_SPLIT = 20000      # a crate this big: NEWEST (the show's latest 5,000, all genres, rotating) + a playlist per genre
MIN_GENRE = 300          # genres smaller than this share "Other"
PLANS_FILE = os.path.join(CRATES_DIR, "Part", "_plans.json")


def _sticky_ranges(key, tracks):
    """Letter ranges for one playlist group that don't shift as it grows: the ranges used before are kept, and only
    a range that passes 5,000 is split in two — so the playlists already online keep their songs and names."""
    try:
        with open(PLANS_FILE) as fh:
            plans = json.load(fh)
    except Exception:
        plans = {}
    count = {}
    for t in tracks:
        L = _artist_letter(t.get("artist"))
        count[L] = count.get(L, 0) + 1
    saved = plans.get(key)
    if saved:
        out = []
        for r in saved:
            if r == ["#"] or sum(count.get(L, 0) for L in r) <= PLAYLIST_SIZE:
                out.append(r)
            else:
                sub = [t for t in tracks if _artist_letter(t.get("artist")) in r]
                out += [sorted(ls) for lab, ls in part_plan(sub, sorted(r)) if lab != "#"]
        if count.get("#") and ["#"] not in out:
            out.insert(0, ["#"])
    else:
        out = [sorted(ls) for _, ls in part_plan(tracks)]
    if out != saved:
        plans[key] = out
        os.makedirs(os.path.dirname(PLANS_FILE), exist_ok=True)
        with open(PLANS_FILE, "w") as fh:
            json.dump(plans, fh, indent=1)
    return [(r[0] if len(r) == 1 else f"{r[0]}–{r[-1]}", set(r)) for r in out]


def _crate_groups(title, tracks):
    """[(label, tracks, rolling, keep)] for one big crate. keep(artist, title) says which songs of the crate's old
    playlist belong in that part (for adopting it); None = any."""
    groups = []
    if len(tracks) > GENRE_SPLIT:
        from process import song_genre as sg
        newest = sorted(tracks, key=lambda t: t.get("last_played") or "", reverse=True)[:PLAYLIST_SIZE]
        groups.append(("NEWEST", newest, True, None))
        by = {}
        for t in tracks:
            by.setdefault(sg.genre(t.get("artist"), t.get("title")), []).append(t)
        small = [g for g, ts in by.items() if len(ts) < MIN_GENRE and g != "Other"]
        for g in small:
            by.setdefault("Other", []).extend(by.pop(g))
        for g in sorted(by, key=lambda g: (g == "Other", -len(by[g]))):
            ts = by[g]
            if len(ts) <= PLAYLIST_SIZE:              # genre parts follow the genres too (a song re-filed Other → Rock moves)
                groups.append((g, ts, True, None))
            else:
                for lab, ls in _sticky_ranges(f"{title}|{g}", ts):
                    groups.append((f"{g} {lab}", [t for t in ts if _artist_letter(t.get("artist")) in ls], True, None))
    else:
        for lab, ls in _sticky_ranges(title, tracks):
            groups.append((lab, [t for t in tracks if _artist_letter(t.get("artist")) in ls], False,
                           lambda artist, _t, ls=ls: _artist_letter(artist) in ls))
    return groups


def split_parts(files, adopt=True):
    """Crates bigger than one YouTube playlist go up as parts, each its own crate file under crates/Part/, rewritten
    from the crate every time:
      · over 20,000 songs (CBC Music): "… NEWEST" — the show's latest 5,000 songs, every genre, rotating (songs that
        age out are taken off) — then one playlist per genre, keeping everything ("… Rock A–K" when a genre passes 5,000);
      · over 5,000: by artist — "… #", "… A–K", "… L–Z".
    Letter ranges stay put as crates grow (_sticky_ranges). The big crate's old playlist becomes its first part
    (adopt_old_playlist). Returns the files to push."""
    out = []
    folder = os.path.join(CRATES_DIR, "Part")
    for f in files:
        if os.path.dirname(f) == folder:
            out.append(f); continue
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            out.append(f); continue
        tracks = d.get("tracks") or []
        if len(tracks) <= PLAYLIST_SIZE:
            out.append(f); continue
        title = d.get("crate_name") or f"CRATE.{d.get('genre_name', '')}"
        base = os.path.splitext(os.path.basename(f))[0]
        os.makedirs(folder, exist_ok=True)
        groups = _crate_groups(title, tracks)
        written = set()
        for label, part, rolling, _keep in groups:
            pf = os.path.join(folder, f"{base}__{_safe(label).replace('–', '-').replace('#', 'num')}.json")
            what = ("its latest songs, every genre (songs that age out leave)" if label == "NEWEST" else f"artists {label}" if " " not in label and len(label) <= 3
                    else label)
            with open(pf + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"crate_name": f"{title} {label}", "name": f"{d.get('name') or d.get('genre_name') or title} {label}",
                           "parent": title, "rolling": rolling,
                           "description": f"{title}: {what} (YouTube holds 5,000 videos per playlist)", "source": d.get("source", ""),
                           "track_count": len(part), "generated_at": d.get("generated_at") or d.get("updated_at"), "tracks": part}, fh, ensure_ascii=False)
            os.replace(pf + ".tmp", pf)
            written.add(pf)
            out.append(pf)
        for old in glob.glob(os.path.join(folder, glob.escape(base) + "__*.json")):   # parts of an earlier plan
            if old not in written:
                os.remove(old)
        if not adopt:
            continue
        first = next(((lab, keep) for lab, _, _, keep in groups if lab != "#"), (groups[0][0], groups[0][3]))
        try:
            adopt_old_playlist(title, f"{title} {first[0]}", first[1])
        except Exception as e:
            _log(f"✗ {title}: could not turn its playlist into {title} {first[0]}: {e}")
    return out


def adopt_old_playlist(title, new_title, keep=None):
    """The big crate's existing YouTube playlist becomes its first letter part: renamed on YouTube, and the songs of
    the other letters taken out of it (they go to their own part). Once only: afterwards the part owns the playlist."""
    from export_sync import youtube_crate_pusher as yp
    with _db() as c:
        row = c.execute("SELECT * FROM pushed WHERE crate = ?", (title,)).fetchone()
        if not row or not row["playlist_id"] or c.execute("SELECT 1 FROM pushed WHERE crate = ?", (new_title,)).fetchone():
            return
        noted = {r[0]: (r[1], r[2]) for r in c.execute("SELECT video_id, artist, title FROM playlist_songs WHERE crate = ?", (title,))}
    pid = row["playlist_id"]
    session, ytcfg, headers = yp.get_authenticated_innertube()
    url = f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false"
    _gate()
    r = session.post(url, headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": pid,
                     "actions": [{"action": "ACTION_SET_PLAYLIST_NAME", "playlistName": new_title}]})
    if r.status_code != 200 or r.json().get("status") != "STATUS_SUCCEEDED":
        raise RuntimeError(f"rename failed: HTTP {r.status_code} {r.text[:120]}")
    out = [] if keep is None else [(v, sv) for v, sv in _items_with_set_ids(pid, session, ytcfg, headers) if v in noted and not keep(*noted[v])]
    for i in range(0, len(out), 50):
        _gate()
        r = session.post(url, headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": pid,
                         "actions": [{"action": "ACTION_REMOVE_VIDEO", "setVideoId": sv, "removedVideoId": v} for v, sv in out[i:i + 50]]})
        if r.status_code != 200 or r.json().get("status") != "STATUS_SUCCEEDED":
            raise RuntimeError(f"moving songs out failed: HTTP {r.status_code} {r.text[:120]}")
    with _db() as c:
        c.execute("UPDATE pushed SET crate = ? WHERE crate = ?", (new_title, title))
        c.execute("UPDATE playlist_songs SET crate = ? WHERE crate = ?", (new_title, title))
        c.execute("DELETE FROM playlist_songs WHERE crate = ? AND video_id IN (%s)" % ",".join("?" * len(out)), [new_title] + [v for v, _ in out]) if out else None
    site_playlist(pid, session, ytcfg, headers)
    _log(f"✂ {title} → {new_title}: renamed on YouTube, {len(out)} songs moved to their own parts")


def _playlist_gone(pid, session, ytcfg, headers):
    r = session.post(f"https://www.youtube.com/youtubei/v1/browse?key={ytcfg.get('INNERTUBE_API_KEY')}", headers=headers, timeout=30,
                     json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "browseId": "VL" + pid})
    return r.status_code == 200 and "The playlist does not exist" in r.text


_rename_job = {"running": False, "done": 0, "total": 0, "errors": [], "prefix": ""}


def rename_chart_playlists(prefix=None):
    """Chart and station playlists get a new name — "APK 1985", "APK 107.1 Toronto" — pushed to YouTube in place (same playlist, same link, same
    songs); then the crate file, its .m3u and the local notes take the new name, one year at a time, so a push
    running meanwhile only ever sees one name. Rerun-safe: years already under the new name are skipped."""
    from export_sync import youtube_crate_pusher as yp
    prefix = CHART_PREFIX if prefix is None else prefix
    if not prefix.strip():
        raise ValueError("empty name")
    if _rename_job["running"]:
        return False
    with open(NAMES_FILE, "w") as fh:                       # new builds use it from now on
        json.dump({"chart_prefix": prefix}, fh)
    todo = []
    files = [(k, f) for k in ("Chart", "Station", "Show") for f in sorted(glob.glob(os.path.join(CRATES_DIR, k, "*.json")))]
    for kind, f in files:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        new = crate_title(kind, d.get("name"), d.get("station"))
        if d.get("crate_name") != new:
            todo.append((f, d, new))
    renamed = {d.get("crate_name"): new for _, d, new in todo}
    for f in sorted(glob.glob(os.path.join(CRATES_DIR, "Part", "[!_]*.json"))):   # big crates' parts follow their crate
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        parent, name = d.get("parent"), d.get("crate_name") or ""
        m = re.match(r"CRATE\.(Chart|Station|Show)\.(.+)$", parent or "")
        new_parent = renamed.get(parent) or (crate_title(m.group(1), m.group(2)) if m else None)
        if new_parent and new_parent != parent and name.startswith(parent + " "):
            d["parent"] = new_parent
            d["description"] = (d.get("description") or "").replace(parent, new_parent, 1)
            todo.append((f, d, new_parent + name[len(parent):]))
    _rename_job.update(running=True, done=0, total=len(todo), errors=[], prefix=prefix)

    def run():
        try:
            session = None
            for f, d, new in todo:
                while _status.get("current_file") == f:        # the push is on this year right now: rename it after
                    time.sleep(5)
                old = d.get("crate_name")
                with _db() as c:
                    row = c.execute("SELECT playlist_id FROM pushed WHERE crate = ?", (old,)).fetchone()
                pid = row["playlist_id"] if row else None
                if pid:
                    if session is None:
                        session, ytcfg, headers = yp.get_authenticated_innertube()
                        url = f"https://www.youtube.com/youtubei/v1/browse/edit_playlist?key={ytcfg.get('INNERTUBE_API_KEY')}&prettyPrint=false"
                    _gate()
                    r = session.post(url, headers=headers, timeout=30, json={"context": ytcfg.get("INNERTUBE_CONTEXT"), "playlistId": pid,
                                     "actions": [{"action": "ACTION_SET_PLAYLIST_NAME", "playlistName": new}]})
                    if r.status_code == 403 and _playlist_gone(pid, session, ytcfg, headers):
                        with _db() as c:                     # deleted on YouTube: forget it; the next sync makes it anew
                            c.execute("DELETE FROM pushed WHERE crate = ?", (old,))
                            c.execute("DELETE FROM playlist_songs WHERE crate = ?", (old,))
                            c.execute("DELETE FROM site_counts WHERE playlist_id = ?", (pid,))
                            c.execute("DELETE FROM site_items WHERE playlist_id = ?", (pid,))
                        _log(f"⌫ {old}: no longer on YouTube — forgotten; the next sync creates {new}")
                        pid = None
                    elif r.status_code != 200 or r.json().get("status") != "STATUS_SUCCEEDED":
                        _rename_job["errors"].append(f"{old}: HTTP {r.status_code}")
                        _log(f"✗ rename {old}: HTTP {r.status_code} {r.text[:120]}")
                        if r.status_code == 429:
                            break
                        continue
                d["crate_name"] = new
                with open(f, "w", encoding="utf-8") as fh:
                    json.dump(d, fh, indent=1, ensure_ascii=False)
                m = f[:-5] + ".m3u"
                if os.path.exists(m):
                    with open(m, encoding="utf-8") as fh:
                        txt = fh.read()
                    with open(m, "w", encoding="utf-8") as fh:
                        fh.write(txt.replace(f"#PLAYLIST:{old}", f"#PLAYLIST:{new}", 1))
                with _db() as c:
                    c.execute("UPDATE pushed SET crate = ? WHERE crate = ?", (new, old))
                    c.execute("UPDATE playlist_songs SET crate = ? WHERE crate = ?", (new, old))
                _rename_job["done"] += 1
                _log(f"✎ {old} → {new}" + (" (renamed on YouTube)" if pid else " (not on YouTube yet)"))
        finally:
            _rename_job["running"] = False
            _log(f"✎ chart + station names: {_rename_job['done']} of {_rename_job['total']} renamed (“{prefix}<year>”, “{prefix}<frequency> <city>”)")

    threading.Thread(target=run, daemon=True).start()
    return True


def start_push(files, max_tracks=PLAYLIST_SIZE, privacy="PRIVATE"):
    max_tracks = PLAYLIST_SIZE
    _status["max_tracks"] = max_tracks
    files = list(dict.fromkeys(split_parts(files)))         # no duplicates; big crates bring their (2), (3) … parts
    _status["queue"] += [f for f in files if f not in _status["queue"] and f != _status.get("current_file")]
    _save_queue(max_tracks, privacy)
    if _status["pushing"]:
        return False

    def run():
        _status.update(pushing=True)
        try:
            # pass 0 — read every queued playlist that already exists, all in one go, and store it (the delta needs it)
            try:
                titles = []
                for f in _status["queue"]:
                    try:
                        with open(f, encoding="utf-8") as fh:
                            d = json.load(fh)
                        titles.append(d.get("crate_name") or f"CRATE.{d.get('genre_name', '')}")
                    except Exception:
                        pass
                with _db() as c:
                    pids = [r[0] for r in c.execute(f"SELECT playlist_id FROM pushed WHERE playlist_id IS NOT NULL AND crate IN ({','.join('?' * len(titles))})", titles)] if titles else []
                n = snapshot_playlists(pids, "reading what is on YouTube")
                if n:
                    _log(f"📥 read {n} playlists from YouTube in one go (stored; only missing songs get added)")
            except Exception as e:
                _log(f"✗ reading playlists: {e}")
            # pass 1 — every queued playlist exists on YouTube before any searching starts
            for f in list(_status["queue"]):
                try:
                    _status.update(current_crate=os.path.basename(f), current=f"creating playlists first ({_status['queue'].index(f) + 1}/{len(_status['queue'])})")
                    r = create_playlist_only(f, privacy)
                    if r["created"]:
                        _log(f"＋ created {r['crate']} (empty)  {r['url']}")
                except Exception as e:
                    _log(f"✗ create {os.path.basename(f)}: {e}")
                    if "rate limit" in str(e):
                        break
            # pass 2 — fill them
            while _status["queue"]:
                f = _status["queue"].pop(0)
                _status["current_file"] = f
                _save_queue(max_tracks, privacy)
                try:
                    r = push_crate(f, _status.get("max_tracks", max_tracks), privacy)
                    _status["done"].append(r)
                    if not r.get("skipped"):
                        _log(f"✓ {r['crate']}: +{r['added']} songs · {r.get('online', '?')} online  {r.get('url') or ''}")
                    if r.get("added", 0) >= PUSH_BATCH and f not in _status["queue"]:
                        _status["queue"].append(f)            # a full batch went in: the next 100 after the other playlists
                except Exception as e:
                    _status["errors"].append(f"{os.path.basename(f)}: {e}")
                    _log(f"✗ {os.path.basename(f)}: {e}")
                    if "rate limit" in str(e):
                        _status["queue"].insert(0, f)         # retry after the pause
                        from process import download_cart as cart
                        time.sleep(max(60, cart._pause["until"] - time.time()))
        finally:
            _status.update(pushing=False, current="", current_crate="", waiting="", current_file=None)
            _save_queue(max_tracks, privacy)
    threading.Thread(target=run, daemon=True).start()
    return True


# ---------------------------------------------------------------- API
@bp.route("/api/crates")
def api_crates():
    st = {k: v for k, v in _status.items() if k != "log"}
    now = time.time()
    st["requests_last_hour"] = len([t for t in _pl_gate["recent"] if now - t < 3600])
    st["pace"] = f"1 request every {PL_GAP[0]}–{PL_GAP[1]} s, ≤{PL_HOURLY}/hour"
    st["next_in"] = max(0, round(st.get("next_request_at", 0) - now))
    return jsonify({"crates": list_crates(), "status": st, "log": _status["log"][-30:]})


@bp.route("/api/crates/build", methods=["POST"])
def api_crates_build():
    if _status["building"]:
        return jsonify({"started": False})

    def run():
        _status["building"] = True
        try:
            _step("record shelves"); build_records_crate()
            build_show_crates()
            build_chart_crates()
            split_parts([c["file"] for c in list_crates() if (c.get("songs") or 0) > PLAYLIST_SIZE and c["kind"] != "Part"], adopt=False)
            _log("build finished")
        except Exception as e:
            _log(f"build failed: {e}")
        finally:
            _status.update(building=False, build_step="")
    threading.Thread(target=run, daemon=True).start()
    return jsonify({"started": True})


def sync_plan(max_tracks=5000):
    """What ⟳ Sync all would do with every crate: queue it, or leave it (finished chart year / already up to date)."""
    this_year = time.localtime().tm_year
    plan = {"queue": [], "locked": [], "up_to_date": []}
    for c in list_crates():
        if (c.get("songs") or 0) > PLAYLIST_SIZE:            # goes up as its letter parts ("… A–K", "… L–Z")
            plan["queue"].append(c)
            continue
        target = min(c.get("songs") or 0, max_tracks)
        online = c.get("online_unique")
        complete = bool(c.get("youtube_url")) and online is not None and target and online >= target
        m = re.match(r"CRATE\.Chart\..*?\b((?:19|20)\d\d)\b", c["crate"])
        if complete and m and int(m.group(1)) < this_year:
            plan["locked"].append(c["crate"])               # a past chart year: it can't change until the new year
        elif complete:
            plan["up_to_date"].append(c["crate"])
        elif target:
            plan["queue"].append(c)
    return plan


_sync = {"running": False, "log": []}


@bp.route("/api/crates/sync_all", methods=["GET", "POST"])
def api_crates_sync_all():
    """⟳ Sync all — the manager for every crate: rebuild the crates when they are old, then push only what is missing.
    Finished chart years are locked until the new year; complete playlists are not read or pushed again."""
    if request.method == "GET":
        p = sync_plan()
        return jsonify({"running": _sync["running"] or bool(_status.get("building")), "log": _sync["log"][-12:],
                        "queue": len(p["queue"]), "locked": len(p["locked"]), "up_to_date": len(p["up_to_date"])})
    if _sync["running"]:
        return jsonify({"started": False, "note": "already syncing"})
    d = request.get_json(silent=True) or {}
    max_tracks = PLAYLIST_SIZE      # every song of every crate; they go up PUSH_BATCH (100) at a time, round robin

    def run():
        _sync.update(running=True, log=[])
        say = lambda m: _sync["log"].append(time.strftime("%H:%M ") + m)
        try:
            newest = max((os.path.getmtime(os.path.join(dp, f)) for dp, _, fs in os.walk(CRATES_DIR) for f in fs if f.endswith(".json")), default=0)
            if time.time() - newest > 6 * 3600:             # crates older than 6 h: rebuild them from the library first
                say("rebuilding the crates from the library…")
                _status["building"] = True
                try:
                    build_records_crate(); build_show_crates(); build_chart_crates()
                    split_parts([c["file"] for c in list_crates() if (c.get("songs") or 0) > PLAYLIST_SIZE and c["kind"] != "Part"], adopt=False)
                finally:
                    _status.update(building=False, build_step="")
            p = sync_plan(max_tracks)
            say(f"{len(p['queue'])} to sync · {len(p['up_to_date'])} up to date · {len(p['locked'])} chart years locked until the new year")
            if p["queue"]:
                start_push([c["file"] for c in p["queue"]], max_tracks, d.get("privacy", "PRIVATE"))
                say("pushing only what is missing (gentle pace)")
        except Exception as e:
            say(f"✗ {e}")
        finally:
            _sync["running"] = False
    threading.Thread(target=run, daemon=True, name="CrateSyncAll").start()
    return jsonify({"started": True})


@bp.route("/api/crates/remove_repeats", methods=["POST"])
def api_remove_repeats():
    return jsonify({"started": remove_all_repeats(), "status": _dedupe})


@bp.route("/api/crates/rename_charts", methods=["GET", "POST"])
def api_rename_charts():
    """GET: the chart name and how a rename is going. POST {prefix}: push the new name to every chart playlist."""
    if request.method == "POST":
        prefix = (request.get_json(silent=True) or {}).get("prefix", "")
        if not prefix.strip():
            return jsonify({"error": "give a name"}), 400
        started = rename_chart_playlists(prefix if prefix.endswith(" ") else prefix + " ")
        return jsonify({"started": started, "status": _rename_job})
    return jsonify({"prefix": chart_prefix(), "status": _rename_job})


@bp.route("/api/crates/charts_public", methods=["POST"])
def api_charts_public():
    return jsonify({"started": make_charts_public(), "status": _public_job})


@bp.route("/api/crates/push", methods=["POST"])
def api_crates_push():
    """{crates: [...titles]} or {group: 'cbc' | 'r3' | 'indie88' | 'shows' | 'charts'}, optional max_tracks / privacy."""
    d = request.get_json(silent=True) or {}
    crates = list_crates()
    g = d.get("group")
    pick = {
        "cbc": lambda c: c["kind"] == "Show" and c["name"] not in ("CBC Radio 3", "Indie88") and "Indie88" not in c["name"] and "Radio 3" not in c["name"],
        "r3": lambda c: c["kind"] == "Show" and ("Radio 3" in c["name"] or "R3" in c["name"]),
        "indie88": lambda c: c["kind"] == "Show" and "Indie88" in c["name"],
        "shows": lambda c: c["kind"] == "Show",
        "stations": lambda c: c["kind"] == "Station" or (c["kind"] == "Show" and "Indie88" in c["name"]),
        "charts": lambda c: c["kind"] == "Chart",
        "records": lambda c: c["kind"] == "Records",
        "genres": lambda c: c["kind"] == "Genre",
    }.get(g)
    chosen = [c for c in crates if (pick and pick(c)) or c["crate"] in (d.get("crates") or [])]
    if not chosen:
        return jsonify({"started": False, "error": "nothing selected"}), 400
    started = start_push([c["file"] for c in chosen], int(d.get("max_tracks", PLAYLIST_SIZE)), d.get("privacy", "PRIVATE"))
    return jsonify({"started": started, "queued": [c["crate"] for c in chosen]})
