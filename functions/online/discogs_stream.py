"""
📡 Online Stream — paste a Discogs link, get a playlist.

POST /api/discogs/load   {url}        release or master link → release + tracklist (matched to the library)
GET  /api/discogs/saved               playlists made from Discogs links (newest first)
POST /api/discogs/crate  {release_id} save it as CRATE.Discogs.<title> (Playlist Sync can then submit it to YouTube)

Discogs' public API (no key): one request per release, cached forever in data/databases/discogs.db
(a release never changes in a way that matters here), ~1 request/s at most. Per-track artists are used for
compilations ("Various"); Discogs' "(2)" name numbering and "*" name variations are dropped.
"""
import json
import os
import re
import sqlite3
import threading
import time

import requests
from flask import Blueprint, jsonify, request

import config

bp = Blueprint("discogs_stream", __name__)
API = "https://api.discogs.com"
UA = {"User-Agent": "CrateDigging/1.0 +local"}
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "discogs.db")
_gate = {"next": 0.0}
_lock = threading.Lock()


def _db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS releases (id TEXT PRIMARY KEY, kind TEXT, json TEXT, fetched_at REAL)")
    # songs that appear on a compilation (noted when the compilation is loaded) — the song card shows "Appears on"
    c.execute("""CREATE TABLE IF NOT EXISTS appearances (release_id TEXT, compilation TEXT, year TEXT, position TEXT,
                 artist TEXT, title TEXT, artist_key TEXT, title_key TEXT, url TEXT, PRIMARY KEY (release_id, position))""")
    c.execute("CREATE INDEX IF NOT EXISTS app_song ON appearances(artist_key, title_key)")
    c.execute("CREATE TABLE IF NOT EXISTS saved (release_id TEXT PRIMARY KEY, url TEXT, title TEXT, artist TEXT, year TEXT, "
              "thumb TEXT, tracks INTEGER, saved_at REAL, crate TEXT)")
    return c


def parse_url(url):
    m = re.search(r"discogs\.com/(?:[a-z]{2}/)?(?:[^/]+/)?(release|master|label|artist)s?/(\d+)", url or "")
    if not m:
        m2 = re.fullmatch(r"\s*\[?r?(\d+)\]?\s*", url or "")
        return ("release", m2.group(1)) if m2 else (None, None)
    return m.group(1), m.group(2)


def _get(path):
    """GET from Discogs at a gentle pace; answers cached."""
    with _db() as c:
        row = c.execute("SELECT json FROM releases WHERE id = ?", (path,)).fetchone()
    if row:
        return json.loads(row["json"])
    with _lock:
        wait = _gate["next"] - time.time()
        if wait > 0:
            time.sleep(wait)
        _gate["next"] = time.time() + 1.1
    r = requests.get(f"{API}/{path}", headers=UA, timeout=20)
    if r.status_code == 404:
        raise ValueError("Discogs has no such release")
    if r.status_code == 429:
        raise RuntimeError("Discogs is rate-limiting — try again in a minute")
    r.raise_for_status()
    d = r.json()
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO releases VALUES (?,?,?,?)", (path, path.split("/")[0], json.dumps(d), time.time()))
    return d


def _name(a):
    n = re.sub(r"\s*\(\d+\)$", "", (a.get("anv") or a.get("name") or "").strip())
    return n.rstrip("*").strip()


def _artists(lst):
    out = ""
    for a in lst or []:
        out += _name(a) + (f" {a['join'].strip()} " if (a.get("join") or "").strip() not in ("", ",") else (", " if a.get("join") == "," else ""))
    return re.sub(r"\s+", " ", out).strip(" ,&")


