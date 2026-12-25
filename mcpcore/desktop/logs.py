"""Log path helpers for desktop launchers and tray menus."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .. import paths


def logs_dir() -> Path:
    return paths.home() / "logs"


def app_log_path() -> Path:
    return logs_dir() / "app.log"


def open_logs_folder() -> bool:
    folder = logs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        try:
            subprocess.Popen(
                ["explorer", str(folder)],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True
        except OSError:
            return False
    return False
