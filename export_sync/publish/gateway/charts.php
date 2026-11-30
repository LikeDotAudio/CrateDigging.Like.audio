<?php
// Read-only gateway to the hosted database for the CrateDigging app at home (the host blocks MySQL port 3306 from
// outside). Fixed questions only, token in the X-Crate-Token header, HTTPS. Installed by export_sync/publish/db_sync.py.
declare(strict_types=1);
header('Content-Type: application/json; charset=utf-8');
if (!in_array((string)($_GET['action'] ?? ''), ['list', 'entries', 'awards', 'radio_shows', 'radio_days', 'radio_day', 'playlists', 'playlist'], true)) header('Cache-Control: no-store');
$cfg = require __DIR__ . '/config.php';                     // ['db' => …, 'user' => …, 'pass' => …, 'token' => …]
// list / entries are the public charts (the site shows them to visitors); everything else needs the app's token
$public = in_array((string)($_GET['action'] ?? ''), ['list', 'entries', 'awards', 'radio_shows', 'radio_days', 'radio_day', 'playlists', 'playlist'], true);
if ($public) { header('Cache-Control: public, max-age=300'); header_remove('Pragma'); }
elseif (!hash_equals($cfg['token'], (string)($_SERVER['HTTP_X_CRATE_TOKEN'] ?? ''))) { http_response_code(403); exit('{"error":"forbidden"}'); }
try {
    $a0 = (string)($_GET['action'] ?? '');
    if ($a0 === 'refresh' || $a0 === 'status') { $pdo = null; } else
    $pdo = new PDO('mysql:host=localhost;dbname=' . $cfg['db'] . ';charset=utf8mb4', $cfg['user'], $cfg['pass'],
                   [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC]);
    $a = (string)($_GET['action'] ?? '');
    if ($a === 'list') {
        $rows = $pdo->query('SELECT id AS chart_id, source, region_code, region, continent, name, chart_date, fetched_at, entry_count FROM charts ORDER BY continent, region, source, name')->fetchAll();
        echo json_encode(['charts' => $rows, 'built' => $pdo->query("SELECT value FROM about WHERE `key` = 'built'")->fetchColumn()]);
    } elseif ($a === 'entries') {
        $id = (string)($_GET['id'] ?? '');
        $st = $pdo->prepare('SELECT * FROM charts WHERE id = ?'); $st->execute([$id]); $ch = $st->fetch() ?: null;
        $st = $pdo->prepare('SELECT `rank`, title, artist, album, url, artwork, extra, in_library, local_path, drive_id FROM chart_entries WHERE chart_id = ? ORDER BY `rank`'); $st->execute([$id]);
        echo json_encode(['chart' => $ch, 'entries' => $st->fetchAll()]);
    } elseif ($a === 'awards') {                          // public: the award winners (refreshed weekly by the host cron)
        $rows = $pdo->query("SELECT award, category, year, kind, title, artist, local_path, drive_id, in_library, COALESCE(result, 'won') FROM awards ORDER BY year DESC, award, category")->fetchAll(PDO::FETCH_NUM);
        echo json_encode(['wins' => $rows]);
    } elseif ($a === 'radio_shows') {                     // public: radio playlists (the host cron adds new plays twice a day)
        $rows = $pdo->query('SELECT show_name, MIN(station) AS station, COUNT(*) AS plays, MIN(play_date) AS first, MAX(play_date) AS last FROM radio_plays GROUP BY show_name ORDER BY plays DESC')->fetchAll();
        $chk = $pdo->query("SELECT value FROM about WHERE `key` = 'radio_checked'")->fetchColumn();
        echo json_encode(['shows' => $rows, 'checked' => $chk ? (float)$chk : null]);
    } elseif ($a === 'radio_days') {
        $st = $pdo->prepare('SELECT play_date, COUNT(*) AS plays, SUM(in_library) AS have FROM radio_plays WHERE show_name = ? GROUP BY play_date ORDER BY play_date DESC LIMIT 3000');
        $st->execute([(string)($_GET['show'] ?? '')]);
        echo json_encode(['days' => $st->fetchAll()]);
    } elseif ($a === 'radio_day') {
        $st = $pdo->prepare('SELECT hour_played, title, artist, album, is_cancon, in_library, local_path, drive_id FROM radio_plays WHERE show_name = ? AND play_date = ? ORDER BY broadcast_epoch IS NULL, broadcast_epoch, hour_played');
        $st->execute([(string)($_GET['show'] ?? ''), (string)($_GET['day'] ?? '')]);
        echo json_encode(['plays' => $st->fetchAll(PDO::FETCH_NUM)]);
    } elseif ($a === 'playlists') {                       // public: YouTube playlists, crates and Liked Music (synced from home)
        echo json_encode(['playlists' => $pdo->query('SELECT id, kind, title, url, privacy, tracks, updated FROM playlists ORDER BY kind, title')->fetchAll()]);
    } elseif ($a === 'playlist') {
        $st = $pdo->prepare('SELECT position, video_id, title, artist, in_library, local_path, drive_id FROM playlist_tracks WHERE playlist_id = ? ORDER BY position');
        $st->execute([(string)($_GET['id'] ?? '')]);
        echo json_encode(['tracks' => $st->fetchAll(PDO::FETCH_NUM)]);
    } elseif ($a === 'radio_since') {                     // token only: the plays the host cron added after a point (home pulls them)
        $t = (float)($_GET['t'] ?? 0); $k = (string)($_GET['k'] ?? '');
        try {                                             // no `added` column yet (fresh reload): nothing new to hand over
            $st = $pdo->prepare('SELECT play_key, station, show_name, play_date, hour_played, title, artist, album, is_cancon, broadcast_epoch, added
                                 FROM radio_plays WHERE added > ? OR (added = ? AND play_key > ?) ORDER BY added, play_key LIMIT 4000');
            $st->execute([$t, $t, $k]);
            echo json_encode(['plays' => $st->fetchAll(PDO::FETCH_NUM)]);
        } catch (PDOException $e) { echo json_encode(['plays' => []]); }
    } elseif ($a === 'mb_put') {                          // token only: MusicBrainz song + artist entries from home's crawler
        $pdo->exec("CREATE TABLE IF NOT EXISTS mb_songs (song_key VARCHAR(191) PRIMARY KEY, raw_artist TEXT, raw_title TEXT, raw_album TEXT,
                    artist TEXT, title TEXT, album TEXT, first_release VARCHAR(16), release_date VARCHAR(16), recording_mbid CHAR(36),
                    release_mbid CHAR(36), artist_mbid CHAR(36), genres TEXT, found TINYINT NOT NULL DEFAULT 0, analyzed_at VARCHAR(32),
                    KEY mbs_artist (artist_mbid), KEY mbs_rec (recording_mbid)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
        $pdo->exec("CREATE TABLE IF NOT EXISTS mb_artists (artist_key VARCHAR(191) PRIMARY KEY, raw_name TEXT, name TEXT, sort_name TEXT,
                    mbid CHAR(36), country VARCHAR(8), area TEXT, type VARCHAR(32), gender VARCHAR(16), begin_date VARCHAR(16),
                    end_date VARCHAR(16), ended TINYINT, disambiguation TEXT, genres TEXT, found TINYINT NOT NULL DEFAULT 0,
                    looked_at VARCHAR(32), KEY mba_mbid (mbid)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
        $in = json_decode((string)file_get_contents('php://input'), true) ?: [];
        $sc = ['song_key', 'raw_artist', 'raw_title', 'raw_album', 'artist', 'title', 'album', 'first_release', 'release_date', 'recording_mbid',
               'release_mbid', 'artist_mbid', 'genres', 'found', 'analyzed_at'];
        $ac = ['artist_key', 'raw_name', 'name', 'sort_name', 'mbid', 'country', 'area', 'type', 'gender', 'begin_date', 'end_date', 'ended',
               'disambiguation', 'genres', 'found', 'looked_at'];
        $put = function (string $table, array $cols, array $rows) use ($pdo): int {
            if (!$rows) return 0;
            $upd = implode(', ', array_map(fn($c) => "`$c` = VALUES(`$c`)", array_slice($cols, 1)));
            $st = $pdo->prepare("INSERT INTO `$table` (`" . implode('`, `', $cols) . "`) VALUES (" . implode(',', array_fill(0, count($cols), '?')) . ") ON DUPLICATE KEY UPDATE $upd");
            $n = 0;
            foreach ($rows as $r) {
                $v = []; foreach ($cols as $c) { $x = $r[$c] ?? null; $v[] = is_array($x) ? json_encode($x, JSON_UNESCAPED_UNICODE) : $x; }
                if ((string)$v[0] === '') continue;
                $st->execute($v); $n++;
            }
            return $n;
        };
        $pdo->beginTransaction();
        $ns = $put('mb_songs', $sc, $in['songs'] ?? []);
        $na = $put('mb_artists', $ac, $in['artists'] ?? []);
        $pdo->commit();
        echo json_encode(['songs' => $ns, 'artists' => $na]);
    } elseif ($a === 'mb_keys') {                         // token only: which songs / artists the site already has (paged by key)
        $t = ($_GET['kind'] ?? '') === 'artists' ? ['mb_artists', 'artist_key'] : ['mb_songs', 'song_key'];
        try {
            $st = $pdo->prepare("SELECT `{$t[1]}` FROM `{$t[0]}` WHERE `{$t[1]}` > ? ORDER BY `{$t[1]}` LIMIT 20000");
            $st->execute([(string)($_GET['after'] ?? '')]);
            echo json_encode(['keys' => $st->fetchAll(PDO::FETCH_COLUMN)]);
        } catch (PDOException $e) { echo json_encode(['keys' => []]); }
    } elseif ($a === 'listen') {                          // ▶ plays / ⏭ skips from home, as they happen (token only)
        $pdo->exec("CREATE TABLE IF NOT EXISTS listen_events (home_id VARCHAR(40) PRIMARY KEY, kind VARCHAR(8) NOT NULL, artist TEXT, title TEXT,
                    at VARCHAR(40), position DOUBLE NULL, duration DOUBLE NULL, KEY le_kind (kind)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
        $pdo->exec("CREATE TABLE IF NOT EXISTS listen_counts (song_key VARCHAR(191) PRIMARY KEY, artist TEXT, title TEXT, plays INT NOT NULL DEFAULT 0,
                    skips INT NOT NULL DEFAULT 0, last_played VARCHAR(40) NULL, last_skipped VARCHAR(40) NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
        $in = json_decode((string)file_get_contents('php://input'), true) ?: [];
        $ins = $pdo->prepare('INSERT IGNORE INTO listen_events (home_id, kind, artist, title, at, position, duration) VALUES (?,?,?,?,?,?,?)');
        $cnt = $pdo->prepare('INSERT INTO listen_counts (song_key, artist, title, plays, skips, last_played, last_skipped) VALUES (?,?,?,?,?,?,?)
                              ON DUPLICATE KEY UPDATE plays = plays + VALUES(plays), skips = skips + VALUES(skips),
                              last_played = COALESCE(VALUES(last_played), last_played), last_skipped = COALESCE(VALUES(last_skipped), last_skipped)');
        $stored = 0;
        foreach (($in['events'] ?? []) as $e) {
            $kind = ($e['kind'] ?? '') === 'skip' ? 'skip' : 'play';
            $id = (string)($e['home_id'] ?? ''); if ($id === '') continue;
            $ins->execute([$id, $kind, $e['artist'] ?? '', $e['title'] ?? '', $e['at'] ?? null, $e['position'] ?? null, $e['duration'] ?? null]);
            if ($ins->rowCount() === 0) continue;               // already stored: counted once
            $k = mb_substr(mb_strtolower(trim((string)($e['artist'] ?? ''))) . '|' . mb_strtolower(trim((string)($e['title'] ?? ''))), 0, 191);
            $cnt->execute([$k, $e['artist'] ?? '', $e['title'] ?? '', $kind === 'play' ? 1 : 0, $kind === 'skip' ? 1 : 0,
                           $kind === 'play' ? ($e['at'] ?? null) : null, $kind === 'skip' ? ($e['at'] ?? null) : null]);
            $stored++;
        }
        echo json_encode(['stored' => $stored]);
    } elseif ($a === 'listen_forget') {                   // remove one song's plays / skips (token only — e.g. test plays)
        $in = json_decode((string)file_get_contents('php://input'), true) ?: [];
        $artist = (string)($in['artist'] ?? ''); $title = (string)($in['title'] ?? '');
        $d1 = $pdo->prepare('DELETE FROM listen_events WHERE artist = ? AND title = ?'); $d1->execute([$artist, $title]);
        $d2 = $pdo->prepare('DELETE FROM listen_counts WHERE song_key = ?'); $d2->execute([mb_strtolower(trim($artist)) . '|' . mb_strtolower(trim($title))]);
        echo json_encode(['events' => $d1->rowCount(), 'songs' => $d2->rowCount()]);
    } elseif ($a === 'listen_check') {                    // what the live site holds (token only)
        try {
            $t = $pdo->query("SELECT kind, COUNT(*) n, MAX(at) last FROM listen_events GROUP BY kind")->fetchAll();
            $c = $pdo->query("SELECT COUNT(*) songs, COALESCE(SUM(plays), 0) plays, COALESCE(SUM(skips), 0) skips FROM listen_counts")->fetch();
            $st = $pdo->prepare('SELECT artist, title, plays, skips, last_played, last_skipped FROM listen_counts WHERE song_key = ?');
            $st->execute([mb_strtolower(trim((string)($_GET['artist'] ?? ''))) . '|' . mb_strtolower(trim((string)($_GET['title'] ?? '')))]);
            echo json_encode(['events' => $t, 'totals' => $c, 'song' => $st->fetch() ?: null]);
        } catch (Throwable $e) { echo json_encode(['events' => [], 'totals' => null, 'error' => 'no listening tables yet']); }
    } elseif ($a === 'counts') {
        $out = [];
        foreach (['songs', 'albums', 'artists', 'shelves', 'records', 'charts', 'chart_entries', 'awards', 'radio_plays', 'playlists', 'playlist_tracks', 'about'] as $t) {
            try { $out[$t] = (int)$pdo->query("SELECT COUNT(*) FROM `$t`")->fetchColumn(); } catch (Throwable $e) { $out[$t] = 'missing'; }
        }
        echo json_encode($out);
    } elseif ($a === 'refresh') {                          // "run the chart agents now": the 5-minute cron check picks this up
        file_put_contents(dirname(__DIR__) . '/_cron/request.flag', (string)time());
        echo json_encode(['queued' => true, 'note' => 'the host cron runs the agents within 5 minutes']);
    } elseif ($a === 'status') {
        $d = dirname(__DIR__) . '/_cron';
        echo json_encode(['last_run' => @file_get_contents($d . '/last_run.txt') ?: null, 'pending' => is_file($d . '/request.flag'),
                          'last_awards' => @file_get_contents($d . '/last_awards.txt') ?: null, 'running' => is_file($d . '/running.lock'),
                          'awards_running' => is_file($d . '/awards.lock'),
                          'cron_dir' => $d]);
    } else {
        http_response_code(400); echo '{"error":"unknown action"}';
    }
} catch (Throwable $e) {
    http_response_code(500); echo json_encode(['error' => 'database: ' . $e->getMessage()]);
}
