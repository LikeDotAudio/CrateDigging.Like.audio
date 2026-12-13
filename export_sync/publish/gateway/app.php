<?php
// The app's /api/* on library.like.audio (the app's own pages, read-only, no audio — export_sync/publish/build_app.py).
//   1. an answer recorded from the app at home (_snap/manifest.json), by exact address, then by path
//   2. library views (All Songs, In Both, …): rows the app made, searched / filtered / paged in the hosted database
//   3. charts: live from the hosted database (the host's cron refreshes them at midnight and noon)
//   4. anything else: a clear "can't be done remotely" answer (never audio, never a change)
declare(strict_types=1);
$path = (string)parse_url((string)($_SERVER['REQUEST_URI'] ?? ''), PHP_URL_PATH);
$qs = (string)($_SERVER['QUERY_STRING'] ?? '');
if (strpos($path, '/api/') !== 0) { http_response_code(404); exit; }
$snap = dirname(__DIR__) . '/_snap';

function out_json($data, int $code = 200, int $maxAge = 60): void {
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: public, max-age=' . $maxAge);
    echo json_encode($data, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRESERVE_ZERO_FRACTION);   // 0.0 stays 0.0, like the app
    exit;
}
function remote_only(string $what): void {
    out_json(['error' => "🔒 Can't be done remotely — $what only runs on the home computer.", 'read_only' => true, 'home_only' => true], 403, 0);
}
if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'GET') remote_only('changing the library');
if (preg_match('#^/api/(audio|stream|play)(/|$)|^/api/download(/|$)#', $path)) remote_only('playing audio');   // zero audio on the site

function db(): PDO {
    static $pdo = null;
    if ($pdo) return $pdo;
    $cfg = require __DIR__ . '/config.php';
    $pdo = new PDO('mysql:host=localhost;dbname=' . $cfg['db'] . ';charset=utf8mb4', $cfg['user'], $cfg['pass'],
                   [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC]);
    return $pdo;
}
function key_of(string $s): string {               // artist / album matching (lower case, letters and digits, no leading "the")
    $s = strtolower(trim($s));
    $s = preg_replace('/^the\s+/', '', $s);
    return preg_replace('/[^a-z0-9]+/', '', $s);
}

// ---------------------------------------------------------------- 2. library views
if ($path === '/api/library') {
    $view = (string)($_GET['view'] ?? 'all');
    if ($view === 'master') $view = 'all';
    $where = ['v.view = ?']; $args = [$view];
    $st = (string)($_GET['status'] ?? 'all');
    if ($st !== '' && $st !== 'all') { $where[] = 'v.status = ?'; $args[] = $st; }
    if (($_GET['artist'] ?? '') !== '') { $where[] = 'v.artist_k = ?'; $args[] = key_of((string)$_GET['artist']); }
    if (($_GET['album'] ?? '') !== '') { $where[] = 'v.album_k = ?'; $args[] = key_of((string)$_GET['album']); }
    if (in_array($_GET['exclude_cbc'] ?? '', ['1', 'true', 'yes'], true)) { $where[] = "v.category <> 'CBC Playlogs'"; }
    if (in_array($_GET['only_cbc'] ?? '', ['1', 'true', 'yes'], true)) { $where[] = "v.category = 'CBC Playlogs'"; }
    $added = (string)($_GET['added'] ?? '');
    $start = ['today' => date('Y-m-d 00:00'), 'week' => date('Y-m-d 00:00', strtotime('monday this week')),
              'month' => date('Y-m-01 00:00'), 'year' => date('Y-01-01 00:00')][$added] ?? null;
    if ($start) { $where[] = 'v.added >= ?'; $args[] = $start; }
    $q = strtolower(trim((string)($_GET['search'] ?? '')));
    if ($q !== '') { $where[] = 'r.hay LIKE ?'; $args[] = '%' . addcslashes($q, '%_\\') . '%'; }
    $excl = array_values(array_filter(explode(',', (string)($_GET['exclude_category'] ?? ''))));
    if ($excl) { $where[] = 'v.category NOT IN (' . implode(',', array_fill(0, count($excl), '?')) . ')'; $args = array_merge($args, $excl); }
    $base = 'FROM app_view v JOIN app_rows r ON r.rid = v.rid WHERE ' . implode(' AND ', $where);
    $pdo = db();
    $c = $pdo->prepare("SELECT v.category, COUNT(*) n $base GROUP BY v.category"); $c->execute($args);
    $counts = []; foreach ($c->fetchAll() as $row) { if ($row['category'] !== null) $counts[$row['category']] = (int)$row['n']; }
    $want = array_values(array_filter(explode(',', (string)($_GET['category'] ?? ''))));
    if ($want) { $base .= ' AND v.category IN (' . implode(',', array_fill(0, count($want), '?')) . ')'; $args = array_merge($args, $want); }
    $t = $pdo->prepare("SELECT COUNT(*) $base"); $t->execute($args); $total = (int)$t->fetchColumn();
    $sort = (string)($_GET['sort'] ?? '');
    $order = 'v.pos';
    if ($sort !== '' && preg_match('/^[\w ()\-\/]+$/', $sort)) {
        $dir = ($_GET['dir'] ?? 'asc') === 'desc' ? 'DESC' : 'ASC';
        $order = "JSON_UNQUOTE(JSON_EXTRACT(r.json, " . $pdo->quote('$."' . $sort . '"') . ")) $dir, v.pos";
    }
    $limit = (int)($_GET['limit'] ?? 0); $page = max(1, (int)($_GET['page'] ?? 1));
    if ($limit <= 0 || $view === 'audible') { $page = 1; $limit = max($total, 1); }   // Audible: one page, like the app
    $limit = min($limit, 100000);
    $pages = max(1, intdiv($total + $limit - 1, $limit));
    $s = $pdo->prepare("SELECT r.json $base ORDER BY $order LIMIT " . (int)$limit . ' OFFSET ' . (int)(($page - 1) * $limit));
    $s->execute($args);
    $items = array_map(fn($x) => json_decode($x, true), $s->fetchAll(PDO::FETCH_COLUMN));
    $extra = $view === 'audible' ? ['kind' => 'audible'] : [];
    out_json($extra + ['view' => $view, 'grouped' => in_array($view, ['albums', 'artists'], true), 'items' => $items, 'total' => $total,
              'page' => $page, 'pages' => $pages, 'limit' => $limit, 'categories' => $counts, 'source' => 'hosted'], 200, 120);
}

