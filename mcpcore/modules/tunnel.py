"""Public Tunnel — yerel gateway icin istege bagli public adres.

Adapter mimarisi: saglayiciya kilitlenilmez. Ilk adapter'i
Cloudflare Quick Tunnel (cloudflared) — secim gerekceleri:
  ucretsiz + hesap gerektirmez + tek binary + Win/macOS/Linux +
  cikti icinden dinamik URL okunabilir + tek komutla kapanir.
ngrok (hesap ister), localtunnel (npm bagimliligi) alternatif olarak
ayni arayuzle eklenebilir.

Guvenlik ilkeleri: varsayilan KAPALI; kullanici acikca acar; URL UI'da
gosterilir; tek tikla kapanir.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import shutil
import stat
import sys
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any

from .. import net, paths
from ..i18n import t
from ..module import CoreModule, Health
from .state import StateModule

logger = logging.getLogger("mcpcore.tunnel")

# penceresiz uygulamada tunel binary'leri konsol acmasin
import subprocess as _subprocess  # noqa: E402
NO_WINDOW = (getattr(_subprocess, "CREATE_NO_WINDOW", 0)
             if sys.platform == "win32" else 0)

# binary_path() durum (status) sorgularinda sik cagrilir; PATH'i tarayan
# shutil.which sonucu kisa sureli onbageklenir (TTL < kullanici tepkisi, bu
# yuzden indirme sonrasi manuel gecersizlestirme gerekmez).
_WHICH_TTL = 5.0
_which_cache: dict[str, tuple[float, str | None]] = {}
_MAX_CLOUDFLARED_BYTES = 200 * 1024 * 1024
_MAX_NGROK_ARCHIVE_BYTES = 100 * 1024 * 1024
_MAX_NGROK_BINARY_BYTES = 200 * 1024 * 1024


def _which_cached(name: str) -> str | None:
    now = time.monotonic()
    hit = _which_cache.get(name)
    if hit is not None and now - hit[0] < _WHICH_TTL:
        return hit[1]
    value = shutil.which(name)
    _which_cache[name] = (now, value)
    return value


def _tunnel_arch() -> str:
    """cloudflared/ngrok asset etiketi (amd64/arm64) — CPU mimarisine gore.
    Eskiden binary'ler hep amd64 indiriliyordu; ARM cihazlar calismayan binary
    aliyordu."""
    from .runtimes import detect_arch
    return {"x64": "amd64", "arm64": "arm64"}[detect_arch()]


def _normalize_hostname(value: str) -> str:
    """Sabit tunel hostname'ini komut satirina girmeden once dogrula."""
    raw = str(value or "").strip().rstrip(".")
    if raw.lower().startswith(("http://", "https://")):
        from urllib.parse import urlsplit
        parsed = urlsplit(raw)
        if (parsed.username or parsed.password or parsed.port
                or parsed.path not in ("", "/") or parsed.query
                or parsed.fragment):
            raise RuntimeError(t("tunnel.invalid_hostname"))
        raw = parsed.hostname or ""
    if any(ch.isspace() for ch in raw) or "/" in raw or "@" in raw:
        raise RuntimeError(t("tunnel.invalid_hostname"))
    try:
        ascii_name = raw.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise RuntimeError(t("tunnel.invalid_hostname")) from exc
    if len(ascii_name) > 253 or "." not in ascii_name:
        raise RuntimeError(t("tunnel.invalid_hostname"))
    try:
        ipaddress.ip_address(ascii_name)
    except ValueError:
        pass
    else:
        raise RuntimeError(t("tunnel.invalid_hostname"))
    if any(not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
           for label in ascii_name.split(".")):
        raise RuntimeError(t("tunnel.invalid_hostname"))
    return ascii_name


def _copy_limited(source, output, max_bytes: int) -> None:
    written = 0
    while True:
        chunk = source.read(1024 * 1024)
        if not chunk:
            return
        written += len(chunk)
        if written > max_bytes:
            raise RuntimeError(t("tunnel.binary_too_large"))
        output.write(chunk)


class TunnelAdapter(ABC):
    adapter_id: str = ""
    display_name: str = ""

    @abstractmethod
    async def start_tunnel(self, local_port: int) -> str:
        """Tuneli baslat, public URL dondur."""

    @abstractmethod
    async def stop_tunnel(self) -> None: ...

    @abstractmethod
    def get_status(self) -> dict[str, Any]: ...

    @abstractmethod
    def binary_path(self) -> str | None: ...

    @abstractmethod
    def download(self) -> str: ...

    def get_limits(self) -> dict[str, Any]:
        return {}


