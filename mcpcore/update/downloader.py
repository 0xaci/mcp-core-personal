"""latest.json ayristirma + dosya butunlugu.

Ag cagrilari (urlopen/download + retry politikasi) KASITLI olarak
koordinatordedir (mcpcore.modules.app_update): testler o modul adlarini
yamalar ve retry davranisi kullanici-gorunurdur. Burada yalniz SAF mantik
bulunur: payload dogrulama/alias cozumu ve sha256.
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from pathlib import Path
from typing import Any


_RELEASE_VERSION_RE = re.compile(
    r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\."
    r"(?:0|[1-9][0-9]{0,5})"
)


def is_valid_release_version(version: str) -> bool:
    return _RELEASE_VERSION_RE.fullmatch(str(version or "")) is not None


def parse_latest_payload(payload: Any) -> dict[str, Any]:
    """latest.json govdesini normalize et; sema hatasinda ValueError.

    Alias'lar: version|latest_version, download_url|installer_url|url."""
    if not isinstance(payload, dict):
        raise ValueError("latest.json object olmali")
    version = str(
        payload.get("version") or payload.get("latest_version") or ""
    ).strip()
    if not is_valid_release_version(version):
        raise ValueError("latest.json version alani X.Y.Z biciminde olmali")
    download_url = str(
        payload.get("download_url")
        or payload.get("installer_url")
        or payload.get("url")
        or ""
    ).strip()
    if urllib.parse.urlsplit(download_url).scheme.lower() != "https":
        raise ValueError("latest.json installer URL'i HTTPS olmali")
    checksum = str(payload.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("latest.json gecerli SHA-256 icermiyor")
    release_notes_url = str(payload.get("release_notes_url") or "").strip()
    if (release_notes_url and
            urllib.parse.urlsplit(release_notes_url).scheme.lower() != "https"):
        raise ValueError("latest.json release notes URL'i HTTPS olmali")
    return {
        "version": version,
        "download_url": download_url,
        "release_notes_url": release_notes_url,
        "release_notes": str(payload.get("release_notes") or "").strip(),
        "sha256": checksum,
        "published_at": str(payload.get("published_at") or "").strip(),
    }


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
