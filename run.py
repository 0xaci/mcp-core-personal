"""MCP-CORE Personal başlatıcı.

Kullanım:
    python run.py [--port 8787] [--no-browser]

İlk açılış: core başlar → gateway local başlar → MCP dizini
oluşturulur → boş MCP listesi; GUI "MCP Ara"ya yönlendirir.
"""

import argparse
import asyncio
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import cast

# Windows konsolu cp1252 olabilir; Turkce cikti icin UTF-8'e zorla.
# (--noconsole EXE'de stdout/stderr None'dir; o yuzden korumali.)
for stream in (sys.stdout, sys.stderr):
    if stream is not None and hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")


def say(*parts) -> None:
    """Konsol varsa yaz; penceresiz EXE'de sessizce gec.

    KRITIK: .NET launcher backend'i child process baslattiginda stdout
    cp1252 (Windows konsol) olarak miras alinabilir; Turkce karakter (ı/Ç)
    UnicodeEncodeError ile BACKEND'I COKERTIR. say() bir tanilama ciktisidir;
    hicbir kodlama hatasi uygulamayi durdurmamalidir -> hata yutulur."""
    if sys.stdout is None:
        return
    try:
        print(*parts)
    except (UnicodeEncodeError, OSError, ValueError):
        try:
            text = " ".join(str(p) for p in parts)
            sys.stdout.write(text.encode("ascii", "replace").decode("ascii"))
            sys.stdout.write("\n")
        except Exception:
            pass

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcpcore import build_app
from mcpcore import paths
from mcpcore import i18n
from mcpcore.appmeta import APP_NAME, APP_VERSION, WINDOWS_MUTEX_NAME
from mcpcore.desktop import browser as desktop_browser
from mcpcore.desktop import instance as desktop_instance
from mcpcore.desktop import ipc as desktop_ipc
from mcpcore.desktop import launcher as desktop_launcher
from mcpcore.desktop import startup as desktop_startup
from mcpcore.desktop.app_shell import AppShell
from mcpcore.desktop.single_instance import SingleInstanceGuard
from mcpcore.modules.tray import TrayManager
from mcpcore.modules.gateway import GatewayModule
from mcpcore.modules.state import StateModule

_singleton_guard: SingleInstanceGuard | None = None


def _request_desktop_show(url: str) -> bool:
    """Calisan ornegin native penceresini one getir (ikinci acilis akisi)."""
    if not url:
        return False
    import json as _json
    import urllib.request
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/api/desktop/show", data=b"{}", method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = _json.loads(resp.read() or b"{}")
            return bool(data.get("ok"))
    except Exception:
        return False


def set_windows_app_id() -> None:
    """Windows taskbar'i tek bir uygulama kimligi altinda grupla.

    AppUserModelID, Windows'un calisan pencereyi Baslat menusu kisayoluna
    (ayni AppUserModelID + ikon) baglayip TASKBAR IKONUNU belirledigi anahtardir.
    TEK kaynak ``WINDOWS_APP_USER_MODEL_ID`` kullanilir; app_shell ve installer
    kisayolu da AYNISINI kullanir (tutarsizlik taskbar ikonunu bozar)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from mcpcore.appmeta import WINDOWS_APP_USER_MODEL_ID
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            WINDOWS_APP_USER_MODEL_ID)
    except Exception:
        pass


def load_language() -> bool:
    """Acilista kayitli dili yukle — erken hatalar dogru dilde olsun.

    State DB'yi dogrudan okur (modul henuz baslamadan); yoksa varsayilan tr.
    """
    try:
        import json as _json
        import sqlite3
        db = paths.home() / "history" / "core.db"
        if not db.exists():
            return False
        con = sqlite3.connect(str(db))
        try:
            row = con.execute(
                "SELECT v FROM kv WHERE ns='settings' AND k='language'"
            ).fetchone()
        finally:
            con.close()
        if row:
            i18n.set_language(i18n.normalize(_json.loads(row[0])))
            return True
    except Exception:
        pass
    return False


def stored_browser_mode() -> desktop_browser.BrowserMode | None:
    """Kayitli tarayici secimini (settings/browser_mode) DB'den OKU (read-only).

    Uygulama henuz baslamadan (mevcut ornek paneli acma yolu) veya kernel
    disinda gerekir. Calisan ornek DB'yi WAL ile acik tutar; salt-okunur
    baglanti son commit'lenen degeri gorur. Hata/yoksa None."""
    try:
        import json as _json
        import sqlite3
        db = paths.home() / "history" / "core.db"
        if not db.exists():
            return None
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        try:
            row = con.execute(
                "SELECT v FROM kv WHERE ns='settings' AND k='browser_mode'"
            ).fetchone()
        finally:
            con.close()
        value = _json.loads(row[0]) if row and row[0] else None
        if value not in {
            "native-webview", "default", "edge-app", "chrome-app",
            "firefox-browser", "default-browser",
        }:
            return None
        return cast(desktop_browser.BrowserMode, value)
    except Exception:
        return None


