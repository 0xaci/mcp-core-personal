<?php
require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/i18n.php';

$page_title = t('docs_title');
$page_desc  = t('meta_docs');
$page_id    = 'docs';
$canonical_path = 'docs.php';
$page_modified = RELEASE_DATE;
$structured_data = breadcrumb_schema($page_title, $canonical_path);

/** Pick the TR/EN value for the active language. */
function pick(array $pair): string
{
    return $pair[current_lang()] ?? $pair['en'];
}

/**
 * Documentation content. Grouped into titled sections; each item is a
 * term + description pair, both TR + EN (no database, no i18n keys needed
 * for body copy — kept inline so the page is the single source of truth).
 * Reflects the real desktop app (v2.1.1): account-private data and runtimes,
 * scan-first manual installation, verified updates and safe lifecycle actions.
 */
$sections = [
    [
        'id'    => 'getting-started',
        'title' => ['tr' => 'Başlarken', 'en' => 'Getting started'],
        'items' => [
            [['tr' => 'MCP-CORE Personal’ı kurun',
              'en' => 'Install MCP-CORE Personal'],
             ['tr' => 'Windows kurulum dosyasını indirip çalıştırın. Kurulum sihirbazı “yalnızca ben” veya “tüm kullanıcılar” seçeneğini sorar; gerekli bileşenleri (WebView2 ve .NET Masaüstü Runtime) otomatik hazırlar.',
              'en' => 'Download and run the Windows installer. The wizard asks for “just me” or “all users” and automatically prepares the required components (WebView2 and the .NET Desktop Runtime).']],
            [['tr' => 'Uygulamayı açın',
              'en' => 'Open the app'],
             ['tr' => 'Dashboard kendi masaüstü penceresinde (WebView2) açılır; ayrı bir tarayıcı gerekmez. Pencereyi kapatınca uygulama tepside çalışmaya devam eder — tepsi menüsünden “Uygulamayı Göster” ile geri getirebilirsiniz.',
              'en' => 'The dashboard opens in its own desktop window (WebView2) — no separate browser needed. Closing the window keeps the app running in the tray; bring it back with “Show App” from the tray menu.']],
            [['tr' => 'İlk Kurulum rehberini izleyin',
              'en' => 'Follow the First-Run guide'],
             ['tr' => 'İlk açılışta sıralı bir kurulum menüsü, uygulamayı çalışır hale getirmek için gereken adımları tek tek gösterir.',
              'en' => 'On first launch, an ordered setup menu walks you through the steps needed to get the app fully working.']],
        ],
    ],
    [
        'id'    => 'runtimes',
        'title' => ['tr' => 'Çalışma Zamanları (Runtime)', 'en' => 'Runtimes'],
        'items' => [
            [['tr' => 'Runtime Merkezi’ni açın',
              'en' => 'Open the Runtime Center'],
             ['tr' => 'MCP server’ları Node.js, Python veya uv gibi çalışma zamanlarına ihtiyaç duyar. Runtime Merkezi’nden bunları tek tıkla kurun veya güncelleyin.',
              'en' => 'MCP servers need runtimes such as Node.js, Python or uv. Install or update them with one click from the Runtime Center.']],
            [['tr' => 'Doğru sürüm otomatik seçilir',
              'en' => 'The right version is chosen automatically'],
             ['tr' => 'Bir MCP belirli bir Node/Python sürümü isterse uygun yönetilen sürüm kurulur ve o MCP için kullanılır; sistemdeki sürümlere dokunulmaz.',
              'en' => 'If an MCP requires a specific Node/Python version, a matching managed version is installed and used for that MCP; your system versions are left untouched.']],
            [['tr' => 'Runtime’lar kullanıcı hesabına özel tutulur',
              'en' => 'Runtimes stay private to your account'],
             ['tr' => 'Yönetilen çalışma zamanları %LOCALAPPDATA%\\MCP-CORE Personal altında saklanır. Eski %PROGRAMDATA% içeriği güvenli biçimde taşınır; diğer Windows kullanıcıları kimlik bilgilerinize veya çalışma durumunuza erişemez.',
              'en' => 'Managed runtimes are stored under %LOCALAPPDATA%\\MCP-CORE Personal. Legacy %PROGRAMDATA% content is migrated safely, and other Windows users cannot access your credentials or runtime state.']],
        ],
    ],
    [
        'id'    => 'install-mcp',
        'title' => ['tr' => 'MCP Server Kurma', 'en' => 'Installing MCP servers'],
        'items' => [
            [['tr' => 'Katalogdan bulun',
              'en' => 'Find one in the catalog'],
             ['tr' => 'MCP Keşfi sekmesinden kataloğu arayın, runtime ve durum filtreleriyle ihtiyacınız olan MCP server’ı seçin.',
              'en' => 'Use the MCP Discovery tab to search the catalog and filter by runtime and status to pick the server you need.']],
            [['tr' => 'Gereksinimleri görün',
              'en' => 'Review the requirements'],
             ['tr' => 'Kurulumdan önce hangi runtime, ortam değişkeni veya sistem aracının gerektiği (preflight) gösterilir; eksikler açıkça belirtilir.',
              'en' => 'Before installing, a preflight shows which runtime, environment variable or system tool is required; anything missing is clearly flagged.']],
            [['tr' => 'Tek tıkla kurun ve doğrulayın',
              'en' => 'Install and verify in one click'],
             ['tr' => 'Gerekiyorsa kurulum formundaki alanları (ör. API anahtarı) doldurun. Uygulama MCP’yi kurar, initialize + tools/list ile çalıştığını kanıtlar ve sonucu gösterir.',
              'en' => 'Fill in the install form fields (e.g. an API key) if required. The app installs the MCP, proves it works via initialize + tools/list, and shows the result.']],
            [['tr' => 'Manuel MCP ekleyin',
              'en' => 'Add a manual MCP'],
             ['tr' => 'Katalogda olmayan bir MCP’yi komut, paket veya URL ile ekleyebilirsiniz. “Tara ve Devam Et” hedefi çalıştırmadan metadata ve gerekli alanları çıkarır; kurulum yalnız gözden geçirdiğiniz süreli scan_id kaydıyla başlar.',
              'en' => 'Add an MCP that is not in the catalog by command, package or URL. “Scan and Continue” extracts metadata and required fields without executing the target; installation starts only from the expiring scan_id record you reviewed.']],
        ],
    ],
    [
        'id'    => 'connect-apps',
        'title' => ['tr' => 'AI Uygulamalarını Bağlama', 'en' => 'Connecting AI apps'],
        'items' => [
            [['tr' => 'Desteklenen uygulamalar',
              'en' => 'Supported apps'],
             ['tr' => 'Claude Desktop, Claude Code, Cursor, VS Code ve Codex, AI Uygulamaları sekmesindeki bağlama yardımcılarıyla otomatik yapılandırılır.',
              'en' => 'Claude Desktop, Claude Code, Cursor, VS Code and Codex are auto-configured with the connection helpers in the AI Applications tab.']],
            [['tr' => 'Geri alınabilir değişiklik',
              'en' => 'Reversible changes'],
             ['tr' => 'Bir uygulamayı bağlamak onun yapılandırma dosyasını değiştirir; işlem öncesi yedek alınır ve bağlantıyı istediğinizde geri alabilirsiniz.',
              'en' => 'Connecting an app edits its config file; a backup is taken first and you can disconnect at any time.']],
            [['tr' => 'Bağlantı gerçekten doğrulanır',
              'en' => 'The connection is actually verified'],
             ['tr' => 'Yapılandırma yazıldıktan sonra dosya biçimi, gateway erişilebilirliği ve gerekiyorsa yeniden başlatma ihtiyacı raporlanır — “yazıldı” demek “bağlandı” demek değildir.',
              'en' => 'After the config is written, the app reports file validity, gateway reachability and whether a restart is needed — “written” does not mean “connected”.']],
        ],
    ],
    [
        'id'    => 'gateway',
        'title' => ['tr' => 'Gateway ve Public URL', 'en' => 'Gateway & public URL'],
        'items' => [
            [['tr' => 'Tek yerel gateway URL’i',
              'en' => 'One local gateway URL'],
             ['tr' => 'Kurduğunuz tüm MCP’ler tek bir yerel gateway URL’i üzerinden sunulur. Bu URL’i AI uygulamanıza ekleyin; masaüstündeki uygulamalar için yerel adres yeterlidir.',
              'en' => 'All installed MCPs are served through a single local gateway URL. Add this URL to your AI app; a local address is enough for desktop apps.']],
            [['tr' => 'Uzak istemciler için Public URL',
              'en' => 'Public URL for remote clients'],
             ['tr' => 'ChatGPT gibi localhost desteklemeyen istemciler için anahtarlı bir public URL açabilirsiniz. Yalnızca MCP uç noktası dışarı açılır; yönetim API’si public erişime kapalıdır.',
              'en' => 'For clients that don’t support localhost (e.g. ChatGPT), you can open a keyed public URL. Only the MCP endpoint is exposed; the management API stays closed to public access.']],
            [['tr' => 'Bağlantıyı test edin',
              'en' => 'Test the connection'],
             ['tr' => 'Gateway sekmesindeki bağlantı testi initialize ve tools/list ile URL’in gerçekten çalıştığını doğrular.',
              'en' => 'The connection test in the Gateway tab verifies the URL really works via initialize and tools/list.']],
        ],
    ],
    [
        'id'    => 'monitor',
        'title' => ['tr' => 'Tool Çağrılarını İzleme', 'en' => 'Monitoring tool calls'],
        'items' => [
            [['tr' => 'Canlı akış',
              'en' => 'Live stream'],
             ['tr' => 'Tool Çağrıları sekmesinden son çağrıları canlı izleyin; her çağrının durumunu, süresini ve hangi MCP’ye yönlendirildiğini görün.',
              'en' => 'Watch recent calls live in the Tool Calls tab; see each call’s status, duration and which MCP it was routed to.']],
            [['tr' => 'Ayrıntı ve dışa aktarma',
              'en' => 'Detail and export'],
             ['tr' => 'Bir çağrının ayrıntısında istek/yanıt özetini, dönüştürülen argümanları ve performans kırılımını görebilir; kayıtları CSV veya JSON olarak dışa aktarabilirsiniz.',
              'en' => 'Open a call’s detail to see the request/response summary, coerced arguments and a performance breakdown; export records as CSV or JSON.']],
        ],
    ],
    [
        'id'    => 'backup',
        'title' => ['tr' => 'Yedekleme ve Geri Yükleme', 'en' => 'Backup & restore'],
        'items' => [
            [['tr' => 'Yedek alın',
              'en' => 'Create a backup'],
             ['tr' => 'Kurulu MCP’lerinizin manifestlerini, yapılandırmalarını ve AI istemci ayarlarını tek bir arşive yedekleyin.',
              'en' => 'Back up your installed MCPs’ manifests, configs and AI client settings into a single archive.']],
            [['tr' => 'Geri yükleyin',
              'en' => 'Restore'],
             ['tr' => 'Arşiv yolları taşınabilir olduğundan, yedeği aynı veya başka bir kurulumda geri yükleyebilirsiniz.',
              'en' => 'Because archive paths are portable, you can restore a backup on the same or another installation.']],
        ],
    ],
    [
        'id'    => 'data-files',
        'title' => ['tr' => 'Veri ve Dosya Konumları', 'en' => 'Data & file locations'],
        'items' => [
            [['tr' => 'Uygulama verisi kullanıcı hesabınıza özeldir',
              'en' => 'App data is private to your account'],
             ['tr' => 'MCP’ler, ayarlar, kimlik bilgileri, günlükler ve geçmiş varsayılan olarak %LOCALAPPDATA%\\MCP-CORE Personal altında tutulur. İçerik bulunan eski kurulum-dizini data klasörleri yükseltme sırasında korunur.',
              'en' => 'MCPs, settings, credentials, logs and history are stored under %LOCALAPPDATA%\\MCP-CORE Personal by default. Existing install-directory data folders with real content are preserved during upgrades.']],
            [['tr' => 'Yönetilen çalışma zamanları',
              'en' => 'Managed runtimes'],
             ['tr' => 'Node/Python/uv çalışma zamanları da kullanıcıya özel LocalAppData kökünde tutulur ve uygulama güncellemelerinde korunur.',
              'en' => 'Managed Node/Python/uv runtimes also live in the account-private LocalAppData root and persist across app updates.']],
            [['tr' => 'Veri dizinini taşıyın',
              'en' => 'Move the data directory'],
             ['tr' => 'Ayarlar’dan MCP kurulum/veri dizinini başka bir sürücüye taşıyabilirsiniz; uygulama açık dosyaları kapatıp yeni konumdan yeniden açar.',
              'en' => 'From Settings you can move the MCP install/data directory to another drive; the app closes open files and reopens from the new location.']],
        ],
    ],
    [
        'id'    => 'update-remove',
        'title' => ['tr' => 'Güncelleme ve Kaldırma', 'en' => 'Updating & uninstalling'],
        'items' => [
            [['tr' => 'Güncelleyin',
              'en' => 'Update'],
             ['tr' => 'Açılışta yeni sürüm kontrol edilir. HTTPS adresi ve SHA-256 zorunludur; imzalı paketlerde Authenticode yayıncısı da doğrulanır. Bu 2.1.1 kurulumu imzasız yayımlandığı için Windows uyarı gösterebilir ve sonraki sürüme geçişte siteden manuel indirme gerekebilir.',
              'en' => 'A version check runs at startup. HTTPS and SHA-256 are mandatory, with Authenticode publisher verification for signed packages. Because this 2.1.1 installer is published unsigned, Windows may warn and a future upgrade may require a manual download from the website.']],
            [['tr' => 'Kalıntısız kaldırın',
              'en' => 'Uninstall cleanly'],
             ['tr' => 'Kaldırma sırasında “tam kaldırma” seçerseniz uygulama verisi, paylaşılan çalışma zamanları ve AI istemci bağlantıları da temizlenir; “yalnızca program” seçeneği verinizi korur.',
              'en' => 'If you choose “full removal” during uninstall, app data, shared runtimes and AI client connections are cleaned up too; “program only” keeps your data.']],
        ],
    ],
    [
        'id'    => 'troubleshooting',
        'title' => ['tr' => 'Sorun Giderme', 'en' => 'Troubleshooting'],
        'items' => [
            [['tr' => 'Bir MCP çalışmıyor',
              'en' => 'An MCP is not working'],
             ['tr' => 'Kurulu MCP’ler ekranındaki sağlık durumunu ve önerilen aksiyonları kontrol edin; günlükleri açın veya “Onar” ile aynı sürümü temiz biçimde yeniden kurun.',
              'en' => 'Check the health status and recommended actions on the Installed MCPs screen; open the logs or use “Repair” to cleanly reinstall the same version.']],
            [['tr' => 'AI uygulaması MCP’leri görmüyor',
              'en' => 'The AI app doesn’t see the MCPs'],
             ['tr' => 'Çoğu istemci yapılandırma değişikliğinden sonra yeniden başlatma ister. Bağlantı ekranındaki yeniden başlatma notunu izleyin ve gateway URL’ini doğrulayın.',
              'en' => 'Most clients need a restart after a config change. Follow the restart note on the connection screen and verify the gateway URL.']],
            [['tr' => 'Tool şeması görünüyor ancak çağrı HTTP 404 dönüyor',
              'en' => 'The tool schema is visible but invocation returns HTTP 404'],
             ['tr' => '2.1.1 gateway geçerli JSON-RPC çağrılarını connector ve reverse-proxy yol varyantlarında güvenli biçimde karşılar. Eski build kullanıyorsanız güncelleyin; ardından Gateway tanılarında canlı katalog sayısını ve AI oturumuna son iletilen katalog sürümünü kontrol edin.',
              'en' => 'The 2.1.1 gateway safely accepts valid JSON-RPC calls across connector and reverse-proxy path variants. If you use an older build, update it, then check the live catalog count and the latest catalog revision delivered to the AI session in Gateway diagnostics.']],
            [['tr' => 'Tanılama paketi',
              'en' => 'Diagnostics bundle'],
             ['tr' => 'Tanılama sekmesinden sağlık kontrolü çalıştırıp günlükleri ve tanılama paketini alarak sorunu paylaşılabilir hale getirin.',
              'en' => 'From the Diagnostics tab, run a health check and collect logs and a diagnostics bundle to make an issue shareable.']],
        ],
    ],
];

