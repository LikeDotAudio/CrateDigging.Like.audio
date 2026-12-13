"""
Library Sync — the Work Queue that keeps the local drive and Google Drive 1:1.

Target layout (both sides, same relative path):
    local  /home/anthony/Music/LIBRARY/<Artist>/<Album>/<NN Title>.<ext>
    drive  APK Google Drive:Collections/#Music/LIBRARY/<Artist>/<Album>/<NN Title>.<ext>

For every song (artist + album + title) it gathers every copy on both sides, ranks them, and plans:
    best quality wins   lossless > bit depth > sample rate > bitrate > length > size
    local winner        move it into place locally; upload it to the Drive target; archive worse Drive copies
    drive winner        move it into place on Drive (server-side, no re-upload); download it locally; archive worse local copies
    tie (same quality,  keep the local one, and queue a "tie check": a fresh download that replaces both
    different files)    sides only if it is better
    worse copies        never deleted — moved to LIBRARY/_replaced/<date>/... on their own side

Scope: Music and radio / playlist downloads (audiobooks, podcasts and samples are left alone).

Nothing moves until a plan is approved: `plan` only writes the plan + report; `run --batch N` executes the next N songs.
State lives in data/databases/library_sync.db (plan rows, statuses, probe cache).
"""
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unicodedata

import config

LOCAL_ROOT = config.MUSIC_LIBRARY_DIR
DRIVE_MOUNT = "/home/anthony/GoogleDrive/Collections/780 Music/Library"   # library GDrive paths are relative to this (was #Music)
DRIVE_REMOTE = "APK Google Drive:Collections/780 Music/Library"       # same folder through rclone (Drive moved #Music here, Dec 2026)
DRIVE_TARGET = "LIBRARY"                                              # new tree inside #Music
RCLONE_FLAGS = ["--drive-resource-key", "0-YTqRZaSEDDH7CQc8rJlkkQ", "--timeout", "60s"]
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "library_sync.db")
REPORTS = os.path.join(config.PROJECT_ROOT, "data", "reports")
LISTING_CACHE = os.path.join(config.PROJECT_ROOT, "data", "databases", "drive_listing.json")
DRIVE_IDS = os.path.join(config.PROJECT_ROOT, "data", "databases", "drive_ids.json")      # {relative path: Drive file id}
LOCAL_ROOTS = [config.ITUNES_DIR, config.MUSIC_LIBRARY_DIR, config.ONLINE_DOWNLOADS_DIR, config.MUSIC_ROOT]
SCOPE_CATEGORIES = {"Music", "CBC Playlogs", "CBC Playlog", "Online Playlist", "Online Playlists"}
LOSSLESS = {".flac", ".wav", ".aif", ".aiff", ".alac", ".ape", ".wv"}
AUDIO = LOSSLESS | {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma"}


# ---------------------------------------------------------------- storage
_schema_lock = __import__("threading").Lock()
_schema_ready = False


def db(check_same_thread=True):
    """Plan / probe database. The schema (WAL + CREATE TABLE) is set up once per process (B-13), not per call."""
    global _schema_ready
    c = sqlite3.connect(DB_PATH, timeout=60, check_same_thread=check_same_thread) if _schema_ready else None
    if c is None:
        with _schema_lock:
            if not _schema_ready:
                os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
                s = sqlite3.connect(DB_PATH, timeout=60)
                try:
                    _ensure_schema(s)
                finally:
                    s.close()
                _schema_ready = True
        c = sqlite3.connect(DB_PATH, timeout=60, check_same_thread=check_same_thread)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout = 60000")
    return c


def _ensure_schema(c):
    c.execute("PRAGMA journal_mode = WAL")
    c.executescript("""
        CREATE TABLE IF NOT EXISTS plan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            song_key TEXT UNIQUE, artist TEXT, album TEXT, title TEXT,
            target_rel TEXT,                -- <Artist>/<Album>/<NN Title>.<ext>  (same on both sides)
            winner_side TEXT, winner_path TEXT, winner_score TEXT,
            actions TEXT,                   -- JSON list of {op, src, dst, side}
            tie INTEGER DEFAULT 0, status TEXT DEFAULT 'planned', error TEXT,   -- planned -> local_done -> done | error
            library_ids TEXT, created_at REAL, updated_at REAL);
        CREATE INDEX IF NOT EXISTS plan_status ON plan(status);
        CREATE TABLE IF NOT EXISTS probe (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, info TEXT);
    """)
    if "sidecars" not in {r[1] for r in c.execute("PRAGMA table_info(plan)")}:
        c.execute("ALTER TABLE plan ADD COLUMN sidecars TEXT")
    c.commit()


# ---------------------------------------------------------------- names
def _safe(name, fallback):
    n = unicodedata.normalize("NFC", str(name or "")).strip()
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", n).strip(" .")
    n = re.sub(r"\s+", " ", n)
    return (n or fallback)[:120]


_UNKNOWN_NAMES = {"", "unknown", "unknown artist", "unknown album", "various", "n/a", "none", "untitled"}


def clean_name(name, underscores=True):
    """Folder-name junk off: "_Aqualung" → "Aqualung", "===CCR" → "CCR", "(Garth Brooks)" → "Garth Brooks",
    "Electric_Light_Orchestra" → "Electric Light Orchestra", "(Unknown)" / "_" → "" (the caller's fallback)."""
    n = str(name or "").strip()
    for _ in range(3):
        n = re.sub(r"^[\s_=~*#+.\-]+|[\s_=~*#+.\-]+$", "", n)
        m = re.fullmatch(r"\((.+)\)", n)
        if m:
            n = m.group(1)
    if underscores and "_" in n and " " not in n:
        n = n.replace("_", " ")
    return "" if n.lower() in _UNKNOWN_NAMES else n


def _norm(s):
    return re.sub(r"[^\w]+", "", str(s or "").lower())


_JUNK_ARTIST = re.compile(r"^(unknown( artist)?|untitled|audio|music|various|new folder|track\s*\d+|\W*)$", re.I)


def junk_artist(a):
    """No usable artist: such songs are not moved (status needs_metadata) until they get a real artist.
    Short numbers are real bands (311, 54-40 -> '5440', 702), so only long numbers / dated recordings count."""
    a = (a or "").strip()
    return bool(_JUNK_ARTIST.match(a) or re.match(r"^\d{6,}", a) or re.search(r"_\d{4,}", a) or re.match(r"^(19|20)\d{6}\b", a))


def song_key(artist, album, title):
    return f"{_norm(artist)}::{_norm(album)}::{_norm(title)}"


# Album names that are really where a song was heard (radio show / station / playlist / crate), not an album
PLACEHOLDER_ALBUM = re.compile(
    r"^(unknown( album)?|indie88( broadcast)?|cbc( music| radio 3| broadcast| music top 20)?|.*\bbroadcast$|mornings|drive|"
    r"nightstream|after dark|liked music.*|playlist[-:].*|crate\..*|youtube music|online playlist.*|radio playlog.*)$", re.I)
_TITLE_NOISE = re.compile(r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|music video|mv|m/v|hd|4k|hq)\b[^\)\]]*[\)\]]", re.I)


def is_placeholder_album(album):
    return bool(PLACEHOLDER_ALBUM.match((album or "").strip()))