def pick_port(preferred: int, host: str = "127.0.0.1") -> int:
    """Tercih edilen port doluysa sonraki bos portu sec (8787-8797)."""
    import socket
    for candidate in [preferred] + [preferred + i for i in range(1, 11)]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, candidate))
            return candidate
        except OSError:
            continue
    raise SystemExit(i18n.t("run.no_port", lo=preferred, hi=preferred + 10))


def existing_panel(port: int, timeout: float = 2.0) -> bool:
    """Portu tutan sey calisan bir MCP-CORE paneli mi?

    Ikinci kopya acmak ayni ana dizin uzerinde yarisa yol acar (kilitli
    dosyalar, cifte MCP surecleri, kafa karistiran cift panel); bunun
    yerine kullanici mevcut panele yonlendirilir.
    """
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/overview", timeout=timeout) as resp:
            return "gateway" in json.loads(resp.read())
    except Exception:
        return False


def find_existing_panel(preferred: int, timeout: float = 2.0) -> int | None:
    # Portlar bagimsiz localhost probe'laridir. Seri 11 * timeout taramasi;
    # eski bir instance yokken acilis/purge'u gereksiz yere saniyelerce
    # bekletiyordu. map sonuc sirasi aday sirasi oldugu icin en dusuk eslesen
    # portu secme davranisi korunur.
    from concurrent.futures import ThreadPoolExecutor
    candidates = [preferred] + [preferred + i for i in range(1, 11)]
    with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        matches = list(pool.map(
            lambda port: existing_panel(port, timeout=timeout), candidates))
    for candidate, matched in zip(candidates, matches):
        if matched:
            return candidate
    return None


