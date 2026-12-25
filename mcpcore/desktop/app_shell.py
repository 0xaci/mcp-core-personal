"""Native masaustu app shell — opsiyonel pywebview.

Amac: dashboard'i Chrome/Edge ``--app`` sekmesi yerine GERCEK bir uygulama
penceresinde gostermek (sag-tik browser menusu yok, harici linkler sistem
tarayicisinda, X'e basinca tray'e kucul). Native pencere ``pywebview`` ile
saglanir; KURULU DEGILSE otomatik olarak ``browser.open_dashboard`` fallback'ine
duser (stdlib cekirdek bozulmaz, opsiyonel bagimlilik).

Calisma deseni: pywebview'in olay dongusu ANA THREAD'de calismalidir
(``run_blocking``). run.py native modda asyncio uygulamasini arka thread'de
calistirip bu pencereyi ana thread'de acar. Fallback modda pencere yoktur;
asyncio ana thread'de kalir (mevcut davranis).

NOT: Native pencere davranisi (sag-tik/kapatma/odak/taskbar) bassiz ortamda
otomatik test edilemez; fallback yolu ve durum mantigi birim testlidir.
"""

from __future__ import annotations

import logging
import os
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("mcpcore.app_shell")

# Dashboard icine eklenen JS ile birlikte ek katman; asil kontrol pencere
# ayarindadir.
_CONTEXT_MENU_GUARD_JS = (
    "document.addEventListener('contextmenu',function(e){"
    "var a=e.target.closest&&e.target.closest(\"[data-allow-context-menu='true']\");"
    "if(!a)e.preventDefault();},{capture:true});"
)

# Harici linkleri sistem tarayicisinda ac + yeni pencere acmayi engelle.
# Ayni-origin (yerel dashboard) navigasyonu pencere
# icinde kalir; farkli-origin/target=_blank/window.open -> pywebview js_api
# uzerinden sistem tarayicisina yonlendirilir.
_EXTERNAL_LINK_JS = (
    "(function(){function ext(h){try{var u=new URL(h,location.href);"
    "return u.origin!==location.origin&&/^https?:/.test(u.protocol);}"
    "catch(e){return false;}}"
    "function send(u){if(window.pywebview&&window.pywebview.api&&"
    "window.pywebview.api.open_external){window.pywebview.api.open_external(String(u));}}"
    "document.addEventListener('click',function(e){"
    "var a=e.target.closest&&e.target.closest('a[href]');if(!a)return;"
    "if(a.target==='_blank'||ext(a.getAttribute('href'))){e.preventDefault();send(a.href);}}"
    ",true);"
    "window.open=function(u){if(u)send(u);return null;};})();"
)


class _ShellApi:
    """pywebview js_api koprusu: window.pywebview.api.*."""

    @staticmethod
    def open_external(url: str) -> bool:
        """Harici URL'i SISTEM tarayicisinda ac (WebView icinde gezdirme)."""
        try:
            u = str(url or "")
            if not u.lower().startswith(("http://", "https://")):
                return False
            return bool(webbrowser.open(u))
        except Exception:
            logger.debug("open_external hata: %s", url, exc_info=True)
            return False


def open_dashboard_fallback(url: str, mode: str = "default") -> bool:
    """Native shell acilamazsa fallback: dashboard'i tarayicida ac."""
    from . import browser
    try:
        return browser.open_dashboard(url, mode)  # type: ignore[arg-type]
    except Exception:
        logger.debug("Fallback browser acilamadi", exc_info=True)
        return webbrowser.open(url)


