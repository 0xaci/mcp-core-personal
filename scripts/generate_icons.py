"""Icon asset uretimi/dogrulamasi.

Tek kaynak ikondan TUM gerekli boyutlari + Windows .ico + maskable ikonu
uretir/dogrular. Temel boyutlar ve .ico saf-stdlib ``tools/make_icon.py`` ile
uretilir (bagimlilik yok); MASKABLE ikon (PWA/Android adaptif: ikon safe-zone
icine kuculur ki OS maskesi kirpmasin) Pillow ile en buyuk PNG'den turetilir.

Kullanim:
    python scripts/generate_icons.py            # eksikleri uret + dogrula
    python scripts/generate_icons.py --check    # yalniz dogrula (eksikse fail)

Eksik zorunlu asset varsa exit 1 (build fail ettirmek icin)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICONS = ASSETS / "icons"
# .NET WebView2 shell exe/pencere/tray ikonu (assets/icon.ico
# ile AYNI kaynaktan turetilir; tutarsizlik taskbar ikonunu bozar).
DESKTOP_SHELL_ICON = ROOT / "desktop-shell" / "AppIcon.ico"

# Zorunlu asset seti.
REQUIRED = [
    ASSETS / "icon.ico",
    ICONS / "icon-16.png",
    ICONS / "icon-32.png",
    ICONS / "icon-48.png",
    ICONS / "icon-128.png",
    ICONS / "icon-256.png",
    ICONS / "icon-512.png",
    ICONS / "maskable-icon-512.png",
    ICONS / "maskable-icon-192.png",
    DESKTOP_SHELL_ICON,
]


def _make_maskable(source: Path, dest: Path, size: int,
                   safe_ratio: float = 0.8) -> bool:
    """``source`` PNG'den maskable ikon uret: ikon, ``size`` tuvalin
    ortasinda ``safe_ratio`` oraninda kuculterek yerlestirilir (kenarda
    guvenli bosluk; OS dairesel/yuvarlak maske kirpmaz). Pillow gerekir."""
    try:
        from PIL import Image
    except Exception:
        print("UYARI: Pillow yok; maskable uretilemedi:", dest.name)
        return False
    try:
        img = Image.open(source).convert("RGBA")
    except Exception as exc:
        print(f"HATA: kaynak okunamadi {source}: {exc}")
        return False
    inner = max(1, int(size * safe_ratio))
    icon = img.resize((inner, inner), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    off = (size - inner) // 2
    canvas.paste(icon, (off, off), icon)
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest, format="PNG")
    return True


def generate() -> None:
    """Temel ikonlar (make_icon) + maskable'lari uret."""
    # Temel .ico/PNG'ler: saf-stdlib make_icon (zaten varsa dokunmaz).
    if not (ASSETS / "icon.ico").exists():
        try:
            import tools.make_icon as make_icon  # noqa: F401
            if hasattr(make_icon, "main"):
                make_icon.main()
        except Exception as exc:
            print("UYARI: make_icon calistirilamadi:", exc)
    source = ICONS / "icon-512.png"
    if not source.exists():
        source = ASSETS / "app-icon-256.png"
    for size, dest in ((512, ICONS / "maskable-icon-512.png"),
                       (192, ICONS / "maskable-icon-192.png")):
        if dest.exists():
            continue
        if source.exists():
            ok = _make_maskable(source, dest, size)
            print(("uretildi: " if ok else "uretilemedi: ") + dest.name)
        else:
            print("UYARI: maskable kaynagi yok:", source)
    # .NET WebView2 shell ikonu: assets/icon.ico'dan TEK kaynak kopyala
    # (icerik degistiyse de senkron tut — tutarli taskbar/tray/pencere kimligi).
    _sync_desktop_shell_icon()


def _sync_desktop_shell_icon() -> None:
    """assets/icon.ico -> desktop-shell/AppIcon.ico (eksik/bayatsa kopyala)."""
    src = ASSETS / "icon.ico"
    if not src.exists():
        print("UYARI: kaynak icon.ico yok; AppIcon.ico kopyalanamadi.")
        return
    dest = DESKTOP_SHELL_ICON
    try:
        need = (not dest.exists()
                or dest.read_bytes() != src.read_bytes())
    except OSError:
        need = True
    if not need:
        return
    import shutil
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(src, dest)
        print("uretildi: desktop-shell/AppIcon.ico")
    except OSError as exc:
        print(f"UYARI: AppIcon.ico kopyalanamadi: {exc}")


def check() -> int:
    missing = [str(p.relative_to(ROOT)) for p in REQUIRED if not p.exists()]
    if missing:
        print("EKSIK ICON ASSET:")
        for m in missing:
            print("  -", m)
        return 1
    print("Tum zorunlu icon asset'leri mevcut (%d)." % len(REQUIRED))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Icon asset uret/dogrula.")
    parser.add_argument("--check", action="store_true",
                        help="Yalniz dogrula (uretme); eksikse exit 1.")
    args = parser.parse_args(argv)
    if not args.check:
        generate()
    return check()


if __name__ == "__main__":
    sys.exit(main())
