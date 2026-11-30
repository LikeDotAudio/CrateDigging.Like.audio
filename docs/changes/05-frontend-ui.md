# 05: Frontend correctness and shared UI (agent 5)

Findings covered: F-01, F-02, F-03, D-15 (UI placeholders), U-02 (toast/alert/pill), start of U-01.
Backup of every file before these edits: `/tmp/claude-1000/-home-anthony-Music/f004d502-ce2b-4031-834f-00a17d142613/scratchpad/agent5-orig/` (js, templates, css). No backend edits.

## Module boundaries

| Module | Kind | Exports |
|---|---|---|
| `visualize/static/js/core/ui.js` (new) | IIFE | `App.ui = {toast, pill, stateBlock, fmtTime, fmtNum, fmtBytes, escapeHtml, onAction, callAttrs}`; compatibility globals `toast`, `showToast(m,t)`, `showShelfToast(m,t)`, `fmtTime`, `fmtNum`, `fmtBytes`, `callAttrs`. It installs one delegated document listener for `data-action="call"` / `"call-input"`. |
| `visualize/static/js/playlists/youtube-playlists.js` | now an IIFE | `window.App.playlists` and globals for: setPlaylistFilter, loadPlaylistsData, exportCustomPlaylist, downloadCustomPlaylist, downloadAllPlaylists, exportAllPlaylists, pollPlaylistBatchStatus, downloadPlaylist, downloadSingleTrackOneByOne, exportPlaylist, filterPlaylistTracks, refreshPlaylistTracks, togglePlaylistTracks. renderPlaylistsTable, the track renderers, startBatchPolling, pollPlaylistCollector, playlistTracksCache and batchPollTimer are now private. |
| `visualize/static/js/player/player-menu.js` | now an IIFE | openPlayerLyricsPrompter, openPlayerTrackMenu |

The shared state `playlistsCache` / `playlistFilterMode` is still a top-level `let` in `records/record-viewer-photo.js:283`. It should move into the playlists module later.

## Changes

