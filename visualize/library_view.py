import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""One dataset behind every library tab.

Every tab (Master Library, Audiobooks, In Both, Exact Bit-for-Bit, Cloud Only,
Local HDD Only, Internal Dups, All Artists, All Albums) is a filter or a grouping
of the same rows: the master library CSV, with the other CSVs, the sidecars, the
lyrics cache, the MusicBrainz crawler results and the vinyl shelves joined on.

GET /api/library?view=<tab>&search=&status=&category=A,B&exclude_category=
                 &artist=&album=&sort=<column>&dir=asc|desc&page=&limit=
"""
import glob
import json
import os
import re
import sqlite3
import sys
import threading
import time

import pandas as pd
from flask import Blueprint, jsonify, request

from process.sidecars import sidecar_index

APP_DIR = config.PROJECT_ROOT
MUSIC_DIR = config.MUSIC_ROOT
DB = os.path.join(APP_DIR, "musicbrainz_cache.db")
RECORDS_DIR = os.path.join(APP_DIR, "record collection")

bp = Blueprint("library_view", __name__)
_lock = threading.Lock()
_cache = {"stamp": None, "tracks": None, "vinyl": None, "base": None, "joins_stamp": None}

# Library container folders that are never the artist. Stripped from the front of a path.
ROOTS = {
    "apk music", "music", "old itunes music - archive", "itunes_library_macpro_archive",
    "itunes_library_anthony", "itunes music", "itunes media", "itunes",
    "audio_masters_music_folder", "audiobooks", "podcasts",
}
TRACK_VIEWS = {
    "master": lambda d: d[d["Category"] != "Audiobook"],
    "audiobooks": lambda d: d[d["Category"] == "Audiobook"],
    "in_both": lambda d: d[d["Status"] == "In Both Collections"],
    "only_gdrive": lambda d: d[d["Status"] == "Google Drive Only"],
    "only_hdd": lambda d: d[d["Status"] == "HDD Only"],
    "online_playlists": lambda d: d[d["Status"].str.contains("Online Playlist", na=False)],
    "cbc_playlogs": lambda d: d[d["Category"] == "CBC Playlogs"],
    "exact_matches": lambda d: d[d["Exact Match"]],
    "duplicates": lambda d: d[d["Duplicate Copies"] > 1],
    "all": lambda d: d,
    # 🆕 New Captures: everything that arrived in the last 30 days (downloads, radio / playlist captures, new files)
    "recent": lambda d: d[(d["Category"] != "Audiobook") & (d["Date Added"].astype(str) >= _days_ago(30))]
              if "Date Added" in d.columns else d.iloc[0:0],
}


def _days_ago(n):
    import datetime as _d
    return (_d.datetime.now() - _d.timedelta(days=n)).strftime("%Y-%m-%d %H:%M")


from process.song_keys import norm, artist_key   # noqa: E402,F401  (one set of matching rules: process/song_keys.py)


_akey_cache = {}


# artist_key: process/song_keys.py


def _artist_album(path, artist, album):
    """Re-derive artist/album for files under the known library roots.
    'APK Music/Music/The Shins/Port Of Morrow/x.mp3' -> The Shins / Port Of Morrow."""
    parts = [p for p in str(path or "").split("/") if p]
    if len(parts) < 2 or parts[0].lower() not in ROOTS:
        return artist, album
    while len(parts) > 1 and parts[0].lower() in ROOTS:
        parts = parts[1:]
    dirs = parts[:-1]
    if len(dirs) >= 2:
        return dirs[0], dirs[1]
    if len(dirs) == 1:
        return dirs[0], "Singles / Unknown"
    return artist, album


def _title(path, title):
    """'1-02 Simple Song.mp3' was cut to '02 Simple Song'; drop the leftover track number."""
    fname = os.path.basename(str(path or ""))
    if re.match(r"^\d{1,2}-\d{1,3}[\s._-]", fname):
        return re.sub(r"^\d{1,3}[\s._-]+", "", str(title)).strip() or title
    return title


def _sidecar_index():
    """(norm artist, norm title) -> (sidecar path, lyrics path or ''), from the shared sidecar index (B-03)."""
    return {k: (e["path"], e["lyrics_path"] if e["lyrics_found"] else "")
            for k, e in sidecar_index.song_map(norm).items()}


def _db_rows(sql):
    try:
        with sqlite3.connect(DB) as c:
            return c.execute(sql).fetchall()
    except Exception:
        return []


def _vinyl():
    rows = []
    for p in sorted(glob.glob(os.path.join(RECORDS_DIR, "Shelf */shelf.json"))):
        try:
            with open(p, encoding="utf-8") as fh:
                shelf = json.load(fh)
        except Exception:
            continue
        for a in shelf.get("albums", []):
            mb = a.get("musicbrainz") or {}
            matched = mb.get("match") == "matched"
            artist = (mb.get("artist") if matched else None) or a.get("artist")
            title = (mb.get("title") if matched else None) or a.get("title")
            if not (artist or title):
                continue
            rows.append({"artist": artist or "Unknown", "album": title or "Unknown",
                         "where": f'{shelf.get("shelf")} #{a.get("position")}'})
    return rows


def _stamp():
    """Real changes of the CSV / shelf inputs only (B-02: no clock tick). The DB- and sidecar-backed joins
    have their own stamp, _joins_stamp()."""
    files = [os.path.join(APP_DIR, f) for f in (
        "all_songs_master_library.csv", "exact_file_matches.csv", "internal_duplicates.csv")]
    files += glob.glob(os.path.join(RECORDS_DIR, "Shelf */shelf.json"))
    return tuple(os.path.getmtime(f) for f in files if os.path.exists(f))


JOIN_TTL = 600            # lyrics cache / MusicBrainz / radio plays: re-read at most every 10 minutes
JOIN_MIN_GAP = 120        # sidecar changes: joins re-merged at most every 2 minutes


def _joins_stamp():
    return (sidecar_index.get_index().gen, int(time.time() // JOIN_TTL))


def _build():
    return _build_joins(_build_base())


def _build_base():
    """The CSV-derived part of the frame (rebuilt only when the CSV inputs change)."""
    m = pd.read_csv(os.path.join(APP_DIR, "all_songs_master_library.csv"))
    for c in ("GDrive Path", "HDD Path", "Artist", "Album", "Song Title", "Status", "Category"):
        m[c] = m[c].fillna("").astype(str)
    m["Category"] = m["Category"].replace("", "Music")
    for c in ("GDrive Size (MB)", "HDD Size (MB)", "GDrive Copies", "HDD Copies"):
        m[c] = pd.to_numeric(m[c], errors="coerce").fillna(0)

    # Raw values as the crawler/lyrics cache saw them, before the artist fix
    raw_artist, raw_title = m["Artist"].copy(), m["Song Title"].copy()

    path = m["GDrive Path"].where(m["GDrive Path"] != "", m["HDD Path"])
    fixed = [_artist_album(p, a, al) for p, a, al in zip(path, m["Artist"], m["Album"])]
    m["Artist"] = [f[0] for f in fixed]
    m["Album"] = [f[1] for f in fixed]
    m["Song Title"] = [_title(p, t) for p, t in zip(path, m["Song Title"])]
    m["Format"] = path.str.extract(r"(\.[A-Za-z0-9]{2,5})$")[0].fillna("").str.lower()

    e = pd.read_csv(os.path.join(APP_DIR, "csv_deltas", "exact_file_matches.csv"),
                    usecols=["GDrive Path", "HDD Path"]).fillna("")
    exact = set(e["GDrive Path"]) | set(e["HDD Path"])
    exact.discard("")
    m["Exact Match"] = m["GDrive Path"].isin(exact) | m["HDD Path"].isin(exact)

    d = pd.read_csv(os.path.join(APP_DIR, "csv_deltas", "internal_duplicates.csv"),
                    usecols=["Paths", "Duplicate Copies"]).fillna("")
    dup = {}
    for paths, n in zip(d["Paths"], d["Duplicate Copies"]):
        for p in str(paths).split(" | "):
            if p:
                dup[p.strip()] = max(int(n or 0), dup.get(p.strip(), 0))
    m["Duplicate Copies"] = [max(dup.get(g, 0), dup.get(h, 0), 1) for g, h in zip(m["GDrive Path"], m["HDD Path"])]
    return {"frame": m,
            "keys": [(norm(a), norm(t)) for a, t in zip(m["Artist"], m["Song Title"])],
            "raw_keys": [(norm(a), norm(t)) for a, t in zip(raw_artist, raw_title)],
            "dates": _date_added(m["HDD Path"])}


def _build_joins(base):
    """Sidecars, covers, lyrics, MBIDs and radio plays merged onto a copy of the base frame (cheap: dict lookups)."""
    m = base["frame"].copy()
    keys, raw_keys = base["keys"], base["raw_keys"]
    snap = sidecar_index.get_index()
    side = sidecar_index.song_map(norm, snap)
    sc, ly = [], []
    for k, rk in zip(keys, raw_keys):
        hit = side.get(k) or side.get(rk)
        sc.append(hit["path"] if hit else "")
        ly.append((hit["lyrics_path"] if hit["lyrics_found"] else "") if hit else "")
    m["Sidecar"] = sc
    m["Lyrics File"] = ly
    m["Cover"] = [sidecar_index.cover_for(x[:-5], snap) if x else "" for x in sc]

    lyr = {(norm(a), norm(t)) for a, t, f in _db_rows("SELECT artist, title, found FROM lyrics_cache") if f}
    m["Has Lyrics"] = [(l != "") or (k in lyr) or (rk in lyr) for l, k, rk in zip(ly, keys, raw_keys)]

    mbid = {(norm(a), norm(t)): r for a, t, r in
            _db_rows("SELECT raw_artist, raw_title, recording_mbid FROM mb_song_analysis WHERE match_found = 1")}
    m["MBID"] = [mbid.get(rk) or mbid.get(k) or "" for k, rk in zip(keys, raw_keys)]
    m["Show Name"] = ""
    m["Source Tab"] = "Library"

    # Integrate CBC Radio Broadcast Playlogs into Core Library (with show name & tab)
    try:
        from storage.db_pg import query_all
        cbc_rows = query_all("""
            SELECT DISTINCT ON (artist, song_title)
                   artist, song_title, album, show_name, local_path, download_status
            FROM cratedigging.cbc_playlogs
            WHERE artist IS NOT NULL AND song_title IS NOT NULL AND trim(artist) != '' AND trim(song_title) != ''
            ORDER BY artist, song_title, play_date DESC;
        """)
        if cbc_rows:
            cbc_records = []
            for r in cbc_rows:
                loc_path = r.get('local_path') or ""
                has_loc = bool(loc_path and os.path.exists(loc_path)) or (r.get('download_status') == 'Downloaded')
                c_art = (r.get('artist') or "CBC Artist").strip()
                c_tit = (r.get('song_title') or "Untitled Broadcast Track").strip()
                c_alb = (r.get('album') or f"CBC: {r.get('show_name', 'Broadcast')}").strip()
                s_name = (r.get('show_name') or "CBC Broadcast").strip()
                cbc_records.append({
                    "GDrive Path": "",
                    "HDD Path": loc_path,
                    "Artist": c_art,
                    "Album": c_alb,
                    "Song Title": c_tit,
                    "Status": "In Both Collections" if has_loc else "CBC Playlog",
                    "Category": "CBC Playlogs",
                    "GDrive Size (MB)": 0.0,
                    "HDD Size (MB)": 8.5 if has_loc else 0.0,
                    "GDrive Copies": 0,
                    "HDD Copies": 1 if has_loc else 0,
                    "Format": ".mp3" if has_loc else ".cbc",
                    "Exact Match": False,
                    "Duplicate Copies": 1,
                    "Sidecar": "",
                    "Lyrics File": "",
                    "Cover": "",
                    "Has Lyrics": False,
                    "MBID": "",
                    "Show Name": s_name,
                    "Source Tab": "📻 CBC Playlogs"
                })
            cbc_df = pd.DataFrame(cbc_records)
            m = pd.concat([m, cbc_df], ignore_index=True)
    except Exception as cbc_err:
        print(f"[Warning] Failed to join CBC Playlogs into core library: {cbc_err}")

    m.insert(0, "id", range(len(m)))
    n_base = len(base["dates"])
    m["Date Added"] = base["dates"] + _date_added(m["HDD Path"].iloc[n_base:])
    return m


_ADD_ROOTS = [config.ITUNES_DIR, config.MUSIC_LIBRARY_DIR, config.ONLINE_DOWNLOADS_DIR, config.MUSIC_ROOT]


def _date_added(paths):
    """When each local file arrived (file modification time, as YYYY-MM-DD HH:MM); '' when there's no local file."""
    import datetime as _d
    out = []
    for p in paths:
        ts = None
        if p:
            for cand in ([p] if os.path.isabs(p) else [os.path.join(r, p) for r in _ADD_ROOTS]):
                try:
                    ts = os.path.getmtime(cand)
                    break
                except OSError:
                    continue
        out.append(_d.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "")
    return out


