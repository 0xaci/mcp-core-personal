"""MCP Source Adapter Module — guvenilir dis kaynaklardan arama.

Tum saglayicilar ayni SourceAdapter arayuzunun arkasinda calisir:
  search / get_details / get_versions / get_install_recipe / get_update_info

Desteklenen kaynaklar:
  * registry  — Resmi MCP Registry (registry.modelcontextprotocol.io, anahtarsiz)
  * smithery  — Smithery (registry.smithery.ai; ayarlardan API anahtari ister)
  * mcpmarket — mcpmarket.com (resmi arama API'si yayinlanana kadar pasif durur;
                adapter iskeleti hazir, ayarlardan katalog URL'i verilebilir)
  * custom    — Kullanicinin verdigi katalog URL'i/dosyasi (JSON)

Normalize sonuc (SearchResult): id, source, name, description, version,
trust (verified|community|unknown), install (recipe), requirements.
"""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
import urllib.parse
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..i18n import t
from ..module import CoreModule, Health
from .state import StateModule

logger = logging.getLogger("mcpcore.sources")

UA = {"User-Agent": "mcp-core-personal/1.0"}
MAX_SERVER_JSON_BYTES = 2 * 1024 * 1024
CONFIG_FIELD_KINDS = frozenset(
    {"env", "arg_named", "arg_positional", "config_json", "cwd", "template"}
)


@dataclass
class ConfigField:
    """Kurulumda kullaniciya gosterilen tek yapilandirma alani.

    Kaynak metadata'sindan (aciklama, zorunluluk, gizlilik) turetilir;
    kullanici ham arguman dizmek yerine isimli alanlari doldurur.
    """

    key: str                      # env adi ya da arg kimligi
    kind: str = "env"             # env | arg_* | config_json | cwd | template
    label: str = ""               # gorunen ad
    description: str = ""
    required: bool = False
    secret: bool = False          # parola alani olarak goster
    default: str = ""
    placeholder: str = ""
    flag: str = ""                # arg_named icin bayrak ("--db-path")
    choices: list[str] = field(default_factory=list)
    #: coklu deger alani: kullanici satir basina bir deger girer.
    #: arg_named -> her deger icin bayrak tekrarlanir (--ssh a --ssh b);
    #: arg_positional -> degerler sirayla eklenir; env -> separator ile
    #: birlestirilir; config_json -> liste olarak yazilir. Hangi alanin
    #: coklu oldugunu KAYNAK metadata'si soyler (servis-bagimsiz ilke).
    multi: bool = False
    separator: str = ""           # env+multi birlestirme ayraci (vars. ",")
    #: deger format dogrulamasi (Task 11): "" | url | bearer | path | dir |
    #: db_path. apply_field_values install/update'te zorlar (bypass edilemez).
    validate: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ConfigField":
        if not isinstance(d, dict):
            raise TypeError(t("sources.fields_must_be_objects"))
        known = {f for f in cls.__dataclass_fields__}
        field = cls(**{k: v for k, v in d.items() if k in known})
        field.key = str(field.key).strip()
        field.kind = str(field.kind).strip()
        if not field.key:
            raise ValueError(t("sources.field_key_required"))
        if field.kind not in CONFIG_FIELD_KINDS:
            raise ValueError(t(
                "sources.unknown_field_kind", kind=field.kind))
        field.choices = [str(choice) for choice in field.choices]
        return field