def real_album(artist, title, album):
    """The album folder name: the album itself, or — when it is a radio / playlist placeholder — the album
    MusicBrainz knows for the song (from the crawler's cache), else "Singles"."""
    if album and not is_placeholder_album(album) and clean_name(album):
        return album
    try:                                     # the earliest official studio release (album / EP / single) MusicBrainz lists
        import sqlite3 as _sq, json as _js
        key_a = re.sub(r"[^\w\s]", "", (artist or "").lower()).strip()
        key_t = re.sub(r"[^\w\s]", "", re.sub(r"^[0-9]+[-\s.]+", "", (title or "").lower())).strip()
        c = _sq.connect(os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db"), timeout=10)
        row = c.execute("SELECT raw_json FROM recording_cache WHERE query_key = ? AND found = 1", (f"{key_a}::{key_t}",)).fetchone()
        c.close()
        recs = (_js.loads(row[0]).get("recordings") or []) if row and row[0] else []
        best = None
        for rec in recs[:1]:
            for r in rec.get("releases") or []:
                rg = r.get("release-group") or {}
                if r.get("status") == "Official" and rg.get("primary-type") in ("Album", "EP", "Single") and not rg.get("secondary-types"):
                    k = ((r.get("date") or "9999"), 0 if rg.get("primary-type") == "Album" else 1)
                    if best is None or k < best[0]:
                        best = (k, r.get("title"))
        if best and best[1] and not is_placeholder_album(best[1]):
            return best[1]
    except Exception:
        pass
    return "Singles"


def _real_album_old(artist, title, album):
    try:
        import sqlite3 as _sq
        c = _sq.connect(os.path.join(config.PROJECT_ROOT, "musicbrainz_cache.db"), timeout=10)
        row = c.execute("SELECT canonical_album FROM mb_song_analysis WHERE match_found = 1 AND "
                        "((lower(raw_artist) = lower(?) AND lower(raw_title) = lower(?)) OR "
                        "(lower(canonical_artist) = lower(?) AND lower(canonical_title) = lower(?))) LIMIT 1",
                        (artist, title, artist, title)).fetchone()
        c.close()
        if row and row[0] and not is_placeholder_album(row[0]):
            return row[0]
    except Exception:
        pass
    return "Singles"


def clean_title(artist, title):
    """"Tame Impala - Dracula (Official Video)" by Tame Impala → "Dracula"."""
    t = str(title or "").strip()
    a = str(artist or "").strip()
    if a and t.lower().startswith(a.lower() + " - "):
        t = t[len(a) + 3:]
    t = _TITLE_NOISE.sub("", t).split(" | ")[0].strip()
    t = re.sub(r"^\d{1,2}\s*[-.]\s+", "", t)                    # "07 - Title" (the number goes in front of the name)
    return t or str(title or "").strip()


_CHANNEL = re.compile(r"(vevo|records|recordings|music|archive|\btv\b|official|topic|channel|entertainment|label)", re.I)
_NOT_ARTIST_TAIL = re.compile(r"^(\d{4} )?(remaster|live|version|edit|mix|remix|demo|acoustic|mono|stereo|single|radio)", re.I)


def split_artist_title(folder_artist, title):
    """(artist, title) for a file whose title reads "Artist - Title" (YouTube uploads): the artist folder becomes the
    artist in the title when that artist is already in the library or the folder is a channel name (…VEVO, … Records)."""
    m = re.match(r"^(.+?)\s+[-–]\s+(.+)$", str(title or ""))
    if not m or _NOT_ARTIST_TAIL.match(m.group(2)):
        return folder_artist, title
    left, right = m.group(1).strip(), m.group(2).strip()
    fa = str(folder_artist or "").strip()
    if left.lower() == fa.lower() or left.lower().startswith(fa.lower() + " "):
        return fa, right                                   # "ALEMEDA & Fousheé - …" under ALEMEDA: keep the folder
    if os.path.isdir(os.path.join(LOCAL_ROOT, _safe(left, "x"))) or _CHANNEL.search(fa):
        return left, right
    return folder_artist, title


def target_rel(artist, album, title, ext, track_no=None):
    a = _safe(clean_name(artist), "Unknown Artist")
    al = _safe(clean_name(real_album(artist, clean_title(artist, title), album), underscores=False), "Singles")
    t = _safe(clean_title(artist, title), "Untitled")
    tn = ""
    if track_no and re.fullmatch(r"\d{1,2}-\d{2}", str(track_no)):
        tn = f"{track_no} "                                              # disc 2+ : "2-01 Title"
    elif track_no and str(track_no).isdigit() and 0 < int(track_no) < 100:
        tn = f"{int(track_no):02d} "
    return f"{a}/{al}/{tn}{t}{ext.lower()}"


def _track_no(path):
    """Track number from the file name: "07 Title", "07. Title", or disc-track "1-14 Title" / "2-03 Title" -> 14 / 03.
    Prefers the file's own tag when it has one."""
    name = os.path.basename(path or "")
    m = re.match(r"^(\d{1,2})-(\d{1,3})[\s.\-_]", name)          # disc-track: keep the disc ("2-01")
    if m:
        return f"{int(m.group(1))}-{int(m.group(2)):02d}" if int(m.group(1)) > 1 else m.group(2)
    try:
        from mutagen import File as MF
        mf = MF(path, easy=True) if os.path.exists(path) else None
        tn = (mf.tags.get("tracknumber") or [""])[0] if mf and mf.tags else ""
        if tn:
            return tn.split("/")[0].strip() or None
    except Exception:
        pass
    m = re.match(r"^(\d{1,2})[\s.\-_]", name)
    return m.group(1) if m else None


# ---------------------------------------------------------------- quality
def probe_local(path):
    """Quality of a local file (cached by size + mtime)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    with db() as c:
        r = c.execute("SELECT * FROM probe WHERE path = ?", (path,)).fetchone()
        if r and r["size"] == st.st_size and abs((r["mtime"] or 0) - st.st_mtime) < 1:
            return json.loads(r["info"])
    ext = os.path.splitext(path)[1].lower()
    info = {"ext": ext, "size": st.st_size, "lossless": ext in LOSSLESS, "bits": 0, "rate": 0, "kbps": 0, "secs": 0}
    try:
        from mutagen import File as MF
        m = MF(path)
        if m is not None and m.info:
            i = m.info
            info["secs"] = round(getattr(i, "length", 0) or 0, 1)
            info["rate"] = getattr(i, "sample_rate", 0) or 0
            info["bits"] = getattr(i, "bits_per_sample", 0) or 0
            info["kbps"] = round((getattr(i, "bitrate", 0) or 0) / 1000)
            codec = str(getattr(i, "codec", "") or "").lower()
            if "alac" in codec or "flac" in codec:
                info["lossless"] = True
            if not info["kbps"] and info["secs"]:
                info["kbps"] = round(st.st_size * 8 / info["secs"] / 1000)
    except Exception:
        pass
    with db() as c:
        c.execute("INSERT OR REPLACE INTO probe VALUES (?,?,?,?)", (path, st.st_size, st.st_mtime, json.dumps(info)))
    return info


def drive_info(rel, size):
    """Drive files aren't read during planning (slow over the network): quality is estimated from type + size."""
    ext = os.path.splitext(rel)[1].lower()
    return {"ext": ext, "size": size, "lossless": ext in LOSSLESS, "bits": 0, "rate": 0, "kbps": 0, "secs": 0, "estimated": True}


def score(info):
    """Higher is better: lossless, bit depth, sample rate, bitrate, length, size."""
    if not info:
        return (0, 0, 0, 0, 0, 0)
    return (1 if info["lossless"] else 0, info.get("bits") or 0, info.get("rate") or 0,
            info.get("kbps") or 0, round(info.get("secs") or 0), info.get("size") or 0)


def better(a, b):
    """Compare two copies; with estimated (Drive) info only type and size are comparable."""
    if a.get("estimated") or b.get("estimated"):
        ka = (1 if a["lossless"] else 0, a["ext"] == b["ext"] and a["size"] or 0)
        kb = (1 if b["lossless"] else 0, a["ext"] == b["ext"] and b["size"] or 0)
        return (ka > kb) - (ka < kb)
    sa, sb = score(a), score(b)
    return (sa > sb) - (sa < sb)


# ---------------------------------------------------------------- inventory
def drive_listing(max_age_h=24):
    """Every file under #Music on Drive: {relative path: size}. One recursive rclone listing, cached."""
    if os.path.exists(LISTING_CACHE) and time.time() - os.path.getmtime(LISTING_CACHE) < max_age_h * 3600:
        with open(LISTING_CACHE) as fh:
            return json.load(fh)
    p = subprocess.run(["rclone", "lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime", DRIVE_REMOTE] + RCLONE_FLAGS,
                       capture_output=True, text=True, timeout=3600)
    out = p.stdout
    data = json.loads(out[out.find("["): out.rfind("]") + 1] or "[]")
    listing = {d["Path"]: d.get("Size", 0) for d in data if os.path.splitext(d["Path"])[1].lower() in AUDIO}
    ids = {d["Path"]: d["ID"] for d in data if d.get("ID") and os.path.splitext(d["Path"])[1].lower() in AUDIO}
    if ids:                                           # Drive file ids (they survive moves): the player loads songs by id
        with open(DRIVE_IDS + ".tmp", "w") as fh:
            json.dump(ids, fh)
        os.replace(DRIVE_IDS + ".tmp", DRIVE_IDS)
    tmp = LISTING_CACHE + ".tmp"                      # atomic: a crash mid-write must not leave a corrupt cache
    with open(tmp, "w") as fh:
        json.dump(listing, fh)
    os.replace(tmp, LISTING_CACHE)
    return listing


def _resolve_local(p):
    if not p:
        return None
    if os.path.isabs(p):
        return p if os.path.exists(p) else None
    for r in LOCAL_ROOTS:
        cand = os.path.join(r, p)
        if os.path.exists(cand):
            return cand
    return None


def build_plan(limit=None, log=print):
    """Dry run: work out every song's target, winner and actions. Writes the plan table + a CSV report; moves nothing."""
    from visualize import library_view as lv
    tracks, _ = lv.get_tracks()
    df = tracks[tracks["Category"].isin(SCOPE_CATEGORIES)]
    log(f"{len(df):,} library rows in scope (Music + radio/playlist downloads)")
    listing = drive_listing()
    log(f"{len(listing):,} audio files on Drive (#Music)")

    groups = {}
    for rd in df[["id", "Artist", "Album", "Song Title", "HDD Path", "GDrive Path"]].to_dict("records"):
        k = song_key(rd.get("Artist"), rd.get("Album"), rd.get("Song Title"))
        groups.setdefault(k, []).append(rd)
    log(f"{len(groups):,} distinct songs")

    now = time.time()
    with db() as c:
        existing = {r["song_key"]: dict(r) for r in c.execute(
            "SELECT song_key, target_rel, actions FROM plan WHERE status IN ('local_done', 'error')")}
    updates = []
    taken, stats = set(), {"songs": 0, "already_in_place": 0, "move_local": 0, "upload": 0, "download": 0,  # download = Drive-only songs (skipped)
                           "move_drive": 0, "archive_local": 0, "archive_drive": 0, "ties": 0, "no_copy": 0}
    rows_out = []
    for n, (k, rows) in enumerate(groups.items(), 1):
        if limit and n > limit:
            break
        first = rows[0]
        artist = first.get("Artist") or ""
        album = first.get("Album") or ""
        title = first.get("Song Title") or ""
        cands = []
        for rd in rows:
            lp = _resolve_local(rd.get("HDD Path") or "")
            if lp:
                cands.append({"side": "local", "path": lp, "info": probe_local(lp), "row": rd.get("id"), "orig": rd.get("HDD Path")})
            gp = rd.get("GDrive Path") or ""
            if gp and not gp.startswith("http") and gp in listing:
                cands.append({"side": "drive", "path": gp, "info": drive_info(gp, listing[gp]), "row": rd.get("id")})
        seen, uniq = set(), []
        for cd in cands:
            if (cd["side"], cd["path"]) not in seen and cd["info"]:
                seen.add((cd["side"], cd["path"])); uniq.append(cd)
        if not uniq:
            stats["no_copy"] += 1
            continue
        stats["songs"] += 1
        locals_ = [c for c in uniq if c["side"] == "local"]
        drives = [c for c in uniq if c["side"] == "drive"]
        best_l = max(locals_, key=lambda c: score(c["info"])) if locals_ else None
        best_d = max(drives, key=lambda c: (1 if c["info"]["lossless"] else 0, c["info"]["size"])) if drives else None
        tie = False
        if best_l and best_d:
            cmp = better(best_l["info"], best_d["info"])
            same_file = best_l["info"]["size"] == best_d["info"]["size"] and best_l["info"]["ext"] == best_d["info"]["ext"]
            if cmp == 0 and not same_file:
                tie = True
            winner = best_d if cmp < 0 else best_l          # ties keep the local copy (no transfer needed)
        else:
            winner = best_l or best_d
        rel = target_rel(artist, album, title, winner["info"]["ext"], _track_no(winner["path"]))
        base, ext = os.path.splitext(rel)
        i = 2
        while rel.lower() in taken:                         # two different songs landing on the same name
            rel = f"{base} ({i}){ext}"; i += 1
        taken.add(rel.lower())
        # Same folder on both sides; each side keeps its own best copy there (no downloads from Drive).
        base = os.path.splitext(rel)[0]
        acts = []
        if best_l:                                        # phase 1 — local: best local copy into place, worse ones archived
            ldst = os.path.join(LOCAL_ROOT, base + best_l["info"]["ext"])
            if best_l["path"] != ldst:
                acts.append({"op": "move_local", "src": best_l["path"], "dst": ldst, "orig": best_l.get("orig")}); stats["move_local"] += 1
            else:
                stats["already_in_place"] += 1
            for l in locals_:
                if l is not best_l:
                    acts.append({"op": "archive_local", "src": l["path"], "orig": l.get("orig"), "keep": ldst}); stats["archive_local"] += 1
        # phase 2 — Drive: the same sort, not a sync. Drive's own best copy moves into the same folder / name
        # (server-side, metadata only); Drive duplicates are archived. No uploads, no comparison with local copies.
        if k in existing:                                 # already sorted locally: Drive uses exactly that name
            base = os.path.splitext(existing[k]["target_rel"])[0]
        if best_d:
            ddst = f"{DRIVE_TARGET}/{base}{best_d['info']['ext']}"
            if best_d["path"] != ddst:
                acts.append({"op": "move_drive", "src": best_d["path"], "dst": ddst}); stats["move_drive"] += 1
            for d in drives:
                if d is not best_d:
                    acts.append({"op": "archive_drive", "src": d["path"], "keep": ddst}); stats["archive_drive"] += 1
            if best_l is None:
                stats["download"] += 1                    # Drive-only song: stays Drive-only (downloads skipped)
        winner = best_l or best_d
        if k in existing:                                 # keep what phase 1 did; only the Drive part is re-planned
            old_local = [a for a in json.loads(existing[k]["actions"] or "[]") if a["op"] in ("move_local", "archive_local")]
            updates.append((json.dumps(old_local + [a for a in acts if a["op"] not in ("move_local", "archive_local")]), k))
            continue
        if tie:
            acts.append({"op": "tie_check", "artist": artist, "title": title}); stats["ties"] += 1
        rows_out.append((k, artist, album, title, rel, winner["side"], winner["path"], json.dumps(score(winner["info"])),
                         json.dumps(acts), 1 if tie else 0, json.dumps(sorted({c["row"] for c in uniq if c["row"] is not None})),
                         now, now, "needs_metadata" if junk_artist(artist) else "planned"))
        if junk_artist(artist):
            stats["needs_metadata"] = stats.get("needs_metadata", 0) + 1
        if n % 5000 == 0:
            log(f"  planned {n:,}/{len(groups):,}…")

    with db() as c:
        c.execute("DELETE FROM plan WHERE status IN ('planned', 'needs_metadata')")   # re-planning replaces the untouched part only
        done_keys = {r[0] for r in c.execute("SELECT song_key FROM plan")}
        rows_out = [r for r in rows_out if r[0] not in done_keys]
        c.executemany("UPDATE plan SET actions = ? WHERE song_key = ? AND status IN ('local_done', 'error')", updates)
        c.executemany("""INSERT OR IGNORE INTO plan (song_key, artist, album, title, target_rel, winner_side, winner_path, winner_score,
                         actions, tie, library_ids, created_at, updated_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows_out)
    try:                                              # files on Drive the library index never knew: planned too
        plan_drive_leftovers(dry_run=False, log=log)
    except Exception as e:
        log(f"Drive leftovers not planned: {e}")
    os.makedirs(REPORTS, exist_ok=True)
    rep = os.path.join(REPORTS, f"library_sync_plan_{time.strftime('%Y-%m-%d_%H%M')}.csv")
    with open(rep, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["artist", "album", "title", "target (both sides)", "winner", "winner path", "tie", "actions"])
        for r in rows_out:
            acts = json.loads(r[8])
            w.writerow([r[1], r[2], r[3], r[4], r[5], r[6], "yes" if r[9] else "",
                        " ; ".join(f"{a['op']}: {a.get('src', '')}" + (f" -> {a['dst']}" if a.get('dst') else "") for a in acts)])
    stats["report"] = rep
    return stats


def status():
    with db() as c:
        return {r["status"]: r["n"] for r in c.execute("SELECT status, count(*) n FROM plan GROUP BY status")}


# ================================================================ sidecars on Drive
SIDE_EXTS = (".json", ".lyrics.json", ".COVER.jpg")
ALL_LISTING_RAW = os.path.join(config.PROJECT_ROOT, "data", "databases", "drive_listing_all.raw")
_all_listing = {"files": None}
_album_done = set()
_album_lock = __import__("threading").Lock()


def drive_all_files():
    """Every file under #Music on Drive (not only audio) — tells us which sidecars Drive already has."""
    if _all_listing["files"] is None:
        files = set()
        try:
            raw = open(ALL_LISTING_RAW, encoding="utf-8").read()
            files = {d["Path"] for d in json.loads(raw[raw.find("["): raw.rfind("]") + 1] or "[]")}
        except Exception:
            pass
        _all_listing["files"] = files
    return _all_listing["files"]


def _make_sidecar_json(meta, drive_rel, size):
    """A metadata sidecar for a song that has no local copy (same schema as the local ones)."""
    import datetime as _d
    return {
        "file_info": {"filename": os.path.basename(drive_rel), "extension": os.path.splitext(drive_rel)[1].lower(),
                      "size_bytes": size, "size_mb": round((size or 0) / 1048576, 2), "location": "google_drive", "drive_path": drive_rel},
        "audio_properties": {},
        "tags": {"artist": meta.get("artist", ""), "album": meta.get("album", ""), "title": meta.get("title", ""),
                 "track_number": "", "year": "", "genre": "Music"},
        "musicbrainz": {"canonical_artist": "", "canonical_album": "", "canonical_title": "", "release_date": "",
                        "recording_mbid": "", "release_mbid": "", "genres": []},
        "metadata_sidecar": {"version": "1.0", "schema": "antigravity.musicsort.sidecar", "managed_by": "ADDED BY MUSIC LIBRARY MANAGER",
                             "provenance": "ADDED BY MUSIC LIBRARY MANAGER (library sync, Drive-only)",
                             "generated_at": _d.datetime.utcnow().isoformat() + "Z"},
    }


def _cached_lyrics(artist, title):
    """Lyrics from the local lyrics cache only (no online lookups)."""
    try:
        import sqlite3 as _sq
        from ingest import lyrics_service as lsv
        k = f"{lsv.clean_key(artist or '')}::{lsv.clean_key(title or '')}"
        with _sq.connect(lsv.DB_PATH) as c:
            r = c.execute("SELECT plain_lyrics, synced_lyrics FROM lyrics_cache WHERE query_key = ? AND found = 1", (k,)).fetchone()
        return r if r and (r[0] or r[1]) else None
    except Exception:
        return None


def _upload_text(obj, dst_rel):
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        tmp = fh.name
    try:
        drive_upload(tmp, dst_rel)
    finally:
        os.remove(tmp)


def drive_sidecars(row, old_rel, dst_rel):
    """Give the Drive copy at dst_rel its sidecars: move Drive's own, else upload the local ones, else make them."""
    have = drive_all_files()
    base = os.path.splitext(row["target_rel"])[0]
    local_audio = next((os.path.join(LOCAL_ROOT, base + e) for e in AUDIO if os.path.exists(os.path.join(LOCAL_ROOT, base + e))), None)
    done = []
    for ext in SIDE_EXTS:
        target = dst_rel + ext
        if target in have:
            continue
        if old_rel and (old_rel + ext) in have:
            drive_move(old_rel + ext, target); done.append("moved " + ext)
        elif local_audio and os.path.exists(local_audio + ext):
            drive_upload(local_audio + ext, target); done.append("uploaded " + ext)
        elif ext == ".json":
            _upload_text(_make_sidecar_json(row, dst_rel, None), target); done.append("made .json")
        elif ext == ".lyrics.json":
            ly = _cached_lyrics(row["artist"], row["title"])
            if ly:
                _upload_text({"audio_file": os.path.basename(dst_rel), "query": {"artist": row["artist"], "title": row["title"], "album": row["album"]},
                              "lyrics_found": True, "format": "synced_lrc" if ly[1] else "plain", "plain_lyrics": ly[0] or "",
                              "synced_lyrics": ly[1] or ""}, target); done.append("made .lyrics.json")
        have.add(target)
    # album-level files, once per album folder
    album_dir = os.path.dirname(dst_rel)
    with _album_lock:
        if album_dir in _album_done:
            return done
        _album_done.add(album_dir)
    local_album = os.path.join(LOCAL_ROOT, os.path.dirname(base))
    old_album = os.path.dirname(old_rel) if old_rel else None
    names = set()
    if os.path.isdir(local_album):
        names |= {f for f in os.listdir(local_album) if f == "album.json" or f.endswith(".Album.Cover.jpg")}
    if old_album:
        names |= {os.path.basename(p) for p in have if os.path.dirname(p) == old_album and (p.endswith("/album.json") or p.endswith(".Album.Cover.jpg"))}
    for name in names:
        target = f"{album_dir}/{name}"
        if target in have:
            continue
        if old_album and f"{old_album}/{name}" in have:
            drive_move(f"{old_album}/{name}", target); done.append("moved " + name)
        elif os.path.exists(os.path.join(local_album, name)):
            drive_upload(os.path.join(local_album, name), target); done.append("uploaded " + name)
        have.add(target)
    return done


def sidecar_backfill(log=print):
    """Catch-up: songs already sorted on Drive get their sidecars too."""
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM plan WHERE status = 'done' AND (sidecars IS NULL OR sidecars = '')")]
    from concurrent.futures import ThreadPoolExecutor
    log(f"sidecars: catch-up for {len(rows)} songs sorted earlier (4 at a time)…")

    def one(row):
        mv = [a for a in json.loads(row["actions"]) if a["op"] == "move_drive"]
        old_rel, dst = (mv[0]["src"], mv[0]["dst"]) if mv else (None, None)
        if not dst:
            return 0
        try:
            done = drive_sidecars(row, old_rel, dst)
            with db() as c:
                c.execute("UPDATE plan SET sidecars = ? WHERE id = ?", (", ".join(done) or "ok", row["id"]))
            return 1
        except Exception as e:
            log(f"sidecars: ✗ {row['artist']} — {row['title']}: {e}")
            return 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        n = sum(pool.map(one, rows))
    log(f"sidecars: catch-up finished for {n} songs")
    return n


# ================================================================ new arrivals
def place_new_file(path, artist, album, title):
    """Put a freshly downloaded file straight into LIBRARY/<Artist>/<Album>/<NN Title>.<ext> (sidecars too).
    Returns the new path (or the old one if it can't be moved)."""
    if not path or not os.path.exists(path) or path.startswith(LOCAL_ROOT + "/"):
        return path
    ext = os.path.splitext(path)[1]
    rel = target_rel(artist, album, title, ext, _track_no(path))
    dst = os.path.join(LOCAL_ROOT, rel)
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(path):
        return dst                                        # same file already in place
    dst = _free_name(dst)
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(path, dst)
        _move_sidecars(path, dst)
        _prune_empty(path)
        return dst
    except OSError:
        return path


def retarget_unsorted(dry_run=True, log=print):
    """Rows not sorted yet (planned / needs_metadata): work their destination out again with the current naming
    rules. Nothing moves; the destination in every action is updated with it."""
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT id, artist, album, title, target_rel, actions FROM plan WHERE status IN ('planned', 'needs_metadata')")]
    changes = []
    for r in rows:
        old = r["target_rel"] or ""
        if not old:
            continue
        m = re.match(r"^(\d{1,2}(?:-\d{2})?) ", old.split("/")[-1])
        tn = m.group(1) if m else None
        if not tn:                                           # "07 - Title" / "Artist - 07 - Title": the number from the title
            t0 = (r["title"] or "").strip()
            a0 = (r["artist"] or "").strip()
            if a0 and t0.lower().startswith(a0.lower() + " - "):
                t0 = t0[len(a0) + 3:]
            m2 = re.match(r"^(\d{1,2})\s*[-.]\s+", t0)
            tn = m2.group(1) if m2 else None
        art, tit = split_artist_title(r["artist"], clean_title(r["artist"], r["title"]))
        new = target_rel(art, r["album"], tit, os.path.splitext(old)[1], tn)
        if new != old:
            acts = (r["actions"] or "").replace(json.dumps(old)[1:-1], json.dumps(new)[1:-1])
            changes.append((new, new.split("/")[1] if "/" in new else r["album"], acts, time.time(), r["id"], old))
    log(f"{len(changes)} of {len(rows)} unsorted songs get a better destination")
    if not dry_run:
        with db() as c:
            c.executemany("UPDATE plan SET target_rel = ?, album = ?, actions = ?, updated_at = ? WHERE id = ?", [x[:5] for x in changes])
    return {"changed": len(changes), "of": len(rows), "sample": [(x[5], x[0]) for x in changes[:12]]}


# ================================================================ Drive leftovers: files the library index never knew
DRIVE_SKIP_TOPS = {"LIBRARY", "Audiobooks"}           # LIBRARY is the target; audiobooks are not music


def _path_meta(rel):
    """artist / album / title from a Drive path (<…>/<Artist>/<Album>/<NN Title>.ext) — no download needed."""
    parts = rel.split("/")[1:]
    stem = os.path.splitext(parts[-1])[0] if parts else ""
    title = re.sub(r"^\d{1,2}(-\d{1,3})?[\s.\-_]+", "", stem) or stem
    if len(parts) >= 3:
        artist, album = parts[-3], parts[-2]
    elif len(parts) == 2:
        artist, album = parts[0], ""
    else:
        m = re.match(r"^(.+?)\s+-\s+(.+)$", title)
        artist, album, title = (m.group(1), "", m.group(2)) if m else ("", "", title)
    artist = clean_name(artist)
    artist, title = split_artist_title(artist, clean_title(artist, title))
    return artist or "Unknown Artist", album, title


def plan_drive_leftovers(dry_run=True, max_age_h=24, log=print):
    """Every audio file on Drive (outside LIBRARY / Audiobooks) that no plan row covers gets one:
    a song not planned yet → moved into LIBRARY (server-side); another copy of a planned song → archived to
    LIBRARY/_replaced (never deleted), unless it may be the better copy (then status 'review')."""
    listing = drive_listing(max_age_h=max_age_h)
    with db() as c:
        plan = [dict(r) for r in c.execute("SELECT song_key, target_rel, winner_side, winner_path, winner_score, actions, status FROM plan")]
    covered, by_key = set(), {}
    for r in plan:
        by_key[r["song_key"].split("#")[0]] = r
        if r["winner_side"] == "drive" and r["winner_path"]:
            covered.add(r["winner_path"])
        for a in json.loads(r["actions"] or "[]"):
            for f in ("src", "dst"):
                if a.get(f):
                    covered.add(a[f])
    spoken = re.compile(r"(^|/)(audio ?books?|podcasts?|books?|spoken word|librivox)(/|$)", re.I)   # not music, wherever it sits
    left = [p for p in listing if p.split("/")[0] not in DRIVE_SKIP_TOPS and p not in covered and not spoken.search(p)]
    groups = {}
    for p in left:
        artist, album, title = _path_meta(p)
        groups.setdefault(song_key(artist, album, title), []).append((p, artist, album, title))
    now, rows, stats = time.time(), [], {"leftover_files": len(left), "new_songs": 0, "extra_copies": 0, "review": 0}
    for k, files in groups.items():
        files.sort(key=lambda f: (1 if os.path.splitext(f[0])[1].lower() in (".flac", ".wav", ".aiff", ".aif", ".alac") else 0, listing[f[0]]), reverse=True)
        keep = by_key.get(k)
        if keep is None:                                   # a song the plan doesn't have: the best Drive copy goes in
            p, artist, album, title = files[0]
            rel = target_rel(artist, album, title, os.path.splitext(p)[1], (re.match(r"^(\d{1,2})[\s.\-_]", os.path.basename(p)) or [None, None])[1])
            acts = [{"op": "move_drive", "src": p, "dst": f"{DRIVE_TARGET}/{rel}"}]
            acts += [{"op": "archive_drive", "src": f[0], "keep": f"{DRIVE_TARGET}/{rel}"} for f in files[1:]]
            rows.append((k, artist, album, title, rel, "drive", p, json.dumps({"size": listing[p]}), json.dumps(acts), 0, "[]", now, now,
                         "needs_metadata" if junk_artist(artist) else "planned"))
            stats["new_songs"] += 1
            stats["extra_copies"] += len(files) - 1
            continue
        keep_rel = f"{DRIVE_TARGET}/{keep['target_rel']}"
        best_ext = os.path.splitext(keep["winner_path"] or "")[1].lower()
        for p, artist, album, title in files:              # more copies of a song already planned
            lossless = os.path.splitext(p)[1].lower() in (".flac", ".wav", ".aiff", ".aif", ".alac")
            maybe_better = lossless and best_ext not in (".flac", ".wav", ".aiff", ".aif", ".alac")
            rows.append((f"{k}#copy#{p}", artist, album, title, keep["target_rel"], "drive", p, json.dumps({"size": listing[p]}),
                         json.dumps([{"op": "archive_drive", "src": p, "keep": keep_rel}]), 0, "[]", now, now,
                         "review" if maybe_better else "planned"))
            stats["review" if maybe_better else "extra_copies"] += 1
    log(f"Drive leftovers: {stats}")
    if dry_run:
        return dict(stats, sample=[(r[6], r[4], r[13], json.loads(r[8])[0]["op"]) for r in rows[:25]])
    with db() as c:
        c.executemany("""INSERT OR IGNORE INTO plan (song_key, artist, album, title, target_rel, winner_side, winner_path, winner_score,
                         actions, tie, library_ids, created_at, updated_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    return stats


# ================================================================ placeholder albums → real album or Singles
AUDIO_EXTS = (".mp3", ".m4a", ".flac", ".wav", ".aiff", ".aif", ".ogg", ".opus", ".wma", ".aac", ".alac")


def fix_placeholder_folders(dry_run=True, log=print):
    """Songs filed under a radio / playlist placeholder (LIBRARY/<Artist>/Indie88 Broadcast/…) move to
    LIBRARY/<Artist>/<real album or Singles>/<NN Title>; their Drive copies move the same way (server-side);
    library paths are repointed. The placeholder's own album.json / cover are archived, never deleted."""
    local_map, drive_map, moves = {}, {}, []
    for artist_dir in sorted(os.listdir(LOCAL_ROOT)):
        ad = os.path.join(LOCAL_ROOT, artist_dir)
        if not os.path.isdir(ad) or artist_dir.startswith("_"):
            continue
        for sub in os.listdir(ad):
            sd = os.path.join(ad, sub)
            if not (os.path.isdir(sd) and is_placeholder_album(sub)) or sub == "Singles":
                continue
            for f in sorted(os.listdir(sd)):
                src = os.path.join(sd, f)
                if not f.lower().endswith(AUDIO_EXTS):
                    continue
                title = re.sub(r"^\d{1,2}(-\d{1,3})?[\s.\-_]+", "", os.path.splitext(f)[0])
                artist = artist_dir
                try:
                    from mutagen import File as MF
                    mf = MF(src, easy=True)
                    if mf and mf.tags:
                        title = (mf.tags.get("title") or [title])[0] or title
                        artist = (mf.tags.get("artist") or [artist])[0] or artist
                except Exception:
                    pass
                art, tit = split_artist_title(artist_dir, clean_title(artist_dir, title))
                rel = target_rel(art, sub, tit, os.path.splitext(f)[1], _track_no(src))
                dst = os.path.join(LOCAL_ROOT, rel)
                if os.path.abspath(dst) == os.path.abspath(src):
                    continue
                moves.append((src, dst))
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT id, artist, album, title, target_rel, status, actions FROM plan")]
    plan_fix = []
    for r in rows:
        parts = (r["target_rel"] or "").split("/")
        dirty = clean_name(parts[0]) != parts[0] if parts else False
        if len(parts) >= 3 and ((is_placeholder_album(parts[1]) and parts[1] != "Singles") or dirty or clean_name(parts[1], underscores=False) != parts[1]):
            art, tit = split_artist_title(r["artist"], clean_title(r["artist"], r["title"]))
            new_rel = target_rel(art, parts[1], tit, os.path.splitext(r["target_rel"])[1],
                                 (re.match(r"^(\d{1,2}(?:-\d{2})?) ", parts[-1]) or [None, None])[1])
            if new_rel != r["target_rel"]:
                plan_fix.append((r, new_rel))
    log(f"{len(moves)} local files and {len(plan_fix)} planned songs are filed under a radio / playlist name")
    if dry_run:
        return {"local": [(s, d) for s, d in moves[:15]], "plan": [(r["target_rel"], n, r["status"]) for r, n in plan_fix],
                "local_total": len(moves), "plan_total": len(plan_fix)}
    archive = os.path.join(LOCAL_ROOT, "_replaced", time.strftime("%Y-%m-%d"), "placeholder-albums")
    for src, dst in moves:
        dst = _free_name(dst)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            _move_sidecars(src, dst)
            local_map[src] = dst
        except OSError as e:
            log(f"✗ {src}: {e}")
    for d in {os.path.dirname(s) for s, _ in moves}:              # what is left of a placeholder folder: archive it
        if os.path.isdir(d) and not any(f.lower().endswith(AUDIO_EXTS) for f in os.listdir(d)):
            left = [f for f in os.listdir(d) if not f.startswith(".")]
            if left:
                tgt = os.path.join(archive, os.path.relpath(d, LOCAL_ROOT))
                os.makedirs(tgt, exist_ok=True)
                for f in left:
                    try:
                        shutil.move(os.path.join(d, f), os.path.join(tgt, f))
                    except OSError:
                        pass
            _prune_empty(os.path.join(d, "x"))
    # repair: library rows still pointing at a file an earlier (interrupted) run already moved
    try:
        from visualize import library_view as lv
        tracks, _ = lv.get_tracks()
        for old in tracks["HDD Path"].astype(str):
            parts = old.split("/")
            if not old.startswith(LOCAL_ROOT + "/") or old in local_map or os.path.exists(old) or len(parts) < 7 or not is_placeholder_album(parts[-2]):
                continue
            fa, f = parts[-3], parts[-1]
            title = re.sub(r"^\d{1,2}(-\d{1,3})?[\s.\-_]+", "", os.path.splitext(f)[0])
            art, tit = split_artist_title(fa, clean_title(fa, title))
            cand = os.path.join(LOCAL_ROOT, target_rel(art, parts[-2], tit, os.path.splitext(f)[1], _track_no(old)))
            if not os.path.exists(cand):                    # moved under a tag title: look for it by name
                import glob as _g
                hits = _g.glob(os.path.join(LOCAL_ROOT, _g.escape(_safe(clean_name(art), "Unknown Artist")), "*", "*" + _g.escape(_safe(tit, "x"))[:60] + "*"))
                cand = hits[0] if len(hits) == 1 else None
            if cand and os.path.exists(cand):
                local_map[old] = cand
        log(f"repair: {len(local_map)} library paths to point at files already moved")
    except Exception as e:
        log(f"repair skipped: {e}")
    from concurrent.futures import ThreadPoolExecutor
    drive_moved = [0]

    def fix_row(item):
        r, new_rel = item
        acts = json.loads(r.get("actions") or "[]") if r.get("actions") else []
        has_drive_copy = r["status"] == "done" and any(a.get("op") in ("move_drive", "upload") for a in acts)
        if has_drive_copy:                                 # the Drive copy sits at the old place: move it there too
            try:
                drive_move(f"{DRIVE_TARGET}/{r['target_rel']}", f"{DRIVE_TARGET}/{new_rel}")
                drive_map[f"{DRIVE_TARGET}/{r['target_rel']}"] = f"{DRIVE_TARGET}/{new_rel}"
                drive_moved[0] += 1
                for ext in (".json", ".lyrics.json", ".COVER.jpg"):
                    try:
                        drive_move(f"{DRIVE_TARGET}/{r['target_rel']}{ext}", f"{DRIVE_TARGET}/{new_rel}{ext}")
                    except Exception:
                        pass
            except Exception as e:
                log(f"✗ Drive {r['target_rel']}: {e}")
                return
        with db() as c:
            c.execute("UPDATE plan SET target_rel = ?, album = ?, updated_at = ? WHERE id = ?",
                      (new_rel, new_rel.split("/")[1], time.time(), r["id"]))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fix_row, plan_fix))
    drive_moved = drive_moved[0]
    changed = _repoint_library(local_map, drive_map)
    log(f"moved {len(local_map)} local files, {drive_moved} Drive files; {len(plan_fix)} plan rows updated; {changed} library rows repointed")
    return {"local_moved": len(local_map), "drive_moved": drive_moved, "plan_updated": len(plan_fix), "repointed": changed}


# ================================================================ executor
_run_state = {"running": False, "phase": "", "done": 0, "total": 0, "errors": 0, "current": "", "log": [], "stop": False}


def _log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    _run_state["log"] = (_run_state["log"] + [line])[-200:]
    try:
        with open(os.path.join(config.PROJECT_ROOT, "logs", "library_sync.log"), "a") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def _rclone(*args, timeout=600):
    p = subprocess.run(["rclone", *args] + RCLONE_FLAGS, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip().splitlines()[-1][:300] if (p.stderr or p.stdout).strip() else f"rclone {args[0]} failed")
    return p.stdout


# ---- Drive through ONE long-running rclone (remote control daemon): signed in once, folder lookups cached,
#      so a move is a single metadata call (server-side: Drive just changes the file's parent / name — no data moves).
RCD_PORT = 5579
_rcd = {"proc": None}
_rcd_lock = __import__("threading").Lock()


def _rcd_url():
    import urllib.request
    with _rcd_lock:
        alive = False
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{RCD_PORT}/rc/noop", data=b"{}",
                                                          headers={"Content-Type": "application/json"}), timeout=3)
            alive = True
        except Exception:
            pass
        if not alive:
            _rcd["proc"] = subprocess.Popen(["rclone", "rcd", "--rc-no-auth", f"--rc-addr=127.0.0.1:{RCD_PORT}",
                                             "--drive-pacer-min-sleep", "100ms"] + RCLONE_FLAGS,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            for _ in range(40):
                time.sleep(0.25)
                try:
                    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{RCD_PORT}/rc/noop", data=b"{}",
                                                                  headers={"Content-Type": "application/json"}), timeout=3)
                    break
                except Exception:
                    continue
    return f"http://127.0.0.1:{RCD_PORT}"


