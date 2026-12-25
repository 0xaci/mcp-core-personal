"""MCP Installer + Update Manager.

* Tek tik kurulum: kaynak tarifini normalize edip mcps/<id>/ altina kurar,
  manifest.json yazar, runtime'a kaydeder.
* Manuel kurulum sihirbazi: kullanicinin verdigi komut/URL ile ayni akis.
* Guncelleme: kaynak adapter'dan surum kontrolu, yedekli guncelleme, rollback.
* NOT 20: manifest'teki args/env kullanici yapilandirmasidir; GUI'den
  duzenlenir, kaydedilince MCP yeniden baslatilir.

manifest.json:
{
  "id", "name", "source", "source_id", "version",
  "install": {"type","package","args","env","url","command"},
  "enabled": true, "created", "updated"
}
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import stat
import sys
import time
import uuid
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from typing import Any, cast

from .. import paths
from ..i18n import t
from ..module import CoreModule, Health
from .sources import (InstallRecipe, SourcesModule, _ver,
                      derive_config_fields, live_latest_version,
                      merge_config_fields)
from .state import StateModule

logger = logging.getLogger("mcpcore.installer")


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")
    return slug[:60] or "mcp"


_MANUAL_TEMPLATE_RE = re.compile(
    r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}"
    r"|(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}"
    r"|<([A-Za-z_][A-Za-z0-9_]*)>"
    r"|__([A-Za-z][A-Za-z0-9_]*)__"
    r"|\b(YOUR_(?:API_?KEY|TOKEN|SECRET|PASSWORD|AUTH(?:ORIZATION)?))\b",
)


def _resolve_manual_templates(value: Any,
                              field_values: dict[str, Any]) -> Any:
    """Substitute known manual-scan placeholders in nested recipe values."""
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            key = next((group for group in match.groups() if group), "")
            replacement = field_values.get(key)
            return str(replacement) if replacement not in (None, "") else match.group(0)
        return _MANUAL_TEMPLATE_RE.sub(replace, value)
    if isinstance(value, list):
        return [_resolve_manual_templates(item, field_values) for item in value]
    if isinstance(value, dict):
        return {str(key): _resolve_manual_templates(item, field_values)
                for key, item in value.items()}
    return value


def _spec_pinned(recipe_type: str, spec: str) -> bool:
    """Paket tanimi SURUME sabitlenmis mi? ('pkg@1.2' / 'pkg==1.2')

    Sabitlenmemis paketlerde npm/pip her kurulumda canli en guncel surumu
    ceker; manifest'e canli surum yazmak yalniz o durumda dogrudur.
    'pkg@latest' gibi dist-tag'ler sabit DEGILDIR: her kurulum yine en
    gunceli ceker — sayiyla baslamayan ek, sabit sayilmaz.
    """
    if recipe_type == "pip":
        requirement = spec.partition(";")[0]
        return bool(re.search(r"(?:===|==)\s*[^,*\s]+", requirement))
    if recipe_type == "npx":
        if spec.startswith("@"):  # @scope/ad[@ek]
            at = spec.find("@", spec.find("/") + 1)
        else:
            at = spec.find("@")
        if at <= 0:
            return False
        return spec[at + 1:at + 2].isdigit()
    return False


def _spec_constrained(recipe_type: str, spec: str) -> bool:
    """Registry latest sorgusunun tarifi yanlis temsil edecegi durumlar."""
    raw = str(spec or "").strip()
    if not raw:
        return False
    if recipe_type == "pip":
        return ("://" in raw or " @ " in raw
                or raw.lower().startswith(("git+", "file:"))
                or bool(re.search(r"(?:===|==|!=|~=|<=|>=|<|>)", raw)))
    if recipe_type == "npx":
        if raw.startswith("@"):
            slash = raw.find("/")
            return slash <= 1 or raw.find("@", slash + 1) > 0
        return "@" in raw
    return True


def _pin_package_version(recipe_type: str, spec: str, version: str) -> str:
    """Return an exact package spec for same-version repair when possible.

    A repair must not silently become an upgrade merely because the original
    recipe used an unpinned npm/PyPI spec. Unknown/direct-reference forms are
    left unchanged rather than being rewritten incorrectly.
    """
    raw = str(spec or "").strip()
    ver = str(version or "").strip().lstrip("vV")
    if not raw or not re.fullmatch(r"\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z.-]+)?", ver):
        return raw
    if recipe_type == "npx":
        if raw.startswith("@"):
            slash = raw.find("/")
            if slash <= 1:
                return raw
            at = raw.find("@", slash + 1)
        else:
            at = raw.find("@")
        name = raw[:at] if at > 0 else raw
        if not re.fullmatch(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+", name):
            return raw
        return f"{name}@{ver}"
    if recipe_type == "pip":
        if ("://" in raw or " @ " in raw or raw.startswith((".", "/", "\\"))
                or raw.lower().startswith(("git+", "file:"))):
            return raw
        requirement, separator, marker = raw.partition(";")
        name_match = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[A-Za-z0-9_,.-]+\])?)",
            requirement.strip(),
        )
        if not name_match:
            return raw
        pinned = f"{name_match.group(1)}=={ver}"
        return f"{pinned};{marker}" if separator else pinned
    return raw


_RECIPE_CORE_UPDATE_KEYS = (
    "type", "package", "url", "command", "runtime_requirements", "docker",
    "capabilities", "platform_requirements", "system_requirements",
    "postinstall", "preflight", "repair_actions",
)
_RECIPE_FULL_UPDATE_KEYS = _RECIPE_CORE_UPDATE_KEYS + (
    "args", "env", "cwd", "initialize_timeout", "config_fields",
)


def _recipe_update_signature(recipe: dict[str, Any], *, full: bool) -> str:
    """Kaynak tarifinin update davranisini etkileyen sabit alanlari kanonikle."""
    keys = _RECIPE_FULL_UPDATE_KEYS if full else _RECIPE_CORE_UPDATE_KEYS
    try:
        normalized = InstallRecipe.from_dict(recipe).__dict__
    except (TypeError, ValueError):
        normalized = recipe
    payload = {key: normalized.get(key) for key in keys}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def _source_recipe_changed(
        manifest: dict[str, Any], fresh: InstallRecipe | None) -> bool:
    """Katalog etiketi degil, gercek kurulum tarifi degisti mi?"""
    if fresh is None:
        return False
    snapshot = manifest.get("source_recipe")
    if isinstance(snapshot, dict):
        return _recipe_update_signature(snapshot, full=True) != \
            _recipe_update_signature(fresh.__dict__, full=True)
    # Eski manifestlerde kaynak snapshot'i yoktur. Kullanici args/env
    # degerlerini kaynak sabiti sanmamak icin yalniz guvenli yapisal alanlar.
    install = manifest.get("install") or {}
    return _recipe_update_signature(install, full=False) != \
        _recipe_update_signature(fresh.__dict__, full=False)


def _user_env_from_manifest(manifest: dict[str, Any]) -> dict[str, str]:
    """Recover explicit env overrides without freezing source defaults."""
    install = manifest.get("install") or {}
    stored = install.get("user_env")
    if isinstance(stored, dict):
        return {str(key): str(value) for key, value in stored.items()}
    installed_env = install.get("env") or {}
    source_env = (manifest.get("source_recipe") or {}).get("env") or {}
    field_values = manifest.get("field_values") or {}
    field_env_keys = {
        str(field.get("key") or "")
        for field in install.get("config_fields") or []
        if isinstance(field, dict) and field.get("kind", "env") == "env"
        and field.get("key") in field_values
    }
    return {
        str(key): str(value) for key, value in installed_env.items()
        if key not in field_env_keys and (
            key not in source_env or str(value) != str(source_env[key]))
    }


def _serialized_mcp_operation(method):
    """Serialize destructive operations for one installation, reentrantly."""
    @wraps(method)
    async def wrapped(self, mcp_id, *args, **kwargs):
        async with self._operation(mcp_id):
            return await method(self, mcp_id, *args, **kwargs)
    return wrapped


def _rmtree_force(root: Path) -> None:
    """Klasoru sil; salt-okunur dosyalari yazilabilir kilip yeniden dene.

    Windows'ta npm cache (_cacache) dosyalari SALT-OKUNUR yazilir; duz
    shutil.rmtree(ignore_errors=True) bunlari kac kez denerse denesin
    silemez — kaldirilan MCP'nin klasoru yerinde kalir. Hata kilitten
    degil dosya ozniteliginden geldigi icin once yazilabilir kilinir.
    """
    def _fix(func, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            pass  # gercek kilit: cagiranin tekrar dongusune birakilir

    if sys.version_info >= (3, 12):
        shutil.rmtree(root, onexc=_fix)
    else:
        shutil.rmtree(root, onerror=_fix)


def _prune_update_backups(root: Path, keep: Path) -> None:
    """Keep only the rollback point referenced by the active manifest."""
    backups = root / "state" / "backups"
    if not backups.is_dir():
        return
    keep = keep.resolve()
    for child in backups.iterdir():
        try:
            if child.resolve() == keep:
                continue
            if child.is_dir() and not child.is_symlink():
                _rmtree_force(child)
            else:
                child.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Eski MCP update yedegi silinemedi (%s): %s",
                           child, exc)


#: Kurulum fazi -> kullaniciya gosterilecek genel hata basligi.
#: Hata gercekte hangi asamada olustuysa o soylenir; pip install hatasi artik
#: "protokol dogrulamasi" gibi YANLIS fazla gosterilmez. Metinler i18n
#: katalogundadir (installer.fail_phase_*): aktif dile gore uretilir.
_PHASES = ("dependency_install", "postinstall", "protocol_probe",
           "activation")


def _install_failure_message(recipe_type: str, exc: BaseException,
                             phase: str = "protocol_probe") -> str:
    """Paket adindan bagimsiz, eyleme donuk kurulum hatasi uret.

    ``phase`` hata hangi asamada olustugunu soyler (dependency_install /
    postinstall / protocol_probe / activation); spesifik imzalar (import,
    node-gyp, EPERM, untrusted-mount) bulunursa daha net bir gerekce ile
    fazin genel basligini gecersiz kilar. TUM metinler i18n uzerinden
    AKTIF DILDE uretilir (EN arayuzde Turkce hata sizmasi olmaz)."""
    detail = str(exc).strip() or type(exc).__name__
    low = detail.lower()
    if ("untrusted mount point" in low or "os error 448" in low
            or "failed to inspect python interpreter" in low):
        reason = t("installer.fail_untrusted_mount")
    elif any(token in low for token in (
            "importerror", "modulenotfounderror", "cannot import name",
            "no module named")):
        reason = t("installer.fail_import_entry")
    elif recipe_type == "npx" and any(token in low for token in (
            "gyp err!", "node-gyp", "binding.gyp")):
        reason = t("installer.fail_node_gyp")
    elif recipe_type == "npx" and any(token in low for token in (
            "eperm", "enotempty", "npm warn cleanup", "permission denied")):
        reason = t("installer.fail_npm_perm")
    else:
        key = phase if phase in _PHASES else "protocol_probe"
        reason = t(f"installer.fail_phase_{key}")
    return t("installer.fail_wrap", reason=reason, detail=detail)


def _log_tail(path: Path, limit: int = 12) -> str:
    try:
        lines = path.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
    except OSError:
        return ""
    return " | ".join(line.strip() for line in lines[-limit:]
                      if line.strip())


def _archive_install_failure(mcp_id: str, install_log: Path,
                             runtime_root: Path | None) -> Path:
    """Basarisiz kurulumun loglarini kalici tani arsivine kopyala.

    Sifirdan kurulumda MCP klasoru geri silinir; arsiv olmadan kullanici
    teshis icin hicbir iz bulamazdi.
    """
    target_dir = paths.home() / "logs" / "install-failures"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{mcp_id}-{time.time_ns()}.log"
    sections: list[str] = []
    if install_log.exists():
        sections.append(install_log.read_text(
            encoding="utf-8", errors="replace"))
    runtime_log = (
        runtime_root / "logs" / "runtime.log"
        if runtime_root is not None else None
    )
    if runtime_log is not None and runtime_log.exists():
        sections.append(
            "\n--- MCP PROTOKOL DOGRULAMA LOGU ---\n"
            + runtime_log.read_text(encoding="utf-8", errors="replace")
        )
    target.write_text("\n".join(sections), encoding="utf-8")
    return target


def diagnose_repair(manifest: dict, log_tail: str = "") -> dict[str, Any]:
    """Bozuk MCP icin onarim teshisi: hata tipini siniflandirip strateji
    onerir. Saf/test edilebilir (manifest + son log). Repair'i 'update' ile ayni
    korlemesine akistan ayirir; cagiran stratejiye gore davranir."""
    install = manifest.get("install") or {}
    rtype = install.get("type")
    probe = manifest.get("probe") or {}
    low = (log_tail or "").lower()

    def out(category, strategy, message):
        return {"category": category, "strategy": strategy, "message": message}

    # veri dizini tasindiginda pip venv'leri (relocatable degil) bozulur
    # ve manifest needs_reinstall isaretlenir; log'a bakmadan temiz yeniden
    # kurulum gerekir (paket ortami yeni konumda sifirdan kurulmali).
    if manifest.get("needs_reinstall"):
        return out("moved_package", "clean_reinstall",
                   manifest.get("needs_reinstall_reason")
                   or "Paket ortami yeni veri dizininde yeniden kurulmali.")

    if rtype == "docker" and ("docker daemon" in low
                              or "cannot connect to the docker" in low
                              or "is the docker daemon running" in low):
        return out("docker_daemon", "start_docker",
                   "Docker daemon kapali; Docker Desktop'i baslatin.")
    if rtype == "pip" and ("requires-python" in low
                           or "no matching distribution" in low
                           or "incompatible" in low):
        return out("python_incompatible", "reinstall_lower_python",
                   "Paket mevcut Python ile uyumsuz; daha dusuk Python ile "
                   "yeniden kurulmali.")
    if rtype == "http" and ("connection refused" in low or "unreachable" in low
                            or "timed out" in low or "name resolution" in low):
        return out("remote_unreachable", "check_url",
                   "Uzak MCP adresine ulasilamiyor; URL/ag kontrol edin.")
    if ("401" in low or "unauthorized" in low or "forbidden" in low
            or "authentication" in low):
        return out("auth", "update_env",
                   "Yetkilendirme hatasi; API anahtari/token guncellenmeli.")
    if ("modulenotfounderror" in low or "no module named" in low
            or (rtype == "pip" and (
                "yerel mcp calistirma girisi bulunamadi" in low
                or "no local runnable mcp entry" in low))):
        return out("venv_broken", "clean_reinstall",
                   "Python ortami bozuk; temiz yeniden kurulum.")
    if ("cannot find module" in low or "err_module_not_found" in low
            or (rtype == "npx" and (
                "yerel mcp calistirma girisi bulunamadi" in low
                or "no local runnable mcp entry" in low))):
        return out("node_modules_broken", "clean_reinstall",
                   "node_modules bozuk; temiz yeniden kurulum.")
    if probe.get("tools_list") == "failed":
        return out("tools_list_failed", "reinstall",
                   "Sunucu baslatildi ama tool listesi alinamadi; yeniden kurun.")
    return out("unknown", "clean_reinstall",
               "Belirgin neden yok; temiz yeniden kurulum onerilir.")


def run_postinstall(steps, *, cwd, env, log, runner=None) -> int:
    """recipe.postinstall adimlarini calistir — or. 'npx playwright
    install chromium'. Adim: {"command":[...], "timeout":600, "optional":false}.
    optional OLMAYAN adim basarisizsa RuntimeError (kurulum geri alinir).
    Calisan adim sayisini doner. runner enjekte edilebilir (test)."""
    if runner is None:
        import subprocess
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)

        def runner(cmd, timeout):   # pragma: no cover (gercek surec)
            return subprocess.run(
                cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                timeout=timeout, creationflags=no_window)

    ran = 0
    for step in steps or []:
        cmd = [str(c) for c in (step.get("command") or [])]
        if not cmd:
            continue
        optional = bool(step.get("optional"))
        timeout = float(step.get("timeout", 600) or 600)
        log.write(f"[postinstall] {' '.join(cmd)}\n")
        try:
            result = runner(cmd, timeout)
        except Exception as exc:
            if optional:
                log.write(f"[postinstall opsiyonel atlandi] {exc}\n")
                continue
            raise RuntimeError(f"postinstall basarisiz: {exc}") from exc
        out = ((getattr(result, "stdout", "") or "")
               + (getattr(result, "stderr", "") or ""))
        if out:
            log.write(out + "\n")
        if getattr(result, "returncode", 0) != 0 and not optional:
            raise RuntimeError(
                f"postinstall hata kodu {result.returncode}: {' '.join(cmd)}")
        ran += 1
    return ran


def runtime_plan_for_recipe(
    recipe: dict, runtime_installed: dict[str, bool]
) -> dict[str, Any]:
    """Recipe icin runtime plani: her runtime icin needed/required/
    installed/auto_installable. type (npx->node, pip->python, docker->docker)
    ve runtime_requirements birlikte degerlendirilir. Managed runtime'lar
    (python/node) oto-kurulabilir; docker sistem-yonetimli."""
    rtype = str(recipe.get("type") or "")
    runtime_req = recipe.get("runtime_requirements") or {}
    needed: set[str] = set()
    by_type = {"npx": "node", "pip": "python", "docker": "docker"}.get(rtype)
    if by_type:
        needed.add(by_type)
    for runtime in ("python", "node", "docker"):
        if runtime_req.get(runtime):
            needed.add(runtime)

    plan: dict[str, Any] = {}
    for runtime in ("python", "node", "docker"):
        if runtime not in needed:
            plan[runtime] = {"needed": False}
            continue
        req = runtime_req.get(runtime)
        spec = req.get("specifier", "") if isinstance(req, dict) else ""
        plan[runtime] = {
            "needed": True,
            "required": spec,
            "installed": bool(runtime_installed.get(runtime)),
            "auto_installable": runtime in ("python", "node"),
        }
    return plan


def apply_runtime_plan_to_preflight(result: dict[str, Any],
                                    runtime_plan: dict[str, Any]
                                    ) -> dict[str, Any]:
    """Make type-implied runtimes actionable, not merely informational."""
    existing = {(str(item.get("type")), str(item.get("runtime")))
                for item in result.get("missing") or []}
    for runtime, status in runtime_plan.items():
        if not status.get("needed") or status.get("installed"):
            continue
        key = ("runtime", runtime)
        if key in existing:
            continue
        item = {
            "type": "runtime",
            "runtime": runtime,
            "specifier": str(status.get("required") or ""),
            "message": f"{runtime} runtime gerekli",
        }
        result.setdefault("missing", []).append(item)
        if status.get("auto_installable"):
            result.setdefault("auto_installable", []).append(item)
        else:
            result.setdefault("manual_actions", []).append(item)
    result["can_install"] = not result.get("manual_actions")
    result["runtime_plan"] = runtime_plan
    return result


def _docker_host_path(volume: str) -> str:
    """Docker volume eslemesinden HOST yolunu ayikla.

    'C:\\data:/data' -> 'C:\\data'; '/host:/data' -> '/host'. Adli volume
    (yol ayraci/surucu yok, or. 'mydata:/data') -> '' (yol degil, atla)."""
    v = str(volume or "")
    idx = v.find(":/")               # konteyner yolunun baslangici
    host = v[:idx] if idx > 0 else ""
    if host and ("/" in host or "\\" in host or ":" in host):
        return host
    return ""                        # adli volume / cozulemez


def _docker_host_port(port: str) -> int:
    """Docker port eslemesinden HOST portunu ayikla.

    '8080:80' -> 8080; '127.0.0.1:8080:80/tcp' -> 8080; '80' -> 0 (yalniz
    konteyner portu, host yayini yok)."""
    s = str(port or "").split("/")[0]
    parts = s.split(":")
    if len(parts) >= 2:
        try:
            return int(parts[-2])
        except ValueError:
            return 0
    return 0


def evaluate_preflight(
    recipe: dict,
    *,
    runtime_installed: dict[str, bool],
    has_executable,
    current_os: str,
    current_arch: str,
    docker_daemon_running: bool | None = None,
    path_exists=None,
    port_in_use=None,
) -> dict[str, Any]:
    """Kurulum oncesi makine-okunur gereksinimleri degerlendir.

    Saf fonksiyon (tum ortam bagimliliklari enjekte edilir -> test edilebilir):
    platform/arch, runtime_requirements (python/node/docker) ve
    system_requirements (executable) kontrol edilir.

    Donen: can_install, missing, warnings, auto_installable, manual_actions.
    Kural: platform/arch uyusmazligi veya OTOMATIK KURULAMAYAN zorunlu eksik ->
    manual_actions (kurulum bloklanir). Otomatik kurulabilir eksikler (managed
    runtime, auto_installable system app) bloklamaz; "Eksikleri kur" akisina girer.
    """
    missing: list[dict] = []
    warnings: list[dict] = []
    auto_installable: list[dict] = []
    manual_actions: list[dict] = []

    plat = recipe.get("platform_requirements") or {}
    if plat.get("os") and current_os not in plat["os"]:
        manual_actions.append({"type": "platform", "message":
            f"Desteklenen OS: {', '.join(plat['os'])}; mevcut: {current_os}"})
    if plat.get("arch") and current_arch not in plat["arch"]:
        manual_actions.append({"type": "arch", "message":
            f"Desteklenen mimari: {', '.join(plat['arch'])}; mevcut: {current_arch}"})

    # Docker MCP icin daemon calisiyor mu? (caller enjekte eder; None ise
    # kontrol atlanir). Daemon kapaliysa kurulum bloklanir.
    needs_docker = (recipe.get("type") == "docker"
                    or bool((recipe.get("runtime_requirements") or {}).get("docker")))
    if needs_docker and docker_daemon_running is False:
        manual_actions.append({"type": "docker_daemon", "message":
            "Docker daemon çalışmıyor; Docker Desktop'i başlatıp tekrar deneyin."})

    # Docker spec dogrulamasi (platform/volume/port/digest). Enjekte
    # edilen path_exists/port_in_use ile saf kalir; eksik volume veya port
    # cakismasi bloklar, platform uyusmazligi/digest uyarir.
    docker_spec = recipe.get("docker") or {}
    if recipe.get("type") == "docker" or docker_spec:
        plat_req = str(docker_spec.get("platform") or "")
        if plat_req and current_arch:
            want = plat_req.split("/")[-1]
            norm = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64",
                    "aarch64": "arm64"}.get(want, want)
            if norm in ("x64", "arm64") and norm != current_arch:
                warnings.append({"type": "docker_platform", "message":
                    f"Docker imaji platformu {plat_req}; mevcut mimari "
                    f"{current_arch} (emülasyon gerekebilir)."})
        if path_exists is not None:
            for vol in docker_spec.get("volumes") or []:
                host = _docker_host_path(vol)
                if host and "${" not in host and not path_exists(host):
                    item = {"type": "docker_volume", "path": host,
                            "message": f"Docker volume host yolu yok: {host}"}
                    missing.append(item)
                    manual_actions.append(item)
        if port_in_use is not None:
            for port in docker_spec.get("ports") or []:
                hp = _docker_host_port(port)
                if hp and port_in_use(hp):
                    port_item: dict[str, Any] = {
                        "type": "docker_port", "port": hp,
                        "message": f"Host portu {hp} zaten kullanımda."}
                    missing.append(port_item)
                    manual_actions.append(port_item)
        digest = str(docker_spec.get("digest")
                     or ("@sha256:" in str(docker_spec.get("image") or "")
                         and str(docker_spec.get("image"))) or "")
        if digest:
            warnings.append({"type": "docker_digest", "message":
                "Docker imajı sabit digest ile sabitlenmiş; pull sırasında "
                "doğrulanır."})

    runtime_req = recipe.get("runtime_requirements") or {}
    for runtime in ("python", "node", "docker"):
        req = runtime_req.get(runtime)
        if not req:
            continue
        required = req.get("required", True) if isinstance(req, dict) else True
        if required and not runtime_installed.get(runtime, False):
            spec = req.get("specifier", "") if isinstance(req, dict) else ""
            item = {"type": "runtime", "runtime": runtime, "specifier": spec,
                    "message": f"{runtime} runtime gerekli"
                               + (f" ({spec})" if spec else "")}
            missing.append(item)
            # python/node MCP Core tarafindan yonetilir -> oto-kurulabilir;
            # docker SISTEM bagimliligidir, uygulama kuramaz -> manuel aksiyon
            # ("Docker auto-installable gosterilmesin").
            if runtime in ("python", "node"):
                auto_installable.append(item)
            else:
                manual_actions.append(item)

    for sysreq in recipe.get("system_requirements") or []:
        if sysreq.get("type") != "executable":
            continue
        cmds = sysreq.get("commands") or (
            [sysreq["id"]] if sysreq.get("id") else [])
        if any(has_executable(c) for c in cmds):
            continue
        item = {"type": "system", "id": sysreq.get("id", ""),
                "message": sysreq.get("message")
                or f"Gerekli arac bulunamadi: {sysreq.get('id', '')}"}
        if not sysreq.get("required", True):
            warnings.append(item)
        elif sysreq.get("auto_installable"):
            missing.append(item)
            auto_installable.append(item)
        else:
            missing.append(item)
            manual_actions.append(item)

    return {
        "can_install": not manual_actions,
        "missing": missing,
        "warnings": warnings,
        "auto_installable": auto_installable,
        "manual_actions": manual_actions,
    }


def derive_health(probe: dict | None, *, installed: bool = True) -> dict[str, Any]:
    """Probe sonucundan kullanici-yonelimli saglik modeli uret.

    status: ready | partial | needs_config | needs_runtime | failed. tools/list
    'failed' ise 'partial'; initialize 'failed' ise 'failed'. Probe error'u
    auth/config'e isaret ediyorsa 'needs_config' (configure), runtime eksigine
    isaret ediyorsa 'needs_runtime' (install_runtime). 0 arac mesru -> ready."""
    probe = probe or {}
    initialize = probe.get("initialize")
    tools_list = probe.get("tools_list")
    err = str(probe.get("error") or "").lower()
    actions: list[str] = []

    def _config_err() -> bool:
        return any(k in err for k in (
            "401", "403", "unauthorized", "forbidden", "api key", "api_key",
            "apikey", "token", "auth", "credential"))

    def _runtime_err() -> bool:
        return any(k in err for k in (
            "no such file", "enoent", "command not found", "not recognized",
            "modulenotfounderror", "no module named", "cannot find module"))

    if initialize == "failed":
        if _config_err():
            status, actions = "needs_config", ["configure", "log"]
        elif _runtime_err():
            status, actions = "needs_runtime", ["install_runtime", "log"]
        else:
            status, actions = "failed", ["repair", "log"]
    elif initialize == "ok":
        if tools_list == "failed":
            if _config_err():
                status, actions = "needs_config", ["configure", "log"]
            else:
                status, actions = "partial", ["repair", "log"]
        else:                       # ok ya da skipped (0 arac mesru)
            status = "ready"
    elif not installed:
        status = "failed"
    else:                           # probe yok (or. http/docker, yerel probe yok)
        status = "ready"

    return {
        "status": status,
        "installed": installed,
        "initialized": initialize == "ok",
        "tools_discovered": tools_list == "ok",
        "tool_count": int(probe.get("tool_count", 0) or 0),
        "recommended_actions": actions,
    }


def build_install_plan(recipe: dict) -> dict[str, Any]:
    """Kurulum oncesi seffaf 'plan' uret: kullanici NE kurulacagini,
    hangi runtime/command/env/cwd/probe kullanilacagini onceden gorur.

    Saf fonksiyon (yalniz recipe). command_preview YAKLASIKTIR (kesin komut
    kurulumdan sonra cozulen runtime yollariyla uretilir); seffaflik icindir.
    """
    rtype = str(recipe.get("type") or "stdio")
    package = str(recipe.get("package") or "")
    args = [str(a) for a in (recipe.get("args") or [])]

    env_required = set((recipe.get("env") or {}).keys())
    for fld in recipe.get("config_fields") or []:
        if fld.get("kind") == "env" and fld.get("key"):
            env_required.add(str(fld["key"]))

    runtime = {"npx": "node", "pip": "python",
               "docker": "docker"}.get(rtype, "none")
    if rtype == "npx":
        preview = ["npx", "-y", package, *args]
    elif rtype == "pip":
        base = package.split("==")[0].split("[")[0].strip()
        preview = ["python", "-m", base, *args]
    elif rtype == "docker":
        dock = recipe.get("docker") or {}
        platform = (["--platform", dock["platform"]]
                    if dock.get("platform") else [])
        preview = ["docker", "run", "-i", "--rm", *platform,
                   dock.get("image") or package, *args]
    elif rtype == "http":
        preview = []
    else:                                   # stdio / binary
        preview = [str(c) for c in (recipe.get("command") or [])]

    return {
        "name": str(recipe.get("name") or ""),
        "transport": rtype,
        "package": package,
        "runtime": runtime,
        "runtime_requirements": recipe.get("runtime_requirements") or {},
        "command_preview": preview,
        "command_is_approximate": True,
        "env_required": sorted(env_required),
        "cwd": str(recipe.get("cwd") or ""),
        "system_requirements": recipe.get("system_requirements") or [],
        "postinstall": recipe.get("postinstall") or [],
        "probe_steps": ["process_spawn", "initialize",
                        "notifications/initialized", "tools/list"],
    }


def validate_cwd(value: str) -> str:
    """Kullanici 'cwd' degerini dogrula: var olan bir DIZIN olmali.

    Gecersizse net hata verir; aksi halde MCP 'running' gorunup dosya
    bulamayabilir. Placeholder (``${...}``) iceren ya da bos degerler
    bu noktaya gelmez; cagiran onlari atlar."""
    path = Path(value).expanduser()
    if not path.exists():
        raise RuntimeError(t("installer.cwd_missing", path=str(path)))
    if not path.is_dir():
        raise RuntimeError(t("installer.cwd_not_dir", path=str(path)))
    return str(path)


def validate_field_value(rule: str, value: str) -> str:
    """Bir config alani degerini 'validate' kuralina gore dogrula (Task 11).

    Gecersizse kullanici-dostu hata mesaji, gecerliyse '' dondurur. Bos deger
    ve cozulmemis placeholder (${...}) atlanir (required kontrolu ayri).
    Kurallar: url, bearer, dir, path, db_path."""
    v = str(value or "").strip()
    if not v or "${" in v:
        return ""
    if rule == "url":
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+$", v):
            return t("installer.invalid_url", value=v)
    elif rule == "bearer":
        # "Bearer <token>" Authorization header bicimi (github/huggingface).
        if not re.match(r"^Bearer\s+\S{8,}$", v):
            return t("installer.invalid_token")
    elif rule == "dir":
        if not Path(v).expanduser().is_dir():
            return t("installer.invalid_dir", path=v)
    elif rule == "path":
        if not Path(v).expanduser().exists():
            return t("installer.invalid_path", path=v)
    elif rule == "db_path":
        # DB dosyasi ilk kullanimda olusabilir; UST DIZIN var olmali.
        if not Path(v).expanduser().parent.is_dir():
            return t("installer.invalid_db_parent",
                     path=str(Path(v).expanduser().parent))
    return ""


def apply_field_values(config_fields: list[dict],
                       values: dict[str, str]
                       ) -> tuple[dict[str, str], list[str],
                                  dict[str, str], str | None]:
    """ConfigField + kullanici degerleri -> (env, args, config_json, cwd).

    config_json: kind="config_json" alanlar; MCP'nin config/config.json
    dosyasina yazilir ve '--config <dosya>' argumani otomatik eklenir.
    cwd: kind="cwd" alan; MCP sureci bu dizinde calistirilir (workspace'i
    calisma dizininden alan sunucular icin tek guvenilir yontem).

    Zorunlu alan bos birakilirsa hata firlatir; bos opsiyonel alanlar atlanir.
    """
    env: dict[str, str] = {}
    args: list[str] = []
    config_json: dict[str, Any] = {}
    cwd: str | None = None
    for fd in config_fields:
        key = fd.get("key", "")
        raw = values.get(key, "")
        if fd.get("multi"):
            # coklu deger alani: satir basina bir deger (liste de kabul).
            # Hangi alanin coklu oldugunu kaynak metadata'si soyler.
            if isinstance(raw, (list, tuple)):
                items = [str(s).strip() for s in raw if str(s).strip()]
            else:
                items = [s.strip() for s in str(raw or "").splitlines()
                         if s.strip()]
            if not items and fd.get("default"):
                items = [str(fd["default"]).strip()]
            if not items:
                if fd.get("required"):
                    raise RuntimeError(t(
                        "installer.required_field",
                        field=fd.get("label") or key,
                    ))
                continue
            rule = fd.get("validate", "")
            if rule:
                for item in items:
                    verr = validate_field_value(rule, item)
                    if verr:
                        raise RuntimeError(verr)
            kind = fd.get("kind", "env")
            if kind == "arg_named":
                for item in items:
                    args += [fd.get("flag") or key, item]
            elif kind == "arg_positional":
                args += items
            elif kind == "config_json":
                config_json[key] = items
            elif kind == "env":
                env[key] = (fd.get("separator") or ",").join(items)
            # template: deger yalniz _resolve_manual_templates tarafindan
            # URL/komut/arg icine yazilir; env/header olarak yayilmaz.
            continue
        value = str(raw or fd.get("default", "")).strip()
        if not value:
            if fd.get("required"):
                raise RuntimeError(t(
                    "installer.required_field",
                    field=fd.get("label") or key,
                ))
            continue
        verr = validate_field_value(fd.get("validate", ""), value)
        if verr:
            raise RuntimeError(verr)
        kind = fd.get("kind", "env")
        if kind == "env":
            env[key] = value
        elif kind == "arg_named":
            args += [fd.get("flag") or key, value]
        elif kind == "config_json":
            config_json[key] = value
        elif kind == "cwd":
            # Literal yol verilmisse var olan dizin oldugu dogrulanir
            # (gecersiz cwd ile MCP 'running' gorunup dosya bulamasin).
            # Placeholder (${...}) iceren degerler sonra cozulur -> atla.
            cwd = (validate_cwd(value)
                   if value and "${" not in value else value)
        elif kind == "arg_positional":
            args.append(value)
    return env, args, config_json, cwd


def _write_config_json(mcp_id: str, config_json: dict[str, str]) -> list[str]:
    """config_json alanlarini dosyaya yaz; eklenecek arg'lari dondur."""
    if not config_json:
        return []
    cfg_file = paths.mcp_dir(mcp_id) / "config" / "config.json"
    existing: dict[str, Any] = {}
    if cfg_file.exists():
        try:
            existing = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            existing = {}
    existing.update(config_json)
    cfg_file.write_text(json.dumps(existing, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return ["--config", str(cfg_file)]


class InstallerModule(CoreModule):
    name = "installer"
    requires = ("state", "sources", "runtimes")

    #: list_installed disk taramasi icin kisa guvenlik TTL'i. Tum
    #: uygulama-ici mutasyonlar onbellegi ACIK invalidasyonla bosaltir
    #: (_invalidate_inventory); TTL yalniz dis degisiklik (or. extender)
    #: ve mcps_root degisimi icin emniyet kemeridir.
    _INVENTORY_TTL = 8.0
    _MANUAL_SCAN_TTL = 15 * 60.0
    _MANUAL_SCAN_MAX = 256

    def __init__(self) -> None:
        super().__init__()
        self._inventory: list[dict[str, Any]] | None = None
        self._inventory_at = 0.0
        self._inventory_root = ""
        self._operation_locks: dict[str, asyncio.Lock] = {}
        self._operation_owners: dict[str, asyncio.Task[Any]] = {}
        self._operation_depth: dict[str, int] = {}
        # Kurulum kokunu tasima ile farkli MCP'lerdeki mutasyonlar da ayni
        # dizin agacina dokunur. Global, reentrant kapı bu islemleri yaristirmaz.
        self._tree_lock = asyncio.Lock()
        self._tree_owner: asyncio.Task[Any] | None = None
        self._tree_depth = 0
        self._manual_scan_cache: dict[str, dict[str, Any]] = {}

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        self._manual_scan_cache.clear()

    async def health(self) -> Health:
        return Health(data={"installed": len(self.list_installed())})

    def _invalidate_inventory(self) -> None:
        self._inventory = None

    def _cleanup_manual_scan_cache(self) -> None:
        now = time.monotonic()
        expired = [scan_id for scan_id, record in self._manual_scan_cache.items()
                   if now - float(record.get("cached_at", 0))
                   > self._MANUAL_SCAN_TTL]
        for scan_id in expired:
            self._manual_scan_cache.pop(scan_id, None)
        if len(self._manual_scan_cache) <= self._MANUAL_SCAN_MAX:
            return
        oldest = sorted(
            self._manual_scan_cache,
            key=lambda key: float(self._manual_scan_cache[key].get("cached_at", 0)),
        )
        for scan_id in oldest[:-self._MANUAL_SCAN_MAX]:
            self._manual_scan_cache.pop(scan_id, None)

    async def _manual_preflight(self, recipe: dict[str, Any], *,
                                refresh: bool) -> dict[str, Any]:
        """Preflight shared by scan (non-executing) and install (authoritative)."""
        import socket

        from .runtimes import RuntimesModule, detect_arch

        runtimes = self.kernel.get_module("runtimes", RuntimesModule)
        if refresh:
            await asyncio.to_thread(runtimes.rescan)
        runtime_installed = {
            runtime: bool(runtimes.get(runtime))
            for runtime in ("python", "node", "docker")
        }
        try:
            arch = detect_arch()
        except Exception:
            arch = ""
        needs_docker = (recipe.get("type") == "docker"
                        or bool((recipe.get("runtime_requirements") or {})
                                .get("docker")))
        daemon = None
        if refresh and needs_docker:
            daemon = await asyncio.to_thread(runtimes.docker_daemon_running)

        def port_in_use(port: int) -> bool:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind(("127.0.0.1", int(port)))
                    return False
                except OSError:
                    return True

        result = await asyncio.to_thread(
            evaluate_preflight,
            recipe,
            runtime_installed=runtime_installed,
            has_executable=lambda command: bool(shutil.which(command)),
            current_os=sys.platform,
            current_arch=arch,
            docker_daemon_running=daemon,
            path_exists=os.path.exists,
            port_in_use=port_in_use,
        )
        return apply_runtime_plan_to_preflight(
            result, runtime_plan_for_recipe(recipe, runtime_installed))

    async def scan_manual(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Resolve metadata and cache an immutable server-side install recipe.

        This phase performs metadata/network reads only. It never starts a
        subprocess, imports the target package, pulls an image, or probes MCP.
        """
        if not isinstance(payload, dict):
            raise TypeError("Manuel MCP tarama gövdesi bir nesne olmalı.")
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("MCP adı zorunlu.")
        if len(name) > 200:
            raise ValueError("MCP adı çok uzun.")
        sources = self.kernel.get_module("sources", SourcesModule)
        resolved = await sources.resolve_manual({**payload, "name": name})
        recipe = resolved["recipe"]
        if not isinstance(recipe, InstallRecipe):
            raise RuntimeError("Manuel MCP taraması geçerli bir tarif üretmedi.")
        recipe.config_fields = merge_config_fields(
            recipe.config_fields, derive_config_fields(recipe.__dict__))
        recipe_dict = InstallRecipe.from_dict(recipe.__dict__).__dict__
        preflight = await self._manual_preflight(recipe_dict, refresh=False)
        fields = list(recipe_dict.get("config_fields") or [])
        matched_source = str(resolved.get("matched_source") or "none")
        confidence = str(resolved.get("confidence") or "low")
        if not preflight.get("can_install", True):
            phase = "blocked"
        elif fields:
            phase = "needs_config"
        elif matched_source == "none":
            phase = "uncertain"
        else:
            phase = "ready"
        scan_id = f"manual-{uuid.uuid4().hex}"
        created = time.time()
        record = {
            "cached_at": time.monotonic(),
            "created": created,
            "name": name,
            "recipe": recipe_dict,
            "fields": fields,
            "preflight": preflight,
            "plan": build_install_plan(recipe_dict),
            "confidence": confidence,
            "matched_source": matched_source,
            "matched_name": str(resolved.get("matched_name") or name),
            "description": str(resolved.get("description") or ""),
            "warnings": [str(item) for item in resolved.get("warnings") or []],
        }
        self._cleanup_manual_scan_cache()
        self._manual_scan_cache[scan_id] = record
        self._cleanup_manual_scan_cache()
        return {
            "ok": True,
            "scan_id": scan_id,
            "phase": phase,
            **{key: record[key] for key in (
                "confidence", "matched_source", "matched_name", "description",
                "recipe", "fields", "plan", "preflight", "warnings")},
        }

    async def install_manual_resolved(
        self,
        scan_id: str,
        field_values: dict[str, Any],
        user_args: list[str] | None = None,
        user_env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Install only the cached recipe produced by :meth:`scan_manual`."""
        self._cleanup_manual_scan_cache()
        record = self._manual_scan_cache.get(str(scan_id or ""))
        if record is None:
            raise RuntimeError("Tarama süresi doldu. MCP'yi tekrar tarayın.")
        if not isinstance(field_values, dict):
            raise TypeError("field_values bir nesne olmalı.")
        if user_args is not None and not isinstance(user_args, list):
            raise TypeError("args bir dizi olmalı.")
        if user_env is not None and not isinstance(user_env, dict):
            raise TypeError("env bir nesne olmalı.")

        recipe_data = _resolve_manual_templates(
            record["recipe"], {str(key): value
                               for key, value in field_values.items()})
        recipe = InstallRecipe.from_dict(recipe_data)
        # Required/validation/cwd checks happen before any filesystem or package
        # mutation. The install helper repeats the same check defensively.
        field_env, field_args, _field_cfg, field_cwd = apply_field_values(
            recipe.config_fields, field_values)
        preview = InstallRecipe.from_dict(recipe.__dict__)
        preview.env.update(field_env)
        preview.env.update({str(key): str(value)
                            for key, value in (user_env or {}).items()})
        preview.args.extend(field_args)
        preview.args.extend(str(value) for value in (user_args or []))
        if field_cwd:
            preview.cwd = field_cwd
        preflight = await self._manual_preflight(preview.__dict__, refresh=True)
        if not preflight.get("can_install", True):
            messages = [str(item.get("message") or item.get("id") or "")
                        for item in preflight.get("manual_actions") or []]
            raise RuntimeError("Kurulum gereksinimleri karşılanmıyor: "
                               + "; ".join(filter(None, messages)))

        install_id = paths.validate_mcp_id(_slug(str(record["name"])))
        async with self._operation(install_id):
            if self.manifest(install_id) is not None:
                raise RuntimeError(t(
                    "installer.already_installed", mcp_id=install_id))
            manifest = await self._install_source_recipe(
                install_id=install_id,
                source="manual",
                package_id=str(record["name"]),
                recipe=recipe,
                disp_name=str(record["name"]),
                disp_version="0.0.0",
                description=str(record.get("description") or ""),
                user_env=user_env,
                user_args=user_args,
                field_values=field_values,
                reinstall=False,
            )
            manifest["manual_scan"] = {
                "source": record["matched_source"],
                "confidence": record["confidence"],
                "fields_count": len(record["fields"]),
                "scanned_at": record["created"],
            }
            self._write_manifest(install_id, manifest)
        self._manual_scan_cache.pop(str(scan_id), None)
        return manifest

    @asynccontextmanager
    async def _tree_operation(self, label: str):
        task = asyncio.current_task()
        if task is None:  # pragma: no cover
            raise RuntimeError("Installer operation requires an asyncio task")
        if self._tree_owner is task:
            self._tree_depth += 1
            try:
                yield
            finally:
                self._tree_depth -= 1
            return
        if self._tree_lock.locked():
            raise RuntimeError(t(
                "installer.operation_in_progress", mcp_id=label))
        await self._tree_lock.acquire()
        self._tree_owner = task
        self._tree_depth = 1
        try:
            yield
        finally:
            self._tree_depth = 0
            self._tree_owner = None
            self._tree_lock.release()

    @asynccontextmanager
    async def _operation(self, mcp_id: str):
        """Fail fast when another task mutates the same MCP installation.

        Nested repair -> update -> rollback calls made by the owning task are
        reentrant. Independent tasks are rejected instead of waiting several
        minutes and then acting on state that has changed underneath them.
        """
        mcp_id = paths.validate_mcp_id(mcp_id)
        async with self._tree_operation(mcp_id):
            task = asyncio.current_task()
            if task is None:  # pragma: no cover
                raise RuntimeError("MCP operation requires an asyncio task")
            if self._operation_owners.get(mcp_id) is task:
                self._operation_depth[mcp_id] += 1
                try:
                    yield
                finally:
                    self._operation_depth[mcp_id] -= 1
                return

            lock = self._operation_locks.setdefault(mcp_id, asyncio.Lock())
            if lock.locked():
                raise RuntimeError(t(
                    "installer.operation_in_progress", mcp_id=mcp_id))
            await lock.acquire()
            self._operation_owners[mcp_id] = task
            self._operation_depth[mcp_id] = 1
            try:
                yield
            finally:
                self._operation_depth.pop(mcp_id, None)
                self._operation_owners.pop(mcp_id, None)
                lock.release()
                self._operation_locks.pop(mcp_id, None)

    def _installed_for_source(self, source: str, source_id: str) -> dict[str, Any] | None:
        return next((item for item in self.list_installed()
                     if item.get("source") == source
                     and item.get("source_id") == source_id), None)

    # -- envanter -----------------------------------------------------------------
    def list_installed(self) -> list[dict[str, Any]]:
        """Kurulu MCP manifest'leri. Sicak yol (panel her 5 sn) diski her
        seferinde taramasin diye onbellekli; mutasyonlarda invalidasyon +
        TTL emniyeti."""
        root = str(paths.mcps_root())
        now = time.time()
        if (self._inventory is not None
                and self._inventory_root == root
                and now - self._inventory_at <= self._INVENTORY_TTL):
            return [dict(m) for m in self._inventory]

        out = []
        mcps_dir = paths.mcps_root()
        if mcps_dir.exists():
            for child in sorted(mcps_dir.iterdir()):
                mf = child / "manifest.json"
                if not mf.exists():
                    continue
                try:
                    data = json.loads(mf.read_text(encoding="utf-8-sig"))
                except json.JSONDecodeError:
                    logger.warning("Bozuk manifest: %s", mf)
                    continue
                except OSError as exc:
                    # kilitli/izinsiz/yaziliyor: tek manifest tum envanteri
                    # cokertmesin — atla, sonraki taramada yeniden denenir
                    logger.warning("Manifest okunamadi (%s): %s", mf, exc)
                    continue
                # id'siz manifest = kaldirmada birakilmis kalinti; atla
                if isinstance(data, dict) and data.get("id"):
                    try:
                        manifest_id = paths.validate_mcp_id(data["id"])
                    except ValueError:
                        logger.warning("Gecersiz manifest kimligi: %s", mf)
                        continue
                    if child.name != manifest_id:
                        logger.warning(
                            "Manifest kimligi klasorle uyusmuyor: %s", mf)
                        continue
                    out.append(data)
        self._inventory = out
        self._inventory_at = now
        self._inventory_root = root
        return [dict(m) for m in out]

    def manifest(self, mcp_id: str) -> dict[str, Any] | None:
        mcp_id = paths.validate_mcp_id(mcp_id)
        mf = paths.mcps_root() / mcp_id / "manifest.json"
        if not mf.exists():
            return None
        return json.loads(mf.read_text(encoding="utf-8-sig"))

    def _write_manifest(self, mcp_id: str, manifest: dict[str, Any]) -> None:
        mcp_id = paths.validate_mcp_id(mcp_id)
        manifest["updated"] = time.time()
        mf = paths.mcps_root() / mcp_id / "manifest.json"
        mf.parent.mkdir(parents=True, exist_ok=True)
        temporary = mf.with_name(
            f".{mf.name}.write-{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, mf)
        finally:
            temporary.unlink(missing_ok=True)
        self._invalidate_inventory()  # install/update/config envanteri degistirir

    # -- kurulum ------------------------------------------------------------------
    async def install_from_source(self, source: str, package_id: str,
                                  user_env: dict[str, str] | None = None,
                                  user_args: list[str] | None = None,
                                  field_values: dict[str, str] | None = None,
                                  recipe_dict: dict[str, Any] | None = None,
                                  name: str = "", version: str = "",
                                  description: str = "",
                                  reinstall: bool = False,
                                  target_id: str | None = None,
                                  pin_package_version: str = "") -> dict[str, Any]:
        """Arama sonucundan tek tik kurulum.

        field_values: GUI'deki yapilandirilmis alanlarin degerleri
        ({alan_key: deger}); config_fields tanimina gore env/args'a cevrilir.

        recipe_dict: GUI'nin gosterdigi tarif. Verilirse kaynak yeniden
        sorgulanmaz — kullanicinin gordugu alanlar ile kurulan tarifin
        AYNI olmasi garanti edilir (ayni id'nin farkli surumleri farkli
        metadata tasiyabilir).

        reinstall: mevcut kurulum ONCE tamamen kaldirilir (surec durur,
        dosyalar silinir), sonra sifirdan temiz kurulum yapilir.
        """
        if recipe_dict is not None:
            recipe = InstallRecipe.from_dict(recipe_dict)
            disp_name, disp_version = name or package_id, version or "0.0.0"
        else:
            sources = self.kernel.get_module("sources", SourcesModule)
            detail = await asyncio.to_thread(
                sources.adapter(source).get_details, package_id)
            if detail is None or detail.install is None:
                raise RuntimeError(t(
                    "installer.recipe_unavailable", package_id=package_id))
            recipe = detail.install
            disp_name, disp_version = detail.name, detail.version or "0.0.0"
            description = description or detail.description
        if pin_package_version:
            recipe.package = _pin_package_version(
                recipe.type, recipe.package, pin_package_version)
        existing = self._installed_for_source(source, package_id)
        if existing is not None and not reinstall:
            raise RuntimeError(t(
                "installer.already_installed", mcp_id=existing["id"]))
        if target_id is not None and (
                existing is None or target_id != existing.get("id")):
            raise RuntimeError("Kurulum kimligi kaynak kaydiyla uyusmuyor.")
        install_id = paths.validate_mcp_id(
            target_id or (existing["id"] if existing else _slug(disp_name)))
        async with self._operation(install_id):
            return await self._install_source_recipe(
                install_id=install_id, source=source, package_id=package_id,
                recipe=recipe, disp_name=disp_name,
                disp_version=disp_version, description=description,
                user_env=user_env, user_args=user_args,
                field_values=field_values, reinstall=reinstall,
            )

    async def _install_source_recipe(
            self, *, install_id: str, source: str, package_id: str,
            recipe: InstallRecipe, disp_name: str, disp_version: str,
            description: str, user_env: dict[str, str] | None,
            user_args: list[str] | None,
            field_values: dict[str, str] | None,
            reinstall: bool) -> dict[str, Any]:
        """Install a resolved source recipe under a stable installation id."""
        # Kullanici env/arg/config degerleri tarife eklenmeden ONCE kaynak
        # snapshot'ini sakla. Sonraki update kontrolu katalogdaki kozmetik
        # surum etiketiyle degil gercek tarif degisikligiyle karar verir.
        source_recipe = InstallRecipe.from_dict(recipe.__dict__).__dict__
        # base_args: tariften gelen sabitler + kullanicinin ham ek argumanlari;
        # alan-uretimli argumanlar bunlardan ayri tutulur ki sonradan
        # yapilandirma degisikliginde dogru sekilde yeniden uretilebilsin.
        base_args = list(recipe.args) + list(user_args or [])
        field_env: dict[str, str] = {}
        field_args: list[str] = []
        field_cfg: dict[str, Any] = {}
        field_cwd: str | None = None
        # alan tanimi olan her kurulumda zorunlu alanlar denetlenir;
        # ham arguman verilmisse (gelismis kullanim) denetim atlanir
        if field_values is not None or (recipe.config_fields and not user_args):
            field_env, field_args, field_cfg, field_cwd = apply_field_values(
                recipe.config_fields, field_values or {})
        recipe.env.update(field_env)
        if user_env:
            recipe.env.update(user_env)
        if field_cwd:
            recipe.cwd = field_cwd

        root = paths.mcps_root() / install_id
        config_path = root / "config"
        package_path = root / "package"
        state_path = root / "state"
        runtime = cast(Any, self.kernel.modules.get("runtime"))
        was_running = bool(
            reinstall and runtime is not None and runtime.is_running(install_id))
        suffix = uuid.uuid4().hex
        package_backup = state_path / f".source-package-backup-{suffix}"
        config_backup = state_path / f".source-config-backup-{suffix}"
        manifest_backup = state_path / f".source-manifest-backup-{suffix}.json"
        package_existed = reinstall and package_path.exists()
        config_existed = reinstall and config_path.exists()
        manifest_path = root / "manifest.json"

        if was_running:
            await runtime.stop_mcp(install_id)
        if reinstall:
            state_path.mkdir(parents=True, exist_ok=True)
            if package_existed:
                package_path.replace(package_backup)
            if config_existed:
                await asyncio.to_thread(
                    shutil.copytree, config_path, config_backup)
            if manifest_path.exists():
                shutil.copy2(manifest_path, manifest_backup)
        try:
            # config-dosyasi isteyen sunucular: degerler dosyaya, --config arg'a
            cfg_args = _write_config_json(install_id, field_cfg)
            recipe.args = base_args + field_args + cfg_args
            manifest = await self._install(
                name=disp_name, source=source, source_id=package_id,
                version=disp_version, recipe=recipe, target_id=install_id)
            manifest["install"]["base_args"] = base_args
            # ham kullanici ekleri AYRI saklanir: guncellemede taze tarifin
            # sabit argumanlarina yalniz bunlar eklenir.
            manifest["install"]["user_args"] = list(user_args or [])
            manifest["install"]["user_env"] = {
                str(key): str(value) for key, value in (user_env or {}).items()
            }
            manifest["field_values"] = field_values or {}
            manifest["source_recipe"] = source_recipe
            if description:
                manifest["description"] = description.strip()
            self._write_manifest(install_id, manifest)
        except Exception as exc:
            restore_errors: list[str] = []
            if reinstall:
                for current in (package_path, config_path):
                    if current.exists():
                        try:
                            await asyncio.to_thread(_rmtree_force, current)
                        except OSError as restore_exc:
                            restore_errors.append(
                                f"{current.name}: {restore_exc}")
                if package_backup.exists():
                    try:
                        package_backup.replace(package_path)
                    except OSError as restore_exc:
                        restore_errors.append(f"package: {restore_exc}")
                if config_backup.exists():
                    try:
                        config_backup.replace(config_path)
                    except OSError as restore_exc:
                        restore_errors.append(f"config: {restore_exc}")
                if manifest_backup.exists():
                    try:
                        shutil.copy2(manifest_backup, manifest_path)
                        self._invalidate_inventory()
                    except OSError as restore_exc:
                        restore_errors.append(f"manifest: {restore_exc}")
                if was_running:
                    try:
                        await runtime.start_mcp(install_id)
                    except Exception as restore_exc:
                        restore_errors.append(
                            f"eski surumu baslatma: {restore_exc}")
            if restore_errors:
                raise RuntimeError(
                    f"{exc}; yeniden kurulum geri alma sorunlari: "
                    + " | ".join(restore_errors)) from exc
            raise
        else:
            for backup in (package_backup, config_backup):
                if backup.exists():
                    await asyncio.to_thread(_rmtree_force, backup)
            manifest_backup.unlink(missing_ok=True)
            return manifest

    async def install_manual(self, name: str, recipe: InstallRecipe, *,
                             target_id: str | None = None,
                             replace_existing: bool = False) -> dict[str, Any]:
        """Manuel kurulum sihirbazi."""
        install_id = paths.validate_mcp_id(target_id or _slug(name))
        async with self._operation(install_id):
            if self.manifest(install_id) is not None and not replace_existing:
                raise RuntimeError(t(
                    "installer.already_installed", mcp_id=install_id))
            return await self._install(
                name=name, source="manual", source_id=name, version="0.0.0",
                recipe=recipe, target_id=install_id)

    async def _install(self, *, name: str, source: str, source_id: str,
                       version: str, recipe: InstallRecipe,
                       target_id: str | None = None) -> dict[str, Any]:
        # Gereken runtime yoksa HIC kurma: yarim/bozuk kurulum olusmaz.
        # (stdio manuel komutlar runtime gerektirmeyebilir -> tip None.)
        runtimes = cast(Any, self.kernel.get_module("runtimes"))
        missing = runtimes.missing_runtime(recipe.type)
        if missing:
            raise RuntimeError(t(
                "installer.runtime_missing", runtime=missing))
        mcp_id = paths.validate_mcp_id(target_id or _slug(name))
        # guncellemede mevcut kurulum korunur; SIFIRDAN kurulumda on-kurulum
        # basarisiz olursa klasor geri silinir (yarim kurulum kalintisi yok)
        fresh = not (paths.mcps_root() / mcp_id / "manifest.json").exists()
        root = paths.mcp_dir(mcp_id)
        log_file = root / "logs" / "install.log"
        log_file.write_text(
            f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] kurulum: {source}/{source_id} "
            f"tip={recipe.type} paket={recipe.package}\n", encoding="utf-8")

        # Paket NIHAI yolunda kurulur ve dogrulanir; eski surum once yedege
        # alinir, basarisizlikta geri konur. Staging'de kurup tasimak OLMAZ:
        # venv konsol betikleri / uv trampoline'lari MUTLAK yol gomer —
        # tasinan venv "uv trampoline failed to canonicalize script path"
        # benzeri hatalarla calismaz hale gelir. Ayni garanti (bozuk kurulum
        # canliya gecmez) yer degistirmeden saglanir.
        probe_result: dict[str, Any] = {}   # probe sonucu manifest'e
        package_install = recipe.type in ("pip", "npx") and recipe.package
        if package_install:
            runtime = cast(Any, self.kernel.modules.get("runtime"))
            target = root / "package"
            backup: Path | None = None
            if target.exists():
                backup = root / "state" / f".package-backup-{uuid.uuid4().hex}"
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.replace(backup)
            target.mkdir(parents=True, exist_ok=True)
            # hata hangi asamada olustugunu izle ki kullaniciya DOGRU
            # faz gosterilsin (pip install hatasi != protokol dogrulama hatasi).
            phase = "dependency_install"
            try:
                if recipe.type == "pip":
                    await asyncio.to_thread(
                        runtimes.create_venv_and_install,
                        root,
                        recipe.package,
                        log_file,
                    )
                else:
                    await asyncio.to_thread(
                        runtimes.npm_install,
                        root,
                        recipe.package,
                        log_file,
                    )

                # postinstall adimlari (or. playwright browser kurulumu)
                # — probe'dan ONCE (probe'un ihtiyac duydugu browser vb. hazir
                # olsun). Yalniz recipe opt-in ettiyse calisir (curated entry).
                if recipe.postinstall:
                    phase = "postinstall"
                    env = {**os.environ, **runtimes.runtime_path_env()}
                    with open(log_file, "a", encoding="utf-8") as plog:
                        await asyncio.to_thread(
                            run_postinstall, recipe.postinstall,
                            cwd=target, env=env, log=plog)

                if runtime is not None:
                    phase = "protocol_probe"
                    # Import-kirilmasi otomatik onarimi (MCP-bagimsiz): ust
                    # paketin yayinindan SONRA cikan bir bagimlilik surumu
                    # API kirarsa probe import hatasiyla coker. Imza
                    # goruldugunde suclu bagimlilik, ust paketin yayin
                    # tarihindeki surumune indirgenir ve probe bir kez daha
                    # denenir (runtimes/depfix.py). Onarim uygulanamazsa
                    # orijinal hata aynen yukari gider (rollback degismez).
                    for _probe_try in range(2):
                        try:
                            probe_result = await runtime.probe_install(
                                mcp_id, recipe.__dict__, root
                            ) or {}
                            break
                        except Exception as probe_exc:
                            runtime_tail = _log_tail(
                                root / "logs" / "runtime.log")
                            if (_probe_try > 0 or recipe.type != "pip"
                                    or not recipe.package):
                                raise
                            repaired = await asyncio.to_thread(
                                runtimes.repair_pip_import_conflict,
                                root, recipe.package, log_file,
                                f"{probe_exc} {runtime_tail}",
                            )
                            if not repaired:
                                raise
            except Exception as exc:
                tail = _log_tail(log_file)
                detail = f"{exc}. Son kurulum logu: {tail}" if tail else str(exc)
                message = _install_failure_message(
                    recipe.type, RuntimeError(detail), phase=phase
                )
                archive = _archive_install_failure(mcp_id, log_file, root)
                message += f" Tani kaydi: {archive}"
                logger.error("Kurulum dogrulamasi basarisiz (%s): %s",
                             mcp_id, message)
                with open(log_file, "a", encoding="utf-8") as log:
                    log.write(f"[hata] {message}\n")
                # bozuk kurulumu at, eski calisan surumu yerine geri koy
                await asyncio.to_thread(_rmtree_force, target)
                if fresh:
                    for attempt in range(6):
                        await asyncio.to_thread(_rmtree_force, root)
                        if not root.exists():
                            break
                        await asyncio.sleep(0.25 + attempt * 0.25)
                elif backup is not None and backup.exists():
                    backup.replace(target)
                raise RuntimeError(message) from exc
            else:
                if backup is not None and backup.exists():
                    await asyncio.to_thread(_rmtree_force, backup)
        # http: uzak endpoint, yerel kurulum yok
        # docker: imajlar Docker deposunda yasar (yerel klasore kurulamaz)

        # kullanilan runtime'i COZUMLE ve manifest'e yaz (dashboard
        # gosterir, repair/update ayni karari tekrar uretir).
        resolved_runtime: dict[str, Any] = {}
        if recipe.type == "pip":
            info = runtimes.resolved_python_info(root)
            if info:
                # neden bu surum? (recipe specifier varsa onu yaz)
                rr_py = (recipe.runtime_requirements or {}).get("python") or {}
                spec = rr_py.get("specifier", "") if isinstance(rr_py, dict) else ""
                info.setdefault(
                    "reason",
                    f"requires-python {spec}" if spec
                    else "paket metadata'sina gore secildi")
                info.setdefault(
                    "metadata_source",
                    "pypi-exact" if "==" in (recipe.package or "")
                    else "pypi-latest")
                resolved_runtime["python"] = info
        elif recipe.type == "npx":
            # Task 6: paketin engines.node'una gore SECILEN Node'u yaz (version/
            # executable/major/reason). Coklu yonetilen Node varsa dogru major.
            info = runtimes.resolved_node_info_for(recipe.package, root)
            if info:
                resolved_runtime["node"] = info

        # Katalog/registry etiketi yerine GERCEKTEN kurulan paket surumunu
        # kaydet. Bu, manuel kurulumdaki 0.0.0'i ve surum araligi nedeniyle
        # registry latest'ten daha eski bir surum kurulmasini dogru yansitir.
        if package_install:
            actual_version = runtimes.installed_package_version(
                recipe.type, recipe.package, root)
            if actual_version:
                version = actual_version

        manifest = {
            "id": mcp_id, "name": name, "source": source,
            "source_id": source_id, "version": version,
            "install": recipe.__dict__,
            "enabled": True,
            # kurulum probe sonucu + turetilmis saglik. (Probe initialize'da
            # patlarsa kurulum zaten geri alinir; buraya yalniz basarili probe gelir.)
            "probe": probe_result,
            "health": derive_health(probe_result),
            "resolved_runtime": resolved_runtime,
            "created": time.time(), "updated": time.time(),
        }
        self._write_manifest(mcp_id, manifest)
        await self.emit("mcp.installed", {"id": mcp_id, "name": name,
                                          "source": source, "version": version})
        return manifest

    # -- kaldirma --------------------------------------------------------------------
    @_serialized_mcp_operation
    async def uninstall(self, mcp_id: str) -> bool:
        mcp_id = paths.validate_mcp_id(mcp_id)
        runtime = cast(Any, self.kernel.get_module("runtime"))
        # surec ne olursa olsun durdurulsun; stop hatasi kaldirmayi engellemesin
        try:
            await runtime.stop_mcp(mcp_id)
        except Exception:
            logger.exception("Kaldirma sirasinda durdurma hatasi: %s", mcp_id)
        root = paths.mcps_root() / mcp_id
        if not root.exists():
            return False

        # Klasoru komple sil; salt-okunur npm cache dosyalari yazilabilir
        #    kilinir (_rmtree_force), Windows kilidi icin kisa beklemelerle
        #    tekrar denenir. Manifest silme BASARIDAN SONRAYA birakilir: kilitli
        #    dosya kalirsa MCP listede gorunmeye devam eder ve kullanici yeniden
        #    deneyebilir; hayalet basari raporlanmaz. Buyuk node_modules agaclari
        #    event loop'u
        #    bloklamasin diye silme thread'de yapilir. Deneme penceresi,
        #    arka planda kosulan yetim-supurmenin (runtime.close) kilitleri
        #    acmasina firsat verecek kadar genis; ilk denemede silinirse
        #    aninda biter.
        last_error: OSError | None = None
        for attempt in range(6):
            try:
                await asyncio.to_thread(_rmtree_force, root)
            except OSError as exc:
                last_error = exc
            if not root.exists():
                break
            await asyncio.sleep(0.5 + attempt * 0.5)
        if root.exists():
            logger.error("Kaldirmada artik dosya kaldi: %s (%s)",
                         root, last_error or "kilitli dosya")
            self._invalidate_inventory()
            raise RuntimeError(t(
                "installer.uninstall_incomplete", path=root))
        self._invalidate_inventory()
        await self.emit("mcp.uninstalled", {"id": mcp_id})
        return True

    # -- NOT 20: kullanici yapilandirmasi (args/env) -----------------------------------
    @_serialized_mcp_operation
    async def update_config(self, mcp_id: str, args: list[str] | None = None,
                            env: dict[str, str] | None = None,
                            field_values: dict[str, str] | None = None) -> dict[str, Any]:
        """GUI'den yapilandirma degisikligi: kaydet + calisiyorsa yeniden baslat.

        field_values verilirse env/args, manifest'teki config_fields
        tanimina gore yeniden uretilir (kullanici dostu yol).
        """
        manifest = self.manifest(mcp_id)
        if manifest is None:
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        if field_values is not None:
            # turetilmis alanlar da kabul edilir: Yapilandir formu env'den
            # uretilmis alanlarla kaydettiginde ayni tanim burada da gecerli
            f_env, f_args, f_cfg, f_cwd = apply_field_values(
                derive_config_fields(manifest["install"]), field_values)
            base_env = dict(env if env is not None
                            else manifest["install"].get("env", {}))
            base_env.update(f_env)
            manifest["install"]["env"] = base_env
            base_args = (list(args) if args is not None
                         else manifest["install"].get("base_args", []))
            cfg_args = _write_config_json(mcp_id, f_cfg)
            manifest["install"]["base_args"] = base_args
            manifest["install"]["args"] = base_args + f_args + cfg_args
            if f_cwd:
                manifest["install"]["cwd"] = f_cwd
            manifest["field_values"] = field_values
        else:
            if args is not None:
                manifest["install"]["args"] = list(args)
            if env is not None:
                manifest["install"]["env"] = dict(env)
        self._write_manifest(mcp_id, manifest)
        runtime = cast(Any, self.kernel.get_module("runtime"))
        if runtime.is_running(mcp_id):
            await runtime.restart_mcp(mcp_id)
        await self.emit("mcp.config.updated", {"id": mcp_id})
        return manifest

    @_serialized_mcp_operation
    async def rollback_mcp(self, mcp_id: str, *,
                           restart: bool | None = None) -> dict[str, Any]:
        """Son 'last_known_good' yedegine geri don.

        update() her basarili guncellemede onceki calisan surumu
        manifest['last_known_good'] (backup_dir: manifest+config+package) olarak
        saklar. Bu metot o yedekten paket+config+manifest'i geri yukler ve MCP'yi
        (calisiyorsa) yeniden baslatir."""
        manifest = self.manifest(mcp_id)
        if manifest is None:
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        lkg = manifest.get("last_known_good") or {}
        backup = str(lkg.get("backup") or "")
        bdir = Path(backup) if backup else None
        if bdir is None or not bdir.exists():
            raise RuntimeError(
                "Geri donulebilecek son calisan surum yok.")
        root = paths.mcps_root() / mcp_id
        backup_root = (root / "state" / "backups").resolve()
        bdir = bdir.resolve()
        if (backup_root not in bdir.parents or bdir.is_symlink()
                or not (bdir / "manifest.json").is_file()):
            raise RuntimeError("Geri donus yedegi gecersiz veya guvenli degil.")
        runtime = cast(Any, self.kernel.get_module("runtime"))
        was_running = runtime.is_running(mcp_id) if restart is None else restart
        await runtime.stop_mcp(mcp_id)

        pkg_backup = bdir / "package"
        package_path = root / "package"
        cfg_backup = bdir / "config"
        config_path = root / "config"
        man_backup = bdir / "manifest.json"
        guard = root / "state" / f".rollback-current-{uuid.uuid4().hex}"
        guard.mkdir(parents=True, exist_ok=False)
        shutil.copy2(root / "manifest.json", guard / "manifest.json")
        try:
            if package_path.exists():
                package_path.replace(guard / "package")
            if config_path.exists():
                config_path.replace(guard / "config")
            if pkg_backup.exists():
                if pkg_backup.is_symlink():
                    raise RuntimeError("Geri donus paket yedegi guvenli degil.")
                pkg_backup.replace(package_path)
            if cfg_backup.exists():
                if cfg_backup.is_symlink():
                    raise RuntimeError("Geri donus config yedegi guvenli degil.")
                cfg_backup.replace(config_path)
            shutil.copy2(man_backup, root / "manifest.json")
            self._invalidate_inventory()
        except Exception as exc:
            recovery_errors: list[str] = []
            for current in (package_path, config_path):
                if current.exists():
                    try:
                        await asyncio.to_thread(_rmtree_force, current)
                    except OSError as recovery_exc:
                        recovery_errors.append(f"{current.name}: {recovery_exc}")
            for name, current in (("package", package_path),
                                  ("config", config_path)):
                saved = guard / name
                if saved.exists():
                    try:
                        saved.replace(current)
                    except OSError as recovery_exc:
                        recovery_errors.append(f"{name}: {recovery_exc}")
            try:
                shutil.copy2(guard / "manifest.json", root / "manifest.json")
                self._invalidate_inventory()
            except OSError as recovery_exc:
                recovery_errors.append(f"manifest: {recovery_exc}")
            detail = str(exc)
            if recovery_errors:
                detail += "; mevcut surumu kurtarma hatalari: " + " | ".join(
                    recovery_errors)
            raise RuntimeError(f"Geri donus tamamlanamadi: {detail}") from exc

        await asyncio.to_thread(_rmtree_force, guard)
        if bdir.exists():
            await asyncio.to_thread(_rmtree_force, bdir)
        start_error = ""
        if was_running:
            try:
                await runtime.start_mcp(mcp_id)
            except Exception as exc:
                start_error = str(exc)
                logger.exception("Geri donulen MCP baslatilamadi: %s", mcp_id)
        await self.emit("mcp.rolledback",
                        {"id": mcp_id, "version": lkg.get("version", ""),
                         "start_error": start_error})
        restored = self.manifest(mcp_id) or {}
        return {"ok": not start_error,
                "version": restored.get("version", ""),
                "restored": True, "running": was_running and not start_error,
                "error": start_error}

    def _read_log_tail(self, mcp_id: str, cap: int = 6000) -> str:
        """MCP'nin runtime+install log kuyruklarini birlestir (teshis girdisi)."""
        tail = ""
        for kind in ("runtime", "install"):
            f = paths.mcps_root() / mcp_id / "logs" / f"{kind}.log"
            if f.exists():
                try:
                    tail += f.read_text(encoding="utf-8", errors="replace")[-cap:]
                except OSError:
                    pass
        return tail

    @_serialized_mcp_operation
    async def repair_mcp(self, mcp_id: str) -> dict[str, Any]:
        """Bozuk MCP'yi ONCE teshis et, sonra hata tipine gore onar.

        update()'ten ayrilir: korlemesine reinstall YAPMAZ. diagnose_repair
        karar agacindan gelen stratejiye gore davranir — yalniz paket/ortam
        bozuksa (venv/node_modules/uyumsuz python/tools_list) temiz yeniden
        kurar; auth/url/docker daemon gibi durumlarda paketi KORUR ve kullaniciya
        net aksiyon dondurur (configure/check_url/start_docker)."""
        manifest = self.manifest(mcp_id)
        if manifest is None:
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        diagnosis = diagnose_repair(manifest, self._read_log_tail(mcp_id))
        strategy = diagnosis.get("strategy", "")
        reinstall_strategies = {
            "clean_reinstall", "reinstall", "reinstall_lower_python"}
        if strategy in reinstall_strategies:
            # repair update() CAGIRMAZ — ayni surumu temiz yeniden kurar
            # (reinstall_mcp = update(pin_version=True): surum yukseltmez).
            result = await self.reinstall_mcp(mcp_id)
            await self.emit("mcp.repaired",
                            {"id": mcp_id, "strategy": strategy,
                             "reinstalled": True})
            return {"ok": bool(result.get("ok", True)), "repaired": True,
                    "reinstalled": True, "strategy": strategy,
                    "action": "reinstall", "diagnosis": diagnosis,
                    "version": result.get("version", "")}
        # reinstall etmeyen stratejiler: paketi koru, kullanici aksiyonu dondur
        action_map = {"start_docker": "start_docker", "check_url": "check_url",
                      "update_env": "configure"}
        action = action_map.get(strategy, "view_logs")
        await self.emit("mcp.repaired",
                        {"id": mcp_id, "strategy": strategy,
                         "reinstalled": False, "action": action})
        return {"ok": True, "repaired": False, "reinstalled": False,
                "strategy": strategy, "action": action, "diagnosis": diagnosis}

    # -- guncelleme ----------------------------------------------------------
    async def check_update(self, mcp_id: str) -> dict[str, Any]:
        """Guncel surumu iki kaynaktan ogren, yuksek olani esas al.

        1. Kaynak adapter'i (registry/smithery icin canli; curated/custom
           icin KATALOGDAKI DONMUS surum — tek basina yetmez!)
        2. Canli paket deposu (npm/PyPI) — statik kataloglardan ve manuel
           kurulan npx/pip MCP'lerin gercek guncel surumu buradan gelir.
        """
        manifest = self.manifest(mcp_id)
        if manifest is None:
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        install = manifest.get("install", {})
        recipe_type = str(install.get("type", ""))
        package_spec = str(install.get("package", ""))
        current_version = str(manifest.get("version", ""))
        if recipe_type in ("pip", "npx") and package_spec:
            runtimes = cast(Any, self.kernel.get_module("runtimes"))
            actual = runtimes.installed_package_version(
                recipe_type, package_spec, paths.mcps_root() / mcp_id
            )
            if actual:
                current_version = actual
        candidates: list[str] = []
        note = ""
        recipe_changed = False
        constrained = _spec_constrained(recipe_type, package_spec)
        if manifest["source"] != "manual":
            sources = self.kernel.get_module("sources", SourcesModule)
            try:
                detail = await asyncio.to_thread(
                    sources.adapter(manifest["source"]).get_details,
                    manifest["source_id"])
                if detail is not None:
                    recipe_changed = _source_recipe_changed(
                        manifest, detail.install)
                    # Surumsuz npm/PyPI tariflerinde paket deposu tek surum
                    # otoritesidir. Katalogdaki urun etiketi farkli bir olcek
                    # kullanabilir (0.1.0 vs paket 0.0.1a4) ve sonsuz update
                    # dongusu yaratmamali. Sabit tarifler ve paket-disi tipler
                    # ise yeni katalog tarifini izler.
                    if detail.version and (
                            constrained
                            or recipe_type not in ("pip", "npx")):
                        candidates.append(str(detail.version))
            except Exception as exc:
                note = f"kaynak denetimi basarisiz: {exc}"
        live = ""
        if not constrained:
            live = await asyncio.to_thread(
                live_latest_version, recipe_type, package_spec)
        if live:
            candidates.append(live)
        if not candidates:
            result = {"update_available": recipe_changed,
                      "latest": current_version if recipe_changed else "",
                      "current": current_version,
                      "note": note or (
                          "kaynak kurulum tarifi degisti"
                          if recipe_changed else
                          "tarif surum kisitli; kaynak yeni tarif "
                          "yayimlamadan otomatik yukseltilemez"
                          if constrained
                          else "surum bilgisi alinamadi "
                               "(paket deposu olmayan kurulum)")}
        else:
            latest = max(candidates, key=_ver)
            result = {"update_available": (
                      recipe_changed or _ver(latest) > _ver(current_version)),
                      "latest": latest, "current": current_version}
            if recipe_changed and _ver(latest) <= _ver(current_version):
                result["note"] = "kaynak kurulum tarifi degisti"
        state = self.kernel.get_module("state", StateModule)
        state.set("updates", mcp_id, result)
        return result

    async def reinstall_mcp(self, mcp_id: str) -> dict[str, Any]:
        """Mevcut surumu temiz YENIDEN kur (repair: bozuk venv/
        node_modules onarimi). update()'ten farkli: surumu YUKSELTMEZ,
        manifest surumu sabit kalir; ayni yedek/probe/rollback transaction'i
        kullanir (probe ready degilse otomatik geri doner)."""
        return await self.update(mcp_id, pin_version=True)

    @_serialized_mcp_operation
    async def update(self, mcp_id: str, *,
                     pin_version: bool = False) -> dict[str, Any]:
        """Yedekle -> yeni surumu kur -> basarisizsa rollback.

        pin_version=True: surumu YUKSELTME (repair/reinstall); paket temiz
        yeniden kurulur ama manifest surumu korunur."""
        manifest = self.manifest(mcp_id)
        if manifest is None:
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        install = manifest.get("install", {})
        recipe_type = str(install.get("type", ""))
        package_spec = str(install.get("package", ""))
        if recipe_type in ("pip", "npx") and package_spec:
            runtimes = cast(Any, self.kernel.get_module("runtimes"))
            actual = runtimes.installed_package_version(
                recipe_type, package_spec, paths.mcps_root() / mcp_id
            )
            # Eski manifest katalog etiketini tasiyabiliyordu. Repair bu
            # etiketi pinlerse gercek kurulu paketi sessizce downgrade eder.
            # Transaction baslamadan yerel paket metadata'siyla uzlastir.
            if actual and actual != str(manifest.get("version", "")):
                manifest["version"] = actual
                try:
                    self._write_manifest(mcp_id, manifest)
                except OSError as exc:
                    return {
                        "ok": False,
                        "error": f"Kurulu paket surumu kaydedilemedi: {exc}",
                        "rolled_back": True,
                    }
        pinned_version = manifest.get("version", "")
        runtime = cast(Any, self.kernel.get_module("runtime"))
        was_running = runtime.is_running(mcp_id)
        await runtime.stop_mcp(mcp_id)

        # yedek: manifest + config — MCP'nin KENDI klasorunde tutulur
        # (kapsama ilkesi: mcps/<id> silinirse yedek kalintisi da gitsin)
        root = paths.mcps_root() / mcp_id
        backup_dir = (
            root / "state" / "backups"
            / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        )
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / "manifest.json", backup_dir / "manifest.json")
        if (root / "config").exists():
            shutil.copytree(root / "config", backup_dir / "config",
                            dirs_exist_ok=True)
        # Paket agaci de ayni transaction'in parcasidir. Yalniz manifesti
        # geri almak yeterli degildir: yeni paket protokol testini gecip
        # normal baslatmada hata verirse eski manifest + yeni paket karisimi
        # kalirdi. Tasima ayni disk uzerinde atomiktir ve buyuk node_modules/
        # venv agacini kopyalamaz.
        package_path = root / "package"
        package_backup = backup_dir / "package"
        package_install = (
            manifest["install"].get("type") in ("pip", "npx")
            and manifest["install"].get("package")
        )
        if package_install and package_path.exists():
            package_path.replace(package_backup)

        old_env = _user_env_from_manifest(manifest)
        # config korumasi: kullanici degerleri field_values uzerinden tasinir
        # (uretilmis arg'lar yeniden uretilir); HAM ekler user_args'tan gelir.
        # base_args eski tarifin sabit argumanlarini da icerir — onu gecirmek
        # taze tarifle birlesince argumanlari ciftlerdi. Eski manifest'lerde
        # user_args yoksa hic gecirme (ciftlemektense ek kaybetmek guvenli).
        old_extras = manifest["install"].get("user_args")
        old_fields = manifest.get("field_values") or None
        try:
            if manifest["source"] == "manual":
                # manuel kurulum: ayni tarifle yeniden kur — sabitlenmemis
                # npm/pip paketi dogal olarak en guncel surumu ceker
                recipe = InstallRecipe.from_dict(manifest["install"])
                if pin_version:
                    recipe.package = _pin_package_version(
                        recipe.type, recipe.package, pinned_version)
                new_manifest = await self.install_manual(
                    manifest["name"], recipe, target_id=mcp_id,
                    replace_existing=True)
                # install_manual taze manifest yazar; kullanicinin alan
                # degerleri ve ham ekleri korunarak geri islenir
                new_manifest["field_values"] = manifest.get("field_values", {})
                new_manifest["install"]["base_args"] = \
                    manifest["install"].get("base_args", [])
                new_manifest["install"]["user_args"] = \
                    manifest["install"].get("user_args", [])
                if manifest.get("description"):
                    new_manifest["description"] = manifest["description"]
                self._write_manifest(mcp_id, new_manifest)
            else:
                new_manifest = await self.install_from_source(
                    manifest["source"], manifest["source_id"],
                    user_env=old_env, user_args=old_extras or None,
                    field_values=old_fields, reinstall=True,
                    target_id=mcp_id,
                    pin_package_version=(pinned_version
                                         if pin_version else ""))
                # kaynak o an aciklama dondurmediyse karttaki metin silinmesin
                if not new_manifest.get("description") and \
                        manifest.get("description"):
                    new_manifest["description"] = manifest["description"]
                    self._write_manifest(mcp_id, new_manifest)
            # gercek surumu isle: katalog surumu donmus olabilir (curated/
            # custom "0.1.0" derken canli depo 0.1.3 kurmustur). Yalniz
            # SABITLENMEMIS paketlerde gecerli — sabitli tarif ne diyorsa
            # o kurulur, canli surum yazmak yaniltici olur.
            if pin_version:
                # repair: surumu YUKSELTME — manifest surumunu koru
                # (paket temiz yeniden kuruldu, surum etiketi sabit kalir).
                new_manifest["version"] = pinned_version
                self._write_manifest(mcp_id, new_manifest)
            # bu update'ten ONCEKI calisan surum 'last_known_good' olarak
            # kaydedilir (backup_dir manifest+config+package tasir); kullanici
            # bozuk update sonrasi manuel rollback yapabilir.
            new_manifest["last_known_good"] = {
                "version": manifest.get("version", ""),
                "backup": str(backup_dir),
                "created_at": time.time(),
            }
            self._write_manifest(mcp_id, new_manifest)
            # Yeni surum kuruldu ama PROBE READY degilse (initialize ok
            # ama tools/list fail gibi) update BASARILI sayilmaz -> otomatik
            # rollback (last_known_good). _install initialize patlamasinda zaten
            # raise eder; bu kontrol 'partial/failed' (raise etmeyen) durumu
            # yakalar. http/docker'da yerel probe yok -> derive_health 'ready'.
            new_health = derive_health(new_manifest.get("probe") or {})
            if new_health.get("status") != "ready":
                logger.warning("Update probe READY degil (%s, status=%s); "
                               "otomatik rollback", mcp_id,
                               new_health.get("status"))
                rolled = await self.rollback_mcp(
                    mcp_id, restart=was_running)
                await self.emit("mcp.update.rolledback",
                                {"id": mcp_id, "status": new_health.get("status")})
                rollback_error = str(rolled.get("error") or "")
                error = ("Yeni surum dogrulanamadi (probe ready degil); "
                         "onceki calisan surume donuldu.")
                if rollback_error:
                    error += f" Eski surum baslatilamadi: {rollback_error}"
                return {"ok": False, "rolled_back": True,
                        "version": rolled.get("version",
                                              manifest.get("version", "")),
                        "health": new_health,
                        "error": error}
            # guncelleme rozeti temizlensin: artik gunceliz
            state = self.kernel.get_module("state", StateModule)
            state.set("updates", mcp_id, {
                "update_available": False,
                "latest": new_manifest["version"],
                "current": new_manifest["version"]})
            if was_running:
                await runtime.start_mcp(mcp_id)
            await asyncio.to_thread(
                _prune_update_backups, root, backup_dir)
            await self.emit("mcp.updated", {"id": mcp_id,
                                            "version": new_manifest["version"]})
            return {"ok": True, "version": new_manifest["version"],
                    "backup": str(backup_dir)}
        except Exception as exc:
            rollback_errors: list[str] = []
            # rollback: paket + config + manifest birlikte eski haline doner
            if package_install:
                try:
                    if package_path.exists():
                        await asyncio.to_thread(_rmtree_force, package_path)
                    if package_backup.exists():
                        package_backup.replace(package_path)
                except Exception as restore_exc:
                    rollback_errors.append(f"paket: {restore_exc}")
            try:
                config_path = root / "config"
                if config_path.exists():
                    await asyncio.to_thread(_rmtree_force, config_path)
                if (backup_dir / "config").exists():
                    shutil.copytree(backup_dir / "config", config_path)
                else:
                    config_path.mkdir(parents=True, exist_ok=True)
            except Exception as restore_exc:
                rollback_errors.append(f"config: {restore_exc}")
            try:
                shutil.copy2(
                    backup_dir / "manifest.json", root / "manifest.json"
                )
            except Exception as restore_exc:
                rollback_errors.append(f"manifest: {restore_exc}")
            if was_running:
                try:
                    await runtime.start_mcp(mcp_id)
                except Exception as restore_exc:
                    rollback_errors.append(
                        f"eski surumu baslatma: {restore_exc}"
                    )
            if not rollback_errors and backup_dir.exists():
                try:
                    await asyncio.to_thread(_rmtree_force, backup_dir)
                except OSError as cleanup_exc:
                    logger.warning("Basarisiz update yedegi temizlenemedi: %s",
                                   cleanup_exc)
            error = str(exc)
            if rollback_errors:
                error += "; rollback sorunlari: " + " | ".join(
                    rollback_errors
                )
            logger.error("MCP guncellemesi basarisiz (%s): %s",
                         mcp_id, error)
            await self.emit("mcp.update.failed",
                            {"id": mcp_id, "error": error})
            return {"ok": False, "error": error,
                    "rolled_back": not rollback_errors,
                    "backup": str(backup_dir)}

    # -- kurulum dizinini tasima -----------------------------------------------------
    async def move_mcps_root(self, new_dir: str) -> dict[str, Any]:
        async with self._tree_operation("MCP kok dizini"):
            return await self._move_mcps_root(new_dir)

    async def _move_mcps_root(self, new_dir: str) -> dict[str, Any]:
        """MCP kurulum kokunu degistir; mevcut kurulumlari TASIR.

        Akis: calisanlari durdur -> klasorleri yeni koke tasi -> ayari
        kalici kil -> onceden calisanlari yeniden baslat. Kullaniciya
        kopyalama/temizlik isi kalmaz.
        """
        new_root = Path(new_dir).expanduser().resolve()
        old_root = paths.mcps_root().resolve()
        anchor = Path(new_root.anchor).resolve() if new_root.anchor else new_root
        if new_root == anchor:
            raise RuntimeError("MCP kurulum dizini bir disk/dosya sistemi kökü olamaz.")
        if new_root == old_root:
            return {"moved": 0, "dir": str(new_root), "note": "ayni dizin"}
        if old_root in new_root.parents or new_root in old_root.parents:
            raise RuntimeError(t("installer.target_inside_root"))
        if new_root.exists() and any(new_root.iterdir()):
            raise RuntimeError(t("gateway.target_not_empty", path=new_root))
        new_root.mkdir(parents=True, exist_ok=True)

        runtime = cast(Any, self.kernel.get_module("runtime"))
        installed = [m["id"] for m in self.list_installed()]
        was_running = [mid for mid in installed if runtime.is_running(mid)]
        children = list(old_root.iterdir()) if old_root.exists() else []
        for child in children:
            target = new_root / child.name
            if target.exists():
                raise RuntimeError(t(
                    "installer.target_exists", path=target))

        for mid in installed:
            await runtime.stop_mcp(mid)

        moved_paths: list[tuple[Path, Path]] = []
        try:
            for child in children:
                target = new_root / child.name
                try:
                    await asyncio.to_thread(
                        shutil.move, str(child), str(target))
                except OSError as exc:
                    raise RuntimeError(t(
                        "installer.move_item_failed",
                        name=child.name,
                        error=exc,
                    )) from exc
                moved_paths.append((child, target))

            paths.set_mcps_root(new_root)
            self._invalidate_inventory()
            state = self.kernel.get_module("state", StateModule)
            state.set("settings", "mcps_dir", str(new_root))
        except Exception:
            paths.set_mcps_root(old_root)
            rollback_errors = []
            for source, target in reversed(moved_paths):
                if not target.exists():
                    continue
                try:
                    await asyncio.to_thread(
                        shutil.move, str(target), str(source))
                except OSError as exc:
                    rollback_errors.append(f"{target.name}: {exc}")
            self._invalidate_inventory()
            restart_errors = {}
            for mid in was_running:
                try:
                    await runtime.start_mcp(mid)
                except Exception as exc:
                    restart_errors[mid] = str(exc)
            if rollback_errors or restart_errors:
                logger.error(
                    "Kurulum dizini tasima geri almasi eksik: files=%s "
                    "restart=%s", rollback_errors, restart_errors)
            raise

        errors = {}
        for mid in was_running:
            try:
                await runtime.start_mcp(mid)
            except Exception as exc:
                errors[mid] = str(exc)
        await self.emit("mcps.root.moved", {"dir": str(new_root),
                                            "moved": len(moved_paths)})
        return {"moved": len(moved_paths), "dir": str(new_root),
                "restarted": was_running, "errors": errors}

    def backup_one(self, mcp_id: str) -> str:
        """Tek MCP'nin manifest, config ve uzantilarini arsive yedekle.

        Arsiv ici yol duzeni backup_all ile ayni ('mcps/<id>/...');
        restore_backup ayni eslemeyle geri yukler.
        """
        import zipfile
        mcp_id = paths.validate_mcp_id(mcp_id)
        root = paths.mcps_root() / mcp_id
        mf = root / "manifest.json"
        if not mf.exists():
            raise RuntimeError(t("common.not_installed", mcp_id=mcp_id))
        target = (paths.home() / "history"
                  / f"{mcp_id}-yedek-{time.time_ns()}.zip")
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("backup-manifest.json", json.dumps(
                self._backup_manifest("mcp", [mcp_id]),
                ensure_ascii=False, indent=2))
            zf.write(mf, Path("mcps") / mcp_id / "manifest.json")
            cfg_dir = root / "config"
            if cfg_dir.exists():
                for cfg in cfg_dir.rglob("*"):
                    if cfg.is_file():
                        zf.write(cfg, Path("mcps") / mcp_id
                                 / cfg.relative_to(root))
            extensions_dir = root / "extensions"
            if extensions_dir.exists():
                for extension_file in extensions_dir.rglob("*"):
                    if extension_file.is_file():
                        zf.write(
                            extension_file,
                            Path("mcps") / mcp_id
                            / extension_file.relative_to(root),
                        )
        return str(target)

    @staticmethod
    def _backup_manifest(kind: str, items: list[str]) -> dict[str, Any]:
        from .. import __version__

        return {
            "app": "MCP Core Personal",
            "version": __version__,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "type": kind,
            "items": items,
        }

    # -- backup / restore ------------------------------------------------------
    def backup_all(self) -> str:
        """Manifest, config ve uzantilari tek arsive yedekle.

        Arsiv ici yollar sabittir ('mcps/<id>/...'); kurulum dizini
        tasinmis olsa da yedek her kurulumda geri yuklenebilir.
        """
        import zipfile
        target = paths.home() / "history" / f"backup-{time.time_ns()}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            mcps = paths.mcps_root()
            items = []
            for mf in mcps.glob("*/manifest.json"):
                items.append(mf.parent.name)
                zf.write(mf, Path("mcps") / mf.relative_to(mcps))
            for cfg in mcps.glob("*/config/**/*"):
                if cfg.is_file():
                    zf.write(cfg, Path("mcps") / cfg.relative_to(mcps))
            for extension_file in mcps.glob("*/extensions/**/*"):
                if extension_file.is_file():
                    zf.write(
                        extension_file,
                        Path("mcps") / extension_file.relative_to(mcps),
                    )
            ai_dir = paths.home() / "configs"
            for f in ai_dir.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(paths.home()))
            zf.writestr("backup-manifest.json", json.dumps(
                self._backup_manifest("full", sorted(set(items))),
                ensure_ascii=False, indent=2))
        return str(target)

    def restore_backup(self, archive: str) -> int:
        import zipfile
        archive_path = Path(archive).expanduser().resolve()
        if not archive_path.is_file():
            raise RuntimeError(f"Yedek arsivi bulunamadi: {archive_path}")

        max_files = 10000
        max_file_size = 256 * 1024 * 1024
        max_total_size = 1024 * 1024 * 1024
        planned: list[tuple[Any, Path]] = []
        total_size = 0
        home_root = paths.home().resolve()
        mcps_root = paths.mcps_root().resolve()
        seen_destinations: set[str] = set()

        with zipfile.ZipFile(archive_path) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if len(planned) >= max_files:
                    raise RuntimeError("Yedek arsivinde cok fazla dosya var")
                if info.flag_bits & 0x1:
                    raise RuntimeError("Sifreli yedek arsivi desteklenmiyor")
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise RuntimeError(
                        f"Yedek arsivinde sembolik bag var: {info.filename}")
                if info.file_size > max_file_size:
                    raise RuntimeError(
                        f"Yedek dosyasi cok buyuk: {info.filename}")
                total_size += info.file_size
                if total_size > max_total_size:
                    raise RuntimeError("Yedek arsivi acilmis halde cok buyuk")

                raw_name = info.filename.replace("\\", "/")
                rel = Path(raw_name)
                if (not rel.parts or rel.is_absolute()
                        or any(part in ("", ".", "..") for part in rel.parts)
                        or ":" in rel.parts[0]):
                    raise RuntimeError(
                        f"Gecersiz yedek yolu: {info.filename}")
                if tuple(rel.parts) == ("backup-manifest.json",):
                    # backup_one/backup_all'in kendi format metadata'si;
                    # hedefe yazilmaz ama boyut/zip sifre kontrollerinden gecer.
                    continue
                if rel.parts[0] == "mcps":
                    if len(rel.parts) < 3:
                        raise RuntimeError(
                            f"Gecersiz MCP yedek yolu: {info.filename}")
                    paths.validate_mcp_id(rel.parts[1])
                    # Yedek sozlesmesi yalniz manifest, config ve Power-Boost
                    # uzantilaridir. Hazirlanmis bir ZIP package/ altina kod
                    # enjekte edip sonraki MCP baslatmasinda calistiramaz.
                    if (rel.parts[2] != "manifest.json"
                            and rel.parts[2] not in ("config", "extensions")):
                        raise RuntimeError(
                            f"Desteklenmeyen MCP yedek yolu: {info.filename}")
                    if rel.parts[2] == "manifest.json" and len(rel.parts) != 3:
                        raise RuntimeError(
                            f"Gecersiz manifest yedek yolu: {info.filename}")
                    dest = mcps_root.joinpath(*rel.parts[1:]).resolve()
                    base = mcps_root
                elif rel.parts[0] == "configs":
                    dest = home_root.joinpath(*rel.parts).resolve()
                    base = home_root
                else:
                    raise RuntimeError(
                        f"Desteklenmeyen yedek yolu: {info.filename}")
                if not dest.is_relative_to(base):
                    raise RuntimeError(
                        f"Yedek yolu hedef disina cikiyor: {info.filename}")
                destination_key = os.path.normcase(str(dest))
                if destination_key in seen_destinations:
                    raise RuntimeError(
                        f"Yedekte yinelenen hedef var: {info.filename}")
                seen_destinations.add(destination_key)
                planned.append((info, dest))

            staged: list[tuple[Path, Path]] = []
            try:
                actual_total = 0
                for info, dest in planned:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    temporary = dest.with_name(
                        f".{dest.name}.restore-{uuid.uuid4().hex}.tmp")
                    staged.append((temporary, dest))
                    with zf.open(info) as src, open(temporary, "wb") as out:
                        written = 0
                        while True:
                            chunk = src.read(1024 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            actual_total += len(chunk)
                            if written > max_file_size \
                                    or actual_total > max_total_size:
                                raise RuntimeError(
                                    "Yedek acma boyut sinirini asti")
                            out.write(chunk)
                replaced: list[tuple[Path, Path | None]] = []
                try:
                    for temporary, dest in staged:
                        previous: Path | None = None
                        if dest.exists():
                            if not dest.is_file():
                                raise RuntimeError(
                                    f"Yedek hedefi dosya degil: {dest}")
                            previous = dest.with_name(
                                f".{dest.name}.before-restore-"
                                f"{uuid.uuid4().hex}.tmp")
                            os.replace(dest, previous)
                        try:
                            os.replace(temporary, dest)
                        except BaseException:
                            if previous is not None and previous.exists():
                                os.replace(previous, dest)
                            raise
                        replaced.append((dest, previous))
                except BaseException:
                    for dest, previous in reversed(replaced):
                        dest.unlink(missing_ok=True)
                        if previous is not None and previous.exists():
                            os.replace(previous, dest)
                    raise
                else:
                    for _dest, previous in replaced:
                        if previous is not None:
                            previous.unlink(missing_ok=True)
            finally:
                for temporary, _dest in staged:
                    temporary.unlink(missing_ok=True)
        count = len(planned)
        self._invalidate_inventory()
        return count
