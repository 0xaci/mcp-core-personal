"""MCP Runtime Manager — kurulu MCP'leri calistirir, izler, tool kesfeder.

Her MCP icin: stdio alt sureci (veya http baglantisi) + JSON-RPC 2.0
oturumu + tools/list kesfi. Gateway tool cagrilarini buradaki
baglantilara yonlendirir.
"""

from __future__ import annotations

import asyncio
import http.client
import itertools
import json
import logging
import os
import socket
import sys
import time
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .. import paths
from ..appmeta import APP_VERSION, APP_ID
from ..i18n import t
from ..module import CoreModule, Health
from .installer import InstallerModule
from .runtimes import RuntimesModule
from .sources import derive_config_fields

logger = logging.getLogger("mcpcore.runtime")


def _report_bg_exc(task: "asyncio.Task[Any]") -> None:
    """Sahipsiz arka plan gorevinin beklenmedik istisnasini logla (aksi halde
    asyncio uyarisiyla sessizce kaybolur)."""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("Arka plan gorevi hata verdi (%s): %s",
                     task.get_name(), exc, exc_info=exc)


async def _discover_tools(client: Any, mcp_id: str = "") -> list[dict[str, Any]]:
    """Bir MCP istemcisinden tools/list ile araclari kesfet — SINIRLI.

    Bozuk/kotu niyetli bir server sonsuz ya da donen ``nextCursor`` dondurerek
    kesfi kilitlemesin: sayfa (``MAX_DISCOVERY_PAGES``), tool sayisi
    (``MAX_TOOLS_PER_SERVER``), toplam sure (``DISCOVERY_TIMEOUT_SECONDS``) ve
    donen-cursor tespiti ile guvenli kirpilir."""
    found: list[dict[str, Any]] = []
    cursor = None
    seen_cursors: set[str] = set()
    deadline = time.monotonic() + DISCOVERY_TIMEOUT_SECONDS
    for _page in range(MAX_DISCOVERY_PAGES):
        # KRITIK: client.request varsayilan timeout=60; sayfa basina timeout
        # VERMEZSEK toplam DISCOVERY_TIMEOUT_SECONDS fiilen garanti edilmez
        # (tek yanit vermeyen sayfa start_mcp'i 60 sn bekletirdi). Kalan butce
        # ile sayfa-basi ust siniri kucugune timeout ver (Performance plani F2).
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        params: dict[str, Any] = {"cursor": cursor} if cursor else {}
        result = await client.request(
            "tools/list", params,
            timeout=max(0.25, min(DISCOVERY_PAGE_TIMEOUT_SECONDS, remaining)))
        found.extend(result.get("tools", []))
        cursor = result.get("nextCursor")
        if not cursor:
            break
        if (len(found) >= MAX_TOOLS_PER_SERVER
                or time.monotonic() > deadline
                or cursor in seen_cursors):
            break
        seen_cursors.add(cursor)
    if cursor:
        logger.warning(
            "%s: tools/list kesfi kirpildi (tool=%d) — sayfa/sure/tool siniri "
            "veya donen cursor", mcp_id, len(found))
    return found[:MAX_TOOLS_PER_SERVER]


def _routing_rows(mcp_id: str, tools: list, tool_routes: dict,
                  ext_clients: dict, ext_errors: dict) -> list[dict[str, Any]]:
    """Tek MCP icin tool routing satirlari. Saf/test edilebilir.

    ext_clients: {extension_id: client}; tool_routes: {tool_adi: client};
    ext_errors: {extension_id: hata} (cakisma kayitlari)."""
    rows: list[dict[str, Any]] = []
    for tool in tools:
        name = str(tool.get("name", ""))
        if not name:
            continue
        route_client = tool_routes.get(name)
        eid = next((e for e, c in ext_clients.items()
                    if c is route_client), "")
        rows.append({
            "visible_name": f"{mcp_id}__{name}",
            "mcp": mcp_id,
            "actual_tool": name,
            "route": "extension" if eid else "base",
            "extension": eid,
            "collision": False,
        })
    for eid, err in ext_errors.items():
        if "cakis" in str(err).lower():   # atlanmis cakisan uzanti araci
            rows.append({
                "visible_name": "", "mcp": mcp_id, "actual_tool": "",
                "route": "extension", "extension": eid,
                "collision": True, "detail": str(err),
            })
    return rows


def _parse_sse_message(text: str) -> dict[str, Any]:
    """SSE (text/event-stream) govdesinden ilk JSON-RPC yanit nesnesini cikar.

    Streamable HTTP'de bir istek yaniti ``data:`` satir(lar)iyla cerceveli
    gelir. Olay sinirinda (bos satir) biriken ``data`` JSON olarak cozulur;
    ``result``/``error``/``id`` iceren ilk nesne yanittir. Cozulemezse {}."""
    data_lines: list[str] = []

    def _try(lines: list[str]) -> dict[str, Any] | None:
        if not lines:
            return None
        try:
            obj = json.loads("\n".join(lines))
        except (ValueError, TypeError):
            return None
        if isinstance(obj, dict) and (
                "result" in obj or "error" in obj or "id" in obj):
            return obj
        return None

    for raw in text.splitlines():
        if raw.startswith("data:"):
            data_lines.append(raw[5:].lstrip())
        elif raw.strip() == "":          # olay siniri
            done = _try(data_lines)
            if done is not None:
                return done
            data_lines = []
    return _try(data_lines) or {}

PROTOCOL_VERSION = "2025-06-18"
#: initialize varsayilani 120 -> 45 sn: yanit vermeyen bir MCP acilis
#: dalgasinda dakikalarca asili kalip kaynak tuketiyordu. Gercekten yavas
#: acilan sunucular icin recipe/manifest 'initialize_timeout' override'i
#: (MAX 600 sn) zaten var.
DEFAULT_INITIALIZE_TIMEOUT = 45.0
MIN_INITIALIZE_TIMEOUT = 5.0
MAX_INITIALIZE_TIMEOUT = 600.0
#: tools/call ust siniri: OCR, ekran goruntusu, uzun terminal komutlari
#: 60 sn'yi rahat asar — istemciye erken 'yanit vermedi' hatasi donmesin
TOOL_CALL_TIMEOUT = 300.0
#: stdio satir okuyucu siniri: asyncio varsayilani 64 KB'dir; buyuk
#: JSON-RPC yanitlari (base64 ekran goruntusu, OCR ciktisi) tek satirda
#: bunu asinca LimitOverrunError ile oturum COKUYORDU.
STREAM_LIMIT = 32 * 1024 * 1024

#: tools/list kesif siniri: bozuk/kotu niyetli bir MCP server sonsuz (ya da
#: donen) nextCursor dondurerek kesfi sonsuz donguye sokmasin. Sayfa, tool ve
#: toplam sure ust sinirlari; biri asilinca kesif kirpilir ve loglanir.
MAX_DISCOVERY_PAGES = 50
MAX_TOOLS_PER_SERVER = 1000
#: toplam kesif butcesi (Performance plani F2): bozuk bir MCP yuzunden tum
#: gateway/cold-start yavaslamasin diye 30 -> 12 sn'ye cekildi.
DISCOVERY_TIMEOUT_SECONDS = 12.0
#: tek tools/list sayfasi icin ust sinir; client.request'e bu uygulanir ki
#: yanit vermeyen tek sayfa 60 sn (request varsayilani) beklemesin.
DISCOVERY_PAGE_TIMEOUT_SECONDS = 5.0
#: alt MCP'nin BIZE yonelttigi istege (ping vb.) yanit yazarken okuma
#: dongusu kilitlenmesin diye ust sinir; stdin'ini okumayan bozuk bir
#: sunucu oturumdaki TUM yanitlari bekletmemeli.
PEER_REPLY_TIMEOUT_SECONDS = 2.0

# Penceresiz (--noconsole) uygulamadan dogan cocuk surecler kendi konsol
# pencerelerini acar; kullanici hicbir cmd ekrani GORMEMELI.
import subprocess as _subprocess  # noqa: E402
NO_WINDOW = (getattr(_subprocess, "CREATE_NO_WINDOW", 0)
             if sys.platform == "win32" else 0)


class McpError(Exception):
    pass


class _HttpResponseError(Exception):
    """Endpoint'in ulastirilabilir olup HTTP hata yaniti verdigini tasir.

    Baglanti hatalarindan ayri tutulmasi kritiktir: yanit veren sunucuya ayni
    ``tools/call`` istegini fallback uzerinden yeniden gondermek yan etkili bir
    araci iki kez calistirabilir.
    """

    def __init__(self, status: int, reason: str, body: bytes = b""):
        super().__init__(f"HTTP {status} {reason}".strip())
        self.status = status
        self.reason = reason
        self.body = body


# --------------------------------------------------------------------------
# Windows Job Object: MCP surec AGACININ garantili olumu.
# taskkill /T, ara surec (cmd/npx shim) erken olunce yetim torunlari
# kaciriyor; KILL_ON_JOB_CLOSE ile job'a atanan surecin TUM torunlari,
# job kapaninca (hatta uygulamamiz zorla oldurulse bile) sonlanir.
# --------------------------------------------------------------------------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.windll.kernel32

    class _JOB_BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in
                    ("ReadOperationCount", "WriteOperationCount",
                     "OtherOperationCount", "ReadTransferCount",
                     "WriteTransferCount", "OtherTransferCount")]

    class _JOB_EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _JOB_BASIC),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _KILL_ON_CLOSE = 0x2000
    _EXT_INFO_CLASS = 9
    _PROC_RIGHTS = 0x0100 | 0x0001  # SET_QUOTA | TERMINATE

    def _job_create_for(pid: int):
        """pid'i kill-on-close job'ina ata; job handle dondur (None=basarisiz)."""
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JOB_EXTENDED()
        info.BasicLimitInformation.LimitFlags = _KILL_ON_CLOSE
        if not _k32.SetInformationJobObject(job, _EXT_INFO_CLASS,
                                            ctypes.byref(info),
                                            ctypes.sizeof(info)):
            _k32.CloseHandle(job)
            return None
        ph = _k32.OpenProcess(_PROC_RIGHTS, False, pid)
        if not ph:
            _k32.CloseHandle(job)
            return None
        ok = _k32.AssignProcessToJobObject(job, ph)
        _k32.CloseHandle(ph)
        if not ok:
            _k32.CloseHandle(job)
            return None
        return job

    def _job_kill(job) -> None:
        _k32.TerminateJobObject(job, 1)
        _k32.CloseHandle(job)
else:
    def _job_create_for(pid: int):
        return None

    def _job_kill(job) -> None:
        pass


