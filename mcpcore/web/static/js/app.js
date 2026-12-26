const $ = s => document.getElementById(s);
let page = new URLSearchParams(location.search).get("page") || "home",
    ov = null, drawerOpen = false, renderSeq = 0, renderInFlight = false,
    rtUpdRetryAt = 0;
const activeActions = new Set();
/* Tool Cagrilari sayfasi icin SSE baglantisi: yeni cagri olustugu anda
   "data" olayi gelir, 5 saniyelik polling beklenmez. */
let callsStream = null;
let callsSideTimer = null;
let callsMainTimer = null;
const TOOL_CALL_PAGE_SIZE = 50;
let toolCallRows = [];
let toolCallHasMore = false;
let toolCallLoading = false;
let toolInventoryOpen = false;
function closeCallsStream() {
  if (callsStream) { callsStream.close(); callsStream = null; }
  if (callsSideTimer) { clearTimeout(callsSideTimer); callsSideTimer = null; }
  if (callsMainTimer) { clearTimeout(callsMainTimer); callsMainTimer = null; }
}

/* ====================== i18n (TR/EN) ======================
   Eski sablon tamamen Turkce gomuludur. Dil EN ise olusan DOM'un metin
   dugumleri bir ifade tablosuna gore cevrilir (legacy sablonlar icin
   yaygin, saglam yontem). Tablo'da olmayan metin Turkce kalir — bozulmaz,
   kademeli olarak buyutulebilir. Dil: window.__LANG__ (sunucu enjekte eder).
   Tarih/saat locale() ile yerellesir. */
let LANG = (window.__LANG__ === "en") ? "en" : "tr";
function locale(){ return LANG === "en" ? "en-US" : "tr-TR"; }

/* Tam metin esitligi (metin dugumu kirpilmis hali bu anahtara esitse cevrilir). */
const EN = {
  // -- gezinme + alt bilgi --
  "Ana Sayfa":"Home", "İlk Kurulum":"First Run",
  "Kontrol Merkezi":"Control Center", "Kurulum Akışı":"Onboarding Wizard",
  "Başlangıç":"Start", "MCP Yönetimi":"MCP Yönetimi", "Bağlantılar":"Connection Layer",
  "Sistem & Bakım":"System & Maintenance", "Destek":"Support & Info",
  "Tool Çağrıları":"Tool Activity", "AI App Bağlantıları":"AI App Connections",
  "Tanılama / Yardım":"Diagnostics / Help", "Ürün Bilgisi":"Product Info",
  "MCP veya tool ara":"Search MCP or tool",
  "Başlangıç":"Command Center", "MCP Yönetimi":"MCP Management",
  "Bağlantılar":"Connections", "Sistem & Bakım":"System", "Destek":"Support",
  "Personal Control Center":"Personal Control Center", "Local":"Local",
  "MCP Ara":"Find MCP", "MCP Kataloğu":"MCP Catalog",
  "Yüklü MCP'ler":"Installed MCPs", "Kurulu MCP'ler":"Installed MCPs",
  "Tool Çağrıları":"Tool Calls", "Gateway":"Gateway", "AI Uygulamaları":"AI Apps",
  "Ayarlar":"Settings", "Runtime ve Ayarlar":"Runtime Center",
  "Runtime / Ayarlar":"Runtime / Settings",
  "Yedekle / Geri Yükle":"Backup / Restore", "Hakkında":"About",
  "Çıkış":"Quit", "Gateway Çalışıyor":"Gateway Running",
  "Sorun var — Ana Sayfa":"Problem — see Home", "Bağlantı yok":"No connection",
  // -- sadelestirilen menu/footer/grup etiketleri --
  "Kontrol Paneli":"Dashboard", "MCP":"MCP", "Bağlantı":"Connections",
  "Sistem":"System", "Bilgi":"Info", "Runtime ve Ayarlar":"Runtime & Settings",
  "Yedekler":"Backups", "Uygulamadan Çık":"Quit App",
  "Gateway hazır":"Gateway ready", "Sorun var":"Problem", "Yerel":"Local",
  "AI Uygulaması Bağla":"Connect AI App",
  "CSV İndir":"Download CSV", "JSON İndir":"Download JSON",
  // -- ortak eylemler / durumlar --
  "Kopyala":"Copy", "Vazgeç":"Cancel", "Kapat":"Close", "Kaydet":"Save",
  "Devam":"Continue",
  "Paket, URL veya komutu girin. Uygulama gerekli bilgileri güvenli biçimde tarasın.":
    "Enter a package, URL, or command. The app will safely scan for required information.",
  "docker — image adı":"docker — image name",
  "binary — çalıştırılabilir komut":"binary — executable command",
  "Gelişmiş ayarlar":"Advanced settings",
  "server.json içeriği":"server.json content",
  "MCP taranıyor…":"Scanning MCP…",
  "Bu MCP'nin çalışması için gereken alanları doldurun.":
    "Fill in the fields required for this MCP to run.",
  "Metadata kaynağı":"Metadata source", "Güven":"Confidence",
  "Ek bilgi bulunamadı":"No additional information found",
  "Bu MCP metadata içinde zorunlu parametre bildirmiyor. Kurulum sonrası yapılandırma gerekebilir.":
    "This MCP does not declare required parameters in metadata. Configuration may be needed after installation.",
  "✓ Kurulum gereksinimleri hazır.":"✓ Installation requirements are ready.",
  "Ek argümanlar":"Additional arguments",
  "Ek ortam değişkenleri":"Additional environment variables",
  "KEY=value — satır başına bir":"KEY=value — one per line",
  "MCP kuruluyor ve protokol doğrulaması yapılıyor.":
    "The MCP is being installed and its protocol is being verified.",
  "Yeni sürüm hazır: v{v}. Ayarlar sayfasından kurabilirsiniz.":
    "New version available: v{v}. You can install it from the Settings page.",
  "Kur":"Install", "Kur ve Başlat":"Install & Start", "Başlat":"Start",
  "Durdur":"Stop", "Detay":"Details", "Onar":"Repair", "Güncelle":"Update",
  "Yenile":"Refresh", "Tekrar Dene":"Retry", "Tamam":"Done", "Ara":"Search",
  "Ara…":"Search…", "Filtrele":"Filter", "Tümü":"All", "Çalışan":"Running",
  "Durdurulan":"Stopped", "Tümünü Yönet":"Manage All", "Kaldır":"Remove",
  "Yeniden Başlat":"Restart", "Tümünü Başlat":"Start All", "Tümünü Durdur":"Stop All",
  "Yedekle":"Backup", "Loglar":"Logs", "Çağır":"Call", "Sonuç":"Result",
  "çalışıyor":"running", "durdu":"stopped", "calisiyor":"running",
  "kurulu":"installed", "Kurulu":"Installed", "Kurulu değil":"Not installed",
  "Sağlıklı":"Healthy", "Dikkat":"Attention", "Sorunlu":"Problem", "Hata":"Error",
  "Başarılı":"Success", "gizli":"secret", "güncel":"up to date",
  "Aç":"Open", "Açık":"Open", "Kapalı":"Closed", "Hazır değil":"Not ready",
  "(isteğe bağlı)":"(optional)", "Bağlandı":"Connected", "Bağlı değil":"Not connected",
  // -- mesgul / yukleniyor --
  "İşlem sürüyor…":"Working…", "Lütfen bekleyin.":"Please wait.",
  "yükleniyor…":"loading…", "Aranıyor…":"Searching…", "Kuruluyor…":"Installing…",
  "çağrılıyor…":"calling…", "denetleniyor…":"checking…", "Kopyalandı":"Copied",
  "Panoya kopyalanamadı":"Could not copy to clipboard",
  // -- Ana Sayfa --
  "Hoş geldiniz":"Welcome",
  "Kernel Durumu":"Kernel Status", "çalışma süresi":"uptime",
  "Önerilen sonraki adım":"Recommended next step",
  "İlk Kurulumu Aç":"Open First Run",
  "Yüklü MCP":"Installed MCP", "Kurulu MCP":"Installed MCP", "Tool Sayısı":"Tool Count",
  "Canlı Tool Kataloğu":"Live Tool Catalog",
  "Henüz bağlı bir AI bu oturumda tool kataloğunu çekmedi.":
    "No connected AI has fetched the tool catalog in this session yet.",
  "toplam kullanılabilir":"total available", "Tool Çağrısı (24 sa)":"Tool Calls (24h)",
  "son bir günde":"in the last day", "Sağlık Uyarıları":"Health Alerts",
  "Sorunlu modülleri uygulamayı kapatmadan yeniden başlatabilirsiniz.":
    "You can restart problematic modules without closing the app.",
  "Gateway URL":"Gateway URL",
  "AI uygulamalarınızda bu tek adresi kullanın.":"Use this single address in your AI apps.",
  "Çalışan servisler ve kullanılabilir araçlar.":"Running services and available tools.",
  "Durum":"Status", "İsim":"Name", "Tür":"Type", "Araçlar":"Tools", "Sürüm":"Version",
  "Hızlı İşlemler":"Quick Actions", "MCP Ara ve Kur":"Find & Install MCP",
  "MCP Kataloğunu Aç":"Open MCP Catalog",
  "Manuel Ekle":"+ Add MCP Manually", "Güncellemeleri Denetle":"Check for Updates",
  "AI Uygulamasına Bağla":"Connect to AI App", "Çağrıları İncele":"Inspect Calls",
  "Son Olaylar":"Recent Events", "Henüz olay yok.":"No events yet.",
  "Hiçbir MCP yüklü değil. Varsayılan olarak hiçbir şey kurulmaz — sen seçersin.":
    "No MCP installed. Nothing is installed by default — you choose.",
  "Bir sorun oluştu":"Something went wrong",
  "Bugün ne çalışıyor, ne dikkat istiyor ve sıradaki en iyi adım ne?":
    "What is working today, what needs attention, and what is the next best action?",
  "Uygulama Durumu":"App Status",
  "Uygulama":"App",
  "yerel panel":"local dashboard",
  "Çalışan MCP":"Running MCPs",
  "başlamak için katalog":"catalog to get started",
  " kurulum içinde":" installed",
  "Kullanılabilir Tool":"Available Tools",
  " çağrı / 24 sa":" calls / 24h",
  "çağrı / 24 sa":"calls / 24h",
  "Bağlı AI Uygulaması":"Connected AI Apps",
  " desteklenen istemci":" supported clients",
  "Sıradaki En İyi Adım":"Next Best Action",
  "Her şey hazır görünüyor":"Everything looks ready",
  "MCP'lerinizi kullanabilir veya katalogdan yenilerini ekleyebilirsiniz.":
    "You can use your MCPs or add new ones from the catalog.",
  "MCP Kataloğunu Aç":"Open Catalog",
  "En sık kullanılan kişisel MCP işlemleri.":"Common personal MCP actions.",
  "MCP Ara":"Find MCP",
  "Manuel Ekle":"Add Manually",
  "Tümünü Başlat":"Start All",
  "Tümünü Durdur":"Stop All",
  "AI Uygulaması Bağla":"Connect AI App",
  "Gateway'i Aç":"Open Gateway",
  "Yedek Al":"Create Backup",
  "Logları Aç":"Open Logs",
  "Gateway Bağlantısı":"Gateway Connection",
  "AI uygulamalarında bu tek yerel MCP adresini kullanın.":
    "Use this single local MCP address in your AI apps.",
  "Son Etkinlikler":"Recent Activity",
  "Son MCP, gateway ve tool olayları.":"Recent MCP, gateway and tool events.",
  "Henüz etkinlik yok.":"No activity yet.",
  "Dikkat Gerekenler":"Needs Attention",
  "Önce bunları çözün.":"Address these first.",
  "Henüz MCP kurulu değil":"No MCP installed yet",
  "Katalogdan bir MCP seçerek başlayabilirsiniz.":"Start by choosing an MCP from the catalog.",
  "Hiç MCP çalışmıyor":"No MCP is running",
  "Kurulu MCP'leri tek tıkla başlatabilirsiniz.":"You can start installed MCPs with one click.",
  "Runtime eksik":"Runtime missing",
  " gerekli olabilir.":" may be required.",
  "Şunlar gerekli olabilir: {items}":"These may be required: {items}",
  "{days} gün önce yedek alınmış.":"Backup was created {days} days ago.",
  "{count} modül sağlıklı görünmüyor.":"{count} modules do not look healthy.",
  "{count} kurulum içinde":"among {count} installed",
  "{count} desteklenen istemci":"{count} supported clients",
  "Runtime ve Ayarlar":"Runtime Center",
  "Ayarlar ve Runtime ve Ayarlar":"Settings and Runtime Center",
  "Kişisel Windows uygulama davranışı, runtime'lar, klasörler ve gelişmiş bağlantılar.":
    "Personal Windows app behavior, runtimes, folders and advanced connections.",
  "Eksik runtime":"Missing runtime", "GUI üzerinden kurulabilir":"Installable from the GUI",
  "Güncelleme":"Update", "Kuyruklu işlemle güncellenir":"Updated with a queued operation",
  "Eksik":"Missing", "Güncelleme var":"Update available", "Güncel":"Up to date",
  "Birlikte yönetilir":"Managed together", "Denetleniyor":"Checking",
  "Kuruluyor":"Installing", "Güncelleniyor":"Updating", "Başarısız":"Failed",
  "Zaten güncel":"Already up to date", "Güncellendi":"Updated",
  "Kuruldu":"Installed", "Atlandı":"Skipped", "Kısmen tamamlandı":"Partially completed",
  "Sırada":"Queued", "Çalışıyor":"Running",
  "Bilinmiyor":"Unknown", "Henüz runtime işlemi yok.":"No runtime operation yet.",
  "Runtime işlemi uygulama kapanınca yarıda kaldı. Lütfen tekrar deneyin.":
    "Runtime operation was interrupted when the app closed. Please try again.",
  "Bu runtime işlemi desteklenmiyor.":"This runtime operation is not supported.",
  "Runtime yeniden denetlemeden sonra bulunamadı.":"Runtime was not found after re-check.",
  "Güncelleme yeniden denetlemeden sonra doğrulanamadı.":
    "The update could not be confirmed after re-check.",
  "Özet":"Summary", "Yönetilen runtime güncellemeleri sırayla çalışacak. Bir runtime başarısız olursa diğerleri denenmeye devam eder.\n\nDevam edilsin mi?":
    "Managed runtime updates will run sequentially. If one runtime fails, the others will continue.\n\nContinue?",
  "Runtime işlemi başlatıldı":"Runtime operation started",
  "Runtime durumu yenilendi":"Runtime status refreshed",
  "Runtime denetimi tamamlanamadı":"Runtime check could not be completed",
  "Runtime güncelleme kuyruğu başlatıldı":"Runtime update queue started",
  "Runtime güncellemesi kısmen tamamlandı":"Runtime update partially completed",
  "Runtime güncellemesi tamamlandı":"Runtime update completed",
  "Runtime işlemi başlatılamadı":"Runtime operation could not be started",
  "Eksik runtime'ları kurun, güncellemeleri denetleyin ve tüm uygun runtime'ları güvenilir kuyrukla güncelleyin.":
    "Install missing runtimes, check updates and update every eligible runtime with a reliable queue.",
  "Güncellemeleri Denetle":"Check for Updates", "Tümünü Güncelle":"Update All",
  "Kurulu":"Installed", "Hedef":"Target", "Kullanan":"Used by", "Yol":"Path", "İşlem":"Action",
  "Runtime ve Ayarlar":"Runtime Center & Settings",
  "Runtime'ları yönetin; tarayıcı, başlangıç, klasör ve gelişmiş bağlantı ayarlarını buradan düzenleyin.":
    "Manage runtimes; configure browser, startup, folder and advanced connection settings here.",
  "Genel":"General", "Arayüz dili":"Interface language",
  "MCP Klasörü":"MCP Folder", "MCP paketleri, config, log ve yedek dosyaları bu dizinde tutulur.":
    "MCP packages, configs, logs and backups are stored in this folder.",
  "Dizini Taşı":"Move and Save", "Tarayıcı":"Browser",
  "Varsayılan tarayıcı":"Default browser", "Tercih edilen lokal port":"Preferred local port",
  "Sistem & Bakım tarayıcısı":"System browser",
  "Uygulama Penceresi":"App Window (Native)",
  "Dashboard açılış sırası: Chrome, Firefox, Edge, sonra sistem tarayıcısı.":
    "Dashboard opening order: Chrome, Firefox, Edge, then the system browser.",
  "Başlangıç":"Startup",
  "Windows ile başlat":"Start with Windows", "Başlangıçta dashboard aç":"Open dashboard on start",
  "Tray'e küçültülmüş başlat":"Start minimized to tray", "Son sayfayı geri yükle":"Restore last page",
  "AI uygulamalarını Gateway sayfasından bağlayın ve gerekirse config yedeklerini geri yükleyin.":
    "Connect AI apps from the Gateway page and restore config backups when needed.",
  "AI Uygulamalarını Aç":"Open AI Apps", "Gelişmiş":"Advanced",
  "Tarayıcı, başlangıç ve gelişmiş ayarları kaydeder. Dil ve MCP klasörü kendi düğmeleriyle uygulanır.":
    "Saves browser, startup and advanced settings. Language and MCP folder apply with their own buttons.",
  "Kaydet":"Save Settings",
  "MCP kurulumları yeni dizine taşınacak.\n\nDevam edilsin mi?":
    "MCP installations will be moved to the new folder.\n\nContinue?",
  "Kurulum dizini taşınıyor…":"Moving install directory…",
  "Çalışan MCP'ler durduruluyor, klasör taşınıyor ve sonra yeniden başlatılıyor.":
    "Running MCPs are stopped, the folder is moved, then MCPs are restarted.",
  "MCP klasörü güncellendi":"MCP folder updated",
  "Tam yedek alın, tek MCP yedekleyin, arşivi önizleyin ve kurulum klasörünü taşıyın.":
    "Create a full backup, back up one MCP, preview archives and move the install folder.",
  "Henüz yedek yok":"No backup yet", "İlk tam yedeği şimdi oluşturmanız önerilir.":
    "Creating the first full backup now is recommended.",
  "Tam Yedek Al":"Tam Yedek Al", "Tam Yedek Al":"Tam Yedek Al",
  "Tüm MCP manifestleri, config dosyaları, uzantılar ve AI istemci yedekleri ZIP arşivine yazılır.":
    "All MCP manifests, config files, extensions and AI client backups are written to a ZIP archive.",
  "Yedek Klasörünü Aç":"Open Backup Folder",
  "Yalnızca seçili MCP'nin manifest, config ve boost descriptor dosyalarını arşivleyin.":
    "Archive only the selected MCP's manifest, config and boost descriptor files.",
  "Seçili MCP'yi Yedekle":"Back Up Selected MCP", "MCP Kurulum Dizinini Taşı":"Move MCP Install Directory",
  "Kurulu MCP klasörünü başka bir Windows dizinine taşıyın.":
    "Move the installed MCP folder to another Windows directory.",
  "Mevcut Yedekler":"Existing Backups", "Son yedek: ":"Last backup: ",
  "Geri yüklemek için bir arşiv seçin.":"Choose an archive to restore.",
  "Tarih":"Date", "Ad":"Name", "Tür":"Type", "Boyut":"Size",
  "Önizle":"Preview", "Dosya listesi":"File list",
  "Bu yedek geri yüklenecek.\n\nDevam edilsin mi?":"This backup will be restored.\n\nContinue?",
  "Yedek klasörü açıldı":"Backup folder opened",
  "Yedek klasörü açılamadı":"Backup folder could not be opened",
  "AI uygulaması bağlı değil":"No AI app connected",
  "Claude, Cursor, Codex veya desteklenen bir istemciyi bağlayın.":
    "Connect Claude, Cursor, Codex or another supported client.",
  "AI Uygulamaları":"AI Apps",
  "Son kurulumda sorun var":"Last install needs attention",
  "Ayrıntılar için etkinlikleri ve MCP loglarını inceleyin.":
    "Review activity and MCP logs for details.",
  "Yakın tarihli yedek yok":"No recent backup",
  "Henüz yedek oluşturulmamış.":"No backup has been created yet.",
  "Bazı modüller dikkat istiyor":"Some modules need attention",
  " modül sağlıklı görünmüyor.":" modules do not look healthy.",
  "Ana Sayfada İncele":"Review on Home",
  "İlgilenmeniz gereken bir şey yok":"Nothing needs your attention",
  "Uygulama çalışıyor ve temel durum iyi görünüyor.":
    "The app is running and the basics look good.",
  "Başlangıç İpuçları":"Getting Started Tips",
  "Kişisel kullanım için kısa yol.":"A short path for personal use.",
  "Önce bir MCP bulun":"Find an MCP first",
  "Katalog genel amaçlıdır; belirli sunucuya özel davranış yoktur.":
    "The catalog is generic; there is no behavior special-cased for one server.",
  "Runtime'ları hazır tutun":"Keep runtimes ready",
  "Eksik çalışma ortamlarını Runtime ve Ayarlar'dan kurabilirsiniz.":
    "You can install missing runtimes from Runtime Center.",
  "Yedek alın":"Create backups",
  "Son yedek: ":"Last backup: ",
  "Henüz yedek yok.":"No backup yet.",
  "Loglar açıldı":"Logs opened",
  "Loglar açılamadı":"Could not open logs",
  "Genel Bakış":"Overview",
  "Yapılandırma":"Configuration",
  "Yedekler":"Backups",
  "Gelişmiş":"Advanced",
  "Yardım":"Help",
  "Yardım ve Tanılama":"Help and Diagnostics",
  "Sorun olduğunda nereye bakacağınızı ve ne deneyeceğinizi buradan görün.":
    "See where to look and what to try when something goes wrong.",
  "Runtime durumu iyi":"Runtime status looks good",
  "yerel gateway yanıt verdi":"local gateway responded",
  "gateway yanıtı alınamadı":"gateway did not respond",
  "geri dönüş noktaları":"restore points",
  "Runtime Denetimi":"Runtime Check", "Gateway Denetimi":"Gateway Check",
  "Başlarken":"Getting Started",
  "Önce Runtime ve Ayarları kontrol edin, sonra katalogdan MCP kurun ve AI uygulamanızı bağlayın.":
    "Check Runtime Center first, then install an MCP from the catalog and connect your AI app.",
  "Sık Sorunları Çöz":"Fix Common Problems",
  "Sık görülen sorunlar için hızlı yönlendirmeler.":"Quick guidance for common problems.",
  "MCP başlamıyor":"MCP does not start",
  "Runtime eksiklerini kontrol edin, sonra MCP loglarını açın.":
    "Check missing runtimes, then open MCP logs.",
  "AI app görmüyor":"AI app cannot see it",
  "Gateway URL'yi kopyalayın, config'i tekrar yazın ve AI uygulamasını yeniden başlatın.":
    "Copy the Gateway URL, write the config again and restart the AI app.",
  "Geri dönmek istiyorum":"I want to roll back",
  "Yedekle / Geri Yükle sayfasından son arşivi seçin.":
    "Choose the latest archive from Backup / Restore.",
  "MCP Kurulum Logları":"MCP Install Logs",
  "Kurulum veya başlatma hatasında en faydalı yer burasıdır.":
    "This is the most useful place for install or start errors.",
  "Tanılama Paketi":"Diagnostic Bundle",
  "Loglar ve kısa sistem özetini tek ZIP dosyasına yazın.":
    "Write logs and a short system summary into one ZIP file.",
  "Tanılama Paketi Oluştur":"Create Diagnostic Bundle",
  "Tanılama paketi oluşturuldu":"Diagnostic bundle created",
  "Tanılama paketi oluşturulamadı":"Could not create diagnostic bundle",
  "Uygulama Etkinliği":"Activity",
  "Tool çağrıları, MCP olayları, kurulum/güncelleme, gateway ve AI app olayları.":
    "Tool calls, MCP events, install/update, gateway and AI app events.",
  "Bu filtrede etkinlik yok.":"No activity for this filter.",
  "MCP Olayları":"MCP Events", "Kurulum Olayları":"Install Events",
  "Gateway Olayları":"Gateway Events", "AI Uygulama Olayları":"AI App Events",
  "Hatalar":"Errors",
  // -- Ilk Kurulum --
  "MCP Core Personal'ı birkaç kısa adımda hazırlayın.":
    "Prepare MCP Core Personal in a few short steps.",
  "Hoş geldiniz. Dil, klasör, runtime, gateway ve AI uygulaması adımlarını buradan kontrol edebilirsiniz.":
    "Welcome. Check language, folder, runtime, gateway and AI app steps here.",
  "Dil":"Language", "Türkçe":"Turkish", "İngilizce":"English",
  "Dili Kaydet":"Save Language", "MCP klasörü":"MCP folder",
  "Klasörü Onayla":"Confirm Folder", "Runtime kontrolü":"Runtime check",
  "Runtime ve Ayarları Aç":"Open Runtime Center", "Kontrol Edildi":"Checked",
  "Node, Python ve uv/uvx durumunu kontrol edin.":
    "Check Node, Python and uv/uvx.",
  "Gateway kontrolü":"Gateway check", "Gateway Hazır":"Gateway Ready",
  "Gateway portu":"Gateway port", "Portu Kaydet":"Save Port",
  "Yeni port, uygulama bir sonraki açılışta (Çıkış + yeniden başlatma) etkili olur; çalışan gateway anında port değiştiremez.":
    "The new port takes effect on the next launch (Quit + restart); a running gateway cannot switch ports instantly.",
  "Port kaydedildi; uygulamayı yeniden başlatınca etkili olur":
    "Port saved; it takes effect after you restart the app",
  "AI uygulaması":"AI app", "AI Uygulamalarını Aç":"Open AI Apps",
  "AI uygulamanızı şimdi bağlayabilir veya daha sonra AI Uygulamaları sayfasından devam edebilirsiniz.":
    "Connect your AI app now, or continue later from the AI Apps page.",
  "Bu Adımı Gördüm":"I Saw This Step", "Kurulumu Bitir":"Finish Setup",
  "Hazır olduğunuzda ilk kurulum durumunu tamamlandı olarak işaretleyin.":
    "When you are ready, mark first run as completed.",
  "Tamamlandı":"Completed", "Bekliyor":"Pending",
  "İlk kurulum tamamlandı":"First run completed",
  // -- MCP Ara --
  "Güvenilir kataloglarda MCP sunucularını keşfedin, gereksinimlerini inceleyin ve tek adımda kurun.":
    "Discover MCP servers in trusted catalogs, review their requirements and install in one step.",
  "MCP Kataloğu":"MCP Catalog", "Katalogda Ara":"Search Catalog",
  "İsim, kullanım amacı veya teknoloji ile arama yapabilirsiniz.":
    "Search by name, purpose or technology.",
  "Ara… (örn: dosya, veritabanı, tarayıcı)":"Search… (e.g. file, database, browser)",
  "Manuel Ekle":"Add MCP Manually", "Kaynaklar":"Sources", "Tümü ":"All ",
  "Filtreler":"Filters", "Kategori":"Category", "Runtime Tipi":"Runtime Type",
  "Kurulum Durumu":"Install Status", "Sıralama":"Sort",
  "Tüm kategoriler":"All categories", "Tüm runtime'lar":"All runtimes",
  "Tüm durumlar":"All statuses", "Kurulu olanlar":"Installed only",
  "Kurulu olmayanlar":"Not installed only", "Ada göre":"By name",
  "Kaynağa göre":"By source", "Son güncellemeye göre":"By last updated",
  "Kategori:":"Category:", "Config alanı:":"Config fields:",
  "Files":"Files", "Code":"Code", "Database":"Database", "Web":"Web",
  "Documents":"Documents", "Notes":"Notes", "Automation":"Automation",
  "Productivity":"Productivity", "Developer Tools":"Developer Tools",
  "Other":"Other",
  "Bu sistemde çalışır":"Works with your system",
  "Config gerekli":"Needs configuration",
  "Ek bilgi gerekmiyor":"No extra info needed",
  "Zaten kurulu":"Already installed",
  "Detay":"Details",
  "Runtime tipi":"Runtime type",
  "Sistem & Bakım durumu":"System status",
  " alan":" fields",
  "{count} alan":"{count} fields",
  "Kurulum özeti":"Install summary",
  "Yapılandırma alanları":"Configuration fields",
  "Bu MCP ek bilgi istemiyor.":"This MCP does not need extra information.",
  "Tool önizleme":"Tool preview",
  "Tool listesi Kurulu MCP'ler sayfasında görülebilir.":
    "The tool list is available on the Installed MCPs page.",
  "Tool listesi kurulumdan sonra kullanılabilir.":
    "Tool list is available after install.",
  "Gelişmiş: ham recipe":"Advanced: raw recipe",
  "1. MCP'yi İncele":"1. Review MCP",
  "2. Gereksinimleri Kontrol Et":"2. Check requirements",
  "Eksik: ":"Missing: ",
  "Eksik: {items}":"Missing: {items}",
  "3. Yapılandırmayı Doldur":"3. Fill configuration",
  "Ek bilgi yok":"No extra info",
  "4. Kur ve Doğrula":"4. Install and verify",
  "İlerleme ve sonuç burada görünür.":"Progress and result appear here.",
  "Kurulum hazır. Başlatınca ilerleme ve sonuç burada görünecek.":
    "Ready to install. Progress and result will appear here.",
  "Kurulum ilerliyor":"Install in progress",
  "Paket indiriliyor, yapılandırma hazırlanıyor ve MCP doğrulanıyor.":
    "Downloading the package, preparing configuration and verifying the MCP.",
  "Kurulu MCP Detayını Aç":"Open Installed MCP Detail",
  "Logları Gör":"View Logs",
  "Kuruldu, başlatılamadı":"Installed, could not start",
  "Ne oldu: ":"What happened: ",
  "Sonraki adım: config alanlarını ve runtime/log bilgisini kontrol edin.":
    "Next step: check configuration fields and runtime/log details.",
  "Başlatmayı Dene":"Try Start",
  "Kurulum tamamlanamadı":"Install could not finish",
  "Sonraki adım: gereksinimleri, config alanlarını ve internet bağlantısını kontrol edip tekrar deneyin.":
    "Next step: check requirements, configuration fields and internet connection, then try again.",
  "Aramanızla eşleşen MCP bulunamadı.":"No MCP matched your search.",
  "Manuel Ekle":"Define MCP Manually", "Tüm kaynaklar":"All sources",
  "Açıklama sağlanmamış.":"No description provided.", "Yeniden Kur":"Reinstall",
  "Kurulum tarifi yok":"No install recipe", "Arama tamamlanamadı":"Search failed",
  "Gerekli bilgiler":"Required information",
  "Anahtarlar / ortam değişkenleri":"Keys / environment variables",
  "çoklu — satır başına bir değer":"multiple — one value per line",
  // -- Kurulum sihirbazi --
  "Kurulum":"Installation", "Yeniden Kurulum":"Reinstallation", "Kaynak":"Source",
  "Kurulum tipi":"Install type", "Paket":"Package", "Çalışma şekli":"Run mode",
  "Uzak endpoint":"Remote endpoint", "Yerel süreç":"Local process",
  "Tek URL'ye eklenecek":"Will be added to the single URL",
  "Bu MCP ek bilgi istemiyor — doğrudan kurulabilir.":
    "This MCP needs no extra info — it can be installed directly.",
  "Gelişmiş: ham argümanlar":"Advanced: raw arguments",
  "Düzeltilen argümanlar":"Coerced arguments",
  "Toplam süre":"Total time", "Cold-start var mı":"Cold-start?",
  "Tool RPC toplam":"Tool RPC total", "İlk deneme":"First attempt",
  "Client yanıt encode":"Client response encode",
  "Monitoring encode":"Monitoring encode", "ölçüm yok":"not measured",
  "Tool kayıt kuyruğu":"Tool record queue", "Düşen kayıt":"Dropped records",
  "Kayıt notu":"Record note",
  "Kırpıldı (büyük yanıt)":"Truncated (large response)",
  "Gizli alanlar maskelendi":"Secret fields redacted",
  "Kaldır ve Yeniden Kur":"Remove & Reinstall",
  "Kur ve Doğrula":"Install & Verify",
  "Manuel MCP Ekleme Sihirbazı":"Manual MCP Install Wizard",
  "Kendi MCP'ni komut ya da URL ile ekle.":"Add your own MCP via command or URL.",
  "Tip":"Type", "Komut / Paket":"Command / Package", "URL":"URL",
  "Argümanlar":"Arguments", "Initialize zaman aşımı (saniye)":"Initialize timeout (seconds)",
  "Ortam değişkenleri (KEY=value, satır başına bir)":"Environment variables (KEY=value, one per line)",
  "İsim zorunlu":"Name is required", "HTTP URL zorunlu":"HTTP URL is required",
  "Komut veya paket zorunlu":"Command or package is required",
  "Manuel MCP eklendi":"Manual MCP added",
  // -- Kurulu MCP'ler --
  "Kurulu MCP'ler":"Installed MCPs",
  "MCP araçlarınızı yönetin, güncelleyin ve durumlarını takip edin.":
    "Manage, update and monitor your MCP tools.",
  "Türe Göre Filtrele":"Filter by Type",
  "Tüm Güncellemeleri Denetle":"Check All Updates",
  "Filtreye uyan MCP yok":"No MCP matches the filter",
  "Tool Testi":"Test Tools", "Güncelleme Denetle":"Check Update",
  "Hiçbir MCP yüklü değil.":"No MCP installed.",
  "MCP çalışmıyor — test için önce başlatın.":"MCP is not running — start it first to test.",
  "Tool'u seç, JSON argümanları doldur, gateway üzerinden çağır.":
    "Pick a tool, fill JSON arguments, call via the gateway.",
  "Girdi şeması":"Input schema", "Argümanlar (JSON)":"Arguments (JSON)",
  "Hepsi güncel":"All up to date", "Tamamlandı":"Completed",
  // -- Detay / yapilandir / loglar --
  "Tool sayısı":"Tool count", "Yüklendi":"Installed", "Son güncelleme":"Last update",
  "Otomatik kurtarma":"Auto-recovery", "Initialize zaman aşımı":"Initialize timeout",
  "Power-Boost uzantilari":"Power-Boost extensions",
  "Power-Boost hatalari":"Power-Boost errors", "Kurulum dizini":"Install directory",
  "Power-Boost Merkezi":"Power-Boost Center",
  "Kurulu MCP'lere doğrulanmış ek araç paketleri kurun ve canlı katalog durumunu izleyin.":
    "Install verified extra tool packs for installed MCPs and monitor their live catalog state.",
  "Power-Boost Yöneticisini Aç":"Open Power-Boost Manager",
  "Kurulu Boost":"Installed Boost", "Canlı Boost Tool":"Live Boost Tools",
  "Power-Boost yöneticisi bu build içinde bulunamadı.":
    "The Power-Boost manager was not found in this build.",
  "Komut argümanları":"Command arguments", "Ortam değişkenleri":"Environment variables",
  "Son hata":"Last error", "Çalışma logu (runtime.log)":"Runtime log (runtime.log)",
  "Kurulum logu (install.log)":"Install log (install.log)",
  "Son 150 satır. MCP başlamıyorsa nedeni genelde buradadır.":
    "Last 150 lines. If the MCP won't start, the reason is usually here.",
  "(boş — süreç henüz hata yazmadı)":"(empty — process hasn't logged errors yet)",
  "(boş)":"(empty)", "Yapılandırma uygulandı":"Configuration applied",
  "Değişiklik kaydedilince MCP yeniden başlatılır.":
    "The MCP restarts when changes are saved.",
  "Kaydet ve Yeniden Başlat":"Save & Restart",
  "Gelişmiş: ham env düzenleme (alanların kapsamadığı değişkenler)":
    "Advanced: raw env editing (variables not covered by fields)",
  // -- Tool Cagrilari --
  "AI uygulamalarından gelen MCP tool çağrılarını, sonuçlarını ve çalışma sürelerini izleyin.":
    "Monitor MCP tool calls from AI apps, their results and durations.",
  "Gösterilen Çağrı":"Calls Shown", "son 200 kayıt":"last 200 records",
  "filtrelenen sonuçlar":"filtered results", "inceleme gerektiren":"needs review",
  "Ortalama Süre":"Average Time", "filtrelenen çağrılar":"filtered calls",
  "Tool, girdi veya çıktı içinde ara…":"Search in tool, input or output…",
  "Tool Envanteri":"Tool Inventory",
  "Keşfedilen tool metadata'sı ve kullanım özeti.":"Discovered tool metadata and usage summary.",
  "MCP veya tool ara…":"Search MCP or tool…", "Kullanım":"Usage",
  "Tüm tool'lar":"All tools", "Kullanılanlar":"Used", "Hiç kullanılmayanlar":"Never used",
  "Son durum":"Last status", "Son Kullanım":"Last Used", "Çağrı Sayısı":"Call Count",
  "Ortalama":"Average", "Şema":"Schema",
  "Çalışan MCP'lerden keşfedilmiş tool yok.":"No tools discovered from running MCPs.",
  "Durum: tümü":"Status: all", "Çağrı Geçmişi":"Call History",
  "Bir satıra tıklayarak istek ve yanıt ayrıntılarını açın.":
    "Click a row to open request and response details.",
  "Zaman":"Time", "AI Uygulaması":"AI App", "İşlem":"Operation",
  "Girdi Özeti":"Input Summary", "Çıktı Özeti":"Output Summary", "Süre":"Duration",
  "Filtreye uyan tool çağrısı yok.":"No tool call matches the filter.",
  "AI Uygulamalarını Aç":"Open AI Apps",
  // -- Gateway --
  "Tüm MCP tool'ları tek URL üzerinden çalışır. Bağlantı ayarlarını yönetin ve durumu takip edin.":
    "All MCP tools run through a single URL. Manage connection settings and monitor status.",
  "Yerel MCP URL":"Local MCP URL",
  "AI uygulamalarınızda bu adresi kullanarak MCP sunucularınıza bağlanın.":
    "Use this address in your AI apps to connect to your MCP servers.",
  "Bağlantıyı Test Et":"Test Connection",
  "Bağlantı hazır":"Connection ready",
  "Dikkat gerekli":"Needs attention",
  "Sonraki adım: ":"Next step: ",
  "AI uygulamasını Local URL ile bağlayın.":"Connect the AI app with the Local URL.",
  "Tool göstermek için bir MCP kurun veya başlatın.":
    "Install or start an MCP to show tools.",
  "Yerel Gateway çalışıyor.":"Local Gateway is running.",
  "MCP initialize endpoint'i hazır.":"MCP initialize endpoint is ready.",
  "{count} tool kullanılabilir.":"{count} tools available.",
  "Public URL (Opsiyonel)":"Public URL (Optional)",
  "Kapalıyken yalnızca yerel ağdan erişilir; açıldığında internet erişimi sağlanır.":
    "When off, only local access; when on, internet access is enabled.",
  "Gateway aktif":"Gateway active", "Yüklü MCP ":"Installed MCP ",
  "bağlı servis":"connected service", "Toplam Tool":"Total Tools",
  "kullanılabilir araç":"available tools", "Son Tool Çağrısı":"Last Tool Call",
  "henüz çağrı yok":"no calls yet", "Birleşik Tool Adlandırması":"Unified Tool Naming",
  "Gateway çağrıyı ilgili MCP'ye yönlendirir ve tüm sonuçları kaydeder.":
    "The gateway routes the call to the right MCP and records all results.",
  "Tek Nokta":"Single Point",
  "Tüm MCP bağlantıları tek URL üzerinden yönetilir.":
    "All MCP connections are managed through one URL.",
  "Hızlı":"Fast",
  "Çağrı doğrudan doğru servise yönlendirilir.":"The call is routed straight to the right service.",
  "İzlenebilir":"Traceable",
  "Tool çağrıları ve süreleri kayıt altında tutulur.":"Tool calls and durations are recorded.",
  "Tüneli Kapat":"Close Tunnel", "Public URL Oluştur":"Open Public URL",
  // -- AI Uygulamalari --
  "Gateway bağlantılarını bilinen AI uygulamaları için yönetin; değişiklik öncesi config otomatik yedeklenir.":
    "Manage gateway connections for known AI apps; config is auto-backed up before changes.",
  "Bağlantıyı Kaldır":"Disconnect", "Yedeği Geri Yükle":"Restore Backup",
  "Gateway'i Ekle":"Add Gateway", "Bağlantıyı Kopyala":"Copy Connection Info",
  "Public URL":"Public URL", "Manuel Bağlantı":"Manual Connection",
  "Otomatik desteklenmeyen istemciler için config örneği.":
    "Config example for clients without automatic support.",
  "Generic MCP Client / Manuel Bağlantı":"Generic MCP Client / Manual Connection",
  "Otomatik desteklenmeyen istemciler için adım adım bağlantı bilgisi.":
    "Step-by-step connection info for clients without automatic support.",
  "1. URL seç":"1. Choose URL",
  "Bu bilgisayardaki uygulamalar için Local URL, uzak istemciler için Public URL kullanın.":
    "Use Local URL for apps on this computer and Public URL for remote clients.",
  "2. Snippet kopyala":"2. Copy snippet",
  "İstemcinizin MCP config alanına aşağıdaki örneği ekleyin.":
    "Add the example below to your client's MCP config area.",
  "3. İstemciyi yeniden başlat":"3. Restart the client",
  "Config değişikliğinden sonra çoğu istemci yeniden başlatma ister.":
    "Most clients need a restart after config changes.",
  "Otomatik desteklenmeyen istemciler için:":"For clients without automatic support:",
  "Hangi adres yazılsın?":"Which address should be written?",
  "Yerel Gateway'i Ekle":"Add Local Gateway", "Public Gateway'i Ekle":"Add Public Gateway",
  "İkisini de Ekle":"Add Both",
  "Otomatik config yok; bağlantı bilgisi kullanılır.":
    "No automatic config; connection info is used.",
  // -- Ayarlar --
  "Kurulum dizinlerini, çalışma ortamlarını ve kaynak bağlantılarını yönetin.":
    "Manage install directories, runtimes and source connections.",
  "MCP Kurulum Dizini":"MCP Install Directory",
  "Paket, config, log ve yedek dosyaları bu dizinde tutulur.":
    "Package, config, log and backup files are kept in this directory.",
  "Dizini Taşı":"Move & Save", "Runtime'lar":"Runtimes",
  "MCP paketlerinin kullandığı yönetilen çalışma ortamları.":
    "Managed runtimes used by MCP packages.",
  "Runtime":"Runtime", "Yol":"Path", "Güncelleme":"Update",
  "Hazır":"Ready", "Eksik":"Missing", "Kurulu Sürüm":"Installed Version",
  "Kullanan":"Used By", "Tümünü Kontrol Et":"Check All",
  "Node.js Kur":"Install Node.js", "uv / uvx Kur":"Install uv / uvx",
  "Kaynak Sağlayıcı Anahtarları":"Source Provider Keys",
  "Arama katalogları ve özel paket kaynakları için bağlantı bilgileri.":
    "Connection info for search catalogs and custom package sources.",
  "Smithery API Anahtarı":"Smithery API Key",
  "Özel Katalog URL / Dosya":"Custom Catalog URL / File", "Public Tunnel":"Public Tunnel",
  "Sabit public URL için ngrok veya Cloudflare bilgilerini tanımlayın.":
    "Define ngrok or Cloudflare details for a fixed public URL.",
  "ngrok Authtoken":"ngrok Authtoken", "ngrok Sabit Alan Adı":"ngrok Reserved Domain",
  "Cloudflare Tunnel Token":"Cloudflare Tunnel Token",
  "Cloudflare Public Hostname":"Cloudflare Public Hostname",
  "Uygulama Kapanışı":"Application Shutdown", "Ayarlar kaydedildi":"Settings saved",
  "Kurulum dizini güncellendi":"Install directory updated",
  "Arayüz dilini seçin. Değişiklik anında uygulanır.":
    "Choose the interface language. Applied immediately.",
  // -- Yedekle --
  "MCP tanımlarınızı ve AI uygulama yapılandırmalarınızı taşınabilir bir arşivde koruyun.":
    "Preserve your MCP definitions and AI app configs in a portable archive.",
  "Yeni Yedek Al":"Create New Backup", "Yedek Al":"Create Backup",
  "Arşivden Geri Yükle":"Restore from Archive",
  // -- onay diyaloglari (confirm) --
  "{name} kaldırılsın mı?":"Remove {name}?",
  "{name} onarılsın mı?\n\nPaket aynı sürümle temiz şekilde yeniden kurulur; yapılandırmanız korunur, sorun olursa otomatik geri alınır.":
    "Repair {name}?\n\nThe package is reinstalled cleanly at the same version; your configuration is preserved and auto-rolled back on error.",
  "MCP kurulumları şuraya taşınacak:\n{dir}\n\nDevam edilsin mi?":
    "MCP installations will be moved to:\n{dir}\n\nContinue?",
  "Bu arşiv geri yüklenecek:\n{archive}\n\nDevam edilsin mi?":
    "This archive will be restored:\n{archive}\n\nContinue?",
  "Uygulamadan çıkılacak: gateway, tüm MCP'ler ve tünel durdurulur. AI uygulamalarının bağlantısı kesilir.\n\n(Sekmeyi kapatmak uygulamayı durdurmaz; tamamen kapatmak için bu butonu kullanın.)\n\nÇıkılsın mı?":
    "The application will quit: the gateway, all MCPs and the tunnel stop. AI apps will be disconnected.\n\n(Closing the tab does not stop the app; use this button to fully shut down.)\n\nQuit?",
  // -- mesgul katmani (busyShow / withBusy) --
  "Başlatılıyor…":"Starting…", "Durduruluyor…":"Stopping…",
  "Yeniden başlatılıyor…":"Restarting…", "Kaldırılıyor…":"Removing…",
  "Güncelleniyor…":"Updating…", "Onarılıyor…":"Repairing…",
  "Güncelleme denetleniyor…":"Checking update…",
  "MCP süreci açılıyor ve tool'lar keşfediliyor.":"Starting the MCP process and discovering tools.",
  "Süreç ağacı güvenle sonlandırılıyor.":"Safely terminating the process tree.",
  "Süreç kapatılıp yeniden açılıyor.":"Stopping and restarting the process.",
  "Süreç durduruluyor ve dosyalar siliniyor.":"Stopping the process and deleting files.",
  "Yedek alınıyor, yeni sürüm kuruluyor (sorunda otomatik geri alınır).":
    "Backing up and installing the new version (auto-rolled back on error).",
  "Paket aynı sürümle temiz şekilde yeniden kuruluyor (sorunda otomatik geri alınır).":
    "Reinstalling the package cleanly at the same version (auto-rolled back on error).",
  "Kaynak ve paket deposu sorgulanıyor.":"Querying source and package repository.",
  "Tüm MCP'ler başlatılıyor…":"Starting all MCPs…",
  "Tüm MCP'ler durduruluyor…":"Stopping all MCPs…",
  "MCP'ler sırayla işleniyor; sayıya göre süre değişir.":
    "MCPs are processed one by one; time varies by count.",
  "Güncellemeler denetleniyor…":"Checking for updates…",
  "Tüm MCP'ler için kaynak ve paket deposu paralel sorgulanıyor.":
    "Querying source and package repos in parallel for all MCPs.",
  "Kurulum dizini taşınıyor…":"Moving install directory…",
  "Çalışan MCP'ler durduruluyor, klasörler taşınıyor, sonra yeniden başlatılıyor.":
    "Stopping running MCPs, moving folders, then restarting.",
  "Node.js indiriliyor ve kuruluyor…":"Downloading and installing Node.js…",
  "Resmî nodejs.org dağıtımı uygulama dizinine açılıyor (~30 MB); sisteme dokunulmaz.":
    "The official nodejs.org build is unpacked into the app directory (~30 MB); the system is untouched.",
  "uv/uvx indiriliyor ve kuruluyor…":"Downloading and installing uv/uvx…",
  "Resmî astral-sh/uv dağıtımı uygulama dizinine açılıyor (~15 MB); sisteme dokunulmaz.":
    "The official astral-sh/uv build is unpacked into the app directory (~15 MB); the system is untouched.",
  "Mevcut kurulum kaldırılıyor, ardından temiz kurulum yapılıyor.":
    "Removing the existing install, then doing a clean install.",
  "Paket indiriliyor ve kendi dizinine kuruluyor; ilk indirme birkaç dakika sürebilir.":
    "Downloading the package into its own directory; the first download may take a few minutes.",
  "Paket indiriliyor ve kendi dizinine kuruluyor.":
    "Downloading the package into its own directory.",
  "Ayarlar kaydediliyor; MCP çalışıyorsa yeniden başlatılıyor.":
    "Saving settings; restarting the MCP if it's running.",
  "Modül ve ona bağlı olanlar yeniden başlatılıyor.":"Restarting the module and its dependents.",
  "Uygulama kapatılıyor…":"Shutting down the application…",
  "Gateway, tüm MCP süreçleri ve tünel temiz şekilde durduruluyor.":
    "The gateway, all MCP processes and the tunnel are stopping cleanly.",
  "Kuruluyor… (ilk indirme 1 dk sürebilir)":"Installing… (first download may take ~1 min)",
  "yeni sürüm var":"new version available",
  "MCP-CORE Personal kapatıldı":"MCP-CORE Personal has shut down",
  "Tüm servisler durduruldu. Bu sekmeyi kapatabilirsiniz.":
    "All services stopped. You can close this tab.",
  // -- Gateway: birlesik adlandirma + tunel notlari --
  "AI uygulaması tool'ları":"The AI app sees tools as", "biçiminde görür.":" format.",
  "URL'deki erişim anahtarı olmadan dışarıdan istek reddedilir. Kullanım bittiğinde tüneli kapatabilirsiniz.":
    "Without the access key in the URL, external requests are rejected. You can close the tunnel when done.",
  "İlk kullanım için":"First use requires the",
  "binary'si gerekir (uygulama dizinine iner — sisteme kurulmaz).":
    "binary (it lands in the app directory — not installed system-wide).",
  "İndir":"Download", "Tek tıkla public URL oluşturun.":"Create a public URL in one click.",
  "Tünel aracı indiriliyor…":"Downloading tunnel tool…",
  "Binary uygulama dizinine iner; sisteme kurulmaz.":"The binary lands in the app directory; not installed system-wide.",
  "Public URL açılıyor…":"Opening public URL…",
  "Tünel kuruluyor (15-30 sn sürebilir).":"Setting up the tunnel (may take 15-30 s).",
  "Tünel kapatılıyor…":"Closing tunnel…", "Public erişim sonlandırılıyor.":"Ending public access.",
  // -- AI Uygulamalari / connectFlow --
  "ChatGPT gibi uzak istemciler bu tünel adresini kullanır.":"Remote clients like ChatGPT use this tunnel address.",
  "İnternet üzerinden erişim (anahtarlı tünel URL'i).":"Internet access (keyed tunnel URL).",
  "Tünel kapalı — önce Gateway ekranından Public URL açın.":"Tunnel is off — open a Public URL on the Gateway screen first.",
  "Bu bilgisayardaki AI uygulamaları için (http://localhost…).":"For AI apps on this computer (http://localhost…).",
  "İki ayrı kayıt yazılır (mcp-core + mcp-core-public); istemci ikisini de görür.":
    "Two separate entries are written (mcp-core + mcp-core-public); the client sees both.",
  "İnternet üzerinden erişen AI uygulamalarında bu URL'i kullanın. Tüneli kapatınca geçersiz olur.":
    "Use this URL in AI apps that access over the internet. It becomes invalid when you close the tunnel.",
  "Config Önizleme":"Config Preview", "Güncellenecek dosya":"File to update",
  "Eklenecek local URL":"Local URL to add", "Eklenecek public URL":"Public URL to add",
  "Public URL kapalı":"Public URL is off", "Yedek":"Backup",
  "Public URL Testi":"Public URL Test", "Test çalıştırılamadı: ":"Could not run test: ",
  "Gateway'de Public URL Aç":"Open Public URL on Gateway",
  "MCP erişimi":"MCP access", "Yönetim API koruması":"Management API protection",
  "erişilebilir · HTTP ":"reachable · HTTP ",
  "ulaşılamadı (zaman aşımı veya ağ)":"unreachable (timeout or network)",
  "korumalı · HTTP ":"protected · HTTP ", "AÇIK · HTTP ":"OPEN · HTTP ",
  "ChatGPT için hazır":"Ready for ChatGPT", "Tünele ulaşılamadı":"Tunnel unreachable",
  "Güvenlik uyarısı":"Security warning", "Yeniden Test Et":"Test again",
  "Public MCP erişilebilir ve yönetim API'si dışarıya kapalı.":
    "Public MCP is reachable and the management API is closed to the outside.",
  "Public adres bu makineden açılamadı.":"The public address could not be opened from this machine.",
  "Yönetim API'si (/api) public adres üzerinden erişilebilir görünüyor.":
    "The management API (/api) appears reachable over the public address.",
  "Tünelin gerçekten açık ve internetten erişilebilir olduğunu doğrulayın; birkaç saniye bekleyip tekrar deneyin. Kurumsal ağ/firewall public adresi engelliyor olabilir.":
    "Verify the tunnel is actually open and reachable from the internet; wait a few seconds and try again. A corporate network/firewall may be blocking the public address.",
  "Tünel sağlayıcınız istekleri yerel Host başlığıyla iletiyor olabilir (Host rewrite). Sağlayıcı ayarından orijinal Host başlığının KORUNMASINI sağlayın (cloudflared/ngrok varsayılanı korumadır). Yine de ChatGPT bağlantısı MCP endpoint'i için access key ile çalışır.":
    "Your tunnel provider may forward requests with a local Host header (Host rewrite). Ensure the original Host header is PRESERVED in the provider settings (cloudflared/ngrok default is to preserve). ChatGPT still connects to the MCP endpoint via the access key.",
  "Gateway yanıt vermedi. Uygulama çalışıyor mu kontrol edip tekrar deneyin.":
    "The gateway did not respond. Check that the app is running and try again.",
  "Değişiklikten önce otomatik yedek alınır.":"A backup is created automatically before the change.",
  "Manuel bağlantı":"Manual connection",
  // -- Ayarlar notlari --
  "Dizin değiştirildiğinde mevcut kurulumlar otomatik taşınır ve çalışan MCP'ler yeniden başlatılır. Uygulama ana dizini:":
    "When the directory changes, existing installs are moved automatically and running MCPs are restarted. App home directory:",
  "Yönetilen runtime dizini:":"Managed runtime directory:",
  "Alanlar boş bırakılırsa sağlayıcı geçici bir URL üretebilir. Sağlayıcı seçimi Gateway ekranından yapılır.":
    "If fields are left empty, the provider may generate a temporary URL. The provider is selected on the Gateway screen.",
  "Panel sekmesini kapatmak gateway ve MCP süreçlerini durdurmaz. Tüm süreçleri temiz biçimde sonlandırmak için sol menüdeki Çıkış eylemini kullanın.":
    "Closing the panel tab does not stop the gateway and MCP processes. Use the Quit action in the left menu to terminate all processes cleanly.",
  // -- runtime guncelleme notlari --
  "Çalışan npx MCP'leri durdurulup en güncel LTS kurulacak, sonra geri başlatılacak.":
    "Running npx MCPs are stopped, the latest LTS is installed, then restarted.",
  "Resmî dağıtımın en güncel sürümü uygulama dizinine açılıyor.":"The latest official build is unpacked into the app directory.",
  "Güncel yama uygulama dizinine indiriliyor; mevcut MCP'ler etkilenmez, yeni kurulumlarda kullanılır.":
    "The latest patch is downloaded into the app directory; existing MCPs are unaffected, it's used for new installs.",
  "Tümünü Güncelle":"Update All", "Runtime'lar güncelleniyor…":"Updating runtimes…",
  "Yönetilen runtime'lar sırayla en güncel sürüme getiriliyor; güncel olanlar atlanıyor.":
    "Managed runtimes are updated to the latest version in order; up-to-date ones are skipped.",
  "Tüm runtime'lar zaten güncel":"All runtimes are already up to date",
  "Yönetilen runtime'lar (Node, uv, Python) en güncel sürüme getirilecek; güncel olanlar atlanır.\n\n• Eski sürüm silinip en güncel sürüm kurulur\n• Çalışan npx MCP'leri kısa süreliğine durdurulup yeniden başlatılabilir\n\nDevam edilsin mi?":
    "Managed runtimes (Node, uv, Python) will be updated to the latest version; up-to-date ones are skipped.\n\n• The old version is removed and the latest is installed\n• Running npx MCPs may be briefly stopped and restarted\n\nContinue?",
  // -- uygulama guncelleme --
  "Güncelleme mevcut":"Update available", "Uygulama güncel":"Application is up to date",
  "MCP Core Personal için yeni bir sürüm hazır.":"A new MCP Core Personal version is ready.",
  "Son denetimde yeni sürüm bulunmadı.":"No new version was found in the last check.",
  "Son denetim":"Last check", "Henüz denetlenmedi":"Not checked yet",
  "Sürüm Notlarını Gör":"View Release Notes", "Güncellemeyi İndir":"Download Update",
  "Kur ve Yeniden Başlat":"Install and Restart", "Daha Sonra Hatırlat":"Remind Me Later",
  "Sürüm Notları":"Release Notes", "Sürüm notu yok.":"No release notes.",
  "Installer URL bulunamadı.":"Installer URL was not found.",
  "Güncellemeler denetlendi":"Updates checked",
  "MCP Core Personal sürüm bilgisi resmi kaynaktan okunuyor.":
    "Reading MCP Core Personal version metadata from the official source.",
  "Güncelleme indiriliyor…":"Downloading update…",
  "Installer uygulama indirme klasörüne kaydediliyor.":
    "Saving the installer into the application download folder.",
  "Güncelleme indirildi":"Update downloaded", "İndirildi":"Downloaded",
  "İndirme başarısız":"Download failed", "Installer hazırlanıyor…":"Preparing installer…",
  "Gerekirse güncelleme indirilecek, ardından installer başlatılacak.":
    "The update will be downloaded if needed, then the installer will start.",
  "Installer başlatılacak ve uygulama kapanacak.\n\nDevam edilsin mi?":
    "The installer will start and the application will close.\n\nContinue?",
  "Kurulum başlatılamadı":"Install could not be started",
  "Installer başlatıldı":"Installer started",
  "Yarın tekrar hatırlatılacak":"You will be reminded tomorrow",
  "Güncellemeler":"Updates", "Mevcut sürüm":"Current version",
  "Son görülen sürüm":"Last seen version", "Son hata":"Last error",
  "MCP Core Personal açılışta arka planda denetlenir; installer yalnız sizin onayınızla çalışır.":
    "MCP Core Personal checks in the background at startup; the installer runs only with your approval.",
  // -- configEditor --
  "Uygulanan komut argümanları:":"Applied command arguments:",
  "Aynı anahtarda yukarıdaki alan değeri kazanır. Boş değerli değişkenler MCP'ye aktarılmaz.":
    "For the same key, the field value above wins. Variables with empty values are not passed to the MCP.",
  // -- Yedekle (tam) --
  "Tüm kurulu MCP manifestleri, config dosyaları ve AI istemci yedekleri tek ZIP arşivine yazılır.":
    "All installed MCP manifests, config files and AI client backups are written into a single ZIP archive.",
  "Paketlerin büyük çalışma dosyaları arşive eklenmez; yeniden kurulabilir tanımlar ve kullanıcı yapılandırmaları korunur.":
    "Large package working files are not included; reinstallable definitions and user configs are preserved.",
  "Daha önce oluşturulmuş bir ZIP arşivindeki manifest ve config dosyalarını geri getirin.":
    "Restore manifest and config files from a previously created ZIP archive.",
  "Geri yükleme mevcut dosyaların üzerine yazabilir. İşlemden önce doğru arşivi seçtiğinizden emin olun.":
    "Restore may overwrite existing files. Make sure you select the right archive before proceeding.",
  "Yedek Kapsamı":"Backup Scope", "Geri Yükle":"Restore",
  "Mevcut Yedekler":"Existing Backups",
  "Daha önce oluşturulan ZIP arşivlerini seçip geri yükleyebilirsiniz.":
    "Select and restore ZIP archives created earlier.",
  "Tarih":"Date", "Ad":"Name", "Boyut":"Size", "Seç":"Select",
  "Henüz yedek yok.":"No backup found yet.",
  "Arşivler kurulum dizininden bağımsız yollar kullanır; farklı bir MCP köküne geri yüklenebilir.":
    "Archives use paths independent of the install directory; they can be restored to a different MCP root.",
  "MCP Tanımları":"MCP Definitions", "Sürüm, kaynak, komut ve çalışma ayarları.":"Version, source, command and runtime settings.",
  "Yapılandırmalar":"Configurations", "MCP config dosyaları ve kullanıcı alanları.":"MCP config files and user fields.",
  "AI İstemcileri":"AI Clients", "Bağlantı öncesinde alınan istemci config yedekleri.":"Client config backups taken before connecting.",
  "Yedek alınıyor…":"Creating backup…", "Manifest ve config dosyaları arşive yazılıyor.":"Writing manifest and config files into the archive.",
  "Arşiv yolu zorunlu":"Archive path is required", "Arşiv doğrulanıyor…":"Validating archive…",
  "Geri yükleniyor…":"Restoring…", "Yedek alındı":"Backup created",
  "Arşivdeki manifest ve config dosyaları yerine yazılıyor.":"Writing the archive's manifest and config files into place.",
  // -- Hakkinda (tam) --
  "MCP-CORE Personal ürün bilgisi, çalışma yaklaşımı ve mevcut sistem özeti.":
    "MCP-CORE Personal product info, approach and a summary of the current system.",
  "Servis bağımsız, local-first MCP yönetim katmanı.":"Service-independent, local-first MCP management layer.",
  "Sürüm":"Version", "Çalışan MCP":"Running MCPs", "Kullanılabilir Tool":"Available Tools",
  "Çalışma Süresi":"Uptime", "Ne Sağlar?":"What It Offers",
  "MCP sunucularını tek uygulamada keşfetmek, çalıştırmak ve AI istemcilerine sunmak için bütünleşik bir masaüstü deneyimi.":
    "An integrated desktop experience to discover, run and serve MCP servers to AI clients in one app.",
  "Keşif ve Kurulum":"Discovery & Install",
  "Farklı kataloglardan MCP bulunur; paket tipi ne olursa olsun ortak kurulum akışı kullanılır.":
    "MCPs are found across catalogs; a common install flow is used regardless of package type.",
  "Yönetilen Runtime":"Managed Runtime",
  "Node, Python ve uv çalışma ortamları merkezi olarak izlenir ve gerektiğinde hazırlanır.":
    "Node, Python and uv runtimes are monitored centrally and prepared when needed.",
  "Tek Gateway":"Single Gateway",
  "Tüm tool'lar birleşik adlandırmayla tek MCP URL üzerinden AI uygulamalarına açılır.":
    "All tools are exposed to AI apps through one MCP URL with unified naming.",
  "Gözlemlenebilirlik":"Observability",
  "Çağrılar, süreler, süreç durumları, hatalar ve otomatik kurtarmalar panelden izlenir.":
    "Calls, durations, process states, errors and auto-recoveries are monitored from the panel.",
  "Çalışma İlkeleri":"Operating Principles", "Servis Bağımsız":"Service-Independent",
  "MCP'ye özel dallanmalar yerine manifest ve protokol verisi kullanılır.":
    "Manifest and protocol data are used instead of MCP-specific branching.",
  "Tek Ana Dizin":"Single Home Directory",
  "Runtime, kurulum, log, config ve yedekler düzenli bir yerel yapıda tutulur.":
    "Runtimes, installs, logs, config and backups are kept in a tidy local structure.",
  "Geri Alınabilir":"Reversible",
  "Güncelleme ve onarım işlemleri çalışan sürümü koruyacak şekilde yürütülür.":
    "Update and repair operations run in a way that preserves the working version.",
  // -- misc + placeholder + ternary --
  "Gateway bağlantısı kurulamadı":"Could not reach the gateway", "sağlıksız":"unhealthy",
  "Çalışıyor":"Running",
  "KEY=value (satır başına bir)":"KEY=value (one per line)", "satır başına bir değer":"one value per line",
  "örn. --root C:/Calisma":"e.g. --root C:/Work",
  "stdio — tam komut veririm":"stdio — I'll give the full command",
  "npx — npm paket adı veririm":"npx — I'll give the npm package name",
  "pip — PyPI paket adı veririm":"pip — I'll give the PyPI package name",
  "http — uzak MCP URL'i veririm":"http — I'll give the remote MCP URL",
  "Taşınıyor… (çalışan MCP'ler durdurulup yeniden başlatılır)":
    "Moving… (running MCPs are stopped and restarted)",
  "bağlı modüllerde hata":"error in dependent modules",
  "smithery.ai hesabından alınır":"obtained from your smithery.ai account",
  "Tırnak desteklenir: --path \"C:\\Program Files\\...\"":"Quotes supported: --path \"C:\\Program Files\\...\"",
  "Tırnak desteklenir: \"C:\\Program Files\\...\"":"Quotes supported: \"C:\\Program Files\\...\"",
  "⚠ ngrok için authtoken gerekli — Runtime ve Ayarlar > Gelişmiş bölümüne girin.":
    "⚠ ngrok requires an authtoken — enter it under Runtime Center > Advanced.",
  "⚠ Mevcut kurulum önce tamamen kaldırılır (süreç, paket dosyaları ve yapılandırma silinir), sonra temiz kurulum yapılır.":
    "⚠ The existing install is fully removed first (process, package files and configuration are deleted), then a clean install is done.",
  // -- diger --
  "olmadı":"failed", "Güncel":"Up to date",
  // -- aiconfig istemci notlari (arka uctan gelir) --
  "Codex CLI ve Codex masaustu uygulamasi ayni config.toml dosyasini kullanir; tek eklemeyle ikisi de baglanir.":
    "Codex CLI and the Codex desktop app share the same config.toml; one entry connects both.",
  "ChatGPT yalniz uzak (public) MCP baglayici destekler: Gateway ekranindan Public URL acin, cikan adresi ChatGPT > Settings > Connectors bolumune ekleyin.":
    "ChatGPT only supports remote (public) MCP connectors: open a Public URL on the Gateway screen and add the address under ChatGPT > Settings > Connectors."
};
/* UI i18n denetimi: gorunur kopya (subtitle, menuStrip, bolum basligi, badge)
   icin eksik EN cevirileri — EN modunda Turkce sizmasin. */
Object.assign(EN, {
  "Power-Boost yöneticisi açıldı.":"Power-Boost manager opened.",
  "AI Bağlantısı":"AI Connection",
  "AI uygulamanızı bağlayın":"Connect your AI app",
  "Arşivi önizleyip kontrollü geri dönüş yapın.":"Preview the archive and roll back safely.",
  "Bağlantı Adımları":"Connection Steps",
  "Bağlantıyı test edin, logları açın veya bağlantı ayarlarına geçin.":"Test the connection, open logs, or go to connection settings.",
  "Başlat, durdur, yeniden başlat ve toplu aksiyonları tek ekrandan yürütün.":"Start, stop, restart and run bulk actions from one screen.",
  "CSV veya JSON çıktısı alın.":"Export as CSV or JSON.",
  "Canlı merkez":"Live hub",
  "ChatGPT gibi uzak istemciler için anahtarlı public URL opsiyoneldir.":"A keyed public URL is optional for remote clients like ChatGPT.",
  "Destek için tanılama paketini ZIP olarak üretin.":"Generate a diagnostics bundle as a ZIP for support.",
  "Desteklenen AI Uygulamaları":"Supported AI Apps",
  "Desteklenen istemcilerde config dosyası güvenli şekilde güncellenir.":"For supported clients the config file is updated safely.",
  "Desteklenmeyen istemciler için genel bağlantı bilgilerini kullanın.":"Use the generic connection details for unsupported clients.",
  "Desteklenmeyen istemciler için snippet ve URL hazırdır.":"A snippet and URL are ready for unsupported clients.",
  "Dil, tarayıcı, başlangıç ve tünel ayarlarını düzenleyin.":"Edit language, browser, startup and tunnel settings.",
  "Durumu, önerilen aksiyonu ve son etkinlikleri görün.":"See status, the suggested action and recent activity.",
  "Eksik veya eski runtime'ları kuyruk mantığıyla güncelleyin.":"Update missing or outdated runtimes via a queue.",
  "Eksik çalışma ortamlarını tamamlayın.":"Complete missing runtimes.",
  "En yaygın istemciler için hızlı kurulum yapın. Claude Desktop, Cursor veya Codex ile başlayın.":"Quick setup for the most common clients. Start with Claude Desktop, Cursor or Codex.",
  "Filtre tüm kayıtlarda çalışır; ilk ekranda son 50 çağrı gösterilir.":"Filters apply to all records; the first screen shows the last 50 calls.",
  "Gateway Yönetimi":"Gateway Management",
  "Gateway'i Claude, Cursor, Codex veya başka istemciye ekleyin.":"Add the gateway to Claude, Cursor, Codex or another client.",
  "Geliştirici Araçları":"Developer Tools",
  "Gereksinimi Gör":"View Requirements",
  "Geri Yükleme":"Restore",
  "Geri yükle":"Restore",
  "Güvenli Public":"Secure Public",
  "Hazır reçetelerden uygun MCP'yi bulun.":"Find the right MCP from ready-made recipes.",
  "Henüz kurulu MCP yok. Katalogdan kurulum yapabilir veya manuel MCP ekleyebilirsiniz.":"No MCPs installed yet. Install from the catalog or add an MCP manually.",
  "Her MCP için sürüm kontrolü ve güvenli güncelleme akışı kullanın.":"Use version checks and a safe update flow for each MCP.",
  "Her değişiklikten önce config yedeği oluşturulur.":"A config backup is created before every change.",
  "Hızlı Gateway Bilgisi":"Quick Gateway Info",
  "Hızlı Kurtarma Akışı":"Quick Recovery Flow",
  "Katalog, runtime ve durum filtreleriyle doğru MCP'yi bulun.":"Find the right MCP with catalog, runtime and status filters.",
  "Katalogda olmayan özel MCP'leri komut veya URL ile ekleyin.":"Add custom MCPs not in the catalog via command or URL.",
  "Katalogdan Başla":"Start from Catalog",
  "Katalogdan veya manuel akıştan ilk MCP'yi kurun.":"Install your first MCP from the catalog or the manual flow.",
  "Kurulu MCP'leri başlatın, güncelleyin ve test edin.":"Start, update and test installed MCPs.",
  "Kurulum ve başlatma hatalarında önce logları açın.":"For install and startup errors, open the logs first.",
  "Kurulum öncesi Node, Python ve uv durumunu kontrol edin.":"Check Node, Python and uv status before installing.",
  "Kurulum öncesi runtime ve config ihtiyacını kontrol edin.":"Check runtime and config needs before installing.",
  "Log Odaklı":"Log-Focused",
  "MCP Core Personal'ın çalışma modeli ve mevcut sistem özeti.":"How MCP Core Personal works and a current system summary.",
  "MCP yönetimi bu bilgisayar üzerinde çalışır; sunucu bağımsızdır.":"MCP management runs on this computer; no server required.",
  "Manifest, config ve istemci ayarları için geri dönüş noktaları oluşturun.":"Create restore points for manifest, config and client settings.",
  "Manifest, config, uzantı ve AI client yedeklerini birlikte alın.":"Back up manifest, config, extensions and AI client settings together.",
  "Masaüstündeki AI uygulamaları için yerel gateway URL kullanılır.":"Desktop AI apps use the local gateway URL.",
  "Otomatik Bağla":"Auto Connect",
  "Riskli değişiklik öncesi yalnız seçili MCP'yi yedekleyin.":"Back up only the selected MCP before a risky change.",
  "Runtime Kontrolü":"Runtime Check",
  "Runtime Sağlığı":"Runtime Health",
  "Runtime işlemi sıraya alındı":"Runtime task queued",
  "Runtime kurulduktan sonra bu MCP'yi yeniden açıp kurulumu tamamlayabilirsiniz.":"After the runtime is installed you can reopen this MCP and finish setup.",
  "Runtime'ları kurun":"Install runtimes",
  "Runtime, tarayıcı, başlangıç ve bağlantı ayarlarını yönetin.":"Manage runtime, browser, startup and connection settings.",
  "Sağlık Kontrolü":"Health Check",
  "Son çağrı ve süreleri ikonlarla tarayın.":"Scan recent calls and durations with icons.",
  "Sonraki adım:":"Next step:", "Sonraki adım: ":"Next step: ",
  "Taşındı:":"Moved:", "Taşındı: ":"Moved: ",
  "Test çalıştırılamadı:":"Test could not run:",
  "Test çalıştırılamadı: ":"Test could not run: ",
  "Tool testleri, detay paneli ve log erişimi aynı karttan yapılır.":"Tool tests, the detail panel and log access are on the same card.",
  "Tool çağrılarını, süreleri ve dikkat isteyen olayları takip edin.":"Track tool calls, durations and events that need attention.",
  "Tool, client ve durum filtresini hızlı uygulayın.":"Quickly apply tool, client and status filters.",
  "Toplu Güncelle":"Bulk Update",
  "Tüm tool'lar tek MCP bağlantısı üzerinden AI uygulamalarına sunulur.":"All tools are served to AI apps over a single MCP connection.",
  "Uygulama Davranışı":"App Behavior",
  "Uygulamayı çalışır hale getirmek için bu menüleri sırayla izleyin.":"Follow these menus in order to get the app running.",
  "Yedek alın, önizleyin ve geri yükleyin.":"Create, preview and restore backups.",
  "Yedek içeriği doğrulandı.":"Backup contents verified.",
  "Yeni MCP bulun, gereksinimleri görün ve kuruluma geçin.":"Find new MCPs, see requirements and proceed to install.",
  "Yeni kullanıcıyı kaybolmadan sonuca götüren sıralı başlangıç akışı.":"A guided onboarding flow that gets new users to the finish without getting lost.",
  "Çağrılar, süreler, hatalar ve sağlık bilgileri takip edilir.":"Calls, durations, errors and health are tracked.",
  "Önerilen Sıradaki Adım":"Suggested Next Step",
  "İlk MCP":"First MCP",
  "İlk MCP server'ınızı kurun":"Install your first MCP server",
  "Operasyon":"Operations", "Gözlem":"Monitoring", "Koruma":"Protection",
  "Ürün":"Product", "Kurulum":"Setup",
  "Bağlantı kesildi":"Connection lost",
  "Uygulama kapanmış olabilir; gateway'e ulaşılamıyor. Uygulama açıksa birkaç saniye sonra tekrar deneyin, kapattıysanız bu pencereyi kapatabilirsiniz.":"The app may have closed; the gateway is unreachable. If it is still running, retry in a few seconds; if you quit, you can close this window.",
  "Pencereyi Kapat":"Close Window",
  "başarılı çağrı":"successful calls", "dikkat gerekenler":"need attention",
  "farklı istemci":"distinct clients", "tespit edildi":"detected",
  "gateway'e bağlı":"connected to gateway", "config yazılır":"config written",
  "elle eklendi":"added manually",
  "Çalışma Ortamları":"Runtimes",
  "Node, Python ve uv buradan yönetilir; Docker ve C++ Build Tools sistemdedir.":"Node, Python and uv are managed here; Docker and C++ Build Tools are system-managed.",
  "Tarayıcı, başlangıç, klasör ve bağlantı":"Browser, startup, folder and connection",
});
Object.assign(EN, {
  "Başlangıç":"Start",
  "MCP Yönetimi":"MCP Yönetimi",
  "Bağlantılar":"Connection Layer",
  "Sistem & Bakım":"System & Maintenance",
  "Destek":"Support & Info",
  "Kontrol Merkezi":"Control Center",
  "Kurulum Akışı":"Onboarding Wizard",
  "Tool Çağrıları":"Tool Activity",
  "AI App Bağlantıları":"AI App Connections",
  "Tanılama / Yardım":"Diagnostics / Help",
  "Ürün Bilgisi":"Product Info",
  "MCP veya tool ara":"Search MCP or tool"
});

/* Metin dugumu icinde GECEN parca cevirileri (interpolasyonlu etiketler). */
const EN_FRAG = {
  "Hata: ":"Error: ", "Yüklendi: ":"Installed: ", "Son güncelleme: ":"Last update: ",
  "Kaynak: ":"Source: ", "Tür: ":"Type: ", "Gereksinim: ":"Requirement: ",
  "Kurulum tipi":"Install type", "güncelleme: ":"update: ", "mevcut":"available",
  "kez otomatik kurtarıldı":"times auto-recovered", "kez":"times",
  " temel + ":" base + ", " boost)":" boost)", "sonuç":"results",
  "kayıt gösteriliyor":"records shown", "MCP için güncelleme var":"MCP have updates",
  "Güncelleme var: ":"Update available: ", "Güncellendi: ":"Updated: ",
  "Onarıldı":"Repaired", "Güncelleme hatası: ":"Update error: ",
  "Onarım hatası: ":"Repair error: ", "Yedek alındı: ":"Backup created: ",
  "Tool çağrısı: ":"Tool call: ", "MCP başlatıldı: ":"MCP started: ",
  "MCP durduruldu: ":"MCP stopped: ", "MCP kuruldu: ":"MCP installed: ",
  "MCP kaldırıldı: ":"MCP removed: ", "MCP güncellendi: ":"MCP updated: ",
  "MCP otomatik kurtarıldı: ":"MCP auto-recovered: ",
  "MCP süreci beklenmedik şekilde kapandı: ":"MCP process exited unexpectedly: ",
  "Güncelleme başarısız, eski sürüme dönüldü: ":"Update failed, rolled back: ",
  "Yapılandırma güncellendi: ":"Configuration updated: ",
  "Tool listesi değişti: ":"Tool list changed: ", "Gateway hazır: ":"Gateway ready: ",
  "Çekirdek başladı: ":"Kernel started: ", "modül":"modules",
  "Çekirdek durduruldu":"Kernel stopped", "Modül başlatılamadı: ":"Module failed to start: ",
  "Modül onarıldı: ":"Module repaired: ", "Public tünel açıldı":"Public tunnel opened",
  "Public tünel kapatıldı":"Public tunnel closed",
  "AI istemcisine bağlandı: ":"Connected to AI client: ",
  "AI istemcisi bağlantısı kaldırıldı: ":"AI client disconnected: ",
  "Kurulum dizini taşındı":"Install directory moved",
  "güncellendi":"updated", "güncelleniyor…":"updating…",
  "kuruldu: ":"installed: ", "indiriliyor ve kuruluyor…":"downloading and installing…",
  "Denetlenemeyen MCP: ":"Could not check MCP: ", "yeniden kuruluyor…":"reinstalling…",
  " kuruluyor…":" installing…", "Kuruldu ve başlatıldı.":"Installed and started.",
  "Kuruldu; başlatma hatası: ":"Installed; start error: ",
  "MCP kuruldu ve çalışıyor":"MCP installed and running",
  "Kuruldu (başlatılamadı)":"Installed (failed to start)",
  "Kaydedildi, MCP yeniden başlatıldı.":"Saved, MCP restarted.",
  "Kaydediliyor…":"Saving…", "Taşınıyor…":"Moving…", "kurulum taşındı":"installations moved",
  "Yedeği geri yüklendi":"Backup restored",
  "Bağlandı":"Connected", "uygulamayı yeniden başlatın":"restart the app",
  "Bu istemci manuel: snippet kullanın":"This client is manual: use the snippet",
  // -- arka uctan gelen ASCII-Turkce mesajlar (toast/drawer'da gosterilir) --
  "Kurulu degil":"Not installed", "surec calismiyor":"process not running",
  "bilinmeyen arac":"unknown tool", "baglanti kapatildi":"connection closed",
  "yanit vermedi":"did not respond", "yanit vermeden kapandi":"exited without responding",
  "bilinmeyen eylem":"unknown action", "gecersiz id":"invalid id",
  "bulunamadi":"not found", "ic hata":"internal error", "POST kullanin":"use POST",
  "panel yalnizca yerel erisime acik":"panel is local-access only",
  "yonetim API'si yalnizca yerel erisime acik":"management API is local-access only",
  "yerel olmayan Origin reddedildi":"non-local Origin rejected",
  "kurulu degil":"not installed", "zaten calisiyor":"is already running",
  "surec baslatilamadi":"process could not start", "gecersiz istek":"invalid request",
  "Bilinmeyen Power-Boost":"Unknown Power-Boost", "Hedef MCP artik kurulu degil":"Target MCP is no longer installed",
  // -- interpolasyonlu toast/hucre parcalari --
  "geri alma yapıldı":"rolled back",
  "yeniden başlatılamayan: ":"could not restart: ",
  "etkinleşmesi için Windows'u yeniden başlatın":"restart Windows to take effect",
  "Tamamlandı; sorunlu: ":"Completed; problems: ", "Tamamlandı":"Completed",
  "Denetim hatası: ":"Check error: ", "yeni kurulumlarda kullanılır":"used for new installs",
  "sistem kurulumu, panelden güncellenmez":"system install, not updated from the panel",
  " ile birlikte":" together with", "güncellenir":"is updated",
  "Argümanlar geçerli JSON değil: ":"Arguments are not valid JSON: ",
  "kurtarıldı":"recovered", "Hedef":"Target", "alanı zorunlu":"is required",
  "Oluşturuldu: ":"Created: ", "İstek ":"Request ",
  " saniyede tamamlanmadı":" seconds — request timed out",
  "Kuruldu; başlatma hatası":"Installed; start error",
  "Bazı runtime'lar güncellenemedi: ":"Some runtimes could not be updated: ",
  // -- kaynak/katalog sekme etiketleri + sik gecen MCP adi/aciklama parcalari
  //    (katalogdan bagimsiz: hangi kaynaktan gelirse gelsin cevrilir) --
  "Onerilenler":"Recommended", "Ozel Katalog":"Custom Catalog",
  "(resmi)":"(official)", "Kurulu v":"Installed v",
  // -- MCP adlarindaki Turkce parcalar (katalog verisi; ad standalone gelir) --
  " resmi)":" official)", "resmi, uzak":"official, remote",
  "resmi uzak":"official remote", "resmi Work IQ":"official Work IQ",
  "Belgeleri":"Documents", "yerel masaustu":"local desktop",
  "bilgisayar kontrolu":"computer control",
  "Bilgisayar Kontrol":"Computer Control",
  "terminal + dosya + office":"terminal + files + office",
  "DuckDuckGo Arama (anahtarsiz)":"DuckDuckGo Search (no API key)",
  "Resmi referans server":"Official reference server",
  "kurulum gerektirmez":"requires no installation",
  "bu bakimli muadil onun yerini alir":"this maintained equivalent replaces it"
};

/* 2026-06 EN hardening: recently added dashboard sections generate their DOM
   after page load. Keep these strings in the legacy text-node translator so
   switching to English does not leave Turkish copy behind. */
Object.assign(EN, {
  "AI Uygulamaları":"AI Apps",
  "Gateway bağlantılarını bilinen AI uygulamaları için yönetin; değişiklik öncesi config otomatik yedeklenir.":"Manage gateway connections for known AI apps; config is backed up automatically before changes.",
  "Toplam Uygulama":"Total Apps",
  "Bağlı":"Connected",
  "Otomatik Config":"Automatic Config",
  "Manuel Bağlantı":"Manual Connection",
  "Toplu Bağlantıyı Göster":"Show Bulk Connect",
  "Bağlantıyı Kopyala":"Copy Connection",
  "Manuel · Public URL":"Manual · Public URL",
  "Otomatik config yok; bağlantı bilgisi kullanılır.":"No automatic config; use the connection details.",
  "CLI ve masaüstü istemcisi aynı config dosyasını kullanır.":"The CLI and desktop client use the same config file.",
  "için otomatik config dosyasına gateway ekleyin.":"add the gateway to the automatic config file.",
  "için mcp.json dosyasına gateway bilgilerini ekleyin.":"add the gateway details to mcp.json.",
  "Değişikliğin etkili olması için uygulamayı yeniden başlatın.":"Restart the app for the change to take effect.",
  "Public URL'yi Kopyala":"Copy Public URL",
  "Public URL'yi Test Et":"Test Public URL",
  "Bağlantıyı Kaldır":"Remove Connection",
  "Yedeği Geri Yükle":"Restore Backup",
  "Gateway'i Ekle":"Add Gateway",
  "Bağlantı Adımları":"Connection Steps",
  "Gateway URL'sini kopyala":"Copy the gateway URL",
  "Uygulamayı seç":"Choose the app",
  "Config'e ekle veya bilgiyi yapıştır":"Add it to config or paste the details",
  "Uygulamayı yeniden başlat":"Restart the app",
  "Hızlı Gateway Bilgisi":"Quick Gateway Info",
  "Yerel Gateway URL":"Local Gateway URL",
  "Public Gateway URL":"Public Gateway URL",
  "Önerilen Sıradaki Adım":"Suggested Next Step",
  "En yaygın istemciler için hızlı kurulum yapın. Claude Desktop, Cursor veya Codex ile başlayın.":"Quick setup for the most common clients. Start with Claude Desktop, Cursor or Codex.",
  "Gateway Sayfasını Aç →":"Open Gateway Page →",
  "Genel MCP Client / Manuel Bağlantı":"Generic MCP Client / Manual Connection",
  "Desteklenmeyen istemciler için genel bağlantı bilgilerini kullanın.":"Use the generic connection details for unsupported clients.",
  "URL seç":"Choose URL",
  "Yerel veya public gateway URL'sini seçin.":"Choose the local or public gateway URL.",
  "Snippet'i kopyala":"Copy the snippet",
  "Örnek yapılandırmayı kullanın.":"Use the example configuration.",
  "İstemciyi yeniden başlat":"Restart the client",
  "Yapılandırmayı kaydedin.":"Save the configuration.",
  "Örneği Kopyala":"Copy Example",
  "Otomatik config destekleyen istemcileri tek tek güvenli akışla bağlayın.":"Connect clients that support automatic config one by one with a safe flow.",
  "Config yolu":"Config path",
  "Bağla":"Connect",
  "ChatGPT için önce Gateway sayfasından Public URL açın":"Open a Public URL from the Gateway page first for ChatGPT",
  "Public URL kopyalandı — ChatGPT > Settings > Connectors'a ekleyin":"Public URL copied — add it under ChatGPT > Settings > Connectors",
  "Public URL test ediliyor…":"Testing Public URL…",
  "Tünel erişimi ve güvenlik kontrol ediliyor.":"Checking tunnel reachability and security.",
  "Public URL Testi":"Public URL Test",
  "Gateway yanıt vermedi. Uygulama çalışıyor mu kontrol edip tekrar deneyin.":"Gateway did not respond. Check that the app is running and try again.",
  "Tünel kapalı":"Tunnel is closed",
  "Gateway'de Public URL Aç":"Open Public URL in Gateway",
  "Tamam":"OK",
  "Sorun":"Problem",
  "erişilebilir · HTTP ":"reachable · HTTP ",
  "ulaşılamadı (zaman aşımı veya ağ)":"unreachable (timeout or network)",
  "korumalı · HTTP ":"protected · HTTP ",
  "AÇIK · HTTP ":"OPEN · HTTP ",
  "ChatGPT için hazır":"Ready for ChatGPT",
  "Public MCP erişilebilir ve yönetim API'si dışarıya kapalı.":"Public MCP is reachable and the management API is closed to the outside.",
  "Tünele ulaşılamadı":"Tunnel could not be reached",
  "Public adres bu makineden açılamadı.":"The public address could not be opened from this machine.",
  "Tünelin gerçekten açık ve internetten erişilebilir olduğunu doğrulayın; birkaç saniye bekleyip tekrar deneyin. Kurumsal ağ/firewall public adresi engelliyor olabilir.":"Make sure the tunnel is really open and reachable from the internet; wait a few seconds and try again. A corporate network/firewall may be blocking the public address.",
  "Güvenlik uyarısı":"Security warning",
  "Yönetim API'si (/api) public adres üzerinden erişilebilir görünüyor.":"The management API (/api) appears reachable through the public address.",
  "Tünel sağlayıcınız istekleri yerel Host başlığıyla iletiyor olabilir (Host rewrite). Sağlayıcı ayarından orijinal Host başlığının KORUNMASINI sağlayın (cloudflared/ngrok varsayılanı korumadır). Yine de ChatGPT bağlantısı MCP endpoint'i için access key ile çalışır.":"Your tunnel provider may be forwarding requests with the local Host header (Host rewrite). Make sure the provider preserves the original Host header (cloudflared/ngrok do this by default). The ChatGPT connection still uses an access key for the MCP endpoint.",
  "MCP erişimi":"MCP reachability",
  "Yönetim API koruması":"Management API protection",
  "Yeniden Test Et":"Test Again",
  "Hangi adres yazılsın?":"Which address should be written?",
  "Config Önizleme":"Config Preview",
  "Güncellenecek dosya":"File to update",
  "Manuel bağlantı":"Manual connection",
  "Eklenecek local URL":"Local URL to add",
  "Eklenecek public URL":"Public URL to add",
  "Public URL kapalı":"Public URL is off",
  "Yedek":"Backup",
  "Değişiklikten önce otomatik yedek alınır.":"An automatic backup is created before the change.",
  "Yerel Gateway'i Ekle":"Add Local Gateway",
  "Bu bilgisayardaki AI uygulamaları için (http://localhost…).":"For AI apps on this computer (http://localhost…).",
  "Public Gateway'i Ekle":"Add Public Gateway",
  "İnternet üzerinden erişim (anahtarlı tünel URL'i).":"Access over the internet (keyed tunnel URL).",
  "Tünel kapalı — önce Gateway ekranından Public URL açın.":"Tunnel is closed — open a Public URL from the Gateway screen first.",
  "İkisini de Ekle":"Add Both",
  "İki ayrı kayıt yazılır (mcp-core + mcp-core-public); istemci ikisini de görür.":"Two separate entries are written (mcp-core + mcp-core-public); the client sees both.",
  "Bu istemci manuel: snippet kullanın":"This client is manual: use the snippet",
  "Eklendi, ama: ":"Added, but: ",
  "Tamam — uygulamayı yeniden başlatın":"Done — restart the app",
  "Tüm MCP tool'ları tek URL üzerinden çalışır. Bağlantı ayarlarını yönetin ve durumu takip edin.":"All MCP tools run through one URL. Manage connection settings and monitor status.",
  "Aktif":"Active",
  "Yayınlanan Tool":"Published Tools",
  "tek MCP endpoint":"single MCP endpoint",
  "gateway üzerinden":"through the gateway",
  "Local First":"Local First",
  "Masaüstündeki AI uygulamaları için yerel gateway URL kullanılır.":"Desktop AI apps use the local gateway URL.",
  "Güvenli Public":"Secure Public",
  "ChatGPT gibi uzak istemciler için anahtarlı public URL opsiyoneldir.":"A keyed public URL is optional for remote clients like ChatGPT.",
  "Test Et":"Test",
  "Initialize ve tools/list kontrolleriyle bağlantıyı doğrulayın.":"Verify the connection with initialize and tools/list checks.",
  "Yerel MCP URL":"Local MCP URL",
  "AI uygulamalarınızda bu adresi kullanarak MCP sunucularınıza bağlanın.":"Use this address in your AI apps to connect to your MCP servers.",
  "Bağlantıyı Test Et":"Test Connection",
  "Public URL (Opsiyonel)":"Public URL (Optional)",
  "Kapalıyken yalnızca yerel ağdan erişilir; açıldığında internet erişimi sağlanır.":"When closed it is local-only; when opened it enables internet access.",
  "Gateway Yönetimi":"Gateway Management",
  "Bağlantıyı test edin, logları açın veya bağlantı ayarlarına geçin.":"Test the connection, open logs, or go to connection settings.",
  "Port ve Tünel Ayarları":"Port and Tunnel Settings",
  "Birleşik Tool Adlandırması":"Unified Tool Naming",
  "Gateway çağrıyı ilgili MCP'ye yönlendirir ve tüm sonuçları kaydeder.":"The gateway routes the call to the related MCP and records all results.",
  "AI uygulaması tool'ları":"AI apps see tools",
  "biçiminde görür.":"in this format.",
  "Tek Nokta":"Single Point",
  "Tüm MCP bağlantıları tek URL üzerinden yönetilir.":"All MCP connections are managed through one URL.",
  "Hızlı":"Fast",
  "Çağrı doğrudan doğru servise yönlendirilir.":"Calls are routed directly to the right service.",
  "İzlenebilir":"Observable",
  "Tool çağrıları ve süreleri kayıt altında tutulur.":"Tool calls and durations are recorded.",
  "Tüneli Kapat":"Close Tunnel",
  "URL'deki erişim anahtarı olmadan dışarıdan istek reddedilir. Kullanım bittiğinde tüneli kapatabilirsiniz.":"External requests are rejected without the access key in the URL. You can close the tunnel when you are done.",
  "İlk kullanım için":"First use requires",
  "binary'si gerekir (uygulama dizinine iner — sisteme kurulmaz).":"binary (downloaded into the app directory — not installed system-wide).",
  "İndir":"Download",
  "ngrok için authtoken gerekli — Runtime ve Ayarlar > Gelişmiş bölümüne girin.":"ngrok requires an authtoken — enter it under Runtime & Settings > Advanced.",
  "Public URL Oluştur":"Create Public URL",
  "Tek tıkla public URL oluşturun.":"Create a public URL with one click.",
  "Bağlantı hazır":"Connection ready",
  "Dikkat gerekli":"Attention required",
  "Yerel Gateway çalışıyor.":"Local Gateway is running.",
  "MCP initialize endpoint'i hazır.":"MCP initialize endpoint is ready.",
  "{count} tool kullanılabilir.":"{count} tools available.",
  "Loglar açıldı":"Logs opened",
  "Loglar açılamadı":"Could not open logs",
  "Tanılama":"Diagnostics",
  "Sorun olduğunda nereye bakacağınızı ve ne deneyeceğinizi buradan görün.":"See where to look and what to try when something goes wrong.",
  "Sağlık Kontrolü":"Health Check",
  "Runtime, gateway ve yedek durumunu tek sayfada inceleyin.":"Review runtime, gateway and backup status on one page.",
  "Log Odaklı":"Log-Focused",
  "Kurulum ve başlatma hatalarında önce logları açın.":"For install and startup errors, open the logs first.",
  "Paketle":"Bundle",
  "Destek için tanılama paketini ZIP olarak üretin.":"Generate a diagnostics ZIP bundle for support.",
  "Tanılama Paketi":"Diagnostics Bundle",
  "Runtime Denetimi":"Runtime Check",
  "Runtime durumu iyi":"Runtime status is good",
  "Gateway Denetimi":"Gateway Check",
  "yerel gateway yanıt verdi":"local gateway responded",
  "gateway yanıtı alınamadı":"no gateway response",
  "Yedekler":"Backups",
  "geri dönüş noktaları":"restore points",
  "Düşen kayıt":"Dropped records",
  "Tool kayıt kuyruğu: ":"Tool log queue: ",
  "Hızlı Kurtarma Akışı":"Quick Recovery Flow",
  "Önce Runtime ve Ayarları kontrol edin, sonra katalogdan MCP kurun ve AI uygulamanızı bağlayın.":"Check Runtime & Settings first, then install an MCP from the catalog and connect your AI app.",
  "Sorun Giderme Rehberi":"Troubleshooting Guide",
  "Sık görülen sorunlar için hızlı yönlendirmeler.":"Quick directions for common issues.",
  "MCP başlamıyor":"MCP does not start",
  "Runtime eksiklerini kontrol edin, sonra MCP loglarını açın.":"Check missing runtimes, then open MCP logs.",
  "AI app görmüyor":"AI app does not see it",
  "Gateway URL'yi kopyalayın, config'i tekrar yazın ve AI uygulamasını yeniden başlatın.":"Copy the Gateway URL, write the config again and restart the AI app.",
  "Geri dönmek istiyorum":"I want to roll back",
  "Yedekle / Geri Yükle sayfasından son arşivi seçin.":"Choose the latest archive from Backup / Restore.",
  "MCP Kurulum Logları":"MCP Install Logs",
  "Kurulum veya başlatma hatasında en faydalı yer burasıdır.":"This is the most useful place for install or startup errors.",
  "Loglar ve kısa sistem özetini tek ZIP dosyasına yazın.":"Write logs and a short system summary into one ZIP file.",
  "Tanılama Paketi Oluştur":"Create Diagnostics Bundle",
  "Tanılama paketi oluşturuldu":"Diagnostics bundle created",
  "Tanılama paketi oluşturulamadı":"Diagnostics bundle could not be created",
  "Yedek alınıyor…":"Creating backup…",
  "Manifest ve config dosyaları arşive yazılıyor.":"Manifest and config files are being written to the archive.",
  "Oluşturuldu: ":"Created: ",
  "Yedek alındı":"Backup created",
  "Hakkında":"About",
  "MCP-CORE Personal ürün bilgisi, çalışma yaklaşımı ve mevcut sistem özeti.":"MCP-CORE Personal product information, operating model and current system summary.",
  "Servis bağımsız, local-first MCP yönetim katmanı.":"A service-independent, local-first MCP management layer.",
  "Sürüm ":"Version ",
  "Çalışan MCP":"Running MCPs",
  "Kullanılabilir Tool":"Available Tools",
  "Çalışma Süresi":"Uptime",
  "Ne Sağlar?":"What It Provides",
  "MCP sunucularını tek uygulamada keşfetmek, çalıştırmak ve AI istemcilerine sunmak için bütünleşik bir masaüstü deneyimi.":"An integrated desktop experience for discovering, running and exposing MCP servers to AI clients in one app.",
  "Keşif ve Kurulum":"Discovery & Install",
  "Farklı kataloglardan MCP bulunur; paket tipi ne olursa olsun ortak kurulum akışı kullanılır.":"MCPs are found from different catalogs; every package type uses one common install flow.",
  "Yönetilen Runtime":"Managed Runtime",
  "Node, Python ve uv çalışma ortamları merkezi olarak izlenir ve gerektiğinde hazırlanır.":"Node, Python and uv runtimes are monitored centrally and prepared when needed.",
  "Tek Gateway":"Single Gateway",
  "Tüm tool'lar birleşik adlandırmayla tek MCP URL üzerinden AI uygulamalarına açılır.":"All tools are exposed to AI apps through one MCP URL with unified naming.",
  "Gözlemlenebilirlik":"Observability",
  "Çağrılar, süreler, süreç durumları, hatalar ve otomatik kurtarmalar panelden izlenir.":"Calls, durations, process states, errors and auto-recoveries are monitored from the panel.",
  "Çalışma İlkeleri":"Operating Principles",
  "Servis Bağımsız":"Service-Independent",
  "MCP'ye özel dallanmalar yerine manifest ve protokol verisi kullanılır.":"Manifest and protocol data are used instead of MCP-specific branching.",
  "Tek Ana Dizin":"Single Home Directory",
  "Runtime, kurulum, log, config ve yedekler düzenli bir yerel yapıda tutulur.":"Runtimes, installs, logs, config and backups are kept in a tidy local structure.",
  "Geri Alınabilir":"Reversible",
  "Güncelleme ve onarım işlemleri çalışan sürümü koruyacak şekilde yürütülür.":"Update and repair operations run in a way that preserves the working version."
});
Object.assign(EN_FRAG, {
  "Kurulu MCP'lere doğrulanmış ek araç paketleri kurun ve canlı katalog durumunu izleyin.":
    "Install verified extra tool packs for installed MCPs and monitor their live catalog state.",
  "Boost ekleme, güncelleme, kaldırma ve protokol sağlık denetimini ayrı yönetici penceresinde yapın.":
    "Add, update, remove, and protocol-check Boosts in the separate manager window.",
  "Yalnız çalışan uzantıların araçları gateway tarafından AI'ya ilan edilir.":
    "Only tools from running extensions are advertised to AI by the gateway.",
  "Power-Boost yöneticisi bu build içinde bulunamadı.":
    "The Power-Boost manager was not found in this build.",
  "Henüz Power-Boost kurulmamış.":"No Power-Boost is installed yet.",
  "Yöneticiyi açıp kurulu bir MCP seçin.":"Open the manager and select an installed MCP.",
  "Power-Boost Yöneticisini Aç":"Open Power-Boost Manager",
  "Power-Boost Yöneticisi":"Power-Boost Manager",
  "AI kataloğunda öncelikli":"prioritized in the AI catalog",
  "çalışıyor":"running",
  " için otomatik config dosyasına gateway ekleyin.":" add the gateway to the automatic config file.",
  " için mcp.json dosyasına gateway bilgilerini ekleyin.":" add the gateway details to mcp.json.",
  "Eklendi, ama: ":"Added, but: ",
  "Hata: ":"Error: ",
  "Sürüm ":"Version ",
  " çalışma süresi":" uptime",
  "Public URL kopyalandı":"Public URL copied",
  "uygulamayı yeniden başlatın":"restart the app",
  " için önce Gateway sayfasından Public URL açın":" open a Public URL from the Gateway page first"
});

/* 2026-06 EN leak fix (Claude): Yedek kartlari, Runtime kaynak/aksiyon
   rozetleri ve tunnel limit notu icin eksik ceviriler. Bu metinler runtime
   verisinden veya backend'den uretildigi icin statik tarama disindaydi. */
Object.assign(EN, {
  "Yedek Arşivi":"Backup Archive",
  "ilk yedek önerilir":"first backup recommended",
  "Yedeklenebilir MCP":"Backupable MCPs",
  "manifest ve config":"manifest and config",
  "Arşiv Formatı":"Archive Format",
  "runtime ve sistem araçları":"runtime and system tools",
  "MCP Core yönetiyor":"Managed by MCP Core",
  "Sistem & Bakım yönetiyor":"System-managed",
  "Kurulu değil":"Not installed",
  // {x} = runtime adi (node/uv); t() ile dogru Ingilizce sira saglanir.
  "{x} ile yönetilir":"managed with {x}",
  "{x} güncellenince birlikte yenilenir.":"renewed together when {x} updates."
});
/* Tunnel limit notu backend'de (tunnel.py) dinamik URL ile uretilir; parca
   bazli ceviri dinamik URL'i bozmadan calisir (kaynak ASCII-foldlu yazim). */
Object.assign(EN_FRAG, {
  "Sabit URL: ":"Fixed URL: ",
  " — her acilista ayni adres.":" — same address every launch.",
  "(ngrok free: 1 eszamanli tunel.)":"(ngrok free: 1 concurrent tunnel.)",
  "ngrok free: 1 eszamanli tunel.":"ngrok free: 1 concurrent tunnel.",
  "SABIT URL icin ":"For a FIXED URL, ",
  "URL her aciliste degisir.":"the URL changes on each launch.",
  "Quick Tunnel: hesapsiz, ":"Quick Tunnel: no account, ",
  "dashboard.ngrok.com > Domains'ten ucretsiz statik alan adinizi alip Runtime ve Ayarlar > Gelismis bolumune girin.":
    "get your free static domain from dashboard.ngrok.com > Domains and enter it under Runtime & Settings > Advanced.",
  "Cloudflare panelindeki Public Hostname'in service adresi gateway portunuza isaret etmeli (or. http://localhost:8787).":
    "The Public Hostname's service address in the Cloudflare panel must point to your gateway port (e.g. http://localhost:8787)."
});

/* i18n tamlik yamasi: tests/test_ui_i18n.py'nin saptadigi, EN modda Turkce
   sizan toast/confirm/durum dizeleri. Yeni kullanici-gorunur dize eklerken
   karsiligini BURAYA da ekleyin; test aksi halde kirmizi olur. */
Object.assign(EN, {
  "Ana menü":"Main menu",
  "Çalıştırılacak runtime işlemi yok":"No runtime operation to run",
  "MCP yedeği alındı":"MCP backup created",
  "Geri alınıyor…":"Rolling back…",
  "Geri alındı":"Rolled back",
  "Geri alma hatası":"Rollback error",
  "Önceki çalışan sürüm geri yükleniyor.":
    "Restoring the previous working version.",
  "Tanılanıyor…":"Diagnosing…",
  "Teşhis yapılamadı":"Diagnosis failed",
  "Bulunan runtime güncellemeleri sırayla çalışacak. Bir runtime başarısız olursa diğerleri denenmeye devam eder.\n\nDevam edilsin mi?":
    "Found runtime updates will run in order. If one runtime fails, the others are still attempted.\n\nContinue?",
  "{name} önceki çalışan sürüme döndürülsün mü?\n\nSon güncellemeden önceki paket ve yapılandırma geri yüklenir.":
    "Roll {name} back to the previous working version?\n\nThe package and configuration from before the last update are restored.",
  // -- durum cubugu / ana sayfa / kurulu / cagrilar --
  "MCP çalışıyor":"MCPs running", "24 sa çağrı":"calls in 24h",
  "Çağrı / 24 sa":"Calls / 24h", "son 50 kayıt":"last 50 records",
  "AI: tümü":"AI: all", "İncelenecek":"To review", "kapalı":"off",
  "Keşfet":"Discover", "Yönet":"Manage", "İzle":"Monitor",
  "Tanıla":"Diagnose", "Gözlemlenebilir":"Observable",
  "Daha Eski Çağrıları Yükle":"Load Older Calls",
  "Yanıt boyutu":"Response size", "Yönlendirme":"Routing",
  "Performans Kırılımı":"Performance Breakdown", "Sağlık":"Health",
  "Açıklama":"Description", "Öneriler":"Suggestions", "İpucu:":"Tip:",
  "Doğrulama adımları":"Verification steps", "İptal Et":"Cancel",
  "Komut (yaklaşık)":"Command (approximate)",
  "Çalışma dizini":"Working directory", "Son sürüm":"Latest version",
  "Durum yükleniyor…":"Loading status…", "Yükleniyor…":"Loading…",
  "Tüm MCP'leri başlat":"Start all MCPs",
  "Tüm MCP'leri durdur":"Stop all MCPs",
  "Tüm güncellemeleri denetle":"Check all updates",
  "Henüz MCP kurulmamış":"No MCP installed yet",
  "İlk kurulum için katalogdan başlayın. Kurulumdan sonra bu sayfada çalıştırma, güncelleme, log ve tool test işlemleri görünecek.":
    "Start from the catalog for your first install. After installing, run, update, log and tool-test actions appear on this page.",
  // -- kurulum / runtime akisi --
  "Eksik çalışma ortamı":"Missing runtime",
  "Kuruldu ve başlatıldı":"Installed and started",
  "MCP'yi başlat":"Start the MCP",
  "Çalışma ortamı hazır, kuruluma devam ediliyor…":
    "Runtime ready, continuing installation…",
  "Çalışma ortamı indiriliyor; ilk kurulum birkaç dakika sürebilir.":
    "Downloading the runtime; the first install can take a few minutes.",
  "Gelişmiş: Kurulum Planı":"Advanced: Install Plan",
  "Gelişmiş: gateway portunu değiştir":"Advanced: change gateway port",
  "Gelişmiş bölümüne girin.":"enter it under the Advanced section.",
  "Yeni port, uygulamayı kapatıp yeniden açınca etkili olur.":
    "The new port takes effect after you close and reopen the app.",
  "Node (kullanılan)":"Node (in use)", "Python (kullanılan)":"Python (in use)",
  // -- ilk kurulum sihirbazi --
  "çalışma ortamı":"runtime", "kurulum adımı":"setup step",
  "kurulum akışı":"setup flow",
  "Kurulum yolu net: önce altyapı, sonra MCP, en son AI client.":
    "A clear setup path: infrastructure first, then MCPs, finally the AI client.",
  "MCP Core Personal'ı kullanmaya başlamak için aşağıdaki adımları sırayla yapın: önce":
    "To get started with MCP Core Personal, follow these steps in order: first open",
  "'nden çalışma ortamlarını kurun, sonra":
    "and install the runtimes, then open",
  "'ndan bir MCP server kurun, ardından":
    "and install an MCP server, then use the",
  "sayfasından AI uygulamanızı tek yerel gateway adresiyle bağlayın.":
    "page to connect your AI app with the single local gateway address.",
  "Runtime ve Ayarlar'da Node.js, Python ve uv gibi gerekli çalışma ortamlarını kurun veya güncelleyin. MCP'lerin çoğu bunlardan birine ihtiyaç duyar.":
    "Install or update required runtimes such as Node.js, Python and uv in Runtime & Settings. Most MCPs need one of them.",
  "MCP Kataloğu'ndan ihtiyacınız olan bir MCP server bulun ve “Kur” ile tek tıkla yerelinize kurun. Kurulu MCP'leri “Kurulu MCP'ler” sayfasından yönetebilirsiniz.":
    "Find the MCP server you need in the MCP Catalog and install it locally with one click via “Install”. Manage installed MCPs on the “Installed MCPs” page.",
  "Tüm MCP'leriniz tek bir yerel gateway adresiyle sunulur. Bu adresi AI Uygulamaları sayfasındaki bağlama yardımcılarıyla Claude / Cursor / VS Code / Codex'e ekleyin.":
    "All your MCPs are served through a single local gateway address. Add it to Claude / Cursor / VS Code / Codex with the connect helpers on the AI Apps page.",
  "Hazır olduğunuzda ilk kurulumu tamamlandı olarak işaretleyin; bu sekme gizlenir ve dilediğinizde menülerden devam edebilirsiniz.":
    "When you are ready, mark first run as completed; this tab is hidden and you can continue from the menus anytime.",
  "Her yeni sohbete başlarken AI uygulamanızdan strateji aracını":
    "At the start of every new chat, ask your AI app to call the strategy tool",
  "çağırmasını isteyin. Böylece AI, tool'ları en verimli ve doğru şekilde kullanır.":
    "first. This way the AI uses the tools in the most efficient and correct way.",
  // -- ayarlar / masaustu penceresi --
  "Uygulama Ayarları":"App Settings", "Masaüstü Penceresi":"Desktop Window",
  "Kapatınca tray'e küçült":"Minimize to tray on close",
  "Simge durumuna alınca tray'e gizle":"Hide to tray when minimized",
  "Uygulama WebView2 native penceresinde açılır; ayrı bir tarayıcı kullanılmaz.":
    "The app opens in a native WebView2 window; no separate browser is used.",
  "Codex (CLI ve Masaüstü)":"Codex (CLI & Desktop)",
  "MCP Kataloğu'nu Aç":"Open MCP Catalog",
  "Bağladım / Gördüm":"Connected / Seen",
  "Katalog":"Catalog",
  "Kaynak / Yol":"Source / Path"
});
Object.assign(EN_FRAG, {
  " dosya geri yüklendi":" files restored",
  "AÇIK · HTTP ":"OPEN · HTTP ",
  "erişilebilir · HTTP ":"reachable · HTTP ",
  "korumalı · HTTP ":"protected · HTTP ",
  // dinamik degerle birlesen dugumler (tam eslesme calismaz; parca gerekir)
  " çalışıyor":" running",
  "Config alanı: ":"Config fields: ",
  "Tool kayıt kuyruğu: ":"Tool log queue: ",
  " · daha eski kayıt var":" · older records exist",
  "Tek tıkla public URL oluşturun.":"Create a public URL with one click.",
  "Otomatik (şu an: ":"Automatic (currently: ",
  // Backend artik hata metinlerini aktif dilde uretir (i18n.py); asagidaki
  // parcalar ESKI surumde kalici duruma yazilmis Turkce mesajlar ve TR log
  // kuyruklari icin istemci-tarafi guvenlik agidir.
  "başlatma hatası":"start error",
  "Kurulum etkinlestirilmedi; onceki calisan surum korundu. Ayrinti: ":
    "The install was not activated; the previous working version was kept. Detail: ",
  "Python sanal ortami olusturuldu ancak uv, venv Python yorumlayicisini dogrulayamadi (Windows guvenilmeyen baglama noktasi). Sorun surerse veri dizinini yerel bir diske tasiyin":
    "The Python virtual environment was created, but uv could not verify the venv interpreter (Windows untrusted mount point). If the problem persists, move the data directory to a local disk",
  "Guncelleme tamamlanamadi (surum ":"The update could not complete (version ",
  "indirilebilir yeni surum yok":"no new version is available to download",
  "kurulum zaten suruyor":"an install is already in progress",
  "indirilen installer bulunamadi":"the downloaded installer was not found"
});

/* Sablon icindeki cok-satirli metin dugumleri (girinti + satir kirilmasi)
   tek-satir sozluk anahtariyla eslessin diye boslukla-sadelestirilmis indeks. */
// Katalog girdilerinin (curated.json) ve kalan metinlerin İngilizcesi.
Object.assign(EN, {
  "Dosya okuma/yazma/arama. Resmi referans server; erisim verdiginiz klasorlerle sinirlanir.":"Read, write and search files. Official reference server, limited to the folders you allow.",
  "Terminal komutlari calistirma, surec yonetimi ve dosya islemleri; PDF/DOCX/XLSX okuma-duzenleme. Arsivlenmis Windows CLI ve Newman araclarinin yerine bakimli ve genis kapsamli secenek.":"Run terminal commands, manage processes and work with files; read and edit PDF, DOCX and XLSX. A maintained replacement for the archived Windows CLI and Newman tools.",
  "Web sayfasi indirme ve LLM icin markdown'a cevirme. Resmi referans server.":"Downloads web pages and converts them to Markdown for the model. Official reference server.",
  "Bilgi grafigi tabanli kalici hafiza. Resmi referans server.":"Persistent memory based on a knowledge graph. Official reference server.",
  "Markdown dosyalarinda yerel, insan-okur kalici hafiza/not sistemi.":"Local, human-readable persistent memory and notes stored in Markdown files.",
  "Word, Excel, PowerPoint, PDF ve daha fazlasini markdown'a cevirir. Microsoft resmi paketi.":"Converts Word, Excel, PowerPoint, PDF and more to Markdown. Official Microsoft package.",
  "DOCX/ODT, XLSX/ODS ve PPTX/ODP belgelerini tek MCP ile okur, olusturur ve duzenler. Hedefli metin, hucre/formul, slayt, disari aktarma ve Office/OpenDocument format donusumu sunar.":"Reads, creates and edits DOCX/ODT, XLSX/ODS and PPTX/ODP documents with one MCP. Offers targeted text, cell and formula, slide, export and Office/OpenDocument conversion tools.",
  "Bilgisayarda KURULU Outlook'a baglanir (COM; bulut/OAuth yok): mail listeleme, tam govde okuma, gonderme, yanit, arama, klasor tasima, ekler + takvim ve gorevler (29 arac).":"Connects to the Outlook INSTALLED on this PC (COM; no cloud or OAuth): list, read, send, reply to, search and move mail, attachments, plus calendar and tasks (29 tools).",
  "Outlook e-posta/takvim erisimi (Microsoft Graph, cihaz girisiyle). Yerel Outlook icin 'Outlook (yerel masaustu)' girdisini tercih edin.":"Outlook mail and calendar access (Microsoft Graph, device sign-in). For Outlook installed on this PC, prefer the 'Outlook (local desktop)' entry.",
  "Chrome'u baslatip kontrol etme, sayfa inceleme, performans/ag analizi, ekran goruntusu.":"Starts and controls Chrome: page inspection, performance and network analysis, screenshots.",
  "Tarayici otomasyonu: sayfa gezinme, form doldurma, test ve kazima.":"Browser automation: navigate pages, fill in forms, test and scrape.",
  "Postman koleksiyonlari, ortamlar ve API testleri (Postman API anahtariyla).":"Postman collections, environments and API tests (with a Postman API key).",
  "Yerel git depolari: status, diff, commit, log, branch islemleri.":"Local Git repositories: status, diff, commit, log and branch operations.",
  "Repo, issue, PR, actions yonetimi. GitHub'in resmi uzak MCP'si; kurulum gerektirmez.":"Manage repositories, issues, pull requests and actions. GitHub's official remote MCP; nothing to install.",
  "GitLab projeleri, merge request, issue ve pipeline yonetimi. GitLab'in resmi uzak MCP sunucusuna OAuth ile baglanir; GitLab.com ve Self-Managed desteklidir.":"Manage GitLab projects, merge requests, issues and pipelines. Connects to GitLab's official remote MCP server with OAuth; supports GitLab.com and Self-Managed.",
  "kubectl tabanli kume yonetimi: pod, deployment, log, apply. Mevcut kubeconfig'i kullanir.":"kubectl-based cluster management: pods, deployments, logs, apply. Uses your existing kubeconfig.",
  "Uzak sunucularda SSH ile komut calistirma. Tek kurulumda birden cok sunucu tanimlanabilir; AI araclari sunucuyu adiyla secer.":"Runs commands on remote servers over SSH. One installation can hold several servers; the AI picks a server by name.",
  "Azure kaynaklari: storage, cosmos, app config ve daha fazlasi (az login oturumunu kullanir).":"Azure resources: storage, Cosmos DB, App Configuration and more (uses your az login session).",
  "Elasticsearch indekslerinde arama, sorgu ve inceleme. Kullanimdan kaldirilan npm paketi yerine Elastic'in resmi Docker imajini kullanir.":"Search, query and inspect Elasticsearch indices. Uses Elastic's official Docker image instead of the deprecated npm package.",
  "Jenkins job/build yonetimi: tetikleme, durum, loglar.":"Manage Jenkins jobs and builds: trigger, status, logs.",
  "Jira, Confluence ve Compass verilerine Atlassian'in resmi Rovo MCP sunucusu uzerinden OAuth ile erisir.":"Accesses Jira, Confluence and Compass data with OAuth through Atlassian's official Rovo MCP server.",
  "Jira ve Confluence Server/Data Center kurulumlari icin topluluk sunucusu. Atlassian Cloud kullaniyorsaniz resmi Rovo MCP kaydini tercih edin.":"Community server for Jira and Confluence Server/Data Center installations. On Atlassian Cloud, prefer the official Rovo MCP entry.",
  "Web kazima ve tarama: JS render, derin tarama, yapilandirilmis veri cikarimi (ucretsiz katmani var).":"Web scraping and crawling: JavaScript rendering, deep crawls, structured data extraction (free tier available).",
  "AI odakli web arama ve arastirma (ucretsiz katmani var).":"AI-focused web search and research (free tier available).",
  "Gercek zamanli web arama, icerik cikarma ve tarama. Tavily'nin resmi uretim-hazir MCP sunucusu; ucretsiz katman var.":"Real-time web search, content extraction and crawling. Tavily's official production MCP server; free tier available.",
  "API anahtari gerektirmeyen ucretsiz web arama + sayfa icerigi alma.":"Free web search and page content without an API key.",
  "SQLite veritabaninda sorgu, sema inceleme ve CRUD. (Eski resmi referans server arsivlendi ve yamasiz SQL injection acigi tasiyor; bu bakimli muadil onun yerini alir.)":"Query, inspect the schema of and edit SQLite databases. (The old official reference server is archived and has an unpatched SQL injection flaw; this maintained alternative replaces it.)",
  "Windows uygulamalarini erisilebilirlik agaci ve yerel UI Automation ile hizli ve isabetli kontrol eder; pencere, uygulama, fare, klavye, ekran durumu, dosya ve PowerShell araclari sunar. Piksel/OCR tabanli araclara gore birincil secenektir.":"Controls Windows apps quickly and accurately through the accessibility tree and native UI Automation; offers window, app, mouse, keyboard, screen state, file and PowerShell tools. The first choice over pixel/OCR-based tools.",
  "Windows-MCP'nin erisilebilirlik agacinda goremedigi ozel cizimli veya GPU tabanli arayuzler icin gorsel/OCR geri-donus secenegi. Fare, klavye, ekran goruntusu ve metin tespitini birlikte sunar.":"Visual/OCR fallback for custom-drawn or GPU-based interfaces that Windows-MCP cannot see in the accessibility tree. Combines mouse, keyboard, screenshots and text detection.",
  "Teams mesajlasma, kanal/sohbet okuma-yazma, arama ve kullanici yonetimi (Microsoft Graph). Ilk kullanimda 'authenticate' tool'u ile cihaz girisi yapilir.":"Teams messaging, reading and writing channels and chats, search and user management (Microsoft Graph). On first use, sign in on a device with the 'authenticate' tool.",
  "Microsoft'un resmi uzak Word MCP sunucusu. OneDrive'daki Word belgelerini okur ve anlar, yeni belge olusturur, yorum ekler ve yorumlara yanit verir.":"Microsoft's official remote Word MCP server. Reads and understands Word documents in OneDrive, creates documents, adds comments and replies to them.",
  "pptx olusturma, okuma ve duzenleme: slayt, metin, tablo, gorsel, sablon destegi (PowerPoint kurulumu gerekmez).":"Create, read and edit pptx files: slides, text, tables, images and templates (PowerPoint not required).",
  "Kod yazarken kutuphanelerin GUNCEL dokumantasyonunu ve dogru API kullanimini getirir. Gelistiriciler icin en populer MCP'lerden; anahtarsiz calisir.":"Brings UP-TO-DATE library documentation and correct API usage while you write code. One of the most popular MCPs for developers; works without a key.",
  "Brave'in resmi arama MCP'si: web, haber, gorsel, video arama (ucretsiz API katmani var).":"Brave's official search MCP: web, news, image and video search (free API tier available).",
  "MongoDB resmi MCP'si: veritabani sorgulama, koleksiyon yonetimi, Atlas destegi.":"MongoDB's official MCP: query databases, manage collections, Atlas support.",
  "PostgreSQL sorgulama, sema inceleme, indeks onerisi ve saglik analizi. (Eski resmi referans server arsivlendi ve SQL injection acigi tasiyor; bu bakimli muadil onun yerini alir.)":"PostgreSQL queries, schema inspection, index advice and health analysis. (The old official reference server is archived and has an SQL injection flaw; this maintained alternative replaces it.)",
  "Konteyner, imaj, volume ve compose yonetimi (yerel Docker'i kullanir).":"Manage containers, images, volumes and Compose (uses your local Docker).",
  "Obsidian kasanizda not okuma/yazma/arama (Local REST API eklentisi gerekir).":"Read, write and search notes in your Obsidian vault (requires the Local REST API plugin).",
  "Notion calisma alaninizda sayfa/veritabani arama, okuma, olusturma ve guncelleme. Notion'in resmi MCP sunucusu (entegrasyon token'i ile).":"Search, read, create and update pages and databases in your Notion workspace. Notion's official MCP server (with an integration token).",
  "Karmasik problemleri adim adim dusunme araci. Resmi referans server.":"A tool for thinking through complex problems step by step. Official reference server.",
  "Saat dilimi donusumleri ve guncel zaman.":"Time zone conversions and the current time.",
  "Hugging Face Hub'da model, veri kumesi ve Space arama/inceleme + topluluk araclari. Hugging Face'in resmi uzak MCP sunucusu; kurulum gerektirmez.":"Search and inspect models, datasets and Spaces on the Hugging Face Hub, plus community tools. Hugging Face's official remote MCP server; nothing to install.",
  "Desktop Commander (terminal + dosya + office)":"Desktop Commander (terminal + files + office)",
  "LibreOffice Belgeleri (Writer + Calc + Impress)":"LibreOffice Documents (Writer + Calc + Impress)",
  "Outlook (yerel masaustu)":"Outlook (local desktop)",
  "GitHub (resmi, uzak)":"GitHub (official, remote)",
  "GitLab (resmi uzak MCP)":"GitLab (official remote MCP)",
  "Windows-MCP (UI Automation + bilgisayar kontrolu)":"Windows-MCP (UI Automation + computer control)",
  "Bilgisayar Kontrol + OCR":"Computer Control + OCR",
  "Microsoft Word (resmi Work IQ)":"Microsoft Word (official Work IQ)",
  "PowerPoint Belgeleri":"PowerPoint Documents",
  "Erisilebilecek Dizin":"Accessible Folder",
  "MCP'nin okuyup yazabilecegi klasor.":"The folder the MCP may read and write.",
  "LibreOffice soffice Yolu":"LibreOffice soffice Path",
  "Otomatik bulunamazsa soffice calistirilabilir dosyasinin tam yolu.":"Full path of the soffice executable if it is not found automatically.",
  "LibreOffice (soffice) bulunamadi; tam belge donusumu icin kurun.":"LibreOffice (soffice) was not found; install it for full document conversion.",
  "Klasik Outlook (OUTLOOK.EXE) kurulu ve acik olmali.":"Classic Outlook (OUTLOOK.EXE) must be installed and open.",
  "Entra ID'de kayitli uygulama kimligi (Graph izinli).":"ID of an app registered in Entra ID (with Graph permissions).",
  "Chrome veya Edge kurulu olmali.":"Chrome or Edge must be installed.",
  "Playwright Chromium tarayicisini kur":"Install the Playwright Chromium browser",
  "\"Bearer ghp_...\" bicininde Personal Access Token.":"Personal Access Token in the form \"Bearer ghp_...\".",
  "GitLab.com icin varsayilani kullanin. Self-Managed icin kendi HTTPS adresinizin sonuna /api/v4/mcp ekleyin.":"Use the default for GitLab.com. For Self-Managed, append /api/v4/mcp to your own HTTPS address.",
  "kubectl bulunamadi; Kubernetes erisimi icin kurun.":"kubectl was not found; install it for Kubernetes access.",
  "Kubeconfig Yolu":"Kubeconfig Path",
  "Varsayilan disinda bir kubeconfig kullaniyorsaniz tam yolu.":"Full path, if you use a kubeconfig other than the default.",
  "Sunucular":"Servers",
  "Satir basina BIR sunucu: name=AD,host=IP,port=22,user=KULLANICI,password=PAROLA. Parola yerine anahtar dosyasi icin password yerine privateKey=C:/yol/id_rsa yazin. 'name' AI'in sunucuyu sectigi addir.":"ONE server per line: name=NAME,host=IP,port=22,user=USER,password=PASSWORD. To use a key file, write privateKey=C:/path/id_rsa instead of password. The AI selects the server by 'name'.",
  "Kullanici":"User",
  "API Token / Parola":"API Token / Password",
  "Jira Server/Data Center kullanici profilinden uretilen PAT.":"PAT created in your Jira Server/Data Center user profile.",
  "Confluence kullanilacaksa URL ile birlikte doldurun.":"Fill in together with the URL if you use Confluence.",
  "firecrawl.dev'den ucretsiz alinir.":"Free from firecrawl.dev.",
  "dashboard.exa.ai'den ucretsiz alinir.":"Free from dashboard.exa.ai.",
  "app.tavily.com'dan ucretsiz alinir.":"Free from app.tavily.com.",
  "api-dashboard.search.brave.com'dan ucretsiz alinir.":"Free from api-dashboard.search.brave.com.",
  "Veritabani Dosyasi":"Database File",
  "TENANT_ID bolumunu Microsoft Entra tenant kimliginizle degistirin.":"Replace TENANT_ID with your Microsoft Entra tenant ID.",
  "Baglanti Adresi":"Connection String",
  "PostgreSQL baglanti URL'i. Varsayilan kisitli (salt-okunur) erisim modudur; yazma icin Gelismis'ten --access-mode=unrestricted verin.":"PostgreSQL connection URL. The default is restricted (read-only) access; to allow writes, pass --access-mode=unrestricted under Advanced.",
  "Obsidian > Local REST API eklentisi ayarlarindan.":"From Obsidian > Local REST API plugin settings.",
  "notion.so > Settings > Connections > entegrasyonlar'dan olusturup ilgili sayfalari entegrasyona baglayin.":"Create it under notion.so > Settings > Connections > integrations and connect the pages you need to the integration.",
  "huggingface.co > Settings > Access Tokens'tan olusturun; \"Bearer hf_...\" biciminde girin.":"Create it under huggingface.co > Settings > Access Tokens; enter it as \"Bearer hf_...\".",
  "Manuel Kur":"Install Manually",
  "Gateway, VS Code kullanici mcp.json dosyasina HTTP sunucusu olarak eklenir; baglanti durumu otomatik tespit edilir.":"The gateway is added to the VS Code user mcp.json as an HTTP server; the connection status is detected automatically.",
  "MANUEL":"MANUAL",
  "Yerel Gateway URL'sini kopyala":"Copy the local gateway URL",
  "Public Gateway URL'sini kopyala":"Copy the public gateway URL",
});
Object.assign(EN, {
  "Genişlet":"Extend",
  "Kurulacak":"Will install",
  "Kuruldu / Kontrol edildi":"Installed / Checked",
  "Önce Runtime ve Ayarlar'dan kurun.":"Install it in Runtime & Settings first.",
  "Tool listesi yeniden kontrol edildi ve MCP Gateway'e eklendi.":"The tool list was checked again and the MCP was added to the gateway.",
  "Tamamlanan":"Completed",
  "Bir MCP kurdum":"I installed an MCP",
  "Kurulumu bitirin":"Finish setup",
  "Manuel MCP Ekle":"Add MCP Manually",
  "Kendi MCP komutunuzu veya URL'nizi ekleyin.":"Add your own MCP command or URL.",
  "AI Tool Katalog Senkronu":"AI Tool Catalog Sync",
  "Power-Boost sonrası gateway değişikliği bağlı istemcilere anında bildirir. ChatGPT yayınlanmış uygulamalarında ayrıca Actions > Refresh gerekebilir.":"After a Power-Boost change the gateway notifies connected clients immediately. Published ChatGPT apps may also need Actions > Refresh.",
  "cloudflared İndir":"Download cloudflared",
  "ngrok İndir":"Download ngrok",
  "ornek-mcp__tool-adi":"example-mcp__tool-name",
});
Object.assign(EN_FRAG, {
  "gateway aracı · limitli AI'lar için arama/dispatch dahil":"gateway tools \u00b7 search/dispatch included for limited AIs",
  "⚠ Bu MCP için gerekli runtime eksik (":"\u26a0 A runtime this MCP needs is missing (",
  "Tam format destegi, disari aktarma ve donusum icin LibreOffice kurulu olmali":"LibreOffice must be installed for full format support, export and conversion",
  "Erken surum; kritik belgelerde yedekli kullanin":"Early version; back up critical documents",
  "Klasik Outlook (OUTLOOK.EXE) kurulu ve ACIK olmali":"Classic Outlook (OUTLOOK.EXE) must be installed and OPEN",
  "Ilk erisimde Outlook'un izin penceresini onaylayin":"Approve Outlook's permission dialog on first access",
  "GitLab Premium veya Ultimate":"GitLab Premium or Ultimate",
  "GitLab MCP Beta ozelligi etkin olmali":"The GitLab MCP Beta feature must be enabled",
  "Ilk baglantida tarayicida OAuth onayi":"OAuth approval in the browser on first connection",
  "Docker Desktop kurulu ve calisir durumda olmali":"Docker Desktop must be installed and running",
  "Atlassian Cloud sitesi":"Atlassian Cloud site",
  "Ingilizce Windows arayuzu onerilir":"English Windows display language recommended",
  "Onizleme surumu":"Preview version",
  "Microsoft 365 Copilot lisansi":"Microsoft 365 Copilot license",
  "Agent 365 yonetici onayi ve Word MCP izni":"Agent 365 admin approval and Word MCP permission",
  "Ilk baglantida Microsoft OAuth girisi":"Microsoft OAuth sign-in on first connection",
});
const EN_NORM = {};
for (const _k in EN) EN_NORM[_k.replace(/\s+/g, " ")] = EN[_k];
/* Parca anahtarlarini UZUNDAN KISAYA sirala: bir parca digerinin alt-dizesiyse
   (or. "kurulu degil" ile "Hedef MCP artik kurulu degil"), once UZUN/ozgul olan
   cevrilsin; yoksa kisa parca onu bozar ve uzun ceviri hic uygulanmaz. */
const EN_FRAG_KEYS = Object.keys(EN_FRAG).sort((a, b) => b.length - a.length);
function _tphrase(s){
  if (LANG !== "en" || !s) return s;
  const k = String(s).trim();
  if (EN[k]) return String(s).replace(k, EN[k]);
  const kc = k.replace(/\s+/g, " ");
  if (EN_NORM[kc]) return EN_NORM[kc];
  let out = String(s);
  for (const f of EN_FRAG_KEYS) if (out.indexOf(f) !== -1) out = out.split(f).join(EN_FRAG[f]);
  return out;
}
/* Bir DOM agacindaki metin dugumlerini ve placeholder/title oznitelikerini cevir. */
function translateTree(root){
  if (LANG !== "en" || !root) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const n of nodes){
    if (!n.nodeValue || !n.nodeValue.trim()) continue;
    const nv = _tphrase(n.nodeValue);
    if (nv !== n.nodeValue) n.nodeValue = nv;
  }
  if (root.querySelectorAll)
    root.querySelectorAll("[placeholder],[title],[aria-label]").forEach(el => {
      ["placeholder","title","aria-label"].forEach(a => {
        if (el.hasAttribute(a)){
          const v = el.getAttribute(a), nv = _tphrase(v);
          if (nv !== v) el.setAttribute(a, nv);
        }
      });
    });
}
/* Acik kullanim: cevrilmis metni ({k} yer tutuculariyla) uret. */
function t(s, vars){
  let r = _tphrase(s);
  if (vars) for (const k in vars) r = r.split("{"+k+"}").join(vars[k]);
  return r;
}
const ICONS = {
  home:'<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9 21v-7h6v7"/>',
  search:'<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  cube:'<path d="m12 2.7 8.3 4.8v9L12 21.3l-8.3-4.8v-9L12 2.7Z"/><path d="m3.9 7.6 8.1 4.7 8.1-4.7M12 12.3v9"/>',
  layers:'<path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 17l9 5 9-5"/>',
  terminal:'<path d="m4 6 5 5-5 5"/><path d="M11 18h9"/><rect x="2" y="3" width="20" height="18" rx="3"/>',
  chart:'<path d="M4 20V10M10 20V4M16 20v-7M22 20V7"/>',
  globe:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"/>',
  spark:'<path d="M12 3 14.2 9.8 21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2L12 3Z"/>',
  settings:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1A1.7 1.7 0 0 0 9 4.6 1.7 1.7 0 0 0 10 3V2.8h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z"/>',
  archive:'<path d="M4 8v12h16V8M3 4h18v4H3z"/><path d="M9 12h6"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
  power:'<path d="M12 2v10"/><path d="M6.3 5.7a8 8 0 1 0 11.4 0"/>',
  pulse:'<path d="M2 13h4l2.2-7 4.1 13 2.5-8 1.7 2H22"/>',
  link:'<path d="M10 13a5 5 0 0 0 7.5.5l2-2a5 5 0 0 0-7-7l-1.1 1.1"/><path d="M14 11a5 5 0 0 0-7.5-.5l-2 2a5 5 0 0 0 7 7l1.1-1.1"/>',
  copy:'<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  folder:'<path d="M3 6h6l2 2h10v11H3z"/>',
  key:'<path d="M15 7a5 5 0 1 1-3.6 8.5L3 24"/><path d="m7 20 2 2m1-5 2 2"/>',
  filter:'<path d="M3 5h18l-7 8v5l-4 2v-7L3 5Z"/>',
  play:'<path d="m8 5 11 7-11 7V5Z"/>',
  refresh:'<path d="M20 7v5h-5"/><path d="M4 17v-5h5"/><path d="M6.1 8A7 7 0 0 1 18.5 6L20 8M4 16l1.5 2A7 7 0 0 0 18 16"/>',
  file:'<path d="M6 2h8l4 4v16H6z"/><path d="M14 2v5h5M9 13h6M9 17h6"/>',
  shield:'<path d="M12 3 20 6v6c0 5-3.4 8-8 10-4.6-2-8-5-8-10V6l8-3Z"/><path d="m8.5 12 2.2 2.2 4.8-5"/>',
  download:'<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 20h16"/>',
  upload:'<path d="M12 21V9M7 14l5-5 5 5"/><path d="M4 4h16"/>',
  check:'<path d="m4 12 5 5L20 6"/>'
};
function ico(name, cls="") {
  return `<svg class="svg-icon ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ICONS.cube}</svg>`;
}
function hydrateIcons(root=document) {
  root.querySelectorAll("[data-icon]").forEach(el => {
    el.innerHTML = ico(el.dataset.icon);
  });
}
window.addEventListener("keydown", ev => {
  const tag = (ev.target && ev.target.tagName || "").toLowerCase();
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k" && !["input","textarea","select"].includes(tag)) {
    ev.preventDefault();
    go("search");
    setTimeout(() => {
      const q = document.querySelector("#sq, #q, #search_q, input[type='search'], .search-bar input");
      if (q) q.focus();
    }, 80);
  }
});
// pageHead yalniz badge render eder; chips/tone kaldirildi (olu veri + gereksiz
// ceviri yuku). Badge'ler kisa ve EN haritasinda karsiliklidir.
const PAGE_CONTEXT = {
  home: {badge:"Kontrol Paneli"},
  firstRun: {badge:"Kurulum"},
  search: {badge:"Katalog"},
  installed: {badge:"Operasyon"},
  powerBoost: {badge:"Genişlet"},
  calls: {badge:"Gözlem"},
  gateway: {badge:"Bağlantı"},
  clients: {badge:"AI Uygulamaları"},
  settings: {badge:"Runtime"},
  backup: {badge:"Koruma"},
  diagnostics: {badge:"Tanılama"},
  about: {badge:"Ürün"},
};
function statusAside() {
  if (!ov || !ov.gateway) return `<div class="v7-status-card"><div class="muted">Durum yükleniyor…</div></div>`;
  const ok = !!(ov.health && ov.health.ok);
  const running = (ov.mcps || []).filter(x => x.running).length;
  const total = (ov.mcps || []).length;
  const calls = ov.calls_today || 0;
  return `<div class="v7-status-card ${ok ? "" : "bad"}">
    <div class="row2" style="justify-content:space-between;margin-bottom:14px">
      <span class="pill ${ok ? "run" : "Hata"}">${ok ? "Online" : "Kontrol"}</span>
      <span class="muted mono">${esc("v" + ((ov.app||{}).version || window.__APP_VERSION__ || ""))}</span>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:14px">
      <div><div style="font-size:30px;font-weight:900;letter-spacing:-.06em">${running}/${total}</div><div class="muted">MCP çalışıyor</div></div>
      <div><div style="font-size:30px;font-weight:900;letter-spacing:-.06em">${calls}</div><div class="muted">24 sa çağrı</div></div>
    </div>
    <div class="urlbox" style="min-height:48px"><code>${esc(ov.gateway.url || "")}</code></div>
  </div>`;
}
function pageHead(icon, title, subtitle, aside="") {
  const ctx = PAGE_CONTEXT[page] || {badge:"Panel"};
  // tone/chips ve "Local-first MCP workspace" kaldirildi
  // (gereksiz metin uretiyordu); badge + baslik + subtitle + aksiyon yeterli.
  const quick = page === "home"
    ? `<button class="p" onclick="go('search')">${ico("search")} MCP Ara</button><button onclick="go('clients')">${ico("link")} AI Uygulaması Bağla</button>`
    : `<button onclick="go('home')">${ico("home")} Kontrol Paneli</button><button class="p" onclick="go('search')">${ico("search")} MCP Kataloğu</button>`;
  return `<header class="v7-page-head"><div class="hero-orb"></div>
    <div class="v7-head-main"><div class="v7-title-icon">${ico(icon)}</div>
      <div class="page-title-copy"><div class="v7-kicker"><span class="v7-badge">${esc(ctx.badge)}</span></div>
      <h1>${title}</h1><div class="sub">${subtitle}</div>
      <div class="v8-head-actions">${quick}</div></div></div>
    <div class="v7-head-aside">${aside || statusAside()}</div></header>`;
}
function sectionTitle(icon, title, note="") {
  return `<div class="section-title"><span class="section-icon">${ico(icon)}</span>
    <div><h2>${title}</h2>${note ? `<div class="muted">${note}</div>` : ""}</div></div>`;
}

function menuStrip(items) {
  return `<div class="menu-strip">${items.map((it, idx) => `<div class="menu-tile"><span class="menu-index">${String(idx+1).padStart(2,"0")}</span><span class="section-icon">${ico(it[0])}</span><div><b>${it[1]}</b><span>${it[2] || ""}</span>${it[3] ? `<button class="sm" onclick="${it[4] || 'void 0'}">${it[3]}</button>` : ""}</div></div>`).join("")}</div>`;
}


async function api(path, opts={}) {
  const timeout = opts.timeout ?? 30000;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let r;
  try {
    const headers = {"Accept":"application/json", ...(opts.headers||{})};
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";
    r = await fetch(path, {...opts, headers, signal:controller.signal});
  } catch (e) {
    if (e.name === "AbortError")
      throw new Error(`İstek ${Math.round(timeout/1000)} saniyede tamamlanmadı`);
    throw new Error("Gateway bağlantısı kurulamadı");
  } finally {
    clearTimeout(timer);
  }
  const text = await r.text();
  let b = {};
  if (text) {
    try { b = JSON.parse(text); }
    catch (_) {
      throw new Error(`Gateway geçersiz yanıt verdi (HTTP ${r.status})`);
    }
  }
  if (!r.ok) {
    // Hata govdesini cagirana tasi: 409 action_required gibi yanitlarda
    // ek alanlar (auto_installable, preflight) kaybolmasin.
    const err = new Error(b.error || `HTTP ${r.status}`);
    err.status = r.status;
    err.body = b;
    throw err;
  }
  return b;
}
const post = (p, b, timeout=120000) =>
  api(p, {method:"POST", body:JSON.stringify(b), timeout});

function toast(msg, bad, ms) {
  const t = $("toast"); t.textContent = _tphrase(msg);
  t.style.borderColor = bad ? "var(--bad)" : "var(--acc)";
  t.style.display = "block";
  clearTimeout(t._h); t._h = setTimeout(() => t.style.display="none", ms || 3500);
}
/* Buton onclick'lerinden kacan hatalar SESSIZCE kaybolmasin: kullanici
   "butona bastim, hicbir sey olmadi" yasamasin — her yakalanmamis promise
   reddi gorunur bir hata toast'ina donusur. */
window.addEventListener("unhandledrejection", e => {
  const msg = (e.reason && (e.reason.message || String(e.reason))) || "";
  if (msg) { try { toast(msg, true); } catch (_) {} }
});
/* uiConfirm(): sayfa-ici onay modali (Promise<boolean>). Native confirm()
   WebView2/WPF ana bilesiminde guvenilmez (script dialog reentrancy —
   WebView2Feedback #3418 sinifi): diyalog hic gorunmeyip false donebilir ve
   buton "hicbir sey yapmiyor" gibi davranir. Bu yuzden gosterge panelinde
   native confirm KULLANILMAZ; onay her zaman bu modaldan gecer. */
function uiConfirm(msg) {
  return new Promise(resolve => {
    const old = $("uiconfirm"); if (old) old.remove();
    const wrap = document.createElement("div");
    wrap.id = "uiconfirm";
    wrap.style.cssText = "position:fixed;inset:0;z-index:9999;display:flex;" +
      "align-items:center;justify-content:center;background:rgba(0,0,0,.45)";
    const box = document.createElement("div");
    box.className = "card";
    box.style.cssText = "max-width:440px;margin:16px;padding:18px 20px";
    const text = document.createElement("div");
    text.style.cssText = "white-space:pre-wrap;margin-bottom:14px";
    text.textContent = _tphrase(msg);
    const row = document.createElement("div");
    row.className = "row2";
    const okBtn = document.createElement("button");
    okBtn.className = "p"; okBtn.textContent = t("Devam");
    const noBtn = document.createElement("button");
    noBtn.textContent = t("Vazgeç");
    const done = v => { try { wrap.remove(); } catch (e) {}
      document.removeEventListener("keydown", onKey, true); resolve(v); };
    const onKey = e => {
      if (e.key === "Escape") { e.preventDefault(); done(false); }
      if (e.key === "Enter") { e.preventDefault(); done(true); }
    };
    okBtn.onclick = () => done(true);
    noBtn.onclick = () => done(false);
    wrap.onclick = e => { if (e.target === wrap) done(false); };
    document.addEventListener("keydown", onKey, true);
    row.append(okBtn, noBtn); box.append(text, row); wrap.append(box);
    document.body.append(wrap);
    okBtn.focus();
  });
}
function esc(s) { return String(s ?? "").replace(/[&<>"]/g,
  c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
/* js(): degeri onclick="..." OZNITELIGI icine guvenle gomulecek JS string'e
   cevirir. JSON.stringify'in ham cift tirnaklari HTML ozniteligini erken
   bitirir ve butonu OLDURUR — &quot; olarak kacislanir (tarayici, JS'i
   calistirmadan once oznitelik icindeki entity'leri cozer). */
function js(v) { return JSON.stringify(String(v ?? ""))
  .replace(/</g, "\\u003c").replace(/"/g, "&quot;"); }
function cssClass(v) { return String(v || "").replace(/[^a-zA-Z0-9_-]/g, ""); }
function pill(v, cls) {
  return `<span class="pill ${cssClass(cls||v)}">${esc(v)}</span>`;
}
// Tool cagri durumu rozeti: "Çalışıyor" amber/nabizli, "Basarili" -> "Başarılı".
function statusPill(s) {
  const cls = s === "Çalışıyor" ? "running" : s;
  return pill(s === "Basarili" ? "Başarılı" : s, cls);
}
function statusIconPill(s) {
  const label = s === "Basarili" ? "Başarılı" : (s || "Bilinmiyor");
  const cls = s === "Basarili" ? "status-ok" : s === "Hata" ? "status-bad" : s === "Çalışıyor" ? "status-run" : "status-muted";
  const icon = s === "Basarili" ? "check" : s === "Hata" ? "info" : s === "Çalışıyor" ? "pulse" : "info";
  return `<span class="status-icon ${cls}" title="${esc(label)}" aria-label="${esc(label)}">${ico(icon)}</span>`;
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(String(text));
    toast("Kopyalandı");
  } catch (_) { toast("Panoya kopyalanamadı", true); }
}
function fmtTs(ts) { return new Date(ts*1000).toLocaleTimeString(locale()); }
function fmtDur(ms) { return ms >= 1000 ? (ms/1000).toFixed(2)+(LANG==="en"?" s":" sn") : Math.round(ms)+" ms"; }
function fmtBytes(bytes) {
  const n = Number(bytes || 0);
  if (n >= 1024*1024) return (n/(1024*1024)).toFixed(1) + " MB";
  if (n >= 1024) return (n/1024).toFixed(1) + " KB";
  return Math.round(n) + " B";
}
function fmtUptime(s) {
  s = Math.max(0, Math.round(s || 0));
  const U = LANG==="en" ? {s:"s",m:"min",h:"h",d:"d"} : {s:"sn",m:"dk",h:"sa",d:"g"};
  if (s < 60) return s + " " + U.s;
  if (s < 3600) return Math.floor(s/60) + " " + U.m;
  if (s < 86400) { const h=Math.floor(s/3600), m=Math.floor((s%3600)/60);
    return m ? `${h} ${U.h} ${m} ${U.m}` : `${h} ${U.h}`; }
  const d=Math.floor(s/86400), h=Math.floor((s%86400)/3600);
  return h ? `${d} ${U.d} ${h} ${U.h}` : `${d} ${U.d}`;
}
function splitCommand(value) {
  const parts = String(value || "").match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
  return parts.map(part => {
    if ((part.startsWith('"') && part.endsWith('"')) ||
        (part.startsWith("'") && part.endsWith("'")))
      return part.slice(1, -1);
    return part;
  });
}
function viewActive(token, expected=page) {
  return token === renderSeq && page === expected;
}
function setBusy(button, busy) {
  if (!button) return;
  button.disabled = busy;
  button.classList.toggle("busy", busy);
}
async function once(key, button, action) {
  if (activeActions.has(key)) return;
  activeActions.add(key); setBusy(button, true);
  try { return await action(); }
  finally { activeActions.delete(key); setBusy(button, false); }
}
function rtStatusText(status) {
  return ({
    missing:"Eksik", update_available:"Güncelleme var",
    up_to_date:"Güncel", managed_by_parent:"Birlikte yönetilir",
    checking:"Denetleniyor", installing:"Kuruluyor",
    already_up_to_date:"Zaten güncel", updated:"Güncellendi",
    installed:"Kuruldu", skipped:"Atlandı", partial_success:"Kısmen tamamlandı",
    success:"Tamamlandı", queued:"Sırada", running:"Çalışıyor",
    updating:"Güncelleniyor", failed:"Başarısız"
  })[status] || status || "Bilinmiyor";
}
function rtStatusClass(status) {
  if (status === "missing" || status === "failed") return "Hata";
  if (status === "update_available") return "warn";
  return "run";
}
function runtimeErrorText(error) {
  const code = String(error || "");
  return ({
    runtime_job_interrupted:
      "Runtime işlemi uygulama kapanınca yarıda kaldı. Lütfen tekrar deneyin.",
    unsupported_runtime_action: "Bu runtime işlemi desteklenmiyor.",
    runtime_not_detected_after_recheck:
      "Runtime yeniden denetlemeden sonra bulunamadı.",
    runtime_update_not_confirmed_after_recheck:
      "Güncelleme yeniden denetlemeden sonra doğrulanamadı.",
  })[code] || code;
}
function runtimeJobHtml(job) {
  if (!job) return `<div class="muted">Henüz runtime işlemi yok.</div>`;
  const s = job.summary || {};
  return `<div class="attention-list">
    <div class="kvline"><span>Job</span><span class="mono">${esc(job.job_id || "")}</span></div>
    <div class="kvline"><span>Durum</span><span>${pill(rtStatusText(job.status), job.status === "failed" ? "Hata" : "run")}</span></div>
    <div class="kvline"><span>Özet</span><span>
      ${esc(LANG === "en"
        ? `Queued: ${s.queued||0}, Updated: ${s.updated||0}, Already up to date: ${s.already_up_to_date||0}, Installed: ${s.installed||0}, Failed: ${s.failed||0}, Skipped: ${s.skipped||0}`
        : `Sırada: ${s.queued||0}, Güncellendi: ${s.updated||0}, Zaten güncel: ${s.already_up_to_date||0}, Kuruldu: ${s.installed||0}, Başarısız: ${s.failed||0}, Atlandı: ${s.skipped||0}`)}
    </span></div>
    ${s.error ? `<div class="kvline"><span>Hata</span><span>${esc(runtimeErrorText(s.error))}</span></div>` : ""}
    ${(job.items || []).map(i => `<div class="attention-item">
      <span class="section-icon">${ico(i.status === "failed" ? "info" : "check")}</span>
      <div><b>${esc(i.runtime_id)} · ${esc(i.action)}</b>
      <span>${esc(rtStatusText(i.status))}${i.error_summary ? " · " + esc(runtimeErrorText(i.error_summary)) : ""}</span>
      <span class="mono">${esc(i.before_version || "—")} → ${esc(i.after_version || i.latest_version || "—")}</span></div>
    </div>`).join("")}
  </div>`;
}
function runtimeActiveMap(job) {
  const map = {};
  if (!job || !["queued","running"].includes(job.status)) return map;
  (job.items || []).forEach(item => {
    const status = item.status || "queued";
    if (["queued","running"].includes(status)) map[item.runtime_id] = status;
  });
  return map;
}
async function pollRuntimeJob(job, boxId="runtime_job") {
  if (!job || !job.job_id) return job;
  let current = job;
  for (;;) {
    if ($(boxId)) $(boxId).innerHTML = runtimeJobHtml(current);
    if (!["queued","running"].includes(current.status)) break;
    await new Promise(r => setTimeout(r, 1400));
    // sekme gorunmuyorken sorgulamayi beklet (arka planda ag/render yuku olmasin)
    while (document.hidden) await new Promise(r => setTimeout(r, 1500));
    const r = await api("/api/runtimes/jobs/" + encodeURIComponent(current.job_id), {timeout:10000});
    current = r.job;
  }
  if ($(boxId)) $(boxId).innerHTML = runtimeJobHtml(current);
  return current;
}
async function runtimeAction(action, runtimeId, button) {
 return once("runtime-"+action+"-"+runtimeId, button, async () => {
  const endpoint = action === "install" ? "/api/runtimes/install" : "/api/runtimes/update";
  const r = await post(endpoint, {runtime:runtimeId}, 120000);
  if (!r.ok) { toast(r.error || "Runtime işlemi başlatılamadı", true); return; }
  toast(r.job && r.job.queued_behind
    ? "Runtime işlemi sıraya alındı"
    : "Runtime işlemi başlatıldı");
  await pollRuntimeJob(r.job);
  if (page === "settings") render(true);
 });
}
async function checkRuntimeCenter(button) {
 return once("runtime-check-v2", button, async () => {
  const r = await post("/api/runtimes/check", {}, 120000);
  toast(r.ok ? "Güncellemeler denetlendi" : "Runtime denetimi tamamlanamadı", !r.ok);
  if (page === "settings") render(true);
 });
}
async function updateAllRuntimeCenter(button) {
 return once("runtime-update-all-v2", button, async () => {
  if (!await uiConfirm(t("Bulunan runtime güncellemeleri sırayla çalışacak. Bir runtime başarısız olursa diğerleri denenmeye devam eder.\n\nDevam edilsin mi?"))) return;
  const r = await post("/api/runtimes/update-all", {}, 120000);
  if (!r.ok) { toast(r.error || "Runtime güncellemesi başlatılamadı", true); return; }
  if (!((r.job || {}).items || []).length) {
    toast("Çalıştırılacak runtime işlemi yok");
    if (page === "settings") render(true);
    return;
  }
  toast("Runtime güncelleme kuyruğu başlatıldı");
  const job = await pollRuntimeJob(r.job);
  const failed = ((job.summary || {}).failed || 0);
  toast(failed ? "Runtime güncellemesi kısmen tamamlandı" : "Runtime güncellemesi tamamlandı", !!failed);
  if (page === "settings") render(true);
 });
}
function runtimeSourceHtml(item) {
  if (item.follows) return `<div class="runtime-source managed">${t("{x} ile yönetilir", {x: esc(item.follows)})}</div>`;
  if (item.system_managed) return `<div class="runtime-source system">Sistem & Bakım yönetiyor</div>`;
  if (!item.installed) return `<div class="runtime-source">Kurulu değil</div>`;
  return `<div class="runtime-source managed">MCP Core yönetiyor</div>`;
}
function runtimeActionHtml(item, active) {
  if (active[item.id])
    return `<button class="sm p busy" disabled>${ico("refresh")} ${rtStatusText(active[item.id])}</button>`;
  if (item.installable && !item.installed)
    return `<button class="sm p" onclick="runtimeAction('install', '${esc(item.id)}', this)">${ico("download")} Kur</button>`;
  if (item.updatable && item.update_available)
    return `<button class="sm p" onclick="runtimeAction('update', '${esc(item.id)}', this)">${ico("refresh")} Güncelle</button>`;
  if (item.follows)
    return `<span class="runtime-action-note">${t("{x} güncellenince birlikte yenilenir.", {x: esc(item.follows)})}</span>`;
  return `<span class="muted">—</span>`;
}
function runtimeVersionHtml(item) {
  const current = item.current_version || "";
  const latest = item.latest_version || "";
  if (item.installed && item.update_available && latest) {
    return `${esc(current || "—")}<span class="runtime-version-arrow">→</span><span class="runtime-version-target">${esc(latest)}</span>`;
  }
  if (!item.installed && latest && item.installable && !item.follows) {
    return `<span class="muted">Kurulacak</span> <span class="runtime-version-target">${esc(latest)}</span>`;
  }
  if (current) return esc(current);
  if (latest) return `<span class="muted">Son sürüm</span> <span class="runtime-version-target">${esc(latest)}</span>`;
  return "—";
}
function runtimeCenterRows(items, activeJob) {
  const active = runtimeActiveMap(activeJob);
  return (items || []).map(item => `<tr>
    <td><div class="runtime-name"><span class="runtime-mark">${esc(item.id.slice(0,3))}</span>${esc(item.name)}</div>
      ${runtimeSourceHtml(item)}</td>
    <td>${pill(rtStatusText(item.status), rtStatusClass(item.status))}</td>
    <td class="mono muted">${runtimeVersionHtml(item)}</td>
    <td>${item.used_by || 0}</td>
    <td class="mono muted"><span class="cell-path" title="${esc(item.path || "")}">${esc(item.path || "—")}</span></td>
    <td><div class="row2">
      ${runtimeActionHtml(item, active)}
    </div></td>
  </tr>`).join("");
}
// tarayıcı modu seçenekleri UI'dan kaldırıldı (uygulama
// yalnız WebView2 native penceresinde açılır). Backend browser.py yalnız
// dev/fallback için korunur.
function appUpdateVersionLine(u) {
  const current = esc(u.current_version || "-");
  const latest = esc(u.latest_version || "-");
  return u.update_available
    ? `${current} <span class="runtime-version-arrow">→</span> <span class="runtime-version-target">${latest}</span>`
    : current;
}
function appUpdateButtons(u, compact=false) {
  const notes = u.release_notes_url || u.release_notes;
  if (!u.download_url_present) return `<div class="app-update-actions">
    ${notes ? `<button onclick="showAppReleaseNotes(${js(u.release_notes || "")},${js(u.release_notes_url || "")})">${ico("info")} ${t("Sürüm Notlarını Gör")}</button>` : ""}
    <span class="muted">${t("Installer URL bulunamadı.")}</span>
  </div>`;
  return `<div class="app-update-actions">
    ${notes ? `<button onclick="showAppReleaseNotes(${js(u.release_notes || "")},${js(u.release_notes_url || "")})">${ico("info")} ${t("Sürüm Notlarını Gör")}</button>` : ""}
    <button class="${u.downloaded ? "" : "p"}" onclick="downloadAppUpdate(this)">${ico("download")} ${u.downloaded ? t("İndirildi") : t("Güncellemeyi İndir")}</button>
    <button class="p" onclick="installAppUpdate(this)">${ico("check")} ${t("Kur ve Yeniden Başlat")}</button>
    ${compact ? `<button onclick="remindAppUpdate(this)">${t("Daha Sonra Hatırlat")}</button>` : ""}
  </div>`;
}
function appUpdateCard(u, compact=false) {
  if (!u) return "";
  const checked = u.last_checked_at ? fmtTs(u.last_checked_at) : t("Henüz denetlenmedi");
  const err = u.last_error ? `<div class="app-update-error">${esc(u.last_error)}</div>` : "";
  return `<div class="card accent-card app-update-card">${sectionTitle("download",
    u.update_available ? t("Güncelleme mevcut") : t("Uygulama güncel"),
    u.update_available
      ? t("MCP Core Personal için yeni bir sürüm hazır.")
      : t("Son denetimde yeni sürüm bulunmadı."))}
    <div class="app-update-meta">
      <span>${t("Sürüm")}: <span class="mono">${appUpdateVersionLine(u)}</span></span>
      <span>${t("Son denetim")}: ${esc(checked)}</span>
    </div>
    ${u.update_available ? appUpdateButtons(u, compact) : ""}
    ${err}
  </div>`;
}
function showAppReleaseNotes(text, url) {
  if (url) { window.open(url, "_blank", "noopener"); return; }
  drawer(true, `<h2>${t("Sürüm Notları")}</h2><pre>${esc(text || t("Sürüm notu yok."))}</pre>
    <div class="row2"><button onclick="drawer(false)">${t("Kapat")}</button></div>`);
}
async function checkAppUpdate(button) {
 return once("check-app-update", button, async () => {
  await withBusy(t("Güncellemeler denetleniyor…"),
    t("MCP Core Personal sürüm bilgisi resmi kaynaktan okunuyor."),
    () => post("/api/app-update/check", {force:true}, 45000));
  toast("Güncellemeler denetlendi");
  render(true);
 });
}
async function downloadAppUpdate(button) {
 return once("download-app-update", button, async () => {
  const r = await withBusy(t("Güncelleme indiriliyor…"),
    t("Installer uygulama indirme klasörüne kaydediliyor."),
    () => post("/api/app-update/download", {}, 700000));
  if (r.ok === false) throw new Error(r.error || t("İndirme başarısız"));
  toast("Güncelleme indirildi");
  render(true);
 });
}
async function installAppUpdate(button) {
 return once("install-app-update", button, async () => {
  if (!await uiConfirm(t("Installer başlatılacak ve uygulama kapanacak.\n\nDevam edilsin mi?"))) return;
  const r = await withBusy(t("Installer hazırlanıyor…"),
    t("Gerekirse güncelleme indirilecek, ardından installer başlatılacak."),
    () => post("/api/app-update/install", {}, 700000));
  if (r.ok === false) throw new Error(r.error || t("Kurulum başlatılamadı"));
  toast("Installer başlatıldı");
 });
}
async function remindAppUpdate(button) {
 return once("remind-app-update", button, async () => {
  await post("/api/app-update/remind-later", {seconds:86400});
  toast("Yarın tekrar hatırlatılacak");
  render(true);
 });
}
async function renderSettingsV2(m, token) {
  const [settingsData, runtimeData, appUpdateData] = await Promise.all([
    api("/api/settings"),
    api("/api/runtimes").catch(() => ({runtimes:{items:[]}, active_job:null})),
    api("/api/app-update").catch(() => ({update:null})),
  ]);
  if (!viewActive(token, "settings")) return;
  const s = settingsData.settings || {};
  const rt = runtimeData.runtimes || {items:[]};
  const appUpdate = appUpdateData.update || {};
  // Performans: ilk acilista guncelleme bilgisi onbellekten gelir ve arka
  // planda tazelenir (sayfa aga takilmaz). Tazeleme bittiyse rozetler gorunsun
  // diye TEK seferlik yumusak yenileme (spinner yok); 10sn'de en fazla bir kez.
  if (rt.updates_pending && Date.now() - rtUpdRetryAt > 10000) {
    rtUpdRetryAt = Date.now();
    setTimeout(() => { if (page === "settings" && !drawerOpen) render(true); }, 3000);
  }
  const missing = (rt.items || []).filter(x => x.status === "missing").length;
  const updates = (rt.items || []).filter(x => x.update_available && !x.follows).length;
  m.innerHTML = `${pageHead("settings","Runtime ve Ayarlar",
    "Runtime, tarayıcı, başlangıç ve bağlantı ayarlarını yönetin.")}
  <div class="cards">
    <div class="stat ${missing ? "v-warn" : "v-ok"}"><div class="stat-ic">${ico("terminal")}</div><div class="stat-body"><b>${missing}</b><span>Eksik runtime</span><div class="muted">GUI üzerinden kurulabilir</div></div></div>
    <div class="stat ${updates ? "v-warn" : "v-ok"}"><div class="stat-ic">${ico("refresh")}</div><div class="stat-body"><b>${updates}</b><span>Güncelleme</span><div class="muted">runtime ve sistem araçları</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("folder")}</div><div class="stat-body"><b>${(rt.items || []).length}</b><span>Runtime</span><div class="muted mono cell-path" title="${esc(rt.managed_dir || "")}">${esc(rt.managed_dir || "")}</div></div></div>
  </div>
  <div id="runtime_panel" class="card accent-card settings-card">
    ${sectionTitle("terminal","Çalışma Ortamları",
      "Node, Python ve uv buradan yönetilir; Docker ve C++ Build Tools sistemdedir.")}
    <div class="row2" style="margin-bottom:12px">
      <button class="p" onclick="checkRuntimeCenter(this)">${ico("refresh")} Güncellemeleri Denetle</button>
      <button class="p" onclick="updateAllRuntimeCenter(this)">${ico("download")} Tümünü Güncelle</button>
      <button onclick="openLogsApp(this)">${ico("file")} Logları Aç</button>
    </div>
    <div class="table-wrap"><table class="runtime-table">
      <tr><th>Runtime</th><th>Durum</th><th>Sürüm</th><th>Kullanan</th><th>Kaynak / Yol</th><th>İşlem</th></tr>
      ${runtimeCenterRows(rt.items, runtimeData.active_job)}
    </table></div>
    <div id="runtime_job" style="margin-top:14px">${runtimeJobHtml(runtimeData.active_job)}</div>
  </div>
  <h2 id="settings_panel" class="settings-divider">${ico("settings")} Uygulama Ayarları <span>Tarayıcı, başlangıç, klasör ve bağlantı</span></h2>
  <div class="settings-layout">
    <div class="settings-stack">
      <div class="card settings-card">${sectionTitle("settings","Genel")}
        <div class="form-label">Arayüz dili</div>
        <div class="row2">
          <button class="${LANG==='tr'?'p':''}" onclick="setLanguage('tr')">Türkçe</button>
          <button class="${LANG==='en'?'p':''}" onclick="setLanguage('en')">English</button>
        </div>
      </div>
      <div class="card settings-card">${sectionTitle("folder","MCP Klasörü",
        "MCP paketleri, config, log ve yedek dosyaları bu dizinde tutulur.")}
        <div class="row2"><input id="v2_mcpsdir" style="flex:1" value="${esc(settingsData.mcps_dir || "")}">
        <button class="p" onclick="moveMcpsDirV2(this)">${ico("folder")} Dizini Taşı</button></div>
        <div class="muted mono cell-path" title="${esc(settingsData.home || "")}" style="margin-top:8px">${esc(settingsData.home || "")}</div>
        <div id="mv_msg_v2" class="muted" style="margin-top:8px"></div>
      </div>
      <div class="card settings-card">${sectionTitle("globe","Masaüstü Penceresi",
        "Uygulama WebView2 native penceresinde açılır; ayrı bir tarayıcı kullanılmaz.")}
        <div class="check-list">
          <label><input id="v2_close_tray" type="checkbox" ${s.close_to_tray!==false?"checked":""}> Kapatınca tray'e küçült</label>
          <label><input id="v2_min_to_tray" type="checkbox" ${s.minimize_to_tray?"checked":""}> Simge durumuna alınca tray'e gizle</label>
        </div>
        <div class="form-grid" style="margin-top:12px">
          <div class="form-row"><label>Tercih edilen lokal port</label><input id="v2_port" value="${esc(s.preferred_port || "")}" placeholder="Otomatik"></div>
        </div>
      </div>
    </div>
    <div class="settings-stack">
      <div class="card settings-card">${sectionTitle("power","Başlangıç")}
        <div class="check-list">
          <label><input id="v2_start_windows" type="checkbox" ${s.start_with_windows?"checked":""}> Windows ile başlat</label>
          <label><input id="v2_open_dash" type="checkbox" ${s.open_dashboard_on_start?"checked":""}> Başlangıçta dashboard aç</label>
          <label><input id="v2_min_tray" type="checkbox" ${s.start_minimized_to_tray?"checked":""}> Tray'e küçültülmüş başlat</label>
          <label><input id="v2_restore_page" type="checkbox" ${s.restore_last_page?"checked":""}> Son sayfayı geri yükle</label>
        </div>
      </div>
      <div class="card settings-card">${sectionTitle("download","Güncellemeler",
        "MCP Core Personal açılışta arka planda denetlenir; installer yalnız sizin onayınızla çalışır.")}
        <div class="form-grid">
          <div class="form-row"><label>Mevcut sürüm</label><div class="mono">${esc(appUpdate.current_version || "-")}</div></div>
          <div class="form-row"><label>Son görülen sürüm</label><div class="mono">${appUpdateVersionLine(appUpdate)}</div></div>
          <div class="form-row"><label>Son denetim</label><div>${appUpdate.last_checked_at ? esc(fmtTs(appUpdate.last_checked_at)) : t("Henüz denetlenmedi")}</div></div>
          ${appUpdate.last_error ? `<div class="form-row"><label>Son hata</label><div class="app-update-error">${esc(appUpdate.last_error)}</div></div>` : ""}
        </div>
        <div class="row2" style="margin-top:14px">
          <button class="p" onclick="checkAppUpdate(this)">${ico("refresh")} Güncellemeleri Denetle</button>
          ${appUpdate.update_available ? appUpdateButtons(appUpdate, false) : ""}
        </div>
      </div>
    </div>
  </div>
  <div class="card settings-card settings-wide">${sectionTitle("info","Gelişmiş")}
    <div class="form-grid">
      <div class="form-row"><label>Smithery API Anahtarı</label><input id="v2_smithery" type="password" value="${esc(s.smithery_api_key||"")}"></div>
      <div class="form-row"><label>Özel Katalog URL / Dosya</label><input id="v2_custom" value="${esc(s.custom_catalog_url||"")}"></div>
      <div class="form-row"><label>ngrok Authtoken</label><input id="v2_ngrok" type="password" value="${esc(s.ngrok_authtoken||"")}"></div>
      <div class="form-row"><label>ngrok Sabit Alan Adı</label><input id="v2_ngrokdomain" value="${esc(s.ngrok_domain||"")}"></div>
      <div class="form-row"><label>Cloudflare Tunnel Token</label><input id="v2_cftoken" type="password" value="${esc(s.cloudflared_token||"")}"></div>
      <div class="form-row"><label>Cloudflare Public Hostname</label><input id="v2_cfhost" value="${esc(s.cloudflared_hostname||"")}"></div>
    </div>
  </div>
  <div class="settings-save">
    <span class="muted">Tarayıcı, başlangıç ve gelişmiş ayarları kaydeder. Dil ve MCP klasörü kendi düğmeleriyle uygulanır.</span>
    <button class="p" onclick="saveSettingsV2(this)">${ico("check")} Kaydet</button>
  </div>`;
}
async function moveMcpsDirV2(button) {
 return once("move-mcps-v2", button, async () => {
  const dir = $("v2_mcpsdir").value.trim();
  if (!dir) return;
  if (!await uiConfirm(t("MCP kurulumları yeni dizine taşınacak.\n\nDevam edilsin mi?"))) return;
  const r = await withBusy("Kurulum dizini taşınıyor…",
    "Çalışan MCP'ler durduruluyor, klasör taşınıyor ve sonra yeniden başlatılıyor.",
    () => post("/api/settings", {mcps_dir:dir}, 600000));
  if ($("mv_msg_v2")) $("mv_msg_v2").textContent = r.move ? "Taşındı: " + r.move.dir : "Dizin kaydedildi";
  toast("MCP klasörü güncellendi");
  render(true);
 });
}
async function saveSettingsV2(button) {
 return once("save-settings-v2", button, async () => {
  await post("/api/settings", {
    close_to_tray: $("v2_close_tray") ? $("v2_close_tray").checked : true,
    minimize_to_tray: $("v2_min_to_tray") ? $("v2_min_to_tray").checked : false,
    preferred_port: $("v2_port").value.trim(),
    start_with_windows: $("v2_start_windows").checked,
    open_dashboard_on_start: $("v2_open_dash").checked,
    start_minimized_to_tray: $("v2_min_tray").checked,
    restore_last_page: $("v2_restore_page").checked,
    smithery_api_key: $("v2_smithery") ? $("v2_smithery").value.trim() : "",
    custom_catalog_url: $("v2_custom") ? $("v2_custom").value.trim() : "",
    ngrok_authtoken: $("v2_ngrok") ? $("v2_ngrok").value.trim() : "",
    ngrok_domain: $("v2_ngrokdomain") ? $("v2_ngrokdomain").value.trim() : "",
    cloudflared_token: $("v2_cftoken") ? $("v2_cftoken").value.trim() : "",
    cloudflared_hostname: $("v2_cfhost") ? $("v2_cfhost").value.trim() : "",
  });
  toast("Ayarlar kaydedildi");
 });
}
async function renderBackupV2(m, token) {
  const [settings, backups, mcps] = await Promise.all([
    api("/api/settings").catch(() => ({home:""})),
    api("/api/backups").catch(() => ({backups: [], folder: ""})),
    api("/api/mcps").catch(() => ({mcps: []})),
  ]);
  if (!viewActive(token, "backup")) return;
  const allBackups = backups.backups || [];
  const last = allBackups[0];
  m.innerHTML = `${pageHead("archive","Yedekler",
    "Yedek alın, önizleyin ve geri yükleyin.")}
  <div class="cards">
    <div class="stat ${last ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("archive")}</div><div class="stat-body"><b>${allBackups.length}</b><span>Yedek Arşivi</span><div class="muted">${last ? "son: " + fmtDate(last.created_at) : "ilk yedek önerilir"}</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("cube")}</div><div class="stat-body"><b>${(mcps.mcps||[]).length}</b><span>Yedeklenebilir MCP</span><div class="muted">manifest ve config</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("folder")}</div><div class="stat-body"><b>ZIP</b><span>Arşiv Formatı</span><div class="muted mono cell-path">${esc(backups.folder || "history")}</div></div></div>
  </div>
  ${!last ? `<div class="card accent-card">${sectionTitle("archive","Henüz yedek yok",
    "İlk tam yedeği şimdi oluşturmanız önerilir.")}<button class="p" onclick="doBackupV2(this)">${ico("download")} Tam Yedek Al</button></div>` : ""}
  <div class="backup-grid">
    <div class="card accent-card backup-panel">${sectionTitle("download","Tam Yedek Al",
      "Tüm MCP manifestleri, config dosyaları, uzantılar ve AI istemci yedekleri ZIP arşivine yazılır.")}
      <div class="backup-path mono">${esc(backups.folder || (settings.home ? settings.home + "\\history" : ""))}</div>
      <div class="row2"><button class="p" onclick="doBackupV2(this)">${ico("download")} Tam Yedek Al</button>
      <button onclick="openBackupFolder(this)">${ico("folder")} Yedek Klasörünü Aç</button></div>
      <div id="bk_msg" class="muted mono" style="margin-top:10px"></div>
    </div>
    <div class="card accent-card backup-panel">${sectionTitle("cube","Seçili MCP'yi Yedekle",
      "Yalnızca seçili MCP'nin manifest, config ve boost descriptor dosyalarını arşivleyin.")}
      <select id="bk_mcp">${(mcps.mcps||[]).map(x => `<option value="${esc(x.id)}">${esc(x.name || x.id)}</option>`).join("")}</select>
      <button style="margin-top:10px" onclick="backupSelectedMcp(this)">${ico("archive")} Seçili MCP'yi Yedekle</button>
    </div>
  </div>
  <div class="card">${sectionTitle("folder","MCP Kurulum Dizinini Taşı",
    "Kurulu MCP klasörünü başka bir Windows dizinine taşıyın.")}
    <div class="row2"><input id="bk_move_dir" style="flex:1" value="${esc(settings.mcps_dir || "")}">
    <button onclick="moveMcpsFromBackup(this)">${ico("folder")} Dizini Taşı</button></div>
    <div id="bk_move_msg" class="muted" style="margin-top:8px"></div>
  </div>
  <div class="card">${sectionTitle("archive","Mevcut Yedekler",
    last ? "Son yedek: " + fmtDate(last.created_at) : "Geri yüklemek için bir arşiv seçin.")}
    ${allBackups.length ? `<div class="table-wrap"><table>
      <tr><th>Tarih</th><th>Ad</th><th>Tür</th><th>MCP</th><th>Boyut</th><th>İşlem</th></tr>
      ${allBackups.map(b => `<tr>
        <td>${fmtDate(b.created_at)}</td><td class="mono">${esc(b.name)}</td>
        <td>${esc(b.type)}</td><td>${b.mcp_count}</td><td>${fmtBytes(b.size)}</td>
        <td><div class="row2"><button class="sm" onclick="previewBackup(${js(b.path)},this)">${ico("info")} Önizle</button>
        <button class="sm p" onclick="restoreBackupV2(${js(b.path)},this)">${ico("upload")} Geri Yükle</button></div></td>
      </tr>`).join("")}
    </table></div>` : `<div class="empty">Henüz yedek yok.</div>`}
    <div id="backup_preview" style="margin-top:12px"></div>
  </div>`;
}
async function doBackupV2(button) {
 return once("backup-full-v2", button, async () => {
  const r = await withBusy("Yedek alınıyor…", "Manifest ve config dosyaları arşive yazılıyor.", () => post("/api/backup", {}));
  if ($("bk_msg")) $("bk_msg").textContent = r.archive || "";
  toast("Yedek alındı");
  render(true);
 });
}
async function backupSelectedMcp(button) {
 return once("backup-one-v2", button, async () => {
  const id = $("bk_mcp").value;
  const r = await post("/api/mcps/backup", {id}, 120000);
  toast("MCP yedeği alındı");
  if ($("bk_msg")) $("bk_msg").textContent = r.archive || "";
  render(true);
 });
}
async function previewBackup(path, button) {
 return once("backup-preview-"+path, button, async () => {
  const r = await api("/api/backups/preview?archive=" + encodeURIComponent(path), {timeout:30000});
  const files = r.files || [];
  const sample = files.slice(0,8).map(f => `<div class="backup-preview-row">
    <span class="mono" title="${esc(f.name)}">${esc(f.name)}</span>
    <span class="muted">${fmtBytes(f.size)}</span></div>`).join("");
  $("backup_preview").innerHTML = `<div class="attention-item"><span class="section-icon">${ico("info")}</span><div>
    <b>${esc(r.manifest.type || "backup")} · ${files.length} dosya</b>
    <div class="muted">${esc((r.manifest.items || []).slice(0,4).join(", ") || "Yedek içeriği doğrulandı.")}${(r.manifest.items || []).length > 4 ? " …" : ""}</div>
    ${sample ? `<div class="backup-preview-list">${sample}</div>` : ""}</div></div>`;
 });
}
async function restoreBackupV2(path, button) {
 return once("restore-v2-"+path, button, async () => {
  if (!await uiConfirm(t("Bu yedek geri yüklenecek.\n\nDevam edilsin mi?"))) return;
  const r = await withBusy("Geri yükleniyor…", "Arşivdeki manifest ve config dosyaları yerine yazılıyor.", () => post("/api/restore", {archive:path}, 600000));
  toast(`${r.restored_files} dosya geri yüklendi`);
  render(true);
 });
}
async function openBackupFolder(button) {
 return once("open-backup-folder", button, async () => {
  const r = await post("/api/backups/open-folder", {}, 30000);
  toast(r.ok ? "Yedek klasörü açıldı" : "Yedek klasörü açılamadı", !r.ok);
 });
}
async function moveMcpsFromBackup(button) {
 return once("move-mcps-backup", button, async () => {
  const dir = $("bk_move_dir").value.trim();
  if (!dir) return;
  const r = await withBusy("Kurulum dizini taşınıyor…",
    "Çalışan MCP'ler durduruluyor, klasör taşınıyor ve sonra yeniden başlatılıyor.",
    () => post("/api/settings", {mcps_dir:dir}, 600000));
  if ($("bk_move_msg")) $("bk_move_msg").textContent = r.move ? "Taşındı: " + r.move.dir : "Dizin kaydedildi";
  toast("MCP klasörü güncellendi");
 });
}

/* Mesgul katmani: uzun islem boyunca tum arayuzu kilitler.
   Sayac ic ice cagrilari guvenle destekler (son islem bitince acilir). */
let busyCount = 0;
function busyShow(msg, note) {
  busyCount++;
  $("busy-msg").textContent = msg || "İşlem sürüyor…";
  $("busy-note").textContent = note || "Lütfen bekleyin.";
  $("busy-overlay").classList.add("show");
  // klavye odagi arkada kalan butonu tetiklemesin (Space/Enter)
  if (document.activeElement && document.activeElement.blur)
    document.activeElement.blur();
}
function busyHide() {
  busyCount = Math.max(0, busyCount - 1);
  if (!busyCount) $("busy-overlay").classList.remove("show");
}
async function withBusy(msg, note, fn) {
  busyShow(msg, note);
  try { return await fn(); }
  finally { busyHide(); }
}

function go(p) {
  page = p; drawer(false);
  // restore_last_page ayari icin son sayfayi sakla.
  try { localStorage.setItem("mcpcore_last_page", p); } catch (e) {}
  document.querySelectorAll("nav a").forEach(a =>
    a.classList.toggle("active", a.dataset.p === p));
  render();
}

function applyNavVisibility() {
  // İlk Kurulum sekmesi tamamlandıktan sonra gizlenir; tamamlanmadıysa görünür
  // kalır. Tamamlanmış olmasına rağmen o sayfadaysak Ana Sayfa'ya döneriz.
  const done = !!(ov && ov.first_run && ov.first_run.completed);
  const link = document.querySelector('nav a[data-p="firstRun"]');
  if (link) link.style.display = done ? "none" : "";
  if (done && page === "firstRun") go("home");
}
/* Acilis guncelleme bildirimi: uygulama acildiginda guncelleme varsa 5 sn
   gorunen toast (oturum basina BIR kez; "daha sonra hatirlat" secilmisse
   show_on_home false gelir ve bildirim cikmaz). */
let updateNoticeShown = false;
function maybeShowUpdateNotice(u) {
  if (updateNoticeShown || !u || !u.update_available || !u.show_on_home) return;
  updateNoticeShown = true;
  toast(t("Yeni sürüm hazır: v{v}. Ayarlar sayfasından kurabilirsiniz.",
          {v: u.latest_version || "?"}), false, 5000);
}
async function loadOverview(token=renderSeq) {
  try {
    const data = await api("/api/overview");
    if (!viewActive(token)) return null;
    ov = data;
    applyNavVisibility();
    maybeShowUpdateNotice(ov.app_update);
    $("footurl").textContent = ov.gateway.url;
    if ($("footver")) $("footver").textContent = "v" + ((ov.app||{}).version || window.__APP_VERSION__ || "");
    const ok = ov.health && ov.health.ok;
    const footDot = document.querySelector(".foot-dot");
    if (footDot) footDot.style.color = ok ? "var(--ok)" : "var(--warn)";
    $("footstat").textContent = ok ? "Gateway hazır" : "Sorun var";
    return ov;
  } catch (e) {
    const footDot = document.querySelector(".foot-dot");
    if (footDot) footDot.style.color = "var(--bad)";
    $("footstat").textContent = "Bağlantı yok";
    throw e;
  }
}

async function render(preserveScroll=false) {
  const m = $("main");
  const oldMainScroll = m.scrollTop, oldWindowScroll = window.scrollY;
  const token = ++renderSeq, target = page;
  const routes = {home:renderHome, firstRun:renderFirstRun,
    search:renderSearch, installed:renderInstalled, powerBoost:renderPowerBoost,
    calls:renderCalls, gateway:renderGateway, clients:renderClients,
    settings:renderSettingsV2, backup:renderBackupV2, diagnostics:renderDiagnostics,
    about:renderAbout};
  if (!routes[target]) { page = "home"; return render(preserveScroll); }
  if (target !== "calls") closeCallsStream();
  m.className = `page page-${target} ${target === "home" ? "home-page" : ""}`.trim();
  document.querySelectorAll("nav a").forEach(a =>
    a.classList.toggle("active", a.dataset.p === target));
  // Spinner'i HEMEN basma: hizli yuklemelerde eski icerik korunur ve dogrudan
  // yeni icerik gelir (flash/sicrama yok = gecis takilmaz). Yalniz yukleme
  // ~140ms'yi asarsa spinner gosterilir. Arka plan tazelemesi (preserveScroll)
  // hicbir zaman spinner basmaz; mevcut icerik korunur.
  let spinnerTimer = null;
  if (!preserveScroll) {
    spinnerTimer = setTimeout(() => {
      if (token === renderSeq && page === target) m.innerHTML =
        '<div class="page-loading"><span class="spin"></span></div>';
    }, 140);
  }
  renderInFlight = true;
  try {
    await routes[target](m, token);
    translateTree(m);
    if (preserveScroll && viewActive(token, target)) {
      m.scrollTop = oldMainScroll;
      window.scrollTo(0, oldWindowScroll);
    }
  } catch (e) {
    if (viewActive(token, target)) {
      // Baglanti koptuysa (gateway kapandi: Cikis/yeniden baslatma) korkutucu
      // hata yerine net "uygulama kapandi" mesaji + pencereyi kapatma secenegi.
      // Browser-app penceresini uygulama kendisi kapatamaz; kullaniciya birak.
      const conn = e.message === "Gateway bağlantısı kurulamadı";
      m.innerHTML = conn
        ? `<h1>Bağlantı kesildi</h1><div class="error-box">Uygulama kapanmış olabilir; gateway'e ulaşılamıyor. Uygulama açıksa birkaç saniye sonra tekrar deneyin, kapattıysanız bu pencereyi kapatabilirsiniz.
            <div style="margin-top:10px">
              <button class="p" onclick="render()">Tekrar Dene</button>
              <button onclick="window.close()">Pencereyi Kapat</button>
            </div></div>`
        : `<h1>Bir sorun oluştu</h1><div class="error-box">${esc(e.message)}
            <div style="margin-top:10px"><button onclick="render()">Tekrar Dene</button></div></div>`;
      translateTree(m);
    }
  } finally {
    clearTimeout(spinnerTimer);
    // yalniz EN GUNCEL render bayragi sifirlar (eski/yarista kalan render
    // yenisinin "in-flight" durumunu yanlislikla kapatmasin)
    if (token === renderSeq) renderInFlight = false;
  }
}

/* ---------- İlk Kurulum ---------- */
function stepState(done) {
  return done ? `<span class="pill run">${t("Tamamlandı")}</span>`
              : `<span class="pill stop">${t("Bekliyor")}</span>`;
}
async function saveFirstRun(data, nextPage) {
  await post("/api/first-run", data);
  toast(data.completed ? t("İlk kurulum tamamlandı") : t("Ayarlar kaydedildi"));
  if (nextPage) go(nextPage);
  else render(true);
}
async function saveFirstRunPort(button) {
 return once("fr-port", button, async () => {
  const port = $("fr_port").value.trim();
  await post("/api/first-run", {preferred_port: port});
  toast(t("Port kaydedildi; uygulamayı yeniden başlatınca etkili olur"));
  render(true);
 });
}
async function renderFirstRun(m, token) {
  const data = await api("/api/first-run");
  if (!viewActive(token, "firstRun")) return;
  const f = data.first_run || {};
  m.innerHTML = `${pageHead("spark","İlk Kurulum",
    "Uygulamayı çalışır hale getirmek için bu menüleri sırayla izleyin.")}
  ${menuStrip([
    ["terminal","Runtime","Eksik çalışma ortamlarını tamamlayın.","Runtime ve Ayarlar","go('settings')"],
    ["search","İlk MCP","Katalogdan veya manuel akıştan ilk MCP'yi kurun.","Katalog","go('search')"],
    ["link","AI Bağlantısı","Gateway'i Claude, Cursor, Codex veya başka istemciye ekleyin.","AI Uygulamaları","go('clients')"]
  ])}
  <div class="cards">
    <div class="stat ${f.runtime_checked ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("terminal")}</div><div class="stat-body"><b>${f.runtime_checked ? "OK" : "1"}</b><span>Runtime</span><div class="muted">çalışma ortamı</div></div></div>
    <div class="stat ${f.mcp_home_confirmed ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("cube")}</div><div class="stat-body"><b>${f.mcp_home_confirmed ? "OK" : "2"}</b><span>İlk MCP</span><div class="muted">kurulum adımı</div></div></div>
    <div class="stat ${f.ai_app_step_seen ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("link")}</div><div class="stat-body"><b>${f.ai_app_step_seen ? "OK" : "3"}</b><span>AI Bağlantısı</span><div class="muted">gateway config</div></div></div>
    <div class="stat ${f.completed ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("check")}</div><div class="stat-body"><b>${f.completed ? "OK" : "4"}</b><span>Tamamla</span><div class="muted">kurulum akışı</div></div></div>
  </div>
  <div class="card accent-card onboarding-brief">
    <div class="brief-title">Kurulum yolu net: önce altyapı, sonra MCP, en son AI client.</div>
    <div class="muted">MCP Core Personal'ı kullanmaya başlamak için aşağıdaki adımları sırayla yapın:
      önce <b>Runtime ve Ayarlar</b>'nden çalışma ortamlarını kurun, sonra <b>MCP Kataloğu</b>'ndan bir MCP server kurun,
      ardından <b>AI Uygulamaları</b> sayfasından AI uygulamanızı tek yerel gateway adresiyle bağlayın.</div>
  </div>
  <ol class="firstrun-steps">
    <li class="firstrun-step">
      <span class="fr-n">1</span>
      <div class="fr-body">
        <div class="fr-head">${sectionTitle("terminal","Runtime'ları kurun")}${stepState(f.runtime_checked)}</div>
        <p class="muted">Runtime ve Ayarlar'da Node.js, Python ve uv gibi gerekli çalışma ortamlarını kurun veya güncelleyin. MCP'lerin çoğu bunlardan birine ihtiyaç duyar.</p>
        <div class="row2">
          <button class="p" onclick="go('settings')">${ico("terminal")} Runtime ve Ayarları Aç</button>
          <button onclick="saveFirstRun({runtime_checked:true})">${ico("check")} Kuruldu / Kontrol edildi</button>
        </div>
      </div>
    </li>
    <li class="firstrun-step">
      <span class="fr-n">2</span>
      <div class="fr-body">
        <div class="fr-head">${sectionTitle("search","İlk MCP server'ınızı kurun")}${stepState(f.mcp_home_confirmed)}</div>
        <p class="muted">MCP Kataloğu'ndan ihtiyacınız olan bir MCP server bulun ve “Kur” ile tek tıkla yerelinize kurun. Kurulu MCP'leri “Kurulu MCP'ler” sayfasından yönetebilirsiniz.</p>
        <div class="row2">
          <button class="p" onclick="go('search')">${ico("search")} MCP Kataloğu'nu Aç</button>
          <button onclick="saveFirstRun({mcp_home_confirmed:true})">${ico("check")} Bir MCP kurdum</button>
        </div>
      </div>
    </li>
    <li class="firstrun-step">
      <span class="fr-n">3</span>
      <div class="fr-body">
        <div class="fr-head">${sectionTitle("link","AI uygulamanızı bağlayın")}${stepState(f.ai_app_step_seen)}</div>
        <p class="muted">Tüm MCP'leriniz tek bir yerel gateway adresiyle sunulur. Bu adresi AI Uygulamaları sayfasındaki bağlama yardımcılarıyla Claude / Cursor / VS Code / Codex'e ekleyin.</p>
        <div class="urlbox" style="margin:10px 0"><code>${esc(f.gateway_url || "")}</code>
          <button onclick="copy(${js(f.gateway_url || "")})">${ico("copy")} Kopyala</button></div>
        <div class="row2">
          <button class="p" onclick="go('clients')">${ico("link")} AI Uygulamalarını Aç</button>
          <button onclick="saveFirstRun({ai_app_step_seen:true})">${ico("check")} Bağladım / Gördüm</button>
        </div>
        <div class="firstrun-note">${ico("spark")}
          <div><b>İpucu:</b> Her yeni sohbete başlarken AI uygulamanızdan
            strateji aracını <code class="mono">mcp_core__strategy_guide</code>
            çağırmasını isteyin. Böylece AI, tool'ları en verimli ve doğru
            şekilde kullanır.</div>
        </div>
        <details style="margin-top:12px"><summary class="muted" style="cursor:pointer">Gelişmiş: gateway portunu değiştir</summary>
          <div class="form-row" style="grid-template-columns:1fr auto; margin-top:10px">
            <label>Gateway portu</label>
            <div class="row2">
              <input id="fr_port" value="${esc(f.preferred_port || "")}"
                placeholder="Otomatik (şu an: ${esc(f.gateway_port || "")})" style="max-width:140px">
              <button onclick="saveFirstRunPort(this)">${ico("check")} Portu Kaydet</button>
            </div>
          </div>
          <div class="muted" style="margin-top:6px">Yeni port, uygulamayı kapatıp yeniden açınca etkili olur.</div>
        </details>
      </div>
    </li>
    <li class="firstrun-step">
      <span class="fr-n">4</span>
      <div class="fr-body">
        <div class="fr-head">${sectionTitle("check","Kurulumu bitirin")}${stepState(f.completed)}</div>
        <p class="muted">Hazır olduğunuzda ilk kurulumu tamamlandı olarak işaretleyin; bu sekme gizlenir ve dilediğinizde menülerden devam edebilirsiniz.</p>
        <button class="p" onclick="saveFirstRun({completed:true}, 'home')">${ico("check")} Kurulumu Bitir</button>
      </div>
    </li>
  </ol>`;
}

/* ---------- Ana Sayfa ---------- */
async function renderHome(m, token) {
  // dort cagri da PARALEL: overview'i once bekletmek sayfa boyamasini
  // gereksiz yere geciktiriyordu (menu gecis hizi).
  const [, settingsData, backupData, desktopData] = await Promise.all([
    loadOverview(token),
    api("/api/settings").catch(() => ({runtimes:{missing:[]}})),
    api("/api/backups").catch(() => ({backups:[]})),
    api("/api/desktop/status").catch(() => ({})),
  ]);
  if (!viewActive(token, "home")) return;
  const mcps = ov.mcps || [];
  const running = mcps.filter(x => x.running).length;
  const installed = mcps.length;
  const clients = ov.clients || [];
  const connectedClients = clients.filter(c => c.connected || c.status === "connected").length;
  const appUpdate = ov.app_update || {};
  const runtimes = (settingsData.runtimes || {});
  const missingRuntimes = runtimes.missing || [];
  const backups = (backupData.backups || []).slice()
    .sort((a,b) => (b.created_at || 0) - (a.created_at || 0));
  const lastBackup = backups[0] || null;
  const backupAgeDays = lastBackup
    ? Math.floor((Date.now()/1000 - (lastBackup.created_at || 0)) / 86400)
    : null;
  const healthModules = Object.entries((ov.health||{}).modules||{});
  const unhealthy = healthModules.filter(([,h]) => !h.ok);
  const gatewayOk = !!(ov.health && ov.health.ok);
  const lastInstallFailed = (ov.events || []).find(e =>
    /install/i.test(e.topic || "") && /fail|error|hata/i.test(e.topic || ""));
  const attention = [];
  if (!installed) attention.push(["search", "Henüz MCP kurulu değil",
    "Katalogdan bir MCP seçerek başlayabilirsiniz.", "MCP Ara", "go('search')"]);
  if (installed && !running) attention.push(["play", "Hiç MCP çalışmıyor",
    "Kurulu MCP'leri tek tıkla başlatabilirsiniz.", "Tümünü Başlat", "bulkAct('start-all', this)"]);
  if (missingRuntimes.length) attention.push(["terminal", "Runtime eksik",
    t("Şunlar gerekli olabilir: {items}", {items: missingRuntimes.join(", ")}),
    "Runtime ve Ayarlar", "go('settings')"]);
  if (!connectedClients) attention.push(["link", "AI uygulaması bağlı değil",
    "Claude, Cursor, Codex veya desteklenen bir istemciyi bağlayın.", "AI Uygulamaları", "go('clients')"]);
  if (lastInstallFailed) attention.push(["info", "Son kurulumda sorun var",
    "Ayrıntılar için etkinlikleri ve MCP loglarını inceleyin.", "Logları Aç", "openLogsApp(this)"]);
  if (!lastBackup || backupAgeDays > 14) attention.push(["archive", "Yakın tarihli yedek yok",
    lastBackup ? t("{days} gün önce yedek alınmış.", {days: backupAgeDays})
               : "Henüz yedek oluşturulmamış.",
    "Yedek Al", "doBackup()"]);
  if (unhealthy.length) attention.push(["pulse", "Bazı modüller dikkat istiyor",
    t("{count} modül sağlıklı görünmüyor.", {count: unhealthy.length}),
    "Ana Sayfada İncele", "void 0"]);
  const next = attention[0] || ["check", "Her şey hazır görünüyor",
    "MCP'lerinizi kullanabilir veya katalogdan yenilerini ekleyebilirsiniz.", "MCP Kataloğunu Aç", "go('search')"];
  const rows = (ov.events || []).map(eventView).filter(Boolean).slice(0,5);
  const updateNotice = appUpdate.show_on_home ? appUpdateCard(appUpdate, true) : "";
  const attentionPreview = attention.slice(0,4);
  const attentionMore = Math.max(0, attention.length - attentionPreview.length);
  const healthAside = `<div class="health-mini ${gatewayOk ? "" : "bad"}">
    ${ico("pulse","signal")}<div><strong>${gatewayOk ? "Çalışıyor" : "Dikkat"}</strong>
    <span>Uygulama Durumu</span></div><time>${fmtUptime(ov.gateway.uptime_s)}
    <span>çalışma süresi</span></time></div>`;
  m.innerHTML = `
  ${pageHead("home","Kontrol Paneli",
    "Durumu, önerilen aksiyonu ve son etkinlikleri görün.",
    healthAside)}
  ${menuStrip([
    ["search","Keşfet","Yeni MCP bulun, gereksinimleri görün ve kuruluma geçin.","Katalog","go('search')"],
    ["cube","Yönet","Kurulu MCP'leri başlatın, güncelleyin ve test edin.","Kurulu MCP'ler","go('installed')"],
    ["chart","İzle","Tool çağrılarını, süreleri ve dikkat isteyen olayları takip edin.","Tool Çağrıları","go('calls')"]
  ])}
  <div class="cards">
    <div class="stat ${gatewayOk?"v-ok":"v-warn"}"><div class="stat-ic">${ico(gatewayOk?"pulse":"info")}</div>
      <div class="stat-body"><b class="${gatewayOk?"ok":""}">${gatewayOk?"Çalışıyor":"Dikkat"}</b>
      <span>Uygulama</span><div class="muted">${desktopData.pid ? "PID " + esc(desktopData.pid) : "yerel panel"}</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("cube")}</div><div class="stat-body">
      <b>${installed}</b><span>Kurulu MCP</span><div class="muted">${running} çalışıyor</div></div></div>
    <div class="stat ${running ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("play")}</div><div class="stat-body">
      <b>${running}</b><span>Çalışan MCP</span><div class="muted">${installed ? t("{count} kurulum içinde", {count: installed}) : t("başlamak için katalog")}</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("layers")}</div><div class="stat-body">
      <b>${ov.tools_total}</b><span>Kullanılabilir Tool</span><div class="muted">${ov.calls_today} ${t("çağrı / 24 sa")}</div></div></div>
    <div class="stat ${connectedClients ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("link")}</div><div class="stat-body">
      <b>${connectedClients}</b><span>Bağlı AI Uygulaması</span><div class="muted">${t("{count} desteklenen istemci", {count: clients.length || 0})}</div></div></div>
  </div>
  <div class="command-grid">
    <div class="home-main">
      ${updateNotice}
      <div class="home-top-row">
        <div class="card next-action">${sectionTitle(next[0], "Sıradaki En İyi Adım", next[2])}
          <button class="p" onclick="${next[4]}">${ico(next[0])} ${next[3]}</button>
        </div>
        <div class="card accent-card">${sectionTitle("link","Gateway Bağlantısı",
          "AI uygulamalarında bu tek yerel MCP adresini kullanın.")}
          <div class="urlbox hero-url"><code>${esc(ov.gateway.url)}</code>
            <button onclick="copy(${js(ov.gateway.url)})">${ico("copy")} Kopyala</button></div>
        </div>
      </div>
      <div class="card">${sectionTitle("spark","Hızlı İşlemler",
        "En sık kullanılan kişisel MCP işlemleri.")}
        <div class="quick-actions">
          <button onclick="go('search')">${ico("search")} MCP Ara</button>
          <button onclick="go('search');setTimeout(manualWizard,250)">${ico("cube")} Manuel Ekle</button>
          <button onclick="bulkAct('start-all', this)">${ico("play")} Tümünü Başlat</button>
          <button onclick="bulkAct('stop-all', this)">${ico("power")} Tümünü Durdur</button>
          <button onclick="go('clients')">${ico("link")} AI Uygulaması Bağla</button>
          <button onclick="go('gateway')">${ico("globe")} Gateway'i Aç</button>
          <button onclick="doBackup()">${ico("archive")} Yedek Al</button>
          <button onclick="openLogsApp(this)">${ico("terminal")} Logları Aç</button>
        </div>
      </div>
      <div class="card">${sectionTitle("clock","Son Etkinlikler",
        "Son MCP, gateway ve tool olayları.")}
        <div class="event-list">${rows.length ? rows.join("") : "<div class='muted'>Henüz etkinlik yok.</div>"}</div>
      </div>
    </div>
    <aside class="home-side">
      <div class="card">${sectionTitle("info","Dikkat Gerekenler",
        "Önce bunları çözün.")}
        <div class="attention-list">${attentionPreview.length ? attentionPreview.map(a => `
          <div class="attention-item"><span class="section-icon">${ico(a[0])}</span>
            <div><b>${a[1]}</b><span>${a[2]}</span>
            <div style="margin-top:8px"><button class="sm" onclick="${a[4]}">${a[3]}</button></div></div></div>`).join("")
          : `<div class="attention-item attention-ok"><span class="section-icon">${ico("check")}</span>
            <div><b>İlgilenmeniz gereken bir şey yok</b><span>Uygulama çalışıyor ve temel durum iyi görünüyor.</span></div></div>`}
          ${attentionMore ? `<div class="home-more-note">+${attentionMore} ek öneri detay sayfalarında.</div>` : ""}</div>
      </div>
      <div class="card">${sectionTitle("spark","Başlangıç İpuçları",
        "Kişisel kullanım için kısa yol.")}
        <div class="attention-list">
          <div class="attention-item"><span class="section-icon">${ico("search")}</span><div><b>Önce bir MCP bulun</b><span>Katalog genel amaçlıdır; belirli sunucuya özel davranış yoktur.</span></div></div>
          <div class="attention-item"><span class="section-icon">${ico("archive")}</span><div><b>Yedek alın</b><span>${lastBackup ? "Son yedek: " + fmtTs(lastBackup.created_at) : "Henüz yedek yok."}</span></div></div>
        </div>
      </div>
    </aside>
  </div>`;
}

/* Olay akışını insan diline çevirir: önem rengi + bağlamlı açıklama.
   Rutin/gürültülü olaylar gizlenir; ham konu adı hover'da görünür. */
const EVENT_HIDDEN = new Set(["kernel.starting", "kernel.module.starting",
  "kernel.module.started", "kernel.module.stopped",
  "kernel.modules.restarting", "mcp.discovered", "sources.searched"]);
const EVENT_COLOR = {ok: "var(--ok, #3fb96f)", warn: "var(--warn)",
                     bad: "var(--bad)", mut: "var(--dim)"};
function eventView(e) {
  if (EVENT_HIDDEN.has(e.topic)) return null;
  const p = e.payload || {};
  const V = {
    "tool.called": () => [p.status === "Hata" ? "bad" : "ok",
      `Tool çağrısı: ${esc(p.client || "bilinmeyen")} → ${esc(p.mcp)}.${esc(p.tool)}` +
      ` · ${fmtDur(p.duration_ms || 0)}${p.status === "Hata" ? " · hata" : ""}`],
    "mcp.started": () => ["ok",
      `MCP başlatıldı: ${esc(p.id)} (${p.tools ?? "?"} tool)`],
    "mcp.stopped": () => ["mut", `MCP durduruldu: ${esc(p.id)}`],
    "mcp.installed": () => ["ok",
      `MCP kuruldu: ${esc(p.name || p.id)}${p.version ? " v" + esc(p.version) : ""}`],
    "mcp.uninstalled": () => ["mut", `MCP kaldırıldı: ${esc(p.id)}`],
    "mcp.crashed": () => ["bad",
      `MCP süreci beklenmedik şekilde kapandı: ${esc(p.id)}`],
    "mcp.recovered": () => ["warn",
      `MCP otomatik kurtarıldı: ${esc(p.id)} (${p.restarts || 1}. yeniden başlatma)`],
    "mcp.updated": () => ["ok",
      `MCP güncellendi: ${esc(p.id)}${p.version ? " → v" + esc(p.version) : ""}`],
    "mcp.update.failed": () => ["bad",
      `Güncelleme başarısız, eski sürüme dönüldü: ${esc(p.id)}`],
    "mcp.config.updated": () => ["mut", `Yapılandırma güncellendi: ${esc(p.id)}`],
    "mcp.tools.changed": () => ["mut", `Tool listesi değişti: ${esc(p.id)}`],
    "mcps.root.moved": () => ["ok",
      `Kurulum dizini taşındı (${p.moved ?? 0} kurulum)`],
    "kernel.started": () => ["ok",
      `Çekirdek başladı: ${(p.started || []).length} modül` +
      (Object.keys(p.failed || {}).length
        ? `, ${Object.keys(p.failed).length} hatalı` : "") +
      (p.duration_ms ? ` · ${fmtDur(p.duration_ms)}` : "")],
    "kernel.stopped": () => ["mut", "Çekirdek durduruldu"],
    "kernel.module.failed": () => ["bad",
      `Modül başlatılamadı: ${esc(p.module)}`],
    "kernel.module.blocked": () => ["warn",
      `Modül, bağımlılığı başlamadığı için bekletildi: ${esc(p.module)}`],
    "kernel.module.stop_failed": () => ["warn",
      `Modül temiz durdurulamadı: ${esc(p.module)}`],
    "kernel.task.failed": () => ["warn",
      `Arka plan görevi hata verdi: ${esc(p.module || "?")}` +
      (p.task ? ` / ${esc(p.task)}` : "")],
    "kernel.modules.restarted": () => [
      Object.keys(p.failed || {}).length ? "warn" : "ok",
      `Modül onarıldı: ${esc(p.root)}`],
    "gateway.started": () => ["ok", `Gateway hazır: ${esc(p.url || "")}`],
    "gateway.public.denied": () => ["bad",
      `Public erişim reddedildi (geçersiz anahtar): ${esc(p.host || "bilinmeyen kaynak")}`],
    "tunnel.opened": () => ["ok",
      `Public tünel açıldı${p.provider ? " (" + esc(p.provider) + ")" : ""}`],
    "tunnel.closed": () => ["mut", "Public tünel kapatıldı"],
    "aiconfig.connected": () => ["ok",
      `AI istemcisine bağlandı: ${esc(p.client)}`],
    "aiconfig.disconnected": () => ["mut",
      `AI istemcisi bağlantısı kaldırıldı: ${esc(p.client)}`],
  };
  const make = V[e.topic];
  const [sev, text] = make ? make() : ["mut", esc(e.topic)];
  return `<div class="kvline" title="${esc(e.topic)}">
    <span><span style="color:${EVENT_COLOR[sev]};margin-right:7px">●</span>${text}</span>
    <span class="muted" style="white-space:nowrap;margin-left:12px">${fmtTs(e.ts)}</span></div>`;
}

/* ---------- MCP Kataloğu ---------- */
let searchSource = "", lastResults = [], lastQuery = "", searchSeq = 0;
let catalogCategory = "", catalogRuntime = "", catalogInstalled = "", catalogSort = "name";
const CATALOG_CATEGORIES = ["Files","Code","Database","Web","Documents",
  "Notes","Automation","Productivity","Developer Tools","Other"];
const CATEGORY_LABEL_TR = {
  Files:"Dosyalar", Code:"Kod", Database:"Veritabanı", Web:"Web",
  Documents:"Belgeler", Notes:"Notlar", Automation:"Otomasyon",
  Productivity:"Üretkenlik", "Developer Tools":"Geliştirici Araçları",
  Other:"Diğer",
};
const CATEGORY_ALIASES = {
  files:"Files", file:"Files", dosya:"Files", filesystem:"Files",
  code:"Code", kod:"Code", developer:"Developer Tools", dev:"Developer Tools",
  database:"Database", db:"Database", veritabani:"Database", "veritabanı":"Database",
  web:"Web", browser:"Web", tarayici:"Web", "tarayıcı":"Web",
  document:"Documents", documents:"Documents", docs:"Documents", belge:"Documents",
  office:"Documents", markdown:"Documents",
  note:"Notes", notes:"Notes", not:"Notes", hafiza:"Notes", "hafıza":"Notes",
  automation:"Automation", otomasyon:"Automation",
  productivity:"Productivity", verimlilik:"Productivity",
  terminal:"Developer Tools", windows:"Developer Tools", api:"Developer Tools",
};
function categoryLabel(category) {
  return LANG === "en" ? category : (CATEGORY_LABEL_TR[category] || category);
}
async function renderSearch(m, token) {
  m.innerHTML = `
  ${pageHead("search","MCP Kataloğu",
    "Güvenilir kataloglarda MCP sunucularını keşfedin, gereksinimlerini inceleyin ve tek adımda kurun.")}
  ${menuStrip([
    ["search","Keşfet","Katalog, runtime ve durum filtreleriyle doğru MCP'yi bulun."],
    ["terminal","Gereksinimi Gör","Kurulum öncesi runtime ve config ihtiyacını kontrol edin.","Runtime ve Ayarlar","go('settings')"],
    ["cube","Manuel Ekle","Katalogda olmayan özel MCP'leri komut veya URL ile ekleyin.","Manuel Kur","manualWizard()"]
  ])}
  <div class="card accent-card search-hero">
    ${sectionTitle("search","Katalogda Ara",
      "İsim, kullanım amacı veya teknoloji ile arama yapabilirsiniz.")}
    <div class="search-bar">
      <input id="sq" value="${esc(lastQuery)}"
        placeholder="Ara… (örn: dosya, veritabanı, tarayıcı)"
        onkeydown="if(event.key==='Enter')doSearch()">
      <button class="p" onclick="doSearch()">${ico("search")} Ara</button>
      <button onclick="manualWizard()">Manuel Ekle</button>
    </div>
    <div class="source-label">Kaynaklar</div>
    <div class="src-tabs" id="srctabs"></div>
    <div id="srcnote" class="muted" style="margin-top:8px"></div>
    <div class="source-label" style="margin-top:14px">Filtreler</div>
    <div class="row2">
      <select id="cat_filter" onchange="catalogCategory=this.value;drawCatalogResults()">
        <option value="">Tüm kategoriler</option>
        ${CATALOG_CATEGORIES.map(c => `<option value="${esc(c)}" ${catalogCategory===c?"selected":""}>${esc(categoryLabel(c))}</option>`).join("")}
      </select>
      <select id="runtime_filter" onchange="catalogRuntime=this.value;drawCatalogResults()">
        <option value="">Tüm runtime'lar</option>
        ${["stdio","npx","pip","http","docker","binary"].map(c => `<option value="${esc(c)}" ${catalogRuntime===c?"selected":""}>${esc(c)}</option>`).join("")}
      </select>
      <select id="installed_filter" onchange="catalogInstalled=this.value;drawCatalogResults()">
        <option value="">Tüm durumlar</option>
        <option value="installed" ${catalogInstalled==="installed"?"selected":""}>Kurulu olanlar</option>
        <option value="not-installed" ${catalogInstalled==="not-installed"?"selected":""}>Kurulu olmayanlar</option>
      </select>
      <select id="sort_filter" onchange="catalogSort=this.value;drawCatalogResults()">
        <option value="name" ${catalogSort==="name"?"selected":""}>Ada göre</option>
        <option value="source" ${catalogSort==="source"?"selected":""}>Kaynağa göre</option>
        <option value="updated" ${catalogSort==="updated"?"selected":""}>Son güncellemeye göre</option>
      </select>
    </div>
  </div>
  <div id="results"></div>`;
  drawSrcTabs([{id:"",name:"Tümü",available:true}]);
  try {
    const r = await api("/api/search?q=&source=curated&limit=1");
    if (!viewActive(token, "search")) return;
    drawSrcTabs([{id:"",name:"Tümü",available:true}, ...r.adapters]);
  } catch(e) {}
  // Her giriste son sorguyu yeniden ciz; onceki sonuc listesi DOM'da kalmaz.
  if (!searchSource) searchSource = "curated";
  doSearch();
}
function drawSrcTabs(adapters) {
  if (!$("srctabs")) return;
  $("srctabs").innerHTML = adapters.map(a =>
    `<button class="${searchSource===a.id?'on':''}" ${!a.available&&a.id?'title="'+esc(a.note)+'"':''}
      onclick="searchSource=${js(a.id)};drawSrcTabs(window._ad||[]);doSearch()">
      ${esc(a.name)}${a.available||!a.id?"":" ⚠"}</button>`).join("");
  window._ad = adapters;
}
function catalogItemCategory(x) {
  const values = [x.category, x.catalog_category,
    ...(Array.isArray(x.categories) ? x.categories : [])]
    .filter(Boolean).map(v => String(v).trim());
  for (const raw of values) {
    const lower = raw.toLowerCase();
    const direct = CATALOG_CATEGORIES.find(c => lower === c.toLowerCase());
    if (direct) return direct;
    if (CATEGORY_ALIASES[lower]) return CATEGORY_ALIASES[lower];
  }
  return "Other";
}
function installType(x) {
  return x.install && x.install.type || "binary";
}
function runtimeNeeds(type) {
  if (type === "npx") return ["node", "npx"];
  if (type === "pip") return ["python"];
  if (type === "docker") return ["docker"];
  return [];
}
function missingForRecipe(x) {
  const missing = (window._runtimeMissing || []);
  return runtimeNeeds(installType(x)).filter(r => missing.includes(r));
}
function commandSummary(x) {
  const ins = x.install || {};
  if (ins.type === "http") return ins.url || "HTTP MCP URL";
  if (ins.type === "stdio" || ins.type === "binary")
    return (ins.command || []).join(" ") || ins.package || "-";
  return [ins.type, ins.package || ins.url || ""].filter(Boolean).join(" ");
}
function catalogUpdatedValue(x) {
  const raw = x.updated_at || x.last_updated || x.modified_at || "";
  const ts = raw ? Date.parse(raw) : 0;
  return Number.isFinite(ts) ? ts : 0;
}
function filteredCatalogResults() {
  let rows = [...lastResults];
  if (catalogCategory)
    rows = rows.filter(x => catalogItemCategory(x) === catalogCategory);
  if (catalogRuntime)
    rows = rows.filter(x => ((x.install && x.install.type) || "binary") === catalogRuntime);
  if (catalogInstalled === "installed")
    rows = rows.filter(x => !!x.installed);
  if (catalogInstalled === "not-installed")
    rows = rows.filter(x => !x.installed);
  rows.sort((a,b) => {
    if (catalogSort === "source")
      return String(a.source||"").localeCompare(String(b.source||"")) ||
        String(a.name||"").localeCompare(String(b.name||""));
    if (catalogSort === "updated")
      return catalogUpdatedValue(b) - catalogUpdatedValue(a) ||
        String(a.name||"").localeCompare(String(b.name||""));
    return String(a.name||"").localeCompare(String(b.name||""));
  });
  return rows;
}
function drawCatalogResults() {
  if (!$("results")) return;
  const rows = filteredCatalogResults();
  window._searchRows = rows;
  if (!rows.length) {
    $("results").innerHTML = `<div class="card empty">
      ${ico("search")}<div style="margin-top:10px">Aramanızla eşleşen MCP bulunamadı.</div>
      <button onclick="manualWizard()">Manuel Ekle</button></div>`;
    translateTree($("results"));
    return;
  }
  const sourceName = (window._ad || []).find(a => a.id === searchSource)?.name || "Tüm kaynaklar";
  $("results").innerHTML = `<div class="results-head">
    <b>${rows.length} sonuç</b><span class="muted">${esc(sourceName)}</span></div>` +
    rows.map((x,i) => {
      const installType = x.install && x.install.type || "binary";
      const packageName = x.install && (x.install.package || x.install.url) || "";
      const fieldCount = (x.install && x.install.config_fields || []).length;
      const category = catalogItemCategory(x);
      const missing = missingForRecipe(x);
      return `<div class="card search-result">
        <div class="result-icon">${ico(TYPE_ICON[installType] || "cube")}</div>
        <div class="result-main">
          <div class="result-title"><b>${esc(x.name)}</b>${pill(x.trust)}
            ${x.version ? pill("v"+x.version,"unknown") : ""}</div>
          <div class="result-desc">${esc(x.description || "Açıklama sağlanmamış.")}</div>
          <div class="result-badges">
            ${missing.length ? pill("Runtime eksik", "Hata") : pill("Bu sistemde çalışır", "run")}
            ${fieldCount ? pill("Config gerekli", "unknown") : pill("Ek bilgi gerekmiyor", "verified")}
            ${x.installed ? pill("Zaten kurulu", "run") : pill("Kurulu değil", "stop")}
          </div>
          <div class="result-meta">
            <span>Kaynak: <b>${esc(x.source)}</b></span>
            <span>Kategori: <b>${esc(categoryLabel(category))}</b></span>
            ${x.install ? `<span>Tür: ${esc(installType)}</span>` : ""}
            <span>Config alanı: ${fieldCount}</span>
            ${packageName ? `<span class="mono">${esc(packageName)}</span>` : ""}
            ${(x.requirements||[]).length
              ? `<span style="color:var(--warn)">Gereksinim: ${x.requirements.map(esc).join(", ")}</span>` : ""}
          </div>
        </div>
        <div class="result-action v7-actions">${x.installed
          ? `<span class="pill run">Kurulu v${esc(x.installed_version)}</span>
             <button onclick="catalogDetail(${i})">${ico("info")} Detay</button>
             <button onclick="go('installed')">${ico("cube")} Aç</button>
             ${x.install ? `<button onclick="installFlow(${i})">${ico("refresh")} Yeniden Kur</button>` : ""}`
          : (x.install ? `<button onclick="catalogDetail(${i})">${ico("info")} Detay</button>
                         <button class="p" onclick="installFlow(${i})">${ico("download")} Kur</button>`
                       : `<span class="pill stop">Kurulum tarifi yok</span>`)}</div>
      </div>`;
    }).join("");
  translateTree($("results"));
}
async function doSearch() {
  if (!$("sq") || !$("results")) return;
  const q = $("sq").value.trim();
  lastQuery = q;
  const searchToken = ++searchSeq;
  const requestPage = page;
  $("results").innerHTML = "<div class='empty'>Aranıyor…</div>";
  try {
    const [r, settingsData] = await Promise.all([
      api(`/api/search?q=${encodeURIComponent(q)}&source=${encodeURIComponent(searchSource)}&limit=40`),
      api("/api/settings").catch(() => ({runtimes:{missing:[]}})),
    ]);
    if (searchToken !== searchSeq || page !== requestPage || !$("results")) return;
    window._runtimeMissing = ((settingsData.runtimes || {}).missing || []);
    lastResults = r.results; window._ad && drawSrcTabs(window._ad);
    const errs = Object.entries(r.errors||{}).map(([s,e]) =>
      `${s}: ${e}`).join(" · ");
    $("srcnote").textContent = errs;
    drawCatalogResults();
  } catch (e) { $("results").innerHTML =
    `<div class="card empty"><div style="color:var(--bad)">Arama tamamlanamadı</div>
      <div class="muted" style="margin-top:6px">${esc(e.message)}</div>
      <button onclick="doSearch()">${ico("refresh")} Tekrar Dene</button></div>`; }
}
/* Yapılandırılmış alan formu: ConfigField listesini kullanıcı dostu
   girdilere çevirir. values = mevcut değerler (düzenleme modunda). */
function fieldForm(fields, values, prefix) {
  values = values || {};
  if (!fields || !fields.length) return "";
  const envF = fields.filter(f => f.kind === "env");
  const argF = fields.filter(f => f.kind !== "env");
  const one = f => {
    let val = values[f.key] !== undefined ? values[f.key] : (f.default || "");
    if (Array.isArray(val)) val = val.join("\n");
    const input = f.multi
      ? `<textarea id="${prefix}_${esc(f.key)}" rows="3" style="width:100%"
          placeholder="${esc(f.placeholder || "satır başına bir değer")}">${esc(val)}</textarea>`
      : f.choices && f.choices.length
      ? `<select id="${prefix}_${esc(f.key)}" style="width:100%">
          ${f.choices.map(c => `<option ${c===val?"selected":""}>${esc(c)}</option>`).join("")}
         </select>`
      : `<input id="${prefix}_${esc(f.key)}" type="${f.secret?"password":"text"}"
          style="width:100%" value="${esc(val)}"
          placeholder="${esc(f.placeholder || (f.secret ? "••••••" : ""))}">`;
    return `<div style="margin-bottom:10px">
      <div style="font-size:13px;margin-bottom:3px">${esc(f.label || f.key)}
        ${f.required ? '<span style="color:var(--bad)">*</span>'
                     : '<span class="muted">(isteğe bağlı)</span>'}
        ${f.secret ? '<span class="pill unknown">gizli</span>' : ''}
        ${f.multi ? '<span class="pill unknown">çoklu — satır başına bir değer</span>' : ''}</div>
      ${f.description ? `<div class="muted" style="font-size:12px;margin-bottom:4px">${esc(f.description)}</div>` : ""}
      ${input}</div>`;
  };
  let html = "";
  if (argF.length) html += `<h3>Gerekli bilgiler</h3>` + argF.map(one).join("");
  if (envF.length) html += `<h3>Anahtarlar / ortam değişkenleri</h3>` + envF.map(one).join("");
  return html;
}
function readFieldValues(fields, prefix) {
  const out = {};
  (fields || []).forEach(f => {
    const el = $(prefix + "_" + f.key);
    if (el) out[f.key] = el.value.trim();
  });
  return out;
}
function validateFields(fields, values) {
  for (const f of (fields || [])) {
    const val = (values[f.key] || f.default || "").toString().trim();
    if (f.required && !val)
      return `"${f.label || f.key}" alanı zorunlu`;
    // Format doğrulaması (Task 11): url/bearer client-side; path/dir backend.
    // multi (çok satırlı) alanlar her satır için backend'de doğrulanır.
    if (val && !val.includes("${") && !f.multi) {
      if (f.validate === "url" && !/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\/\S+$/.test(val))
        return `"${f.label || f.key}" geçerli bir URL olmalı (örn. https://...)`;
      if (f.validate === "bearer" && (/\s/.test(val) || val.length < 8))
        return `"${f.label || f.key}" geçerli bir token olmalı (boşluksuz, en az 8 karakter)`;
    }
  }
  return "";
}

function catalogDetail(i) {
  const x = (window._searchRows || lastResults)[i];
  if (!x) return;
  const fields = (x.install && x.install.config_fields || []);
  const type = installType(x);
  const missing = missingForRecipe(x);
  drawer(true, `
  <h1 style="font-size:17px">${esc(x.name)}</h1>
  <div class="sub">${esc(x.description || "Açıklama sağlanmamış.")}</div>
  <div class="kvline"><span>Kaynak</span><span>${esc(x.source)}</span></div>
  <div class="kvline"><span>Kategori</span><span>${esc(categoryLabel(catalogItemCategory(x)))}</span></div>
  <div class="kvline"><span>Runtime tipi</span><span>${esc(type)}</span></div>
  <div class="kvline"><span>Sistem & Bakım durumu</span><span>${missing.length
    ? pill("Runtime eksik", "Hata") + " " + esc(missing.join(", "))
    : pill("Bu sistemde çalışır", "run")}</span></div>
  <div class="kvline"><span>Yapılandırma</span><span>${fields.length
    ? pill(t("{count} alan", {count: fields.length}), "unknown") : pill("Ek bilgi gerekmiyor", "verified")}</span></div>
  <h3>Kurulum özeti</h3>
  <pre>${esc(commandSummary(x))}</pre>
  ${fields.length ? `<h3>Yapılandırma alanları</h3>
    ${fields.map(f => `<div class="kvline"><span>${esc(f.label || f.key)}
      ${f.required ? " *" : ""}</span><span>${esc(f.kind || "env")}
      ${f.secret ? " · " + t("gizli") : ""}</span></div>`).join("")}` :
    `<h3>Yapılandırma alanları</h3><div class="muted">Bu MCP ek bilgi istemiyor.</div>`}
  <h3>Tool önizleme</h3>
  <div class="muted">${x.installed
    ? "Tool listesi Kurulu MCP'ler sayfasında görülebilir."
    : "Tool listesi kurulumdan sonra kullanılabilir."}</div>
  <details><summary>Gelişmiş: ham recipe</summary>
    <pre>${esc(JSON.stringify(x.install || {}, null, 2))}</pre></details>
  <div class="row2" style="margin-top:14px">
    ${x.install ? `<button class="p" onclick="installFlow(${i})">${ico("download")} ${x.installed ? "Yeniden Kur" : "Kur"}</button>` : ""}
    <button onclick="drawer(false)">Kapat</button>
  </div>`);
}

function installFlow(i) {
  const x = (window._searchRows || lastResults)[i];
  const fields = (x.install.config_fields || []);
  const re = !!x.installed;
  const missing = missingForRecipe(x);
  drawer(true, `
  <h1 style="font-size:17px">${t(re ? "Yeniden Kurulum" : "Kurulum")}: ${esc(x.name)}</h1>
  <div class="wizard-steps">
    <div class="wizard-step"><b>1. MCP'yi İncele</b><span>${esc(x.name)}</span></div>
    <div class="wizard-step"><b>2. Gereksinimleri Kontrol Et</b><span>${missing.length ? t("Eksik: {items}", {items: esc(missing.join(", "))}) : "Bu sistemde çalışır"}</span></div>
    <div class="wizard-step"><b>3. Yapılandırmayı Doldur</b><span>${fields.length ? t("{count} alan", {count: fields.length}) : "Ek bilgi yok"}</span></div>
    <div class="wizard-step"><b>4. Kur ve Doğrula</b><span>İlerleme ve sonuç burada görünür.</span></div>
  </div>
  ${re ? `<div class="muted" style="color:var(--warn);margin-bottom:8px">
    ⚠ Mevcut kurulum önce tamamen kaldırılır (süreç, paket dosyaları ve
    yapılandırma silinir), sonra temiz kurulum yapılır.</div>` : ""}
  <div class="kvline"><span>Kaynak</span><span>${esc(x.source)}</span></div>
  <div class="kvline"><span>Kurulum tipi</span><span>${esc(x.install.type)}</span></div>
  <div class="kvline"><span>Paket</span><span class="mono">${esc(x.install.package||x.install.url||"-")}</span></div>
  <div class="kvline"><span>Çalışma şekli</span><span>${x.install.type==="http"?"Uzak endpoint":"Yerel süreç"}</span></div>
  <div class="kvline"><span>Gateway</span><span>Tek URL'ye eklenecek</span></div>
  <div class="kvline"><span>Sistem & Bakım durumu</span><span>${missing.length
    ? pill("Runtime eksik", "Hata") + " " + esc(missing.join(", "))
    : pill("Bu sistemde çalışır", "run")}</span></div>
  ${fields.length
    ? fieldForm(fields, {}, "if")
    : "<h3>Gerekli bilgiler</h3><div class='muted'>Bu MCP ek bilgi istemiyor — doğrudan kurulabilir.</div>"}
  <details id="inst_plan_box"><summary>Gelişmiş: Kurulum Planı</summary>
    <div id="inst_plan" class="muted">Yükleniyor…</div></details>
  <details><summary>Gelişmiş: ham argümanlar</summary>
    <input id="inst_args" style="width:100%"
      placeholder='Tırnak desteklenir: --path "C:\Program Files\..."'></details>
  ${missing.length ? `<div class="muted" style="color:var(--warn);margin-top:10px">
    ⚠ Bu MCP için gerekli runtime eksik: ${esc(missing.join(", "))}<br>Önce Runtime ve Ayarlar'dan kurun.</div>` : ""}
  <div style="margin-top:14px" class="row2">
    ${missing.length
      ? `<button class="p" onclick="drawer(false);go('settings')">${ico("terminal")} Runtime ve Ayarları Aç</button>`
      : `<button id="inst_go" class="p" onclick="doInstall(${i},this)">${re ? "Kaldır ve Yeniden Kur" : "Kur ve Doğrula"}</button>`}
    <button onclick="drawer(false)">Vazgeç</button>
  </div><div id="instmsg" class="install-result muted">${missing.length
    ? "Runtime kurulduktan sonra bu MCP'yi yeniden açıp kurulumu tamamlayabilirsiniz."
    : "Kurulum hazır. Başlatınca ilerleme ve sonuç burada görünecek."}</div>`);
  loadInstallPlan(x);
}
async function loadInstallPlan(x) {
  const box = $("inst_plan");
  if (!box) return;
  try {
    const recipe = Object.assign({}, x.install, {name: x.name});
    const p = await post("/api/install/plan", {recipe});
    box.innerHTML = `
      <div class="kvline"><span>Runtime</span><span>${esc(p.runtime || "-")}</span></div>
      <div class="kvline"><span>Komut (yaklaşık)</span><span class="mono">${esc((p.command_preview||[]).join(" ") || "-")}</span></div>
      ${(p.env_required||[]).length ? `<div class="kvline"><span>Gerekli env</span><span class="mono">${esc(p.env_required.join(", "))}</span></div>` : ""}
      ${p.cwd ? `<div class="kvline"><span>Çalışma dizini</span><span class="mono">${esc(p.cwd)}</span></div>` : ""}
      <div class="kvline"><span>Doğrulama adımları</span><span>${esc((p.probe_steps||[]).join(" → "))}</span></div>`;
  } catch (e) { box.textContent = "Plan alınamadı: " + e.message; }
  // preflight — zorunlu eksik varsa kullaniciyi uyar ve Kur butonunu kapat
  try {
    const recipe = Object.assign({}, x.install, {name: x.name});
    const pf = await post("/api/install/preflight", {recipe});
    const block = (pf.manual_actions || []);
    const warn = (pf.warnings || []);
    if (block.length || warn.length) {
      box.innerHTML += `<div style="margin-top:8px">
        ${block.map(b => `<div style="color:var(--bad)">⛔ ${esc(b.message || b.type)}</div>`).join("")}
        ${warn.map(w => `<div style="color:var(--warn)">⚠ ${esc(w.message || w.id)}</div>`).join("")}
      </div>`;
    }
    if (!pf.can_install && $("inst_go")) {
      const go = $("inst_go");
      go.disabled = true;
      go.title = "Zorunlu gereksinimler karşılanmıyor";
    }
  } catch (e) { /* preflight opsiyonel; plan yine de gosterilir */ }
}
async function doInstall(i, button) {
 return once(`install:${i}`, button, async () => {
  const x = (window._searchRows || lastResults)[i];
  const fields = (x.install.config_fields || []);
  const fv = readFieldValues(fields, "if");
  const verr = validateFields(fields, fv);
  if (verr) { $("instmsg").textContent = "⚠ " + verr; return; }
  const args = $("inst_args") ? $("inst_args").value.trim() : "";
  $("instmsg").innerHTML = `<b>Kurulum ilerliyor</b><div class="muted">Paket indiriliyor, yapılandırma hazırlanıyor ve MCP doğrulanıyor.</div>`;
  try {
    const r = await withBusy(
      x.installed ? `${x.name} yeniden kuruluyor…` : `${x.name} kuruluyor…`,
      x.installed
        ? "Mevcut kurulum kaldırılıyor, ardından temiz kurulum yapılıyor."
        : "Paket indiriliyor ve kendi dizinine kuruluyor; ilk indirme birkaç dakika sürebilir.",
      () => post("/api/install", {source:x.source, id:x.id,
        field_values: fv, args: args ? splitCommand(args) : undefined,
        recipe: x.install, name: x.name, version: x.version,
        description: x.description || "",
        reinstall: !!x.installed,
        target_id: x.installed_id || undefined}, 700000));
    const mid = r.manifest && r.manifest.id || "";
    $("instmsg").innerHTML = r.started
      ? `<b style="color:var(--ok)">Kuruldu ve başlatıldı</b>
         <div class="muted">Tool listesi yeniden kontrol edildi ve MCP Gateway'e eklendi.</div>
         <div class="row2" style="margin-top:10px">
           <button onclick="go('installed');drawer(false)">Kurulu MCP Detayını Aç</button>
           ${mid ? `<button onclick="showLogs(${js(mid)})">Logları Gör</button>` : ""}
         </div>`
      : `<b style="color:var(--warn)">Kuruldu, başlatılamadı</b>
         <div class="muted">Ne oldu: ${esc((r.manifest && r.manifest.start_error) || "başlatma hatası")}</div>
         <div class="muted">Sonraki adım: config alanlarını ve runtime/log bilgisini kontrol edin.</div>
         <div class="row2" style="margin-top:10px">
           ${mid ? `<button class="p" onclick="mcpAct(${js(mid)},'start',this)">Başlatmayı Dene</button>
                    <button onclick="showLogs(${js(mid)})">Logları Gör</button>` : ""}
           <button onclick="go('installed');drawer(false)">Kurulu MCP Detayını Aç</button>
         </div>`;
    toast(r.started ? "MCP kuruldu ve çalışıyor" : "Kuruldu (başlatılamadı)",
          !r.started);
    doSearch();
  } catch (e) {
    // eksik oto-kurulabilir runtime (Node/Python) -> yarim kurulum
    // hatasi yerine yonlendirilmis "Eksikleri kur ve devam et" aksiyonu.
    if (e.status === 409 && e.body && e.body.action === "install_runtime") {
      const auto = (e.body.auto_installable || []);
      const names = auto.map(a => a.runtime).filter(Boolean);
      $("instmsg").innerHTML = `<b style="color:var(--warn)">Eksik çalışma ortamı</b>
        <div class="muted">Bu MCP için gerekli runtime kurulu değil: ${esc(names.join(", "))}.
        Tek tıkla kurup kuruluma devam edebilirsiniz.</div>
        <div class="row2" style="margin-top:10px">
          <button class="p" onclick='installMissingRuntimesAndRetry(${i}, this, ${js(names)})'>
            ${ico("download")} Eksikleri kur ve devam et</button>
          <button onclick="go('settings');drawer(false)">Runtime ve Ayarları Aç</button>
        </div>`;
      return;
    }
    $("instmsg").innerHTML = `<b style="color:var(--bad)">Kurulum tamamlanamadı</b>
      <div class="muted">Ne oldu: ${esc(e.message)}</div>
      <div class="muted">Sonraki adım: gereksinimleri, config alanlarını ve internet bağlantısını kontrol edip tekrar deneyin.</div>`;
  }
 });
}
async function installMissingRuntimesAndRetry(i, button, runtimeNames) {
 return once("inst-missing-rt:" + i, button, async () => {
  // Eksik runtime'lari (Node/Python) sirayla kur; her biri icin runtime job
  // calistirip tamamlanmasini bekle, sonra kuruluma devam et.
  for (const rt of (runtimeNames || [])) {
    $("instmsg").innerHTML = `<b>${esc(rt)} kuruluyor…</b>
      <div class="muted">Çalışma ortamı indiriliyor; ilk kurulum birkaç dakika sürebilir.</div>`;
    try {
      const r = await post("/api/runtimes/install", {runtime: rt}, 120000);
      if (!r.ok) { toast((r.error || rt + " kurulamadı"), true); }
      await pollRuntimeJob(r.job);
    } catch (e) {
      $("instmsg").innerHTML = `<b style="color:var(--bad)">${esc(rt)} kurulamadı</b>
        <div class="muted">Ne oldu: ${esc(e.message)}</div>`;
      return;
    }
  }
  // Runtime'lar kuruldu; kuruluma yeniden gir (retry preflight taze tarar).
  $("instmsg").innerHTML = `<b>Çalışma ortamı hazır, kuruluma devam ediliyor…</b>`;
  await doInstall(i, button);
 });
}
let manualScanState = null;

function manualTypeChanged() {
  const type = $("mw_type").value;
  $("mw_cmd_wrap").style.display = type === "http" ? "none" : "block";
  $("mw_url_wrap").style.display = type === "http" ? "block" : "none";
}

function manualWizard() {
  manualScanState = null;
  drawer(true, `
  <h1 style="font-size:17px">Manuel MCP Ekle</h1>
  <div class="sub">Paket, URL veya komutu girin. Uygulama gerekli bilgileri güvenli biçimde tarasın.</div>
  <h3>MCP Bilgisi</h3>
  <label>İsim</label><input id="mw_name" style="width:100%" placeholder="benim-mcp">
  <label style="display:block;margin-top:10px">Tip</label>
  <select id="mw_type" style="width:100%" onchange="manualTypeChanged()">
    <option value="stdio">stdio — tam komut</option>
    <option value="npx">npx — npm paketi</option>
    <option value="pip">pip — PyPI paketi</option>
    <option value="http">http — uzak MCP URL'i</option>
    <option value="docker">docker — image adı</option>
    <option value="binary">binary — çalıştırılabilir komut</option>
  </select>
  <div id="mw_cmd_wrap"><label style="display:block;margin-top:10px">Komut / Paket</label>
    <input id="mw_cmd" style="width:100%"
      placeholder="python C:/mcp/server.py veya @org/paket"></div>
  <div id="mw_url_wrap" style="display:none"><label style="display:block;margin-top:10px">URL</label>
    <input id="mw_url" style="width:100%" placeholder="https://host/mcp"></div>
  <details style="margin-top:12px"><summary>Gelişmiş ayarlar</summary>
    <label>Argümanlar</label><input id="mw_args" style="width:100%"
      placeholder='Tırnak desteklenir: --path "C:/Program Files/..."'>
    <label style="display:block;margin-top:8px">Ortam değişkenleri</label>
    <textarea id="mw_env" rows="3" style="width:100%" placeholder="KEY=value — satır başına bir"></textarea>
    <label style="display:block;margin-top:8px">Çalışma dizini</label>
    <input id="mw_cwd" style="width:100%" placeholder="C:/projects/my-mcp">
    <label style="display:block;margin-top:8px">server.json HTTPS URL'si</label>
    <input id="mw_server_url" style="width:100%" placeholder="https://example.com/server.json">
    <label style="display:block;margin-top:8px">server.json içeriği</label>
    <textarea id="mw_server_json" rows="4" style="width:100%" placeholder='{"packages": [...]}'></textarea>
    <label style="display:block;margin-top:8px">Initialize zaman aşımı (saniye)</label>
    <input id="mw_timeout" type="number" min="5" max="600" value="120" style="width:100%">
  </details>
  <div style="margin-top:14px" class="row2">
    <button class="p" onclick="scanManual(this)">Tara ve Devam Et</button>
    <button onclick="drawer(false)">Vazgeç</button></div>
  <div id="mw_msg" class="muted" style="margin-top:10px"></div>`);
}

function manualEnv(text) {
  const env = {};
  String(text || "").split("\n").forEach(line => {
    const [key, ...value] = line.split("=");
    if (key.trim()) env[key.trim()] = value.join("=").trim();
  });
  return env;
}

function manualPayload() {
  const type = $("mw_type").value;
  const commandOrPackage = $("mw_cmd").value.trim();
  const payload = {
    name: $("mw_name").value.trim(), type,
    args: splitCommand($("mw_args").value), env: manualEnv($("mw_env").value),
    cwd: $("mw_cwd").value.trim(),
    server_json_url: $("mw_server_url").value.trim(),
    initialize_timeout: Number($("mw_timeout").value || 120)
  };
  const inline = $("mw_server_json").value.trim();
  if (inline) payload.server_json = JSON.parse(inline);
  if (type === "http") payload.url = $("mw_url").value.trim();
  else if (type === "stdio" || type === "binary")
    payload.command = splitCommand(commandOrPackage);
  else payload.package = commandOrPackage;
  return payload;
}

async function scanManual(button) {
 return once("manual-scan", button, async () => {
  const msg = $("mw_msg");
  try {
    const payload = manualPayload();
    if (!payload.name) { msg.textContent = "İsim zorunlu"; return; }
    const hasMetadata = !!(payload.server_json_url || payload.server_json);
    if (payload.type === "http" && !payload.url && !hasMetadata) {
      msg.textContent = "HTTP URL zorunlu"; return;
    }
    if (payload.type !== "http" && !payload.package &&
        !(payload.command||[]).length && !hasMetadata) {
      msg.textContent = "Komut veya paket zorunlu"; return;
    }
    msg.innerHTML = `<b>MCP taranıyor…</b><div>Registry, katalog ve metadata bilgileri kontrol ediliyor.</div>`;
    const scan = await post("/api/install/manual/scan", payload, 90000);
    manualScanState = scan;
    renderManualConfigStep(scan);
  } catch (e) {
    msg.textContent = "Tarama tamamlanamadı: " + e.message;
  }
 });
}

function renderManualConfigStep(scan) {
  const fields = scan.fields || [];
  const pf = scan.preflight || {};
  const blocked = scan.phase === "blocked" || !pf.can_install;
  const confidence = {high:"Yüksek güven", medium:"Orta güven", low:"Düşük güven"}[scan.confidence] || "Bilinmiyor";
  const issues = [
    ...(pf.manual_actions || []).map(item => `<div style="color:var(--bad)">⛔ ${esc(item.message || item.type)}</div>`),
    ...(pf.auto_installable || []).map(item => `<div style="color:var(--warn)">⚠ ${esc(item.message || item.runtime)}</div>`),
    ...(pf.warnings || []).map(item => `<div style="color:var(--warn)">⚠ ${esc(item.message || item.type)}</div>`),
    ...(scan.warnings || []).map(item => `<div class="muted">${esc(item)}</div>`)
  ].join("");
  drawer(true, `
    <h1 style="font-size:17px">Gerekli Bilgiler</h1>
    <div class="sub">Bu MCP'nin çalışması için gereken alanları doldurun.</div>
    <div class="kvline"><span>Metadata kaynağı</span><span>${esc(scan.matched_source || "none")}</span></div>
    <div class="kvline"><span>Güven</span><span>${esc(confidence)}</span></div>
    ${scan.description ? `<div class="muted">${esc(scan.description)}</div>` : ""}
    ${fields.length ? fieldForm(fields, {}, "mwf") : `
      <div class="card" style="margin-top:10px"><b>Ek bilgi bulunamadı</b>
      <div class="muted">Bu MCP metadata içinde zorunlu parametre bildirmiyor. Kurulum sonrası yapılandırma gerekebilir.</div></div>`}
    <h3>Preflight</h3>${issues || `<div style="color:var(--ok)">✓ Kurulum gereksinimleri hazır.</div>`}
    <details style="margin-top:12px"><summary>Gelişmiş ayarlar</summary>
      <label>Ek argümanlar</label><input id="mw_extra_args" style="width:100%">
      <label style="display:block;margin-top:8px">Ek ortam değişkenleri</label>
      <textarea id="mw_extra_env" rows="3" style="width:100%" placeholder="KEY=value — satır başına bir"></textarea>
    </details>
    <details><summary>Gelişmiş: Kurulum Planı</summary><pre>${esc(JSON.stringify(scan.plan || {}, null, 2))}</pre></details>
    <div style="margin-top:14px" class="row2">
      <button id="mw_install" class="p" onclick="installManualScanned(this)" ${blocked?"disabled":""}>Kur ve Doğrula</button>
      <button onclick="manualWizard()">Geri</button>
      <button onclick="drawer(false)">Vazgeç</button>
    </div><div id="mw_msg" class="install-result muted">${blocked ? "Zorunlu gereksinimler karşılanmıyor." : "Tarama tamamlandı; kullanıcı onayı bekleniyor."}</div>`);
}

async function installManualScanned(button) {
 return once("manual-install", button, async () => {
  const scan = manualScanState;
  const msg = $("mw_msg");
  if (!scan || !scan.scan_id) { msg.textContent = "Önce MCP taraması yapılmalı."; return; }
  const fields = scan.fields || [];
  const values = readFieldValues(fields, "mwf");
  const validation = validateFields(fields, values);
  if (validation) { msg.textContent = "⚠ " + validation; return; }
  try {
    const runtimePlan = (scan.preflight || {}).runtime_plan || {};
    const missing = Object.entries(runtimePlan)
      .filter(([, state]) => state.needed && !state.installed && state.auto_installable)
      .map(([runtime]) => runtime);
    for (const runtime of missing) {
      msg.textContent = `${runtime} kuruluyor…`;
      const result = await post("/api/runtimes/install", {runtime}, 120000);
      if (!result.ok) throw new Error(result.error || runtime + " kurulamadı");
      await pollRuntimeJob(result.job);
    }
    msg.innerHTML = `<b>Kurulum ilerliyor</b><div>MCP kuruluyor ve protokol doğrulaması yapılıyor.</div>`;
    const extraArgs = $("mw_extra_args").value.trim();
    const result = await withBusy("Manuel MCP kuruluyor…",
      "Paket hazırlanıyor; initialize ve tools/list doğrulanıyor.",
      () => post("/api/install/manual", {
        scan_id: scan.scan_id,
        field_values: values,
        args: extraArgs ? splitCommand(extraArgs) : undefined,
        env: manualEnv($("mw_extra_env").value)
      }, 700000));
    msg.textContent = result.started ? "✓ Kuruldu ve başlatıldı."
      : "Kuruldu; başlatma hatası: " + (result.manifest.start_error || "");
    toast("Manuel MCP eklendi", !result.started);
  } catch (e) {
    msg.textContent = "Hata: " + e.message;
  }
 });
}

/* ---------- Yüklü MCP'ler ---------- */
let instFilter = {status: "all", type: "", q: ""};
const TYPE_ICON = {npx: "terminal", pip: "layers", http: "globe",
                   stdio: "terminal", docker: "cube", binary: "cube"};

async function renderInstalled(m, token) {
  const [r, o] = await Promise.all([api("/api/mcps"),
                                    api("/api/overview").catch(() => null)]);
  if (!viewActive(token, "installed")) return;
  window._mcps = r.mcps;
  window._updates = r.updates || {};
  if (!r.mcps.length) {
    m.innerHTML = `${pageHead("cube","Kurulu MCP'ler",
      "Henüz kurulu MCP yok. Katalogdan kurulum yapabilir veya manuel MCP ekleyebilirsiniz.")}
    ${menuStrip([
      ["search","Katalogdan Başla","Hazır reçetelerden uygun MCP'yi bulun.","MCP Kataloğunu Aç","go('search')"],
      ["cube","Manuel Ekle","Kendi MCP komutunuzu veya URL'nizi ekleyin.","Manuel Kur","manualWizard()"],
      ["terminal","Runtime Kontrolü","Kurulum öncesi Node, Python ve uv durumunu kontrol edin.","Runtime ve Ayarlar","go('settings')"]
    ])}
    <div class="card empty accent-card">
      <div class="section-icon" style="margin:0 auto 12px">${ico("cube")}</div>
      <b style="display:block;font-size:18px;margin-bottom:6px">Henüz MCP kurulmamış</b>
      <div class="muted">İlk kurulum için katalogdan başlayın. Kurulumdan sonra bu sayfada çalıştırma, güncelleme, log ve tool test işlemleri görünecek.</div>
      <div class="row2" style="justify-content:center;margin-top:16px">
        <button class="p" onclick="go('search')">${ico("search")} MCP Kataloğunu Aç</button>
        <button onclick="manualWizard()">${ico("cube")} Manuel MCP Ekle</button>
      </div>
    </div>`;
    return;
  }
  const totalTools = r.mcps.reduce((s, x) => s + (x.tools || 0), 0);
  const runningN = r.mcps.filter(x => x.running).length;
  const healthOk = o && o.health && o.health.ok;
  const types = [...new Set(r.mcps.map(x => x.install_type))].sort();
  const statStrip = `<div class="statstrip">
    <div class="ministat"><span class="msico" style="color:var(--acc2)">${ico("cube")}</span>
      <div><b>${r.mcps.length}</b><span>Kurulu MCP</span></div></div>
    <div class="ministat"><span class="msico" style="color:var(--acc2)">${ico("layers")}</span>
      <div><b>${totalTools}</b><span>Tool Sayısı</span></div></div>
    <div class="ministat"><span class="msico" style="color:var(--acc2)">${ico("chart")}</span>
      <div><b>${o ? o.calls_today : "–"}</b><span>Tool Çağrısı (24 sa)</span></div></div>
    <div class="ministat"><span class="msico"
        style="color:${!o ? "var(--dim)" : healthOk ? "var(--ok)" : "var(--bad)"}">${ico("pulse")}</span>
      <div><b style="color:${!o ? "var(--dim)" : healthOk ? "var(--ok)" : "var(--bad)"}">
        ${o ? (healthOk ? "Sağlıklı" : "Sorunlu") : "–"}</b>
        <span>Kernel Durumu</span></div></div>
  </div>`;
  m.innerHTML = `
  ${pageHead("cube","Kurulu MCP'ler",
    "MCP araçlarınızı yönetin, güncelleyin ve durumlarını takip edin.", statStrip)}
  <div class="card toolbar-card">
    <div class="row2" style="justify-content:space-between">
      <div class="row2">
        <button class="chip ${instFilter.status === "all" ? "on" : ""}"
          onclick="setInstFilter('status','all')">Tümü
          <span class="chipn">${r.mcps.length}</span></button>
        <button class="chip ${instFilter.status === "run" ? "on" : ""}"
          onclick="setInstFilter('status','run')">
          <span style="color:var(--ok)">●</span> Çalışan
          <span class="chipn">${runningN}</span></button>
        <button class="chip ${instFilter.status === "stop" ? "on" : ""}"
          onclick="setInstFilter('status','stop')">
          <span style="color:var(--bad)">●</span> Durdurulan
          <span class="chipn">${r.mcps.length - runningN}</span></button>
        <select class="chip" onchange="setInstFilter('type',this.value)">
          <option value="">Türe Göre Filtrele</option>
          ${types.map(t => `<option value="${esc(t)}"
            ${instFilter.type === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
        </select>
      </div>
      <div class="row2">
        <input id="inst_q" placeholder="Ara…" value="${esc(instFilter.q)}"
          oninput="instFilter.q=this.value;renderInstalledList()">
        <button class="sm ok" title="Tümünü Başlat" aria-label="Tüm MCP'leri başlat"
          onclick="bulkAct('start-all',this)">${ico("play")}<span class="sr-only">Tüm MCP'leri başlat</span></button>
        <button class="sm bad" title="Tümünü Durdur" aria-label="Tüm MCP'leri durdur"
          onclick="bulkAct('stop-all',this)">■<span class="sr-only">Tüm MCP'leri durdur</span></button>
        <button class="sm" title="Tüm Güncellemeleri Denetle" aria-label="Tüm güncellemeleri denetle"
          onclick="checkAllUpdates(this)">${ico("refresh")}<span class="sr-only">Tüm güncellemeleri denetle</span></button>
      </div>
    </div>
  </div>
  <div id="inst_list"></div>`;
  renderInstalledList();
}

async function renderPowerBoost(m, token) {
  const [, manager] = await Promise.all([
    loadOverview(token),
    api("/api/desktop/power-boost").catch(() => ({available:false})),
  ]);
  if (!viewActive(token, "powerBoost")) return;
  const extensions = (ov.mcps || []).flatMap(mcp =>
    (mcp.extensions || []).map(ext => ({
      ...ext, target:mcp.name || mcp.id,
    })));
  const running = extensions.filter(ext => ext.running);
  const liveTools = running.reduce(
    (sum, ext) => sum + Number(ext.tools || 0), 0);
  const managerAction = manager.available
    ? "<button class='p' onclick='openPowerBoost(this)'>" +
      ico("play") + " Power-Boost Yöneticisini Aç</button>"
    : "<div class='error-box'>Power-Boost yöneticisi bu build içinde bulunamadı.</div>";
  const rows = extensions.length
    ? "<div class='attention-list'>" + extensions.map(ext =>
      "<div class='attention-item'><span class='section-icon'>" +
      ico(ext.running ? "check" : "info") + "</span><div><b>" +
      esc(ext.name || ext.id) + "</b><span>" + esc(ext.target) + " · " +
      Number(ext.tools || 0) + " tool · " +
      (ext.running ? "çalışıyor" : "durdu") +
      "</span></div></div>").join("") + "</div>"
    : "<div class='muted'>Henüz Power-Boost kurulmamış. " +
      "Yöneticiyi açıp kurulu bir MCP seçin.</div>";
  m.innerHTML = pageHead(
    "spark", "Power-Boost Merkezi",
    "Kurulu MCP'lere doğrulanmış ek araç paketleri kurun ve canlı katalog durumunu izleyin."
  ) +
  "<div class='cards'>" +
    "<div class='stat " + (extensions.length ? "v-ok" : "") +
      "'><div class='stat-ic'>" + ico("spark") +
      "</div><div class='stat-body'><b>" + extensions.length +
      "</b><span>Kurulu Boost</span><div class='muted'>" +
      running.length + " çalışıyor</div></div></div>" +
    "<div class='stat " + (liveTools ? "v-ok" : "v-warn") +
      "'><div class='stat-ic'>" + ico("layers") +
      "</div><div class='stat-body'><b>" + liveTools +
      "</b><span>Canlı Boost Tool</span>" +
      "<div class='muted'>AI kataloğunda öncelikli</div></div></div>" +
  "</div>" +
  "<div class='card accent-card'>" +
    sectionTitle("spark", "Power-Boost Yöneticisi",
      "Boost ekleme, güncelleme, kaldırma ve protokol sağlık denetimini ayrı yönetici penceresinde yapın.") +
    managerAction + "</div>" +
  "<div class='card'>" +
    sectionTitle("layers", "Kurulu Power-Boost'lar",
      "Yalnız çalışan uzantıların araçları gateway tarafından AI'ya ilan edilir.") +
    rows + "</div>";
}

async function openPowerBoost(button) {
  return once("open-power-boost", button, async () => {
    const result = await post("/api/desktop/power-boost", {});
    if (!result.ok)
      throw new Error(result.error || "Power-Boost açılamadı");
    toast("Power-Boost yöneticisi açıldı.");
  });
}

function setInstFilter(key, value) {
  instFilter[key] = value;
  render(true);   // chip aktiflikleri tazelensin; scroll konumu korunsun
}
function fmtDate(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString(locale()) + " " +
         d.toLocaleTimeString(locale(), {hour: "2-digit", minute: "2-digit"});
}
function renderInstalledList() {
  const box = $("inst_list");
  if (!box) return;
  const q = (instFilter.q || "").toLowerCase();
  const list = (window._mcps || []).filter(x =>
    (instFilter.status === "all" ||
     (instFilter.status === "run") === !!x.running) &&
    (!instFilter.type || x.install_type === instFilter.type) &&
    (!q || (x.name + " " + (x.description || "") + " " + x.id)
        .toLowerCase().includes(q)));
  if (!list.length) {
    box.innerHTML = `<div class="card empty">Filtreye uyan MCP yok</div>`;
    return;
  }
  box.innerHTML = list.map(x => {
    const upd = (window._updates || {})[x.id];
    const id = js(x.id);
    return `<div class="card mcpcard accent-card">
    <div class="mcptile">
      <span>${ico(TYPE_ICON[x.install_type] || "cube")}</span>
      <i class="dot ${x.running ? "on" : "off"}"></i>
    </div>
    <div style="flex:1;min-width:0">
      <div class="row2">
        <b>${esc(x.name)}</b>
        ${pill(x.running ? "çalışıyor" : "durdu", x.running ? "run" : "stop")}
        ${pill(x.install_type, "unknown")}
        ${pill("v" + (x.version || "?"), "unknown")}
        ${(() => {
          const extTools = (x.extensions||[]).reduce((s,e)=>s+(e.tools||0),0);
          return extTools
            ? pill(x.tools + " tool (" + (x.tools-extTools) + "+" + extTools + ")", "unknown")
            : pill(x.tools + " tool", "unknown");
        })()}
        ${(x.extensions || []).length
          ? pill(x.extensions.length + " Power-Boost", "verified") : ""}
        ${(() => {
          const h = x.health || {};
          if (!h.status || h.status === "ready") return "";
          const L = {partial:"kısmi çalışıyor", needs_config:"yapılandırma gerekli",
                     needs_runtime:"runtime gerekli", failed:"başarısız"};
          return `<span class="pill" style="color:var(--warn);border-color:var(--warn)">${esc(L[h.status] || h.status)}</span>`;
        })()}
        ${x.needs_reinstall ? `<span class="pill"
          style="color:var(--warn);border-color:var(--warn)">yeniden kurulum
          gerekli</span>` : ""}
        ${upd && upd.update_available ? `<span class="pill"
          style="color:var(--warn);border-color:var(--warn)">güncelleme:
          v${esc(upd.latest)}</span>` : ""}
      </div>
      ${x.needs_reinstall ? `<div style="color:var(--warn);font-size:12px;
        margin-top:4px">⚠ ${esc(x.needs_reinstall_reason
          || "Paket ortamı yeni veri dizininde yeniden kurulmalı.")}
        <button class="sm p" style="margin-left:6px"
          onclick="repairMcp(${id},${js(x.name)},this)">Onar</button></div>` : ""}
      ${x.description ? `<div class="muted" style="margin-top:3px">
        ${esc(x.description)}</div>` : ""}
      <div class="mcp-meta muted">
        <span>Yüklendi: ${fmtDate(x.created)}</span>
        <span>Son güncelleme: ${fmtDate(x.updated)}</span></div>
      ${(() => {
        const rr = x.resolved_runtime || {};
        const parts = [];
        if (rr.python && rr.python.version) parts.push("Python " + rr.python.version);
        if (rr.node && rr.node.version) parts.push("Node " + rr.node.version);
        return parts.length
          ? `<div class="muted" style="font-size:12px">⚙ ${esc(parts.join(" · "))}</div>` : "";
      })()}
      ${x.restarts ? `<div class="muted" style="font-size:12px">↻
        ${x.restarts} kez otomatik kurtarıldı</div>` : ""}
      ${x.last_error ? `<div style="color:var(--bad);font-size:12px;
        margin-top:3px">${esc(x.last_error)}</div>` : ""}
    </div>
    <div class="row2 mcpacts">
      ${x.running
        ? `<button class="icobtn stp" title="Durdur" aria-label="MCP'yi durdur"
             onclick="mcpAct(${id},'stop',this)">■<span class="sr-only">MCP'yi durdur</span></button>`
        : `<button class="icobtn play" title="Başlat" aria-label="MCP'yi başlat"
             onclick="mcpAct(${id},'start',this)">${ico("play")}<span class="sr-only">MCP'yi başlat</span></button>`}
      <button class="sm" onclick="toolTester(${id})">${ico("play")} Tool Testi</button>
      <button class="sm" onclick="mcpDetail(${id})">${ico("info")} Detay</button>
      <button class="sm" onclick="mcpAct(${id},'check-update',this)">${ico("refresh")} Güncelleme Denetle</button>
      ${upd && upd.update_available
        ? `<button class="sm p" onclick="mcpAct(${id},'update',this)">Güncelle</button>` : ""}
      <button class="sm" onclick="configEditor(${id})">${ico("settings")} Ayarlar</button>
      <button class="sm" onclick="backupMcp(${id},this)">${ico("archive")} Yedekle</button>
      <button class="sm purple-button" onclick="showLogs(${id})">${ico("file")} Loglar</button>
      <button class="sm danger-outline" onclick="removeMcp(${id},${js(x.name)},this)">Kaldır</button>
      <details class="kebab"><summary>⋮</summary><div>
        <button class="sm" onclick="mcpAct(${id},'restart',this)">${ico("refresh")} Yeniden Başlat</button>
        <button class="sm" onclick="diagnoseMcp(${id},this)">${ico("info")} Tanıla</button>
        <button class="sm" onclick="repairMcp(${id},${js(x.name)},this)">Onar</button>
        ${x.has_rollback ? `<button class="sm" onclick="rollbackMcp(${id},${js(x.name)},this)">${ico("refresh")} Önceki Sürüme Dön</button>` : ""}
      </div></details>
    </div>
    </div>`; }).join("");
}
async function toolTester(id) {
  let r;
  try { r = await api("/api/mcps/tools?id=" + encodeURIComponent(id)); }
  catch (e) { toast("Hata: " + e.message, true); return; }
  if (!r.running) {
    drawer(true, `<h1 style="font-size:17px">Tool Testi: ${esc(id)}</h1>
      <div class="muted">MCP çalışmıyor — test için önce başlatın.</div>
      <div style="margin-top:12px"><button onclick="drawer(false)">Kapat</button></div>`);
    return;
  }
  window._testTools = r.tools;
  drawer(true, `
  <h1 style="font-size:17px">Tool Testi: ${esc(id)}</h1>
  <div class="sub">Tool'u seç, JSON argümanları doldur, gateway üzerinden çağır.</div>
  <h3>Tool (${r.tools.length})</h3>
  <select id="tt_tool" style="width:100%" onchange="ttShowSchema()">
    ${r.tools.map((t, i) =>
      `<option value="${i}">${esc(t.name)}</option>`).join("")}
  </select>
  <div id="tt_desc" class="muted" style="font-size:12px;margin-top:5px"></div>
  <details style="margin-top:6px"><summary>Girdi şeması</summary>
    <pre id="tt_schema"></pre></details>
  <h3>Argümanlar (JSON)</h3>
  <textarea id="tt_args" rows="5" style="width:100%"
    class="mono">{}</textarea>
  <div style="margin-top:12px" class="row2">
    <button class="p" onclick="ttCall(${js(id)},this)">Çağır</button>
    <button id="tt_cancel" class="danger-outline" style="display:none"
      onclick="ttCancel()">İptal Et</button>
    <span id="tt_elapsed" class="muted mono"></span>
    <button onclick="drawer(false)">Kapat</button></div>
  <h3>Sonuç</h3>
  <pre id="tt_out">—</pre>`);
  ttShowSchema();
}
function ttShowSchema() {
  const t = (window._testTools || [])[Number($("tt_tool").value) || 0];
  if (!t) return;
  $("tt_desc").textContent = t.description || "";
  $("tt_schema").textContent = JSON.stringify(t.inputSchema, null, 2);
}
async function ttCall(id, button) {
 return once("tt-call", button, async () => {
  const t = (window._testTools || [])[Number($("tt_tool").value) || 0];
  if (!t) return;
  let args;
  try { args = JSON.parse($("tt_args").value || "{}"); }
  catch (e) { $("tt_out").textContent = "Argümanlar geçerli JSON değil: " + e.message; return; }
  // Performance plani F9: AbortController + gecen sure + iptal + esik uyarisi.
  // Not: iptal UI beklemesini sonlandirir; alt MCP'de yurutmeyi her zaman
  // durdurmayabilir (gateway baglanti kopusunu fark edince birakir).
  const controller = new AbortController();
  window._ttAbort = controller;
  const started = performance.now();
  const cancelBtn = $("tt_cancel");
  if (cancelBtn) cancelBtn.style.display = "";
  $("tt_out").textContent = "çağrılıyor…";
  const tick = () => {
    const el = $("tt_elapsed"); if (!el) return;
    const s = (performance.now() - started) / 1000;
    let warn = "";
    if (s >= 120) warn = " ⚠ 120 sn+";
    else if (s >= 60) warn = " ⚠ 60 sn+";
    else if (s >= 30) warn = " ⚠ 30 sn+";
    el.textContent = fmtDur(performance.now() - started) + warn;
  };
  tick();
  const timer = setInterval(tick, 500);
  try {
    const resp = await fetch("/mcp", {method: "POST",
      headers: {"Content-Type": "application/json"},
      signal: controller.signal,
      body: JSON.stringify({jsonrpc: "2.0", id: 1, method: "tools/call",
        params: {name: id + "__" + t.name, arguments: args}})});
    const body = await resp.json();
    $("tt_out").textContent = JSON.stringify(
      body.error || body.result, null, 2);
  } catch (e) {
    $("tt_out").textContent = (e.name === "AbortError")
      ? "Çağrı iptal edildi. MCP server cancellation desteklemiyorsa işlem arka planda kısa süre devam edebilir."
      : "Hata: " + e.message;
  } finally {
    clearInterval(timer);
    if (window._ttAbort === controller) window._ttAbort = null;
    if (cancelBtn) cancelBtn.style.display = "none";
    tick();
  }
 });
}
async function ttCancel() {
  // UI beklemesini bırak (AbortController) VE backend'de gateway task'ını
  // iptal et (tester her zaman id=1 kullanır). MCP server cancellation
  // desteklemiyorsa alt işlem kısa süre devam edebilir.
  try { if (window._ttAbort) window._ttAbort.abort(); } catch (e) {}
  try { await post("/api/toolcall/cancel", {id: "1"}); } catch (e) {}
}
function mcpDetail(id) {
  const x = (window._mcps || []).find(z => z.id === id);
  if (!x) return;
  const upd = (window._updates || {})[id];
  drawer(true, `
  <h1 style="font-size:17px">Detay: ${esc(x.name)}</h1>
  ${x.description ? `<div class="sub">${esc(x.description)}</div>` : ""}
  <div class="row2" style="margin-bottom:12px">
    <button class="sm p">Genel Bakış</button>
    <button class="sm" onclick="toolTester(${js(id)})">Araçlar</button>
    <button class="sm" onclick="configEditor(${js(id)})">Yapılandırma</button>
    <button class="sm" onclick="showLogs(${js(id)})">Loglar</button>
    <button class="sm" onclick="backupMcp(${js(id)},this)">Yedekler</button>
    <button class="sm" onclick="this.closest('#drawer').scrollTo(0, this.closest('#drawer').scrollHeight)">Gelişmiş</button>
  </div>
  <div class="kvline"><span>Durum</span><span>${pill(
    x.running ? "çalışıyor" : "durdu", x.running ? "run" : "stop")}</span></div>
  <div class="kvline"><span>Kaynak</span><span>${esc(x.source)}
    <span class="mono muted">${esc(x.source_id || "")}</span></span></div>
  <div class="kvline"><span>Kurulum tipi</span><span>${esc(x.install_type)}</span></div>
  <div class="kvline"><span>Sürüm</span><span class="mono">${esc(x.version)}
    ${upd && upd.update_available
      ? `<span style="color:var(--warn)">→ v${esc(upd.latest)} mevcut</span>` : ""}</span></div>
  <div class="kvline"><span>Tool sayısı</span><span>${(() => {
    const extTools = (x.extensions||[]).reduce((s,e)=>s+(e.tools||0),0);
    return extTools ? x.tools + " (" + (x.tools-extTools) + " temel + " + extTools + " boost)" : x.tools;
  })()}</span></div>
  ${(() => {
    const h = x.health || {}, p = x.probe || {}, caps = p.capabilities || {};
    const rr = x.resolved_runtime || {};
    const yn = v => v === true ? "var" : (v === false ? "yok" : esc(String(v)));
    const out = [];
    if (h.status)
      out.push(`<div class="kvline"><span>Sağlık</span><span>${esc(h.status)}</span></div>`);
    if (caps.tools !== undefined)
      out.push(`<div class="kvline"><span>Yetenekler</span><span>Tools: ${yn(caps.tools)} · Resources: ${yn(caps.resources)} · Prompts: ${yn(caps.prompts)}</span></div>`);
    if (rr.python && rr.python.version)
      out.push(`<div class="kvline"><span>Python (kullanılan)</span><span class="mono">${esc(rr.python.version)}${rr.python.reason ? ` <span class="muted">(${esc(rr.python.reason)})</span>` : ""}</span></div>`);
    if (rr.node && rr.node.version)
      out.push(`<div class="kvline"><span>Node (kullanılan)</span><span class="mono">${esc(rr.node.version)}</span></div>`);
    if ((h.recommended_actions || []).length)
      out.push(`<div class="kvline"><span>Öneriler</span><span>${esc(h.recommended_actions.join(", "))}</span></div>`);
    return out.join("");
  })()}
  <div class="kvline"><span>Yüklendi</span><span>${fmtDate(x.created)}</span></div>
  <div class="kvline"><span>Son güncelleme</span><span>${fmtDate(x.updated)}</span></div>
  <div class="kvline"><span>Otomatik kurtarma</span><span>${x.restarts || 0} kez</span></div>
  <div class="kvline"><span>Initialize zaman aşımı</span>
    <span>${x.initialize_timeout} sn</span></div>
  <div class="kvline"><span>Power-Boost</span><span>
    ${(x.extensions || []).length || 0}</span></div>
  ${(x.extensions || []).length ? `<h3>Power-Boost uzantilari</h3>
    ${(x.extensions || []).map(ext => `<div class="kvline">
      <span>${esc(ext.name)}</span><span>
        ${pill(ext.running ? "calisiyor" : "durdu",
          ext.running ? "run" : "stop")}
        ${pill((ext.tools || 0) + " tool", "unknown")}
        ${ext.version ? pill("v" + ext.version, "unknown") : ""}
      </span></div>`).join("")}` : ""}
  ${Object.keys(x.extension_errors || {}).length
    ? `<h3>Power-Boost hatalari</h3><pre style="color:var(--bad)">${esc(
        Object.entries(x.extension_errors).map(
          ([key, value]) => key + ": " + value).join("\n")
      )}</pre>` : ""}
  <h3>Kurulum dizini</h3>
  <div class="mono muted" style="word-break:break-all">${esc(x.dir)}</div>
  ${(x.args || []).length ? `<h3>Komut argümanları</h3>
    <pre>${esc(x.args.join(" "))}</pre>` : ""}
  ${Object.keys(x.env || {}).length ? `<h3>Ortam değişkenleri</h3>
    <pre>${esc(Object.keys(x.env).join("\n"))}</pre>` : ""}
  ${x.last_error ? `<h3>Son hata</h3>
    <pre style="color:var(--bad)">${esc(x.last_error)}</pre>` : ""}
  <div style="margin-top:12px"><button onclick="drawer(false)">Kapat</button></div>`);
}
async function backupMcp(id, button) {
 return once("backup-" + id, button, async () => {
  try {
    const r = await post("/api/mcps/backup", {id});
    toast("Yedek alındı: " + r.archive);
  } catch (e) { toast("Hata: " + e.message, true); }
 });
}
async function showLogs(id) {
  const r = await api(`/api/mcps/logs?id=${encodeURIComponent(id)}`);
  drawer(true, `
  <h1 style="font-size:17px">Loglar: ${esc(id)}</h1>
  <div class="sub">Son 150 satır. MCP başlamıyorsa nedeni genelde buradadır.</div>
  <h3>Çalışma logu (runtime.log)</h3>
  <pre>${esc(r.logs.runtime || "(boş — süreç henüz hata yazmadı)")}</pre>
  <h3>Kurulum logu (install.log)</h3>
  <pre>${esc(r.logs.install || "(boş)")}</pre>
  <div style="margin-top:12px" class="row2">
    <button class="sm" onclick="showLogs(${js(id)})">↻ Yenile</button>
    <button onclick="drawer(false)">Kapat</button></div>`);
}
async function bulkAct(action, button) {
 return once(`bulk:${action}`, button, async () => {
  try {
    const r = await withBusy(
      action === "start-all" ? "Tüm MCP'ler başlatılıyor…"
                             : "Tüm MCP'ler durduruluyor…",
      "MCP'ler sırayla işleniyor; sayıya göre süre değişir.",
      () => post("/api/mcps/bulk", {action}));
    const bad = Object.entries(r.results).filter(([,v]) => v.startsWith("hata"));
    toast(bad.length ? `Tamamlandı; sorunlu: ${bad.map(([k])=>k).join(", ")}`
                     : "Tamamlandı", bad.length > 0);
  } catch (e) { toast("Hata: " + e.message, true); }
  if (page === "installed") render(true);
 });
}
async function checkAllUpdates(button) {
 return once("check-all-updates", button, async () => {
  let found = 0;
  let failed = [];
  await withBusy("Güncellemeler denetleniyor…",
    "Tüm MCP'ler için kaynak ve paket deposu paralel sorgulanıyor.", async () => {
    const rs = await Promise.all((window._mcps || []).map(x =>
      post("/api/mcps/action", {id: x.id, action: "check-update"})
        .then(result => ({id:x.id, result}))
        .catch(error => ({id:x.id, error}))));
    found = rs.filter(x => x.result && x.result.update_available).length;
    failed = rs.filter(x => x.error);
  });
  if (failed.length) {
    toast(`Denetlenemeyen MCP: ${failed.map(x => x.id).join(", ")}`, true);
  } else {
    toast(found ? `${found} MCP için güncelleme var` : "Hepsi güncel");
  }
  if (page === "installed") render(true);
 });
}
async function removeMcp(id, name, button) {
  if (!await uiConfirm(t("{name} kaldırılsın mı?", {name}))) return;
  await mcpAct(id, "remove", button);
}
async function repairMcp(id, name, button) {
  if (!await uiConfirm(t("{name} onarılsın mı?\n\nPaket aynı sürümle temiz şekilde yeniden kurulur; yapılandırmanız korunur, sorun olursa otomatik geri alınır.", {name}))) return;
  await mcpAct(id, "repair", button);
}
async function diagnoseMcp(id, button) {
  // onarim oncesi teshis — hata tipi + onerilen strateji.
  const r = await withBusy(t("Tanılanıyor…"),
    t("Son loglar ve durum inceleniyor."),
    () => api("/api/mcps/diagnose?id=" + encodeURIComponent(id)));
  const strat = r.strategy ? " (" + esc(r.strategy) + ")" : "";
  toast((r.message || t("Teşhis yapılamadı")) + strat,
        r.category && r.category !== "unknown");
}
async function rollbackMcp(id, name, button) {
  if (!await uiConfirm(t("{name} önceki çalışan sürüme döndürülsün mü?\n\nSon güncellemeden önceki paket ve yapılandırma geri yüklenir.", {name}))) return;
  return once(`mcp:${id}:rollback`, button, async () => {
    const r = await withBusy(`${id}: ` + t("Geri alınıyor…"),
      t("Önceki çalışan sürüm geri yükleniyor."),
      () => post("/api/mcps/rollback", {id}, 300000));
    toast(r.ok ? t("Geri alındı") + (r.version ? ` (v${r.version})` : "")
               : t("Geri alma hatası"), !r.ok);
    if (page === "installed" || page === "home") render(true);
  });
}
const MCP_BUSY = {
  start: ["Başlatılıyor…", "MCP süreci açılıyor ve tool'lar keşfediliyor."],
  stop: ["Durduruluyor…", "Süreç ağacı güvenle sonlandırılıyor."],
  restart: ["Yeniden başlatılıyor…", "Süreç kapatılıp yeniden açılıyor."],
  remove: ["Kaldırılıyor…", "Süreç durduruluyor ve dosyalar siliniyor."],
  update: ["Güncelleniyor…", "Yedek alınıyor, yeni sürüm kuruluyor (sorunda otomatik geri alınır)."],
  repair: ["Onarılıyor…", "Paket aynı sürümle temiz şekilde yeniden kuruluyor (sorunda otomatik geri alınır)."],
  "check-update": ["Güncelleme denetleniyor…", "Kaynak ve paket deposu sorgulanıyor."],
};
async function mcpAct(id, action, button) {
  return once(`mcp:${id}:${action}`, button, async () => {
   try {
    const [bm, bn] = MCP_BUSY[action] || ["İşlem sürüyor…", ""];
    const r = await withBusy(`${id}: ${bm}`, bn,
      () => post("/api/mcps/action", {id, action}, 700000));
    if (action === "check-update")
      toast(r.update_available ? `Güncelleme var: v${r.latest}`
                               : (r.note || "Güncel"));
    else if (action === "update")
      toast(r.ok ? `Güncellendi: v${r.version}`
                 : "Güncelleme hatası: " + (r.error || "geri alma yapıldı"), !r.ok);
    else if (action === "repair")
      toast(r.ok ? `Onarıldı (v${r.version})`
                 : "Onarım hatası: " + (r.error || "geri alma yapıldı"), !r.ok);
    else toast("Tamam");
    if (page === "installed" || page === "home") render(true);
  } catch (e) { toast("Hata: " + e.message, true); }
  });
}
function configEditor(id) {
  const x = (window._mcps||[]).find(z => z.id === id);
  if (!x) return;
  const fields = x.config_fields || [];
  const envLines = Object.entries(x.env||{}).map(([k,v]) => `${k}=${v}`).join("\n");
  drawer(true, `
  <h1 style="font-size:17px">Yapılandır: ${esc(x.name)}</h1>
  <div class="sub">Değişiklik kaydedilince MCP yeniden başlatılır.</div>
  ${fields.length
    ? fieldForm(fields, x.field_values || {}, "cf") +
      `<div class="muted" style="font-size:12px">Uygulanan komut argümanları:
        <span class="mono">${esc((x.args||[]).join(" ")||"-")}</span></div>
      <details><summary>Gelişmiş: ham env düzenleme (alanların kapsamadığı değişkenler)</summary>
        <textarea id="cfg_env" rows="4" style="width:100%"
          placeholder="KEY=value (satır başına bir)">${esc(envLines)}</textarea>
        <div class="muted" style="font-size:12px">Aynı anahtarda yukarıdaki
          alan değeri kazanır. Boş değerli değişkenler MCP'ye aktarılmaz.</div>
      </details>`
    : `<h3>Argümanlar</h3>
       <input id="cfg_args" style="width:100%" value="${esc((x.args||[]).join(" "))}"
         placeholder="örn. --root C:/Calisma">
       <h3>Ortam değişkenleri (KEY=value, satır başına bir)</h3>
       <textarea id="cfg_env" rows="5" style="width:100%">${esc(envLines)}</textarea>`}
  <div style="margin-top:14px" class="row2">
    <button class="p" onclick="saveConfig(${js(id)}, ${fields.length},this)">Kaydet ve Yeniden Başlat</button>
    <button onclick="drawer(false)">Vazgeç</button></div>
  <div id="cfg_msg" class="muted" style="margin-top:10px"></div>`);
}
async function saveConfig(id, hasFields, button) {
 return once(`config:${id}`, button, async () => {
  const x = (window._mcps||[]).find(z => z.id === id);
  const body = {id};
  if (hasFields) {
    const fv = readFieldValues(x.config_fields, "cf");
    const verr = validateFields(x.config_fields, fv);
    if (verr) { $("cfg_msg").textContent = "⚠ " + verr; return; }
    body.field_values = fv;
    if ($("cfg_env")) {
      const env = {};
      $("cfg_env").value.split("\n").forEach(l => {
        const [k, ...v] = l.split("="); if (k.trim()) env[k.trim()] = v.join("=").trim(); });
      body.env = env;
    }
  } else {
    const env = {};
    $("cfg_env").value.split("\n").forEach(l => {
      const [k, ...v] = l.split("="); if (k.trim()) env[k.trim()] = v.join("=").trim(); });
    body.env = env;
    body.args = splitCommand($("cfg_args").value);
  }
  $("cfg_msg").textContent = "Kaydediliyor…";
  try {
    await withBusy(`${id}: yapılandırma uygulanıyor…`,
      "Ayarlar kaydediliyor; MCP çalışıyorsa yeniden başlatılıyor.",
      () => post("/api/mcps/config", body));
    $("cfg_msg").textContent = "✓ Kaydedildi, MCP yeniden başlatıldı.";
    toast("Yapılandırma uygulandı");
    if (page === "installed") render(true);
  } catch (e) { $("cfg_msg").textContent = "Hata: " + e.message; }
 });
}

/* ---------- Tool Çağrıları ---------- */
async function renderCalls(m, token) {
  toolInventoryOpen = false;
  toolCallRows = [];
  toolCallHasMore = false;
  m.innerHTML = `${pageHead("chart","Tool Çağrıları",
    "AI uygulamalarından gelen MCP tool çağrılarını, sonuçlarını ve çalışma sürelerini izleyin.")}
  <div class="cards call-stats">
    <div class="stat"><div class="stat-ic">${ico("terminal")}</div><div class="stat-body">
      <b id="tc_total">—</b><span>Gösterilen Çağrı</span><div class="muted">son 50 kayıt</div></div></div>
    <div class="stat v-ok"><div class="stat-ic">${ico("check")}</div><div class="stat-body">
      <b id="tc_success">—</b><span>Tamamlanan</span><div class="muted">başarılı çağrı</div></div></div>
    <div class="stat v-warn"><div class="stat-ic">${ico("info")}</div><div class="stat-body">
      <b id="tc_errors">—</b><span>İncelenecek</span><div class="muted">dikkat gerekenler</div></div></div>
    <div class="stat v-info"><div class="stat-ic">${ico("clock")}</div><div class="stat-body">
      <b id="tc_avg">—</b><span>Ortalama Süre</span><div class="muted">filtrelenen çağrılar</div></div></div>
    <div class="stat v-info"><div class="stat-ic">${ico("spark")}</div><div class="stat-body">
      <b id="tc_ai_count">—</b><span>AI Uygulaması</span><div class="muted">farklı istemci</div></div></div>
  </div>
  <div class="card toolbar-card call-toolbar"><div class="row2">
    <div class="filters">
    <input id="tc_q" placeholder="Tool, girdi veya çıktı içinde ara…"
      onkeydown="if(event.key==='Enter')loadCalls()">
    <select id="tc_client" onchange="loadCalls()">
      <option value="">AI: tümü</option>
    </select>
    <select id="tc_status" onchange="loadCalls()">
      <option value="">Durum: tümü</option>
      <option value="Basarili">Başarılı</option><option value="Hata">Hata</option>
      <option value="Çalışıyor">Çalışıyor</option>
    </select>
    <button onclick="loadCalls()">${ico("filter")} Filtrele</button></div>
    <a href="/api/toolcalls/export?fmt=csv"><button>${ico("download")} CSV İndir</button></a>
    <a href="/api/toolcalls/export?fmt=json"><button>${ico("download")} JSON İndir</button></a>
  </div></div>
  <div class="card"><div class="row2" style="justify-content:space-between;margin-bottom:14px">
    ${sectionTitle("clock","Çağrı Geçmişi","Filtre tüm kayıtlarda çalışır; ilk ekranda son 50 çağrı gösterilir.")}
    <span id="tc_result_count" class="muted"></span></div>
    <div id="tc_table"></div></div>
  <div class="card"><div class="row2" style="justify-content:space-between;margin-bottom:14px">
    ${sectionTitle("pulse","Uygulama Etkinliği","Tool çağrıları, MCP olayları, kurulum/güncelleme, gateway ve AI app olayları.")}
    <select id="activity_filter" onchange="drawActivity()">
      <option value="all">Tümü</option>
      <option value="tool">Tool Çağrıları</option>
      <option value="mcp">MCP Olayları</option>
      <option value="install">Kurulum Olayları</option>
      <option value="gateway">Gateway Olayları</option>
      <option value="ai">AI Uygulama Olayları</option>
      <option value="errors">Hatalar</option>
    </select></div>
    <div id="activity_list"></div></div>
  <div class="card">
    <button class="accordion-head" onclick="toggleToolInventory()">
      <span>${ico("layers")} Tool Envanteri</span>
      <span id="ti_count" class="muted">kapalı</span>
    </button>
    <div id="tool_inventory_wrap" style="display:none;margin-top:14px">
      <div class="muted" style="margin-bottom:12px">Keşfedilen tool metadata'sı ve kullanım özeti.</div>
      <div class="row2" style="margin-bottom:12px">
        <input id="ti_q" placeholder="MCP veya tool ara…" oninput="drawToolInventory()">
        <select id="ti_used" onchange="drawToolInventory()">
          <option value="">Tüm tool'lar</option>
          <option value="used">Kullanılanlar</option>
          <option value="never">Hiç kullanılmayanlar</option>
        </select>
        <select id="ti_status" onchange="drawToolInventory()">
          <option value="">Son durum</option>
          <option value="Basarili">Başarılı</option>
          <option value="Hata">Hata</option>
        </select>
      </div>
      <div id="tool_inventory"></div>
    </div>
  </div>`;
  loadCalls(token);
  loadActivity(token);
  closeCallsStream();
  callsStream = new EventSource("/api/toolcalls/stream");
  callsStream.onmessage = event => {
    if (page !== "calls") { closeCallsStream(); return; }
    // SSE zaten render icin gereken tam ozet satirini tasiyor. Eski akista
    // her start/finish olayi yeniden /api/toolcalls + /api/overview +
    // /api/tools cagiriyor ve SQLite sorgusu/tam tablo transferi yapiyordu.
    // Satiri yerelde uzlastir; yalniz paint'i burst icin 50 ms birlestir.
    try {
      applyLiveToolCall(JSON.parse(event.data));
      if (!callsMainTimer) callsMainTimer = setTimeout(() => {
        callsMainTimer = null;
        if (page === "calls") drawToolCalls();
      }, 50);
    } catch (_) {
      // Bozuk/eksik bir olayda kendini iyilestiren seyrek fallback.
      if (!callsMainTimer) callsMainTimer = setTimeout(() => {
        callsMainTimer = null;
        if (page === "calls") loadCalls(renderSeq, false, true);
      }, 500);
    }
  };
}
let toolInventoryRows = [];
let activityEvents = [];
async function loadActivity(token=renderSeq) {
  try {
    const r = await api("/api/overview");
    if (!viewActive(token, "calls")) return;
    activityEvents = r.events || [];
    drawActivity();
  } catch (e) {
    if ($("activity_list")) $("activity_list").innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
  }
}
function activityKind(topic) {
  topic = String(topic || "");
  if (topic.startsWith("tool.")) return "tool";
  if (topic.startsWith("mcp.")) return topic.includes("install") || topic.includes("update") ? "install" : "mcp";
  if (topic.startsWith("gateway.") || topic.startsWith("tunnel.")) return "gateway";
  if (topic.startsWith("aiconfig.")) return "ai";
  return "mcp";
}
function drawActivity() {
  if (!$("activity_list")) return;
  const f = $("activity_filter") ? $("activity_filter").value : "all";
  const rows = activityEvents.filter(e => {
    if (f === "all") return true;
    if (f === "errors") return /fail|error|crash|denied|hata/i.test(e.topic || "") ||
      JSON.stringify(e.payload || {}).toLowerCase().includes("error");
    return activityKind(e.topic) === f;
  }).map(eventView).filter(Boolean);
  $("activity_list").innerHTML = rows.length ? rows.join("") :
    `<div class="muted">Bu filtrede etkinlik yok.</div>`;
}
function toggleToolInventory() {
  toolInventoryOpen = !toolInventoryOpen;
  if ($("tool_inventory_wrap"))
    $("tool_inventory_wrap").style.display = toolInventoryOpen ? "block" : "none";
  if ($("ti_count")) $("ti_count").textContent = toolInventoryOpen
    ? (toolInventoryRows.length ? `${toolInventoryRows.length} tool` : "yükleniyor…")
    : "kapalı";
  if (toolInventoryOpen && !toolInventoryRows.length) loadToolInventory(renderSeq);
}
function callHistoryScrolled(el) {
  if (toolCallHasMore && !toolCallLoading &&
      el.scrollTop + el.clientHeight >= el.scrollHeight - 80)
    loadCalls(renderSeq, true);
}
async function loadToolInventory(token=renderSeq) {
  try {
    const [r, rt] = await Promise.all([
      api("/api/tools"),
      api("/api/tools/routes").catch(() => ({routes: []}))]);
    if (!viewActive(token, "calls")) return;
    toolInventoryRows = r.tools || [];
    window._toolRoutes = {};
    window._toolCollisions = [];
    for (const row of (rt.routes || [])) {
      if (row.collision) { window._toolCollisions.push(row); continue; }
      window._toolRoutes[row.mcp + " " + row.actual_tool] = row;
    }
    drawToolInventory();
  } catch (e) {
    if ($("tool_inventory")) $("tool_inventory").innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
  }
}
function drawToolInventory() {
  if (!$("tool_inventory")) return;
  const q = ($("ti_q") ? $("ti_q").value : "").toLowerCase();
  const used = $("ti_used") ? $("ti_used").value : "";
  const status = $("ti_status") ? $("ti_status").value : "";
  let rows = toolInventoryRows.filter(t => {
    const hay = `${t.mcp} ${t.name} ${t.description}`.toLowerCase();
    if (q && !hay.includes(q)) return false;
    if (used === "used" && !t.call_count) return false;
    if (used === "never" && t.call_count) return false;
    if (status && t.last_status !== status) return false;
    return true;
  });
  rows.sort((a,b) => String(a.mcp).localeCompare(String(b.mcp)) ||
    String(a.name).localeCompare(String(b.name)));
  if ($("ti_count")) $("ti_count").textContent = `${rows.length} tool`;
  const rmap = window._toolRoutes || {};
  const coll = window._toolCollisions || [];
  const routeCell = t => {
    const r = rmap[t.mcp + " " + t.name];
    if (!r) return "—";
    return r.route === "extension"
      ? "Power-Boost" + (r.extension ? ": " + esc(r.extension) : "")
      : "temel";
  };
  const collBanner = coll.length
    ? `<div class="muted" style="color:var(--warn);margin-bottom:8px">⚠ ${coll.length} tool adı çakışması — atlanan uzantı aracı var</div>`
    : "";
  $("tool_inventory").innerHTML = rows.length ? collBanner + `<div class="table-wrap"><table>
    <tr><th>MCP</th><th>Tool</th><th>Yönlendirme</th><th>Açıklama</th><th>Son AI</th>
        <th>Son Kullanım</th><th>Çağrı Sayısı</th><th>Ortalama</th><th>Son durum</th></tr>
    ${rows.map(t => `<tr>
      <td class="mono">${esc(t.mcp)}</td>
      <td class="mono">${esc(t.name)}</td>
      <td>${routeCell(t)}</td>
      <td class="muted">${esc(t.description || "—")}</td>
      <td>${esc(t.last_client || "—")}</td>
      <td>${t.last_used ? fmtDate(t.last_used) : "—"}</td>
      <td>${t.call_count || 0}</td>
      <td>${t.call_count ? fmtDur(t.avg_duration_ms) : "—"}</td>
      <td>${t.last_status ? statusIconPill(t.last_status) : "—"}</td>
    </tr>`).join("")}
  </table></div>` : `<div class="empty">${ico("layers")}
    <div style="margin-top:10px">Çalışan MCP'lerden keşfedilmiş tool yok.</div></div>`;
  translateTree($("tool_inventory"));
}

function toolCallMatchesFilters(call) {
  const q = ($("tc_q") ? $("tc_q").value : "").trim().toLowerCase();
  const status = $("tc_status") ? $("tc_status").value : "";
  const client = $("tc_client") ? $("tc_client").value : "";
  if (status && call.status !== status) return false;
  if (client && call.client !== client) return false;
  if (!q) return true;
  return `${call.tool || ""} ${call.input_summary || ""} ${
    call.output_summary || ""}`.toLowerCase().includes(q);
}

function applyLiveToolCall(call) {
  if (!call || call.id === undefined) return;
  // Finish olayi DB id'siyle gelir; live_id ayni cagrinin gecici start
  // satirini kaldirir. Boylece iki ayri cagri gibi gorunmez.
  if (call.live_id)
    toolCallRows = toolCallRows.filter(row => String(row.id) !== String(call.live_id));
  toolCallRows = toolCallRows.filter(row => String(row.id) !== String(call.id));
  if (toolCallMatchesFilters(call)) {
    const keep = Math.max(TOOL_CALL_PAGE_SIZE, toolCallRows.length || 0);
    toolCallRows.unshift(call);
    if (toolCallRows.length > keep) {
      toolCallRows.length = keep;
      toolCallHasMore = true;
    }
  }

  // Yeni AI istemcisi filtre secenegine ag istegi olmadan eklenir.
  const select = $("tc_client");
  if (select && call.client && !Array.from(select.options).some(
      option => option.value === call.client)) {
    const option = document.createElement("option");
    option.value = call.client;
    option.textContent = call.client;
    select.appendChild(option);
  }

  activityEvents.unshift({topic:"tool.called", ts:call.ts || Date.now()/1000,
                           payload:call});
  activityEvents = activityEvents.slice(0, 30);
  drawActivity();

  // Envanter aciksa sonuclanmis cagrinin ozetini yerelde guncelle. Pahali
  // tum-gecmis window sorgusu her SSE olayinda tekrar kosmaz.
  if (toolInventoryOpen && call.status !== "Çalışıyor") {
    const row = toolInventoryRows.find(t => t.mcp === call.mcp && t.name === call.tool);
    if (row) {
      const oldCount = Number(row.call_count || 0);
      const duration = Number(call.duration_ms || 0);
      row.avg_duration_ms = oldCount
        ? ((Number(row.avg_duration_ms || 0) * oldCount) + duration) / (oldCount + 1)
        : duration;
      row.call_count = oldCount + 1;
      row.last_used = call.ts;
      row.last_client = call.client;
      row.last_status = call.status;
      drawToolInventory();
    }
  }
}

function drawToolCalls() {
  if (!$("tc_table")) return;
  const oldScroll = $("tc_table").querySelector(".call-history-scroll");
  const oldScrollTop = oldScroll ? oldScroll.scrollTop : 0;
  const success = toolCallRows.filter(c => c.status === "Basarili").length;
  const errors = toolCallRows.filter(c => c.status === "Hata").length;
  const aiCount = new Set(toolCallRows.map(c => c.client || "bilinmeyen")).size;
  const done = toolCallRows.filter(c => c.status !== "Çalışıyor");
  const average = done.length
    ? done.reduce((sum,c) => sum + Number(c.duration_ms || 0), 0) / done.length : 0;
  $("tc_total").textContent = toolCallRows.length;
  $("tc_success").textContent = success;
  $("tc_errors").textContent = errors;
  $("tc_avg").textContent = done.length ? fmtDur(average) : "—";
  $("tc_ai_count").textContent = toolCallRows.length ? aiCount : "—";
  $("tc_result_count").textContent = toolCallHasMore
    ? `${toolCallRows.length} kayıt gösteriliyor · daha eski kayıt var`
    : `${toolCallRows.length} kayıt gösteriliyor`;
  $("tc_table").innerHTML = toolCallRows.length ? `<div class="call-history-scroll" onscroll="callHistoryScrolled(this)"><div class="table-wrap call-table"><table>
    <tr><th>Zaman</th><th>AI Uygulaması</th><th>MCP</th><th>Tool</th>
        <th>İşlem</th><th>Girdi Özeti</th><th>Çıktı Özeti</th>
        <th>Durum</th><th>Süre</th></tr>
    ${toolCallRows.map(c => {
      const click = Number.isSafeInteger(Number(c.id)) && !String(c.id).startsWith("live-")
        ? ` onclick="callDetail(${Number(c.id)})"` : "";
      return `<tr class="row"${click}>
      <td><span style="white-space:nowrap">${fmtDate(c.ts)}</span></td>
      <td><span class="call-client"><span class="call-client-mark">${esc(
        String(c.client||"AI").slice(0,2).toUpperCase())}</span>${esc(c.client)}</span></td>
      <td>${esc(c.mcp)}</td>
      <td class="mono">${esc(c.tool)}</td>
      <td class="muted"><span class="call-summary" title="${esc(c.operation||"")}">${esc(
        c.operation || "—")}</span></td>
      <td class="muted mono"><span class="call-summary" title="${esc(c.input_summary||"")}">${esc(
        String(c.input_summary||"—").slice(0,80))}</span></td>
      <td class="muted mono"><span class="call-summary" title="${esc(c.output_summary||"")}">${esc(
        String(c.output_summary||"—").slice(0,80))}</span></td>
      <td>${statusIconPill(c.status)}</td>
      <td>${c.status==="Çalışıyor" ? `<span class="muted">…</span>` : fmtDur(c.duration_ms)}</td></tr>`;
    }).join("")}
  </table></div></div>
  ${toolCallHasMore ? `<div class="call-history-actions"><button onclick="loadCalls(renderSeq,true)">${ico("clock")} Daha Eski Çağrıları Yükle</button></div>` : ""}` : `<div class="empty">${ico("chart")}
    <div style="margin-top:10px">Filtreye uyan tool çağrısı yok.</div>
    <button onclick="go('clients')">AI Uygulamalarını Aç</button></div>`;
  const nextScroll = $("tc_table").querySelector(".call-history-scroll");
  if (nextScroll && oldScrollTop) nextScroll.scrollTop = oldScrollTop;
}

async function loadCalls(token=renderSeq, append=false, liveRefresh=false) {
  if (toolCallLoading) return;
  toolCallLoading = true;
  const q = encodeURIComponent($("tc_q") ? $("tc_q").value : "");
  const st = $("tc_status") ? $("tc_status").value : "";
  const client = $("tc_client") ? $("tc_client").value : "";
  const offset = append ? toolCallRows.length : 0;
  // append: +50 daha. liveRefresh (SSE): mevcut pencereyi (yuklenmis sayi)
  // KORU — yeni cagri akinca kullanicinin "Daha fazla" ile actigi liste 50'ye
  // dusmesin. Filtre/ilk yuklemede 50'ye doner.
  const limit = (append || !liveRefresh)
    ? TOOL_CALL_PAGE_SIZE
    : Math.max(TOOL_CALL_PAGE_SIZE, toolCallRows.length);
  try {
  const r = await api(`/api/toolcalls?q=${q}&status=${encodeURIComponent(st)}&client=${encodeURIComponent(client)}&limit=${limit}&offset=${offset}&include_clients=${append || liveRefresh ? 0 : 1}`);
  if (!viewActive(token, "calls") || !$("tc_table")) return;
  if ($("tc_client") && r.clients) {
    const current = $("tc_client").value;
    const clients = r.clients || [];
    $("tc_client").innerHTML = `<option value="">AI: tümü</option>` +
      clients.map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join("");
    $("tc_client").value = clients.includes(current) ? current : "";
  }
  const nextCalls = r.calls || [];
  toolCallRows = append ? toolCallRows.concat(nextCalls) : nextCalls;
  toolCallHasMore = nextCalls.length === limit;
  drawToolCalls();
  } catch (e) {
    if ($("tc_table")) $("tc_table").innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
  } finally {
    toolCallLoading = false;
  }
}
async function callDetail(id) {
  const d = await api(`/api/toolcalls/detail?id=${id}`);
  drawer(true, `
  <h1 style="font-size:17px">Çağrı #${d.id}</h1>
  <div class="kvline"><span>Zaman</span><span>${new Date(d.ts*1000).toLocaleString(locale())}</span></div>
  <div class="kvline"><span>AI Uygulaması</span><span>${esc(d.client)}</span></div>
  <div class="kvline"><span>MCP</span><span>${esc(d.mcp)}</span></div>
  <div class="kvline"><span>Tool</span><span class="mono">${esc(d.tool)}</span></div>
  <div class="kvline"><span>İşlem</span><span>${esc(d.operation)||"-"}</span></div>
  <div class="kvline"><span>Durum</span><span>${statusPill(d.status)}</span></div>
  <div class="kvline"><span>Süre</span><span>${d.status==="Çalışıyor"?"…":fmtDur(d.duration_ms)}</span></div>
  ${d.error ? `<div class="kvline"><span>Hata</span>
     <span style="color:var(--bad)">${esc(d.error)}</span></div>` : ""}
  ${(d.coercion && d.coercion.changed) ? `<div class="kvline">
     <span>Düzeltilen argümanlar</span>
     <span class="mono">${esc((d.coercion.fields||[]).join(", "))}</span></div>` : ""}
  ${(() => {
     const blob = JSON.stringify(d.request_json) + JSON.stringify(d.response_json);
     const flags = [];
     if (blob.includes("_kisaltildi")) flags.push("Kırpıldı (büyük yanıt)");
     if (blob.includes("***redacted***")) flags.push("Gizli alanlar maskelendi");
     return flags.length ? `<div class="kvline"><span>Kayıt notu</span>
       <span>${esc(flags.join(" · "))}</span></div>` : "";
   })()}
  ${(() => {
     const p = d.perf_json || {};
     if (!p || !Object.keys(p).length) return "";
     const ms = v => (v == null ? "-" : fmtDur(v));
     const totalRpc = (p.total_tool_rpc_ms != null) ? p.total_tool_rpc_ms
                       : (p.tool_rpc_ms||0);
     const gw = (p.total_gateway_ms||0) - totalRpc
              - (p.cold_start_ms||0) - (p.queue_wait_ms||0);
     // yavaş çağrı rozetleri.
     const badges = [];
     if ((p.total_gateway_ms||0) > 3000) badges.push("slow");
     if (p.was_cold_start) badges.push("cold-start");
     if ((p.retry_count||0) > 0) badges.push("retry");
     if ((p.queue_wait_ms||0) > 100) badges.push("queue-wait");
     if ((p.result_size_bytes||0) > 250000) badges.push("large-response");
     const clientEnc = (p.client_response_encode_ms == null)
       ? `<span class="muted">ölçüm yok</span>` : ms(p.client_response_encode_ms);
     return `<h3>Performans Kırılımı</h3>
     ${badges.length?`<div style="margin-bottom:8px">${badges.map(b=>
        `<span class="pill warn" style="margin-right:4px">${esc(b)}</span>`).join("")}</div>`:""}
     <div class="kvline"><span>Toplam süre</span><span>${ms(p.total_gateway_ms)}</span></div>
     <div class="kvline"><span>Gateway overhead</span><span>${ms(Math.max(0,gw))}</span></div>
     <div class="kvline"><span>Cold-start var mı</span><span>${p.was_cold_start?"evet · "+ms(p.cold_start_ms):"hayır"}</span></div>
     ${(p.queue_wait_ms)?`<div class="kvline"><span>Kuyruk beklemesi</span><span>${ms(p.queue_wait_ms)}</span></div>`:""}
     <div class="kvline"><span>Tool RPC toplam</span><span>${ms(totalRpc)}</span></div>
     ${(p.first_tool_rpc_ms!=null)?`<div class="kvline"><span>İlk deneme</span><span>${ms(p.first_tool_rpc_ms)}</span></div>`:""}
     ${(p.retry_count)?`<div class="kvline"><span>Retry</span><span>${ms(p.retry_rpc_ms!=null?p.retry_rpc_ms:p.retry_ms)} · ${p.retry_count}x</span></div>`:""}
     <div class="kvline"><span>Client yanıt encode</span><span>${clientEnc}</span></div>
     <div class="kvline"><span>Monitoring encode</span><span>${ms(p.monitoring_encode_ms!=null?p.monitoring_encode_ms:p.response_encode_ms)}</span></div>
     ${(p.result_size_bytes!=null)?`<div class="kvline"><span>Yanıt boyutu</span><span>${p.result_size_bytes} B</span></div>`:""}
     <div class="kvline"><span>Transport</span><span class="mono">${esc(p.transport||"-")}</span></div>`;
   })()}
  <h3>Request JSON
    <button class="sm" onclick='copy(${JSON.stringify(JSON.stringify(d.request_json))})'>Kopyala</button></h3>
  <pre>${esc(JSON.stringify(d.request_json, null, 2))}</pre>
  <h3>Response JSON
    <button class="sm" onclick='copy(${JSON.stringify(JSON.stringify(d.response_json))})'>Kopyala</button></h3>
  <pre>${esc(JSON.stringify(d.response_json, null, 2))}</pre>
  <div style="margin-top:12px"><button onclick="drawer(false)">Kapat</button></div>`);
}

/* ---------- Gateway ---------- */
async function renderGateway(m, token) {
  await loadOverview(token);
  if (!viewActive(token, "gateway")) return;
  const g = ov.gateway;
  const catalog = ov.tool_catalog || {runtime_tools:ov.tools_total,
    advertised_tools:ov.tools_total, clients:[]};
  const catalogClients = catalog.clients || [];
  const staleCatalogs = catalogClients.filter(client => client.stale);
  const catalogSync = !catalogClients.length
    ? `<div class="muted">Henüz bağlı bir AI bu oturumda tool kataloğunu çekmedi.</div>`
    : `<div class="attention-list">${catalogClients.slice(0,5).map(client => `
      <div class="attention-item"><span class="section-icon">${ico(
        client.stale ? "info" : "check")}</span><div><b>${esc(client.client || "AI")}</b>
        <span>${client.count == null ? "Katalog bekleniyor" : `${client.count} canlı tool teslim edildi`}
        ${client.stale ? ` · eski revizyon, AI uygulamasında araçları yenileyin` : " · güncel"}</span></div></div>`).join("")}</div>`;
  m.innerHTML = `${pageHead("globe","Gateway",
    "Tüm MCP tool'ları tek URL üzerinden çalışır. Bağlantı ayarlarını yönetin ve durumu takip edin.")}
  <div class="cards">
    <div class="stat v-ok"><div class="stat-ic">${ico("pulse")}</div><div class="stat-body"><b>Aktif</b><span>Gateway</span><div class="muted">${fmtUptime(ov.gateway.uptime_s)} çalışma süresi</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("layers")}</div><div class="stat-body"><b>${ov.tools_total}</b><span>Canlı Tool Kataloğu</span><div class="muted">${catalog.advertised_tools} gateway aracı · limitli AI'lar için arama/dispatch dahil</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("chart")}</div><div class="stat-body"><b>${ov.calls_today}</b><span>Çağrı / 24 sa</span><div class="muted">gateway üzerinden</div></div></div>
  </div>
  ${menuStrip([
    ["link","Local First","Masaüstündeki AI uygulamaları için yerel gateway URL kullanılır."],
    ["shield","Güvenli Public","ChatGPT gibi uzak istemciler için anahtarlı public URL opsiyoneldir."],
    ["pulse","Test Et","Initialize ve tools/list kontrolleriyle bağlantıyı doğrulayın.","Test Et","gatewayTest(this)"]
  ])}
  <div class="card ${staleCatalogs.length ? "accent-card" : ""}">${sectionTitle(
    "pulse","AI Tool Katalog Senkronu",
    "Power-Boost sonrası gateway değişikliği bağlı istemcilere anında bildirir. ChatGPT yayınlanmış uygulamalarında ayrıca Actions > Refresh gerekebilir.")}
    ${catalogSync}</div>
  <div class="gateway-url-stack">
    <div class="card accent-card">${sectionTitle("link","Yerel MCP URL",
      "AI uygulamalarınızda bu adresi kullanarak MCP sunucularınıza bağlanın.")}
      <div class="urlbox hero-url"><code>${esc(g.url)}</code>
        <button class="p" onclick="copy(${js(g.url)})">${ico("copy")} Kopyala</button>
        <button onclick="gatewayTest(this)">${ico("pulse")} Bağlantıyı Test Et</button></div>
      <div id="gw_test" class="muted" style="margin-top:10px"></div></div>
    <div class="card accent-card">${sectionTitle("shield","Public URL (Opsiyonel)",
      "Kapalıyken yalnızca yerel ağdan erişilir; açıldığında internet erişimi sağlanır.")}
      <div id="tun_box">yükleniyor…</div></div>
  </div>
  <div class="card">${sectionTitle("settings","Gateway Yönetimi",
    "Bağlantıyı test edin, logları açın veya bağlantı ayarlarına geçin.")}
    <div class="row2">
      <button onclick="gatewayTest(this)">${ico("pulse")} Bağlantıyı Test Et</button>
      <button onclick="openLogsApp(this)">${ico("file")} Logları Aç</button>
      <button onclick="go('settings')">${ico("settings")} Port ve Tünel Ayarları</button>
      <button onclick="go('clients')">${ico("link")} AI Uygulamaları</button>
    </div>
  </div>
  <div class="card"><div class="gateway-grid"><div>
    ${sectionTitle("layers","Birleşik Tool Adlandırması",
      "Gateway çağrıyı ilgili MCP'ye yönlendirir ve tüm sonuçları kaydeder.")}
    <div class="muted">AI uygulaması tool'ları
      <code class="mono" style="color:var(--acc2)">mcpid__toolname</code>
      biçiminde görür.</div>
    <div class="urlbox" style="margin-top:16px"><code>ornek-mcp__tool-adi</code>
      <button onclick="copy('ornek-mcp__tool-adi')">${ico("copy")} Kopyala</button></div>
    <div class="feature-grid">
      <div class="feature-item"><span class="section-icon">${ico("shield")}</span>
        <div><b>Tek Nokta</b><span>Tüm MCP bağlantıları tek URL üzerinden yönetilir.</span></div></div>
      <div class="feature-item"><span class="section-icon">${ico("terminal")}</span>
        <div><b>Hızlı</b><span>Çağrı doğrudan doğru servise yönlendirilir.</span></div></div>
      <div class="feature-item"><span class="section-icon">${ico("chart")}</span>
        <div><b>İzlenebilir</b><span>Tool çağrıları ve süreleri kayıt altında tutulur.</span></div></div>
    </div></div>
    <div class="server-art" aria-hidden="true"><div class="server-stack">
      <div class="server-layer"></div><div class="server-layer"></div>
      <div class="server-layer"></div><div class="server-layer"></div></div>
      <div class="server-shield">✓</div></div>
  </div></div>`;
  await loadTunnel(token);
}
async function loadTunnel(token=renderSeq) {
  const box = $("tun_box");
  if (!box) return;
  let t;
  try { t = await api("/api/tunnel"); }
  catch (e) {
    if ($("tun_box")) $("tun_box").innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
    return;
  }
  if (!viewActive(token, "gateway") || !$("tun_box")) return;
  const sel = `<select id="tun_provider" onchange="tunnelAct('provider')"
      ${t.running ? "disabled" : ""}>
    ${t.providers.map(p => `<option value="${p.id}"
      ${p.id===t.provider?"selected":""}>${esc(p.name)}</option>`).join("")}
  </select>`;
  if (t.running) {
    box.innerHTML = `<div class="row2" style="margin-bottom:12px">${sel}
      <span class="pill run">Açık</span></div>
      <div class="urlbox hero-url"><code>${esc(t.public_url)}</code>
      <button onclick="copy(${js(t.public_url)})">${ico("copy")} Kopyala</button>
      <button class="danger-outline" onclick="tunnelAct('stop')">Tüneli Kapat</button></div>
      <div class="muted" style="margin-top:10px">URL'deki erişim anahtarı
      olmadan dışarıdan istek reddedilir. Kullanım bittiğinde tüneli kapatabilirsiniz.
      ${esc((t.limits||{}).note||"")}</div>`;
  } else if (!t.binary) {
    box.innerHTML = `<div class="row2" style="margin-bottom:12px">${sel}
      <span class="pill stop">Hazır değil</span></div>
      <div class="muted">İlk kullanım için ${esc(t.provider)} binary'si gerekir
      (uygulama dizinine iner — sisteme kurulmaz).</div>
      <div style="margin-top:12px"><button class="p" onclick="tunnelAct('download')">
      ${esc(t.provider)} İndir</button></div>`;
  } else {
    const tokenNote = t.provider === "ngrok" && t.needs_token
      ? `<div class="muted" style="color:var(--warn);margin-top:6px">
         ⚠ ngrok için authtoken gerekli — Runtime ve Ayarlar > Gelişmiş bölümüne girin.</div>` : "";
    box.innerHTML = `<div class="row2" style="justify-content:space-between">
      <div class="row2">${sel}<span class="pill stop">Kapalı</span></div>
      <button class="p" onclick="tunnelAct('start')">Public URL Oluştur</button></div>
      <div class="muted" style="margin-top:12px">Tek tıkla public URL oluşturun.
      ${esc((t.limits||{}).note||"")}</div>${tokenNote}
      `;
  }
}


async function gatewayTest(btn) {
 return once("gateway-test", btn, async () => {
  const r = await api("/api/gateway/test");
  const next = r.tool_count
    ? t("AI uygulamasını Local URL ile bağlayın.")
    : t("Tool göstermek için bir MCP kurun veya başlatın.");
  if ($("gw_test")) $("gw_test").innerHTML = `<div class="install-result">
    <b style="color:${r.ok ? "var(--ok)" : "var(--warn)"}">${r.ok ? "Bağlantı hazır" : "Dikkat gerekli"}</b>
    ${(r.checks || []).map(c => `<div class="kvline"><span>${esc(c.name)}</span>
      <span>${c.ok ? pill("Başarılı","run") : pill("Dikkat","Hata")} ${gatewayCheckDetail(c, r)}</span></div>`).join("")}
    <div class="muted" style="margin-top:8px">${t("Sonraki adım: ")}${next}</div>
  </div>`;
 });
}
function gatewayCheckDetail(c, r) {
  if (c.name === "gateway") return t("Yerel Gateway çalışıyor.");
  if (c.name === "initialize") return t("MCP initialize endpoint'i hazır.");
  if (c.name === "tools") return t("{count} tool kullanılabilir.", {count: r.tool_count || 0});
  return esc(c.detail || "");
}

async function openLogsApp(btn) {
 return once("open-logs", btn, async () => {
  const r = await post("/api/desktop/open-logs", {}, 10000);
  toast(r.ok ? "Loglar açıldı" : "Loglar açılamadı", !r.ok);
 });
}

const TUNNEL_BUSY = {
  download: ["Tünel aracı indiriliyor…",
             "Binary uygulama dizinine iner; sisteme kurulmaz."],
  start: ["Public URL açılıyor…", "Tünel kuruluyor (15-30 sn sürebilir)."],
  stop: ["Tünel kapatılıyor…", "Public erişim sonlandırılıyor."],
};
async function tunnelAct(action) {
  const provider = $("tun_provider") ? $("tun_provider").value : undefined;
  try {
    const [bm, bn] = TUNNEL_BUSY[action] || [];
    const r = bm
      ? await withBusy(bm, bn, () => post("/api/tunnel", {action, provider}, 600000))
      : await post("/api/tunnel", {action, provider});
    if (r.error) toast(r.error, true);
    else if (action !== "provider") toast("Tamam");
  } catch (e) { toast("Hata: " + e.message, true); }
  if (page === "gateway") loadTunnel(renderSeq);
}

/* ---------- AI Uygulamaları ---------- */
function clientBrand(id, name) {
  const key = String(id || "").toLowerCase();
  const cls = key.includes("claude") ? "claude"
    : key.includes("cursor") ? "cursor"
    : key.includes("codex") ? "codex"
    : key.includes("chatgpt") ? "chatgpt"
    : key.includes("vscode") ? "vscode" : "";
  const mark = key.includes("claude") ? "CL"
    : key.includes("cursor") ? "CU"
    : key.includes("codex") ? "CX"
    : key.includes("chatgpt") ? "GPT"
    : key.includes("vscode") ? "VS" : String(name || "AI").slice(0,2).toUpperCase();
  return `<div class="client-logo ${cls}">${mark}</div>`;
}
function clientModeInfo(mode) {
  const m = String(mode || "json").toLowerCase();
  if (m === "manual") return {label:"MANUEL", cls:"unknown"};
  if (m === "toml") return {label:"TOML", cls:"verified"};
  if (m === "command") return {label:"COMMAND", cls:"community"};
  return {label:"URL", cls:"verified"};
}
function clientGatewaySnippet(url) {
  return `[mcpServers.local]\nurl = "${url || "http://localhost:8787/mcp"}"\ntransport = "http"`;
}
function clientDefaultNote(c) {
  if (c.note) return c.note;
  if (c.mode === "manual") return "Otomatik config yok; bağlantı bilgisi kullanılır.";
  if (c.mode === "toml") return "CLI ve masaüstü istemcisi aynı config dosyasını kullanır.";
  if (c.mode === "command") return `${c.name} için otomatik config dosyasına gateway ekleyin.`;
  return `${c.name} için mcp.json dosyasına gateway bilgilerini ekleyin.`;
}
async function renderClients(m, token) {
  const r = await api("/api/aiclients");
  if (!viewActive(token, "clients")) return;
  window._pubUrl = r.public_url || "";
  window._localGateway = r.url || "";
  window._clientPreview = Object.fromEntries((r.clients || []).map(c => [c.id, c]));
  const clients = r.clients || [];
  const connected = clients.filter(c => c.connected).length;
  const autoSupported = clients.filter(c => c.mode !== "manual").length;
  const manual = clients.length - autoSupported;
  const snippetText = clientGatewaySnippet(r.url || "");
  m.innerHTML = `${pageHead("spark","AI Uygulamaları",
    "Gateway bağlantılarını bilinen AI uygulamaları için yönetin; değişiklik öncesi config otomatik yedeklenir.")}
  <div class="clients-top">
    <div class="client-stats">
      <div class="stat"><div class="stat-ic">${ico("layers")}</div><div class="stat-body"><b>${clients.length}</b><span>Toplam Uygulama</span><div class="muted">tespit edildi</div></div></div>
      <div class="stat ${connected ? "v-ok" : "v-warn"}"><div class="stat-ic">${ico("link")}</div><div class="stat-body"><b>${connected}</b><span>Bağlı</span><div class="muted">gateway'e bağlı</div></div></div>
      <div class="stat"><div class="stat-ic">${ico("shield")}</div><div class="stat-body"><b>${autoSupported}</b><span>Otomatik Config</span><div class="muted">config yazılır</div></div></div>
      <div class="stat v-warn"><div class="stat-ic">${ico("settings")}</div><div class="stat-body"><b>${manual}</b><span>Manuel Bağlantı</span><div class="muted">elle eklendi</div></div></div>
    </div>
    <div class="client-actions">
      <button class="p" onclick="showConnectAllClients()">${ico("link")} Toplu Bağlantıyı Göster</button>
      <button onclick="copy(${js(snippetText)})">${ico("copy")} Bağlantıyı Kopyala</button>
    </div>
  </div>
  <div class="clients-layout">
    <div class="card clients-list">
      ${sectionTitle("info","Desteklenen AI Uygulamaları")}
      <div class="clients-grid">
      ${clients.map(c => {
        const mode = clientModeInfo(c.mode);
        return `<div class="card client-card">
          ${clientBrand(c.id,c.name)}
          <div class="client-info">
            <div class="client-head"><b>${esc(c.name)}</b>${pill(mode.label,mode.cls)}</div>
            <div class="client-status">${
              c.remote_only ? pill("Manuel · Public URL","community")
              : c.connected ? pill("Bağlandı","run")
              : pill("Bağlı değil","stop")}</div>
            <div class="mono">${ico("file")} ${esc(c.config_path||"Otomatik config yok; bağlantı bilgisi kullanılır.")}</div>
            <div class="client-note">${esc(clientDefaultNote(c))}</div>
            ${c.restart_note && c.connected ? `<div class="client-note" style="color:var(--warn)">Değişikliğin etkili olması için uygulamayı yeniden başlatın.</div>` : ""}
          </div>
          <div class="client-card-actions">
            ${c.mode === "manual"
              ? (c.remote_only
                  ? `<div class="row2" style="justify-content:flex-end"><button class="p" onclick="copyChatGptUrl()">${ico("copy")} Public URL'yi Kopyala</button>
                     <button onclick="testPublicMcp(this)">${ico("shield")} Public URL'yi Test Et</button></div>`
                  : `<button onclick="copy(${js(snippetText)})">${ico("copy")} Bağlantıyı Kopyala</button>`)
              : c.connected
                ? `<div class="row2" style="justify-content:flex-end"><button class="danger-outline" onclick="clientAct(${js(c.id)},'disconnect',this)">Bağlantıyı Kaldır</button>
                   <button onclick="clientAct(${js(c.id)},'restore',this)">${ico("archive")} Yedeği Geri Yükle</button></div>`
                : `<button class="p" onclick="connectFlow(${js(c.id)},${js(c.name)})">${ico("link")} Gateway'i Ekle</button>`}
          </div>
        </div>`;
      }).join("")}
      </div>
    </div>
    <div class="client-side">
      <div class="card">${sectionTitle("link","Bağlantı Adımları")}
        <div class="client-step"><span class="client-step-num">1</span><span>Gateway URL'sini kopyala</span></div>
        <div class="client-step"><span class="client-step-num">2</span><span>Uygulamayı seç</span></div>
        <div class="client-step"><span class="client-step-num">3</span><span>Config'e ekle veya bilgiyi yapıştır</span></div>
        <div class="client-step"><span class="client-step-num">4</span><span>Uygulamayı yeniden başlat</span></div>
      </div>
      <div class="card">${sectionTitle("globe","Hızlı Gateway Bilgisi")}
        <div class="client-mini-url">
          <div class="muted">Yerel Gateway URL</div>
          <div class="urlbox"><code>${esc(r.url || "")}</code><button class="icobtn" aria-label="Yerel Gateway URL'sini kopyala" title="Kopyala" onclick="copy(${js(r.url || "")})">${ico("copy")}<span class="sr-only">Yerel Gateway URL'sini kopyala</span></button></div>
          <div class="muted">Public Gateway URL</div>
          <div class="urlbox"><code class="${r.public_url ? "" : "client-offline"}">${esc(r.public_url || "Kapalı")}</code><button class="icobtn" aria-label="Public Gateway URL'sini kopyala" title="Kopyala" ${r.public_url ? "" : "disabled"} onclick="copy(${js(r.public_url || "")})">${ico(r.public_url ? "copy" : "power")}<span class="sr-only">Public Gateway URL'sini kopyala</span></button></div>
        </div>
      </div>
      <div class="card accent-card">${sectionTitle("spark","Önerilen Sıradaki Adım",
        "En yaygın istemciler için hızlı kurulum yapın. Claude Desktop, Cursor veya Codex ile başlayın.")}
        <button class="p" style="width:100%" onclick="go('gateway')">Gateway Sayfasını Aç →</button>
      </div>
    </div>
  </div>
  <div class="card manual-strip">
    <div>${sectionTitle("link","Genel MCP Client / Manuel Bağlantı",
      "Desteklenmeyen istemciler için genel bağlantı bilgilerini kullanın.")}
      <div class="manual-steps">
        <div class="manual-step"><span class="section-icon">${ico("globe")}</span><div><b>URL seç</b><div class="muted">Yerel veya public gateway URL'sini seçin.</div></div></div>
        <div class="manual-step"><span class="section-icon">${ico("terminal")}</span><div><b>Snippet'i kopyala</b><div class="muted">Örnek yapılandırmayı kullanın.</div></div></div>
        <div class="manual-step"><span class="section-icon">${ico("refresh")}</span><div><b>İstemciyi yeniden başlat</b><div class="muted">Yapılandırmayı kaydedin.</div></div></div>
      </div>
    </div>
    <pre class="mono manual-snippet">${esc(snippetText)}</pre>
    <button id="cpsnip">${ico("copy")} Örneği Kopyala</button>
  </div>`;
  $("cpsnip").onclick = () => copy(snippetText);
}
function showConnectAllClients() {
  const clients = Object.values(window._clientPreview || {});
  const auto = clients.filter(c => c.mode !== "manual");
  drawer(true, `<h1 style="font-size:17px">Toplu Bağlantıyı Göster</h1>
    <div class="sub">Otomatik config destekleyen istemcileri tek tek güvenli akışla bağlayın.</div>
    <div class="card connect-all-list">
      ${auto.map(c => `<div class="connect-all-row"><span class="section-icon">${ico("spark")}</span>
        <div><b>${esc(c.name)}</b><div class="connect-all-path" title="${esc(c.config_path || "Config yolu")}">${esc(c.config_path || "Config yolu")}</div></div>
        <button ${c.connected ? "disabled" : ""} onclick="connectFlow(${js(c.id)},${js(c.name)})">${c.connected ? "Bağlı" : "Bağla"}</button></div>`).join("")}
    </div>
    <div class="row2"><button onclick="drawer(false)">Kapat</button></div>`);
}
/* ChatGPT yalnizca UZAK (public) MCP baglayici destekler — localhost calismaz.
   Bu yuzden ChatGPT icin yerel gateway degil PUBLIC URL kopyalanir; public URL
   yoksa kullanici once tuneli acsin diye Gateway sayfasina yonlendirilir. */
function copyChatGptUrl() {
  const pub = window._pubUrl || "";
  if (!pub) {
    toast("ChatGPT için önce Gateway sayfasından Public URL açın", true);
    go("gateway");
    return;
  }
  copy(pub);
  toast("Public URL kopyalandı — ChatGPT > Settings > Connectors'a ekleyin");
}
async function testPublicMcp(button) {
  // ChatGPT remote MCP onerilmeden once public URL smoke testi
  // (mcp erisilebilir + yonetim API'si public uzerinden kapali). Sonuc
  // KRIPTIK toast yerine net/eyleme-donuk bir drawer ile gosterilir.
  let r;
  try {
    r = await withBusy(t("Public URL test ediliyor…"),
      t("Tünel erişimi ve güvenlik kontrol ediliyor."),
      () => post("/api/tunnel/test-public", {}, 30000));
  } catch (e) {
    drawer(true, `<h1 style="font-size:17px">Public URL Testi</h1>
      <div class="error-box">${t("Test çalıştırılamadı: ")}${esc(e.message)}</div>
      <div class="muted" style="margin-top:8px">Gateway yanıt vermedi. Uygulama çalışıyor mu kontrol edip tekrar deneyin.</div>
      <div class="row2" style="margin-top:12px"><button onclick="drawer(false)">Kapat</button></div>`);
    return;
  }
  // Tünel kapalı: net yönlendirme.
  if (r.reason && r.running === false) {
    drawer(true, `<h1 style="font-size:17px">Public URL Testi</h1>
      <div class="attention-item"><span class="section-icon">${ico("info")}</span><div>
        <b>Tünel kapalı</b><span>${esc(r.reason)}</span></div></div>
      <div class="row2" style="margin-top:12px">
        <button class="p" onclick="drawer(false);go('gateway')">${ico("globe")} Gateway'de Public URL Aç</button>
        <button onclick="drawer(false)">Kapat</button></div>`);
    return;
  }
  const row = (ok, label, detail) =>
    `<div class="kvline"><span>${pill(ok ? "Tamam" : "Sorun", ok ? "run" : "Hata")} ${label}</span>
       <span class="mono">${esc(detail)}</span></div>`;
  const mcpDetail = r.mcp_reachable
    ? (t("erişilebilir · HTTP ") + (r.mcp_status ?? "?"))
    : t("ulaşılamadı (zaman aşımı veya ağ)");
  const apiDetail = r.api_blocked
    ? (t("korumalı · HTTP ") + (r.api_status ?? "-"))
    : (t("AÇIK · HTTP ") + (r.api_status ?? "?"));
  let verdict, advice;
  if (r.ok) {
    verdict = `<div class="attention-item"><span class="section-icon" style="color:var(--ok)">${ico("shield")}</span><div>
      <b style="color:var(--ok)">ChatGPT için hazır</b><span>Public MCP erişilebilir ve yönetim API'si dışarıya kapalı.</span></div></div>`;
    advice = "";
  } else if (!r.mcp_reachable) {
    verdict = `<div class="attention-item"><span class="section-icon" style="color:var(--warn)">${ico("info")}</span><div>
      <b style="color:var(--warn)">Tünele ulaşılamadı</b><span>Public adres bu makineden açılamadı.</span></div></div>`;
    advice = "Tünelin gerçekten açık ve internetten erişilebilir olduğunu doğrulayın; birkaç saniye bekleyip tekrar deneyin. Kurumsal ağ/firewall public adresi engelliyor olabilir.";
  } else {
    verdict = `<div class="attention-item"><span class="section-icon" style="color:var(--bad)">${ico("shield")}</span><div>
      <b style="color:var(--bad)">Güvenlik uyarısı</b><span>Yönetim API'si (/api) public adres üzerinden erişilebilir görünüyor.</span></div></div>`;
    advice = "Tünel sağlayıcınız istekleri yerel Host başlığıyla iletiyor olabilir (Host rewrite). Sağlayıcı ayarından orijinal Host başlığının KORUNMASINI sağlayın (cloudflared/ngrok varsayılanı korumadır). Yine de ChatGPT bağlantısı MCP endpoint'i için access key ile çalışır.";
  }
  drawer(true, `<h1 style="font-size:17px">Public URL Testi</h1>
    <div class="kvline"><span>Public URL</span><span class="mono">${esc(r.public_url||"-")}</span></div>
    ${row(r.mcp_reachable, "MCP erişimi", mcpDetail)}
    ${row(r.api_blocked, "Yönetim API koruması", apiDetail)}
    <div style="margin-top:10px">${verdict}</div>
    ${advice ? `<div class="muted" style="margin-top:8px">${advice}</div>` : ""}
    <div class="row2" style="margin-top:12px">
      <button class="p" onclick="testPublicMcp(this)">${ico("refresh")} Yeniden Test Et</button>
      <button onclick="drawer(false)">Kapat</button></div>`);
}
/* Gateway ekleme: yerel / public / ikisi seçimi. Public seçenek yalnız
   tünel açıkken etkindir (anahtarlı public URL gerekir). */
function connectFlow(client, name) {
  const pub = window._pubUrl || "";
  const local = window._localGateway || "http://localhost:8787/mcp";
  const meta = (window._clientPreview || {})[client] || {};
  drawer(true, `
  <h1 style="font-size:17px">${t("Gateway'i Ekle")}: ${esc(name)}</h1>
  <div class="sub">Hangi adres yazılsın?</div>
  <div class="card">
    <h3>Config Önizleme</h3>
    <div class="kvline"><span>Güncellenecek dosya</span><span class="mono">${esc(meta.config_path || "Manuel bağlantı")}</span></div>
    <div class="kvline"><span>Eklenecek local URL</span><span class="mono">${esc(local)}</span></div>
    <div class="kvline"><span>Eklenecek public URL</span><span class="mono">${esc(pub || "Public URL kapalı")}</span></div>
    <div class="kvline"><span>Yedek</span><span>Değişiklikten önce otomatik yedek alınır.</span></div>
  </div>
  <div class="card">
    <button class="p" style="width:100%;margin-bottom:8px"
      onclick="clientAct(${js(client)},'connect',this,'local')">Yerel Gateway'i Ekle</button>
    <div class="muted" style="font-size:12px;margin-bottom:12px">
      Bu bilgisayardaki AI uygulamaları için (http://localhost…).</div>
    <button class="p" style="width:100%;margin-bottom:8px" ${pub ? "" : "disabled"}
      onclick="clientAct(${js(client)},'connect',this,'public')">Public Gateway'i Ekle</button>
    <div class="muted" style="font-size:12px;margin-bottom:12px">
      ${pub ? "İnternet üzerinden erişim (anahtarlı tünel URL'i)."
            : "Tünel kapalı — önce Gateway ekranından Public URL açın."}</div>
    <button style="width:100%;margin-bottom:8px" ${pub ? "" : "disabled"}
      onclick="clientAct(${js(client)},'connect',this,'both')">İkisini de Ekle</button>
    <div class="muted" style="font-size:12px">İki ayrı kayıt yazılır
      (mcp-core + mcp-core-public); istemci ikisini de görür.</div>
  </div>
  <div class="row2"><button onclick="drawer(false)">Vazgeç</button></div>`);
}
async function clientAct(client, action, button, target) {
 return once(`client:${client}:${action}`, button, async () => {
  try {
    const r = await post("/api/aiclients/action", {client, action, target});
    if (r.manual) { toast("Bu istemci manuel: snippet kullanın"); drawer(false); return; }
    if (!r.ok) { toast(r.error || "olmadı", true); return; }
    // Yazildi ama calismayabilir: uyarilari ACIKCA goster (gateway erisilemez /
    // kopru npx eksik / config gecersiz). Boylece "ekledim ama calismiyor" sessiz
    // kalmaz; drawer acik kalir ki kullanici nedeni okusun.
    const warns = r.warnings || [];
    if (warns.length) {
      toast("Eklendi, ama: " + warns.join(" · "), true);
    } else {
      toast("Tamam" + (r.restart_note ? " — uygulamayı yeniden başlatın" : ""));
      drawer(false);
    }
    if (page === "clients") render();
  } catch (e) { toast("Hata: " + e.message, true); }
 });
}


/* ---------- Yedekle ---------- */
/* ---------- Yardım / Diagnostics ---------- */
async function renderDiagnostics(m, token) {
  const [overview, settingsData, backups] = await Promise.all([
    api("/api/overview").catch(() => null),
    api("/api/settings").catch(() => ({runtimes:{missing:[]}})),
    api("/api/backups").catch(() => ({backups:[]})),
  ]);
  if (!viewActive(token, "diagnostics")) return;
  const missing = ((settingsData.runtimes || {}).missing || []);
  const unhealthy = Object.entries(((overview || {}).health || {}).modules || {})
    .filter(([,h]) => !h.ok);
  const bk = ((overview || {}).bookkeeping) || {};   // kayıt kuyruğu
  m.innerHTML = `${pageHead("pulse","Tanılama",
    "Sorun olduğunda nereye bakacağınızı ve ne deneyeceğinizi buradan görün.")}
  ${menuStrip([
    ["pulse","Sağlık Kontrolü","Runtime, gateway ve yedek durumunu tek sayfada inceleyin."],
    ["file","Log Odaklı","Kurulum ve başlatma hatalarında önce logları açın.","Logları Aç","openLogsApp(this)"],
    ["archive","Paketle","Destek için tanılama paketini ZIP olarak üretin.","Tanılama Paketi","exportDiagnostics(this)"]
  ])}
  <div class="cards">
    <div class="stat ${missing.length ? "v-warn" : "v-ok"}"><div class="stat-ic">${ico("terminal")}</div><div class="stat-body">
      <b>${missing.length || "OK"}</b><span>Runtime Denetimi</span><div class="muted">${missing.length ? missing.join(", ") : "Runtime durumu iyi"}</div></div></div>
    <div class="stat ${unhealthy.length ? "v-warn" : "v-ok"}"><div class="stat-ic">${ico("pulse")}</div><div class="stat-body">
      <b>${unhealthy.length || "OK"}</b><span>Gateway Denetimi</span><div class="muted">${overview ? "yerel gateway yanıt verdi" : "gateway yanıtı alınamadı"}</div></div></div>
    <div class="stat"><div class="stat-ic">${ico("archive")}</div><div class="stat-body">
      <b>${(backups.backups || []).length}</b><span>Yedekler</span><div class="muted">geri dönüş noktaları</div></div></div>
    <div class="stat ${bk.dropped ? "v-warn" : "v-ok"}"><div class="stat-ic">${ico("pulse")}</div><div class="stat-body">
      <b>${bk.dropped || 0}</b><span>Düşen kayıt</span><div class="muted">Tool kayıt kuyruğu: ${bk.queue_size||0}/${bk.queue_max||0}</div></div></div>
  </div>
  <div class="command-grid">
    <div>
      <div class="card">${sectionTitle("spark","Hızlı Kurtarma Akışı",
        "Önce Runtime ve Ayarları kontrol edin, sonra katalogdan MCP kurun ve AI uygulamanızı bağlayın.")}
        <div class="quick-actions">
          <button onclick="go('settings')">${ico("terminal")} Runtime Denetimi</button>
          <button onclick="go('search')">${ico("search")} MCP Kataloğu</button>
          <button onclick="go('clients')">${ico("link")} AI Uygulamaları</button>
          <button onclick="go('gateway')">${ico("globe")} Gateway Denetimi</button>
        </div>
      </div>
      <div class="card">${sectionTitle("info","Sorun Giderme Rehberi",
        "Sık görülen sorunlar için hızlı yönlendirmeler.")}
        <div class="attention-list">
          <div class="attention-item"><span class="section-icon">${ico("terminal")}</span><div><b>MCP başlamıyor</b><span>Runtime eksiklerini kontrol edin, sonra MCP loglarını açın.</span></div></div>
          <div class="attention-item"><span class="section-icon">${ico("link")}</span><div><b>AI app görmüyor</b><span>Gateway URL'yi kopyalayın, config'i tekrar yazın ve AI uygulamasını yeniden başlatın.</span></div></div>
          <div class="attention-item"><span class="section-icon">${ico("archive")}</span><div><b>Geri dönmek istiyorum</b><span>Yedekle / Geri Yükle sayfasından son arşivi seçin.</span></div></div>
        </div>
      </div>
    </div>
    <aside class="home-side">
      <div class="card">${sectionTitle("file","MCP Kurulum Logları",
        "Kurulum veya başlatma hatasında en faydalı yer burasıdır.")}
        <button class="p" onclick="openLogsApp(this)">${ico("file")} Logları Aç</button>
      </div>
      <div class="card">${sectionTitle("archive","Tanılama Paketi",
        "Loglar ve kısa sistem özetini tek ZIP dosyasına yazın.")}
        <button class="p" onclick="exportDiagnostics(this)">${ico("archive")} Tanılama Paketi Oluştur</button>
        <div id="diag_export" class="muted mono" style="margin-top:10px"></div>
      </div>
      <div class="card">${sectionTitle("info","Hakkında")}
        <button onclick="go('about')">Hakkında</button>
      </div>
    </aside>
  </div>`;
  translateTree(m);
}
async function exportDiagnostics(button) {
 return once("diag-export", button, async () => {
  const r = await post("/api/diagnostics/export", {}, 120000);
  if ($("diag_export")) $("diag_export").textContent = r.archive || "";
  toast(r.ok ? "Tanılama paketi oluşturuldu" : "Tanılama paketi oluşturulamadı", !r.ok);
 });
}

async function doBackup() {
  try {
    const r = await withBusy("Yedek alınıyor…",
      "Manifest ve config dosyaları arşive yazılıyor.",
      () => post("/api/backup", {}));
    if ($("bk_msg")) $("bk_msg").textContent = "Oluşturuldu: " + r.archive;
    toast("Yedek alındı");
  } catch (e) { toast("Hata: " + e.message, true); }
}
/* ---------- Hakkında ---------- */
async function renderAbout(m, token) {
  await loadOverview(token);
  if (!viewActive(token, "about")) return;
  const running = ov.mcps.filter(x => x.running).length;
  const appVersion = ((ov.app||{}).version || window.__APP_VERSION__ || "");
  m.innerHTML = `${pageHead("info","Hakkında",
    "MCP-CORE Personal ürün bilgisi, çalışma yaklaşımı ve mevcut sistem özeti.")}
  ${menuStrip([
    ["cube","Local-first","MCP yönetimi bu bilgisayar üzerinde çalışır; sunucu bağımsızdır."],
    ["globe","Tek Gateway","Tüm tool'lar tek MCP bağlantısı üzerinden AI uygulamalarına sunulur."],
    ["chart","Gözlemlenebilir","Çağrılar, süreler, hatalar ve sağlık bilgileri takip edilir."]
  ])}
  <div class="card about-hero">
    <div class="about-brand"><div class="about-logo">${ico("cube")}</div>
      <div><h2 class="about-product-title">MCP-CORE Personal</h2>
        <div class="muted">Servis bağımsız, local-first MCP yönetim katmanı.</div>
        <span class="about-version">Sürüm ${esc(appVersion)}</span></div></div>
    <div class="about-status">
      <div><b>${running}/${ov.mcps.length}</b><span>Çalışan MCP</span></div>
      <div><b>${ov.tools_total}</b><span>Kullanılabilir Tool</span></div>
      <div><b>${fmtUptime(ov.gateway.uptime_s)}</b><span>Çalışma Süresi</span></div>
    </div>
  </div>
  <div class="card">${sectionTitle("spark","Ne Sağlar?",
    "MCP sunucularını tek uygulamada keşfetmek, çalıştırmak ve AI istemcilerine sunmak için bütünleşik bir masaüstü deneyimi.")}
    <div class="principle-grid">
      <div class="principle"><span class="section-icon">${ico("search")}</span>
        <div><b>Keşif ve Kurulum</b><span>Farklı kataloglardan MCP bulunur; paket tipi ne olursa olsun ortak kurulum akışı kullanılır.</span></div></div>
      <div class="principle"><span class="section-icon">${ico("terminal")}</span>
        <div><b>Yönetilen Runtime</b><span>Node, Python ve uv çalışma ortamları merkezi olarak izlenir ve gerektiğinde hazırlanır.</span></div></div>
      <div class="principle"><span class="section-icon">${ico("globe")}</span>
        <div><b>Tek Gateway</b><span>Tüm tool'lar birleşik adlandırmayla tek MCP URL üzerinden AI uygulamalarına açılır.</span></div></div>
      <div class="principle"><span class="section-icon">${ico("chart")}</span>
        <div><b>Gözlemlenebilirlik</b><span>Çağrılar, süreler, süreç durumları, hatalar ve otomatik kurtarmalar panelden izlenir.</span></div></div>
    </div>
  </div>
  <div class="card accent-card">${sectionTitle("layers","Çalışma İlkeleri")}
    <div class="feature-grid">
      <div class="feature-item"><span class="section-icon">${ico("cube")}</span>
        <div><b>Servis Bağımsız</b><span>MCP'ye özel dallanmalar yerine manifest ve protokol verisi kullanılır.</span></div></div>
      <div class="feature-item"><span class="section-icon">${ico("folder")}</span>
        <div><b>Tek Ana Dizin</b><span>Runtime, kurulum, log, config ve yedekler düzenli bir yerel yapıda tutulur.</span></div></div>
      <div class="feature-item"><span class="section-icon">${ico("refresh")}</span>
        <div><b>Geri Alınabilir</b><span>Güncelleme ve onarım işlemleri çalışan sürümü koruyacak şekilde yürütülür.</span></div></div>
    </div>
  </div>`;
}

/* ---------- drawer & init ---------- */
function drawer(open, html) {
  const d = $("drawer");
  if (html !== undefined) { d.innerHTML = html; translateTree(d); }
  d.classList.toggle("open", !!open);
  d.setAttribute("aria-hidden", open ? "false" : "true");
  d.setAttribute("role", "dialog");
  d.setAttribute("aria-modal", "true");
  $("drawer-backdrop").classList.toggle("open", !!open);
  drawerOpen = !!open;
  if (open) {
    const focusable = d.querySelector("input,select,textarea,button");
    if (focusable) setTimeout(() => focusable.focus(), 0);
  }
}
document.addEventListener("keydown", e => {
  if (e.key === "Escape") drawer(false); });
// kebab (⋮) menusu: disari tiklayinca kapansin
document.addEventListener("click", e => {
  document.querySelectorAll("details.kebab[open]").forEach(d => {
    if (!d.contains(e.target)) d.removeAttribute("open");
  });
});

async function appQuit() {
  // Cikis onay metni i18n.py'den enjekte edilir (window.__I18N__); enjeksiyon
  // yoksa istemci-tarafi ceviriye duser (geriye donuk uyumluluk).
  if (!await uiConfirm((window.__I18N__ && window.__I18N__.app_quit_confirm) || t("Uygulamadan çıkılacak: gateway, tüm MCP'ler ve tünel durdurulur. AI uygulamalarının bağlantısı kesilir.\n\n(Sekmeyi kapatmak uygulamayı durdurmaz; tamamen kapatmak için bu butonu kullanın.)\n\nÇıkılsın mı?"))) return;
  busyShow(t("Uygulama kapatılıyor…"),
           t("Gateway, tüm MCP süreçleri ve tünel temiz şekilde durduruluyor."));
  // WebView2 native shell: host'a app.quit gönder -> .NET launcher backend'i
  // graceful durdurup PENCEREYI de kapatır (TAM kapanış). Burada /api/shutdown
  // çağırmak backend'i öldürüp launcher'ı hata ekranında bırakırdı.
  if (window.mcpHost && typeof window.mcpHost.quit === "function") {
    window.mcpHost.quit();
    return;
  }
  // Tarayıcı/sekme modu (native shell yok): backend'i durdur, sekmeyi kapat.
  try { await post("/api/shutdown", {}); } catch (e) {}
  document.body.innerHTML = `<div style="margin:auto;text-align:center;
    font:15px 'Segoe UI',sans-serif;color:#e2e6f0">
    <h2 style="margin-bottom:10px">${t("MCP-CORE Personal kapatıldı")}</h2>
    <div style="color:#8b93a7">${t("Tüm servisler durduruldu. Bu sekmeyi kapatabilirsiniz.")}</div></div>`;
  setTimeout(() => window.close(), 1200);
}

hydrateIcons();
document.documentElement.lang = LANG;
/* GUI cikis butonu etiketi tek kaynaktan (i18n.py app.quit) gelir; sunucu
   window.__I18N__ ile dogru dilde enjekte eder. Enjeksiyon yoksa statik
   "Çıkış" kalir ve (EN'de) istemci ceviri haritasi devralir. */
{ const _ql = document.querySelector(".nav-quit .nav-label");
  if (_ql && window.__I18N__ && window.__I18N__.app_quit) _ql.textContent = window.__I18N__.app_quit; }
/* Dil EN ise: statik govdeyi (gezinme, alt bilgi, mesgul katmani) cevir ve
   sonradan eklenen tum DOM'u (async innerHTML, drawer, toast, tablolar)
   otomatik cevirmek icin gozlemci kur. nodeValue degisimi childList tetiklemez
   -> dongu olusmaz; cevirisi olmayan metin Turkce kalir. */
if (LANG === "en") {
  translateTree(document.body);
  new MutationObserver(muts => {
    for (const mu of muts) for (const n of mu.addedNodes) {
      if (n.nodeType === 1) translateTree(n);
      else if (n.nodeType === 3 && n.nodeValue && n.nodeValue.trim()) {
        const nv = _tphrase(n.nodeValue);
        if (nv !== n.nodeValue) n.nodeValue = nv;
      }
    }
  }).observe(document.body, {childList: true, subtree: true});
}
async function setLanguage(lang) {
  if (lang === LANG) return;
  try {
    await post("/api/settings", {language: lang});
    if (window.mcpHost && typeof window.mcpHost.setLanguage === "function") {
      window.mcpHost.setLanguage(lang);
    }
    location.reload();
  }
  catch (e) { toast("Hata: " + e.message, true); }
}
// Acilista (hangi sayfa olursa olsun) gezinme gorunurlugunu ayarla — ornegin
// Ilk Kurulum tamamlandiysa o sekme overview gelir gelmez gizlenir.
api("/api/overview").then(d => { ov = d; applyNavVisibility(); }).catch(() => {});
render();
// restore_last_page acikken son ziyaret edilen sayfayi
// geri yukle (URL'de page parametresi yoksa). Ayar sunucudan okunur.
(async () => {
  try {
    if (new URLSearchParams(location.search).get("page")) return;
    const last = localStorage.getItem("mcpcore_last_page");
    if (!last || last === page) return;
    const s = await api("/api/settings");
    if (s && s.settings && s.settings.restore_last_page &&
        document.querySelector("nav a[data-p='" + last + "']")) {
      go(last);
    }
  } catch (e) { /* sessiz: restore opsiyonel */ }
})();
// NATIVE app shell icinde (window.pywebview) tarayici
// hizlandirici tuslarini engelle (F12 DevTools, F5/Ctrl+R yenile, Ctrl+/-
// zoom). Normal tarayicida (pywebview yok) hicbir sey engellenmez.
if (window.pywebview) {
  document.addEventListener("keydown", function (e) {
    var k = e.key;
    if (k === "F12" || k === "F5" ||
        ((e.ctrlKey || e.metaKey) && ["r","R","+","-","=","0"].includes(k))) {
      e.preventDefault();
    }
  }, { capture: true });
}
setInterval(() => {
  if (drawerOpen || document.hidden || renderInFlight) return;
  const editing = ["INPUT","TEXTAREA","SELECT"].includes(
    (document.activeElement||{}).tagName);
  if (editing) return;
  if (page === "home") render(true);
}, 5000);
// native app shell icinde browser sag-tik menusu cikmasin
// (EK katman; asil kontrol native WebView ayarinda). Yalniz
// data-allow-context-menu='true' tasiyan alanlarda (input/textarea/pre/code
// gibi) tarayici menusune izin verilir. Bu, normal tarayicida da zararsizdir.
document.addEventListener("contextmenu", function (event) {
  var el = event.target;
  // input/textarea/pre/code uzerinde kopyala-yapistir icin native menuye izin;
  // opt-in alanlar da (data-allow-context-menu='true') izinli. Diger her yerde
  // (uygulama kabugu) tarayici menusu (geri/ileri/yenile/incele) engellenir.
  var allow = el.closest && el.closest(
    "input,textarea,pre,code,[data-allow-context-menu='true']");
  if (!allow) event.preventDefault();
}, { capture: true });
