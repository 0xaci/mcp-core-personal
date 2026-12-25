"""Runtime Manager — kullanici bagimliliklarla ugrasmasin.

Strateji:
 1. Node/Python/uv ailesi yalniz MCP-CORE'un kendi runtimes/ dizininden gelir.
 2. Docker ve Windows C++ Build Tools sistem-yönetimli istisnalardir; panelde
    gorunur ve sistem araclariyla guncellenebilir.
 3. Hicbiri yoksa: kurulum ekraninda net eksik-runtime mesaji; "indir" islemi
    yonetilen dizine kurulum yapar.

Tum npm/pip cache ve kurulumlari MCP-CORE ana dizini altinda tutulur;
kullanicinin global ortamina dokunulmaz.
"""

from __future__ import annotations

import json
import os
import logging
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any

from .. import paths
from ..i18n import t
from ..module import CoreModule, Health
from ..runtimes import uv as uvtool
from ..runtimes import validation as _validation
from ..runtimes import versions as _versions
from ..runtimes.uv import UvError, UvUntrustedMountError


logger = logging.getLogger("mcpcore.runtimes")


class NodeEngineError(RuntimeError):
    """Paketin engines.node araligini KESIN saglayan yonetilen Node yok
    (Task 5): MCP yanlis Node ile zorla calistirilmaz; cagirana net hata."""


def detect_arch() -> str:
    """``platform.machine()`` -> kanonik CPU mimarisi: ``"x64"`` veya
    ``"arm64"``. Binary indirmelerinde dogru asset secimi icin tek kaynak;
    bilinmeyen mimaride net hata verir (yanlis amd64 binary indirmek yerine)."""
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    raise RuntimeError(f"Desteklenmeyen CPU mimarisi: {platform.machine()}")


#: Vendor'a gore mimari etiketi (kanonik x64/arm64 -> o vendor'in asset adi).
_NODE_ARCH = {"x64": "x64", "arm64": "arm64"}
_UV_ARCH = {"x64": "x86_64", "arm64": "aarch64"}
_TUNNEL_ARCH = {"x64": "amd64", "arm64": "arm64"}


def _archive_destination(root: Path, name: str) -> Path:
    """Arsiv uyesini root altinda guvenli bir hedefe cozumle."""
    normalized = name.replace("\\", "/")
    rel = PurePosixPath(normalized)
    if (not rel.parts or rel.is_absolute()
            or any(part in ("", ".", "..") for part in rel.parts)
            or ":" in rel.parts[0]):
        raise RuntimeError(f"Gecersiz arsiv yolu: {name}")
    destination = root.joinpath(*rel.parts).resolve()
    if not destination.is_relative_to(root.resolve()):
        raise RuntimeError(f"Arsiv yolu hedef disina cikiyor: {name}")
    return destination