_rebuilding = {"on": False}


def _rebuild_in_background(st, full):
    try:
        jst = _joins_stamp()
        if full:
            base, vinyl = _build_base(), _vinyl()
        else:
            base, vinyl = _cache["base"], _cache["vinyl"]
        tracks = _build_joins(base)
        with _lock:
            _cache.update(tracks=tracks, vinyl=vinyl, base=base, joins_stamp=jst)
            if full:
                _cache["stamp"] = st
    except Exception as e:
        print(f"library rebuild failed: {e}")
    finally:
        _rebuilding["on"] = False


FROZEN = os.environ.get("CRATE_FREEZE") == "1"         # the publishing copy holds one snapshot of the library


def get_tracks():
    """The library table. When the source files change (e.g. a Download Cart file was added), the current
    copy keeps being served while a fresh one is built in the background; only the very first load waits.
    CSV changes rebuild the whole frame (at most every 5 minutes); sidecar / DB changes only re-merge the
    join columns onto the cached base frame (at most every 2 minutes; DB joins re-read every 10 minutes)."""
    with _lock:
        st = _stamp()
        if _cache["tracks"] is None:
            snap = os.environ.get("CRATE_FREEZE_FILE") if FROZEN else None
            if snap and os.path.exists(snap):              # a publish's frozen copy: every restart sees the same library
                import pickle
                with open(snap, "rb") as fh:
                    _cache.update(pickle.load(fh))
                return _cache["tracks"], _cache["vinyl"]
            jst = _joins_stamp()
            base = _build_base()
            _cache.update(base=base, tracks=_build_joins(base), vinyl=_vinyl(), stamp=st, joins_stamp=jst)
            if snap:
                import pickle
                with open(snap + ".tmp", "wb") as fh:
                    pickle.dump({k: _cache[k] for k in ("base", "tracks", "vinyl", "stamp", "joins_stamp")}, fh)
                os.replace(snap + ".tmp", snap)
        elif not _rebuilding["on"] and not FROZEN:              # frozen (a publish + its parity check): never reload
            now = time.time()
            full = _cache["stamp"] != st and now - _rebuilding.get("last", 0) > 300
            # downloads change the library file every minute or two: at most one full rebuild every 5 minutes
            joins = (not full and _cache["joins_stamp"] != _joins_stamp()
                     and now - _rebuilding.get("last_join", 0) > JOIN_MIN_GAP)
            if full or joins:
                _rebuilding["on"] = True
                _rebuilding["last_join"] = now
                if full:
                    _rebuilding["last"] = now
                threading.Thread(target=_rebuild_in_background, args=(st, full), daemon=True).start()
        return _cache["tracks"], _cache["vinyl"]