def _secs(d):
    m = re.match(r"^(?:(\d+):)?(\d+):(\d{2})$", d or "")
    if not m:
        return None
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def load_label(lid, url=""):
    """A label: its releases (all pages), newest first, one card each."""
    lab = _get(f"labels/{lid}")
    rels, page = [], 1
    while True:
        d = _get(f"labels/{lid}/releases?per_page=100&page={page}")
        rels += d.get("releases") or []
        if page >= (d.get("pagination") or {}).get("pages", 1) or page >= 10:
            break
        page += 1
    out = [{"id": str(r.get("id")), "type": r.get("type") or "release", "title": r.get("title"), "year": r.get("year") or "",
            "format": r.get("format") or "", "catno": r.get("catno") or "", "artist": re.sub(r"\s*\(\d+\)$", "", r.get("artist") or ""),
            "thumb": r.get("thumb") or "", "url": f"https://www.discogs.com/{'master' if r.get('type') == 'master' else 'release'}/{r.get('id')}"}
           for r in rels]
    out.sort(key=lambda r: (-(int(r["year"]) if str(r["year"]).isdigit() else 0), r["title"] or ""))
    imgs = lab.get("images") or []
    label = {"id": str(lab.get("id") or lid), "name": lab.get("name"), "profile": re.sub(r"\[[a-z]\d+\]", "", lab.get("profile") or "")[:500],
             "url": lab.get("uri") or url, "image": imgs[0].get("uri") if imgs else ""}
    with _db() as c:
        c.execute("INSERT INTO saved (release_id, url, title, artist, year, thumb, tracks, saved_at) VALUES (?,?,?,?,?,?,?,?) "
                  "ON CONFLICT(release_id) DO UPDATE SET saved_at = excluded.saved_at",
                  (f"label:{label['id']}", label["url"], label["name"], "🏷 label", "", label["image"] or (out[0]["thumb"] if out else ""), len(out), time.time()))
    return {"kind": "label", "label": label, "releases": out}


def load_artist(aid, url=""):
    """An artist: their own releases (role Main — albums, EPs, singles; masters preferred), newest first."""
    art = _get(f"artists/{aid}")
    rels, page = [], 1
    while page <= 15:
        d = _get(f"artists/{aid}/releases?sort=year&sort_order=desc&per_page=100&page={page}")
        rels += [r for r in d.get("releases") or [] if r.get("role") == "Main"]
        if page >= (d.get("pagination") or {}).get("pages", 1):
            break
        page += 1
    out, seen = [], set()
    for r in rels:
        k = re.sub(r"[^\w]+", "", (r.get("title") or "").lower())
        if k in seen:
            continue
        seen.add(k)
        out.append({"id": str(r.get("id")), "type": r.get("type") or "release", "title": r.get("title"), "year": r.get("year") or "",
                    "format": r.get("format") or ("master" if r.get("type") == "master" else ""), "catno": "",
                    "artist": re.sub(r"\s*\(\d+\)$", "", r.get("artist") or ""), "thumb": r.get("thumb") or "",
                    "url": f"https://www.discogs.com/{'master' if r.get('type') == 'master' else 'release'}/{r.get('id')}"})
    imgs = art.get("images") or []
    info = {"id": str(art.get("id") or aid), "name": re.sub(r"\s*\(\d+\)$", "", art.get("name") or ""),
            "profile": re.sub(r"\[[a-z]=?[^\]]*\]", "", art.get("profile") or "")[:500], "url": art.get("uri") or url,
            "image": imgs[0].get("uri") if imgs else ""}
    with _db() as c:
        c.execute("INSERT INTO saved (release_id, url, title, artist, year, thumb, tracks, saved_at) VALUES (?,?,?,?,?,?,?,?) "
                  "ON CONFLICT(release_id) DO UPDATE SET saved_at = excluded.saved_at",
                  (f"artist:{info['id']}", info["url"], info["name"], "🎤 artist", "", info["image"] or (out[0]["thumb"] if out else ""), len(out), time.time()))
    return {"kind": "artist", "label": info, "releases": out}


def combine(urls, title):
    """Several releases as one playlist (each tracklist read once, cached); repeats left out; each song keeps its album."""
    seen, tracks, comp_any = set(), [], False
    for u in urls[:200]:
        try:
            d = load(u, remember=False)
        except Exception:
            continue
        rel = d["release"]
        comp_any = comp_any or rel.get("compilation")
        for t in d["tracks"]:
            k = re.sub(r"[^\w]+", "", (t["artist"] + "|" + t["title"]).lower())
            if not t["title"] or k in seen:
                continue
            seen.add(k)
            tracks.append(dict(t, section=f"{rel['title']}{' (' + str(rel['year']) + ')' if rel.get('year') else ''}",
                               on=f"{rel['title']} · {t['position']}", album=("" if rel.get("compilation") else rel["title"])))
    return {"release": {"id": f"set-{abs(hash(tuple(urls))) % 10**8}", "url": "", "title": title, "artist": "", "year": "", "labels": [],
                        "formats": [f"{len(urls)} releases"], "genres": [], "cover": "", "thumb": "", "compilation": comp_any, "multi": True},
            "tracks": tracks, "have": sum(1 for t in tracks if t.get("in_library"))}


