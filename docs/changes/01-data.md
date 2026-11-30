# 01 – Data correctness & database (agent 1)

Findings covered: D-01 (db_pg part), D-02, D-04, D-05, D-06, D-07, D-08, D-14 (chart dates), P12.
Nothing was restarted. All changed .py files pass `py_compile` and import (`timeout 60 python3 -c "import functions.x.y"`).

## Module boundaries (new / changed interfaces)

| Module | Role |
|---|---|
| `functions/db_pg.py` | The single place to talk to Postgres: `get_db_cursor(commit, dict_cursor)` (read/write), `query_one` / `query_all` (read-only), `execute_query` (write), `get_connection()` (pooled raw connection). |
| `functions/db_schema.py` (new) | `ensure_schema_once(name, fn)`: runs a module's DDL once per process, thread-safe and fork-aware; a failure is retried on the next call. `reset_schema_flag(name)` for tests. |
| `functions/dates.py` (new) | `season_for_date(d)` (Winter Dec–Feb, Spring Mar–May, Summer Jun–Aug, Fall Sep–Nov) and `to_iso_date(value)` (ISO / RFC-822 / a few common formats → `YYYY-MM-DD`, or None). |

## Changes

### 1. Connection pool, read-only guard, password from env (D-05, D-01, B-01 note): `functions/db_pg.py`
- A per-process `psycopg2.pool.ThreadedConnectionPool(1, 20)`, created lazily and again after a fork. The size can be set with `CRATE_PG_POOL_MAX`. psycopg2 closes any returned connection once `minconn` connections are idle, so after the pool is created its threshold is raised to `CRATE_PG_POOL_IDLE` (default 5). That keeps 5 warm connections.
- `get_db_cursor` takes a connection from the pool, commits or rolls back, and always hands it back. On the way back it rolls back any open transaction and resets `autocommit`. A broken connection (OperationalError/InterfaceError, or a closed one) is closed rather than pooled, and all idle connections are dropped too, because after a Postgres restart they are all dead.
- When the pool is exhausted, the code opens a direct connection and closes it afterwards, so callers never get a PoolError. A warning is logged at most once per minute.
- `get_connection()` now returns a `PooledConnection` proxy. `close()` returns it to the pool. `with get_connection() as conn:` commits or rolls back and then returns it to the pool. Plain psycopg2 never closed the connection in that case, so the app.py ~1671 pattern was leaking connections. A connection dropped without `close()` is returned when it is garbage-collected.
- `query_one` / `query_all` refuse anything that is not SELECT/WITH (after stripping leading comments and parentheses), and also a WITH that contains INSERT/UPDATE/DELETE/MERGE. They raise a `ValueError` that says to use `get_db_cursor(commit=True)`. Reads are retried once on a fresh connection if the pooled one was dead. Writes are **not** retried, because they are not idempotent.
- Password: `CRATE_PG_PASSWORD`, then `PGPASSWORD`, then the old literal `"musiccrate"`. **The fallback is still in the code**, so the running app keeps working. Remove it once the env var is set for the app and every worker.
- `init_all_tables()` now goes through `ensure_schema_once`. Its DDL no longer creates `idx_pipe_queue_src`.
- **Callers that write through query_one/query_all**: an AST scan of every `.py` file found only **`app.py:1583`** (play counts `INSERT … RETURNING`), which agent 2 is fixing. Calls whose SQL is built in a variable (pristine_mother_copy.py 711/721/733/795/822, cbc_playlogs.py 690, genre_playlist_creator.py 618) were checked by hand, and all of them are SELECTs. Until agent 2's fix lands, that play-count call now raises a ValueError instead of silently losing the row.
- Verified with 30 threads × 20 queries (more threads than the pool holds): no errors. Also tested: an error inside a block (rolled back, and the connection was reused), killing pooled backends with `pg_terminate_backend` (reads recover with no error; a write fails once, then recovers), 50 `with get_connection()` blocks plus 50 leaked connections (pool ends with 0 in use), and an `autocommit` reset. The guard blocks INSERT, a commented-out UPDATE, and a data-modifying CTE. It allows `(SELECT…)` and a `WITH` whose column is named `updated_at`.