// ---------------------------------------------------------------- radio: ⭕ Radio Venn + 🧵 Radio Weaver (visualize/radio_views.py)
function radio_window(): array {                  // = radio_views._window: whole days, or to the minute (Toronto time)
    $ok = fn($x) => preg_match('/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$/', (string)$x) ? (string)$x : null;
    $tz = new DateTimeZone('America/Toronto');
    $to = $ok($_GET['to'] ?? '') ?? date('Y-m-d');
    $from = $ok($_GET['from'] ?? '') ?? date('Y-m-d', strtotime(substr($to, 0, 10) . ' -6 days'));
    $ms = function (string $v, bool $end) use ($tz) {
        $d = strlen($v) > 10 ? new DateTime(str_replace('T', ' ', $v), $tz) : new DateTime($v . ' 00:00', $tz);
        if ($end) $d->modify(strlen($v) > 10 ? '+1 minute' : '+1 day');
        return $d->getTimestamp() * 1000;
    };
    return [substr($from, 0, 10), substr($to, 0, 10), $ms($from, false), $ms($to, true), $from, $to];
}
function radio_when(array $r, DateTimeZone $tz): ?int {
    if ($r['broadcast_epoch']) { $e = (float)$r['broadcast_epoch']; return (int)($e > 1e11 ? $e : $e * 1000); }
    $dt = DateTime::createFromFormat('Y-m-d h:i A', $r['play_date'] . ' ' . $r['hour_played'], $tz)
       ?: DateTime::createFromFormat('Y-m-d H:i:s', $r['play_date'] . ' 00:00:00', $tz);
    return $dt ? $dt->getTimestamp() * 1000 : null;
}
function radio_key(string $artist, string $title): string {      // = radio_views._key
    $main = preg_split('/,| & | feat\.? | ft\.? | and | with | x /i', $artist)[0];
    $a = strtolower(trim($main)); $p = strpos($a, 'the '); if ($p !== false) $a = substr_replace($a, '', $p, 4);
    $t = strtolower(preg_replace('/\s*[\(\[].*?[\)\]]/', '', $title));
    return preg_replace('/[^a-z0-9]+/', '', $a) . '|' . preg_replace('/[^a-z0-9]+/', '', $t);
}
// ads and station IDs: the app's own pattern (functions/online/radio_fetch._NOISE, written here by db_sync) + "one
// station airs it more than 12 times a day on average" — the same rules as radio_views._noisy
function radio_noise_filter(array $rows, float $days): callable {
    $pat = @file_get_contents(__DIR__ . '/radio_noise.txt');
    $re = $pat ? '/' . str_replace('/', '\/', trim($pat)) . '/i' : null;
    $per = [];
    foreach ($rows as $r) { $k = $r['show_name'] . '|' . radio_key((string)$r['artist'], (string)$r['title']); $per[$k] = ($per[$k] ?? 0) + (int)($r['n'] ?? 1); }
    return function (array $r) use ($re, $per, $days) {
        $t = (string)$r['title']; $a = (string)$r['artist']; $sh = (string)$r['show_name'];
        if (trim($t) === '' || trim($a) === '') return true;
        if ($sh !== '' && (stripos($a, $sh) !== false || stripos($t, $sh) !== false)) return true;
        if ($re && (preg_match($re, $t) || preg_match($re, $a))) return true;
        return ($per[$sh . '|' . radio_key($a, $t)] ?? 0) / max(1, $days) > 12;
    };
}
$LIVE = ['Indie88', 'Boom 97.3', 'Q107', 'CHUM 104.5', 'QC Indie', 'Rock 102', 'Prog Frog', '101.3 Giant FM', 'X 92.9', 'Mix 97.1', 'The Fox 99.9'];
// every live station's call sign + country, written from ingest/radio/radio_fetch.STATIONS by db_sync.install_gateway
$ST = json_decode(@file_get_contents(__DIR__ . '/stations.json') ?: '{}', true) ?: [];
$LIVE = array_values(array_unique(array_merge($LIVE, array_keys($ST))));
$LIVE_US = array_keys(array_filter($ST, fn($v) => ($v['country'] ?? 'CA') === 'US'));
$CALL = array_map(fn($v) => $v['call'] ?? '', $ST);
function radio_call($k) { global $CALL; return $CALL[$k] ?? ''; }
function radio_style($k) { global $ST; return $ST[$k]['style'] ?? ''; }
function radio_country($k) { global $LIVE_US; return in_array($k, $LIVE_US, true) ? 'US' : 'CA'; }
if ($path === '/api/radio/stations') {
    $rows = db()->query('SELECT show_name, COUNT(*) n, MIN(play_date) first, MAX(play_date) last FROM radio_plays WHERE show_name IS NOT NULL GROUP BY show_name ORDER BY n DESC')->fetchAll();
    out_json(['stations' => array_map(fn($r) => ['name' => $r['show_name'], 'plays' => (int)$r['n'], 'first' => $r['first'], 'last' => $r['last'],
              'kind' => in_array($r['show_name'], $LIVE, true) ? 'station' : 'show', 'country' => radio_country($r['show_name']), 'call' => radio_call($r['show_name'])], $rows)], 200, 600);
}
if ($path === '/api/radio/overlap') {
    [$fr, $to, $t0, $t1, $frs, $tos] = radio_window();
    $tz = new DateTimeZone('America/Toronto');
    $st = db()->prepare('SELECT show_name, artist, title, play_date, hour_played, broadcast_epoch, in_library, local_path FROM radio_plays WHERE play_date BETWEEN ? AND ? AND show_name IS NOT NULL');
    $st->execute([$fr, $to]);
    $agg = [];
    foreach ($st->fetchAll() as $r) {                      // only the plays inside the exact window
        $t = radio_when($r, $tz); if ($t === null || $t < $t0 || $t >= $t1) continue;
        $k = $r['show_name'] . "\x1f" . $r['artist'] . "\x1f" . $r['title'];
        if (!isset($agg[$k])) $agg[$k] = ['show_name' => $r['show_name'], 'artist' => $r['artist'], 'title' => $r['title'], 'n' => 0, 'lib' => 0, 'lp' => ''];
        $agg[$k]['n']++; if ((int)$r['in_library']) { $agg[$k]['lib'] = 1; $agg[$k]['lp'] = $r['local_path'] ?: $agg[$k]['lp']; }
    }
    $rows = array_values($agg);
    $bad = radio_noise_filter($rows, max(1, ($t1 - $t0) / 864e5));
    $rows = array_values(array_filter($rows, fn($r) => !$bad($r)));
    $counts = [];
    foreach ($rows as $r) $counts[$r['show_name']] = ($counts[$r['show_name']] ?? 0) + (int)$r['n'];
    arsort($counts);
    $groups = []; foreach ($counts as $k => $n) $groups[] = ['key' => $k, 'label' => $k, 'plays' => $n, 'kind' => in_array($k, $LIVE, true) ? 'station' : 'show', 'country' => radio_country($k), 'call' => radio_call($k)];
    $want = array_values(array_filter(explode(',', (string)($_GET['sets'] ?? '')), fn($x) => isset($counts[$x])));
    $chosen = $want ?: array_slice(array_keys($counts), 0, 6);
    $songs = [];
    foreach ($rows as $r) {
        if (!in_array($r['show_name'], $chosen, true)) continue;
        $k = radio_key((string)$r['artist'], (string)$r['title']);
        if (!isset($songs[$k])) $songs[$k] = ['key' => $k, 'title' => $r['title'], 'artist' => $r['artist'], 'on' => [], 'plays' => 0, 'in_library' => false, 'hdd_path' => ''];
        $songs[$k]['on'][$r['show_name']] = ($songs[$k]['on'][$r['show_name']] ?? 0) + (int)$r['n'];
        $songs[$k]['plays'] += (int)$r['n'];
        if ((int)$r['lib']) { $songs[$k]['in_library'] = true; $songs[$k]['hdd_path'] = $r['lp'] ?: $songs[$k]['hdd_path']; }
    }
    $out = [];
    foreach ($songs as $s) {
        $sts = array_keys($s['on']); usort($sts, fn($a, $b) => array_search($a, $chosen) <=> array_search($b, $chosen));
        $s['stations'] = $sts; $s['mask'] = array_sum(array_map(fn($x) => 1 << array_search($x, $chosen), $sts));
        $out[] = $s;
    }
    usort($out, fn($a, $b) => [count($b['stations']), $b['plays']] <=> [count($a['stations']), $a['plays']]);
    out_json(['from' => $frs, 'to' => $tos, 'groups' => $groups,
              'sets' => array_map(fn($k) => ['key' => $k, 'label' => $k, 'kind' => in_array($k, $LIVE, true) ? 'station' : 'show'], $chosen),
              'songs' => array_slice($out, 0, 3000), 'total' => count($out),
              'crossovers' => count(array_filter($out, fn($s) => count($s['stations']) > 1))], 200, 300);
}
if ($path === '/api/radio/weave') {
    global $LIVE;
    [$fr, $to, $t0, $t1, $frs, $tos] = radio_window();
    $st = db()->prepare('SELECT show_name, play_date, hour_played, broadcast_epoch, title, artist, album, in_library FROM radio_plays WHERE play_date BETWEEN ? AND ? AND show_name IS NOT NULL ORDER BY play_date, broadcast_epoch IS NULL, broadcast_epoch LIMIT 40001');
    $st->execute([$fr, $to]); $rows = $st->fetchAll();
    $tz = new DateTimeZone('America/Toronto'); $plays = []; $lanes = [];
    $bad = radio_noise_filter($rows, max(1, ($t1 - $t0) / 864e5));
    foreach (array_slice($rows, 0, 40000) as $r) {
        if ($bad($r)) continue;
        $t = null;
        if ($r['broadcast_epoch']) { $e = (float)$r['broadcast_epoch']; $t = (int)($e > 1e11 ? $e : $e * 1000); }
        else {
            $dt = DateTime::createFromFormat('Y-m-d h:i A', $r['play_date'] . ' ' . $r['hour_played'], $tz)
               ?: DateTime::createFromFormat('Y-m-d H:i:s', $r['play_date'] . ' 00:00:00', $tz);
            if ($dt) $t = $dt->getTimestamp() * 1000;
        }
        if ($t === null || $t < $t0 || $t >= $t1) continue;
        $plays[] = [$r['show_name'], $t, $r['title'], $r['artist'], $r['album'] ?? '', (int)$r['in_library']];
        $lanes[$r['show_name']] = ($lanes[$r['show_name']] ?? 0) + 1;
    }
    usort($plays, fn($a, $b) => $a[1] <=> $b[1]);
    // p[6] = the song's genre (radio_genres, written each publish by process/song_genre.py); new songs: Holiday by title, else Other
    $gk = []; foreach ($plays as $p) $gk[mb_strtolower(trim((string)$p[3])) . '|' . mb_strtolower(trim((string)$p[2]))] = 1;
    $gm = [];
    try {
        foreach (array_chunk(array_keys($gk), 800) as $ch) {
            $st = db()->prepare('SELECT song_key, genre FROM radio_genres WHERE song_key IN (' . implode(',', array_fill(0, count($ch), '?')) . ')');
            $st->execute($ch); foreach ($st->fetchAll(PDO::FETCH_NUM) as [$k, $g]) $gm[$k] = $g;
        }
    } catch (Throwable $e) {}
    $hol = '/\b(christmas|xmas|x-mas|santa|jingle|sleigh|reindeer|mistletoe|noel|navidad|holly jolly|winter wonderland|let it snow|silent night|holy night|deck the hall|frosty|rudolph|little drummer|hanukkah|chanukah|auld lang syne|happy holidays|merry|nutcracker|yuletide|o come all ye|joy to the world|hark the herald|silver bells)\b/i';
    foreach ($plays as &$p) {
        $k = mb_strtolower(trim((string)$p[3])) . '|' . mb_strtolower(trim((string)$p[2]));
        $p[] = $gm[$k] ?? (preg_match($hol, (string)$p[2]) ? 'Holiday' : 'Other');
    }
    unset($p);
    arsort($lanes);
    out_json(['from' => $frs, 'to' => $tos, 'lanes' => array_map(fn($k, $n) => ['name' => $k, 'plays' => $n, 'kind' => in_array($k, $LIVE, true) ? 'station' : 'show', 'country' => radio_country($k), 'call' => radio_call($k), 'style' => radio_style($k)], array_keys($lanes), array_values($lanes)),
              'plays' => $plays, 'truncated' => count($rows) > 40000], 200, 300);
}

