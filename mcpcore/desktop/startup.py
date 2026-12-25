"""Baslangic davranis karari — SAF fonksiyon.

Ayarlar (``open_dashboard_on_start`` / ``start_minimized_to_tray`` /
``restore_last_page`` / ``browser_mode``) launcher tarafinda gercek davranisa
boyle baglanir. Yan etkisiz ve birim testlidir; run.py bu karari uygular.

Karar tablosu:
  - CLI ``--background``/``--no-browser`` (cli_open=False) -> pencere ACILMAZ.
  - Ilk acilis (first_run) -> pencere DAIMA gosterilir (First Run sayfasi).
  - ``start_minimized_to_tray=true`` -> pencere gosterilmez; ``open_dashboard_
    on_start`` ve explicit-open YOK SAYILIR (cakisma kurali).
  - ACIK kullanici acilisi (``force_show``: kisayola/exe'ye cift tiklama,
    ``--open``) -> pencere DAIMA gosterilir; ``open_dashboard_on_start``
    (otomatik baslangic tercihi) YALNIZ acik-olmayan/otostart akisini etkiler.
  - Aksi halde pencere ``open_dashboard_on_start`` degerine gore gosterilir.
"""

from __future__ import annotations

from typing import Any


def decide_startup(settings: dict[str, Any], *, first_run: bool = False,
                   cli_open: bool = True,
                   force_show: bool = False) -> dict[str, Any]:
    """Baslangicta pencere gosterilsin mi + hangi modda?

    settings: kayitli ayar sozlugu (``state.items('settings')`` gibi).
    force_show: kullanici uygulamayi ACIKCA acti (cift tiklama / ``--open``);
        bu durumda ``open_dashboard_on_start`` tray-only yapsa bile pencere
        gosterilir (desktop uygulamasi acilis beklentisi; .NET shell ile ayni).
    Doner: {show_window: bool, mode: str, restore_page: bool, reason: str}.
    """
    mode = str(settings.get("browser_mode") or "native-webview")
    open_on_start = bool(settings.get("open_dashboard_on_start", True))
    min_to_tray = bool(settings.get("start_minimized_to_tray", False))
    restore = bool(settings.get("restore_last_page", False))

    def out(show: bool, reason: str) -> dict[str, Any]:
        return {"show_window": show, "mode": mode,
                "restore_page": restore, "reason": reason}

    if not cli_open:
        return out(False, "cli-no-open")
    if first_run:
        return out(True, "first-run")
    if min_to_tray:
        # start_minimized_to_tray, hem open_on_start hem explicit-open'i ezer.
        return out(False, "start-minimized")
    if force_show:
        # Kullanici acikca acti -> open_dashboard_on_start=false olsa bile goster.
        return out(True, "explicit-open")
    return out(open_on_start, "open-on-start" if open_on_start else "tray-only")
