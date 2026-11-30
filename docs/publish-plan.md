# Publishing CrateDigging.Like.audio → **library.like.audio**

**Site:** https://library.like.audio · **Goal:** put the app and its database online, so every song in it links to **its local file** and **its Google Drive copy**.
**Written:** 29 Nov 2026. It's based on measurements of the live system, which are in section 1.

---

## Where this stands (29 Nov 2026)

| | |
|---|---|
| Host | cPanel shared hosting, server `diggory.varialhosting.com` (like.audio and library.like.audio point to it) |
| Upload | **FTPS works:** Pure-FTPd with TLS, the certificate is valid for `*.varialhosting.com`, and the data channel is encrypted. The FTPS account's top folder **is the web root of library.like.audio**, so everything uploaded is public unless the folder is locked. |
| Locking folders | `.htaccess` is honoured (tested: a locked folder answers 403) |
| PHP | 8.4; **`pgsql` / `pdo_pgsql` are not switched on yet**; upload limit 32 MB, run limit 30 s |
| PostgreSQL | available in cPanel, **reachable only from the host** (port 5432 is closed to the outside); no SSH |
| Deploy | ✅ `export_sync/publish/deploy.py` builds (`export_sync/publish/build_snapshot.py`) and uploads `export_sync/publish/out/` over FTPS, changed files only, and refuses secrets and **any audio**. Login in `~/.config/cratedigging/publish.env` (mode 600), template in `export_sync/publish/publish.env.example`. |
| **Database (published)** | ✅ **https://library.like.audio/data/library.db** (⬇ Database in the menu): SQLite, 37 MB. Tables: `songs` (93,566, with `local_path`, `drive_id` and `drive_url` for 45,160), `albums`, `artists`, `shelves`, `records` (952), `charts` (141), `chart_entries` (13,242), `awards` (3,321), and `songs_fts` (full-text search). Built by `export_sync/publish/build_db.py` on every deploy. |
| **Database (hosted)** | ✅ **MariaDB 10.11** on the host (cPanel's MySQL): database `tandapho_MusicLibrary`, user `tandapho_LibraryMusic` with ALL PRIVILEGES; the login is in `publish.env`. Loaded 29 Nov 2026 with the same tables as `library.db`: songs 93,818 (45,160 with `drive_url`), albums 29,042, artists 17,412, shelves 16, records 952, charts 141, chart_entries 13,242, awards 3,321, plus a FULLTEXT index on songs. Built by `export_sync/publish/build_db.py` (`export_sync/publish/db/library-my-*.sql.gz`, 8 chunks of about 0.5 MB, each loads within the host's 30 s limit). Loaded by the one-time importer (`export_sync/publish/importer/run.php`, in a locked `/_import/`, which deletes itself). The host's PHP has `pdo_mysql`. |
| **Database (PostgreSQL, ready)** | ✅ the same tables as PostgreSQL SQL, `export_sync/publish/db/library-pg-001…002.sql.gz` (4.8 MB). Tested by loading it into a temporary local schema: every row count matched, then the schema was removed. The importer `export_sync/publish/importer/run.php` plus `.htaccess` is ready for the hosted database. **Waiting on your cPanel steps 1–3 (§8).** After that, one run of the importer loads it. |
| **Live now** | ✅ **https://library.like.audio**: Library (93,551 songs, songs or albums), Record Shelves (952 records on 16 shelves, with a shelf photo each), World Charts (141 current charts), Charts Venn, Awards (3,321 wins, years and decades), Awards Venn. Every song has a **☁ Google Drive link** (45,160 by Drive file id), a **🏠 Open in my app** link (`localhost:33333/#/play?path=…`) and **📋 copy local path**. 📀 1,801 songs are tagged as being on vinyl. Song, artist and album cards are filled live in the visitor's browser: covers (iTunes), lyrics (LRCLIB), facts (MusicBrainz), artist photo and summary (Wikipedia). Nothing audio and no lyrics are stored on the site. Data about 15.6 MB, sent compressed as about 3.3 MB, cached by the browser. Search engines are asked not to index it. |
| Security | The FTP password was typed into this chat. **Change it in cPanel → FTP Accounts once everything works**, then update `publish.env`. |

---

