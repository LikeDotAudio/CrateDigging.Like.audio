# 02 — Server / app.py (agent 2)

The server was **not** restarted. Everything below takes effect when the coordinator restarts `app.py`.
Line numbers are for app.py as of this writing.

## New modules (one job each; app.py only imports and wires them)

| Module | Job | Used by |
|---|---|---|
| `functions/core/caching.py` | `single_flight(ttl, max_keys=256)`: bounded, TTL-expiring single-flight GET cache. `TTLCache`: thread-safe LRU + TTL | app.py routes, `STREAM_CACHE` |
| `functions/core/proc.py` | `run(cmd, timeout, capture_stderr=False)`: stderr to DEVNULL by default, `communicate(timeout)`, kills the process group on timeout | app.py, playlist_downloader |
| `functions/core/paths.py` | `is_under(path, roots)` / `safe_path_under(roots, p)`: realpath + `os.path.commonpath` | app.py |
| `functions/core/logging_setup.py` | `PollingPathFilter`, `quiet_polling_access_logs()`, `add_rotating_file_handler()`, `configure_server_logging()` | app.py |
| `functions/core/module_aliases.py` | `install()`: a meta-path finder so `import <bare>` for every root `*.py` symlink into `functions/` returns the `functions.x.y` module | app.py line 10 |
| `functions/core/logtail.py` | `tail_lines(path, n, max_bytes=64 KB)`: seeks to the end | `/api/live_activity` |
| `functions/core/crawler_supervisor.py` | starts `start_mb_crawler.sh` when the PID file is dead and work is pending. Runs at startup, then every 60 s | app.py `__main__` |
| `functions/core/yt_budget.py` | `try_acquire()`: non-blocking share of download_cart's YouTube budget | `/api/audio/stream` |
| `functions/player/player_api.py` | Blueprint for `/api/player/rate`, `/api/player/ratings`, `/api/crates/thumbs_up`, `/api/player/history`, `/api/player/play_count` (same URLs; code moved unchanged except D-01) | app.py line ~1474 |

## Changes

| ID | Change | Where | Verified |
|---|---|---|---|
| D-01 | The play-count upsert (`INSERT … ON CONFLICT … RETURNING`) now runs through `get_db_cursor(commit=True)` + `fetchone()`. No other write in app.py goes through query_one/query_all (all are SELECTs; writes use execute_query). youtube_crate_pusher/pristine query_one/all calls are all SELECTs too | `functions/player/player_api.py` `increment_play_count` | Test client posted twice to a throw-away row and got 1 then 2. The row was in the DB from a new connection; the test row was then deleted |
| D-03 | `config.MASTER_CSV` = realpath of the root `all_songs_master_library.csv` (→ `data/archives/merged_master_catalog.csv`, 70,643 rows). `load_data` reads `config.*` paths and the fallback bug is fixed (the fallback path is now actually used). Datasets reload in a background thread when a CSV's mtime changes (checked at most every 60 s from /api/summary, /api/songs, /api/artists, /api/deltas) | config.py:46; app.py:55-120, plus one call at the top of the 4 routes | exec'd the block: master = 70,643; a forced change reloaded in the background |
| B-04 | Bare imports in app.py switched to `functions.x.y as name` (musicbrainz_enricher, library_view, mb_library_crawler, queue_manager, lyrics_service, playlist_downloader, cover_art_worker, record_collection). Also `module_aliases.install()` right after `import config` | app.py:10-11 and the import sites | `import lyrics_service is functions.enrichment.lyrics_service` gives True; the same holds for mb_rate_limit |
| B-01 | `app.run(host=$CRATE_HOST or '127.0.0.1')`. To open it to the LAN: `CRATE_HOST=0.0.0.0 ./start_web_app.sh` | app.py:2089 | py_compile |
| B-01 | `/api/sidecar/content` only serves `.json` under `SIDECAR_ROOTS` (the 3 folders /api/sidecars lists). Anything else gets 403 | app.py:649-661 | |
| B-01 | Audio path check uses `is_under(real_path, [config.MUSIC_ROOT])` (commonpath), not `startswith` | app.py:1575 | |
| B-01 | `yt_cookies.txt` moved to `~/.config/cratedigging/yt_cookies.txt` (dir 700, file 600; `cmp`-verified copy). `config.YT_COOKIES_FILE` was added (override the folder with `CRATE_SECRETS_DIR`). youtube_crate_pusher (the only reader) uses it. The in-tree file and the root symlink `yt_cookies.txt` were removed. It was not in the code backup | config.py end; youtube_crate_pusher.py:83 | |
| B-05 | playlist_downloader: all 4 yt-dlp runs go through `_run_ytdlp` → `proc.run` with timeouts (list 180 s, tracks 600 s, playlist download 4 h, track 900 s). A timeout kills the process and returns rc -9. The old `Popen(stderr=PIPE)` loops that never read stderr (deadlock) are gone. Also fixed a missing `import time` (NameError in the single-track fallback, found by ruff) | playlist_downloader.py:20-60, ~80, ~127, ~241, ~364 | Unit test: 20k stderr lines, no hang; `sleep 30` with timeout 1 was killed in 1.0 s |
| B-05 | app.py: start/stop crawler/worker `subprocess.run` calls got `timeout=60` and DEVNULL stdio. The `yt-dlp -g` call uses `_proc.run(timeout=12)` | app.py:432,440,714,722,1619 | |
| B-05 | `/api/online_playlists` serves the stored list by default and refreshes it in a background thread at most every 10 min (skipped while the cart is rate-limit paused). `?refresh=1` makes a synchronous live fetch. With no stored list, the first call fetches live | app.py ~990-1060 | py_compile |
| B-06 | `STREAM_CACHE` = `TTLCache(500 entries, 6 h max)`, entries still 30 min. The YouTube search/resolve in `/api/audio/stream` now goes through `yt_budget.try_acquire()`. It returns a fast 503 while download_cart is paused for a rate limit, and otherwise counts the request in the cart's hourly window. I did not use `_yt_gate()` itself: it sleeps 3-60 s between requests, which would stall click-to-play | app.py:1484, 1607-1611 | |
| B-08 | `/api/live_activity`: log tails via `tail_lines` (last 64 KB). The dead `album_artwork_fetcher` import was removed (the artwork fields stay at their defaults, as before, since the import always failed). The GET no longer starts processes. Crawler auto-start moved to `crawler_supervisor` (once at startup + every 60 s, PID-file guarded, `subprocess.run(timeout=30)`, no zombie) | app.py:850-886, 2082-2083 | tail_lines tested on mb_crawler.log/worker.log |
| B-09/B-10 | `single_flight` is now bounded (256 keys, oldest idle entries evicted) and expires entries by TTL. Failed computations don't leave empty slots, and waiters read their own entry. New caches: `/api/cbc_playlogs/summary` 120 s, `/api/pristine/summary` 60 s, `/api/analytics/comprehensive` 120 s, `/api/summary` 15 s (polled every 30 s), `/api/live_activity` 3 s (polled every 5 s) | caching.py; app.py:151, 850, 1286, 1843, 2017 | Test app: hit, 10 keys with max 3, TTL expiry |
| B-11 | pristine_mother_copy: the import-time `basicConfig` was removed (module logger only) and moved under `__main__`. `configure_server_logging()` in app.py `__main__` applies the same basicConfig once (output is unchanged). The werkzeug filter drops GET lines for /api/live_activity, /api/covers/status, /api/library/counts, /api/summary, /api/musicbrainz/crawler_status, /api/discoveries, /api/download_cart, /api/crates, /api/status, /static/. POSTs and other paths are still logged | pristine_mother_copy.py:40, ~863; logging_setup.py; app.py:26-27, 2079 | Filter unit test |

