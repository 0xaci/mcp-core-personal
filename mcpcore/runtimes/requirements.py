"""Genel runtime gereksinim modeli + runtime hash.

Her MCP tarifi (recipe/manifest) once bu normalize modele cevrilir; runtime
cozucu YALNIZ gereken runtime'lari secer. Hicbir alan "her MCP Python ister"
veya "her MCP Node ister" varsaymaz; Python 3.13 / tek Node / tek uv surumu
SABITLENMEZ — surum ve araliklar tariften okunur.
"""

from __future__ import annotations

import hashlib
import json
import platform as _platform
import sys
from dataclasses import dataclass, field
from typing import Any

#: Desteklenen paket tipleri. Tarifin ham `type` alani buraya normalize
#: edilir (npx->npm gibi); bilinmeyenler `custom` olur ve runtime zorlamaz.
PACKAGE_TYPES = ("pip", "npm", "docker", "binary", "local", "custom")

_TYPE_ALIASES = {
    "pip": "pip",
    "python": "pip",
    "npm": "npm",
    "npx": "npm",
    "node": "npm",
    "docker": "docker",
    "binary": "binary",
    "stdio": "local",
    "local": "local",
    "command": "local",
    "http": "custom",       # uzak endpoint: yerel runtime gerektirmez
    "sse": "custom",
}


@dataclass
class RuntimeSpec:
    """Tek bir runtime'in (python/node/uv) gereksinim tanimi."""
    required: bool = False
    version: str = ""              # kesin surum (or. "3.11", "22.3.1")
    version_range: str = ""        # aralik (or. ">=3.10,<3.14", ">=20 <23")
    prefer_managed: bool = True    # once yonetilen runtime denensin
    allow_system_fallback: bool = True

    def constraint(self) -> str:
        """Eslestirmede kullanilacak tek belirtec metni."""
        return self.version or self.version_range


@dataclass
class UvSpec(RuntimeSpec):
    prefer_bundled: bool = True
    allow_update: bool = True


@dataclass
class NpmToolSpec:
    """Node paket yoneticisi secimi (tarif-gudumlu; varsayilan npm)."""
    name: str = "npm"              # npm | pnpm | yarn
    version: str = ""


@dataclass
class DockerSpec:
    required: bool = False
    platform: str = ""


@dataclass
class BinarySpec:
    required: bool = False
    platform_assets: dict[str, Any] = field(default_factory=dict)


@dataclass
class RuntimeRequirement:
    """Bir MCP tarifinin normalize runtime gereksinimi.

    Cozucu (resolver) yalniz `required=True` runtime'lari hazirlar; docker
    ve binary tipleri Python/Node ZORLAMAZ.
    """
    package_id: str = ""
    package_type: str = "custom"
    package_spec: str = ""              # or. "pkg==1.2.0" / "@scope/x@2"
    package_version: str = ""
    python: RuntimeSpec = field(default_factory=RuntimeSpec)
    node: RuntimeSpec = field(default_factory=RuntimeSpec)
    uv: UvSpec = field(default_factory=UvSpec)
    npm_tool: NpmToolSpec = field(default_factory=NpmToolSpec)
    docker: DockerSpec = field(default_factory=DockerSpec)
    binary: BinarySpec = field(default_factory=BinarySpec)
    install_commands: list[list[str]] = field(default_factory=list)
    postinstall_commands: list[Any] = field(default_factory=list)
    healthcheck: dict[str, Any] = field(default_factory=dict)
    entrypoint: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    runtime_data_policy: str = ""       # or. "per-package" | "shared"


def _spec_from(raw: Any, *, required_default: bool = False) -> RuntimeSpec:
    """`runtime_requirements.<rt>` sozlugunu RuntimeSpec'e cevir."""
    spec = RuntimeSpec(required=required_default)
    if isinstance(raw, dict):
        spec.required = bool(raw.get("required", True))
        spec.version = str(raw.get("preferred") or raw.get("version") or "")
        spec.version_range = str(
            raw.get("specifier") or raw.get("version_range") or "")
        if "prefer_managed" in raw:
            spec.prefer_managed = bool(raw["prefer_managed"])
        if "allow_system_fallback" in raw:
            spec.allow_system_fallback = bool(raw["allow_system_fallback"])
    elif isinstance(raw, str) and raw.strip():
        spec.required = True
        spec.version_range = raw.strip()
    return spec


