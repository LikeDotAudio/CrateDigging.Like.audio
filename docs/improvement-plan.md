# CrateDigging: plan to make it faster, more cohesive and nicer to use

This plan answers every finding in `audit.html` (same folder). The IDs in brackets (B = backend, F = frontend, D = data, U = UX) link each step to its finding.

**How it's ordered:** fix what is broken or losing data first. Then stop the constant load. Then give the data one home. Then clean up the code. Then make every tab look and behave the same. Rust comes last, on top of that cleaner base, because the slowness is caused by design (polling, rebuilding, duplicate data), not by Python.

Each phase leaves the app working, so it can stop after any of them.

**Modularity comes first in every phase** (owner priority, 29 Nov). New code goes into small, single-purpose modules with a clear interface. `app.py` and the per-tab scripts only wire them together. Code is not added to existing big files.

| Shared module | What it holds |
|---|---|
| `process/core/` | caching, processes, logging, safe paths |
| `storage/db_pg.py` + `db_schema.py` | the pool, reads, writes, schema created once |
| `process/keys.py` | `song_key` |
| `process/sidecars/sidecar_index.py`, `master_index.py` | the shared library indexes |
| `visualize/static/js/core/` | `App.poll`, `App.status`, `App.ui` |

Phase 3 is therefore spread across every phase, not done at the end.

---

## Phase 0: Stop the bleeding (about 1 day)

These are bugs that lose data, hide broken features, or expose the machine.

| # | Step | Fixes | Done when |
|---|---|---|---|
| 0.1 | Save play counts with a committing cursor. `query_one`/`query_all` refuse anything that isn't SELECT or WITH. | D-01 | `play_counts` rows grow as songs play |
| 0.2 | Fix the MusicBrainz crawler UPDATE (the `canonical_title` column is missing) and log the error instead of `pass`. | D-02 | `crawler_queue` drains; `local_files.recording_id` fills |
| 0.3 | One master CSV path: `config.MASTER_CSV` = the realpath. Every module imports it. Delete the stale `data/master`, `data/deltas` and `csv_deltas` copies (backed up first). | D-03 | All Songs, Artists and Deltas show the same 70,643 |
| 0.4 | Delete the duplicate `toggleShuffle`/`toggleRepeat`. Rename the second `pollBatchStatus`. | F-01, F-02 | Shuffle, repeat and the MusicBrainz batch bar work |
| 0.5 | Replace the 46 `onclick="fn('${escapeHtml(x)}')"` handlers with `data-*` attributes plus delegated listeners. | F-03 | "Don't Stop" buttons work; no script injection |
| 0.6 | Indie88: work out the season from the date; unknown CanCon/MAPL becomes NULL; clean the 381,974 constant `MAPL` values. | D-04 | CanCon/MAPL filters show real numbers |
| 0.7 | Bind to `127.0.0.1`. Postgres password from the environment only. Move `yt_cookies.txt` out of the source tree (mode 600). Path checks use `os.path.commonpath`. `/api/sidecar/content` limited to the library roots. | B-01 | Nothing reachable from the network; no secrets in code |

---

## Phase 1: Stop the constant load (2–3 days)

**Goal:** an idle tab drops from 96 MB/min to under 1 MB/min, server CPU when idle is near zero, and no request holds a thread for more than a few seconds.

### 1.1 One poller and one status feed (F-04, F-05, F-06, F-07, B-08, B-09)
- **`visualize/static/js/core/poller.js`:** `poll.every(ms, fn, {tabs, whenHidden:false})`.
  - Uses `setTimeout` after each response.
  - Pauses on `visibilitychange`.
  - Backs off ×2, up to 60 s, while nothing changes.
  - All 13 always-on timers and the ~10 job timers move onto it.
- **`GET /api/status`:** one small JSON with crawler, workers, cover worker, augmenter, library counts, cart counts, crate push and every sidebar badge.
  - Cached on the server for 2 s with an ETag.
  - Polled every 5 s and fanned out to listeners (`Status.on('cart', fn)`).
  - Replaces `live_activity`, `crawler_status`, `summary`, `library/counts`, `covers/status`, `augmentation_status` and the badge-only discoveries call.
