"""Surum-bagimsiz Python runtime cozumu.

Python 3.13 SABITLENMEZ; tarifin istedigi kesin surum veya aralik dinamik
cozulur. Cozum zinciri:

  1. Tarifteki kesin surum / aralik
  2. Mevcut YONETILEN Python (runtime_root/python taramasi)
  3. Sistem Python'u (izin verildiyse; PATH + py launcher)
  4. Paketlenmis (bundled) Python (bugun yok — kanca korunur)
  5. uv ile yonetilen kurulum (HERHANGI surum)
  6. uv Windows yol/mount hatasi -> temizle, guvenli yollarla BIR kez
     yeniden dene, sonra sistem/bundled fallback

Basarisizlikta hata mesaji GEREKEN surum/araligi ve DENENEN kaynaklari
acikca raporlar.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from .. import paths
from . import uv as uvtool
from .requirements import RuntimeSpec
from .versions import default_python_minor, parse_version, python_satisfies

_NO_WINDOW = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
              if sys.platform == "win32" else 0)


@dataclass
class ResolvedPython:
    version: str            # or. "3.12.4"
    executable: str
    source: str             # managed | system | bundled | uv-install


def _exe_version(executable: str) -> str:
    """Yorumlayicinin gercek surumunu sor (30sn sinirli)."""
    try:
        proc = subprocess.run(
            [executable, "-c",
             "import sys;print('%d.%d.%d' % sys.version_info[:3])"],
            capture_output=True, text=True, timeout=30,
            creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _matches(version: str, spec: RuntimeSpec) -> bool:
    """Cozulen surum, tarif kisitini sagliyor mu? Kisit yoksa True."""
    if spec.version:
        want = parse_version(spec.version)
        got = parse_version(version)
        if not want or not got:
            return False
        return got[:len(want)] == want
    if spec.version_range:
        return python_satisfies(version, spec.version_range) is not False
    return True


def scan_managed_pythons() -> list[tuple[str, str]]:
    """Yonetilen Python kurulumlarini tara -> [(surum, exe_yolu)] (yeni once).

    Hem yeni yerlesim (runtime_root/python/<ver>/...) hem uv'nin kendi dizin
    adlari (cpython-3.12.4-...) taninir; ad surum icermezse exe sorgulanir.
    """
    root = paths.resolver().python_runtime_root
    out: list[tuple[str, str]] = []
    if not root.is_dir():
        return out
    rel = Path("python.exe") if sys.platform == "win32" else Path("bin/python3")
    for child in root.iterdir():
        if not child.is_dir():
            continue
        exe = child / rel
        if not exe.is_file():
            continue
        m = re.search(r"(?<!\d)(\d+)\.(\d+)(?:\.(\d+))?", child.name)
        version = (".".join(g for g in m.groups() if g) if m
                   else _exe_version(str(exe)))
        if version:
            out.append((version, str(exe)))
    out.sort(key=lambda item: parse_version(item[0]) or (0,), reverse=True)
    return out


def scan_system_pythons() -> list[tuple[str, str]]:
    """Sistem Python adaylari -> [(surum, exe)] (dogrulanmis)."""
    candidates: list[str] = []
    if sys.platform == "win32":
        # py launcher tum kayitli yorumlayicilari doker.
        py = shutil.which("py")
        if py:
            try:
                proc = subprocess.run([py, "-0p"], capture_output=True,
                                      text=True, timeout=30,
                                      creationflags=_NO_WINDOW)
                for line in (proc.stdout or "").splitlines():
                    path = line.split(None, 1)[-1].strip()
                    if path.lower().endswith("python.exe"):
                        candidates.append(path)
            except (OSError, subprocess.SubprocessError):
                pass
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for exe in candidates:
        key = os.path.normcase(exe)
        if key in seen:
            continue
        seen.add(key)
        version = _exe_version(exe)
        if version:
            out.append((version, exe))
    out.sort(key=lambda item: parse_version(item[0]) or (0,), reverse=True)
    return out


def _install_target(spec: RuntimeSpec, default_minor: tuple[int, int]) -> str:
    """uv'ye verilecek kurulum hedefi metni (kesin > aralik-tabani > varsayilan)."""
    if spec.version:
        return spec.version
    if spec.version_range:
        from .versions import parse_python_specifier
        lo, hi = parse_python_specifier(spec.version_range)
        if lo is not None:
            target = lo
            if hi is not None and target >= hi:
                target = (hi[0], hi[1] - 1) if hi[1] > 0 else lo
            return f"{target[0]}.{target[1]}"
    return f"{default_minor[0]}.{default_minor[1]}"