class AppShell:
    """Native dashboard penceresi yoneticisi (pywebview varsa) + fallback.

    API: start / run_blocking / show / hide / focus / close_to_tray / quit.
    pywebview yoksa ``native`` False'tur; show()/start() browser fallback'i
    kullanir, hide/focus/close_to_tray no-op olur.
    """

    def __init__(self, dashboard_url: str, *, title: str,
                 icon_path: Path | None = None,
                 fallback_mode: str = "default",
                 on_quit: Callable[[], None] | None = None) -> None:
        self.dashboard_url = dashboard_url
        self.title = title
        self.icon_path = Path(icon_path) if icon_path else None
        self.fallback_mode = fallback_mode
        self._on_quit = on_quit
        self._window: Any = None
        self._visible = False
        self._started = False
        self._quitting = False
        self.native = self.available()

    # -- ortam ---------------------------------------------------------------
    @staticmethod
    def available() -> bool:
        """pywebview ile native pencere acilabilir mi?"""
        try:
            import webview  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def _dev_mode() -> bool:
        return os.environ.get("MCPCORE_DEV", "") not in ("", "0", "false")

    # -- yasam dongusu -------------------------------------------------------
    def start(self, *, show: bool = True) -> bool:
        """Pencereyi olustur (native) veya fallback'te tarayicida ac.

        Native modda pencere OLUSTURULUR ama olay dongusu ``run_blocking``
        cagrilana kadar baslamaz. Doner: native pencere olusturulduysa True."""
        self._started = True
        if not self.native:
            if show:
                open_dashboard_fallback(self.dashboard_url, self.fallback_mode)
            return False
        try:
            import webview
            # js_api: harici link/yeni pencere isteklerini sisteme yonlendiren
            # window.pywebview.api.open_external koprusu.
            self._window = webview.create_window(
                self.title, self.dashboard_url,
                width=1280, height=820, min_size=(900, 600),
                hidden=not show,
                text_select=True,
                js_api=_ShellApi(),
            )
            self._visible = bool(show)
            self._wire_events()
            return True
        except Exception:
            logger.warning("Native pencere olusturulamadi; fallback'e geciliyor.",
                           exc_info=True)
            self.native = False
            if show:
                open_dashboard_fallback(self.dashboard_url, self.fallback_mode)
            return False

    def run_blocking(self) -> None:
        """pywebview olay dongusunu ANA THREAD'de calistir (bloklar).

        Fallback modda hemen doner (pencere yok). Native modda
        ``webview.start()`` cagrilir; pencere kapaninca (gercek quit) doner."""
        if not self.native or self._window is None:
            return
        try:
            import webview
            # debug=False -> DevTools + context menu (EdgeChromium) production'da
            # kapali; MCPCORE_DEV=1 ise acik. icon: bazi
            # backend'lerde (GTK) pencere ikonu; Windows'ta exe ikonu kullanilir.
            kwargs: dict[str, Any] = {"debug": self._dev_mode()}
            if self.icon_path and self.icon_path.exists():
                kwargs["icon"] = str(self.icon_path)
            try:
                webview.start(self._on_loaded, **kwargs)
            except TypeError:
                # eski pywebview 'icon' parametresini desteklemeyebilir
                kwargs.pop("icon", None)
                webview.start(self._on_loaded, **kwargs)
        except Exception:
            logger.warning("pywebview olay dongusu hata verdi", exc_info=True)

    def _wire_events(self) -> None:
        """Pencere olaylarini bagla: X -> tray'e kucul; pencere gosterilince
        uygulama ikonunu ata (WebView2 surec/exe ikonu yerine)."""
        win = self._window
        if win is None:
            return
        try:
            # X'e basinca KAPATMA: olayi iptal edip gizle (close-to-tray).
            def _on_closing():
                if self._quitting:
                    return True            # gercek cikis: kapanmaya izin ver
                self.hide()
                return False               # kapatmayi engelle
            win.events.closing += _on_closing
        except Exception:
            logger.debug("closing olayi baglanamadi", exc_info=True)
        try:
            # pywebview Windows'ta pencere ikonu surec (exe) ikonundan gelir;
            # WebView2 penceresine uygulama ikonunu ACIKCA ata (WM_SETICON).
            # shown'da HWND/WebView2 henuz hazir olmayabilir + WebView2 yuklenince
            # ikonu sifirlayabilir -> kisa araliklarla birkac kez dene (daemon).
            win.events.shown += lambda: threading.Thread(
                target=self._icon_retry, name="appshell-icon",
                daemon=True).start()
        except Exception:
            logger.debug("shown olayi baglanamadi", exc_info=True)

    def _icon_retry(self) -> None:
        """Pencere ikonunu birkac kez (gecikmeli) ata — timing/WebView2 reset
        durumlarini tolere et."""
        import time
        for _ in range(12):
            self._apply_window_icon()
            time.sleep(0.4)

    def _apply_window_icon(self) -> None:
        """Windows: native pencereye (WebView2/Edge) uygulama ikonunu ata.

        pywebview Windows backend'i ``icon`` parametresini uygulamaz; pencere
        ikonu surecin (dev: python.exe; built: app exe) ikonundan gelir. HWND'ye
        Win32 ``WM_SETICON`` ile ``icon.ico``'yu acikca atariz (taskbar +
        baslik cubugu). Birden cok kez cagrilmasi guvenlidir."""
        if (os.name != "nt" or not self.icon_path
                or not self.icon_path.exists()):
            return
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = self._native_hwnd()
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            # 64-bit'te HICON/HWND pointer boyutundadir; ctypes default c_int
            # handle'i KESER -> restype/argtypes acikca pointer boyutlu verilir.
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT]
            user32.SendMessageW.restype = ctypes.c_ssize_t
            user32.SendMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, ctypes.c_ssize_t,
                ctypes.c_ssize_t]
            WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
            IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
            path = str(self.icon_path)
            hwnd_h = wintypes.HWND(hwnd)
            big = user32.LoadImageW(None, path, IMAGE_ICON, 256, 256,
                                    LR_LOADFROMFILE)
            small = user32.LoadImageW(None, path, IMAGE_ICON, 32, 32,
                                      LR_LOADFROMFILE)
            if big:
                user32.SendMessageW(hwnd_h, WM_SETICON, ICON_BIG,
                                    ctypes.cast(big, ctypes.c_void_p).value)
            if small:
                user32.SendMessageW(hwnd_h, WM_SETICON, ICON_SMALL,
                                    ctypes.cast(small, ctypes.c_void_p).value)
            # AppUserModelID: taskbar gruplandirma/ikon kimligi (built exe ile
            # tutarli; --app sekmesi gibi gorunmesin).
            try:
                from ..appmeta import WINDOWS_APP_USER_MODEL_ID
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    WINDOWS_APP_USER_MODEL_ID)
            except Exception:
                pass
        except Exception:
            logger.debug("Pencere ikonu atanamadi", exc_info=True)

    def _native_hwnd(self) -> int:
        """pywebview penceresinin HWND'sini bul: winforms ``native.Handle``,
        olmazsa pencere basligiyla ``FindWindowW``."""
        win = self._window
        try:
            native = getattr(win, "native", None)
            handle = getattr(native, "Handle", None)
            if handle:
                return int(handle)
            handle = getattr(native, "winId", None)
            if callable(handle):
                return int(handle())
        except Exception:
            logger.debug("native handle alinamadi", exc_info=True)
        try:
            import ctypes
            hwnd = ctypes.windll.user32.FindWindowW(None, self.title)
            return int(hwnd) if hwnd else 0
        except Exception:
            return 0

    def _on_loaded(self, *_a) -> None:
        """Sayfa yuklenince sag-tik koruma + harici-link yonlendirme JS'ini
        enjekte et (ek katman; dashboard HTML'inde de gomulu)."""
        if self._window is None:
            return
        for js in (_CONTEXT_MENU_GUARD_JS, _EXTERNAL_LINK_JS):
            try:
                self._window.evaluate_js(js)
            except Exception:
                logger.debug("Shell JS enjekte edilemedi", exc_info=True)

    # -- pencere kontrolu ----------------------------------------------------
    def show(self) -> None:
        """Pencereyi goster + one getir (fallback: tarayicida ac)."""
        if not self.native or self._window is None:
            open_dashboard_fallback(self.dashboard_url, self.fallback_mode)
            return
        try:
            self._window.show()
            self._visible = True
            self._apply_window_icon()   # gizli-baslatmada ilk gosterimde de ata
            self.focus()
        except Exception:
            logger.debug("Pencere gosterilemedi", exc_info=True)

    def hide(self) -> None:
        """Pencereyi gizle (tray'e kucult). Fallback: no-op."""
        if not self.native or self._window is None:
            return
        try:
            self._window.hide()
            self._visible = False
        except Exception:
            logger.debug("Pencere gizlenemedi", exc_info=True)

    def focus(self) -> None:
        """Pencereyi one getir. Fallback: no-op."""
        if not self.native or self._window is None:
            return
        try:
            self._window.on_top = True
            self._window.on_top = False
        except Exception:
            logger.debug("Pencere one getirilemedi", exc_info=True)

    def close_to_tray(self) -> None:
        """X butonu davranisi: kapatma yerine gizle."""
        self.hide()

    def quit(self) -> None:
        """Gercek cikis: pencereyi kapat ve on_quit (graceful shutdown) cagir."""
        self._quitting = True
        if self.native and self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                logger.debug("Pencere kapatilamadi", exc_info=True)
        if self._on_quit is not None:
            try:
                self._on_quit()
            except Exception:
                logger.debug("on_quit hata", exc_info=True)

    # -- durum ---------------------------------------------------------------
    def window_state(self) -> dict:
        """/api/desktop/window-state icin durum."""
        return {
            "mode": "native-webview" if self.native else "browser-fallback",
            "started": self._started,
            "visible": bool(self._visible) if self.native else None,
            "focused": bool(self._visible) if self.native else None,
            "minimized": (not self._visible) if self.native else None,
        }

    def open_in_browser(self, mode: str | None = None) -> bool:
        """Dashboard'u (native pencere disinda) sistem/secili tarayicida ac."""
        return open_dashboard_fallback(self.dashboard_url, mode or self.fallback_mode)
