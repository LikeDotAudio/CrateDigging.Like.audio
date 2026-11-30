<?php
// One-time importer for the hosted database (cPanel MySQL / MariaDB) — uploaded to /_import/ with the SQL chunks, behind .htaccess
// (deny all except this script) and a one-time token. Loads one chunk per request (the host stops scripts after 30 s),
// moves on by itself, and deletes the chunks, the token and itself when done. See docs/publish-plan.md §8.
declare(strict_types=1);
header('Content-Type: text/html; charset=utf-8');
$dir = __DIR__;
$tokenFile = $dir . '/token.txt';
if (!is_file($tokenFile) || !hash_equals(trim((string)file_get_contents($tokenFile)), (string)($_GET['token'] ?? ''))) { http_response_code(403); exit('forbidden'); }
$cfg = parse_ini_file($dir . '/db.ini', false, INI_SCANNER_RAW);                       // DB_NAME / DB_USER / DB_PASS (uploaded with the chunks, deleted at the end)
$chunks = glob($dir . '/library-my-*.sql.gz'); sort($chunks);
if (!$chunks) {
    foreach (glob($dir . '/*') as $f) { if (basename($f) !== '.htaccess') @unlink($f); }
    exit('<p>✓ Import finished — the chunks, the token and the importer have been removed.</p>');
}
try {
    $pdo = new PDO('mysql:host=localhost;dbname=' . $cfg['DB_NAME'] . ';charset=utf8mb4', $cfg['DB_USER'], $cfg['DB_PASS'],
                   [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_EMULATE_PREPARES => true, PDO::MYSQL_ATTR_MULTI_STATEMENTS => false]);
    $sql = gzdecode((string)file_get_contents($chunks[0]));
    // one statement at a time (a multi-statement exec hides every error after the first statement)
    $n = 0;
    foreach (explode("\n/*;;*/\n", $sql) as $st) {
        if (trim($st) === '') continue;
        try { $pdo->exec($st); $n++; }
        catch (Throwable $e) { throw new RuntimeException('statement ' . ($n + 1) . ' (' . substr(trim($st), 0, 60) . '…): ' . $e->getMessage()); }
    }
    unlink($chunks[0]);
} catch (Throwable $e) {
    http_response_code(500);
    exit('<p>✗ ' . htmlspecialchars(basename($chunks[0]) . ': ' . $e->getMessage()) . '</p>');
}
$left = count($chunks) - 1;
echo '<p>✓ loaded ' . htmlspecialchars(basename($chunks[0])) . " · {$left} left</p>";
if ($left) echo '<meta http-equiv="refresh" content="1">';
else echo '<meta http-equiv="refresh" content="1"><p>Cleaning up…</p>';
