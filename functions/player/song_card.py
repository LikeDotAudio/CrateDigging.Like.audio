"""
Song card — everything known about one song, for the card that opens when a song is clicked (player, lists).

GET  /api/song_card?artist=&title=&album=&path=&duration=
     library row · MusicBrainz (everything the crawler stored: recording, credits, releases, tags) · lyrics ·
     radio cue points. A song MusicBrainz hasn't been asked about yet goes to the FRONT of the crawler's queue
     (mb_priority) and comes back as mb.status = "queued"; the card asks again a few seconds later.
GET  /api/song_cues?key=…            the saved cue points of one song (the player uses them)
POST /api/song_cues {key, path, cues}  save cue points (seconds)

Cue points, the way radio automation keeps them:
  cue_in    where the song starts (leading silence skipped)
  intro     end of the instrumental intro (vocals start) — the "ramp" a presenter talks over
  fade_in   seconds of fade at cue_in (0 = none)
  fade_out  where the ending (fade) begins
  segue     the transition point: the next song starts here (EOM / mix point)
  cue_out   where the song ends (trailing silence cut)
  ending    "fade" or "cold" (a cold ending stops on the beat: the segue sits right at the end)
"""
import json
import os
import re
import sqlite3
import time

from flask import Blueprint, jsonify, request

import config

bp = Blueprint("song_card", __name__)
MB_DB = os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db")
CUES_DB = os.path.join(config.PROJECT_ROOT, "data", "databases", "song_cues.db")
CUE_FIELDS = ("cue_in", "intro", "fade_in", "fade_out", "segue", "cue_out")


def song_key(artist, title):
    """Same key as the MusicBrainz crawler (normalize_song_key)."""
    a = re.sub(r"[^\w\s]", "", (artist or "").lower()).strip()
    t = re.sub(r"^[0-9]+[-\s.]+", "", (title or "").lower()).strip()
    t = re.sub(r"[^\w\s]", "", t).strip()
    return f"{a}::{t}"


