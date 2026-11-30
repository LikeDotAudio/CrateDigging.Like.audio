# Plan attack, 29 Nov 2026: results

Five agents worked in parallel, one slice each. The detailed logs are beside this file:
- `01-data.md`: data and database
- `02-server.md`: server and `app.py`
- `03-library.md`: library cache, sidecar index, writes
- `04-frontend-perf.md`: frontend polling and rendering
- `05-frontend-ui.md`: frontend bugs and shared UI

**Backups taken first:**
- **Code:** `/home/anthony/Music/CrateDigging.backups/code-before-plan-20261129-0004.tgz`
- **Radio-play flag columns:** `cratedigging.bak_playlog_flags_20261129`
- **charts.db:** backed up by agent 1

## Measured after the restart (fresh browser, home tab, idle)

| | Before | After |
|---|---|---|
| Idle requests per minute | 246 | 26 (`/api/status` + cart) |
| Idle download per minute | 96 MB | 0.41 MB |
| Requests while the tab is hidden | 246/min | 0 |
| DOM elements | 171,000 | 10,200 |
| Server memory | 1.9 GB | 1.15 GB |
| `/api/online_playlists` | 2.3 s | 0.02 s |
| `find_existing_copy` × 21 | 5.2 s | 0.25 s |
| Repoint UPDATE by local path | 37 ms | 0.1 ms |
| Page errors across 21 tabs | n/a | 0 (only missing-cover 404s) |

## Fixed and verified
- **Play counts** now save. Tested 1 → 2, then the test row was removed.
- **MusicBrainz → library sync** works; the missing column was added.
- **Shuffle and repeat** work again.
- **The MusicBrainz batch bar** is no longer hidden behind a function with the same name.
- **Apostrophes and quotes** in titles no longer break buttons: 65 handlers converted.
- **Indie88** is no longer stamped Fall/CanCon/MAPL; MAPL is now unknown (NULL) everywhere, since no source supplies it.
- **The stale master CSV** (62k rows) is replaced by the live one (70,643).
- **Duplicate modules** (two library caches) are gone.
- **Security:**
  - the server listens on 127.0.0.1;
  - sidecar and audio paths are checked against the library folders;
  - the cookies file is moved to `~/.config/cratedigging` (mode 600);
  - the database password is read from the environment, with a fallback.
- **Every subprocess call** has a timeout; YouTube Playlists is served from the stored list.
- **The library** rebuilds only on real changes, from one shared sidecar index that now includes LIBRARY.
- **The master CSV** is handled by one module, with atomic writes; Library Sync writes are batched.
- **Postgres** uses a connection pool, and table setup runs once per process.
- **Indexes:** 8 added, 5 duplicate or unused ones dropped.
- **Cover art** is no longer rewritten when unchanged.
- **The 114 broken chart dates** are fixed.
- **The frontend** runs on one poller (`App.poll`) and one status feed (`App.status` / `/api/status` with ETag/304).
  - the 3D loop stops when you leave the tab;
  - Three.js loads only when the Record Store tab is first opened;
  - tables no longer watch the whole page;
  - Stop on the cover worker really stops it.
- **Shared UI module** `App.ui`: toast, pill, state blocks, formatters, delegated actions. 32 `alert()` calls are replaced by toasts.
- **Placeholder numbers** removed: badges start as "–" and fill from live data. Radio years come from the data and start in 2018, not 2021.
- **Coordinator fixes:**
  - sidecar roots point at LIBRARY;
  - non-library tabs no longer request library lists (4 × 400 errors).

## New modules (modularity)
- **Server core:** `process/core/`, holding `caching`, `proc`, `paths`, `logging_setup`, `logtail`, `module_aliases`, `crawler_supervisor` and `yt_budget`.
- **Database:** `storage/db_schema.py` (setup DDL run once per process).
- **Shared helpers:** `process/dates.py`, `process/keys.py`.
- **Library:** `process/sidecars/sidecar_index.py`, `process/master_index.py`.
- **Blueprints:** `visualize/player/player_api.py`, `visualize/status_api.py`.
- **Frontend:** `visualize/static/js/core/poller.js`, `status-store.js`, `ui.js`, and `visualize/static/css/20-ui.css`.

## Still to do, in plan order
- **The running MusicBrainz crawler** still uses its old code. The column fix already works for it; the new error logging needs a crawler restart.
- **The cart** still polls about 14 times a minute on non-cart tabs, to feed the "stack of new records". That could come from `/api/status`.
- **Discoveries** still downloads the full 4.4 MB list once each time its tab opens. It should be paged on the server.
- **Phase 2 data model:** `song_key` on every table, the file table as the only source, the CSV as an export only.
- **Cover art:** `VACUUM FULL` and storing each image once by hash.
- **The MusicBrainz cache:** trim it from 146 MB to about 10 MB.
- **Cleanup of duplicate files**, after your approval.
- **Remaining `SORTED LIBRARY` references** (about 20, listed in `03-library.md`).
- **Old `sys.path` entries and root symlinks** to remove.
- **Phase 3 and 4:** split `app.py` into blueprints; shared components on every tab.
- **Phase 5:** Rust, starting with the `crate-indexer`.