def label_playlist(lid):
    """Every release of a label as one playlist (each tracklist read once, cached); repeats left out."""
    lab = load_label(lid)
    seen, tracks = set(), []
    for r in lab["releases"]:
        try:
            d = load(r["url"], remember=False)
        except Exception:
            continue
        for t in d["tracks"]:
            k = re.sub(r"[^\w]+", "", (t["artist"] + "|" + t["title"]).lower())
            if not t["title"] or k in seen:
                continue
            seen.add(k)
            tracks.append(dict(t, section=f"{d['release']['title']}{' (' + str(d['release']['year']) + ')' if d['release'].get('year') else ''}",
                               on=f"{d['release']['title']} · {t['position']}"))
    L = lab["label"]
    rel = {"id": f"label-{L['id']}", "url": L["url"], "title": f"{L['name']} — every release", "artist": "Various",
           "year": "", "labels": [L["name"]], "formats": [f"{len(lab['releases'])} releases"], "genres": [], "cover": L["image"] or
           (lab["releases"][0]["thumb"] if lab["releases"] else ""), "thumb": "", "compilation": True, "label_id": L["id"]}
    return {"release": rel, "tracks": tracks, "have": sum(1 for t in tracks if t.get("in_library"))}


def load(url, remember=True):
    kind, rid = parse_url(url)
    if not rid:
        raise ValueError("That doesn't look like a Discogs release, master or label link")
    if kind == "label":
        return load_label(rid, url)
    if kind == "artist":
        return load_artist(rid, url)
    if kind == "master":
        master = _get(f"masters/{rid}")
        rid = str(master.get("main_release") or rid)
    d = _get(f"releases/{rid}")
    rel_artist = _artists(d.get("artists"))
    tracks = []

    def add(t, parent_title=None):
        if t.get("type_") == "heading":
            return
        if t.get("type_") == "index" and t.get("sub_tracks"):
            for st in t["sub_tracks"]:
                add(st, t.get("title"))
            return
        artist = _artists(t.get("artists")) or (rel_artist if rel_artist.lower() != "various" else "")
        title = re.sub(r"\s+", " ", t.get("title") or "").strip()
        tracks.append({"position": t.get("position") or "", "artist": artist, "title": title,
                       "duration": t.get("duration") or "", "duration_s": _secs(t.get("duration")),
                       "section": parent_title or ""})
    for t in d.get("tracklist") or []:
        add(t)
    from functions.online import world_charts as wc        # same library matching as the charts
    wc._match(tracks)
    imgs = d.get("images") or []
    descs = [x.lower() for f in d.get("formats") or [] for x in (f.get("descriptions") or [])]
    is_comp = "compilation" in descs or rel_artist.lower() == "various" or \
        len({t["artist"].lower() for t in tracks if t["artist"]}) > max(2, len(tracks) // 3)
    rel = {"id": str(d.get("id")), "url": d.get("uri") or url, "title": d.get("title"), "artist": rel_artist,
           "year": d.get("year") or d.get("released"), "country": d.get("country"),
           "labels": [f"{_name(l)}{' · ' + l['catno'] if l.get('catno') and l['catno'] != 'none' else ''}" for l in d.get("labels") or []],
           "formats": [" ".join([f.get("name", "")] + (f.get("descriptions") or [])) for f in d.get("formats") or []],
           "genres": (d.get("genres") or []) + (d.get("styles") or []),
           "cover": (imgs[0].get("uri") if imgs else None) or d.get("thumb"), "thumb": d.get("thumb"),
           "notes": (d.get("notes") or "")[:600], "compilation": is_comp}
    if is_comp:                                            # every song is noted as appearing on this compilation
        k = lambda x: re.sub(r"[^\w]+", "", (x or "").lower())
        with _db() as c:
            c.executemany("INSERT OR REPLACE INTO appearances VALUES (?,?,?,?,?,?,?,?,?)",
                          [(rel["id"], rel["title"], str(rel["year"] or ""), t["position"], t["artist"], t["title"],
                            k(re.split(r",| & | feat\.? | ft\.? ", t["artist"])[0]), k(t["title"]), rel["url"]) for t in tracks if t["title"]])
    if remember:                                          # only links pasted in go to "Recent"
        with _db() as c:
            c.execute("INSERT INTO saved (release_id, url, title, artist, year, thumb, tracks, saved_at) VALUES (?,?,?,?,?,?,?,?) "
                      "ON CONFLICT(release_id) DO UPDATE SET saved_at = excluded.saved_at",
                      (rel["id"], url, rel["title"], rel_artist, str(rel["year"] or ""), rel["thumb"], len(tracks), time.time()))
    return {"release": rel, "tracks": tracks, "have": sum(1 for t in tracks if t.get("in_library"))}


@bp.route("/api/discogs/load", methods=["POST"])
def api_load():
    url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
    try:
        return jsonify(load(url))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


@bp.route("/api/discogs/label_playlist", methods=["POST"])
def api_label_playlist():
    lid = str((request.get_json(silent=True) or {}).get("label_id") or "")
    try:
        return jsonify(label_playlist(lid))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


@bp.route("/api/discogs/combine", methods=["POST"])
def api_combine():
    d = request.get_json(silent=True) or {}
    return jsonify(combine(d.get("urls") or [], d.get("title") or "Discogs collection"))


@bp.route("/api/discogs/collection", methods=["POST"])
def api_collection():
    """⬇ Download the collection: every song of these releases that isn't in the library → the Download Cart
    (filed under its own album; a compilation is not an album)."""
    d = request.get_json(silent=True) or {}
    data = combine(d.get("urls") or [], d.get("title") or "Discogs collection")
    want = [t for t in data["tracks"] if not t.get("in_library") and t["title"] and t["artist"]]
    if d.get("dry_run"):
        return jsonify({"songs": len(data["tracks"]), "have": data["have"], "to_cart": len(want)})
    from functions.enrichment import download_cart as cart
    added = 0
    for t in want:
        try:
            cart.add_item(t["artist"], t["title"], t.get("album") or "", f"Discogs collection: {d.get('title') or ''} — {t.get('on', '')}",
                          duration=t.get("duration_s"))
            added += 1
        except Exception:
            pass
    return jsonify({"songs": len(data["tracks"]), "have": data["have"], "added": added})


@bp.route("/api/discogs/saved")
def api_saved():
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM saved ORDER BY saved_at DESC LIMIT 200")]
    return jsonify({"saved": rows})


@bp.route("/api/discogs/crate", methods=["POST"])
def api_crate():
    rid = str((request.get_json(silent=True) or {}).get("release_id") or "")
    with _db() as c:
        row = c.execute("SELECT url FROM saved WHERE release_id = ?", (rid,)).fetchone()
    if not row:
        return jsonify({"error": "load the release first"}), 400
    data = load(row["url"])
    from functions.online import crate_builder as cb
    rel = data["release"]
    name = f"{rel['title']}{' (' + str(rel['year']) + ')' if rel.get('year') else ''}"
    comp = rel.get("compilation")
    tracks = [dict({"artist": t["artist"], "title": t["title"], "path": t.get("hdd_path") or "", "position": t["position"]},
                   **({"compilation": rel["title"]} if comp else {}))
              for t in data["tracks"] if t["title"]]
    title = cb._write_crate("Discogs", name, tracks, f"Discogs release {rel['id']}: {rel['url']}")
    with _db() as c:
        c.execute("UPDATE saved SET crate = ? WHERE release_id = ?", (title, rid))
    return jsonify({"crate": title, "tracks": len(tracks)})


def appears_on(artist, title):
    """Compilations a song is on (from Discogs releases loaded here)."""
    k = lambda x: re.sub(r"[^\w]+", "", (x or "").lower())
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT DISTINCT compilation, year, position, url FROM appearances WHERE artist_key = ? AND title_key = ?",
                                           (k(re.split(r",| & | feat\.? | ft\.? ", artist or "")[0]), k(title)))]
    out = {}                                               # one compilation once, however many editions Discogs lists
    for r in rows:
        x = out.setdefault((k(r["compilation"]), r["year"]), dict(r, editions=0))
        x["editions"] += 1
    return list(out.values())