- **Discoveries:** off the global poll. On its own tab it is paged like the library (`limit=200`, sorting and filtering on the server, `?since=` for updates).
- **Download Cart:** counts only when its tab isn't open; changed rows only when it is.
- **GET requests never start processes.** One server-side supervisor owns the crawler and cover worker (PID file plus `flock`). The UI no longer posts `/api/covers/start` from a poll, so **Stop really stops**.
- **`/api/live_activity`:** read log tails by seeking, not with `readlines()`; delete the dead `album_artwork_fetcher` import.
- **Short TTL caches:** 30–300 s on `/api/cbc_playlogs/summary`, `/api/crates` and `/api/data_model`.

### 1.2 Render only what is visible (F-09, F-10, F-11)
- **Hidden sections don't render.** A loader returns early when its section is hidden; it renders when the tab opens.
- **Unchanged data isn't redrawn.** Compare a hash or `updated_at` with the last payload and skip if the same. Patch rows by key instead of rebuilding with `innerHTML`.
- **`table-sort.js`:** no observer on `document.body`. Sections call `enhanceTable(el)` after rendering. Column widths are cached in memory. Sort keys use `textContent` and `data-sort`. Same for `artist-card.js`.
- **3D record store:** stop the render loop when leaving the tab, resume on return. Three.js and `record_store_3d.js` load the first time the tab opens.

### 1.3 Requests that never hang (B-05, B-06, B-07, F-08)
- **Every `subprocess` call** gets a `timeout=` and `stderr=DEVNULL` (or `communicate`). Add a lint check for `Popen` without a timeout.
- **`/api/online_playlists`** serves the stored list immediately and refreshes in a background job.
- **`/api/audio/stream` fallback** returns `202 {job}` and the player polls the job. Every YouTube call goes through the one rate gate.
- **Covers:** remember misses (table or LRU); trigram indexes (step 2.3); the iTunes lookup moves into the cover worker.
- **Browser:** `cachedFetch(url, {ttl})` with stale-while-revalidate plus ETag/304 handling in Flask; an `AbortController` per loader, so search-as-you-type never shows older results.

### 1.4 Rebuild only what changed (B-02, B-03)
- **`library_view._stamp()`:** remove the `os.times().elapsed` tick. Rebuild only on a real file change. The database joins (lyrics, MBID, radio) refresh separately on their own TTL as dictionaries merged at query time.
- **One shared index of sidecars and artwork** (`process/sidecars/sidecar_index.py`).
  - Builds incrementally from file mtimes and is shared by the five current walkers: app, library_view, `/api/sidecars`, `/api/albums`, data_model.
  - `/api/sidecars` and `/api/albums` are paged; the 3 s poll goes away.
  - Every hard-coded `SORTED LIBRARY` path becomes `config.LIBRARY_DIR`. That folder no longer exists, so those columns currently miss every sorted song.

### 1.5 Server process (B-10, B-11)
- **gunicorn** `--workers 1 --threads 16 --timeout 60`. One worker keeps the in-memory caches shared; the timeout kills hung requests.
- **Bounded caches:** every cache becomes a bounded LRU with a TTL (`single_flight`, `STREAM_CACHE`, `_akey_cache`, `_stream_dl_locks`).
- **Logging:**
  - Remove `logging.basicConfig` from `pristine_mother_copy.py`.
  - Filter polling paths out of the werkzeug/gunicorn access log.
  - `RotatingFileHandler(5 MB × 3)`.
  - Remove the duplicate CBC handler.

**Measure:** re-run the profiling scripts (`/tmp/claude-1000/-home-anthony-Music/f004d502-ce2b-4031-834f-00a17d142613/scratchpad/prof.js` and `prof2.js`). The targets:

| Metric | Now | Target |
|---|---|---|
| Idle traffic | 96 MB/min | < 1 MB/min |
| Idle requests | 246/min | < 20/min |
| DOM elements | 171k | < 20k |
| Memory | 1.9 GB | < 800 MB |

---

## Phase 2: One data model (about 1 week)

**Goal:** every fact lives in one place and everything else refers to it, so badges, paths and "downloaded" can't disagree.

### 2.1 Target model (D-09, D-11, D-12, B-12)