def _sweep_by_path(install_dir: str, exclude_provider=None) -> None:
    """install_dir'i komut satirinda gecen YETIM surecleri sonlandir (Windows).

    Kapsam guvenligi: yalniz bu MCP'nin kendi klasor yolu eslesir;
    sistemdeki diger node/python sureclerine dokunulmaz.

    exclude_provider (cagrilabilir, sweep ANINDA degerlendirilir) verilirse
    donen PID'ler KORUNUR. Boylece az once baslatilmis MESRU MCP sunucusu —
    komut satirinda ayni mcp_root yolunu tasidigi icin yol suzgecine takilir —
    bir stop->start ya da probe->start devir yarisi sirasinda yanlislikla
    OLDURULMEZ. (Bu koruma olmadan ilk kurulumda probe'un kapanis supurmesi,
    hemen ardindan baslatilan gercek sunucuyu oldururdu.)
    """
    import subprocess
    needle = install_dir.replace("'", "''")
    excluded = {os.getpid()}
    if exclude_provider is not None:
        try:
            excluded |= {int(pid) for pid in (exclude_provider() or ())}
        except Exception:
            pass
    skip = ",".join(str(pid) for pid in sorted(excluded))
    script = ("Get-CimInstance Win32_Process | Where-Object { "
              f"$_.CommandLine -like '*{needle}*' -and "
              f"$_.ProcessId -notin @({skip}) "
              "} | ForEach-Object { "
              "try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop } "
              "catch {} }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       capture_output=True, timeout=20,
                       creationflags=getattr(subprocess,
                                             "CREATE_NO_WINDOW", 0))
    except Exception:
        logger.debug("Artik supurme atlandi", exc_info=True)


def prepare_env(extra: dict[str, str]) -> dict[str, str]:
    """Alt surec ortamini hazirla: BOS degerli degiskenler AKTARILMAZ.

    Doldurulmamis opsiyonel alanlar manifest'te "" olarak durur; bunlari
    gecirmek sunucularda 'tanimli ama bos' davranis bozukluklarina yol acar
    (or. bos WORKSPACE_ROOT'un cwd'ye dusmesi).
    """
    return {**os.environ,
            **{k: v for k, v in extra.items() if str(v).strip() != ""}}


def initialize_timeout(value: Any) -> float:
    """Manifest degerini tum tasimalar icin guvenli timeout'a cevir."""
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return DEFAULT_INITIALIZE_TIMEOUT
    return min(MAX_INITIALIZE_TIMEOUT, max(MIN_INITIALIZE_TIMEOUT, timeout))


