<?php
/**
 * Windows installer download endpoint.
 *
 * Counts a real download (flat-file, locked) and redirects to the installer.
 * Every visible "downloads" number on the site reflects hits counted here.
 */

declare(strict_types=1);

// Header-safety: an included file edited on Windows may pick up a UTF-8 BOM or
// stray whitespace, which would otherwise emit output before the Location
// header and silently break the redirect ("headers already sent"). Buffer
// everything and discard it right before redirecting.
ob_start();
header('X-Robots-Tag: noindex, nofollow');
header('Cache-Control: no-store');

require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/stats.php';

// Ignore HEAD probes / prefetch so the count tracks real GET downloads.
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
if ($method !== 'GET' && $method !== 'HEAD') {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    header('Allow: GET, HEAD');
    http_response_code(405);
    exit;
}
if ($method === 'GET') {
    stats_increment(['downloads' => 1]);
}

while (ob_get_level() > 0) {
    ob_end_clean();
}
header('Location: ' . DOWNLOAD_URL, true, 302);
exit;
