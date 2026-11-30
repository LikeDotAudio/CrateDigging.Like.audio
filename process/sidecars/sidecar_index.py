"""One shared, mtime-incremental index of the song / album sidecars and cover images (audit B-03).

Replaces five separate walkers of the same trees (app._sidecar_index_build, library_view._sidecar_index,
/api/sidecars, /api/albums, data_model._walk_library).

Roots: the music LIBRARY, "itunes and wav files", ONLINE PLAYLISTS/downloads. "_replaced" folders (old
copies archived by Library Sync / the Download Cart) are skipped.

Refresh: at most every REFRESH_SECS, in a background thread (only the very first call waits). A folder
is re-listed only when its mtime changed; a JSON file is re-parsed only when its mtime changed.

Public interface (snapshots are read-only; never mutate what you get back):
    get_index()            current Snapshot (.gen changes only when something on disk changed)
    refresh(wait=False)    force a refresh now (wait=True: block until done)
    song_sidecar(audio)    entry for <audio>.json, or None
    album_sidecar(folder)  entry for <folder>/album.json, or None
    song_map(norm)         {(norm(artist), norm(title)): entry} over tags + MusicBrainz names (first wins)
    cover_for(audio)       <audio>.COVER.jpg, else the folder's *.Album.Cover.jpg / album.COVER.jpg, else ""
    library_counts(root)   decoration counts + one sample path of each kind under root (Data Model tab)

Song entry keys: path, filename, rel_path, audio_file, dir, size_mb, duration, bitrate, artist, album, title,
tag_artist, tag_title, mb_artist, mb_title, created_at, lyrics_path, has_lyrics_sidecar, lyrics_found,
lyrics_format.  Album entry keys: album_name, artist, path, rel_path, folder_path, total_tracks,
total_duration, total_size_mb, release_date, generated_at.
"""
import json
import os
import sys
import threading
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
import config  # noqa: E402

MUSIC_DIR = config.MUSIC_ROOT
ROOTS = [config.MUSIC_LIBRARY_DIR, config.ITUNES_DIR, config.ONLINE_DOWNLOADS_DIR]
REFRESH_SECS = 60
SCHEMA = "antigravity.musicsort.sidecar"
SKIP_DIRS = {"_replaced"}
_MISSING = object()


class Snapshot:
    __slots__ = ("gen", "built_at", "took", "dirs", "songs", "by_json", "albums", "by_album_dir", "_maps")

    def __init__(self, gen, dirs, songs, albums, took):
        self.gen, self.built_at, self.took = gen, time.time(), took
        self.dirs = dirs                                 # dir -> _Dir (walk order)
        self.songs = songs                               # song entries, walk order
        self.by_json = {e["path"]: e for e in songs}
        self.albums = albums                             # album entries, walk order
        self.by_album_dir = {os.path.dirname(a["path"]): a for a in albums}
        self._maps = {}


class _Dir:
    __slots__ = ("mtime", "files", "subdirs")

    def __init__(self, mtime, files, subdirs):
        self.mtime, self.files, self.subdirs = mtime, files, subdirs   # files: tuple of names (listing order)


_snap = None
_gen = 0
_dirs = {}            # dir -> _Dir (last listing)
_parsed = {}          # json path -> (mtime_ns, parsed dict | None)
_build_lock = threading.Lock()
_state_lock = threading.Lock()
_bg = {"on": False}


# ---------------------------------------------------------------- parsing
def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _parse_song(path):
    d = _load(path)
    if not isinstance(d, dict) or (d.get("metadata_sidecar") or {}).get("schema") != SCHEMA:
        return None
    tags, mb = d.get("tags") or {}, d.get("musicbrainz") or {}
    fi, ap = d.get("file_info") or {}, d.get("audio_properties") or {}
    return {
        "size_mb": fi.get("size_mb", 0), "duration": ap.get("duration_formatted", "-"),
        "bitrate": ap.get("bitrate_kbps", "-"), "created_at": fi.get("created_at", ""),
        "artist": tags.get("artist", "") or mb.get("canonical_artist", ""),
        "album": tags.get("album", "") or mb.get("canonical_album", ""),
        "title": tags.get("title", "") or mb.get("canonical_title", ""),
        "tag_artist": tags.get("artist"), "tag_title": tags.get("title"),
        "mb_artist": mb.get("canonical_artist"), "mb_title": mb.get("canonical_title"),
    }


