"""Runtime yolu dogrulama katmani.

uv/Python/Node kurulumu, venv/node_modules olusturma, paket runtime
kurulumu, update staging ve binary indirme ONCESINDE cagrilir. Windows'ta
"untrusted mount point (os error 448)" sinifi hatalarin kok nedeni olan
yol kosullarini (reparse/junction/ag/OneDrive) KURULUMDAN ONCE yakalar ve
net, tani-dostu hata verir.

Kurallar:
  * her mod: mutlak olmali; olusturulabilir; yaz/oku/sil ve yeniden
    adlandir/degistir (os.replace) calisiyor olmali; ag yolu, OneDrive,
    symlink/junction/reparse OLMAMALI.
  * user modu ek: Program Files / ProgramData / Windows sistem dizinleri
    REDDEDILIR (kullanici kurulumu makine alanlarina yazamaz/yazmamali).
  * machine modu: app icin Program Files, runtime icin ProgramData SERBEST.
"""

from __future__ import annotations

import ctypes
import os
import uuid
from pathlib import Path

from .. import paths

#: Windows dosya ozniteligi: reparse point (symlink/junction/OneDrive vb.)
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
#: GetDriveTypeW sonuclari
DRIVE_REMOTE = 4


class RuntimePathError(RuntimeError):
    """Runtime yolu dogrulamasi basarisiz — mesaj NEDENI acikca soyler."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = Path(path)
        self.reason = reason
        super().__init__(f"Runtime yolu uygun degil: {path} — {reason}")


def _is_network_path(path: Path) -> bool:
    text = str(path)
    if text.startswith("\\\\") or text.startswith("//"):
        return True                                   # UNC
    if os.name == "nt":
        drive, _ = os.path.splitdrive(text)
        if drive and len(drive) == 2 and drive[1] == ":":
            try:
                kind = ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")
                return kind == DRIVE_REMOTE           # eslenmis ag surucusu
            except Exception:                         # pragma: no cover
                return False
    return False


def _is_onedrive_path(path: Path) -> bool:
    """Yol herhangi bir OneDrive kokunun altinda mi? (env: OneDrive*)"""
    try:
        resolved = str(path.resolve()).lower()
    except OSError:
        resolved = str(path).lower()
    for key, value in os.environ.items():
        if key.lower().startswith("onedrive") and value:
            root = value.rstrip("\\/").lower()
            if root and (resolved == root
                         or resolved.startswith(root + os.sep.lower())
                         or resolved.startswith(root + "\\")
                         or resolved.startswith(root + "/")):
                return True
    return "\\onedrive" in resolved or "/onedrive" in resolved


def _has_reparse_ancestor(path: Path) -> str | None:
    """Yolun kendisi veya VAR OLAN herhangi bir atasi reparse point mi?
    (symlink, junction, cloud placeholder). Donen deger sorunlu yol metni."""
    probe = path
    seen = 0
    while True:
        try:
            if probe.exists() or probe.is_symlink():
                st = os.stat(probe, follow_symlinks=False)
                attrs = getattr(st, "st_file_attributes", 0)
                if probe.is_symlink() or (
                        os.name == "nt"
                        and attrs & FILE_ATTRIBUTE_REPARSE_POINT):
                    return str(probe)
        except OSError:
            pass
        parent = probe.parent
        if parent == probe or seen > 40:
            return None
        probe = parent
        seen += 1


def _windows_system_roots() -> list[Path]:
    roots: list[Path] = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "PROGRAMDATA",
                "SystemRoot", "windir"):
        val = os.environ.get(env)
        if val:
            roots.append(Path(val))
    if not roots:                                     # pragma: no cover
        roots = [Path(r"C:\Program Files"), Path(r"C:\ProgramData"),
                 Path(r"C:\Windows")]
    return roots


def _under_any(path: Path, roots: list[Path]) -> Path | None:
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    for root in roots:
        try:
            if resolved.is_relative_to(root.resolve()):
                return root
        except (OSError, ValueError):
            continue
    return None


def _probe_io(path: Path) -> None:
    """Olustur + yaz/oku/sil + yeniden adlandir/degistir denemesi."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimePathError(
            path, f"dizin olusturulamiyor ({exc})") from exc
    token = uuid.uuid4().hex[:10]
    probe = path / f".mcpcore-probe-{token}"
    probe2 = path / f".mcpcore-probe-{token}-b"
    try:
        probe.write_text("probe", encoding="utf-8")
        if probe.read_text(encoding="utf-8") != "probe":
            raise RuntimePathError(path, "yazilan veri geri okunamadi")
        os.replace(probe, probe2)                     # rename/replace calisiyor mu
        probe2.unlink()
    except RuntimePathError:
        raise
    except OSError as exc:
        for leftover in (probe, probe2):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
        raise RuntimePathError(
            path, f"yaz/oku/sil/yeniden-adlandir calismiyor ({exc})") from exc


def validate_runtime_path(path: str | Path, *,
                          mode: str | None = None,
                          purpose: str = "runtime",
                          probe: bool = True) -> Path:
    """Yolu runtime kullanimi icin dogrula; sorunluysa RuntimePathError.

    ``mode``: paths.MODE_MACHINE / MODE_USER / MODE_DEV (None -> aktif mod).
    ``purpose``: hata mesaji/tani icin baglam etiketi.
    ``probe=False``: yalniz statik kontroller (IO denemesi yapilmaz).
    """
    p = Path(path)
    mode = mode or paths.resolver().install_mode

    if not p.is_absolute():
        raise RuntimePathError(p, f"{purpose}: mutlak yol degil")
    if _is_network_path(p):
        raise RuntimePathError(p, f"{purpose}: ag yolu kullanilamaz")
    if _is_onedrive_path(p):
        raise RuntimePathError(
            p, f"{purpose}: OneDrive altindaki yollar kullanilamaz "
               "(senkronizasyon/reparse sorunlari)")
    bad = _has_reparse_ancestor(p)
    if bad:
        raise RuntimePathError(
            p, f"{purpose}: yol reparse/symlink/junction iceriyor ({bad}) — "
               "Windows 'untrusted mount point (os error 448)' riskini "
               "onlemek icin reddedildi")

    if mode == paths.MODE_USER and os.name == "nt":
        hit = _under_any(p, _windows_system_roots())
        if hit:
            raise RuntimePathError(
                p, f"{purpose}: kullanici kurulum modu {hit} altindaki "
                   "yollari kullanamaz")

    if probe:
        _probe_io(p)
    return p
