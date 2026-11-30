"""MusicBrainz entries live in the site's database (asked for 2026-11-30: "each song entry and each artist entry from
MusicBrainz in the remote DB"; "nothing database wise should be stored local").

Two hosted tables, written through the gateway (port 3306 is closed to home, so /_api/charts.php?action=mb_put, token):
  mb_songs   — one row per library song looked up (song_key = the lookup's normalized "artist::title"): what MusicBrainz
               matched (artist, title, album), the recording's first release, MBIDs, genres, found or not.
  mb_artists — one row per library artist: canonical name, MBID, country, area, type, gender, life span, genres.
The crawler sends each result as it is found (batched); backfill() sends everything looked up before this existed.
The local SQLite file is only the enricher's lookup scratch until it is retired.
"""
import json
import re
import sqlite3
import threading
import time
import urllib.request

from storage import hosted_db

try:
    import config
    DB_PATH = config.MB_CACHE_DB
except Exception:                                    # pragma: no cover
    DB_PATH = "musicbrainz_cache.db"

BATCH = 200
_buf = {"songs": [], "artists": []}
_lock = threading.Lock()
_last = [time.time()]


def norm(s):
    return re.sub(r"[^\w\s]", "", (s or "").lower()).strip()


def song_key(artist, title):
    return f"{norm(artist)}::{norm(title)}"[:190]


def _first_rec(raw):
    try:
        recs = (json.loads(raw or "{}") or {}).get("recordings") or []
        return recs[0] if recs else {}
    except Exception:
        return {}


def song_row(query_key, raw_artist, raw_title, raw_album, c_artist, c_title, c_album, release_date, rec_mbid, rel_mbid, genres,
             found, raw_json):
    rec = _first_rec(raw_json) if found else {}
    credit = (rec.get("artist-credit") or [{}])[0] if rec else {}
    return {"song_key": (query_key or song_key(raw_artist, raw_title))[:190], "raw_artist": raw_artist, "raw_title": raw_title,
            "raw_album": raw_album, "artist": c_artist, "title": c_title, "album": c_album,
            "first_release": (rec.get("first-release-date") or "")[:16], "release_date": (release_date or "")[:16],
            "recording_mbid": rec_mbid or None, "release_mbid": rel_mbid or None,
            "artist_mbid": ((credit.get("artist") or {}).get("id") if isinstance(credit, dict) else None) or None,
            "genres": genres if isinstance(genres, str) else json.dumps(genres or []), "found": 1 if found else 0,
            "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def song_from_cache(raw_artist, raw_title, raw_album=""):
    """The row for a song the enricher just looked up (read back from its cache)."""
    qk = song_key(raw_artist, raw_title)
    with sqlite3.connect(DB_PATH, timeout=60) as c:
        r = c.execute("SELECT query_key, artist, title, album, release_date, recording_mbid, release_mbid, genres, found, raw_json "
                      "FROM recording_cache WHERE query_key = ?", (f"{norm(raw_artist)}::{norm(raw_title)}",)).fetchone()
    if not r:
        return None
    return song_row(qk, raw_artist, raw_title, raw_album, r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9])


