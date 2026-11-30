# 04 — Frontend network & rendering (F-04 … F-11, B-08 cover auto-start)

Agent 4. Goal: idle tab from ~96 MB/min and 246 requests/min to under 1 MB/min and under 20 requests/min, with no
live status lost.

## Numbers (headless Chrome, `prof.js` / `prof2.js`, home tab, fresh profile)

| | before | after, old server (legacy fallback) | after restart (`/api/status`) |
|---|---|---|---|
| requests / idle minute | 247 | 23 (then fallback rates trimmed: live 6 s, covers 15 s → ~19) | expected ~12–15 (one `/api/status` every 5–15 s, mostly 304) |
| requests / minute, page hidden | 247 | 0 | 0 (status poll pauses; only the localStorage save keeps running) |
| bytes / idle minute | 96.6 MB | 0.06 MB | expected < 0.1 MB |
| Task time / idle minute | 6.6 s | 0.16 s | — |
| DOM nodes (Chrome metric) after idle | 968k → 490k churn | 30k steady | — |
| rAF calls in 2 s after leaving Record Store | ~100 | 0 | 0 |

`/api/status` exists only after the coordinator restarts the server. Until then the page gets a 404 from it once
(one console "Failed to load resource" line) and switches to the old endpoints at gentler rates.

## Module boundaries

| Module | API | Owns |
|---|---|---|
| `visualize/static/js/core/poller.js` (new) | `App.poll.every(ms, fn, {name, tabs, whenHidden, maxMs, immediate})` returns `{stop, kick}`; `App.poll.stop/kick(name)`, `App.poll.tabChanged()`, `App.poll.list()` | Every periodic timer on the page. `setTimeout` after the promise settles. Pauses on `document.hidden` and when `currentTab` isn't in `tabs`. Doubles the delay up to `maxMs` while `fn` returns `'unchanged'`. |
| `visualize/static/js/core/status-store.js` (new) | `App.status.on(key, fn)`, `App.status.get(key)`, `App.status.refresh()`, `App.status.wantLogs(bool)`, `App.status.mode` | The one status feed: `GET /api/status` every 5 s, backing off to 15 s when nothing changes. Listeners fire only when their section changes, and not before DOMContentLoaded. Falls back to the old endpoints on 404. Also sets the `countQueue` and `countPlaylistSyncBadge` badges. |
| `visualize/status_api.py` (new blueprint) | `GET /api/status[?logs=1]` | Sections: `live`, `covers`, `augmenter`, `cart` (counts + `unstacked` + `updated_at`), `counts`, `summary`, `crates` (summary only), `discoveries` {total, last_id}, `queue`. Each section calls the existing endpoint's view function in a nested request context, so there is one implementation of every number. Each section has its own TTL (2–60 s); the whole answer is cached 2 s with an ETag (304) and `Cache-Control: no-cache`. Log tails are sent only with `?logs=1`. |
| `visualize/static/js/ui/table-sort.js` | `window.enhanceTables(root?)` only | Table sort/filter/resize. |

Panels register their own listener in their own file: crawler-and-summary.js → `live`, `summary`;
console-and-slideshow.js → `live`, `logs`; cover-worker.js → `covers`; augmenter.js → `augmenter`;
library-rows.js → `counts`; discoveries.js → `discoveries`; download-cart.js → `cart`. The old function names
(`pollCrawlerStatus`, `fetchSummary`, `pollCoverWorker`, `pollAugmenterStatus`, `loadLibraryCounts`, `pollLiveActivity`)
still work: each now does one fetch and refresh after a user action, with no timer.

## Changes

