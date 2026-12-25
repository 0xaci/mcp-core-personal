"""Guvenli uv calistirma katmani.

TUM uv alt surec cagrilari bu katmandan gecer. Cocuk surec ortami merkezi
yol cozumleyiciden (paths.resolver) ACIKCA kurulur; kullanici/makine ortam
degiskenlerine guvenilmez. Her uv cagrisi guvenli bir runtime dizininde
(cwd) calisir — ASLA uygulama kurulum dizini, MCP paket dizini veya
rastgele calisma dizini kullanilmaz.

uv YALNIZ Python 3.13 icin degildir: tarifin istedigi HERHANGI bir Python
surumu bu katmanla kurulur/bulunur. Windows "untrusted mount point
(os error 448)" imzasi surum-bagimsiz yakalanir ve tipli hata
(UvUntrustedMountError) olarak yukseltilir; cagiran katman temiz-dene/
fallback politikasini bu tip uzerinden uygular.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import IO, Any

from .. import paths
from .validation import validate_runtime_path

#: uv'nin yorumlayici inceleme hatasinin surum-BAGIMSIZ imzalari.
_UNTRUSTED_SIGNS = (
    "untrusted mount point",
    "failed to inspect python interpreter",
    "os error 448",
    "failed to create python minor version link directory",
)

_NO_WINDOW = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
              if sys.platform == "win32" else 0)


class UvError(RuntimeError):
    """uv alt sureci basarisiz; ``output`` son cikti kuyrugunu tasir."""

    def __init__(self, args: list[str], returncode: int, output: str) -> None:
        self.cmd = list(args)
        self.returncode = returncode
        self.output = output
        super().__init__(
            f"uv komutu basarisiz (kod {returncode}): {' '.join(args[:4])}…")


class UvUntrustedMountError(UvError):
    """Windows yol/mount sinifi hata (os error 448 vb.) — HERHANGI bir
    Python surumu icin gecerli; cagiran temiz-dene/fallback uygular."""


def is_untrusted_mount_output(text: str) -> bool:
    low = str(text or "").lower()
    return any(sign in low for sign in _UNTRUSTED_SIGNS)


def build_safe_uv_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """uv cocuk sureci icin ortam: TUM uv dizinleri merkezi cozumleyiciden.

    Kullanici-seviyesi UV_* degiskenleri onemsizlestirilir (uzerine yazilir);
    boylece davranis kurulum modundan bagimsiz DETERMINISTIKTIR.
    """
    r = paths.resolver()
    for d in (r.uv_data_dir, r.uv_cache_dir, r.uv_tool_dir, r.uv_bin_dir,
              r.uv_python_install_dir):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass                    # validate asamasi net hata verecektir
    env = {
        **os.environ,
        "UV_DATA_DIR": str(r.uv_data_dir),
        "UV_PYTHON_INSTALL_DIR": str(r.uv_python_install_dir),
        "UV_CACHE_DIR": str(r.uv_cache_dir),
        "UV_TOOL_DIR": str(r.uv_tool_dir),
        "UV_PYTHON_BIN_DIR": str(r.uv_bin_dir),
        # Windows'ta hardlink/reflink modu 'untrusted mount point (os error
        # 448)' uretebilir; copy modu bu sinifi tamamen kaldirir.
        "UV_LINK_MODE": "copy",
        "UV_NO_CONFIG": "1",
        "UV_NO_PROGRESS": "1",
        "UV_VENV_RELOCATABLE": "0",
    }
    if extra:
        env.update(extra)
    return env


def safe_uv_cwd() -> Path:
    """uv icin guvenli calisma dizini: aktif modun runtime koku.

    machine/user: %LOCALAPPDATA%\\MCP-CORE Personal\\runtimes
    dev:          MCPCORE_HOME/runtimes
    (ProgramData terk edildi: 'untrusted mount point / os error 448'.)
    """
    root = paths.resolver().runtime_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def run_uv(args: list[str], *,
           timeout: float | None = None,
           check: bool = True,
           log: IO[str] | None = None,
           extra_env: dict[str, str] | None = None,
           uv_exe: str | None = None) -> subprocess.CompletedProcess:
    """uv'yi guvenli env + cwd ile calistir; cikti yakalanir ve log'a yazilir.

    Basarisizlikta cikti untrusted-mount imzasi tasiyorsa
    UvUntrustedMountError, degilse UvError yukselir (check=True iken).
    """
    exe = uv_exe or "uv"
    cmd = [exe, *[str(a) for a in args]]
    proc = subprocess.run(
        cmd,
        env=build_safe_uv_env(extra_env),
        cwd=str(safe_uv_cwd()),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    if log is not None and output:
        try:
            log.write(output)
            log.flush()
        except (OSError, ValueError):
            pass
    if check and proc.returncode != 0:
        tail = output[-4000:]
        if is_untrusted_mount_output(tail):
            raise UvUntrustedMountError(cmd, proc.returncode, tail)
        raise UvError(cmd, proc.returncode, tail)
    return proc


def run_uv_python_install(version: str, *,
                          log: IO[str] | None = None,
                          timeout: float = 600.0,
                          uv_exe: str | None = None
                          ) -> subprocess.CompletedProcess:
    """Istenen HERHANGI bir Python surumunu yonetilen dizine kur.

    Kurulum hedefi kurulumdan ONCE dogrulanir — 448 sinifi yol
    sorunlari uv'ye gitmeden yakalanip net raporlanir.
    """
    r = paths.resolver()
    validate_runtime_path(r.uv_python_install_dir,
                          purpose=f"python {version} kurulumu")
    return run_uv(["python", "install", str(version), "--no-config"],
                  timeout=timeout, log=log, uv_exe=uv_exe)


def run_uv_python_find(version_or_range: str, *,
                       uv_exe: str | None = None) -> str:
    """Belirtilen surum/araligi saglayan Python yorumlayicisini bul.

    Bulunamazsa bos string (hata degil — cagiran fallback zincirini surdurur).
    """
    try:
        proc = run_uv(["python", "find", str(version_or_range),
                       "--no-config"], timeout=60, check=False,
                      uv_exe=uv_exe)
    except OSError:
        return ""
    if proc.returncode != 0:
        return ""
    line = (proc.stdout or "").strip().splitlines()
    return line[0].strip() if line else ""


def run_uv_venv(venv_dir: Path, python_version_or_exe: str, *,
                log: IO[str] | None = None,
                timeout: float = 300.0,
                uv_exe: str | None = None) -> subprocess.CompletedProcess:
    """Venv'i NIHAI yolda (relocatable DEGIL) olustur."""
    validate_runtime_path(Path(venv_dir).parent, purpose="venv olusturma")
    return run_uv(["venv", "--python", str(python_version_or_exe),
                   "--no-config", str(venv_dir)],
                  timeout=timeout, log=log, uv_exe=uv_exe)


