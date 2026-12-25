"""Guncelleme bekleyicisi (helper) betigi uretimi ve baslatma.

Bekleyici, ana surec PID'inin olmesini bekleyip installer'i baslatan ve
SONUCU (installer PID, cikis kodu, zaman damgalari, hata) JSON olarak yazan
ayrik bir PowerShell surecidir. "Installer baslatildi" tek basina basari
sayilmaz; sonuc dosyasi bir sonraki aciliste verifier tarafindan okunur.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


INSTALLER_TIMEOUT_MS = 15 * 60 * 1000


def ps_single_quote(value: str) -> str:
    """Bir yolu PowerShell tek-tirnakli string literali olarak guvenli hale
    getir (icindeki tek tirnak ikilenir). Bosluk/Turkce/Unicode iceren yollar
    (ornegin 'C:\\Users\\Ali Veli\\...') boylece dogru aktarilir."""
    return "'" + str(value).replace("'", "''") + "'"


def powershell_exe() -> str | None:
    """Calistirilabilir PowerShell yolunu coz (PATH + bilinen System32 yolu).

    Bekleyici 'powershell'i PATH'te varsayiyordu; PATH bozuksa Popen sessizce
    FileNotFoundError veriyordu. pwsh (PowerShell 7) ve System32 mutlak yolu
    da denenir; hicbiri yoksa None."""
    for name in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    sysroot = os.environ.get("SystemRoot") or r"C:\Windows"
    fallback = os.path.join(
        sysroot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return fallback if os.path.exists(fallback) else None


def build_helper_script(pid: int, installer: Path, result_path: Path,
                        log_path: Path,
                        installer_args: list[str] | None = None,
                        restart_exe: Path | str | None = None,
                        expected_sha256: str = "",
                        signer_thumbprint: str = "") -> str:
    """PID'i bekleyip installer'i calistiran ve SONUC JSON'u yazan betik.

    Sonuc dosyasi iki kez yazilir: installer baslatilir baslatilmaz (PID
    kaydi; bekleyici sonradan olurse bile PID bilinir) ve installer cikisi
    sonrasi (cikis kodu + zaman damgalari + hata). Zamanlar Unix saniyesi.

    ``restart_exe`` verilirse: installer 0 cikis koduyla bittiginde ve
    uygulama HALIHAZIRDA calismiyorsa (sessiz kurulumda Inno'nun postinstall
    Run'i skipifsilent nedeniyle atlanir) uygulama yeniden baslatilir —
    kullanici "Kur ve Yeniden Baslat" dedi; uygulama geri gelmeli.
    """
    q = ps_single_quote
    args_ps = ""
    if installer_args:
        joined = ",".join(q(str(a)) for a in installer_args)
        args_ps = f" -ArgumentList @({joined})"
    verify_ps = ""
    expected_hash = str(expected_sha256 or "").strip().upper()
    expected_signer = re.sub(
        r"[^0-9A-Fa-f]", "", str(signer_thumbprint or "")).upper()
    if expected_hash or expected_signer:
        if not re.fullmatch(r"[0-9A-F]{64}", expected_hash):
            raise ValueError("Helper icin gecerli SHA-256 zorunlu")
        if not re.fullmatch(r"[0-9A-F]{40}", expected_signer):
            raise ValueError("Helper icin gecerli signer thumbprint zorunlu")
        verify_ps = f"""
  Write-Log "installer son kez dogrulaniyor"
  $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath {q(str(installer))}).Hash.ToUpperInvariant()
  if ($actualHash -cne {q(expected_hash)}) {{
    throw "installer SHA-256 bekleme sirasinda degisti"
  }}
  $signature = Get-AuthenticodeSignature -LiteralPath {q(str(installer))}
  $actualSigner = if ($signature.SignerCertificate) {{
    ($signature.SignerCertificate.Thumbprint -replace '[^0-9A-Fa-f]', '').ToUpperInvariant()
  }} else {{ '' }}
  if (($signature.Status -ne 'Valid') -or ($actualSigner -cne {q(expected_signer)})) {{
    throw "installer Authenticode imzasi veya signer'i bekleme sirasinda degisti"
  }}"""
    shell_wait_ps = ""
    restart_ps = ""
    if restart_exe:
        exe = Path(restart_exe)
        # KRITIK: backend PID'inin olmesi yetmez — .NET kabugu (asil EXE)
        # kapanis isaretini gorup kendini kapatana kadar bekle (mutex + EXE
        # dosya kilidi ancak o zaman serbest kalir). Kabuk crash monitoru
        # 2 sn'de bir bakar; 45 sn ust sinir bol guvenlik payidir. Sure
        # dolarsa yine devam edilir: installer'in taskkill guvenlik agi var,
        # ama normal yolda ona hic gerek kalmamali (Inno onerisi: "setup
        # baslamadan uygulamadan TAMAMEN cikin").
        shell_wait_ps = f"""
  Write-Log "kabuk sureci ({exe.stem}) bekleniyor"
  for ($j = 0; $j -lt 180; $j++) {{
    if (-not (Get-Process -Name {q(exe.stem)} -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 250
  }}
  if (Get-Process -Name {q(exe.stem)} -ErrorAction SilentlyContinue) {{
    throw "kabuk 45 saniye icinde kapanmadi; installer baslatilmadi"
  }} else {{
    Write-Log "kabuk kapandi; kilitler serbest"
  }}"""
        restart_ps = f"""
  if ($proc.ExitCode -eq 0) {{
    Start-Sleep -Milliseconds 800
    if (-not (Get-Process -Name {q(exe.stem)} -ErrorAction SilentlyContinue)) {{
      Write-Log "uygulama yeniden baslatiliyor"
      try {{ Start-Process -FilePath {q(str(exe))} -ArgumentList @('--open') }} catch {{
        Write-Log ("yeniden baslatma hatasi: " + $_.Exception.Message)
      }}
    }}
  }}"""
    return fr"""$ErrorActionPreference='Continue'
$result = [ordered]@{{
  helper_started_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  helper_finished_at = $null
  waited_pid = {int(pid)}
  installer_path = {q(str(installer))}
  installer_pid = $null
  installer_started_at = $null
  installer_finished_at = $null
  installer_exit_code = $null
  error = $null
}}
function Write-Result {{
  try {{
    ($result | ConvertTo-Json) | Set-Content -Path {q(str(result_path))} -Encoding utf8
  }} catch {{}}
}}
function Write-Log([string]$m) {{
  try {{
    Add-Content -Path {q(str(log_path))} -Value ("[" + (Get-Date -Format o) + "] " + $m) -Encoding utf8
  }} catch {{}}
}}
Write-Result
Write-Log "bekleyici basladi; PID {int(pid)} bekleniyor"
try {{
  $p = {int(pid)}
  for ($i = 0; $i -lt 1200; $i++) {{
    if (-not (Get-Process -Id $p -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 250
  }}
  if (Get-Process -Id $p -ErrorAction SilentlyContinue) {{
    throw "backend sureci 5 dakika icinde kapanmadi; installer baslatilmadi"
  }}
  Write-Log "backend sureci kapandi"{shell_wait_ps}{verify_ps}
  # EXE dosya kilidi + mutex'in OS tarafindan tam birakilmasi icin ek bekleme
  Start-Sleep -Milliseconds 600
  Write-Log "installer baslatiliyor"
  $result.installer_started_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  $proc = Start-Process -FilePath {q(str(installer))}{args_ps} -PassThru
  $result.installer_pid = $proc.Id
  Write-Result
  Write-Log ("installer PID " + $proc.Id + " calisiyor; cikis bekleniyor")
  if (-not $proc.WaitForExit({INSTALLER_TIMEOUT_MS})) {{
    $result.error = "installer 15 dakika icinde tamamlanmadi"
    Write-Log ("hata: " + $result.error + "; process agaci kapatiliyor")
    try {{
      & "$env:SystemRoot\System32\taskkill.exe" /PID $proc.Id /T /F | Out-Null
      $proc.WaitForExit(5000) | Out-Null
    }} catch {{}}
    $result.installer_finished_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  }} else {{
    $result.installer_exit_code = $proc.ExitCode
    $result.installer_finished_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    Write-Log ("installer bitti; cikis kodu " + $proc.ExitCode)
{restart_ps}
  }}
}} catch {{
  $result.error = "$($_.Exception.Message)"
  Write-Log ("hata: " + $result.error)
}}
$result.helper_finished_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
Write-Result
"""


def spawn_helper_script(script_path: Path) -> int:
    """Betigi AYRIK (detached) gizli PowerShell sureci olarak baslat.

    ONEMLI: DETACHED_PROCESS ile CREATE_NO_WINDOW BIRLIKTE gecersizdir
    (CreateProcess WinError 87 -> Popen exception, bekleyici hic dogmaz).
    Detached zaten pencere/konsol acmaz; -WindowStyle Hidden yeter. Surec
    yeni process grubunda dogar; os._exit ile kapanmamizdan etkilenmez
    (Windows ust surec olunce cocugu oldurmez, Job Object atanmaz).
    Donen deger bekleyici PID'idir."""
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    powershell = powershell_exe()
    if not powershell:
        raise RuntimeError(
            "PowerShell bulunamadi; guncelleme bekleyicisi baslatilamadi.")
    proc = subprocess.Popen(
        [powershell, "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", str(script_path)],
        creationflags=flags,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    return proc.pid


def spawn_installer_posix(installer: Path) -> int:
    """POSIX: kendi-kendine guncelleme akisi Windows'a ozeldir; yine de
    gelistirme/test icin installer'i dogrudan baslat."""
    proc = subprocess.Popen([str(installer)], close_fds=True,
                            start_new_session=True)
    return proc.pid