### 2. MusicBrainz crawler UPDATE (D-02): `functions/enrichment/mb_library_crawler.py`
- The code keeps `song_title` as the raw match key and stores the MusicBrainz title separately. Adding the missing column fits that design, so I ran `ALTER TABLE cratedigging.local_files ADD COLUMN IF NOT EXISTS canonical_title VARCHAR(500)`. It took a brief `lock_timeout`-guarded lock and changed metadata only.
- `except Exception: pass` in `sync_result_to_postgres` is now `logger.exception(...)`, using a new `logging` logger named `mb_library_crawler`.
- Dry check: all 5,000 `crawler_queue` payloads match a `local_files` row on the existing `LOWER(song_title)=LOWER(..) AND LOWER(artist_name)=LOWER(..)`. A test UPDATE inside a rolled-back transaction hit 1 row.
- **The running crawler (PID 2661072, old code) began succeeding as soon as the column existed.** Its `canonical_title` was already being filled during this work. The new logging only takes effect when the crawler restarts.
- Not done: keying on `song_key`, because `local_files` has no such column. Two side effects of the original design, which I left alone: the UPDATE overwrites `artist_name`/`album_name` with MusicBrainz values (so the raw match key drifts), and it sets `status='ENRICHED'`. That overwrites location-style statuses such as `google_drive_only`. No code reads `local_files.status`, but someone should review this.

### 3. Indie88 season / CanCon / MAPL (D-04): `functions/online/indie88_capture.py`, `functions/online/cbc_playlogs.py`
- The cbc_playlogs insert now writes `is_cancon=NULL, mapl_status=NULL, season=season_for_date(play_date)` instead of `TRUE, 'MAPL', 'Fall'`.
- Both upserts (indie88_playlogs, cbc_playlogs) skip no-op updates with `WHERE <new value> IS DISTINCT FROM <old value>`. Verified by re-saving an existing row: both rows kept the same `xmin`.
- Each row now has its own SAVEPOINT. Before, one bad row aborted the shared transaction, so every later row in the batch was silently lost. Skipped rows are now logged instead of `continue`d silently.
- cbc_playlogs.py: the CSV import no longer invents `mapl_status='MAPL'` from the CanCon flag. The DDL default `'MAPL'` is removed. The API no longer turns NULL into `"MAPL"` (lines ~720/795); the UI reads only `is_cancon`. `get_season_for_date` now delegates to `functions.dates.season_for_date`.
- **Data fix** (backup: `cratedigging.bak_playlog_flags_20261129`), in 25k-id batches with autocommit:
  - `raw_json` checked first: no station supplies MAPL (CBC keys: album/artists/broadcastedTime/composers/title; CBC_R3: SiriusXM export with no MAPL; INDIE88: none).
  - `ALTER TABLE cbc_playlogs ALTER COLUMN mapl_status DROP DEFAULT`.
  - `mapl_status → NULL`: **381,974** rows (all of them).
  - Indie88 `is_cancon TRUE → NULL`: **1,283** rows.
  - Season recomputed where it differed from `play_date`: **0** rows. All were already correct (every Indie88 play falls in Nov 2026). The code fix stops December plays from being stamped Fall.
  - CBC_R3 `is_cancon=TRUE` (Radio 3 plays Canadian content only) and the CBC heuristic flags are unchanged.