// ---------------------------------------------------------------- ☁ a song's Google Drive file id (Drive's own player: only your Google login can play it)
if ($path === '/api/drive/id') {
    $id = ''; $p = (string)($_GET['path'] ?? '');
    if ($p !== '') { $st = db()->prepare("SELECT drive_id FROM songs WHERE local_path = ? AND drive_id <> '' LIMIT 1"); $st->execute([$p]); $id = (string)($st->fetchColumn() ?: ''); }
    if ($id === '') {
        $st = db()->prepare("SELECT drive_id FROM songs WHERE LOWER(artist) = LOWER(?) AND LOWER(title) = LOWER(?) AND drive_id <> '' LIMIT 1");
        $st->execute([(string)($_GET['artist'] ?? ''), (string)($_GET['title'] ?? '')]); $id = (string)($st->fetchColumn() ?: '');
    }
    out_json(['id' => $id], 200, 3600);
}
// ---------------------------------------------------------------- ⭕ charts Venn, live (= functions/online/chart_overlap.overlap)
// songs are matched by chart_entries.skey, written by the app's own rules (process/song_keys.py) — no rules of its own here
function chart_clean_title(string $t): string {          // = song_keys.clean_title (display only)
    $t = preg_replace('/\s*[\(\[][^\)\]]*(official|video|audio|lyric|visuali[sz]er|music|mv|m\/v|hd|4k)[^\)\]]*[\)\]]/i', '', $t);
    $t = explode(' | ', $t)[0];
    $t = preg_replace('/\s+-\s+(official|lyric|audio).*$/i', '', $t);
    return trim($t);
}
if ($path === '/api/charts/overlap') {
    $period = (string)($_GET['period'] ?? 'month'); $group = (string)($_GET['group'] ?? 'source');
    $region = (string)($_GET['region'] ?? ''); $top = max(1, min(200, (int)($_GET['top'] ?? 100)));
    $sets = array_values(array_filter(explode(',', (string)($_GET['sets'] ?? ''))));
    $sources = array_values(array_filter(explode(',', (string)($_GET['sources'] ?? ''))));
    $today = new DateTime('today');
    $start = ['week' => (clone $today)->modify('-7 days')->format('Y-m-d'), 'month' => $today->format('Y-m-01'), 'year' => $today->format('Y-01-01')][$period] ?? null;
    $df = (string)($_GET['from'] ?? ''); $dt = (string)($_GET['to'] ?? '');
    if (preg_match('/^\d{4}-\d{2}-\d{2}/', $df)) $start = substr($df, 0, 10);
    $end = preg_match('/^\d{4}-\d{2}-\d{2}/', $dt) ? substr($dt, 0, 10) : '';
    $cols = 'id AS chart_id, source, region, region_code, continent, name, chart_date';
    $charts = db()->query("SELECT $cols, 'chart_entries' t FROM charts")->fetchAll();
    try { $charts = array_merge($charts, db()->query("SELECT $cols, 'chart_archive_entries' t FROM chart_archive")->fetchAll()); } catch (Throwable $e) {}
    $keep = [];
    foreach ($charts as $ch) {
        $d = substr((string)$ch['chart_date'], 0, 10);
        if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $d)) continue;
        if ($start && $d < $start) continue;
        if ($end && $d > $end) continue;
        if ($sources && !in_array($ch['source'], $sources, true)) continue;
        if ($region !== '' && !in_array($region, [$ch['continent'], $ch['region_code'], $ch['region']], true)) continue;
        $keep[$ch['chart_id']] = $ch;
    }
    $rows = [];
    foreach (['chart_entries', 'chart_archive_entries'] as $tbl) {
        $ids = array_keys(array_filter($keep, fn($c) => $c['t'] === $tbl));
        foreach (array_chunk($ids, 500) as $part) {
            $st = db()->prepare("SELECT chart_id, `rank`, title, artist, album, artwork, extra, in_library, local_path, skey FROM $tbl WHERE `rank` <= ? AND chart_id IN (" . implode(',', array_fill(0, count($part), '?')) . ')');
            $st->execute(array_merge([$top], $part)); $rows = array_merge($rows, $st->fetchAll());
        }
    }
    $groupOf = function ($ch) use ($group) {
        if ($group === 'continent') return [$ch['continent'] ?: 'Worldwide', $ch['continent'] ?: 'Worldwide'];
        if ($group === 'country') return [$ch['region_code'] ?: 'world', $ch['region'] ?: 'Worldwide'];
        if ($group === 'chart') return [$ch['chart_id'], $ch['region'] . ' · ' . $ch['source'] . ' ' . $ch['name']];
        if ($ch['source'] === 'CBC Music') return ['CBC Music', 'CBC Music Top 20'];
        return [$ch['source'], $ch['source']];
    };
    $gsongs = []; $labels = []; $songs = [];
    foreach ($rows as $r) {
        $ch = $keep[$r['chart_id']]; [$gk, $gl] = $groupOf($ch); $labels[$gk] = $gl;
        $k = (string)$r['skey']; if ($k === '' || substr($k, -1) === '|') continue;
        $gsongs[$gk][$k] = 1;
        if (!isset($songs[$k])) $songs[$k] = ['key' => $k, 'title' => chart_clean_title((string)$r['title']) ?: $r['title'], 'artist' => $r['artist'], 'album' => $r['album'] ?: '',
            'artwork' => $r['artwork'] ?: '', 'video_id' => '', 'best_rank' => (int)$r['rank'], 'groups' => [], 'charts' => [], 'in_library' => false, 'hdd_path' => ''];
        $s = &$songs[$k];
        if (!$s['artwork'] && $r['artwork']) $s['artwork'] = $r['artwork'];
        if (!$s['video_id'] && preg_match('/"video_id":\s*"([\w-]{11})"/', (string)$r['extra'], $m)) $s['video_id'] = $m[1];
        $s['best_rank'] = min($s['best_rank'], (int)$r['rank']);
        $s['groups'][$gk] = 1;
        $s['charts'][] = ['chart_id' => $r['chart_id'], 'rank' => (int)$r['rank'], 'label' => $ch['region'] . ' · ' . $ch['source'] . ' ' . $ch['name']];
        if ((int)$r['in_library']) { $s['in_library'] = true; if ($r['local_path']) $s['hdd_path'] = $r['local_path']; }
        unset($s);
    }
    $groups = [];
    foreach ($gsongs as $k => $v) $groups[] = ['key' => $k, 'label' => $labels[$k], 'songs' => count($v)];
    usort($groups, fn($a, $b) => $b['songs'] <=> $a['songs']);
    $all = ($_GET['all'] ?? '') === '1';                  // the ✳️ Charts Crossover scatter: every group, every song
    $chosen = $all ? array_column($groups, 'key') : array_slice(array_values(array_filter($sets, fn($x) => isset($gsongs[$x]))), 0, 4);
    if (!$chosen) {
        $chosen = array_column(array_slice($groups, 0, 3), 'key');
        if ($group === 'source' && isset($gsongs['CBC Music']) && !in_array('CBC Music', $chosen, true)) $chosen[] = 'CBC Music';
    }
    $out = []; $regions = [];
    foreach ($songs as $s) {
        $mask = 0; if ($all) $mask = 1; else foreach ($chosen as $i => $g) if (isset($s['groups'][$g])) $mask |= 1 << $i;
        if (!$mask) continue;
        $g = array_keys($s['groups']); sort($g, SORT_STRING); $s['groups'] = $g;
        $s['mask'] = $mask; $s['n_charts'] = count($s['charts']);
        usort($s['charts'], fn($a, $b) => $a['rank'] <=> $b['rank']); $s['charts'] = array_slice($s['charts'], 0, 40);
        $out[] = $s; $regions[$mask] = ($regions[$mask] ?? 0) + 1;
    }
    $bits = fn($m) => substr_count(decbin($m), '1');
    usort($out, fn($a, $b) => [$bits($b['mask']), $all ? count($b['groups']) : 0, $b['n_charts'], $a['best_rank']] <=> [$bits($a['mask']), $all ? count($a['groups']) : 0, $a['n_charts'], $b['best_rank']]);
    if ((int)($_GET['limit'] ?? 0) > 0) $out = array_slice($out, 0, (int)$_GET['limit']);
    out_json(['period' => $period, 'since' => $start, 'until' => $end ?: null, 'group' => $group, 'groups' => $groups,
              'sets' => array_map(fn($k) => ['key' => $k, 'label' => $labels[$k] ?? $k], $chosen), 'songs' => $out,
              'regions' => (object)$regions, 'charts_used' => count($keep), 'entries_used' => count($rows)], 200, 300);
}

