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
Build one  <pos> - <artist> - <title>.album.json  per vinyl record, in
  record collection/Shelf NN/albums/

Each sidecar holds the shelf reading (artist/title/catalog/spine text/confidence), the
MusicBrainz match from xref_musicbrainz.py, the full track listing of that release
(MusicBrainz, through the shared ~1 req/s limiter) and the lyrics of every track
(LRCLIB via lyrics_service, cached in musicbrainz_cache.db).

Safe to re-run: track listings and lyrics are cached, so a re-run only fetches what is new
(e.g. after xref_musicbrainz.py matches more records). Shelf files are only read.

Usage: python3 record_album_sidecars.py [--no-lyrics] [--shelf "Shelf 05"]
"""

import glob
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

import requests

from ingest.musicbrainz import mb_rate_limit
from ingest import lyrics_service
from ingest.musicbrainz.musicbrainz_enricher import USER_AGENT

BASE_DIR = config.PROJECT_ROOT
REC_DIR = os.path.join(BASE_DIR, "record collection")
DB_PATH = os.path.join(BASE_DIR, "musicbrainz_cache.db")
MB_RELEASE_URL = "https://musicbrainz.org/ws/2/release/"
LYRICS_GAP = 0.6          # seconds between uncached LRCLIB calls (be polite)

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})


def db():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.execute("CREATE TABLE IF NOT EXISTS release_tracklist_cache "
              "(release_mbid TEXT PRIMARY KEY, raw_json TEXT, fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    return c


def fetch_release(mbid):
    with db() as c:
        row = c.execute("SELECT raw_json FROM release_tracklist_cache WHERE release_mbid=?", (mbid,)).fetchone()
        if row:
            return json.loads(row[0])
    for attempt in range(4):
        mb_rate_limit.acquire()
        try:
            r = session.get(MB_RELEASE_URL + mbid,
                            params={"inc": "recordings artist-credits labels", "fmt": "json"}, timeout=30)
        except requests.RequestException:
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code == 200:
            body = r.json()
            with db() as c:
                c.execute("INSERT OR REPLACE INTO release_tracklist_cache (release_mbid, raw_json) VALUES (?,?)",
                          (mbid, json.dumps(body)))
            return body
        if r.status_code in (429, 503):
            mb_rate_limit.penalize(2 * (attempt + 1))
            time.sleep(2 * (attempt + 1))
            continue
        return None   # 404 etc.
    return None


def credit_name(ac):
    return "".join((x.get("name") or "") + (x.get("joinphrase") or "") for x in (ac or [])).strip()


def tracklist(release):
    out = []
    for m in release.get("media") or []:
        side_fmt = m.get("format")
        for t in m.get("tracks") or []:
            rec = t.get("recording") or {}
            ms = t.get("length") or rec.get("length")
            out.append({
                "disc": m.get("position"), "format": side_fmt,
                "number": t.get("number"), "position": t.get("position"),
                "title": t.get("title") or rec.get("title"),
                "artist": credit_name(t.get("artist-credit") or rec.get("artist-credit")),
                "length": f"{ms // 60000}:{(ms // 1000) % 60:02d}" if ms else None,
                "length_ms": ms, "recording_mbid": rec.get("id"),
            })
    return out


_last_lyrics_call = 0.0


def lyrics_for(artist, title, album, length_ms):
    global _last_lyrics_call
    key = f"{lyrics_service.clean_key(artist or '')}::{lyrics_service.clean_key(title or '')}"
    with sqlite3.connect(lyrics_service.DB_PATH, timeout=30) as c:
        lyrics_service.init_lyrics_table()
        cached = c.execute("SELECT 1 FROM lyrics_cache WHERE query_key=?", (key,)).fetchone()
    if not cached:
        wait = LYRICS_GAP - (time.time() - _last_lyrics_call)
        if wait > 0:
            time.sleep(wait)
        _last_lyrics_call = time.time()
    try:
        res = lyrics_service.get_lyrics(artist, title, album, (length_ms / 1000) if length_ms else None)
    except Exception as e:
        return {"found": False, "error": str(e)}
    return {
        "found": bool(res.get("found")),
        "instrumental": bool(res.get("instrumental")),
        "synced_available": bool(res.get("synced_lyrics")),
        "plain_lyrics": res.get("plain_lyrics") or "",
        "synced_lyrics": res.get("synced_lyrics") or "",
        "source": "LRCLIB",
    }


def safe(s, n=60):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", s or "").strip()
    return re.sub(r"\s+", " ", s)[:n].strip() or "unknown"


def main():
    with_lyrics = "--no-lyrics" not in sys.argv
    only = sys.argv[sys.argv.index("--shelf") + 1] if "--shelf" in sys.argv else None
    totals = {"albums": 0, "with_tracklist": 0, "tracks": 0, "lyrics_found": 0}
    for path in sorted(glob.glob(os.path.join(REC_DIR, "Shelf */shelf.json"))):
        folder = os.path.basename(os.path.dirname(path))
        if only and folder != only:
            continue
        with open(path, encoding="utf-8") as f:
            shelf = json.load(f)
        out_dir = os.path.join(os.path.dirname(path), "albums")
        os.makedirs(out_dir, exist_ok=True)
        written = set()
        for a in shelf.get("albums") or []:
            mb = a.get("musicbrainz") if isinstance(a.get("musicbrainz"), dict) else {}
            mbid = mb.get("release_mbid") if mb.get("match") == "matched" else None
            side = {
                "type": "vinyl_record",
                "shelf": shelf.get("shelf") or folder,
                "position": a.get("position"),
                "location": f"{shelf.get('shelf') or folder}, #{a.get('position')} of {len(shelf.get('albums') or [])} from the left",
                "artist": a.get("artist"), "title": a.get("title"),
                "catalog_number": a.get("catalog_number"), "label": a.get("label"),
                "confidence": a.get("confidence"), "spine_text": a.get("spine_text"),
                "notes": a.get("notes"), "photo": a.get("photo"),
                "user_edited": bool(a.get("user_edited")),
                "musicbrainz": mb or None,
                "release": None, "tracks": [],
                "tracklist_status": "", "generated_at": datetime.now().isoformat(timespec="seconds"),
            }
            if not mbid:
                side["tracklist_status"] = ("possible MusicBrainz match only - confirm it first" if mb.get("match") == "possible"
                                            else "no MusicBrainz match yet")
            else:
                rel = fetch_release(mbid)
                if not rel:
                    side["tracklist_status"] = "MusicBrainz release could not be fetched (re-run later)"
                else:
                    side["release"] = {
                        "mbid": mbid, "title": rel.get("title"), "artist": credit_name(rel.get("artist-credit")),
                        "date": rel.get("date"), "country": rel.get("country"),
                        "labels": [{"name": (li.get("label") or {}).get("name"), "catalog_number": li.get("catalog-number")}
                                   for li in rel.get("label-info") or []],
                        "media": [{"position": m.get("position"), "format": m.get("format"), "track_count": m.get("track-count")}
                                  for m in rel.get("media") or []],
                        "url": f"https://musicbrainz.org/release/{mbid}",
                    }
                    side["tracks"] = tracklist(rel)
                    side["tracklist_status"] = f"{len(side['tracks'])} tracks from MusicBrainz"
                    totals["with_tracklist"] += 1
                    totals["tracks"] += len(side["tracks"])
                    if with_lyrics:
                        for t in side["tracks"]:
                            t["lyrics"] = lyrics_for(t["artist"] or side["release"]["artist"], t["title"],
                                                     rel.get("title"), t["length_ms"])
                            if t["lyrics"]["found"]:
                                totals["lyrics_found"] += 1
            name = f"{int(a.get('position') or 0):03d} - {safe(a.get('artist'))} - {safe(a.get('title'))}.album.json"
            tmp = os.path.join(out_dir, "." + name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(side, f, indent=2, ensure_ascii=False)
            os.replace(tmp, os.path.join(out_dir, name))
            written.add(name)
            totals["albums"] += 1
            print(f"{folder} #{a.get('position'):>3} {side['tracklist_status'][:40]:40} {a.get('artist')} - {a.get('title')}", flush=True)
        # drop sidecars of records that no longer exist at that position/name (e.g. after a re-transcription)
        for old in os.listdir(out_dir):
            if old.endswith(".album.json") and old not in written:
                os.remove(os.path.join(out_dir, old))
    print(json.dumps(totals))


if __name__ == "__main__":
    main()
