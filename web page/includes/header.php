<?php
/**
 * Shared <head> + site header / navigation.
 *
 * Pages set these before including this file:
 *   $page_title      (string)  — <title> text (without site suffix)
 *   $page_desc       (string)  — meta description (unique per page)
 *   $page_id         (string)  — active nav id: features|screens|docs|download|changelog
 *   $canonical_path  (string)  — page path for canonical/hreflang ('' = home)
 *   $structured_data (array)   — optional JSON-LD payload (output in <head>)
 *   $page_modified    (string)  — optional ISO date for social/search metadata
 */

declare(strict_types=1);

if (!defined('SITE_NAME')) {
    require __DIR__ . '/config.php';
}
require_once __DIR__ . '/i18n.php';

if (!headers_sent()) {
    header('X-Content-Type-Options: nosniff');
    header('Referrer-Policy: strict-origin-when-cross-origin');
    header('Permissions-Policy: camera=(), microphone=(), geolocation=()');
}

$lang      = current_lang();
$other     = other_lang();
$page_title = $page_title ?? SITE_NAME;
$page_desc  = $page_desc  ?? t('site_tagline');
$page_id    = $page_id    ?? '';
$canonical_path  = $canonical_path  ?? '';
$structured_data = $structured_data ?? null;
$page_modified = $page_modified ?? RELEASE_DATE;
$full_title = $page_title === SITE_NAME
    ? SITE_NAME . ' — ' . t('site_tagline')
    : $page_title . ' · ' . SITE_NAME;

// Canonical + hreflang. Bare URL = Turkish (default); EN variant carries
// ?lang=en. Each language variant self-references its own canonical, so both
// are independently discoverable while ?lang=tr/cookie dupes fold into the
// bare URL.
$canon_base = SITE_URL . '/' . ($canonical_path === 'index.php' ? '' : ltrim($canonical_path, '/'));
$canon_tr   = $canon_base;
$canon_en   = $canon_base . (strpos($canon_base, '?') === false ? '?' : '&') . 'lang=en';
$canon_self = ($lang === 'en') ? $canon_en : $canon_tr;
$og_locale  = ($lang === 'en') ? 'en_US' : 'tr_TR';
$og_alt     = ($lang === 'en') ? 'tr_TR' : 'en_US';

$site_structured_data = [
    '@context' => 'https://schema.org',
    '@graph' => [
        [
            '@type' => 'Organization',
            '@id' => SITE_URL . '/#organization',
            'name' => 'MCP-CORE Studio',
            'url' => SITE_URL . '/',
            'logo' => [
                '@type' => 'ImageObject',
                'url' => SITE_URL . '/assets/icons/icon-256.png',
                'width' => 256,
                'height' => 256,
            ],
            'email' => CONTACT_EMAIL,
        ],
        [
            '@type' => 'WebSite',
            '@id' => SITE_URL . '/#website',
            'url' => SITE_URL . '/',
            'name' => SITE_NAME,
            'description' => t('meta_home'),
            'publisher' => ['@id' => SITE_URL . '/#organization'],
            'inLanguage' => ['tr', 'en'],
        ],
    ],
];

/** Keep the current language on a link. */
function nav_href(string $path): string
{
    $hash_pos = strpos($path, '#');
    if ($hash_pos !== false) {
        $page = substr($path, 0, $hash_pos);
        $fragment = substr($path, $hash_pos);
        $current = basename(strtok($_SERVER['SCRIPT_NAME'] ?? 'index.php', '?'));
        if ($current === 'index.php' && ($page === '' || basename($page) === 'index.php')) {
            return $fragment;
        }
    }
    return lang_link($path, current_lang());
}

$nav = [
    ['id' => 'features',  'href' => 'index.php#features',  'label' => 'nav_features'],
    ['id' => 'screens',   'href' => 'index.php#screens',   'label' => 'nav_screens'],
    ['id' => 'docs',      'href' => 'docs.php',            'label' => 'nav_docs'],
    ['id' => 'download',  'href' => 'index.php#download',  'label' => 'nav_download'],
    ['id' => 'changelog', 'href' => 'changelog.php',       'label' => 'nav_changelog'],
];

