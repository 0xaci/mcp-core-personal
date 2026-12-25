"""Uygulama dili (TR/EN) — arka uc ceviri cekirdegi.

Tek dil ayari `settings/language`'tan gelir (varsayilan `tr`). Bu modul kucuk
bir global durum tutar: acilista run.py kayitli dili yukler, GUI dili
degistirdiginde gateway `set_language` ile gunceller — boylece sonraki hata
mesajlari yeni dilde uretilir (yeniden baslatma gerekmez).

Katalog (`MESSAGES`) kararli anahtarlardan `{"tr": ..., "en": ...}` ciftine
esler; `{}` placeholder'lari `t(key, **kw)` ile doldurulur. `tr`
girdileri ASCII-Turkce (aksansiz) yazilir; `en` girdileri
Ingilizce karsiliktir.
"""

from __future__ import annotations

DEFAULT_LANG = "tr"
LANGS = ("tr", "en")

_lang = DEFAULT_LANG


def set_language(lang: str) -> str:
    """Aktif dili ayarla (gecersizse degismez); etkin dili dondurur."""
    global _lang
    if lang in LANGS:
        _lang = lang
    return _lang


def get_language() -> str:
    return _lang


def normalize(lang: str | None) -> str:
    """Serbest girdiyi gecerli bir dil koduna indirge."""
    value = (lang or "").strip().lower()
    if value in LANGS:
        return value
    if value.startswith("tr"):
        return "tr"
    if value.startswith("en"):
        return "en"
    return DEFAULT_LANG


