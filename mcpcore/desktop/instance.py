"""Single-instance metadata and lifecycle helpers."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .. import paths
from ..appmeta import APP_VERSION, APP_ID


def lock_path() -> Path:
    return paths.runtime_state_dir() / "app.lock.json"


def read_lock() -> dict[str, Any] | None:
    try:
        path = lock_path()
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def write_lock(port: int, local_url: str, dashboard_url: str) -> dict[str, Any]:
    record = {
        "app_id": APP_ID,
        "version": APP_VERSION,
        "pid": os.getpid(),
        "started_at": time.time(),
        "local_url": local_url,
        "dashboard_url": dashboard_url,
        "port": int(port),
    }
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def clear_lock_if_pid(pid: int | None = None) -> None:
    data = read_lock()
    if not data:
        return
    expected = os.getpid() if pid is None else pid
    if data.get("pid") != expected:
        return
    try:
        lock_path().unlink(missing_ok=True)
    except OSError:
        pass


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if int(pid) == os.getpid():
        return True
    if os.name == "nt":
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def force_kill(pid: int | None) -> None:
    """Eski uygulama surecini (ve cocuk agacini) ZORLA sonlandir.

    Graceful kapatma takildiginda kullanilir: aksi halde restart'ta eski
    instance ayakta kalir, gateway'i dustugu icin hata vermeye baslar ve yeni
    instance ile birlikte taskbar/ikon karisir. Windows'ta surec AGACI
    (taskkill /T) oldurulur ki cocuk MCP/tunnel surecleri de yetim kalmasin.
    """
    if not pid:
        return
    pid = int(pid)
    if pid == os.getpid():
        return
    if os.name == "nt":
        try:
            import subprocess
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass
    else:
        try:
            import signal
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        except OSError:
            pass


def url_responds(url: str | None, timeout: float = 1.5) -> bool:
    if not url:
        return False
    status_url = url.rstrip("/") + "/api/desktop/status"
    try:
        with urllib.request.urlopen(status_url, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except (OSError, urllib.error.URLError, ValueError):
        return False


def existing_instance() -> dict[str, Any] | None:
    data = read_lock()
    if not data:
        return None
    dashboard_url = str(data.get("dashboard_url") or "")
    if pid_alive(data.get("pid")) and url_responds(dashboard_url):
        return data
    try:
        lock_path().unlink(missing_ok=True)
    except OSError:
        pass
    return None


def request_shutdown(url: str | None, timeout: float = 5.0) -> bool:
    if not url:
        return False
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/api/shutdown",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (OSError, urllib.error.URLError, ValueError):
        return False