| Entity | Owner (single source of truth) | Everything else becomes |
|---|---|---|
| **Song**: `song_key` = one normalised `artist::title`, plus mbid | PG `song` (new; seeded from `local_files` and `mb_song_analysis`) | a `song_key` column |
| **File**: root, rel_path, size, md5, format, quality, local/Drive | PG `file` (renamed `local_files`, with `song_key`) | the CSV, sidecars and `.m3u` are **exports** |
| **Radio play** | PG `cbc_playlogs`: play facts + `song_key` + `played_at` | "downloaded" is a join to `file` |
| **Download job** | `download_cart` table | writes the `file` row when done, nothing else |
| **Playlist / crate membership** | PG `online_playlist_tracks`, `crate_track(crate, song_key, position)` | crate JSON and `.m3u` generated from it |
| **YouTube id** | PG `song.video_id` (with the search cache) | read from `song` |
| **Artwork** | PG `artwork_blob(sha256)` + `cover_artwork` references | `.COVER.jpg` files are exports |
| **Likes / plays / history** | PG `user_ratings`, `play_counts`, `playback_history` by `song_key` | YouTube "Liked" playlists imported into ratings |
| **Drive inventory** | `drive_files(path, size, mtime)` table | replaces `drive_listing*.json/.raw` |
| **Charts / MB / lyrics caches** | `charts.db`, `musicbrainz_cache.db` (trimmed) | parsed fields copied onto `song` |

### 2.2 Steps
1. **`process/keys.py`:** one `song_key()` replaces the ~10 normalisers (B-14). Backfill `song_key` on every table.
2. **`file` table becomes the inventory.**
   - Normalise `status` with a CHECK constraint; store `root` and `rel_path`; fill md5 or drop it (D-12).
   - Download Cart and Library Sync write **rows**, not the 15 MB CSV.
   - `find_existing_copy` becomes an indexed lookup.
   - The CSV becomes `GET /api/export/master.csv` plus a nightly file (B-12).
3. **Library Sync:** the schema is created once; one connection per batch; one `UPDATE … FROM (VALUES …)` per batch for repointing. Repointing covers **every** path holder (radio plays, playlist tracks, cart results, crates), or those hold `song_key` and look the path up (B-13, D-11).
4. **Radio plays:**
   - Add `played_at timestamptz`, which fixes the within-day order.
   - Year, month and season become expressions; duration becomes integer seconds.
   - Drop `download_status` and `local_path` after the join exists.
   - R3-only columns move to `playlog_extra` (D-09, D-10).
5. **Connection pool** in `db_pg` (`ThreadedConnectionPool`, a drop-in change). All `init_*_table()` DDL runs once at startup. SQLite connections are closed (`contextlib.closing`) and kept one per process (D-05).
6. **Cover art:** the upsert skips unchanged rows; images are stored once by sha256; `VACUUM FULL`; rows whose files have moved are repointed or flagged (D-08).
7. **MusicBrainz cache:** keep only parsed fields plus the top match (146 MB → ~10 MB); merge `mb_song_analysis` into it; one long-lived connection; `journal_size_limit` and checkpoints after batches (D-13).
8. **Charts and SQLite stores:** chart dates become ISO in `_save` (backfill the 114 broken ones). Retire `music_sort_queue.db`, `cover_artwork.db` and `discogs_cache.db`. Prune the probe cache. Add an indexed `phase` column to the sync plan. `VACUUM` the cart and sync DBs (D-14).
9. **Placeholders:**
   - Drop the never-used columns (`staged_for_gdrive_upload`, md5 if unused).
   - Fill or drop the empty `musicbrainz.*` tables.
   - Remove the fake "Crate Sleeve #NN" records.
   - Sidebar badges start empty and fill from `/api/status`.
   - Years come from the data (D-15).
10. **Cleanup after backup** (D-16): old plan CSVs, `*_case_backup` tables, duplicate deltas, `drive_listing_all.*`, the photos zip, and `_replaced/` once the Drive copy is verified.

### 2.3 Index changes (D-06, D-07)
```sql
CREATE INDEX ON cratedigging.cbc_playlogs (local_path) WHERE local_path IS NOT NULL;   -- until dropped in 2.2.4
CREATE INDEX ON cratedigging.cbc_playlogs (lower(artist), lower(song_title));
CREATE INDEX ON cratedigging.cbc_playlogs (played_at DESC, id DESC);
CREATE INDEX ON cratedigging.cbc_playlogs USING gin (artist gin_trgm_ops);
CREATE INDEX ON cratedigging.cbc_playlogs USING gin (song_title gin_trgm_ops);
CREATE INDEX ON cratedigging.cover_artwork USING gin (artist gin_trgm_ops);
CREATE INDEX ON cratedigging.cover_artwork (folder_path);
CREATE UNIQUE INDEX ON cratedigging.online_playlist_tracks (playlist_id, video_id);
CREATE INDEX ON cratedigging.online_playlist_tracks (video_id);
CREATE INDEX ON cratedigging.local_files (lower(artist_name), lower(song_title));
DROP INDEX cratedigging.idx_cover_path, cratedigging.idx_pipe_queue_src, cratedigging.idx_genre_pl_name,
           cratedigging.idx_cbc_season, cratedigging.idx_lf_md5, cratedigging.idx_ca_hue, cratedigging.idx_ca_hue_sat;
-- SQLite: CREATE INDEX cart_status ON cart(status, submitted, updated_at);
```

