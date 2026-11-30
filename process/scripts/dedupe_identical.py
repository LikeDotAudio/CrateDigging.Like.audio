#!/usr/bin/env python3
"""
Byte-identical files in LIBRARY (same size + same content fingerprint), whatever their names or folders:
keep one, archive the rest to LIBRARY/_replaced/<date>/identical/ (sidecars too), point library rows at the kept copy,
and make the Drive phase archive (instead of sort) the extras' Drive copies.

  python3 process/scripts/dedupe_identical.py            # dry run
  python3 process/scripts/dedupe_identical.py --apply
"""
import collections, csv, hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from process import library_sync as ls
from process import download_cart as cart

APPLY = "--apply" in sys.argv
AUD = (".mp3", ".m4a", ".flac", ".wav", ".aif", ".aiff", ".ogg", ".opus", ".aac", ".wma")
JUNK_DIRS = {"client samples", "hvr production masters", "page", "really old crap", "client", "singles"}


def fp(p):
    m = hashlib.md5()
    with open(p, "rb") as fh:
        m.update(fh.read(1 << 20)); fh.seek(max(0, os.path.getsize(p) - 65536)); m.update(fh.read())
    return m.hexdigest()


def rank(p):
    rel = os.path.relpath(p, ls.LOCAL_ROOT).split(os.sep)
    artist, album = rel[0], (rel[1] if len(rel) > 2 else "")
    return (artist.lower() in JUNK_DIRS or ls.junk_artist(artist), album.lower() in JUNK_DIRS, len(os.path.basename(p)), os.path.getmtime(p))


by_size = collections.defaultdict(list)
for dp, _, fs in os.walk(ls.LOCAL_ROOT):
    if "/_replaced" in dp:
        continue
    for f in fs:
        if f.lower().endswith(AUD):
            p = os.path.join(dp, f); by_size[os.path.getsize(p)].append(p)
moves = {}                                    # extra copy -> kept copy
for ps in by_size.values():
    if len(ps) < 2:
        continue
    groups = collections.defaultdict(list)
    for p in ps:
        groups[fp(p)].append(p)
    for g in groups.values():
        if len(g) > 1:
            keep = min(g, key=rank)
            for p in g:
                if p != keep:
                    moves[p] = keep
print(f"{len(moves):,} extra copies of {len(set(moves.values())):,} files")
if not APPLY:
    for p, k in list(moves.items())[:8]:
        print("  archive", os.path.relpath(p, ls.LOCAL_ROOT), " | keep", os.path.relpath(k, ls.LOCAL_ROOT))
    sys.exit()

stamp = time.strftime("%Y-%m-%d")
for p in moves:
    arch = ls._free_name(os.path.join(ls.LOCAL_ROOT, "_replaced", stamp, "identical", os.path.relpath(p, ls.LOCAL_ROOT)))
    os.makedirs(os.path.dirname(arch), exist_ok=True)
    os.rename(p, arch); ls._move_sidecars(p, arch); ls._prune_empty(p)
print("library rows repointed:", ls._repoint_library(moves, {}))
# Drive: the extras' Drive copies are archived instead of being sorted next to the kept one
rel = lambda p: os.path.relpath(p, ls.LOCAL_ROOT)
extra_base = {os.path.splitext(rel(p))[0]: os.path.splitext(rel(k))[0] for p, k in moves.items()}
changed = 0
with ls.db() as c:
    for r in [dict(x) for x in c.execute("SELECT id, status, target_rel, actions FROM plan")]:
        b = os.path.splitext(r["target_rel"] or "")[0]
        if b not in extra_base:
            continue
        acts = json.loads(r["actions"] or "[]")
        keep_rel = f"{ls.DRIVE_TARGET}/{extra_base[b]}"
        new = []
        for a in acts:
            if a["op"] == "move_drive" and r["status"] != "done":
                new.append({"op": "archive_drive", "src": a["src"], "keep": keep_rel + os.path.splitext(a["dst"])[1]})
            elif a["op"] == "move_drive":            # already sorted on Drive: archive it from where it is now
                new.append({"op": "archive_drive", "src": a["dst"], "keep": keep_rel + os.path.splitext(a["dst"])[1]})
            elif a["op"] not in ("move_local", "archive_local"):
                new.append(a)
        status = "local_done" if r["status"] in ("done", "planned", "local_done") else r["status"]
        c.execute("UPDATE plan SET actions = ?, status = ?, error = 'identical copy of ' || ? WHERE id = ?",
                  (json.dumps(new), status, extra_base[b], r["id"]))
        changed += 1
print("plan songs switched to 'archive on Drive':", changed)