| Change | File:line | Finding |
|---|---|---|
| poller module | visualize/static/js/core/poller.js | F-05 |
| status store + badge listeners | visualize/static/js/core/status-store.js | F-04, F-06 |
| `/api/status` blueprint | visualize/status_api.py; registered at app.py (after `indie88_bp`, one block) | F-06 |
| poller.js + status-store.js script tags in `<head>`; Three.js / OrbitControls / record_store_3d.js tags removed from `<head>`, replaced by `window.RECORD_STORE_3D_SRC` | visualize/templates/index.html:5-6, ~33 | F-11 |
| Boot: removed `setInterval` 2 s (live_activity, covers) and 3 s (batch, crawler, discoveries, summary, queue, lyrics). Now App.poll tasks: slideshow 4 s; queue 3 s on `queue`; MB batch 3 s on `musicbrainz`; playlist batch 3 s on `playlists`; discoveries 30 s on `discoveries`; lyrics 15 s on `lyrics` (was 3 s with `limit=-1`) | visualize/static/js/core/state-and-boot.js:7-27 | F-04, F-05 |
| `window.currentTab` set at boot (pollers and the 3D loop read it) | visualize/static/js/core/state-and-boot.js:2 | — |
| switchTab: pauses the 3D store, `App.poll.tabChanged`, `enhanceTables()` after the section shows; Record Store lazy-loads its scripts in order (`loadRecordStore3d`); Discoveries opens with a full load | visualize/static/js/core/routing-and-tabs.js:184-187, 209, 243-264 | F-08, F-10, F-11 |
| 20 s `AbortSignal.timeout` on deduped `/api/` GETs that have no signal of their own (in-flight dedupe kept) | visualize/static/js/core/fetch-guard.js:5-11, 36-40 | F-08 |
| Crawler panel and KPI summary render from the status feed; `fetchSummary` no longer calls `loadLibraryCounts` | visualize/static/js/status/crawler-and-summary.js:1-12, 50-57 | F-06 |
| Live activity renders from the status feed; log tails requested only while the console is open; slideshow skips the DOM write when its HTML is unchanged | visualize/static/js/status/console-and-slideshow.js:8, 17-22, 165-177 | F-06, F-09 |
| Library counts: removed the 10 s interval and the duplicate 5 s discoveries interval; counts come from the status feed | visualize/static/js/library/library-rows.js:1-12 | F-04, F-05 |
| Cover worker: **removed the auto-`POST /api/covers/start` from the status poll**, so Stop now stops. `toggleCoverWorker` matched `'Running'` but the badge says `'Active'`; fixed | visualize/static/js/artwork/cover-worker.js:1-9, 58 | B-08 |
| Augmenter: removed the 5 s `setInterval` | visualize/static/js/vinyl/augmenter.js:4-14 | F-05 |
| Discoveries: off the global poll. The badge comes from the status feed. On the tab: full list once on open or when the search changes, then every 30 s `limit=200`, with only rows newer than the last id prepended. Nothing is redrawn when nothing is new. Sidecars and albums skip the rebuild when the payload is unchanged. Loaders return early while the section is hidden | visualize/static/js/discoveries/discoveries.js:15-30, 78-160 | F-04, F-09 |
| Download Cart: the 500-row list is fetched only on its tab, every 2 s and backing off to 30 s while unchanged (was every 2 s / 30 s on every tab), with no re-render when unchanged. Off the tab: badge and header from `cart` counts. Finished downloads are still stacked onto the player (fetches `status=done&limit=50` only when `unstacked` / `updated_at` changes, and only rows finished since page load). `⚠ DL error` flags come from `status=error&limit=500`, fetched only when the error count changes | visualize/static/js/enrichment/download-cart.js:18-95 | F-07, F-09 |
| table-sort: no `document.body` subtree observer. `enhanceTables(root)` only touches `table:not([data-cs-ready])`. One observer on `.main-content-viewport` reacts only when a `<table>` node is added (records targeting tbody/tr/td are skipped). A body observer with `childList` only covers modals. Widths cached in memory. Sort and filter values use `textContent` (no layout) | visualize/static/js/ui/table-sort.js:22-27, 75, 120-140, 214-250 | F-10 |
| artist-card: page observer exists only while an artist is highlighted | visualize/static/js/ui/artist-card.js:9-40 | F-10 |
| filter-drawer: 1.5 s badge recount moved onto App.poll (pauses when hidden) | visualize/static/js/ui/filter-drawer.js:103 | F-05 |
| resume-playback: 2 s localStorage save on App.poll (`whenHidden: true`) | visualize/static/js/player/resume-playback.js:51 | F-05 |
| 3D store: the loop stops itself off-tab, `pauseRecordStoreView()` cancels the frame, and `initRecordStoreView()` restarts it | visualize/static/js/record_store_3d.js:1198-1201, 1495-1507 | F-11 |
| (agent 5's files, one line each) the crates push poll and the playlist-collector poll reschedule only while their own tab shows; the crates badge comes from `crates` in the status feed | visualize/static/js/genres/show-chart-crates.js:49, visualize/static/js/playlists/youtube-playlists.js:457 | F-05 |

## Leftovers / notes

- **Restart needed** for `/api/status` (new blueprint + app.py registration). `visualize/templates/index.html` changed. Flask
  may cache templates, so a restart also picks that up.
- `/api/live_activity` and `/api/covers/status` still start processes inside a GET (crawler supervisor and cover
  auto-start, backend B-08). `/api/status` calls them, so that behaviour stays until the server side is
  fixed (agent 2). The browser no longer POSTs `/api/covers/start` on its own.
- `defer` was **not** added to the body scripts. They already sit at the end of `<body>`, and inline handlers or
  partial scripts call their globals synchronously, so `defer` would gain nothing and risks ordering bugs.
- Loaders owned by other agents (world charts, data model, playlogs, …) run only from switchTab or their own
  job pollers. They were not changed to return early when hidden.
- Discoveries still downloads the full 4.4 MB list once per tab open. Server-side paging/sorting (plan 1.1) is
  still to do.
- Job pollers that stop when their job ends (genre-crates, pristine, playlogs import, youtube batch, world charts,
  library-sync) were left on their own timers.
- `records/shelves.js:380` still has its own 15 s `setInterval`. It is visibility- and tab-guarded (not mine).
- `mb-tools.js` and `youtube-playlists.js` both defined `pollBatchStatus`; the youtube one is now
  `pollPlaylistBatchStatus` (agent 5), and the boot schedules each one on its own tab.
