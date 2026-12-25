<?php
/**
 * MCP-CORE Personal — minimal i18n.
 *
 * Language is chosen via ?lang=tr|en and remembered in a cookie. Default TR.
 * Every visible string exists in both languages. t('key') returns the string
 * for the active language (falls back to the key if missing).
 */

declare(strict_types=1);

const SUPPORTED_LANGS = ['tr', 'en'];
const DEFAULT_LANG    = 'tr';

function current_lang(): string
{
    static $lang = null;
    if ($lang !== null) {
        return $lang;
    }
    $req = isset($_GET['lang']) ? strtolower((string) $_GET['lang']) : '';
    if (in_array($req, SUPPORTED_LANGS, true)) {
        $lang = $req;
        setcookie('lang', $lang, [
            'expires'  => time() + 60 * 60 * 24 * 365,
            'path'     => '/',
            'samesite' => 'Lax',
        ]);
        return $lang;
    }
    $cookie = isset($_COOKIE['lang']) ? strtolower((string) $_COOKIE['lang']) : '';
    $lang = in_array($cookie, SUPPORTED_LANGS, true) ? $cookie : DEFAULT_LANG;
    return $lang;
}

function other_lang(): string
{
    return current_lang() === 'tr' ? 'en' : 'tr';
}

/** Translate a key for the active language. */
function t(string $key): string
{
    $strings = i18n_strings();
    $lang = current_lang();
    if (isset($strings[$lang][$key])) {
        return $strings[$lang][$key];
    }
    if (isset($strings[DEFAULT_LANG][$key])) {
        return $strings[DEFAULT_LANG][$key];
    }
    return $key;
}

/** Escape + translate (convenience for HTML output). */
function et(string $key): string
{
    return htmlspecialchars(t($key), ENT_QUOTES, 'UTF-8');
}

