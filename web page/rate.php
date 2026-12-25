<?php
/**
 * User rating endpoint (real, flat-file, one vote per visitor).
 *
 *   GET            -> current aggregate { avg, count, rated }
 *   POST value=1..5 -> records the vote once per browser (cookie), returns it
 *
 * No database, no admin panel. Average is computed from real votes only; if
 * nobody has rated yet, count is 0 and no rating is implied.
 */

declare(strict_types=1);

// Header-safety: discard any stray output (e.g. a BOM in an edited include)
// so the JSON Content-Type header and body are sent cleanly.
ob_start();
header('X-Robots-Tag: noindex, nofollow');
header('Cache-Control: no-store');

require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/stats.php';

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';

if ($method !== 'GET' && $method !== 'POST') {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    header('Content-Type: application/json; charset=utf-8');
    header('Allow: GET, POST');
    http_response_code(405);
    echo json_encode(['error' => 'method_not_allowed']);
    exit;
}

if ($method === 'POST') {
    $value = isset($_POST['value']) ? (int) $_POST['value'] : 0;
    if (!already_rated() && $value >= 1 && $value <= 5) {
        $updated = stats_increment(
            ['rating_sum' => $value, 'rating_count' => 1]);
        if ($updated !== null) {
            setcookie('mcpc_rated', (string) $value, [
                'expires'  => time() + 60 * 60 * 24 * 365,
                'path'     => '/',
                'secure'   => true,
                'httponly' => true,
                'samesite' => 'Lax',
            ]);
            $_COOKIE['mcpc_rated'] = (string) $value; // reflect immediately
        }
    }
}

$st = rating_stats();
while (ob_get_level() > 0) {
    ob_end_clean();
}
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
echo json_encode([
    'avg'   => $st['avg'],
    'count' => $st['count'],
    'rated' => already_rated() ? (int) $_COOKIE['mcpc_rated'] : null,
], JSON_UNESCAPED_SLASHES);