def _parse_lyrics(path):
    d = _load(path)
    if not isinstance(d, dict):
        return {}
    return {"lyrics_found": d.get("lyrics_found", False), "format": d.get("format", "none")}


def _parse_album(path):
    d = _load(path)
    if not isinstance(d, dict):
        return None
    return {
        "album_name": d.get("album_name", ""), "artist": d.get("artist", ""),
        "folder_path": d.get("folder_path", _MISSING),
        "total_tracks": d.get("total_tracks_in_folder", 0), "total_duration": d.get("total_duration", "-"),
        "total_size_mb": d.get("total_size_mb", 0), "release_date": d.get("release_date", "-"),
        "generated_at": (d.get("metadata_sidecar") or {}).get("generated_at", ""),
    }


def _cached(path, parser, seen):
    """Parsed content of a file, re-parsed only when its mtime changed. Returns (value, changed)."""
    try:
        m = os.stat(path).st_mtime_ns
    except OSError:
        return None, path in _parsed
    seen.add(path)
    old = _parsed.get(path)
    if old and old[0] == m:
        return old[1], False
    v = parser(path)
    _parsed[path] = (m, v)
    return v, True


# ---------------------------------------------------------------- walk
def _list_dir(d):
    """(mtime, files, subdirs) for a folder, re-listed only when its mtime changed. Returns (_Dir|None, changed)."""
    try:
        m = os.stat(d).st_mtime_ns
    except OSError:
        return None, d in _dirs
    old = _dirs.get(d)
    if old and old.mtime == m:
        return old, False
    files, subdirs = [], []
    try:
        with os.scandir(d) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in SKIP_DIRS:
                            subdirs.append(e.name)
                    else:
                        files.append(e.name)
                except OSError:
                    continue
    except OSError:
        return None, True
    info = _Dir(m, tuple(files), tuple(subdirs))
    _dirs[d] = info
    return info, True


def _build():
    t0 = time.time()
    changed = False
    seen_dirs, seen_files = set(), set()
    dirs, songs, albums = {}, [], []
    for root in ROOTS:
        stack = [root]
        while stack:
            d = stack.pop()
            if d in seen_dirs:
                continue
            seen_dirs.add(d)
            info, ch = _list_dir(d)
            changed |= ch
            if info is None:
                continue
            dirs[d] = info
            names = set(info.files)
            for f in info.files:
                if not f.endswith(".json"):
                    continue
                p = os.path.join(d, f)
                if f == "album.json":
                    a, ch = _cached(p, _parse_album, seen_files)
                    changed |= ch
                    if a is not None:
                        albums.append(dict(a, path=p, rel_path=os.path.relpath(p, MUSIC_DIR),
                                           folder_path=d if a["folder_path"] is _MISSING else a["folder_path"]))
                    continue
                if f.endswith(".lyrics.json"):
                    continue
                s, ch = _cached(p, _parse_song, seen_files)
                changed |= ch
                if s is None:
                    continue
                lp = p[:-5] + ".lyrics.json"
                has_l = (f[:-5] + ".lyrics.json") in names
                lyr = {}
                if has_l:
                    lyr, ch = _cached(lp, _parse_lyrics, seen_files)
                    changed |= ch
                    lyr = lyr or {}
                songs.append(dict(s, path=p, filename=f, rel_path=os.path.relpath(p, MUSIC_DIR), audio_file=f[:-5],
                                  dir=d, lyrics_path=lp, has_lyrics_sidecar=has_l,
                                  lyrics_found=lyr.get("lyrics_found", False), lyrics_format=lyr.get("format", "none")))
            # walk order = os.walk top-down (stack, so push in reverse)
            stack.extend(os.path.join(d, s) for s in reversed(info.subdirs))
    # forget folders / files that disappeared
    for d in [d for d in _dirs if d not in seen_dirs]:
        del _dirs[d]
        changed = True
    for p in [p for p in _parsed if p not in seen_files]:
        del _parsed[p]
        changed = True
    return dirs, songs, albums, changed, time.time() - t0


