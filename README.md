# CrateDigging.Like.audio

> **Interactive Crate-Digging, Cross-Drive Music Explorer & Audio Metadata Enrichment Engine**

`CrateDigging.Like.audio` is a high-performance audio management platform designed for serious crate diggers, collectors, and audio archivists. It bridges physical vinyl shelves, cloud archives, local hard drives, and online streaming services into a single unified workspace.

---

## 🌟 Core Features

* **Unified 67,000+ Track Library**: Instant search, A-Z letter jumping, and deep drill-downs across **Google Drive Cloud Backups**, **Local Hard Drives**, **Online YouTube Music Playlists**, and **Physical Vinyl Crates**.
* **Standardized Playlist Audio Downloader**: High-quality MP3 downloading from YouTube / YouTube Music (including **Liked Music `LM`**), automatically naming tracks as:
  ```
  <Artist> - <Album> - <Song Name>.mp3
  ```
* **Comprehensive Metadata Sidecars**: Every audio track receives:
  * `<song>.json`: Canonical MusicBrainz metadata, bitrate, audio properties, and manager provenance.
  * `<song>.lyrics.json`: Plain text and time-synced `.lrc` lyrics from LRCLIB.
  * `album.json`: Full release summary placed in every album folder.
  * Embedded ID3 comment tag: `ADDED BY MUSIC LIBRARY MANAGER`.
* **🎨 Album Artwork & Dominant Color Spectrum Browser**:
  * Scans audio files, folders, and the Cover Art Archive for high-res cover art.
  * Extracts 5-color palettes and dominant colors using Pillow color quantization.
  * Sorts covers along the **Rainbow Spectrum** (Red $\to$ Orange $\to$ Yellow $\to$ Green $\to$ Cyan $\to$ Blue $\to$ Purple $\to$ Monochromes) using HSV color space.
* **📦 Vinyl Shelf Explorer**: Interactive photo shelf mapper allowing visual crate-digging through physical record crates and shelves.
* **🎧 Audible & Audiobook Integration**: Correlates author and title bibliographies against local audiobook files.
* **Safe Cloud Synchronization**: Strict non-destructive pipeline ensuring local audio files are never removed until verified against remote Google Drive checksums.

---

## 🚀 Quickstart

### 1. Launch Web Dashboard
```bash
# Clear port and start server
fuser -k 8080/tcp || true
python3 -u "/home/anthony/Music/MUSIC SORT/app.py"
```
Open **`http://localhost:8080`** in your browser.

### 2. Run Album Artwork Scanner
```bash
# Run cover extractor on all music roots in background
python3 -u "/home/anthony/Music/MUSIC SORT/cover_art_worker.py" --run

# Re-index dominant colors into SQLite database
python3 "/home/anthony/Music/MUSIC SORT/artwork_manager.py"
```

### 3. Download Online Playlists
```bash
# Download Liked Music playlist
python3 "/home/anthony/Music/MUSIC SORT/playlist_downloader.py" --download LM

# Download all online playlists in batch
python3 "/home/anthony/Music/MUSIC SORT/playlist_downloader.py" --download-all
```

---

## 📁 Repository Structure

```
CrateDigging.Like.audio/
├── app.py                      # Flask web application & API server
├── artwork_manager.py          # Dominant color analysis & SQLite cover indexer
├── cover_art_worker.py         # Recursive cover art extractor (ID3, folders, CAA)
├── playlist_downloader.py      # YouTube Music playlist downloader & metadata exporter
├── library_view.py             # High-performance chunked library query engine
├── sidecar_utility.py          # Primary .json and secondary .lyrics.json generator
├── record_collection.py        # Physical vinyl shelf and crate-digging viewer
├── sync_all_to_library.py      # Dataset synchronizer & Excel comparison exporter
├── templates/
│   └── index.html              # Modern single-page web UI dashboard
├── cover_artwork.db            # SQLite database with indexed colors & palettes
└── pyproject.toml              # Project specification and dependencies
```

---

## 📜 License & Provenance
Managed by **CrateDigging.Like.audio** / Music Library Manager. All rights reserved.
