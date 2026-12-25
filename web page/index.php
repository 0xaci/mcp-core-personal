<?php
require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/i18n.php';
require __DIR__ . '/includes/stats.php';

$page_title = t('seo_home_title');
$page_desc  = t('meta_home');
$page_id    = '';
$canonical_path = 'index.php';
$page_modified = RELEASE_DATE;

// Real, live values (data/stats.json): actual downloads + actual visitor votes.
$rating    = rating_stats();
$downloads = download_count();

// JSON-LD: SoftwareApplication (free Windows app). aggregateRating is added
// ONLY when there are real votes, so the schema never claims a fake rating.
$structured_data = [
    '@context'        => 'https://schema.org',
    '@type'           => 'SoftwareApplication',
    '@id'             => SITE_URL . '/#software',
    'name'            => SITE_NAME,
    'operatingSystem' => 'Windows 10/11 x64',
    'applicationCategory' => 'DeveloperApplication',
    'softwareVersion' => STABLE_VERSION,
    'url'             => SITE_URL . '/',
    'downloadUrl'     => DOWNLOAD_URL,
    'softwareHelp'    => SITE_URL . '/docs.php',
    'releaseNotes'    => SITE_URL . '/changelog.php#v' . str_replace('.', '-', STABLE_VERSION),
    'image'           => SITE_URL . '/assets/icons/icon-256.png',
    'screenshot'      => array_map(
        static fn(array $screen): string =>
            SITE_URL . '/assets/img/screens/' . $screen['file'],
        SCREENS
    ),
    'description'     => t('meta_home'),
    'inLanguage'      => ['tr', 'en'],
    'isAccessibleForFree' => true,
    'license'         => GITHUB_URL . '/blob/main/LICENSE.txt',
    'fileSize'        => FILE_SIZE_TEXT,
    'softwareRequirements' => t('req_os') . '; ' . t('req_window'),
    'featureList' => array_map(
        static fn(array $feature): string => t($feature['key']),
        FEATURES
    ),
    'offers'          => [
        '@type'         => 'Offer',
        'price'         => '0',
        'priceCurrency' => 'USD',
    ],
    'publisher'       => ['@id' => SITE_URL . '/#organization'],
    'author'          => ['@id' => SITE_URL . '/#organization'],
];
if ($rating['count'] > 0) {
    $structured_data['aggregateRating'] = [
        '@type'       => 'AggregateRating',
        'ratingValue' => (string) $rating['avg'],
        'ratingCount' => $rating['count'],
        'bestRating'  => (string) RATING_MAX,
        'worstRating' => '1',
    ];
}

/** Render N filled + (max-N) empty stars for a read display. */
function star_row(float $avg, int $max = RATING_MAX): string
{
    $filled = (int) round($avg);
    $out = '';
    for ($i = 1; $i <= $max; $i++) {
        $out .= $i <= $filled ? '★' : '☆';
    }
    return $out;
}

/** Minimal inline SVG icon set (stroke-based, inherits currentColor). */
function icon(string $name): string
{
    $p = [
        'search'  => '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
        'install' => '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/>',
        'gateway' => '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 7h.01M7 17h.01"/>',
        'link'    => '<path d="M9 15 15 9"/><path d="M11 6.5 13 4.5a4 4 0 0 1 6 6l-2 2"/><path d="M13 17.5 11 19.5a4 4 0 0 1-6-6l2-2"/>',
        'history' => '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 4v4h4"/><path d="M12 8v4l3 2"/>',
        'runtime' => '<path d="m8 9-3 3 3 3"/><path d="m16 9 3 3-3 3"/><path d="M13 6 11 18"/>',
        'backup'  => '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
        'update'  => '<path d="M21 12a9 9 0 1 1-2.6-6.3"/><path d="M21 4v5h-5"/>',
        'shield'  => '<path d="M12 3 5 6v5c0 4.7 2.8 8 7 10 4.2-2 7-5.3 7-10V6l-7-3Z"/><path d="m9 12 2 2 4-5"/>',
        'check'   => '<circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/>',
        'flow'    => '<path d="M6 4v12a3 3 0 0 0 3 3h9"/><path d="m14 15 4 4-4 4"/><circle cx="6" cy="4" r="2"/>',
    ];
    $body = $p[$name] ?? '';
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
         . 'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" '
         . 'aria-hidden="true">' . $body . '</svg>';
}

include __DIR__ . '/includes/header.php';
?>