## Notes / leftovers (follow-ups)
- **logs/web_app.log is a shell redirect** done by whoever launches `start_web_app.sh` (fd 1/2 of the running app point at it; it's 20 MB). The script itself doesn't redirect. I left the redirect alone and only cut the volume. I did not attach a RotatingFileHandler to the same file, because two writers would fight over rotation. To get rotation, launch without the redirect and set `CRATE_LOG_FILE=logs/web_app.log`, or use logrotate `copytruncate`.
- **Stale master copies were kept, not deleted.** `data/master/all_songs_master_library.csv` now has 68,353 rows, not the 62,521 in the audit (it is hard-linked, link count 2). `csv_deltas/`, `data/deltas/` and `data/master/all_artists.csv` / `summary_metrics.csv` are still derived from the older data, so Artists/Deltas/summary counts won't match 70,643 until they're regenerated. Other modules still compute their own master path: `mb_library_crawler.py:33` and `sync_all_to_library.py:40` use the root symlink (same file), and download_cart already uses the realpath. They should import `config.MASTER_CSV`.
- **B-04 follow-up:** remove the ~7 extra `sys.path` entries in config.py, the 24 root symlinks, and the per-module `sys.path` preambles. Then `module_aliases` can go. Other scripts still rely on them.
- **B-06 follow-up:** a 202 + poll design for stream resolution, so the GET never waits on yt-dlp (still up to 12 s) or the cart download (`_download_for_stream`, up to 300 s).
- **B-05:** `cbc_playlogs.search_youtube_video_id` and download_cart's subprocess calls aren't mine. They still need the same treatment (use `functions.core.proc.run`).
- The UI's `youtube-playlists.js` still makes a second, uncached `/api/online_playlists` call. It now returns the stored list instantly, so the UI could drop it, or call `?refresh=1` from a "refresh" button.
- `/api/live_activity` "artwork" block is always the default (as before). Agent 4's /api/status should be the real source.
- Pre-existing: app.py `stream_audio` re-imports `redirect` locally (ruff F811). It's harmless and I left it.
