# CrateDigging Data Archives & Backups

This directory stores consolidated archives, merged master datasets, and script backups.

## Archives Created
1. **`merged_master_catalog.csv` / `merged_master_catalog.csv.gz`**:
   - Single unified CSV merging `all_songs_master_library.csv`, delta status flags, duplicate markers, Google Drive staging flags, physical vinyl shelf coordinates (from Shelves 01–16), and lyrics availability.
   - Contains all **68,353** catalog tracks.

2. **`all_csvs_archive.tar.gz`**:
   - Complete tarball containing all 23 individual CSV datasets across `data/master/`, `data/deltas/`, `data/manifests/`, `csv_deltas/`, and `record collection/_exports/`.

3. **`script_helpers_archive.tar.gz`**:
   - Complete tarball of all 36 helper scripts, workers, pipeline utilities, enrichment tools, and daemons across `scripts/` and `functions/`.

## Regeneration
To re-merge and update all archives at any time:
```bash
python3 cratedigging_toolkit.py archive
# or:
python3 process/scripts/archive_and_merge_csvs.py
```