class CloudflaredAdapter(TunnelAdapter):
    """Cloudflare tuneli — iki kip:

    * Quick Tunnel (varsayilan): hesapsiz, URL her aciliste degisir.
    * Named Tunnel (token + hostname verilirse): SABIT URL — Zero Trust
      panelinde olusturulan tunnel'in token'iyla calisir; URL paneldeki
      Public Hostname'dir (paneldeki service adresi gateway portuna
      isaret etmelidir, or. http://localhost:8787).
    """

    adapter_id = "cloudflared"
    display_name = "Cloudflare Tunnel"

    _URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
    _REGISTERED_RE = re.compile(r"Registered tunnel connection", re.I)
    # asset adindaki {arch} download()'ta CPU mimarisiyle (amd64/arm64) doldurulur.
    _DOWNLOADS = {
        "win32": ("cloudflared-windows-{arch}.exe", "cloudflared.exe"),
        "linux": ("cloudflared-linux-{arch}", "cloudflared"),
        "darwin": ("cloudflared-darwin-{arch}.tgz", "cloudflared"),
    }

    def __init__(self, token: str = "", hostname: str = ""):
        self.token = token        # Zero Trust > Tunnels > token (sabit URL)
        self.hostname = hostname  # paneldeki Public Hostname
        self.process: asyncio.subprocess.Process | None = None
        self.public_url: str = ""
        self._log_task: asyncio.Task | None = None
        self._job = None  # Job Object: uygulama olse bile tunel olur

    # -- binary yonetimi (tek dizin ilkesi: runtimes/binaries) -------------------
    def binary_path(self) -> str | None:
        managed = paths.runtimes_root() / "binaries"
        name = self._DOWNLOADS.get(sys.platform,
                                   self._DOWNLOADS["linux"])[1]
        local = managed / name
        if local.exists():
            return str(local)
        return _which_cached("cloudflared")

    def download(self) -> str:
        """cloudflared'i resmi GitHub release'inden yonetilen dizine indir."""
        asset, target_name = self._DOWNLOADS.get(
            sys.platform, self._DOWNLOADS["linux"])
        asset = asset.format(arch=_tunnel_arch())
        if asset.endswith(".tgz"):
            raise RuntimeError(t("tunnel.macos_cloudflared"))
        url = ("https://github.com/cloudflare/cloudflared/releases/"
               f"latest/download/{asset}")
        target = paths.runtimes_root() / "binaries" / target_name
        logger.info("cloudflared indiriliyor: %s", url)
        net.download(url, target, timeout=300,
                     max_bytes=_MAX_CLOUDFLARED_BYTES)
        if sys.platform != "win32":
            target.chmod(target.stat().st_mode | stat.S_IEXEC)
        return str(target)

    # -- tunel ----------------------------------------------------------------
    async def start_tunnel(self, local_port: int) -> str:
        binary = self.binary_path()
        if not binary:
            raise RuntimeError(t(
                "tunnel.binary_missing",
                name="cloudflared",
                size="~60 MB",
            ))
        from .runtime import _job_create_for, _sweep_by_path
        # onceki calistirmadan yetim kalan tunel sureclerini supur
        await asyncio.to_thread(_sweep_by_path, binary)
        if self.token:
            # Named Tunnel: SABIT URL. Yonlendirme (hostname -> local port)
            # Cloudflare panelinde tanimlidir; hostname'siz token anlamsiz.
            host = _normalize_hostname(self.hostname)
            if not host:
                raise RuntimeError(t("tunnel.cloudflare_hostname"))
            cmd = [binary, "tunnel", "--no-autoupdate", "run",
                   "--token", self.token]
        else:
            host = ""
            cmd = [binary, "tunnel", "--url",
                   f"http://127.0.0.1:{local_port}", "--no-autoupdate"]
        self.process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=NO_WINDOW)
        self._job = _job_create_for(self.process.pid)
        # URL (quick) / kayit onayi (named) cloudflared loglarinda gecer
        try:
            url = await asyncio.wait_for(
                self._wait_url(expect_host=host), timeout=30)
        except BaseException:
            await _stop_tunnel_process(self)
            raise
        self.public_url = url
        self._log_task = asyncio.create_task(self._drain(),
                                             name="cloudflared-log")
        return url

    async def _wait_url(self, expect_host: str = "") -> str:
        assert self.process is not None and self.process.stdout is not None
        tail: list[str] = []
        while True:
            raw = await self.process.stdout.readline()
            if not raw:
                joined = " | ".join(tail[-4:])
                low = joined.lower()
                if "unauthorized" in low or "invalid token" in low \
                        or "failed to parse token" in low:
                    raise RuntimeError(t("tunnel.cloudflare_token"))
                raise RuntimeError(t(
                    "tunnel.unexpected_exit",
                    name="cloudflared",
                    output=(joined or t("tunnel.no_output"))[:400],
                ))
            line = raw.decode("utf-8", "replace").strip()
            if line:
                tail.append(line)
            if expect_host:
                # named tunnel: baglanti kaydi gorulunce sabit URL hazirdir
                if self._REGISTERED_RE.search(line):
                    return f"https://{expect_host}"
                continue
            match = self._URL_RE.search(line)
            if match:
                return match.group(0)

    async def _drain(self) -> None:
        try:
            assert self.process is not None and self.process.stdout is not None
            while await self.process.stdout.readline():
                pass
        except asyncio.CancelledError:
            pass

    async def stop_tunnel(self) -> None:
        await _stop_tunnel_process(self)

    def get_status(self) -> dict[str, Any]:
        running = self.process is not None and self.process.returncode is None
        return {"adapter": self.adapter_id, "running": running,
                "public_url": self.public_url if running else "",
                "binary": self.binary_path(),
                "stable": bool(self.token and self.hostname)}

    def get_limits(self) -> dict[str, Any]:
        if self.token and self.hostname:
            return {"note": f"Sabit URL: https://{self.hostname} — her "
                            "acilista ayni adres. Cloudflare panelindeki "
                            "Public Hostname'in service adresi gateway "
                            "portunuza isaret etmeli (or. "
                            "http://localhost:8787)."}
        return {"note": "Quick Tunnel: hesapsiz, URL her aciliste degisir. "
                        "SABIT URL icin Runtime Merkezi > Gelismis bolumune "
                        "Cloudflare Tunnel token + hostname girin "
                        "(Zero Trust > Tunnels) — ya da "
                        "saglayiciyi ngrok yapip ucretsiz statik alan "
                        "adinizi girin."}


