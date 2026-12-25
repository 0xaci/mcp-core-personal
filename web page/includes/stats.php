<?php
/**
 * Flat-file stats for the public download counter and user rating.
 *
 * No database: a single JSON file (data/stats.json) holds real counters.
 * Writes use an exclusive lock (flock) so concurrent requests don't lose
 * updates. The data/ directory must be writable by the web server.
 *
 *   { "downloads": N, "rating_sum": S, "rating_count": C }
 *
 * download.php increments "downloads" on a real download; rate.php adds a real
 * visitor vote to rating_sum/rating_count.
 */

declare(strict_types=1);

const STATS_FILE = __DIR__ . '/../data/stats.json';
const STATS_LOCK_FILE = __DIR__ . '/../data/stats.lock';

function stats_defaults(): array
{
    return ['downloads' => 0, 'rating_sum' => 0, 'rating_count' => 0];
}

/** Read current stats (missing/corrupt file -> zeros). */
function stats_read(): array
{
    $out = stats_defaults();
    $lock = @fopen(STATS_LOCK_FILE, 'c');
    if ($lock === false) {
        return $out;
    }
    try {
        if (!flock($lock, LOCK_SH)) {
            return $out;
        }
        $raw = @file_get_contents(STATS_FILE);
        $json = ($raw !== false && $raw !== '') ? json_decode($raw, true) : null;
        if (is_array($json)) {
            foreach ($out as $k => $_) {
                if (isset($json[$k]) && is_numeric($json[$k])) {
                    $out[$k] = max(0, (int) $json[$k]);
                }
            }
        }
    } finally {
        flock($lock, LOCK_UN);
        fclose($lock);
    }
    return $out;
}

/**
 * Atomically apply integer deltas to the stats file under an exclusive lock.
 * Returns the new stats, or null if the data dir/file isn't writable.
 */
function stats_increment(array $changes): ?array
{
    $dir = dirname(STATS_FILE);
    if (!is_dir($dir)) {
        @mkdir($dir, 0775, true);
    }
    $lock = @fopen(STATS_LOCK_FILE, 'c');
    if ($lock === false) {
        return null;
    }
    $temporary = null;
    try {
        if (!flock($lock, LOCK_EX)) {
            return null;
        }
        $raw = @file_get_contents(STATS_FILE);
        $cur = ($raw !== false && $raw !== '') ? json_decode($raw, true) : null;
        $base = stats_defaults();
        if (is_array($cur)) {
            foreach ($base as $k => $_) {
                if (isset($cur[$k]) && is_numeric($cur[$k])) {
                    $base[$k] = (int) $cur[$k];
                }
            }
        }
        foreach ($changes as $k => $delta) {
            if (array_key_exists($k, $base)) {
                $base[$k] = max(0, $base[$k] + (int) $delta);
            }
        }
        $encoded = json_encode($base, JSON_PRETTY_PRINT);
        if ($encoded === false) {
            return null;
        }
        $temporary = @tempnam($dir, '.stats-');
        if ($temporary === false) {
            $temporary = null;
            return null;
        }
        $written = @file_put_contents($temporary, $encoded);
        if ($written === false || $written !== strlen($encoded)
                || !@rename($temporary, STATS_FILE)) {
            return null;
        }
        $temporary = null;
        return $base;
    } finally {
        if ($temporary !== null && is_file($temporary)) {
            @unlink($temporary);
        }
        flock($lock, LOCK_UN);
        fclose($lock);
    }
}

/** Real number of counted downloads. */
function download_count(): int
{
    return (int) stats_read()['downloads'];
}

/** Real rating aggregate: ['avg' => float (1 decimal), 'count' => int]. */
function rating_stats(): array
{
    $s = stats_read();
    $count = (int) $s['rating_count'];
    $sum = (int) $s['rating_sum'];
    return [
        'avg'   => $count > 0 ? round($sum / $count, 1) : 0.0,
        'count' => $count,
    ];
}

/** Whether this visitor already submitted a rating (cookie-based). */
function already_rated(): bool
{
    if (!isset($_COOKIE['mcpc_rated'])) {
        return false;
    }
    $value = filter_var($_COOKIE['mcpc_rated'], FILTER_VALIDATE_INT);
    return $value !== false && $value >= 1 && $value <= 5;
}