def _rc(cmd, timeout=600, **params):
    import urllib.request
    import urllib.error
    req = urllib.request.Request(f"{_rcd_url()}/{cmd}", data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", str(e))
        except Exception:
            msg = str(e)
        raise RuntimeError(f"{cmd}: {msg}"[:300])


def _drive_fs():
    return DRIVE_REMOTE.split(":")[0] + ":"


def _drive_rel(rel):
    return DRIVE_REMOTE.split(":", 1)[1].rstrip("/") + "/" + rel


_made_dirs = set()
_mkdir_lock = __import__("threading").Lock()


def drive_mkdir(rel_dir):
    """Create a Drive folder exactly once (Drive allows duplicate folder names, so parallel moves must not race to create it)."""
    with _mkdir_lock:
        parts = rel_dir.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            if d in _made_dirs:
                continue
            _rc("operations/mkdir", fs=_drive_fs(), remote=_drive_rel(d))
            _made_dirs.add(d)


def drive_move(src_rel, dst_rel):
    """Server-side move/rename on Drive (metadata only). The destination folder is created first, once."""
    drive_mkdir(os.path.dirname(dst_rel))
    _rc("operations/movefile", srcFs=_drive_fs(), srcRemote=_drive_rel(src_rel), dstFs=_drive_fs(), dstRemote=_drive_rel(dst_rel))


def drive_upload(local_path, dst_rel):
    _rc("operations/copyfile", timeout=3600, srcFs="/", srcRemote=local_path.lstrip("/"), dstFs=_drive_fs(), dstRemote=_drive_rel(dst_rel))


def _drive_size(rel):
    try:
        r = _rc("operations/stat", fs=_drive_fs(), remote=_drive_rel(rel), timeout=120)
    except RuntimeError:
        return None
    item = r.get("item") or {}
    return item.get("Size")


def _free_name(path):
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(path):
        path = f"{base} ({i}){ext}"; i += 1
    return path


def _prune_empty(start):
    """Tidy up: remove folders left empty by the moves (never a library root)."""
    roots = {os.path.abspath(r) for r in LOCAL_ROOTS + [LOCAL_ROOT]}
    d = os.path.dirname(start)
    while d and os.path.abspath(d) not in roots and d.startswith("/home/anthony/Music/"):
        try:
            leftovers = [f for f in os.listdir(d) if not f.startswith(".")]
            if leftovers:
                break
            for f in os.listdir(d):                        # .DS_Store and the like
                os.remove(os.path.join(d, f))
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)


