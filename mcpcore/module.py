"""Modul sozlesmesi — her UI sekmesinin arkasindaki birim.

Kernel yalnizca bu sozlesmeyi tanir; hata alan modul uygulamayi cokertmez
(kernel start/stop cagrilarini izole eder).
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .events import EventBus
    from .kernel import Kernel

__all__ = ["Health", "CoreModule"]


@dataclass
class Health:
    ok: bool = True
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class CoreModule(ABC):
    name: str = ""
    version: str = "1.0.0"
    requires: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._kernel: "Kernel | None" = None

    @property
    def kernel(self) -> "Kernel":
        """Attached kernel, with a deterministic pre-attach failure.

        Module methods are only valid after ``Kernel.register``. Exposing a
        non-optional property mirrors that lifecycle contract to static type
        checkers and avoids scattered ``None`` dereferences at runtime.
        """
        if self._kernel is None:
            raise RuntimeError(
                f"{self.name or type(self).__name__} modulu kernel'e bagli "
                "degil (attach edilmeden kullanildi)"
            )
        return self._kernel

    @kernel.setter
    def kernel(self, value: "Kernel | None") -> None:
        self._kernel = value

    def attach(self, kernel: "Kernel") -> None:
        self.kernel = kernel

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    async def health(self) -> Health:
        return Health()

    def _require_kernel(self) -> "Kernel":
        """Bagli kernel'i dondur; attach edilmemisse anlamli hata ver.

        ``assert`` yerine ``RuntimeError``: ``python -O`` altinda assert'ler
        silinince None.kernel erisimi anlamsiz AttributeError verirdi."""
        return self.kernel

    @property
    def bus(self) -> "EventBus":
        return self._require_kernel().bus

    async def emit(self, topic: str, payload: dict[str, Any] | None = None) -> None:
        kernel = self._require_kernel()
        kernel.invalidate_health()
        await kernel.bus.publish(topic, payload, source=self.name)

    def spawn(self, awaitable: Coroutine[Any, Any, Any], *, name: str | None = None,
              critical: bool = False) -> asyncio.Task[Any]:
        """Kernel tarafindan izlenen, modul sahipli arka plan gorevi ac."""
        return self._require_kernel().create_task(
            awaitable, name=name, owner=self.name, critical=critical
        )