# ---------------------------------------------------------------- cues
def _cdb():
    os.makedirs(os.path.dirname(CUES_DB), exist_ok=True)
    c = sqlite3.connect(CUES_DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS song_cues (song_key TEXT PRIMARY KEY, path TEXT, cue_in REAL, intro REAL,
                 fade_in REAL, fade_out REAL, segue REAL, cue_out REAL, ending TEXT, auto INTEGER, updated_at REAL)""")
    return c


def get_cues(key):
    with _cdb() as c:
        r = c.execute("SELECT * FROM song_cues WHERE song_key = ?", (key,)).fetchone()
    return dict(r) if r else None


def save_cues(key, path, cues, auto=False):
    vals = []
    for f in CUE_FIELDS:
        v = cues.get(f)
        vals.append(round(float(v), 2) if v not in (None, "") else None)
    ending = cues.get("ending") if cues.get("ending") in ("fade", "cold") else None
    with _cdb() as c:
        if auto and c.execute("SELECT auto FROM song_cues WHERE song_key = ? AND auto = 0", (key,)).fetchone():
            return get_cues(key)                       # never overwrite points someone set by hand with guesses
        c.execute("INSERT OR REPLACE INTO song_cues VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (key, path or "", *vals, ending, 1 if auto else 0, time.time()))
    return get_cues(key)


# ---------------------------------------------------------------- MusicBrainz (what the crawler stored)
def request_priority(artist, title, album=""):
    """Front of the crawler's queue (same table as mb_library_crawler.request_priority)."""
    if config.READ_ONLY:
        return
    with sqlite3.connect(MB_DB, timeout=30) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS mb_priority (artist TEXT, title TEXT, album TEXT,
                     requested_at REAL, PRIMARY KEY (artist, title))""")
        c.execute("INSERT OR REPLACE INTO mb_priority VALUES (?,?,?,?)", (artist or "", title or "", album or "", time.time()))


def _mb(artist, title, album):
    key = song_key(artist, title)
    out = {"status": "unknown"}
    try:
        c = sqlite3.connect(MB_DB, timeout=10)
        c.row_factory = sqlite3.Row
        an = c.execute("SELECT * FROM mb_song_analysis WHERE (raw_artist = ? AND raw_title = ?) OR "
                       "(lower(canonical_artist) = lower(?) AND lower(canonical_title) = lower(?)) ORDER BY match_found DESC LIMIT 1",
                       (artist, title, artist, title)).fetchone()
        rc = c.execute("SELECT * FROM recording_cache WHERE query_key = ? ORDER BY found DESC LIMIT 1", (key,)).fetchone()
        if not rc and an and an["recording_mbid"]:
            rc = c.execute("SELECT * FROM recording_cache WHERE recording_mbid = ? LIMIT 1", (an["recording_mbid"],)).fetchone()
        rel = None
        rid = (an and an["release_mbid"]) or (rc and rc["release_mbid"])
        if rid:
            rel = c.execute("SELECT raw_json FROM mb_release_cache WHERE mbid = ?", (rid,)).fetchone()
            tl = c.execute("SELECT raw_json FROM release_tracklist_cache WHERE release_mbid = ?", (rid,)).fetchone()
        else:
            tl = None
        c.close()
    except sqlite3.Error as e:
        return {"status": "error", "error": str(e)}
    if not an and not rc:
        return {"status": "missing"}
    src = dict(an) if an else {}
    out.update(status="found" if (src.get("match_found") or (rc and rc["found"])) else "not_found",
               artist=src.get("canonical_artist") or (rc and rc["artist"]), title=src.get("canonical_title") or (rc and rc["title"]),
               album=src.get("canonical_album") or (rc and rc["album"]), release_date=src.get("release_date") or (rc and rc["release_date"]),
               recording_mbid=src.get("recording_mbid") or (rc and rc["recording_mbid"]),
               release_mbid=rid, genres=json.loads(src.get("genres") or (rc and rc["genres"]) or "[]"),
               analyzed_at=src.get("analyzed_at"))
    raw = {}
    try:
        raw = json.loads(rc["raw_json"]) if rc and rc["raw_json"] else {}
    except Exception:
        raw = {}
    recs = raw.get("recordings") or []
    rec = next((r for r in recs if r.get("id") == out.get("recording_mbid")), recs[0] if recs else None)
    if rec:
        out["recording"] = {
            "title": rec.get("title"), "length_s": (rec.get("length") or 0) / 1000 or None, "score": rec.get("score"),
            "disambiguation": rec.get("disambiguation"), "first_release_date": rec.get("first-release-date"),
            "isrcs": rec.get("isrcs") or [],
            "tags": sorted(({"name": t.get("name"), "count": t.get("count")} for t in rec.get("tags") or []), key=lambda t: -(t["count"] or 0)),
            "artists": [{"name": a.get("name"), "id": (a.get("artist") or {}).get("id"),
                         "disambiguation": (a.get("artist") or {}).get("disambiguation"),
                         "aliases": [x.get("name") for x in (a.get("artist") or {}).get("aliases") or []][:8],
                         "joinphrase": a.get("joinphrase", "")} for a in rec.get("artist-credit") or []],
            "releases": [{"id": r.get("id"), "title": r.get("title"), "date": r.get("date"), "country": r.get("country"),
                          "status": r.get("status"),
                          "type": ((r.get("release-group") or {}).get("primary-type")),
                          "secondary": ((r.get("release-group") or {}).get("secondary-types") or []),
                          "formats": [m.get("format") for m in r.get("media") or [] if m.get("format")],
                          "track": next((f"{m.get('position')}-{(m.get('track') or [{}])[0].get('number')}" for m in r.get("media") or [] if m.get("track")), None)}
                         for r in rec.get("releases") or []][:40],
            "other_matches": [{"id": r.get("id"), "title": r.get("title"), "score": r.get("score"),
                               "artist": " ".join(a.get("name", "") + a.get("joinphrase", "") for a in r.get("artist-credit") or [])}
                              for r in recs if r is not rec][:5],
        }
    for name, row in (("release", rel), ("tracklist", tl)):
        try:
            if row and row[0]:
                d = json.loads(row[0])
                if name == "release":
                    out["release"] = {"title": d.get("title"), "date": d.get("date"), "country": d.get("country"),
                                      "barcode": d.get("barcode"), "status": d.get("status"),
                                      "labels": [{"name": (l.get("label") or {}).get("name"), "catalog": l.get("catalog-number")}
                                                 for l in d.get("label-info") or []]}
                else:
                    out["tracklist"] = [{"pos": t.get("position") or t.get("number"), "title": t.get("title"),
                                         "length_s": (t.get("length") or 0) / 1000 or None}
                                        for m in d.get("media") or [] for t in m.get("tracks") or []][:60]
        except Exception:
            pass
    return out


# ---------------------------------------------------------------- library + lyrics
def _library(artist, title, path):
    try:
        from functions.library import library_view as lv
        tracks, _ = lv.get_tracks()
    except Exception:
        return None
    df = tracks
    hit = None
    if path:
        m = df[(df["HDD Path"] == path)]
        if len(m):
            hit = m.iloc[0]
    if hit is None and title:
        m = df[(df["Song Title"].str.lower() == title.lower()) & (df["Artist"].map(lv.artist_key) == lv.artist_key(artist))]
        if len(m):
            hit = m.iloc[0]
    if hit is None:
        return None
    keep = ("id", "Song Title", "Artist", "Album", "Category", "Status", "Format", "HDD Path", "GDrive Path", "HDD Size (MB)",
            "GDrive Size (MB)", "Date Added", "Duplicate Copies", "Has Lyrics", "MBID", "Show Name", "Sidecar")
    def plain(v):                                     # numpy numbers → plain JSON values
        if str(v) == "nan":
            return None
        return v.item() if hasattr(v, "item") else v
    return {k: plain(hit.get(k)) for k in keep if k in hit}


def _lyrics(artist, title, album, duration):
    try:
        from functions.enrichment import lyrics_service
        d = lyrics_service.get_lyrics(artist, title, album, duration)
        return {"found": bool(d.get("found")), "synced": d.get("synced_lyrics") or "", "plain": d.get("plain_lyrics") or "",
                "offset": d.get("sync_offset") or 0}
    except Exception as e:
        return {"found": False, "error": str(e)[:120]}


# ---------------------------------------------------------------- API
@bp.route("/api/song_card")
def api_song_card():
    a = request.args
    artist, title, album = a.get("artist", "").strip(), a.get("title", "").strip(), a.get("album", "").strip()
    path = a.get("path", "").strip()
    try:
        duration = float(a.get("duration") or 0) or None
    except ValueError:
        duration = None
    m = re.match(r"^(.+?)\s+-\s+(.+)$", title)          # a file named "Artist - Title" with poor tags
    if m and (not artist or artist.lower() in m.group(1).lower() or not _mb(artist, title, album).get("recording")):
        guess = (m.group(1).strip(), m.group(2).strip())
    else:
        guess = None
    lib = _library(artist, title, path)
    mb = _mb(artist, title, album)
    if mb["status"] in ("missing", "not_found") and guess:      # bad tags: try "Artist - Title" from the name
        g = _mb(*guess, album)
        if g["status"] != "missing" or mb["status"] == "missing":
            mb = g
        else:
            mb = {"status": "missing"}                          # ask the crawler for the guessed names
    if mb["status"] == "missing":                       # click → front of the crawler's queue, so it shows up fast
        try:
            a2, t2 = guess or (artist, title)
            request_priority(a2, t2, album)
            mb = {"status": "queued"}
        except Exception as e:
            mb = {"status": "error", "error": str(e)[:120]}
    lyr = _lyrics(*(guess or (artist, title)), album, duration)
    if not lyr.get("found") and guess:
        lyr = _lyrics(artist, title, album, duration)
    key = song_key(*(guess or (artist, title)))
    try:
        from functions.online.discogs_stream import appears_on
        comps = appears_on(*(guess or (artist, title)))
    except Exception:
        comps = []
    try:
        from functions.online.awards import awards_for
        won = awards_for(*(guess or (artist, title)))
    except Exception:
        won = []
    try:                                                   # ▶ plays and ⏭ skips (the player logs both)
        from functions.db_pg import query_one
        pc = query_one("SELECT play_count FROM cratedigging.play_counts WHERE lower(artist) = lower(%s) AND lower(title) = lower(%s)", (artist, title))
        from functions.player.player_api import skips_for
        listens = {"plays": int((pc or {}).get("play_count") or 0), "skips": skips_for(artist, title)}
    except Exception:
        listens = {"plays": 0, "skips": 0}
    return jsonify({"key": key, "appears_on": comps, "awards": won, "listens": listens, "artist": artist, "title": title, "album": album, "path": path,
                    "library": lib, "musicbrainz": mb, "lyrics": lyr, "cues": get_cues(key)})


@bp.route("/api/song_cues", methods=["GET", "POST"])
def api_song_cues():
    if request.method == "GET":
        artist, title = request.args.get("artist", ""), request.args.get("title", "")
        key = request.args.get("key") or song_key(artist, title)
        cues = get_cues(key)
        m = re.match(r"^(.+?)\s+-\s+(.+)$", title)
        if not cues and not request.args.get("key") and m:      # "Artist - Title" file names (same guess as the card)
            key2 = song_key(m.group(1).strip(), m.group(2).strip())
            cues = get_cues(key2)
            if cues:
                key = key2
        return jsonify({"key": key, "cues": cues})
    d = request.get_json(silent=True) or {}
    if not d.get("key"):
        return jsonify({"error": "key is required"}), 400
    return jsonify({"key": d["key"], "cues": save_cues(d["key"], d.get("path"), d.get("cues") or {}, bool(d.get("auto")))})
