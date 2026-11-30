"""
CrateDigging.Like.audio - Centralized Functional Configuration & Path Registry
Organizes all paths and functional packages cleanly across the project.
"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

# Functional Code Packages
FUNCTIONS_DIR = os.path.join(PROJECT_ROOT, "functions")
LIBRARY_DIR = os.path.join(FUNCTIONS_DIR, "library")
CRATEDIGGING_DIR = os.path.join(FUNCTIONS_DIR, "cratedigging")
ENRICHMENT_DIR = os.path.join(FUNCTIONS_DIR, "enrichment")
PIPELINE_DIR = os.path.join(FUNCTIONS_DIR, "pipeline")
ONLINE_DIR = os.path.join(FUNCTIONS_DIR, "online")
SPOKEN_DIR = os.path.join(FUNCTIONS_DIR, "spoken")

# Add all functional module directories to sys.path so imports work seamlessly
for p in [PROJECT_ROOT, FUNCTIONS_DIR, LIBRARY_DIR, CRATEDIGGING_DIR, ENRICHMENT_DIR, PIPELINE_DIR, ONLINE_DIR, SPOKEN_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Data Directories
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
MASTER_DATA_DIR = os.path.join(DATA_DIR, "master")
DELTAS_DATA_DIR = os.path.join(DATA_DIR, "deltas")
DATABASES_DIR = os.path.join(DATA_DIR, "databases")
MANIFESTS_DIR = os.path.join(DATA_DIR, "manifests")
DATASETS_DIR = os.path.join(DATA_DIR, "datasets")
BASELINE_DATASET_DIR = os.path.join(DATASETS_DIR, "baseline")
BASELINE_GDRIVE_SCAN = os.path.join(BASELINE_DATASET_DIR, "folder_and_files.json")
BASELINE_HDD_SCAN = os.path.join(BASELINE_DATASET_DIR, "FROM_HDD.json")
BASELINE_MANIFEST_MD = os.path.join(BASELINE_DATASET_DIR, "list_of_things_to_go_to_google_drive.md")

# Scans & Media
SCANS_DIR = os.path.join(PROJECT_ROOT, "scans")
RECORDS_DIR = os.path.join(PROJECT_ROOT, "record collection")
TEMPLATES_DIR = os.path.join(PROJECT_ROOT, "templates")

# Logs & Scripts
LOGS_DIR = os.path.join(PROJECT_ROOT, "logs")
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")

# Primary Database & Table Files
# D-03: the one live master catalogue. The root symlink all_songs_master_library.csv points at it
# (data/archives/merged_master_catalog.csv); data/master/all_songs_master_library.csv is a stale copy.
MASTER_CSV = os.path.realpath(os.path.join(PROJECT_ROOT, "all_songs_master_library.csv"))
SUMMARY_CSV = os.path.join(MASTER_DATA_DIR, "summary_metrics.csv")
EXCEL_PATH = os.path.join(MASTER_DATA_DIR, "Music_Comparison_Library.xlsx")

MB_CACHE_DB = os.path.join(DATABASES_DIR, "musicbrainz_cache.db")
COVER_ART_DB = os.path.join(DATABASES_DIR, "cover_artwork.db")
QUEUE_DB = os.path.join(DATABASES_DIR, "music_sort_queue.db")

# External Music Directories
MUSIC_ROOT = "/home/anthony/Music"
# Read-only, no-audio mode — how the same app runs as the public library.like.audio (CRATE_READONLY=1):
# nothing can be changed, no audio is served, no background job starts.
READ_ONLY = os.environ.get("CRATE_READONLY") == "1"
ONLINE_PLAYLISTS_DIR = os.path.join(MUSIC_ROOT, "ONLINE PLAYLISTS")
ONLINE_METADATA_DIR = os.path.join(ONLINE_PLAYLISTS_DIR, "metadata")
ONLINE_DOWNLOADS_DIR = os.path.join(ONLINE_PLAYLISTS_DIR, "downloads")
GENRE_PLAYLISTS_DIR = os.path.join(MUSIC_ROOT, "GENRE PLAYLISTS")

# The sorted music library (was "SORTED LIBRARY"; LIBRARY_DIR above is the functions/library code package)
MUSIC_LIBRARY_DIR = os.path.join(MUSIC_ROOT, "LIBRARY")
ITUNES_DIR = os.path.join(MUSIC_ROOT, "itunes and wav files")

# Secrets live outside the source tree (B-01). Mode 600.
SECRETS_DIR = os.environ.get("CRATE_SECRETS_DIR", os.path.join(os.path.expanduser("~"), ".config", "cratedigging"))
YT_COOKIES_FILE = os.path.join(SECRETS_DIR, "yt_cookies.txt")