def _move_sidecars(src, dst):
    for ext in (".json", ".lyrics.json", ".COVER.jpg"):
        if os.path.exists(src + ext) and not os.path.exists(dst + ext):
            try:
                shutil.move(src + ext, dst + ext)
            except OSError:
                pass


# Every other holder of a local file path: (table, column). Repointed with one UPDATE ... FROM (VALUES ...) each.
_PG_PATH_COLUMNS = [("cbc_playlogs", "local_path"), ("indie88_playlogs", "local_path"),
                    ("online_playlist_tracks", "local_path"), ("local_files", "hdd_path")]


def _repoint_library(local_map, drive_map):
    """Point library rows at the new paths (HDD Path / GDrive Path), in one pass over the master CSV
    (atomic rewrite through process.master_index), then every other path holder in batched updates."""
    if not local_map and not drive_map:
        return 0
    from process import master_index
    changed = master_index.repoint(local_map, drive_map, backup_suffix=".bak-before-library-sync")
    pairs = [(old, new) for old, new in local_map.items() if os.path.isabs(old) and old != new]
    if pairs:
        _repoint_pg(pairs)
        _repoint_cart(pairs)
    return changed


def _repoint_pg(pairs):
    """Radio plays, playlist tracks and local_files keep their own file path: one batched UPDATE per table (B-13)."""
    try:
        from psycopg2.extras import execute_values
        from storage.db_pg import get_db_cursor
    except Exception as e:
        print(f"library_sync: could not repoint database paths: {e}")
        return
    for table, col in _PG_PATH_COLUMNS:
        # local_files.hdd_path is UNIQUE: skip a pair whose new path is already listed there
        guard = (f" AND NOT EXISTS (SELECT 1 FROM cratedigging.{table} x WHERE x.{col} = v.new)"
                 if table == "local_files" else "")
        try:
            with get_db_cursor(commit=True) as cur:
                execute_values(cur, f"""UPDATE cratedigging.{table} t SET {col} = v.new
                                        FROM (VALUES %s) AS v(old, new) WHERE t.{col} = v.old{guard}""",
                               pairs, page_size=1000)
        except Exception as e:
            print(f"library_sync: could not repoint {table}.{col}: {e}")