| Change | File:line | Finding | Verification |
|---|---|---|---|
| One shuffle/repeat implementation. `syncPlayerModeButtons()` updates `#fPlayerShuffleBtn`, `#fPlayerRepeatBtn` and any `[data-player-mode=shuffle\|repeat]` (colour, 🔁/🔂 icon, aria-pressed, title). New `setShuffle(on)`. | player/decks-and-queue.js:443-471 | F-01 | Headless: isShuffle false→true→false, colour orange when on; repeatMode off→all→one(🔂)→off |
| Deleted the colour-only copies | player/player-menu.js (end) | F-01 | grep: one definition of each |
| `shuffleThumbsUpBin` uses `setShuffle(true)` instead of setting state and colour by hand | player/ratings-and-thumbs-up.js:134 | F-01 | node --check |
| YouTube `pollBatchStatus` renamed to `pollPlaylistBatchStatus` (callers at :19, :401-402). The MusicBrainz `pollBatchStatus` keeps its name for `core/state-and-boot.js` (agent 4 already polls both by name). | playlists/youtube-playlists.js:409 | F-02 | typeof pollBatchStatus / pollPlaylistBatchStatus both function |
| The duplicate id `batchProgressBar` (MusicBrainz and YouTube) became `plBatchProgressBar` in the YouTube banner | partials/sections/youtube-playlists.html:37, youtube-playlists.js:424 | F-02 | grep: one id each |
| Duplicate-name scan (top-level function/let/const/var and `window.x =` across all of visualize/static/js): `/tmp/claude-1000/-home-anthony-Music/f004d502-ce2b-4031-834f-00a17d142613/scratchpad/dups.js`. Before: pollBatchStatus, toggleRepeat, toggleShuffle. After: **none**. | — | F-02 | `node dups.js <root>` prints nothing |
| `window.showToast` is no longer assigned in shelf-jump.js:90 or waterfall.js:210. The `showShelfToast` implementation was removed. Both names now come from ui.js. | records/shelf-jump.js:75, player/waterfall.js:207 | F-02/U-02 | Toasts appear in `#uiToastStack` |
| 65 interpolated inline handlers converted to `${callAttrs('fn', [args], {stop,prevent,on})}`. The arguments go into `data-args` as escaped JSON and are dispatched by one delegated listener. Counts: record-viewer 8, shelves 9, playlogs 12, youtube-playlists 9, render-table 6, pristine 5, ratings 4, vinyl-exclusives 3, timeline 3, genre-crates 3, artwork 2, analytics 1. This includes the single-quoted `onclick='viewLyrics("${…}")'` and `inlineMBLookup` forms, which broke on `"`. | see files | F-03 | Headless: clicking the 🎙️ button for "Don't Dream It's Over" called breakoutTrackToLyrics("Don't Dream It's Over","Crowded House",…). Records, playlists, thumbs-up, vinyl, pristine and genre buttons all dispatch with the right args. |
| Bug fix: the library Play button built its URL inside the onclick from `t[...]`, and `t` doesn't exist when the click runs. The URL is now built in JS. | library/render-table.js:53,84 | F-03 | node --check |
| Handlers that sit under a row's inline onclick, or that take callbacks, use the `data-*` + `this.dataset` form: lyrics Popup button, CBC artist card, cover `onerror` fallback, pristine `window.open` (+noopener) | lyrics/lyrics-library.js:46, playlogs/playlogs.js:216,243, pristine/pristine.js:134 | F-03 | node --check, headless no pageerrors |
| Escaped innerHTML interpolations: era id and name, grading label/action/count, decade, pressing-delta label and count | timeline/timeline.js:78-79, analytics/analytics.js:179-211 | F-03 | node --check |
| `core/ui.js` (toast stack bottom-right above `--player-h`, aria-live; errors stay until clicked; max 5), pill vocabulary ok/running/idle/warn/error/off/local/drive/both (local/drive/both/off reuse status-hdd/gdrive/both/pill-off), fmtTime (h:mm:ss above 1 h), fmtNum ('–' for null), fmtBytes, stateBlock(empty/loading/error, msg, colspan), onAction(container, handlers, event) | core/ui.js, css/20-ui.css | U-02 | Headless: error toast still there after 4.2 s, info toast gone |
| Linked in index.html: `<script core/ui.js>` after poller/status-store (line 7) and `<link 20-ui.css>` (line 33) | visualize/templates/index.html | — | Page loads |
| 32 `alert()` replaced with `toast(…, {type})` (error/warn/ok/info). The confirm() dialogs are kept. | records/record-viewer-photo, ratings, artwork, youtube-playlists (8), csv-import, custom-fetch, genre-crates (4), pristine, queue-worker, playlogs (6), mb-tools (3) | U-02 | Headless: no dialogs |
| Time formatters now delegate to fmtTime: formatAudioTime, formatDurationMMSS, formatTimecode, the waterfall `fmt` | decks-and-queue.js:260, genre-crates.js:33, teleprompter.js:225, waterfall.js:75 | U-02 | node --check |
| The sidebar badges start at '–' and carry `data-badge` keys | partials/layout/sidebar.html | D-15 | Headless: every badge filled by the existing loaders after the tab tour |
| Removed the hidden legacy spans microTotalRecords/Vinyl/Local, sidebarArtworkStatus and sidebarCrawlerStatus (no JS refs). kpiGDrive/HDD/Both/Exact/Artists are kept, but empty (crawler-and-summary.js writes them). | sidebar.html:228-234 | D-15 | grep |
| 3D store stats start at '–' with data-badge keys (storeTotalRecords, storeTotalCrates, storePhysicalCount, storeDigitalCount). record_store_3d.js:1379 fills them. | partials/sections/record-store-3d.html:18-30 | D-15 | Headless: 463,551 / 16 / 952 / 70,643 |
| Vinyl Exclusives: the made-up fallbacks (803/952/149/602) were removed from both the template and the JS; it now uses fmtNum and also fills the sidebar badge | vinyl/vinyl-exclusives.js:19-26, partials/sections/vinyl-exclusives.html | D-15 | Badge shows 803 from the API |
| Radio Year filter is built from the data. `/api/cbc_playlogs/summary` has no years, so `populateCbcYearOptions()` asks for the oldest track once (`tracks?station=all&sort_by=date_asc&limit=1`, ~30 ms) and fills current year → earliest. **The data starts in 2018, not 2021.** | playlogs/playlogs.js:43, partials/sections/radio-playlogs.html:93 | D-15 | Headless: all,2026…2018 |
| The playlogs badge wrote to `countCbcPlaylogsBadge`, an id that doesn't exist. It now also writes countPlaylogsBadge and countCbcDiggingBadge. | playlogs/playlogs.js:~68 | D-15 | Badges 382k |

## data-badge keys (for agent 4's /api/status)
storeCrates, records, pristine, vinylExclusives, thumbsUp, cbcDigging, playlists, genrePlaylists, playlistSync, charts, playlogs, artwork, lyrics, found, cart, mb; plus storeTotalRecords, storeTotalCrates, storePhysicalCount, storeDigitalCount (3D store). Elements: `document.querySelectorAll('[data-badge="key"]')`.

## Verification
- `node --check` passes on every file in visualize/static/js.
- Headless Chrome (`/tmp/claude-1000/-home-anthony-Music/f004d502-ce2b-4031-834f-00a17d142613/scratchpad/agent5-test.js`, `agent5-test2.js`): a tour of 23 tabs via switchTab(id,null,false) gave **0 pageerrors** and no dialogs. The only HTTP errors were 404 `/api/status` (agent 4's backend isn't live yet) and the existing `/api/cover/<uuid>` 404s.

## Leftovers
- Agent-4 files not touched: `discoveries.js:49,157,161,165` (single-quoted `onclick='openSidecarModal("${escapeHtml(..)}")'`, breaks on `"`), `discoveries.js:231` alert, `augmenter.js:55` alert, `record_store_3d.js:1297,1302` alerts, `console-and-slideshow.js:130` and `data-model.js:69` (static ids only, safe).
- `onclick='fn(${JSON.stringify(item).replace(/'/g,"&#39;")})'` in artwork-browser.js, lyrics-library.js and render-table.js (openModal) still works with apostrophes. It should still move to data-action with a cached row lookup.
- `pill()` and `stateBlock()` are available, but the 9 existing pill systems and the empty-row markup haven't been migrated yet (Phase 4 / U-01). `#shelfToast` CSS in 15-pristine.css is now unused.
- `analytics.html:12` and other narrative text still have typed-in numbers (952 records, 66,129 works).
- `render-table.js` looks mostly dead: the library tabs render through library-rows.js (LIB_TABS).