def refresh(wait=False):
    """Bring the index up to date. wait=False returns at once if a refresh is already running."""
    global _snap, _gen
    if not _build_lock.acquire(blocking=wait):
        return _snap
    try:
        dirs, songs, albums, changed, took = _build()
        with _state_lock:
            if changed or _snap is None:
                _gen += 1
                _snap = Snapshot(_gen, dirs, songs, albums, took)
            else:
                _snap.built_at = time.time()
        return _snap
    finally:
        _build_lock.release()


def _bg_refresh():
    try:
        refresh(wait=False)
    except Exception as e:
        print(f"sidecar_index: refresh failed: {e}", flush=True)
    finally:
        _bg["on"] = False


def get_index():
    """The current snapshot. Stale (> REFRESH_SECS) -> refreshed in the background; the first call builds it."""
    s = _snap
    if s is None:
        return refresh(wait=True)
    if time.time() - s.built_at > REFRESH_SECS and not _bg["on"]:
        _bg["on"] = True
        threading.Thread(target=_bg_refresh, name="sidecar-index", daemon=True).start()
    return s


# ---------------------------------------------------------------- lookups
def song_sidecar(audio_path):
    return get_index().by_json.get(str(audio_path) + ".json")


def album_sidecar(folder):
    return get_index().by_album_dir.get(str(folder).rstrip("/"))


def song_map(norm, snap=None):
    """{(norm(artist), norm(title)): entry} from tags then MusicBrainz names; first entry in walk order wins.
    Cached per snapshot and normaliser."""
    s = snap or get_index()
    m = s._maps.get(norm)
    if m is None:
        m = {}
        for e in s.songs:
            for a, t in ((e["tag_artist"], e["tag_title"]), (e["mb_artist"], e["mb_title"])):
                if a and t:
                    m.setdefault((norm(a), norm(t)), e)
        s._maps[norm] = m
    return m


def cover_for(audio_path, snap=None):
    s = snap or get_index()
    folder, name = os.path.split(str(audio_path))
    info = s.dirs.get(folder)
    if info is None:
        return ""
    if name + ".COVER.jpg" in info.files:
        return audio_path + ".COVER.jpg"
    for f in info.files:
        if f.endswith(".Album.Cover.jpg") or f == "album.COVER.jpg":
            return os.path.join(folder, f)
    return ""


def library_counts(root=None, snap=None):
    """Counts of song/lyrics/album JSON and covers under root (default: LIBRARY) + the first path of each kind."""
    s = snap or get_index()
    root = (root or config.MUSIC_LIBRARY_DIR).rstrip("/")
    counts = {"songs_json": 0, "lyrics_json": 0, "album_json": 0, "song_covers": 0, "album_covers": 0}
    samples = {}
    for d, info in s.dirs.items():
        if d != root and not d.startswith(root + "/"):
            continue
        for f in info.files:
            if f == "album.json":
                counts["album_json"] += 1; samples.setdefault("album", os.path.join(d, f))
            elif f.endswith(".lyrics.json"):
                counts["lyrics_json"] += 1; samples.setdefault("lyrics", os.path.join(d, f))
            elif f.endswith(".json"):
                counts["songs_json"] += 1; samples.setdefault("song", os.path.join(d, f))
            elif f.endswith(".Album.Cover.jpg"):
                counts["album_covers"] += 1
            elif f.endswith(".COVER.jpg"):
                counts["song_covers"] += 1
    return counts, samples
