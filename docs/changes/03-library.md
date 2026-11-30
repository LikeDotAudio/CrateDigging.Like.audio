# 03 — Library cache, sidecar index, Library Sync and cart writes (agent 3)

Findings: B-02, B-03, B-12 (short term), B-13, plus the wrong "SORTED LIBRARY" path.
Originals of every edited file: `/tmp/claude-1000/-home-anthony-Music/f004d502-ce2b-4031-834f-00a17d142613/scratchpad/orig/`
(also the shared backup in `CrateDigging.backups/`). The server was not restarted: nothing here is live until the coordinator restarts it.

## Module boundaries (new)

| Module | Owns | Public interface | Used by |
|---|---|---|---|
| `functions/keys.py` | the song key `artist::title` (same as the cart's old `_key`) | `song_key(artist, title)`, `norm_part(s)` | master_index |
| `functions/library/sidecar_index.py` | the only walker of the sidecar / cover trees (LIBRARY, itunes and wav files, ONLINE PLAYLISTS/downloads; `_replaced` skipped) | `get_index()` → Snapshot (`.gen`, `.songs`, `.albums`, `.dirs`), `refresh(wait)`, `song_sidecar(audio)`, `album_sidecar(dir)`, `song_map(norm)`, `cover_for(audio)`, `library_counts(root)` | app (`_sidecar_index_build`, `/api/sidecars`, `/api/albums`), library_view, data_model |
| `functions/library/master_index.py` | every read and write of the master CSV + its key index; `LOCK` is the one CSV lock | `lookup(artist,title)`, `has_hdd_path(p)`, `header()`, `add_row(row)`, `swap_path(old,new,…)`, `repoint(local_map, drive_map)`, `rewrite(mutate)` | download_cart, library_sync |

## Changes

| # | Change | Where | Finding |
|---|---|---|---|
| 1 | `_stamp()` no longer has the `os.times().elapsed // 120` tick: it changes only when the master/exact/duplicates CSVs or shelf files change. | `functions/library/library_view.py:141` | B-02 |
| 2 | `_build()` split into `_build_base()` (the CSV part, plus Date Added for those rows) and `_build_joins(base)` (sidecar, lyrics file, cover, Has Lyrics, MBID, radio plays, id, Date Added for the radio rows). The joins are re-merged onto the cached base when `_joins_stamp()` = (sidecar index gen, 10-min bucket) changes, at most every 2 min (`JOIN_TTL`, `JOIN_MIN_GAP`). A full rebuild happens only on a real CSV change (still at most every 5 min). It stays non-blocking: the last frame is served while a background thread rebuilds. | `library_view.py:151-330` | B-02 |
| 3 | `library_view._sidecar_index()` and the cover lookup now come from sidecar_index (no walk, no `listdir`/`exists` per row). `_ADD_ROOTS` and `MUSIC_DIR` come from config. | `library_view.py:107, 214, 278` | B-03, path |
| 4 | New `sidecar_index.py`. Mtime-incremental: a folder is re-listed only when its mtime changed, and a JSON file (song, `.lyrics.json`, `album.json`) is re-parsed only when its mtime changed. Refreshes at most every 60 s, in a background thread (only the first call waits). Readers get an immutable snapshot, so they need no lock. | `functions/library/sidecar_index.py` | B-03 |
| 5 | `app._sidecar_index_build` → `sidecar_index.song_map(_norm_key)` (same entry shape). `/api/sidecars` and `/api/albums` are served from the index, with the same JSON keys and order; they take optional `?offset=&limit=` (`_page()` helper; the default still returns everything). Only these handlers and the new `_page` helper were touched in app.py. | `app.py:509-605` | B-03 |
| 6 | `data_model._walk_library()` reads its counts and samples from `sidecar_index.library_counts()`, re-shaped only when the index gen changes. `LIBRARY`/`MUSIC` come from config. | `functions/library/data_model.py:17, 115` | B-03 |
| 7 | `config.py`: appended `MUSIC_LIBRARY_DIR` (`/home/anthony/Music/LIBRARY`) and `ITUNES_DIR`. **`config.LIBRARY_DIR` already exists and means the `functions/library` code package**, so the planned name couldn't be reused. | `config.py:63-65` | path |
| 8 | `download_cart.find_existing_copy` → `master_index.lookup` (in-memory, reloaded only when the CSV's mtime+size changes). `add_to_library` → `has_hdd_path` + `swap_path` (temp + fsync + `os.replace` through the realpath) or `add_row` (append-only; the index is updated in place, so there's no re-read). `_csv_lock` is now `master_index.LOCK`. The stage logic is unchanged. | `functions/enrichment/download_cart.py:34-51, 222-255` | B-12 |
| 9 | `download_cart._db()`: a `_Conn` factory, so `with _db() as c:` commits and then **closes** the connection. `SEARCH_ROOTS` uses config (LIBRARY instead of SORTED LIBRARY). | `download_cart.py:39, 58-75` | connection handling, path |
| 10 | `library_sync.db()`: WAL + CREATE/ALTER run once per process (`_schema_ready` + lock, in `_ensure_schema`); later calls only connect and set busy_timeout. | `functions/pipeline/library_sync.py:49-90` | B-13 |
| 11 | `_run_batch`: one SQLite connection per batch (`check_same_thread=False` + lock, `plan_update()`), closed before the repoint. | `library_sync.py:~748` | B-13 |
| 12 | `_repoint_library`: the CSV goes through `master_index.repoint` (atomic, same `.bak-before-library-sync` backup, same returned count). The Postgres repoint is one `UPDATE … FROM (VALUES %s)` per table via `execute_values`, over cbc_playlogs.local_path, indie88_playlogs.local_path, online_playlist_tracks.local_path and local_files.hdd_path (that column is UNIQUE, so it is guarded with NOT EXISTS). Each table runs in its own transaction. The cart DB's `cart.result_path` is repointed with one executemany. | `library_sync.py:671-720` | B-13 |
| 13 | The `drive_listing.json` cache is written to a temp file and then `os.replace`d (a crash used to leave a corrupt cache). `LOCAL_ROOT`/`LOCAL_ROOTS` come from config. | `library_sync.py:33, 41, 218-221` | B-13, path |

## Measurements (standalone process; the live server was untouched)

| What | Before | After |
|---|---|---|
| `lv.get_tracks()` cold: rows / columns | 92,012 / 27 cols | 92,012 / the same 27 cols, same order and dtypes |
| `get_tracks()` cold time | 2.5 s | 2.5 s (first load: base 0.74 s + joins 1.0 s + index 0.5 s) |
| Rebuild cadence while idle | full rebuild every 5 min (stamp always changed) | none. Joins-only (~1.0 s) every 10 min; full rebuild only on a CSV change |
| Rows with Sidecar / Cover / Has Lyrics | 2,071 / 1,570 / 1,483 | 3,928 / 2,521 / 1,502 (LIBRARY is now included) |
| Other columns | — | identical except ~0.01–0.07 % of radio rows (live DB changed between the runs) |
| Sidecar walk | 0.37 s walk + parse, on every `/api/sidecars` request (live: 0.33 s, 11.2 MB) | index cold 0.43–0.48 s once; warm incremental refresh 0.15 s, at most every 60 s, in the background; request = list build only |
| `/api/sidecars` parity (non-LIBRARY items) | 12,916 items, 413 albums | 12,916 items, identical fields and order; plus 2,317 LIBRARY songs and 50 LIBRARY albums |
| data_model counts | 2317/2317/50/606/16 | identical |
| `find_existing_copy` × 21 | 5.23 s (CSV scan each) | 0.25 s including the one index build; 0.3 ms warm. Results identical |
| `add_to_library` append | read the full CSV + append | append only (0.25 s when it includes the first index load) |
| `library_sync.db()` × 50 | 3 ms (DDL each time) | 1 ms |
| Repoint 100 moved files | 100 × UPDATE cbc_playlogs (one table) | 4 tables × 1 batched UPDATE = 0.03 s total; cart 0.12 s |

master_index add/swap/repoint were tested on a scratch copy of the CSV behind a scratch symlink: the symlink survived, the backup was created, the existing rows were byte-identical, and the `\r\n` line endings were kept.

## Behaviour changes to note
- The sidecar index skips `_replaced/` folders. The old `app._sidecar_index_build` walked LIBRARY including `_replaced`, so an archived copy could win a key. Data Model already skipped them.
- `app._sidecar_index_build` now also covers ONLINE PLAYLISTS/downloads, which it didn't before.
- When a song key has candidates in both LIBRARY and the itunes folder, LIBRARY (walked first) wins. For library_view, 482 of 1,824 previous keys now point at the LIBRARY copy.

## Leftovers / for other owners
- **app.py `SIDECAR_ROOTS` (~line 603, B-01 containment, agent 2)** still lists `SORTED LIBRARY`. `/api/sidecars` now lists LIBRARY sidecars, so `/api/sidecar/content` will refuse to open them until that entry becomes `config.MUSIC_LIBRARY_DIR` (or `sidecar_index.ROOTS`). **Fix before the restart.**
- Other `SORTED LIBRARY` references, in files I don't own: `app.py:~737`; `functions/pipeline/music_pipeline_worker.py:19,49`; `functions/enrichment/batch_generate_sidecars.py:139`; `functions/library/pristine_mother_copy.py:44`; `functions/library/sync_all_to_library.py:16,44,172,173,234` (and its non-atomic CSV write at :283); `scripts/run_sidecar_daemon.sh:17`; `functions/online/genre_playlist_creator.py:45`; `functions/cratedigging/cover_art_worker.py:44,100`; `functions/cratedigging/artwork_manager.py:42,281`.
- `idx_cbc_local_path` already exists (it was added elsewhere), so the per-row updates were already index scans. The batching saves round-trips.
- Drive-side (`GDrive Path`) moves are repointed only in the CSV; no Postgres table holds Drive paths in a column I could find. Crate JSON / `.m3u` files that hold paths are not repointed (Phase 2).
- The master CSV is still the store (B-12 long term: rows in Postgres). Each download still changes it, which still triggers at most one full library rebuild per 5 minutes during downloads.
- master_index guards against threads in this process only. Another process writing the CSV is detected through mtime+size, but writes are not locked across processes (same as before).
- `library_view` is imported as `functions.library.library_view` in app; sidecar_index/master_index are always imported by package path, so there is one copy of each.