def setup_logging(root) -> None:
    """Konsola (varsa) + her zaman logs/app.log dosyasina yaz.

    Penceresiz EXE'de konsol yoktur; sorun teshisi dosyadan yapilir.
    """
    handlers: list[logging.Handler] = [
        logging.FileHandler(root / "logs" / "app.log", encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S", handlers=handlers)


def create_app_mutex() -> None:
    """Adli mutex olustur — Inno Setup 'AppMutex' ile eslesir.

    Kurulum/kaldirma sihirbazi calisan ornegi bu mutex'le tespit edip
    kullaniciyi uyarabilir/kapatabilir. Handle bilincli kapatilmaz; surec
    yasadikca mutex durur, surec olunce OS otomatik serbest birakir.
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, WINDOWS_MUTEX_NAME)
    except Exception:
        pass


async def main(port: int = 8787, open_browser: bool = True,
               lang: str | None = None, host: str = "127.0.0.1",
               browser_mode: desktop_browser.BrowserMode = "default",
               shell_box: dict | None = None,
               shell_ready: "threading.Event | None" = None,
               desktop_mode: bool = False,
               force_show: bool = False) -> None:
    # desktop_mode: .NET WebView2 shell bu process'i backend
    # olarak baslatir. Bu modda Python TARAYICI/native pencere/tray ACMAZ; yalniz
    # gateway + MCP runtime servis eder. Tray ve pencere yasam dongusu .NET
    # shell tarafindadir. Lock dosyasi + /api/desktop/* yine yazilir.
    # shell_box/shell_ready: cli() native modda asyncio'yu ARKA thread'de
    # calistirir; pywebview olay dongusu ANA thread'de olmalidir. main()
    # olusturulan AppShell'i shell_box'a koyup shell_ready'yi set eder; cli ana
    # thread'de run_blocking() cagirir. Erken cikislarda da set edilir.
    def _signal_shell(sh=None) -> None:
        if shell_box is not None:
            shell_box["shell"] = sh
        if shell_ready is not None:
            shell_ready.set()
    if desktop_mode:
        open_browser = False   # .NET shell dashboard'i kendi yukler
    set_windows_app_id()
    create_app_mutex()
    stored_language = load_language()
    if not stored_language and lang:
        i18n.set_language(i18n.normalize(lang))
    root = paths.ensure_layout()
    existing = desktop_instance.existing_instance()
    if existing:
        url = str(existing.get("dashboard_url") or "")
        say(f"{APP_NAME} zaten calisiyor: {url}")
        # ikinci acilis YENI process baslatmaz; mevcut
        # native pencereyi one getirir, olmazsa tarayicida acar.
        shown = _request_desktop_show(url)
        if open_browser and url and not shown:
            desktop_browser.open_dashboard(
                url, stored_browser_mode() or browser_mode)
        return
    # tek-instance garantisi atomik SingleInstanceGuard
    # (Windows named mutex + cok-platform dosya kilidi). app.lock.json yalniz
    # metadata. acquire_instance_lock yerine guard kullanilir.
    global _singleton_guard
    _singleton_guard = SingleInstanceGuard()
    if not _singleton_guard.acquire():
        current = find_existing_panel(port)
        if current is not None:
            url = f"http://127.0.0.1:{current}/"
            say(f"{APP_NAME} zaten calisiyor: {url}")
            shown = _request_desktop_show(url)
            if open_browser and not shown:
                desktop_browser.open_dashboard(
                    url, stored_browser_mode() or browser_mode)
        else:
            say(f"{APP_NAME} zaten baslatiliyor; birkac saniye sonra "
                "paneli yeniden acmayi deneyin.")
        return
    setup_logging(root)
    actual = pick_port(port, host=host)
    if actual != port:
        if existing_panel(port):
            url = f"http://127.0.0.1:{port}/"
            say(f"MCP-CORE zaten çalışıyor: {url} — mevcut panel açılıyor.")
            logging.getLogger("mcpcore").info(
                "Ikinci kopya engellendi; mevcut panel: %s", url)
            if open_browser:
                desktop_browser.open_dashboard(
                    url, stored_browser_mode() or browser_mode)
            return
        say(f"Not: {port} portu dolu, {actual} kullanılıyor.")
    port = actual
    app = build_app(host=host, port=port)
    await app.start()

    # Setup'tan gelen --lang: ilk acilis varsayilani olarak kaydedilir
    # (kullanici GUI'den degistirmediyse). Sonraki acilislarda ayar okunur.
    state = app.get_module("state", StateModule)
    if lang:
        if state.get("settings", "language") is None:
            state.set("settings", "language", lang)
        i18n.set_language(i18n.normalize(state.get("settings", "language", "tr")))

    browser_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{browser_host}:{port}/"
    gateway = app.get_module("gateway", GatewayModule)
    local_url = gateway.local_url or f"http://localhost:{port}/mcp"
    desktop_instance.write_lock(port=port, local_url=local_url,
                                dashboard_url=url)

    # GUNCEL secili tarayici: kullanici Ayarlar'da degistirince (settings/
    # browser_mode) yeniden baslatmadan etkili olsun diye HER acilista canli
    # okunur; ayar yoksa baslangic moduna duser.
    def current_browser_mode() -> desktop_browser.BrowserMode:
        saved = state.get("settings", "browser_mode") if state else None
        if saved in {
            "native-webview", "default", "edge-app", "chrome-app",
            "firefox-browser", "default-browser",
        }:
            return cast(desktop_browser.BrowserMode, saved)
        return browser_mode

    # tray yasam dongusu TrayManager cephesi uzerinden yonetilir
    # (tek kaynak desktop/tray.py; bkz. mcpcore/modules/tray.py).
    # desktop_mode: tray .NET shell tarafinda yonetilir;
    # Python pystray ACILMAZ (tek tray garantisi).
    tray = None
    if not desktop_mode:
        tray = TrayManager(url, browser_mode=browser_mode,
                           browser_mode_provider=current_browser_mode)
        tray.start()
    say()
    say("=" * 56)
    say(f"  {APP_NAME} hazir")
    say(f"  Panel       : {url}")
    say(f"  Gateway URL : http://localhost:{port}/mcp")
    say(f"  Ana dizin   : {root}")
    say("  Çıkış: paneldeki ⏻ Çıkış butonu (veya Ctrl+C)")
    say("=" * 56)
    say()
    # baslangic karari ayarlari GERCEKTEN uygular
    # (open_dashboard_on_start / start_minimized_to_tray / restore_last_page).
    # browser_mode=native-webview + pywebview varsa native pencere; yoksa
    # otomatik tarayici fallback. Karar saf fonksiyonda (desktop/startup.py).
    settings = state.items("settings") if state else {}
    first_run_done = bool(
        (state.items("first_run") if state else {}).get("completed_at"))
    decision = desktop_startup.decide_startup(
        settings, first_run=not first_run_done, cli_open=open_browser,
        force_show=force_show)

    # desktop_mode: native pencere/tarayici acma — .NET WebView2 shell dashboard'i
    # kendi yukler. Yalniz gateway + lock + /api/desktop/* aktif kalir.
    if desktop_mode:
        _signal_shell(None)
        say("  Mod         : desktop-backend (.NET WebView2 shell yonetir)")
        try:
            await app.run_forever()
        finally:
            desktop_instance.clear_lock_if_pid()
            if _singleton_guard is not None:
                _singleton_guard.release()
        return

    icon = Path(__file__).resolve().parent / "assets" / "icon.ico"
    app_shell = AppShell(url, title=APP_NAME,
                         icon_path=icon if icon.exists() else None,
                         fallback_mode=current_browser_mode())
    # Native pencere YALNIZ cli() native yolunu sectiyse acilir: pywebview olay
    # dongusu (run_blocking) yalniz o yolda ANA thread'de calisir. shell_box,
    # cli tarafindan SADECE native yolda (mode=native-webview + pywebview +
    # --background degil) verilir. Aksi halde (edge-app/chrome secimi, background,
    # pywebview yok) native'i KAPAT -> show() tarayici fallback'i kullanir;
    # boylece olay dongusu olmayan yetim/gizli pencere olusmaz.
    if shell_box is None:
        app_shell.native = False
    desktop_ipc.register_app_shell(app_shell)
    # Native: pencere olusturulur (gizli/gorunur); fallback: gosterilecekse
    # tarayicida acilir. start_minimized_to_tray -> pencere gosterilmez.
    app_shell.start(show=bool(decision["show_window"]))
    # Native pencere olay dongusu ANA thread'de calismalidir; cli() bu asyncio
    # gorevini arka thread'de calistirir ve shell hazir olunca run_blocking'i
    # ana thread'de cagirir. (Fallback modda shell_box bos kalir, etkisiz.)
    _signal_shell(app_shell)
    say(f"  Mod         : {app_shell.window_state().get('mode')} "
        f"(pencere: {'acik' if decision['show_window'] else 'tray'})")
    try:
        await app.run_forever()
    finally:
        try:
            app_shell.quit()
        except Exception:
            logging.getLogger("mcpcore").debug("app_shell.quit hata",
                                               exc_info=True)
        desktop_ipc.clear()
        if tray is not None:
            tray.stop()
        desktop_instance.clear_lock_if_pid()
        if _singleton_guard is not None:
            _singleton_guard.release()


# ==========================================================================
# Kaldirma (--purge): kalintisiz silmenin cekirdegi. Inno Setup uninstaller
# dosyalari silmeden ONCE bu modu cagirir; tum yol mantigini (tasinmis veri
# dizini, baska diske tasinmis mcps, dis AI istemci config'leri) yalniz EXE
# bildigi icin temizlik burada yapilir. Penceresiz EXE'de konsol olmadigindan
# her adim %TEMP%\mcp-core-purge.log dosyasina yazilir. HER ZAMAN exit 0:
# uninstaller takilmasin, hatalar yalniz loglanir.
# ==========================================================================
def _plog(logf, msg: str) -> None:
    stamp = __import__("time").strftime("%H:%M:%S")
    try:
        logf.write(f"{stamp}  {msg}\n")
        logf.flush()
    except Exception:
        pass
    say(msg)


def _sweep_processes(needle: str, logf) -> None:
    """Veri kokunu komut satirinda tasiyan surecleri oldur (Windows).

    Kapsam guvenligi: yalniz bu yolu tasiyan surecler + (frozen ise) ayni
    isimli app surecleri eslesir; KENDI PID haric tutulur. Sistemdeki diger
    node/python sureclerine dokunulmaz. runtime._sweep_by_path deseninin
    bagimsiz kopyasi (purge mcpcore runtime'ina bagimli olmasin diye).
    """
    if os.name != "nt":
        return
    import subprocess
    pid = os.getpid()
    safe = needle.replace("'", "''")
    blocks = [
        "Get-CimInstance Win32_Process | Where-Object { "
        f"$_.CommandLine -like '*{safe}*' -and $_.ProcessId -ne {pid} "
        "} | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force "
        "-ErrorAction Stop } catch {} }"
    ]
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).name.replace("'", "''")
        blocks.append(
            "Get-CimInstance Win32_Process | Where-Object { "
            f"$_.Name -eq '{exe}' -and $_.ProcessId -ne {pid} "
            "} | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force "
            "-ErrorAction Stop } catch {} }")
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "; ".join(blocks)],
            capture_output=True, timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _plog(logf, "Artik surecler suprildi.")
    except Exception as exc:
        _plog(logf, f"Surec supurme hatasi: {exc}")


def _stop_running_instance(logf) -> None:
    """Calisan paneli durdur: /api/shutdown -> bekle -> cocuk surec supurme."""
    import urllib.request
    # Yeni surumlerde lock kaydi dogrudan gercek dinamik portu verir. Yalniz
    # eski/bozuk kayitlarda legacy 8787-8797 taramasina dus; purge yolunda her
    # porta 2 sn beklemek temiz makinada ~22 sn gereksiz gecikme uretiyordu.
    record = desktop_instance.existing_instance()
    found = (int(str(record.get("port")))
             if record and record.get("port") else None)
    if found is None:
        found = find_existing_panel(8787, timeout=0.15)
    if found is not None:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{found}/api/shutdown", data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
            _plog(logf, f"Panel kapatma istegi gonderildi (port {found}).")
        except Exception as exc:
            _plog(logf, f"Panel kapatma istegi basarisiz: {exc}")
        import time
        for _ in range(24):   # surecin gercekten kapanmasi icin ~6 sn
            if find_existing_panel(8787) is None:
                break
            time.sleep(0.25)
    else:
        _plog(logf, "Calisan panel bulunamadi.")
    try:
        needle = str(paths.home())
    except Exception:
        needle = str(paths.default_home())
    _sweep_processes(needle, logf)


def _safe_external_mcps_root(value: object, home: Path) -> Path | None:
    """Return a custom MCP root only when it is a bounded non-root path."""
    if not isinstance(value, str) or not value.strip():
        return None
    target = Path(value).expanduser().resolve()
    anchor = Path(target.anchor).resolve() if target.anchor else target
    if target == anchor or target == home.resolve():
        return None
    try:
        target.relative_to(home.resolve())
        return None
    except ValueError:
        return target


def _moved_mcps_dir(home: Path, logf) -> Path | None:
    """Tasinmis mcps dizinini SQLite'tan oku; ev DISINDA ise dondur."""
    db = home / "history" / "core.db"
    if not db.exists():
        return None
    try:
        import json as _json
        import sqlite3
        con = sqlite3.connect(str(db))
        try:
            row = con.execute(
                "SELECT v FROM kv WHERE ns='settings' AND k='mcps_dir'"
            ).fetchone()
        finally:
            con.close()
        if not row:
            return None
        value = _json.loads(row[0])
        target = _safe_external_mcps_root(value, home)
        if target is None and value:
            _plog(logf, f"Guvenli olmayan mcps_dir atlandi: {value}")
        return target
    except Exception as exc:
        _plog(logf, f"mcps_dir okunamadi: {exc}")
        return None


def _delete_tree(target: Path, logf) -> bool:
    """Agaci sil; Windows kilidi/salt-okunur dosya icin tekrar dene."""
    import time
    if not target.exists():
        _plog(logf, f"Yok (atlandi): {target}")
        return True
    from mcpcore.modules.installer import _rmtree_force
    for attempt in range(8):
        try:
            _rmtree_force(target)
        except Exception as exc:
            _plog(logf, f"Silme denemesi {attempt + 1} hata: {exc}")
        if not target.exists():
            _plog(logf, f"Silindi: {target}")
            return True
        time.sleep(0.5 + attempt * 0.5)
    _plog(logf, f"UYARI: tam silinemedi (kilitli olabilir): {target}")
    return False


def _delete_external_mcps_root(target: Path, logf) -> bool:
    """Delete only manifest-owned MCP directories from a custom root.

    A user may later place unrelated files beside MCP installations. Full
    uninstall must preserve those files and must never recursively delete the
    selected container (especially a drive root from a legacy database).
    """
    import json as _json
    if not target.is_dir() or target.is_symlink():
        return not target.exists()
    ok = True
    for child in list(target.iterdir()):
        manifest_path = child / "manifest.json"
        if not child.is_dir() or child.is_symlink() or not manifest_path.is_file():
            _plog(logf, f"Ilgisiz oğe korundu: {child}")
            continue
        try:
            manifest = _json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if not isinstance(manifest, dict) or manifest.get("id") != child.name:
                raise ValueError("manifest kimligi dizinle eslesmiyor")
            paths.validate_mcp_id(child.name)
        except Exception as exc:
            _plog(logf, f"Gecersiz MCP dizini korundu: {child} ({exc})")
            continue
        ok = _delete_tree(child, logf) and ok
    try:
        if target.exists() and not any(target.iterdir()):
            target.rmdir()
            _plog(logf, f"Bos MCP koku kaldirildi: {target}")
    except OSError as exc:
        _plog(logf, f"Bos MCP koku kaldirilamadi: {exc}")
        ok = False
    return ok


def do_purge(keep_data: bool) -> int:
    import tempfile
    import time
    log_path = Path(tempfile.gettempdir()) / "mcp-core-purge.log"
    try:
        logf = open(log_path, "a", encoding="utf-8")
    except Exception:
        logf = None
    try:
        _plog(logf, "=" * 50)
        _plog(logf, f"MCP-CORE purge basladi "
                    f"(keep_data={keep_data}) "
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')}")
        # 1) calisan ornegi durdur (her iki modda da)
        _stop_running_instance(logf)
        if keep_data:
            _plog(logf, "keep_data=True: veri ve AI baglantilari korunuyor.")
            _plog(logf, "Purge tamamlandi (yalniz surecler durduruldu).")
            return 0
        # 2) dis AI istemci config temizligi
        purge_ok = True
        try:
            from mcpcore.modules import aiconfig
            cleaned = aiconfig.purge_all_clients()
            _plog(logf, "AI istemci config temizlendi: "
                        + (", ".join(cleaned) if cleaned else "degisiklik yok"))
        except Exception as exc:
            _plog(logf, f"AI config temizligi hatasi: {exc}")
            purge_ok = False
        # 3) gercek veri kokunu coz (MCPCORE_HOME + yonlendirme dosyasi)
        try:
            home = paths.home()
        except Exception as exc:
            _plog(logf, f"Veri koku cozulemedi, varsayilan kullanilir: {exc}")
            home = paths.default_home()
        _plog(logf, f"Veri koku: {home}")
        # 4) baska diske tasinmis mcps dizinini bul
        moved = _moved_mcps_dir(home, logf)
        if moved is not None:
            _plog(logf, f"Tasinmis mcps dizini: {moved}")
        # 4b) PAYLASILAN makine koku (runtime + runtimes) home'dan AYRI bir
        #     konumdaysa (gercek kurulumda %PROGRAMDATA%\MCP-CORE Personal) onu da
        #     sil — aksi halde yuzlerce MB runtime yetim kalir (kalintisiz
        #     kaldirma bozulur).
        machine = None
        try:
            machine_home = paths.machine_data_home().resolve()
            if machine_home != home.resolve():
                machine = machine_home
                _plog(logf, f"Paylasilan runtime koku: {machine}")
        except Exception as exc:
            _plog(logf, f"Paylasilan runtime koku cozulemedi: {exc}")
        # 5) sil: once tasinmis mcps, sonra veri koku, sonra paylasilan runtime'lar
        if moved is not None:
            purge_ok = _delete_external_mcps_root(moved, logf) and purge_ok
        targets = [home]
        if machine is not None:
            targets.append(machine)
        for target in targets:
            purge_ok = _delete_tree(target, logf) and purge_ok
        # yonlendirme isaret dosyasini ve bosalan varsayilan dizini temizle
        try:
            redirect = paths.default_home() / paths.REDIRECT_FILE
            if redirect.exists():
                redirect.unlink()
                _plog(logf, f"Yonlendirme dosyasi silindi: {redirect}")
            default_home = paths.default_home()
            if default_home.exists() and not any(default_home.iterdir()):
                default_home.rmdir()
                _plog(logf, f"Bos varsayilan dizin kaldirildi: {default_home}")
        except Exception as exc:
            _plog(logf, f"Yonlendirme temizligi hatasi: {exc}")
        _plog(logf, "Purge tamamlandi." if purge_ok
              else "Purge eksik tamamlandi; ayrinti icin loga bakin.")
        return 0 if purge_ok else 1
    except Exception as exc:
        _plog(logf, f"Purge beklenmeyen hata: {exc}")
        return 1
    finally:
        if logf is not None:
            try:
                logf.close()
            except Exception:
                pass


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", action="store_true",
                        help="Surumu yazdir ve cik.")
    # Penceresiz (--noconsole) EXE'de sys.stdout None'dir; `--version` ciktisi
    # bos kalir ve build smoke testi calismaz. `--version-file` surumu dosyaya
    # yazar; build scriptleri bu dosyadan dogrular. Gizli (yalniz build icin).
    parser.add_argument("--version-file", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--open", action="store_true",
                        help="Paneli ac; uygulama calismiyorsa baslat.")
    parser.add_argument("--background", action="store_true",
                        help="Uygulamayi tarayici acmadan baslat.")
    parser.add_argument(
        "--desktop-mode", action="store_true",
        help="Backend-only modu: .NET WebView2 shell bu "
             "process'i baslatir; Python tarayici/native pencere/tray ACMAZ, "
             "yalniz gateway + MCP runtime servis eder.")
    parser.add_argument("--quit", action="store_true",
                        help="Calisan uygulamayi temiz sekilde kapat.")
    parser.add_argument("--restart", action="store_true",
                        help="Calisan uygulamayi kapatip yeniden baslat.")
    parser.add_argument("--status", action="store_true",
                        help="Calisan uygulama durumunu yazdir.")
    parser.add_argument(
        "--host", default="127.0.0.1",
        help=("Internal development host. Default is 127.0.0.1; keep it local "
              "for normal personal use."))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--browser-mode",
        choices=["native-webview", "default", "edge-app", "chrome-app",
                 "firefox-browser", "default-browser"],
        default="native-webview",
        help="Panel acma modu (varsayilan: native-webview — "
             "pywebview varsa uygulama penceresi, yoksa otomatik tarayici "
             "fallback). Diger: Chrome/Edge app, Firefox veya normal tarayici.")
    parser.add_argument(
        "--lang", choices=["tr", "en"], default=None,
        help="Ilk acilis dili (Setup'tan gecirilir; GUI'den sonradan "
             "degistirilebilir). Verilmezse kayitli ayar ya da tr kullanilir.")
    parser.add_argument(
        "--purge", action="store_true",
        help="Kaldirma modu: calisan ornegi durdur, veriyi ve dis AI "
             "istemci baglantilarini kalintisiz temizle (uninstaller cagirir).")
    parser.add_argument(
        "--keep-data", action="store_true",
        help="--purge ile birlikte: yalniz surecleri durdur, veriyi ve AI "
             "baglantilarini KORU.")
    args = parser.parse_args(argv)
    if args.version:
        say(f"{APP_NAME} {APP_VERSION}")
        return 0
    if args.version_file:
        # Penceresiz EXE icin konsol-bagimsiz surum raporu (build smoke testi).
        Path(args.version_file).write_text(
            f"{APP_NAME} {APP_VERSION}\n", encoding="utf-8")
        return 0
    if args.purge:
        return do_purge(args.keep_data)
    paths.ensure_layout()
    if args.status:
        existing = desktop_instance.existing_instance()
        if existing:
            say(f"{APP_NAME}: calisiyor")
            say(f"Panel: {existing.get('dashboard_url')}")
            say(f"Port: {existing.get('port')}")
            say(f"PID: {existing.get('pid')}")
        else:
            found = find_existing_panel(args.port)
            if found is None:
                say(f"{APP_NAME}: calismiyor")
            else:
                say(f"{APP_NAME}: calisiyor")
                say(f"Panel: http://127.0.0.1:{found}/")
        return 0
    if args.quit:
        stopped = desktop_launcher.shutdown_existing()
        if not stopped:
            found = find_existing_panel(args.port)
            if found is not None:
                stopped = desktop_instance.request_shutdown(
                    f"http://127.0.0.1:{found}/")
        say(f"{APP_NAME}: {'kapatiliyor' if stopped else 'calisan ornek bulunamadi'}")
        return 0
    if args.restart:
        desktop_launcher.shutdown_existing()
        time.sleep(0.5)
    open_browser = not (args.no_browser or args.background or args.desktop_mode)
    # force_show: kullanici uygulamayi ACIKCA acti (kisayol/exe cift tiklama veya
    # --open) -> open_dashboard_on_start kapali olsa bile pencere acilmali. Yalniz
    # otostart (--background) ve --no-browser/--desktop-mode haric tutulur; boylece
    # cift tiklamada "hicbir sey acilmiyor" (yalniz tray) sorunu olmaz.
    force_show = open_browser
    effective_mode = stored_browser_mode() or args.browser_mode
    # Native pencere modu + pywebview kuruluysa: pywebview olay dongusu ANA
    # thread'de calismali; bu yuzden asyncio uygulamasini ARKA thread'de
    # calistirip pencereyi ana thread'de aciyoruz. Aksi (fallback) durumda
    # asyncio dogrudan ana thread'de (kanitlanmis akis) calisir.
    # desktop_mode: .NET shell dashboard'i kendi acar; Python native pencere
    # ACMAZ (pywebview yolu devre disi).
    use_native = (effective_mode == "native-webview" and AppShell.available()
                  and not args.background and not args.desktop_mode)
    kwargs = dict(port=args.port, open_browser=open_browser, lang=args.lang,
                  host=args.host, browser_mode=args.browser_mode,
                  desktop_mode=args.desktop_mode, force_show=force_show)
    try:
        if use_native:
            _run_with_native_window(kwargs)
        else:
            asyncio.run(main(**kwargs))
    except KeyboardInterrupt:
        say("\nKapatildi.")
    return 0


def _run_with_native_window(kwargs: dict) -> None:
    """asyncio uygulamasini arka thread'de calistir, native pencereyi ANA
    thread'de ac (pywebview ana-thread gereksinimi). Pencere kapaninca/gercek
    cikista asyncio gorevi de biter."""
    shell_box: dict = {}
    ready = threading.Event()

    def _bg() -> None:
        try:
            asyncio.run(main(shell_box=shell_box, shell_ready=ready, **kwargs))
        except KeyboardInterrupt:
            pass
        finally:
            ready.set()           # erken cikislarda da cli'yi cozer

    worker = threading.Thread(target=_bg, name="mcpcore-async", daemon=False)
    worker.start()
    ready.wait(timeout=60)
    shell = shell_box.get("shell")
    if shell is not None and getattr(shell, "native", False):
        # webview.start(): ANA thread, bloklar; pencere destroy edilince doner.
        shell.run_blocking()
        # run_blocking gercek cikis (quit) DEGIL de webview hatasiyla dondiyse
        # (or. WebView2 runtime yok) kullanici penceresiz kalmasin: tarayici
        # fallback'i ac; uygulama tray + gateway ile calismaya devam eder.
        if not getattr(shell, "_quitting", False):
            shell.open_in_browser()
    worker.join()


if __name__ == "__main__":
    sys.exit(cli())