**Measure:**
- No sequential scans on `cbc_playlogs` from the app (`pg_stat_user_tables`).
- Database size 932 MB → about 500 MB.
- `data/` 605 MB → about 250 MB.
- The "missing path" counts on the Data Model tab go to 0.

---

## Phase 3: Code structure (about 1 week, in parallel with Phase 4)

| Step | Fixes |
|---|---|
| Only the project root on `sys.path`; every import is `functions.x.y`; delete the 24 root symlinks. Each module loads once, with one library cache. | B-04 |
| **`functions/yt.py`**: the only place that searches, resolves or downloads from YouTube, always through one rate gate. It replaces 4 search functions, 2 gates and about 10 yt-dlp call sites. | B-14 |
| Split `app.py` (2,200 lines, 72 routes) into blueprints: `library`, `player`, `radio`, `covers`, `status`, `admin`. `app.py` keeps only wiring. | B-15 |
| Split the 19 functions longer than 150 lines along their natural steps. Replace `except: pass` with logging. Delete the 11 routes nothing calls. Add `requirements.txt` with pinned versions. | B-15 |
| Frontend: `defer` on every script; per-tab modules load lazily; ES modules with one `window.App`; ESLint (`no-redeclare`, `no-undef`) catches name collisions. Later, an esbuild bundle. | F-12 |
| Frontend: `core/ui.js` provides `api()` (abort, timeout, error state), `toast()`, `pill()`, `fmtTime()`/`fmtNum()`/`fmtBytes()` and `stateBlock()`. They replace the duplicates and the 36 `alert()` calls. | F-12, U-02 |
| `switchTab` (151 lines) becomes a tab registry: `TABS = {id: {section, load, ttl, pollers, title, group}}`. It drives routing, lazy loading and which pollers run. | F-12 |
| CSS:<br>• `@layer tokens, base, layout, components, pages`.<br>• Tokens: one accent, info, ok, warn and error colour; a 5-step spacing scale; a 5-step type scale.<br>• A codemod replaces the 355 colour literals.<br>• Remove `!important` (142) and the ~35 dead selectors.<br>• Merge the 5 `.table-container` definitions. | F-13 |

---

## Phase 4: One look and feel (about 1 week)

The rule for every tab, as you have been asking for:
- the data comes first;
- filters sit in a right-hand drawer with the A–Z rail;
- status and progress go in a tray **below** the data;
- small, dense tools;
- the docked player is always there.

| Component | What it does | Replaces |
|---|---|---|
| **DataTable** | Mounted from a column definition. Sort, a filter row (only when there are more than 20 rows), resizable widths, sticky header, paged or virtual rows, row patching by key, delegated row actions (`data-action="play"`). | `table-sort.js` and the per-tab table code (F-10, U-01) |
| **FilterDrawer + AlphaRail** | On every tab: search at the top, then filters, then A–Z. The rail works on any table column. | The 6 tabs without a drawer; the library-only rail (U-01) |
| **StatusPill** | One vocabulary: `ok`, `running`, `idle`, `warn`, `error`, `off`, plus location pills `local`, `drive`, `both`. | 9 pill systems; "status-both" meaning Running (U-02) |
| **Toolbar** | Title, count ("1,234 of 8,633"), small icon buttons that always have a tooltip, primary action on the right. | The mixed button sizes and labels |
| **StateBlock** | Empty, loading (skeleton rows) and error with a Retry button, inside the table. | 6 different empty-row paddings; silent failures (U-02) |
| **Toast** | Stacked, auto-hiding, readable by screen readers; errors stay until dismissed. | `alert()` and the two toast aliases |
| **StatusTray** | Below the data on every tab: job progress, waiting reason, log, fed by `/api/status`. | Banners above tables (U-01) |

**One label per action:** "▶ Play", "🛒 Add to cart", "⬆ Submit", "↻ Refresh", "✕ Remove". Emoji are used only as the icon for that action type, never decoration in titles.