<!-- ===================== HERO ===================== -->
<section class="hero" aria-labelledby="hero-title">
    <div class="container hero-inner">
        <span class="pill"><?= et('hero_badge') ?></span>
        <div class="version-chip">
            <span><?= et('hero_version_label') ?></span>
            <strong>v<?= APP_VERSION ?></strong>
        </div>
        <h1 class="hero-title" id="hero-title"><?= et('hero_title') ?></h1>
        <p class="hero-sub"><?= et('hero_sub') ?></p>
        <div class="hero-cta">
            <a class="btn btn-primary" href="<?= url('download.php') ?>" rel="nofollow">
                <?= et('hero_cta') ?>
            </a>
            <a class="btn btn-ghost" href="<?= nav_href('index.php#flow') ?>">
                <?= et('hero_cta2') ?>
            </a>
        </div>
        <ul class="hero-trust" aria-label="<?= et('value_title') ?>">
            <li><?= et('trust_local') ?></li>
            <li><?= et('trust_private') ?></li>
            <li><?= et('trust_verified') ?></li>
        </ul>
        <div class="hero-proof">
            <div class="proof-item rating-proof" id="rating"
                 data-avg="<?= htmlspecialchars((string) $rating['avg'], ENT_QUOTES) ?>"
                 data-count="<?= (int) $rating['count'] ?>"
                 data-rated="<?= already_rated() ? (int) $_COOKIE['mcpc_rated'] : '' ?>"
                 data-rate-url="<?= url('rate.php') ?>"
                 data-label-votes="<?= et('rating_votes') ?>"
                 data-label-thanks="<?= et('rate_thanks') ?>">
                <span class="stars-input" role="group" aria-label="<?= et('rate_prompt') ?>">
                    <?php for ($i = 1; $i <= RATING_MAX; $i++): ?>
                        <button type="button" class="star-btn" data-value="<?= $i ?>"
                                aria-label="<?= $i ?>/<?= RATING_MAX ?>"
                                aria-pressed="false">★</button>
                    <?php endfor; ?>
                </span>
                <span class="rating-meta">
                    <?php if ($rating['count'] > 0): ?>
                        <strong><?= htmlspecialchars((string) $rating['avg'], ENT_QUOTES) ?>/<?= RATING_MAX ?></strong>
                        · <?= (int) $rating['count'] ?> <?= et('rating_votes') ?>
                    <?php else: ?>
                        <?= et('rate_first') ?>
                    <?php endif; ?>
                </span>
            </div>
            <div class="proof-item">
                <strong><?= metric_number($downloads) ?></strong>
                <span><?= et('downloads_label') ?></span>
            </div>
        </div>
        <div class="hero-flow">
            <span><?= et('step_discover') ?></span><i>→</i>
            <span><?= et('step_install') ?></span><i>→</i>
            <span><?= et('step_connect') ?></span><i>→</i>
            <span><?= et('step_monitor') ?></span>
        </div>
    </div>
</section>

<!-- ===================== 2.1 RELEASE ===================== -->
<section class="release-strip" aria-labelledby="release-title">
    <div class="container release-strip-inner">
        <div>
            <span class="section-kicker">v<?= APP_VERSION ?></span>
            <h2 id="release-title"><?= et('release_title') ?></h2>
            <p><?= et('release_text') ?></p>
        </div>
        <a class="btn btn-ghost" href="<?= nav_href('changelog.php') ?>#v2-1-1">
            <?= et('release_link') ?>
        </a>
    </div>
</section>

<!-- ===================== SUMMARY ===================== -->
<section class="section" aria-labelledby="summary-title">
    <div class="container narrow center">
        <h2 class="section-title" id="summary-title"><?= et('summary_title') ?></h2>
        <p class="section-lead"><?= et('summary_text') ?></p>
    </div>
</section>

<!-- ===================== VALUE ===================== -->
<section class="section section-value" id="why" aria-labelledby="value-title">
    <div class="container">
        <span class="section-kicker center"><?= et('hero_badge') ?></span>
        <h2 class="section-title center" id="value-title"><?= et('value_title') ?></h2>
        <p class="section-sub center"><?= et('value_sub') ?></p>
        <div class="value-grid">
            <?php foreach (VALUE_PROPS as $value): ?>
                <article class="value-card">
                    <span class="value-icon"><?= icon($value['icon']) ?></span>
                    <h3><?= et($value['key']) ?></h3>
                    <p><?= et($value['key'] . '_d') ?></p>
                </article>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<!-- ===================== 4-STEP FLOW ===================== -->
<section class="section section-alt" id="flow" aria-labelledby="flow-title">
    <div class="container">
        <h2 class="section-title center" id="flow-title"><?= et('flow_title') ?></h2>
        <div class="steps">
            <?php foreach (STEPS as $s): ?>
                <div class="step-card">
                    <span class="step-n"><?= $s['n'] ?></span>
                    <h3><?= et($s['key']) ?></h3>
                    <p><?= et($s['key'] . '_d') ?></p>
                </div>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<!-- ===================== FEATURES ===================== -->
<section class="section" id="features" aria-labelledby="features-title">
    <div class="container">
        <h2 class="section-title center" id="features-title"><?= et('features_title') ?></h2>
        <div class="cards">
            <?php foreach (FEATURES as $f): ?>
                <div class="card feature-card">
                    <span class="feature-icon"><?= icon($f['icon']) ?></span>
                    <h3><?= et($f['key']) ?></h3>
                    <p><?= et($f['key'] . '_d') ?></p>
                </div>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<!-- ===================== SCREENS ===================== -->
