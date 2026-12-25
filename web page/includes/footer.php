</main>
<footer class="site-footer">
    <div class="container footer-grid">
        <div class="footer-brand">
            <a class="brand" href="<?= nav_href('index.php') ?>">
                <img class="brand-logo" src="<?= url('assets/icons/icon-256.png') ?>"
                     width="26" height="26" alt="">
                <span class="brand-name">MCP-CORE <span class="brand-soft">Personal</span></span>
            </a>
            <p class="footer-tagline"><?= et('footer_tagline') ?></p>
        </div>
        <div class="footer-col">
            <h4><?= et('footer_product') ?></h4>
            <a href="<?= nav_href('index.php#features') ?>"><?= et('nav_features') ?></a>
            <a href="<?= nav_href('index.php#screens') ?>"><?= et('nav_screens') ?></a>
            <a href="<?= nav_href('index.php#download') ?>"><?= et('nav_download') ?></a>
        </div>
        <div class="footer-col">
            <h4><?= et('footer_resources') ?></h4>
            <a href="<?= nav_href('docs.php') ?>"><?= et('nav_docs') ?></a>
            <a href="<?= nav_href('changelog.php') ?>"><?= et('nav_changelog') ?></a>
            <a href="<?= nav_href('privacy.php') ?>"><?= et('footer_privacy') ?></a>
            <a href="<?= GITHUB_URL ?>" rel="noopener"><?= et('footer_source') ?></a>
        </div>
        <div class="footer-col">
            <h4><?= et('footer_contact') ?></h4>
            <a href="mailto:<?= CONTACT_EMAIL ?>"><?= CONTACT_EMAIL ?></a>
        </div>
    </div>
    <div class="container footer-bottom">
        <span>© <?= date('Y') ?> MCP-CORE Studio. <?= et('footer_rights') ?></span>
        <span class="footer-ver">v<?= APP_VERSION ?></span>
    </div>
</footer>
<script src="<?= url('assets/js/app.js?v=' . rawurlencode(APP_VERSION)) ?>" defer></script>
</body>
</html>
