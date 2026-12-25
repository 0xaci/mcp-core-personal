"""Application self-update check and installer download helpers.

Surec guvenli, durum makineli kendi-kendine guncelleme. Onemli tasarim
kararlari (1.8 -> 1.8.1 yukseltmesindeki "eski surum temiz kapanmiyor, hata
veriyor" sorununun kok cozumu):

* Installer DOGRUDAN Popen edilmez. Bunun yerine, KENDI PID'imizin olmesini
  bekleyip ANCAK ondan sonra installer'i baslatan AYRIK (detached) bir bekleyici
  surec dogurulur. Boylece kurulum dosya kopyalamaya basladiginda eski surum
  coktan kapanmis, EXE dosya kilidi ve adli mutex serbest birakilmistir; Inno
  Setup'in Restart Manager'i calisan uygulamayi ZORLA kapatmak zorunda kalmaz
  (yarissiz, hata uretmeyen kurulum).
* Guncelleme durumu kalici tutulur (phase): idle/checking/available/downloading/
  downloaded/installing/restarting/failed. Yeni surum acildiginda guncellemenin
  gercekten tamamlandigi dogrulanir (verify_post_update) ve gecici durum
  temizlenir; basarisiz/yarim kalan kurulum kurtarilabilir bicimde raporlanir.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from .. import paths
from ..appmeta import APP_VERSION
from ..i18n import t
from ..module import CoreModule, Health
from ..net import download, urlopen_robust
from ..update import downloader as _downloader
from ..update import helper as _helper
from ..update import verifier as _verifier
from ..update.state import (PHASE_AVAILABLE, PHASE_CHECKING,   # noqa: F401
                            PHASE_COMPLETED, PHASE_DOWNLOADED,
                            PHASE_DOWNLOADING, PHASE_FAILED,
                            PHASE_HELPER_STARTED, PHASE_IDLE,
                            PHASE_INSTALLING, PHASE_PREPARING,
                            PHASE_RESTARTING, PHASE_VERIFYING, STATE_NS,
                            clear_restart_marker, write_restart_marker)
from .state import StateModule

logger = logging.getLogger("mcpcore.app_update")

LATEST_URL = "https://mcpcorestudio.com/downloads/mcp-core-personal/latest.json"
CHECK_TIMEOUT = 20.0
DOWNLOAD_TIMEOUT = 600.0
MAX_METADATA_BYTES = 1024 * 1024
MAX_INSTALLER_BYTES = 512 * 1024 * 1024
#: Gecici ag/TLS hatalarinda guncelleme kontrolu/indirme tekrar denenir
#: (kurumsal proxy ya da anlik kesintide tek sefer basarisizligi "hata" olarak
#: gostermemek icin). Bozuk payload (ValueError) tekrar denenmez.
NETWORK_RETRIES = 2
REMIND_LATER_SECONDS = 24 * 60 * 60
#: Acilis kontrolu HER acilista calisir; yalniz bu kadar saniye icinde zaten
#: kontrol edilmisse atlanir (ayni guncelleme islemiyle saniyeler once yeniden
#: baslatildiysa cifte kontrolu onler). Gunluk atlamasi DEGILDIR.
LAUNCH_DEBOUNCE_SECONDS = 120.0
#: Bir kurulum baslatildiktan sonra bu kadar surede surum degismediyse kurulum
#: basarisiz/yarim kabul edilir ve kurtarilabilir hata olarak raporlanir.
INSTALL_STALE_SECONDS = 15 * 60

# Faz sabitleri mcpcore.update.state'ten import edilir (TEK tanim noktasi);
# asagidaki adlar geriye uyum icin bu modul ad-uzayinda da yasar.


def _version_parts(version: str) -> tuple[int, ...]:
    return _verifier.version_parts(version)


def _is_newer(candidate: str, current: str = APP_VERSION) -> bool:
    return _verifier.is_newer(candidate, current)


def _powershell_exe() -> str | None:
    return _helper.powershell_exe()


class AppUpdateModule(CoreModule):
    """Checks official app update metadata without blocking startup."""

    name = "app_update"
    requires = ("state",)

    def __init__(self) -> None:
        super().__init__()
        self._check_lock = asyncio.Lock()
        self._download_lock = asyncio.Lock()
        self._install_lock = asyncio.Lock()
        # Metadata ve indirilen dosya ayni snapshot'a ait kalmali. Check ve
        # download birbirini gecemez; launch dogrulamasi da bu kilit altinda
        # tekrar snapshot alir.
        self._lifecycle_lock = asyncio.Lock()

    async def start(self) -> None:
        # 1) Once: onceki acilista bir kurulum baslatildiysa, simdi gercekten
        #    tamamlandi mi dogrula ve gecici durumu temizle (crash recovery).
        self.verify_post_update()
        # 2) UI'yi BLOKLAMADAN, HER acilista arka planda guncelleme kontrolu
        #    (Task 5). Acilis kontrolu gunluk atlamaz; yalniz saniyeler once
        #    yapildiysa (ayni guncelleme islemiyle restart) atlar.
        self.spawn(self.check(reason="launch"), name="app-update-check")

    async def stop(self) -> None:
        return None

    async def health(self) -> Health:
        status = self.status()
        detail = status.get("last_error", "")
        return Health(
            ok=True, detail=detail, data={"checking": status["checking"]}
        )

    @property
    def _state(self) -> StateModule:
        return self.kernel.get_module("state", StateModule)

    def _get(self, key: str, default: Any = None) -> Any:
        return self._state.get(STATE_NS, key, default)

    def _set(self, key: str, value: Any) -> None:
        self._state.set(STATE_NS, key, value)

    def _set_phase(self, phase: str) -> None:
        """Guncelleme durum makinesi fazini kalici olarak yaz."""
        if self._get("phase") != phase:
            self._set("phase", phase)
            logger.info("App update phase -> %s", phase)

    def _resting_phase(self) -> str:
        """Aktif islem yokken dogru durdurma fazi: available ya da idle."""
        result = self._get("last_result", {}) or {}
        version = str(result.get("version") or "") if isinstance(
            result, dict) else ""
        return PHASE_AVAILABLE if (
            version and _is_newer(version, APP_VERSION)) else PHASE_IDLE

    def verify_post_update(self) -> dict[str, Any]:
        """Yeni surum acilinca onceki kurulumun gercekten tamamlandigini dogrula.

        "Installer baslatildi" TEK BASINA basari sayilmaz: bekleyici surecin
        yazdigi sonuc JSON'u (installer PID, cikis kodu, zaman damgalari,
        hata) okunur ve kesin neden raporlanir.

        ``installing_version`` bir onceki acilista yazildiysa:
        * Calisan surum hedefe (veya daha yenisine) ulastiysa -> BASARILI:
          verified_version + son sonuc ozeti kaydedilir, gecici durum
          temizlenir, faz=completed.
        * Surum eski VE sonuc dosyasi installer'in sifir-disi cikis kodu ya da
          hata kaydettiyse -> HEMEN BASARISIZ, kesin nedenle (stale suresi
          beklenmez).
        * Surum eski ve kurulum ``INSTALL_STALE_SECONDS``'i astiysa ->
          BASARISIZ (kurtarilabilir), sonuc ozeti hataya eklenir.
        * Aksi halde (yeni baslamis / installer suruyor) dokunma.
        """
        pending = str(self._get("installing_version", "") or "")
        if not pending:
            return self.status()
        self._set_phase(PHASE_VERIFYING)
        helper_result = self._read_helper_result()
        exit_code = helper_result.get("installer_exit_code")
        if exit_code is not None:
            self._set("installer_exit_code", exit_code)
        if _version_parts(APP_VERSION) >= _version_parts(pending):
            logger.info(
                "Guncelleme tamamlandi dogrulandi: %s -> %s (installer cikis "
                "kodu=%s)", pending, APP_VERSION, exit_code)
            self._set("verified_version", APP_VERSION)
            self._set("last_update_result", {
                "ok": True,
                "previous_version": self._get("previous_version", ""),
                "target_version": pending,
                "verified_version": APP_VERSION,
                "installer_exit_code": exit_code,
                "helper_result": helper_result,
            })
            self._clear_install_state()
            self._cleanup_downloaded_installer()
            self._set("last_error", "")
            self._set_phase(PHASE_COMPLETED)
            return self.status()
        failure_reason = self._helper_failure_reason(helper_result)
        started = float(self._get("install_started_at", 0) or 0)
        stale = started and (time.time() - started) > INSTALL_STALE_SECONDS
        if failure_reason or stale:
            reason = failure_reason or t(
                "app_update.result_missing",
                target=pending, current=APP_VERSION)
            logger.warning(
                "Guncelleme tamamlanmadi (hedef %s, calisan %s): %s",
                pending, APP_VERSION, reason)
            self._set("last_update_result", {
                "ok": False,
                "previous_version": self._get("previous_version", ""),
                "target_version": pending,
                "reason": reason,
                "installer_exit_code": exit_code,
                "helper_result": helper_result,
            })
            self._clear_install_state()
            self._set("last_error", t("app_update.verify_failed",
                                       version=pending, reason=reason))
            self._set_phase(PHASE_FAILED)
            return self.status()
        # Kurulum hala surebilir; faza dokunmadan onceki degerine dondur.
        self._set_phase(PHASE_INSTALLING)
        return self.status()

    def _read_helper_result(self) -> dict[str, Any]:
        """Bekleyici surecin yazdigi sonuc JSON'unu oku (yoksa/bozuksa {})."""
        return _verifier.read_helper_result(
            str(self._get("helper_result_path", "") or ""))

    @staticmethod
    def _helper_failure_reason(helper_result: dict[str, Any]) -> str:
        """Sonuc JSON'undan KESIN basarisizlik nedeni cikar (yoksa bos)."""
        return _verifier.helper_failure_reason(helper_result)

    def _clear_install_state(self) -> None:
        self._set("installing_version", "")
        self._set("install_started_at", 0)
        # Kapanis isareti kurulum niyetiyle birlikte yasar: niyet temizlenince
        # (basari/basarisizlik fark etmez) kabuk bir sonraki backend kapanisini
        # yine gercek crash olarak degerlendirmeli.
        clear_restart_marker()

    def _cleanup_downloaded_installer(self) -> None:
        path = str(self._get("download_path", "") or "")
        if path:
            try:
                candidate = Path(path).resolve()
                staging = paths.resolver().update_staging_root.resolve()
                safe_name = (
                    candidate.name.startswith("MCP-CORE-Personal-Setup-")
                    and candidate.suffix.lower() == ".exe"
                )
                if staging in candidate.parents and safe_name:
                    candidate.unlink(missing_ok=True)
                else:
                    logger.warning(
                        "Guvenli staging disindaki update dosyasi silinmedi: %s",
                        candidate)
            except (OSError, RuntimeError):
                logger.debug("Indirilen installer silinemedi: %s", path)
        self._set("download_path", "")
        self._set("downloaded_version", "")

    def status(self) -> dict[str, Any]:
        # SICAK YOL: UI /api/overview'i periyodik poll'lar. Anahtar basina
        # ayri SELECT (~18 sorgu) yerine namespace TEK sorguda okunur.
        s = self._state.items(STATE_NS)

        def g(key: str, default: Any = None) -> Any:
            value = s.get(key, default)
            return default if value is None else value

        result = g("last_result", {}) or {}
        if not isinstance(result, dict):
            result = {}
        latest_version = str(result.get("version") or "")
        download_path = str(g("download_path", "") or "")
        downloaded_version = str(g("downloaded_version", "") or "")
        downloaded = bool(
            latest_version
            and downloaded_version == latest_version
            and download_path
            and Path(download_path).is_file()
        )
        remind_until = float(g("remind_later_until", 0) or 0)
        update_available = bool(
            latest_version and _is_newer(latest_version, APP_VERSION)
        )
        installing = bool(g("installing_version", ""))
        phase = str(g("phase", "") or "")
        if self._check_lock.locked():
            phase = PHASE_CHECKING
        elif self._download_lock.locked():
            phase = PHASE_DOWNLOADING
        elif self._install_lock.locked() or installing:
            phase = phase or PHASE_INSTALLING
        elif not phase:
            phase = (PHASE_AVAILABLE if update_available else PHASE_IDLE)
        return {
            "current_version": APP_VERSION,
            "latest_url": LATEST_URL,
            "latest_version": latest_version,
            "update_available": update_available,
            "phase": phase,
            "checking": self._check_lock.locked(),
            "downloading": self._download_lock.locked(),
            "installing": installing,
            "downloaded": downloaded,
            "download_path": download_path if downloaded else "",
            "download_url_present": bool(result.get("download_url")),
            "release_notes_url": result.get("release_notes_url", ""),
            "release_notes": result.get("release_notes", ""),
            "published_at": result.get("published_at", ""),
            "last_checked_at": g("last_checked_at"),
            "last_seen_version": g("last_seen_version", ""),
            "last_error": g("last_error", ""),
            "remind_later_until": remind_until,
            "show_on_home": update_available and remind_until <= time.time(),
            # kalici guncelleme alanlari (UI + tani).
            "install_mode": str(g("install_mode", "")
                                or paths.resolver().install_mode),
            "previous_version": g("previous_version", ""),
            "verified_version": g("verified_version", ""),
            "installer_exit_code": g("installer_exit_code"),
            "helper_pid": g("helper_pid"),
            "helper_script_path": g("helper_script_path", ""),
            "helper_log_path": g("helper_log_path", ""),
            "helper_result_path": g("helper_result_path", ""),
            "last_update_result": g("last_update_result") or {},
        }

    async def check(
        self, *, force: bool = False, reason: str = "manual"
    ) -> dict[str, Any]:
        """Guncelleme metadata'sini kontrol et.

        reason="launch": HER acilista calisir; yalniz ``LAUNCH_DEBOUNCE_SECONDS``
        icinde zaten kontrol edildiyse atlar (ayni guncelleme islemiyle yapilan
        restart'taki cifte kontrolu onlemek icin). reason="manual"/force: her
        zaman calisir. Manuel ve otomatik kontrol ayni servisi (bu metodu)
        paylasir.
        """
        if self._check_lock.locked():
            return self.status()
        async with self._check_lock:
            async with self._lifecycle_lock:
                now = time.time()
                last_checked = self._get("last_checked_at")
                debounced = bool(
                    not force and reason == "launch" and last_checked
                    and (now - float(last_checked)) < LAUNCH_DEBOUNCE_SECONDS
                )
                if debounced:
                    logger.info(
                        "Acilis guncelleme kontrolu atlandi (%.0fs once yapildi)",
                        now - float(last_checked))
                else:
                    self._set_phase(PHASE_CHECKING)
                    try:
                        logger.info(
                            "Guncelleme kontrolu: endpoint=%s mevcut_surum=%s sebep=%s",
                            LATEST_URL, APP_VERSION, reason)
                        result = await asyncio.to_thread(
                            self._fetch_latest_with_retry)
                        if result.get("version") != self._get("downloaded_version"):
                            self._cleanup_downloaded_installer()
                            self._set("downloaded_version", "")
                        self._set("last_result", result)
                        self._set("last_checked_at", now)
                        self._set("last_seen_version", result.get("version", ""))
                        self._set("last_error", "")
                        available = _is_newer(result.get("version", ""))
                        logger.info(
                            "Guncelleme kontrolu sonucu: yeni_surum=%s guncelleme_var=%s",
                            result.get("version", ""), available)
                        self._set_phase(
                            PHASE_AVAILABLE if available else PHASE_IDLE)
                        await self.emit("app_update.checked", {
                            "version": result.get("version", ""),
                            "update_available": available,
                        })
                    except Exception as exc:
                        logger.warning(
                            "Guncelleme kontrolu basarisiz (endpoint=%s): %s",
                            LATEST_URL, exc)
                        self._set("last_checked_at", now)
                        self._set("last_error", str(exc))
                        # Kontrol hatasi onceki sonucu silmez; istemde net hata.
                        self._set_phase(self._resting_phase())
                        await self.emit(
                            "app_update.check_failed", {"error": str(exc)})
        # status() KILIT DISINDA cagrilir: checking=False dogru raporlanir
        # (eskiden debounce dali kilit icinde donup checking=True veriyordu).
        return self.status()

    def _fetch_latest_with_retry(self, retries: int = NETWORK_RETRIES
                                 ) -> dict[str, Any]:
        """_fetch_latest; GECICI ag hatasinda tekrar dener (bozuk payload haric).

        ValueError (latest.json sema hatasi) tekrar denemez — sorun sunucu
        tarafindadir, beklemek faydasiz. Ag/baglanti hatalari kisa backoff'la
        tekrarlanir; boylece anlik kesinti kullaniciya "hata" gibi gosterilmez."""
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                return self._fetch_latest()
            except ValueError:
                raise                       # bozuk/eksik payload -> tekrar yok
            except Exception as exc:        # ag/TLS/timeout -> tekrar dene
                last_exc = exc
                if attempt < retries:
                    logger.info("Guncelleme kontrolu yeniden deneniyor (%d/%d): %s",
                                attempt + 1, retries, exc)
                    time.sleep(min(2 ** attempt, 4))
        # -O/PyInstaller assert'leri striplerse 'raise None' (TypeError) olur;
        # acik guard ile dogru hata yukseltilir (retries<0 gibi imkansiz durum).
        if last_exc is None:
            raise RuntimeError(t("app_update.check_failed_early"))
        raise last_exc

    def _fetch_latest(self) -> dict[str, Any]:
        # Ag cagrisi burada kalir (retry politikasi + test yamalari bu modul
        # adlarini kullanir); payload dogrulama/alias cozumu saf katmandadir.
        with urlopen_robust(LATEST_URL, timeout=CHECK_TIMEOUT) as resp:
            raw = resp.read(MAX_METADATA_BYTES + 1)
        if len(raw) > MAX_METADATA_BYTES:
            raise ValueError("latest.json boyut sinirini asiyor")
        payload = json.loads(raw.decode("utf-8"))
        return _downloader.parse_latest_payload(payload)

    @staticmethod
    def _update_signer_reference() -> Path | None:
        """Resolve the signed shell whose signer is the update trust anchor."""
        from ..appmeta import WINDOWS_EXE_NAME

        install_dir = str(os.environ.get("MCPCORE_INSTALL_DIR") or "").strip()
        if install_dir:
            shell = Path(install_dir) / WINDOWS_EXE_NAME
            if shell.is_file():
                return shell
        if getattr(sys, "frozen", False):
            executable = Path(sys.executable)
            if executable.is_file():
                return executable
        return None

    def _installer_has_expected_signer(self, installer: Path) -> bool:
        reference = self._update_signer_reference()
        return bool(
            reference
            and _verifier.has_matching_authenticode_signer(installer, reference)
        )

    async def download_update(self) -> dict[str, Any]:
        if self._download_lock.locked():
            return self.status()
        async with self._download_lock:
            async with self._lifecycle_lock:
                self._set_phase(PHASE_DOWNLOADING)
                try:
                    result = self._get("last_result", {}) or {}
                    if not isinstance(result, dict):
                        result = {}
                    latest_version = str(result.get("version") or "")
                    download_url = str(result.get("download_url") or "")
                    if (
                        not _downloader.is_valid_release_version(latest_version)
                        or not _is_newer(latest_version, APP_VERSION)
                    ):
                        raise RuntimeError(t("app_update.no_new_version"))
                    if not download_url:
                        raise RuntimeError(t("app_update.no_installer_url"))
                    # Indirme, kurulum moduna gore cozulen kontrollu staging
                    # dizinine yapilir (machine/user/dev).
                    staging = paths.resolver().update_staging_root
                    target = staging / (
                        f"MCP-CORE-Personal-Setup-{latest_version}.exe")
                    self._set("install_mode", paths.resolver().install_mode)
                    await asyncio.to_thread(
                        self._download_with_retry, download_url, target)
                    expected = str(
                        result.get("sha256") or "").strip().lower()
                    if not re.fullmatch(r"[0-9a-f]{64}", expected):
                        target.unlink(missing_ok=True)
                        raise RuntimeError(t("app_update.sha256_required"))
                    actual = await asyncio.to_thread(self._sha256, target)
                    if actual != expected:
                        target.unlink(missing_ok=True)
                        raise RuntimeError(t("app_update.sha256_mismatch"))
                    trusted = await asyncio.to_thread(
                        self._installer_has_expected_signer, target)
                    if not trusted:
                        target.unlink(missing_ok=True)
                        raise RuntimeError(t("app_update.signature_invalid"))
                    self._set("download_path", str(target))
                    self._set("downloaded_version", latest_version)
                    self._set("last_error", "")
                    self._set_phase(PHASE_DOWNLOADED)
                    await self.emit("app_update.downloaded", {
                        "version": latest_version,
                        "path": str(target),
                    })
                except Exception as exc:
                    self._set("last_error", str(exc))
                    self._set_phase(PHASE_FAILED)
                    await self.emit(
                        "app_update.download_failed", {"error": str(exc)})
                    raise
        return self.status()

    def _download_with_retry(self, url: str, target: Path,
                             retries: int = NETWORK_RETRIES) -> None:
        """Installer'i indir; GECICI ag hatasinda tekrar dener. net.download
        atomiktir (yarim dosya birakmaz), bu yuzden tekrar guvenlidir."""
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                download(
                    url,
                    target,
                    timeout=DOWNLOAD_TIMEOUT,
                    max_bytes=MAX_INSTALLER_BYTES,
                )
                return
            except Exception as exc:
                last_exc = exc
                if attempt < retries:
                    logger.info("Installer indirme yeniden deneniyor (%d/%d): %s",
                                attempt + 1, retries, exc)
                    time.sleep(min(2 ** attempt, 4))
        # -O/PyInstaller assert'leri striplerse 'raise None' (TypeError) olur;
        # acik guard ile dogru hata yukseltilir.
        if last_exc is None:
            raise RuntimeError(t("app_update.download_failed_early"))
        raise last_exc

    @staticmethod
    def _sha256(path: Path) -> str:
        return _downloader.sha256_file(path)

    async def launch_installer(self) -> dict[str, Any]:
        """Indirilen installer'i baslat ve eski surumu temiz kapanmaya hazirla.

        Ayni anda yalnizca BIR kurulum islemi calisabilir (install lock). Tekil
        instance guard zaten tek surec garantisi verir; install_lock surec ici
        cifte tetiklemeyi engeller. Installer DOGRUDAN degil, PID'imizin olmesini
        bekleyen AYRIK bir bekleyici uzerinden baslatilir (bkz. modul docstring);
        cagiran ardindan hizli/temiz update-shutdown yapar.
        """
        if self._install_lock.locked():
            return {"ok": False, "error": t("app_update.install_in_progress"),
                    "update": self.status()}
        async with self._install_lock:
            lifecycle_acquired = False
            try:
                self._set_phase(PHASE_PREPARING)
                status = self.status()
                if not status["downloaded"]:
                    status = await self.download_update()
                await self._lifecycle_lock.acquire()
                lifecycle_acquired = True
                # A check may have completed between download and this lock.
                # Refresh the snapshot and refuse stale metadata/file pairs.
                status = self.status()
                if not status["downloaded"]:
                    raise RuntimeError(
                        "Guncelleme metadata'si degisti; indirip yeniden deneyin.")
                installer = Path(status.get("download_path") or "")
                if not installer.is_file():
                    raise RuntimeError(t("app_update.installer_missing"))
                # Download ile tiklama arasinda dosya degistirilmis olabilir.
                # Hem metadata SHA'sini hem de kurulu urunun signer'ini yeniden
                # dogrula; ayni sertifikayla imzali baska bir urun bile SHA
                # kontrolunu gecemez.
                result = self._get("last_result", {}) or {}
                expected = str(
                    result.get("sha256") if isinstance(result, dict) else ""
                ).strip().lower()
                actual = await asyncio.to_thread(self._sha256, installer)
                if not re.fullmatch(r"[0-9a-f]{64}", expected) or actual != expected:
                    self._cleanup_downloaded_installer()
                    self._set("downloaded_version", "")
                    raise RuntimeError(t("app_update.sha256_mismatch"))
                trusted = await asyncio.to_thread(
                    self._installer_has_expected_signer, installer)
                if not trusted:
                    self._cleanup_downloaded_installer()
                    self._set("downloaded_version", "")
                    raise RuntimeError(t("app_update.signature_invalid"))
                # Crash-recovery dogrulamasi (verify_post_update) bu surume
                # bakar; latest bos kalirsa indirilen surume duser (yoksa
                # tamamlanma hic dogrulanamazdi).
                version = str(status.get("latest_version")
                              or self._get("downloaded_version") or "")
                # Crash-recovery icin kurulum niyetini KALICI yaz (yeni surum
                # acilinca verify_post_update bunu okuyup dogrular/temizler).
                self._set("installing_version", version)
                self._set("install_started_at", time.time())
                self._set("previous_version", APP_VERSION)
                self._set("verified_version", "")
                self._set("installer_exit_code", None)
                self._set("install_mode", paths.resolver().install_mode)
                self._set_phase(PHASE_INSTALLING)
                reference = self._update_signer_reference()
                signer_thumbprint = (
                    await asyncio.to_thread(
                        _verifier.authenticode_signer_thumbprint, reference)
                    if reference is not None else None)
                if not signer_thumbprint:
                    raise RuntimeError(t("app_update.signature_invalid"))
                helper_pid = await asyncio.to_thread(
                    self._spawn_detached_installer, installer, version,
                    expected, signer_thumbprint)
                if not isinstance(helper_pid, int) or helper_pid <= 0:
                    raise RuntimeError(
                        "Guncelleme bekleyicisi gecerli bir PID dondurmedi.")
                self._set("helper_pid", helper_pid)
                self._set_phase(PHASE_HELPER_STARTED)
                self._set("last_error", "")
                logger.info(
                    "Installer ayrik bekleyici ile baslatildi: surum=%s yol=%s "
                    "(PID %s kapaninca kurulum baslayacak)",
                    version, installer, os.getpid())
                await self.emit("app_update.installer_launched", {
                    "version": version,
                    "path": str(installer),
                })
                return {"ok": True, "installer": str(installer)}
            except Exception as exc:
                self._clear_install_state()
                self._set("last_error", str(exc))
                self._set_phase(PHASE_FAILED)
                await self.emit("app_update.install_failed", {"error": str(exc)})
                raise
            finally:
                if lifecycle_acquired:
                    self._lifecycle_lock.release()

    def _helper_paths(self, version: str) -> dict[str, Path]:
        """Bekleyici betik/log/sonuc yollari — merkezi cozumleyiciden."""
        r = paths.resolver()
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", str(version)) or "unknown"
        return {
            "script": r.updates_root / "helper" / f"update-helper-{safe}.ps1",
            "log": r.update_logs_root / f"update-helper-{safe}.log",
            "result": r.updates_root / f"update-result-{safe}.json",
        }

    @staticmethod
    def _build_helper_script(pid: int, installer: Path, result_path: Path,
                             log_path: Path,
                             installer_args: list[str] | None = None,
                             restart_exe: Path | str | None = None,
                             expected_sha256: str = "",
                             signer_thumbprint: str = "") -> str:
        """Bekleyici betigi (mcpcore.update.helper'a delege)."""
        return _helper.build_helper_script(
            pid, installer, result_path, log_path,
            installer_args=installer_args, restart_exe=restart_exe,
            expected_sha256=expected_sha256,
            signer_thumbprint=signer_thumbprint)

    def _spawn_detached_installer(self, installer: Path,
                                  version: str = "",
                                  expected_sha256: str = "",
                                  signer_thumbprint: str = "") -> int | None:
        """KENDI PID'imizin olmesini bekleyip installer'i baslatan ayrik surec.

        Windows'ta: gizli bir PowerShell BETIGI (dosyaya yazilir; yolu ve sonuc
        JSON yolu kalici durumda tutulur), bu surec PID'inin yok olmasini
        bekler (EXE dosya kilidi + adli mutex serbest kalir), kisa bir ek
        bekleme yapar, installer'i baslatir ve SONUCU (installer PID, cikis
        kodu, zamanlar, hata) JSON olarak yazar. Boylece Inno Setup, calisan
        uygulamayi Restart Manager ile ZORLA kapatmak zorunda kalmaz ve bir
        sonraki acilis "installer gercekten tamamlandi mi?" sorusunu KESIN
        yanitlayabilir ('installer launched' != basari). Surec
        DETACHED + yeni process grubu olarak dogar; os._exit ile kapanmamizdan
        etkilenmez. Donen deger: bekleyici PID'i (POSIX'te installer PID'i)."""
        pid = os.getpid()
        if os.name == "nt":
            if (not re.fullmatch(r"[0-9A-Fa-f]{64}", expected_sha256 or "")
                    or not re.fullmatch(
                        r"[0-9A-Fa-f]{40}", signer_thumbprint or "")):
                raise RuntimeError(
                    "Guncelleme helper'i SHA-256 ve signer pini olmadan baslatilamaz.")
            helper = self._helper_paths(version or "unknown")
            for key in ("script", "log", "result"):
                helper[key].parent.mkdir(parents=True, exist_ok=True)
            helper["result"].unlink(missing_ok=True)
            # Uzak metadata komut satiri anahtari enjekte edemez. Guncelleme
            # her zaman urunun sabit, veri-koruyan sessiz parametrelerini kullanir.
            installer_args = [
                "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
            ]
            # Sessiz kurulumda Inno'nun postinstall Run'i (skipifsilent)
            # uygulamayi ACMAZ; bekleyici, installer 0 ile bittiginde ve
            # uygulama calismiyorsa app_root'taki EXE'yi yeniden baslatir.
            from ..appmeta import WINDOWS_EXE_NAME
            restart_exe: Path | None = None
            candidate = paths.resolver().app_root / WINDOWS_EXE_NAME
            if candidate.is_file():
                restart_exe = candidate
            script = self._build_helper_script(
                pid, installer, helper["result"], helper["log"],
                installer_args=installer_args, restart_exe=restart_exe,
                expected_sha256=expected_sha256,
                signer_thumbprint=signer_thumbprint)
            helper["script"].write_text(script, encoding="utf-8-sig")
            self._set("helper_script_path", str(helper["script"]))
            self._set("helper_log_path", str(helper["log"]))
            self._set("helper_result_path", str(helper["result"]))
            # Bekleyici dogmadan HEMEN once kapanis isaretini yaz: .NET kabugu
            # backend'in kapandigini gorunce bunu okur ve hata ekrani yerine
            # SESSIZCE tam kapanir (mutex + EXE kilidi installer'a birakilir).
            write_restart_marker(version)
            return _helper.spawn_helper_script(helper["script"])
        write_restart_marker(version)
        return _helper.spawn_installer_posix(installer)

    def mark_restarting(self) -> None:
        """Update-shutdown basliyor: faz=restarting (UI/loglar icin)."""
        if self._get("installing_version"):
            self._set_phase(PHASE_RESTARTING)

    def remind_later(self, seconds: int = REMIND_LATER_SECONDS) -> dict[str, Any]:
        seconds = max(60, int(seconds or REMIND_LATER_SECONDS))
        self._set("remind_later_until", time.time() + seconds)
        return self.status()
