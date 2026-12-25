"""Tray yaşam döngüsü cephesi — ``TrayManager``.

Bu modül yeni tray mantığı içermez. Masaüstü katmanındaki yerleşik
implementasyonu (``mcpcore.desktop.tray`` + ``mcpcore.desktop.browser``)
plan uyumlu, sade bir arayüzle sarar:

    start()      -> tray icon'u başlatır (arka planda)
    stop()       -> tray icon'u kaldırır
    show_app()   -> dashboard'u varsayılan tarayıcıda açar ("Show App")
    quit_app()   -> uygulamayı graceful shutdown ile tamamen kapatır

Böylece ``modules/tray.py`` + ``TrayManager`` plan sözleşmesi karşılanırken
kod yinelenmez; tek kaynak ``desktop/tray.py`` olarak kalır. Masaüstü katmanı
lazy import edilir. Bu sayede katman bağımlılığı import zamanında oluşmaz ve
pystray/PIL gibi opsiyonel masaüstü bağımlılıkları yoksa bu modül yine de
import edilebilir.
"""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Optional, Protocol

from ..desktop.browser import BrowserMode

logger = logging.getLogger("mcpcore.tray")

_SHUTDOWN_ENDPOINT = "/api/shutdown"
_SHUTDOWN_TIMEOUT_SECONDS = 5.0


class _TrayController(Protocol):
    """``desktop.tray`` tarafından dönen controller için gerekli minimum arayüz."""

    def stop(self) -> None:
        """Tray icon'unu durdurur."""


class TrayManager:
    """Tray icon + Show App / Quit davranışının sade yöneticisi.

    Args:
        dashboard_url: Panelin yerel adresi. Örnek: ``http://127.0.0.1:8787/``.
        browser_mode: Dashboard açılırken kullanılacak varsayılan tarayıcı modu.
        browser_mode_provider: Verilirse, HER açılışta çağrılıp GÜNCEL tarayıcı
            modu okunur (kullanıcı Ayarlar'dan değiştirince yeniden başlatmadan
            etkili olsun diye). None ise sabit ``browser_mode`` kullanılır.
    """

    def __init__(self, dashboard_url: str, *,
                 browser_mode: BrowserMode = "default",
                 browser_mode_provider: Callable[[], BrowserMode] | None = None
                 ) -> None:
        self.dashboard_url = dashboard_url
        self.browser_mode = browser_mode
        self._browser_mode_provider = browser_mode_provider
        self._controller: Optional[_TrayController] = None

    def _current_mode(self) -> BrowserMode:
        """Güncel tarayıcı modu: provider varsa onu çağır, yoksa sabit mod."""
        if self._browser_mode_provider is not None:
            try:
                return self._browser_mode_provider() or self.browser_mode
            except Exception:
                logger.debug("browser_mode_provider hata", exc_info=True)
        return self.browser_mode

    def start(self) -> Optional[_TrayController]:
        """Tray icon'unu başlatır.

        Zaten çalışıyorsa mevcut controller'ı döndürür. Masaüstü bağımlılıkları
        lazy import edilir; asıl tray oluşturma davranışı ``desktop.tray``
        katmanında kalır.
        """
        if self._controller is not None:
            return self._controller

        from ..desktop import tray as desktop_tray

        self._controller = desktop_tray.start_tray(
            self.dashboard_url,
            browser_mode=self.browser_mode,
            browser_mode_provider=self._browser_mode_provider,
        )
        return self._controller

    def stop(self) -> None:
        """Tray icon'unu kaldırır.

        Metot idempotent'tir; birden fazla çağrılması güvenlidir.
        """
        controller = self._controller
        if controller is None:
            return

        self._controller = None
        try:
            controller.stop()
        except Exception:
            logger.debug("Tray stop failed", exc_info=True)

    def show_app(self) -> None:
        """Dashboard'u GÜNCEL seçili tarayıcıda açar (provider varsa canlı)."""
        from ..desktop import browser as desktop_browser

        desktop_browser.open_dashboard(self.dashboard_url, self._current_mode())

    def quit_app(self) -> bool:
        """Uygulamayı graceful shutdown ile kapatır.

        Gateway'in ``/api/shutdown`` ucunu tetikler. Başarılı HTTP 2xx yanıtı
        alınırsa ``True``, istek başarısız olursa ``False`` döner.
        """
        url = self._build_shutdown_url()
        request = urllib.request.Request(
            url,
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )

        try:
            with urllib.request.urlopen(
                request,
                timeout=_SHUTDOWN_TIMEOUT_SECONDS,
            ) as response:
                return 200 <= response.status < 300
        except urllib.error.HTTPError as exc:
            logger.debug(
                "Shutdown request returned HTTP error: url=%s status=%s",
                url,
                exc.code,
                exc_info=True,
            )
        except urllib.error.URLError:
            logger.debug("Shutdown request failed: url=%s", url, exc_info=True)
        except OSError:
            logger.debug("Shutdown request OS error: url=%s", url, exc_info=True)

        return False

    def _build_shutdown_url(self) -> str:
        """Dashboard adresinden shutdown endpoint URL'ini üretir."""
        return f"{self.dashboard_url.rstrip('/')}{_SHUTDOWN_ENDPOINT}"