async def _stop_tunnel_process(adapter) -> None:
    """Ortak tunel kapatma: log gorevi + surec + Job Object temizligi."""
    from .runtime import _job_kill
    log_task = adapter._log_task
    if log_task:
        log_task.cancel()
        try:
            await log_task
        except asyncio.CancelledError:
            pass
        adapter._log_task = None
    if adapter.process and adapter.process.returncode is None:
        if adapter._job is not None:
            _job_kill(adapter._job)
            adapter._job = None
        else:
            adapter.process.terminate()
        try:
            await asyncio.wait_for(adapter.process.wait(), timeout=5)
        except asyncio.TimeoutError:
            adapter.process.kill()
            await adapter.process.wait()
    elif adapter._job is not None:
        _job_kill(adapter._job)
        adapter._job = None
    adapter.process = None
    adapter.public_url = ""


class NgrokAdapter(TunnelAdapter):
    """ngrok v3 — sabit alan adi isteyenler icin alternatif.

    Ucretsiz katmanda authtoken zorunludur (dashboard.ngrok.com'dan alinir,
    Ayarlar ekranina girilir). Binary yonetilen dizine indirilebilir.
    """

    adapter_id = "ngrok"
    display_name = "ngrok"

    _URL_RE = re.compile(r"url=(https://[^\s\"]+)")
    # asset adindaki {arch} download()'ta CPU mimarisiyle (amd64/arm64) doldurulur.
    _DOWNLOADS = {
        "win32": ("ngrok-v3-stable-windows-{arch}.zip", "ngrok.exe"),
        "linux": ("ngrok-v3-stable-linux-{arch}.tgz", "ngrok"),
        "darwin": ("ngrok-v3-stable-darwin-{arch}.zip", "ngrok"),
    }
    _BASE_URL = "https://bin.equinox.io/c/bNyj1mQVY4c/"

    def __init__(self, authtoken: str = "", domain: str = ""):
        self.authtoken = authtoken
        self.domain = domain  # ucretsiz sabit alan adi (xxx.ngrok-free.app)
        self.process: asyncio.subprocess.Process | None = None
        self.public_url: str = ""
        self._log_task: asyncio.Task | None = None
        self._job = None  # Job Object: uygulama olse bile tunel olur

    def binary_path(self) -> str | None:
        asset, name = self._DOWNLOADS.get(sys.platform,
                                          self._DOWNLOADS["linux"])
        local = paths.runtimes_root() / "binaries" / name
        if local.exists():
            return str(local)
        return _which_cached("ngrok")

    def download(self) -> str:
        import tarfile
        import zipfile
        asset, target_name = self._DOWNLOADS.get(
            sys.platform, self._DOWNLOADS["linux"])
        asset = asset.format(arch=_tunnel_arch())
        url = self._BASE_URL + asset
        downloads = paths.home() / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        archive = downloads / asset
        logger.info("ngrok indiriliyor: %s", url)
        net.download(url, archive, timeout=300,
                     max_bytes=_MAX_NGROK_ARCHIVE_BYTES)
        target_dir = paths.runtimes_root() / "binaries"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / target_name
        temporary = target.with_name(f".{target.name}.extract.tmp")
        try:
            if asset.endswith(".zip"):
                with zipfile.ZipFile(archive) as zf:
                    info = zf.getinfo(target_name)
                    mode = (info.external_attr >> 16) & 0xFFFF
                    if (stat.S_ISLNK(mode) or info.is_dir()
                            or info.file_size > _MAX_NGROK_BINARY_BYTES):
                        raise RuntimeError("ngrok arsivindeki binary gecersiz")
                    with zf.open(info) as zip_source, open(
                            temporary, "wb") as output:
                        _copy_limited(zip_source, output,
                                      _MAX_NGROK_BINARY_BYTES)
            else:
                with tarfile.open(archive) as tf:
                    member = tf.getmember(target_name)
                    if (not member.isfile()
                            or member.size > _MAX_NGROK_BINARY_BYTES):
                        raise RuntimeError("ngrok arsivindeki binary gecersiz")
                    tar_source = tf.extractfile(member)
                    if tar_source is None:
                        raise RuntimeError("ngrok binary arsivden okunamadi")
                    with tar_source, open(temporary, "wb") as output:
                        _copy_limited(tar_source, output,
                                      _MAX_NGROK_BINARY_BYTES)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
            archive.unlink(missing_ok=True)
        if sys.platform != "win32":
            target.chmod(target.stat().st_mode | stat.S_IEXEC)
        return str(target)

    async def start_tunnel(self, local_port: int) -> str:
        binary = self.binary_path()
        if not binary:
            raise RuntimeError(t(
                "tunnel.binary_missing",
                name="ngrok",
                size="~10 MB",
            ))
        if not self.authtoken:
            raise RuntimeError(t("tunnel.ngrok_token_required"))
        from .runtime import _job_create_for, _sweep_by_path
        # onceki calistirmadan yetim kalan ngrok'u supur: ucretsiz planda
        # 1 eszamanli oturum vardir; yetim varken yenisi ANINDA kapanir
        await asyncio.to_thread(_sweep_by_path, binary)
        cmd = [binary, "http", str(local_port),
               "--authtoken", self.authtoken,
               "--log", "stdout", "--log-format", "logfmt"]
        # sabit alan adi verilmisse SABIT URL: her acilista ayni adres
        # (ngrok ucretsiz plan 1 statik domain verir: dashboard > Domains)
        if self.domain:
            dom = _normalize_hostname(self.domain)
            cmd += ["--url", f"https://{dom}"]
        self.process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=NO_WINDOW)
        self._job = _job_create_for(self.process.pid)
        try:
            url = await asyncio.wait_for(self._wait_url(), timeout=30)
        except BaseException:
            await _stop_tunnel_process(self)
            raise
        self.public_url = url
        self._log_task = asyncio.create_task(self._drain(), name="ngrok-log")
        return url

    async def _wait_url(self) -> str:
        assert self.process is not None and self.process.stdout is not None
        tail: list[str] = []
        while True:
            raw = await self.process.stdout.readline()
            if not raw:
                joined = " | ".join(tail[-5:])
                if "ERR_NGROK_108" in joined or "simultaneous" in joined:
                    raise RuntimeError(t("tunnel.ngrok_session_limit"))
                if "ERR_NGROK_105" in joined or "ERR_NGROK_107" in joined \
                        or "authentication failed" in joined.lower():
                    raise RuntimeError(t("tunnel.ngrok_token"))
                if ("ERR_NGROK_3200" in joined or "not found" in joined.lower()
                        or "ERR_NGROK_8002" in joined or "domain" in joined.lower()):
                    raise RuntimeError(t("tunnel.ngrok_domain"))
                raise RuntimeError(t(
                    "tunnel.unexpected_exit",
                    name="ngrok",
                    output=(joined or t("tunnel.no_output"))[:400],
                ))
            line = raw.decode("utf-8", "replace").strip()
            if line:
                tail.append(line)
            match = self._URL_RE.search(line)
            if match and "ngrok" in match.group(1):
                return match.group(1)

    async def _drain(self) -> None:
        try:
            assert self.process is not None and self.process.stdout is not None
            while await self.process.stdout.readline():
                pass
        except asyncio.CancelledError:
            pass

    async def stop_tunnel(self) -> None:
        await _stop_tunnel_process(self)

    def get_status(self) -> dict[str, Any]:
        running = self.process is not None and self.process.returncode is None
        return {"adapter": self.adapter_id, "running": running,
                "public_url": self.public_url if running else "",
                "binary": self.binary_path(),
                "needs_token": not self.authtoken,
                "stable": bool(self.domain)}

    def get_limits(self) -> dict[str, Any]:
        if self.domain:
            return {"note": f"Sabit URL: https://{self.domain} — her acilista "
                            "ayni adres. (ngrok free: 1 eszamanli tunel.)"}
        return {"note": "ngrok free: 1 eszamanli tunel. SABIT URL icin "
                        "dashboard.ngrok.com > Domains'ten ucretsiz statik "
                        "alan adinizi alip Runtime Merkezi > Gelismis "
                        "bolumune girin."}


