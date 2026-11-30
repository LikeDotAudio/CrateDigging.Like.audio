"""In-memory key index of the master library CSV (audit B-12, short-term fix).

The 15 MB master CSV used to be read for every Download Cart song (find_existing_copy, add_to_library).
This module keeps one parsed index — song key -> HDD paths, and the set of HDD paths — rebuilt only when
the CSV's (mtime, size) changes, and does every write to the CSV:

    lookup(artist, title)      HDD paths of the rows for that song, in file order
    has_hdd_path(path)         is a row already pointing at this file?
    add_row(row)               append one row (dict keyed by header); index updated in place
    swap_path(old, new, ...)   repoint rows at a new file (atomic rewrite: temp file + os.replace)
    repoint(local_map, drive_map)  Library Sync's batch repoint (atomic rewrite)
    LOCK                       the one lock for every CSV writer in this process

All writes go through the symlink's real path, so data/archives/merged_master_catalog.csv stays the
real file and the root symlink survives. Not thread-safe across processes (same as before).
"""
import csv
import os
import shutil
import sys
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
import config  # noqa: E402
from functions.keys import song_key  # noqa: E402

LOCK = threading.RLock()
_SYMLINK = os.path.join(config.PROJECT_ROOT, "all_songs_master_library.csv")
_state = {"sig": None, "path": None, "header": None, "by_key": {}, "hdd": set()}


def master_path():
    """The real file behind the master CSV symlink (resolved on every call)."""
    return os.path.realpath(_SYMLINK if os.path.exists(_SYMLINK) else config.MASTER_CSV)


def _sig(path):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size)


def _index_rows(header, rows):
    idx = {h: i for i, h in enumerate(header)}
    ia, it, ih = idx.get("Artist"), idx.get("Song Title"), idx.get("HDD Path")
    by_key, hdd = {}, set()
    for r in rows:
        n = len(r)
        a = r[ia] if ia is not None and ia < n else ""
        t = r[it] if it is not None and it < n else ""
        hp = r[ih] if ih is not None and ih < n else ""
        by_key.setdefault(song_key(a, t), []).append(hp)
        if hp:
            hdd.add(hp)
    return by_key, hdd


def _publish(path, header, rows):
    by_key, hdd = _index_rows(header, rows)
    _state.update(sig=_sig(path), path=path, header=header, by_key=by_key, hdd=hdd)


def _ensure():
    """Reload the index when the file changed on disk (caller holds LOCK)."""
    path = master_path()
    sig = _sig(path)
    if _state["sig"] == sig and _state["path"] == path:
        return
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        header = next(rd)
        rows = list(rd)
    _publish(path, header, rows)


def lookup(artist, title):
    """HDD Path values (may be '' or relative) of every row whose artist+title key matches, in file order."""
    with LOCK:
        _ensure()
        return list(_state["by_key"].get(song_key(artist, title), ()))


def has_hdd_path(path):
    with LOCK:
        _ensure()
        return path in _state["hdd"]


def header():
    with LOCK:
        _ensure()
        return list(_state["header"])


def _backup(path, suffix):
    if suffix:
        b = path + suffix
        if not os.path.exists(b):
            shutil.copy2(path, b)


def add_row(row, backup_suffix=None):
    """Append one row (dict keyed by column name; missing columns are ''). Append-only: the file is not rewritten."""
    with LOCK:
        _ensure()
        path, hdr = _state["path"], _state["header"]
        _backup(path, backup_suffix)
        vals = [str(row.get(h, "") if row.get(h) is not None else "") for h in hdr]
        with open(path, "a", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow(vals)
        # keep the index current without re-reading 15 MB
        idx = {h: i for i, h in enumerate(hdr)}
        hp = vals[idx["HDD Path"]] if "HDD Path" in idx else ""
        _state["by_key"].setdefault(song_key(row.get("Artist"), row.get("Song Title")), []).append(hp)
        if hp:
            _state["hdd"].add(hp)
        _state["sig"] = _sig(path)
        return True


def rewrite(mutate, backup_suffix=None):
    """Read every row, call mutate(header, rows) (edits rows in place, returns a change count), and when
    anything changed write the file atomically: temp file in the same folder, fsync, os.replace."""
    with LOCK:
        path = master_path()
        with open(path, newline="", encoding="utf-8") as fh:
            rd = csv.reader(fh)
            hdr = next(rd)
            rows = list(rd)
        changed = mutate(hdr, rows)
        if not changed:
            _publish(path, hdr, rows)
            return 0
        _backup(path, backup_suffix)
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(hdr)
            w.writerows(rows)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            shutil.copymode(path, tmp)
        except OSError:
            pass
        os.replace(tmp, path)
        _publish(path, hdr, rows)
        return changed


def swap_path(old, new, size_mb=None, resolve=None, backup_suffix=None):
    """Rows whose HDD Path is `old` (or resolves to it through resolve()) now point at `new`.
    Returns the number of rows changed (0 = nothing pointed at `old`; the file is not rewritten)."""
    base = os.path.basename(old)

    def mutate(hdr, rows):
        idx = {h: i for i, h in enumerate(hdr)}
        ih, isz = idx["HDD Path"], idx.get("HDD Size (MB)")
        n = 0
        for r in rows:
            hp = r[ih] if len(r) > ih else ""
            # cheap filter first, then make sure the row really points at the file being replaced
            if hp and hp.endswith(base) and (hp == old or (resolve and resolve(hp) == old)):
                r[ih] = new
                if size_mb is not None and isz is not None and len(r) > isz:
                    r[isz] = str(size_mb)
                n += 1
        return n
    return rewrite(mutate, backup_suffix)


def repoint(local_map, drive_map, backup_suffix=None):
    """Library Sync: HDD Path / GDrive Path old -> new in one pass; rows with both become 'In Both Collections'."""
    if not local_map and not drive_map:
        return 0
    counter = {"n": 0}

    def mutate(hdr, rows):
        h = {name: i for i, name in enumerate(hdr)}
        ih, ig, ist = h["HDD Path"], h["GDrive Path"], h.get("Status")
        changed = status = 0
        for r in rows:
            if len(r) <= max(ih, ig):
                continue
            hp, gp = r[ih], r[ig]
            if hp in local_map:
                r[ih] = local_map[hp]; changed += 1
            if gp in drive_map:
                r[ig] = drive_map[gp]; changed += 1
            if (ist is not None and len(r) > ist and r[ih] and r[ig] and not r[ig].startswith("http")
                    and r[ist] != "In Both Collections"):
                r[ist] = "In Both Collections"; status += 1
        counter["n"] = changed            # reported: library paths updated (as before)
        return changed + status
    rewrite(mutate, backup_suffix)
    return counter["n"]
