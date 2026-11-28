#!/usr/bin/env python3
import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
import os
import pandas as pd

CSV_PATH = os.path.join(config.PROJECT_ROOT, "missing_itunes_songs_to_upload.csv")
OUT_MD_1 = "/home/anthony/Music/list of thigns to go to google drive.md"
OUT_MD_2 = os.path.join(config.PROJECT_ROOT, "list of things to go to google drive.md")
ARTIFACT_DIR = "/home/anthony/.gemini/antigravity-cli/brain/b18bc4d4-2462-41b2-b930-d4af1d9d755e"
OUT_MD_3 = os.path.join(ARTIFACT_DIR, "list of thigns to go to google drive.md")

df = pd.read_csv(CSV_PATH)

lines = []
lines.append("# List of Songs to Go to Google Drive\n")
lines.append("> [!NOTE]")
lines.append("> **Source Library**: `/home/anthony/Music/itunes and wav files`  ")
lines.append("> **Target Location**: `Google Drive > Collections > #Music > APK Music` (Folder ID: `0B0yR0b5T78SKc2l4M0k2elFsd28`)  ")
lines.append(f"> **Total Missing Songs**: **{len(df)} tracks**  ")
lines.append(f"> **Total Upload Size**: **{df['size_mb'].sum() / 1024:.2f} GB ({df['size_mb'].sum():.1f} MB)**\n")

lines.append("## Executive Summary\n")
lines.append("By separating **true commercial music albums/songs** from sound effect libraries (such as the 10,772 Sound Ideas effects) and DAW recording session stems, we found **83 unique songs (1.36 GB)** on your local HDD that are completely missing from your Google Drive `#Music` archive.\n")

lines.append("### Major Album Packages Included\n")
lines.append("- **Muse**: *Black Holes & Revelations* (10 tracks - 279 MB)")
lines.append("- **Radiohead**: *In Rainbows* & *Kid A* (16 tracks - 429 MB)")
lines.append("- **The Black Keys**: *Attack & Release* & *Magic Potion* (19 tracks - 449 MB)")
lines.append("- **Megan Lane**: *Feels Like Heaven* (3 tracks - 17.2 MB)")
lines.append("- **Virsky Symphony Orchestra**: *The Music Of Virsky* (3 tracks - 25.8 MB)")
lines.append("- **Singles & Classics**: AC/DC, Jamiroquai, Django Reinhardt, Dean Martin, Austin Powers\n")

lines.append("## Itemized Song Manifest (83 Tracks)\n")
lines.append("| # | Artist | Album | Track Title | Format | Size | Target Cloud Path in APK Music |")
lines.append("|---|---|---|---|---|---|---|")

for idx, r in df.iterrows():
    ext = str(r['filename']).split('.')[-1].upper()
    dest = r['dest_path']
    lines.append(f"| {idx+1} | {r['artist']} | {r['album']} | {r['title']} | {ext} | {r['size_mb']} MB | `{dest}` |")

lines.append("\n## Audio Excluded from this Transfer\n")
lines.append("The following audio collections remain safely on your local drive and are **not** included in this transfer:")
lines.append("1. **Sound Effect & Sample Libraries**: ~10,772 files (e.g., *Sound Ideas 6000*, TL Space Impulse Responses).")
lines.append("2. **DAW & Multitrack Sessions**: ~1,200 multitrack files (*Pro Tools Sessions*, raw live stems).")
lines.append("3. **Podcasts**: 1,158 podcast episodes (*Freakonomics Radio*, *Q with Jian Ghomeshi*, etc.).")
lines.append("4. **Audiobooks**: 22 long-form audiobook recordings.\n")

lines.append("## Next Action Options")
lines.append("- **Option A (Safe Copy)**: Copy these 83 songs into `APK Music` on Google Drive, keeping local copies.")
lines.append("- **Option B (Move & Free Space)**: Upload and remove local copies once verified.")
lines.append("- **Option C (Custom Edits)**: Edit or remove any specific songs before starting.\n")

content = "\n".join(lines)

for p in [OUT_MD_1, OUT_MD_2, OUT_MD_3]:
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(content)

print(f"Generated clean markdown files at all locations successfully ({len(df)} tracks).")
