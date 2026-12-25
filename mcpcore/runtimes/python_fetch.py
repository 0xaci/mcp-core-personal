"""uv'suz DOGRUDAN yonetilen CPython kurulumu (os error 448 makineleri).

Bazi Windows makinelerinde junction (mount-point) gecisi sistem genelinde
engellidir; uv hem 'python install' junction'lari hem venv trampoline'leri
nedeniyle HER yolda 'untrusted mount point (os error 448)' uretir. Bu modul
ayni kaynagi (astral-sh/python-build-standalone GitHub yayinlari,
install_only arsivleri) uv OLMADAN indirir ve runtime kokune JUNCTION'SIZ
duz klasor olarak acar. Surum secimi dinamiktir: kesin surum ('3.12.4') ya
da minor ('3.13' -> en yeni yama). MCP'ye ozel hicbir kural yok.
"""

from __future__ import annotations

import json
import platform
import shutil
import tarfile
from pathlib import Path
from typing import IO, Any

from .. import net, paths
from .validation import validate_runtime_path
from .versions import parse_version

RELEASE_API = ("https://api.github.com/repos/astral-sh/"
               "python-build-standalone/releases/latest")

_ARCH = {"amd64": "x86_64", "x86_64": "x86_64",
         "arm64": "aarch64", "aarch64": "aarch64"}


def _asset_suffix() -> str:
    arch = _ARCH.get(platform.machine().lower(), "x86_64")
    return f"-{arch}-pc-windows-msvc-install_only.tar.gz"


def fetch_release_assets(timeout: float = 30.0) -> list[dict[str, Any]]:
    """Son yayinin asset listesi (name + browser_download_url)."""
    with net.urlopen_robust(
            RELEASE_API, timeout=timeout,
            headers={"Accept": "application/vnd.github+json"}) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    assets = payload.get("assets") if isinstance(payload, dict) else None
    if not isinstance(assets, list):
        raise RuntimeError(
            "python-build-standalone yayin listesi okunamadi (beklenmedik "
            "yanit)")
    return assets


def resolve_windows_asset(version: str,
                          assets: list[dict[str, Any]] | None = None
                          ) -> tuple[str, str]:
    """Istenen surumu/minoru saglayan EN YENI Windows arsivini sec.

    ``version``: '3.12' (minor -> en yeni yama) ya da '3.12.4' (kesin).
    Doner: (tam_surum, indirme_url). Uygun asset yoksa RuntimeError.
    """
    want = parse_version(str(version))
    if want is None:
        raise RuntimeError(f"Gecersiz Python surum istegi: {version!r}")
    suffix = _asset_suffix()
    if assets is None:
        assets = fetch_release_assets()
    best: tuple[tuple[int, ...], str, str] | None = None
    for asset in assets:
        name = str(asset.get("name") or "")
        if not name.startswith("cpython-") or not name.endswith(suffix):
            continue
        full = name.split("-", 2)[1].split("+", 1)[0]     # '3.13.5'
        got = parse_version(full)
        if got is None or got[:len(want)] != want:
            continue
        url = str(asset.get("browser_download_url") or "")
        if url and (best is None or got > best[0]):
            best = (got, full, url)
    if best is None:
        raise RuntimeError(
            f"python-build-standalone yayininda Python {version} icin "
            f"Windows arsivi (*{suffix}) bulunamadi.")
    return best[1], best[2]


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    """Tar'i yol-kacisi ve baglantili uye korumasiyla guvenle ac.

    ``extractall`` kullanilmaz: eski Python 3.11 surumlerinde guvenli ``filter``
    destegi tutarli degildir ve bir symlink/hardlink uyesi, ardindan gelen
    dosyayi hedef dizinin disina yonlendirebilir. Windows runtime arsivinde
    yalniz normal dosya ve dizinlere ihtiyacimiz var.
    """
    max_total_size = 4 * 1024 * 1024 * 1024
    total_size = 0
    dest_root = dest.resolve()
    with tarfile.open(archive) as tf:
        for member in tf.getmembers():
            normalized = member.name.replace("\\", "/")
            parts = Path(normalized).parts
            if (not parts or member.name.startswith(("/", "\\"))
                    or any(part in ("", ".", "..") for part in parts)
                    or ":" in parts[0]):
                raise RuntimeError(f"Guvensiz arsiv uyesi: {member.name}")
            target = dest_root.joinpath(*parts).resolve()
            if not target.is_relative_to(dest_root):
                raise RuntimeError(f"Guvensiz arsiv uyesi: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise RuntimeError(
                    f"Guvensiz arsiv uye turu: {member.name}")
            total_size += member.size
            if total_size > max_total_size:
                raise RuntimeError("Python runtime arsivi acilmis halde cok buyuk")
            source = tf.extractfile(member)
            if source is None:
                raise RuntimeError(f"Arsiv uyesi okunamadi: {member.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            target.chmod(member.mode & 0o777)


def install_python_direct(version: str, *,
                          log: IO[str] | None = None) -> str:
    """Istenen CPython'u uv OLMADAN indirip yonetilen koke ac.

    Ayni surum zaten kuruluysa indirme yapilmaz. Indirme + cikarma hedefle
    AYNI kokteki .staging altinda yapilir; dogrulama sonrasi atomik tasinir.
    Donen deger: python.exe yolu.
    """
    def say(msg: str) -> None:
        if log is not None:
            try:
                log.write(msg + "\n")
                log.flush()
            except (OSError, ValueError):
                pass

    r = paths.resolver()
    validate_runtime_path(r.python_runtime_root,
                          purpose=f"python {version} dogrudan kurulumu")
    full, url = resolve_windows_asset(version)
    arch = _ARCH.get(platform.machine().lower(), "x86_64")
    target = r.python_runtime_root / f"cpython-{full}-windows-{arch}-direct"
    exe = target / "python.exe"
    if exe.is_file():
        say(f"[bilgi] Python {full} zaten kurulu (dogrudan): {exe}")
        return str(exe)

    say(f"[bilgi] Python {full} uv'suz indiriliyor (junction'siz kurulum): "
        f"{url}")
    staging = r.runtime_staging_dir(f"pydirect-{full}")
    staging.mkdir(parents=True, exist_ok=True)
    try:
        archive = staging / url.rsplit("/", 1)[-1]
        net.download(url, archive, timeout=900)
        extract = staging / "x"
        _safe_extract_tar(archive, extract)
        src = extract / "python"                    # install_only yerlesimi
        if not (src / "python.exe").is_file():
            raise RuntimeError(
                "Indirilen Python arsivi beklenen yerlesimde degil "
                "(python/python.exe yok).")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.move(str(src), str(target))          # ayni volume: hizli
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if not exe.is_file():
        raise RuntimeError(f"Python kurulumu dogrulanamadi: {exe}")
    say(f"[bilgi] Python {full} hazir: {exe}")
    return str(exe)