**Order:** the library first (it has the most traffic), then Cart, Radio, Charts, Playlist Sync, Records, and everything else.

---

## Phase 5: The path to Rust

### Recommendation
**Yes, there's a good path, but as a gradual replacement, not a rewrite.** Rust would make the heavy parts (scanning 90k files, hashing, tag reading, waveforms, a single fast server with real caching) much faster and lighter: likely 1.9 GB → under 200 MB, and 1-minute rebuilds → a few seconds.

Rewriting today's code as it stands would carry every Phase 0–2 problem into Rust. So **Phases 0–2 come first** (they are needed either way, and they turn the data into clean Postgres tables that Rust reads easily). Then Rust takes over one piece at a time behind the same port and the same frontend.

### What moves, what stays

| Part | Rust? | Why / crates |
|---|---|---|
| Library indexer (walk, stat, md5/sha, tags, audio probe, waveform peaks) | **Yes, first** | The biggest CPU and memory cost now. `jwalk`, `lofty` (tags), `symphonia` (decode/peaks), `blake3`/`md-5`, `rayon` |
| Read-heavy API: library, discoveries, covers, artwork, audio streaming with ranges, `/api/status` | **Yes, second** | `axum`, `tokio`, `sqlx` (Postgres), `tower-http` (static, gzip, ETag, range), `moka` (bounded caches) |
| Library Sync engine (plan, moves, archive, sidecars) | Yes, third | Lots of file I/O; Drive moves stay as calls to the existing `rclone rcd` |
| Background jobs (cart stages, crate push, chart and radio capture, cover worker) | Yes, fourth | One `tokio` job runner with one YouTube gate. `reqwest` for HTTP and InnerTube |
| YouTube downloading | **Stays yt-dlp** (called as a process) | Nothing in Rust matches it; it's already an external tool |
| Lyrics timing, one-off scripts, data fixes | Stay Python | Low traffic; quick to change |
| Frontend | Unchanged | The Phase 3/4 component set is served as static files by Rust |
| pandas library cache | Removed | Replaced by indexed SQL plus a `moka` cache (Phase 2 already does most of this) |

### Steps (strangler pattern: one route at a time)
1. **R1 · `crate-indexer` CLI** (about 1 week).
   - A Rust binary that walks LIBRARY and the downloads.
   - Writes the `file` table and the `sidecar_index` (incremental, by mtime) and computes waveform peaks.
   - Python reads the tables instead of walking the disk.
   - No change to the web app; easy to compare with the Python result.
2. **R2 · `crate-server` beside Flask** (1–2 weeks).
   - An axum server on another port. Caddy or nginx on :33333 sends the routes Rust owns to it and everything else to Flask.
   - Starts with `/api/status`, `/api/library`, `/api/cover`, `/audio/*` and static files.
   - The frontend never knows.
3. **R3 · Move route groups across**, each with a parity test that calls Python and Rust and diffs the JSON: discoveries, radio, charts, cart (read side), crates (read side).
4. **R4 · Job runner in Rust:** cart stages, crate push, Library Sync, cover worker, chart and radio capture (with the time lock). yt-dlp and rclone stay external processes.
5. **R5 · Retire Flask** once no route is proxied to it. Python stays for scripts and lyrics.

### Cost and risk
- **Effort:** about 6–10 weeks of focused work after Phases 0–2. The parts that matter most (indexer and read API) land in the first 2–3 weeks.
- **Risk is kept small:** each step is reversible (flip the proxy route back), parity tests guard every route, and Postgres stays the shared truth, so both servers can run side by side.
- **Already in place:** the toolchain (`cargo`, `rustc`, `clippy`, `rust-analyzer`) is installed on this machine.

---

## Order at a glance

| Phase | Work | Size | Visible result |
|---|---|---|---|
| 0 | Broken features, data loss, security | ~1 day | Play counts, MusicBrainz sync, shuffle/repeat and apostrophe buttons work; real CanCon numbers |
| 1 | Polling, rendering, hung requests, rebuilds | 2–3 days | Snappy UI; idle traffic ÷100; memory roughly halved |
| 2 | One data model, indexes, cleanup | ~1 week | Badges, paths and "downloaded" always agree; ~350 MB freed |
| 3 | Code structure | ~1 week | No more name collisions or hidden errors; smaller files |
| 4 | Shared components and layout | ~1 week | Every tab looks and behaves the same |
| 5 | Rust, route by route | 6–10 weeks | Indexing in seconds; a server under 200 MB |
