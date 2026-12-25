"""Post-update dogrulama yardimcilari.

"Installer baslatildi" != basari: bekleyicinin yazdigi sonuc JSON'u okunur
ve surum karsilastirmasiyla birlikte KESIN neden cikarilir. Koordinator
(AppUpdateModule.verify_post_update) bu saf fonksiyonlari kullanir.
"""

from __future__ import annotations

import json
import hmac
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from ..i18n import t
from . import helper as _helper


def _is_windows() -> bool:
    return os.name == "nt"


def version_parts(version: str) -> tuple[int, ...]:
    parts = [int(p) for p in re.findall(r"\d+", str(version or ""))]
    return tuple(parts or [0])


def is_newer(candidate: str, current: str) -> bool:
    return version_parts(candidate) > version_parts(current)


def read_helper_result(path: str | Path) -> dict[str, Any]:
    """Bekleyicinin yazdigi sonuc JSON'unu oku (yok/bozuk -> {}).

    PowerShell Set-Content utf8 BOM'lu yazar; utf-8-sig ile okunur."""
    if not str(path or ""):
        return {}
    try:
        result_path = Path(path)
        if result_path.stat().st_size > 1024 * 1024:
            return {}
        payload = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def helper_failure_reason(helper_result: dict[str, Any]) -> str:
    """Sonuc JSON'undan KESIN basarisizlik nedeni cikar (yoksa bos metin).

    Cagiran, calisan surumun hedefe ULASMADIGINI zaten biliyor olmalidir;
    burada yalniz bekleyici/installer sinyali yorumlanir."""
    if not helper_result:
        return ""
    error = str(helper_result.get("error") or "").strip()
    if error:
        return t("app_update.helper_error", error=error)
    exit_code = helper_result.get("installer_exit_code")
    if exit_code is not None and int(exit_code) != 0:
        return t("app_update.installer_exit_nonzero", code=int(exit_code))
    if exit_code == 0:
        return t("app_update.installer_exit_zero_stale")
    return ""


def authenticode_signer_thumbprint(path: str | Path) -> str | None:
    """Return the trusted Windows Authenticode signer's SHA-1 thumbprint.

    The path is passed through a dedicated environment variable rather than
    interpolated into PowerShell source, so spaces, quotes, and metacharacters
    cannot turn an update filename into code. Failure is closed: unavailable
    PowerShell, timeout, malformed output, or an untrusted signature all return
    ``None``.
    """
    target = Path(path)
    if not _is_windows() or not target.is_file():
        return None
    powershell = _helper.powershell_exe()
    if not powershell:
        return None
    env = os.environ.copy()
    env["MCPCORE_AUTHENTICODE_PATH"] = str(target.resolve())
    script = (
        "$s=Get-AuthenticodeSignature -LiteralPath "
        "$env:MCPCORE_AUTHENTICODE_PATH;"
        "if($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate){exit 3};"
        "[Console]::Out.Write($s.SignerCertificate.Thumbprint)"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive",
             "-Command", script],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env=env,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    thumbprint = re.sub(
        r"[^0-9A-Fa-f]", "", completed.stdout or ""
    ).upper()
    if completed.returncode != 0 or not re.fullmatch(r"[0-9A-F]{40}", thumbprint):
        return None
    return thumbprint


def has_valid_authenticode_signature(path: str | Path) -> bool:
    """Windows trust policy accepts the file and exposes its signer."""
    return authenticode_signer_thumbprint(path) is not None


def has_matching_authenticode_signer(
    candidate: str | Path, reference: str | Path
) -> bool:
    """Require a candidate to be signed by the installed app's exact signer.

    Merely accepting any Windows-trusted executable would let a compromised
    update feed substitute an unrelated vendor's legitimately signed program.
    Matching the already installed shell binds updates to this product's
    release certificate.
    """
    candidate_thumbprint = authenticode_signer_thumbprint(candidate)
    reference_thumbprint = authenticode_signer_thumbprint(reference)
    return bool(
        candidate_thumbprint
        and reference_thumbprint
        and hmac.compare_digest(candidate_thumbprint, reference_thumbprint)
    )