<section class="section section-alt" id="screens" aria-labelledby="screens-title">
    <div class="container">
        <h2 class="section-title center" id="screens-title"><?= et('screens_title') ?></h2>
        <p class="section-sub center"><?= et('screens_sub') ?></p>
        <div class="shots">
            <?php foreach (SCREENS as $sc):
                $img   = 'assets/img/screens/' . $sc['file'];
                $abs   = __DIR__ . '/' . $img;
                $title = t($sc['key']);
                $desc  = t($sc['key'] . '_d');
            ?>
                <figure class="shot">
                    <div class="shot-frame">
                        <?php if (is_file($abs)): ?>
                            <img src="<?= url($img) ?>" loading="lazy" decoding="async"
                                 width="1600" height="1000"
                                 alt="<?= htmlspecialchars($title . ' — ' . $desc, ENT_QUOTES) ?>">
                        <?php else: ?>
                            <div class="shot-placeholder" aria-hidden="true">
                                <span><?= htmlspecialchars($title, ENT_QUOTES) ?></span>
                                <small><?= htmlspecialchars($sc['file'], ENT_QUOTES) ?></small>
                            </div>
                        <?php endif; ?>
                    </div>
                    <figcaption>
                        <strong><?= htmlspecialchars($title, ENT_QUOTES) ?></strong>
                        <span><?= htmlspecialchars($desc, ENT_QUOTES) ?></span>
                    </figcaption>
                </figure>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<!-- ===================== DOWNLOAD ===================== -->
<section class="section" id="download" aria-labelledby="download-title">
    <div class="container">
        <h2 class="section-title center" id="download-title"><?= et('download_title') ?></h2>
        <p class="section-sub center"><?= et('download_sub') ?></p>
        <div class="download-grid">
            <div class="card download-card">
                <div class="dl-os">
                    <span class="dl-os-name">Windows</span>
                    <span class="badge badge-on"><?= et('dl_winonly') ?></span>
                </div>
                <dl class="dl-meta">
                    <dt><?= et('dl_version') ?></dt><dd><?= STABLE_VERSION ?></dd>
                    <dt><?= et('dl_platform') ?></dt><dd><?= PLATFORM ?></dd>
                    <dt><?= et('dl_installer') ?></dt><dd class="mono"><?= INSTALLER_FILE ?></dd>
                    <dt><?= et('dl_date') ?></dt><dd><?= STABLE_RELEASE_DATE ?></dd>
                    <dt><?= et('dl_size') ?></dt><dd class="mono"><?= FILE_SIZE_TEXT ?></dd>
                    <dt><?= et('dl_sha') ?></dt><dd class="mono sha"><?= SHA256_TEXT ?></dd>
                </dl>
                <div class="dl-actions">
                    <a class="btn btn-primary" href="<?= url('download.php') ?>" rel="nofollow"><?= et('dl_button') ?></a>
                    <a class="btn btn-ghost" href="<?= nav_href('changelog.php') ?>#v2-1-1">
                        <?= et('dl_changelog') ?>
                    </a>
                </div>
                <p class="release-pending"><?= et('dl_release_pending') ?></p>
                <div class="download-counter" aria-label="<?= et('downloads_label') ?>">
                    <span><?= et('dl_downloads') ?></span>
                    <strong><?= metric_number($downloads) ?> <?= et('download_count_label') ?></strong>
                </div>
            </div>
            <div class="card req-card">
                <h3><?= et('req_title') ?></h3>
                <ul class="req-list">
                    <li><?= et('req_os') ?></li>
                    <li><?= et('req_window') ?></li>
                    <li><?= et('req_net') ?></li>
                    <li><?= et('req_runtime') ?></li>
                </ul>
                <div class="soon">
                    <span class="badge"><?= et('dl_soon') ?></span> macOS · Linux
                </div>
            </div>
        </div>
    </div>
</section>

<!-- ===================== FAQ ===================== -->
<section class="section section-alt" id="faq" aria-labelledby="faq-title">
    <div class="container narrow">
        <h2 class="section-title center" id="faq-title"><?= et('faq_title') ?></h2>
        <div class="faq">
            <?php foreach (FAQS as $f): ?>
                <details class="faq-item">
                    <summary><?= et($f . '_q') ?></summary>
                    <p><?= et($f . '_a') ?></p>
                </details>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<!-- ===================== FINAL CTA ===================== -->
<section class="section final-cta" aria-labelledby="cta-title">
    <div class="container">
        <div class="cta-panel">
            <div>
                <span class="section-kicker">Windows 10/11 · x64</span>
                <h2 id="cta-title"><?= et('cta_title') ?></h2>
                <p><?= et('cta_text') ?></p>
            </div>
            <div class="cta-actions">
                <a class="btn btn-primary" href="<?= url('download.php') ?>" rel="nofollow">
                    <?= et('cta_download') ?>
                </a>
                <a class="btn btn-ghost" href="<?= nav_href('docs.php') ?>">
                    <?= et('cta_docs') ?>
                </a>
            </div>
        </div>
    </div>
</section>

<?php include __DIR__ . '/includes/footer.php'; ?>
