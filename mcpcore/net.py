"""HTTPS indirme/istek yardimcilari — kurumsal ag (TLS araya-girme) dayanikli.

Kurumsal aglarda proxy/DLP cihazlari TLS'i kendi kok sertifikalariyla yeniden
imzalar; Python'un varsayilan dogrulamasi bu durumda
'CERTIFICATE_VERIFY_FAILED' verir. Strateji sirasi:

1. Varsayilan TLS dogrulamasi.
2. Windows CA/ROOT sertifika depolariyla zenginlestirilmis dogrulama.
Sertifika dogrulanamiyorsa baglanti reddedilir. Indirilen icerik calistirilabilir
runtime veya uygulama guncellemesi olabilecegi icin TLS dogrulamasini kapatmak
guvenli bir geri donus degildir.
"""

from __future__ import annotations

import logging
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from collections.abc import Callable
from typing import Any, Final, Literal

logger = logging.getLogger("mcpcore.net")

_CERT_ERROR_TEXT: Final = "CERTIFICATE_VERIFY_FAILED"
_USER_AGENT: Final = "mcp-core-personal"
_WINDOWS_CERT_STORES: Final = ("CA", "ROOT")
DEFAULT_MAX_DOWNLOAD_BYTES: Final = 4 * 1024 * 1024 * 1024
_COPY_CHUNK_BYTES: Final = 1024 * 1024

Strategy = Literal["default", "store"]
UrlValidator = Callable[[str], str]
_PLAN: Final[dict[Strategy, tuple[Strategy, ...]]] = {
    "default": ("default", "store"),
    "store": ("store",),
}

_win_ctx: ssl.SSLContext | None = None

#: Oturum icinde ogrenilen calisan strateji. Sonraki istekler dogrudan
#: bununla baslar; uygulama yeniden basladiginda sifirlanir.
_strategy: Strategy = "default"


def _is_cert_error(exc: BaseException) -> bool:
    """Hatanin TLS sertifika dogrulama hatasi olup olmadigini anla."""
    if isinstance(exc, ssl.SSLCertVerificationError):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ssl.SSLCertVerificationError):
            return True
    return _CERT_ERROR_TEXT in str(exc)


def _windows_store_context() -> ssl.SSLContext | None:
    """Windows CA/ROOT depolarindaki kokleri yukleyen TLS baglami."""
    if sys.platform != "win32":
        return None

    global _win_ctx
    if _win_ctx is not None:
        return _win_ctx

    ctx = ssl.create_default_context()
    loaded = 0
    for store in _WINDOWS_CERT_STORES:
        try:
            for cert, encoding, _trust in ssl.enum_certificates(store):
                if encoding != "x509_asn":
                    continue
                try:
                    ctx.load_verify_locations(cadata=cert)
                    loaded += 1
                except ssl.SSLError:
                    continue
        except OSError:
            continue

    logger.info("Windows sertifika deposundan %d kok yuklendi", loaded)
    _win_ctx = ctx
    return _win_ctx


def verified_ssl_contexts() -> tuple[ssl.SSLContext, ...]:
    """Verified TLS contexts in normal then Windows enterprise-store order."""
    contexts = [ssl.create_default_context()]
    windows = _windows_store_context()
    if windows is not None:
        contexts.append(windows)
    return tuple(contexts)


def _open_with_strategy(
    req: urllib.request.Request,
    stage: Strategy,
    *,
    timeout: float,
    redirect_validator: UrlValidator | None = None,
) -> Any:
    if redirect_validator is not None:
        class ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, request, fp, code, msg, headers, newurl):
                return super().redirect_request(
                    request, fp, code, msg, headers,
                    redirect_validator(newurl))

        handlers: list[Any] = [ValidatingRedirectHandler()]
        if stage == "store":
            ctx = _windows_store_context()
            if ctx is None:
                return None
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        opener = urllib.request.build_opener(*handlers)
        return opener.open(req, timeout=timeout)

    if stage == "default":
        return urllib.request.urlopen(req, timeout=timeout)

    if stage == "store":
        ctx = _windows_store_context()
        if ctx is None:
            return None
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)

    raise ValueError(f"Bilinmeyen TLS stratejisi: {stage}")


def urlopen_robust(
    url: str,
    *,
    timeout: float = 30,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    method: str | None = None,
    url_validator: UrlValidator | None = None,
) -> Any:
    """urlopen; sertifika dogrulama hatasinda kademeli geri cekilme.

    ``url_validator`` ilk URL'yi ve HTTP yonlendirmelerini istek
    gonderilmeden once denetler. SSRF-duyarli metadata okuyuculari bu sayede
    urllib'in otomatik yonlendirmesiyle yerel bir adrese gecemez.
    """
    global _strategy

    if url_validator is not None:
        url = url_validator(url)

    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"User-Agent": _USER_AGENT, **(headers or {})},
    )
    last_exc: BaseException | None = None

    for stage in _PLAN[_strategy]:
        try:
            response = _open_with_strategy(
                req, stage, timeout=timeout,
                redirect_validator=url_validator)
            if response is None:
                continue
            _strategy = stage
            return response
        except Exception as exc:
            if not _is_cert_error(exc):
                raise
            last_exc = exc

    if last_exc is None:  # platformda denenebilir strateji kalmadi
        raise RuntimeError("TLS baglanti stratejisi bulunamadi")
    raise last_exc


def download(
    url: str,
    target: Path,
    *,
    timeout: float = 300,
    headers: dict[str, str] | None = None,
    max_bytes: int | None = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> None:
    """URL'i atomik olarak dosyaya indir.

    Ag hatasinda mevcut hedef korunur ve yarim dosya calisan binary/arsiv
    sanilmaz. Gecici dosya ayni dizindedir; os.replace ayni dosya sistemi
    icinde atomik etkinlestirme saglar. Runtime ve guncelleme icerigi
    calistirilabilir oldugu icin hem ilk URL hem yonlendirme sonrasi nihai URL
    HTTPS olmak zorundadir.
    """
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise ValueError("Calistirilabilir indirmeler HTTPS kullanmalidir")
    if max_bytes is not None and max_bytes <= 0:
        raise ValueError("max_bytes pozitif olmali veya None olmali")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(
        f".{target.name}.download-{uuid.uuid4().hex}.tmp"
    )

    try:
        with urlopen_robust(url, timeout=timeout, headers=headers) as resp, \
                temporary.open("wb") as out:
            final_url = getattr(resp, "geturl", lambda: url)()
            if urllib.parse.urlsplit(final_url).scheme.lower() != "https":
                raise RuntimeError(
                    "HTTPS indirmesi guvensiz bir protokole yonlendirildi")
            declared = getattr(resp, "headers", {}).get("Content-Length")
            if declared and max_bytes is not None:
                try:
                    if int(declared) > max_bytes:
                        raise RuntimeError(
                            "Indirme bildirilen boyut sinirini asiyor")
                except ValueError:
                    # Bozuk Content-Length'e guvenme; gercek akisi yine say.
                    pass
            written = 0
            while True:
                chunk = resp.read(_COPY_CHUNK_BYTES)
                if not chunk:
                    break
                written += len(chunk)
                if max_bytes is not None and written > max_bytes:
                    raise RuntimeError("Indirme boyut sinirini asti")
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
