<?php
require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/i18n.php';

$page_title = t('pr_title');
$page_desc  = t('meta_privacy');
$page_id    = '';
$canonical_path = 'privacy.php';
$page_modified = RELEASE_DATE;
$structured_data = breadcrumb_schema($page_title, $canonical_path);

function pick(array $pair): string
{
    return $pair[current_lang()] ?? $pair['en'];
}

/** Simple, accurate privacy points. No enterprise/compliance claims. */
$points = [
    ['tr' => 'MCP-CORE Personal yerel bir kişisel uygulamadır; MCP’ler, kimlik bilgileri, ayarlar ve geçmiş varsayılan olarak Windows hesabınıza özel LocalAppData dizininde tutulur.',
     'en' => 'MCP-CORE Personal is a local personal app; MCPs, credentials, settings and history stay in your Windows account’s private LocalAppData directory by default.'],
    ['tr' => 'Bu web sitesi ürün bilgisi, indirme bağlantıları ve güncelleme verisi (latest.json) sunar.',
     'en' => 'This website provides product information, download links and update metadata (latest.json).'],
    ['tr' => 'İndirme için bir kullanıcı hesabı gerekmez.',
     'en' => 'No user account is required for downloads.'],
    ['tr' => 'Site, gerçek indirme sayısını ve toplam kullanıcı puanını hesaplamak için yalnız toplu sayaçlar tutar. Puan verdikten sonra yinelenen oyu önlemek için tarayıcınıza bir çerez yazılır.',
     'en' => 'The site keeps aggregate counters only for real downloads and the overall user rating. After you rate the app, a cookie is stored in your browser to prevent duplicate votes.'],
    ['tr' => 'Sürüm kontrolü yapıldığında masaüstü uygulaması güncelleme verisini almak için web sitesine bağlanabilir.',
     'en' => 'When checking for updates, the desktop app may connect to the website to fetch update metadata.'],
    ['tr' => 'Sorularınız için: ' . CONTACT_EMAIL,
     'en' => 'For questions: ' . CONTACT_EMAIL],
];

include __DIR__ . '/includes/header.php';
?>

<section class="page-head">
    <div class="container narrow">
        <nav class="breadcrumbs" aria-label="<?= et('breadcrumb_nav') ?>">
            <a href="<?= nav_href('index.php') ?>"><?= et('breadcrumb_home') ?></a>
            <span aria-hidden="true">/</span>
            <span aria-current="page"><?= et('pr_title') ?></span>
        </nav>
        <h1 class="section-title"><?= et('pr_title') ?></h1>
        <p class="section-sub"><?= et('pr_sub') ?></p>
    </div>
</section>

<section class="section">
    <div class="container narrow">
        <ul class="privacy-list">
            <?php foreach ($points as $p): ?>
                <li><?= htmlspecialchars(pick($p), ENT_QUOTES) ?></li>
            <?php endforeach; ?>
        </ul>
    </div>
</section>

<?php include __DIR__ . '/includes/footer.php'; ?>
