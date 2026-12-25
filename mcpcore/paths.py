"""Tek ana dizin yonetimi.

Uygulama ana dizini: ~/.mcp-core-personal (gelistirme/test: MCPCORE_HOME env).
MCP kurulum koku: varsayilan <home>/mcps; Ayarlar'dan degistirilebilir.

Kapsama ilkesi: bir MCP'ye ait her dosya kendi mcps/<id>/ klasorunde durur.
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from typing import Final

SUBDIRS: Final[tuple[str, ...]] = (
    "core",
    "runtime",
    "gateway",
    "runtimes/node",
    "runtimes/python",
    "runtimes/uv",
    "runtimes/binaries",
    "mcps",
    "configs/ai-clients",
    "configs/gateway",
    "logs",
    "cache",
    "downloads",
    "history",
)

REDIRECT_FILE: Final = "home-redirect.txt"
MCP_ID_RE: Final = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,59})$")
_DATA_MARKERS: Final[tuple[tuple[str, ...], ...]] = (
    ("history", "core.db"),
    (REDIRECT_FILE,),
    ("runtime", "app.lock.json"),
)
_DATA_SUBDIRS: Final = ("mcps", "runtimes", "configs", "logs", "downloads")
_MCP_SUBDIRS: Final = ("package", "config", "logs", "state")

_mcps_root_override: Path | None = None
_home_override: Path | None = None
_frozen_home: Path | None = None


def default_home() -> Path:
    """Sabit varsayilan ana dizin; yonlendirme isareti burada aranir."""
    return Path.home() / ".mcp-core-personal"


def install_dir_data_home() -> Path | None:
    """Eski kurulum dizini veri koku: `{app}\\data`.

    Yeni kurulumlar hesap-ozel LOCALAPPDATA kullanir. Launcher'in bildirdigi
    bu yol, yalniz gercek veri iceren eski `{app}\\data` kurulumlarini veri
    kaybi olmadan surdurmek icin adaydir.

    ONEMLI: Frozen backend, .NET tek-exe icinden %LOCALAPPDATA%\\MCPCorePersonal
    \\bin altina cikarilip ORADAN calisir; bu yuzden sys.executable kurulum
    dizinini GOSTERMEZ. Kurulum dizinini yalniz launcher bilir ve env ile
    bildirir. Env yoksa (dev / dogrudan python) None doner."""
    raw = (os.environ.get("MCPCORE_INSTALL_DIR") or "").strip().strip('"')
    if not raw:
        return None
    try:
        return Path(raw).expanduser() / "data"
    except (OSError, ValueError):
        return None


def installed_data_home() -> Path:
    """Hesap-ozel frozen kurulum veri dizini (Windows).

    Yeni kurulumlarda ilk tercihtir. Windows disi/degisken yoksa legacy
    varsayilana duser.
    """
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "MCP-CORE Personal"
    return default_home()


def home() -> Path:
    """Aktif ana dizini cozumle."""
    env_home = os.environ.get("MCPCORE_HOME")
    if env_home:
        return Path(env_home).expanduser()

    if _home_override is not None:
        return _home_override

    redirected = _redirected_home()
    if redirected is not None:
        return redirected

    if getattr(sys, "frozen", False):
        return _frozen_home_dir()

    return default_home()


def machine_data_home() -> Path:
    """runtime/ + runtimes/ icin veri koku — GERCEK kurulumda %LOCALAPPDATA%.

    Buyuk yonetilen runtime'lar (node/python/uv/binaries) ve uygulama runtime
    durumu (lock) buraya yazilir. ESKIDEN %PROGRAMDATA% kullaniliyordu; ancak
    bazi makinelerde ProgramData altindaki yol uv tarafindan 'untrusted mount
    point (os error 448)' sinifi hatalarla reddediliyor ve yonetici olmayan
    yazma izinleri kirilgan. Artik HER kurulum modunda runtime koku
    %LOCALAPPDATA%\\MCP-CORE Personal'dir (kullanici-yazilabilir, reparse'siz,
    448 sinifina girmeyen yerel yol). Eski ProgramData icerigi
    ``migrate_legacy_machine_root()`` ile tek seferlik tasinir.

    ONEMLI (test/dev izolasyonu): MCPCORE_HOME set ise TUM veri o kokte
    toplanir. Split yalniz gercek kurulumda (frozen ya da launcher
    MCPCORE_INSTALL_DIR bildirmis) ve Windows'ta olur.
    """
    env_home = os.environ.get("MCPCORE_HOME")
    if env_home:
        return Path(env_home).expanduser()

    is_installed = (getattr(sys, "frozen", False)
                    or bool(os.environ.get("MCPCORE_INSTALL_DIR"))
                    or detect_install_mode() in (MODE_MACHINE, MODE_USER))
    if is_installed and os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "MCP-CORE Personal"
    return home()


def legacy_programdata_home() -> Path | None:
    """Eski surumlerin runtime kokunu tuttugu %PROGRAMDATA% konumu (tasima
    ve kaldirma temizligi icin; YENI yazma buraya YAPILMAZ)."""
    return _programdata_base()


def migrate_legacy_machine_root() -> None:
    """Eski %PROGRAMDATA% runtime/runtimes icerigini %LOCALAPPDATA%'ya tasi.

    Tek seferlik, best-effort: hedefte ayni alt klasor zaten varsa ya da
    tasima basarisiz olursa (kilitli dosya vb.) SESSIZCE vazgecilir — runtime
    orkestratoru eksigi gerektiginde yeniden indirir. Ayni volume'de (C:)
    tasima hizli bir rename'dir; yuzlerce MB runtime yeniden inmez."""
    if os.name != "nt" or os.environ.get("MCPCORE_HOME"):
        return
    legacy = legacy_programdata_home()
    target = machine_data_home()
    if legacy is None or not legacy.is_dir() or legacy == target:
        return
    import shutil
    for sub in ("runtimes", "runtime"):
        src = legacy / sub
        dst = target / sub
        if not src.is_dir() or dst.exists():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        except OSError:
            continue                # eksik kalan yeniden indirilir


