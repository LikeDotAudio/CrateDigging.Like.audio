"""Cloud migration: push every sorted local track (LIBRARY/<Artist>/<Album>/…) to the same place on Google Drive.

Delta, not a blind copy. Every local file under LIBRARY is compared with an index of the Drive library folder:
  same          — Drive has the file at the same path and size
  differs       — Drive has a different file at that path (never overwritten; shown for review)
  drive_other   — Drive already has this song at that path in another format (its own best copy)
  drive_sorting — Drive has its own copy that the Drive sort hasn't moved into place yet (pushing now would duplicate it)
  to_push       — not on Drive: uploaded, then the size is checked on Drive
  error         — the last push failed (retried on the next round)
The push worker runs rounds: rescan local (cheap) → push the to_push files 4 at a time → wait → again. Songs
sorted while it runs are picked up on the next round. The Drive index is read once (one listing) and kept up to date
after each upload; a full re-read happens every 24 h or on request. Nothing is ever deleted, locally or on Drive.
"""
import json
import os
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import config
from process import library_sync as ls

DB = os.path.join(config.PROJECT_ROOT, "data", "databases", "cloud_migrate.db")
AUDIO = {".mp3", ".flac", ".m4a", ".aac", ".wav", ".aiff", ".aif", ".ogg", ".opus", ".wma", ".alac", ".ape"}
SKIP_DIRS = {"_replaced", ".Trash", "@eaDir"}
SKIP_EXT = {".part", ".ytdl", ".tmp", ".temp", ".crdownload"}
SIDECAR_SUFFIXES = (".lyrics.json", ".COVER.jpg", ".json")
INDEX_MAX_AGE = 24 * 3600
DRIVE_LIB = f"{ls.DRIVE_REMOTE.rstrip('/')}/{ls.DRIVE_TARGET}"     # Drive's LIBRARY folder = the local LIBRARY folder
drel = lambda rel: f"{ls.DRIVE_TARGET}/{rel}"                       # the library_sync Drive helpers take paths under DRIVE_REMOTE

state = {"scanning": False, "indexing": False, "running": False, "stop": False, "round": 0, "current": "", "speed": "", "proc": None,
         "pushed": 0, "pushed_bytes": 0, "errors": 0, "last_scan": None, "last_index": None, "log": []}
_lock = threading.Lock()


def _log(msg):
    state["log"].append(time.strftime("%H:%M:%S ") + msg)
    del state["log"][:-200]
    ls._log("cloud: " + msg)