def normalize_requirement(recipe: dict[str, Any] | Any,
                          package_id: str = "",
                          package_version: str = "") -> RuntimeRequirement:
    """Ham tarif sozlugunu (InstallRecipe.__dict__ uyumlu) normalize et.

    Kaynak alanlar: `type`, `package`, `command`, `env`, `postinstall`,
    `healthcheck` (varsa) ve `runtime_requirements` (sources.py modeli:
    python/node/docker alt sozlukleri, `specifier`/`preferred`).
    """
    if not isinstance(recipe, dict):
        recipe = dict(getattr(recipe, "__dict__", {}) or {})

    raw_type = str(recipe.get("type") or "").strip().lower()
    pkg_type = _TYPE_ALIASES.get(raw_type, "custom")

    rr = recipe.get("runtime_requirements") or {}
    if not isinstance(rr, dict):
        rr = {}

    req = RuntimeRequirement(
        package_id=str(package_id or recipe.get("id") or ""),
        package_type=pkg_type,
        package_spec=str(recipe.get("package") or ""),
        package_version=str(package_version or recipe.get("version") or ""),
    )

    # Python: yalniz pip tipinde ya da tarif ACIKCA istediyse gerekli.
    req.python = _spec_from(rr.get("python"),
                            required_default=(pkg_type == "pip"))
    if pkg_type == "pip":
        req.python.required = True

    # Node: yalniz npm tipinde ya da tarif ACIKCA istediyse gerekli.
    req.node = _spec_from(rr.get("node"),
                          required_default=(pkg_type == "npm"))
    if pkg_type == "npm":
        req.node.required = True

    # uv: pip yonetilen akisin araci; tarif surum isteyebilir.
    uv_raw = rr.get("uv")
    base = _spec_from(uv_raw, required_default=(pkg_type == "pip"))
    req.uv = UvSpec(required=base.required, version=base.version,
                    version_range=base.version_range,
                    prefer_managed=base.prefer_managed,
                    allow_system_fallback=base.allow_system_fallback)
    if isinstance(uv_raw, dict):
        req.uv.prefer_bundled = bool(uv_raw.get("prefer_bundled", True))
        req.uv.allow_update = bool(uv_raw.get("allow_update", True))
    if pkg_type == "pip":
        req.uv.required = True

    # npm paket yoneticisi (tarif-gudumlu; npm varsayilan).
    tool_raw = (recipe.get("npm_tool") or recipe.get("package_manager")
                or (rr.get("npm_tool") if isinstance(rr, dict) else None))
    if isinstance(tool_raw, dict):
        name = str(tool_raw.get("name") or "npm").lower()
        req.npm_tool = NpmToolSpec(
            name=name if name in ("npm", "pnpm", "yarn") else "npm",
            version=str(tool_raw.get("version") or ""))
    elif isinstance(tool_raw, str) and tool_raw.strip():
        name = tool_raw.strip().lower()
        if name in ("npm", "pnpm", "yarn"):
            req.npm_tool = NpmToolSpec(name=name)

    # Docker
    docker_raw = rr.get("docker") if isinstance(rr, dict) else None
    req.docker = DockerSpec(
        required=(pkg_type == "docker"
                  or bool(isinstance(docker_raw, dict)
                          and docker_raw.get("required"))),
        platform=str((docker_raw or {}).get("platform") or "")
        if isinstance(docker_raw, dict) else "",
    )

    # Binary
    binary_raw = (recipe.get("binary")
                  or (rr.get("binary") if isinstance(rr, dict) else None))
    req.binary = BinarySpec(
        required=(pkg_type == "binary"
                  or bool(isinstance(binary_raw, dict)
                          and binary_raw.get("required"))),
        platform_assets=dict((binary_raw or {}).get("platform_assets") or {})
        if isinstance(binary_raw, dict) else {},
    )

    req.postinstall_commands = list(recipe.get("postinstall") or [])
    hc = recipe.get("healthcheck")
    req.healthcheck = dict(hc) if isinstance(hc, dict) else {}
    cmd = recipe.get("command")
    req.entrypoint = [str(c) for c in cmd] if isinstance(cmd, list) else []
    env = recipe.get("env")
    req.env = {str(k): str(v) for k, v in env.items()} \
        if isinstance(env, dict) else {}
    req.runtime_data_policy = str(recipe.get("runtime_data_policy") or "")
    return req


def runtime_hash(req: RuntimeRequirement,
                 resolved: dict[str, Any] | None = None) -> str:
    """Runtime ortam kimligi (16 hex).

    Paket kimligi + surumu + tipi + COZULEN python/node/uv surumleri +
    paket yoneticisi + bagimlilik kilidi (varsa) + platform + mimariden
    turetilir. Boylece uyumsuz MCP paketleri YANLIS venv/node_modules/
    runtime dizinini paylasamaz: bilesenlerden biri degisirse hash degisir.
    """
    resolved = resolved or {}

    def _res(rt: str) -> str:
        val = resolved.get(rt)
        if isinstance(val, dict):
            return str(val.get("version") or "")
        return str(val or "")

    payload = {
        "package_id": req.package_id,
        "package_version": req.package_version,
        "package_type": req.package_type,
        "package_spec": req.package_spec,
        "python": _res("python") or req.python.constraint(),
        "node": _res("node") or req.node.constraint(),
        "uv": _res("uv") or req.uv.constraint(),
        "manager": req.npm_tool.name if req.node.required else (
            "uv-pip" if req.python.required else ""),
        "lock": str(resolved.get("lock_hash") or ""),
        "platform": sys.platform,
        "arch": _platform.machine().lower(),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()
    return digest[:16]