def runtimes_root() -> Path:
    """Yonetilen dil runtime'lari koku (node/python/uv/binaries)."""
    return machine_data_home() / "runtimes"


def runtime_state_dir() -> Path:
    """Uygulama runtime durumu (lock dosyalari) dizini."""
    return machine_data_home() / "runtime"


def _redirected_home() -> Path | None:
    redirect = default_home() / REDIRECT_FILE
    try:
        raw_target = redirect.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None

    if not raw_target:
        return None

    target = Path(raw_target).expanduser()
    return target if target.exists() else None


def _frozen_home_dir() -> Path:
    """Frozen EXE icin yazilabilir ana dizini bir kez sec ve onbellege al.

    Yeni varsayilan: %LOCALAPPDATA%\\MCP-CORE Personal (Program Files\\data
    DEGIL — orasi binary/install alanidir, runtime/MCP/DB yazilabilir kullanici
    verisi degil). Geriye uyumluluk: zaten VERI iceren bir konum varsa (eski
    <exe>\\data veya legacy ~/.mcp-core-personal) o korunur ki kullanicinin
    kurulu MCP'leri yeni bos dizine "kaybolmus" gibi gorunmesin.
    """
    global _frozen_home
    if _frozen_home is not None:
        return _frozen_home

    install_data = install_dir_data_home()   # {app}\data (launcher bildirir)
    exe_data = Path(sys.executable).resolve().parent / "data"
    local_data = installed_data_home()       # %LOCALAPPDATA%\MCP-CORE Personal
    legacy = default_home()

    # 1) Mevcut kurulumlarla geriye uyumluluk: ICINDE veri olan ilk konumu koru
    #    (yukseltmede kullanicinin MCP'leri "kaybolmasin"). Kurulum dizini once
    #    denenir; ardindan eski konumlar.
    for candidate in (install_data, exe_data, local_data, legacy):
        if candidate is not None and _home_has_data(candidate):
            _frozen_home = candidate
            _persist_home_redirect(candidate)
            return _frozen_home

    # 2) Taze kurulumda hesap-ozel LOCALAPPDATA ilk tercihtir. Diger adaylar
    # yalniz yazilabilirlik ve eski kurulum geriye uyum fallback'leridir.
    for candidate in (local_data, install_data, exe_data):
        if candidate is not None and _ensure_writable_dir(candidate):
            _frozen_home = candidate
            _persist_home_redirect(candidate)
            return _frozen_home
    _frozen_home = legacy
    return _frozen_home


