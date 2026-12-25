"""Network transport security and atomic download regressions."""

from __future__ import annotations

import ssl
from io import BytesIO

import pytest

from mcpcore import net


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _certificate_error() -> ssl.SSLCertVerificationError:
    return ssl.SSLCertVerificationError(1, "CERTIFICATE_VERIFY_FAILED")


def test_verified_windows_store_is_the_only_tls_fallback(monkeypatch):
    """Default CA failure may use Windows roots, never an insecure context."""
    store_context = object()
    contexts = []

    def fake_urlopen(_request, **kwargs):
        contexts.append(kwargs.get("context"))
        if len(contexts) == 1:
            raise _certificate_error()
        return _Response()

    monkeypatch.setattr(net, "_strategy", "default")
    monkeypatch.setattr(net, "_windows_store_context", lambda: store_context)
    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)

    with net.urlopen_robust("https://example.test"):
        pass

    assert contexts == [None, store_context]
    assert net._strategy == "store"


def test_certificate_failure_never_disables_verification(monkeypatch):
    store_context = object()
    contexts = []

    def reject(_request, **kwargs):
        contexts.append(kwargs.get("context"))
        raise _certificate_error()

    monkeypatch.setattr(net, "_strategy", "default")
    monkeypatch.setattr(net, "_windows_store_context", lambda: store_context)
    monkeypatch.setattr(net.urllib.request, "urlopen", reject)

    with pytest.raises(ssl.SSLCertVerificationError):
        net.urlopen_robust("https://example.test")

    assert contexts == [None, store_context]
    assert "insecure" not in net._PLAN
    assert all("insecure" not in stages for stages in net._PLAN.values())


def test_url_validator_checks_initial_url_and_redirect_before_follow(monkeypatch):
    checked = []
    captured_handlers = []

    def validate(url: str) -> str:
        checked.append(url)
        if "127.0.0.1" in url:
            raise ValueError("local redirect rejected")
        return url

    class Opener:
        def open(self, _request, *, timeout):
            assert timeout == 7
            return _Response()

    def build_opener(*handlers):
        captured_handlers.extend(handlers)
        return Opener()

    monkeypatch.setattr(net, "_strategy", "default")
    monkeypatch.setattr(net.urllib.request, "build_opener", build_opener)
    with net.urlopen_robust(
            "https://metadata.example.test/server.json", timeout=7,
            url_validator=validate):
        pass

    assert checked == ["https://metadata.example.test/server.json"]
    redirect_handler = next(
        handler for handler in captured_handlers
        if isinstance(handler, net.urllib.request.HTTPRedirectHandler))
    with pytest.raises(ValueError, match="local redirect"):
        redirect_handler.redirect_request(
            None, None, 302, "Found", {},
            "https://127.0.0.1/private")
    assert checked[-1] == "https://127.0.0.1/private"


def test_executable_download_rejects_plain_http(tmp_path):
    with pytest.raises(ValueError, match="HTTPS"):
        net.download("http://example.test/runtime.exe", tmp_path / "runtime.exe")


def test_executable_download_rejects_https_downgrade(tmp_path, monkeypatch):
    class DowngradedResponse(BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "http://cdn.example.test/runtime.exe"

    target = tmp_path / "runtime.exe"
    target.write_bytes(b"known-good")
    monkeypatch.setattr(
        net, "urlopen_robust", lambda *_args, **_kwargs: DowngradedResponse(b"bad")
    )

    with pytest.raises(RuntimeError, match="guvensiz"):
        net.download("https://example.test/runtime.exe", target)
    assert target.read_bytes() == b"known-good"
    assert not list(tmp_path.glob(".*.download-*.tmp"))


def test_download_enforces_streamed_size_limit_atomically(tmp_path, monkeypatch):
    class LargeResponse(BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "https://cdn.example.test/runtime.exe"

    target = tmp_path / "runtime.exe"
    target.write_bytes(b"known-good")
    monkeypatch.setattr(
        net,
        "urlopen_robust",
        lambda *_args, **_kwargs: LargeResponse(b"123456789"),
    )

    with pytest.raises(RuntimeError, match="boyut sinirini"):
        net.download("https://example.test/runtime.exe", target, max_bytes=8)
    assert target.read_bytes() == b"known-good"
    assert not list(tmp_path.glob(".*.download-*.tmp"))


def test_download_rejects_declared_oversize_before_writing(tmp_path, monkeypatch):
    class DeclaredLargeResponse(BytesIO):
        headers = {"Content-Length": "9"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "https://cdn.example.test/runtime.exe"

    target = tmp_path / "runtime.exe"
    monkeypatch.setattr(
        net,
        "urlopen_robust",
        lambda *_args, **_kwargs: DeclaredLargeResponse(b"123456789"),
    )

    with pytest.raises(RuntimeError, match="bildirilen boyut"):
        net.download("https://example.test/runtime.exe", target, max_bytes=8)
    assert not target.exists()