def _safe_extract_zip(archive, root: Path) -> None:
    total = 0
    for info in archive.infolist():
        destination = _archive_destination(root, info.filename)
        mode = (info.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            raise RuntimeError(
                f"Arsiv sembolik bag iceriyor: {info.filename}")
        total += info.file_size
        if total > 2 * 1024 * 1024 * 1024:
            raise RuntimeError("Runtime arsivi acilmis halde cok buyuk")
        if info.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, open(destination, "wb") as output:
            shutil.copyfileobj(source, output)


def _safe_extract_tar(archive, root: Path) -> None:
    total = 0
    for member in archive.getmembers():
        destination = _archive_destination(root, member.name)
        if member.isdir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        if not member.isfile():
            raise RuntimeError(
                f"Arsiv desteklenmeyen uye iceriyor: {member.name}")
        total += member.size
        if total > 2 * 1024 * 1024 * 1024:
            raise RuntimeError("Runtime arsivi acilmis halde cok buyuk")
        source = archive.extractfile(member)
        if source is None:
            raise RuntimeError(f"Arsiv uyesi okunamadi: {member.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with source, open(destination, "wb") as output:
            shutil.copyfileobj(source, output)
        destination.chmod(member.mode & 0o777)


def _is_store_alias(resolved: str) -> bool:
    """Windows Magaza 'app execution alias' stub'u mu? (python3.EXE vb.)

    WindowsApps KOKUNDEKI takma adlar PATH'te gorunur ama gercek
    calistirilabilir degildir (acilinca Magaza'yi acar). Tespite dahil
    edilirse panel 'bulundu' der, kurulum/calistirma sessizce bozulur.
    Magaza'dan kurulan GERCEK Python ise WindowsApps'in ALT klasorunde
    yasar — o haric tutulmaz (yalniz kok dizindekiler stub'dir).
    """
    if sys.platform != "win32":
        return False
    parent = Path(resolved).parent
    return (parent.name.lower() == "windowsapps"
            and parent.parent.name.lower() == "microsoft")


class RuntimesModule(CoreModule):
    name = "runtimes"

    # info() her cagrida `--version` alt-surecleri + vswhere calistirir;
    # Windows'ta surec olusturma maliyetli oldugundan kisa-TTL onbellek
    # menu/sayfa gecislerini (ayni saniyeler icinde tekrar cagrildiginda)
    # bloklamasin diye eklendi.
    _INFO_CACHE_TTL = 8.0
    #: vswhere (C++ Build Tools tespiti) sistem araci — nadiren degisir; ayri
    #: uzun-TTL onbellek info()'nun her soguk cagrisinda vswhere subprocess'i
    #: calistirmasini onler (menu gecis hizi).
    _BUILD_TOOLS_TTL = 300.0

    def __init__(self):
        super().__init__()
        self._found: dict[str, str] = {}
        self._info_cache: dict[str, Any] | None = None
        self._info_cached_at: float = 0.0
        self._updates_cache: dict[str, Any] | None = None
        self._updates_cached_at: float = 0.0
        #: path -> (mtime, version): '--version' sonucu executable degisene
        #: (mtime) kadar saklanir; soguk info() artik alt-surec baslatmaz.
        self._version_cache: dict[str, tuple[float, str]] = {}
        self._build_tools_cache: dict[str, Any] | None = None
        self._build_tools_cached_at: float = 0.0
        #: major(int) -> node.exe yolu: runtimes/node/v<major>/ versiyonlu
        #: yonetilen Node'lar (Task 6). Varsayilan runtimes/node/ ayri tutulur.
        self._node_versions: dict[int, str] = {}
        #: latest_stable_python onbellegi: 'uv python list --only-downloads'
        #: pahalidir; ayni oturumdaki ardisik pip MCP kurulumlari tekrar
        #: calistirmasin. (deger, monotonic_at).
        self._py_latest_cache: tuple[int, int] | None = None
        self._py_latest_at: float = 0.0

    async def start(self) -> None:
        self.rescan()

    async def stop(self) -> None:
        pass

    async def health(self) -> Health:
        return Health(data={"runtimes": self._found})

    # -- tespit ----------------------------------------------------------------
    @staticmethod
    def _managed_pythons() -> list[str]:
        """uv'nin yonetilen dizine indirdigi Python'lar (yeniden eskiye).

        Pip MCP kurulumlari sistem Python'u uygun degilse uv ile
        runtimes/python altina Python indirir; tarama buraya bakmazsa
        panel gercekte KULLANILAN Python icin 'yok' der.
        """
        import re
        base = paths.runtimes_root() / "python"
        if not base.exists():
            return []
        exe = "python.exe" if sys.platform == "win32" else "bin/python3"

        def _vkey(d: Path) -> tuple:
            # Dizin adi STRING'iyle siralama '3.9' > '3.14' yanlisina yol acar;
            # PARSE edilmis (major, minor, patch) ile sirala.
            m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", d.name)
            return ((int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
                    if m else (0, 0, 0))

        dirs = [d for d in base.iterdir()
                if d.is_dir() and (d / exe).exists()]
        return [str(d / exe)
                for d in sorted(dirs, key=_vkey, reverse=True)]

    def rescan(self) -> dict[str, str]:
        managed = paths.runtimes_root()
        candidates = {
            "node": [str(managed / "node" / "node.exe"),
                     str(managed / "node" / "bin" / "node")],
            "npx": [str(managed / "node" / "npx.cmd"),
                    str(managed / "node" / "bin" / "npx")],
            "npm": [str(managed / "node" / "npm.cmd"),
                    str(managed / "node" / "bin" / "npm")],
            # Yalniz MCP Core'un yonettigi Python'lar. Sistem Python'u veya
            # uygulamanin kendi yorumlayicisi runtime envanterine alinmaz.
            "python": self._managed_pythons(),
            "uv": [str(managed / "uv" / "uv.exe"),
                   str(managed / "uv" / "uv")],
            "uvx": [str(managed / "uv" / "uvx.exe"),
                    str(managed / "uv" / "uvx")],
        }
        self._found = {}
        managed_root = managed.resolve()
        for name, paths_to_try in candidates.items():
            for cand in paths_to_try:
                path = Path(cand)
                try:
                    resolved = path.resolve()
                except OSError:
                    continue
                if (resolved.exists()
                        and resolved.is_relative_to(managed_root)
                        and not _is_store_alias(str(resolved))):
                    self._found[name] = str(resolved)
                    break
        docker = shutil.which("docker")
        if docker:
            self._found["docker"] = str(Path(docker).resolve())
        # Coklu yonetilen Node (Task 6): runtimes/node/v<major>/. Varsayilan
        # runtimes/node/ ile birlikte yasar; MCP engines.node'a gore secilir.
        import re as _re
        self._node_versions = {}
        node_base = managed / "node"
        node_exe = "node.exe" if sys.platform == "win32" else "bin/node"
        if node_base.is_dir():
            for child in node_base.iterdir():
                match = _re.fullmatch(r"v(\d+)", child.name)
                if not match:
                    continue
                candidate = child / node_exe
                try:
                    resolved_node = candidate.resolve()
                except OSError:
                    continue
                if (resolved_node.exists()
                        and resolved_node.is_relative_to(managed_root)
                        and not _is_store_alias(str(resolved_node))):
                    self._node_versions[int(match.group(1))] = str(resolved_node)
        return self._found

    def get(self, runtime: str) -> str | None:
        return self._found.get(runtime)

    def info(self, *, force: bool = False) -> dict[str, Any]:
        # Ayarlar her goruntulendiginde tazele: MCP Core runtime dizinine
        # kurulum yapildiysa "yok" gorunmeye devam etmesin (tarama ucuz).
        # Surum sorgulari (--version, vswhere) alt-surec baslattigi icin
        # kisa-TTL onbellekle sik ardisik cagrilarda (Ana Sayfa + Runtime
        # Merkezi ayni saniyede ikisi de cagirabilir) tekrar calistirilmaz.
        now = time.monotonic()
        if (not force and self._info_cache is not None
                and now - self._info_cached_at <= self._INFO_CACHE_TTL):
            return self._info_cache
        self.rescan()
        versions = self._versions_for(self._found, force=force)
        healthy = {key for key, value in versions.items() if value}
        missing = []
        if not {"node", "npm", "npx"} <= healthy:
            missing.extend(["node", "npx"])
        if "python" not in healthy:
            missing.append("python")
        if not {"uv", "uvx"} <= healthy:
            missing.extend(["uv", "uvx"])
        result = {
            "found": self._found,
            "versions": versions,
            "missing": missing,
            "managed_dir": str(paths.runtimes_root()),
            "native_build_tools": self._build_tools_cached(force=force),
        }
        self._info_cache = result
        self._info_cached_at = now
        return result

    def _versions_for(self, found: dict[str, str],
                      *, force: bool = False) -> dict[str, str]:
        """Her runtime icin '--version'; path+mtime ile onbellekli + PARALEL.

        Surum yalniz executable degisince (mtime) yeniden sorulur. Boylece
        info()'nun 8s TTL'i bitip soguk cagrildigi her gezinmede tum
        runtime'lar icin SERI alt-surec calistirma maliyeti (Windows'ta
        gezinmeyi gozle gorulur yavaslatan asil neden) ortadan kalkar;
        ilk/degisen sorgular da es zamanli yapilir."""
        versions: dict[str, str] = {}
        pending: dict[str, tuple[str, float]] = {}
        for name, path in found.items():
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                mtime = 0.0
            cached = self._version_cache.get(path)
            if not force and cached is not None and cached[0] == mtime:
                versions[name] = cached[1]
            else:
                pending[name] = (path, mtime)
        if pending:
            from concurrent.futures import ThreadPoolExecutor

            def _query(item: tuple[str, tuple[str, float]]):
                name, (path, mtime) = item
                try:
                    ver = self._run_version([path, "--version"])
                except Exception:
                    ver = ""
                return name, path, mtime, ver

            with ThreadPoolExecutor(max_workers=min(8, len(pending))) as ex:
                for name, path, mtime, ver in ex.map(_query, pending.items()):
                    versions[name] = ver
                    self._version_cache[path] = (mtime, ver)
        # artik bulunmayan yollarin onbellek girdilerini buda
        live = set(found.values())
        for stale in [p for p in self._version_cache if p not in live]:
            self._version_cache.pop(stale, None)
        return versions

    def _build_tools_cached(self, *, force: bool = False) -> dict[str, Any]:
        """native_build_tools_info()'yu uzun-TTL onbellekle (vswhere subprocess
        her soguk info()'da degil, en fazla _BUILD_TOOLS_TTL'de bir calisir)."""
        now = time.monotonic()
        if (not force and self._build_tools_cache is not None
                and now - self._build_tools_cached_at <= self._BUILD_TOOLS_TTL):
            return self._build_tools_cache
        result = self.native_build_tools_info()
        self._build_tools_cache = result
        self._build_tools_cached_at = now
        return result

    def _cached_version(self, path: str) -> str:
        """Tek bir executable'in '--version'i; path+mtime ile onbellekli.

        info() ve runtime_updates() ayni runtime'in surumunu ikiser kez
        sorgulamasin diye ortak onbellek; executable degisince (mtime)
        otomatik tazelenir."""
        if not path:
            return ""
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        cached = self._version_cache.get(path)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        try:
            ver = self._run_version([path, "--version"])
        except Exception:
            ver = ""
        self._version_cache[path] = (mtime, ver)
        return ver

    @staticmethod
    def _vswhere_path() -> Path:
        return Path(
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        ) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"

    def native_build_tools_info(self) -> dict[str, Any]:
        """Windows native npm eklentileri icin C++ toolchain durumunu dondur."""
        if sys.platform != "win32":
            return {"applicable": False, "found": True, "path": ""}
        vswhere = self._vswhere_path()
        if not vswhere.exists():
            return {
                "applicable": True,
                "found": False,
                "path": "",
                "note": (
                    "Native npm paketleri icin Visual Studio Build Tools, "
                    "Desktop development with C++ ve Windows SDK gerekir."
                ),
            }
        try:
            result = subprocess.run(
                [
                    str(vswhere), "-latest", "-products", "*",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property", "installationPath",
                ],
                check=True, capture_output=True, text=True, timeout=20,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                               if sys.platform == "win32" else 0),
            )
            install_path = result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            install_path = ""
        return {
            "applicable": True,
            "found": bool(install_path),
            "path": install_path,
            "note": (
                "" if install_path else
                "C++ derleme workload'u bulunamadi; native npm paketleri "
                "kurulamaz."
            ),
        }

    # -- surum / guncelleme denetimi ---------------------------------------------
    @staticmethod
    def _run_version(cmd: list[str]) -> str:
        """'<arac> --version' ciktisindan surum numarasi ('1.2.3')."""
        import re
        try:
            result = subprocess.run(
                cmd, check=True, capture_output=True, text=True, timeout=20,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                               if sys.platform == "win32" else 0))
            match = re.search(r"\d+\.\d+(?:\.\d+)?",
                              result.stdout or result.stderr or "")
            return match.group(0) if match else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def _is_managed(self, resolved: str | None) -> bool:
        if not resolved:
            return False
        try:
            return Path(resolved).resolve().is_relative_to(
                (paths.runtimes_root()).resolve())
        except OSError:
            return False

    @staticmethod
    def latest_node_lts() -> str:
        """nodejs.org dagitim dizininden en guncel LTS surumu ('v24.x.y')."""
        import json
        from .. import net
        with net.urlopen_robust("https://nodejs.org/dist/index.json",
                                timeout=20) as resp:
            releases = json.loads(resp.read())
        for rel in releases:                     # yeniden eskiye sirali
            if rel.get("lts"):
                return str(rel.get("version", ""))
        return ""

    @staticmethod
    def latest_uv() -> str:
        """astral-sh/uv son surumu (GitHub releases)."""
        import json
        from .. import net
        with net.urlopen_robust(
                "https://api.github.com/repos/astral-sh/uv/releases/latest",
                timeout=20,
                headers={"Accept": "application/vnd.github+json"}) as resp:
            data = json.loads(resp.read())
        return str(data.get("tag_name", "") or "")

    def _target_python_minor(self) -> str:
        """Guncellemelerde hedeflenen Python minor'u 'X.Y' (en guncel stabil).

        Venv kurulumuyla TUTARLI: yeni venv'ler de en guncel stabili kullanir.
        uv sorgusu basarisizsa STABLE_PYTHON'a duser.
        """
        latest = self.latest_stable_python()
        if latest is not None:
            return f"{latest[0]}.{latest[1]}"
        return ".".join(str(p) for p in self.STABLE_PYTHON)

    def latest_python_patch(self) -> str:
        """EN GUNCEL stabil minor icin indirilebilir en guncel yama surumu.

        uv'nin kendi dagitim indeksi sorgulanir (ek ucuncu-parti API yok);
        uv yoksa bos doner.
        """
        import re
        uv = self.get("uv")
        if not uv:
            return ""
        minor = self._target_python_minor()
        try:
            result = uvtool.run_uv(
                ["python", "list", minor, "--only-downloads", "--no-config"],
                timeout=60, uv_exe=uv)
        except (OSError, UvError):
            return ""
        from .sources import _ver
        versions = re.findall(
            rf"cpython-({re.escape(minor)}\.\d+)", result.stdout)
        return max(versions, key=_ver) if versions else ""

    #: latest_stable_python ag/alt-surec sorgusu TTL'i (saniye). Stabil minor
    #: nadiren degisir; oturum boyu pratikte sabittir.
    _PY_LATEST_TTL = 6 * 3600.0

    def latest_stable_python(self) -> tuple[int, int] | None:
        """uv'nin sundugu EN GUNCEL stabil CPython MINOR'u (major, minor).

        Yalniz standart dagitimlar: freethreaded ('+...') ve on-surum
        ('3.x.0a1' gibi) varyantlari regex dogal olarak eler (yama'dan sonra
        '-' bekler). uv yoksa/sorgu basarisizsa None. Sonuc uzun-TTL
        onbelleklenir (uv 'python list' alt-sureci her cagride calismasin).
        """
        import re
        now = time.monotonic()
        if (self._py_latest_cache is not None
                and now - self._py_latest_at <= self._PY_LATEST_TTL):
            return self._py_latest_cache
        uv = self.get("uv")
        if not uv:
            return None
        try:
            result = uvtool.run_uv(
                ["python", "list", "--only-downloads", "--no-config"],
                timeout=60, uv_exe=uv)
        except (OSError, UvError):
            return None
        best: tuple[int, int] | None = None
        for mj, mn, _pa in re.findall(
                r"cpython-(\d+)\.(\d+)\.(\d+)-", result.stdout):
            v = (int(mj), int(mn))
            if best is None or v > best:
                best = v
        if best is not None:
            self._py_latest_cache = best
            self._py_latest_at = now
        return best

    #: pip MCP kurulumlarinda VARSAYILAN hedef Python minor'u. EN YENI minor
    #: (or. 3.14) her zaman en guvenli secim DEGILDIR: pip MCP'lerinde wheel ve
    #: transitif bagimlilik uyumu daha kritiktir ve en yeni minor'da bazi
    #: paketler henuz wheel yayinlamamis olabilir. Paket metadata'si daha
    #: yuksek isterse yukari cikilir; kullanici MCPCORE_PIP_LATEST_PYTHON=1
    #: ile en guncel stabil minor'u zorlayabilir.
    #: TEK tanim noktasi runtimes.versions'tadir (MCPCORE_DEFAULT_PYTHON ile
    #: yapilandirilabilir); bu property geriye uyum icin ayni degeri verir.
    @property
    def DEFAULT_PIP_PYTHON(self) -> tuple[int, int]:  # noqa: N802
        return _versions.default_python_minor()

    @staticmethod
    def _allow_latest_python() -> bool:
        """Gelismis ayar: pip MCP kurulumlarinda en guncel stabil Python minor'u
        kullan (varsayilan 3.13 yerine). Env ile acilir."""
        return os.environ.get("MCPCORE_PIP_LATEST_PYTHON", "").strip().lower() \
            in ("1", "true", "yes", "on")

    @staticmethod
    def _python_in_range(value: tuple[int, int],
                         lo: tuple[int, int] | None,
                         hi: tuple[int, int] | None) -> bool:
        return _versions.python_in_range(value, lo, hi)

    def _target_python(self, package: str) -> tuple[int, int]:
        """Kurulacak hedef Python minor'u (paket requires-python araligiyla
        sinirli). Varsayilan DEFAULT_PIP_PYTHON; paket daha yukseyi zorunlu
        kilarsa yukari, ust sinir varsa asagi cekilir.

        Servis-bagimsiz: paket adina ozel kural YOK, yalniz PyPI requires-python.
        MCPCORE_PIP_LATEST_PYTHON acikken aralik izin verirse uv'nin en guncel
        stabil minor'u tercih edilir.
        """
        lo, hi = self._package_python_range(package)
        target = self.DEFAULT_PIP_PYTHON
        if lo is not None and target < lo:
            target = lo
        if hi is not None and target >= hi:
            # ust sinir (haric): en yuksek izinli minor'a indir
            target = (hi[0], hi[1] - 1) if hi[1] > 0 else self.DEFAULT_PIP_PYTHON
        if self._allow_latest_python():
            latest = self.latest_stable_python()
            if latest and self._python_in_range(latest, lo, hi):
                target = latest
        return target

    @staticmethod
    def latest_docker_cli() -> str:
        """docker/cli son surumu (GitHub releases) — bilgi amacli."""
        import json
        from .. import net
        with net.urlopen_robust(
                "https://api.github.com/repos/docker/cli/releases/latest",
                timeout=20,
                headers={"Accept": "application/vnd.github+json"}) as resp:
            data = json.loads(resp.read())
        return str(data.get("tag_name", "") or "").lstrip("v")

    def build_tools_update_info(self) -> dict[str, Any]:
        """VS Build Tools: kurulu surum (vswhere) ve kanaldaki guncel surum."""
        import json
        import re
        info: dict[str, Any] = {"applicable": sys.platform == "win32",
                                "installed": "", "latest": "",
                                "path": "", "update_available": False}
        if not info["applicable"]:
            return info
        vswhere = self._vswhere_path()
        if vswhere.exists():
            try:
                result = subprocess.run(
                    [str(vswhere), "-latest", "-products", "*", "-requires",
                     "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                     "-format", "json"],
                    check=True, capture_output=True, text=True, timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                items = json.loads(result.stdout or "[]")
                if items:
                    info["installed"] = str(
                        items[0].get("catalog", {})
                        .get("productDisplayVersion", "") or "")
                    info["path"] = str(items[0].get("installationPath", ""))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if info["installed"]:
            try:
                from .. import net
                with net.urlopen_robust(
                        "https://aka.ms/vs/17/release/channel",
                        timeout=20) as resp:
                    channel = json.loads(resp.read())
                info["latest"] = str(
                    channel.get("info", {}).get("productDisplayVersion", "")
                    or "")
            except Exception:
                pass
            from .sources import _ver
            # productDisplayVersion ek metin tasiyabilir ("17.14.35 (June
            # 2026)"); _ver bunu (0,)'a dusurup guncellemeyi GIZLER. Once
            # sayisal surumu ('17.14.35') ayikla, sonra karsilastir.
            def _num(text: str) -> str:
                m = re.match(r"\d+(?:\.\d+)+", str(text).strip())
                return m.group(0) if m else ""
            latest_num, installed_num = _num(info["latest"]), _num(
                info["installed"])
            info["update_available"] = bool(
                latest_num and installed_num
                and _ver(latest_num) > _ver(installed_num))
        return info

    # runtime_updates() nodejs.org/GitHub/aka.ms'e agdan surum sorgular;
    # Runtime Merkezi'ne her girilisinde tekrar calismasin diye onbellekli
    # (sayfa gecisini ag gecikmesi bloklamasin).
    _UPDATES_CACHE_TTL = 60.0

    def runtime_updates(self, *, force: bool = False) -> dict[str, Any]:
        """Tum runtime'lar icin kurulu/guncel surum karsilastirmasi.

        Node/Python/uv yalniz BIZIM kurdugumuz yonetilen dizinden gorunur.
        Docker ve Windows C++ Build Tools sistem-yönetimli istisnalardir ve
        panelden sistem araci/kurucusu uzerinden guncellenebilir. npx/uvx
        kendi basina guncellenmez — bagli olduklari runtime (node/uv) ile
        birlikte yenilenirler.
        """
        now = time.monotonic()
        if (not force and self._updates_cache is not None
                and now - self._updates_cached_at <= self._UPDATES_CACHE_TTL):
            return self._updates_cache
        result = self._runtime_updates_uncached()
        self._updates_cache = result
        self._updates_cached_at = now
        return result

    def runtime_updates_cached(self) -> dict[str, Any] | None:
        """Onbellekteki guncelleme bilgisini (BAYAT olsa da) dondur; yoksa None.

        AG SORGUSU YAPMAZ. Runtime sayfasinin acilisini ag gecikmesine bagli
        kilmamak icin (Performans): sayfa aninda onbellekle render edilir,
        tazeleme arka planda yapilir (stale-while-revalidate)."""
        return self._updates_cache

    def runtime_updates_is_fresh(self) -> bool:
        """Guncelleme onbellegi TTL icinde mi (taze)? Bayat/yoksa False ->
        cagiran arka planda tazeleme tetikler."""
        return (self._updates_cache is not None
                and time.monotonic() - self._updates_cached_at
                <= self._UPDATES_CACHE_TTL)

    def _runtime_updates_uncached(self) -> dict[str, Any]:
        from .sources import _ver
        self.rescan()
        out: dict[str, Any] = {}
        checks = {
            "node": (self.latest_node_lts, True),
            "uv": (self.latest_uv, True),
            "python": (self.latest_python_patch, True),
            "docker": (self.latest_docker_cli, True),
        }
        # Her runtime icin ag (latest_fn -> nodejs.org/GitHub/aka.ms/PyPI) +
        # surum sorgusu BAGIMSIZ; PARALEL calistir. Seri yapildiginda 4 ag
        # round-trip'i toplaniyor ve Runtime Merkezi soguk acilisini gozle
        # gorulur yavaslatiyordu (cache TTL bittikten sonraki her gezinme).
        def _check(item: tuple) -> tuple:
            name, (latest_fn, updatable) = item
            resolved = self.get(name)
            installed = self._cached_version(resolved) if resolved else ""
            try:
                latest = latest_fn().lstrip("v")
            except Exception:
                latest = ""
            block = {
                "installed": installed,
                "latest": latest,
                "managed": self._is_managed(resolved) and updatable,
                "system_managed": name == "docker",
                "update_available": bool(
                    installed and latest and _ver(latest) > _ver(installed)),
            }
            if name == "docker":
                block["managed"] = bool(installed)
            return name, block

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(checks)) as ex:
            out.update(dict(ex.map(_check, checks.items())))
        # python ozel durumu: yorumlayicilar uv tarafindan yonetilir; panel
        # yalniz sahipli dizindeki Python'u guncelleyebilir.
        out["python"]["managed"] = bool(self.get("uv")) and \
            bool(out["python"]["installed"])
        for alias, parent in (("npx", "node"), ("uvx", "uv")):
            resolved = self.get(alias)
            out[alias] = {
                "installed": self._cached_version(resolved) if resolved else "",
                "latest": "",
                "managed": False,
                "follows": parent,
                "parent_managed": out[parent]["managed"],
            }
        bt = self.build_tools_update_info()
        out["build_tools"] = {
            **bt,
            "managed": bool(bt.get("applicable") and bt.get("path")),
            "system_managed": True,
        }
        return out

    def update_docker(self) -> dict[str, Any]:
        """Docker Desktop'i sistem paket yöneticisiyle güncellemeyi dener."""
        winget = shutil.which("winget")
        if not winget:
            raise RuntimeError(
                "Docker sistem tarafından yönetiliyor; güncelleme için "
                "winget bulunamadı.")
        result = subprocess.run(
            [
                winget, "upgrade", "--id", "Docker.DockerDesktop",
                "--accept-package-agreements", "--accept-source-agreements",
                "--silent",
            ],
            capture_output=True, text=True, timeout=3600,
            creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                           if sys.platform == "win32" else 0),
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode not in (0,):
            raise RuntimeError(output.strip() or "Docker güncellemesi başarısız")
        self.rescan()
        return {"ok": True, "docker": self.get("docker") or "",
                "output": output.strip()}

    def update_python(self) -> dict[str, Any]:
        """EN GUNCEL stabil minor'un EN GUNCEL YAMASINI yonetilen dizine indir.

        Mevcut venv'ler kuruldugu yorumlayiciyla calismaya devam eder;
        guncel surum YENI kurulumlarda kullanilir (venv'ler tasinamaz).

        Hedef YAMA acik verilir ('3.x.y'): 'uv python install 3.x' ayni
        minor'dan biri zaten kuruluysa NO-OP'tur ve yeni yamayi getirmez —
        bu yuzden guncelleme hic uygulanmamis gibi gorunurdu. Tam yama
        bilinemezse minor'a duser; uv en guncel yamayi cozer.
        """
        if self._uv_blocked():
            # uv bu makinede 448 uretir; en guncel varsayilan minor'un son
            # yamasini python-build-standalone'dan DOGRUDAN indir.
            from ..runtimes import python_fetch
            minor = _versions.default_python_minor()
            python_fetch.install_python_direct(f"{minor[0]}.{minor[1]}")
            self.rescan()
            return {"python": self.get("python") or ""}
        uv = self._ensure_uv()
        target = self.latest_python_patch() or self._target_python_minor()
        try:
            uvtool.run_uv_python_install(target, uv_exe=uv)
        except UvUntrustedMountError as exc:
            self._mark_uv_blocked(f"update_python: {exc}")
            from ..runtimes import python_fetch
            python_fetch.install_python_direct(str(target))
        self.rescan()
        return {"python": self.get("python") or ""}

    # -- Windows C++ Build Tools kurulumu -----------------------------------------
    def install_build_tools(self) -> dict[str, Any]:
        """VS Build Tools'u resmi bootstrapper ile indirip kur (Windows).

        Diger runtime'lardan farki: MSVC sistem genelinde kurulur (uygulama
        dizinine hapsedilemez — derleyicinin dogasi geregi) ve Windows
        yonetici onayi (UAC) ister. '--passive' kipinde kullanici ilerlemeyi
        gorur; islem birkac GB indirme icerir, uzun surebilir.
        """
        if sys.platform != "win32":
            raise RuntimeError(t("runtimes.build_tools_install_windows"))
        from .. import net
        # Merkezi cozumleyici: mod-farkindalikli indirme dizini.
        downloads = paths.resolver().downloads_root
        downloads.mkdir(parents=True, exist_ok=True)
        bootstrapper = downloads / "vs_buildtools.exe"
        net.download("https://aka.ms/vs/17/release/vs_buildtools.exe",
                     bootstrapper)
        result = subprocess.run(
            [str(bootstrapper), "--passive", "--wait", "--norestart",
             "--add", "Microsoft.VisualStudio.Workload.VCTools",
             "--includeRecommended"],
            timeout=3600)
        # 0 = basarili, 3010 = basarili + yeniden baslatma gerekli,
        # 1602 = kullanici vazgecti
        if result.returncode == 1602:
            raise RuntimeError(t("runtimes.install_cancelled"))
        if result.returncode not in (0, 3010):
            raise RuntimeError(t(
                "runtimes.build_tools_install_failed",
                code=result.returncode,
            ))
        return {"ok": True,
                "reboot_required": result.returncode == 3010,
                **self.native_build_tools_info()}

    def update_build_tools(self) -> dict[str, Any]:
        """Kurulu VS Build Tools'u resmi bootstrapper ile guncelle.

        install_build_tools ile ayni dogal kisitlar gecerli: sistem
        genelinde calisir, UAC ister, ilerleme Microsoft yukleyicisinde
        gorunur ve islem uzun surebilir.
        """
        if sys.platform != "win32":
            raise RuntimeError(t(
                "runtimes.windows_only", name="Build Tools"))
        info = self.build_tools_update_info()
        if not info["path"]:
            raise RuntimeError(t("runtimes.build_tools_missing_update"))
        from .. import net
        # Merkezi cozumleyici: mod-farkindalikli indirme dizini.
        downloads = paths.resolver().downloads_root
        downloads.mkdir(parents=True, exist_ok=True)
        bootstrapper = downloads / "vs_buildtools.exe"
        net.download("https://aka.ms/vs/17/release/vs_buildtools.exe",
                     bootstrapper)
        result = subprocess.run(
            [str(bootstrapper), "update", "--passive", "--wait",
             "--norestart", "--installPath", info["path"]],
            timeout=3600)
        if result.returncode == 1602:
            raise RuntimeError(t("runtimes.update_cancelled"))
        if result.returncode not in (0, 3010):
            raise RuntimeError(t(
                "runtimes.build_tools_update_failed",
                code=result.returncode,
            ))
        return {"ok": True,
                "reboot_required": result.returncode == 3010,
                **self.build_tools_update_info()}

    #: Kurulum tipi -> calismak icin gereken runtime adlari (en az biri yeterli)
    _RUNTIME_REQS = {
        "docker": ("docker",),
    }

    def missing_runtime(self, recipe_type: str) -> str | None:
        """Bu kurulum tipi icin CALISABILIR runtime YOKSA, kullanici dostu
        adini dondur; varsa None. http/stdio/binary tipleri gerektirmez."""
        missing = self._missing_runtime(recipe_type)
        if missing:
            # ikinci sans: runtime az once kurulmus olabilir (acilistaki
            # tarama bayat) — reddetmeden once bir kez yeniden tara
            self.rescan()
            missing = self._missing_runtime(recipe_type)
        return missing

    def _missing_runtime(self, recipe_type: str) -> str | None:
        if recipe_type == "npx":
            # Paket kurulumda MUTLAKA yerel node_modules'a alinir ve calisma
            # aninda agdan indirilmez. Bu nedenle gercek kosul npm+node'dur;
            # tek basina npx initialize'i gizli bir kurulum isine cevirirdi.
            if self.get("npm") and self.get("node"):
                return None
            return "Node.js"
        needed = self._RUNTIME_REQS.get(recipe_type)
        if not needed:
            return None
        if any(self.get(r) for r in needed):
            return None
        labels = {"pip": "Python", "docker": "Docker"}
        return labels.get(recipe_type, needed[0])

    # -- kurulum tipine gore calistirma komutu ---------------------------------
    @staticmethod
    def _pip_entry_script(venv: Path, bin_dir: Path, base: str) -> Path | None:
        """Paketin KENDI ilan ettigi console_scripts giris noktasi (yoksa None).

        Servis-bagimsiz, en guvenilir yol: pip paketinin import-adi paket
        adindan farkli olabilir (or. 'office-word-mcp-server' modulu
        'word_document_server', betigi 'word_mcp_server') — bu durumda
        '-m <paket>' tahmini coker. pipx/uvx gibi, paketin dist-info'sundaki
        [console_scripts] tablosundan dogru betigi bul.
        """
        import importlib.metadata as metadata
        import re as _re
        sites = [venv / "Lib" / "site-packages"]
        sites += list((venv / "lib").glob("python*/site-packages"))
        norm = _re.sub(r"[-_.]+", "_", base).lower()
        names: list[str] = []
        for site in sites:
            if not site.exists():
                continue
            try:
                for dist in metadata.distributions(path=[str(site)]):
                    dist_name = str(dist.metadata.get("Name") or "")
                    if _re.sub(r"[-_.]+", "_", dist_name).lower() != norm:
                        continue
                    names = [
                        ep.name for ep in dist.entry_points
                        if ep.group == "console_scripts" and ep.name
                    ]
                    break
            except (OSError, ValueError, TypeError):
                continue
            if names:
                break
        if not names:
            return None

        # tercih: paket adiyla tam eslesen > 'mcp'/'server' iceren > ilki
        def rank(n: str) -> int:
            nl = n.lower()
            if nl in (base.lower(), norm):
                return 0
            if "mcp" in nl or "server" in nl:
                return 1
            return 2

        suffixes = (".exe", ".cmd", "") if sys.platform == "win32" else ("",)
        for name in sorted(names, key=rank):
            for suffix in suffixes:
                cand = bin_dir / f"{name}{suffix}"
                if cand.is_file():
                    return cand
        return None

    @staticmethod
    def pip_package_name(spec: str) -> str:
        """PEP 508 requirement/direct-reference metninden dagitim adini al."""
        match = re.match(
            r"^\s*([A-Za-z0-9][A-Za-z0-9_.-]*)", str(spec or "")
        )
        return match.group(1) if match else ""

    @staticmethod
    def _pip_module_available(venv: Path, module: str) -> bool:
        """``python -m`` geri donusu ancak modul gercekten calisabilir ise."""
        if not module or not all(part.isidentifier() for part in module.split(".")):
            return False
        sites = [venv / "Lib" / "site-packages"]
        sites += list((venv / "lib").glob("python*/site-packages"))
        relative = Path(*module.split("."))
        for site in sites:
            if (site / relative).with_suffix(".py").is_file():
                return True
            if (site / relative / "__main__.py").is_file():
                return True
        return False

    def resolved_python_info(self, mcp_root: Path) -> dict[str, Any]:
        """Kurulan venv'in GERCEKTEN kullandigi Python bilgisi.

        Manifest'e yazilir: dashboard hangi Python'un kullanildigini gosterir;
        repair/update ayni karari tekrar uretebilir. venv yoksa {} doner."""
        venv = mcp_root / "package" / "venv"
        bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
        py = bin_dir / ("python.exe" if sys.platform == "win32" else "python")
        if not py.exists():
            return {}
        full = self._run_version([str(py), "--version"])
        parts = self._python_version(str(py))
        return {
            "version": full,
            "minor": f"{parts[0]}.{parts[1]}" if parts else "",
            "executable": str(py),
            "venv": str(venv),
            "source": "venv",
        }

    def docker_daemon_running(self) -> bool:
        """Docker daemon erisilebilir mi. `docker info` ile kontrol."""
        docker = self.get("docker")
        if not docker:
            return False
        try:
            result = subprocess.run(
                [docker, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True, text=True, timeout=8,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                               if sys.platform == "win32" else 0))
            return result.returncode == 0 and bool(result.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            return False

    def resolved_node_info(self) -> dict[str, Any]:
        """Kullanilan yonetilen Node bilgisi (node tarafi)."""
        node = self.get("node")
        if not node:
            return {}
        return {"version": self._run_version([node, "--version"]),
                "executable": node, "source": "managed"}

    def resolved_node_info_for(self, package: str,
                               mcp_root: Path) -> dict[str, Any]:
        """Bu paketin engines.node'una gore SECILEN yonetilen Node (Task 6):
        {version, executable, major, source, reason, engine}. Manifest'e
        yazilir; repair/update ayni karari yeniden uretir."""
        spec = self.node_engine_requirement(package, mcp_root) or ""
        sel = self.select_node_for_engine(spec)
        if not sel or not sel.get("node"):
            info = self.resolved_node_info()
            if info and spec:
                info["engine"] = spec
            return info
        return {"version": sel["version"], "executable": sel["node"],
                "major": sel["major"], "source": "managed",
                "reason": sel["reason"], "engine": spec}

    @staticmethod
    def _docker_run_args(spec: dict) -> list[str]:
        """Docker recipe spec'inden 'docker run' bayraklari:
        platform/network/user/read_only/volumes/ports."""
        out: list[str] = []
        if spec.get("platform"):
            out += ["--platform", str(spec["platform"])]
        if spec.get("network"):
            out += ["--network", str(spec["network"])]
        if spec.get("user"):
            out += ["--user", str(spec["user"])]
        if spec.get("read_only"):
            out += ["--read-only"]
        for vol in spec.get("volumes") or []:
            out += ["-v", str(vol)]
        for port in spec.get("ports") or []:
            out += ["-p", str(port)]
        return out

    def command_for(self, recipe_type: str, package: str,
                    args: list[str], mcp_root: Path,
                    env_keys: Any = (),
                    docker_spec: dict | None = None) -> list[str]:
        """Kurulum tarifini calistirilabilir komuta cevir.

        Tek dizin ilkesi: npm paketi mcps/<id>/package/node_modules'a
        kurulur ve dogrudan yerel node ile calistirilir. Calistirma aninda
        npx/pip indirmesi yapilmaz; eksik/bozuk giris update'i basarisiz
        saydirir ve transactional rollback'i tetikler.
        """
        if recipe_type == "npx":
            local = self.local_node_command(package, mcp_root)
            if local is not None:
                return [*local, *args]
            raise RuntimeError(t(
                "runtimes.package_entry_missing", package=package))
        if recipe_type == "pip":
            venv = mcp_root / "package" / "venv"
            bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
            base = self.pip_package_name(package)
            if not base:
                raise RuntimeError(t(
                    "runtimes.package_entry_missing", package=package))
            # 0) EN GUVENILIR + servis-bagimsiz: paketin KENDI ilan ettigi
            #    console_scripts giris noktasi (dist-info). Import-adi paket
            #    adindan farkli oldugunda (asagidaki '-m' tahmini coker)
            #    tek dogru yol budur.
            entry = self._pip_entry_script(venv, bin_dir, base)
            if entry is not None:
                return [str(entry), *args]
            # 1) paket adiyla eslesen konsol betigi
            for cand in (base, base.replace("-", "_")):
                for suffix in ((".exe", ".cmd") if sys.platform == "win32"
                               else ("",)):
                    script = bin_dir / f"{cand}{suffix}"
                    if script.exists():
                        return [str(script), *args]
            # 2) Son care yalniz kurulu paketin gercekten calisabilir bir
            #    __main__ modulu varsa kullanilir. Dagitim adindan korlemesine
            #    modul tahmin etmek ``No module named`` dongusu yaratir.
            venv_py = bin_dir / ("python.exe" if sys.platform == "win32"
                                 else "python")
            module = re.sub(r"[-.]+", "_", base)
            if venv_py.is_file() and self._pip_module_available(venv, module):
                return [str(venv_py), "-m", module, *args]
            raise RuntimeError(t(
                "runtimes.package_entry_missing", package=package))
        if recipe_type == "binary":
            return [str(mcp_root / "package" / package), *args]
        if recipe_type == "docker":
            docker = self.get("docker")
            if not docker:
                raise RuntimeError(t("runtimes.docker_missing"))
            env_args = [
                item
                for key in env_keys
                if str(key).strip()
                for item in ("-e", str(key).strip())
            ]
            # recipe'nin docker spec'i (volume/port/network/platform/
            # user/read_only/pull_policy/image) komuta yansir. Spec yoksa eski
            # davranis (sadece -e env + package).
            spec = docker_spec or {}
            image = str(spec.get("image") or package)
            pull = (["--pull", str(spec["pull_policy"])]
                    if spec.get("pull_policy") else [])
            return [
                docker, "run", "-i", "--rm", *pull,
                *self._docker_run_args(spec), *env_args, image, *args,
            ]
        raise RuntimeError(t(
            "runtimes.unknown_recipe", recipe_type=recipe_type))

    # -- npm paketini MCP'nin KENDI klasorune kur ---------------------------------
    def npm_install(self, mcp_root: Path, package: str, log_file: Path) -> None:
        """Paketi mcp_root/package/node_modules dizinine indir.

        Cagiran (installer) kurulumdan once mevcut package agacini yedege
        alip BOS bir package dizini birakir: npm onceki node_modules
        agacini temizlemeye calismaz, Windows'taki ENOTEMPTY/EPERM
        "npm warn cleanup" zinciri hic olusmaz. Kurulum nihai yolda yapilir
        (staging+tasima YOK: venv/trampoline'lar mutlak yol gomer).
        """
        npm = self.get("npm")
        if not npm:
            raise RuntimeError(t(
                "runtimes.executable_missing", runtime="npm"))
        target = mcp_root / "package"
        target.mkdir(parents=True, exist_ok=True)
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)
        env = {**os.environ, **self.npx_env(mcp_root)}
        with open(log_file, "a", encoding="utf-8") as log:
            subprocess.run([npm, "install", "--prefix", str(target),
                            "--no-fund", "--no-audit", "--no-save",
                            "--package-lock=false", "--loglevel=error",
                            package],
                           check=True, stdout=log, stderr=log, timeout=600,
                           env=env, creationflags=no_window)

    @staticmethod
    def npm_pkg_name(spec: str) -> str:
        """'@scope/ad@1.2.3' / 'ad@latest' -> paket adi ('@scope/ad' / 'ad')."""
        spec = spec.strip()
        if spec.startswith("@"):
            # @scope/ad[@surum]
            slash = spec.find("/")
            at = spec.find("@", slash + 1)
            return spec[:at] if at > 0 else spec
        at = spec.find("@")
        return spec[:at] if at > 0 else spec

    @staticmethod
    def installed_package_version(recipe_type: str, package: str,
                                  mcp_root: Path) -> str:
        """Kurulum agacindaki gercek npm/PyPI paket surumunu oku."""
        if recipe_type == "npx":
            name = RuntimesModule.npm_pkg_name(package)
            meta = (mcp_root / "package" / "node_modules"
                    / Path(*name.split("/")) / "package.json")
            try:
                data = json.loads(meta.read_text(encoding="utf-8-sig"))
                version = str(data.get("version") or "").strip()
                return version
            except (OSError, ValueError, TypeError):
                return ""
        if recipe_type != "pip":
            return ""

        # PEP 508 adini extras/specifier/direct-reference bolumlerinden ayir.
        package_name = RuntimesModule.pip_package_name(package)
        if not package_name:
            return ""
        wanted = re.sub(r"[-_.]+", "-", package_name).lower()
        venv = mcp_root / "package" / "venv"
        sites = [venv / "Lib" / "site-packages"]
        sites.extend((venv / "lib").glob("python*/site-packages"))
        try:
            import importlib.metadata as metadata
            for site in sites:
                if not site.exists():
                    continue
                for dist in metadata.distributions(path=[str(site)]):
                    name = str(dist.metadata.get("Name") or "")
                    if re.sub(r"[-_.]+", "-", name).lower() == wanted:
                        return str(dist.version or "").strip()
        except (OSError, ValueError):
            return ""
        return ""

    @staticmethod
    def node_engine_requirement(package: str, mcp_root: Path) -> str | None:
        """Kurulu paketin package.json 'engines.node' araligi (yoksa None)."""
        name = RuntimesModule.npm_pkg_name(package)
        meta = (mcp_root / "package" / "node_modules"
                / Path(*name.split("/")) / "package.json")
        try:
            import json
            data = json.loads(meta.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        engines = data.get("engines")
        if isinstance(engines, dict) and engines.get("node"):
            return str(engines["node"])
        return None

    @staticmethod
    def node_engine_satisfied(version: str, spec: str) -> bool | None:
        """engines.node eslestirmesi; mantik mcpcore.runtimes.versions'ta
        (``^ ~ x ||`` destegi ayni; None=bilinmiyor -> zorla bloklama yok)."""
        return _versions.node_satisfies(version, spec)

    @staticmethod
    def _major_of(version: str) -> int:
        import re as _re
        m = _re.match(r"v?(\d+)", str(version or ""))
        return int(m.group(1)) if m else 0

    @staticmethod
    def _sibling_npx(node_exe: str) -> str:
        """node executable'inin yanindaki npx (Windows: npx.cmd, unix: bin/npx)."""
        p = Path(node_exe)
        npx = p.with_name("npx.cmd") if sys.platform == "win32" \
            else p.parent / "npx"
        return str(npx) if npx.exists() else ""

    def available_nodes(self) -> list[dict[str, Any]]:
        """Tum yonetilen Node'lar: {major, version, node, npx} (yuksek major
        once). Versiyonlu (runtimes/node/v*) + varsayilan (runtimes/node)."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for major, node in sorted(self._node_versions.items(), reverse=True):
            out.append({"major": major, "version": self._cached_version(node),
                        "node": node, "npx": self._sibling_npx(node)})
            seen.add(node)
        default = self.get("node")
        if default and default not in seen:
            ver = self._cached_version(default)
            out.append({"major": self._major_of(ver), "version": ver,
                        "node": default,
                        "npx": self.get("npx") or self._sibling_npx(default)})
        return out

    def select_node_for_engine(self, spec: str) -> dict[str, Any] | None:
        """engines.node 'spec'e gore en uygun yonetilen Node'u sec (Task 5/6).

        Doner {node, npx, version, major, reason, compatible} ya da hic Node
        yoksa None. spec bos -> varsayilan (compatible). spec belirli ve bir
        Node saglıyorsa en yuksek major secilir. Belirli ama HICBIRI saglamiyor
        -> compatible=False (start bloklanir). Cozulemeyen spec -> varsayilan +
        uyari (hard fail degil)."""
        nodes = self.available_nodes()
        if not nodes:
            return None
        spec = str(spec or "").strip()
        if not spec:
            return {**nodes[0], "reason": "no-engine-constraint",
                    "compatible": True}
        ok = [n for n in nodes
              if self.node_engine_satisfied(n["version"], spec) is True]
        if ok:
            best = max(ok, key=lambda n: n["major"])
            return {**best, "reason": f"engine-match:{spec}", "compatible": True}
        determinable = any(
            self.node_engine_satisfied(n["version"], spec) is not None
            for n in nodes)
        if not determinable:
            return {**nodes[0], "reason": "engine-unknown",
                    "compatible": True}
        return {"node": "", "npx": "", "version": "", "major": 0,
                "reason": f"engine-incompatible:{spec}", "compatible": False}

    def local_node_command(self, package: str,
                           mcp_root: Path) -> list[str] | None:
        """Yerel kurulmus npm paketi icin [node, bin.js] komutu (yoksa None).

        engines.node KESIN uyumsuzsa (saglayan yonetilen Node yok)
        ``NodeEngineError`` yukseltir (Task 5: yanlis Node ile calistirma);
        belirsiz aralikta varsayilana duser + uyarir."""
        if not self.get("node") and not self._node_versions:
            return None
        name = self.npm_pkg_name(package)
        pkg_dir = mcp_root / "package" / "node_modules" / Path(*name.split("/"))
        meta = pkg_dir / "package.json"
        if not meta.exists():
            return None
        try:
            import json
            data = json.loads(meta.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        engines = data.get("engines")
        spec = (str(engines["node"])
                if isinstance(engines, dict) and engines.get("node") else "")
        sel = self.select_node_for_engine(spec)
        if sel is None:
            return None
        if not sel["compatible"]:
            have = ", ".join(str(n["major"]) for n in self.available_nodes())
            raise NodeEngineError(t("runtimes.node_engine_incompatible",
                                    package=name, spec=spec, have=have or "-"))
        node = sel["node"]
        if not node:
            return None
        if spec and sel["reason"] == "engine-unknown":
            logger.warning("%s: engines.node '%s' cozulemedi; varsayilan Node "
                           "kullanildi", name, spec)
        bin_field = data.get("bin")
        rel_value: Any
        if isinstance(bin_field, str):
            rel_value = bin_field
        elif isinstance(bin_field, dict) and bin_field:
            # Paket adiyla eslesen bin'i tercih et; sonra MCP/server adli
            # girisleri, en son ilk girdiyi kullan. setup/remove gibi yardimci
            # komutlar ana sunucu yerine secilmemeli.
            short = name.split("/")[-1]
            keys = list(bin_field)
            chosen: str | None = next(
                (key for key in keys if key.lower() == short.lower()), None
            )
            if chosen is None:
                chosen = next(
                    (key for key in keys
                     if "mcp" in key.lower() or "server" in key.lower()),
                    keys[0],
                )
            rel_value = bin_field.get(chosen)
        else:
            rel_value = ""
        if not isinstance(rel_value, str) or not rel_value.strip():
            return None
        try:
            package_root = pkg_dir.resolve()
            script = (pkg_dir / rel_value).resolve()
            if not script.is_relative_to(package_root) or not script.is_file():
                return None
        except (OSError, ValueError):
            return None
        return [node, str(script)]

    def runtime_path_env(self) -> dict[str, str]:
        """Cozumlenen runtime dizinlerini cocuk surec PATH'ine ekleyen ortam.

        Yonetilen runtime'lar (runtimes/node, runtimes/uv) sistem PATH'inde
        DEGILDIR; npm paketlerinin bin shim'leri ve kendi alt surec acan
        sunucular 'node'/'python'u PATH'te arar. Eklenmezse taze Windows'ta
        '"node" is not recognized' hatasi cikar. Servis-bagimsiz: paket adina
        degil, runtime kesfinin cozdugu gercek dizinlere dayanir.
        """
        dirs: list[str] = []
        for runtime in ("node", "npm", "npx", "python", "uv", "uvx",
                        "docker"):
            resolved = self.get(runtime)
            if not resolved:
                continue
            d = os.path.dirname(resolved)
            if d and d not in dirs:
                dirs.append(d)
        if not dirs:
            return {}
        # Windows'ta os.environ anahtari 'Path' olabilir; ayni anahtari
        # kullan ki ortam sozlugunde Path/PATH ikiligi olusmasin
        path_key = next((k for k in os.environ if k.upper() == "PATH"),
                        "PATH")
        current = os.environ.get(path_key, "")
        merged = os.pathsep.join(
            dirs + ([current] if current else []))
        return {path_key: merged}

    def npx_env(self, mcp_root: Path) -> dict[str, str]:
        """npm/npx cache'ini MCP'NIN KENDI klasorune hapseden ortam.

        Kapsama ilkesi: mcps/<id>/ silinirse o MCP'ye ait npm kalintisi
        da silinmis olur; paylasilan cache kullanilmaz. Cache package
        agacinin DISINDA tutulur; npm node_modules temizlerken kendi cache
        dosyalarina dokunmaz. Yonetilen runtime dizinleri de PATH'e eklenir.
        """
        cache = mcp_root / "state" / "npm-cache"
        cache.mkdir(parents=True, exist_ok=True)
        return {"npm_config_cache": str(cache),
                "npm_config_update_notifier": "false",
                "NO_UPDATE_NOTIFIER": "1",
                **self.runtime_path_env()}

    def _activate_runtime_dir(self, candidate: Path, target: Path,
                              required: tuple[str, ...]) -> None:
        """Hazir runtime dizinini atomik etkinlestir; hatada eskisini geri al."""
        backup = target.with_name(
            f".{target.name}-backup-{uuid.uuid4().hex}"
        )
        had_target = target.exists()
        try:
            if had_target:
                target.replace(backup)
            candidate.replace(target)
            missing = [name for name in required
                       if not (target / name).exists()]
            if missing:
                raise RuntimeError(t(
                    "runtimes.archive_missing_files",
                    files=", ".join(missing),
                ))
        except Exception:
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if backup.exists():
                backup.replace(target)
            raise
        else:
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)

    # -- yonetilen Node kurulumu (kullanici bagimlilik kurmasin) -----------------
    @staticmethod
    def latest_node_for_major(major: int) -> str:
        """nodejs.org dist'ten verilen major'in EN GUNCEL surumu ('v22.x.y').

        Task 6: belirli bir Node major'i (or. engines.node '>=20 <23' icin 22)
        versiyonlu dizine kurmak icin surumu cozer."""
        import json
        from .. import net
        with net.urlopen_robust("https://nodejs.org/dist/index.json",
                                timeout=20) as resp:
            releases = json.loads(resp.read())
        prefix = f"v{int(major)}."
        for rel in releases:                     # yeniden eskiye sirali
            ver = str(rel.get("version", ""))
            if ver.startswith(prefix):
                return ver
        return ""

    def install_node(self, version: str | None = None, *,
                     major: int | None = None) -> dict[str, str]:
        """Resmi nodejs.org dagitimini runtimes/node altina indirip acar.

        Surum dinamiktir: guncel LTS sorgulanir (Guncelle butonu da ayni
        yoldan en guncel LTS'i kurar). Guncel surum bilgisi alinamazsa eski
        bir fallback kurup sonra guncelleme istemek yerine islem durdurulur.

        major verilirse o major'in en guncel surumu runtimes/node/v<major>/
        altina kurulur (varsayilan runtimes/node/ yerine; Task 6 coklu Node).
        """
        import zipfile
        import tarfile

        from .. import net

        plat = {"win32": ("win", "zip"),
                "darwin": ("darwin", "tar.gz"),
                "linux": ("linux", "tar.xz")}.get(sys.platform)
        if plat is None:
            raise RuntimeError(t(
                "common.unsupported_platform", platform=sys.platform))
        os_token, ext = plat
        # CPU mimarisine gore dogru asset (eskiden hep x64'tu -> ARM cihazlar
        # calismayan binary aliyordu). node asset etiketi: win-x64/darwin-arm64...
        arch = f"{os_token}-{_NODE_ARCH[detect_arch()]}"
        if version:
            version = version.strip()
            if version and not version.startswith("v"):
                version = "v" + version
        elif major is not None:
            try:
                version = self.latest_node_for_major(major)
            except Exception:
                version = ""
        else:
            try:
                version = self.latest_node_lts()
            except Exception:
                version = ""
        if not version:
            raise RuntimeError(t(
                "runtimes.latest_unavailable", runtime="Node.js"))
        base = f"node-{version}-{arch}"
        url = f"https://nodejs.org/dist/{version}/{base}.{ext}"

        target = (paths.runtimes_root() / "node" / f"v{int(major)}"
                  if major is not None
                  else paths.runtimes_root() / "node")
        # hedef kok kurulumdan ONCE dogrulanir (ag/OneDrive/reparse
        # sinifi sorunlar indirmeden once net hata verir); indirme+cikarma
        # hedefle AYNI kokteki .staging altinda yapilir ki aktivasyondaki
        # os.replace atomik kalsin (farkli disk/volume EXDEV riski yok).
        _validation.validate_runtime_path(target.parent,
                                          purpose="Node.js kurulumu")
        staging = paths.resolver().runtime_staging_dir("node")
        staging.mkdir(parents=True, exist_ok=True)
        archive = staging / f"{base}.{ext}"
        # net.download TLS'i varsayilan/Windows sertifika deposuyla dogrular;
        # dogrulama basarisizsa indirme fail-closed durur.
        net.download(url, archive)

        extract_root = staging / "extract"
        try:
            if ext == "zip":
                with zipfile.ZipFile(archive) as zf:
                    _safe_extract_zip(zf, extract_root)
            else:
                with tarfile.open(archive) as tf:
                    _safe_extract_tar(tf, extract_root)
            entries = list(extract_root.iterdir())
            if len(entries) != 1 or not entries[0].is_dir():
                raise RuntimeError(t("runtimes.archive_layout"))
            required = (
                ("node.exe", "npm.cmd", "npx.cmd")
                if sys.platform == "win32"
                else ("bin/node", "bin/npm", "bin/npx")
            )
            self._activate_runtime_dir(entries[0], target, required)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.rescan()
        if major is not None:
            node = self._node_versions.get(int(major), "")
            if not node:
                raise RuntimeError(t(
                    "runtimes.activation_no_executable", runtime="Node"))
            return {"node": node, "npx": self._sibling_npx(node)}
        if not self._found.get("node") or not self._found.get("npx"):
            raise RuntimeError(t(
                "runtimes.activation_no_executable", runtime="Node"))
        return {"node": self._found.get("node", ""),
                "npx": self._found.get("npx", "")}

    # -- yonetilen uv/uvx kurulumu ------------------------------------------------
    def install_uv(self) -> dict[str, str]:
        """Resmi astral-sh/uv dagitimini runtimes/uv altina indirip acar.

        uvx, pip kurulumu gerektirmeyen Python tabanli MCP'leri calistirmak
        icin kullanilir; sisteme dokunulmaz (tek dizin ilkesi).
        """
        import tarfile
        import zipfile

        from .. import net

        # uv asset'leri x86_64/aarch64 etiketi kullanir. ESKI HARITA HATALIYDI:
        # darwin SABIT aarch64'tu (Intel Mac yanlis binary aliyordu), win/linux
        # sabit x86_64'tu (ARM yanlis). Mimari artik detect_arch ile secilir.
        uv_arch = _UV_ARCH[detect_arch()]
        plat = {
            "win32": (f"uv-{uv_arch}-pc-windows-msvc.zip", "zip"),
            "darwin": (f"uv-{uv_arch}-apple-darwin.tar.gz", "tar"),
            "linux": (f"uv-{uv_arch}-unknown-linux-gnu.tar.gz", "tar"),
        }.get(sys.platform)
        if plat is None:
            raise RuntimeError(t(
                "common.unsupported_platform", platform=sys.platform))
        asset, kind = plat
        url = ("https://github.com/astral-sh/uv/releases/latest/download/"
               + asset)

        target = paths.runtimes_root() / "uv"
        # hedef dogrulanir; arsiv/cikarma/aday hedefle AYNI kokteki
        # .staging altinda (aktivasyon os.replace'i atomik kalir).
        _validation.validate_runtime_path(target.parent,
                                          purpose="uv kurulumu")
        staging = paths.resolver().runtime_staging_dir("uv")
        staging.mkdir(parents=True, exist_ok=True)
        archive = staging / asset
        net.download(url, archive)

        extract_root = staging / "extract"
        candidate = staging / "candidate"
        candidate.mkdir(parents=True, exist_ok=False)
        try:
            if kind == "zip":
                with zipfile.ZipFile(archive) as zf:
                    _safe_extract_zip(zf, extract_root)
            else:
                with tarfile.open(archive) as tf:
                    _safe_extract_tar(tf, extract_root)

            names = {"uv", "uvx", "uv.exe", "uvx.exe"}
            for f in extract_root.rglob("*"):
                if f.is_file() and f.name in names:
                    dest = candidate / f.name
                    shutil.copy2(f, dest)
                    if sys.platform != "win32":
                        dest.chmod(dest.stat().st_mode | 0o111)
            required = (
                ("uv.exe", "uvx.exe")
                if sys.platform == "win32" else ("uv", "uvx")
            )
            self._activate_runtime_dir(candidate, target, required)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.rescan()
        if not self._found.get("uv") or not self._found.get("uvx"):
            raise RuntimeError(t(
                "runtimes.activation_no_executable", runtime="uv"))
        return {"uv": self._found.get("uv", ""),
                "uvx": self._found.get("uvx", "")}

    # -- pip venv kurulumu ------------------------------------------------------
    #: SADECE uv metadata'si alinamadiginda kullanilan stabil fallback minor.
    #: Birincil yol latest_stable_python (uv "python list", pre-release haric).
    #: Metadata yoksa cok eskiye dusmemek icin guncel-stabil tutulur.
    #: TEK tanim noktasi runtimes.versions.default_python_minor()'dur.
    @property
    def STABLE_PYTHON(self) -> tuple[int, int]:  # noqa: N802
        return _versions.default_python_minor()
    MIN_PACKAGE_PYTHON = (3, 10)
    #: Python surum uyumsuzlugunda (or. transitif bir bagimlilik en yeni
    #: Python'u desteklemiyor) bir alt minor'a inip yeniden deneme sayisi.
    #: 3.14 -> 3.10 araligini kapsayacak kadar.
    MAX_PYTHON_FALLBACKS = 5

    @staticmethod
    def _incompatible_python_cap(output: str) -> tuple[int, int] | None:
        """uv ciktisinda Python SURUM uyumsuzlugu varsa izin verilen EN YUKSEK
        minor'u dondur; degilse None.

        Servis-bagimsiz: paket adina ozel kural YOK. Yalniz uv'nin uyumsuzluk
        imzasi ('requires Python' / 'incompatible' / 'no solution') ve
        bildirdigi '<X.Y' (haric) ust sinirlari okunur. Birden cok ust sinir
        varsa en kisitlayici (en dusuk) olan esas alinir; izin verilen en
        yuksek minor (ust - 1) dondurulur. Boylece transitif bir bagimligin
        Python tavani (ust paket metadata'sinda GORUNMEYEN) otomatik kesfedilir.
        """
        import re as _re
        low = output.lower()
        if ("requires python" not in low
                and "incompatib" not in low
                and "no solution" not in low):
            return None
        caps = _re.findall(r"<\s*(\d+)\.(\d+)", output)
        if not caps:
            return None
        hi = min((int(major), int(minor)) for major, minor in caps)
        if hi[1] <= 0:
            return None
        return (hi[0], hi[1] - 1)

    def _lower_python_for_incompatibility(
        self, log_file: Path, current: tuple[int, int]
    ) -> tuple[int, int] | None:
        """Son kurulum logundaki Python uyumsuzlugundan denenecek daha DUSUK
        uyumlu minor'u cikar; surum-disi hata, alt sinir tukenmesi ya da
        ilerleme yoksa None (sonsuz dongu onleme)."""
        try:
            text = Path(log_file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        cap = self._incompatible_python_cap(text[-8000:])
        if cap is None or cap < self.MIN_PACKAGE_PYTHON or cap >= current:
            return None
        return cap

    @staticmethod
    def parse_pypi_spec(package: str) -> dict[str, Any]:
        """pip paket spec'ini ayristir: name, extras, exact_version.

        ``pkg``, ``pkg[extra]``, ``pkg==1.2.3``, ``pkg[a,b]==1.2.3``,
        ``pkg>=1,<2`` desteklenir. ``exact_version`` yalniz tek bir ``==``
        kisitinda doldurulur (PyPI version-endpoint'i icin)."""
        import re as _re
        s = str(package).strip()
        m = _re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$",
                      s)
        if not m:
            return {"name": "", "extras": "", "exact_version": None}
        name = m.group(1)
        extras = (m.group(2) or "").strip()
        rest = (m.group(3) or "").split(";")[0].strip()  # marker'i at
        exact = None
        em = _re.fullmatch(r"==\s*([A-Za-z0-9][A-Za-z0-9.\-+!]*)", rest)
        if em:
            exact = em.group(1)
        return {"name": name, "extras": extras, "exact_version": exact}

    #: PyPI requires-python onbellegi: key = "name==exact" / "name"; deger =
    #: (aralik, monotonic_at). Ayni oturumda birden fazla pip MCP kurulumunda
    #: ayni paket icin tekrar PyPI sorgusu yapilmasin.
    _PYPI_RANGE_CACHE: dict[str, tuple[
        tuple[tuple[int, int] | None, tuple[int, int] | None], float]] = {}
    _PYPI_RANGE_TTL = 6 * 3600.0

    @classmethod
    def _package_python_range(
        cls, package: str,
    ) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """Paketin PyPI 'requires_python' araligi: (alt, ust-DAHIL-DEGIL).

        Servis-bagimsiz: paket adina ozel kural degil, PyPI metadata'sindaki
        requires-python okunur. ``==`` ile pinlenmis surumlerde O SURUME ait
        metadata (version endpoint) okunur; aksi halde latest paket metadata'si.
        Cevrimdisi/bilinmez durumda (None, None) -> kisitsiz. Sonuc TTL ile
        onbelleklenir (ayni paket icin tekrar PyPI round-trip'i onlenir)."""
        import json as _json
        import re as _re
        parsed = cls.parse_pypi_spec(package)
        base = parsed["name"]
        if not base:
            return (None, None)
        cache_key = f"{base}=={parsed['exact_version']}" \
            if parsed["exact_version"] else base
        now = time.monotonic()
        cached = cls._PYPI_RANGE_CACHE.get(cache_key)
        if cached is not None and now - cached[1] <= cls._PYPI_RANGE_TTL:
            return cached[0]
        version = parsed["exact_version"]
        url = (f"https://pypi.org/pypi/{base}/{version}/json" if version
               else f"https://pypi.org/pypi/{base}/json")
        try:
            from .. import net
            with net.urlopen_robust(url, timeout=8) as resp:
                info = _json.loads(resp.read()).get("info") or {}
            spec = info.get("requires_python") or ""
        except Exception:
            # Exact version metadata'si alinamadiysa latest'e dus (acik fallback).
            if version:
                logger.info("PyPI exact metadata yok (%s); latest'e dusuluyor",
                            package)
                try:
                    from .. import net
                    with net.urlopen_robust(
                            f"https://pypi.org/pypi/{base}/json",
                            timeout=8) as resp:
                        info = _json.loads(resp.read()).get("info") or {}
                    spec = info.get("requires_python") or ""
                except Exception:
                    return (None, None)
            else:
                return (None, None)
        lo: tuple[int, int] | None = None
        hi: tuple[int, int] | None = None   # haric (exclusive)
        for op, mj, mn in _re.findall(r"(>=|<=|>|<)\s*(\d+)\.(\d+)", spec):
            mj, mn = int(mj), int(mn)
            if op in (">=", ">"):
                v = (mj, mn + (1 if op == ">" else 0))
                lo = v if lo is None or v > lo else lo
            else:  # "<" / "<="  -> haric ust sinira cevir
                v = (mj, mn + (1 if op == "<=" else 0))
                hi = v if hi is None or v < hi else hi
        cls._PYPI_RANGE_CACHE[cache_key] = ((lo, hi), now)
        return (lo, hi)

    @staticmethod
    def _python_version(python: str) -> tuple[int, int] | None:
        try:
            result = subprocess.run(
                [python, "-c",
                 "import sys; print(f'{sys.version_info.major}."
                 "{sys.version_info.minor}')"],
                check=True, capture_output=True, text=True, timeout=20,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                               if sys.platform == "win32" else 0),
            )
            major, minor = result.stdout.strip().split(".", 1)
            return int(major), int(minor)
        except (AttributeError, OSError, ValueError,
                subprocess.SubprocessError):
            return None

    def _ensure_uv(self) -> str:
        uv = self.get("uv")
        if uv:
            return uv
        self.install_uv()
        uv = self.get("uv")
        if not uv:
            raise RuntimeError(t("runtimes.uv_install_failed"))
        return uv

    @staticmethod
    def _is_untrusted_mount_error(log_file: Path) -> bool:
        """Son kurulum logunda uv'nin venv Python'unu inceleyememe imzasi var
        mi? (Windows 'untrusted mount point / os error 448'.)

        Servis-bagimsiz: paket adina ozel kural YOK; yalniz uv'nin yorumlayici
        inceleme hatasinin imzasi okunur. Bu imza, hardlink link modu veya
        relocatable venv kaynaklidir; copy-mode + venv-pip fallback ile asilir.
        """
        try:
            text = Path(log_file).read_text(
                encoding="utf-8", errors="replace")[-8000:].lower()
        except OSError:
            return False
        return ("untrusted mount point" in text
                or "failed to inspect python interpreter" in text
                or "os error 448" in text)

    def _validate_venv_python(self, venv_py: Path, log, no_window) -> None:
        """Venv Python yorumlayicisi DOGRUDAN calisiyor mu? (uv'den bagimsiz.)

        `uv pip install` oncesi calistirilir: gecerse sorun yalniz uv'nin
        inceleme tarafindadir (venv-pip fallback ise yarar); gecmezse venv
        gercekten bozuktur ve net hata yukselir."""
        subprocess.run(
            [str(venv_py), "-c",
             "import sys; print(sys.executable); print(sys.version)"],
            check=True, stdout=log, stderr=log, timeout=60,
            creationflags=no_window,
        )

    def _pip_install_fallback(self, venv_py: Path, package: str,
                              log, no_window) -> None:
        """uv venv Python'u inceleyemiyor ama Python dogrudan calisiyorsa son
        care: venv'in KENDI pip'iyle kur (uv'yi tamamen baypas et).

        Bu yol yalniz venv Python dogrulamasi gectikten sonra (Python saglam)
        ve untrusted-mount imzasi goruldukten sonra denenir."""
        for cmd, timeout in (
            ([str(venv_py), "-m", "ensurepip", "--upgrade"], 300),
            ([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"], 300),
            ([str(venv_py), "-m", "pip", "install", "--upgrade", package], 600),
        ):
            subprocess.run(
                cmd, check=True, stdout=log, stderr=log, timeout=timeout,
                creationflags=no_window,
            )

    # -- uv-yasak isareti (os error 448 makineleri) --------------------------
    #: Junction gecisi engelli makinelerde uv HER yolda 448 uretir. Ilk 448'de
    #: bu KALICI isaret yazilir; sonraki pip kurulumlar uv'ye hic ugramadan
    #: uv'suz tam yolu kullanir (dogrudan CPython indirme + stdlib venv +
    #: venv pip). Isaret dosyasi runtime kokundedir (mod-farkindalikli,
    #: thread-guvenli, kalici).
    _UV_BLOCK_MARKER = ".uv-untrusted.json"

    def _uv_block_path(self) -> Path:
        return paths.resolver().runtime_root / self._UV_BLOCK_MARKER

    def _uv_blocked(self) -> bool:
        try:
            return self._uv_block_path().is_file()
        except OSError:
            return False

    def _mark_uv_blocked(self, reason: str) -> None:
        marker = self._uv_block_path()
        if marker.exists():
            return
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(json.dumps({
                "reason": reason, "ts": time.time(),
            }, ensure_ascii=False), encoding="utf-8")
            logger.warning(
                "uv bu makinede kalici olarak devre disi birakildi "
                "(untrusted mount point / os error 448): %s. Sonraki pip "
                "kurulumlari uv'suz tam yolu kullanacak.", reason)
        except OSError:
            pass

    def _target_python_no_uv(self, package: str) -> tuple[int, int]:
        """uv'ye SORMADAN hedef minor: varsayilan + paket araligi kelepcesi."""
        lo, hi = self._package_python_range(package)
        target = _versions.default_python_minor()
        if lo is not None and target < lo:
            target = lo
        if hi is not None and target >= hi:
            target = (hi[0], hi[1] - 1) if hi[1] > 0 else target
        return target

    def _install_pip_no_uv(self, mcp_root: Path, package: str,
                           log_file: Path) -> None:
        """uv'suz TAM pip kurulum yolu (kesin 448 cozumu).

        Yorumlayici: once araligi saglayan mevcut yonetilen/sistem Python;
        yoksa python-build-standalone'dan DOGRUDAN indirme (junction'siz).
        Venv: stdlib `-m venv`. Paket: ensurepip + venv pip. uv HIC cagrilmaz.
        SERVIS+SURUM-BAGIMSIZ: paket adi/surumune ozel dal yok."""
        from ..runtimes import python_fetch
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)
        venv_dir = mcp_root / "package" / "venv"
        with open(log_file, "a", encoding="utf-8") as log:
            log.write("[bilgi] uv bu makinede devre disi (untrusted mount "
                      "point isareti); uv'suz kurulum akisi kullaniliyor.\n")
            log.flush()
            target = self._target_python_no_uv(package)
            request = f"{target[0]}.{target[1]}"
            fallback = self._fallback_python_for(package, request)
            if fallback is not None:
                exe = fallback[1]
            else:
                exe = python_fetch.install_python_direct(request, log=log)
            self._stdlib_venv_rebuild(
                package, exe, venv_dir, log, no_window,
                reason="uv devre disi (untrusted mount point)")
            venv_py = venv_dir / ("Scripts/python.exe"
                                  if sys.platform == "win32" else "bin/python")
            self._validate_venv_python(venv_py, log, no_window)
            self._pip_install_fallback(venv_py, package, log, no_window)
            subprocess.run(
                [str(venv_py), "-m", "pip", "check"],
                check=True, stdout=log, stderr=log, timeout=120,
                creationflags=no_window,
            )
        self.rescan()

    def repair_pip_import_conflict(self, mcp_root: Path, package: str,
                                   log_file: Path, error_text: str) -> bool:
        """Probe import-kirilmasiyla dustuyse zaman-capali bagimlilik onarimi.

        MCP/surum-BAGIMSIZ (imza-tabanli): ust paketin yayinindan sonra cikan
        bir bagimlilik API kirdiginda sucluyu, ust paketin yayin tarihinde
        var olan surume indirger (bkz. runtimes/depfix.py). Venv'in KENDI
        pip'i kullanilir; uv'lu ve uv-yasak (448) makinelerde ayni yol.
        True = en az bir pin uygulandi (probe yeniden denenmeli)."""
        from ..runtimes import depfix
        venv_py = (mcp_root / "package" / "venv"
                   / ("Scripts/python.exe" if sys.platform == "win32"
                      else "bin/python"))
        if not venv_py.exists():
            return False
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)
        with open(log_file, "a", encoding="utf-8") as log:
            applied = depfix.repair_import_conflict(
                venv_py, package, error_text, log, no_window=no_window)
            if applied:
                log.write("[bilgi] Bagimlilik onarimi uygulandi: "
                          + ", ".join(applied)
                          + "; protokol dogrulamasi yeniden denenecek.\n")
        return bool(applied)

    def _fallback_python_for(self, package: str,
                             requested: str) -> tuple[str, str] | None:
        """uv yonetilen Python kurulumu Windows yol/mount (os error 448)
        sinifiyla coktugunde kurtarma adayi: paketin requires-python
        ARALIGINI saglayan MEVCUT bir yorumlayici sec.

        SURUM-BAGIMSIZ: istenen 3.12/3.13/3.14... fark etmez; once istenen
        minor'la birebir eslesen, yoksa araliktaki EN YENI yorumlayici.
        MCP-BAGIMSIZ: paket adina ozel kural yok, yalniz requires-python.
        Donen deger (surum, exe) ya da None (uygun aday yok -> hata surer)."""
        from ..runtimes import python as pyres
        want = _versions.parse_version(str(requested))
        want_minor = ((want[0], want[1] if len(want) > 1 else 0)
                      if want else None)
        try:
            lo, hi = self._package_python_range(package)
        except Exception:
            lo, hi = (None, None)
        in_range: list[tuple[tuple[int, int], str, str]] = []
        for version, exe in (pyres.scan_managed_pythons()
                             + pyres.scan_system_pythons()):
            v = _versions.parse_version(version)
            if v is None:
                continue
            minor = (v[0], v[1] if len(v) > 1 else 0)
            if not _versions.python_in_range(minor, lo, hi):
                continue
            if want_minor is not None and minor == want_minor:
                return version, exe        # istenen minor zaten mevcut
            in_range.append((minor, version, exe))
        if in_range:
            in_range.sort(key=lambda item: item[0], reverse=True)
            _, version, exe = in_range[0]
            return version, exe
        return None

    def _create_uv_venv(self, mcp_root: Path, venv_dir: Path,
                        package: str, python_request: str,
                        install_python: bool, log,
                        log_file: Path) -> None:
        """Venv'i NIHAI yolda (relocatable DEGIL) olustur ve paketi kur.

        Installer paketi son data-root altina kurar ve staging'den TASIMAZ;
        bu yuzden venv'in tasinabilir olmasina gerek yoktur. `--relocatable`
        Windows'ta uv'nin yorumlayiciyi inceleyememesine ('untrusted mount
        point') yol acabildiginden kullanilmaz. uv yine de inceleyemezse
        (copy link modu + venv dogrulamasina ragmen) venv'in kendi pip'ine
        duser. Servis-bagimsiz: tum pip MCP'leri icin gecerli."""
        uv = self._ensure_uv()
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)
        if install_python:
            # Eksik yorumlayiciyi ONCE kalici yonetilen dizine kur (uv venv'in
            # gecici cache indirmesine birakma). Yol/mount (os error 448)
            # sinifi hata TIPLI yakalanir ve HERHANGI bir surum icin bir kez
            # temiz yeniden denenir; O DA basarisizsa kurulumdan VAZGECMEK
            # yerine paketin requires-python araligini saglayan MEVCUT
            # yonetilen/sistem yorumlayiciya dusulur (surum-bagimsiz
            # fallback — 3.12/3.13/3.14 hepsi ayni kural, MCP'ye ozel kural
            # YOK).
            try:
                uvtool.run_uv_python_install(python_request, log=log,
                                             uv_exe=uv)
            except UvUntrustedMountError:
                log.write("[bilgi] uv python kurulumunda Windows yol/mount "
                          "hatasi (os error 448 sinifi); guvenli yollarla "
                          "yeniden deneniyor.\n")
                log.flush()
                try:
                    uvtool.run_uv_python_install(python_request, log=log,
                                                 uv_exe=uv)
                except UvUntrustedMountError as exc:
                    self._mark_uv_blocked(f"python install: {exc}")
                    fallback = self._fallback_python_for(package,
                                                         python_request)
                    if fallback is None:
                        # Mevcut yorumlayici yok: uv'suz DOGRUDAN indir
                        # (junction'siz) — kurulum vazgecmez.
                        from ..runtimes import python_fetch
                        fb_exe = python_fetch.install_python_direct(
                            str(python_request), log=log)
                        fb_version = str(python_request)
                    else:
                        fb_version, fb_exe = fallback
                    log.write(
                        f"[bilgi] Yonetilen Python {python_request} bu diske "
                        "kurulamadi (untrusted mount point); paketin surum "
                        f"araligini saglayan mevcut yorumlayici kullanilacak: "
                        f"{fb_version} ({fb_exe}).\n")
                    log.flush()
                    python_request = fb_exe
        # Her denemede venv'i SIFIRDAN olustur (relocatable DEGIL, nihai yol).
        # uv venv'in kendisi de yol/mount hatasi verebilir: bu durumda uv
        # tamamen BAYPAS edilir ve venv, cozulen yorumlayicinin stdlib
        # `-m venv` modulunle olusturulur (surum/paket bagimsiz kurtarma).
        use_venv_pip = False
        try:
            uvtool.run_uv_venv(venv_dir, python_request, log=log, uv_exe=uv)
        except UvUntrustedMountError as exc:
            self._mark_uv_blocked(f"uv venv: {exc}")
            python_request = self._stdlib_venv_rebuild(
                package, python_request, venv_dir, log, no_window,
                reason="uv venv Windows yol/mount hatasi verdi")
            use_venv_pip = True
        venv_py = venv_dir / ("Scripts/python.exe"
                              if sys.platform == "win32" else "bin/python")
        # Yorumlayiciyi uv'den BAGIMSIZ dogrula: install asagida untrusted-mount
        # ile patlarsa, sorunun venv Python'unda mi yoksa yalniz uv'nin inceleme
        # tarafinda mi oldugunu kesin bilelim (fallback'i guvenle secelim).
        venv_python_ok = True
        try:
            self._validate_venv_python(venv_py, log, no_window)
        except subprocess.SubprocessError:
            venv_python_ok = False
        if not venv_python_ok:
            # uv venv "basarili" gorundu ama urettigi trampoline python.exe
            # CALISMIYOR ("uv trampoline failed to spawn ... os error 2" /
            # inceleme os error 448). Bilinen Windows sinifi: junction/cloud-
            # filter gecisi kirik makinelerde uv trampoline'leri komple
            # calismaz (astral-sh/uv#19616 sinifi). Kurtarma: venv'i GERCEK
            # yorumlayiciyla stdlib `-m venv` olarak yeniden kur (trampoline
            # yok, kopya python.exe) ve pip'i venv icinden kullan.
            self._mark_uv_blocked("uv venv trampoline calismadi")
            python_request = self._stdlib_venv_rebuild(
                package, python_request, venv_dir, log, no_window,
                reason="uv venv trampoline yorumlayicisi calismadi")
            self._validate_venv_python(venv_py, log, no_window)
            venv_python_ok = True
            use_venv_pip = True
        # Venv yorumlayicisi ISTENEN surum mu? (yanlis surumle aktivasyon yok)
        self._assert_venv_matches_request(venv_py, python_request, no_window)
        if use_venv_pip:
            # uv bu makinede venv yolunu isleyemiyor; pip asamasinda uv'yi hic
            # deneme (ayni 448 doner) — dogrudan venv pip + pip check.
            self._pip_install_fallback(venv_py, package, log, no_window)
            subprocess.run(
                [str(venv_py), "-m", "pip", "check"],
                check=True, stdout=log, stderr=log, timeout=120,
                creationflags=no_window,
            )
            return
        try:
            uvtool.run_uv_pip_install(venv_py, package, log=log, uv_exe=uv)
        except UvError as exc:
            # uv venv Python'u inceleyemiyor ama Python dogrudan calisiyorsa
            # (untrusted mount) venv pip'iyle kur. Aksi halde gercek hata.
            untrusted = (isinstance(exc, UvUntrustedMountError)
                         or self._is_untrusted_mount_error(log_file))
            if sys.platform == "win32" and venv_python_ok and untrusted:
                self._mark_uv_blocked("uv pip install untrusted mount")
                log.write("[bilgi] uv venv Python'unu inceleyemedi (untrusted "
                          "mount point); venv'in kendi pip'i ile yeniden "
                          "deneniyor.\n")
                log.flush()
                self._pip_install_fallback(venv_py, package, log, no_window)
            else:
                raise
        try:
            uvtool.run_uv_pip_check(venv_py, log=log, uv_exe=uv)
        except UvError as exc:
            # uv check de venv'i inceleyemiyorsa (kurulum venv-pip ile yapildi)
            # venv'in kendi pip check'ine dus; degilse gercek bagimlilik catismasi.
            untrusted = (isinstance(exc, UvUntrustedMountError)
                         or self._is_untrusted_mount_error(log_file))
            if sys.platform == "win32" and untrusted:
                subprocess.run(
                    [str(venv_py), "-m", "pip", "check"],
                    check=True, stdout=log, stderr=log, timeout=120,
                    creationflags=no_window,
                )
            else:
                raise

    def _stdlib_venv_rebuild(self, package: str, python_request: str,
                             venv_dir: Path, log, no_window,
                             *, reason: str) -> str:
        """uv baypasi: venv'i GERCEK yorumlayicinin stdlib `-m venv`'iyle kur.

        Trampoline icermeyen kopya python.exe uretir; junction/cloud-filter
        gecisi kirik (os error 448 sinifi) makinelerde de calisir. Donen deger
        kullanilan yorumlayici yolu (python_request exe degilse paket
        araligini saglayan fallback secilir; aday yoksa RuntimeError)."""
        exe = (str(python_request)
               if Path(str(python_request)).exists() else None)
        if exe is None:
            fallback = self._fallback_python_for(package, python_request)
            exe = fallback[1] if fallback else None
        if exe is None:
            # Son care: uv'suz DOGRUDAN CPython indir (junction'siz) —
            # makinede hic uygun yorumlayici olmasa bile kurulum vazgecmez.
            from ..runtimes import python_fetch
            want = _versions.parse_version(str(python_request))
            version = (str(python_request) if want is not None
                       else "%d.%d" % _versions.default_python_minor())
            exe = python_fetch.install_python_direct(version, log=log)
        log.write(f"[bilgi] {reason}; venv stdlib ile yeniden olusturuluyor: "
                  f"{exe} -m venv (uv baypas).\n")
        log.flush()
        if venv_dir.exists():
            shutil.rmtree(venv_dir, ignore_errors=True)
        subprocess.run([exe, "-m", "venv", str(venv_dir)],
                       check=True, stdout=log, stderr=log, timeout=300,
                       creationflags=no_window)
        return exe

    @staticmethod
    def _assert_venv_matches_request(venv_py: Path, python_request: str,
                                     no_window: int) -> None:
        """Venv yorumlayici surumu, istenen surum/yol ile uyusmali
        ('wrong Python version' aktivasyon oncesi reddedilir).

        ``python_request`` bir surum ('3.12') ya da yorumlayici YOLU olabilir;
        yol verildiyse surum karsilastirmasi atlanir (ayni yorumlayicidir)."""
        want = _versions.parse_version(python_request)
        if want is None or Path(str(python_request)).exists():
            return
        try:
            proc = subprocess.run(
                [str(venv_py), "-c",
                 "import sys;print('%d.%d.%d' % sys.version_info[:3])"],
                capture_output=True, text=True, timeout=30,
                creationflags=no_window)
            got = _versions.parse_version(proc.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            return                      # dogrulama zaten ayri adimda yapildi
        if got is not None and got[:len(want)] != want:
            raise RuntimeError(
                f"Venv Python surumu uyusmuyor: istenen {python_request}, "
                f"kurulan {'.'.join(map(str, got))}. Venv aktive edilmedi.")

    def create_venv_and_install(self, mcp_root: Path, package: str,
                                log_file: Path) -> None:
        if self._uv_blocked():
            # Bu makine daha once 448 uretti: uv'ye HIC ugramadan uv'suz tam
            # yol (dogrudan CPython + stdlib venv + venv pip). Kesin cozum.
            self._install_pip_no_uv(mcp_root, package, log_file)
            return
        python = self.get("python")
        venv_dir = mcp_root / "package" / "venv"
        with open(log_file, "a", encoding="utf-8") as log:
            # Hedef = uv'nin EN GUNCEL stabil Python'u (paketin requires-python
            # araligiyla sinirlanmis). uv'yi ONCE hazirla ki 'en guncel'
            # sorgusu calissin (ilk pip kurulumunda uv henuz kurulu olmayabilir).
            try:
                self._ensure_uv()
            except Exception:
                logger.debug("uv hazirlanamadi; STABLE Python'a dusulecek",
                             exc_info=True)
            target = self._target_python(package)
            system_version = self._python_version(python) if python else None
            tried: set[tuple[int, int]] = set()
            last_exc: BaseException | None = None
            # SERVIS-BAGIMSIZ Python surum geri-dususu: ust paket metadata'si
            # tum (transitif) bagimliliklarin Python tavanini gostermez. uv
            # kurulum/dogrulama bir surum uyumsuzluguyla patlarsa, bildirilen
            # '<X.Y' tavanindan izin verilen en yuksek minor'a inip yeniden
            # dene. Paket adina ozel kural yok; tum pip MCP'leri icin gecerli.
            for _attempt in range(self.MAX_PYTHON_FALLBACKS):
                if target in tried:
                    break
                tried.add(target)
                # Sistem Python'u ANCAK zaten hedef minor ise yeniden kullan;
                # aksi halde yonetilen hedefi indir/kullan.
                if system_version is not None and system_version == target:
                    request = str(python)
                    install_python = False
                else:
                    request = f"{target[0]}.{target[1]}"
                    install_python = True
                    log.write(
                        f"[bilgi] Python {target[0]}.{target[1]} hedefleniyor "
                        f"(sistem={system_version}); yonetilen surum "
                        "kullaniliyor.\n"
                    )
                    log.flush()
                # Her denemede venv'i SIFIRDAN kur: onceki (uyumsuz) yorumlayici
                # kalintisi yeni kuruluma karismasin.
                if venv_dir.exists():
                    shutil.rmtree(venv_dir, ignore_errors=True)
                try:
                    self._create_uv_venv(
                        mcp_root, venv_dir, package, request,
                        install_python, log, log_file,
                    )
                except (subprocess.CalledProcessError, UvError) as exc:
                    last_exc = exc
                    lower = self._lower_python_for_incompatibility(
                        log_file, target)
                    if lower is None:
                        # surum-disi gercek hata ya da inilecek minor kalmadi
                        raise
                    log.write(
                        f"[bilgi] Python {target[0]}.{target[1]} bir bagimlilik "
                        f"icin uyumsuz; {lower[0]}.{lower[1]} ile yeniden "
                        "deneniyor.\n"
                    )
                    log.flush()
                    target = lower
                    continue
                self.rescan()
                return
            if last_exc is not None:
                raise last_exc