@dataclass
class InstallRecipe:
    """Normalize kurulum tarifi."""

    type: str = "npx"                 # npx | pip | binary | http | docker | stdio
    package: str = ""                 # npm/pip paket adi
    args: list[str] = field(default_factory=list)   # pakete gecen ek argumanlar
    env: dict[str, str] = field(default_factory=dict)  # gereken env (bos degerli=kullanici doldurur)
    url: str | None = None            # http tipi icin uzak endpoint
    command: list[str] = field(default_factory=list)   # stdio/binary tam komut
    config_fields: list[dict] = field(default_factory=list)  # ConfigField.to_dict listesi
    cwd: str | None = None            # surec calisma dizini (kind="cwd" alanlar doldurur)
    initialize_timeout: float = 120.0  # yavas baslayan MCP'ler icin saniye
    # -- gercek calisma gereksinimleri (hepsi opsiyonel, geriye uyumlu) --
    # MCP'nin yalnizca type/package/env ile ifade edilemeyen ihtiyaclari. Eski
    # manifest'ler bu alanlar olmadan da yuklenir (from_dict bilinmeyeni atar).
    runtime_requirements: dict[str, Any] = field(default_factory=dict)  # python/node/docker specifier
    system_requirements: list[dict] = field(default_factory=list)       # executable/app/browser
    platform_requirements: dict[str, Any] = field(default_factory=dict)  # os/arch kisitlari
    postinstall: list[dict] = field(default_factory=list)               # ek kurulum adimlari
    preflight: list[dict] = field(default_factory=list)                 # kurulum oncesi kontroller
    repair_actions: list[dict] = field(default_factory=list)            # onarim karar girdileri
    docker: dict[str, Any] = field(default_factory=dict)                # image/volumes/ports/...
    capabilities: dict[str, Any] = field(default_factory=dict)          # beklenen MCP yetenekleri

    def __post_init__(self) -> None:
        allowed_types = {"npx", "pip", "binary", "http", "docker", "stdio"}
        if not isinstance(self.type, str) or self.type not in allowed_types:
            raise ValueError(t("runtimes.unknown_recipe",
                               recipe_type=self.type))
        if self.package is None:
            self.package = ""
        elif not isinstance(self.package, str):
            raise TypeError(t("sources.recipe_field_type", field="package"))
        for name in ("args", "command"):
            value = getattr(self, name)
            if value is None:
                setattr(self, name, [])
            elif isinstance(value, (list, tuple)):
                setattr(self, name, [str(item) for item in value])
            else:
                raise TypeError(t("sources.recipe_field_type", field=name))
        if self.env is None:
            self.env = {}
        elif isinstance(self.env, dict):
            self.env = {str(key): str(value) for key, value in self.env.items()}
        else:
            raise TypeError(t("sources.recipe_field_type", field="env"))
        for name in ("url", "cwd"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise TypeError(t("sources.recipe_field_type", field=name))
        try:
            self.initialize_timeout = min(
                600.0, max(1.0, float(self.initialize_timeout)))
        except (TypeError, ValueError) as exc:
            raise TypeError(t(
                "sources.recipe_field_type", field="initialize_timeout")) from exc
        if self.config_fields is None:
            self.config_fields = []
        elif not isinstance(self.config_fields, list):
            raise TypeError(t(
                "sources.recipe_field_type", field="config_fields"))
        fields: list[dict[str, Any]] = []
        keys: set[str] = set()
        for raw in self.config_fields:
            parsed = ConfigField.from_dict(raw)
            if parsed.key in keys:
                raise ValueError(t(
                    "sources.duplicate_field", field_key=parsed.key))
            keys.add(parsed.key)
            fields.append(parsed.to_dict())
        self.config_fields = fields
        # None/yanlis tip gelen opsiyonel alanlari guvenli bos degere indir
        # (elle yazilmis manifest'te 'runtime_requirements: null' olabilir).
        for name, empty in (("runtime_requirements", {}), ("docker", {}),
                            ("capabilities", {}), ("platform_requirements", {}),
                            ("system_requirements", []),
                            ("postinstall", []), ("preflight", []),
                            ("repair_actions", [])):
            if not isinstance(getattr(self, name), type(empty)):
                setattr(self, name, type(empty)())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InstallRecipe":
        if not isinstance(data, dict):
            raise TypeError(t("sources.recipe_must_be_object"))
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


#: degisken ADI kalibina gore gizli-alan tahmini (parola kutusu gosterimi)
_SECRET_NAME_RE = re.compile(r"key|token|secret|passw|auth|cred", re.I)


def derive_config_fields(install: dict[str, Any]) -> list[dict]:
    """Tarif alan tanimi tasimiyorsa env degiskenlerinden alan turet.

    Boylece kurulum/yapilandirma formu yalniz alan-tanimli kataloglar icin
    degil HERHANGI bir MCP icin ozellesir: tarifin env sozlugundeki her
    degisken kullanici dostu bir girdi alanina donusur. Servis-bagimsiz
    ilke korunur — paket adina degil tarifin KENDI verisine bakilir;
    gizli-alan tahmini de yalniz degisken adi kalibina dayanir.
    """
    fields = list(install.get("config_fields") or [])
    if fields:
        return fields
    out: list[dict] = []
    for name, default in (install.get("env") or {}).items():
        name = str(name)
        out.append(ConfigField(
            key=name, kind="env",
            label=name.replace("_", " ").title(),
            secret=bool(_SECRET_NAME_RE.search(name)),
            default=str(default or ""),
        ).to_dict())
    return out


_PLACEHOLDER_RE = re.compile(
    r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}"
    r"|(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}"
    r"|<([A-Za-z_][A-Za-z0-9_]*)>"
    r"|__([A-Za-z][A-Za-z0-9_]*)__"
    r"|\b(YOUR_(?:API_?KEY|TOKEN|SECRET|PASSWORD|AUTH(?:ORIZATION)?))\b",
)


def _field_validation(key: str) -> str:
    upper = key.upper()
    if any(part in upper for part in ("BASE_URL", "ENDPOINT", "_URL")):
        return "url"
    if "DB_PATH" in upper or "DATABASE_PATH" in upper:
        return "db_path"
    if any(part in upper for part in ("_DIR", "FOLDER", "WORKSPACE")):
        return "dir"
    if any(part in upper for part in ("_PATH", "_FILE")):
        return "path"
    return ""


def _placeholder_names(value: Any) -> list[str]:
    """Return conservative, ordered placeholder names from one scalar value."""
    if not isinstance(value, str):
        return []
    names: list[str] = []
    for match in _PLACEHOLDER_RE.finditer(value):
        name = next((group for group in match.groups() if group), "")
        if name and name not in names:
            names.append(name)
    return names


def extract_fields_from_placeholders(recipe: InstallRecipe) -> list[dict]:
    """Derive safe fields without executing or importing the target MCP.

    Placeholder-backed values are represented as environment fields. During
    resolved installation the same values are also substituted into URL,
    command and argument templates, so remote URL variables remain functional.
    """
    discovered: dict[str, tuple[bool, str]] = {}
    order: list[str] = []

    def add(value: Any, *, required: bool = True,
            kind: str = "template") -> None:
        for name in _placeholder_names(value):
            if name not in discovered:
                discovered[name] = (required, kind)
                order.append(name)
            else:
                old_required, old_kind = discovered[name]
                # An actual environment occurrence owns the value. Template-
                # only placeholders must never become process env/HTTP headers.
                discovered[name] = (
                    old_required or required,
                    "env" if "env" in (old_kind, kind) else old_kind,
                )

    for key, value in recipe.env.items():
        add(key, kind="env")
        add(value, kind="env")
        if not str(value).strip() and str(key) not in discovered:
            discovered[str(key)] = (False, "env")
            order.append(str(key))
    add(recipe.url, kind="template")
    add(recipe.cwd, kind="template")
    for value in (*recipe.command, *recipe.args):
        add(value, kind="template")
    for value in (recipe.docker or {}).values():
        if isinstance(value, (str, int, float)):
            add(str(value), kind="template")
        elif isinstance(value, list):
            for item in value:
                add(item, kind="template")

    return [ConfigField(
        key=name,
        kind=discovered[name][1],
        label=name.replace("_", " ").title(),
        required=discovered[name][0],
        secret=bool(_SECRET_NAME_RE.search(name)),
        validate=_field_validation(name),
    ).to_dict() for name in order]