def _persist_home_redirect(resolved: Path) -> None:
    """Bu otomatik secimi (LOCALAPPDATA veya <exe>\\data) legacy redirect
    dosyasina yaz ki mcpcore'u import ETMEYEN harici araclar (or.
    tools/mcp_extender.py / Boost Center EXE, farkli bir klasorden calisir)
    ayni veri kokunu basit bir dosya kontroluyle bulabilsin. Aksi halde her
    aracin bu sessiz secim mantigini AYRI AYRI tahmin etmesi gerekir ve bu
    ikisi kolayca birbirinden sapar (bkz. Boost Center 'kurulu MCP bulunamadi'
    regresyonu)."""
    legacy = default_home()
    try:
        if resolved.resolve() == legacy.resolve():
            return
        legacy.mkdir(parents=True, exist_ok=True)
        marker = legacy / REDIRECT_FILE
        current = None
        if marker.exists():
            try:
                current = marker.read_text(encoding="utf-8-sig").strip()
            except OSError:
                current = None
        if current != str(resolved):
            marker.write_text(str(resolved), encoding="utf-8")
    except OSError:
        pass


def _ensure_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".mcpcore-write-test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False
    return True


def _home_has_data(root: Path) -> bool:
    """Dizin gercek MCP-CORE verisi iceriyor mu?"""
    try:
        if not root.is_dir():
            return False

        if any(root.joinpath(*parts).exists() for parts in _DATA_MARKERS):
            return True

        for subdir in _DATA_SUBDIRS:
            path = root / subdir
            if path.exists() and any(child.is_file()
                                     for child in path.rglob("*")):
                return True
    except OSError:
        return False
    return False


def set_home(path: str | Path | None) -> Path:
    """Ana dizini calisma zamaninda degistir ve yonlendirme isaretini yaz."""
    global _home_override

    target = Path(path).expanduser().resolve() if path else None
    redirect = default_home() / REDIRECT_FILE
    default = default_home().resolve()

    if target is None or target == default:
        _home_override = None
        redirect.unlink(missing_ok=True)
    else:
        _home_override = target
        default_home().mkdir(parents=True, exist_ok=True)
        redirect.write_text(str(target), encoding="utf-8")

    return home()


def mcps_root() -> Path:
    """MCP kurulumlarinin koku."""
    return _mcps_root_override or (home() / "mcps")


def set_mcps_root(path: str | Path | None) -> Path:
    """MCP kurulum kokunu degistir; None varsayilana dondurur."""
    global _mcps_root_override
    _mcps_root_override = Path(path).expanduser().resolve() if path else None
    root = mcps_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def ensure_layout() -> Path:
    """Beklenen dizin yapisini olustur.

    runtime/ ve runtimes/* runtime kokunde (machine_data_home —
    %LOCALAPPDATA%); geri kalan alt dizinler ana home altinda. Split olmayan
    durumda (dev/test, MCPCORE_HOME) ikisi ayni koke duser ve davranis
    eskisiyle aynidir. Eski %PROGRAMDATA% runtime icerigi varsa once tek
    seferlik tasinir (yeniden indirme yok).
    """
    migrate_legacy_machine_root()
    root = home()
    machine = machine_data_home()
    for subdir in SUBDIRS:
        base = machine if subdir == "runtime" or subdir.startswith("runtimes") \
            else root
        (base / subdir).mkdir(parents=True, exist_ok=True)
    mcps_root().mkdir(parents=True, exist_ok=True)
    return root


def mcp_dir(mcp_id: str) -> Path:
    """Bir MCP'nin kurulum dizinini olustur ve dondur."""
    base = mcps_root() / validate_mcp_id(mcp_id)
    for subdir in _MCP_SUBDIRS:
        (base / subdir).mkdir(parents=True, exist_ok=True)
    return base


