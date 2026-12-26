<?php
/**
 * MCP-CORE Personal — site configuration.
 *
 * Single source of truth for version, download metadata and shared
 * structural data (nav, features, steps, screenshots, faq). No database.
 * Keep this in sync with /downloads/mcp-core-personal/latest.json.
 */

declare(strict_types=1);

// -- Product / release ------------------------------------------------------
const SITE_NAME      = 'MCP-CORE Personal';
const SITE_URL       = 'https://mcpcorestudio.com';
// Product/docs version and public download channel.
const APP_VERSION    = '2.1.2';
const RELEASE_DATE   = '2026-12-26';
const PLATFORM       = 'Windows 10/11 x64';
const STABLE_VERSION = '2.1.2';
const STABLE_RELEASE_DATE = '2026-12-26';
// Must match the actual file in downloads/mcp-core-personal/ (case-sensitive
// on Linux/cPanel) and latest.json's download_url.
const INSTALLER_FILE = 'MCP-CORE-Personal-Setup-2.1.2.exe';
const DOWNLOAD_URL   = SITE_URL . '/downloads/mcp-core-personal/' . INSTALLER_FILE;
const LATEST_JSON    = SITE_URL . '/downloads/mcp-core-personal/latest.json';
const CONTACT_EMAIL  = 'info@mcpcorestudio.com';
const GITHUB_URL     = 'https://github.com/0xaci/mcp-core-personal';

// Real values of the published 2.1.2 installer. This release is intentionally
// unsigned; its integrity is published with SHA-256 instead of being described
// as Authenticode-signed. Keep these fields in sync with latest.json.
const FILE_SIZE_TEXT = '24.8 MB';
const SHA256_TEXT    = '99cc63683cd1f4d8cc438eeb138a8d631a74a4f863e5f9a37250746d7130547a';

// Max stars for the rating widget. The download count and the rating average
// are REAL, live values from data/stats.json (see includes/stats.php) — driven
// by actual downloads (download.php) and actual visitor votes (rate.php). They
// are not hardcoded metrics.
const RATING_MAX = 5;

/**
 * Resolve a page-relative path to the site root.
 * All pages live at the web root, so this is currently a passthrough; it
 * exists so links stay correct if the site is later moved to a subfolder.
 */
function url(string $path = ''): string
{
    return '/' . ltrim($path, '/');
}

/** Build an internal link that preserves the active language. */
function lang_link(string $path, string $lang): string
{
    $fragment = '';
    $hash_pos = strpos($path, '#');
    if ($hash_pos !== false) {
        $fragment = substr($path, $hash_pos);
        $path = substr($path, 0, $hash_pos);
    }

    if ($lang === 'tr') {
        return url($path . $fragment);
    }

    $sep = (strpos($path, '?') === false) ? '?' : '&';
    return url($path . $sep . 'lang=' . $lang . $fragment);
}

/** Locale-aware exact number for public counters (real, not inflated). */
function metric_number(int $value): string
{
    $thousands = current_lang() === 'tr' ? '.' : ',';
    return number_format($value, 0, '', $thousands);
}

/** Schema.org breadcrumb data for a root-level public page. */
function breadcrumb_schema(string $label, string $path): array
{
    $localized_home = lang_link('index.php', current_lang());
    $localized_page = lang_link($path, current_lang());
    return [
        '@context' => 'https://schema.org',
        '@type' => 'BreadcrumbList',
        'itemListElement' => [
            [
                '@type' => 'ListItem',
                'position' => 1,
                'name' => t('breadcrumb_home'),
                'item' => SITE_URL . $localized_home,
            ],
            [
                '@type' => 'ListItem',
                'position' => 2,
                'name' => $label,
                'item' => SITE_URL . $localized_page,
            ],
        ],
    ];
}

/**
 * Structural data shared by pages. Text labels are translation KEYS resolved
 * through includes/i18n.php (t()), so every visible string is TR + EN.
 */

/** Homepage feature cards (icon + title/desc translation keys). */
const FEATURES = [
    ['icon' => 'search',  'key' => 'feat_discovery'],
    ['icon' => 'install', 'key' => 'feat_install'],
    ['icon' => 'gateway', 'key' => 'feat_gateway'],
    ['icon' => 'link',    'key' => 'feat_aiapps'],
    ['icon' => 'history', 'key' => 'feat_calls'],
    ['icon' => 'runtime', 'key' => 'feat_runtime'],
    ['icon' => 'backup',  'key' => 'feat_backup'],
    ['icon' => 'update',  'key' => 'feat_updates'],
];

/** Product differentiators used by the trust/value section. */
const VALUE_PROPS = [
    ['icon' => 'shield', 'key' => 'value_private'],
    ['icon' => 'check',  'key' => 'value_verified'],
    ['icon' => 'flow',   'key' => 'value_control'],
];

/** Four-step flow (Discover -> Install -> Connect -> Monitor). */
const STEPS = [
    ['n' => '1', 'key' => 'step_discover'],
    ['n' => '2', 'key' => 'step_install'],
    ['n' => '3', 'key' => 'step_connect'],
    ['n' => '4', 'key' => 'step_monitor'],
];

/**
 * Screenshot cards. `file` maps to assets/img/screens/<file>; if the image
 * is missing the frame shows a styled placeholder (see app.css / app.js).
 */
const SCREENS = [
    ['file' => 'dashboard.png',       'key' => 'shot_dashboard'],
    ['file' => 'mcp-search.png',      'key' => 'shot_search'],
    ['file' => 'installed-mcps.png',  'key' => 'shot_installed'],
    ['file' => 'runtime-center.png',  'key' => 'shot_runtime'],
    ['file' => 'ai-apps.png',         'key' => 'shot_aiapps'],
    ['file' => 'gateway.png',         'key' => 'shot_gateway'],
];

/** FAQ entries (question/answer translation keys). */
const FAQS = [
    'faq_free', 'faq_source', 'faq_ai', 'faq_platform', 'faq_data', 'faq_runtimes', 'faq_apps',
    'faq_manual', 'faq_security', 'faq_update',
];