def merge_config_fields(*field_lists: list[dict]) -> list[dict]:
    """Merge field metadata by key while preserving the strictest semantics."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for fields in field_lists:
        for raw in fields or []:
            field = ConfigField.from_dict(raw).to_dict()
            key = field["key"]
            if key not in merged:
                merged[key] = field
                order.append(key)
                continue
            current = merged[key]
            current["required"] = bool(
                current.get("required") or field.get("required"))
            current["secret"] = bool(
                current.get("secret") or field.get("secret"))
            current["multi"] = bool(current.get("multi") or field.get("multi"))
            for name in ("label", "description", "default", "placeholder",
                         "flag", "separator", "validate"):
                if not current.get(name) and field.get(name):
                    current[name] = field[name]
            choices = [str(value) for value in (
                list(current.get("choices") or [])
                + list(field.get("choices") or []))]
            current["choices"] = list(dict.fromkeys(choices))
    return [merged[key] for key in order]


def normalize_manual_input(payload: dict[str, Any]) -> InstallRecipe:
    """Validate user input and produce the minimum non-executing recipe."""
    if not isinstance(payload, dict):
        raise TypeError("Manuel MCP tarama gövdesi bir nesne olmalı.")
    recipe = InstallRecipe.from_dict({
        "type": payload.get("type", "stdio"),
        "package": payload.get("package", ""),
        "args": payload.get("args", []),
        "env": payload.get("env", {}),
        "url": payload.get("url") or None,
        "command": payload.get("command", []),
        "cwd": payload.get("cwd") or None,
        "initialize_timeout": payload.get("initialize_timeout", 120),
    })
    if recipe.type in {"npx", "pip", "docker"} and not recipe.package.strip():
        raise ValueError("Paket adı zorunlu.")
    if recipe.type == "http" and not str(recipe.url or "").strip():
        raise ValueError("HTTP URL zorunlu.")
    if recipe.type in {"stdio", "binary"} and not recipe.command:
        raise ValueError("Komut zorunlu.")
    return recipe


def _package_identity(value: str) -> str:
    raw = str(value or "").strip().lower()
    if raw.startswith("@"):
        slash = raw.find("/")
        at = raw.find("@", slash + 1) if slash >= 0 else -1
    else:
        at = raw.find("@")
    if at > 0:
        raw = raw[:at]
    return re.split(r"[\[=<>!~; ]", raw, maxsplit=1)[0]


def recipe_matches_manual_input(recipe: InstallRecipe,
                                payload: dict[str, Any]) -> bool:
    """Check exact package/URL/command identity; never fuzzy-match execution."""
    requested = normalize_manual_input(payload)
    if requested.package:
        return bool(recipe.type == requested.type and recipe.package
                    and _package_identity(recipe.package)
                    == _package_identity(requested.package))
    if requested.url:
        left = str(recipe.url or "").strip().rstrip("/").lower()
        right = str(requested.url).strip().rstrip("/").lower()
        return bool(recipe.type == requested.type and left and left == right)
    if requested.command:
        return bool(recipe.type == requested.type and recipe.command
                    and [part.casefold() for part in recipe.command]
                    == [part.casefold() for part in requested.command])
    return False


def resolve_server_json(data: dict[str, Any]
                        ) -> tuple[InstallRecipe | None, list[str]]:
    """Resolve official server.json and common client-config wrappers."""
    if not isinstance(data, dict):
        raise TypeError("server.json bir JSON nesnesi olmalı.")
    server: dict[str, Any] = (
        data["server"] if isinstance(data.get("server"), dict) else data
    )
    recipe, warnings = RegistryAdapter._recipe_from(server)
    if recipe is None and isinstance(data.get("mcpServers"), dict):
        entries = data["mcpServers"]
        if len(entries) == 1:
            raw = next(iter(entries.values()))
            if isinstance(raw, dict):
                if raw.get("url"):
                    recipe = InstallRecipe(
                        "http", url=str(raw["url"]), env=raw.get("headers") or {})
                elif raw.get("command"):
                    recipe = InstallRecipe(
                        "stdio", command=[str(raw["command"])],
                        args=raw.get("args") or [], env=raw.get("env") or {})
    if recipe is not None:
        recipe.config_fields = merge_config_fields(
            recipe.config_fields,
            derive_config_fields(recipe.__dict__),
            extract_fields_from_placeholders(recipe),
        )
    return recipe, warnings


@dataclass
class SearchResult:
    id: str                            # kaynak icinde benzersiz kimlik
    source: str                        # registry | smithery | mcpmarket | custom
    name: str
    description: str = ""
    version: str = ""
    categories: list[str] = field(default_factory=list)
    trust: str = "unknown"             # verified | community | unknown
    homepage: str = ""
    install: InstallRecipe | None = None
    requirements: list[str] = field(default_factory=list)  # "API key gerekli" vb.

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "install"}
        d["install"] = self.install.__dict__ if self.install else None
        return d


def _http_json(url: str, headers: dict[str, str] | None = None,
               timeout: float = 15) -> Any:
    # net.urlopen_robust: kurumsal aglardaki TLS araya-girme durumunda da
    # arama calissin (kademeli sertifika geri cekilmesi)
    from .. import net
    with net.urlopen_robust(url, timeout=timeout,
                            headers={**UA, **(headers or {})}) as resp:
        return json.loads(resp.read())


def _public_https_url(url: str) -> str:
    """Validate metadata URLs against local-network SSRF targets."""
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if (parsed.scheme.lower() != "https" or not parsed.hostname
            or parsed.username or parsed.password):
        raise ValueError("server.json URL'si kimlik bilgisi içermeyen HTTPS olmalı.")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("Yerel adreslerden server.json okunamaz.")
    try:
        addresses = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("server.json sunucu adı çözümlenemedi.") from exc
    for entry in addresses:
        ip = ipaddress.ip_address(str(entry[4][0]).split("%", 1)[0])
        if not ip.is_global:
            raise ValueError("Özel veya yerel ağ adreslerinden server.json okunamaz.")
    return urllib.parse.urlunsplit(parsed)


def _public_https_target(url: str) -> tuple[str, str, int, list[str]]:
    safe_url = _public_https_url(url)
    parsed = urllib.parse.urlsplit(safe_url)
    host = str(parsed.hostname)
    port = parsed.port or 443
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(
        str(entry[4][0]).split("%", 1)[0] for entry in addresses
    ))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("Özel veya yerel ağ adreslerinden server.json okunamaz.")
    return safe_url, host, port, ips


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection whose DNS-vetted peer cannot be rebound later."""

    def __init__(self, host: str, pinned_ip: str, port: int, *,
                 timeout: float, context: ssl.SSLContext):
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._pinned_source_address = getattr(self, "source_address", None)
        self._pinned_context = context

    def connect(self) -> None:
        raw = socket.create_connection(
            (self._pinned_ip, self.port), self.timeout,
            self._pinned_source_address)
        try:
            self.sock = self._pinned_context.wrap_socket(
                raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def _open_pinned_https(url: str, timeout: float) -> tuple[
        http.client.HTTPSConnection, http.client.HTTPResponse]:
    """Open one public HTTPS URL with its verified IP pinned to the socket."""
    from .. import net
    safe_url, host, port, ips = _public_https_target(url)
    parsed = urllib.parse.urlsplit(safe_url)
    request_target = urllib.parse.urlunsplit((
        "", "", parsed.path or "/", parsed.query, ""))
    last_error: BaseException | None = None
    deadline = time.monotonic() + timeout
    for context in net.verified_ssl_contexts():
        for ip in ips:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("server.json bağlantı süresi doldu.")
            connection = _PinnedHTTPSConnection(
                host, ip, port, timeout=remaining, context=context)
            try:
                connection.request("GET", request_target, headers={
                    **UA, "Accept": "application/json",
                })
                return connection, connection.getresponse()
            except Exception as exc:
                last_error = exc
                connection.close()
    if last_error is None:
        raise RuntimeError("server.json için bağlanılabilir genel IP bulunamadı.")
    raise last_error


def _server_json_from_url(url: str, timeout: float = 15) -> dict[str, Any]:
    """Fetch a small public HTTPS metadata document with redirect validation."""
    current = _public_https_url(url)
    deadline = time.monotonic() + timeout
    for _redirect in range(6):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("server.json toplam bağlantı süresi doldu.")
        connection, resp = _open_pinned_https(current, remaining)
        try:
            if resp.status in {301, 302, 303, 307, 308}:
                location = resp.getheader("Location")
                if not location:
                    raise ValueError("server.json yönlendirmesinde Location yok.")
                current = _public_https_url(
                    urllib.parse.urljoin(current, location))
                continue
            if not 200 <= resp.status < 300:
                raise ValueError(f"server.json HTTP {resp.status} döndürdü.")
            declared = resp.getheader("Content-Length")
            try:
                declared_size = int(declared) if declared else None
            except (TypeError, ValueError):
                declared_size = None
            if (declared_size is not None
                    and declared_size > MAX_SERVER_JSON_BYTES):
                raise ValueError("server.json boyut sınırını aşıyor.")
            raw = resp.read(MAX_SERVER_JSON_BYTES + 1)
        finally:
            connection.close()
        break
    else:
        raise ValueError("server.json çok fazla yönlendirme yaptı.")
    if len(raw) > MAX_SERVER_JSON_BYTES:
        raise ValueError("server.json boyut sınırını aşıyor.")
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("server.json kökü bir nesne olmalı.")
    return payload


class SourceAdapter(ABC):
    source_id: str = ""
    display_name: str = ""

    @abstractmethod
    def search(self, query: str, limit: int = 20) -> list[SearchResult]:
        """Bloklayan arama; modul to_thread ile sarar."""

    def get_details(self, package_id: str) -> SearchResult | None:
        for r in self.search(package_id, limit=50):
            if r.id == package_id:
                return r
        return None

    def get_update_info(self, package_id: str,
                        installed_version: str) -> dict[str, Any]:
        detail = self.get_details(package_id)
        if detail is None:
            return {"found": False}
        return {"found": True, "latest": detail.version,
                "update_available": _ver(detail.version) > _ver(installed_version)}

    def available(self) -> tuple[bool, str]:
        """(kullanilabilir mi, degilse neden)"""
        return True, ""


class RegistryAdapter(SourceAdapter):
    """Resmi MCP Registry — anahtarsiz, namespace dogrulamali."""

    source_id = "registry"
    display_name = "MCP Registry (resmi)"
    BASE = "https://registry.modelcontextprotocol.io"

    def search(self, query: str, limit: int = 20) -> list[SearchResult]:
        q = urllib.parse.quote(query)
        data = _http_json(f"{self.BASE}/v0/servers?search={q}&limit={limit}")
        results: list[SearchResult] = []
        for item in data.get("servers", []):
            server = item.get("server", item)
            meta = item.get("_meta", {}).get("io.modelcontextprotocol.registry/official", {})
            recipe, reqs = self._recipe_from(server)
            results.append(SearchResult(
                id=server.get("name", ""),
                source=self.source_id,
                name=server.get("name", "").split("/")[-1],
                description=server.get("description", ""),
                version=server.get("version", ""),
                trust="verified" if meta.get("status") == "active" else "community",
                homepage=(server.get("repository") or {}).get("url", ""),
                install=recipe,
                requirements=reqs,
            ))
        return dedupe_results(results)

    @staticmethod
    def _recipe_from(server: dict) -> tuple[InstallRecipe | None, list[str]]:
        reqs: list[str] = []
        for pkg in server.get("packages", []):
            reg_type = pkg.get("registryType") or pkg.get("registry_type", "")
            ident = pkg.get("identifier", "")
            version = pkg.get("version", "")

            fields: list[ConfigField] = []
            env: dict[str, str] = {}
            for ev in pkg.get("environmentVariables", []):
                name = ev.get("name", "")
                if not name:
                    continue
                required = bool(ev.get("isRequired") or ev.get("is_required"))
                fields.append(ConfigField(
                    key=name, kind="env",
                    label=name.replace("_", " ").title(),
                    description=ev.get("description", ""),
                    required=required,
                    secret=bool(ev.get("isSecret") or ev.get("is_secret")),
                    default=str(ev.get("default", "") or ""),
                    choices=[str(c) for c in ev.get("choices", [])],
                ))
                env[name] = str(ev.get("default", "") or "")
                if required:
                    reqs.append(f"{name} gerekli")

            # sabit argumanlar (value'su belli) dogrudan args'a; digerleri alan olur
            fixed_args: list[str] = []
            for a in (pkg.get("packageArguments", [])
                      + pkg.get("runtimeArguments", [])):
                if not isinstance(a, dict):
                    continue
                fixed = a.get("value", "")
                a_type = a.get("type", "positional")
                name = a.get("name", "")
                if fixed:
                    if a_type == "named" and name:
                        fixed_args += [name, str(fixed)]
                    else:
                        fixed_args.append(str(fixed))
                    continue
                fields.append(ConfigField(
                    key=name or f"arg{len(fields)}",
                    kind="arg_named" if a_type == "named" else "arg_positional",
                    label=(name or a.get("valueHint", "deger")).lstrip("-")
                          .replace("-", " ").replace("_", " ").title(),
                    description=a.get("description", ""),
                    required=bool(a.get("isRequired") or a.get("is_required")),
                    default=str(a.get("default", "") or ""),
                    placeholder=a.get("valueHint", ""),
                    flag=name if a_type == "named" else "",
                ))
                if a.get("isRequired"):
                    reqs.append(f"{name or a.get('valueHint', 'arguman')} gerekli")

            spec = f"{ident}@{version}" if version else ident
            field_dicts = [f.to_dict() for f in fields]
            recipe = None
            if reg_type == "npm":
                recipe = InstallRecipe("npx", spec, args=fixed_args, env=env,
                                       config_fields=field_dicts)
            elif reg_type == "pypi":
                recipe = InstallRecipe("pip", spec, args=fixed_args, env=env,
                                       config_fields=field_dicts)
            elif reg_type in ("oci", "docker"):
                recipe = InstallRecipe("docker", spec, env=env,
                                       config_fields=field_dicts)
            if recipe is not None:
                return recipe, reqs
        for remote in server.get("remotes", []):
            if remote.get("url"):
                remote_fields: list[dict[str, Any]] = [ConfigField(
                    key=h.get("name", ""), kind="env",
                    label=h.get("name", ""),
                    description=h.get("description", ""),
                    required=bool(h.get("isRequired") or h.get("is_required")),
                    secret=bool(h.get("isSecret") or h.get("is_secret")
                                or _SECRET_NAME_RE.search(h.get("name", ""))),
                    default=str(h.get("default", "") or ""),
                ).to_dict() for h in remote.get("headers", []) if h.get("name")]
                for variable in remote.get("variables", []):
                    if not isinstance(variable, dict) or not variable.get("name"):
                        continue
                    name = str(variable["name"])
                    remote_fields.append(ConfigField(
                        key=name, kind="env",
                        label=str(variable.get("label") or name.replace("_", " ").title()),
                        description=str(variable.get("description") or ""),
                        required=bool(variable.get("isRequired")
                                      or variable.get("is_required")),
                        secret=bool(variable.get("isSecret")
                                    or variable.get("is_secret")
                                    or _SECRET_NAME_RE.search(name)),
                        default=str(variable.get("default", "") or ""),
                        placeholder=str(variable.get("valueHint", "") or ""),
                        validate=_field_validation(name),
                    ).to_dict())
                recipe = InstallRecipe("http", url=remote["url"],
                                       config_fields=remote_fields)
                recipe.config_fields = merge_config_fields(
                    recipe.config_fields,
                    extract_fields_from_placeholders(recipe),
                )
                return recipe, reqs
        return None, reqs


class SmitheryAdapter(SourceAdapter):
    """Smithery — API anahtari Ayarlar > Kaynaklar'dan girilir."""

    source_id = "smithery"
    display_name = "Smithery"
    BASE = "https://registry.smithery.ai"

    def __init__(self, api_key: str = ""):
        self.api_key = api_key

    def available(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, "Smithery API anahtari gerekli (Ayarlar > Kaynaklar)"
        return True, ""

    def search(self, query: str, limit: int = 20) -> list[SearchResult]:
        ok, why = self.available()
        if not ok:
            raise RuntimeError(why)
        q = urllib.parse.quote(query)
        data = _http_json(f"{self.BASE}/servers?q={q}&pageSize={limit}",
                          headers={"Authorization": f"Bearer {self.api_key}"})
        results = []
        for s in data.get("servers", []):
            qname = s.get("qualifiedName", "")
            results.append(SearchResult(
                id=qname, source=self.source_id,
                name=s.get("displayName") or qname,
                description=s.get("description", ""),
                trust="verified" if s.get("isVerified") else "community",
                homepage=s.get("homepage", ""),
                install=InstallRecipe("npx", "@smithery/cli",
                                      args=["run", qname]),
            ))
        return results


class McpMarketAdapter(SourceAdapter):
    """mcpmarket.com — resmi arama API'si yayinlanana kadar katalog URL'i ile.

    Ayarlar'da 'mcpmarket_catalog_url' verilirse custom katalog formatinda
    okunur; verilmemisse adapter pasif gorunur.
    """

    source_id = "mcpmarket"
    display_name = "MCP Market"

    def __init__(self, catalog_url: str = ""):
        self.catalog_url = catalog_url

    def available(self) -> tuple[bool, str]:
        if not self.catalog_url:
            return False, "MCP Market icin katalog URL'i bekleniyor (Ayarlar > Kaynaklar)"
        return True, ""

    def search(self, query: str, limit: int = 20) -> list[SearchResult]:
        ok, why = self.available()
        if not ok:
            raise RuntimeError(why)
        return _catalog_search(self.catalog_url, query, limit, self.source_id)


class CuratedAdapter(SourceAdapter):
    """Uygulamayla gelen 'Onerilenler' katalogu — piyasadaki yaygin,
    guvenilir ve ucretsiz kurulabilen MCP'lerin kuratorlu listesi."""

    source_id = "curated"
    display_name = "Onerilenler"

    def _catalog_path(self) -> str:
        import sys
        from pathlib import Path
        if getattr(sys, "frozen", False):  # PyInstaller
            base = Path(getattr(sys, "_MEIPASS", "."))
            return str(base / "mcpcore" / "catalog" / "curated.json")
        return str(Path(__file__).resolve().parent.parent
                   / "catalog" / "curated.json")

    def search(self, query: str, limit: int = 50) -> list[SearchResult]:
        return _catalog_search(self._catalog_path(), query, limit,
                               self.source_id)


class CustomAdapter(SourceAdapter):
    """Kullanicinin verdigi JSON katalog (URL ya da dosya yolu).

    Format: {"entries": [{"id","name","description","version","trust",
              "install": {"type","package","args","env","url","command"}}]}
    """

    source_id = "custom"
    display_name = "Ozel Katalog"

    def __init__(self, catalog_url: str = ""):
        self.catalog_url = catalog_url

    def available(self) -> tuple[bool, str]:
        if not self.catalog_url:
            return False, "Katalog URL'i/dosyasi tanimlanmadi (Ayarlar > Kaynaklar)"
        return True, ""

    def search(self, query: str, limit: int = 20) -> list[SearchResult]:
        ok, why = self.available()
        if not ok:
            raise RuntimeError(why)
        return _catalog_search(self.catalog_url, query, limit, self.source_id)


def _catalog_search(url: str, query: str, limit: int,
                    source_id: str) -> list[SearchResult]:
    from pathlib import Path
    if url.startswith(("http://", "https://")):
        data = _http_json(url)
    else:
        # utf-8-sig: Windows araclarinin yazdigi BOM'lu dosyalari da kabul et
        data = json.loads(Path(url).read_text(encoding="utf-8-sig"))
    q = query.lower()
    out = []
    for e in data.get("entries", []):
        if q and q not in (e.get("name", "") + e.get("description", "")
                           + e.get("description_en", "")
                           + e.get("id", "")).lower():
            continue
        install = e.get("install") or {}
        try:
            recipe = InstallRecipe.from_dict({"type": "stdio", **install})
        except (TypeError, ValueError) as exc:
            logger.warning(
                "Gecersiz katalog girdisi atlandi (%s): %s",
                e.get("id", "?"), exc,
            )
            continue
        out.append(SearchResult(
            id=e.get("id", ""), source=source_id,
            name=e.get("name", e.get("id", "")),
            description=e.get("description", ""),
            version=e.get("version", ""),
            categories=e.get("categories", []),
            trust=e.get("trust", "unknown"),
            homepage=e.get("homepage", ""),
            install=recipe,
            requirements=e.get("requirements", []),
        ))
        if len(out) >= limit:
            break
    return out


def _ver(v: str) -> tuple:
    """SemVer-uyumlu siralama anahtari.

    - 'v' oneki ve build metadata (+...) yok sayilir.
    - X.Y.Z eksik parcalar 0'a tamamlanir.
    - Pre-release (-...) RELEASE'ten DUSUKTUR (1.2.3-beta < 1.2.3); pre-release
      kimlikleri SemVer'e gore karsilastirilir (sayisal < alfasayisal).
    Eski 'int(p) for split(.)' pre-release'te ValueError -> (0,) verip yanlis
    karsilastiriyordu.
    """
    s = str(v).strip().lstrip("vV").split("+", 1)[0]  # build metadata'yi at
    # PyPI PEP 440'in yaygin bitisik on-surum bicimleri SemVer '-' kullanmaz:
    # 0.0.1a4, 1.2rc2, 3.0.dev1, 2.0.post1. Bunlari ayni siralama uzayina
    # cevir; aksi halde gecersiz (0,) sayilip yeni alpha/rc surumleri sonsuza
    # kadar update olarak gorunmezdi.
    pep = re.fullmatch(
        r"(\d+(?:\.\d+)*)(?:[._-]?(a|alpha|b|beta|rc|c|pre|preview|dev|post)"
        r"[._-]?(\d*))",
        s,
        flags=re.IGNORECASE,
    )
    if pep:
        nums = tuple(int(part) for part in pep.group(1).split("."))
        nums = (nums + (0, 0, 0))[:3] if len(nums) < 3 else nums
        tag = pep.group(2).lower()
        number = int(pep.group(3) or 0)
        if tag == "post":
            return (nums, (2, number))       # release'ten sonra
        canonical = {
            "a": "alpha", "alpha": "alpha",
            "b": "beta", "beta": "beta",
            "c": "rc", "rc": "rc", "pre": "rc", "preview": "rc",
            "dev": "0dev",                 # alpha'dan da once
        }[tag]
        return (nums, (0, ((1, canonical), (0, number))))
    main, _, pre = s.partition("-")
    try:
        nums = tuple(int(p) for p in main.split(".") if p != "")
    except (ValueError, AttributeError):
        nums = ()
    nums = (nums + (0, 0, 0))[:3] if len(nums) < 3 else nums
    if not pre:
        pre_key: tuple = (1,)          # release pre-release'ten SONRA siralanir
    else:
        ids: list = []
        for ident in pre.split("."):
            if ident.isdigit():
                ids.append((0, int(ident)))   # sayisal kimlik daha dusuk
            else:
                ids.append((1, ident))
        pre_key = (0, tuple(ids))      # pre-release release'ten ONCE
    return (nums, pre_key)


def live_latest_version(recipe_type: str, package: str,
                        timeout: float = 10) -> str:
    """Canli paket deposundan (npm/PyPI) en guncel surum; bilinemiyorsa "".

    Statik kataloglardan (curated/custom) ya da manuel kurulan MCP'lerin
    guncelleme denetimi katalogdaki DONMUS surume takilmasin diye dogrudan
    kayit deposuna sorulur. Servis-bagimsiz ilke korunur: paket adina ozel
    davranis yok, yalniz kurulum TIPINE gore genel depo API'si secilir.
    """
    pkg = (package or "").strip()
    if not pkg:
        return ""
    try:
        if recipe_type == "npx":
            # '@scope/ad@1.2' / 'ad@latest' -> paket adi
            name = pkg
            if name.startswith("@"):
                at = name.find("@", name.find("/") + 1)
            else:
                at = name.find("@")
            if at > 0:
                name = name[:at]
            data = _http_json(
                "https://registry.npmjs.org/"
                + urllib.parse.quote(name, safe="") + "/latest",
                timeout=timeout)
            return str(data.get("version", "") or "")
        if recipe_type == "pip":
            # 'paket[extra]==1.0' -> 'paket'
            name = re.split(r"[\[\]=<>!~; ]", pkg, maxsplit=1)[0].strip()
            data = _http_json(f"https://pypi.org/pypi/{name}/json",
                              timeout=timeout)
            return str(data.get("info", {}).get("version", "") or "")
    except Exception as exc:
        logger.debug("Canli surum sorgusu basarisiz (%s): %s", pkg, exc)
    return ""


def dedupe_results(results: list[SearchResult]) -> list[SearchResult]:
    """Ayni id'nin birden cok surumu donerse en yuksek surumu tut.

    Registry ayni server'in her surumunu ayri kayit olarak dondurebiliyor;
    end-user tek (guncel) girdiyi gormeli — ayrica GUI'nin gosterdigi tarif
    ile kurulumun kullandigi tarifin ayni olmasini garanti eder.
    """
    best: dict[str, SearchResult] = {}
    order: list[str] = []
    for r in results:
        cur = best.get(r.id)
        if cur is None:
            best[r.id] = r
            order.append(r.id)
        elif _ver(r.version) > _ver(cur.version):
            best[r.id] = r
    return [best[i] for i in order]


def _merge_manual_recipe(metadata: InstallRecipe,
                         supplied: InstallRecipe) -> InstallRecipe:
    """Overlay explicit user values on trusted metadata without losing fields."""
    recipe = InstallRecipe.from_dict(metadata.__dict__)
    if supplied.package:
        recipe.package = supplied.package
    recipe.args.extend(supplied.args)
    recipe.env.update(supplied.env)
    if supplied.url:
        recipe.url = supplied.url
    if supplied.command:
        recipe.command = list(supplied.command)
    if supplied.cwd:
        recipe.cwd = supplied.cwd
    recipe.initialize_timeout = supplied.initialize_timeout
    recipe.config_fields = merge_config_fields(
        recipe.config_fields,
        derive_config_fields(recipe.__dict__),
        extract_fields_from_placeholders(recipe),
    )
    return InstallRecipe.from_dict(recipe.__dict__)


def _manual_result_matches(result: SearchResult,
                           payload: dict[str, Any]) -> bool:
    if result.install is None:
        return False
    try:
        return recipe_matches_manual_input(result.install, payload)
    except (TypeError, ValueError):
        return False


class SourcesModule(CoreModule):
    """Adapter kayit defteri + eszamanli coklu kaynak aramasi."""

    name = "sources"
    requires = ("state",)

    def __init__(self):
        super().__init__()
        self._adapters: dict[str, SourceAdapter] = {}

    async def start(self) -> None:
        self._build_adapters()

    def _build_adapters(self) -> None:
        state = self.kernel.get_module("state", StateModule)
        settings = state.items("settings")
        # MCP Market KAYDEDILMEZ: kullaniciya hicbir sekilde gosterilmez (ne
        # arama sekmesi ne de "Tumu" sonuclarinda). McpMarketAdapter sinifi
        # resmi arama API'si yayinlaninca yeniden eklenmek uzere korunur.
        self._adapters = {
            "curated": CuratedAdapter(),
            "registry": RegistryAdapter(),
            "smithery": SmitheryAdapter(settings.get("smithery_api_key", "")),
            "custom": CustomAdapter(settings.get("custom_catalog_url", "")),
        }

    async def stop(self) -> None:
        pass

    async def health(self) -> Health:
        return Health(data={"adapters": {
            sid: {"available": a.available()[0], "note": a.available()[1]}
            for sid, a in self._adapters.items()}})

    def reload_settings(self) -> None:
        """Ayarlar degisince adapter'lari yeni anahtarlarla kur (senkron).

        Eski hali asyncio.get_event_loop().create_task kullaniyordu —
        deprecated ve yaris riskli; adapter kurulumu zaten senkron is.
        """
        self._build_adapters()

    def adapter(self, source_id: str) -> SourceAdapter:
        return self._adapters[source_id]

    def adapters_info(self) -> list[dict[str, Any]]:
        out = []
        for sid, a in self._adapters.items():
            ok, note = a.available()
            out.append({"id": sid, "name": a.display_name,
                        "available": ok, "note": note})
        return out

    async def resolve_manual(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Resolve manual input from metadata only; never execute target code."""
        warnings: list[str] = []

        inline = payload.get("server_json")
        server_json_url = str(payload.get("server_json_url") or "").strip()
        supplied: InstallRecipe | None
        supplied_error: Exception | None = None
        try:
            supplied = normalize_manual_input(payload)
        except (TypeError, ValueError) as exc:
            # A complete server.json is itself an install identity. Requiring a
            # duplicate package/command before reading it defeats scan-first.
            if inline is None and not server_json_url:
                raise
            supplied = None
            supplied_error = exc
        if inline is not None or server_json_url:
            try:
                data = (inline if inline is not None else
                        await asyncio.to_thread(_server_json_from_url,
                                                server_json_url))
                recipe, metadata_warnings = resolve_server_json(data)
                warnings.extend(str(item) for item in metadata_warnings)
                if recipe is not None:
                    resolved_recipe = (
                        _merge_manual_recipe(recipe, supplied)
                        if supplied is not None
                        else InstallRecipe.from_dict(recipe.__dict__)
                    )
                    resolved_recipe.config_fields = merge_config_fields(
                        resolved_recipe.config_fields,
                        derive_config_fields(resolved_recipe.__dict__),
                        extract_fields_from_placeholders(resolved_recipe),
                    )
                    return {
                        "recipe": resolved_recipe,
                        "matched_source": "server_json",
                        "matched_name": str(payload.get("name") or ""),
                        "description": str(data.get("description") or ""),
                        "confidence": "high",
                        "warnings": warnings,
                    }
                warnings.append("server.json içinde desteklenen kurulum tarifi bulunamadı.")
            except Exception as exc:
                warnings.append(f"server.json okunamadı: {exc}")

        query = (str(payload.get("package") or "").strip()
                 or str(payload.get("name") or "").strip()
                 or str(payload.get("url") or "").strip())
        if query:
            for source_id in ("curated", "custom", "registry", "smithery"):
                adapter = self._adapters.get(source_id)
                if adapter is None or not adapter.available()[0]:
                    continue
                try:
                    results = await asyncio.to_thread(adapter.search, query, 50)
                except Exception as exc:
                    logger.info("Manuel tarama kaynağı başarısız (%s): %s",
                                source_id, exc)
                    warnings.append(f"{source_id} metadata taraması başarısız.")
                    continue
                match = next((item for item in results
                              if _manual_result_matches(item, payload)), None)
                if (match is not None and match.install is not None
                        and supplied is not None):
                    return {
                        "recipe": _merge_manual_recipe(match.install, supplied),
                        "matched_source": source_id,
                        "matched_name": match.name,
                        "description": match.description,
                        "confidence": "high",
                        "warnings": warnings,
                    }

        if supplied is None:
            raise ValueError(
                "server.json geçerli bir kurulum tarifi sağlamadı ve manuel "
                f"hedef eksik: {supplied_error}")
        supplied.config_fields = merge_config_fields(
            derive_config_fields(supplied.__dict__),
            extract_fields_from_placeholders(supplied),
        )
        confidence = "medium" if supplied.config_fields else "low"
        if confidence == "low":
            warnings.append(
                "Bu MCP için makine-okunur parametre metadata'sı bulunamadı.")
        return {
            "recipe": supplied,
            "matched_source": "heuristic" if supplied.config_fields else "none",
            "matched_name": str(payload.get("name") or ""),
            "description": "",
            "confidence": confidence,
            "warnings": warnings,
        }

    async def search(self, query: str, source: str = "",
                     limit: int = 20) -> dict[str, Any]:
        """source bos ise tum kullanilabilir kaynaklarda paralel ara."""
        targets = ([self._adapters[source]] if source
                   else [a for a in self._adapters.values() if a.available()[0]])

        async def run(adapter: SourceAdapter):
            try:
                return adapter.source_id, await asyncio.to_thread(
                    adapter.search, query, limit), ""
            except Exception as exc:
                logger.warning("%s arama hatasi: %s", adapter.source_id, exc)
                return adapter.source_id, [], str(exc)

        results, errors = [], {}
        for sid, items, err in await asyncio.gather(*(run(a) for a in targets)):
            results.extend(items)
            if err:
                errors[sid] = err
        await self.emit("sources.searched", {"query": query,
                                             "count": len(results)})
        return {"results": [r.to_dict() for r in results], "errors": errors}