def resolve_python(spec: RuntimeSpec, *,
                   default_minor: tuple[int, int] | None = None,
                   log: IO[str] | None = None,
                   uv_exe: str | None = None,
                   allow_uv_install: bool = True) -> ResolvedPython:
    """Gereksinimi saglayan Python'i coz (zincir: managed->system->uv).

    ``default_minor`` UYGULAMA varsayilanidir (yapilandirilabilir) —
    sabit bir "tek desteklenen surum" DEGILDIR; tarif kisiti her zaman
    onceliklidir. None ise TEK tanim noktasi olan
    versions.default_python_minor() gecerlidir (MCPCORE_DEFAULT_PYTHON).
    """
    if default_minor is None:
        default_minor = default_python_minor()
    attempted: list[str] = []

    if spec.prefer_managed:
        for version, exe in scan_managed_pythons():
            if _matches(version, spec):
                return ResolvedPython(version, exe, "managed")
        attempted.append("managed")

    if spec.allow_system_fallback:
        for version, exe in scan_system_pythons():
            if _matches(version, spec):
                return ResolvedPython(version, exe, "system")
        attempted.append("system")

    # bundled: bugun paketlenmis Python yok; kanca gelecege acik.
    attempted.append("bundled(yok)")

    if allow_uv_install:
        target = _install_target(spec, default_minor)
        try:
            uvtool.run_uv_python_install(target, log=log, uv_exe=uv_exe)
        except uvtool.UvUntrustedMountError:
            # Windows yol/mount sinifi: guvenli env/cwd ile BIR kez daha
            # (build_safe_uv_env zaten copy modu kurar; gecici durum olabilir).
            try:
                uvtool.run_uv_python_install(target, log=log, uv_exe=uv_exe)
            except uvtool.UvError as exc:
                attempted.append(f"uv-install({target}: yol/mount hatasi)")
                # Son care: kisidi saglayan sistem Python'u (izin durumuna
                # bakilmaksizin bildir — kullanim karari cagiranin).
                for version, exe in scan_system_pythons():
                    if _matches(version, spec):
                        return ResolvedPython(version, exe, "system")
                raise RuntimeError(_fail_message(spec, attempted)) from exc
        except uvtool.UvError as exc:
            attempted.append(f"uv-install({target})")
            raise RuntimeError(_fail_message(spec, attempted)) from exc
        found = uvtool.run_uv_python_find(target, uv_exe=uv_exe)
        if found:
            version = _exe_version(found) or target
            if _matches(version, spec):
                return ResolvedPython(version, found, "uv-install")
        # kurulum sonrasi yonetilen taramada gorunmeli
        for version, exe in scan_managed_pythons():
            if _matches(version, spec):
                return ResolvedPython(version, exe, "uv-install")
        attempted.append(f"uv-install({target}: dogrulanamadi)")

    raise RuntimeError(_fail_message(spec, attempted))


def _fail_message(spec: RuntimeSpec, attempted: list[str]) -> str:
    need = spec.version or spec.version_range or "(kisit yok)"
    return (f"Uygun Python bulunamadi. Gereken: {need}. "
            f"Denenen kaynaklar: {', '.join(attempted) or '-'}.")


def validate_venv_interpreter(venv_python: Path, spec: RuntimeSpec,
                              *, log: IO[str] | None = None) -> str:
    """Venv yorumlayicisini calistirip surumunu KISITA gore dogrula.

    Donen deger gercek surum; uyusmazlikta RuntimeError (venv AKTIVE
    EDILMEMELI — 'wrong Python version' kurali)."""
    version = _exe_version(str(venv_python))
    if not version:
        raise RuntimeError(
            f"Venv yorumlayicisi calismiyor: {venv_python}")
    if log is not None:
        try:
            log.write(f"[venv] python {version} @ {venv_python}\n")
        except (OSError, ValueError):
            pass
    if not _matches(version, spec):
        need = spec.version or spec.version_range or "?"
        raise RuntimeError(
            f"Venv Python surumu uyusmuyor: kurulu {version}, gereken {need}")
    return version
