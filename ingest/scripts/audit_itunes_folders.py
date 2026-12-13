#!/usr/bin/env python3
"""
Audit the iTunes folders under "/home/anthony/Music/itunes and wav files" and make sure every audio file is:
  1. catalogued in the library (master CSV row with its local path)       --library
  2. has its sidecars (<file>.json + <file>.lyrics.json)                   --sidecars
  3. backed up to Google Drive                                            --backup
       (counts as backed up if its library row's GDrive file exists, or a same-size copy is already in the mirror;
        otherwise it is copied to  GoogleDrive/itunes and wav files/<same relative path>; nothing is overwritten)
  4. duplicates are reported (same song in several places)                 always — report only, nothing deleted

  python3 ingest/scripts/audit_itunes_folders.py                      # report only
  python3 ingest/scripts/audit_itunes_folders.py --library --sidecars # fix those two
  python3 ingest/scripts/audit_itunes_folders.py --backup             # copy the not-backed-up files to Google Drive
Reports go to data/reports/itunes_audit_<date>*.csv
"""
import csv
import hashlib
import os
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT)

BASE = "/home/anthony/Music/itunes and wav files"
FOLDERS = ["iTunes_Library_Anthony", "iTunes_Library_APK_WBS", "iTunes_Library_MacPro_Archive"]
GDRIVE = "/home/anthony/GoogleDrive/Collections/780 Music/Library"      # library GDrive paths ("APK Music/...") are relative to this
MIRROR = os.path.join(GDRIVE, "itunes and wav files")           # backup copies go here, same relative path
AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".alac", ".ogg", ".wma", ".m4p", ".opus"}
REPORTS = os.path.join(ROOT, "data", "reports")


def norm(s):
    s = re.sub(r"^\d+[\s.\-_]+", "", str(s or "").lower())
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", s)
    return re.sub(r"[^\w]+", "", s)


def tags(path):
    """artist, title, album from the file's tags, falling back to .../Artist/Album/NN Title.ext"""
    a = t = al = ""
    try:
        from mutagen import File as MF
        m = MF(path, easy=True)
        if m and m.tags:
            a = (m.tags.get("artist") or m.tags.get("albumartist") or [""])[0]
            t = (m.tags.get("title") or [""])[0]
            al = (m.tags.get("album") or [""])[0]
    except Exception:
        pass
    parts = path.split(os.sep)
    if not t:
        t = re.sub(r"^\d+[\s.\-_]+", "", os.path.splitext(parts[-1])[0])
    if not al and len(parts) >= 2:
        al = parts[-2]
    if not a and len(parts) >= 3:
        a = parts[-3]
    return a.strip(), t.strip(), al.strip()


def quick_hash(path, n=1 << 20):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        h.update(fh.read(n))
    return f"{os.path.getsize(path)}:{h.hexdigest()}"