# Kullaniciya donuk arka uc mesajlari. Bolumler modul bazli gruplanir; her
# girdinin 'tr' degeri mevcut metnin BIREBIR karsiligidir (davranis korunur),
# 'en' Ingilizce cevirisidir.
MESSAGES: dict[str, dict[str, str]] = {
    # -- run.py --
    "run.no_port": {
        "tr": "Uygun port bulunamadi ({lo}-{hi})",
        "en": "No available port found ({lo}-{hi})",
    },
    "common.unknown_action": {
        "tr": "Bilinmeyen eylem: {action}",
        "en": "Unknown action: {action}",
    },
    "common.unknown_provider": {
        "tr": "Bilinmeyen saglayici: {provider}",
        "en": "Unknown provider: {provider}",
    },
    "common.unsupported_platform": {
        "tr": "Desteklenmeyen platform: {platform}",
        "en": "Unsupported platform: {platform}",
    },
    "runtimes.latest_unavailable": {
        "tr": "{runtime} icin guncel surum bilgisi alinamadi. Internet baglantisini kontrol edip tekrar deneyin.",
        "en": "Could not retrieve the latest version for {runtime}. Check your internet connection and try again.",
    },
    "common.not_installed": {
        "tr": "Kurulu degil: {mcp_id}",
        "en": "Not installed: {mcp_id}",
    },
    # -- desktop tray --
    "tray.show_app": {
        "tr": "Uygulamayi Goster",
        "en": "Show App",
    },
    "tray.open_in_browser": {
        "tr": "Dashboard'u Tarayicida Ac",
        "en": "Open Dashboard in Browser",
    },
    "tray.open_logs": {
        "tr": "Loglari Ac",
        "en": "Open Logs",
    },
    "tray.restart": {
        "tr": "Yeniden Baslat",
        "en": "Restart",
    },
    "tray.quit": {
        "tr": "Cikis",
        "en": "Quit",
    },
    "tray.running": {
        "tr": "MCP Core Personal calisiyor",
        "en": "MCP Core Personal is running",
    },
    # -- dashboard GUI cikis --
    # NOT: Bu girdiler tarayicidaki panele beslenir; dashboard'in geri kalani
    # gibi TAM AKSANLI Turkce kullanir (tray native menulerinin aksansiz
    # konvansiyonundan ayri). gateway _dashboard_html bunlari __MCPCORE_I18N_JSON__
    # ile enjekte eder.
    "app.quit": {
        "tr": "Çıkış",
        "en": "Quit",
    },
    "app.quit_confirm": {
        "tr": ("Uygulamadan çıkılacak: gateway, tüm MCP'ler ve tünel durdurulur. "
               "AI uygulamalarının bağlantısı kesilir.\n\n(Sekmeyi kapatmak "
               "uygulamayı durdurmaz; tamamen kapatmak için bu butonu kullanın.)"
               "\n\nÇıkılsın mı?"),
        "en": ("The application will quit: the gateway, all MCPs and the tunnel "
               "stop. AI apps will be disconnected.\n\n(Closing the tab does not "
               "stop the app; use this button to fully shut down.)\n\nQuit?"),
    },
    # -- aiconfig.py --
    "aiconfig.public_url_missing": {
        "tr": "Public URL yok: once Gateway ekranindan tuneli acin, sonra tekrar deneyin.",
        "en": "No public URL: open the tunnel from the Gateway screen, then try again.",
    },
    "aiconfig.unknown_target": {
        "tr": "Bilinmeyen hedef: {target}",
        "en": "Unknown target: {target}",
    },
    "aiconfig.warn_config_invalid": {
        "tr": "Config yazildi ama dogrulanamadi; dosyayi kontrol edin.",
        "en": "Config written but could not be validated; check the file.",
    },
    "aiconfig.warn_gateway_unreachable": {
        "tr": "Gateway'e ulasilamiyor; uygulama calisiyor mu / tunel acik mi kontrol edin.",
        "en": "Gateway unreachable; check the app is running / tunnel is open.",
    },
    "aiconfig.warn_bridge_missing": {
        "tr": "Bu istemci mcp-remote koprusu icin npx kullanir; Node/npx kurulu degil.",
        "en": "This client uses the mcp-remote bridge via npx; Node/npx is not installed.",
    },
    "aiconfig.invalid_json": {
        "tr": "{path} bozuk JSON iceriyor; once duzeltin: {error}",
        "en": "{path} contains invalid JSON; fix it first: {error}",
    },
    "aiconfig.write_failed": {
        "tr": "Config dosyasina yazilamadi ({path}): {error}",
        "en": "Could not write the config file ({path}): {error}",
    },
    "aiconfig.config_missing": {
        "tr": "Config yok",
        "en": "Config is missing",
    },
    "aiconfig.backup_missing": {
        "tr": "Yedek yok",
        "en": "No backup found",
    },
    # -- gateway.py --
    "gateway.home_env_locked": {
        "tr": "MCPCORE_HOME ortam degiskeni tanimliyken ana dizin panelden tasinamaz; once degiskeni kaldirin.",
        "en": "The home directory cannot be moved from the panel while MCPCORE_HOME is set; remove the environment variable first.",
    },
    "gateway.empty_target": {
        "tr": "Hedef dizin bos olamaz",
        "en": "Target directory cannot be empty",
    },
    "gateway.target_inside_home": {
        "tr": "Yeni dizin mevcut ana dizinin icinde olamaz",
        "en": "The new directory cannot be inside the current home directory",
    },
    "gateway.target_not_empty": {
        "tr": "Hedef bos olmali: {path} icinde dosya var - once temizleyin ya da baska bir dizin secin.",
        "en": "Target must be empty: {path} contains files - clear it first or choose another directory.",
    },
    "gateway.move_failed": {
        "tr": "Tasinamayan ogeler: {errors}. Dosyalar acik olabilir; islem geri alindi, kapatip tekrar deneyin.",
        "en": "Items could not be moved: {errors}. Files may be open; the operation was rolled back. Close them and try again.",
    },
    "gateway.invalid_language": {
        "tr": "Gecersiz dil: {language}",
        "en": "Invalid language: {language}",
    },
    "gateway.tool_name_format": {
        "tr": "Tool adi '<mcp>__<tool>' biciminde olmali: {name}",
        "en": "Tool name must use the '<mcp>__<tool>' format: {name}",
    },
    "gateway.mcp_warming": {
        "tr": "MCP hazirlaniyor. Birkac saniye sonra tekrar deneyin.",
        "en": "MCP is warming up. Please try again in a few seconds.",
    },
    "gateway.call_cancelled": {
        "tr": "Cagri iptal edildi. MCP server cancellation desteklemiyorsa islem arka planda kisa sure devam edebilir.",
        "en": "Call cancelled. If the MCP server does not support cancellation, the operation may continue briefly in the background.",
    },
    "gateway.strategy_disabled": {
        "tr": "strategy_guide devre disi",
        "en": "strategy_guide is disabled",
    },
    # -- installer.py --
    "installer.required_field": {
        "tr": "Zorunlu alan bos: {field}",
        "en": "Required field is empty: {field}",
    },
    "installer.cwd_missing": {
        "tr": "Calisma dizini bulunamadi: {path}",
        "en": "Working directory not found: {path}",
    },
    "installer.cwd_not_dir": {
        "tr": "Calisma dizini bir klasor degil: {path}",
        "en": "Working directory is not a folder: {path}",
    },
    "installer.invalid_url": {
        "tr": "Gecersiz URL (sema gerekli, or. https://...): {value}",
        "en": "Invalid URL (scheme required, e.g. https://...): {value}",
    },
    "installer.invalid_token": {
        "tr": "Gecersiz token: \"Bearer <token>\" biciminde olmali (or. Bearer ghp_...).",
        "en": "Invalid token: must be in \"Bearer <token>\" form (e.g. Bearer ghp_...).",
    },
    "installer.invalid_dir": {
        "tr": "Klasor bulunamadi: {path}",
        "en": "Folder not found: {path}",
    },
    "installer.invalid_path": {
        "tr": "Yol bulunamadi: {path}",
        "en": "Path not found: {path}",
    },
    "installer.invalid_db_parent": {
        "tr": "Veritabani dosyasinin ust klasoru yok: {path}",
        "en": "Database file's parent folder does not exist: {path}",
    },
    "installer.recipe_unavailable": {
        "tr": "Kurulum tarifi alinamadi: {package_id}",
        "en": "Install recipe could not be retrieved: {package_id}",
    },
    "installer.runtime_missing": {
        "tr": "Bu MCP {runtime} gerektiriyor ama bulunamadi. Once Ayarlar > Runtime'lar ekranindan {runtime} kurun, sonra tekrar deneyin.",
        "en": "This MCP requires {runtime}, but it was not found. Install {runtime} from Settings > Runtimes, then try again.",
    },
    "aiconfig.backup_invalid": {
        "tr": "Yedek yapilandirma dosyasi gecersiz; geri yuklenmedi",
        "en": "The backup configuration is invalid and was not restored",
    },
    "aiconfig.unknown_client": {
        "tr": "Bilinmeyen AI istemcisi: {client}",
        "en": "Unknown AI client: {client}",
    },
    "aiconfig.invalid_toml": {
        "tr": "Degisiklik gecerli TOML uretmedi; dosya korunuyor: {path}",
        "en": "The change did not produce valid TOML; preserving file: {path}",
    },
    "aiconfig.invalid_servers": {
        "tr": "{path} icindeki {servers_key} bir nesne degil; dosya korunuyor",
        "en": "{servers_key} in {path} is not an object; preserving file",
    },
    "installer.operation_in_progress": {
        "tr": "{mcp_id} icin baska bir kurulum, guncelleme veya kaldirma islemi zaten suruyor.",
        "en": "Another install, update, or removal operation is already running for {mcp_id}.",
    },
    "installer.already_installed": {
        "tr": "MCP zaten kurulu: {mcp_id}. Guncelle, Onar veya Yeniden Kur islemini kullanin.",
        "en": "MCP is already installed: {mcp_id}. Use Update, Repair, or Reinstall.",
    },
    "installer.uninstall_incomplete": {
        "tr": "MCP dosyalari tamamen kaldirilamadi; kurulum kaydi korundu: {path}",
        "en": "The MCP files could not be removed completely; the installation record was preserved: {path}",
    },
    "installer.target_inside_root": {
        "tr": "Yeni dizin mevcut kurulum dizininin icinde olamaz",
        "en": "The new directory cannot be inside the current install directory",
    },
    # -- installer.py: kurulum hatasi gerekce/faz metinleri --
    "installer.fail_untrusted_mount": {
        "tr": ("Python sanal ortami olusturuldu ancak uv, venv Python "
               "yorumlayicisini dogrulayamadi (Windows guvenilmeyen baglama "
               "noktasi). Sorun surerse veri dizinini yerel bir diske "
               "tasiyin"),
        "en": ("The Python virtual environment was created, but uv could not "
               "verify the venv interpreter (Windows untrusted mount point). "
               "If the problem persists, move the data directory to a local "
               "disk"),
    },
    "installer.fail_import_entry": {
        "tr": ("Python paketleri kuruldu ancak MCP giris noktasi import "
               "edilemedi; yayinlanan bagimlilik surumleri uyumsuz"),
        "en": ("Python packages were installed, but the MCP entry point "
               "could not be imported; the published dependency versions "
               "are incompatible"),
    },
    "installer.fail_node_gyp": {
        "tr": ("Node paketi native eklenti derliyor ancak Windows C++ "
               "derleme arac zinciri tamamlanamadi. Visual Studio Build "
               "Tools icinde 'Desktop development with C++', MSVC ve "
               "Windows SDK kurulmus olmali"),
        "en": ("The Node package builds a native addon, but the Windows C++ "
               "build toolchain is incomplete. Visual Studio Build Tools "
               "must include 'Desktop development with C++', MSVC and the "
               "Windows SDK"),
    },
    "installer.fail_npm_perm": {
        "tr": ("npm aday kurulum agacini tamamlayamadi; dosya kilidi veya "
               "izin hatasi olustu"),
        "en": ("npm could not complete the candidate install tree; a file "
               "lock or permission error occurred"),
    },
    "installer.fail_phase_dependency_install": {
        "tr": "Paket kurulumu tamamlanamadi",
        "en": "Package installation could not finish",
    },
    "installer.fail_phase_postinstall": {
        "tr": "Kurulum sonrasi hazirlik tamamlanamadi",
        "en": "Post-install preparation could not finish",
    },
    "installer.fail_phase_protocol_probe": {
        "tr": "MCP protokol dogrulamasi tamamlanamadi",
        "en": "MCP protocol verification could not finish",
    },
    "installer.fail_phase_activation": {
        "tr": "MCP kuruldu ancak baslatilamadi",
        "en": "The MCP was installed but could not be started",
    },
    "installer.fail_wrap": {
        "tr": ("{reason}. Kurulum etkinlestirilmedi; onceki calisan surum "
               "korundu. Ayrinti: {detail}"),
        "en": ("{reason}. The install was not activated; the previous "
               "working version was kept. Detail: {detail}"),
    },
    # -- app_update.py / update/verifier.py --
    "app_update.no_new_version": {
        "tr": "indirilebilir yeni surum yok",
        "en": "no new version is available to download",
    },
    "app_update.no_installer_url": {
        "tr": "latest.json installer URL icermiyor",
        "en": "latest.json does not contain an installer URL",
    },
    "app_update.installer_missing": {
        "tr": "indirilen installer bulunamadi",
        "en": "the downloaded installer was not found",
    },
    "app_update.sha256_mismatch": {
        "tr": "indirilen installer sha256 dogrulanamadi",
        "en": "the downloaded installer failed sha256 verification",
    },
    "app_update.sha256_required": {
        "tr": "guncelleme metadata'sinda gecerli SHA-256 yok",
        "en": "update metadata does not contain a valid SHA-256 checksum",
    },
    "app_update.signature_invalid": {
        "tr": "indirilen installer guvenilir bir Windows Authenticode imzasi tasimiyor",
        "en": "the downloaded installer does not have a trusted Windows Authenticode signature",
    },
    "app_update.check_failed_early": {
        "tr": "guncelleme kontrolu denenmeden basarisiz oldu",
        "en": "the update check failed before any attempt",
    },
    "app_update.download_failed_early": {
        "tr": "installer indirme denenmeden basarisiz oldu",
        "en": "the installer download failed before any attempt",
    },
    "app_update.install_in_progress": {
        "tr": "kurulum zaten suruyor",
        "en": "an install is already in progress",
    },
    "app_update.verify_failed": {
        "tr": "Guncelleme tamamlanamadi (surum {version}): {reason}",
        "en": "The update could not complete (version {version}): {reason}",
    },
    "app_update.helper_error": {
        "tr": "guncelleme bekleyicisi hata bildirdi: {error}",
        "en": "the update helper reported an error: {error}",
    },
    "app_update.installer_exit_nonzero": {
        "tr": ("installer {code} cikis koduyla sonlandi (0 disi kod: "
               "kurulum tamamlanmadi/iptal edildi)"),
        "en": ("the installer exited with code {code} (non-zero: the "
               "install did not complete or was cancelled)"),
    },
    "app_update.installer_exit_zero_stale": {
        "tr": ("installer 0 cikis koduyla bitti fakat calisan surum hedefe "
               "ulasmadi"),
        "en": ("the installer exited with code 0, but the running version "
               "did not reach the target"),
    },
    "app_update.result_missing": {
        "tr": ("surum degismedi (hedef {target}, calisan {current}); "
               "installer sonucu bildirilmedi"),
        "en": ("the version did not change (target {target}, running "
               "{current}); no installer result was reported"),
    },
    "installer.target_exists": {
        "tr": "Hedefte ayni adla klasor var: {path} - once temizleyin",
        "en": "A folder with the same name exists at the target: {path} - clear it first",
    },
    "installer.move_item_failed": {
        "tr": "'{name}' tasinamadi: {error}. Dosya baska bir uygulama tarafindan acik olabilir; kapatip tekrar deneyin.",
        "en": "'{name}' could not be moved: {error}. The file may be open in another application; close it and try again.",
    },
    # -- runtime.py --
    "runtime.process_not_running": {
        "tr": "{mcp_id}: surec calismiyor",
        "en": "{mcp_id}: process is not running",
    },
    "runtime.stopping": {
        "tr": "{mcp_id}: durduruluyor; baslatma su anda yapilamaz",
        "en": "{mcp_id}: is stopping and cannot be started right now",
    },
    "runtime.request_timeout": {
        "tr": "{mcp_id}: {method} {timeout:g} saniyede yanit vermedi{suffix}",
        "en": "{mcp_id}: {method} did not respond within {timeout:g} seconds{suffix}",
    },
    "runtime.request_failed": {
        "tr": "{mcp_id}: {method} gonderilemedi: {error}",
        "en": "{mcp_id}: {method} could not be sent: {error}",
    },
    "runtime.http_connection": {
        "tr": "{mcp_id}: HTTP baglanti hatasi: {reason}",
        "en": "{mcp_id}: HTTP connection error: {reason}",
    },
    "runtime.extension_recipe_missing": {
        "tr": "{extension}: install tarifi yok",
        "en": "{extension}: install recipe is missing",
    },
    "runtime.unknown_tool": {
        "tr": "{mcp_id}: bilinmeyen arac: {tool}",
        "en": "{mcp_id}: unknown tool: {tool}",
    },
    "runtime.mcp_error": {
        "tr": "MCP hatasi",
        "en": "MCP error",
    },
    "tunnel.invalid_hostname": {
        "tr": "Tunel alan adi gecerli bir DNS hostname olmali",
        "en": "Tunnel domain must be a valid DNS hostname",
    },
    "tunnel.invalid_port": {
        "tr": "Yerel tunel portu 1 ile 65535 arasinda olmali",
        "en": "Local tunnel port must be between 1 and 65535",
    },
    "tunnel.binary_too_large": {
        "tr": "Tunel binary'si izin verilen boyut sinirini asti",
        "en": "Tunnel binary exceeded the allowed size limit",
    },
    # -- sources.py --
    "sources.fields_must_be_objects": {
        "tr": "config_fields girdileri nesne olmali",
        "en": "config_fields entries must be objects",
    },
    "sources.field_key_required": {
        "tr": "Yapilandirma alani key icermeli",
        "en": "Configuration field must contain a key",
    },
    "sources.unknown_field_kind": {
        "tr": "Bilinmeyen yapilandirma alani turu: {kind}",
        "en": "Unknown configuration field type: {kind}",
    },
    "sources.duplicate_field": {
        "tr": "Yinelenen yapilandirma alani: {field_key}",
        "en": "Duplicate configuration field: {field_key}",
    },
    "sources.recipe_must_be_object": {
        "tr": "Kurulum tarifi nesne olmali",
        "en": "Install recipe must be an object",
    },
    "sources.recipe_field_type": {
        "tr": "Kurulum tarifindeki {field} alani gecersiz tipte",
        "en": "Install recipe field {field} has an invalid type",
    },
    # -- runtimes.py --
    "runtimes.unknown_recipe": {
        "tr": "Bilinmeyen kurulum tipi: {recipe_type}",
        "en": "Unknown install type: {recipe_type}",
    },
    "runtimes.windows_only": {
        "tr": "{name} yalniz Windows icindir",
        "en": "{name} is only available on Windows",
    },
    "runtimes.build_tools_install_windows": {
        "tr": "Build Tools kurulumu yalniz Windows icindir",
        "en": "Build Tools installation is only available on Windows",
    },
    "runtimes.install_cancelled": {
        "tr": "Kurulum kullanici tarafindan iptal edildi",
        "en": "Installation was cancelled by the user",
    },
    "runtimes.update_cancelled": {
        "tr": "Guncelleme kullanici tarafindan iptal edildi",
        "en": "Update was cancelled by the user",
    },
    "runtimes.build_tools_install_failed": {
        "tr": "Build Tools kurulumu basarisiz (kod {code}). Windows UAC onayi verildiginden emin olup tekrar deneyin.",
        "en": "Build Tools installation failed (code {code}). Make sure Windows UAC approval was granted, then try again.",
    },
    "runtimes.build_tools_update_failed": {
        "tr": "Build Tools guncellemesi basarisiz (kod {code}). Windows UAC onayi verildiginden emin olup tekrar deneyin.",
        "en": "Build Tools update failed (code {code}). Make sure Windows UAC approval was granted, then try again.",
    },
    "runtimes.build_tools_missing_update": {
        "tr": "Guncellenecek Build Tools kurulumu bulunamadi; once 'Indir ve Kur' ile kurun.",
        "en": "No Build Tools installation was found to update; install it with 'Download and Install' first.",
    },
    "runtimes.executable_missing": {
        "tr": "{runtime} bulunamadi. Ayarlar > Runtime'lar ekranindan yonetilen {runtime} kurulumunu baslatabilirsiniz.",
        "en": "{runtime} was not found. You can start the managed {runtime} installation from Settings > Runtimes.",
    },
    "runtimes.package_entry_missing": {
        "tr": "{package} kuruldu ancak yerel MCP calistirma girisi bulunamadi; agdan gecici calistirma yapilmadi. MCP'yi Onar ile temiz yeniden kurun.",
        "en": "{package} was installed but has no local runnable MCP entry; no network fallback was attempted. Use Repair to reinstall the MCP cleanly.",
    },
    "runtimes.node_engine_incompatible": {
        "tr": "{package} paketi Node '{spec}' istiyor; uyumlu yonetilen Node yok (mevcut major: {have}). Runtime Merkezi'nden uygun Node surumunu kurun.",
        "en": "Package {package} requires Node '{spec}', but no compatible managed Node is available (have major: {have}). Install the matching Node from Runtime Center.",
    },
    "runtimes.docker_missing": {
        "tr": "Docker bulunamadi. Docker Desktop kurulu ve calisir durumda olmali.",
        "en": "Docker was not found. Docker Desktop must be installed and running.",
    },
    "runtimes.archive_missing_files": {
        "tr": "Runtime arsivinde beklenen dosyalar eksik: {files}",
        "en": "Expected files are missing from the runtime archive: {files}",
    },
    "runtimes.archive_layout": {
        "tr": "Node arsivi beklenmeyen dizin yapisi iceriyor",
        "en": "The Node archive has an unexpected directory structure",
    },
    "runtimes.activation_no_executable": {
        "tr": "{runtime} runtime etkinlestirildi ancak calistirilabilir dosyalar kesfedilemedi",
        "en": "The {runtime} runtime was activated, but no executables were discovered",
    },
    "runtimes.uv_install_failed": {
        "tr": "Yonetilen uv runtime kurulumu tamamlanamadi",
        "en": "The managed uv runtime installation could not be completed",
    },
    # -- tunnel.py --
    "tunnel.macos_cloudflared": {
        "tr": "macOS icin: brew install cloudflared (otomatik indirme sonraki surumde)",
        "en": "On macOS: brew install cloudflared (automatic download is planned for a later version)",
    },
    "tunnel.binary_missing": {
        "tr": "{name} bulunamadi. 'Indir' butonuyla yonetilen dizine kurabilirsiniz ({size}).",
        "en": "{name} was not found. Install it into the managed directory with the 'Download' button ({size}).",
    },
    "tunnel.cloudflare_hostname": {
        "tr": "Cloudflare sabit URL icin hostname gerekli: Zero Trust > Networks > Tunnels'taki Public Hostname'i Runtime Merkezi > Gelismis bolumune girin.",
        "en": "A hostname is required for a fixed Cloudflare URL. Enter the Public Hostname from Zero Trust > Networks > Tunnels under Runtime Center > Advanced.",
    },
    "tunnel.cloudflare_token": {
        "tr": "cloudflared: tunnel token gecersiz. Zero Trust > Networks > Tunnels'tan token'i yeniden kopyalayip Runtime Merkezi > Gelismis bolumune yapistirin.",
        "en": "cloudflared: invalid tunnel token. Copy the token again from Zero Trust > Networks > Tunnels and paste it under Runtime Center > Advanced.",
    },
    "tunnel.ngrok_token_required": {
        "tr": "ngrok icin authtoken gerekli: dashboard.ngrok.com > Your Authtoken'i kopyalayip Runtime Merkezi > Gelismis bolumune yapistirin.",
        "en": "ngrok requires an authtoken. Copy it from dashboard.ngrok.com > Your Authtoken and paste it under Runtime Center > Advanced.",
    },
    "tunnel.ngrok_token": {
        "tr": "ngrok: authtoken gecersiz. Runtime Merkezi > Gelismis bolumundeki token'i kontrol edin.",
        "en": "ngrok: invalid authtoken. Check the token under Runtime Center > Advanced.",
    },
    "tunnel.unexpected_exit": {
        "tr": "{name} beklenmedik sekilde kapandi. Son cikti: {output}",
        "en": "{name} exited unexpectedly. Last output: {output}",
    },
    "tunnel.no_output": {
        "tr": "cikti yok",
        "en": "no output",
    },
    "tunnel.ngrok_session_limit": {
        "tr": "ngrok: hesabinizda zaten acik bir oturum var (ucretsiz planda 1 eszamanli tunel). Eski oturum kapaninca tekrar deneyin - dashboard.ngrok.com > Agents'tan da sonlandirabilirsiniz.",
        "en": "ngrok: your account already has an active session (the free plan allows one concurrent tunnel). Try again after it closes, or terminate it under dashboard.ngrok.com > Agents.",
    },
    "tunnel.ngrok_domain": {
        "tr": "ngrok: sabit alan adi reddedildi. Runtime Merkezi > Gelismis bolumundeki alan adi, dashboard.ngrok.com > Domains'te size ayrilmis adresle birebir ayni olmali (or. xxx.ngrok-free.app).",
        "en": "ngrok: the reserved domain was rejected. The domain under Runtime Center > Advanced must exactly match the address assigned under dashboard.ngrok.com > Domains (for example, xxx.ngrok-free.app).",
    },
}


def translate(key: str, lang: str, **kw) -> str:
    """Belirli bir dilde mesaj uret (global aktif dili DEGISTIRMEDEN).

    Sunucu, bir istek icin aktif global dilden bagimsiz olarak (or. panele
    enjekte edilecek metinler) belirli dilde ceviri uretebilmeli."""
    entry = MESSAGES.get(key)
    if entry is None:
        text = key
    else:
        text = entry.get(lang) or entry.get(DEFAULT_LANG) or key
    if kw:
        try:
            text = text.format(**kw)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def t(key: str, **kw) -> str:
    """Aktif dile gore mesaj uret; eksikse tr'ye, o da yoksa key'e duser."""
    return translate(key, _lang, **kw)
