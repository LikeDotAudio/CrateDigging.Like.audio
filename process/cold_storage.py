#!/usr/bin/env python3
"""
❄ Cold storage — Google Drive keeps the music; this computer keeps only the last 100 songs played (asked for 2026-12-12).

Purpose:  free the local copies of songs that are safely in the Drive LIBRARY.
Function: compares every audio file under the local LIBRARY with the same path under Drive's 780 Music/Library/LIBRARY (a fresh
          rclone listing). A local file is "safe" only when Drive has a file at the same path with the exact same size.
Reads:    /home/anthony/Music/LIBRARY, rclone remote "APK Google Drive:Collections/780 Music/Library/LIBRARY"
Writes:   data/reports/cold_storage_<date>.csv (every file and its verdict); with --remove, deletes the safe local
          files and writes data/reports/cold_storage_removed_<date>.csv (path, size, Drive id: what to fetch back)
Status:   report by default, nothing changes. --upload copies (never moves) files Drive lacks; --remove deletes only
          the safe ones. Files whose Drive copy differs in size are never touched.
Rerun:    any time; after --upload, run again so the new uploads are verified before --remove.
Needs:    rclone with the "APK Google Drive" remote (your own Google login)

Usage:
    python3 process/cold_storage.py              report: safe / missing on Drive / different on Drive
    python3 process/cold_storage.py --upload     copy the songs Drive lacks up to Drive (then run again)
    python3 process/cold_storage.py --remove     delete the local files Drive has byte-for-byte in size
    python3 process/cold_storage.py --dry-run --remove   what --remove would delete

Tutorial: run the report, look at the counts; --upload; report again; --remove. The player then fetches any song from
Drive when it is played (visualize/player/drive_cache.py) and keeps the last 100.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from process import library_sync as ls

LOCAL = config.MUSIC_LIBRARY_DIR                                         # /home/anthony/Music/LIBRARY
REMOTE = ls.DRIVE_REMOTE + "/LIBRARY"
REPORTS = os.path.join(config.DATA_DIR, "reports")


def drive_files():
    """{path relative to LIBRARY: (size, id)} — one fresh recursive listing."""
    p = subprocess.run(["rclone", "lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime", REMOTE] + ls.RCLONE_FLAGS,
                       capture_output=True, text=True, timeout=7200)
    out = p.stdout
    data = json.loads(out[out.find("["): out.rfind("]") + 1] or "[]")
    if not data:
        raise SystemExit("✗ the Drive listing came back empty — nothing is judged safe (rclone: " + p.stderr.strip()[-300:] + ")")
    return {d["Path"]: (d.get("Size", -1), d.get("ID", "")) for d in data}


def local_files():
    out = {}
    for root, dirs, names in os.walk(LOCAL):
        dirs[:] = [d for d in dirs if not d.startswith("_replaced")]   # worse copies the sync set aside: left alone
        for n in names:
            if os.path.splitext(n)[1].lower() in ls.AUDIO:
                p = os.path.join(root, n)
                try:
                    out[os.path.relpath(p, LOCAL)] = os.path.getsize(p)
                except OSError:
                    pass
    return out


def judge():
    t0 = time.time()
    loc = local_files()
    print(f"· {len(loc):,} local songs under {LOCAL}")
    drv = drive_files()
    print(f"· {len(drv):,} files on Drive under LIBRARY ({time.time() - t0:.0f} s)")
    rows = []
    for rel, size in sorted(loc.items()):
        d = drv.get(rel)
        verdict = "missing" if d is None else ("safe" if d[0] == size else "different")
        rows.append({"rel": rel, "size": size, "drive_size": d[0] if d else "", "drive_id": d[1] if d else "", "verdict": verdict})
    return rows


def main():
    ap = argparse.ArgumentParser(description="Cold storage: Drive keeps the music, local copies go.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("Usage:")[1])
    ap.add_argument("--upload", action="store_true", help="copy local songs Drive lacks up to Drive")
    ap.add_argument("--remove", action="store_true", help="delete local songs Drive has with the same path and size")
    ap.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    a = ap.parse_args()
    rows = judge()
    day = time.strftime("%Y-%m-%d")
    os.makedirs(REPORTS, exist_ok=True)
    rep = os.path.join(REPORTS, f"cold_storage_{day}.csv")
    with open(rep, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["rel"])
        w.writeheader(); w.writerows(rows)
    gb = lambda rs: sum(r["size"] for r in rs) / 1e9
    by = {v: [r for r in rows if r["verdict"] == v] for v in ("safe", "missing", "different")}
    print(f"✓ safe to remove (Drive has the same file): {len(by['safe']):,} songs, {gb(by['safe']):.1f} GB")
    print(f"  missing on Drive (upload first):           {len(by['missing']):,} songs, {gb(by['missing']):.1f} GB")
    print(f"  different size on Drive (left alone):      {len(by['different']):,} songs, {gb(by['different']):.1f} GB")
    print(f"  report: {rep}")

    if a.upload and by["missing"]:
        lst = os.path.join(REPORTS, f"cold_storage_upload_{day}.txt")
        with open(lst, "w") as fh:
            fh.write("\n".join(r["rel"] for r in by["missing"]) + "\n")
        print(f"{'would upload' if a.dry_run else '↑ uploading'} {len(by['missing']):,} songs ({gb(by['missing']):.1f} GB) — run again afterwards to verify")
        if not a.dry_run:
            subprocess.run(["rclone", "copy", LOCAL, REMOTE, "--files-from", lst, "--transfers", "4", "-v"] + ls.RCLONE_FLAGS)

    if a.remove:
        if a.dry_run:
            print(f"would remove {len(by['safe']):,} local songs ({gb(by['safe']):.1f} GB)")
            return
        done = os.path.join(REPORTS, f"cold_storage_removed_{day}.csv")
        n = 0
        with open(done, "a", newline="") as fh:
            w = csv.writer(fh)
            for r in by["safe"]:
                p = os.path.join(LOCAL, r["rel"])
                try:
                    if os.path.getsize(p) != r["size"]:          # changed since the check: leave it
                        continue
                    os.remove(p)
                    w.writerow([p, r["size"], r["drive_id"]]); n += 1
                except OSError:
                    pass
        print(f"✓ removed {n:,} local songs ({gb(by['safe'][:n]):.1f} GB); list with Drive ids: {done}")


if __name__ == "__main__":
    main()