// ---------------------------------------------------------------- 🏆 awards Venn + list, live (= functions/online/awards api_overlap / api_awards)
function aw_k(string $x): string { return preg_replace('/[^\w]+/u', '', mb_strtolower($x)); }
function aw_main(string $a): string { return trim(preg_split('/,| & | feat\.? | ft\.? | and | with /i', $a)[0]); }
function aw_families(): array { static $f = null; if ($f === null) $f = json_decode((string)@file_get_contents(__DIR__ . '/awards_families.json'), true) ?: []; return $f; }
if ($path === '/api/awards/overlap') {
    $F = aw_families();
    $by = (string)($_GET['by'] ?? 'family');
    $sets = array_values(array_filter(explode(',', (string)($_GET['sets'] ?? ''))));
    $where = ["artist <> ''", "COALESCE(result, 'won') = 'won'"]; $args = [];
    if (($_GET['year_from'] ?? '') !== '') { $where[] = 'year >= ?'; $args[] = (int)$_GET['year_from']; }
    if (($_GET['year_to'] ?? '') !== '') { $where[] = 'year <= ?'; $args[] = (int)$_GET['year_to']; }
    if (($_GET['q'] ?? '') !== '') { $where[] = 'LOWER(category) LIKE ?'; $args[] = '%' . mb_strtolower((string)$_GET['q']) . '%'; }
    if ($by === 'category' && ($_GET['family'] ?? '') !== '') { $where[] = 'family = ?'; $args[] = (string)$_GET['family']; }
    $st = db()->prepare('SELECT family, category, year, kind, title, artist FROM awards WHERE ' . implode(' AND ', $where)); $st->execute($args);
    $rows = $st->fetchAll();
    if (($_GET['kind'] ?? '') !== '') {
        $want = (string)$_GET['kind'];
        $rows = array_values(array_filter($rows, fn($r) => $want === 'album' ? stripos($r['category'], 'album') !== false : stripos($r['category'], 'album') === false));
    }
    $gkey = fn($r) => $by === 'family' ? $r['family'] : $r['category'];
    $glabel = fn($k) => $by === 'family' ? ($F[$k][0] ?? $k) : $k;
    $counts = [];
    foreach ($rows as $r) { $g = $gkey($r); $counts[$g] = ($counts[$g] ?? 0) + 1; }
    $groups = [];
    foreach ($counts as $k => $n) $groups[] = ['key' => $k, 'label' => $glabel($k), 'wins' => $n,
        'region' => $by === 'family' ? ($F[$k][2] ?? 'International') : '', 'country' => $by === 'family' ? ($F[$k][3] ?? '') : ''];
    usort($groups, fn($a, $b) => $b['wins'] <=> $a['wins']);
    $all = ($_GET['all'] ?? '') === '1';                  // the ✳️ Awards Crossover scatter: every award, every artist
    $chosen = $all ? array_column($groups, 'key') : (array_slice(array_values(array_filter($sets, fn($x) => isset($counts[$x]))), 0, 4) ?: array_column(array_slice($groups, 0, 3), 'key'));
    $artists = [];
    foreach ($rows as $r) {
        $name = aw_main((string)$r['artist']); $k = aw_k($name); if ($k === '') continue;
        if (!isset($artists[$k])) $artists[$k] = ['key' => $k, 'artist' => $name, 'groups' => [], 'wins' => []];
        $artists[$k]['groups'][$gkey($r)] = 1;
        $artists[$k]['wins'][] = ['award' => $F[$r['family']][0] ?? $r['family'], 'emoji' => $F[$r['family']][1] ?? '🏆', 'category' => $r['category'],
                                  'year' => $r['year'] !== null ? (int)$r['year'] : null, 'title' => $r['title']];
    }
    $have = [];
    foreach (db()->query('SELECT DISTINCT artist FROM songs')->fetchAll(PDO::FETCH_COLUMN) as $a) $have[aw_k(aw_main((string)$a))] = 1;
    $out = [];
    foreach ($artists as $x) {
        $mask = 0; if ($all) $mask = 1; else foreach ($chosen as $i => $g) if (isset($x['groups'][$g])) $mask |= 1 << $i;
        if (!$mask) continue;
        usort($x['wins'], fn($a, $b) => ($b['year'] ?? 0) <=> ($a['year'] ?? 0));
        $g = array_keys($x['groups']); sort($g, SORT_STRING);
        $out[] = ['key' => $x['key'], 'artist' => $x['artist'], 'mask' => $mask, 'n_wins' => count($x['wins']), 'in_library' => isset($have[$x['key']]),
                  'wins' => array_slice($x['wins'], 0, 30), 'groups' => $g];
    }
    $bits = fn($m) => substr_count(decbin($m), '1');
    usort($out, fn($a, $b) => [$bits($b['mask']), $b['n_wins'], $a['artist']] <=> [$bits($a['mask']), $a['n_wins'], $b['artist']]);
    $years = array_values(array_filter(array_map(fn($r) => $r['year'] !== null ? (int)$r['year'] : null, $rows)));
    out_json(['by' => $by, 'groups' => $groups, 'sets' => array_map(fn($k) => ['key' => $k, 'label' => $glabel($k)], $chosen), 'artists' => $out,
              'years' => $years ? [min($years), max($years)] : null], 200, 300);
}
if ($path === '/api/awards') {
    $where = ['1=1']; $args = [];
    foreach (['family', 'category'] as $k) if (($_GET[$k] ?? '') !== '') { $where[] = "$k = ?"; $args[] = (string)$_GET[$k]; }
    if (($_GET['year'] ?? '') !== '') { $where[] = 'year = ?'; $args[] = (int)$_GET['year']; }
    if (($_GET['q'] ?? '') !== '') { $where[] = '(LOWER(title) LIKE ? OR LOWER(artist) LIKE ? OR LOWER(category) LIKE ?)'; $q = '%' . mb_strtolower((string)$_GET['q']) . '%'; array_push($args, $q, $q, $q); }
    $st = db()->prepare('SELECT family, category, year, kind, title, artist, COALESCE(result, \'won\') result, in_library, local_path FROM awards WHERE '
                        . implode(' AND ', $where) . " ORDER BY year DESC, category, COALESCE(result, 'won') = 'won' DESC LIMIT 20000");
    $st->execute($args);
    $rows = []; $seen = [];
    foreach ($st->fetchAll() as $r) {
        if (preg_match('/^Q\d+$/', (string)$r['artist'])) $r['artist'] = '';
        if (in_array($r['kind'], ['artist', 'other'], true) && $r['title']) $r['kind'] = preg_match('/\balbum\b/i', $r['category']) ? 'album' : (preg_match('/\bvideo\b/i', $r['category']) ? 'video' : 'song');
        $k = $r['category'] . "\x1f" . $r['year'] . "\x1f" . (aw_k((string)$r['title']) ?: aw_k((string)$r['artist'])) . "\x1f" . ($r['title'] ? '' : aw_k((string)$r['artist']));
        if (isset($seen[$k])) continue; $seen[$k] = 1;
        $r['year'] = $r['year'] !== null ? (int)$r['year'] : null;
        $r['in_library'] = (bool)$r['in_library']; $r['hdd_path'] = $r['local_path'] ?: ''; unset($r['local_path']);
        $rows[] = $r;
    }
    if (($_GET['kind'] ?? '') !== '') $rows = array_values(array_filter($rows, fn($r) => $r['kind'] === $_GET['kind']));
    if (($_GET['result'] ?? '') !== '') $rows = array_values(array_filter($rows, fn($r) => $r['result'] === $_GET['result']));
    $rows = array_slice($rows, 0, 5000);
    out_json(['wins' => $rows, 'total' => count($rows)], 200, 300);
}