function i18n_strings(): array
{
    static $s = null;
    if ($s !== null) {
        return $s;
    }

    $s = [];

    // ===================== TURKISH =====================
    $s['tr'] = [
        // meta / nav
        'site_tagline'   => 'Kişisel MCP kontrol merkezi',
        'seo_home_title' => 'Windows için Yerel MCP Yöneticisi',
        'meta_home'      => 'Windows’ta MCP server’larını keşfedin, doğrulayarak kurun ve güncelleyin; Claude, Cursor, VS Code, Codex ile ChatGPT’ye hızlı, 404’e dayanıklı tek yerel gateway üzerinden bağlayın.',
        'meta_docs'      => 'MCP-CORE Personal dokümantasyonu: kurulum, runtime yönetimi, MCP kurma, Claude/Cursor/VS Code/Codex bağlama, gateway ve public URL, tool çağrıları, yedekleme, veri konumları, güncelleme ve sorun giderme.',
        'meta_changelog' => 'MCP-CORE Personal sürüm notları ve geçmişi. Güncel sürümdeki yenilikler, düzeltmeler ve Windows indirme bağlantısı.',
        'meta_privacy'   => 'MCP-CORE Personal gizlilik: yerel kişisel uygulama; veriler bilgisayarınızda kalır. Web sitesi yalnızca ürün bilgisi, indirme ve güncelleme verisi sunar.',
        'og_image_alt'   => 'MCP-CORE Personal 2.1.1 — Windows için yerel MCP kontrol merkezi',
        'nav_features'   => 'Özellikler',
        'nav_screens'    => 'Ekranlar',
        'nav_docs'       => 'Dokümantasyon',
        'nav_download'   => 'İndir',
        'nav_changelog'  => 'Sürüm Notları',
        'skip_to'        => 'İçeriğe geç',
        'nav_menu'       => 'Menüyü aç veya kapat',
        'nav_primary'    => 'Ana menü',
        'breadcrumb_home'=> 'Ana sayfa',
        'breadcrumb_nav' => 'Sayfa yolu',

        // hero
        'hero_title'     => 'Windows için güvenli ve yerel MCP kontrol merkezi.',
        'hero_sub'       => 'MCP server’larını keşfedin, önce tarayıp doğrulayarak kurun, Claude, Cursor, VS Code, Codex ve ChatGPT’ye tek gateway üzerinden bağlayın. Runtime, güncelleme ve tool çağrıları tek dashboard’da.',
        'hero_cta'       => 'Windows için indir',
        'hero_cta2'      => 'Nasıl çalışır',
        'hero_badge'     => 'Açık kaynak · Yerel · Windows',
        'hero_version_label' => 'Güncel ürün sürümü',
        'trust_local'    => 'Hesap gerektirmez',
        'trust_private'  => 'Veriler bilgisayarınızda kalır',
        'trust_verified' => 'Kurulum ve güncellemeler doğrulanır',
        'rating_label'   => 'Kullanıcı puanı',
        'rating_votes'   => 'puanlama',
        'rate_first'     => 'İlk puanı siz verin',
        'rate_prompt'    => 'Bu uygulamayı puanlayın',
        'rate_thanks'    => 'Puanınız için teşekkürler',
        'downloads_label'=> 'Toplam indirme',
        'download_count_label' => 'indirme',

        // summary
        'summary_title'  => 'MCP-CORE Personal nedir?',
        'summary_text'   => 'Windows için yerel, kişisel bir MCP yöneticisi. Sade bir dashboard ile MCP server’larını keşfeder, tek tıkla kurar, tek bir yerel gateway URL’i ile AI uygulamalarına bağlar ve çalışan tool çağrılarını izlersiniz. Bulutta hesap yok, kurumsal kurulum yok.',

        'release_title'  => '2.1.1 ile çalışan Power-Boost ve hızlı tool çağrıları',
        'release_text'   => 'Power-Boost yöneticisi artık kurucuya dahildir ve uygulamadan açılır. Yerelleştirilmiş MCP hedefleri güvenle bulunur, bozuk uzantılar açıkça tanılanır ve canlı Boost araçları katalog sınırlarında kaybolmaması için öncelikli ilan edilir.',
        'release_link'   => '2.1.1 sürüm notlarını inceleyin',

        'value_title'    => 'Neden MCP-CORE Personal?',
        'value_sub'      => 'MCP araçlarını komut satırı karmaşası olmadan, yerel ve geri alınabilir bir yaşam döngüsüyle yönetin.',
        'value_private'  => 'Yerel ve hesap-özel',
        'value_private_d'=> 'MCP kimlik bilgileri, ayarlar ve geçmiş varsayılan olarak yalnız Windows hesabınızın LocalAppData alanında tutulur.',
        'value_verified' => 'Kurulumdan önce ve sonra doğrulama',
        'value_verified_d'=> 'Runtime ve alan gereksinimleri önceden kontrol edilir; kurulum initialize ve tools/list çağrılarıyla gerçekten sınanır.',
        'value_control'  => 'Geri alınabilir yönetim',
        'value_control_d'=> 'Güncelleme, onarım, yedekleme ve AI istemci bağlantıları güvenli işlem sınırları ve geri alma desteğiyle yönetilir.',

        // steps
        'flow_title'     => 'Dört adımda çalışır',
        'step_discover'  => 'Keşfet',
        'step_discover_d'=> 'Sade kişisel katalogdan MCP server’larını bulun.',
        'step_install'   => 'Kur',
        'step_install_d' => 'Seçtiğiniz MCP’yi tek tıkla yerelde kurun.',
        'step_connect'   => 'Bağla',
        'step_connect_d' => 'AI uygulamalarını tek yerel gateway URL’i ile bağlayın.',
        'step_monitor'   => 'İzle',
        'step_monitor_d' => 'Tool çağrılarını ve durumu tek dashboard’dan izleyin.',

        // features
        'features_title' => 'Öne çıkan özellikler',
        'feat_discovery'   => 'MCP Keşfi',
        'feat_discovery_d' => 'MCP server’larını sade bir kişisel katalogdan bulun.',
        'feat_install'     => 'Basit Kurulum',
        'feat_install_d'   => 'Katalog ve manuel MCP tariflerini önce tarar; runtime ve alanları doğruladıktan sonra kurar.',
        'feat_gateway'     => 'Tek Yerel Gateway',
        'feat_gateway_d'   => 'Tüm MCP’ler için tek bir yerel gateway URL’i.',
        'feat_aiapps'      => 'AI Uygulama Bağlama',
        'feat_aiapps_d'    => 'Claude, Cursor, VS Code, Codex için bağlama yardımcıları.',
        'feat_calls'       => 'Tool Çağrı Geçmişi',
        'feat_calls_d'     => 'Son tool çağrılarını dashboard’dan canlı izleyin.',
        'feat_runtime'     => 'Runtime Yönetimi',
        'feat_runtime_d'   => 'Eksik runtime’ları kurun, mevcutları GUI’den güncelleyin.',
        'feat_backup'      => 'Yedekle / Geri Yükle',
        'feat_backup_d'    => 'Kurulu MCP ve ayarlarınızı yedekleyip geri yükleyin.',
        'feat_updates'     => 'Uygulama Güncellemeleri',
        'feat_updates_d'   => 'Yeni sürüm metadatasını ve SHA-256 değerini denetler; imzalı paketlerde yayıncı doğrulaması da uygular.',

        // screens
        'screens_title'  => 'MCP-CORE Personal arayüzünü görün',
        'screens_sub'    => 'Gerçek uygulama ekranları.',
        'shot_dashboard'   => 'Dashboard',
        'shot_dashboard_d' => 'Yerel MCP durumu, gateway ve son aktiviteler tek ekranda.',
        'shot_search'      => 'MCP Keşfi',
        'shot_search_d'    => 'MCP server’ları sade kişisel katalogdan bulun ve kurun.',
        'shot_installed'   => 'Kurulu MCP’ler',
        'shot_installed_d' => 'Kurulu MCP server’larını başlatın, durdurun ve yönetin.',
        'shot_runtime'     => 'Runtime Merkezi',
        'shot_runtime_d'   => 'Eksik runtime’ları GUI üzerinden kurun ve güncelleyin.',
        'shot_aiapps'      => 'AI Uygulamaları',
        'shot_aiapps_d'    => 'AI uygulamalarını tek yerel gateway ile bağlayın.',
        'shot_gateway'     => 'Yerel Gateway',
        'shot_gateway_d'   => 'Tüm MCP’leriniz için tek yerel gateway URL’i ve olay akışı.',
        'shot_calls'       => 'Tool Çağrıları',
        'shot_calls_d'     => 'Son MCP tool çağrılarını yerel dashboard’dan izleyin.',
        'shot_updates'     => 'Güncelleme Merkezi',
        'shot_updates_d'   => 'Açılışta sürüm kontrolü ve güncelleme bildirimi.',
        'shot_tray'        => 'Tray Simgesi',
        'shot_tray_d'      => 'Pencereyi kapatsanız da uygulama tepside arka planda çalışır.',

        // download
        'download_title'   => 'MCP-CORE Personal’ı indirin',
        'download_sub'     => 'Şu an yalnızca Windows için sunulmaktadır.',
        'dl_version'       => 'Sürüm',
        'dl_platform'      => 'Platform',
        'dl_installer'     => 'Kurulum dosyası',
        'dl_date'          => 'Yayın tarihi',
        'dl_size'          => 'Dosya boyutu',
        'dl_sha'           => 'SHA-256',
        'dl_button'        => 'Windows için indir',
        'dl_changelog'     => 'Sürüm notlarını gör',
        'dl_downloads'     => 'Bugüne kadar indirildi',
        'dl_release_pending' => 'v2.1.1 build ve smoke kontrollerini geçti. Bu kurulum imzasızdır; Windows bir güvenlik uyarısı gösterebilir. Dosya bütünlüğünü aşağıdaki SHA-256 değeriyle doğrulayabilirsiniz.',
        'dl_winonly'       => 'Yalnızca Windows',
        'dl_soon'          => 'Yakında',
        'req_title'        => 'Sistem gereksinimleri',
        'req_os'           => 'Windows 10/11 x64',
        'req_net'          => 'Katalog / runtime indirmeleri için internet bağlantısı',
        'req_window'       => 'Uygulama penceresi için WebView2 ve .NET Masaüstü Runtime (kurulum gerekirse otomatik kurar)',
        'req_runtime'      => 'Bazı runtime’lar gerektiğinde uygulama tarafından kurulabilir',

        // faq
        'faq_title'        => 'Sık sorulan sorular',
        'faq_free_q'       => 'MCP-CORE Personal ücretsiz mi?',
        'faq_free_a'       => 'Evet. MIT lisanslı, ücretsiz bir Windows uygulamasıdır.',
        'faq_source_q'     => 'Kaynak kodu açık mı?',
        'faq_source_a'     => 'Evet. Kaynak kodunun tamamı MIT lisansıyla GitHub’da yayımlanır; inceleyebilir, değiştirebilir ve katkıda bulunabilirsiniz.',
        'faq_ai_q'         => 'Proje yapay zekâ ile mi geliştirildi?',
        'faq_ai_a'         => 'Evet. Kod, testler ve dokümantasyon büyük ölçüde yapay zekâ kodlama asistanlarıyla, insan yönlendirmesi altında geliştirildi.',
        'faq_platform_q'   => 'Hangi platformları destekliyor?',
        'faq_platform_a'   => 'Şu an yalnızca Windows 10/11 (x64). macOS ve Linux planlanmıyor.',
        'faq_data_q'       => 'Verilerim nerede tutulur?',
        'faq_data_a'       => 'Uygulama yereldir; MCP’ler, ayarlar ve geçmiş bilgisayarınızda tutulur. Web sitesi yalnızca ürün bilgisi, indirme ve güncelleme verisi sunar.',
        'faq_runtimes_q'   => 'Runtime’ları ben mi kurmalıyım?',
        'faq_runtimes_a'   => 'Gerektiğinde uygulama Node.js / Python gibi runtime’ları sizin için kurabilir; Runtime Merkezi’nden yönetirsiniz.',
        'faq_apps_q'       => 'Hangi AI uygulamaları destekleniyor?',
        'faq_apps_a'       => 'Uygun olduğunda Claude, Cursor, VS Code, Claude Code, Codex ve ChatGPT gibi MCP destekli uygulamalar.',
        'faq_manual_q'     => 'Katalogda olmayan bir MCP kurulabilir mi?',
        'faq_manual_a'     => 'Evet. Komut, npm/Python paketi, Docker tarifi veya HTTPS server.json URL’i önce kod çalıştırmadan taranır; algılanan alanları onayladıktan sonra kurulur.',
        'faq_security_q'   => 'API anahtarları ve MCP verileri buluta gönderilir mi?',
        'faq_security_a'   => 'Hayır. Uygulama yerel çalışır; kimlik bilgileri ve MCP verileri Windows kullanıcı hesabınıza özel dizinde kalır. Yalnız seçtiğiniz MCP servisleriyle gerekli ağ bağlantıları kurulur.',
        'faq_update_q'     => 'Başarısız bir MCP güncellemesinde ne olur?',
        'faq_update_a'     => 'Güncelleme transaction olarak uygulanır ve protokol testi başarısızsa önceki çalışan paket, manifest ve çalışma durumu geri yüklenir.',

        'cta_title'        => 'MCP araçlarınızı tek merkezden yönetmeye başlayın',
        'cta_text'         => 'Windows için ücretsizdir. Mevcut kararlı kurulumu indirin veya önce hızlı başlangıç dokümantasyonunu inceleyin.',
        'cta_download'     => 'Windows sürümünü indir',
        'cta_docs'         => 'Hızlı başlangıca git',

        // footer
        'footer_tagline'   => 'Windows için kişisel, yerel MCP yöneticisi.',
        'footer_product'   => 'Ürün',
        'footer_resources' => 'Kaynaklar',
        'footer_contact'   => 'İletişim',
        'footer_rights'    => 'MIT Lisansı ile sunulur.',
        'footer_source'    => 'Kaynak kodu (GitHub)',
        'footer_privacy'   => 'Gizlilik',

        // changelog page
        'cl_title'         => 'Sürüm Notları',
        'cl_sub'           => 'MCP-CORE Personal sürüm geçmişi.',
        'cl_highlights'    => 'Öne çıkanlar',
        'cl_fixes'         => 'Düzeltmeler',
        'cl_download'      => 'Bu sürümü indir',
        'cl_planned'       => 'Planlanan',
        'cl_released'      => 'Yayında',

        // docs page
        'docs_title'       => 'Dokümantasyon',
        'docs_sub'         => 'Hızlı başlangıç ve temel kullanım.',
        'docs_intro'       => 'Kurulumdan sorun gidermeye MCP-CORE Personal’ın tüm adımları — bölümlere göz atın.',

        // privacy page
        'pr_title'         => 'Gizlilik',
        'pr_sub'           => 'Sade ve doğru.',
    ];

    // ===================== ENGLISH =====================
    $s['en'] = [
        'site_tagline'   => 'Personal MCP control center',
        'seo_home_title' => 'Local MCP Manager for Windows',
        'meta_home'      => 'Discover, verify, install and update MCP servers on Windows, then connect Claude, Cursor, VS Code, Codex and ChatGPT through one fast, 404-resilient local gateway.',
        'meta_docs'      => 'MCP-CORE Personal documentation: install, manage runtimes, install MCPs, connect Claude/Cursor/VS Code/Codex, gateway & public URL, tool calls, backup, data locations, updating and troubleshooting.',
        'meta_changelog' => 'MCP-CORE Personal release notes and history. What is new in the latest release, fixes, and the Windows download link.',
        'meta_privacy'   => 'MCP-CORE Personal privacy: a local personal app; your data stays on your computer. The website only provides product info, downloads and update metadata.',
        'og_image_alt'   => 'MCP-CORE Personal 2.1.1 — local MCP control center for Windows',
        'nav_features'   => 'Features',
        'nav_screens'    => 'Screens',
        'nav_docs'       => 'Docs',
        'nav_download'   => 'Download',
        'nav_changelog'  => 'Changelog',
        'skip_to'        => 'Skip to content',
        'nav_menu'       => 'Open or close menu',
        'nav_primary'    => 'Primary navigation',
        'breadcrumb_home'=> 'Home',
        'breadcrumb_nav' => 'Breadcrumb',

        'hero_title'     => 'A secure, local MCP control center for Windows.',
        'hero_sub'       => 'Discover MCP servers, scan and verify before installing, then connect Claude, Cursor, VS Code, Codex and ChatGPT through one gateway. Runtimes, updates and tool calls stay in one dashboard.',
        'hero_cta'       => 'Download for Windows',
        'hero_cta2'      => 'How it works',
        'hero_badge'     => 'Open source · Local · Windows',
        'hero_version_label' => 'Current product version',
        'trust_local'    => 'No account required',
        'trust_private'  => 'Your data stays on your PC',
        'trust_verified' => 'Verified installs and updates',
        'rating_label'   => 'User rating',
        'rating_votes'   => 'ratings',
        'rate_first'     => 'Be the first to rate',
        'rate_prompt'    => 'Rate this app',
        'rate_thanks'    => 'Thanks for rating',
        'downloads_label'=> 'Total downloads',
        'download_count_label' => 'downloads',

        'summary_title'  => 'What is MCP-CORE Personal?',
        'summary_text'   => 'A local, personal MCP manager for Windows. From a simple dashboard you discover MCP servers, install them with one click, connect AI apps through a single local gateway URL, and monitor running tool calls. No cloud account, no enterprise setup.',

        'release_title'  => 'Working Power-Boost and fast tool calls in 2.1.1',
        'release_text'   => 'The Power-Boost manager is included in the installer and opens from the app. Localized MCP targets are discovered safely, broken extensions are diagnosed explicitly, and live Boost tools are advertised first so catalog limits do not hide them.',
        'release_link'   => 'Explore the 2.1.1 release notes',

        'value_title'    => 'Why MCP-CORE Personal?',
        'value_sub'      => 'Manage MCP tools without command-line friction, using a local and reversible lifecycle.',
        'value_private'  => 'Local and account-private',
        'value_private_d'=> 'MCP credentials, settings and history stay in your Windows account’s private LocalAppData area by default.',
        'value_verified' => 'Verification before and after install',
        'value_verified_d'=> 'Runtime and field requirements are checked first; initialize and tools/list calls prove that the installed server really works.',
        'value_control'  => 'Reversible management',
        'value_control_d'=> 'Updates, repairs, backups and AI-client connections use safe transaction boundaries with rollback support.',

        'flow_title'     => 'It works in four steps',
        'step_discover'  => 'Discover',
        'step_discover_d'=> 'Find MCP servers from a simple personal catalog.',
        'step_install'   => 'Install',
        'step_install_d' => 'Install the MCP you picked locally with one click.',
        'step_connect'   => 'Connect',
        'step_connect_d' => 'Connect AI apps through one local gateway URL.',
        'step_monitor'   => 'Monitor',
        'step_monitor_d' => 'Watch tool calls and status from one dashboard.',

        'features_title' => 'Key features',
        'feat_discovery'   => 'MCP Discovery',
        'feat_discovery_d' => 'Find MCP servers from a simple personal catalog.',
        'feat_install'     => 'Simple Install Flow',
        'feat_install_d'   => 'Scans catalog and manual MCP recipes first, then installs after validating runtimes and fields.',
        'feat_gateway'     => 'Single Local Gateway',
        'feat_gateway_d'   => 'One local gateway URL for all of your MCPs.',
        'feat_aiapps'      => 'AI App Connection Helpers',
        'feat_aiapps_d'    => 'Connection helpers for Claude, Cursor, VS Code, Codex.',
        'feat_calls'       => 'Tool Call History',
        'feat_calls_d'     => 'Watch recent tool calls live from the dashboard.',
        'feat_runtime'     => 'Runtime Management',
        'feat_runtime_d'   => 'Install missing runtimes and update existing ones in the GUI.',
        'feat_backup'      => 'Backup / Restore',
        'feat_backup_d'    => 'Back up and restore your installed MCPs and settings.',
        'feat_updates'     => 'App Updates',
        'feat_updates_d'   => 'Checks new-release metadata and SHA-256, with publisher verification for signed packages.',

        'screens_title'  => 'See MCP-CORE Personal in action',
        'screens_sub'    => 'Real in-app screens.',
        'shot_dashboard'   => 'Dashboard',
        'shot_dashboard_d' => 'Your local MCP status, gateway and recent activity in one place.',
        'shot_search'      => 'MCP Discovery',
        'shot_search_d'    => 'Find and install MCP servers from a simple personal catalog.',
        'shot_installed'   => 'Installed MCP Servers',
        'shot_installed_d' => 'Start, stop and manage your installed MCP servers.',
        'shot_runtime'     => 'Runtime Center',
        'shot_runtime_d'   => 'Install missing runtimes and update existing runtimes from the GUI.',
        'shot_aiapps'      => 'AI Applications',
        'shot_aiapps_d'    => 'Connect AI apps through one local gateway.',
        'shot_gateway'     => 'Local Gateway',
        'shot_gateway_d'   => 'One local gateway URL and event stream for all of your MCPs.',
        'shot_calls'       => 'Tool Calls',
        'shot_calls_d'     => 'Monitor recent MCP tool calls from the local dashboard.',
        'shot_updates'     => 'Update Center',
        'shot_updates_d'   => 'Startup version check and update notification.',
        'shot_tray'        => 'Tray Icon',
        'shot_tray_d'      => 'Closing the window keeps the app running in the tray.',

        'download_title'   => 'Download MCP-CORE Personal',
        'download_sub'     => 'Currently available for Windows only.',
        'dl_version'       => 'Latest version',
        'dl_platform'      => 'Platform',
        'dl_installer'     => 'Installer',
        'dl_date'          => 'Release date',
        'dl_size'          => 'File size',
        'dl_sha'           => 'SHA-256',
        'dl_button'        => 'Download for Windows',
        'dl_changelog'     => 'View changelog',
        'dl_downloads'     => 'Downloaded so far',
        'dl_release_pending' => 'v2.1.1 passed its build and smoke checks. This installer is unsigned, so Windows may show a security warning. You can verify file integrity with the SHA-256 value below.',
        'dl_winonly'       => 'Windows only',
        'dl_soon'          => 'Coming soon',
        'req_title'        => 'System requirements',
        'req_os'           => 'Windows 10/11 x64',
        'req_net'          => 'Internet connection for catalog / runtime downloads',
        'req_window'       => 'WebView2 and .NET Desktop Runtime for the app window (the setup installs them automatically if missing)',
        'req_runtime'      => 'Some runtimes can be installed by the app when needed',

        'faq_title'        => 'Frequently asked questions',
        'faq_free_q'       => 'Is MCP-CORE Personal free?',
        'faq_free_a'       => 'Yes. It is a free, MIT-licensed Windows app.',
        'faq_source_q'     => 'Is the source code open?',
        'faq_source_a'     => 'Yes. The full source is published on GitHub under the MIT License; you can inspect it, modify it and contribute.',
        'faq_ai_q'         => 'Was the project developed with AI?',
        'faq_ai_a'         => 'Yes. Code, tests and documentation were largely developed with AI coding assistants under human direction.',
        'faq_platform_q'   => 'Which platforms are supported?',
        'faq_platform_a'   => 'Windows 10/11 (x64) only for now. macOS and Linux are not planned.',
        'faq_data_q'       => 'Where is my data stored?',
        'faq_data_a'       => 'The app is local; your MCPs, settings and history stay on your computer. The website only provides product info, downloads and update metadata.',
        'faq_runtimes_q'   => 'Do I have to install runtimes myself?',
        'faq_runtimes_a'   => 'When needed, the app can install runtimes such as Node.js / Python for you; you manage them from the Runtime Center.',
        'faq_apps_q'       => 'Which AI apps are supported?',
        'faq_apps_a'       => 'Where applicable, MCP-capable apps such as Claude, Cursor, VS Code, Claude Code, Codex and ChatGPT.',
        'faq_manual_q'     => 'Can I install an MCP that is not in the catalog?',
        'faq_manual_a'     => 'Yes. A command, npm/Python package, Docker recipe or HTTPS server.json URL is scanned without executing code; you review the detected fields before installation.',
        'faq_security_q'   => 'Are API keys or MCP data sent to the cloud?',
        'faq_security_a'   => 'No. The app runs locally; credentials and MCP data stay in your Windows account’s private directory. Network access is used only for the MCP services you choose.',
        'faq_update_q'     => 'What happens when an MCP update fails?',
        'faq_update_a'     => 'The update is applied transactionally. If its protocol probe fails, the previous working package, manifest and running state are restored.',

        'cta_title'        => 'Start managing your MCP tools from one place',
        'cta_text'         => 'Free for Windows. Download the current stable installer or read the quick-start documentation first.',
        'cta_download'     => 'Download for Windows',
        'cta_docs'         => 'Read the quick start',

        'footer_tagline'   => 'A personal, local MCP manager for Windows.',
        'footer_product'   => 'Product',
        'footer_resources' => 'Resources',
        'footer_contact'   => 'Contact',
        'footer_rights'    => 'Released under the MIT License.',
        'footer_source'    => 'Source code (GitHub)',
        'footer_privacy'   => 'Privacy',

        'cl_title'         => 'Changelog',
        'cl_sub'           => 'MCP-CORE Personal release history.',
        'cl_highlights'    => 'Highlights',
        'cl_fixes'         => 'Fixes',
        'cl_download'      => 'Download this version',
        'cl_planned'       => 'Planned',
        'cl_released'      => 'Released',

        'docs_title'       => 'Documentation',
        'docs_sub'         => 'Quick start and basic usage.',
        'docs_intro'       => 'Everything from install to troubleshooting for MCP-CORE Personal — jump to a section below.',

        'pr_title'         => 'Privacy',
        'pr_sub'           => 'Simple and accurate.',
    ];

    return $s;
}