def main():
    do_lib, do_side, do_backup = "--library" in sys.argv, "--sidecars" in sys.argv, "--backup" in sys.argv
    from process import download_cart as cart
    master = cart.MASTER_CSV

    # library rows, keyed by local path (relative to BASE as the library stores them, or absolute)
    by_path, by_song = {}, {}
    with open(master, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            hp = (r.get("HDD Path") or "").strip()
            if hp:
                by_path[hp] = r
                by_path[os.path.join(BASE, hp)] = r
            by_song.setdefault((norm(r.get("Artist")), norm(r.get("Song Title"))), []).append(r)

    files = []
    for f in FOLDERS:
        for dp, _dn, fns in os.walk(os.path.join(BASE, f)):
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in AUDIO and not fn.startswith("._"):
                    files.append(os.path.join(dp, fn))
    print(f"{len(files):,} audio files in {len(FOLDERS)} folders")

    rows, hashes = [], {}
    added = sidecars_written = copied = 0
    for i, p in enumerate(files, 1):
        rel = os.path.relpath(p, BASE)
        row = by_path.get(rel) or by_path.get(p)
        a, t, al = tags(p)
        in_lib = row is not None
        if not in_lib and do_lib:
            cart.add_to_library(p, a, t, al)
            in_lib, row = True, {"Status": "HDD Only", "GDrive Path": ""}
            added += 1

        has_side = os.path.exists(p + ".json")
        has_lyr = os.path.exists(p + ".lyrics.json")
        if do_side and not (has_side and has_lyr):
            try:
                from process.sidecars.sidecar_utility import write_sidecar
                write_sidecar(p, generate_lyrics=True)
                sidecars_written += 1
            except Exception as e:
                print(f"  sidecar failed: {rel}: {e}")
            has_side, has_lyr = os.path.exists(p + ".json"), os.path.exists(p + ".lyrics.json")
        has_cover = os.path.exists(p + ".COVER.jpg") or any(
            x.endswith(".Album.Cover.jpg") or x.lower() in ("cover.jpg", "folder.jpg", "album.cover.jpg")
            for x in os.listdir(os.path.dirname(p)))

        gd = (row or {}).get("GDrive Path") or ""
        mirror = os.path.join(MIRROR, rel)
        size = os.path.getsize(p)
        backed = bool(gd and not gd.startswith("http") and os.path.exists(os.path.join(GDRIVE, gd))) or \
            (os.path.exists(mirror) and os.path.getsize(mirror) == size)
        if not backed and do_backup:
            try:
                os.makedirs(os.path.dirname(mirror), exist_ok=True)
                if not os.path.exists(mirror):
                    shutil.copy2(p, mirror + ".part")
                    os.replace(mirror + ".part", mirror)
                    for ext in (".json", ".lyrics.json", ".COVER.jpg"):
                        if os.path.exists(p + ext) and not os.path.exists(mirror + ext):
                            shutil.copy2(p + ext, mirror + ext)
                    copied += 1
                backed = os.path.exists(mirror) and os.path.getsize(mirror) == size
            except Exception as e:
                print(f"  backup failed: {rel}: {e}")

        try:
            hashes.setdefault(quick_hash(p), []).append(rel)
        except Exception:
            pass
        others = [r for r in by_song.get((norm(a), norm(t)), [])
                  if (r.get("HDD Path") or "") not in (rel, p)]
        rows.append({"file": rel, "artist": a, "title": t, "album": al, "size_mb": round(size / 1048576, 2),
                     "in_library": in_lib, "library_status": (row or {}).get("Status", ""), "sidecar": has_side,
                     "lyrics_sidecar": has_lyr, "cover": has_cover, "backed_up": backed, "gdrive_path": gd,
                     "other_copies_in_library": len(others),
                     "other_copy_example": (others[0].get("HDD Path") or others[0].get("GDrive Path")) if others else ""})
        if i % 200 == 0:
            print(f"  {i:,}/{len(files):,}…")

    os.makedirs(REPORTS, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M")
    rep = os.path.join(REPORTS, f"itunes_audit_{stamp}.csv")
    with open(rep, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["file"])
        w.writeheader(); w.writerows(rows)
    dup = os.path.join(REPORTS, f"itunes_audit_{stamp}_duplicates.csv")
    exact = [(h, ps) for h, ps in hashes.items() if len(ps) > 1]
    with open(dup, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "key", "count", "files"])
        for h, ps in exact:
            w.writerow(["identical file (same size + first 1 MB)", h, len(ps), " | ".join(ps)])
        for r in rows:
            if r["other_copies_in_library"]:
                w.writerow(["same song elsewhere in library", f"{r['artist']} - {r['title']}", r["other_copies_in_library"] + 1,
                            f"{r['file']} | {r['other_copy_example']}"])

    n = len(rows) or 1
    cnt = lambda k: sum(1 for r in rows if r[k])
    print(f"""
In library:        {cnt('in_library'):,} / {len(rows):,}   (added now: {added:,})
Sidecar (.json):   {cnt('sidecar'):,} / {len(rows):,}   (written now: {sidecars_written:,})
Lyrics sidecar:    {cnt('lyrics_sidecar'):,} / {len(rows):,}
Cover art:         {cnt('cover'):,} / {len(rows):,}
Backed up (Drive): {cnt('backed_up'):,} / {len(rows):,}   (copied now: {copied:,}; still to copy: {sum(r['size_mb'] for r in rows if not r['backed_up']) / 1024:.1f} GB)
Duplicates:        {len(exact):,} identical-file groups · {sum(1 for r in rows if r['other_copies_in_library']):,} files whose song also exists elsewhere in the library
Report:            {rep}
Duplicates report: {dup}""")


if __name__ == "__main__":
    main()
