#!/usr/bin/env python3
"""Make sure every downloaded file (radio playlogs, playlist downloads, Download Cart) is in the library, so Library Sync sorts it."""
import csv, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from process import download_cart as cart
ROOTS = {"/home/anthony/Music/CBC Playlogs": "CBC Playlog", "/home/anthony/Music/ONLINE PLAYLISTS/downloads": "Online Playlist"}
AUDIO = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".webm"}
known = set()
with open(cart.MASTER_CSV, newline="", encoding="utf-8") as fh:
    for r in csv.DictReader(fh):
        hp = r.get("HDD Path") or ""
        if hp:
            known.add(hp); known.add(os.path.realpath(hp) if os.path.isabs(hp) else hp)
added = seen = 0
for root, cat in ROOTS.items():
    for dp, _, fs in os.walk(root):
        for f in fs:
            if os.path.splitext(f)[1].lower() not in AUDIO or f.startswith("._"):
                continue
            p = os.path.join(dp, f); seen += 1
            if p in known:
                continue
            a = t = al = ""
            try:
                from mutagen import File as MF
                m = MF(p, easy=True)
                if m and m.tags:
                    a = (m.tags.get("artist") or [""])[0]; t = (m.tags.get("title") or [""])[0]; al = (m.tags.get("album") or [""])[0]
            except Exception:
                pass
            stem = os.path.splitext(f)[0]
            if not (a and t) and " - " in stem:          # "Artist - Title" / "Artist - Album - Title" file names
                parts = [x.strip() for x in stem.split(" - ")]
                a = a or parts[0]; t = t or parts[-1]
                if len(parts) >= 3 and not al:
                    al = parts[1]
            t = t or stem
            category = "Music" if "/Download Cart/" in p else cat
            cart.add_to_library(p, a or "Unknown Artist", t, al, category=category)
            added += 1
print(f"{seen:,} downloaded files checked · {added:,} added to the library")