**Links that must keep working** (they're shared): `https://library.like.audio/#chartsvenn`, `#awardsvenn`, and the other menu links (`#library`, `#albums`, `#records`, `#charts`, `#awards`). When the site moves to the full app in read-only mode, those addresses keep opening the same views (a small redirect from the old addresses to the app's tabs).

---

## 0. The one decision that shapes everything

**An FTP server can only store files and serve them as they are.** It can't run programs, and this app needs to run several:

| What the app is | What it needs | Works on FTP-only hosting? |
|---|---|---|
| A Flask (Python) server on `localhost:33333` | Python 3.12 running all the time | ❌ |
| A PostgreSQL database `cratedigging` (1.1 GB) plus 12 SQLite databases (380 MB) | a database server | ❌ (SQLite *files* can be served, see below) |
| Background workers: MusicBrainz crawler, cover crawler, Download Cart, Drive sort, playlist submit, likes | long-running processes, `yt-dlp`, `rclone`, `ffmpeg`, your YouTube cookies and your Drive login | ❌, and they shouldn't leave home anyway (section 5) |
| The pages (HTML, CSS, JavaScript) | a web server that hands out files | ✅ |

So the plan is a **split**, which is also the safest set-up:

- **Home (this computer) keeps doing all the work:** crawling, downloading, sorting, submitting and liking, exactly as now.
- **The FTP site gets a read-only published copy:** pages plus a database snapshot that updates by itself. It has every song, album, artist, chart, award, crate and Discogs playlist, with links to the local file and the Drive file, and nothing that can change anything.

If you'd rather run the **whole live app** remotely, that needs a host with a shell (a small VPS), not FTP. Option B in section 7 covers that.

---

## 1. What there is to publish (measured today)

| Item | Size or count |
|---|---|
| Library songs | 93,519: 50,724 with a Drive copy, 30,473 with a local file |
| PostgreSQL `cratedigging` | 1.1 GB: `cover_artwork` 526 MB (images), `cbc_playlogs` 367 MB (382k radio plays), `pristine_catalog` 94 MB, `local_files` 51 MB, and backup tables (`*_case_backup`, `bak_playlog_flags_…`) about 70 MB |
| SQLite | `musicbrainz_cache.db` 260 MB, `charts.db` 62 MB, `library_sync.db` 39 MB, `download_cart.db` 8 MB, and `discogs`, `awards`, `crates`, `cover_artwork`, `itunes_art_cache`, `song_cues`, `likes`: about 7 MB together |
| Code and pages | `static` 1.1 MB, `templates` 0.4 MB, `functions` 2.6 MB |
| Music files (local) | about 175 GB: LIBRARY 63 GB, iTunes and WAV files 111 GB, CBC Playlogs 2 GB |
| Drive file IDs | available from `rclone` for every file, e.g. `LIBRARY/Coldplay/X&Y/10 The Hardest Part.m4a` → `0B0yR0b5T78SKX1BEb2ZINmZ5N2M` |

---

## 2. How the links will work

### Google Drive link (works anywhere)
Every song with a Drive copy gets `https://drive.google.com/file/d/<DRIVE_ID>/view`.

- **Getting the IDs:** the IDs come from the Drive listing the sort already makes. It has to be changed to keep `rclone lsjson`'s `ID` field, which is currently thrown away. That's one change in `library_sync.drive_listing()`.
- **No sharing change:** the link opens for you, and for anyone you've shared the folder with. **No sharing settings are changed**, so files stay private unless you share them on purpose.
- **IDs stay valid:** they survive renames and moves, so a link stays good after the Drive sort moves a file.

### Local file link (works on this computer only)
- **The problem:** web pages served from the internet aren't allowed to open `file:///…` links. That's a browser security rule.
- **On the published site,** each song therefore gets:
  1. **"Open in my app"**: `http://localhost:33333/#/track/<id>`. When you're at your own computer with the app running, it opens the song card and plays the local file.
  2. **"Copy path"**: copies `/home/anthony/Music/LIBRARY/Artist/Album/07 Title.mp3` to the clipboard.
- **On any other device** these links simply aren't offered (the page checks whether `localhost:33333` answers).

