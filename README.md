# CrateDigging.Like.audio

> **Interactive Crate-Digging, Cross-Drive Music Explorer & Audio Metadata Enrichment Engine**

`CrateDigging.Like.audio` is a high-performance audio management platform designed for serious crate diggers, collectors, and audio archivists. It bridges physical vinyl shelves, cloud archives, local hard drives, and online streaming services into a single unified workspace.

---

## How the code is organised — five groups

| # | Folder | What lives there |
|---|---|---|
| 1 | `ingest/` | Everything that brings data in: `charts/` (chart agents, World Charts, YouTube Music), `radio/` (CBC shows, Indie88 and the live stations), `awards/`, `musicbrainz/`, `records/` (the shelves), `youtube/`, Discogs, lyrics, Audible, disk scans · `ingest/scripts/` |
| 2 | `process/` | Cleaning, matching and organising: Library Sync, the sort engine and worker, `sidecars/`, `artwork/`, the Download Cart, genre crates, `song_keys.py` (one set of matching rules), shared helpers in `core/` · `process/scripts/` |
| 3 | `storage/` | The databases: PostgreSQL (`db_pg.py`, `db_schema.py`) and the hosted MariaDB of library.like.audio (`hosted_db.py`). The data files themselves stay in `data/` (not in git). |
| 4 | `visualize/` | What shows it: library views, the player and song card, the Venns, Radio Venn / Weaver, the data model, the record store · `templates/`, `static/`, `tests/` · `visualize/scripts/start_web_app.sh` |
| 5 | `export_sync/` | What goes out: `publish/` (library.like.audio, its database and the host's cron), YouTube crate pushing, Liked Music, ⟳ Sync all, the publish scheduler |

`app.py` (the web app) and `config.py` (paths) stay at the top. Start the app with `visualize/scripts/start_web_app.sh`.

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
fuser -k 33333/tcp || true
python3 -u "/home/anthony/Music/CrateDigging.Like.audio/app.py"
```
Open **`http://localhost:33333`** in your browser.

### 2. Run Album Artwork Scanner
```bash
# Run cover extractor on all music roots in background
python3 -u "/home/anthony/Music/CrateDigging.Like.audio/cover_art_worker.py" --run

# Re-index dominant colors into SQLite database
python3 "/home/anthony/Music/CrateDigging.Like.audio/artwork_manager.py"
```

### 3. Download Online Playlists
```bash
# Download Liked Music playlist
python3 "/home/anthony/Music/CrateDigging.Like.audio/playlist_downloader.py" --download LM

# Download all online playlists in batch
python3 "/home/anthony/Music/CrateDigging.Like.audio/playlist_downloader.py" --download-all
```

> **Note on Deprecation**: `/home/anthony/Music/MUSIC SORT` is deprecated. All tools, scripts, scans, manifests, databases, and assets now reside exclusively inside this repository (`/home/anthony/Music/CrateDigging.Like.audio`).

---

## 📁 Repository Structure (Sorted by Function)

The repository is organized by functional domain:

```
CrateDigging.Like.audio/
├── app.py                      # Primary Web Application & unified API server
├── config.py                   # Centralized path registry & package loader
├── pyproject.toml              # Project specification and metadata
├── visualize/templates/
│   └── index.html              # Modern single-page interactive UI dashboard
├── scans/                      # Crate-digging scans & physical shelf photos vault
│
├── functions/                  # 🧩 Application Modules Sorted by Function
│   ├── library/                # 📚 Core Library Explorer & Master Catalog
│   │   ├── library_view.py     # High-performance chunked library query engine
│   │   └── sync_all_to_library.py # Dataset synchronizer & Excel exporter
│   ├── cratedigging/           # 📦 Crate Digging, Vinyl Shelves & Artwork
│   │   ├── artwork_manager.py  # Dominant color analysis & SQLite cover indexer
│   │   ├── cover_art_worker.py # Recursive cover art extractor (ID3, folders, CAA)
│   │   ├── record_collection.py # Physical vinyl shelf & spine viewer
│   │   └── record_album_sidecars.py # Vinyl album sidecar generator
│   ├── enrichment/             # ✨ Metadata Enrichment, Crawler & Lyrics
│   │   ├── lyrics_service.py   # LRCLIB synced & plain lyrics fetcher
│   │   ├── mb_library_crawler.py # Rate-limited MusicBrainz catalog crawler
│   │   ├── mb_rate_limit.py    # Strict 1 req/sec lock guard
│   │   ├── musicbrainz_enricher.py # MusicBrainz recording & release matcher
│   │   ├── sidecar_utility.py  # .json & .lyrics.json companion sidecars
│   │   ├── batch_generate_sidecars.py # Batch processor across disk roots
│   │   └── update_excel_with_lyrics.py # Excel lyrics enricher
│   ├── pipeline/               # ⚙️ Mover Pipeline, Queue & Staging
│   │   ├── music_pipeline_worker.py # Background tagging, moving & verification
│   │   ├── music_sort_engine.py # Drive delta comparison & match engine
│   │   ├── queue_manager.py    # SQLite work queue manager
│   │   ├── stage_archived_files.py # Safe file archiver & staging
│   │   └── generate_manifest_md.py # Upload manifests & reports
│   ├── online/                 # 🌐 Online Playlists (Google / YouTube Music)
│   │   ├── playlist_downloader.py # Standardized MP3 downloader & metadata exporter
│   │   └── yt_cookies.txt      # Authenticated session cookies
│   └── spoken/                 # 🎧 Spoken Word & Audiobooks
│       ├── audible_library.py  # Audible library scraper & matcher
│       └── audible_seed.tsv    # Audible library catalog export
│
├── scripts/                    # 🚀 Management & Daemon Launchers (.sh)
│   ├── start_web_app.sh        # Start local Flask dashboard (port 8080)
│   ├── start_mb_crawler.sh     # Launch background MusicBrainz crawler daemon
│   ├── stop_mb_crawler.sh      # Stop MusicBrainz crawler daemon
│   ├── start_worker.sh         # Launch background mover pipeline daemon
│   ├── stop_worker.sh          # Stop background mover pipeline daemon
│   ├── run_sidecar_daemon.sh   # Run sidecar & lyrics extraction batch
│   └── run_music_sort.sh       # Run drive comparison engine
│
├── data/                       # 💾 Catalogs, Databases & Manifests
│   ├── master/                 # Unified 67k master library & comparison Excel
│   ├── deltas/                 # In-both, HDD-only, GDrive-only, exact match CSVs
│   ├── databases/              # SQLite caches (artwork, MusicBrainz, queue)
│   └── manifests/              # File manifests, photo regions, seed files
│
└── logs/                       # 📋 Runtime logs, daemon PIDs & state trackers
```

---

## 📜 License & Provenance
Managed by **CrateDigging.Like.audio** / Music Library Manager. All rights reserved.
