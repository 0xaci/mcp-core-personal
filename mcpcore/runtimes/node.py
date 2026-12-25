"""Surum-bagimsiz Node.js runtime cozumu.

Tek bir Node surumu SABITLENMEZ. Tarifin kesin surumu/araligi dinamik
cozulur; paket yoneticisi (npm/pnpm/yarn) tarif-gudumludur. node_modules
MCP'ler arasi PAYLASILMAZ (runtime hash ayni olsa bile paylasma bu gorevde
acilmadi — belgelenmis karar).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import paths
from .requirements import NpmToolSpec, RuntimeSpec
from .versions import node_satisfies, parse_version

_NO_WINDOW = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
              if sys.platform == "win32" else 0)


@dataclass
class ResolvedNode:
    version: str            # or. "22.3.1"
    executable: str
    source: str             # managed | system
    npm_tool: str = "npm"
    npm_tool_path: str = ""


def _exe_version(executable: str) -> str:
    try:
        proc = subprocess.run([executable, "--version"],
                              capture_output=True, text=True, timeout=30,
                              creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    out = (proc.stdout or "").strip()
    return out.lstrip("v") if proc.returncode == 0 and out else ""


def _matches(version: str, spec: RuntimeSpec) -> bool:
    if spec.version:
        want = parse_version(spec.version)
        got = parse_version(version)
        if not want or not got:
            return False
        return got[:len(want)] == want
    if spec.version_range:
        return node_satisfies(version, spec.version_range) is not False
    return True


def scan_managed_nodes() -> list[tuple[str, str]]:
    """Yonetilen Node kurulumlari -> [(surum, exe)] (yeni once).

    Hem yeni yerlesim (node/<version>/) hem eski coklu-major yerlesimi
    (node/v22/) hem tekil node/ koku taninir.
    """
    root = paths.resolver().node_runtime_root
    out: list[tuple[str, str]] = []
    if not root.is_dir():
        return out
    exe_name = "node.exe" if sys.platform == "win32" else "bin/node"

    def _probe(directory: Path) -> None:
        exe = directory / exe_name
        if not exe.is_file():
            # arsiv acilinca tek alt klasor kalabilir (node-vX-win-x64/)
            for sub in directory.iterdir() if directory.is_dir() else []:
                cand = sub / exe_name
                if cand.is_file():
                    exe = cand
                    break
            else:
                return
        m = re.search(r"v?(\d+(?:\.\d+){0,2})", directory.name)
        version = m.group(1) if m else _exe_version(str(exe))
        if version:
            out.append((version, str(exe)))

    for child in sorted(root.iterdir()):
        if child.is_dir():
            _probe(child)
    _probe(root)                                  # tekil eski yerlesim
    out.sort(key=lambda i: parse_version(i[0]) or (0,), reverse=True)
    return out


def scan_system_node() -> tuple[str, str] | None:
    exe = shutil.which("node")
    if not exe:
        return None
    version = _exe_version(exe)
    return (version, exe) if version else None


def resolve_node(spec: RuntimeSpec, npm_tool: NpmToolSpec | None = None,
                 ) -> ResolvedNode:
    """Gereksinimi saglayan Node'u coz (managed -> system).

    Yonetilen kurulum GEREKIYORSA (hicbiri uymuyorsa) cagiran katman
    RuntimesModule.install_node(_major) ile kurulumu yapar; bu fonksiyon
    kurulum tetiklemez (IO agir isler modul katmaninda kalir) — bulunamazsa
    net RuntimeError verir.
    """
    attempted: list[str] = []
    if spec.prefer_managed:
        for version, exe in scan_managed_nodes():
            if _matches(version, spec):
                return _with_tool(ResolvedNode(version, exe, "managed"),
                                  npm_tool)
        attempted.append("managed")
    if spec.allow_system_fallback:
        found = scan_system_node()
        if found and _matches(found[0], spec):
            return _with_tool(ResolvedNode(found[0], found[1], "system"),
                              npm_tool)
        attempted.append("system")
    need = spec.version or spec.version_range or "(kisit yok)"
    raise RuntimeError(
        f"Uygun Node.js bulunamadi. Gereken: {need}. "
        f"Denenen kaynaklar: {', '.join(attempted) or '-'}. "
        "Runtime Merkezi'nden uygun Node surumunu kurun.")


def _with_tool(resolved: ResolvedNode,
               npm_tool: NpmToolSpec | None) -> ResolvedNode:
    tool = (npm_tool.name if npm_tool else "npm") or "npm"
    resolved.npm_tool = tool
    resolved.npm_tool_path = find_npm_tool(tool, resolved.executable) or ""
    if npm_tool and tool != "npm" and not resolved.npm_tool_path:
        raise RuntimeError(
            f"Tarif '{tool}' paket yoneticisi istiyor ama sistemde/Node "
            f"yaninda bulunamadi. '{tool}' kurun veya tarifte npm kullanin.")
    return resolved


def find_npm_tool(tool: str, node_exe: str) -> str | None:
    """Istenen paket yoneticisinin yurutulebilirini bul.

    Once cozulen node'un YANINDA (yonetilen kurulum), sonra PATH'te aranir.
    npm/pnpm/yarn disindaki adlar reddedilir (tarif dogrulamasi).
    """
    tool = str(tool or "npm").lower()
    if tool not in ("npm", "pnpm", "yarn"):
        raise RuntimeError(f"Bilinmeyen node paket yoneticisi: {tool}")
    node_dir = Path(node_exe).parent
    names = ([f"{tool}.cmd", f"{tool}.exe", tool]
             if sys.platform == "win32" else [tool])
    for name in names:
        cand = node_dir / name
        if cand.exists():
            return str(cand)
    return shutil.which(tool)