### No audio files on the FTP server
- **Copyright:** the 175 GB of music is copyrighted, so putting it on a public web server is distribution.
- **Plays go through Drive:** play buttons on the published site use the Drive link, which only you or people you share with can open.
- **Covers are fine** as small thumbnails, which is normal practice for a catalogue.

---

## 3. What goes into the published snapshot

One **SQLite file** (`crate.db`) with full-text search, built at home from PostgreSQL and the SQLite databases:

| Published table | From | Notes |
|---|---|---|
| `songs` | library index (`library_view.get_tracks`) | id, artist, title, album, year, genre, category, format, size, duration, **`local_path`**, **`drive_id`**, **`drive_url`**, MBID, cover hash, play count, 👍, awards |
| `albums`, `artists` | grouped from `songs`, plus MusicBrainz | counts, years, cover |
| `musicbrainz` | `musicbrainz_cache.db` (`mb_song_analysis` + trimmed `recording_cache`) | canonical names, release dates, genres, ISRCs, release list; raw API JSON dropped, about 260 MB down to about 30 MB |
| `charts`, `chart_entries` | `charts.db` | as is, about 60 MB, or the last 2 years plus all #1s, about 15 MB |
| `awards` | `awards.db` | as is |
| `crates`, `crate_tracks` | `crates.db` and `CRATES/*.json` | with their YouTube playlist links |
| `discogs` | `discogs.db` (releases, compilation appearances) | trimmed JSON |
| `radio_plays` | `cbc_playlogs` / `indie88_playlogs` | **summarised per song** (count, first and last play, shows), about 382k rows down to about 40k |
| `cues` | `song_cues.db` | in and out points |
| `songs_fts` | FTS5 index on artist, title, album | instant search |

Covers become separate small files: `covers/<hash>.webp`, 300 px.
- **Deduplicated by image hash:** the 526 MB of stored images shrink to about 60–100 MB.
- **Uploaded once:** a cover only goes up when its hash is new.

**Left out on purpose:**
- **Lyrics text:** copyrighted. Offering "has lyrics ✓" is fine.
- **Never published:** play history timestamps, the Download Cart, the work queues, YouTube cookies, Drive tokens, the database password, and the backup tables.

Expected size: **`crate.db` about 120–180 MB plus covers about 80 MB.**

### How the browser reads a 150 MB database
- **Small requests, not the whole file:** with **`sql.js-httpvfs`** (SQLite compiled for the browser), a search or a page fetches only the database pages it needs, using HTTP "range" requests. A typical lookup downloads tens of KB, not 150 MB.
- **No server program needed:** any normal static web server supports range requests.
- **Pre-built lists:** first-screen lists (New Captures, top charts, awards) are also exported as small JSON files, so they appear instantly.

---

## 4. The published site

The read-only version reuses the current front end. The same `visualize/static/js` modules, Jinja templates rendered once to plain HTML, and the same CSS mean it looks the same.

| Tab | Published? | Notes |
|---|---|---|
| All Songs, Albums, Artists, New Captures | ✅ | search, filters, sorting from `crate.db` |
| Song card | ✅ | waveform from pre-made peaks (optional, section 6), cues, MusicBrainz, awards, Drive and local links; no lyrics text |
| World Charts, Venn | ✅ | from the snapshot |
| Awards, Venn | ✅ | |
| Discogs playlists, crates, YouTube Playlist Sync status | ✅ | read-only, with YouTube links |
| Radio Playlogs | ✅ summarised | |
| Download Cart, Library Sync, crawlers, Sync all, Thumbs Up writing, cue editing | ❌ | these change things, so they stay home |

The data layer is the only part that changes. One module, `visualize/static/js/core/data-source.js`, answers today's `/api/...` calls. At home it fetches from Flask; on the published site it reads from `crate.db` through `sql.js-httpvfs`. All the other modules stay as they are.

---

## 5. Security checklist (before anything is uploaded)

