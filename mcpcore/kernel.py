"""Core Kernel - modul grafigi, yasam dongusu ve calisma gozetimi.

Kernel is mantigi tasimaz. Modullerin bagimliliklarini dogrular, ayni
bagimlilik katmanindaki modulleri paralel yonetir, hata/health durumlarini
izole eder ve modullere sahipli arka plan gorevleri saglar.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
from dataclasses import asdict, dataclass, field
from graphlib import CycleError, TopologicalSorter
from collections.abc import Coroutine
from typing import Any, Final, Literal, TypeAlias, TypeVar, cast

from .events import EventBus
from .module import CoreModule, Health

logger = logging.getLogger("mcpcore.kernel")

M = TypeVar("M", bound=CoreModule)

KernelState: TypeAlias = Literal["stopped", "starting", "running", "stopping"]
TaskMeta: TypeAlias = tuple[str, bool, float]

STATE_STOPPED: Final[KernelState] = "stopped"
STATE_STARTING: Final[KernelState] = "starting"
STATE_RUNNING: Final[KernelState] = "running"
STATE_STOPPING: Final[KernelState] = "stopping"

STATUS_REGISTERED: Final[str] = "registered"
STATUS_STARTING: Final[str] = "starting"
STATUS_RUNNING: Final[str] = "running"
STATUS_STOPPING: Final[str] = "stopping"
STATUS_STOPPED: Final[str] = "stopped"
STATUS_FAILED: Final[str] = "failed"
STATUS_BLOCKED: Final[str] = "blocked"
STATUS_DEGRADED: Final[str] = "degraded"
STATUS_STOP_FAILED: Final[str] = "stop_failed"


def _require_positive(label: str, value: float) -> None:
    if value <= 0:
        raise ValueError(f"{label} pozitif olmali")


@dataclass
class ModuleRuntime:
    """Bir modulun kernel omru boyunca biriken operasyonel durumu."""

    name: str
    status: str = STATUS_REGISTERED
    generation: int = 0
    start_attempts: int = 0
    successful_starts: int = 0
    stop_attempts: int = 0
    successful_stops: int = 0
    start_duration_ms: float = 0.0
    stop_duration_ms: float = 0.0
    started_at: float = 0.0
    stopped_at: float = 0.0
    error: str = ""
    stop_error: str = ""
    blocked_by: list[str] = field(default_factory=list)
    last_health_ok: bool | None = None
    last_health_detail: str = ""
    last_health_at: float = 0.0
    health_duration_ms: float = 0.0
    background_tasks: int = 0
    background_failures: int = 0
    critical_task_failures: int = 0
    last_task_error: str = ""

    def reset_for_start(self, generation: int) -> None:
        self.status = STATUS_REGISTERED
        self.generation = generation
        self.start_duration_ms = 0.0
        self.started_at = 0.0
        self.error = ""
        self.stop_error = ""
        self.blocked_by.clear()
        self.last_health_ok = None
        self.last_health_detail = ""
        self.last_health_at = 0.0
        self.health_duration_ms = 0.0
        self.critical_task_failures = 0
        self.last_task_error = ""


class Kernel:
    _VALID_STATES: Final[frozenset[KernelState]] = frozenset((
        STATE_STOPPED, STATE_STARTING, STATE_RUNNING, STATE_STOPPING
    ))

    def __init__(
        self,
        name: str = "mcp-core-personal",
        *,
        start_timeout: float = 30.0,
        stop_timeout: float = 30.0,
        health_timeout: float = 10.0,
        health_cache_ttl: float = 0.5,
    ) -> None:
        for label, value in (
            ("start_timeout", start_timeout),
            ("stop_timeout", stop_timeout),
            ("health_timeout", health_timeout),
        ):
            _require_positive(label, value)
        if health_cache_ttl < 0:
            raise ValueError("health_cache_ttl negatif olamaz")

        self.name = name
        self.bus = EventBus()
        self.start_timeout = start_timeout
        self.stop_timeout = stop_timeout
        self.health_timeout = health_timeout
        self.health_cache_ttl = health_cache_ttl

        self.started_at = 0.0
        self.running = False
        self._started_monotonic = 0.0
        self._startup_duration_ms = 0.0
        self._shutdown_duration_ms = 0.0
        self._generation = 0

        self._modules: dict[str, CoreModule] = {}
        self._runtime: dict[str, ModuleRuntime] = {}
        self._failed: dict[str, str] = {}
        self._order: list[str] = []
        self._levels: list[list[str]] = []
        self._dependencies: dict[str, tuple[str, ...]] = {}
        self._dependents: dict[str, tuple[str, ...]] = {}
        self._graph_resolved = False
        self._started: list[str] = []

        self._state: KernelState = STATE_STOPPED
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = asyncio.Event()   # run_forever cozulme sinyali
        self._lifecycle_lock = asyncio.Lock()
        self._state_event = asyncio.Event()
        self._health_lock = asyncio.Lock()
        self._health_cache: dict[str, Any] | None = None
        self._health_cached_at = 0.0

        self._tasks: dict[str, set[asyncio.Task[Any]]] = {}
        self._task_meta: dict[asyncio.Task[Any], TaskMeta] = {}

    # -- genel durum ---------------------------------------------------------
    @property
    def state(self) -> KernelState:
        return self._state

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def started_modules(self) -> tuple[str, ...]:
        return tuple(self._started)

    @property
    def dependency_order(self) -> tuple[str, ...]:
        return tuple(self._order)

    @property
    def modules(self) -> dict[str, CoreModule]:
        return dict(self._modules)

    def _set_state(self, state: KernelState) -> None:
        if state not in self._VALID_STATES:
            raise ValueError(f"Gecersiz kernel durumu: {state}")
        if self._state == state:
            return
        self._state = state
        previous = self._state_event
        self._state_event = asyncio.Event()
        previous.set()
        self.invalidate_health()

    async def wait_for_state(
        self, state: KernelState, timeout: float | None = None
    ) -> None:
        """Kernel belirtilen duruma gecene kadar bekle."""
        if state not in self._VALID_STATES:
            raise ValueError(f"Gecersiz kernel durumu: {state}")

        async def wait() -> None:
            # Olayi await'ten ONCE yakala: _set_state onu degistirip eskisini
            # set'ledigi icin, gecisi kacirmadan bekleriz.
            while self._state != state:
                event = self._state_event
                await event.wait()

        if timeout is None:
            await wait()
        else:
            await asyncio.wait_for(wait(), timeout=timeout)

    def invalidate_health(self) -> None:
        self._health_cache = None
        self._health_cached_at = 0.0

    # -- modul kaydi ve grafik ----------------------------------------------
    def register(self, module: CoreModule) -> "Kernel":
        if self._state != STATE_STOPPED:
            raise RuntimeError("Kernel calisirken modul kaydedilemez")
        if not isinstance(module, CoreModule):
            raise TypeError("Modul CoreModule turunde olmali")
        if not isinstance(module.name, str) or not module.name.strip():
            raise ValueError(f"Gecersiz modul adi: {module.name!r}")
        if module.name != module.name.strip():
            raise ValueError(f"Modul adi bosluk iceremez: {module.name!r}")
        if module.name in self._modules:
            raise ValueError(f"Yinelenen modul adi: {module.name!r}")
        self._modules[module.name] = module
        self._runtime[module.name] = ModuleRuntime(name=module.name)
        self._clear_graph()
        self.invalidate_health()
        return self

    def unregister(self, name: str) -> CoreModule:
        """Durdurulmus kernelden, baska modulun istemedigi modulu kaldir."""
        if self._state != STATE_STOPPED:
            raise RuntimeError("Kernel calisirken modul kaldirilamaz")
        if name not in self._modules:
            raise KeyError(f"Modul kayitli degil: {name!r}")
        users = sorted(
            module_name
            for module_name, module in self._modules.items()
            if name in module.requires and module_name != name
        )
        if users:
            raise RuntimeError(
                f"{name!r} modulune bagimli moduller var: "
                + ", ".join(users)
            )
        module = self._modules.pop(name)
        module.kernel = None
        self._runtime.pop(name, None)
        self._failed.pop(name, None)
        self._clear_graph()
        self.invalidate_health()
        return module

    def get_module(self, name: str, expected: type[M] | None = None) -> M:
        try:
            mod = self._modules[name]
        except KeyError as exc:
            known = ", ".join(self._modules) or "(yok)"
            raise KeyError(
                f"Modul kayitli degil: {name!r}. Kayitli moduller: {known}"
            ) from exc
        if expected is not None and not isinstance(mod, expected):
            raise TypeError(
                f"{name!r} modulu {expected.__name__} degil: "
                f"{type(mod).__name__}"
            )
        return cast(M, mod)

    def module_status(self, name: str | None = None) -> dict[str, Any]:
        """Modul operasyon durumunu health cagrisi yapmadan dondur."""
        if name is not None:
            if name not in self._runtime:
                raise KeyError(f"Modul kayitli degil: {name!r}")
            return self._runtime_snapshot(name)
        return {
            module_name: self._runtime_snapshot(module_name)
            for module_name in self._modules
        }

    def dependency_graph(self) -> dict[str, dict[str, list[str]]]:
        """Dogrulanmis bagimlilik ve ters-bagimlilik grafigi."""
        if not self._graph_resolved:
            self._resolve_graph()
        return {
            name: {
                "requires": list(self._dependencies.get(name, ())),
                "dependents": list(self._dependents.get(name, ())),
            }
            for name in self._modules
        }

    def validate(self) -> dict[str, Any]:
        """Modul grafigini dogrula ve deterministik baslatma planini ver."""
        self._resolve_graph()
        return {
            "order": list(self._order),
            "levels": [list(level) for level in self._levels],
            "graph": self.dependency_graph(),
        }

    def _clear_graph(self) -> None:
        self._order = []
        self._levels = []
        self._dependencies = {}
        self._dependents = {}
        self._graph_resolved = False

    def _resolve_graph(self) -> None:
        graph: dict[str, tuple[str, ...]] = {}
        missing: dict[str, list[str]] = {}

        for name, module in self._modules.items():
            raw = module.requires
            if isinstance(raw, str):
                raise ValueError(
                    f"{name!r} requires bir tuple/list olmali, string degil"
                )
            try:
                requested = list(raw)
            except TypeError as exc:
                raise ValueError(
                    f"{name!r} modulu gecersiz requires tanimliyor"
                ) from exc

            invalid = [
                dep for dep in requested
                if not isinstance(dep, str) or not dep.strip()
            ]
            if invalid:
                raise ValueError(
                    f"{name!r} modulu gecersiz bagimlilik iceriyor: "
                    f"{invalid!r}"
                )
            if name in requested:
                raise ValueError(
                    f"Modul bagimlilik dongusu: {name} -> {name}"
                )
            dependencies = tuple(dict.fromkeys(requested))
            absent = sorted(
                dep for dep in dependencies if dep not in self._modules
            )
            if absent:
                missing[name] = absent
            graph[name] = dependencies

        if missing:
            detail = "; ".join(
                f"{name}: {', '.join(deps)}"
                for name, deps in sorted(missing.items())
            )
            raise ValueError(f"Eksik modul bagimliliklari: {detail}")

        try:
            order = list(TopologicalSorter(graph).static_order())
        except CycleError as exc:
            raw_cycle = exc.args[1] if len(exc.args) > 1 else ()
            cycle = " -> ".join(str(name) for name in raw_cycle)
            raise ValueError(
                f"Modul bagimlilik dongusu: {cycle or 'bilinmeyen'}"
            ) from exc

        depth: dict[str, int] = {}
        for name in order:
            dependencies = graph[name]
            depth[name] = (
                max(depth[dep] for dep in dependencies) + 1
                if dependencies else 0
            )
        levels: list[list[str]] = [
            [] for _ in range(max(depth.values(), default=-1) + 1)
        ]
        for name in order:
            levels[depth[name]].append(name)

        reverse: dict[str, list[str]] = {
            name: [] for name in self._modules
        }
        for name, dependencies in graph.items():
            for dependency in dependencies:
                reverse[dependency].append(name)

        self._order = order
        self._levels = levels
        self._dependencies = graph
        self._dependents = {
            name: tuple(values) for name, values in reverse.items()
        }
        self._graph_resolved = True

    # -- event ve hata yardimcilari -----------------------------------------
    @staticmethod
    def _error_text(exc: BaseException) -> str:
        detail = str(exc).strip()
        return (
            f"{type(exc).__name__}: {detail}"
            if detail else type(exc).__name__
        )

    @staticmethod
    def _elapsed_ms(since: float) -> float:
        """``time.monotonic()`` baslangicindan beri gecen sureyi ms olarak ver."""
        return round((time.monotonic() - since) * 1000, 3)

    def _event_data(
        self, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return {"generation": self._generation, **(payload or {})}

    async def _publish(
        self, topic: str, payload: dict[str, Any] | None = None
    ) -> None:
        try:
            await self.bus.publish(topic, self._event_data(payload))
        except Exception:
            logger.exception("Kernel olayi yayinlanamadi: %s", topic)

    # -- sahipli arka plan gorevleri ---------------------------------------
    def create_task(
        self,
        awaitable: Coroutine[Any, Any, Any],
        *,
        name: str | None = None,
        owner: str = "kernel",
        critical: bool = False,
    ) -> asyncio.Task[Any]:
        """Arka plan gorevi olustur, sahibine bagla ve sonucunu izle."""
        if owner != "kernel" and owner not in self._modules:
            raise KeyError(f"Gorev sahibi modul kayitli degil: {owner!r}")
        task = asyncio.create_task(awaitable, name=name)
        started = time.monotonic()
        self._tasks.setdefault(owner, set()).add(task)
        self._task_meta[task] = (owner, critical, started)
        if owner in self._runtime:
            self._runtime[owner].background_tasks = len(
                self._tasks[owner]
            )
        task.add_done_callback(self._task_done)
        self.invalidate_health()
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        try:
            self._handle_task_done(task)
        except Exception:
            logger.exception(
                "Arka plan gorevi sonuc isleme hatasi: %s",
                task.get_name(),
            )
            self.invalidate_health()

    def _handle_task_done(self, task: asyncio.Task[Any]) -> None:
        owner, critical, started = self._task_meta.pop(
            task, ("kernel", False, time.monotonic())
        )
        tasks = self._tasks.get(owner)
        if tasks is not None:
            tasks.discard(task)
            if not tasks:
                self._tasks.pop(owner, None)
        record = self._runtime.get(owner)
        if record is not None:
            record.background_tasks = len(self._tasks.get(owner, ()))

        if task.cancelled():
            self.invalidate_health()
            return
        try:
            exc = task.exception()
        except (asyncio.CancelledError, asyncio.InvalidStateError):
            exc = None
        if exc is None:
            self.invalidate_health()
            return

        error = self._error_text(exc)
        logger.error(
            "Arka plan gorevi hata verdi (%s/%s): %s",
            owner, task.get_name(), error,
        )
        if record is not None:
            record.background_failures += 1
            record.last_task_error = error
            if critical:
                record.critical_task_failures += 1
                if record.status in (STATUS_STARTING, STATUS_RUNNING):
                    record.status = STATUS_DEGRADED
                    record.error = error
        self.invalidate_health()

        if self.bus.running:
            self.create_task(
                self._publish(
                    "kernel.task.failed",
                    {
                        "module": owner,
                        "task": task.get_name(),
                        "critical": critical,
                        "duration_ms": self._elapsed_ms(started),
                        "error": error,
                    },
                ),
                name=f"publish-task-failure-{owner}",
                owner="kernel",
            )

    async def _cancel_tasks(self, owner: str) -> None:
        current = asyncio.current_task()
        tasks = [
            task for task in self._tasks.get(owner, ())
            if task is not current and not task.done()
        ]
        if not tasks:
            return
        for task in tasks:
            task.cancel()
        try:
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=self.stop_timeout,
            )
        except asyncio.TimeoutError:
            pending = [task.get_name() for task in tasks if not task.done()]
            logger.error(
                "%s modulunun %d arka plan gorevi %.1f saniyede durmadi: %s",
                owner, len(pending), self.stop_timeout,
                ", ".join(pending) or "(yok)",
            )
        finally:
            self.invalidate_health()

    # -- modul baslatma/durdurma -------------------------------------------
    def _runtime_snapshot(self, name: str) -> dict[str, Any]:
        snapshot = asdict(self._runtime[name])
        snapshot["requires"] = list(self._dependencies.get(name, ()))
        snapshot["dependents"] = list(self._dependents.get(name, ()))
        return snapshot

    async def _start_module(self, name: str) -> bool:
        module = self._modules[name]
        record = self._runtime[name]
        failed_dependencies = [
            dependency
            for dependency in self._dependencies.get(name, ())
            if dependency in self._failed
            or dependency not in self._started
        ]
        if failed_dependencies:
            error = (
                "Baslatilamayan bagimliliklar: "
                + ", ".join(failed_dependencies)
            )
            record.status = STATUS_BLOCKED
            record.blocked_by = failed_dependencies
            record.error = error
            self._failed[name] = error
            await self._publish(
                "kernel.module.blocked",
                {
                    "module": name,
                    "dependencies": failed_dependencies,
                    "error": error,
                },
            )
            return False

        record.status = STATUS_STARTING
        record.start_attempts += 1
        record.blocked_by.clear()
        record.error = ""
        started = time.monotonic()
        await self._publish(
            "kernel.module.starting",
            {"module": name, "attempt": record.start_attempts},
        )
        try:
            await asyncio.wait_for(
                module.start(), timeout=self.start_timeout
            )
        except asyncio.CancelledError:
            await self._cleanup_partial_module(name)
            raise
        except Exception as exc:
            record.start_duration_ms = self._elapsed_ms(started)
            error = self._error_text(exc)
            record.status = STATUS_FAILED
            record.error = error
            self._failed[name] = error
            logger.exception("Modul baslatilamadi: %s", name)
            await self._cleanup_partial_module(name)
            await self._publish(
                "kernel.module.failed",
                {
                    "module": name,
                    "error": error,
                    "duration_ms": record.start_duration_ms,
                },
            )
            return False

        record.start_duration_ms = self._elapsed_ms(started)
        record.status = (
            STATUS_DEGRADED if record.critical_task_failures else STATUS_RUNNING
        )
        record.successful_starts += 1
        record.started_at = time.time()
        record.stopped_at = 0.0
        self._failed.pop(name, None)
        await self._publish(
            "kernel.module.started",
            {
                "module": name,
                "duration_ms": record.start_duration_ms,
                "status": record.status,
            },
        )
        return True

    async def _cleanup_partial_module(self, name: str) -> None:
        await self._cancel_tasks(name)
        try:
            await asyncio.wait_for(
                self._modules[name].stop(), timeout=self.stop_timeout
            )
        except asyncio.TimeoutError:
            logger.error(
                "Baslatma temizliginde modul %.1f saniyede durmadi: %s",
                self.stop_timeout, name,
            )
        except Exception:
            logger.exception(
                "Baslatma temizliginde modul durdurulamadi: %s", name
            )

    async def _stop_module(
        self, name: str, *, publish: bool = True
    ) -> bool:
        record = self._runtime[name]
        record.status = STATUS_STOPPING
        record.stop_attempts += 1
        record.stop_error = ""
        started = time.monotonic()
        await self._cancel_tasks(name)
        try:
            await asyncio.wait_for(
                self._modules[name].stop(), timeout=self.stop_timeout
            )
        except asyncio.TimeoutError:
            error = f"stop timeout ({self.stop_timeout:g}s)"
            record.status = STATUS_STOP_FAILED
            record.stop_error = error
            logger.error(
                "Modul %.1f saniyede durmadi: %s",
                self.stop_timeout, name,
            )
            if publish:
                await self._publish(
                    "kernel.module.stop_failed",
                    {"module": name, "error": error},
                )
            ok = False
        except Exception as exc:
            error = self._error_text(exc)
            record.status = STATUS_STOP_FAILED
            record.stop_error = error
            logger.exception("Modul durdurma hatasi: %s", name)
            if publish:
                await self._publish(
                    "kernel.module.stop_failed",
                    {"module": name, "error": error},
                )
            ok = False
        else:
            record.status = STATUS_STOPPED
            record.successful_stops += 1
            record.stopped_at = time.time()
            if publish:
                await self._publish(
                    "kernel.module.stopped", {"module": name}
                )
            ok = True
        record.stop_duration_ms = self._elapsed_ms(started)
        return ok

    async def _start_levels(
        self, selected: set[str] | None = None
    ) -> None:
        for level in self._levels:
            names = [
                name for name in level
                if selected is None or name in selected
            ]
            if not names:
                continue
            results = await asyncio.gather(
                *(self._start_module(name) for name in names)
            )
            for name, ok in zip(names, results):
                if ok and name not in self._started:
                    self._started.append(name)

    async def _stop_levels(
        self,
        selected: set[str] | None = None,
        *,
        publish: bool = True,
    ) -> None:
        started = set(self._started)
        for level in reversed(self._levels):
            names = [
                name for name in level
                if name in started
                and (selected is None or name in selected)
            ]
            if names:
                await asyncio.gather(
                    *(self._stop_module(name, publish=publish)
                      for name in reversed(names))
                )
        if selected is None:
            self._started.clear()
        else:
            self._started = [
                name for name in self._started if name not in selected
            ]

    # -- kernel yasam dongusu ----------------------------------------------
    async def _rollback_start(self) -> None:
        """Baslatma hatasinda acilmis kaynaklari en iyi caba ile kapat."""
        try:
            if self._graph_resolved:
                await self._stop_levels(publish=False)
            else:
                for name in reversed(self._started):
                    await self._stop_module(name, publish=False)
                self._started.clear()
        except Exception:
            logger.exception("Baslatma geri alinirken moduller durdurulamadi")

        try:
            await self._cancel_tasks("kernel")
        except Exception:
            logger.exception(
                "Baslatma geri alinirken kernel gorevleri durdurulamadi"
            )

        try:
            await self.bus.stop()
        except Exception:
            logger.exception("Baslatma geri alinirken event bus durmadi")

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._state == STATE_RUNNING:
                return

            self._set_state(STATE_STARTING)
            self._generation += 1
            generation = self._generation
            self._failed.clear()
            self._started.clear()
            self.running = False
            self.started_at = 0.0
            self._started_monotonic = 0.0
            self._startup_duration_ms = 0.0
            self._shutdown_duration_ms = 0.0
            self.invalidate_health()
            started = time.monotonic()

            try:
                # Yapilandirma hatasinda worker veya modul kaynagi acilmasin.
                self._resolve_graph()
                for name, module in self._modules.items():
                    module.attach(self)
                    self._runtime[name].reset_for_start(generation)
                await self.bus.start()
                await self._publish(
                    "kernel.starting",
                    {
                        "modules": list(self._order),
                        "levels": [list(level) for level in self._levels],
                    },
                )
                await self._start_levels()

                self.running = True
                self._set_state(STATE_RUNNING)
                self.started_at = time.time()
                self._started_monotonic = time.monotonic()
                self._startup_duration_ms = self._elapsed_ms(started)
                await self._publish(
                    "kernel.started",
                    {
                        "modules": list(self._order),
                        "started": list(self._started),
                        "failed": dict(self._failed),
                        "duration_ms": self._startup_duration_ms,
                    },
                )
            except BaseException:
                rollback_task = asyncio.create_task(
                    self._rollback_start(), name="kernel-start-rollback"
                )
                try:
                    await asyncio.shield(rollback_task)
                except asyncio.CancelledError:
                    await rollback_task
                    raise
                finally:
                    self._set_state(STATE_STOPPED)
                    self.running = False
                    self.started_at = 0.0
                    self._started_monotonic = 0.0
                raise

    async def stop(self) -> None:
        async with self._lifecycle_lock:
            if self._state == STATE_STOPPED:
                return

            self._set_state(STATE_STOPPING)
            self.running = False
            started = time.monotonic()

            async def shutdown() -> None:
                await self._stop_levels()
                await self._cancel_tasks("kernel")
                self._shutdown_duration_ms = self._elapsed_ms(started)
                await self._publish(
                    "kernel.stopped",
                    {
                        "name": self.name,
                        "duration_ms": self._shutdown_duration_ms,
                    },
                )
                await self.bus.stop()

            shutdown_task = asyncio.create_task(
                shutdown(), name="kernel-shutdown"
            )
            try:
                await asyncio.shield(shutdown_task)
            except asyncio.CancelledError:
                # Cagiran iptal edilse bile kaynaklar yarim kalmasin.
                await shutdown_task
                raise
            finally:
                self._set_state(STATE_STOPPED)
                self.started_at = 0.0
                self._started_monotonic = 0.0

    # -- secici yeniden baslatma -------------------------------------------
    def _dependent_closure(self, name: str) -> set[str]:
        selected = {name}
        pending = [name]
        while pending:
            current = pending.pop()
            for dependent in self._dependents.get(current, ()):
                if dependent not in selected:
                    selected.add(dependent)
                    pending.append(dependent)
        return selected

    async def restart_module(
        self, name: str, *, include_dependents: bool = True
    ) -> dict[str, Any]:
        """Bir modulu, varsayilan olarak tum bagimlilariyla yeniden baslat."""
        async with self._lifecycle_lock:
            if self._state != STATE_RUNNING:
                raise RuntimeError(
                    "Modul yeniden baslatmak icin kernel calisiyor olmali"
                )
            if name not in self._modules:
                raise KeyError(f"Modul kayitli degil: {name!r}")
            if not self._graph_resolved:
                self._resolve_graph()

            selected = (
                self._dependent_closure(name)
                if include_dependents else {name}
            )
            ordered = [
                module_name for module_name in self._order
                if module_name in selected
            ]
            await self._publish(
                "kernel.modules.restarting",
                {"root": name, "modules": ordered},
            )
            await self._stop_levels(selected)
            for module_name in ordered:
                self._failed.pop(module_name, None)
                self._runtime[module_name].reset_for_start(
                    self._generation
                )
            await self._start_levels(selected)
            self.invalidate_health()

            result = {
                "root": name,
                "modules": ordered,
                "started": [
                    module_name for module_name in ordered
                    if module_name in self._started
                ],
                "failed": {
                    module_name: self._failed[module_name]
                    for module_name in ordered
                    if module_name in self._failed
                },
            }
            await self._publish("kernel.modules.restarted", result)
            return result

    # -- health -------------------------------------------------------------
    async def _check_health(
        self, name: str, module: CoreModule
    ) -> Health:
        started = time.monotonic()
        record = self._runtime[name]
        try:
            health = await asyncio.wait_for(
                module.health(), timeout=self.health_timeout
            )
            if not isinstance(health, Health):
                raise TypeError(
                    f"health() Health dondurmedi: "
                    f"{type(health).__name__}"
                )
        except asyncio.TimeoutError:
            health = Health(
                ok=False,
                detail=(
                    f"Health kontrolu {self.health_timeout:g}s "
                    "zaman asimi"
                ),
            )
        except Exception as exc:
            health = Health(ok=False, detail=self._error_text(exc))
        record.last_health_ok = health.ok
        record.last_health_detail = health.detail
        record.last_health_at = time.time()
        record.health_duration_ms = self._elapsed_ms(started)
        return health

    def _cached_health(
        self, *, force: bool, copy_result: bool
    ) -> dict[str, Any] | None:
        """Onbellek hala tazeyse health snapshot'ini dondur, degilse None."""
        if force or self._health_cache is None:
            return None
        if time.monotonic() - self._health_cached_at > self.health_cache_ttl:
            return None
        return (
            copy.deepcopy(self._health_cache)
            if copy_result else self._health_cache
        )

    async def health(
        self, *, force: bool = False, copy_result: bool = True
    ) -> dict[str, Any]:
        """Birlesik saglik raporu (TTL ile onbellekli).

        copy_result=False: onbellek isabetinde derin kopya yapilmadan
        salt-okunur snapshot dondurur — sik yapilan panel/overview
        cagrilarinda deepcopy maliyetini atlar (cagiran mutasyon yapmamali).
        """
        cached = self._cached_health(force=force, copy_result=copy_result)
        if cached is not None:
            return cached

        async with self._health_lock:
            # Kilit beklerken baska cagri onbellegi tazelemis olabilir.
            cached = self._cached_health(force=force, copy_result=copy_result)
            if cached is not None:
                return cached

            uptime = (
                round(time.monotonic() - self._started_monotonic, 1)
                if self._started_monotonic else 0
            )
            out: dict[str, Any] = {
                "name": self.name,
                "state": self._state,
                "running": self.running,
                "generation": self._generation,
                "uptime_s": uptime,
                "startup_duration_ms": self._startup_duration_ms,
                "shutdown_duration_ms": self._shutdown_duration_ms,
                "order": list(self._order),
                "levels": [list(level) for level in self._levels],
                "modules": {},
            }
            started_names = set(self._started)
            checks = {
                name: asyncio.create_task(
                    self._check_health(name, module),
                    name=f"health-{name}",
                )
                for name, module in self._modules.items()
                if name in started_names and name not in self._failed
            }
            results = (
                dict(zip(checks, await asyncio.gather(*checks.values())))
                if checks else {}
            )

            effective_ok: dict[str, bool] = {}
            names = self._order or list(self._modules)
            for name in names:
                record = self._runtime[name]
                base = self._runtime_snapshot(name)
                if name in self._failed:
                    base.update({
                        "ok": False,
                        "detail": self._failed[name],
                        "status": record.status,
                    })
                    effective_ok[name] = False
                elif name not in started_names:
                    base.update({
                        "ok": False,
                        "detail": record.stop_error or "Modul calismiyor",
                        "status": record.status,
                    })
                    effective_ok[name] = False
                else:
                    health = results[name]
                    unhealthy_dependencies = [
                        dependency
                        for dependency in self._dependencies.get(name, ())
                        if not effective_ok.get(dependency, False)
                    ]
                    runtime_degraded = record.status == STATUS_DEGRADED
                    ok = (
                        health.ok
                        and not unhealthy_dependencies
                        and not runtime_degraded
                    )
                    detail = health.detail
                    if runtime_degraded and record.error:
                        detail = (
                            f"{detail}; {record.error}"
                            if detail else record.error
                        )
                    if unhealthy_dependencies:
                        dependency_detail = (
                            "Sagliksiz bagimliliklar: "
                            + ", ".join(unhealthy_dependencies)
                        )
                        detail = (
                            f"{detail}; {dependency_detail}"
                            if detail else dependency_detail
                        )
                    data = dict(health.data)
                    data.update(base)
                    data.update({
                        "ok": ok,
                        "detail": detail,
                        "status": (
                            STATUS_RUNNING if ok
                            else (STATUS_DEGRADED
                                  if record.status == STATUS_RUNNING
                                  else record.status)
                        ),
                    })
                    base = data
                    effective_ok[name] = ok
                out["modules"][name] = base

            ok_count = sum(
                1 for module in out["modules"].values() if module["ok"]
            )
            out["summary"] = {
                "total": len(out["modules"]),
                "healthy": ok_count,
                "unhealthy": len(out["modules"]) - ok_count,
                "started": len(self._started),
                "failed": len(self._failed),
                "background_tasks": sum(
                    len(tasks) for tasks in self._tasks.values()
                ),
            }
            out["ok"] = self.running and all(
                module["ok"] for module in out["modules"].values()
            )
            out["degraded"] = self.running and not out["ok"]
            self._health_cache = copy.deepcopy(out)
            self._health_cached_at = time.monotonic()
            return out

    def request_stop(self) -> None:
        """run_forever()'i temiz cozulmeye birak.

        Shutdown koordinatoru bunu cagirinca run_forever bloklanmis bekleme'den
        cikar, finally'de kernel.stop() (idempotent) calisir ve cagiran
        (run.py:main) dogal sekilde kapanir — os._exit son care olarak kalir."""
        loop = getattr(self, "_loop", None)
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(self._stop_event.set)
        else:
            self._stop_event.set()

    async def run_forever(self) -> None:
        self._loop = asyncio.get_running_loop()
        try:
            await self._stop_event.wait()
        finally:
            await self.stop()