### 4. DDL once per process (P12 / D-05)
- `cbc_playlogs.init_cbc_playlogs_table()`, `indie88_capture.init_indie88_table()` and `db_pg.init_all_tables()` now call `ensure_schema_once(...)`. The DDL itself lives in `_create_*_schema()`. Measured: the first call takes 7 ms and later calls about 0 µs. `query_playlog_tracks` and `get_shows_summary` were checked and work.
- **Left for owners or follow-up** (the helper is ready): `genre_playlist_creator.init_table()` (called per request in `get_all_genre_playlists`), `artwork_manager.init_db()`, `pristine_mother_copy.init_pristine_table()`, `record_augmenter.init_db_schema()`, and the SQLite inits (`mb_library_crawler.init_analysis_table`, `lyrics_service`, `queue_manager.init_db`).

### 5. Cover-art upsert (D-08): `functions/cratedigging/cover_art_worker.py` ~312
- `ON CONFLICT (cover_path) DO UPDATE … WHERE image_blob IS NULL OR file_size_bytes/width/height/dominant_hex/color_family/palette/hue/saturation/brightness IS DISTINCT FROM EXCLUDED…`. The SET list now also updates `file_size_bytes, width, height`; without that, a real change would match the WHERE on every cycle.
- Verified inside a rolled-back transaction: re-upserting an existing row with the same values updated 0 rows, and with a different size it updated 1.
- Takes effect when the cover worker restarts.
- **Not done:** `VACUUM FULL` on cover_artwork (427 MB, 237 dead tuples), because it takes an exclusive lock while the app runs. Run it in a maintenance window, or use `pg_repack`. Also not done: deduplicating images by sha256, and flagging the 765 missing `cover_path`s.

### 6. Indexes (D-06, D-07)
Created with `CREATE INDEX CONCURRENTLY IF NOT EXISTS` (autocommit), then ANALYZE. No invalid indexes were left behind.
```sql
idx_cbc_local_path          ON cbc_playlogs (local_path) WHERE local_path IS NOT NULL
idx_cbc_lower_artist_title  ON cbc_playlogs (lower(artist), lower(song_title))
idx_cbc_artist_trgm         ON cbc_playlogs USING gin (artist gin_trgm_ops)      -- pg_trgm present
idx_cbc_title_trgm          ON cbc_playlogs USING gin (song_title gin_trgm_ops)
idx_ca_artist_trgm          ON cover_artwork USING gin (artist gin_trgm_ops)
idx_ca_folder_path          ON cover_artwork (folder_path)
idx_opl_tracks_video        ON online_playlist_tracks (video_id)
idx_lf_lower_artist_title   ON local_files (lower(artist_name), lower(song_title))
```
The four cbc_playlogs indexes were also added to its DDL (`IF NOT EXISTS`), so a fresh database gets them.

