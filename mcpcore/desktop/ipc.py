"""Desktop IPC kopru — gateway endpoint'leri <-> AppShell.

Gateway modulu asyncio olay dongusunde calisir; masaustu app shell ana
thread'dedir (pywebview). ``/api/desktop/*`` endpoint'leri pencereyi kontrol
etmek icin buradaki KAYITLI shell'i cagirir. run.py app shell'i olusturup
``register_app_shell`` ile baglar; native shell yoksa kayit None kalir ve
endpoint'ler nazikce ``available=False`` doner (ya da browser fallback).

Pencere metotlari (show/hide/focus) pywebview tarafinda GUI thread'e
yonlendirilir; fallback modda kucuk/atomik (browser ac) oldugu icin herhangi
bir thread'den guvenle cagrilabilir.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("mcpcore.desktop.ipc")

_app_shell: Any = None


def register_app_shell(shell: Any) -> None:
    """Aktif AppShell'i kaydet (run.py baslangicta cagirir)."""
    global _app_shell
    _app_shell = shell


def get_app_shell() -> Any:
    """Kayitli AppShell (yoksa None)."""
    return _app_shell


def clear() -> None:
    """Kaydi temizle (kapanista/testte)."""
    global _app_shell
    _app_shell = None
