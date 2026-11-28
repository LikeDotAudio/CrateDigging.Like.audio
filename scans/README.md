# CrateDigging.Like.audio — Scans & Crate Photos Archive

This directory serves as the centralized digital vault for all physical media scans, shelf crate photos, album covers, vinyl center labels, and inserts.

---

## 📁 Directory Structure

```
scans/
├── inbox/                  # 📥 Drop zone for incoming raw scans & phone photos
├── shelves/                # 📦 Physical record shelf & crate photos (Shelf 01 .. Shelf 16)
│   ├── Shelf 01/           # Spines, shelf overviews, and shelf.json metadata
│   └── ...
├── covers/                 # 💿 Full-resolution album jacket scans (Front, Back, Gatefold)
├── labels/                 # 🎯 Vinyl center labels (Matrix numbers, runouts, tracklists)
└── inserts/                # 📜 Liner notes, lyric sheets, booklets, and hype stickers
```

---

## 📸 How to Add New Scans

1. **Quick Drop**:
   Copy or drop any new photo or scan directly into:
   ```bash
   /home/anthony/Music/CrateDigging.Like.audio/scans/inbox/
   ```
2. **Shelf Photos**:
   Place shelf or crate spine photos into the appropriate shelf folder:
   ```bash
   /home/anthony/Music/CrateDigging.Like.audio/scans/shelves/Shelf <NN>/
   ```
3. **Automated Detection & Processing**:
   The web platform monitors this directory. When images are added:
   * Color palettes and dominant colors are automatically extracted into `cover_artwork.db`.
   * Record spines are indexed for the interactive shelf magnifier viewer.