// Language toggle preserves the current page + path/fragment.
$self = strtok($_SERVER['REQUEST_URI'] ?? '/', '?');
$toggle_href = $self . '?lang=' . $other;
?><!DOCTYPE html>
<html lang="<?= htmlspecialchars($lang, ENT_QUOTES) ?>">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="index, follow">
    <meta name="author" content="MCP-CORE Studio">
    <meta name="application-name" content="<?= SITE_NAME ?>">
    <meta name="color-scheme" content="dark">
    <meta name="format-detection" content="telephone=no">
    <title><?= htmlspecialchars($full_title, ENT_QUOTES) ?></title>
    <meta name="description" content="<?= htmlspecialchars($page_desc, ENT_QUOTES) ?>">

    <link rel="canonical" href="<?= htmlspecialchars($canon_self, ENT_QUOTES) ?>">
    <link rel="alternate" hreflang="tr" href="<?= htmlspecialchars($canon_tr, ENT_QUOTES) ?>">
    <link rel="alternate" hreflang="en" href="<?= htmlspecialchars($canon_en, ENT_QUOTES) ?>">
    <link rel="alternate" hreflang="x-default" href="<?= htmlspecialchars($canon_tr, ENT_QUOTES) ?>">

    <meta property="og:type" content="website">
    <meta property="og:site_name" content="<?= SITE_NAME ?>">
    <meta property="og:title" content="<?= htmlspecialchars($full_title, ENT_QUOTES) ?>">
    <meta property="og:description" content="<?= htmlspecialchars($page_desc, ENT_QUOTES) ?>">
    <meta property="og:url" content="<?= htmlspecialchars($canon_self, ENT_QUOTES) ?>">
    <meta property="og:image" content="<?= SITE_URL ?>/assets/img/og-mcp-core-personal-2.1.2.png">
    <meta property="og:image:secure_url" content="<?= SITE_URL ?>/assets/img/og-mcp-core-personal-2.1.2.png">
    <meta property="og:image:alt" content="<?= et('og_image_alt') ?>">
    <meta property="og:image:type" content="image/png">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta property="og:locale" content="<?= $og_locale ?>">
    <meta property="og:locale:alternate" content="<?= $og_alt ?>">
    <meta property="og:updated_time" content="<?= htmlspecialchars($page_modified, ENT_QUOTES) ?>">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="<?= htmlspecialchars($full_title, ENT_QUOTES) ?>">
    <meta name="twitter:description" content="<?= htmlspecialchars($page_desc, ENT_QUOTES) ?>">
    <meta name="twitter:image" content="<?= SITE_URL ?>/assets/img/og-mcp-core-personal-2.1.2.png">
    <meta name="twitter:image:alt" content="<?= et('og_image_alt') ?>">

    <meta name="theme-color" content="#0b0f17">
    <link rel="icon" type="image/png" sizes="32x32" href="<?= url('assets/icons/icon-32.png') ?>">
    <link rel="apple-touch-icon" href="<?= url('assets/icons/icon-256.png') ?>">
    <link rel="stylesheet" href="<?= url('assets/css/app.css?v=' . rawurlencode(APP_VERSION)) ?>">
    <script type="application/ld+json"><?= json_encode(
        $site_structured_data,
        JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_HEX_TAG
    ) ?></script>
    <?php if ($structured_data !== null): ?>
    <script type="application/ld+json"><?= json_encode(
        $structured_data,
        JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_HEX_TAG
    ) ?></script>
    <?php endif; ?>
</head>
<body>
<a class="skip" href="#main"><?= et('skip_to') ?></a>
<header class="site-header">
    <div class="container header-inner">
        <a class="brand" href="<?= nav_href('index.php') ?>">
            <img class="brand-logo" src="<?= url('assets/icons/icon-256.png') ?>"
                 width="28" height="28" alt="">
            <span class="brand-name">MCP-CORE <span class="brand-soft">Personal</span></span>
        </a>
        <button class="nav-toggle" id="nav-toggle" type="button"
                aria-label="<?= et('nav_menu') ?>" aria-expanded="false"
                aria-controls="site-nav">
            <span></span><span></span><span></span>
        </button>
        <nav class="site-nav" id="site-nav" aria-label="<?= et('nav_primary') ?>">
            <?php foreach ($nav as $item): ?>
                <a href="<?= nav_href($item['href']) ?>"
                   class="<?= $page_id === $item['id'] ? 'active' : '' ?>"
                   <?= $page_id === $item['id'] ? 'aria-current="page"' : '' ?>>
                    <?= et($item['label']) ?>
                </a>
            <?php endforeach; ?>
            <a class="lang-switch" href="<?= htmlspecialchars($toggle_href, ENT_QUOTES) ?>"
               rel="nofollow"><?= strtoupper($other) ?></a>
            <a class="btn btn-sm nav-cta" href="<?= nav_href('index.php#download') ?>">
                <?= et('nav_download') ?>
            </a>
        </nav>
    </div>
</header>
<main id="main">