class TunnelModule(CoreModule):
    name = "tunnel"
    requires = ("state",)

    def __init__(self):
        super().__init__()
        self.adapters: dict[str, TunnelAdapter] = {
            "cloudflared": CloudflaredAdapter(),
            "ngrok": NgrokAdapter(),
        }
        self._operation_lock = asyncio.Lock()

    async def start(self) -> None:
        # varsayilan kapali; ayarlardan token/saglayici yukle.
        # onceki calistirmadan bayat public URL kalmis olabilir (tunel artik
        # kapali) — temizle ki UI/AI yanlis host gostermesin. Erisim ANAHTARI
        # ise KALICI tutulur (URL'in degismeyen guvenlik parcasi).
        self._refresh_settings()
        self._save_url("")

    async def stop(self) -> None:
        for adapter in self.adapters.values():
            await adapter.stop_tunnel()
        self._save_url("")

    async def health(self) -> Health:
        return Health(data=self._active().get_status())

    def _refresh_settings(self) -> None:
        state = self.kernel.get_module("state", StateModule)
        ngrok = self.adapters["ngrok"]
        assert isinstance(ngrok, NgrokAdapter)
        ngrok.authtoken = state.get("settings", "ngrok_authtoken", "") or ""
        ngrok.domain = state.get("settings", "ngrok_domain", "") or ""
        cf = self.adapters["cloudflared"]
        assert isinstance(cf, CloudflaredAdapter)
        cf.token = state.get("settings", "cloudflared_token", "") or ""
        cf.hostname = state.get("settings", "cloudflared_hostname", "") or ""

    def _provider_id(self) -> str:
        state = self.kernel.get_module("state", StateModule)
        pid = state.get("settings", "tunnel_provider", "cloudflared")
        return pid if pid in self.adapters else "cloudflared"

    def _active(self) -> TunnelAdapter:
        return self.adapters[self._provider_id()]

    def set_provider(self, provider: str) -> None:
        if provider not in self.adapters:
            raise RuntimeError(t(
                "common.unknown_provider", provider=provider))
        state = self.kernel.get_module("state", StateModule)
        state.set("settings", "tunnel_provider", provider)

    def _save_url(self, url: str) -> None:
        state = self.kernel.get_module("state", StateModule)
        state.set("settings", "public_url", url or None)

    async def open(self, local_port: int) -> dict[str, Any]:
        if (isinstance(local_port, bool) or not isinstance(local_port, int)
                or not 1 <= local_port <= 65535):
            raise ValueError(t("tunnel.invalid_port"))
        async with self._operation_lock:
            return await self._open_locked(local_port)

    async def _open_locked(self, local_port: int) -> dict[str, Any]:
        self._refresh_settings()
        adapter = self._active()
        # saglayici degistirilmis olabilir: digerlerinde acik tunel kalmasin
        # (tek public endpoint ilkesi; stop_tunnel kapali adapterde no-op)
        for other in self.adapters.values():
            if other is not adapter:
                await other.stop_tunnel()
        url = await adapter.start_tunnel(local_port)
        # guvenlik: public erisim anahtari KALICI — bir kez uretilir, sonraki
        # acilislarda AYNI kalir (URL'in degismeyen guvenlik parcasi). Boylece
        # sabit alan adi (ngrok) ile birlikte tam URL hic degismez.
        try:
            state = self.kernel.get_module("state", StateModule)
            access_key = state.get("settings", "public_access_key")
            if not access_key:
                access_key = uuid.uuid4().hex
                state.set("settings", "public_access_key", access_key)
            public_mcp = f"{url.rstrip('/')}/mcp?key={access_key}"
            self._save_url(public_mcp)
            await self.emit("tunnel.opened", {"url": url,
                                              "provider": adapter.adapter_id})
            return {"ok": True, "public_url": public_mcp,
                    **adapter.get_limits()}
        except BaseException:
            await adapter.stop_tunnel()
            try:
                self._save_url("")
            except Exception:
                logger.exception("Tunel hata temizliginde URL silinemedi")
            raise

    async def close(self) -> dict[str, Any]:
        # aktif saglayici kapatmadan once degistirilmis olabilir; hangi
        # adapter acik kaldiysa kapansin (kapali olanda no-op)
        async with self._operation_lock:
            for adapter in self.adapters.values():
                await adapter.stop_tunnel()
            self._save_url("")
            # erisim anahtari kalici: bir sonraki acilista ayni URL elde edilir
            await self.emit("tunnel.closed", {})
            return {"ok": True}

    def status(self) -> dict[str, Any]:
        self._refresh_settings()
        active = self._active()
        st = active.get_status()
        if st.get("running"):
            # anahtarli tam URL'i goster (adapter yalniz taban URL'i bilir)
            state = self.kernel.get_module("state", StateModule)
            st["public_url"] = state.get("settings", "public_url") or st["public_url"]
        return {**st,
                "provider": self._provider_id(),
                "providers": [{"id": a.adapter_id, "name": a.display_name,
                               "binary": a.binary_path() is not None
                               if hasattr(a, "binary_path") else True}
                              for a in self.adapters.values()],
                "limits": active.get_limits()}

    def public_smoke(self, st: dict[str, Any] | None = None) -> dict[str, Any]:
        """Public URL guvenlik/erisilebilirlik smoke testi.

        ChatGPT gibi remote MCP istemcileri onerilmeden ONCE: tunel acik +
        public URL var mi, public /mcp erisilebilir mi, public /api/* KAPALI mi.

        ``st`` (status()) cagiran tarafindan verilmelidir: status() SQLite'a
        dokunur ve SQLite baglantisi olusturuldugu (event loop) thread'e
        bagimlidir; bu yuzden status() LOOP'ta okunup buraya gecirilir ve bu
        fonksiyon yalniz AG probe'larini yapar (gateway to_thread ile cagirir).
        Verilmezse (or. test, loop'ta cagri) status() burada okunur."""
        import urllib.error
        if st is None:
            st = self.status()
        public_url = str(st.get("public_url") or "")
        if not st.get("running") or not public_url:
            return {"ok": False, "running": bool(st.get("running")),
                    "reason": "Tunel kapali veya public URL yok."}
        base = public_url.split("/mcp")[0]
        out: dict[str, Any] = {"public_url": public_url}

        def _probe(url: str) -> int | None:
            try:
                with net.urlopen_robust(url, timeout=10) as resp:
                    return resp.status
            except urllib.error.HTTPError as exc:
                return exc.code
            except Exception:
                return None

        mcp_status = _probe(public_url)
        out["mcp_reachable"] = (mcp_status is not None and mcp_status < 500)
        out["mcp_status"] = mcp_status
        api_status = _probe(f"{base}/api/overview")
        # /api/* public uzerinden 403 (yerel-only guard) ya da hic erisilemez
        # olmali; 200 donerse YONETIM API'si disariya acik demektir (kotu).
        out["api_blocked"] = api_status in (403, 401, None)
        out["api_status"] = api_status
        out["ok"] = bool(out["mcp_reachable"] and out["api_blocked"])
        return out

    async def download_binary(self) -> dict[str, Any]:
        async with self._operation_lock:
            adapter = self._active()
            path = await asyncio.to_thread(adapter.download)
            return {"ok": True, "binary": path}
