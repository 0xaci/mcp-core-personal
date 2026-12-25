"""Dahili event bus — modüller arası tek iletişim kanalı (pub/sub).

EventBus bilinçli olarak küçük kalır: kalıcı mesajlaşma sistemi değildir.
Amacı, aynı proses içindeki modüller arasında izole ve denetlenebilir olay
yayını sağlamaktır.
"""

from __future__ import annotations

import asyncio
import fnmatch
import inspect
import itertools
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Final

logger = logging.getLogger("mcpcore.events")

DEFAULT_HISTORY_SIZE: Final = 200
DEFAULT_QUEUE_SIZE: Final = 5000
DEFAULT_HANDLER_TIMEOUT: Final = 30.0
DEFAULT_DRAIN_TIMEOUT: Final = 5.0

EventHandler = Callable[["Event"], Awaitable[None] | None]


@dataclass(frozen=True, slots=True)
class Event:
    topic: str
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = "core"
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: float = field(default_factory=time.time)


class EventBus:
    def __init__(
        self,
        history_size: int = DEFAULT_HISTORY_SIZE,
        handler_timeout: float = DEFAULT_HANDLER_TIMEOUT,
        drain_timeout: float = DEFAULT_DRAIN_TIMEOUT,
    ) -> None:
        if history_size < 0:
            raise ValueError("history_size negatif olamaz")
        if handler_timeout <= 0:
            raise ValueError("handler_timeout pozitif olmali")
        if drain_timeout < 0:
            raise ValueError("drain_timeout negatif olamaz")

        self._subs: list[tuple[int, str, EventHandler]] = []
        self._ids = itertools.count(1)
        self._queue: asyncio.Queue[Event] = asyncio.Queue(
            maxsize=DEFAULT_QUEUE_SIZE
        )
        self._worker: asyncio.Task[None] | None = None
        self._history: deque[Event] = deque(maxlen=history_size)
        self.handler_timeout = handler_timeout
        self.drain_timeout = drain_timeout

    @property
    def running(self) -> bool:
        return self._worker is not None and not self._worker.done()

    def subscribe(self, pattern: str, handler: EventHandler) -> int:
        if not isinstance(pattern, str) or not pattern:
            raise ValueError("pattern bos olmayan string olmali")
        if not callable(handler):
            raise TypeError("handler callable olmali")

        sid = next(self._ids)
        self._subs.append((sid, pattern, handler))
        return sid

    def unsubscribe(self, sub_id: int) -> None:
        self._subs = [subscription for subscription in self._subs
                      if subscription[0] != sub_id]

    async def publish(
        self,
        topic: str,
        payload: dict[str, Any] | None = None,
        source: str = "core",
    ) -> None:
        await self._queue.put(self._new_event(topic, payload, source))

    def publish_nowait(
        self,
        topic: str,
        payload: dict[str, Any] | None = None,
        source: str = "core",
    ) -> None:
        try:
            self._queue.put_nowait(self._new_event(topic, payload, source))
        except asyncio.QueueFull:
            logger.warning("Event kuyrugu dolu: %s", topic)

    def recent(self, limit: int = 50, pattern: str = "*") -> list[Event]:
        if limit <= 0:
            return []

        events = (
            event for event in reversed(self._history)
            if pattern == "*" or fnmatch.fnmatchcase(event.topic, pattern)
        )
        return list(itertools.islice(events, limit))

    async def start(self) -> None:
        if self.running:
            return

        if self._worker is not None and self._worker.done():
            self._log_worker_failure(self._worker)

        self._worker = asyncio.create_task(self._run(), name="event-bus")

    async def stop(self) -> None:
        worker = self._worker
        if worker is None:
            self._clear_pending_events()
            return

        if not worker.done():
            await self._drain_or_timeout()
            worker.cancel()

        try:
            await worker
        except asyncio.CancelledError:
            pass
        finally:
            self._log_worker_failure(worker)
            self._worker = None
            self._clear_pending_events()

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                await self._dispatch(event)
            finally:
                self._queue.task_done()

    async def _dispatch(self, event: Event) -> None:
        self._history.append(event)

        for _sid, pattern, handler in tuple(self._subs):
            if not self._matches(pattern, event.topic):
                continue
            await self._call_handler(event, handler)

    async def _call_handler(
        self,
        event: Event,
        handler: EventHandler,
    ) -> None:
        try:
            result = handler(event)
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=self.handler_timeout)
        except asyncio.TimeoutError:
            logger.error(
                "Handler zaman asimi (%.1fs): %s",
                self.handler_timeout,
                event.topic,
            )
        except asyncio.CancelledError:
            if self._is_worker_being_cancelled():
                raise
            logger.warning("Handler iptal edildi: %s", event.topic)
        except Exception:
            logger.exception("Handler hatasi: %s", event.topic)

    async def _drain_or_timeout(self) -> None:
        try:
            await asyncio.wait_for(
                self._queue.join(),
                timeout=self.drain_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "Event kuyrugu %.1f saniyede bosalmadi; "
                "bekleyen olaylar iptal ediliyor.",
                self.drain_timeout,
            )

    def _clear_pending_events(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            self._queue.task_done()

    def _log_worker_failure(self, worker: asyncio.Task[None]) -> None:
        if worker.cancelled() or not worker.done():
            return

        try:
            error = worker.exception()
        except asyncio.CancelledError:
            return

        if error is not None:
            logger.error("Event bus worker beklenmedik sekilde durdu",
                         exc_info=error)

    @staticmethod
    def _new_event(
        topic: str,
        payload: dict[str, Any] | None,
        source: str,
    ) -> Event:
        if not isinstance(topic, str) or not topic:
            raise ValueError("topic bos olmayan string olmali")
        if not isinstance(source, str) or not source:
            raise ValueError("source bos olmayan string olmali")
        return Event(topic=topic, payload=dict(payload or {}), source=source)

    @staticmethod
    def _matches(pattern: str, topic: str) -> bool:
        return pattern == "*" or fnmatch.fnmatchcase(topic, pattern)

    @staticmethod
    def _is_worker_being_cancelled() -> bool:
        current = asyncio.current_task()
        return bool(current and current.cancelling())