def validate_mcp_id(mcp_id: str) -> str:
    """MCP kimligini tek bir guvenli yol segmenti olarak dogrula."""
    value = str(mcp_id)
    if not MCP_ID_RE.fullmatch(value):
        raise ValueError(f"Gecersiz MCP kimligi: {value!r}")
    return value


# ==========================================================================
# Kurulum modu farkindalikli MERKEZI yol cozumleyici.
#
# Tek dogruluk kaynagi: hicbir modul Program Files / ProgramData /
# LocalAppData / uv / python / node / venv / paket-runtime / update /
# download yolunu ELLE kurmamalidir; hepsi buradan okunur.
#
# Kurulum modlari:
#   machine  — app: Program Files\MCP-CORE Personal, veri: {app}\data,
#              runtime+update: %PROGRAMDATA%\MCP-CORE Personal
#   user     — HER SEY %LOCALAPPDATA%\MCP-CORE Personal altinda
#              (App/, data/, runtimes/, updates/, logs/). Program Files,
#              ProgramData, Windows, ag ve OneDrive yollari KULLANILMAZ.
#   dev      — MCPCORE_HOME set: tum veri o tek kokte (test izolasyonu).
#
# Mod secimi kalicidir: installer MCPCORE_INSTALL_MODE ortam degiskenini
# (launcher uzerinden) bildirir; yoksa MCPCORE_INSTALL_DIR konumundan
# turetilir; o da yoksa mevcut davranis (frozen/legacy) korunur.
# ==========================================================================

MODE_MACHINE: Final = "machine"
MODE_USER: Final = "user"
MODE_DEV: Final = "dev"

#: Installer'in kurulum dizinine ({app}) yazdigi KALICI mod isareti dosyasi.
#: Icerik tek satir: "machine" ya da "user". Launcher bunu MCPCORE_INSTALL_MODE
#: olarak da bildirir; env yoksa backend dosyayi dogrudan okur.
INSTALL_MODE_FILE: Final = "install-mode.txt"

_resolver_singleton: "PathResolver | None" = None


def _localappdata_base() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "MCP-CORE Personal"
    return default_home()


def _programdata_base() -> Path | None:
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        return Path(program_data) / "MCP-CORE Personal"
    return None


def _persisted_install_mode() -> str | None:
    """Installer'in {app} yanina yazdigi kalici mod isaretini oku.

    Kurulum dizini yalniz launcher'in bildirdigi MCPCORE_INSTALL_DIR ile
    bilinir (frozen backend LocalAppData\\bin'den calisir). Dosya yoksa ya da
    icerik gecersizse None doner (cagiran sezgisel turetime duser)."""
    install_dir = (os.environ.get("MCPCORE_INSTALL_DIR") or "").strip().strip('"')
    if not install_dir:
        return None
    try:
        raw = (Path(install_dir) / INSTALL_MODE_FILE).read_text(
            encoding="utf-8-sig").strip().lower()
    except OSError:
        return None
    return raw if raw in (MODE_MACHINE, MODE_USER) else None


def detect_install_mode() -> str:
    """Aktif kurulum modunu coz (kalici secim > turetim > dev).

    Oncelik:
      1. MCPCORE_HOME            -> dev (test/gelistirme; tek kok)
      2. MCPCORE_INSTALL_MODE    -> launcher'in env ile bildirdigi KALICI mod
      3. {app}\\install-mode.txt -> installer'in diske yazdigi KALICI mod
      4. MCPCORE_INSTALL_DIR     -> konumdan turet (yalniz FALLBACK:
                                    LocalAppData -> user, aksi halde machine)
      5. frozen degil            -> dev
      6. frozen + konum bilinmiyor -> machine (mevcut davranisla uyumlu:
         runtime'lar PROGRAMDATA'ya, veri cozulen home'a gider)
    """
    if os.environ.get("MCPCORE_HOME"):
        return MODE_DEV
    explicit = (os.environ.get("MCPCORE_INSTALL_MODE") or "").strip().lower()
    if explicit in (MODE_MACHINE, MODE_USER):
        return explicit
    persisted = _persisted_install_mode()
    if persisted is not None:
        return persisted
    install_dir = (os.environ.get("MCPCORE_INSTALL_DIR") or "").strip().strip('"')
    if install_dir:
        local = os.environ.get("LOCALAPPDATA") or ""
        if local:
            # Yalniz GERCEK kullanici-kurulum konumlari user modu tetikler:
            # <LocalAppData>\MCP-CORE Personal\... (yeni) ve
            # <LocalAppData>\Programs\... (Inno per-user varsayilani).
            # Tum LOCALAPPDATA'yi saymak yanlis pozitif uretir (or. %TEMP%
            # altindaki test/gecici yollar LOCALAPPDATA\Temp icindedir).
            user_bases = (Path(local) / "MCP-CORE Personal",
                          Path(local) / "Programs")
            try:
                resolved = Path(install_dir).resolve()
                for base in user_bases:
                    if resolved.is_relative_to(base.resolve()):
                        return MODE_USER
            except (OSError, ValueError):
                pass
        return MODE_MACHINE
    if not getattr(sys, "frozen", False):
        return MODE_DEV
    return MODE_MACHINE