Dropped with `DROP INDEX CONCURRENTLY` (each one was checked to duplicate a UNIQUE constraint's column exactly, or to have idx_scan = 0):
- `idx_pipe_queue_src` (= UNIQUE `pipeline_queue_src_path_key`)
- `idx_genre_pl_name` (= UNIQUE `genre_playlists_genre_name_key`)
- `idx_ca_cover_path` (= UNIQUE `cover_artwork_cover_path_key`). There is no index named `idx_cover_path`; this is the one the audit meant.
- `idx_lf_md5` (idx_scan 0; `md5_checksum` is never filled)
- **Kept `idx_cbc_season`**: idx_scan = 3, not 0.

The DDL lines that recreated the dropped indexes were replaced with comments: db_pg.py (`idx_pipe_queue_src`), `functions/cratedigging/artwork_manager.py` (`idx_ca_cover_path`), `functions/online/genre_playlist_creator.py` (`idx_genre_pl_name`), and `data/musicbrainz_ngs_schema.sql` (`idx_lf_md5`). These were one-line targeted edits in files outside my slice.
**After the coordinator restarts:** the live process (old code) had already recreated `idx_ca_cover_path` through `artwork_manager.init_db`. Run `DROP INDEX CONCURRENTLY IF EXISTS cratedigging.idx_ca_cover_path;` once after the restart.

SQLite `data/databases/download_cart.db`: `CREATE INDEX IF NOT EXISTS cart_status ON cart(status, submitted, updated_at)`. The plan for `WHERE status=? ORDER BY submitted, updated_at` changed from `SCAN cart + TEMP B-TREE` to `SEARCH cart USING INDEX cart_status`.

Before/after EXPLAIN ANALYZE:

| Query | Before | After |
|---|---|---|
| library_sync `_repoint_library`: `UPDATE cbc_playlogs SET local_path=… WHERE local_path=…` | Seq Scan, 37.1 ms | Bitmap Index Scan idx_cbc_local_path, 0.10 ms |
| app.py cover fallback `cbc_playlogs WHERE artist ILIKE … AND cover_url…` | Parallel Seq Scan, 20.8 ms | Bitmap idx_cbc_artist_trgm, 0.20 ms |
| app.py stream `cbc_playlogs WHERE artist ILIKE … AND song_title ILIKE …` | Parallel Seq Scan, 6.3 ms | Bitmap idx_cbc_artist_trgm, 0.51 ms |
| `cbc_playlogs lower(artist)=… AND lower(song_title)=…` | Parallel Seq Scan, 32.3 ms | Index Scan idx_cbc_lower_artist_title, 0.07 ms |
| `local_files LOWER(song_title)=… AND LOWER(artist_name)=…` (crawler UPDATE) | Seq Scan, 18.2 ms | Index Scan idx_lf_lower_artist_title, 0.015 ms |
| `online_playlist_tracks WHERE video_id=…` | Seq Scan, 0.35 ms | Index Scan idx_opl_tracks_video, 0.017 ms |
| app.py cover_artwork `artist ILIKE` / `folder_path =` | Seq Scan, ~0.9 ms | Seq Scan, ~0.6 ms. The planner prefers a seq scan because the table is 1,334 rows and the blobs are TOASTed; the indexes will be used as it grows. |

Not done from plan §2.3: `cbc_playlogs (played_at DESC, id DESC)`, because no `played_at` column exists. The sort-order index on (play_date, hour_played) and the `UNIQUE (playlist_id, video_id)` on online_playlist_tracks were also not done; existing duplicates would need checking first. Other duplicates not in scope that I noticed: `musicbrainz.idx_mb_rec_gid` / `idx_mb_release_gid` duplicate the unique gid keys, and `idx_ca_hue` / `idx_ca_hue_sat` are listed in the plan.

### 7. Chart dates (D-14): `functions/online/world_charts.py`
- `_save` normalises `chart_date` with `to_iso_date(chart_date) or chart_date`, so labels that are not dates (such as Billboard's `1958–2026`) are kept. `fetch_apple` now passes the full `feed["updated"]` string instead of cutting it at `[:10]`, which was the cause of `'Sun, 29 No'`. The time-lock logic is untouched.
- Backfill: I backed up `data/databases/charts.db` to `/home/anthony/Music/CrateDigging.backups/charts.db.pre-d14-*` first. The 114 `apple:*` rows with `'Sun, 29 No'` were set to `date(fetched_at, UTC)` = `2026-11-29`, after checking that each truncated day-of-month matched. The only remaining non-ISO `chart_date` is the Billboard range label.

## Follow-ups / left undone
- After the restart: drop `idx_ca_cover_path` again (see §6). The crawler and cover worker pick up the new code when they restart.
- `VACUUM FULL` (or `pg_repack`) on `cratedigging.cover_artwork` in a maintenance window; sha256 image dedup; flagging the missing cover paths.
- Remove the `"musiccrate"` fallback from db_pg once `CRATE_PG_PASSWORD` is exported everywhere. `scripts/ingest_to_postgres.py` and `scripts/ingest_artwork_blobs_to_pg.py` still have their own hard-coded DB_CONFIG.
- Move the remaining per-request `init_*` DDL onto `ensure_schema_once` (list in §4).