1. **Use SFTP or FTPS, never plain FTP.** Plain FTP sends the password and files unencrypted. If the host only offers plain FTP, change hosts.
2. **Never upload:** `config.py`, `.env`, `~/.config/cratedigging/yt_cookies.txt`, `~/.config/rclone/rclone.conf`, the `data/databases/*.db` source files, `web_app.log`, `logs/`, or `*.bak*`. The publisher builds a clean folder and uploads **only that folder**.
3. **Password-protect the site** if it's only for you: `.htaccess` plus `.htpasswd` (Apache hosts), or the host's "protect directory" option. Otherwise anyone who finds the address can read your whole collection.
4. **Remove server details from the snapshot:** local paths are fine to show to you, but if the site is public, replace `/home/anthony/…` with a path relative to the library (`LIBRARY/Artist/Album/…`).
5. **Drive stays private:** no `rclone link`, which creates public share links. Use only the plain file links described in section 2.

---

## 6. The plan, step by step

Each phase can be undone and is checked before the next one starts.

### Phase 1: Collect Drive file IDs (about 1 day)
1. `library_sync.drive_listing()` keeps `ID` next to path and size.
2. New table `drive_ids(path PRIMARY KEY, drive_id, size, seen_at)`, refreshed with each listing.
3. The Drive sort updates the path when it moves a file. The ID doesn't change.

**Check:** 50,724 Drive songs, at least 99% with an ID; 20 random links open the right file.

### Phase 2: The exporter `export_sync/publish/build_snapshot.py` (about 2–3 days)
1. Builds `out/crate.db` (section 3) from PostgreSQL and the SQLite databases, adds the FTS5 index, `VACUUM`, page size 4096 (best for range reads).
2. Writes covers to `out/covers/<sha1>.webp` (300 px) and skips hashes already exported.
3. Writes small JSON files for the start screens (`out/data/recent.json`, `charts-top.json`, `awards-top.json`).
4. Writes `out/manifest.json`: build time, row counts, file hashes.
5. Privacy filter: drops lyrics text, history, cart and secrets, and optionally makes paths relative.

**Check:** row counts match the live app. Searching "Neil Young" in `crate.db` gives the same results as the app.

### Phase 3: The static front end (about 3–4 days)
1. `visualize/static/js/core/data-source.js`: one place that answers the `/api/…` calls, either live (Flask) or published (`sql.js-httpvfs` on `crate.db`).
2. Make every module go through it. They already call `/api/...` in a few places, so this is a mechanical change.
3. `export_sync/publish/render_pages.py` renders `index.html` once from the Jinja templates, with write buttons hidden (`data-live-only`).
4. Links: a Drive button on every song; "Open in my app" and "Copy path" when `localhost:33333` answers.

**Check:** open `out/index.html` from a local static server (`python3 -m http.server`). Every published tab works with Flask switched off.

### Phase 4: Upload (about 1 day)
1. `export_sync/publish/upload.sh` uses `lftp mirror --reverse --only-newer --parallel=4` over **SFTP/FTPS**. Changed files only, so a normal update sends `crate.db` plus a few new covers.
2. The database is uploaded under a temporary name, then renamed, so visitors never see a half-uploaded file:
   - upload `crate-<build>.db`;
   - upload `manifest.json` pointing at it;
   - delete the previous `crate-*.db`.
3. The FTP login lives in `~/.config/cratedigging/publish.env`, outside the code folder, with permissions 600.

**Check:** the site works from a phone on mobile data. The Drive buttons open the files once you're signed in to Google.

### Phase 5: Keep it current (about half a day)
1. **⟳ Sync all** gets a last step, "Publish". There's also a "🌐 Publish now" button and a nightly run at 04:00. Both run only when something changed since the last publish.
2. A status line in the app: "Published 04:00 · 93,519 songs · 152 MB".

**Check:** add a song at home, publish, and see it on the site within a minute.

### Phase 6 (optional): Waveforms for the published song card
The song-card waveforms come from `visualize/player/waveform.py`. Pre-compute peaks for songs you choose (thumbs-up songs, crates) and upload them as `peaks/<song>.json`, about 15 KB each. For all 80k songs that's about 1.2 GB, which isn't worth it; on demand is better.

**Total: about 1.5–2 weeks of work.** Home keeps running unchanged the whole time.

---

## 7. If you want the whole live app online instead (Option B)

This needs a VPS with SSH, for example 2 vCPU and 4 GB RAM. An FTP-only plan won't do.

