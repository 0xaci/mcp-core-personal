"""Single-instance guard — yalniz 1 uygulama ornegi calissin.

Cok-platform ATOMIK dosya kilidi (Windows: ``msvcrt.locking``, POSIX:
``fcntl.flock``) tek-instance garantisinin BIRINCIL kaynagidir: iki surec ayni
anda baslasa bile yalniz biri kilidi alir (race yok). Windows'ta EK olarak adli
mutex (``WINDOWS_MUTEX_NAME``) olusturulur — Inno Setup ``AppMutex`` ile eslesir
(kurulum/kaldirma sihirbazi calisan ornegi tespit eder) ve taskbar kimligiyle
tutarli kalir.

``app.lock.json`` (``instance.py``) yalniz METADATA tasir (pid/port/url); bu
plan oncesi tek-instance icin kullaniliyordu ama atomik degildi. Artik garanti
buradadir; lock dosyasi metadata olarak kalir.
"""

from __future__ import annotations

import logging
import os
import importlib
from pathlib import Path
from typing import Any

from ..appmeta import WINDOWS_MUTEX_NAME

logger = logging.getLogger("mcpcore.single_instance")

_ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Tek-instance kilidi.

    ``acquire()`` kilidi almayi dener: basariliysa True (ilk/sahip surec),
    baska ornek tutuyorsa False (``already_running()`` True). ``release()``
    kilidi/mutex'i birakir; surec olunce OS de otomatik serbest birakir.
    Context manager olarak da kullanilabilir.
    """

    def __init__(self, name: str = WINDOWS_MUTEX_NAME,
                 lock_file: Path | None = None) -> None:
        self.name = name
        self._lock_file = lock_file
        self._fh: Any = None
        self._mutex: Any = None
        self._acquired = False
        self._already = False

    # -- yardimcilar ---------------------------------------------------------
    def _resolve_lock_file(self) -> Path:
        if self._lock_file is not None:
            return Path(self._lock_file)
        from .. import paths
        path = paths.runtime_state_dir() / "app.singleton.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _acquire_file_lock(self) -> bool:
        """Atomik, cok-platform exclusive dosya kilidi. True=alindi."""
        lock_path = self._resolve_lock_file()
        try:
            handle = open(lock_path, "a+b")
        except OSError as exc:
            # Kilit dosyasi acilamadi: tek-instance'i ZORLAMAKTANSA acil
            # gec (uygulamanin hic baslamamasindansa calismasi yegdir).
            logger.warning("Singleton kilit dosyasi acilamadi (%s); kilit "
                           "atlandi.", exc)
            return True
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl: Any = importlib.import_module("fcntl")
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError):
            handle.close()
            return False
        self._fh = handle
        return True

    def _acquire_windows_mutex(self) -> None:
        """Windows adli mutex (best-effort; tek-instance dosya kilidiyle
        garanti edilir, bu yalniz Inno AppMutex/taskbar tutarliligi icin)."""
        if os.name != "nt":
            return
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, self.name)
            last_err = kernel32.GetLastError()
            if not handle:
                return
            if last_err == _ERROR_ALREADY_EXISTS:
                # Mutex baska ornege ait; kendi tanitcimizi birak (sahip onu
                # tutuyor). Garanti zaten dosya kilidinde.
                kernel32.CloseHandle(handle)
                return
            self._mutex = handle
        except Exception:
            logger.debug("Windows mutex olusturulamadi", exc_info=True)

    # -- genel API -----------------------------------------------------------
    def acquire(self) -> bool:
        """Kilidi al. True=bu surec sahip; False=zaten calisan ornek var."""
        if self._acquired:
            return True
        if not self._acquire_file_lock():
            self._already = True
            return False
        self._acquire_windows_mutex()
        self._acquired = True
        return True

    def already_running(self) -> bool:
        """En son ``acquire()`` baska bir ornek tespit ettiyse True."""
        return self._already

    def release(self) -> None:
        """Kilidi ve (varsa) mutex'i birak. Idempotent."""
        if self._mutex is not None:
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._mutex)
            except Exception:
                logger.debug("Mutex kapatilamadi", exc_info=True)
            self._mutex = None
        if self._fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    try:
                        msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                self._fh.close()
            except Exception:
                logger.debug("Kilit dosyasi kapatilamadi", exc_info=True)
            self._fh = None
        self._acquired = False

    def __enter__(self) -> "SingleInstanceGuard":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
