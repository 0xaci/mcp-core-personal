"""Central application metadata for MCP Core Personal."""

from __future__ import annotations

# NOT: Bu sabitler basit `AD = "deger"` formatinda tutulur. Build scriptleri
# (scripts/build_exe.ps1) surumu `APP_VERSION\s*=\s*"..."` regex'iyle dogrudan
# okur; araya tip annotation'i (or. `: Final[str]`) eklenirse build "Surum
# bulunamadi" hatasi verir. Format degistirilecekse build_exe.ps1 da guncellenmeli.
APP_NAME = "MCP Core Personal"
APP_VERSION = "2.1.1"
APP_ID = "mcp-core-personal"
WINDOWS_EXE_NAME = "MCP-CORE-Personal.exe"
WINDOWS_MUTEX_NAME = "MCPCorePersonal"
WINDOWS_APP_USER_MODEL_ID = "com.mcpcore.personal"


def app_info() -> dict[str, str]:
    """Return public application metadata for status/API responses."""
    return {
        "name": APP_NAME,
        "version": APP_VERSION,
        "id": APP_ID,
        "exe_name": WINDOWS_EXE_NAME,
    }