def _group(df, vinyl, by):
    """All Artists / All Albums: one row per artist (or artist+album) across every collection."""
    keys = df["Artist"].map(artist_key)
    if by != "artist":
        keys = keys + "::" + df["Album"].map(norm)
    g = df.assign(_k=keys, _both=df["Status"] == "In Both Collections",
                  _cloud=df["Status"] != "HDD Only", _hdd=df["Status"] != "Google Drive Only",
                  _side=df["Sidecar"] != "",
                  _size=df["GDrive Size (MB)"].where(df["GDrive Size (MB)"] > 0, df["HDD Size (MB)"]))
    agg = g.groupby("_k").agg(
        Artist=("Artist", "first"), Album=("Album", "first"), Tracks=("id", "size"),
        Albums=("Album", "nunique"), Cloud=("_cloud", "sum"), Local=("_hdd", "sum"),
        Both=("_both", "sum"), Exact=("Exact Match", "sum"), Sidecars=("_side", "sum"),
        Lyrics=("Has Lyrics", "sum"), Category=("Category", lambda s: s.mode().iat[0] if len(s) else ""),
        Size=("_size", "sum"),
    ).reset_index()
    vin = {}
    for v in vinyl:
        k = artist_key(v["artist"]) if by == "artist" else artist_key(v["artist"]) + "::" + norm(v["album"])
        e = vin.setdefault(k, {"Artist": v["artist"], "Album": v["album"], "n": 0, "where": [], "albums": set()})
        e["n"] += 1
        e["where"].append(v["where"])
        e["albums"].add(norm(v["album"]))
    agg["Vinyl"] = [vin[k]["n"] if k in vin else 0 for k in agg["_k"]]
    agg["Vinyl Where"] = [", ".join(vin[k]["where"]) if k in vin else "" for k in agg["_k"]]
    have = set(agg["_k"])
    extra = [{"_k": k, "Artist": e["Artist"], "Album": e["Album"], "Tracks": 0,
              "Albums": len(e["albums"]) if by == "artist" else 0, "Cloud": 0, "Local": 0, "Both": 0,
              "Exact": 0, "Sidecars": 0, "Lyrics": 0, "Category": "Vinyl", "Size": 0,
              "Vinyl": e["n"], "Vinyl Where": ", ".join(e["where"])}
             for k, e in vin.items() if k not in have]
    if extra:
        agg = pd.concat([agg, pd.DataFrame(extra)], ignore_index=True)

    # Audible titles join on the author (any name order / honorifics) and, for albums, the title
    from ingest.audible import audible_library as al
    books = al.load()
    if by == "artist":
        idx = {}
        for i, a in enumerate(agg["Artist"]):
            idx.setdefault(artist_key(a), i)
        keyf = lambda b: artist_key(b["Author"])
    else:
        idx = {}
        for i, (a, t) in enumerate(zip(agg["Artist"], agg["Album"])):
            idx.setdefault(artist_key(a) + "::" + norm(t), i)
        keyf = lambda b: artist_key(b["Author"]) + "::" + norm(b["Title"])
    aud = [0] * len(agg)
    new = {}
    for b in books:
        k = keyf(b)
        if k in idx:
            aud[idx[k]] += 1
        else:
            e = new.setdefault(k, {"Artist": b["Author"], "Album": b["Title"], "n": 0, "titles": set(), "cat": b["Category"]})
            e["n"] += 1
            e["titles"].add(b["Title"])
    agg["Audible"] = aud
    if new:
        agg = pd.concat([agg, pd.DataFrame([{
            "Artist": e["Artist"], "Album": e["Album"], "Tracks": 0, "Albums": len(e["titles"]) if by == "artist" else 0,
            "Cloud": 0, "Local": 0, "Both": 0, "Exact": 0, "Sidecars": 0, "Lyrics": 0, "Category": e["cat"],
            "Size": 0, "Vinyl": 0, "Vinyl Where": "", "Audible": e["n"], "_k": k} for k, e in new.items()])], ignore_index=True)
    agg["Size"] = agg["Size"].round(1)
    agg = agg.drop(columns=["_k"])
    if by == "artist":
        agg = agg.drop(columns=["Album"])
    else:
        agg = agg.drop(columns=["Albums"])
    for c in ("Tracks", "Cloud", "Local", "Both", "Exact", "Sidecars", "Lyrics", "Vinyl", "Audible"):
        agg[c] = agg[c].fillna(0).astype(int)
    return agg