class StdioClient:
    """Bir MCP alt surecine JSON-RPC istemcisi (satir bazli framing)."""

    def __init__(self, mcp_id: str, command: list[str], env: dict[str, str],
                 log_path, on_notification=None, cwd: str | None = None,
                 initialize_timeout_s: float = DEFAULT_INITIALIZE_TIMEOUT,
                 *, sweep_orphans: bool = True,
                 on_started=None, on_stopped=None, live_pids_provider=None):
        self.mcp_id = mcp_id
        self.command = command
        self.env = env
        self.cwd = cwd
        self.log_path = log_path
        self.on_notification = on_notification
        self.initialize_timeout = initialize_timeout(initialize_timeout_s)
        # sweep_orphans=False: kapanista yol-bazli yetim supurmesi YAPILMAZ.
        # Probe (kurulum dogrulama) icin sart: hemen ardindan ayni yolda
        # gercek sunucu baslatilir; supurme onu oldururdu.
        self.sweep_orphans = sweep_orphans
        # surec dogunca/olunce RuntimeModule'e PID bildir (canli sureci
        # baskasinin supurmesinden koru); live_pids_provider sweep aninda
        # korunacak PID kumesini verir.
        self.on_started = on_started
        self.on_stopped = on_stopped
        self.live_pids_provider = live_pids_provider
        self.process: asyncio.subprocess.Process | None = None
        self._job = None   # Windows Job Object (surec agaci garantisi)
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._reader_task: asyncio.Task | None = None
        self.server_info: dict[str, Any] = {}
        self.capabilities: dict[str, Any] = {}   # initialize'dan

    async def open(self) -> None:
        # stderr log taniticisinin ebeveyn kopyasi spawn'dan hemen sonra
        # kapatilir: cocuk surec kendi kopyasiyla yazmaya devam eder, ama
        # dosya bizim tarafimizdan kilitli kalmaz (Windows'ta acik tanitici
        # kurulum dizinini tasimayi/silmeyi engelliyordu).
        stderr_log = open(self.log_path, "ab")
        try:
            self.process = await asyncio.create_subprocess_exec(
                *self.command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=stderr_log,
                env=prepare_env(self.env),
                cwd=self.cwd,
                creationflags=NO_WINDOW,
                limit=STREAM_LIMIT,
            )
        finally:
            stderr_log.close()
        self._job = _job_create_for(self.process.pid)
        # PID'i ANINDA koruma kumesine yaz: ayni yolu paylasan eszamanli bir
        # sweep (or. stop->start devri) bu yeni sureci oldurmesin.
        if self.on_started is not None:
            try:
                self.on_started(self.process.pid)
            except Exception:
                logger.debug("%s: PID izleme bildirimi basarisiz",
                             self.mcp_id, exc_info=True)
        self._reader_task = asyncio.create_task(self._read_loop(),
                                                name=f"mcp-read-{self.mcp_id}")
        try:
            result = await self.request("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "clientInfo": {"name": APP_ID, "version": APP_VERSION},
            }, timeout=self.initialize_timeout)
            self.server_info = result.get("serverInfo", {})
            self.capabilities = result.get("capabilities", {}) or {}
            await self.notify("notifications/initialized",
                              timeout=self.initialize_timeout)
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        # PID'i temizlikten ONCE yakala: koruma kumesinden dusurmek ve
        # gerekirse log icin (self.process sonda None'lanir).
        closing_pid = self.process.pid if self.process is not None else None
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(
                    McpError(f"{self.mcp_id}: baglanti kapatildi"))
        self._pending.clear()
        if self.process and self.process.returncode is None:
            # Surec AGACINI komple oldur: birincil yol Job Object (torunlar
            # dahil garanti), yedek yol taskkill /T, son care terminate.
            if self._job is not None:
                _job_kill(self._job)
                self._job = None
            elif sys.platform == "win32":
                import subprocess
                await asyncio.to_thread(
                    subprocess.run,
                    ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                    capture_output=True, creationflags=NO_WINDOW)
            else:
                self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()
        elif self._job is not None:
            _job_kill(self._job)
            self._job = None
        # bu surec artik koruma kumesinden dusurulur (yetim degil; biz kapattik)
        if closing_pid is not None and self.on_stopped is not None:
            try:
                self.on_stopped(closing_pid)
            except Exception:
                logger.debug("%s: PID izleme birakma basarisiz",
                             self.mcp_id, exc_info=True)
        # son katman: job atamasindan ONCE dogan torunlar job'a girmez;
        # bu MCP'nin kurulum dizinini komut satirinda tasiyan artiklari supur.
        # WMI sorgusu YAVASTIR (3-15 sn): Durdur/Cikis bunu beklemesin diye
        # arka planda kosulur — surec agaci zaten Job Object'le olduruldu,
        # supurme yalniz nadir on-job yetimleri icin emniyet kemeri.
        # ONEMLI: sweep CANLI MCP/uzanti PID'lerini KORUR (live_pids_provider).
        # Probe gibi sweep_orphans=False istemcilerde supurme HIC yapilmaz —
        # ardindan ayni yolda baslatilan gercek sunucu oldurulmesin (ilk
        # kurulum hatasinin asil nedeni buydu).
        if sys.platform == "win32" and self.sweep_orphans:
            provider = self.live_pids_provider
            _t = asyncio.create_task(
                asyncio.to_thread(_sweep_by_path,
                                  str(self.log_path.parent.parent),
                                  provider),
                name=f"sweep-{self.mcp_id}")
            _t.add_done_callback(_report_bg_exc)
        self.process = None

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.returncode is None

    async def request(self, method: str, params: dict | None = None,
                      timeout: float = 60) -> Any:
        process = self.process
        if (process is None or process.returncode is not None
                or process.stdin is None):
            raise McpError(t(
                "runtime.process_not_running", mcp_id=self.mcp_id))
        msg_id = next(self._ids)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        line = json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method,
                           "params": params or {}}, ensure_ascii=False) + "\n"
        stdin = process.stdin

        async def roundtrip() -> Any:
            # drain() DE zaman asimi KAPSAMINDA olmali: alt MCP stdin'i
            # okumayi birakirsa (asili handler / dolu boru tamponu) drain
            # sonsuza kadar bekler, cagri HIC zaman asimina ugramadan
            # kalici olarak asili kalirdi.
            stdin.write(line.encode("utf-8"))
            await stdin.drain()
            return await fut

        try:
            return await asyncio.wait_for(roundtrip(), timeout=timeout)
        except asyncio.TimeoutError:
            detail = self._log_tail()
            suffix = f" Son log: {detail}" if detail else ""
            raise McpError(t(
                "runtime.request_timeout",
                mcp_id=self.mcp_id,
                method=method,
                timeout=timeout,
                suffix=f".{suffix}",
            )) from None
        except (BrokenPipeError, ConnectionError) as exc:
            raise McpError(t(
                "runtime.request_failed",
                mcp_id=self.mcp_id,
                method=method,
                error=exc,
            )) from exc
        finally:
            self._pending.pop(msg_id, None)

    async def notify(self, method: str, params: dict | None = None,
                     timeout: float = 60) -> None:
        process = self.process
        if (process is None or process.returncode is not None
                or process.stdin is None):
            raise McpError(t(
                "runtime.process_not_running", mcp_id=self.mcp_id))
        line = json.dumps({"jsonrpc": "2.0", "method": method,
                           "params": params or {}}) + "\n"
        stdin = process.stdin
        stdin.write(line.encode("utf-8"))
        try:
            # request() ile ayni gerekce: stdin'ini okumayan bir alt MCP
            # bildirim yazmayi da sonsuza kadar bekletebilirdi.
            await asyncio.wait_for(stdin.drain(), timeout=timeout)
        except asyncio.TimeoutError:
            raise McpError(t(
                "runtime.request_timeout",
                mcp_id=self.mcp_id,
                method=method,
                timeout=timeout,
                suffix="",
            )) from None

    async def _read_loop(self) -> None:
        failure: McpError | None = None
        process = self.process
        if process is None or process.stdout is None:
            return
        try:
            while process.returncode is None:
                raw = await process.stdout.readline()
                if not raw:
                    returncode = await process.wait()
                    detail = self._log_tail()
                    suffix = f" Son log: {detail}" if detail else ""
                    failure = McpError(
                        f"{self.mcp_id}: MCP sureci yanit vermeden kapandi "
                        f"(cikis kodu {returncode}).{suffix}"
                    )
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "id" in msg and ("result" in msg or "error" in msg):
                    fut = self._pending.get(msg["id"])
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(McpError(
                                msg["error"].get("message", "MCP hatasi")))
                        else:
                            fut.set_result(msg["result"])
                elif "method" in msg and "id" in msg:
                    # alt MCP'den BIZE ISTEK (ping, roots/list, sampling/...).
                    # Yanitsiz birakmak sunucuyu bloke eder: sunucu yanit
                    # beklerken tool cagrisi TOOL_CALL_TIMEOUT'a (300 sn)
                    # kadar asili kalirdi. Her istege MUTLAKA yanit don.
                    await self._answer_peer_request(msg)
                elif "method" in msg and "id" not in msg:
                    # alt MCP'den bildirim (or. tools/list_changed)
                    if self.on_notification is not None:
                        try:
                            result = self.on_notification(msg["method"],
                                                          msg.get("params", {}))
                            if asyncio.iscoroutine(result):
                                await result
                        except Exception:
                            logger.exception("%s: bildirim isleyici hatasi",
                                             self.mcp_id)
            if failure is None:
                returncode = await process.wait()
                detail = self._log_tail()
                suffix = f" Son log: {detail}" if detail else ""
                failure = McpError(
                    f"{self.mcp_id}: MCP sureci yanit vermeden kapandi "
                    f"(cikis kodu {returncode}).{suffix}"
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = McpError(f"{self.mcp_id}: stdio okuma hatasi: {exc}")
            logger.exception("%s: okuma dongusu hatasi", self.mcp_id)
        finally:
            if failure is not None:
                for fut in list(self._pending.values()):
                    if not fut.done():
                        fut.set_exception(failure)

    async def _answer_peer_request(self, msg: dict) -> None:
        """Alt MCP'nin istemciye yonelttigi istege yanit don.

        ``ping`` protokolde CIFT yonludur -> bos result. Digerleri icin
        -32601: istemci o yetenegi (roots/sampling/elicitation) duyurmuyor.
        Onemli olan sunucunun bir SEY almasi; aksi halde yaniti sonsuza
        kadar bekler ve cagriyi asili birakir."""
        method = msg.get("method", "")
        if method == "ping":
            reply: dict[str, Any] = {
                "jsonrpc": "2.0", "id": msg["id"], "result": {}}
        else:
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "error": {"code": -32601,
                               "message": f"desteklenmeyen metod: {method}"}}
        process = self.process
        if process is None or process.stdin is None:
            return
        try:
            process.stdin.write(
                (json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
            await asyncio.wait_for(process.stdin.drain(),
                                   timeout=PEER_REPLY_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, BrokenPipeError, ConnectionError,
                OSError):
            logger.debug("%s: alt MCP istegine (%s) yanit yazilamadi",
                         self.mcp_id, method, exc_info=True)

    def _log_tail(self, limit: int = 3) -> str:
        try:
            lines = self.log_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            return ""
        return " | ".join(line.strip() for line in lines[-limit:] if line.strip())


class HttpClient:
    """Uzak (http tipli) MCP'ye basit Streamable HTTP istemcisi."""

    def __init__(self, mcp_id: str, url: str, env: dict[str, str],
                 initialize_timeout_s: float = DEFAULT_INITIALIZE_TIMEOUT,
                 *, persistent: bool = False):
        self.mcp_id = mcp_id
        self.url = url
        self.headers = {k: v for k, v in env.items() if k.lower().startswith(
            ("authorization", "x-"))}
        self._session_id: str | None = None
        self._ids = itertools.count(1)
        self.server_info: dict[str, Any] = {}
        self.capabilities: dict[str, Any] = {}   # initialize'dan
        self.alive = False
        self.initialize_timeout = initialize_timeout(initialize_timeout_s)
        # F4: kalici (keep-alive) baglanti. Acikken ardisik tool cagrilarinda
        # her seferinde yeni TCP/TLS kurma maliyeti kalkar. ANY hata -> kalici
        # yol kapatilir ve guvenli net.urlopen_robust yoluna (kurumsal TLS
        # fallback'i korunur) donulur. Yan etkili tools/call belirsiz bir
        # transport kopmasinda yeniden gonderilmez; cift calisma onlenir.
        self._persistent = persistent
        # Kalici yol hata alinca KALICI degil GECICI (cooldown)
        # devre disi birakilir; gecici ag/TLS hatasi keep-alive'i sonsuza dek
        # kapatmasin. Cooldown sonunda persistent tekrar denenir.
        self._persistent_disabled_until = 0.0
        self._persistent_cooldown_seconds = 60.0
        self._parsed = urlparse(url)
        self._conn: http.client.HTTPConnection | None = None
        self._conn_lock = asyncio.Lock()
        # tools/call isteklerini tek HTTP/1.1 keep-alive soketinde
        # serilestirmek, RuntimeModule 8 paralel cagriya izin verse bile
        # gercekte butun cagrilari kuyruga sokuyordu. Oturum kimligi HTTP
        # basliginda tasindigi icin Streamable HTTP ayni oturumda birden cok
        # baglanti kullanabilir. Kucuk, bounded havuz hem TCP/TLS tekrar
        # kurulumunu hem de head-of-line blocking'i kaldirir.
        # Runtime manifest ust siniriyla ayni bounded kapasite. Varsayilan
        # HTTP semaforu 8 oldugundan normalde en fazla 8 slot acilir; manifest
        # bilincli olarak daha yuksek deger verdiyse havuz onu yapay olarak 8'e
        # tekrar kirpmaz.
        self._tool_pool_size = 64
        self._tool_conns: list[http.client.HTTPConnection | None] = [
            None for _ in range(self._tool_pool_size)]
        self._tool_slots: asyncio.Queue[int] | None = None

    async def open(self) -> None:
        result = await self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "clientInfo": {"name": APP_ID, "version": APP_VERSION},
        }, timeout=self.initialize_timeout)
        self.server_info = result.get("serverInfo", {})
        self.capabilities = result.get("capabilities", {}) or {}
        await self.notify("notifications/initialized",
                          timeout=self.initialize_timeout)
        self.alive = True

    async def close(self) -> None:
        self.alive = False
        async with self._conn_lock:
            await asyncio.to_thread(self._close_all_connections)

    def _close_conn(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _close_tool_conn(self, slot: int) -> None:
        conn = self._tool_conns[slot]
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._tool_conns[slot] = None

    def _close_all_connections(self) -> None:
        self._close_conn()
        for slot in range(len(self._tool_conns)):
            self._close_tool_conn(slot)

    def _ensure_tool_slots(self) -> asyncio.Queue[int]:
        queue = self._tool_slots
        if queue is None:
            queue = asyncio.Queue(maxsize=self._tool_pool_size)
            for slot in range(self._tool_pool_size):
                queue.put_nowait(slot)
            self._tool_slots = queue
        return queue

    @staticmethod
    def _release_after_http_worker(
        worker: "asyncio.Task[dict]", release: Any
    ) -> None:
        """Iptal edilen awaiter's thread kaynagini worker bitince serbest birak.

        ``asyncio.to_thread`` calismaya basladiktan sonra iptal edilemez. Awaiter
        iptal olur olmaz HTTP baglantisini/havuz slotunu serbest birakmak, halen
        ayni ``http.client`` nesnesini kullanan thread ile sonraki istek
        arasinda eszamanli kullanim ve protokol bozulmasi yaratir.
        """
        try:
            worker.result()
        except (asyncio.CancelledError, Exception):
            # Cagiran zaten iptal edildi; tamamlanan transport hatasi yalnizca
            # kaynagin guvenle serbest birakilmasi icin tuketilir.
            pass
        finally:
            release()

    async def request(self, method: str, params: dict | None = None,
                      timeout: float = 60) -> Any:
        msg = {"jsonrpc": "2.0", "id": next(self._ids), "method": method,
               "params": params or {}}
        reply = await self._send(msg, method, timeout)
        if "error" in reply:
            raise McpError(reply["error"].get(
                "message", t("runtime.mcp_error")))
        return reply.get("result")

    async def notify(self, method: str, params: dict | None = None,
                     timeout: float = 60) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        await self._send(msg, method, timeout)

    async def _send(self, msg: dict, method: str, timeout: float) -> dict:
        # F4: kalici baglanti acik ve daha once basarisiz olmadiysa once
        # keep-alive yolunu dene. Gercek TIMEOUT'ta dogrudan hata don (cifte
        # bekleme olmasin); baglanti/TLS/protokol hatasinda kalici yolu KAPAT
        # ve guvenli urlopen_robust yoluna gec.
        can_use_persistent = (
            self._persistent
            and time.monotonic() >= self._persistent_disabled_until)
        if can_use_persistent and method == "tools/call":
            # Her slot yalniz bir coroutine'e verilir; http.client baglantisi
            # thread-safe olmak zorunda kalmaz. Baglanti hatasi yalniz o slotu
            # etkiler ve o istek icin guvenli urllib yoluna duser. Bir uzak
            # sunucunun tek bayat soketi diger saglikli slotlari kapatmaz.
            slots = self._ensure_tool_slots()
            slot = await slots.get()
            release_deferred = False
            try:
                worker = asyncio.create_task(
                    asyncio.to_thread(
                        self._post_keepalive_tool, msg, timeout, slot),
                    name=f"http-tool-{self.mcp_id}-{slot}",
                )
                try:
                    return await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # to_thread worker'i durmaz. Slotu ancak gercek HTTP isi
                    # bittikten sonra havuza dondur; aksi halde iki thread ayni
                    # keep-alive baglantisini eszamanli kullanabilir.
                    release_deferred = True
                    worker.add_done_callback(
                        lambda done: self._release_after_http_worker(
                            done, lambda: slots.put_nowait(slot)))
                    raise
                except (TimeoutError, socket.timeout):
                    self._close_tool_conn(slot)
                    raise McpError(t(
                        "runtime.request_timeout", mcp_id=self.mcp_id,
                        method=method, timeout=timeout, suffix="")) from None
                except _HttpResponseError as exc:
                    # Sunucu istegi ALDI ve HTTP yaniti verdi. Tool cagrisi
                    # yan etkili olabilir; urllib fallback ile ikinci kez
                    # gondermek guvenli degildir.
                    self._close_tool_conn(slot)
                    raise self._http_error(exc) from exc
                except Exception as exc:
                    self._close_tool_conn(slot)
                    # Baglanti yaniti gelmeden koptuysa istegin sunucuda
                    # calisip calismadigi bilinemez. Yan etkili tools/call'u
                    # farkli transporttan yeniden gondermek cift islem
                    # uretebilir; yalniz slotu yenile ve net hata dondur.
                    raise McpError(t(
                        "runtime.http_connection",
                        mcp_id=self.mcp_id,
                        reason=exc,
                    )) from exc
            finally:
                if not release_deferred:
                    slots.put_nowait(slot)
        if can_use_persistent:
            await self._conn_lock.acquire()
            release_deferred = False
            try:
                worker = asyncio.create_task(
                    asyncio.to_thread(self._post_keepalive, msg, timeout),
                    name=f"http-request-{self.mcp_id}",
                )
                try:
                    return await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # Genel keep-alive baglantisi da thread tamamlanana kadar
                    # kilitli kalmali; asyncio kilidi erken birakilirsa ayni
                    # baglanti sonraki RPC tarafindan bozulabilir.
                    release_deferred = True
                    worker.add_done_callback(
                        lambda done: self._release_after_http_worker(
                            done, self._conn_lock.release))
                    raise
                except (TimeoutError, socket.timeout):
                    self._close_conn()
                    raise McpError(t(
                        "runtime.request_timeout", mcp_id=self.mcp_id,
                        method=method, timeout=timeout, suffix="")) from None
                except _HttpResponseError as exc:
                    self._close_conn()
                    raise self._http_error(exc) from exc
                except Exception as exc:
                    # kalici degil GECICI devre disi (cooldown) — gecici
                    # hata keep-alive'i sonsuza dek kapatmasin; sure sonunda
                    # tekrar denenir. Bu cagri guvenli urlopen_robust'a duser.
                    self._persistent_disabled_until = (
                        time.monotonic() + self._persistent_cooldown_seconds)
                    logger.info(
                        "%s: kalici HTTP yolu basarisiz, %.0fs cooldown ve "
                        "urlopen_robust'a donuluyor: %s", self.mcp_id,
                        self._persistent_cooldown_seconds, exc)
                    self._close_conn()
            finally:
                if not release_deferred:
                    self._conn_lock.release()
        try:
            reply = await asyncio.to_thread(self._post, msg, timeout)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
            except OSError:
                body = b""
            raise self._http_error(_HttpResponseError(
                int(exc.code), str(exc.reason or ""), body)) from exc
        except (TimeoutError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError):
                raise McpError(t(
                    "runtime.request_timeout",
                    mcp_id=self.mcp_id,
                    method=method,
                    timeout=timeout,
                    suffix="",
                )) from None
            raise McpError(t(
                "runtime.http_connection",
                mcp_id=self.mcp_id,
                reason=reason,
            )) from exc
        return reply

    def _http_error(self, exc: _HttpResponseError) -> McpError:
        """HTTP route hatasini gizli query degerlerini sizdirmadan acikla."""
        endpoint = (
            f"{self._parsed.scheme}://{self._parsed.netloc}"
            f"{self._parsed.path or '/'}"
        )
        detail = " ".join(
            exc.body.decode("utf-8", "replace").split())[:500]
        suffix = f"; yanit={detail}" if detail else ""
        reason = f" {exc.reason}" if exc.reason else ""
        return McpError(
            f"{self.mcp_id}: MCP endpoint HTTP {exc.status}{reason}; "
            f"endpoint={endpoint}{suffix}")

    def _post_keepalive_tool(self, msg: dict, timeout: float,
                             slot: int) -> dict:
        """Bir tools/call istegini ayrilmis keep-alive havuz slotunda yap."""
        return self._post_keepalive_impl(msg, timeout, slot)

    def _new_conn(self, timeout: float) -> http.client.HTTPConnection:
        host = self._parsed.hostname or ""
        port = self._parsed.port
        if self._parsed.scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout)
        return http.client.HTTPConnection(host, port, timeout=timeout)

    def _post_keepalive(self, msg: dict, timeout: float) -> dict:
        """Streamable HTTP POST — kalici (keep-alive) baglanti uzerinden.

        Bagimsiz: ``_conn_lock`` ile serilestirilmis cagrilir (http.client
        thread-safe degil). Bayat baglanti hatasinda BIR kez yeniden baglanir;
        ikinci hata cagriya yukselir (``_send`` urlopen_robust'a doner)."""
        return self._post_keepalive_impl(msg, timeout, None)

    def _post_keepalive_impl(self, msg: dict, timeout: float,
                             slot: int | None) -> dict:
        path = self._parsed.path or "/"
        if self._parsed.query:
            path += "?" + self._parsed.query
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "Connection": "keep-alive", **self.headers}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        body = json.dumps(msg).encode()

        for attempt in (1, 2):
            conn = (self._conn if slot is None else self._tool_conns[slot])
            if conn is None:
                conn = self._new_conn(timeout)
                if slot is None:
                    self._conn = conn
                else:
                    self._tool_conns[slot] = conn
            try:
                # her istekte soket timeout'unu guncelle: ayni kalici baglanti
                # hem kisa initialize hem 300 sn'lik tool cagrisi tasiyabilir.
                if conn.sock is None:
                    conn.connect()
                conn.sock.settimeout(timeout)
                conn.request("POST", path, body=body, headers=headers)
                resp = conn.getresponse()
                sid = resp.getheader("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                ctype = (resp.getheader("Content-Type") or "").lower()
                data = resp.read()   # yaniti TAMAMEN oku (baglanti tekrar
                                     # kullanilabilir kalsin)
                if resp.status >= 400:
                    raise _HttpResponseError(
                        int(resp.status), str(resp.reason or ""), data)
                if not data:                       # 202 Accepted / bos govde
                    return {}
                if "text/event-stream" in ctype:
                    return _parse_sse_message(data.decode("utf-8", "replace"))
                try:
                    return json.loads(data)
                except json.JSONDecodeError as exc:
                    # Sunucu istegi teslim aldi; bozuk bir 2xx govde dahi
                    # yan etkili tools/call'u ikinci transporttan yeniden
                    # gonderme gerekcesi olamaz.
                    raise _HttpResponseError(
                        int(resp.status), "Gecersiz JSON yaniti", data
                    ) from exc
            except (TimeoutError, socket.timeout):
                # gercek timeout: yeniden deneme YOK (cifte bekleme olmasin) —
                # _send bunu yakalayip timeout hatasina cevirir.
                if slot is None:
                    self._close_conn()
                else:
                    self._close_tool_conn(slot)
                raise
            except (http.client.HTTPException, ConnectionError,
                    BrokenPipeError, OSError):
                # bayat/kopuk baglanti: kapat, ilk denemede yeniden baglan
                if slot is None:
                    self._close_conn()
                else:
                    self._close_tool_conn(slot)
                # tools/call yan etkili olabilir. Kopma, sunucunun islemi
                # almadigini kanitlamaz; bu nedenle ayni cagrinin ikinci kez
                # gonderilmesine asla izin verme. Idempotent initialize/list
                # gibi istekler bayat baglanti sonrasinda bir kez yenilenebilir.
                if attempt == 2 or msg.get("method") == "tools/call":
                    raise
        return {}   # erisilemez (dongu ya return ya raise eder)

    def _post(self, msg: dict, timeout: float) -> dict:
        # Streamable HTTP: sunucu JSON ya da SSE (text/event-stream) ile
        # yanitlayabilir; her ikisini de kabul ettigimizi bildir. Notification
        # gibi yanitlar 202 + bos govde olabilir.
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   **self.headers}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        # net.urlopen_robust: uzak HTTP MCP'lerde kurumsal TLS araya-girme
        # dogrulamayi bozmasin (kademeli sertifika geri cekilmesi)
        from .. import net
        with net.urlopen_robust(self.url, method="POST", headers=headers,
                                data=json.dumps(msg).encode(),
                                timeout=timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            ctype = (resp.headers.get("Content-Type") or "").lower()
            body = resp.read()
            if not body:                       # 202 Accepted / bos govde
                return {}
            if "text/event-stream" in ctype:   # SSE cerceveli JSON-RPC yaniti
                return _parse_sse_message(body.decode("utf-8", "replace"))
            return json.loads(body)


@dataclass
class RunningExtension:
    extension_id: str
    name: str
    client: Any
    root: Path
    tools: list[dict[str, Any]] = field(default_factory=list)
    fingerprint: str = ""


@dataclass
class RunningMcp:
    mcp_id: str
    client: Any
    tools: list[dict[str, Any]] = field(default_factory=list)
    extensions: dict[str, RunningExtension] = field(default_factory=dict)
    tool_routes: dict[str, Any] = field(default_factory=dict)
    extension_errors: dict[str, str] = field(default_factory=dict)
    #: tool adi -> tool tanimi; schema/operation lookup'u hot path'te O(1)
    #: yapmak icin discover() sonunda doldurulur (Performance plani F6).
    tool_index: dict[str, dict[str, Any]] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    last_error: str = ""


class RuntimeModule(CoreModule):
    name = "runtime"
    requires = ("installer", "runtimes", "state")

    WATCHDOG_INTERVAL = 15.0   # saniye
    MAX_AUTO_RESTARTS = 5      # bu sayidan sonra kullanici mudahalesi beklenir
    #: uzanti (Power-Boost) baslatma eszamanlilik siniri (Performance plani
    #: F11): paralel baslat ama ayni anda cok fazla surec acma.
    MAX_EXTENSION_START_CONCURRENCY = 4
    #: status_view uzanti tarifi diskten okur; panel sicak yolunda her 5 sn
    #: glob+okuma yapmasin diye kisa onbellek (dis degisiklik TTL ile yakalanir)
    _EXT_DESC_TTL = 3.0

    def __init__(self):
        super().__init__()
        self._running: dict[str, RunningMcp] = {}
        self._last_errors: dict[str, str] = {}   # durmus olsa da hata gorunsun
        self._restarts: dict[str, int] = {}
        self._recovering: set[str] = set()
        self._recovery_tasks: dict[str, asyncio.Task] = {}
        # uzanti bazli kurtarma: tek bir Power-Boost coktugunde TEMEL MCP'yi
        # yeniden baslatmadan yalniz o uzanti toparlanir (anahtar: mcp#ext)
        self._ext_restarts: dict[str, int] = {}
        self._recovering_ext: set[str] = set()
        self._ext_desc_cache: dict[str, tuple[float, list]] = {}
        self._extension_sync_locks: dict[str, asyncio.Lock] = {}
        self._extension_sync_retry_after: dict[str, float] = {}
        self._watchdog: asyncio.Task | None = None
        # start_mcp singleflight (Performance plani F5): ayni MCP icin
        # eszamanli iki cagri (or. prewarm + ilk tool call) ayni baslatma
        # gorevini paylasir; cift cold-start maliyeti olusmaz.
        self._start_tasks: dict[str, asyncio.Task] = {}
        # stop_mcp, devam eden cold-start'i de sahiplenir.  Aksi halde
        # kullanici "Durdur" dedikten sonra initialize/discover tamamlanip MCP
        # yeniden _running'e girebilir.  _stopping yeni start cagrilarini bu
        # kisa pencere boyunca reddeder; kilit eszamanli stop'lari siralar.
        self._stopping: set[str] = set()
        self._stop_locks: dict[str, asyncio.Lock] = {}
        # tool cagri eszamanlilik siniri (Performance plani F8): bazi MCP'ler
        # tek-islemli; paralel cagri p95'i kotulestirir. mcp_id -> Semaphore.
        self._call_semaphores: dict[str, asyncio.Semaphore] = {}
        # Gateway tools/list onbellegi ve istemci list_changed bildirimleri
        # icin monoton katalog surumu. Yalniz AI'ya gorunen set degistiginde
        # artar; boylece her tools/call'da 200+ semayi yeniden islemeyiz.
        self._tool_catalog_revision = 0
        # canli (dogmus, henuz kapanmamis) tum MCP/uzanti surec PID'leri.
        # Yol-bazli yetim supurmesi bu PID'lere DOKUNMAZ — boylece bir
        # stop->start ya da probe->start devri sirasinda yeni baslayan mesru
        # sunucu yanlislikla oldurulmez.
        self._spawned_pids: set[int] = set()

    @property
    def tool_catalog_revision(self) -> int:
        return self._tool_catalog_revision

    def _touch_tool_catalog(self) -> None:
        self._tool_catalog_revision += 1

    def active_tool_count(self) -> int:
        """AI'ya su anda ilan edilebilen tool sayisini allocation yapmadan say.

        Process ``alive`` bayragi watchdog olayindan once degisebilir. Gateway
        snapshot anahtari bu hafif sayimi da kullanarak o kisa aralikta olu
        extension araclarini onbellekten yayinlamaz.
        """
        count = 0
        for running in self._running.values():
            if not running.client.alive:
                continue
            for tool in running.tools:
                route = running.tool_routes.get(tool.get("name", ""))
                if route is None or route.alive:
                    count += 1
        return count

    async def start(self) -> None:
        # acilista 'enabled' MCP'leri arka planda kaldir (UI bloklanmaz)
        self.spawn(self._autostart(), name="mcp-autostart")
        self._watchdog = self.spawn(
            self._watchdog_loop(), name="mcp-watchdog", critical=True
        )

    async def stop(self) -> None:
        if self._watchdog is not None:
            self._watchdog.cancel()
            try:
                await self._watchdog
            except asyncio.CancelledError:
                pass
            self._watchdog = None
        # paralel durdur: cok MCP'li kurulumda cikis saniyeler icinde bitsin
        # (her biri kendi Job Object'ini oldurur; birbirinden bagimsiz)
        await asyncio.gather(
            *(self.stop_mcp(mcp_id) for mcp_id in list(self._running)))

    async def health(self) -> Health:
        return Health(data={
            "running": {mid: r.client.alive
                        for mid, r in self._running.items()},
            "extensions": {
                mid: {eid: ext.client.alive
                      for eid, ext in running.extensions.items()}
                for mid, running in self._running.items()
                if running.extensions
            },
        })

    async def _autostart(self) -> None:
        installer = self.kernel.get_module("installer", InstallerModule)
        # Acilis dalgasi SINIRLI eszamanlilikla: tum enabled MCP'lerin ayni
        # anda subprocess spawn + initialize + kesif yapmasi acilistan sonraki
        # ilk 10-30 sn'de makineyi hissedilir yavaslatiyordu. prewarm ile ayni
        # sinir kullanilir; singleflight sayesinde prewarm'la cakisan hedefler
        # ayni gorevi paylasir (cift start yok).
        sem = asyncio.Semaphore(self.MAX_EXTENSION_START_CONCURRENCY)

        async def autostart_one(mcp_id: str) -> None:
            # ilk deneme basarisizsa kisa bekleyip BIR kez daha dene:
            # hizli yeniden baslatmada onceki surecin kilitleri (tekil
            # kaynak, yuva, hook) henuz serbest kalmamis olabiliyor
            async with sem:
                for attempt in (1, 2):
                    try:
                        await self.start_mcp(mcp_id)
                        return
                    except Exception as exc:
                        if attempt == 1:
                            await asyncio.sleep(3)
                            continue
                        logger.warning("Autostart hatasi %s: %s", mcp_id, exc)

        # paralel acilis (bounded): tek MCP'nin yavas baslamasi digerlerini
        # tamamen bekletmesin, ama sinirsiz surec patlamasi da olmasin
        await asyncio.gather(
            *(autostart_one(m["id"]) for m in installer.list_installed()
              if m.get("enabled")))

    # -- canli surec PID izleme (yetim supurmesi korumasi) -----------------------
    def _track_pid(self, pid: int) -> None:
        if pid:
            self._spawned_pids.add(int(pid))

    def _untrack_pid(self, pid: int) -> None:
        self._spawned_pids.discard(int(pid))

    def _sweep_excludes(self) -> set[int]:
        """Sweep aninda KORUNACAK PID'ler: o an canli tum MCP/uzanti sureci."""
        return set(self._spawned_pids)

    # -- yasam dongusu -----------------------------------------------------------
    def is_running(self, mcp_id: str) -> bool:
        r = self._running.get(mcp_id)
        return r is not None and r.client.alive

    def _client_for_recipe(
        self,
        mcp_id: str,
        recipe: dict[str, Any],
        root,
        *,
        log_path=None,
        on_notification=None,
        sweep_orphans: bool = True,
    ) -> Any:
        """Bir tarif icin istemci olustur; kurulu ve staging kokleri aynidir.

        sweep_orphans=False: kapanista yol-bazli yetim supurmesi yapilmaz
        (probe/dogrulama icin; ardindan ayni yolda gercek sunucu baslar).
        """
        runtimes = self.kernel.get_module("runtimes", RuntimesModule)
        init_timeout = initialize_timeout(
            recipe.get("initialize_timeout", DEFAULT_INITIALIZE_TIMEOUT)
        )
        if recipe["type"] == "http":
            # F4: kalici baglanti setting'i (varsayilan acik). Hata halinde
            # HttpClient otomatik urlopen_robust'a doner; davranis bozulmaz.
            persistent = True
            try:
                state: Any = self.kernel.get_module("state")
                persistent = bool(state.get(
                    "settings", "http_mcp_persistent_connections", True))
            except Exception:
                logger.debug("http persistent setting okunamadi", exc_info=True)
            return HttpClient(
                mcp_id,
                recipe["url"],
                recipe.get("env", {}),
                initialize_timeout_s=init_timeout,
                persistent=persistent,
            )

        if recipe.get("command"):
            command = list(recipe["command"]) + list(recipe.get("args", []))
        else:
            command = runtimes.command_for(
                recipe["type"],
                recipe.get("package", ""),
                recipe.get("args", []),
                root,
                recipe.get("env", {}).keys(),
                docker_spec=recipe.get("docker"),
            )
        env = dict(recipe.get("env", {}))
        if recipe["type"] == "npx":
            env.update(runtimes.npx_env(root))
        for key, value in runtimes.runtime_path_env().items():
            env.setdefault(key, value)
        return StdioClient(
            mcp_id,
            command,
            env,
            log_path or (root / "logs" / "runtime.log"),
            on_notification=on_notification,
            cwd=recipe.get("cwd") or str(root),
            initialize_timeout_s=init_timeout,
            sweep_orphans=sweep_orphans,
            on_started=self._track_pid,
            on_stopped=self._untrack_pid,
            live_pids_provider=self._sweep_excludes,
        )

    @staticmethod
    def _extension_descriptors(
        mcp_id: str, root: Path
    ) -> list[tuple[dict[str, Any], Path]]:
        """Hedef MCP altindaki etkin extension.json tariflerini oku.

        Uzantilar ayri MCP kurulumu degildir. Her biri hedefin
        ``extensions/<id>`` klasorunde yasayan ek bir tool provider'dir.
        Hedef kaldirilinca veya tasininca ayni yasam dongusunu izler.
        """
        extensions_root = root / "extensions"
        if not extensions_root.exists():
            return []
        out: list[tuple[dict[str, Any], Path]] = []
        for manifest_path in sorted(extensions_root.glob("*/extension.json")):
            if manifest_path.parent.name.startswith("."):
                continue
            try:
                descriptor = json.loads(
                    manifest_path.read_text(encoding="utf-8-sig")
                )
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("%s: uzanti tarifi okunamadi (%s): %s",
                               mcp_id, manifest_path, exc)
                continue
            if not isinstance(descriptor, dict) or not descriptor.get("id"):
                logger.warning("%s: gecersiz uzanti tarifi: %s",
                               mcp_id, manifest_path)
                continue
            if descriptor.get("target_id") not in (None, "", mcp_id):
                logger.warning("%s: baska hedefe ait uzanti atlandi: %s",
                               mcp_id, descriptor.get("id"))
                continue
            if descriptor.get("enabled", True):
                out.append((descriptor, manifest_path.parent))
        return out

    def _extension_descriptors_cached(
        self, mcp_id: str, root: Path
    ) -> list[tuple[dict[str, Any], Path]]:
        """status_view sicak yolu icin TTL onbellekli uzanti tarifi okuma.

        Yasam dongusu yollari (start/recover) tazelik icin dogrudan statik
        ``_extension_descriptors``i kullanir; burasi yalniz gorunum icindir.
        """
        now = time.monotonic()
        cached = self._ext_desc_cache.get(mcp_id)
        if cached is not None and now - cached[0] <= self._EXT_DESC_TTL:
            return cached[1]
        fresh = self._extension_descriptors(mcp_id, root)
        self._ext_desc_cache[mcp_id] = (now, fresh)
        return fresh

    @staticmethod
    def _resolve_extension_recipe(
        descriptor: dict[str, Any], extension_root: Path, target_root: Path
    ) -> dict[str, Any]:
        recipe = dict(descriptor.get("install") or {})
        if not recipe:
            raise McpError(t(
                "runtime.extension_recipe_missing",
                extension=descriptor.get("id", "uzanti"),
            ))
        replacements = {
            "${EXTENSION_ROOT}": str(extension_root),
            "${TARGET_ROOT}": str(target_root),
        }

        def resolve(value: Any) -> Any:
            if not isinstance(value, str):
                return value
            replaced = False
            for marker, path in replacements.items():
                if marker in value:
                    value = value.replace(marker, path)
                    replaced = True
            if replaced:
                value = os.path.normpath(value)
            return value

        recipe["command"] = [
            resolve(item) for item in recipe.get("command", [])
        ]
        recipe["args"] = [resolve(item) for item in recipe.get("args", [])]
        recipe["cwd"] = resolve(
            recipe.get("cwd") or "${EXTENSION_ROOT}"
        )
        recipe["env"] = {
            str(key): resolve(value)
            for key, value in dict(recipe.get("env", {})).items()
        }
        recipe.setdefault("type", "stdio")
        recipe.setdefault("package", "")
        recipe.setdefault("initialize_timeout", DEFAULT_INITIALIZE_TIMEOUT)
        return recipe

    @staticmethod
    def _extension_fingerprint(descriptor: dict[str, Any]) -> str:
        """Canli uzantinin disk tarifiyle ayni build olup olmadigini belirle."""
        stable = {
            "id": descriptor.get("id"),
            "version": descriptor.get("version"),
            "updated": descriptor.get("updated"),
            "content_sha256": descriptor.get("content_sha256"),
            "install": descriptor.get("install") or {},
        }
        return json.dumps(stable, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), default=str)

    async def _open_extension(
        self, running: RunningMcp, target_root: Path,
        descriptor: dict[str, Any], extension_root: Path,
    ) -> RunningExtension:
        """Bir uzanti client'ini ac; route listesine henuz dokunma."""
        extension_id = str(descriptor["id"])
        recipe = self._resolve_extension_recipe(
            descriptor, extension_root, target_root)
        log_path = extension_root / "logs" / "runtime.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        client = self._client_for_recipe(
            f"{running.mcp_id}#{extension_id}",
            recipe,
            extension_root,
            log_path=log_path,
            on_notification=self._make_notifier(running.mcp_id),
        )
        await client.open()
        return RunningExtension(
            extension_id=extension_id,
            name=str(descriptor.get("name") or extension_id),
            client=client,
            root=extension_root,
            fingerprint=self._extension_fingerprint(descriptor),
        )

    async def _start_extensions(
        self, running: RunningMcp, target_root: Path
    ) -> None:
        """Kurulu uzantilari ac; tek uzanti hatasi temel MCP'yi dusurmesin.

        Uzanti baslatma PARALEL ve SINIRLI (Performance plani F11): bir yavas
        uzanti ana MCP start suresini uzatmasin; ayni anda cok fazla surec
        acilmasin diye ``MAX_EXTENSION_START_CONCURRENCY`` ile kisitlanir."""
        descriptors = list(self._extension_descriptors(
            running.mcp_id, target_root))
        if not descriptors:
            return
        sem = asyncio.Semaphore(self.MAX_EXTENSION_START_CONCURRENCY)

        async def _start_one(descriptor, extension_root) -> None:
            extension_id = str(descriptor["id"])
            async with sem:
                try:
                    running.extensions[extension_id] = await self._open_extension(
                        running, target_root, descriptor, extension_root)
                    running.extension_errors.pop(extension_id, None)
                except Exception as exc:
                    detail = str(exc)
                    running.extension_errors[extension_id] = detail
                    logger.warning("%s: %s uzantisi baslatilamadi: %s",
                                   running.mcp_id, extension_id, detail)
                    await self.emit("mcp.extension.failed", {
                        "id": running.mcp_id,
                        "extension": extension_id,
                        "error": detail,
                    })

        await asyncio.gather(
            *(_start_one(desc, root) for desc, root in descriptors))

    async def sync_extensions(self, mcp_id: str | None = None) -> list[str]:
        """Diskteki Power-Boost tariflerini canli runtime ile esitle.

        Boost Center ayri bir EXE'dir. Calisan gateway ozel bir porttaysa eski
        surumler onu bulamayip extension.json'i yazsa da hedef MCP'yi yeniden
        yukleyemiyordu. UI kurulu uzantiyi sayarken gateway yalniz temel
        araclari ilan ediyor, kataloglar ayrisiyordu. Bu reconcile yolu yeni,
        guncellenmis ve kaldirilmis uzantilari temel MCP'yi dusurmeden yakalar.
        """
        targets = ([mcp_id] if mcp_id else list(self._running.keys()))
        synced: list[str] = []
        for target_id in targets:
            running = self._running.get(target_id)
            if running is None or not running.client.alive:
                continue
            lock = self._extension_sync_locks.setdefault(
                target_id, asyncio.Lock())
            async with lock:
                running = self._running.get(target_id)
                if running is None or not running.client.alive:
                    continue
                target_root = paths.mcps_root() / target_id
                descriptors = {
                    str(descriptor["id"]): (descriptor, extension_root)
                    for descriptor, extension_root in self._extension_descriptors(
                        target_id, target_root)
                }
                self._ext_desc_cache.pop(target_id, None)
                changed = False
                original_extensions = dict(running.extensions)
                new_clients: list[Any] = []
                retired_clients: list[Any] = []

                # Diskten kaldirilan/devre disi bir uzanti canli route'ta
                # kalmasin. Eski client katalog atomik yenilenene kadar acik
                # tutulur; eszamanli tool cagrisi olu route'a dusmez.
                for extension_id in sorted(
                        set(running.extensions) - set(descriptors)):
                    old = running.extensions.pop(extension_id)
                    running.extension_errors.pop(extension_id, None)
                    self._extension_sync_retry_after.pop(
                        f"{target_id}#{extension_id}", None)
                    retired_clients.append(old.client)
                    changed = True

                for extension_id, (descriptor, extension_root) in descriptors.items():
                    fingerprint = self._extension_fingerprint(descriptor)
                    current = running.extensions.get(extension_id)
                    if current is not None and current.client.alive \
                            and current.fingerprint == fingerprint:
                        continue
                    # Watchdog olu client'i kendi recovery politikasiyla ele
                    # alir; iki ayri yeniden baslatma akisinin yarismasini onle.
                    if current is not None and not current.client.alive:
                        continue
                    retry_key = f"{target_id}#{extension_id}"
                    if time.monotonic() < self._extension_sync_retry_after.get(
                            retry_key, 0.0):
                        continue
                    try:
                        replacement = await self._open_extension(
                            running, target_root, descriptor, extension_root)
                    except Exception as exc:
                        running.extension_errors[extension_id] = str(exc)
                        self._extension_sync_retry_after[retry_key] = (
                            time.monotonic() + 30.0)
                        logger.warning("%s: disk/canli uzanti esitleme hatasi: %s",
                                       retry_key, exc)
                        await self.emit("mcp.extension.failed", {
                            "id": target_id, "extension": extension_id,
                            "error": str(exc),
                        })
                        continue
                    running.extensions[extension_id] = replacement
                    new_clients.append(replacement.client)
                    running.extension_errors.pop(extension_id, None)
                    self._extension_sync_retry_after.pop(retry_key, None)
                    if current is not None:
                        retired_clients.append(current.client)
                    changed = True
                    await self.emit("mcp.extension.synced", {
                        "id": target_id, "extension": extension_id,
                        "updated": current is not None,
                    })

                if changed:
                    try:
                        await self.discover(target_id)
                    except BaseException:
                        # Kesif basarisizsa eski katalog+route hala gecerli;
                        # haritayi geri al ve yalniz yeni acilanlari kapat.
                        running.extensions = original_extensions
                        await asyncio.gather(
                            *(client.close() for client in new_clients),
                            return_exceptions=True)
                        raise
                    await asyncio.gather(
                        *(client.close() for client in retired_clients),
                        return_exceptions=True)
                    synced.append(target_id)
        return synced

    async def probe_install(
        self, mcp_id: str, recipe: dict[str, Any], install_root
    ) -> dict[str, Any]:
        """Yeni kurulumu MCP initialize ile dogrula, kalici surec birakma.

        Kurulum NIHAI yolunda yapilir (venv betikleri mutlak yol gomer;
        tasinan venv calismaz) — dogrulama da ayni kokte kosulur.
        """
        log_path = install_root / "logs" / "runtime.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        client = self._client_for_recipe(
            f"{mcp_id}-kurulum-dogrulama",
            recipe,
            install_root,
            log_path=log_path,
            # Probe kapaninca yol-bazli supurme YAPMA: hemen ardindan ayni
            # install_root'ta gercek start_mcp baslar; supurme (komut satiri
            # ayni yolu tasidigi icin) o sunucuyu oldururdu — ILK KURULUM
            # HATASININ asil nedeni buydu. Probe'un kendi agaci Job Object
            # ile zaten guvenle sonlandirilir.
            sweep_orphans=False,
        )
        result: dict[str, Any] = {
            "process_spawn": "skipped",
            "initialize": "skipped",
            "initialized_notification": "skipped",
            "tools_list": "skipped",
            "tool_count": 0,
            "resources_list": "unsupported",
            "prompts_list": "unsupported",
            "capabilities": {},
            "server_info": {},
            "error": "",
        }
        try:
            # initialize + notifications/initialized HARD gate'tir: basarisizsa
            # exception yukari gider ve kurulum geri alinir (eski davranis).
            await client.open()
            result["process_spawn"] = "ok"
            result["initialize"] = "ok"
            result["initialized_notification"] = "ok"
            result["server_info"] = dict(client.server_info)
            # tools/list NON-FATAL: 0 arac mesru olabilir (resources/prompts
            # MCP'si), ama protokol hatasi sonuca yazilir (kullaniciya "kuruldu
            # ama tool listelenemedi" net gosterilebilsin). Initialize-only MCP'yi
            # bilerek bozmamak icin install'i fail ETMEZ.
            try:
                tools = await _discover_tools(client, mcp_id)
                result["tools_list"] = "ok"
                result["tool_count"] = len(tools)
            except Exception as exc:
                result["tools_list"] = "failed"
                result["error"] = f"tools/list: {exc}"
                logger.warning("%s: probe tools/list basarisiz: %s",
                               mcp_id, exc)
            # Capability ozeti + OPSIYONEL resources/prompts probe:
            # yalniz server initialize'da capability bildirdiyse denenir; yoksa
            # 'unsupported' (tools disi MCP'ler 'bozuk' gorunmesin).
            caps = dict(getattr(client, "capabilities", {}) or {})
            result["capabilities"] = {
                "tools": "tools" in caps,
                "resources": "resources" in caps,
                "prompts": "prompts" in caps,
            }
            for cap, rpc_method, key in (
                    ("resources", "resources/list", "resources_list"),
                    ("prompts", "prompts/list", "prompts_list")):
                if cap not in caps:
                    continue   # zaten "unsupported"
                try:
                    await client.request(rpc_method, {})
                    result[key] = "ok"
                except Exception:
                    result[key] = "failed"
            return result
        finally:
            await client.close()

    async def start_mcp(self, mcp_id: str) -> RunningMcp:
        """MCP'yi baslat — SINGLEFLIGHT (Performance plani F5).

        Ayni MCP icin eszamanli cagrilar (prewarm + ilk tool call gibi) ayni
        baslatma gorevini paylasir; ikinci cagri yeni bir cold-start baslatmaz,
        devam eden gorevi bekler."""
        if mcp_id in self._stopping:
            raise McpError(t("runtime.stopping", mcp_id=mcp_id))
        if self.is_running(mcp_id):
            return self._running[mcp_id]
        return await self.ensure_start_task(mcp_id)

    def ensure_start_task(self, mcp_id: str) -> "asyncio.Future":
        """Singleflight baslatma gorevini dondur (yoksa olustur) — AWAIT ETMEZ.

        Cold-start bounded_wait gorevi IPTAL ETMEDEN beklemek
        ister: ``asyncio.wait_for`` awaiter'i iptal edip ``finally``da
        ``_start_tasks``'i pop etseydi arka plan baslatma takipsiz kalir ve bir
        sonraki cagri CIFT start baslatirdi. Bu yuzden temizlik awaiter
        iptalinde DEGIL, gorev gercekten bittiginde (done-callback) yapilir;
        boylece gorev daima tekrar kullanilabilir kalir (cift start yok)."""
        if mcp_id in self._stopping:
            stopping_fut: asyncio.Future = (
                asyncio.get_running_loop().create_future())
            stopping_fut.set_exception(
                McpError(t("runtime.stopping", mcp_id=mcp_id)))
            return stopping_fut
        if self.is_running(mcp_id):
            # get_running_loop: bu metot daima calisan loop icinden cagrilir
            # (asagidaki ensure_future de oyle); get_event_loop 3.12+ deprecated.
            fut: asyncio.Future = asyncio.get_running_loop().create_future()
            fut.set_result(self._running[mcp_id])
            return fut
        existing = self._start_tasks.get(mcp_id)
        if existing is not None and not existing.done():
            return existing
        task: asyncio.Task = asyncio.ensure_future(self._start_mcp_inner(mcp_id))
        self._start_tasks[mcp_id] = task

        def _cleanup(done_task: asyncio.Task, _id=mcp_id) -> None:
            if self._start_tasks.get(_id) is done_task:
                self._start_tasks.pop(_id, None)

        task.add_done_callback(_cleanup)
        return task

    async def prewarm_enabled(self) -> dict[str, str]:
        """Enabled kurulu MCP'leri arka planda isit (Performance plani F5).

        Hedef: AI tool cagrisi geldiginde MCP zaten running + discovered olsun;
        cold-start kullanici cagrisina BINMESIN. Gateway start sonrasi background
        cagrilir (UI'yi bloklamaz). Her MCP singleflight ile baslar; hata olursa
        last_error yazilir ve tool cagrisi aninda tekrar uzun bekleme yapmaz.
        Es zamanli surec patlamasini onlemek icin bounded."""
        installer = self.kernel.get_module("installer", InstallerModule)
        results: dict[str, str] = {}
        sem = asyncio.Semaphore(self.MAX_EXTENSION_START_CONCURRENCY)

        async def _warm(mcp_id: str) -> None:
            async with sem:
                try:
                    await self.start_mcp(mcp_id)
                    results[mcp_id] = "ok"
                except Exception as exc:
                    self._last_errors[mcp_id] = str(exc)
                    results[mcp_id] = f"error: {exc}"
                    logger.info("prewarm: %s isitilamadi: %s", mcp_id, exc)

        targets = [m["id"] for m in installer.list_installed()
                   if m.get("id") and m.get("enabled", True)
                   and not self.is_running(m["id"])]
        if targets:
            await asyncio.gather(*(_warm(mid) for mid in targets))
            logger.info("prewarm: %d MCP islendi (%d ok)", len(results),
                        sum(1 for v in results.values() if v == "ok"))
        return results

    async def _start_mcp_inner(self, mcp_id: str) -> RunningMcp:
        if self.is_running(mcp_id):
            return self._running[mcp_id]
        installer = self.kernel.get_module("installer", InstallerModule)
        manifest = installer.manifest(mcp_id)
        if manifest is None:
            raise McpError(t("common.not_installed", mcp_id=mcp_id))
        recipe = manifest["install"]
        root = paths.mcps_root() / mcp_id
        client = self._client_for_recipe(
            mcp_id,
            recipe,
            root,
            on_notification=self._make_notifier(mcp_id),
        )
        try:
            await client.open()
        except FileNotFoundError as exc:
            self._last_errors[mcp_id] = f"Calistirilabilir bulunamadi: {exc}"
            raise McpError(self._last_errors[mcp_id]) from exc
        except Exception as exc:
            detail = str(exc)
            # altyapi-duzeyi ipucu: venv betikleri/trampoline'lar mutlak yol
            # gomer; tasinmis/bozulmus paket agaci bu hatayla kendini belli
            # eder ve calistirmayi tekrarlamak COZMEZ — temiz yeniden kurulum
            # gerekir. (Paket adina ozel degil; uv bizim kurulum altyapimiz.)
            if "uv trampoline failed to canonicalize" in detail.lower():
                detail += (" Cozum: paket agaci bozulmus gorunuyor; "
                           "Yuklu MCP'ler ekranindaki 'Onar' ile ayni "
                           "surumu temiz yeniden kurun.")
            self._last_errors[mcp_id] = detail
            try:
                await client.close()
            except Exception:
                logger.exception("%s: basarisiz acilis temizlenemedi", mcp_id)
            raise McpError(detail) from exc

        running = RunningMcp(mcp_id=mcp_id, client=client)
        self._running[mcp_id] = running
        try:
            await self._start_extensions(running, root)
            await self.discover(mcp_id)
        # CancelledError, Python 3.11+'da BaseException'dir. stop_mcp devam
        # eden start'i iptal ettiginde de tum surec/uzanti kaynaklari kapanmali.
        except BaseException:
            self._running.pop(mcp_id, None)
            await asyncio.gather(
                *(ext.client.close()
                  for ext in running.extensions.values()),
                return_exceptions=True,
            )
            await client.close()
            raise
        self._last_errors.pop(mcp_id, None)
        await self.emit("mcp.started", {
            "id": mcp_id, "tools": len(running.tools),
            "extensions": len(running.extensions),
            "server": client.server_info.get("name", mcp_id)})
        return running

    def _make_notifier(self, mcp_id: str):
        async def on_notification(method: str, params: dict) -> None:
            if method == "notifications/tools/list_changed":
                logger.info("%s: tool listesi degisti, yeniden kesfediliyor",
                            mcp_id)
                await self.discover(mcp_id)
                await self.emit("mcp.tools.changed", {"id": mcp_id})
        return on_notification

    # -- watchdog: coken MCP'yi otomatik toparla ----------------------------------
    async def _watchdog_loop(self) -> None:
        while True:
            await asyncio.sleep(self.WATCHDOG_INTERVAL)
            try:
                await self.sync_extensions()
            except Exception:
                logger.exception("Power-Boost disk/canli esitleme turu basarisiz")
            for mcp_id, running in list(self._running.items()):
                if not running.client.alive:
                    # TEMEL MCP coktu: komple kurtar (uzantilar da onunla gelir)
                    if mcp_id in self._recovering:
                        continue
                    self._running.pop(mcp_id, None)
                    self._touch_tool_catalog()
                    await self._close_running(running)
                    self._last_errors[mcp_id] = (
                        "Temel MCP sureci beklenmedik sekilde kapandi")
                    await self.emit("mcp.crashed", {"id": mcp_id})
                    if self._restarts.get(mcp_id, 0) >= self.MAX_AUTO_RESTARTS:
                        self._last_errors[mcp_id] = (
                            f"Surec {self.MAX_AUTO_RESTARTS} kez coktu; "
                            "otomatik yeniden baslatma durduruldu. Loglari "
                            "inceleyin.")
                        continue
                    self._recovering.add(mcp_id)
                    task = self.spawn(
                        self._recover(mcp_id), name=f"recover-{mcp_id}")
                    self._recovery_tasks[mcp_id] = task
                    continue
                # TEMEL CALISIYOR: yalniz coken Power-Boost uzantilarini
                # toparla — temel MCP ve saglikli uzantilara dokunma (P2).
                dead = [eid for eid, ext in running.extensions.items()
                        if not ext.client.alive
                        and f"{mcp_id}#{eid}" not in self._recovering_ext
                        and self._ext_restarts.get(f"{mcp_id}#{eid}", 0)
                        < self.MAX_AUTO_RESTARTS]
                if not dead:
                    continue
                for eid in dead:
                    self._recovering_ext.add(f"{mcp_id}#{eid}")
                # all_tools olu route client'larini hemen filtreler; bu anda
                # AI'ya gorunen katalog degisti ve gateway haber verilmelidir.
                self._touch_tool_catalog()
                await self.emit("mcp.extension.crashed",
                                {"id": mcp_id, "extensions": dead})
                self.spawn(self._recover_extensions(mcp_id, dead),
                           name=f"recover-ext-{mcp_id}")

    async def _recover(self, mcp_id: str) -> None:
        attempts = self._restarts.get(mcp_id, 0)
        try:
            await asyncio.sleep(min(2 ** attempts, 30))
            await self.start_mcp(mcp_id)
            self._restarts[mcp_id] = attempts + 1
            await self.emit("mcp.recovered",
                            {"id": mcp_id, "restarts": attempts + 1})
        except Exception as exc:
            self._restarts[mcp_id] = attempts + 1
            self._last_errors[mcp_id] = f"Yeniden baslatma denemesi: {exc}"
        finally:
            self._recovering.discard(mcp_id)
            current = asyncio.current_task()
            if self._recovery_tasks.get(mcp_id) is current:
                self._recovery_tasks.pop(mcp_id, None)

    async def _recover_extensions(self, mcp_id: str,
                                  ext_ids: list[str]) -> None:
        """Coken Power-Boost uzantilarini temel MCP'yi durdurmadan toparla."""
        running = self._running.get(mcp_id)
        if running is None:
            for eid in ext_ids:
                self._recovering_ext.discard(f"{mcp_id}#{eid}")
            return
        root = paths.mcps_root() / mcp_id
        descriptors = {
            str(d["id"]): (d, er)
            for d, er in self._extension_descriptors(mcp_id, root)
        }
        changed = False
        for eid in ext_ids:
            key = f"{mcp_id}#{eid}"
            attempts = self._ext_restarts.get(key, 0)
            try:
                old = running.extensions.get(eid)
                if old is not None:
                    try:
                        await old.client.close()
                    except Exception:
                        logger.debug("%s: eski uzanti kapatilamadi", key,
                                     exc_info=True)
                pair = descriptors.get(eid)
                if pair is None:
                    # uzanti diskten kaldirilmis: sadece dusur
                    running.extensions.pop(eid, None)
                    running.extension_errors.pop(eid, None)
                    changed = True
                    continue
                descriptor, ext_root = pair
                await asyncio.sleep(min(2 ** attempts, 30))
                running.extensions[eid] = await self._open_extension(
                    running, root, descriptor, ext_root)
                running.extension_errors.pop(eid, None)
                self._ext_restarts[key] = attempts + 1
                changed = True
                await self.emit("mcp.extension.recovered",
                                {"id": mcp_id, "extension": eid,
                                 "restarts": attempts + 1})
            except Exception as exc:
                self._ext_restarts[key] = attempts + 1
                running.extension_errors[eid] = str(exc)
                changed = True
                logger.warning("%s: uzanti kurtarilamadi: %s", key, exc)
            finally:
                self._recovering_ext.discard(key)
        # route haritasini yenile: kurtarilan uzanti araclari geri gelir,
        # kalici olen uzantinin araclari listeden duser (P3 kalici cozum)
        if changed and running.client.alive:
            try:
                await self.discover(mcp_id)
            except Exception:
                logger.debug("%s: uzanti kurtarma sonrasi kesif basarisiz",
                             mcp_id, exc_info=True)

    def reset_recovery(self, mcp_id: str) -> None:
        """Kullanici elle baslatinca otomatik-restart sayaci sifirlanir."""
        self._restarts.pop(mcp_id, None)
        self._last_errors.pop(mcp_id, None)
        # bu MCP'ye ait uzanti kurtarma sayaclarini da sifirla
        prefix = f"{mcp_id}#"
        for key in [k for k in self._ext_restarts if k.startswith(prefix)]:
            self._ext_restarts.pop(key, None)

    async def stop_mcp(self, mcp_id: str) -> None:
        lock = self._stop_locks.setdefault(mcp_id, asyncio.Lock())
        async with lock:
            self._stopping.add(mcp_id)
            try:
                recovery = self._recovery_tasks.pop(mcp_id, None)
                if recovery is not None and recovery is not asyncio.current_task():
                    recovery.cancel()
                    try:
                        await recovery
                    except asyncio.CancelledError:
                        pass
                self._recovering.discard(mcp_id)

                # Bir MCP initialize/discover asamasindayken stop gelirse start
                # gorevini bekletmeden iptal et ve onun BaseException cleanup'ini
                # tamamlamadan paket dosyalarini tasima/silme islemlerine donme.
                starting = self._start_tasks.get(mcp_id)
                if starting is not None and starting is not asyncio.current_task() \
                        and not starting.done():
                    starting.cancel()
                    try:
                        await starting
                    except asyncio.CancelledError:
                        pass

                # yeniden baslatista limit/transport degisebilir; bayat semafor
                # kalmasin
                self._call_semaphores.pop(mcp_id, None)
                running = self._running.pop(mcp_id, None)
                if running is not None:
                    self._touch_tool_catalog()
                    await self._close_running(running)
                    await self.emit("mcp.stopped", {"id": mcp_id})
            finally:
                self._stopping.discard(mcp_id)

    @staticmethod
    async def _close_running(running: RunningMcp) -> None:
        """Temel MCP ve tum uzantilarini hata izolasyonuyla kapat."""
        await asyncio.gather(
            *(ext.client.close()
              for ext in running.extensions.values()),
            running.client.close(),
            return_exceptions=True,
        )

    async def restart_mcp(self, mcp_id: str) -> RunningMcp:
        await self.stop_mcp(mcp_id)
        return await self.start_mcp(mcp_id)

    # -- kesif & cagri ------------------------------------------------------------
    async def discover(self, mcp_id: str) -> list[dict[str, Any]]:
        running = self._running[mcp_id]
        tools: list[dict[str, Any]] = []
        routes: dict[str, Any] = {}

        base_tools = await _discover_tools(running.client, mcp_id)
        for tool in base_tools:
            name = str(tool.get("name", ""))
            if not name:
                continue
            tools.append(tool)
            routes[name] = running.client

        # Uzanti (Power-Boost) tool kesfini PARALEL yap (Performance plani F10):
        # bir yavas uzanti tum kesfi (ve dolayli olarak cold tool-call suresini)
        # uzatmasin. Sonuclar deterministik sirayla islenir ki cakisma kuralı
        # (once gelen kazanir) base + uzanti sirasina sadik kalsin.
        live_exts = [(eid, ext) for eid, ext in running.extensions.items()
                     if ext.client.alive]

        async def _discover_one(eid: str, ext: RunningExtension):
            try:
                return eid, ext, await _discover_tools(ext.client, mcp_id), ""
            except Exception as exc:
                return eid, ext, None, str(exc)

        ext_results = await asyncio.gather(
            *(_discover_one(eid, ext) for eid, ext in live_exts))

        for extension_id, extension, ext_tools, err in ext_results:
            if ext_tools is None:
                running.extension_errors[extension_id] = err
                logger.warning("%s: %s uzanti araclari kesfedilemedi: %s",
                               mcp_id, extension_id, err)
                continue
            extension.tools = ext_tools
            for tool in extension.tools:
                name = str(tool.get("name", ""))
                if not name:
                    continue
                if name in routes:
                    detail = (
                        f"'{name}' arac adi temel MCP veya baska uzanti "
                        "ile cakisti; uzanti araci atlandi"
                    )
                    running.extension_errors[extension_id] = detail
                    logger.warning("%s: %s: %s",
                                   mcp_id, extension_id, detail)
                    continue
                decorated = dict(tool)
                decorated["description"] = (
                    f"[Power-Boost: {extension.name}] "
                    f"{tool.get('description', '')}"
                ).strip()
                tools.append(decorated)
                routes[name] = extension.client
        running.tools = tools
        running.tool_routes = routes
        # hot path lookup'u icin tool adi -> tanim indeksi (F6)
        running.tool_index = {
            str(t.get("name", "")): t for t in tools if t.get("name")}
        self._touch_tool_catalog()
        await self.emit("mcp.discovered", {
            "id": mcp_id,
            "count": len(tools),
            "extensions": len(running.extensions),
        })
        return tools

    def _concurrency_limit(self, mcp_id: str) -> int:
        """MCP icin eszamanli tool cagri siniri (Performance plani F8).

        Manifest ``install.max_concurrent_calls`` varsa onu, yoksa transport
        varsayilanini kullanir: stdio=4, http=8 (http MCP'ler genelde paralel
        cagriyi daha iyi yonetir)."""
        running = self._running.get(mcp_id)
        is_http = isinstance(running.client, HttpClient) if running else False
        try:
            installer = self.kernel.get_module("installer", InstallerModule)
            recipe = (installer.manifest(mcp_id) or {}).get("install", {}) or {}
            val = recipe.get("max_concurrent_calls")
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                # Bozuk/guvenilmeyen manifest binlerce bekleyen coroutine icin
                # sinirsiz kapı acmasin; stdio/http icin 64 yeterince yuksek.
                return min(val, 64)
        except Exception:
            logger.debug("%s: max_concurrent_calls okunamadi", mcp_id,
                         exc_info=True)
        return 8 if is_http else 4

    def _semaphore_for(self, mcp_id: str) -> asyncio.Semaphore:
        sem = self._call_semaphores.get(mcp_id)
        if sem is None:
            sem = asyncio.Semaphore(self._concurrency_limit(mcp_id))
            self._call_semaphores[mcp_id] = sem
        return sem

    async def call_tool(self, mcp_id: str, tool: str,
                        arguments: dict[str, Any],
                        *, metrics: dict[str, Any] | None = None) -> Any:
        if not self.is_running(mcp_id):
            await self.start_mcp(mcp_id)
        running = self._running.get(mcp_id)
        if running is None or not running.client.alive:
            raise McpError(t("runtime.process_not_running", mcp_id=mcp_id))
        client = running.tool_routes.get(tool)
        if client is None:
            raise McpError(t(
                "runtime.unknown_tool", mcp_id=mcp_id, tool=tool))
        # F8: per-MCP eszamanlilik siniri; kuyrukta beklenen sure olculur
        # (perf_json.queue_wait_ms). Yuksekse sorun tool degil concurrency.
        sem = self._semaphore_for(mcp_id)
        wait0 = time.perf_counter()
        async with sem:
            if metrics is not None:
                metrics["queue_wait_ms"] = round(
                    (time.perf_counter() - wait0) * 1000, 1)
            return await client.request(
                "tools/call", {"name": tool, "arguments": arguments},
                timeout=TOOL_CALL_TIMEOUT)

    # -- gorunumler --------------------------------------------------------------
    def tool_routing_view(self) -> list[dict[str, Any]]:
        """Tum calisan MCP'ler icin tool routing tablosu: hangi gorunur
        ad hangi gercek MCP/uzanti tool'una gidiyor + cakismalar."""
        rows: list[dict[str, Any]] = []
        for mcp_id, running in self._running.items():
            ext_clients = {eid: ext.client
                           for eid, ext in running.extensions.items()}
            rows.extend(_routing_rows(
                mcp_id, running.tools, running.tool_routes,
                ext_clients, running.extension_errors))
        return rows

    def all_tools(self) -> list[dict[str, Any]]:
        """Gateway icin birlesik tool listesi; adlar '<mcp>__<tool>'."""
        out = []
        for mcp_id, running in self._running.items():
            if not running.client.alive:
                continue
            extension_clients = {
                id(extension.client)
                for extension in running.extensions.values()
                if extension.client.alive
            }
            for tool in running.tools:
                # P3: bir uzanti coktuyse araclari bir sonraki kesfe kadar
                # running.tools'ta kalir; route client'i olu olani ILAN ETME
                # (yoksa AI cagrisi olu surece gidip hata alirdi)
                route = running.tool_routes.get(tool["name"])
                if route is not None and not route.alive:
                    continue
                tool_row: dict[str, Any] = {
                    "name": f"{mcp_id}__{tool['name']}",
                    "description": f"[{mcp_id}] {tool.get('description', '')}",
                    "inputSchema": tool.get("inputSchema",
                                            {"type": "object", "properties": {}}),
                    # annotations (readOnlyHint vb.) AYNEN gecirilir: istemci
                    # onay politikasini bunlara gore kurar — dusurulurse
                    # ChatGPT gibi istemciler HER tool'u potansiyel yikici
                    # sayip her cagrida izin sorar. title/outputSchema da
                    # ayni sekilde kayipsiz tasinir.
                    **{k: tool[k] for k in ("annotations", "title",
                                            "outputSchema") if k in tool},
                    "_mcp": mcp_id, "_tool": tool["name"],
                    # Gateway bu dahili bayrakla Power-Boost araclarini
                    # katalog siniri uygulayan istemcilerde one alir. Alan
                    # tools/list yanitina sizmaz; yalniz siralama/metrik icin.
                    "_power_boost": id(route) in extension_clients,
                }
                out.append(tool_row)
        return out

    def tools_of(self, mcp_id: str) -> list[dict[str, Any]]:
        """Tek MCP'nin tool tanimlari (Test Araclari paneli icin)."""
        running = self._running.get(mcp_id)
        if running is None or not running.client.alive:
            return []
        return [{"name": t.get("name", ""),
                 "description": t.get("description", ""),
                 "inputSchema": t.get("inputSchema",
                                      {"type": "object", "properties": {}})}
                for t in running.tools]

    def status_view(self) -> list[dict[str, Any]]:
        installer = self.kernel.get_module("installer", InstallerModule)
        out = []
        for manifest in installer.list_installed():
            mcp_id = manifest["id"]
            running = self._running.get(mcp_id)
            root = paths.mcps_root() / mcp_id
            descriptors = self._extension_descriptors_cached(mcp_id, root)
            extension_view = []
            for descriptor, _ in descriptors:
                extension_id = str(descriptor["id"])
                active = (
                    running.extensions.get(extension_id)
                    if running is not None else None
                )
                extension_view.append({
                    "id": extension_id,
                    "name": descriptor.get("name", extension_id),
                    "tools": (
                        len(active.tools) if active is not None
                        else len(descriptor.get("tools", []))
                    ),
                    "running": bool(
                        active is not None and active.client.alive
                    ),
                    "enabled": descriptor.get("enabled", True),
                    "version": descriptor.get("version", ""),
                })
            out.append({
                **{k: manifest.get(k) for k in
                   ("id", "name", "source", "source_id", "version", "enabled")},
                "description": manifest.get("description", ""),
                "created": manifest.get("created", 0),
                "updated": manifest.get("updated", 0),
                "install_type": manifest["install"]["type"],
                "args": manifest["install"].get("args", []),
                "env": manifest["install"].get("env", {}),
                # alan tanimi yoksa env'den turet: Yapilandir formu HER MCP
                # icin ozellesir, ham editore yalniz env'siz tarifte duser
                "config_fields": derive_config_fields(manifest["install"]),
                "field_values": manifest.get("field_values", {}),
                "initialize_timeout": manifest["install"].get(
                    "initialize_timeout", DEFAULT_INITIALIZE_TIMEOUT),
                "running": self.is_running(mcp_id),
                "tools": len(running.tools) if running else 0,
                "extensions": extension_view,
                "extension_errors": (
                    dict(running.extension_errors) if running else {}
                ),
                "last_error": self._last_errors.get(mcp_id, ""),
                "restarts": self._restarts.get(mcp_id, 0),
                "dir": str(paths.mcps_root() / mcp_id),
                # Dashboard UI verisi: kurulum saglik/runtime/probe ozeti
                "health": manifest.get("health", {}),
                "resolved_runtime": manifest.get("resolved_runtime", {}),
                "probe": manifest.get("probe", {}),
                "has_rollback": bool(
                    (manifest.get("last_known_good") or {}).get("backup")),
                # veri dizini tasinmis pip MCP'si — paket ortami yeni
                # konumda yeniden kurulmali (panel "Onar" rozeti gosterir).
                "needs_reinstall": bool(manifest.get("needs_reinstall")),
                "needs_reinstall_reason": manifest.get(
                    "needs_reinstall_reason", ""),
            })
        return out