def run_uv_pip_install(venv_python: Path, package: str, *,
                       extra_args: list[str] | None = None,
                       log: IO[str] | None = None,
                       timeout: float = 600.0,
                       uv_exe: str | None = None
                       ) -> subprocess.CompletedProcess:
    """Paketi venv'e uv pip ile kur (copy link-mode acik)."""
    args = ["pip", "install", "--python", str(venv_python), "--no-config",
            "--link-mode", "copy", *(extra_args or []),
            "--upgrade", str(package)]
    return run_uv(args, timeout=timeout, log=log, uv_exe=uv_exe)


def run_uv_pip_check(venv_python: Path, *,
                     log: IO[str] | None = None,
                     timeout: float = 120.0,
                     uv_exe: str | None = None) -> subprocess.CompletedProcess:
    return run_uv(["pip", "check", "--python", str(venv_python),
                   "--no-config"], timeout=timeout, log=log, uv_exe=uv_exe)


def uv_diagnostics() -> dict[str, Any]:
    """Tani ciktisi: uv env/cwd cozumu (sir icermez — yalniz yollar)."""
    r = paths.resolver()
    return {
        "uv_cwd": str(r.runtime_root),
        "UV_DATA_DIR": str(r.uv_data_dir),
        "UV_PYTHON_INSTALL_DIR": str(r.uv_python_install_dir),
        "UV_CACHE_DIR": str(r.uv_cache_dir),
        "UV_TOOL_DIR": str(r.uv_tool_dir),
        "UV_PYTHON_BIN_DIR": str(r.uv_bin_dir),
        "UV_LINK_MODE": "copy",
        "UV_NO_CONFIG": "1",
        "UV_VENV_RELOCATABLE": "0",
    }