class PathResolver:
    """Kurulum moduna gore TUM uygulama yollarini cozen tek nokta.

    Ozellikler tembel hesaplanir; mod degismedigi surece kararlidir.
    ``paths.resolver()`` modul-seviyesi singleton'i dondurur; testler
    ``PathResolver(mode=...)`` ile izole ornek kurabilir.
    """

    def __init__(self, mode: str | None = None) -> None:
        self.install_mode: str = mode or detect_install_mode()

    # -- kok dizinler ------------------------------------------------------
    @property
    def app_root(self) -> Path:
        """Uygulama binary koku ({app}). user modda <base>\\App."""
        install_dir = (os.environ.get("MCPCORE_INSTALL_DIR")
                       or "").strip().strip('"')
        if install_dir:
            return Path(install_dir).expanduser()
        if self.install_mode == MODE_USER:
            return _localappdata_base() / "App"
        if self.install_mode == MODE_MACHINE:
            pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
            return Path(pf) / "MCP-CORE Personal"
        return Path(sys.executable).resolve().parent

    @property
    def data_root(self) -> Path:
        """Uygulama verisi koku (mcps/configs/history/cache).

        Tum kurulum kapsamlarinda merkezi ``home()`` secimi kullanilir: taze
        kurulum hesap-ozel LOCALAPPDATA'ya, yukseltme ise gercek veri iceren
        legacy konuma gider.
        """
        return home()

    @property
    def machine_root(self) -> Path:
        """Runtime/update koku. HER kurulum modunda %LOCALAPPDATA% tabanidir
        (ProgramData KULLANILMAZ — 'untrusted mount point / os error 448'
        sinifi uv hatalarinin ve yonetici-izin kirilganliginin kok cozumu);
        dev modda tek kok (MCPCORE_HOME)."""
        if self.install_mode in (MODE_MACHINE, MODE_USER):
            return _localappdata_base()
        return home()

    @property
    def runtime_root(self) -> Path:
        return self.machine_root / "runtimes"

    # -- uv yerlesimi ------------------------------------------------------
    @property
    def uv_root(self) -> Path:
        return self.runtime_root / "uv"

    @property
    def uv_executable_dir(self) -> Path:
        """uv.exe'nin kendisinin durdugu dizin (yonetilen kurulum)."""
        return self.uv_root

    @property
    def uv_data_dir(self) -> Path:
        return self.uv_root / "data"

    @property
    def uv_python_install_dir(self) -> Path:
        return self.python_runtime_root

    @property
    def uv_cache_dir(self) -> Path:
        return self.uv_root / "cache"

    @property
    def uv_tool_dir(self) -> Path:
        return self.uv_root / "tools"

    @property
    def uv_bin_dir(self) -> Path:
        return self.uv_root / "bin"

    def uv_version_dir(self, version: str) -> Path:
        return self.uv_root / "versions" / _safe_version_segment(version)

    # -- dil runtime'lari --------------------------------------------------
    @property
    def python_runtime_root(self) -> Path:
        return self.runtime_root / "python"

    def python_version_dir(self, version: str) -> Path:
        return self.python_runtime_root / _safe_version_segment(version)

    @property
    def node_runtime_root(self) -> Path:
        return self.runtime_root / "node"

    def node_version_dir(self, version: str) -> Path:
        return self.node_runtime_root / _safe_version_segment(version)

    # -- venv / paket runtime ---------------------------------------------
    @property
    def venv_root(self) -> Path:
        return self.runtime_root / "venvs"

    def venv_dir(self, package_id: str, runtime_hash: str) -> Path:
        pid = validate_mcp_id(package_id)
        h = re.sub(r"[^a-f0-9]", "", str(runtime_hash).lower())[:16] or "0"
        return self.venv_root / f"{pid}-{h}"

    @property
    def binary_runtime_dir(self) -> Path:
        return self.runtime_root / "binaries"

    @property
    def package_runtime_root(self) -> Path:
        return self.runtime_root / "packages"

    def package_runtime_dir(self, package_id: str) -> Path:
        return self.package_runtime_root / validate_mcp_id(package_id)

    def runtime_staging_dir(self, component: str) -> Path:
        """Yonetilen runtime bileseni icin staging."""
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", str(component))[:40] or "c"
        return self.runtime_root / ".staging" / f"{safe}-{int(time.time())}"

    # -- MCP kurulumlari ---------------------------------------------------
    @property
    def mcp_install_root(self) -> Path:
        return mcps_root()

    def mcp_install_dir(self, package_id: str) -> Path:
        return self.mcp_install_root / validate_mcp_id(package_id)

    # -- log / indirme / guncelleme / gecmis --------------------------------
    @property
    def logs_root(self) -> Path:
        if self.install_mode == MODE_USER:
            return _localappdata_base() / "logs"
        return self.data_root / "logs"

    @property
    def downloads_root(self) -> Path:
        return self.data_root / "downloads"

    @property
    def updates_root(self) -> Path:
        return self.machine_root / "updates"

    @property
    def update_staging_root(self) -> Path:
        return self.updates_root / "staging"

    @property
    def update_logs_root(self) -> Path:
        return self.updates_root / "logs"

    @property
    def history_database_root(self) -> Path:
        return self.data_root / "history"

    # -- tani --------------------------------------------------------------
    def describe(self) -> dict[str, str]:
        """Tani ciktisi icin cozulmus yollarin ozeti (sir icermez)."""
        return {
            "install_mode": self.install_mode,
            "app_root": str(self.app_root),
            "data_root": str(self.data_root),
            "machine_root": str(self.machine_root),
            "runtime_root": str(self.runtime_root),
            "uv_root": str(self.uv_root),
            "uv_data_dir": str(self.uv_data_dir),
            "uv_cache_dir": str(self.uv_cache_dir),
            "uv_tool_dir": str(self.uv_tool_dir),
            "uv_bin_dir": str(self.uv_bin_dir),
            "uv_python_install_dir": str(self.uv_python_install_dir),
            "python_runtime_root": str(self.python_runtime_root),
            "node_runtime_root": str(self.node_runtime_root),
            "venv_root": str(self.venv_root),
            "package_runtime_root": str(self.package_runtime_root),
            "binary_runtime_dir": str(self.binary_runtime_dir),
            "mcp_install_root": str(self.mcp_install_root),
            "logs_root": str(self.logs_root),
            "downloads_root": str(self.downloads_root),
            "updates_root": str(self.updates_root),
            "update_staging_root": str(self.update_staging_root),
            "update_logs_root": str(self.update_logs_root),
            "history_database_root": str(self.history_database_root),
        }


def _safe_version_segment(version: str) -> str:
    """Surum degerini guvenli tek yol segmentine indir ('v' oneki korunur)."""
    seg = re.sub(r"[^A-Za-z0-9._-]", "", str(version))[:32]
    if not seg:
        raise ValueError(f"Gecersiz surum segmenti: {version!r}")
    return seg


def resolver() -> PathResolver:
    """Surec-genel PathResolver singleton'i (mod bir kez cozulur)."""
    global _resolver_singleton
    if _resolver_singleton is None:
        _resolver_singleton = PathResolver()
    return _resolver_singleton


def reset_resolver() -> None:
    """Testler icin: singleton'i sifirla (env degisikligi sonrasi)."""
    global _resolver_singleton
    _resolver_singleton = None
