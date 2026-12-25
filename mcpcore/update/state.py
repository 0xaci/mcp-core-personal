"""Guncelleme durum makinesi sabitleri — TEK tanim noktasi.

Fazlar kalici durumda (StateModule ns=STATE_NS) saklanir; UI boolean
bayraklar + last_error uzerinden okur, faz adlari tani/log icindir.

Ayrica GUNCELLEME-KAPANISI ISARETI (restart marker) burada yasar: backend,
installer bekleyicisini dogurmadan HEMEN once app.lock.json ile ayni dizine
`update-restart.json` yazar. .NET kabugu backend'in kapandigini gorunce bu
dosyaya bakar: taze ise bu bir CRASH DEGIL guncelleme kapanisidir — kabuk
hata ekrani gostermek yerine SESSIZCE tam kapanir (mutex + EXE kilidi
serbest kalir; installer zorla oldurmek zorunda kalmaz). Iki taraf ayni
dosya adini bilmek zorundadir: desktop-shell/PythonBackendService.cs
(CandidateRuntimeFiles) ile senkron tutulmali.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Final

STATE_NS: Final = "app_update"

PHASE_IDLE: Final = "idle"
PHASE_CHECKING: Final = "checking"
PHASE_AVAILABLE: Final = "available"
PHASE_DOWNLOADING: Final = "downloading"
PHASE_DOWNLOADED: Final = "downloaded"
PHASE_PREPARING: Final = "preparing"
PHASE_HELPER_STARTED: Final = "helper_started"
PHASE_INSTALLING: Final = "installing"
PHASE_RESTARTING: Final = "restarting"
PHASE_VERIFYING: Final = "verifying"
PHASE_COMPLETED: Final = "completed"
PHASE_FAILED: Final = "failed"

#: Tum gecerli fazlar (dogrulama/tani icin).
ALL_PHASES: Final = (
    PHASE_IDLE, PHASE_CHECKING, PHASE_AVAILABLE, PHASE_DOWNLOADING,
    PHASE_DOWNLOADED, PHASE_PREPARING, PHASE_HELPER_STARTED,
    PHASE_INSTALLING, PHASE_RESTARTING, PHASE_VERIFYING,
    PHASE_COMPLETED, PHASE_FAILED,
)

#: Guncelleme-kapanisi isaret dosyasi (app.lock.json ile ayni dizinde;
#: .NET kabugu ayni adi bilir — degistirirsen PythonBackendService.cs'i de
#: degistir).
RESTART_MARKER_NAME: Final = "update-restart.json"

#: Kabuk bu sureden daha eski isareti YOK sayar (bayat kalinti; gercek
#: crash'i guncelleme sanmayalim). app_update.INSTALL_STALE_SECONDS ile ayni
#: buyukluk sinifindadir.
RESTART_MARKER_MAX_AGE: Final = 15 * 60


def restart_marker_path() -> Path:
    from .. import paths
    return paths.runtime_state_dir() / RESTART_MARKER_NAME


def write_restart_marker(target_version: str) -> None:
    """Guncelleme kapanisi ISARETINI yaz (bekleyici dogmadan HEMEN once).

    Best-effort: yazilamazsa guncelleme durmaz — kabuk eski davranisa
    (hata ekrani) duser, installer'in zorla-kapatma guvenlik agi devrededir."""
    marker = restart_marker_path()
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({
            "target_version": str(target_version or ""),
            "ts": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def clear_restart_marker() -> None:
    try:
        restart_marker_path().unlink(missing_ok=True)
    except OSError:
        pass


def read_restart_marker() -> dict[str, Any]:
    """Isareti oku (yok/bozuk -> {})."""
    try:
        raw = restart_marker_path().read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}
