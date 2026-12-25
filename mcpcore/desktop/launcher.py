"""Small helpers shared by source, packaged and tray launchers."""

from __future__ import annotations

import time

from . import instance


def shutdown_existing(timeout_s: float = 8.0) -> bool:
    """Calisan ornegi durdur: once graceful (/api/shutdown), bitmezse ZORLA.

    Restart/quit'te eski instance KESIN kapanmali; aksi halde port degisikligi
    sonrasi eski ornek ayakta kalip hata verir ve yeni ornekle birlikte
    taskbar/ikon karisir. Graceful kapanma sure asarsa veya gateway zaten
    yanit vermiyorsa, kayitli PID'in surec agaci taskkill /T /F ile oldurulur
    ve bayat kilit temizlenir."""
    existing = instance.existing_instance()
    if not existing:
        return False
    pid = existing.get("pid")
    url = str(existing.get("dashboard_url") or "")
    instance.request_shutdown(url)  # best-effort; basarisiz olsa da devam
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not instance.existing_instance():
            return True
        time.sleep(0.25)
    # Graceful kapanma zamaninda bitmedi -> zorla oldur (yeni ornek temiz
    # baslayabilsin; kilit/mutex serbest kalsin).
    instance.force_kill(pid)
    for _ in range(40):  # OS surecini toplayip kilidi birakana kadar ~4 sn
        if not instance.pid_alive(pid):
            break
        time.sleep(0.1)
    if pid and not instance.pid_alive(pid):
        instance.clear_lock_if_pid(int(pid))  # bayat kilit kaydini temizle
    return not instance.existing_instance()