def _audible_view(tracks):
    """The Audible library, each title with the audiobook files you also have for it."""
    from ingest.audible import audible_library as al
    books = al.load()
    ab = tracks[tracks["Category"] == "Audiobook"]
    by_author = {}
    for i, a in zip(ab.index, ab["Artist"]):
        by_author.setdefault(al.person_key(a), []).append(i)
    hay = (ab["Artist"] + " " + ab["Album"] + " " + ab["Song Title"] + " " + ab["GDrive Path"] + " " + ab["HDD Path"]).map(norm)
    rows = []
    for b in books:
        t = norm(b["Title"])
        files = int(hay.str.contains(t, regex=False).sum()) if len(t) >= 5 else 0
        author_files = len(by_author.get(al.person_key(b["Author"]), []))
        rows.append({**b, "Files": files, "Author Files": author_files})
    return pd.DataFrame(rows)


def _sort(df, col, asc):
    if col not in df.columns:
        return df
    num = pd.to_numeric(df[col], errors="coerce")
    if num.notna().sum() >= max(1, len(df) // 2):
        key = num
    else:
        key = df[col].fillna("").astype(str).str.lower().str.replace(r"^(the|a|an)\s+", "", regex=True)
    order = key.reset_index(drop=True).sort_values(ascending=asc, kind="stable", na_position="last").index
    return df.iloc[order]


@bp.route("/api/library")
def api_library():
    a = request.args
    view = a.get("view", "master")
    tracks, vinyl = get_tracks()
    grouped = view in ("artists", "albums")
    if view == "audible":
        return _audible_response(tracks, a)
    df = tracks if grouped else TRACK_VIEWS.get(view, TRACK_VIEWS["master"])(tracks)

    status = a.get("status", "all")
    if status and status != "all":
        df = df[df["Status"] == status]
    if a.get("artist"):
        df = df[df["Artist"].map(artist_key) == artist_key(a["artist"])]
    if a.get("album"):
        df = df[df["Album"].map(norm) == norm(a["album"])]
    if a.get("exclude_cbc") in ("1", "true", "yes"):
        df = df[df["Category"] != "CBC Playlogs"]
    if a.get("only_cbc") in ("1", "true", "yes"):
        df = df[df["Category"] == "CBC Playlogs"]

    added = a.get("added", "")          # today | week | month | year: files added in that window
    if added and "Date Added" in df.columns and not grouped:
        import datetime as _d
        now = _d.datetime.now()
        start = {"today": now.replace(hour=0, minute=0, second=0, microsecond=0),
                 "week": now - _d.timedelta(days=now.weekday(), hours=now.hour, minutes=now.minute),
                 "month": now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
                 "year": now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)}.get(added)
        if start:
            df = df[df["Date Added"] >= start.strftime("%Y-%m-%d %H:%M")]

    search = a.get("search", "").strip().lower()
    if grouped:
        df = _group(df, vinyl, "artist" if view == "artists" else "album")
        if search:
            hay = df["Artist"].astype(str).str.lower()
            if "Album" in df.columns:
                hay = hay + " " + df["Album"].astype(str).str.lower()
            df = df[hay.str.contains(search, regex=False)]
    elif search:
        hay = (df["Song Title"] + " " + df["Artist"] + " " + df["Album"] + " " +
               df["GDrive Path"] + " " + df["HDD Path"]).str.lower()
        df = df[hay.str.contains(search, regex=False)]

    excl = [c for c in a.get("exclude_category", "").split(",") if c]
    if excl:
        df = df[~df["Category"].isin(excl)]
    counts = {k: int(v) for k, v in df["Category"].value_counts().items()}
    want = [c for c in a.get("category", "").split(",") if c]
    if want:
        df = df[df["Category"].isin(want)]

    if view == "recent" and not a.get("sort"):            # newest first
        df = df.sort_values("Date Added", ascending=False, kind="stable")
    else:
        df = _sort(df, a.get("sort", ""), a.get("dir", "asc") != "desc")
    total = len(df)
    limit = int(a.get("limit", 0) or 0)
    page = max(1, int(a.get("page", 1) or 1))
    if limit <= 0:
        page, limit = 1, max(total, 1)
    pages = max(1, (total + limit - 1) // limit)
    items = df.iloc[(page - 1) * limit: page * limit]
    items = json.loads(items.to_json(orient="records"))
    return jsonify({"view": view, "grouped": grouped, "items": items, "total": total,
                    "page": page, "pages": pages, "limit": limit, "categories": counts})


def _audible_response(tracks, a):
    df = _audible_view(tracks)
    if a.get("artist"):
        from ingest.audible import audible_library as al
        df = df[df["Author"].map(al.person_key) == al.person_key(a["artist"])]
    search = a.get("search", "").strip().lower()
    if search:
        hay = (df["Title"] + " " + df["Subtitle"] + " " + df["Authors"] + " " + df["Narrators"] + " " + df["Series"]).str.lower()
        df = df[hay.str.contains(search, regex=False)]
    counts = {k: int(v) for k, v in df["Status"].value_counts().items()}
    want = [c for c in a.get("category", "").split(",") if c]
    if want:
        df = df[df["Status"].isin(want)]
    df = _sort(df, a.get("sort", ""), a.get("dir", "asc") != "desc")
    items = json.loads(df.to_json(orient="records"))
    return jsonify({"view": "audible", "kind": "audible", "grouped": False, "items": items, "total": len(df),
                    "page": 1, "pages": 1, "limit": len(df), "categories": counts})


@bp.route("/api/audible/import", methods=["POST"])
def api_audible_import():
    from ingest.audible import audible_library as al
    text = (request.get_json(silent=True) or {}).get("text", "") or request.form.get("text", "")
    if not text.strip():
        return jsonify({"error": "nothing pasted"}), 400
    return jsonify(al.import_text(text))


import threading as _threading
_counts_lock = _threading.Lock()
_counts_cache = {"key": None, "t": 0.0, "out": None}


@bp.route("/api/library/counts")
def api_library_counts():
    # Counting means grouping the whole library, which can take a minute. The sidebar
    # polls this every 10 s, so compute once per dataset (refreshed at most every 5 min)
    # and let concurrent callers wait for that one computation instead of piling up.
    import time as _t
    if not _counts_lock.acquire(blocking=False):          # someone is already counting: answer with the last numbers
        return jsonify(_counts_cache["out"] or {})
    try:
        return _compute_counts()
    finally:
        _counts_lock.release()


def _compute_counts():
    import time as _t
    if True:
        tracks, vinyl = get_tracks()
        key = (id(tracks), len(tracks), id(vinyl))
        c = _counts_cache
        if c["out"] is not None and c["key"] == key and _t.time() - c["t"] < 300:
            return jsonify(c["out"])
        out = {k: int(len(f(tracks))) for k, f in TRACK_VIEWS.items()}
        out["artists"] = int(len(_group(tracks, vinyl, "artist")))
        out["albums"] = int(len(_group(tracks, vinyl, "album")))
        from ingest.audible import audible_library as al
        out["audible"] = len(al.load())
        c.update(key=key, t=_t.time(), out=out)
        return jsonify(out)


# ---- album artwork worker -------------------------------------------------
_cover_count = {"t": 0, "album": 0, "song": 0}


@bp.route("/api/covers/status")
def api_covers_status():
    import time as _t
    from process.artwork import cover_art_worker
    st = cover_art_worker.status()

    # The artwork worker should ALWAYS be starting / running in the background
    if not st.get("running"):
        try:
            log = open(os.path.join(APP_DIR, "cover_worker.log"), "a")
            subprocess.Popen([sys.executable, "-u", os.path.join(APP_DIR, "cover_art_worker.py"), "--run"],
                             stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            st["running"] = True
            st["current"] = "Auto-starting artwork ingestion daemon..."
        except Exception:
            pass

    if _t.time() - _cover_count["t"] > 30:  # count the files on disk at most every 30 s
        a = s = 0
        for root in cover_art_worker.ROOTS:
            for _d, _dirs, files in os.walk(root):
                for f in files:
                    if f.endswith(".Album.Cover.jpg") or f == cover_art_worker.ALBUM_COVER:
                        a += 1
                    elif f.endswith(".COVER.jpg"):
                        s += 1
        _cover_count.update(t=_t.time(), album=a, song=s)
    st["album_covers_on_disk"] = _cover_count["album"]
    st["song_covers_on_disk"] = _cover_count["song"]
    return jsonify(st)


@bp.route("/api/covers/start", methods=["POST"])
def api_covers_start():
    import subprocess
    from process.artwork import cover_art_worker
    if cover_art_worker.status().get("running"):
        return jsonify({"started": False, "reason": "already running"})
    log = open(os.path.join(APP_DIR, "cover_worker.log"), "a")
    subprocess.Popen([sys.executable, "-u", os.path.join(APP_DIR, "cover_art_worker.py"), "--run"],
                     stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return jsonify({"started": True})


@bp.route("/api/covers/stop", methods=["POST"])
def api_covers_stop():
    import signal
    pid_file = os.path.join(APP_DIR, "cover_worker.pid")
    state_file = os.path.join(APP_DIR, "cover_worker_state.json")
    if os.path.exists(pid_file):
        try:
            with open(pid_file) as fh:
                pid = int(fh.read().strip())
            os.kill(pid, signal.SIGTERM)
            try:
                os.remove(pid_file)
            except OSError:
                pass
            if os.path.exists(state_file):
                try:
                    with open(state_file) as sf:
                        st = json.load(sf)
                    st["running"] = False
                    with open(state_file, "w") as sf:
                        json.dump(st, sf, indent=2)
                except Exception:
                    pass
            return jsonify({"stopped": True, "pid": pid})
        except Exception as e:
            try:
                os.remove(pid_file)
            except OSError:
                pass
            return jsonify({"stopped": False, "error": str(e)})
    return jsonify({"stopped": False, "reason": "not running"})


@bp.route("/api/artwork/list")
def api_artwork_list():
    from process.artwork import artwork_manager
    try:
        page = int(request.args.get("page", 1))
    except (ValueError, TypeError):
        page = 1
    raw_limit = request.args.get("limit", "48")
    if raw_limit in ("all", "-1", "0"):
        limit = "all"
    else:
        try:
            limit = int(raw_limit)
        except (ValueError, TypeError):
            limit = 48
    search = request.args.get("search", "")
    sort_by = request.args.get("sort_by", "artist")
    sort_dir = request.args.get("sort_dir", "asc")
    color_family = request.args.get("color_family", "")
    cover_type = request.args.get("cover_type", "all")
    raw_group = request.args.get("group_by_album", "true")
    group_by_album = str(raw_group).lower() in ("true", "1", "yes")
    
    data = artwork_manager.get_covers(
        page=page,
        limit=limit,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        color_family=color_family,
        cover_type=cover_type,
        group_by_album=group_by_album
    )
    return jsonify(data)


@bp.route("/api/artwork/scan", methods=["POST"])
def api_artwork_scan():
    from process.artwork import artwork_manager
    res = artwork_manager.index_all_covers()
    return jsonify(res)


# /api/cover route is served directly by app.py from PostgreSQL BYTEA with disk fallback.


@bp.route("/api/datasets/baseline")
def api_datasets_baseline():
    """Return metadata about the archived baseline scan dataset."""
    meta_path = os.path.join(config.BASELINE_DATASET_DIR, "dataset_metadata.json")
    if os.path.exists(meta_path):
        with open(meta_path, "r", encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({"error": "Baseline dataset metadata not found"}), 404


@bp.route("/api/datasets/delta")
def api_datasets_delta():
    """Return the latest scan delta relative to the baseline dataset."""
    delta_path = os.path.join(config.DELTAS_DATA_DIR, "latest_scan_delta.json")
    if os.path.exists(delta_path):
        with open(delta_path, "r", encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({"error": "No scan delta report found"}), 404



_artist_keys_cache = {}


@bp.route("/api/artist_card")
def api_artist_card():
    """Everything we have by one artist: albums (with covers) and songs, for the artist card."""
    name = request.args.get("artist", "").strip()
    if not name:
        return jsonify({"error": "artist required"}), 400
    tracks, vinyl = get_tracks()
    k = artist_key(name)
    keys = _artist_keys_cache.get(id(tracks))
    if keys is None or len(keys) != len(tracks):   # one artist-key column per library load
        keys = tracks["Artist"].map(artist_key)
        _artist_keys_cache.clear()
        _artist_keys_cache[id(tracks)] = keys
    df = tracks[keys == k]
    if df.empty:  # loose match: "Marvin Gaye, Chris Griffin" -> rows whose artist contains the name
        df = tracks[tracks["Artist"].str.contains(re.escape(name.split(",")[0].strip()), case=False, na=False)]
    albums = []
    for album, g in df.groupby("Album", sort=False):
        albums.append({"album": album, "tracks": int(len(g)),
                       "local": int((g["HDD Path"] != "").sum()),
                       "artist": g["Artist"].iloc[0]})
    albums.sort(key=lambda a: -a["tracks"])
    songs = [{"id": int(r["id"]), "title": r["Song Title"], "album": r["Album"], "status": r["Status"],
              "hdd_path": r["HDD Path"], "gdrive_path": r["GDrive Path"], "format": r.get("Format", ""),
              "artist": r["Artist"]}
             for _, r in df.sort_values(["Album", "Song Title"]).head(600).iterrows()]
    vin = [v for v in vinyl if artist_key(v["artist"]) == k]
    return jsonify({"artist": df["Artist"].iloc[0] if len(df) else name, "albums": albums[:120], "songs": songs,
                    "total_songs": int(len(df)), "vinyl": [{"album": v["album"], "where": v["where"]} for v in vin[:60]]})