def artist_row(raw_name, art, found):
    art = art or {}
    ls, area = art.get("life-span") or {}, art.get("area") or {}
    tags = sorted((art.get("genres") or art.get("tags") or []), key=lambda t: -(t.get("count") or 0))
    return {"artist_key": norm(raw_name)[:190], "raw_name": raw_name, "name": art.get("name") or raw_name,
            "sort_name": art.get("sort-name"), "mbid": art.get("id") or None, "country": art.get("country"),
            "area": area.get("name"), "type": art.get("type"), "gender": art.get("gender"),
            "begin_date": (ls.get("begin") or "")[:16] or None, "end_date": (ls.get("end") or "")[:16] or None,
            "ended": 1 if ls.get("ended") else 0, "disambiguation": art.get("disambiguation"),
            "genres": json.dumps([t.get("name") for t in tags[:8] if t.get("name")]), "found": 1 if found else 0,
            "looked_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def mbid_from_songs(name):
    """An artist's MBID from songs already matched for them (the credit on the recording) — exact, no search needed."""
    k = norm(name)
    if not k:
        return None
    with sqlite3.connect(DB_PATH, timeout=60) as c:
        rows = c.execute("SELECT raw_json FROM recording_cache WHERE found = 1 AND lower(artist) = lower(?) LIMIT 20", (name,)).fetchall()
    for (raw,) in rows:
        for cr in (_first_rec(raw).get("artist-credit") or []):
            if isinstance(cr, dict) and norm(cr.get("name")) == k and (cr.get("artist") or {}).get("id"):
                return cr["artist"]["id"]
    return None


def lookup_artist(enricher, name):
    """{row} for one artist: by the MBID its matched songs carry, else a search that must match the name closely."""
    mbid = mbid_from_songs(name)
    art = None
    if mbid:
        art = enricher._make_request(f"artist/{mbid}", {"inc": "genres+tags"})
    if not art:
        q = (name or "").replace('"', '\\"')
        data = enricher._make_request("artist", {"query": f'artist:"{q}"', "limit": 5}) or {}
        k = norm(name)
        for a in data.get("artists") or []:
            names = {norm(a.get("name")), norm(a.get("sort-name"))} | {norm(x.get("name")) for x in a.get("aliases") or []}
            if int(a.get("score") or 0) >= 90 and k in names:
                art = a
                break
    return artist_row(name, art, bool(art))


# ------------------------------------------------------------------ sending
def _post(payload):
    s = hosted_db._settings()
    if not s.get("GATEWAY_TOKEN"):
        raise RuntimeError("no gateway token")
    url = f"{(s.get('SITE_URL') or 'https://library.like.audio').rstrip('/')}/_api/charts.php?action=mb_put"
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), method="POST",
                                 headers={"X-Crate-Token": s["GATEWAY_TOKEN"], "Content-Type": "application/json",
                                          "User-Agent": "CrateDigging-app"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read().decode())
    if "songs" not in out:
        raise RuntimeError(str(out)[:200])
    return out


def add(kind, row):
    if not row:
        return
    with _lock:
        _buf[kind].append(row)
        due = len(_buf["songs"]) + len(_buf["artists"]) >= BATCH or time.time() - _last[0] > 30
    if due:
        flush()


def flush():
    """Send what is waiting; on failure it stays waiting (retried on the next flush)."""
    with _lock:
        songs, artists = _buf["songs"][:], _buf["artists"][:]
        _buf["songs"].clear(); _buf["artists"].clear()
        _last[0] = time.time()
    if not songs and not artists:
        return 0
    try:
        _post({"songs": songs, "artists": artists})
        return len(songs) + len(artists)
    except Exception as e:
        print(f"[remote_mb] send failed, kept for retry: {e}", flush=True)
        with _lock:
            _buf["songs"][:0] = songs; _buf["artists"][:0] = artists
        return 0


def remote_keys(kind):
    """Every key the site already holds (kind 'songs' or 'artists')."""
    out, after = set(), ""
    while True:
        d = hosted_db.charts_call("mb_keys", ttl=0, kind=kind, after=after)
        if d is None:
            raise RuntimeError("site not reachable")
        ks = d.get("keys") or []
        out |= set(ks)
        if len(ks) < 20000:
            return out
        after = ks[-1]


def backfill():
    """Send every song looked up before this existed (from the lookup cache, with the crawler's raw names)."""
    have = remote_keys("songs")
    raw = {}
    with sqlite3.connect(DB_PATH, timeout=60) as c:
        for a, t, al in c.execute("SELECT raw_artist, raw_title, raw_album FROM mb_song_analysis"):
            raw.setdefault(f"{norm(a)}::{norm(t)}", (a, t, al))
        rows = c.execute("SELECT query_key, artist, title, album, release_date, recording_mbid, release_mbid, genres, found, raw_json "
                         "FROM recording_cache").fetchall()
    sent = 0
    batch = []
    for r in rows:
        qk = (r[0] or "")[:190]
        if not qk or qk in have:
            continue
        ra, rt, ral = raw.get(r[0], (r[1], r[2], r[3]))
        batch.append(song_row(qk, ra, rt, ral, r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9]))
        if len(batch) >= 300:
            _post({"songs": batch, "artists": []}); sent += len(batch); batch = []
    if batch:
        _post({"songs": batch, "artists": []}); sent += len(batch)
    return sent
