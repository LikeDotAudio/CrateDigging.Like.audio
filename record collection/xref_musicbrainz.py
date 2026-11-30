#!/usr/bin/env python3
"""Cross-reference shelf.json spine readings against MusicBrainz releases.

Adds a "musicbrainz" block to every album in each "Shelf NN/shelf.json" and
writes collection.json (all shelves) next to this script.

Usage: python3 xref_musicbrainz.py [--force]   (--force re-queries albums already matched)
"""
import difflib
import glob
import json
import os
import re
import sqlite3
import sys
import time

import requests

# machine-wide MusicBrainz limiter shared with the library crawler (lives one folder up)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.musicbrainz import mb_rate_limit
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, ".mb_release_cache.db")
API = "https://musicbrainz.org/ws/2/release/"
UA = "RecordShelfXref/1.0 ( https://musicbrainz.org )"
INTERVAL = 2.0  # another MusicBrainz crawler shares this IP; stay well under 1 req/s combined

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "application/json"})
_last = 0.0

db = sqlite3.connect(CACHE)
db.execute("CREATE TABLE IF NOT EXISTS q (query TEXT PRIMARY KEY, body TEXT)")


def search(query):
    global _last
    row = db.execute("SELECT body FROM q WHERE query=?", (query,)).fetchone()
    if row:
        return json.loads(row[0])
    for attempt in range(6):
        wait = INTERVAL - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        mb_rate_limit.acquire()
        _last = time.time()
        try:
            r = session.get(API, params={"query": query, "fmt": "json", "limit": 10}, timeout=30)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 200:
            body = r.json()
            db.execute("INSERT OR REPLACE INTO q VALUES (?,?)", (query, json.dumps(body)))
            db.commit()
            return body
        if r.status_code in (503, 429):
            mb_rate_limit.penalize(5 * (attempt + 1))
            time.sleep(5 * (attempt + 1))
            continue
        return {"releases": []}
    return {"releases": []}


def esc(s):
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"^the\s+", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.9
    return difflib.SequenceMatcher(None, a, b).ratio()


def credit(rel):
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in rel.get("artist-credit", []))


def summarize(rel, how, conf):
    li = (rel.get("label-info") or [{}])[0]
    return {
        "match": conf,
        "matched_by": how,
        "release_mbid": rel["id"],
        "release_group_mbid": (rel.get("release-group") or {}).get("id"),
        "artist": credit(rel),
        "title": rel.get("title"),
        "date": rel.get("date"),
        "country": rel.get("country"),
        "label": (li.get("label") or {}).get("name"),
        "catalog_number": li.get("catalog-number"),
        "format": ", ".join(m.get("format", "") or "" for m in rel.get("media", [])),
        "url": "https://musicbrainz.org/release/" + rel["id"],
    }


def pick(releases, artist, title, catno=None):
    best, best_s = None, 0.0
    for rel in releases:
        ts = sim(title, rel.get("title")) if title else 0.5
        as_ = sim(artist, credit(rel)) if artist else 0.5
        cs = 0.0
        if catno:
            cats = [norm(li.get("catalog-number")) for li in rel.get("label-info", []) or []]
            cs = 1.0 if norm(catno) in cats else 0.0
        vinyl = any("vinyl" in (m.get("format") or "").lower() for m in rel.get("media", []))
        s = 0.45 * ts + 0.35 * as_ + 0.3 * cs + (0.05 if vinyl else 0) + rel.get("score", 0) / 1000
        if s > best_s:
            best, best_s = rel, s
    return best, best_s


def lookup(a):
    artist, title, catno = a.get("artist"), a.get("title"), a.get("catalog_number")
    if catno:
        q = f'catno:"{esc(catno)}"'
        if artist:
            q += f' AND artist:"{esc(artist)}"'
        rels = search(q).get("releases", [])
        if not rels and artist:
            rels = search(f'catno:"{esc(catno)}"').get("releases", [])
        rel, s = pick(rels, artist, title, catno)
        if rel and s >= 0.75:
            return summarize(rel, "catalog_number", "matched")
    if title:
        q = f'release:"{esc(title)}"' + (f' AND artist:"{esc(artist)}"' if artist else "")
        rels = search(q).get("releases", [])
        if not rels and artist:  # classical: composer may not be the credited artist
            rels = search(f"{esc(artist)} {esc(title)}").get("releases", [])
        rel, s = pick(rels, artist, title)
        if rel:
            ts, as_ = sim(title, rel.get("title")), sim(artist, credit(rel)) if artist else 0
            if ts >= 0.8 and (as_ >= 0.7 or not artist):
                return summarize(rel, "artist_title", "matched")
            if ts >= 0.6:
                return summarize(rel, "artist_title", "possible")
    return {"match": "none"}


def main():
    force = "--force" in sys.argv
    collection = []
    for path in sorted(glob.glob(os.path.join(HERE, "Shelf */shelf.json"))):
        with open(path) as f:
            shelf = json.load(f)
        for a in shelf["albums"]:
            if not force and a.get("musicbrainz", {}).get("match") == "matched":
                continue
            if not (a.get("title") or a.get("catalog_number")):
                a["musicbrainz"] = {"match": "none", "reason": "spine unreadable"}
                continue
            a["musicbrainz"] = lookup(a)
            print(f'{shelf["shelf"]} #{a["position"]:>3} {a["musicbrainz"]["match"]:8} '
                  f'{a.get("artist")} - {a.get("title")}', flush=True)
        counts = {}
        for a in shelf["albums"]:
            m = a.get("musicbrainz", {}).get("match", "none")
            counts[m] = counts.get(m, 0) + 1
        shelf["musicbrainz_summary"] = counts
        with open(path, "w") as f:
            json.dump(shelf, f, indent=2, ensure_ascii=False)
        collection.append(shelf)
    with open(os.path.join(HERE, "collection.json"), "w") as f:
        json.dump({"shelves": collection,
                   "total_records": sum(s["record_count"] for s in collection)},
                  f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
