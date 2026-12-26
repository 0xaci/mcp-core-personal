<?php
require __DIR__ . '/includes/config.php';
require __DIR__ . '/includes/i18n.php';

$page_title = t('cl_title');
$page_desc  = t('meta_changelog');
$page_id    = 'changelog';
$canonical_path = 'changelog.php';
$page_modified = RELEASE_DATE;
$structured_data = breadcrumb_schema($page_title, $canonical_path);

$L = current_lang();
/** Pick TR/EN value. */
function pick(array $pair): string
{
    return $pair[current_lang()] ?? $pair['en'];
}

/**
 * Release notes. 2.1.2 is the current public build. Only the current entry
 * carries a download link; its checksum and unsigned status are disclosed on
 * the download card.
 */
$releases = [
    [
        'version' => '2.1.2',
        'anchor'  => 'v2-1-2',
        'date'    => RELEASE_DATE,
        'status'  => 'released',
        'download'=> url('download.php'),
        'highlights' => [
            ['tr' => 'MCP-CORE Personal artık MIT lisansıyla açık kaynak.',
             'en' => 'MCP-CORE Personal is now open source under the MIT License.'],
            ['tr' => 'İngilizce arayüzde Türkçe kalan katalog açıklamaları, gereksinimler ve form alanları çevrildi; katalog araması İngilizce kelimeleri de buluyor.',
             'en' => 'Catalog descriptions, requirements and form fields that stayed Turkish in the English interface are translated, and catalog search now matches English words.'],
        ],
        'fixes' => [],
    ],
    [
        'version' => '2.1.1',
        'anchor'  => 'v2-1-1',
        'date'    => '2026-08-25',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Power-Boost artık kurucunun gerçek bir parçası: güncel 2.1.1 yöneticisi uygulamadaki Power-Boost sayfasından ve Başlat menüsünden açılıyor. Canlı Boost araçları, katalog sınırı uygulayan AI connector’larında taban araçların arkasında kaybolmaması için öncelikli ilan ediliyor.',
             'en' => 'Power-Boost is now an actual part of the installer: the current 2.1.1 manager opens from the app’s Power-Boost page and the Start menu. Live Boost tools are advertised first so AI connectors with catalog limits do not drop them behind base tools.'],
            ['tr' => 'İptal edilen uzak HTTP çağrıları artık arka plandaki bağlantı işi bitmeden havuz slotunu serbest bırakmıyor; iptal sonrasında görülebilen aralıklı protokol ve yönlendirme hatası giderildi.',
             'en' => 'Cancelled remote HTTP calls no longer release their connection-pool slot before the background transport finishes, eliminating an intermittent protocol and routing failure after cancellation.'],
            ['tr' => 'Power-Boost ile değişen tool kataloğu artık gerçek MCP bildirimleriyle açık AI oturumlarına iletiliyor. Arayüzde 237 araç görünürken AI tarafında eski 189 araçta kalma sorunu giderildi.',
             'en' => 'Power-Boost catalog changes are now delivered to active AI sessions through real MCP notifications. The stale state where the UI showed 237 tools while AI remained at 189 is fixed.'],
            ['tr' => 'İki sabit uyumluluk aracı tüm canlı katalogda sınırlı arama ve seçilen araca güvenli yönlendirme sunuyor; istemcinin doğrudan tool sınırı olsa bile araçlar erişilebilir kalıyor.',
             'en' => 'Two stable compatibility tools provide bounded search over the complete live catalog and safe dispatch to a selected tool, keeping tools reachable even when a client limits direct tools.'],
            ['tr' => 'Eşzamanlı HTTP tool çağrıları artık tek bağlantı arkasında sıraya girmiyor; sınırlı kalıcı bağlantı havuzu gecikmeyi azaltıyor.',
             'en' => 'Concurrent HTTP tool calls no longer queue behind one connection; a bounded persistent connection pool reduces latency.'],
            ['tr' => 'Takılan tool çağrıları giderildi: bir MCP sunucusu uygulamaya istek gönderdiğinde (örneğin ping) artık mutlaka yanıt alıyor. Önceden bu istekler yanıtsız kalıyor, sunucu beklemeye giriyor ve çağrı 300 saniyelik üst sınıra kadar asılı kalıyordu.',
             'en' => 'Hanging tool calls are fixed: when an MCP server sends a request to the app (for example ping) it now always gets a reply. Previously such requests went unanswered, the server kept waiting, and the call stayed pending until the 300-second ceiling.'],
            ['tr' => 'Girdisini okumayı bırakan bir MCP sunucusunda çağrı artık verilen süre içinde net bir hata döndürüyor; eskiden zaman aşımına hiç uğramadan sonsuza kadar bekleyebiliyordu.',
             'en' => 'When an MCP server stops reading its input, the call now fails with a clear error within the given timeout; previously it could wait forever without ever hitting a timeout.'],
            ['tr' => 'Büyük argümanlı tool çağrıları belirgin şekilde hızlandı: 5 MB boyutunda bir argüman için yanıt yolunda harcanan yaklaşık 12 ms’lik özet çıkarma maliyeti kaldırıldı; maliyet artık girdi boyutundan bağımsız.',
             'en' => 'Tool calls with large arguments are noticeably faster: the roughly 12 ms summarisation cost paid on the response path for a 5 MB argument is gone, and the cost no longer depends on input size.'],
        ],
        'fixes' => [
            ['tr' => 'Power-Boost yöneticisi ana uygulamayla aynı LocalAppData runtime kökünü kullanıyor; ProgramData’da kalmış eski bir klasör artık güncel yönetilen Python’ı gölgelemiyor.',
             'en' => 'The Power-Boost manager now uses the same LocalAppData runtime root as the main app; a stale ProgramData directory can no longer shadow the current managed Python.'],
            ['tr' => 'Power-Boost hedef bulma artık kanonik katalog kimliklerini önceliklendirirken bilgisayar-kontrol gibi ayırt edici yerelleştirilmiş kimlikleri ve tam paket/source eşleşmelerini de güvenle kabul ediyor. Eksik veya bozuk extension descriptor’ları envanterden kaybolmak yerine sağlık denetiminde açık hata olarak gösteriliyor.',
             'en' => 'Power-Boost target discovery now prioritizes canonical catalog IDs while safely accepting distinctive localized IDs and exact package/source matches. Missing or malformed extension descriptors are reported explicitly by health checks instead of disappearing from inventory.'],
            ['tr' => 'Yedek listesi, yedek önizleme, tanı ZIP’i oluşturma ve klasör açma işlemleri gateway event loop’undan çıkarıldı. Büyük log ve yedek geçmişi artık eşzamanlı tool çağrılarını duraklatmıyor; bozuk arşivler tüm listeyi çökertmiyor.',
             'en' => 'Backup listing, backup preview, diagnostics ZIP creation and folder launch now run outside the gateway event loop. Large logs or backup histories no longer pause concurrent tool calls, and broken archives no longer fail the entire list.'],
            ['tr' => 'Açıkça seçilen imzasız paketleme modu, Windows Application Control’un gömülü backend’i shell başladıktan sonra engellediği durumda da build’i doğru biçimde tamamlıyor; imzalı yayın modu katı kalıyor.',
             'en' => 'The explicitly selected unsigned packaging mode now completes correctly when Windows Application Control blocks the embedded backend after the shell starts; signed release mode remains strict.'],
            ['tr' => 'Connector veya reverse proxy çağrı yolunu değiştirse bile geçerli JSON-RPC tool çağrıları artık keşif sonrasında HTTP 404’e düşmüyor; aynı erişim anahtarı ve Origin kontrolleri korunuyor.',
             'en' => 'Valid JSON-RPC tool calls no longer fall through to HTTP 404 when a connector or reverse proxy rewrites the invocation path after discovery; the same access-key and Origin checks remain enforced.'],
            ['tr' => 'Çalışan bir MCP’ye eklenen, güncellenen veya kaldırılan Power-Boost uzantıları canlı runtime ve tool kataloğuyla otomatik eşitleniyor. Özel gateway portları aktif instance ve ayarlardan bulunuyor; elle yeniden başlatma gerekmiyor.',
             'en' => 'Power-Boost extensions added, updated or removed from a running MCP are now reconciled automatically with the live runtime and tool catalog. Custom gateway ports are discovered from the active instance and settings, with no manual restart required.'],
            ['tr' => 'Uzak MCP HTTP hataları artık gizli query değerlerini göstermeden endpoint, durum kodu ve sınırlı yanıt ayrıntısı içeriyor. HTTP yanıtı alınmış bir tool çağrısı fallback üzerinden ikinci kez gönderilmiyor.',
             'en' => 'Remote MCP HTTP errors now include the endpoint, status and bounded response detail without exposing secret query values. A tool call that received an HTTP response is never resent through fallback.'],
            ['tr' => 'Bağlantı tool çalıştıktan sonra kopmuş olabileceği için sonucu belirsiz uzak tool çağrıları artık başka bağlantıdan yeniden gönderilmiyor; aynı işlemin iki kez yürütülmesi önleniyor.',
             'en' => 'Ambiguous remote tool calls are no longer resent through another connection when the socket may have failed after execution, preventing the same action from running twice.'],
            ['tr' => 'Canlı Tool Calls ekranı her olayda üç API isteği ve geçmiş toplaması çalıştırmak yerine satırları yerel olarak uzlaştırıyor.',
             'en' => 'The live Tool Calls view now reconciles rows locally instead of issuing three API requests and rerunning history aggregates for every event.'],
            ['tr' => 'Gateway tanıları her AI oturumuna en son iletilen katalog sürümünü ve araç sayısını gösteriyor; geçmiş sorguları bileşik indeks ve geçersizleştirilen önbelleklerle hızlandırıldı.',
             'en' => 'Gateway diagnostics show the latest catalog revision and tool count delivered to each AI session; history queries are faster through composite indexes and invalidated caches.'],
            ['tr' => 'Başarılı her tool çağrısında koşan iki gereksiz veritabanı okuması kaldırıldı; istemci bilgisi için tutulan önbellek artık gerçekten sorguyu atlıyor.',
             'en' => 'Two redundant database reads on every successful tool call were removed; the cached client lookup now actually skips the query it was meant to avoid.'],
        ],
    ],
    [
        'version' => '2.1.0',
        'anchor'  => 'v2-1-0',
        'date'    => '2026-08-13',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Manuel MCP kurulumu artık önce tarar, algılanan komut/paket/URL tarifini ve gerekli alanları kullanıcıya gösterir, yalnızca gözden geçirilen sunucu tarafı tarama kaydıyla kuruluma devam eder.',
             'en' => 'Manual MCP installation now scans first, shows the detected command/package/URL recipe and required fields, and installs only from the reviewed server-side scan record.'],
            ['tr' => 'MCP kurma, güncelleme, onarma ve geri alma akışları işlem bazında kilitli ve transaction güvenli hale getirildi; başarısız güncelleme son çalışan sürümü otomatik geri getirir.',
             'en' => 'MCP install, update, repair and rollback flows are now operation-locked and transactional; a failed update automatically restores the last working version.'],
            ['tr' => 'Windows masaüstü paketi yaklaşık %74 küçültüldü; kullanılmayan eski UI bağımlılıkları kaldırıldı, açılış ve yoğun tool trafiği performansı iyileştirildi.',
             'en' => 'The Windows desktop package is about 74% smaller; unused legacy UI dependencies were removed and startup plus heavy tool-traffic performance was improved.'],
            ['tr' => 'Uygulama ve otomatik güncelleme zinciri SHA-256, TLS, boyut ve zaman aşımı kontrolleriyle güçlendirildi; imzalı paketlerde sertifika doğrulaması da uygulanır. Bu yayın imzasızdır ve indirme kartında açıkça belirtilir.',
             'en' => 'The app and self-update chain is hardened with SHA-256, TLS, size and timeout checks, plus certificate verification for signed packages. This release is unsigned and clearly disclosed on the download card.'],
        ],
        'fixes' => [
            ['tr' => 'Desktop Commander artık çalışma anında npx indirmesi yapmaz; kurulu paketin yerel executable dosyasını kullanır.',
             'en' => 'Desktop Commander no longer performs a runtime npx download; it uses the installed package\'s local executable.'],
            ['tr' => 'Computer Control OCR için hatalı python -m tahmini kaldırıldı; gerçek Python console_scripts giriş noktası çözülür ve initialize/tools-list ile doğrulanır.',
             'en' => 'The invalid python -m guess for Computer Control OCR was removed; the real Python console_scripts entry point is resolved and verified with initialize/tools-list.'],
            ['tr' => 'URL şablon alanlarının yanlışlıkla HTTP header olarak gönderilmesi, özel ağa server.json erişimi, DNS yeniden bağlama ve güncelleme dosyası değiştirme pencereleri kapatıldı.',
             'en' => 'URL template values can no longer leak into HTTP headers; private server.json access, DNS rebinding and update-file replacement windows are blocked.'],
            ['tr' => 'Tam kaldırmanın sürücü kökü, özel MCP dizini veya kullanıcıya ait ilgisiz dosyaları silebilmesine yol açan yollar kapatıldı; eksik temizlik artık hata olarak raporlanır.',
             'en' => 'Full uninstall can no longer erase a drive root, custom MCP container or unrelated user files; incomplete cleanup is now reported as an error.'],
        ],
    ],
    [
        'version' => '2.0.6',
        'anchor'  => 'v2-0-6',
        'date'    => '2026-07-17',
        'status'  => 'planned',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Büyük performans güncellemesi: ekran kartı (GPU) kullanımı ciddi oranda azaltıldı — panel arayüzündeki bulanıklık katmanları ve sürekli animasyonlar sadeleştirildi, uygulama tepside beklerken görüntüleyici uykuya alınıyor.',
             'en' => 'Major performance update: GPU usage is reduced substantially — the dashboard\'s blur layers and constant animations were streamlined, and the renderer now sleeps while the app waits in the tray.'],
            ['tr' => 'Panel artık yoğun tool çağrısı trafiğinde takılmıyor: çağrı kayıtları arka planda ayrı bir iş parçacığında yazılıyor, açılış daha hızlı ve çok sayıda MCP aynı anda başlatılırken makine yavaşlamıyor.',
             'en' => 'The dashboard no longer stalls under heavy tool-call traffic: call records are written on a background thread, startup is faster, and starting many MCPs at once no longer slows the machine down.'],
        ],
        'fixes' => [
            ['tr' => 'Yanıt vermeyen bir MCP açılışta artık dakikalarca askıda kalmıyor (başlatma zaman aşımı 120 sn → 45 sn; gerçekten yavaş sunucular için tarif bazında yükseltilebilir).',
             'en' => 'An unresponsive MCP no longer hangs around for minutes at startup (initialize timeout 120 s → 45 s; genuinely slow servers can still raise it per recipe).'],
            ['tr' => 'İşletim sisteminin "hareketi azalt" tercihi artık tüm panel animasyonlarını kapatıyor.',
             'en' => 'The OS "reduce motion" preference now disables all dashboard animations.'],
        ],
    ],
    [
        'version' => '2.0.5',
        'anchor'  => 'v2-0-5',
        'date'    => '2026-07-09',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Açılışta güncelleme bildirimi: yeni sürüm varsa 5 saniyelik bir bildirim gösterilir ve Ayarlar sayfasından tek tıkla kurulur.',
             'en' => 'Launch update notice: when a new version is available, a 5-second notification appears and it can be installed with one click from Settings.'],
        ],
        'fixes' => [
            ['tr' => '"Kur ve Yeniden Başlat" ve diğer onay isteyen işlemler (çıkış, MCP kaldır/onar/geri al, yedek geri yükleme, dizin taşıma) artık sessizce işlevsiz kalmıyor: onay penceresi masaüstü kabuğunda güvenilir çalışan uygulama-içi bir pencereyle değiştirildi.',
             'en' => '"Install and Restart" and other confirmation-gated actions (quit, MCP remove/repair/rollback, backup restore, directory move) no longer silently do nothing: the confirmation now uses an in-app dialog that works reliably inside the desktop shell.'],
            ['tr' => 'Düğme işlemlerinde oluşan hatalar artık görünür bir hata bildirimi olarak gösterilir.',
             'en' => 'Errors from button actions are now surfaced as a visible error notification.'],
        ],
    ],
    [
        'version' => '2.0.4',
        'anchor'  => 'v2-0-4',
        'date'    => '2026-07-09',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Uygulama içi güncelleme artık uçtan uca sorunsuz tamamlanır: güncelleme sırasında masaüstü kabuğu da düzgün kapanır, kurulum kilit çakışması yaşamaz ve uygulama yeni sürümle otomatik geri gelir.',
             'en' => 'In-app self-update now completes cleanly end to end: the desktop shell also shuts down properly during the update, the installer hits no file-lock conflicts, and the app comes back automatically on the new version.'],
        ],
        'fixes' => [
            ['tr' => 'Güncelleme sırasında görünen yanıltıcı "backend bağlantısı koptu" hatası kaldırıldı; bu ekrandaki "Yeniden dene" düğmesinin kurulum ortasında yeni bir arka uç başlatarak güncellemeyi bozabilmesi engellendi.',
             'en' => 'Removed the misleading "backend connection lost" error shown during updates; its Retry button can no longer launch a new backend mid-install and corrupt the update.'],
        ],
    ],
    [
        'version' => '2.0.3',
        'anchor'  => 'v2-0-3',
        'date'    => '2026-07-08',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'MCP kurulumları artık topluluk paketlerinin bozuk bağımlılık güncellemelerine dayanıklı: MCP yayınlandıktan sonra çıkan ve uyumu bozan bir bağımlılık sürümü tespit edilir, geliştiricinin gerçekten test ettiği sürüme otomatik indirgenir ve kurulum doğrulaması yeniden çalıştırılır.',
             'en' => 'MCP installs are now resilient to broken dependency updates in community packages: a dependency release that breaks compatibility after the MCP was published is detected, automatically downgraded to the version its developer actually tested, and the install verification is re-run.'],
        ],
        'fixes' => [
            ['tr' => 'Paket adından bağımsız çalışır ve uv kullanılamayan (os error 448) makineler dahil her sistemde geçerlidir; onarım uygulanamazsa özgün hata değiştirilmeden raporlanır.',
             'en' => 'Works independently of the package name and on every system, including machines where uv is unavailable (os error 448); if the repair does not apply, the original error is reported unchanged.'],
        ],
    ],
    [
        'version' => '2.0.2',
        'anchor'  => 'v2-0-2',
        'date'    => '2026-07-02',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Kurulum sihirbazı artık güncelleme ile sıfırdan kurulumu ayırt eder: güncellemede "vX → vY güncellenecek, verileriniz korunur" karşılaması gösterilir ve önceden yanıtlanmış sayfalar atlanır.',
             'en' => 'The setup wizard now detects update vs fresh install: updates show a "vX → vY, your data is preserved" welcome and skip already-answered pages.'],
            ['tr' => 'Yenilenen arayüz: her sayfada tutarlı içerik genişliği, modern menü (etkin sayfa göstergesi), birleşik kart/düğme/tablo stilleri ve klavye odak çerçeveleri.',
             'en' => 'Refreshed UI: consistent content width on every page, a modern menu with an active-page indicator, unified card/button/table styling and keyboard focus outlines.'],
            ['tr' => 'İngilizce arayüz artık tamamen İngilizce: kalan tüm arayüz metinleri ve arka uçtan gelen hata mesajları seçili dilde üretilir.',
             'en' => 'The English UI is now fully English: all remaining strings and backend-generated error messages are produced in the selected language.'],
            ['tr' => 'Uygulama içi güncelleme uçtan uca doğrulanır: kurulumun gerçekten bittiği (installer çıkış koduyla) teyit edilir; başarısızlıkta kesin neden gösterilir.',
             'en' => 'In-app updates are verified end to end: completion is confirmed via the installer exit code, and failures show the exact reason.'],
        ],
        'fixes' => [
            ['tr' => 'Kurulum sihirbazı açılışta ve "Kur" adımında donmuş gibi görünmüyor: temizlik yalnızca gerektiğinde ve görünür ilerlemeyle çalışır.',
             'en' => 'The setup wizard no longer looks frozen at launch or on "Install": cleanup runs only when needed, with visible progress.'],
            ['tr' => 'Kaldırıcı tam temizlik yapar: çıkarılan arka uç önbelleği (%LOCALAPPDATA%) dahil hiçbir kalıntı bırakmaz ve uzun adımlarda durum metni gösterir.',
             'en' => 'The uninstaller now removes everything, including the extracted backend cache (%LOCALAPPDATA%), and shows status text during long steps.'],
            ['tr' => 'Windows "untrusted mount point (os error 448)" hatası MCP kurulumunu artık durdurmaz: paket gereksinimini karşılayan mevcut Python otomatik kullanılır (sürümden bağımsız).',
             'en' => 'The Windows "untrusted mount point (os error 448)" error no longer aborts MCP installs: an existing Python matching the package requirement is used automatically (version-agnostic).'],
        ],
    ],
    [
        'version' => '2.0.1',
        'anchor'  => 'v2-0-1',
        'date'    => '2026-07-01',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Yönetilen çalışma zamanları (Node/Python/uv) artık paylaşılan makine klasöründe (%PROGRAMDATA%) tutulur: uygulama güncellenip yeniden kurulsa da yeniden indirilmez, kullanıcılar arasında paylaşılır.',
             'en' => 'Managed runtimes (Node/Python/uv) now live in a shared machine folder (%PROGRAMDATA%): they are no longer re-downloaded on app update/reinstall and are shared across users.'],
            ['tr' => 'Uygulama verisi (MCP’ler, ayarlar, günlükler) kurulum dizininin yanındaki “data” klasörüne yazılır; klasör artık boş kalmaz.',
             'en' => 'Application data (MCPs, settings, logs) is written to the “data” folder next to the install directory; the folder no longer stays empty.'],
        ],
        'fixes' => [
            ['tr' => 'Power-Boost aracı kurulu MCP’leri bulamıyordu; artık gerçek veri konumunu güvenilir biçimde tespit ediyor.',
             'en' => 'The Power-Boost tool could not find installed MCPs; it now reliably detects the real data location.'],
            ['tr' => 'Tam kaldırma, paylaşılan çalışma zamanı klasörünü de temizler; artık artık dosya bırakmaz.',
             'en' => 'Full uninstall now also clears the shared runtime folder, leaving no residue.'],
        ],
    ],
    [
        'version' => '2.0.0',
        'anchor'  => 'v2-0-0',
        'date'    => '2026-06-26',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Gerçek Windows uygulaması: panel artık tarayıcı sekmesinde değil, WebView2 tabanlı tek bir uygulama penceresinde açılır.',
             'en' => 'A real Windows app: the panel now opens in a single WebView2 application window instead of a browser tab.'],
            ['tr' => 'Tek dosyalık kurulum ve çok daha küçük indirme (~28 MB); arka uç uygulamaya gömülüdür.',
             'en' => 'Single-file install and a much smaller download (~28 MB); the backend is embedded in the app.'],
            ['tr' => 'Sağ-tık/DevTools/tarayıcı kısayolları kapalı; dış bağlantılar sistem tarayıcısında açılır.',
             'en' => 'Right-click/DevTools/browser shortcuts are disabled; external links open in the system browser.'],
            ['tr' => 'Tek tray simgesi; “Çıkış” hem pencereden hem tepsiden uygulamayı tamamen kapatır.',
             'en' => 'A single tray icon; “Quit” fully closes the app from both the window and the tray.'],
        ],
        'fixes' => [
            ['tr' => 'Uygulamanın açılmama sorunu giderildi (arka uç başlatma çökmesi).',
             'en' => 'Fixed the app not opening (a backend startup crash).'],
            ['tr' => 'Kapatınca tepsiye küçülme ve tekil-instance artık native tarafta yönetilir.',
             'en' => 'Close-to-tray and single-instance are now handled natively.'],
        ],
    ],
    [
        'version' => '1.8.1',
        'anchor'  => 'v1-8-1',
        'date'    => '2026-06-21',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'AI Uygulamaları: VS Code artık otomatik yapılandırılır ve bağlantı durumu gerçekten tespit edilir; ChatGPT için public gateway URL’i kopyalanır (localhost desteklemez).',
             'en' => 'AI Applications: VS Code is now auto-configured with real connection detection; ChatGPT copies the public gateway URL (it does not support localhost).'],
            ['tr' => 'İlk Kurulum, uygulamayı çalışır hale getirmek için sıralı bir menü rehberine dönüştürüldü.',
             'en' => 'First-Run is now an ordered, follow-the-menus setup guide.'],
        ],
        'fixes' => [
            ['tr' => 'Ayarlar/İlk Kurulum’dan değiştirilen gateway portu artık yeniden başlatınca gerçekten uygulanır.',
             'en' => 'A gateway port changed in Settings/First-Run now actually applies on restart.'],
            ['tr' => 'Tray’den yeniden başlatmada eski kopya kesin kapanır; artık iki kopya birden çalışmaz.',
             'en' => 'Tray restart reliably closes the old instance; two instances no longer run at once.'],
            ['tr' => 'Uygulama yalnızca bir kez açılır (tekil-instance güçlendirildi).',
             'en' => 'The app opens only once (single-instance hardened).'],
            ['tr' => 'Küçük ekranlarda ana sayfa yeniden kaydırılabilir; Tool Çağrıları “daha fazla” +50 yükler.',
             'en' => 'Home page scrolls again on small screens; Tool Calls “load more” adds +50.'],
        ],
    ],
    [
        'version' => '1.8',
        'anchor'  => 'v1-8-0',
        'date'    => '2026-06-20',
        'status'  => 'released',
        'download'=> null,
        'highlights' => [
            ['tr' => 'Tray simgesi: pencere kapansa da uygulama arka planda çalışır (Uygulamayı Göster / Çıkış).',
             'en' => 'Tray icon: the app keeps running in the background when the window is closed (Show App / Quit).'],
            ['tr' => 'Tool çağrıları için canlı akış; Runtime Merkezi; açılışta güncelleme kontrolü.',
             'en' => 'Live streaming for tool calls; Runtime Center; startup update check.'],
        ],
        'fixes' => [
            ['tr' => 'İlk MCP kurulumu başlatma yarışı ve Python sürüm uyumsuzluğu giderildi.',
             'en' => 'Fixed first-install startup race and Python version incompatibility.'],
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
            <span aria-current="page"><?= et('cl_title') ?></span>
        </nav>
        <h1 class="section-title"><?= et('cl_title') ?></h1>
        <p class="section-sub">
            <?= et('cl_sub') ?>
            &middot; <a href="<?= nav_href('docs.php') ?>"><?= et('nav_docs') ?></a>
            &middot; <a href="<?= nav_href('index.php#download') ?>"><?= et('nav_download') ?></a>
        </p>
    </div>
</section>

<section class="section">
    <div class="container narrow">
        <div class="releases">
            <?php foreach ($releases as $r):
                $released = $r['status'] === 'released'; ?>
                <article class="card release" id="<?= htmlspecialchars($r['anchor'], ENT_QUOTES) ?>">
                    <div class="release-head">
                        <h2>v<?= htmlspecialchars($r['version'], ENT_QUOTES) ?></h2>
                        <span class="badge <?= $released ? 'badge-on' : '' ?>">
                            <?= $released ? et('cl_released') : et('cl_planned') ?>
                        </span>
                        <?php if ($r['date']): ?>
                            <span class="release-date"><?= htmlspecialchars($r['date'], ENT_QUOTES) ?></span>
                        <?php endif; ?>
                    </div>

                    <?php if ($r['highlights']): ?>
                        <h3 class="release-sub"><?= et('cl_highlights') ?></h3>
                        <ul class="release-list">
                            <?php foreach ($r['highlights'] as $h): ?>
                                <li><?= htmlspecialchars(pick($h), ENT_QUOTES) ?></li>
                            <?php endforeach; ?>
                        </ul>
                    <?php endif; ?>

                    <?php if ($r['fixes']): ?>
                        <h3 class="release-sub"><?= et('cl_fixes') ?></h3>
                        <ul class="release-list">
                            <?php foreach ($r['fixes'] as $h): ?>
                                <li><?= htmlspecialchars(pick($h), ENT_QUOTES) ?></li>
                            <?php endforeach; ?>
                        </ul>
                    <?php endif; ?>

                    <?php if ($r['download']): ?>
                        <a class="btn btn-sm btn-primary" href="<?= htmlspecialchars($r['download'], ENT_QUOTES) ?>">
                            <?= et('cl_download') ?>
                        </a>
                    <?php endif; ?>
                </article>
            <?php endforeach; ?>
        </div>
    </div>
</section>

<?php include __DIR__ . '/includes/footer.php'; ?>
