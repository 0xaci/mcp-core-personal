"""System tray integration for the Windows personal app shell."""

from __future__ import annotations

import logging
import os
import sys
import threading
import urllib.request
from pathlib import Path

from ..appmeta import APP_NAME
from ..i18n import t
from . import browser

logger = logging.getLogger("mcpcore.tray")


class TrayController:
    def __init__(self, icon) -> None:
        self.icon = icon
        self.thread: threading.Thread | None = None

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            logger.debug("Tray stop failed", exc_info=True)


def _asset_path(relative: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / relative


def _post_json(url: str, body: bytes = b"{}") -> bool:
    try:
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300
    except OSError:
        logger.debug("Tray API call failed: %s", url, exc_info=True)
        return False


def _desktop_show(url: str) -> bool:
    """POST /api/desktop/show; native pencere gercekten gosterildiyse True.

    available=False (native shell yok) ya da ok=False ise False doner ->
    cagiran tarayici fallback'ine duser."""
    import json
    try:
        req = urllib.request.Request(
            url, data=b"{}", method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read() or b"{}")
            return bool(data.get("ok") and data.get("available"))
    except (OSError, ValueError):
        logger.debug("Tray /api/desktop/show basarisiz: %s", url, exc_info=True)
        return False


def start_tray(
    dashboard_url: str,
    *,
    browser_mode: browser.BrowserMode = "default",
    browser_mode_provider=None,
) -> TrayController | None:
    """Start a background tray icon if desktop dependencies are available."""
    try:
        import pystray
        from PIL import Image
    except Exception as exc:
        logger.info("Tray icon could not start: %s", exc)
        return None

    api_base = dashboard_url.rstrip("/")

    def _current_mode() -> "browser.BrowserMode":
        # Her tiklamada GUNCEL secili tarayiciyi oku (Ayarlar'dan degisince
        # yeniden baslatmadan etkili olsun); provider yoksa sabit mod.
        if browser_mode_provider is not None:
            try:
                return browser_mode_provider() or browser_mode
            except Exception:
                logger.debug("browser_mode_provider hata", exc_info=True)
        return browser_mode

    def show_app(_icon=None, _item=None) -> None:
        # "Uygulamayi Ac" once NATIVE pencereyi one
        # getirir (/api/desktop/show -> AppShell.show); native yoksa/available
        # degilse tarayicida acar.
        if _desktop_show(f"{api_base}/api/desktop/show"):
            return
        browser.open_dashboard(dashboard_url, _current_mode())

    def open_in_browser(_icon=None, _item=None) -> None:
        # native pencereden BAGIMSIZ, dashboard'u secili
        # tarayicida ac (ayri menu ogesi).
        browser.open_dashboard(dashboard_url, _current_mode())

    def open_logs(_icon=None, _item=None) -> None:
        _post_json(f"{api_base}/api/desktop/open-logs")

    def restart_app(_icon=None, _item=None) -> None:
        # ayri DETACHED surec '--restart' ile baslatilir;
        # o surec calisan ornegi (bu tray dahil) temiz kapatip yeniden baslatir.
        try:
            import subprocess
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, "--restart"]
            else:
                root = Path(__file__).resolve().parents[2]
                cmd = [sys.executable, str(root / "run.py"), "--restart"]
            flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            subprocess.Popen(cmd, creationflags=flags, close_fds=True)
        except Exception:
            logger.warning("Yeniden baslatma baslatilamadi", exc_info=True)

    def quit_app(_icon=None, _item=None) -> None:
        if not _post_json(f"{api_base}/api/shutdown"):
            # Gateway askida ise surec kapanmiyordu; zorla temiz cikis.
            logger.warning("Quit: /api/shutdown yanit vermedi; zorla cikiliyor.")
            os._exit(0)

    image_path = next((
        path for path in (
            _asset_path("assets/icons/icon-256.png"),
            _asset_path("assets/app-icon-256.png"),
            _asset_path("assets/icons/icon-32.png"),
            _asset_path("assets/icon.ico"),
        ) if path.exists()
    ), _asset_path("assets/icon.ico"))
    image = Image.open(image_path)
    menu = pystray.Menu(
        pystray.MenuItem(t("tray.show_app"), show_app, default=True),
        pystray.MenuItem(t("tray.open_in_browser"), open_in_browser),
        pystray.MenuItem(t("tray.open_logs"), open_logs),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(t("tray.restart"), restart_app),
        pystray.MenuItem(t("tray.quit"), quit_app),
    )
    icon = pystray.Icon(APP_NAME, image, t("tray.running"), menu)
    controller = TrayController(icon)
    thread = threading.Thread(target=icon.run, name="mcpcore-tray", daemon=True)
    controller.thread = thread
    thread.start()
    logger.info("Tray icon started")
    return controller
