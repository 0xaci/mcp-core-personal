"""Browser launch helpers for the Windows app shell."""

from __future__ import annotations

import os
import subprocess
import urllib.request
import webbrowser
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

BrowserMode = Literal[
    "native-webview",
    "default",
    "edge-app",
    "chrome-app",
    "firefox-browser",
    "default-browser",
]


def _candidate_paths(names: list[str]) -> list[Path]:
    roots = [
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("LocalAppData"),
    ]
    found: list[Path] = []
    for root in roots:
        if not root:
            continue
        base = Path(root)
        found.extend(base / name for name in names)
    return found


def _edge_path() -> Path | None:
    for path in _candidate_paths([
        "Microsoft/Edge/Application/msedge.exe",
        "Microsoft/Edge SxS/Application/msedge.exe",
    ]):
        if path.exists():
            return path
    return None


def _chrome_path() -> Path | None:
    for path in _candidate_paths([
        "Google/Chrome/Application/chrome.exe",
        "Google/Chrome Beta/Application/chrome.exe",
    ]):
        if path.exists():
            return path
    return None


def _firefox_path() -> Path | None:
    for path in _candidate_paths([
        "Mozilla Firefox/firefox.exe",
        "Firefox Developer Edition/firefox.exe",
    ]):
        if path.exists():
            return path
    return None


def _app_profile_dir() -> str:
    """Edge/Chrome ``--app`` penceresi icin AYRI profil dizini.

    Kendi ``--user-data-dir``'i olmadan ``--app`` penceresi kullanicinin ana
    Edge/Chrome kimligi altinda gruplanir; taskbar kendi uygulama ikonunu
    yerine tarayicininkini gosterebilir. Ayri profil -> kendi taskbar kimligi
    + sayfanin favicon'u dogru uygulama ikonu olarak cizilir.
    """
    try:
        from .. import paths
        d = paths.home() / "browser-profile"
        d.mkdir(parents=True, exist_ok=True)
        return str(d)
    except Exception:
        return ""


def _open_app(exe: Path | None, url: str) -> bool:
    if exe is None:
        return False
    args = [str(exe), f"--app={url}", "--no-first-run",
            "--no-default-browser-check"]
    profile = _app_profile_dir()
    if profile:
        args.insert(1, f"--user-data-dir={profile}")
    try:
        subprocess.Popen(
            args,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except OSError:
        return False


def _open_browser_exe(exe: Path | None, url: str) -> bool:
    if exe is None:
        return False
    try:
        subprocess.Popen(
            [str(exe), url],
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except OSError:
        return False


def _notify_opened(url: str) -> None:
    try:
        parts = urlsplit(url)
        base = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        req = urllib.request.Request(
            base.rstrip("/") + "/api/desktop/opened",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=1).read()
    except OSError:
        pass


def open_dashboard(url: str, mode: BrowserMode = "default") -> bool:
    """Dashboard'i istenen tarayici moduyla ac (FALLBACK katmani).

    Native pencere (``native-webview``) ``app_shell.AppShell`` tarafindan
    yonetilir; bu modul yalniz native shell yoksa/secilmediyse fallback'tir.
    ``native-webview`` buraya gelirse (native acilamadi demektir) varsayilan
    app-mode zincirine dusulur. Varsayilan fallback sirasi:
    edge-app -> chrome-app -> default-browser -> firefox-browser (Firefox
    ``--app`` sunmaz, en sona alinir)."""
    opened = False
    if mode == "edge-app":
        opened = _open_app(_edge_path(), url) or webbrowser.open(url)
    elif mode == "chrome-app":
        opened = _open_app(_chrome_path(), url) or webbrowser.open(url)
    elif mode == "firefox-browser":
        opened = _open_browser_exe(_firefox_path(), url) or webbrowser.open(url)
    elif mode == "default-browser":
        opened = webbrowser.open(url)
    elif _open_app(_edge_path(), url):
        opened = True
    elif _open_app(_chrome_path(), url):
        opened = True
    elif webbrowser.open(url):
        opened = True
    else:
        opened = _open_browser_exe(_firefox_path(), url)
    if opened:
        _notify_opened(url)
    return opened