include __DIR__ . '/includes/header.php';
?>

<section class="page-head">
    <div class="container narrow">
        <nav class="breadcrumbs" aria-label="<?= et('breadcrumb_nav') ?>">
            <a href="<?= nav_href('index.php') ?>"><?= et('breadcrumb_home') ?></a>
            <span aria-hidden="true">/</span>
            <span aria-current="page"><?= et('docs_title') ?></span>
        </nav>
        <h1 class="section-title"><?= et('docs_title') ?></h1>
        <p class="section-sub"><?= et('docs_intro') ?></p>
    </div>
</section>

<section class="section">
    <div class="container narrow">
        <nav class="docs-toc" aria-label="<?= et('docs_title') ?>">
            <ul>
                <?php foreach ($sections as $s): ?>
                    <li><a href="#<?= htmlspecialchars($s['id'], ENT_QUOTES) ?>"><?= htmlspecialchars(pick($s['title']), ENT_QUOTES) ?></a></li>
                <?php endforeach; ?>
            </ul>
        </nav>

        <?php foreach ($sections as $s): ?>
            <div class="docs-section" id="<?= htmlspecialchars($s['id'], ENT_QUOTES) ?>">
                <h2 class="docs-group-title"><?= htmlspecialchars(pick($s['title']), ENT_QUOTES) ?></h2>
                <ol class="docs-steps">
                    <?php foreach ($s['items'] as $i => $item): ?>
                        <li class="docs-step">
                            <span class="docs-n"><?= $i + 1 ?></span>
                            <div>
                                <h3><?= htmlspecialchars(pick($item[0]), ENT_QUOTES) ?></h3>
                                <p><?= htmlspecialchars(pick($item[1]), ENT_QUOTES) ?></p>
                            </div>
                        </li>
                    <?php endforeach; ?>
                </ol>
            </div>
        <?php endforeach; ?>

        <p class="docs-foot">
            <a class="btn btn-primary" href="<?= nav_href('index.php#download') ?>"><?= et('hero_cta') ?></a>
            <a class="btn btn-ghost" href="<?= nav_href('changelog.php') ?>"><?= et('nav_changelog') ?></a>
        </p>
    </div>
</section>

<?php include __DIR__ . '/includes/footer.php'; ?>