// ---------------------------------------------------------------- 3. charts, live
if ($path === '/api/charts') {
    $cols = 'id AS chart_id, source, region, region_code, continent, name, chart_date, fetched_at, entry_count';
    $rows = db()->query("SELECT $cols FROM charts ORDER BY continent, region, source, name")->fetchAll();
    try { $rows = array_merge($rows, db()->query("SELECT $cols FROM chart_archive ORDER BY chart_date")->fetchAll()); }   // every past week
    catch (Throwable $e) {}
    foreach ($rows as &$r) { $r['fetched_at'] = (float)$r['fetched_at']; $r['entry_count'] = (int)$r['entry_count']; }
    out_json(['charts' => $rows, 'source' => 'hosted', 'stale' => false, 'status' => ['running' => false]], 200, 300);
}
if ($path === '/api/charts/entries') {
    $id = (string)($_GET['id'] ?? '');
    $st = db()->prepare('SELECT id AS chart_id, source, region, region_code, continent, name, chart_date, fetched_at, entry_count FROM charts WHERE id = ?');
    $st->execute([$id]); $ch = $st->fetch();
    $from = 'chart_entries';
    if (!$ch) {                                     // a past week: the archive (loaded once, never changes)
        try {
            $st = db()->prepare('SELECT id AS chart_id, source, region, region_code, continent, name, chart_date, fetched_at, entry_count FROM chart_archive WHERE id = ?');
            $st->execute([$id]); $ch = $st->fetch(); $from = 'chart_archive_entries';
        } catch (Throwable $e) { $ch = null; }
    }
    if ($ch) {
        $ch['fetched_at'] = (float)$ch['fetched_at']; $ch['entry_count'] = (int)$ch['entry_count'];
        $e = db()->prepare("SELECT `rank`, title, artist, album, url, artwork, extra, in_library, local_path FROM $from WHERE chart_id = ? ORDER BY `rank`");
        $e->execute([$id]);
        $ents = array_map(fn($x) => ['chart_id' => $id, 'rank' => (int)$x['rank'], 'title' => $x['title'], 'artist' => $x['artist'], 'album' => $x['album'] ?? '',
            'url' => $x['url'] ?? '', 'artwork' => $x['artwork'] ?? '', 'extra' => json_decode($x['extra'] ?: '{}', true) ?: new stdClass(),
            'in_library' => (bool)$x['in_library'], 'hdd_path' => $x['local_path'] ?? ''], $e->fetchAll());
        out_json(['chart' => $ch, 'entries' => $ents, 'source' => 'hosted'], 200, 300);
    }
}

// ---------------------------------------------------------------- 1. recorded answers
$man = json_decode((string)@file_get_contents($snap . '/manifest.json'), true) ?: [];
$hit = $man[$path . ($qs !== '' ? '?' . $qs : '')] ?? null;
if (!$hit) {                                        // the same path with other parameters (e.g. a cache-buster)
    foreach ($man as $k => $v) { if (strtok($k, '?') === $path) { $hit = $v; break; } }
}
if ($hit) {
    header('Content-Type: ' . $hit[1] . (strpos($hit[1], 'json') !== false ? '; charset=utf-8' : ''));
    header('Cache-Control: public, max-age=600');
    readfile($snap . '/' . basename($hit[0]));
    exit;
}
if (strpos($path, '/api/cover') === 0 || strpos($path, '/api/record_store/artwork') === 0) {
    http_response_code(404); exit;                  // no picture recorded: the page hides the image
}
out_json(['error' => "🔒 Can't be done remotely — this part of CrateDigging only runs on the home computer.", 'read_only' => true, 'home_only' => true], 404, 60);
