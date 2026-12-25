"""MCP-CORE Personal — bireysel kullanici icin MCP yonetim uygulamasi."""

from .kernel import Kernel
from .module import CoreModule, Health
from .modules import (AiConfigModule, AppUpdateModule, GatewayModule,
                      InstallerModule, RuntimeModule, RuntimesModule,
                      SourcesModule, StateModule, TunnelModule)
from .appmeta import APP_VERSION

__version__ = APP_VERSION

# Paketin kasitli public API yuzeyi. CoreModule/Health, harici/eklenti modul
# yazimi icin temel siniflardir; build_app/Kernel uygulama kurulumu icindir.
__all__ = [
    "APP_VERSION", "Kernel", "CoreModule", "Health", "build_app",
    "AiConfigModule", "AppUpdateModule", "GatewayModule", "InstallerModule",
    "RuntimeModule", "RuntimesModule", "SourcesModule", "StateModule",
    "TunnelModule",
]


def build_app(host: str = "127.0.0.1", port: int = 8787) -> Kernel:
    """Tum modullerle uygulama kernel'ini kur.

    stop_timeout dusuk tutulur (8 sn): takilan bir modul cikisi 30 sn
    bloklamasin. MCP cocuklari Job Object ile zaten aninda olur; runtime/tunnel
    durdurma paralel ve job-tabanli oldugundan 8 sn bol bir ust sinirdir. Bu,
    Cikis ve Guncelleme kapanislarini belirgin hizlandirir (Task 7).
    """
    kernel = Kernel(stop_timeout=8.0)
    (kernel
     .register(StateModule())
     .register(AppUpdateModule())
     .register(SourcesModule())
     .register(RuntimesModule())
     .register(InstallerModule())
     .register(RuntimeModule())
     .register(AiConfigModule())
     .register(TunnelModule())
     .register(GatewayModule(host=host, port=port)))
    return kernel