| Step | What |
|---|---|
| Server | Ubuntu 24.04; Python 3.12, PostgreSQL 16, nginx (HTTPS with Let's Encrypt), `ffmpeg`, `rclone` |
| Code | `git` deploy of the app folder; `gunicorn` with 4 threads in place of the Werkzeug dev server; a systemd service |
| Database | `pg_dump -Fc cratedigging` at home, then `pg_restore` there; copy the SQLite files as they are (`sqlite3 .backup`) |
| Files | Drive stays the source; the server reads it with `rclone` (Drive IDs from Phase 1). Local files only exist at home, so links to them are "Open at home". |
| Login | nginx basic auth or OAuth in front of everything: the live app can delete and move files |
| What stays home | `yt-dlp` with your cookies, downloads and likes. YouTube sees a data-centre address and will block or rate-limit it, and your cookies shouldn't sit on a rented server. |

Option B costs about $10–20 a month, takes 1–2 weeks, and has to be looked after (updates, backups, security). **Option A (sections 2–6) is recommended:** it's cheaper, safer, and runs on any FTP host.

---

## 8. The hosted database (cPanel MariaDB): what was done, and what's open

**Done (29 Nov 2026):**
1. **Database and user (you):** in the cPanel Database Wizard you created `tandapho_MusicLibrary` and `tandapho_LibraryMusic` with ALL PRIVILEGES. It's MariaDB 10.11 (cPanel's MySQL), and the host's PHP has `pdo_mysql`, so the PostgreSQL steps aren't needed.
2. **Building the data (me):** `export_sync/publish/build_db.py` turns the published data into MySQL SQL, `export_sync/publish/db/library-my-*.sql.gz`: 8 chunks of about 0.5 MB, so each one loads within the host's 30 s limit.
3. **Loading it:** `export_sync/publish/db_sync.py` uploads the chunks plus the one-time importer (`export_sync/publish/importer/run.php`) into a locked `/_import/` folder, calls it over HTTPS until it's done, and the importer deletes the chunks, the token, the login copy and itself. **It runs on every publish** (`deploy.py`, and the daily or weekly auto-update in `export_sync/publish_scheduler.py`), so the hosted database always matches the site.
4. **Checked:** every table matches this computer: songs 93,818 (45,160 with `drive_url`), albums 29,042, artists 17,412, shelves 16, records 952, charts 141, chart_entries 13,242, awards 3,321; FULLTEXT search works.

**Open:**
1. **This computer can't reach the hosted database yet.** You added 24.52.254.115 under Remote MySQL, but **port 3306 is still closed at the host's firewall**: cPanel's port 2083 answers, 3306 doesn't. Ask Varial Hosting support to allow inbound MySQL (3306) from 24.52.254.115 for `tandapho_MusicLibrary`. The driver (`pymysql`) is already installed here.
2. **"No local database" — decided 29 Nov 2026: shared copy first.** Moving *all* local work to the hosted database means every query crosses the internet (50–100 ms instead of under 1 ms). It also means rewriting the PostgreSQL-only queries for MariaDB, putting 1.1 GB plus 380 MB onto a shared host with quotas, and the app stopping when the internet or the host is down.
   - **Recommended:** the hosted database becomes **the one shared copy** of what's shared or published (library, charts, awards, records, crates, cues, 👍). It's read by both library.like.audio and the local app, and changes go up immediately. The crawler and sync working tables stay local as a temporary workspace, rebuildable at any time.
   - **The move happens one area at a time,** starting with **World Charts** (your request), once port 3306 is open.

### phpMyAdmin (cPanel → Databases → phpMyAdmin)
Use it to look at the tables (`tandapho_MusicLibrary`). Don't edit the published tables by hand: each publish reloads them.

---

## 9. What I need from you before Phase 4

1. ~~Host details~~ ✅ done (FTPS to `diggory.varialhosting.com`, web root `/`).
2. **Who can see the site:** just you (password-protected), or public (relative paths, no local paths shown)?
3. **Charts:** all charts (about 60 MB) or the last 2 years plus all #1s (about 15 MB)?
4. **Covers:** all, or only songs you have?

5. ~~Hosted database~~ ✅ done (MariaDB `tandapho_MusicLibrary`). Still open: port 3306 for this computer, and the local-database decision (section 8).

Phases 1–3 need none of this and can start now.