def db():
    c = sqlite3.connect(DB, timeout=60, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS drive_index (rel TEXT PRIMARY KEY, size INTEGER, base TEXT);
        CREATE INDEX IF NOT EXISTS drive_index_base ON drive_index(base);
        CREATE TABLE IF NOT EXISTS files (rel TEXT PRIMARY KEY, size INTEGER, mtime REAL, state TEXT, drive_size INTEGER,
                                          error TEXT, updated_at REAL, pushed_at REAL);
        CREATE INDEX IF NOT EXISTS files_state ON files(state);
        CREATE TABLE IF NOT EXISTS history (ts REAL, local_files INTEGER, local_bytes INTEGER, same INTEGER, to_push INTEGER,
                                            to_push_bytes INTEGER, pushed INTEGER, pushed_bytes INTEGER);
        CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
    """)
    return c


def _base(rel):
    """The song a file belongs to: path without extension (sidecars folded onto their track)."""
    for suf in SIDECAR_SUFFIXES:
        if rel.endswith(suf):
            return rel[: -len(suf)].lower()
    return os.path.splitext(rel)[0].lower()


def _is_audio(rel):
    return os.path.splitext(rel)[1].lower() in AUDIO


# ---- Drive side: one recursive listing of the library folder ----
def refresh_drive_index(log=_log):
    state["indexing"] = True
    try:
        log(f"reading the Drive library folder ({DRIVE_LIB})… one listing, can take a few minutes")
        t0 = time.time()
        out = ls._rclone("lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime", DRIVE_LIB, timeout=3600)
        items = json.loads(out or "[]")
        rows = [(i["Path"], int(i.get("Size") or 0), _base(i["Path"])) for i in items
                if not i["Path"].split("/", 1)[0] in SKIP_DIRS]
        with db() as c:
            c.execute("DELETE FROM drive_index")
            c.executemany("INSERT OR REPLACE INTO drive_index VALUES (?,?,?)", rows)
            c.execute("INSERT OR REPLACE INTO meta VALUES ('index_at', ?)", (str(time.time()),))
        state["last_index"] = time.time()
        log(f"Drive index: {len(rows):,} files ({time.time() - t0:.0f} s)")
        return len(rows)
    finally:
        state["indexing"] = False


def _index_age():
    with db() as c:
        r = c.execute("SELECT v FROM meta WHERE k = 'index_at'").fetchone()
    return time.time() - float(r[0]) if r else None


# ---- Songs whose Drive copy is still waiting for the Drive sort ----
def _drive_sorting_bases():
    """target bases (lowercase, no extension) of songs that have a Drive copy not yet moved into place."""
    out = set()
    with ls.db() as c:
        for r in c.execute("SELECT target_rel, actions, status FROM plan WHERE status <> 'done'"):
            acts = r["actions"] or ""
            if '"move_drive"' in acts or '"archive_drive"' in acts:
                out.add(os.path.splitext(r["target_rel"])[0].lower())
    return out


# ---- The delta ----
def scan(log=_log):
    """Walk LIBRARY, compare every file with the Drive index, store each file's state."""
    state["scanning"] = True
    try:
        age = _index_age()
        if age is None or age > INDEX_MAX_AGE:
            refresh_drive_index(log)
        root = ls.LOCAL_ROOT
        local = {}
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
            for f in files:
                if f.startswith(".") or os.path.splitext(f)[1].lower() in SKIP_EXT:
                    continue
                p = os.path.join(d, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                local[os.path.relpath(p, root)] = (st.st_size, st.st_mtime)
        with db() as c:
            drive = {r["rel"]: r["size"] for r in c.execute("SELECT rel, size FROM drive_index")}
            drive_audio_bases = {r["base"] for r in c.execute("SELECT rel, base FROM drive_index") if _is_audio(r["rel"])}
            old = {r["rel"]: dict(r) for r in c.execute("SELECT * FROM files")}
        sorting = _drive_sorting_bases()
        now, rows, counts = time.time(), [], {}
        for rel, (size, mtime) in local.items():
            b = _base(rel)
            if rel in drive:
                st = "same" if drive[rel] == size else "differs"
            elif _is_audio(rel) and b in drive_audio_bases:
                st = "drive_other"
            elif b in sorting:
                st = "drive_sorting"
            else:
                prev = old.get(rel)
                st = "error" if prev and prev["state"] == "error" and prev["mtime"] == mtime else "to_push"
            prev = old.get(rel) or {}
            rows.append((rel, size, mtime, st, drive.get(rel), prev.get("error") if st == "error" else None, now, prev.get("pushed_at")))
            counts[st] = counts.get(st, 0) + 1
        with db() as c:
            c.execute("DELETE FROM files")
            c.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?)", rows)
            tp = c.execute("SELECT count(*), coalesce(sum(size),0) FROM files WHERE state IN ('to_push','error')").fetchone()
            c.execute("INSERT INTO history VALUES (?,?,?,?,?,?,?,?)", (now, len(local), sum(s for s, _ in local.values()),
                      counts.get("same", 0), tp[0], tp[1], state["pushed"], state["pushed_bytes"]))
        state["last_scan"] = now
        log("delta: " + " · ".join(f"{k} {v:,}" for k, v in sorted(counts.items())) + f" · {_gb(tp[1])} to push")
        return counts
    finally:
        state["scanning"] = False


def _gb(n):
    return f"{(n or 0) / 1e9:.1f} GB"


# ---- Pushing ----
def _push_one(rel, size):
    if state["stop"]:
        return
    src = os.path.join(ls.LOCAL_ROOT, rel)
    state["current"] = rel
    try:
        if not os.path.exists(src) or os.path.getsize(src) != size:
            raise RuntimeError("the local file changed or moved since the scan (picked up next round)")
        ls.drive_mkdir(os.path.dirname(drel(rel)))
        ls.drive_upload(src, drel(rel))
        got = ls._drive_size(drel(rel))
        if got != size:
            raise RuntimeError(f"size check failed on Drive ({got} ≠ {size})")
        with db() as c:
            c.execute("INSERT OR REPLACE INTO drive_index VALUES (?,?,?)", (rel, size, _base(rel)))
            c.execute("UPDATE files SET state = 'same', drive_size = ?, error = NULL, pushed_at = ?, updated_at = ? WHERE rel = ?",
                      (size, time.time(), time.time(), rel))
        with _lock:
            state["pushed"] += 1; state["pushed_bytes"] += size
    except Exception as e:
        with _lock:
            state["errors"] += 1
        with db() as c:
            c.execute("UPDATE files SET state = 'error', error = ?, updated_at = ? WHERE rel = ?", (str(e)[:300], time.time(), rel))
        _log(f"✗ {rel}: {e}")


def push_round(limit=None):
    """Upload the to_push files with ONE rclone copy (its own connection to Drive, 6 files at a time, so it doesn't queue
    behind the Drive sort). --ignore-existing: a file already at that path on Drive is never overwritten. rclone checks
    each upload (size + checksum); every file it reports copied is marked 'same' and added to the Drive index."""
    import re
    import tempfile
    with db() as c:
        todo = [(r["rel"], r["size"]) for r in c.execute(
            "SELECT rel, size FROM files WHERE state IN ('to_push', 'error') ORDER BY state DESC, rel LIMIT ?", (limit or -1,))]
    if not todo:
        return 0
    todo.sort(key=lambda x: (not _is_audio(x[0]), x[0]))        # tracks before their sidecars
    size = dict(todo)
    _log(f"pushing {len(todo):,} files ({_gb(sum(size.values()))}) to Drive — one rclone copy, 6 at a time…")
    lst = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    lst.write("\n".join(r for r, _ in todo) + "\n"); lst.close()
    cmd = ["rclone", "copy", ls.LOCAL_ROOT, DRIVE_LIB, "--files-from-raw", lst.name, "--ignore-existing", "--no-traverse",
           "--transfers", "6", "--checkers", "8", "--drive-chunk-size", "64M", "-v", "--stats", "30s", "--stats-one-line"] + ls.RCLONE_FLAGS
    done_re = re.compile(r"INFO\s*:\s*(.+?): (?:Copied \(new\)|Copied \(replaced|Multi-thread Copied)")
    skip_re = re.compile(r"(?:DEBUG|INFO)\s*:\s*(.+?): (?:Destination exists, skipping|Unchanged skipping)")
    err_re = re.compile(r"ERROR\s*:\s*(.+?): (.+)")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    state["proc"] = p
    n = 0
    try:
        for line in p.stdout:
            if state["stop"]:
                p.terminate(); break
            m = done_re.search(line) or skip_re.search(line)
            if m and m.group(1) in size:
                rel = m.group(1); n += 1
                with db() as c:
                    c.execute("INSERT OR REPLACE INTO drive_index VALUES (?,?,?)", (rel, size[rel], _base(rel)))
                    c.execute("UPDATE files SET state = 'same', drive_size = ?, error = NULL, pushed_at = ?, updated_at = ? WHERE rel = ?",
                              (size[rel], time.time(), time.time(), rel))
                with _lock:
                    state["pushed"] += 1; state["pushed_bytes"] += size[rel]
                state["current"] = rel
                continue
            m = err_re.search(line)
            if m and m.group(1) in size:
                with _lock:
                    state["errors"] += 1
                with db() as c:
                    c.execute("UPDATE files SET state = 'error', error = ?, updated_at = ? WHERE rel = ?", (m.group(2)[:300], time.time(), m.group(1)))
                _log(f"✗ {m.group(1)}: {m.group(2)[:160]}")
            elif "Transferred:" in line:
                state["speed"] = line.strip()[-160:]
        p.wait(timeout=60)
    finally:
        state["proc"] = None
        try:
            os.remove(lst.name)
        except OSError:
            pass
    return n


def worker(wait=300):
    """Rounds until stopped: scan → push → wait. Follows the sort: newly sorted files show up as to_push next round."""
    if state["running"]:
        return False
    state.update(running=True, stop=False, round=0)

    def loop():
        try:
            _log("push worker started (rounds: scan → push → wait 5 min; stops on ⏹)")
            while not state["stop"]:
                state["round"] += 1
                scan()
                n = push_round()
                if state["stop"]:
                    break
                _log(f"round {state['round']} done: {n:,} pushed this round · {state['pushed']:,} files / {_gb(state['pushed_bytes'])} since start")
                for _ in range(wait):
                    if state["stop"]:
                        break
                    time.sleep(1)
        except Exception as e:
            _log(f"worker stopped on an error: {e}")
        finally:
            state.update(running=False, stop=False, current="")
            _log("push worker stopped")
    threading.Thread(target=loop, daemon=True).start()
    return True


def summary():
    with db() as c:
        by = {r["state"]: {"files": r["n"], "bytes": r["b"]} for r in c.execute(
            "SELECT state, count(*) n, coalesce(sum(size),0) b FROM files GROUP BY state")}
        drive_n = c.execute("SELECT count(*), coalesce(sum(size),0) FROM drive_index").fetchone()
        hist = [dict(r) for r in c.execute("SELECT * FROM history ORDER BY ts DESC LIMIT 60")][::-1]
    total = {"files": sum(v["files"] for v in by.values()), "bytes": sum(v["bytes"] for v in by.values())}
    on_drive = {"files": sum(by.get(k, {}).get("files", 0) for k in ("same", "drive_other")),
                "bytes": sum(by.get(k, {}).get("bytes", 0) for k in ("same", "drive_other"))}
    return {"states": by, "local": total, "on_drive": on_drive, "drive_index": {"files": drive_n[0], "bytes": drive_n[1]},
            "index_age": _index_age(), "history": hist,
            "worker": {k: v for k, v in state.items() if k not in ("log", "proc")}, "log": state["log"][-40:]}


def rows(st="", q="", limit=300):
    sql, args, where = "SELECT rel, size, state, drive_size, error, pushed_at, updated_at FROM files", [], []
    if st:
        where.append("state = ?"); args.append(st)
    if q:
        where.append("lower(rel) LIKE ?"); args.append(f"%{q.lower()}%")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY coalesce(pushed_at, 0) DESC, rel LIMIT ?"
    args.append(limit)
    with db() as c:
        return [dict(r) for r in c.execute(sql, args)]