def _repoint_cart(pairs):
    """Download Cart rows whose finished file moved."""
    try:
        from process import download_cart as cart
        with cart._db() as c:
            c.executemany("UPDATE cart SET result_path = ? WHERE result_path = ?", [(new, old) for old, new in pairs])
    except Exception as e:
        print(f"library_sync: could not repoint cart results: {e}")


_batch_lock = __import__("threading").Lock()


def run_batch(n=100, phase="local"):
    """Execute the next n songs of one phase. local: sort + archive on this machine. drive: upload better copies + sort Drive."""
    if not _batch_lock.acquire(blocking=False):          # one batch at a time, whoever starts it
        return {"error": "a batch is already running"}
    try:
        return _run_batch(n, phase)
    finally:
        _batch_lock.release()


def _run_batch(n, phase):
    has_local = "(actions LIKE '%move_local%' OR actions LIKE '%archive_local%')"
    with db() as c:
        if phase == "local":
            rows = [dict(r) for r in c.execute(f"SELECT * FROM plan WHERE status = 'planned' AND {has_local} ORDER BY id LIMIT ?", (n,))]
        else:   # after phase 1, plus songs that only exist on Drive (nothing to do locally)
            rows = [dict(r) for r in c.execute(f"""SELECT * FROM plan WHERE status = 'local_done' OR (status = 'planned' AND NOT {has_local})
                                                   ORDER BY id LIMIT ?""", (n,))]
    _run_state.update(running=True, phase=phase, done=0, total=len(rows), errors=0, stop=False)
    stamp = time.strftime("%Y-%m-%d")
    local_map, drive_map = {}, {}
    import threading as _th
    from concurrent.futures import ThreadPoolExecutor
    map_lock = _th.Lock()

    conn = db(check_same_thread=False)                   # one connection for the whole batch (B-13)
    conn_lock = _th.Lock()

    def plan_update(sql, args):
        with conn_lock:
            conn.execute(sql, args)
            conn.commit()

    def do_row(row):
        if _run_state["stop"]:
            return
        _run_state["current"] = f"{row['artist']} — {row['title']}"
        lm, dm = {}, {}
        try:
            for a in json.loads(row["actions"]):
                op = a["op"]
                if phase == "local" and op == "move_local":
                    if not os.path.exists(a["src"]):
                        if os.path.exists(a["dst"]):          # already moved (e.g. an earlier run): nothing to do
                            if a.get("orig"):
                                lm[a["orig"]] = a["dst"]
                            lm[a["src"]] = a["dst"]
                            continue
                        raise RuntimeError(f"missing: {a['src']}")
                    os.makedirs(os.path.dirname(a["dst"]), exist_ok=True)
                    dst = a["dst"]
                    if os.path.exists(dst) and os.path.getsize(dst) != os.path.getsize(a["src"]):
                        dst = _free_name(dst)
                    if not os.path.exists(dst):
                        shutil.move(a["src"], dst)
                        _move_sidecars(a["src"], dst)
                    if a.get("orig"):
                        lm[a["orig"]] = dst
                    lm[a["src"]] = dst
                    _prune_empty(a["src"])
                elif phase == "local" and op == "archive_local":
                    if os.path.exists(a["src"]):
                        arch = _free_name(os.path.join(LOCAL_ROOT, "_replaced", stamp, os.path.relpath(a["src"], "/home/anthony/Music")))
                        os.makedirs(os.path.dirname(arch), exist_ok=True)
                        shutil.move(a["src"], arch)
                        _move_sidecars(a["src"], arch)
                        _prune_empty(a["src"])
                    if a.get("orig"):
                        lm[a["orig"]] = a["keep"]
                    lm[a["src"]] = a["keep"]
                elif phase == "drive" and op == "move_drive":
                    drive_move(a["src"], a["dst"])                 # metadata only: new parent folder / name
                    dm[a["src"]] = a["dst"]
                    side = drive_sidecars(row, a["src"], a["dst"])  # sidecars: move Drive's own, else upload local, else make
                    plan_update("UPDATE plan SET sidecars = ? WHERE id = ?", (", ".join(side) or "ok", row["id"]))
                elif phase == "drive" and op == "upload":
                    if not os.path.exists(a["src"]):
                        raise RuntimeError(f"local file not in place yet: {a['src']}")
                    drive_upload(a["src"], a["dst"])
                    if _drive_size(a["dst"]) != os.path.getsize(a["src"]):
                        raise RuntimeError("upload size check failed")
                elif phase == "drive" and op == "archive_drive":
                    drive_move(a["src"], f"{DRIVE_TARGET}/_replaced/{stamp}/{a['src']}")
                    dm[a["src"]] = a["keep"]
            plan_update("UPDATE plan SET status = ?, error = NULL, updated_at = ? WHERE id = ?",
                        ("local_done" if phase == "local" else "done", time.time(), row["id"]))
            _log(f"{phase}: ✓ {row['artist']} — {row['title']}  →  {row['target_rel']}")
        except Exception as e:
            _run_state["errors"] += 1
            plan_update("UPDATE plan SET status = 'error', error = ?, updated_at = ? WHERE id = ?", (str(e)[:300], time.time(), row["id"]))
            _log(f"{phase}: ✗ {row['artist']} — {row['title']}: {e}")
        finally:
            with map_lock:
                local_map.update(lm); drive_map.update(dm)
                _run_state["done"] += 1

    try:
        # Drive: 4 at once (metadata moves, well within Drive's write limits); local disk moves one at a time
        with ThreadPoolExecutor(max_workers=4 if phase == "drive" else 1) as pool:
            list(pool.map(do_row, rows))
        if _run_state["stop"]:
            _log("stopped by request")
    finally:
        try:
            conn.close()
        except Exception:
            pass
        changed = _repoint_library(local_map, drive_map)
        _log(f"{phase} batch finished: {_run_state['done']} songs, {_run_state['errors']} errors, {changed} library paths updated")
        _run_state.update(running=False, current="")
    return {"phase": phase, "songs": _run_state["done"], "errors": _run_state["errors"]}
