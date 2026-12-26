"""MCP Power-Boost — kurulu MCP'lere ek yetenekler kazandiran CLI.

Bu arac sifirdan MCP yapmaz ve ayri bir ``mcps/<boost>`` kurulumu olusturmaz.
Yalnizca kurulu bir hedefin ``extensions/<boost>`` klasorune ek tool
provider'i kurar. Runtime bu araclari hedef MCP'nin kendi tool listesine
katar; AI istemcisi ayri bir boost servisi gormez.

Calisma mantigi (kapsama + servis-bagimsiz ilkeye uygun):
  * Boost, HEDEF MCP kurulu DEGILSE hata verir (once o MCP kurulmalidir).
  * Kurulum/geri alma dosyalari yalniz OS temp altinda tutulur.
  * Kuruluysa uzanti geri alinabilir bir transaction ile hedefe kurulur.
  * Uzanti gercek MCP initialize + tools/list dogrulamasini gecmeden
    etkinlestirilmez; eski surum hata halinde geri alinir.
  * Guncellemede uzantinin kalici state/ verisi korunur.
  * Ucuncu taraf paketin kaynagina dokunulmaz (guncellemede bozulmaz).
  * Hedef MCP kaldirilirsa uzantilar da ayni klasorle birlikte kaldirilir.

Calistirma:
    python tools/mcp_extender.py
    python tools/mcp_extender.py list
    python tools/mcp_extender.py check --probe
    python tools/mcp_extender.py install word-power
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

EXTENDER_VERSION = "2.1.2"
MCP_PROTOCOL_VERSION = "2025-06-18"

# mcpcore/__init__.py tum modulleri (Gateway, Tunnel, ...) toptan import eder.
# EXE farkli bir makinede calistiginda bu zincirin herhangi bir halkasi
# kirilabilir. paths.py fonksiyonlari basit — dogrudan inline.
_mcps_root_override: Path | None = None

class _Paths:
    REDIRECT_FILE = "home-redirect.txt"
    _DATA_MARKERS = (
        ("history", "core.db"),
        (REDIRECT_FILE,),
        ("runtime", "app.lock.json"),
    )
    _DATA_SUBDIRS = ("mcps", "runtimes", "configs", "logs", "downloads")

    @staticmethod
    def default_home() -> Path:
        return Path.home() / ".mcp-core-personal"

    @staticmethod
    def installed_data_home() -> Path:
        """mcpcore/paths.py ile AYNI varsayilan: paketlenmis kurulumda veri
        koku artik %LOCALAPPDATA%\\MCP-CORE Personal'dir (Program Files/data
        DEGIL). Bu secim ana uygulamada sessizce yapilir (redirect dosyasi
        YAZILMAZ); bu yuzden burada da ayni adayi tanimak zorundayiz."""
        if os.name == "nt":
            local = os.environ.get("LOCALAPPDATA")
            if local:
                return Path(local) / "MCP-CORE Personal"
        return _Paths.default_home()

    @staticmethod
    def _home_has_data(root: Path) -> bool:
        try:
            if not root.is_dir():
                return False
            if any(root.joinpath(*parts).exists()
                   for parts in _Paths._DATA_MARKERS):
                return True
            for sub in _Paths._DATA_SUBDIRS:
                p = root / sub
                if p.exists() and any(c.is_file() for c in p.rglob("*")):
                    return True
        except OSError:
            return False
        return False

    # Inno Setup AppId (installer/MCP-CORE-Personal.iss ile AYNI olmali).
    _INNO_APP_ID = "{B7E9F3A2-1C4D-4E6F-9A8B-2D5C7E1F3A6B}_is1"

    @staticmethod
    def _registry_install_dirs() -> list[Path]:
        """Inno Setup kurulum dizinini (`{app}`) Windows registry'sinden oku.

        ONEMLI: Installer uygulama verisini `{app}\\data` altina koyar (Program
        Files\\MCP-CORE Personal\\data ya da per-user LocalAppData\\Programs\\...
        \\data). Bu konum ne LOCALAPPDATA\\MCP-CORE Personal ne de legacy'dir;
        Downloads'tan calisan ayri Boost Center EXE'si onu ancak KURULUM YOLUNU
        registry'den okuyarak bulabilir. Bu, ana uygulamayi yeniden derlemeye
        gerek kalmadan konumdan bagimsiz, otoriter kesif saglar."""
        dirs: list[Path] = []
        if os.name != "nt":
            return dirs
        try:
            import winreg
        except ImportError:
            return dirs
        subkey = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                  "\\" + _Paths._INNO_APP_ID)
        views = [(winreg.HKEY_CURRENT_USER, 0),
                 (winreg.HKEY_LOCAL_MACHINE, getattr(winreg, "KEY_WOW64_64KEY", 0)),
                 (winreg.HKEY_LOCAL_MACHINE, getattr(winreg, "KEY_WOW64_32KEY", 0))]
        for hive, flag in views:
            try:
                with winreg.OpenKey(hive, subkey, 0,
                                    winreg.KEY_READ | flag) as key:
                    for value_name in ("InstallLocation",
                                       "Inno Setup: App Path"):
                        try:
                            raw, _ = winreg.QueryValueEx(key, value_name)
                        except OSError:
                            continue
                        text = str(raw or "").strip().rstrip("\\/")
                        if text:
                            cand = Path(text)
                            if cand not in dirs:
                                dirs.append(cand)
            except OSError:
                continue
        return dirs

    @staticmethod
    def _probe_homes() -> list[Path]:
        """Ana uygulamanin (mcpcore/paths.py + installer) secebilecegi TUM veri
        koku adaylari — Boost Center ayri bir EXE oldugu ve MCPCORE_HOME almadigi
        icin bunlari kendisi taramak zorunda:
          * <registry kurulum yolu>\\data      (installer varsayilani; ANA yol)
          * %LOCALAPPDATA%\\MCP-CORE Personal   (frozen taze-kurulum varsayilani)
          * <kendi exe>\\data                    (portable/yan yana kurulum)
          * ~/.mcp-core-personal                 (legacy varsayilan)
        """
        out: list[Path] = []
        candidates = [
            install_dir / "data"
            for install_dir in _Paths._registry_install_dirs()
        ]
        candidates.append(_Paths.installed_data_home())
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / "data")
        candidates.append(_Paths.default_home())
        for cand in candidates:
            if cand and cand not in out:
                out.append(cand)
        return out

    @staticmethod
    def _mcps_root_for(home: Path) -> Path:
        """Bir home'un mcps kokunu, o home'un ayar DB'sindeki OZEL mcps_dir'i
        onurlandirarak dondur (kullanici kurulum dizinini tasimis olabilir)."""
        db = home / "history" / "core.db"
        if db.exists():
            try:
                with sqlite3.connect(db) as con:
                    row = con.execute(
                        "SELECT v FROM kv WHERE ns='settings' AND k='mcps_dir'"
                    ).fetchone()
                if row:
                    custom = json.loads(row[0])
                    if custom:
                        return Path(custom).expanduser()
            except (sqlite3.Error, ValueError, OSError):
                pass
        return home / "mcps"

    @staticmethod
    def _home_has_installed_mcps(home: Path) -> bool:
        root = _Paths._mcps_root_for(home)
        try:
            return root.is_dir() and any(
                (child / "manifest.json").exists() for child in root.iterdir())
        except OSError:
            return False

    @staticmethod
    def home() -> Path:
        root = os.environ.get("MCPCORE_HOME")
        if root:
            return Path(root).expanduser()
        # Ana uygulamanin yazdigi acik yonlendirme dosyasi otoriterdir.
        redirect = _Paths.default_home() / _Paths.REDIRECT_FILE
        if redirect.exists():
            try:
                target = Path(
                    redirect.read_text(encoding="utf-8-sig").strip())
                if str(target) and target.exists():
                    return target
            except OSError:
                pass
        # Yonlendirme yoksa TUM standart konumlari dene: ONCE gercekten kurulu
        # MCP barindiran, sonra herhangi bir MCP-CORE verisi olan, en son
        # legacy varsayilan. Boylece ana uygulama hangi konumu secmis olursa
        # olsun (LOCALAPPDATA / <exe>\data / legacy) kurulu MCP'ler bulunur.
        probes = _Paths._probe_homes()
        for cand in probes:
            if _Paths._home_has_installed_mcps(cand):
                return cand
        for cand in probes:
            if _Paths._home_has_data(cand):
                return cand
        return _Paths.default_home()

    @staticmethod
    def machine_data_home() -> Path:
        """Ana uygulamanin yonetilen runtime kokunu aynen izle.

        Guncel kurulumlarda runtime'lar kullanici-yazilabilir
        ``%LOCALAPPDATA%\\MCP-CORE Personal`` altindadir. Eski Boost Center
        once ProgramData'yi seciyor ve orada kalmis eski/bos bir ``runtimes``
        klasoru varsa guncel Python'i hic goremiyordu. Once guncel kok, sonra
        yalniz geriye uyumluluk icin ProgramData denenir.
        """
        env_home = os.environ.get("MCPCORE_HOME")
        if env_home:
            return Path(env_home).expanduser()
        if os.name == "nt":
            current = _Paths.installed_data_home()
            if (current / "runtimes").is_dir():
                return current
            program_data = os.environ.get("PROGRAMDATA")
            if program_data:
                candidate = Path(program_data) / "MCP-CORE Personal"
                if (candidate / "runtimes").is_dir():
                    return candidate
        return _Paths.home()

    @staticmethod
    def runtimes_root() -> Path:
        return _Paths.machine_data_home() / "runtimes"

    @staticmethod
    def mcps_root() -> Path:
        return _mcps_root_override or _Paths._mcps_root_for(_Paths.home())

    @staticmethod
    def set_mcps_root(path) -> Path:
        global _mcps_root_override
        _mcps_root_override = Path(path).expanduser() if path else None
        _Paths.mcps_root().mkdir(parents=True, exist_ok=True)
        return _Paths.mcps_root()

paths = _Paths()

# -- ANSI / terminal -------------------------------------------------------
if sys.platform == "win32":
    try:  # eski cmd'de ANSI ac (Windows Terminal'de zaten acik)
        import ctypes
        _k = ctypes.windll.kernel32
        _k.SetConsoleMode(_k.GetStdHandle(-11), 7)
    except Exception:
        pass

C = {"r": "\033[0m", "b": "\033[1m", "dim": "\033[2m", "acc": "\033[38;5;141m",
     "ok": "\033[38;5;78m", "warn": "\033[38;5;179m", "bad": "\033[38;5;204m"}
if not sys.stdout.isatty():
    C = {k: "" for k in C}


def clear() -> None:
    # ANSI modu Windows'ta yukarida etkinlestiriliyor. Shell acmadan temizlemek
    # hem daha hizli hem de komut-calistirma yuzeyini tamamen kaldirir.
    if sys.stdout.isatty():
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def header(title: str) -> None:
    clear()
    bar = "=" * 58
    print(f"{C['acc']}{bar}{C['r']}")
    print(f"  {C['b']}MCP-CORE · Power-Boost{C['r']}")
    print(f"  {C['dim']}{title}{C['r']}")
    print(f"{C['acc']}{bar}{C['r']}\n")


def ask(prompt: str, default: str = "") -> str:
    suffix = f" {C['dim']}[{default}]{C['r']}" if default else ""
    return input(f"{prompt}{suffix}: ").strip() or default


def menu(title: str, options: list[str], *, back: str = "Geri") -> int:
    header(title)
    for i, opt in enumerate(options, 1):
        print(f"  {C['acc']}{i}{C['r']}) {opt}")
    print(f"  {C['dim']}0) {back}{C['r']}\n")
    while True:
        raw = input("Secim: ").strip()
        if raw.isdigit() and 0 <= int(raw) <= len(options):
            return int(raw)
        print(f"{C['bad']}Gecersiz secim.{C['r']}")


def pause() -> None:
    input(f"\n{C['dim']}Devam icin Enter...{C['r']}")


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")
    return s[:60] or "boost"


# -- kurulum koku + kurulu MCP'ler ----------------------------------------
def resolve_mcps_root() -> Path:
    """MCP-CORE calismasa da dogru mcps/ kokunu bul.

    _Paths.home() artik tum standart konumlari tarayip kurulu MCP barindiran
    home'u secer; mcps_root() de o home'un ayar DB'sindeki ozel mcps_dir'i
    onurlandirir. Testler icin acik override (_mcps_root_override) korunur.
    """
    return _mcps_root_override or _Paths._mcps_root_for(_Paths.home())


def candidate_mcps_roots() -> list[Path]:
    """Taranacak TUM mcps/ kokleri (oncelik sirali, tekrarsiz).

    ``_Paths.home()`` tek bir kok secer; ancak ana uygulama surumler arasinda
    veri kokunu degistirebildigi icin (legacy ~/.mcp-core-personal, {app}\\data,
    %LOCALAPPDATA%) kurulu MCP'ler bazen SECILMEYEN bir kokte kalir ve Boost
    Center "kurulu MCP/boost yok" der. Bu yuzden listeleme, hedef bulma ve
    denetim tum adaylari tarar; secim degil KAPSAMA sorunudur.

    MCPCORE_HOME ya da acik override verilmisse o otoriterdir; baska kok
    taranmaz (test ve bilincli yonlendirme davranisi korunur).
    """
    if _mcps_root_override:
        return [_mcps_root_override]
    roots: list[Path] = [_Paths._mcps_root_for(_Paths.home())]
    if os.environ.get("MCPCORE_HOME"):
        return roots
    for home in _Paths._probe_homes():
        root = _Paths._mcps_root_for(home)
        if root not in roots:
            roots.append(root)
    return roots


def _mcps_in_root(root: Path) -> list[dict]:
    out: list[dict] = []
    try:
        children = sorted(root.iterdir())
    except OSError:
        return out
    for child in children:
        mf = child / "manifest.json"
        if not mf.exists():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(data, dict) and data.get("id"):
            data["_root"] = str(child)
            out.append(data)
    return out


def installed_mcps() -> list[dict]:
    """Tum aday koklerdeki kurulu MCP'ler (kimlige gore tekillestirilmis).

    Ayni kimlik birden cok kokte varsa ONCELIKLI kok (bkz.
    ``candidate_mcps_roots``) kazanir; boylece bayat bir kopya dogru kurulumun
    onune gecmez."""
    out: list[dict] = []
    seen: set[str] = set()
    for root in candidate_mcps_roots():
        if not root.exists():
            continue
        for data in _mcps_in_root(root):
            mcp_id = str(data["id"])
            if mcp_id in seen:
                continue
            seen.add(mcp_id)
            out.append(data)
    return out


def _match_quality(fields: list[str], needles: list[str]) -> int:
    """Kimlik ipucu kalitesi: 2=tam/guclu, 1=gevsek, 0=eslesme yok.

    Kisa ve genel bir ipucu (or. ``word``) yalniz alt-dize/prefix olarak
    goruldugunde ilgisiz ``word-helper`` servislerine baglanmamalidir. Sekiz
    veya daha uzun ipuclari yerellestirilmis kimliklerde guvenli fallback'tir;
    herhangi uzunluktaki tam id/source/package eslesmesi de gucludur.
    """
    quality = 0
    for needle in needles:
        if needle in fields:
            return 2
        if any(needle in field for field in fields):
            quality = max(quality, 2 if len(needle) >= 8 else 1)
    return quality


def find_targets(match: list[str],
                 target_ids: list[str] | None = None) -> list[dict]:
    """Hedefleri kimlik/paket ipuclarina gore kararlı biçimde sirala.

    ``target_ids`` kanonik katalog kimlikleridir ve en yuksek onceligi alir;
    ancak kullanicinin kurulu manifest kimligi yerellestirilmis/ozellestirilmis
    olabilir (or. ``bilgisayar-kontrol-ocr``). Eski kod, target_ids doluyken
    guclu ``match`` eslesmelerini de tamamen eliyordu ve kurulu hedefi yanlis
    bicimde "kurulu degil" sayiyordu. Tam/prefix/alt-dize ipuclari fallback
    olarak kabul edilir; kanonik birebir eslesme siralamada yine daima kazanir.
    """
    needles = [m.casefold() for m in match if m]
    preferred = [m.casefold() for m in (target_ids or [])]
    candidates: list[tuple[int, int, dict]] = []
    for mf in installed_mcps():
        if mf.get("source") == "boost":
            continue
        fields = [
            str(mf.get("id", "")).casefold(),
            str(mf.get("source_id", "")).casefold(),
            str(mf.get("install", {}).get("package", "")).casefold(),
        ]
        score = 0
        preferred_rank = len(preferred)
        preferred_hit = False
        for rank, wanted in enumerate(preferred):
            if wanted in fields:
                score = max(score, 1000 - rank)
                preferred_rank = min(preferred_rank, rank)
                preferred_hit = True
        match_quality = _match_quality(fields, needles)
        for needle in needles:
            if needle in fields:
                score = max(score, 500)
            elif any(field.startswith(needle) for field in fields):
                score = max(score, 250)
            elif any(needle in field for field in fields):
                score = max(score, 100)
        if preferred and not preferred_hit and match_quality < 2:
            continue
        if score:
            candidates.append((score, -preferred_rank, mf))
    if not candidates:
        return []
    candidates.sort(key=lambda item: (
        item[0], item[1], str(item[2].get("id", ""))
    ), reverse=True)
    return [item[2] for item in candidates]


def find_target(match: list[str], target_ids: list[str] | None = None,
                requested_id: str | None = None) -> dict | None:
    """Tek hedef sec; istenen kimlik varsa gevsek eslesmeye izin verme."""
    candidates = find_targets(match, target_ids)
    if requested_id:
        requested = requested_id.casefold()
        return next(
            (item for item in candidates
             if str(item.get("id", "")).casefold() == requested),
            None,
        )
    return candidates[0] if candidates else None


def target_matches_boost(target_mf: dict, boost: dict) -> bool:
    """Kurulu hedef, boost'un kimlik/ipuclariyla ESLESIYOR mu?

    Kurulumdaki find_targets ile AYNI alanlara (id/source_id/paket) ayni
    olcutle bakar: target_ids birebir VEYA match alt-dize. Boylece dogru
    kurulmus bir uzanti, hedef kimligi target_ids'te birebir gecmese de
    (or. source_id/paket uzerinden ya da kullaniciya ozel katalog kimligiyle)
    uyumlu sayilir — denetim kurulumla tutarli kalir."""
    fields = [
        str(target_mf.get("id", "")).casefold(),
        str(target_mf.get("source_id", "")).casefold(),
        str(dict(target_mf.get("install") or {}).get("package", "")).casefold(),
    ]
    for wanted in boost.get("target_ids") or []:
        if str(wanted).casefold() in fields:
            return True
    needles = [str(item).casefold() for item in boost.get("match") or []
               if str(item)]
    return _match_quality(fields, needles) >= 2


def extension_root(target_mf: dict, extension_id: str) -> Path:
    root = Path(target_mf.get("_root") or
                (resolve_mcps_root() / str(target_mf["id"])))
    return root / "extensions" / extension_id


def installed_extensions(target_mf: dict | None = None) -> list[dict]:
    """Kurulu uzantilari MCP envanterinden ayri olarak listele.

    Bozuk ya da eksik ``extension.json`` daha once sessizce atlandigi icin
    ``check`` komutu tam da tani gerektiren durumda "Power-Boost yok" diyordu.
    Her uzanti klasorunu envantere kat ve descriptor sorunlarini tani alaninda
    tasi; boylece kullanici hem bozuk kurulumu gorebilir hem kaldirabilir.
    """
    targets = [target_mf] if target_mf else installed_mcps()
    out: list[dict] = []
    for target in targets:
        if target is None or target.get("source") == "boost":
            continue
        root = Path(target.get("_root") or
                    (resolve_mcps_root() / str(target["id"])))
        extensions_dir = root / "extensions"
        try:
            extension_roots = sorted(
                child for child in extensions_dir.iterdir()
                if child.is_dir()
            )
        except OSError:
            continue
        for extension_dir in extension_roots:
            manifest_path = extension_dir / "extension.json"
            descriptor_errors: list[str] = []
            data: dict[str, Any] = {}
            if not manifest_path.is_file():
                descriptor_errors.append("extension.json eksik")
            else:
                try:
                    parsed = json.loads(
                        manifest_path.read_text(encoding="utf-8-sig")
                    )
                except (OSError, json.JSONDecodeError) as exc:
                    descriptor_errors.append(
                        "extension.json okunamadi: " + str(exc)
                    )
                else:
                    if isinstance(parsed, dict):
                        data = parsed
                    else:
                        descriptor_errors.append(
                            "extension.json bir JSON nesnesi olmali"
                        )
            if not data.get("id"):
                descriptor_errors.append("Extension descriptor kimligi eksik")
                data["id"] = extension_dir.name
            data.setdefault("name", extension_dir.name)
            data.setdefault("target_id", str(target["id"]))
            data["_root"] = str(extension_dir)
            data["_target_name"] = target.get("name", target["id"])
            data["_owner_target_id"] = str(target["id"])
            if descriptor_errors:
                data["_descriptor_errors"] = descriptor_errors
            out.append(data)
    return out


def boost_by_id(boost_id: str) -> dict:
    for boost in BOOSTS:
        if boost["id"] == boost_id:
            return boost
    raise RuntimeError(f"Bilinmeyen Power-Boost: {boost_id}")


# ==========================================================================
# BOOST SUNUCULARI — her biri bagimsiz stdio MCP; hedef MCP'nin EKSIGINI
# tamamlayan araclar sunar. (newline-delimited JSON-RPC; MCP-CORE runtime'i
# bu cerceveleme ile konusur.)
# ==========================================================================

_RPC_BOILERPLATE = r'''
# Windows'ta pipe stdout VARSAYILAN cp1252'dir; ensure_ascii=False ile yazilan
# Turkce (s/g/I/i) veya emoji/ozel karakter UnicodeEncodeError'la sureci
# COKERTIR (arac yuklenir ama icerik donunce hata verir). UTF-8'e sabitle.
try:
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdin.reconfigure(encoding="utf-8")
except Exception:
    pass


def _reply(mid, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid,
                                 "result": result}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _err(mid, code, message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid,
                                 "error": {"code": code, "message": message}},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _text(data):
    return {"content": [{"type": "text",
            "text": data if isinstance(data, str)
            else json.dumps(data, ensure_ascii=False, indent=2,
                            default=str)}]}


def _iget(args, key, default):
    """a.get(key, default) -> GUVENLI int (offset/limit/count saglamlastirma).

    AI istemcisi sayiyi string ('10'), ondalik string ('10.5'), float (10.5),
    bos ('') ya da gecersiz ('abc'/None) yollayabilir; ham int(a.get(...))
    bunlarda tum tool cagrisini cokertir. Once int, sonra float-taban dene;
    cozulemezse default. Araliga sikistirma (max/min) cagiran tarafta korunur."""
    val = args.get(key, default)
    try:
        return int(val)
    except (TypeError, ValueError):
        try:
            return int(float(val))
        except (TypeError, ValueError):
            return int(default)


def _prepare_tools():
    prefix = str(globals().get("TOOL_PREFIX", ""))
    read_only = set(globals().get("READ_ONLY_TOOLS", set()))
    destructive = set(globals().get("DESTRUCTIVE_TOOLS", set()))
    open_world = set(globals().get("OPEN_WORLD_TOOLS", set()))
    renamed = {}
    for tool in TOOLS:
        original = str(tool.get("name", ""))
        final = (prefix + original
                 if prefix and not original.startswith(prefix) else original)
        tool["name"] = final
        annotations = tool.setdefault("annotations", {})
        annotations.setdefault("readOnlyHint", original in read_only)
        annotations.setdefault("destructiveHint", original in destructive)
        annotations.setdefault("idempotentHint", original in read_only)
        annotations.setdefault("openWorldHint", original in open_world)
        if original in HANDLERS:
            renamed[final] = HANDLERS[original]
    if prefix:
        HANDLERS.clear()
        HANDLERS.update(renamed)


def _validate_tools():
    seen = set()
    for tool in TOOLS:
        if not isinstance(tool, dict):
            raise RuntimeError("Tool tanimi nesne olmali.")
        name = tool.get("name")
        schema = tool.get("inputSchema")
        if not isinstance(name, str) or not name:
            raise RuntimeError("Tool adi bos olamaz.")
        if name in seen:
            raise RuntimeError("Yinelenen tool adi: " + name)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise RuntimeError("Gecersiz inputSchema: " + name)
        if name not in HANDLERS:
            raise RuntimeError("Tool handler eksik: " + name)
        seen.add(name)
    extra = sorted(set(HANDLERS) - seen)
    if extra:
        raise RuntimeError("Tanimsiz handler: " + ", ".join(extra))


def main():
    _prepare_tools()
    _validate_tools()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method, mid = msg.get("method"), msg.get("id")
        if method == "initialize":
            _reply(mid, {"protocolVersion": "2025-06-18",
                         "capabilities": {"tools": {"listChanged": False}},
                         "serverInfo": {
                             "name": SERVER_NAME,
                             "version": globals().get("SERVER_VERSION", "2.0.0")
                         }})
        elif method == "tools/list":
            _reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params")
            if not isinstance(params, dict) or not isinstance(
                    params.get("name"), str):
                _err(mid, -32602, "Gecersiz tools/call parametreleri.")
                continue
            name = params["name"]
            args = params.get("arguments", {}) or {}
            if not isinstance(args, dict):
                _err(mid, -32602, "arguments bir nesne olmali.")
                continue
            fn = HANDLERS.get(name)
            if fn is None:
                _err(mid, -32601, "Bilinmeyen arac: " + str(name))
                continue
            try:
                _reply(mid, _text(fn(args)))
            except Exception as exc:
                _reply(mid, {"isError": True,
                             "content": [{"type": "text",
                                          "text": "Hata: " + str(exc)}]})
        elif method == "ping":
            _reply(mid, {})
        elif mid is not None:
            _err(mid, -32601, "Bilinmeyen metod: " + str(method))


if __name__ == "__main__":
    main()
'''

# --- Filesystem Power (saf stdlib) ----------------------------------------
FILESYSTEM_SERVER = r'''"""Filesystem Power — kurulu Filesystem MCP'sini guclendiren ek araclar.

Temel Filesystem MCP'sinde olmayan agir islemler: ozyinelemeli icerik
arama (grep), kopya dosya bulma, dizin agaci, en buyuk ogeler, toplu
yeniden adlandirma. Tamami Python stdlib.
"""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile

SERVER_NAME = "filesystem-power"
TOOL_PREFIX = "fs_"
READ_ONLY_TOOLS = {
    "search_in_files", "find_duplicates", "directory_tree", "largest_items",
    "read_lines", "file_info",
}
DESTRUCTIVE_TOOLS = {
    "bulk_rename", "replace_in_file", "make_archive", "extract_archive",
}
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv",
              ".idea", ".vscode"}
_MAX_FILE = 5 * 1024 * 1024  # 5 MB ustu dosyalarda icerik aramasi atlanir


def _allowed_roots():
    manifest_path = os.environ.get("MCP_POWER_TARGET_MANIFEST", "")
    try:
        with open(manifest_path, "r", encoding="utf-8-sig") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        return []
    roots = []
    for value in (manifest.get("install") or {}).get("args") or []:
        text = str(value).strip()
        if not text or text.startswith("-"):
            continue
        path = os.path.realpath(os.path.abspath(os.path.expanduser(text)))
        if os.path.isdir(path):
            roots.append(os.path.normcase(path))
    return sorted(set(roots))


_ALLOWED_ROOTS = _allowed_roots()


def _authorized(path):
    full = os.path.realpath(os.path.abspath(os.path.expanduser(str(path))))
    normalized = os.path.normcase(full)
    for root in _ALLOWED_ROOTS:
        try:
            if os.path.commonpath([root, normalized]) == root:
                return full
        except ValueError:
            continue
    raise PermissionError(
        "Yol hedef Filesystem MCP'nin izinli kokleri disinda: " + full
    )


def _globs(a, key):
    """glob/globs alanlarini tek listeye indir (tekil ad geriye uyumlu)."""
    raw = a.get(key)
    if raw is None:
        raw = a.get(key[:-1]) if key.endswith("s") else None
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    return [str(item) for item in raw if str(item).strip()]


def _name_matches(path, includes, excludes):
    """Dosya adi VEYA tam yol uzerinde include/exclude glob degerlendirmesi.

    Desende yol ayraci varsa yola, yoksa dosya adina bakilir; boylece hem
    '*.py' hem 'src/**/test_*.py' beklendigi gibi calisir."""
    name = os.path.basename(path)
    normalized = path.replace(os.sep, "/")

    def hit(pattern):
        pattern = pattern.replace("\\", "/")
        if "/" not in pattern:
            return fnmatch.fnmatch(name, pattern)
        # Yol iceren desen KOKE GORE de denenir: kullanici 'modules/*.py'
        # yazdiginda mutlak yolun tamamini yazmak zorunda kalmasin.
        return (fnmatch.fnmatch(normalized, pattern)
                or fnmatch.fnmatch(normalized, "*/" + pattern.lstrip("/")))

    if includes and not any(hit(p) for p in includes):
        return False
    return not any(hit(p) for p in excludes)


def _skip_dirs(a):
    extra = {str(item) for item in (a.get("exclude_dirs") or [])}
    if a.get("include_default_skips", True):
        return _SKIP_DIRS | extra
    return extra


def _pattern(a, key="pattern", multiline=False):
    """Regex ya da duz metin (literal) + tam kelime destekli derleyici."""
    raw = str(a[key])
    flags = re.MULTILINE if multiline else 0
    if a.get("ignore_case", True):
        flags |= re.IGNORECASE
    if a.get("literal"):
        raw = re.escape(raw)
    if a.get("whole_word"):
        raw = r"\b(?:" + raw + r")\b"
    return re.compile(raw, flags)


def _walk(root, want_files=True, skip=None, include_hidden=True):
    root = _authorized(root)
    skip = _SKIP_DIRS if skip is None else skip
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs
                   if d not in skip and (include_hidden or not d.startswith("."))]
        if want_files:
            for f in files:
                if include_hidden or not f.startswith("."):
                    yield os.path.join(base, f)
        else:
            yield base


def search_in_files(a):
    root = a["root"]
    pat = _pattern(a)
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    limit = max(1, min(5000, _iget(a, "max_results", 200)))
    offset = max(0, _iget(a, "offset", 0))
    per_file = max(1, min(5000, _iget(a, "max_matches_per_file", 5000)))
    context = max(0, min(20, _iget(a, "context_lines", 0)))
    max_bytes = max(1, _iget(a, "max_file_bytes", _MAX_FILE))
    hits = []
    seen = 0
    files_scanned = 0
    files_matched = 0
    truncated = False
    for path in _walk(root, skip=_skip_dirs(a),
                      include_hidden=bool(a.get("include_hidden", True))):
        if not _name_matches(path, includes, excludes):
            continue
        try:
            if os.path.getsize(path) > max_bytes:
                continue
            files_scanned += 1
            in_file = 0
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                lines = fh.readlines() if context else fh
                for n, line in enumerate(lines, 1):
                    if not pat.search(line):
                        continue
                    in_file += 1
                    if in_file > per_file:
                        break
                    seen += 1
                    if seen <= offset:
                        continue
                    hit = {"file": path, "line": n,
                           "text": line.strip()[:300]}
                    if context:
                        lo = max(0, n - 1 - context)
                        hi = min(len(lines), n + context)
                        hit["context"] = [
                            {"line": idx + 1,
                             "text": lines[idx].rstrip("\n")[:300]}
                            for idx in range(lo, hi)
                        ]
                    hits.append(hit)
                    if len(hits) >= limit:
                        truncated = True
                        break
            if in_file:
                files_matched += 1
        except OSError:
            continue
        if truncated:
            break
    # tutarli sayfalama cikti sekli (kardes araclarla ayni):
    # matches/count/offset/truncated her dalda.
    return {"matches": hits, "count": len(hits), "offset": offset,
            "truncated": truncated, "files_scanned": files_scanned,
            "files_matched": files_matched}


def find_duplicates(a):
    root = a["root"]
    limit = max(1, min(5000, _iget(a, "max_results", 500)))
    offset = max(0, _iget(a, "offset", 0))
    min_size = max(0, _iget(a, "min_size_bytes", 1))
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    by_size = {}
    for path in _walk(root, skip=_skip_dirs(a),
                      include_hidden=bool(a.get("include_hidden", True))):
        if not _name_matches(path, includes, excludes):
            continue
        try:
            size = os.path.getsize(path)
            if size < min_size:
                continue
            by_size.setdefault(size, []).append(path)
        except OSError:
            continue
    groups = []
    for size, paths_ in by_size.items():
        if size == 0 or len(paths_) < 2:
            continue
        by_hash = {}
        for p in paths_:
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                by_hash.setdefault(h.hexdigest(), []).append(p)
            except OSError:
                continue
        for digest, same in by_hash.items():
            if len(same) > 1:
                groups.append({"size_bytes": size, "files": same,
                               "copies": len(same),
                               "wasted_bytes": size * (len(same) - 1)})
    groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
    window = groups[offset:offset + limit]
    return {"duplicate_groups": window, "count": len(window),
            "offset": offset, "total": len(groups),
            "total_wasted_bytes": sum(g["wasted_bytes"] for g in groups),
            "truncated": offset + limit < len(groups)}


def _human_size(size):
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return (str(int(value)) if unit == "B"
                    else str(round(value, 1))) + " " + unit
        value /= 1024


def directory_tree(a):
    root = _authorized(a["root"])
    max_depth = max(0, _iget(a, "max_depth", 3))
    max_lines = max(1, min(50000, _iget(a, "max_lines", 2000)))
    per_dir = max(1, min(5000, _iget(a, "max_files_per_dir", 200)))
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    dirs_only = bool(a.get("dirs_only"))
    show_sizes = bool(a.get("show_sizes"))
    include_hidden = bool(a.get("include_hidden", True))
    skip = _skip_dirs(a)
    lines = []
    base_depth = root.rstrip(os.sep).count(os.sep)
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs
                   if d not in skip and (include_hidden or not d.startswith("."))]
        depth = base.count(os.sep) - base_depth
        if depth > max_depth:
            dirs[:] = []
            continue
        indent = "  " * depth
        lines.append(indent + os.path.basename(base) + os.sep)
        if dirs_only or depth >= max_depth:
            continue
        shown = 0
        for f in sorted(files):
            if not include_hidden and f.startswith("."):
                continue
            if not _name_matches(os.path.join(base, f), includes, excludes):
                continue
            shown += 1
            if shown > per_dir:
                lines.append(indent + "  ... (" + str(len(files) - per_dir)
                             + " dosya daha)")
                break
            entry = indent + "  " + f
            if show_sizes:
                try:
                    entry += ("  [" + _human_size(
                        os.path.getsize(os.path.join(base, f))) + "]")
                except OSError:
                    pass
            lines.append(entry)
    out = "\n".join(lines[:max_lines])
    if len(lines) > max_lines:
        out += ("\n... (kesildi: toplam " + str(len(lines))
                + " satir; max_lines artirin)")
    return out


def largest_items(a):
    root = a["root"]
    top = max(1, min(1000, _iget(a, "top", 20)))
    offset = max(0, _iget(a, "offset", 0))
    min_size = max(0, _iget(a, "min_size_bytes", 0))
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    items = []
    by_extension = {}
    for path in _walk(root, skip=_skip_dirs(a),
                      include_hidden=bool(a.get("include_hidden", True))):
        if not _name_matches(path, includes, excludes):
            continue
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size < min_size:
            continue
        items.append((size, path))
        ext = os.path.splitext(path)[1].lower() or "(uzantisiz)"
        bucket = by_extension.setdefault(ext, {"files": 0, "size_bytes": 0})
        bucket["files"] += 1
        bucket["size_bytes"] += size
    items.sort(reverse=True)
    window = items[offset:offset + top]
    summary = sorted(
        ({"extension": ext, **stats} for ext, stats in by_extension.items()),
        key=lambda item: item["size_bytes"], reverse=True)[:20]
    return {"largest": [{"size_bytes": s, "human_size": _human_size(s),
                         "file": p} for s, p in window],
            "count": len(window), "offset": offset, "total": len(items),
            "total_size_bytes": sum(size for size, _ in items),
            "by_extension": summary,
            "truncated": offset + top < len(items)}


def bulk_rename(a):
    root = _authorized(a["root"])
    find = _pattern(a, "find")
    repl = a["replace"]
    dry = bool(a.get("dry_run", True))
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    recursive = bool(a.get("recursive"))
    files_only = bool(a.get("files_only"))
    if recursive:
        candidates = sorted(
            _walk(root, skip=_skip_dirs(a),
                  include_hidden=bool(a.get("include_hidden", True))))
    else:
        candidates = [os.path.join(root, name)
                      for name in sorted(os.listdir(root))]
    planned = []
    for src in candidates:
        name = os.path.basename(src)
        if files_only and not os.path.isfile(src):
            continue
        if not _name_matches(src, includes, excludes):
            continue
        new = find.sub(repl, name)
        if new != name:
            if os.sep in new or (os.altsep and os.altsep in new):
                raise ValueError("Yeni ad yol ayraci iceremez: " + new)
            dst = os.path.join(os.path.dirname(src), new)
            planned.append((name, new, src, dst))
    destinations = [os.path.normcase(item[3]) for item in planned]
    if len(destinations) != len(set(destinations)):
        raise RuntimeError("Birden cok oge ayni hedef ada donusuyor.")
    sources = {os.path.normcase(item[2]) for item in planned}
    for _old, new, _src, dst in planned:
        if os.path.exists(dst) and os.path.normcase(dst) not in sources:
            raise RuntimeError("Hedef zaten var: " + new)
    changes = [{"from": old, "to": new, "dir": os.path.dirname(src)}
               for old, new, src, _dst in planned]
    if dry or not planned:
        return {"dry_run": dry, "changes": changes, "count": len(changes)}

    temp_root = tempfile.mkdtemp(prefix="mcp-fs-rename-")
    staged = []
    try:
        for index, (_old, _new, src, dst) in enumerate(planned):
            temporary = os.path.join(temp_root, str(index))
            shutil.move(src, temporary)
            staged.append((src, dst, temporary))
        for _src, dst, temporary in staged:
            shutil.move(temporary, dst)
    except Exception:
        for src, dst, temporary in reversed(staged):
            try:
                if os.path.exists(temporary):
                    shutil.move(temporary, src)
                elif os.path.exists(dst) and not os.path.exists(src):
                    shutil.move(dst, src)
            except OSError:
                pass
        raise
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
    return {"dry_run": False, "changes": changes, "count": len(changes)}


def read_lines(a):
    path = _authorized(a["path"])
    encoding = str(a.get("encoding") or "utf-8")
    tail = _iget(a, "tail", 0)
    grep = _pattern(a, "match") if a.get("match") else None

    # tail: dosyanin SONUNDAN N satir (log incelemenin en sik ihtiyaci;
    # eskiden once toplam satiri saymak icin dosyayi iki kez okumak
    # gerekiyordu).
    if tail > 0:
        tail = min(tail, 10000)
        window = []
        total = 0
        with open(path, "r", encoding=encoding, errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                total = n
                window.append((n, line.rstrip("\n")))
                if len(window) > tail:
                    window.pop(0)
        if grep is not None:
            window = [item for item in window if grep.search(item[1])]
        return {"path": path, "tail": tail, "total_lines": total,
                "from": window[0][0] if window else 0,
                "to": window[-1][0] if window else 0,
                "count": len(window),
                "lines": [{"line": n, "text": t} for n, t in window],
                "truncated": total > len(window)}

    start = max(1, _iget(a, "start", 1))
    end = _iget(a, "end", start + 199)
    if end < start:
        end = start
    end = min(end, start + 9999)   # tek cagrida en fazla 10000 satir oku
    out = []
    more = False
    with open(path, "r", encoding=encoding, errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            if n < start:
                continue
            if n > end:
                more = True
                break
            text = line.rstrip("\n")
            if grep is not None and not grep.search(text):
                continue
            out.append({"line": n, "text": text})
    return {"path": path, "from": start, "to": end, "count": len(out),
            "lines": out, "truncated": more}


def replace_in_file(a):
    path = _authorized(a["path"])
    pat = _pattern(a, "find", multiline=True)
    repl = a["replace"]
    dry = a.get("dry_run", True)
    max_count = max(0, _iget(a, "count", 0))   # 0 = sinirsiz
    text = open(path, "r", encoding="utf-8", errors="replace").read()
    # Onizleme: hangi satirlarin nasil degisecegini dry_run'da da goster;
    # koru-yoksa-yaz kararini AI korlemesine vermek zorunda kalmasin.
    preview = []
    # Onizleme count ile SINIRLI: uygulanmayacak eslesmeyi gostermek yanlis
    # guven verir.
    matches = list(pat.finditer(text))
    if max_count:
        matches = matches[:max_count]
    for match in matches[:20]:
        line_no = text.count("\n", 0, match.start()) + 1
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line_end = len(text) if line_end == -1 else line_end
        before = text[line_start:line_end]
        preview.append({
            "line": line_no,
            "before": before[:300],
            "after": (before[:match.start() - line_start]
                      + match.expand(repl)
                      + before[match.end() - line_start:])[:300],
        })
    new, n = pat.subn(repl, text, count=max_count)
    if not dry and n:
        backup = None
        if a.get("backup", True):
            backup = path + ".bak"
            suffix = 1
            while os.path.exists(backup):
                backup = path + ".bak." + str(suffix)
                suffix += 1
            shutil.copy2(path, backup)
        fd, temporary = tempfile.mkstemp(prefix="mcp-fs-replace-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(new)
            shutil.copyfile(temporary, path)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    else:
        backup = None
    return {"path": path, "replacements": n, "dry_run": bool(dry),
            "backup": backup, "preview": preview}


def make_archive(a):
    import zipfile
    src = _authorized(a["source"])
    dest = _authorized(a["dest"])
    if not dest.endswith(".zip"):
        dest += ".zip"
    if os.path.isdir(src):
        try:
            inside_source = os.path.commonpath([src, dest]) == src
        except ValueError:
            inside_source = False
        if inside_source:
            raise ValueError(
                "Arsiv hedefi kaynak klasorun icinde olamaz")
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    includes = _globs(a, "globs")
    excludes = _globs(a, "exclude_globs")
    level = max(0, min(9, _iget(a, "compression_level", 6)))
    store_only = bool(a.get("store_only"))
    count = 0
    raw_bytes = 0
    fd, temporary = tempfile.mkstemp(prefix="mcp-fs-archive-", suffix=".zip")
    os.close(fd)
    try:
        method = zipfile.ZIP_STORED if store_only else zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(temporary, "w", method,
                             compresslevel=None if store_only else level) as zf:
            if os.path.isdir(src):
                for path in _walk(src, skip=_skip_dirs(a),
                                  include_hidden=bool(
                                      a.get("include_hidden", True))):
                    if not _name_matches(path, includes, excludes):
                        continue
                    zf.write(path, os.path.relpath(path, src))
                    count += 1
                    try:
                        raw_bytes += os.path.getsize(path)
                    except OSError:
                        pass
            else:
                zf.write(src, os.path.basename(src))
                count = 1
                raw_bytes = os.path.getsize(src)
        shutil.copyfile(temporary, dest)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    archive_bytes = os.path.getsize(dest)
    return {"archive": dest, "files": count, "source_bytes": raw_bytes,
            "archive_bytes": archive_bytes,
            "human_archive_size": _human_size(archive_bytes),
            "compression_ratio": (round(archive_bytes / raw_bytes, 3)
                                  if raw_bytes else None)}


def extract_archive(a):
    import zipfile
    src = _authorized(a["archive"])
    dest = _authorized(a.get("dest") or os.path.dirname(src))
    os.makedirs(dest, exist_ok=True)
    total = 0
    max_total = 1024 * 1024 * 1024
    max_files = 10000
    includes = _globs(a, "members")
    excludes = _globs(a, "exclude_globs")
    overwrite = bool(a.get("overwrite", True))
    with zipfile.ZipFile(src) as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if includes or excludes:
            infos = [info for info in infos
                     if _name_matches(info.filename.replace("\\", "/"),
                                      includes, excludes)]
        # list_only: arsivi ACMADAN icerigini gor (yanlis hedefe acmayi
        # onlemek icin en ucuz onizleme).
        if a.get("list_only"):
            return {"archive": src, "files": len(infos), "extracted": False,
                    "entries": [
                        {"name": info.filename, "size_bytes": info.file_size,
                         "compressed_bytes": info.compress_size}
                        for info in infos[:1000]],
                    "truncated": len(infos) > 1000}
        if len(infos) > max_files:
            raise ValueError("Arsivde cok fazla dosya var")
        planned = []
        for info in infos:
            raw = info.filename.replace("\\", "/")
            parts = raw.split("/")
            if (not raw or raw.startswith("/")
                    or any(part in ("", ".", "..") for part in parts)
                    or ":" in parts[0]):
                raise ValueError("Gecersiz arsiv yolu: " + info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if (mode & 0o170000) == 0o120000:
                raise ValueError(
                    "Arsiv sembolik bag iceriyor: " + info.filename)
            total += info.file_size
            if total > max_total:
                raise ValueError("Arsiv acilmis halde cok buyuk")
            target = os.path.abspath(os.path.join(dest, *parts))
            try:
                inside = os.path.commonpath([dest, target]) == dest
            except ValueError:
                inside = False
            if not inside:
                raise ValueError(
                    "Arsiv yolu hedef disina cikiyor: " + info.filename)
            planned.append((info, target))
        skipped = []
        for info, target in planned:
            if not overwrite and os.path.exists(target):
                skipped.append(info.filename)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix="mcp-fs-extract-", suffix=".tmp"
            )
            os.close(fd)
            try:
                with zf.open(info) as source, open(temporary, "wb") as output:
                    while True:
                        chunk = source.read(65536)
                        if not chunk:
                            break
                        output.write(chunk)
                shutil.copyfile(temporary, target)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
    return {"extracted_to": dest, "files": len(planned) - len(skipped),
            "extracted": True, "skipped_existing": skipped}


def file_info(a):
    import mimetypes
    path = _authorized(a["path"])
    st = os.stat(path)
    algorithm = str(a.get("hash", "sha256")).lower()
    # Buyuk dosyalarda ozet varsayilan olarak atlanir; max_hash_bytes ile
    # bilincli olarak yukseltilebilir (eskiden 5 MB sabit sinirdi).
    hash_limit = max(0, _iget(a, "max_hash_bytes", _MAX_FILE))
    digest = None
    is_dir = os.path.isdir(path)
    if (algorithm not in ("none", "off") and not is_dir
            and st.st_size <= hash_limit):
        try:
            h = hashlib.new(algorithm)
        except ValueError:
            raise ValueError("Bilinmeyen ozet algoritmasi: " + algorithm)
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        digest = h.hexdigest()
    info = {"path": path, "name": os.path.basename(path),
            "size_bytes": st.st_size, "human_size": _human_size(st.st_size),
            "modified": st.st_mtime, "created": st.st_ctime,
            "accessed": st.st_atime, "is_dir": is_dir,
            "is_file": os.path.isfile(path),
            "is_symlink": os.path.islink(path),
            "extension": os.path.splitext(path)[1].lower(),
            "mime_type": mimetypes.guess_type(path)[0],
            "hash_algorithm": None if digest is None else algorithm,
            "sha256": digest if algorithm == "sha256" else None,
            "hash": digest}
    if is_dir:
        # Klasorde ozet yerine ICERIK ozeti daha kullanisli.
        files = 0
        dirs = 0
        total = 0
        for base, subdirs, names in os.walk(path):
            subdirs[:] = [d for d in subdirs if d not in _SKIP_DIRS]
            dirs += len(subdirs)
            for name in names:
                files += 1
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    continue
        info.update({"file_count": files, "dir_count": dirs,
                     "total_size_bytes": total,
                     "human_total_size": _human_size(total)})
    return info


TOOLS = [
    {"name": "search_in_files",
     "description": "Bir dizin agacinda dosya iceriklerinde regex arar "
                    "(grep). Buyuk/ikili dosyalar atlanir. Sonuc "
                    "matches/count/offset/truncated dondurur; truncated=true "
                    "ise daha fazla eslesme vardir, offset'i max_results kadar "
                    "artirip sonraki sayfayi alin.",
     "inputSchema": {"type": "object", "properties": {
         "root": {"type": "string", "description": "Aranacak kok dizin."},
         "pattern": {"type": "string", "description": "Regex desen "
                                                      "(literal=true ise duz metin)."},
         "glob": {"type": "string", "description": "Dosya filtresi, or. *.py"},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Birden cok dosya filtresi; desende '/' "
                                  "varsa tam yola bakilir (or. src/**/*.py)."},
         "exclude_globs": {"type": "array", "items": {"type": "string"},
                           "description": "Haric tutulacak dosya desenleri."},
         "exclude_dirs": {"type": "array", "items": {"type": "string"},
                          "description": "Ek atlanacak klasor adlari."},
         "include_default_skips": {
             "type": "boolean",
             "description": ".git/node_modules/venv gibi varsayilan klasorleri "
                            "atla (vars. true; false ile onlari da tara)."},
         "include_hidden": {"type": "boolean",
                            "description": "Nokta ile baslayan dosya/klasorleri "
                                           "dahil et (vars. true)."},
         "literal": {"type": "boolean",
                     "description": "Deseni regex degil DUZ METIN olarak ara."},
         "whole_word": {"type": "boolean",
                        "description": "Yalniz tam kelime eslesmeleri."},
         "ignore_case": {"type": "boolean",
                         "description": "Buyuk/kucuk harf duyarsiz (vars. true)."},
         "context_lines": {"type": "integer",
                           "description": "Her eslesmenin ust/altindan kac satir "
                                          "baglam donsun (0-20, vars. 0)."},
         "max_matches_per_file": {
             "type": "integer",
             "description": "Tek dosyadan alinacak azami eslesme; tek bir "
                            "dosyanin sayfayi doldurmasini onler."},
         "max_file_bytes": {"type": "integer",
                            "description": "Bu boyuttan buyuk dosyalar atlanir "
                                           "(vars. 5 MB)."},
         "max_results": {"type": "integer",
                         "description": "Bu sayfada donecek azami eslesme "
                                        "(1-5000, vars. 200)."},
         "offset": {"type": "integer",
                    "description": "Ilk N eslesmeyi atla; sonraki sayfa icin "
                                   "offset += max_results (vars. 0)."}},
      "required": ["root", "pattern"]}},
    {"name": "find_duplicates",
     "description": "Dizin agacinda icerikce ayni (kopya) dosyalari bulur "
                    "(boyut + SHA-256). Bosa giden alana (wasted_bytes) gore "
                    "siralanir; total_wasted_bytes toplam kazanci verir. Sonuc "
                    "duplicate_groups/count/offset/total/truncated dondurur; "
                    "truncated=true ise offset'i max_results kadar artirin.",
     "inputSchema": {"type": "object", "properties": {
         "root": {"type": "string", "description": "Taranacak kok dizin."},
         "min_size_bytes": {"type": "integer",
                            "description": "Bu boyutun altindaki dosyalari "
                                           "yok say (vars. 1)."},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu desenlere uyan dosyalar."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "exclude_dirs": {"type": "array", "items": {"type": "string"}},
         "include_hidden": {"type": "boolean"},
         "max_results": {"type": "integer",
                         "description": "Bu sayfada donecek azami kopya grubu "
                                        "(1-5000, vars. 500)."},
         "offset": {"type": "integer",
                    "description": "Ilk N grubu atla; sonraki sayfa icin "
                                   "offset += max_results (vars. 0)."}},
      "required": ["root"]}},
    {"name": "directory_tree",
     "description": "Dizin agacini metin olarak cikarir. Cikti max_lines "
                    "sinirina ulasirsa sonuna kesilme notu (toplam satir) "
                    "eklenir; gerekirse max_lines artirin.",
     "inputSchema": {"type": "object", "properties": {
         "root": {"type": "string", "description": "Kok dizin."},
         "max_depth": {"type": "integer",
                       "description": "Inilecek azami derinlik (vars. 3)."},
         "max_lines": {"type": "integer",
                       "description": "Donen toplam satir siniri (1-50000, "
                                      "vars. 2000)."},
         "max_files_per_dir": {"type": "integer",
                               "description": "Klasor basina listelenecek azami "
                                              "dosya (vars. 200)."},
         "dirs_only": {"type": "boolean",
                       "description": "Yalniz klasor iskeleti."},
         "show_sizes": {"type": "boolean",
                        "description": "Dosya adlarinin yanina boyut yaz."},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu desenlere uyan dosyalari goster."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "exclude_dirs": {"type": "array", "items": {"type": "string"}},
         "include_hidden": {"type": "boolean"}},
      "required": ["root"]}},
    {"name": "largest_items",
     "description": "Bir dizin altindaki en buyuk dosyalari listeler "
                    "(buyukten kucuge). Sonuc largest/count/offset/total/"
                    "truncated dondurur; truncated=true ise offset'i top "
                    "kadar artirip sonraki sayfayi alin.",
     "inputSchema": {"type": "object", "properties": {
         "root": {"type": "string", "description": "Taranacak kok dizin."},
         "top": {"type": "integer",
                 "description": "Bu sayfada donecek dosya sayisi (1-1000, "
                                "vars. 20)."},
         "min_size_bytes": {"type": "integer",
                            "description": "Bu boyutun altindakileri sayma."},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu desenlere uyan dosyalar."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "exclude_dirs": {"type": "array", "items": {"type": "string"}},
         "include_hidden": {"type": "boolean"},
         "offset": {"type": "integer",
                    "description": "Ilk N dosyayi atla; sonraki sayfa icin "
                                   "offset += top (vars. 0)."}},
      "required": ["root"]}},
    {"name": "bulk_rename",
     "description": "Dosya adlarini regex/duz metin ile toplu yeniden "
                    "adlandirir (varsayilan: kuru calistirma/onizleme). "
                    "recursive=true ile alt klasorleri de kapsar; tum "
                    "degisiklik once dogrulanir, cakisma varsa hicbiri "
                    "uygulanmaz.",
     "inputSchema": {"type": "object", "properties": {
         "root": {"type": "string"},
         "find": {"type": "string"},
         "replace": {"type": "string"},
         "dry_run": {"type": "boolean",
                     "description": "Vars. true — once onizle."},
         "recursive": {"type": "boolean",
                       "description": "Alt klasorleri de tara (vars. false)."},
         "files_only": {"type": "boolean",
                        "description": "Klasorleri adlandirma."},
         "literal": {"type": "boolean",
                     "description": "find'i duz metin olarak yorumla."},
         "ignore_case": {"type": "boolean"},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu desenlere uyan adlar."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "exclude_dirs": {"type": "array", "items": {"type": "string"}},
         "include_hidden": {"type": "boolean"}},
      "required": ["root", "find", "replace"]}},
    {"name": "read_lines",
     "description": "Buyuk bir dosyadan satir araligi okur; tail ile SONDAN "
                    "N satir (log incelemesi), match ile yalniz desene uyan "
                    "satirlar donebilir.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "start": {"type": "integer"},
         "end": {"type": "integer"},
         "tail": {"type": "integer",
                  "description": "Dosyanin SONUNDAN N satir (start/end yerine)."},
         "match": {"type": "string",
                   "description": "Yalniz bu desene uyan satirlari dondur."},
         "literal": {"type": "boolean"},
         "ignore_case": {"type": "boolean"},
         "encoding": {"type": "string",
                      "description": "Dosya kodlamasi (vars. utf-8)."}},
      "required": ["path"]}},
    {"name": "replace_in_file",
     "description": "Bir dosyada bul-degistir (vars. onizleme). Sonuc, "
                    "dry_run'da bile ilk 20 degisikligin once/sonra "
                    "onizlemesini (preview) dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "find": {"type": "string"},
         "replace": {"type": "string"}, "dry_run": {"type": "boolean"},
         "backup": {"type": "boolean"},
         "count": {"type": "integer",
                   "description": "Azami degisiklik sayisi (0 = sinirsiz)."},
         "literal": {"type": "boolean",
                     "description": "find'i duz metin olarak yorumla."},
         "whole_word": {"type": "boolean"},
         "ignore_case": {"type": "boolean"}},
      "required": ["path", "find", "replace"]}},
    {"name": "make_archive",
     "description": "Bir klasoru veya dosyayi .zip arsivine sikistirir; "
                    "glob filtreleri ve sikistirma seviyesi verilebilir, "
                    "sonuc sikistirma oranini dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "source": {"type": "string"}, "dest": {"type": "string"},
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu desenlere uyan dosyalari ekle."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "exclude_dirs": {"type": "array", "items": {"type": "string"}},
         "include_hidden": {"type": "boolean"},
         "compression_level": {"type": "integer",
                               "description": "0-9 (vars. 6)."},
         "store_only": {"type": "boolean",
                        "description": "Sikistirmadan sadece paketle."}},
      "required": ["source", "dest"]}},
    {"name": "extract_archive",
     "description": "Bir .zip arsivini bir klasore cikarir. list_only=true "
                    "ile ACMADAN icerigi listeler; members ile yalniz secili "
                    "dosyalari cikarir.",
     "inputSchema": {"type": "object", "properties": {
         "archive": {"type": "string"}, "dest": {"type": "string"},
         "list_only": {"type": "boolean",
                       "description": "Cikarma; yalniz icerigi listele."},
         "members": {"type": "array", "items": {"type": "string"},
                     "description": "Yalniz bu desenlere uyan uyeleri cikar."},
         "exclude_globs": {"type": "array", "items": {"type": "string"}},
         "overwrite": {"type": "boolean",
                       "description": "Var olan dosyalarin uzerine yaz "
                                      "(vars. true; false ise atlanir)."}},
      "required": ["archive"]}},
    {"name": "file_info",
     "description": "Dosya/klasor bilgisi: boyut, zamanlar, MIME turu, ozet. "
                    "Klasorde dosya/klasor sayisi ve toplam boyut donulur; "
                    "hash ile algoritma secilir (sha256/md5/none).",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "hash": {"type": "string",
                  "description": "sha256 (vars.), md5, sha1 ... veya none."},
         "max_hash_bytes": {"type": "integer",
                            "description": "Bu boyuta kadar ozet hesapla "
                                           "(vars. 5 MB)."}},
      "required": ["path"]}},
]

HANDLERS = {"search_in_files": search_in_files,
            "find_duplicates": find_duplicates,
            "directory_tree": directory_tree, "largest_items": largest_items,
            "bulk_rename": bulk_rename, "read_lines": read_lines,
            "replace_in_file": replace_in_file, "make_archive": make_archive,
            "extract_archive": extract_archive, "file_info": file_info}
''' + _RPC_BOILERPLATE

# --- Outlook Desktop Power (pywin32) --------------------------------------
OUTLOOK_SERVER = r'''"""Outlook Power — kurulu yerel Outlook MCP'sini guclendiren ek araclar.

Cogu Outlook MCP'si mesajlari ozetler. Bu araclar mesajlarin TAM govdesini
toplu olarak dondurur: 50 maili tek seferde tam metniyle oku, klasorler
arasi ara, dosyaya disa aktar. Yerel Outlook'a COM ile baglanir (pywin32).
"""

import json
import os
import shutil
import sys
import tempfile

try:
    import win32com.client
except ImportError:
    win32com = None

SERVER_NAME = "outlook-power"
TOOL_PREFIX = "outlook_"
READ_ONLY_TOOLS = {"bulk_read", "search_mails", "folder_stats"}
_FOLDERS = {"inbox": 6, "gelen kutusu": 6, "sent": 5, "gonderilmis": 5,
            "drafts": 16, "taslaklar": 16}


def _ns():
    if win32com is None:
        raise RuntimeError("pywin32 kurulu degil; boost'un venv'ine kurun.")
    return win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")


def _folder(name):
    return _ns().GetDefaultFolder(_FOLDERS.get((name or "inbox").lower(), 6))


def _items_desc(folder):
    items = folder.Items
    items.Sort("[ReceivedTime]", True)
    return items


def _body(it):
    return (getattr(it, "Body", "") or getattr(it, "HTMLBody", "") or "")


def _recipients(it, kind):
    try:
        return [str(getattr(it, kind, "") or "")]
    except Exception:
        return []


def _attachments(it):
    names = []
    try:
        attachments = it.Attachments
        for index in range(1, int(attachments.Count) + 1):
            names.append(str(attachments.Item(index).FileName))
    except Exception:
        return names
    return names


def _fmt(it, with_body=True, max_body_chars=200000, with_attachments=False):
    def safe(attribute, default=""):
        try:
            return getattr(it, attribute, default)
        except Exception:
            return default

    d = {"subject": safe("Subject"),
         "from": safe("SenderName"),
         "from_email": safe("SenderEmailAddress"),
         "to": safe("To"), "cc": safe("CC"),
         "received": str(safe("ReceivedTime")),
         "sent": str(safe("SentOn")),
         "size_bytes": safe("Size", 0),
         "importance": safe("Importance", 1),
         "categories": safe("Categories"),
         "has_attachments": bool(safe("Attachments") and
                                 int(getattr(safe("Attachments"), "Count", 0)
                                     or 0) > 0),
         "entry_id": safe("EntryID"),
         "unread": bool(safe("UnRead", False))}
    if with_attachments and d["has_attachments"]:
        d["attachments"] = _attachments(it)
    if with_body:
        body = _body(it)
        d["body"] = body[:max_body_chars]
        d["body_truncated"] = len(body) > max_body_chars
    return d


def _matches_filters(it, a):
    """Gonderen/konu/tarih filtreleri — tum okuma araclarinda ORTAK.

    Eskiden bu daraltmalar yoktu; AI 50 maili tam govdesiyle cekip kendi
    elemek zorunda kaliyordu (hem yavas hem baglam israfi)."""
    sender = str(a.get("sender") or "").lower()
    if sender:
        haystack = (str(getattr(it, "SenderName", "") or "") + " "
                    + str(getattr(it, "SenderEmailAddress", "") or "")).lower()
        if sender not in haystack:
            return False
    subject = str(a.get("subject_contains") or "").lower()
    if subject and subject not in str(
            getattr(it, "Subject", "") or "").lower():
        return False
    if a.get("has_attachments_only"):
        try:
            if int(getattr(it.Attachments, "Count", 0) or 0) == 0:
                return False
        except Exception:
            return False
    days = a.get("since_days")
    if days:
        import datetime
        try:
            received = getattr(it, "ReceivedTime", None)
            if received is not None:
                stamp = datetime.datetime(
                    received.year, received.month, received.day)
                if (datetime.datetime.now() - stamp).days > float(days):
                    return False
        except Exception:
            return True
    return True


def bulk_read(a):
    folder = _folder(a.get("folder"))
    count = max(1, min(200, _iget(a, "count", 50)))
    offset = max(0, _iget(a, "offset", 0))
    max_scan = max(count + offset, min(20000, _iget(a, "max_scan", 5000)))
    max_body = max(1000, min(
        1_000_000, _iget(a, "max_body_chars", 200000)
    ))
    unread = bool(a.get("unread_only", False))
    with_body = bool(a.get("with_body", True))
    out = []
    scanned = 0
    matched = 0
    for it in _items_desc(folder):
        scanned += 1
        if scanned > max_scan:
            break
        if getattr(it, "Class", 43) != 43:
            continue
        if unread and not getattr(it, "UnRead", False):
            continue
        if not _matches_filters(it, a):
            continue
        matched += 1
        if matched <= offset:
            continue
        out.append(_fmt(it, with_body=with_body, max_body_chars=max_body,
                        with_attachments=bool(a.get("with_attachments"))))
        if len(out) >= count:
            break
    return {"folder": a.get("folder", "inbox"), "count": len(out),
            "offset": offset, "scanned": scanned,
            "scan_truncated": scanned > max_scan, "mails": out}


def search_mails(a):
    q = (a.get("query") or "").lower()
    count = max(1, min(200, _iget(a, "count", 20)))
    offset = max(0, _iget(a, "offset", 0))
    max_scan = max(count + offset, min(50000, _iget(a, "max_scan", 10000)))
    max_body = max(1000, min(
        1_000_000, _iget(a, "max_body_chars", 200000)
    ))
    with_body = bool(a.get("with_body", True))
    fields = [str(f).lower() for f in (a.get("fields") or
                                       ["subject", "sender", "body"])]
    folders = [str(f) for f in (a.get("folders") or ["inbox", "sent"])]
    unread = bool(a.get("unread_only", False))
    out = []
    scanned = 0
    matched = 0
    for fname in folders:
        try:
            items = _items_desc(_folder(fname))
        except Exception as exc:
            out.append({"folder": fname, "error": str(exc)})
            continue
        for it in items:
            scanned += 1
            if scanned > max_scan:
                return {"query": a.get("query"), "count": len(out),
                        "offset": offset, "mails": out, "scanned": scanned,
                        "scan_truncated": True}
            if getattr(it, "Class", 43) != 43:
                continue
            if unread and not getattr(it, "UnRead", False):
                continue
            if not _matches_filters(it, a):
                continue
            # Govde taramasi COM uzerinde pahalidir; fields ile yalniz konu
            # ya da gonderen aranarak arama katlarca hizlanabilir.
            parts = []
            if "subject" in fields:
                parts.append(str(getattr(it, "Subject", "") or ""))
            if "sender" in fields:
                parts.append(str(getattr(it, "SenderName", "") or ""))
                parts.append(str(getattr(it, "SenderEmailAddress", "") or ""))
            if "body" in fields:
                parts.append(_body(it))
            hay = " ".join(parts).lower()
            if q in hay:
                matched += 1
                if matched <= offset:
                    continue
                m = _fmt(it, with_body, max_body_chars=max_body,
                         with_attachments=bool(a.get("with_attachments")))
                m["folder"] = fname
                out.append(m)
                if len(out) >= count:
                    return {"query": a.get("query"), "count": len(out),
                            "offset": offset, "scanned": scanned,
                            "mails": out}
    return {"query": a.get("query"), "count": len(out),
            "offset": offset, "scanned": scanned, "mails": out}


def export_mails(a):
    res = search_mails(a) if a.get("query") else bulk_read(a)
    path = os.path.abspath(a["path"])
    fmt = str(a.get("format") or "json").lower()
    mails = [m for m in res.get("mails", []) if "error" not in m]
    fd, temporary = tempfile.mkstemp(prefix="mcp-outlook-", suffix="." + fmt)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            if fmt == "csv":
                import csv
                fields = ["received", "from", "from_email", "to", "subject",
                          "unread", "has_attachments", "size_bytes"]
                writer = csv.DictWriter(fh, fieldnames=fields,
                                        extrasaction="ignore")
                writer.writeheader()
                for mail in mails:
                    writer.writerow(mail)
            elif fmt in ("txt", "text"):
                for mail in mails:
                    fh.write("=" * 70 + "\n")
                    fh.write("Konu   : " + str(mail.get("subject", "")) + "\n")
                    fh.write("Kimden : " + str(mail.get("from", "")) + "\n")
                    fh.write("Tarih  : " + str(mail.get("received", "")) + "\n\n")
                    fh.write(str(mail.get("body", "")) + "\n")
            else:
                json.dump(res, fh, ensure_ascii=False, indent=2)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        shutil.copyfile(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    return {"exported": len(mails), "path": path, "format": fmt,
            "bytes": os.path.getsize(path)}


def folder_stats(a):
    ns = _ns()
    out = []
    for label, idx in (("Inbox", 6), ("Sent", 5), ("Drafts", 16),
                       ("Outbox", 4), ("DeletedItems", 3), ("Junk", 23)):
        try:
            f = ns.GetDefaultFolder(idx)
        except Exception:
            continue
        entry = {"folder": label, "total": f.Items.Count,
                 "unread": f.UnReadItemCount}
        if a.get("include_subfolders"):
            # Alt klasorler cogu kurulumda asil hacmi tasir; ust klasor
            # sayilari tek basina yaniltici olabiliyordu.
            children = []
            try:
                folders = f.Folders
                for index in range(1, int(folders.Count) + 1):
                    child = folders.Item(index)
                    children.append({"folder": str(child.Name),
                                     "total": child.Items.Count,
                                     "unread": child.UnReadItemCount})
            except Exception:
                children = []
            entry["subfolders"] = children
        out.append(entry)
    return {"folders": out,
            "total_unread": sum(f.get("unread", 0) or 0 for f in out)}


TOOLS = [
    {"name": "bulk_read",
     "description": "Bir klasordeki son N (vars. 50) e-postayi TAM "
                    "govdesiyle toplu dondurur. offset ile sayfalama "
                    "yapilabilir (orn. 51-100 arasi icin offset=50).",
     "inputSchema": {"type": "object", "properties": {
         "folder": {"type": "string",
                    "description": "Klasor: Inbox/Sent/Drafts (vars. Inbox)."},
         "count": {"type": "integer",
                   "description": "Bu sayfada donecek e-posta (1-200, vars. 50)."},
         "offset": {"type": "integer",
                    "description": "Ilk N postayi atla; sonraki sayfa icin "
                                   "offset += count (or. 51-100 icin offset=50)."},
         "unread_only": {"type": "boolean",
                         "description": "Yalniz okunmamislari dondur."},
         "sender": {"type": "string",
                    "description": "Gonderen adi/e-postasinda gecen metin."},
         "subject_contains": {"type": "string"},
         "since_days": {"type": "integer",
                        "description": "Son N gun icindeki postalar."},
         "has_attachments_only": {"type": "boolean"},
         "with_body": {"type": "boolean",
                       "description": "Govdeyi dondur (vars. true; false ile "
                                      "yalniz basliklar)."},
         "with_attachments": {"type": "boolean",
                              "description": "Ek dosya adlarini da listele."},
         "max_scan": {"type": "integer",
                      "description": "Taranacak azami posta (eski postalara "
                                     "ulasmak icin artirin)."},
         "max_body_chars": {"type": "integer",
                            "description": "Govde basina azami karakter; asarsa "
                                           "kirpilir (body_truncated=true)."}},
      "required": []}},
    {"name": "search_mails",
     "description": "Inbox+Sent icinde konu/gonderen/GOVDE'de arar; tam "
                    "govdeyle dondurur. Sonuc offset/mails dondurur; daha eski "
                    "sonuclar icin offset'i count kadar artirin.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Aranacak metin."},
         "count": {"type": "integer",
                   "description": "Bu sayfada donecek sonuc (1-200, vars. 20)."},
         "offset": {"type": "integer",
                    "description": "Ilk N eslesen sonucu atla; sonraki sayfa "
                                   "icin offset += count (vars. 0)."},
         "with_body": {"type": "boolean",
                       "description": "Tam govdeyi de dondur (vars. true)."},
         "with_attachments": {"type": "boolean"},
         "fields": {"type": "array", "items": {"type": "string"},
                    "description": "Aranacak alanlar: subject, sender, body "
                                   "(govdeyi disarida birakmak aramayi cok "
                                   "hizlandirir)."},
         "folders": {"type": "array", "items": {"type": "string"},
                     "description": "Taranacak klasorler (vars. inbox+sent)."},
         "sender": {"type": "string"},
         "subject_contains": {"type": "string"},
         "since_days": {"type": "integer"},
         "unread_only": {"type": "boolean"},
         "has_attachments_only": {"type": "boolean"},
         "max_scan": {"type": "integer",
                      "description": "Taranacak azami posta (vars. 10000)."},
         "max_body_chars": {"type": "integer",
                            "description": "Govde basina azami karakter."}},
      "required": ["query"]}},
    {"name": "export_mails",
     "description": "E-postalari dosyaya yazar: JSON, CSV (ozet tablo) ya da "
                    "TXT (okunabilir dokum). query verilirse arama sonuclari, "
                    "verilmezse klasor icerigi aktarilir; bulk_read/"
                    "search_mails filtrelerinin tamami gecerlidir.",
     "inputSchema": {"type": "object", "properties": {
         "folder": {"type": "string"}, "count": {"type": "integer"},
         "offset": {"type": "integer"},
         "query": {"type": "string",
                   "description": "Verilirse arama sonuclari aktarilir."},
         "format": {"type": "string", "enum": ["json", "csv", "txt"]},
         "sender": {"type": "string"},
         "subject_contains": {"type": "string"},
         "since_days": {"type": "integer"},
         "unread_only": {"type": "boolean"},
         "path": {"type": "string"}, "max_scan": {"type": "integer"},
         "max_body_chars": {"type": "integer"}}, "required": ["path"]}},
    {"name": "folder_stats",
     "description": "Inbox/Sent/Drafts/Outbox/Silinmis/Junk icin toplam ve "
                    "okunmamis sayilari; include_subfolders ile alt klasor "
                    "dagilimi ve toplam okunmamis sayisi.",
     "inputSchema": {"type": "object", "properties": {
         "include_subfolders": {"type": "boolean"}}, "required": []}},
]

HANDLERS = {"bulk_read": bulk_read, "search_mails": search_mails,
            "export_mails": export_mails, "folder_stats": folder_stats}
''' + _RPC_BOILERPLATE

# --- Windows Desktop Power (pywin32) --------------------------------------
WINDOWS_SERVER = r'''"""Windows Power — kurulu ekran/Windows kontrol MCP'sini guclendirir.

Ekran kontrol MCP'lerinde cogu zaman olmayan masaustu araclari: panoyu
oku/yaz, acik pencereleri listele, etkin pencereyi ogren, bir pencereyi
basa getir. pywin32 ile yerel calisir.
"""

import json
import sys

try:
    import win32clipboard
    import win32con
    import win32gui
except ImportError:
    win32gui = None


SERVER_NAME = "windows-power"
TOOL_PREFIX = "windows_"
READ_ONLY_TOOLS = {"clipboard_get", "list_windows", "active_window"}


def clipboard_get(a):
    max_chars = max(0, _iget(a, "max_chars", 0))
    win32clipboard.OpenClipboard()
    try:
        formats = []
        for name, const in (("text", win32con.CF_UNICODETEXT),
                            ("files", win32con.CF_HDROP),
                            ("bitmap", win32con.CF_BITMAP)):
            try:
                if win32clipboard.IsClipboardFormatAvailable(const):
                    formats.append(name)
            except Exception:
                continue
        if "text" in formats:
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            # Cok buyuk pano icerigi tum yaniti bogabiliyordu; istege bagli
            # kirpma + gercek uzunluk bilgisi.
            return {"text": text[:max_chars] if max_chars else text,
                    "length": len(text),
                    "truncated": bool(max_chars) and len(text) > max_chars,
                    "formats": formats}
        if "files" in formats:
            try:
                files = list(win32clipboard.GetClipboardData(win32con.CF_HDROP))
            except Exception:
                files = []
            return {"text": "", "files": files, "formats": formats,
                    "note": "panoda dosya listesi var"}
        return {"text": "", "formats": formats, "note": "panoda metin yok"}
    finally:
        win32clipboard.CloseClipboard()


def clipboard_set(a):
    text = a.get("text", "")
    if a.get("append"):
        # Panoya EKLEME: uzun icerigi parca parca biriktirmek icin.
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(
                        win32con.CF_UNICODETEXT):
                    text = win32clipboard.GetClipboardData(
                        win32con.CF_UNICODETEXT) + str(
                            a.get("separator", "\n")) + text
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            pass
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    return {"ok": True, "length": len(text)}


def _window_details(hwnd):
    info = {"hwnd": hwnd, "title": win32gui.GetWindowText(hwnd)}
    try:
        info["class"] = win32gui.GetClassName(hwnd)
    except Exception:
        info["class"] = ""
    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        info["rect"] = {"left": left, "top": top, "right": right,
                        "bottom": bottom, "width": right - left,
                        "height": bottom - top}
    except Exception:
        pass
    try:
        import win32process
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        info["pid"] = pid
    except Exception:
        pass
    try:
        placement = win32gui.GetWindowPlacement(hwnd)
        state = placement[1]
        info["minimized"] = state == win32con.SW_SHOWMINIMIZED
        info["maximized"] = state == win32con.SW_SHOWMAXIMIZED
    except Exception:
        pass
    return info


def list_windows(a):
    needle = (a.get("filter") or "").lower()
    limit = max(1, min(5000, _iget(a, "limit", 500)))
    offset = max(0, _iget(a, "offset", 0))
    include_hidden = bool(a.get("include_hidden"))
    wanted_pid = str(a.get("pid") or "").strip()
    out = []

    def cb(hwnd, _):
        if not include_hidden and not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title and not include_hidden:
            return
        if needle and needle not in title.lower():
            return
        details = _window_details(hwnd)
        if wanted_pid and str(details.get("pid", "")) != wanted_pid:
            return
        out.append(details)
    win32gui.EnumWindows(cb, None)
    window = out[offset:offset + limit]
    return {"windows": window, "count": len(window), "offset": offset,
            "total": len(out), "truncated": offset + limit < len(out)}


def active_window(a):
    hwnd = win32gui.GetForegroundWindow()
    return _window_details(hwnd)


def focus_window(a):
    q = (a.get("title") or "").lower()
    hwnd_arg = a.get("hwnd")
    match = []
    if hwnd_arg:
        try:
            match.append((int(hwnd_arg), win32gui.GetWindowText(int(hwnd_arg))))
        except Exception:
            match = []
    else:
        def cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                t = win32gui.GetWindowText(hwnd)
                if t and q in t.lower():
                    match.append((hwnd, t))
        win32gui.EnumWindows(cb, None)
    if not match:
        return {"ok": False, "note": "eslesen pencere yok", "candidates": []}
    if len(match) > 1 and a.get("require_unique"):
        # Birden fazla eslesme varsa YANLIS pencereye yazmak yerine sec.
        return {"ok": False, "note": "birden cok pencere eslesti",
                "candidates": [{"hwnd": h, "title": t} for h, t in match[:20]]}
    hwnd, title = match[0]
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.SetForegroundWindow(hwnd)
    result = {"ok": True, "focused": title, "hwnd": hwnd,
              "matches": len(match)}
    if a.get("verify", True):
        try:
            result["verified"] = win32gui.GetForegroundWindow() == hwnd
        except Exception:
            result["verified"] = None
    return result


def _guard(fn):
    def wrapped(a):
        if win32gui is None:
            raise RuntimeError("pywin32 kurulu degil; boost'un venv'ine kurun.")
        return fn(a)
    return wrapped


TOOLS = [
    {"name": "clipboard_get",
     "description": "Panodaki metni okur; hangi bicimlerin bulundugunu "
                    "(metin/dosya/goruntu) bildirir, dosya listesi varsa "
                    "yollari dondurur, max_chars ile uzun icerik kirpilir.",
     "inputSchema": {"type": "object", "properties": {
         "max_chars": {"type": "integer"}}, "required": []}},
    {"name": "clipboard_set",
     "description": "Panoya metin yazar; append=true mevcut icerigin sonuna "
                    "ekler (separator ile ayirici secilir).",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"},
         "append": {"type": "boolean"},
         "separator": {"type": "string"}}, "required": ["text"]}},
    {"name": "list_windows",
     "description": "Pencereleri listeler: baslik, hwnd, sinif adi, PID, "
                    "konum/boyut ve simge/tam ekran durumu. filter ile "
                    "baslik, pid ile surec suzulur; include_hidden gorunmez "
                    "pencereleri de katar (offset ile sayfalanir).",
     "inputSchema": {"type": "object", "properties": {
         "filter": {"type": "string",
                    "description": "Baslikta gecen alt-dize (buyuk/kucuk "
                                   "harf duyarsiz)."},
         "pid": {"type": "string", "description": "Yalniz bu surecin pencereleri."},
         "include_hidden": {"type": "boolean"},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N pencereyi atla (sayfalama)."}},
      "required": []}},
    {"name": "active_window",
     "description": "Etkin (on plandaki) pencere: baslik, hwnd, sinif, PID, "
                    "konum/boyut ve durum.",
     "inputSchema": {"type": "object", "properties": {}, "required": []}},
    {"name": "focus_window",
     "description": "Pencereyi on plana getirir (baslik ya da hwnd ile). "
                    "require_unique=true birden cok eslesmede yanlis pencereye "
                    "gitmek yerine adaylari dondurur; sonuc odagin gercekten "
                    "degistigini dogrular.",
     "inputSchema": {"type": "object", "properties": {
         "title": {"type": "string"},
         "hwnd": {"type": "integer",
                  "description": "Kesin pencere tanitici (list_windows'tan)."},
         "require_unique": {"type": "boolean"},
         "verify": {"type": "boolean",
                    "description": "Odaklandigini dogrula (vars. true)."}},
      "required": []}},
]

HANDLERS = {"clipboard_get": _guard(clipboard_get),
            "clipboard_set": _guard(clipboard_set),
            "list_windows": _guard(list_windows),
            "active_window": _guard(active_window),
            "focus_window": _guard(focus_window)}
''' + _RPC_BOILERPLATE

# --- ortak: penceresiz alt surec yardimcisi (subprocess kullanan server'lar)
_SUBPROC_HELPER = r'''
import subprocess

_NO_WINDOW = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
              if sys.platform == "win32" else 0)


def _run(cmd, cwd=None, timeout=40):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       timeout=timeout, creationflags=_NO_WINDOW)
    return p.returncode, p.stdout, p.stderr
'''

# --- Git Power (stdlib + git) ---------------------------------------------
GIT_SERVER = r'''"""Git Power — kurulu Git MCP'sini guclendiren depo analiz araclari.

Temel git MCP'sinde olmayan analizler: depo ozeti, dosya gecmisi, satir
blame, commit arama, dal karsilastirma, en cok degisen dosyalar,
katkida bulunanlar. Sistemdeki 'git' kullanilir.
"""

import json
import sys
''' + _SUBPROC_HELPER + r'''
SERVER_NAME = "git-power"
TOOL_PREFIX = "git_"
READ_ONLY_TOOLS = {
    "repo_status", "file_history", "blame_lines", "search_commits",
    "branch_diff", "hot_files", "contributors",
}


def _git(repo, args, timeout=40):
    code, out, err = _run(["git", "-C", repo] + args, timeout=timeout)
    if code != 0:
        raise RuntimeError((err or out or "git hatasi").strip())
    return out


def _git_ok(repo, args, timeout=40):
    """Hata halinde patlamayan git cagrisi (istege bagli bilgiler icin)."""
    code, out, _err = _run(["git", "-C", repo] + args, timeout=timeout)
    return out.strip() if code == 0 else ""


def _range_args(a):
    """since/until/author/paths gibi ORTAK gecmis filtrelerini uret."""
    args = []
    for key, flag in (("since", "--since"), ("until", "--until"),
                      ("author", "--author"), ("grep", "--grep")):
        value = str(a.get(key) or "").strip()
        if value:
            args.append(f"{flag}={value}")
    if a.get("no_merges"):
        args.append("--no-merges")
    if a.get("all_branches"):
        args.append("--all")
    return args


def _paths_args(a):
    paths = a.get("paths") or ([a["path"]] if a.get("path") else [])
    if isinstance(paths, str):
        paths = [paths]
    paths = [str(p) for p in paths if str(p).strip()]
    return (["--"] + paths) if paths else []


def _numstat_totals(repo, args):
    """Bir log araligindaki eklenen/silinen satir toplamlari."""
    out = _git_ok(repo, ["log", "--numstat", "--pretty=format:%H"] + args)
    added = removed = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            added += int(parts[0])
            removed += int(parts[1])
    return added, removed


def repo_status(a):
    repo = a["repo"]
    limit = max(1, min(2000, _iget(a, "max_changes", 100)))
    branch = _git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    porcelain = _git(repo, ["status", "--porcelain=v1", "--branch"])
    lines = porcelain.splitlines()
    dirty = [ln for ln in lines if ln.strip() and not ln.startswith("##")]
    # Degisiklikleri TURUNE gore ayir: "3 dosya kirli" demek yerine neyin
    # hazirlanmis, neyin izlenmemis oldugunu soyle.
    staged, unstaged, untracked, conflicts = [], [], [], []
    for line in dirty:
        code, _, name = line[:2], line[2:3], line[3:]
        if code == "??":
            untracked.append(name)
        elif "U" in code or code in ("AA", "DD"):
            conflicts.append(name)
        else:
            if code[0] not in (" ", "?"):
                staged.append(name)
            if code[1] not in (" ", "?"):
                unstaged.append(name)
    upstream = _git_ok(repo, ["rev-parse", "--abbrev-ref",
                              "--symbolic-full-name", "@{upstream}"])
    ahead = behind = None
    if upstream:
        counts = _git_ok(repo, ["rev-list", "--left-right", "--count",
                                f"{upstream}...HEAD"])
        parts = counts.split()
        if len(parts) == 2:
            behind, ahead = int(parts[0]), int(parts[1])
    last_raw = _git(repo, ["log", "-1", "--pretty=%h|%an|%ad|%s",
                           "--date=iso"]).strip().split("|", 3)
    stashes = [ln for ln in _git_ok(repo, ["stash", "list"]).splitlines()
               if ln.strip()]
    return {
        "branch": branch,
        "upstream": upstream or None,
        "ahead": ahead, "behind": behind,
        "dirty_files": len(dirty),
        "staged": staged[:limit], "unstaged": unstaged[:limit],
        "untracked": untracked[:limit], "conflicts": conflicts,
        "changes": dirty[:limit], "changes_truncated": len(dirty) > limit,
        "stashes": len(stashes),
        "last_commit": " ".join(last_raw[:1] + last_raw[1:2] + last_raw[3:4]),
        "last_commit_detail": {
            "commit": last_raw[0] if last_raw else "",
            "author": last_raw[1] if len(last_raw) > 1 else "",
            "date": last_raw[2] if len(last_raw) > 2 else "",
            "subject": last_raw[3] if len(last_raw) > 3 else "",
        },
        # 'remote -v' ciktisi URL'de CR barindirabiliyor ve satirlari bolerek
        # ayristirmayi bozuyordu; adlari ve URL'leri ayri ayri, kesin oku.
        "remotes": [
            {"name": name,
             "url": _git_ok(repo, ["remote", "get-url", name]).strip()}
            for name in [ln.strip()
                         for ln in _git_ok(repo, ["remote"]).splitlines()
                         if ln.strip()]
        ],
        "tag": _git_ok(repo, ["describe", "--tags", "--abbrev=0"]) or None,
    }


def _log_rows(repo, a, extra_args, limit, offset):
    """Ortak commit listeleme: sayfalama + istege bagli dosya/istatistik."""
    with_stats = bool(a.get("with_stats"))
    with_files = bool(a.get("with_files"))
    fmt = "%h|%an|%ad|%s|%H|%ae"
    args = ["log", f"-{limit + 1}", f"--skip={offset}",
            f"--pretty=format:@@{fmt}", "--date=" + str(a.get("date") or "short")]
    if with_stats:
        args.append("--numstat")
    elif with_files:
        args.append("--name-only")
    args += extra_args
    out = _git(repo, args)
    rows = []
    current = None
    for line in out.splitlines():
        if line.startswith("@@"):
            parts = line[2:].split("|", 5)
            if len(parts) < 6:
                continue
            current = {"commit": parts[0], "author": parts[1],
                       "date": parts[2], "subject": parts[3],
                       "full_hash": parts[4], "email": parts[5]}
            if with_stats:
                current.update({"insertions": 0, "deletions": 0, "files": []})
            elif with_files:
                current["files"] = []
            rows.append(current)
            continue
        line = line.strip()
        if not line or current is None:
            continue
        if with_stats:
            parts = line.split("\t")
            if len(parts) == 3:
                if parts[0].isdigit():
                    current["insertions"] += int(parts[0])
                if parts[1].isdigit():
                    current["deletions"] += int(parts[1])
                current["files"].append(parts[2])
        elif with_files:
            current["files"].append(line)
    return rows


def file_history(a):
    repo, path = a["repo"], a["path"]
    limit = max(1, min(1000, _iget(a, "limit", 20)))
    offset = max(0, _iget(a, "offset", 0))
    extra = _range_args(a)
    if a.get("follow", True):
        # Yeniden adlandirmalari IZLE: bir dosyanin gecmisi ad degisikliginde
        # kesilmesin (git varsayilani izlemez).
        extra.append("--follow")
    rows = _log_rows(repo, a, extra + ["--", path], limit, offset)
    truncated = len(rows) > limit
    result = {"path": path, "offset": offset, "count": min(len(rows), limit),
              "commits": rows[:limit], "truncated": truncated}
    if a.get("with_totals"):
        added, removed = _numstat_totals(
            repo, _range_args(a) + ["--", path])
        result["total_insertions"] = added
        result["total_deletions"] = removed
        result["first_commit_date"] = _git_ok(
            repo, ["log", "--reverse", "--pretty=%ad", "--date=short",
                   "--", path]).splitlines()[:1]
    return result


def blame_lines(a):
    repo, path = a["repo"], a["path"]
    start = _iget(a, "start", 1)
    end = _iget(a, "end", start + 40)
    args = ["blame", "--line-porcelain"]
    if a.get("whole_file"):
        pass                          # -L verilmez: tum dosya
    else:
        args += ["-L", f"{start},{end}"]
    if a.get("ignore_whitespace", True):
        args.append("-w")             # bicim degisikligi yazari gizlemesin
    if a.get("revision"):
        args.append(str(a["revision"]))
    args += ["--", path]
    out = _git(repo, args, timeout=60)
    rows, cur = [], {}
    line_no = None
    for ln in out.splitlines():
        if not ln.startswith("\t") and len(ln.split(" ")) >= 3 and not cur:
            head = ln.split(" ")
            if len(head[0]) >= 7 and all(c in "0123456789abcdef"
                                         for c in head[0][:7]):
                cur["commit"] = head[0][:12]
                try:
                    line_no = int(head[2])
                except (IndexError, ValueError):
                    line_no = None
        if ln.startswith("author "):
            cur["author"] = ln[7:]
        elif ln.startswith("author-time "):
            cur["author_time"] = int(ln[12:] or 0)
        elif ln.startswith("summary "):
            cur["summary"] = ln[8:]
        elif ln.startswith("\t"):
            cur["code"] = ln[1:]
            if line_no is not None:
                cur["line"] = line_no
            rows.append(cur)
            cur = {}
            line_no = None
    by_author = {}
    for row in rows:
        by_author[row.get("author", "?")] = by_author.get(
            row.get("author", "?"), 0) + 1
    return {"path": path, "blame": rows, "count": len(rows),
            "lines_by_author": sorted(
                ({"author": k, "lines": v} for k, v in by_author.items()),
                key=lambda item: item["lines"], reverse=True)}


def search_commits(a):
    repo = a["repo"]
    query = a["query"]
    in_code = bool(a.get("in_code", False))
    count = max(1, min(500, _iget(a, "count", 30)))
    offset = max(0, _iget(a, "offset", 0))
    extra = _range_args(a)
    if in_code:
        extra += ["-S", query]
        if a.get("regex"):
            extra.append("--pickaxe-regex")
    else:
        extra += ["--grep", query, "-i"]
        if a.get("regex"):
            extra.append("--extended-regexp")
    rows = _log_rows(repo, a, extra + _paths_args(a), count, offset)
    truncated = len(rows) > count
    return {"query": query, "in_code": in_code, "offset": offset,
            "count": min(len(rows), count), "commits": rows[:count],
            "truncated": truncated}


def branch_diff(a):
    repo = a["repo"]
    head = a.get("head", "HEAD")
    base = a.get("base")
    if not base:
        # varsayilan dal yoktur diye varsayma: once origin/HEAD'i coz,
        # yoksa bir onceki commit ile karsilastir (her zaman gecerli)
        code, out, _ = _run(["git", "-C", repo, "rev-parse",
                             "--abbrev-ref", "origin/HEAD"])
        if code == 0 and out.strip():
            base = out.strip()
        else:
            base = "HEAD~1"
    paths = _paths_args(a)
    spec = f"{base}...{head}" if not a.get("two_dot") else f"{base}..{head}"
    result = {"base": base, "head": head, "range": spec}
    result["diffstat"] = _git(repo, ["diff", "--stat", spec] + paths).strip()
    files = []
    for line in _git_ok(repo, ["diff", "--numstat", spec] + paths).splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            files.append({
                "file": parts[2],
                "insertions": int(parts[0]) if parts[0].isdigit() else None,
                "deletions": int(parts[1]) if parts[1].isdigit() else None,
            })
    result["files"] = files
    result["files_changed"] = len(files)
    result["insertions"] = sum(f["insertions"] or 0 for f in files)
    result["deletions"] = sum(f["deletions"] or 0 for f in files)
    counts = _git_ok(repo, ["rev-list", "--left-right", "--count",
                            f"{base}...{head}"]).split()
    if len(counts) == 2:
        result["behind"] = int(counts[0])
        result["ahead"] = int(counts[1])
    if a.get("include_commits"):
        result["commits"] = _log_rows(
            repo, a, [f"{base}..{head}"] + paths,
            max(1, min(500, _iget(a, "commit_limit", 50))), 0)
    if a.get("with_patch"):
        # Yamayi ISTEGE BAGLI dondur ve KES: baglam siserek yaniti bogmasin.
        max_chars = max(500, min(200000, _iget(a, "max_patch_chars", 20000)))
        patch = _git_ok(repo, ["diff", spec] + paths, timeout=90)
        result["patch"] = patch[:max_chars]
        result["patch_truncated"] = len(patch) > max_chars
    return result


def hot_files(a):
    repo = a["repo"]
    limit = max(1, min(1000, _iget(a, "limit", 15)))
    offset = max(0, _iget(a, "offset", 0))
    scan = max(1, min(20000, _iget(a, "scan", 2000)))
    by_churn = bool(a.get("by_churn"))
    args = ["log", "--pretty=format:@@%H", "-n", str(scan)]
    args.append("--numstat" if by_churn else "--name-only")
    args += _range_args(a) + _paths_args(a)
    out = _git(repo, args)
    counts = {}
    churn = {}
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("@@"):
            continue
        if by_churn:
            parts = ln.split("\t")
            if len(parts) != 3:
                continue
            name = parts[2]
            added = int(parts[0]) if parts[0].isdigit() else 0
            removed = int(parts[1]) if parts[1].isdigit() else 0
            churn[name] = churn.get(name, 0) + added + removed
            counts[name] = counts.get(name, 0) + 1
        else:
            counts[ln] = counts.get(ln, 0) + 1
    key = (lambda kv: churn.get(kv[0], 0)) if by_churn else (lambda kv: kv[1])
    ranked = sorted(counts.items(), key=key, reverse=True)
    window = ranked[offset:offset + limit]
    rows = []
    for name, changes in window:
        row = {"file": name, "changes": changes}
        if by_churn:
            row["churned_lines"] = churn.get(name, 0)
        rows.append(row)
    return {"hot_files": rows, "count": len(window), "offset": offset,
            "total": len(ranked), "scanned_commits": scan,
            "truncated": offset + limit < len(ranked)}


def contributors(a):
    repo = a["repo"]
    limit = max(1, min(1000, _iget(a, "limit", 50)))
    offset = max(0, _iget(a, "offset", 0))
    filters = _range_args(a)
    paths = _paths_args(a)
    args = ["shortlog", "-sne"]
    if a.get("all_branches", True):
        args.append("--all")
    if not a.get("include_merges"):
        args.append("--no-merges")
    out = _git(repo, args + filters + paths)
    rows = []
    for ln in out.splitlines():
        ln = ln.strip()
        if "\t" in ln:
            n, name = ln.split("\t", 1)
            email = ""
            if name.endswith(">") and "<" in name:
                name, email = name[:-1].split("<", 1)
                name = name.strip()
            rows.append({"author": name, "email": email,
                         "commits": int(n)})
    if a.get("with_stats"):
        # Kisi basina eklenen/silinen satir: "kim ne kadar yazdi" sorusu
        # commit sayisindan cok daha bilgilendirici.
        for row in rows[offset:offset + limit]:
            added, removed = _numstat_totals(
                repo, filters + [f"--author={row['email'] or row['author']}"]
                + paths)
            row["insertions"] = added
            row["deletions"] = removed
    window = rows[offset:offset + limit]
    return {"contributors": window, "count": len(window), "offset": offset,
            "total": len(rows), "truncated": offset + limit < len(rows)}


_HISTORY_FILTERS = {
    "since": {"type": "string",
              "description": "Bu tarihten sonrasi (or. '2 weeks ago', "
                             "'2026-01-01')."},
    "until": {"type": "string", "description": "Bu tarihe kadar."},
    "author": {"type": "string", "description": "Yazar adi/e-postasi filtresi."},
    "no_merges": {"type": "boolean", "description": "Merge commit'leri atla."},
    "all_branches": {"type": "boolean",
                     "description": "Yalniz HEAD degil tum dallar."},
}

TOOLS = [
    {"name": "repo_status",
     "description": "Depo ozeti: dal, upstream'e gore ahead/behind, "
                    "hazirlanmis/hazirlanmamis/izlenmeyen dosyalar ayri ayri, "
                    "cakismalar, stash sayisi, remote'lar, son etiket ve son "
                    "commit ayrintisi.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"},
         "max_changes": {"type": "integer",
                         "description": "Listelenecek azami dosya (vars. 100)."}},
      "required": ["repo"]}},
    {"name": "file_history",
     "description": "Bir dosyaya dokunan commit'ler. Varsayilan olarak "
                    "yeniden adlandirmalari izler (follow); with_stats ile "
                    "commit basina eklenen/silinen satir, with_totals ile "
                    "dosyanin toplam degisim hacmi doner.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "path": {"type": "string"},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N commit'i atla (sayfalama)."},
         "follow": {"type": "boolean",
                    "description": "Ad degisikliklerini izle (vars. true)."},
         "with_stats": {"type": "boolean",
                        "description": "Commit basina satir istatistigi."},
         "with_files": {"type": "boolean",
                        "description": "Commit basina degisen dosya listesi."},
         "with_totals": {"type": "boolean",
                         "description": "Toplam eklenen/silinen satir."},
         "date": {"type": "string",
                  "description": "Tarih bicimi: short (vars.), iso, relative."},
         **_HISTORY_FILTERS},
      "required": ["repo", "path"]}},
    {"name": "blame_lines",
     "description": "Satirlari en son kimin degistirdigi; commit, yazar, "
                    "tarih ve commit ozeti ile birlikte. whole_file ile tum "
                    "dosya, revision ile gecmis bir surum incelenebilir; "
                    "sonuc yazar basina satir dagilimini da dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "path": {"type": "string"},
         "start": {"type": "integer"}, "end": {"type": "integer"},
         "whole_file": {"type": "boolean",
                        "description": "Satir araligi yerine tum dosya."},
         "revision": {"type": "string",
                      "description": "Belirli bir commit/dal uzerinden blame."},
         "ignore_whitespace": {"type": "boolean",
                               "description": "Bosluk degisikliklerini yok say "
                                              "(vars. true)."}},
      "required": ["repo", "path"]}},
    {"name": "search_commits",
     "description": "Commit mesajlarinda (veya in_code=true ile kod "
                    "degisiminde) arama; tarih/yazar/yol filtreleri ve "
                    "with_stats/with_files ayrintisi ile. count+offset ile "
                    "sayfalanir (vars. 30 sonuc).",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "query": {"type": "string"},
         "in_code": {"type": "boolean"},
         "regex": {"type": "boolean",
                   "description": "Sorguyu duzenli ifade olarak yorumla."},
         "paths": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu yollara dokunan commit'ler."},
         "with_stats": {"type": "boolean"},
         "with_files": {"type": "boolean"},
         "date": {"type": "string"},
         "count": {"type": "integer",
                   "description": "Donecek max commit sayisi (vars. 30)."},
         "offset": {"type": "integer",
                    "description": "Ilk N eslesen commit'i atla (sayfalama)."},
         **_HISTORY_FILTERS},
      "required": ["repo", "query"]}},
    {"name": "branch_diff",
     "description": "Iki ref arasinda degisiklik: diffstat, dosya bazli "
                    "ekleme/silme sayilari, toplamlar, ahead/behind. "
                    "include_commits ile aradaki commit'ler, with_patch ile "
                    "(kesilmis) yama da doner.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "base": {"type": "string"},
         "head": {"type": "string"},
         "paths": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu yollari karsilastir."},
         "two_dot": {"type": "boolean",
                     "description": "base..head (vars. base...head)."},
         "include_commits": {"type": "boolean",
                             "description": "Aradaki commit'leri de dondur."},
         "commit_limit": {"type": "integer"},
         "with_patch": {"type": "boolean",
                        "description": "Ham yamayi da dondur (kesilir)."},
         "max_patch_chars": {"type": "integer",
                             "description": "Yama karakter siniri (vars. 20000)."}},
      "required": ["repo"]}},
    {"name": "hot_files",
     "description": "En sik degisen dosyalar (teknik borc/risk isareti). "
                    "by_churn=true ile degisiklik sayisi yerine degisen satir "
                    "hacmine gore siralar; tarih/yazar/yol filtreleri gecerli.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N dosyayi atla (sayfalama)."},
         "scan": {"type": "integer",
                  "description": "Taranacak commit sayisi (vars. 2000)."},
         "by_churn": {"type": "boolean",
                      "description": "Degisen satir hacmine gore sirala."},
         "paths": {"type": "array", "items": {"type": "string"}},
         **_HISTORY_FILTERS},
      "required": ["repo"]}},
    {"name": "contributors",
     "description": "Yazar basina commit sayisi (e-posta ile birlikte). "
                    "with_stats ile kisi basina eklenen/silinen satir, "
                    "since/until/paths ile donem ve alan sinirlandirilir.",
     "inputSchema": {"type": "object", "properties": {
         "repo": {"type": "string"}, "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N yazari atla (sayfalama)."},
         "with_stats": {"type": "boolean",
                        "description": "Eklenen/silinen satir sayilari."},
         "include_merges": {"type": "boolean"},
         "paths": {"type": "array", "items": {"type": "string"}},
         **_HISTORY_FILTERS},
      "required": ["repo"]}},
]

HANDLERS = {"repo_status": repo_status, "file_history": file_history,
            "blame_lines": blame_lines, "search_commits": search_commits,
            "branch_diff": branch_diff, "hot_files": hot_files,
            "contributors": contributors}
''' + _RPC_BOILERPLATE

# --- SQLite Power (stdlib sqlite3) ----------------------------------------
SQLITE_SERVER = r'''"""SQLite Power — kurulu SQLite MCP'sini guclendiren analiz araclari.

Salt-okunur, guvenli sorgulama: tablo/sema kesfi, ornek satir, tablo
istatistikleri, CSV disa aktarma. Yazma sorgulari reddedilir.
"""

import csv
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

SERVER_NAME = "sqlite-power"
TOOL_PREFIX = "sqlite_"
READ_ONLY_TOOLS = {
    "list_tables", "table_schema", "run_select", "table_stats", "sample_rows",
}


def _configured_databases():
    manifest_path = os.environ.get("MCP_POWER_TARGET_MANIFEST", "")
    try:
        with open(manifest_path, "r", encoding="utf-8-sig") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        return set()
    databases = set()
    for value in (manifest.get("install") or {}).get("args") or []:
        text = str(value).strip()
        if not text or text.startswith("-"):
            continue
        databases.add(os.path.normcase(os.path.realpath(os.path.abspath(text))))
    return databases


_CONFIGURED_DATABASES = _configured_databases()


def _authorized_db(db):
    path = os.path.realpath(os.path.abspath(os.path.expanduser(str(db))))
    if os.path.normcase(path) not in _CONFIGURED_DATABASES:
        raise PermissionError(
            "Veritabani hedef SQLite MCP yapilandirmasinda yok: " + path
        )
    return Path(path)


def _con(db):
    path = _authorized_db(db)
    if not path.is_file():
        raise FileNotFoundError("SQLite dosyasi bulunamadi: " + str(path))
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    con.execute("PRAGMA query_only=ON")
    return con


def _identifier(value):
    return '"' + str(value).replace('"', '""') + '"'


def _read_query(sql):
    statement = str(sql).strip()
    first = statement.split(None, 1)[0].lower() if statement else ""
    if first not in {"select", "with", "explain"}:
        raise RuntimeError("Yalniz SELECT/WITH/EXPLAIN sorgulari desteklenir.")
    return statement


def list_tables(a):
    con = _con(a["db"])
    try:
        types = ["table", "view"]
        if a.get("include_indexes"):
            types.append("index")
        if a.get("include_triggers"):
            types.append("trigger")
        placeholders = ",".join("?" for _ in types)
        rows = con.execute(
            "SELECT name, type, sql FROM sqlite_master "
            "WHERE type IN (" + placeholders + ") "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type, name",
            types).fetchall()
        pattern = str(a.get("pattern") or "").lower()
        objects = []
        for name, kind, ddl in rows:
            if pattern and pattern not in str(name).lower():
                continue
            item = {"name": name, "type": kind}
            if a.get("with_ddl"):
                item["sql"] = ddl
            if a.get("with_counts") and kind in ("table", "view"):
                # Envanteri tek cagrida anlamli kilan sey satir sayisidir;
                # eskiden bunun icin ayri bir tur daha cagri gerekiyordu.
                try:
                    item["rows"] = con.execute(
                        "SELECT COUNT(*) FROM " + _identifier(name)
                    ).fetchone()[0]
                except sqlite3.Error:
                    item["rows"] = None
            if a.get("with_columns", True) and kind in ("table", "view"):
                try:
                    item["column_count"] = len(con.execute(
                        "PRAGMA table_info(" + _identifier(name) + ")"
                    ).fetchall())
                except sqlite3.Error:
                    item["column_count"] = None
            objects.append(item)
        return {"objects": objects, "count": len(objects)}
    finally:
        con.close()


def table_schema(a):
    con = _con(a["db"])
    table = a["table"]
    try:
        cols = con.execute(
            "PRAGMA table_info(" + _identifier(table) + ")"
        ).fetchall()
        if not cols:
            raise RuntimeError("Tablo/view bulunamadi: " + str(table))
        result = {"table": table,
                  "columns": [{"name": c[1], "type": c[2],
                               "notnull": bool(c[3]), "default": c[4],
                               "pk": bool(c[5])}
                              for c in cols],
                  "primary_key": [c[1] for c in cols if c[5]]}
        # Sema demek sutun listesi demek degildir: iliskiler (FK), indeksler
        # ve DDL olmadan sorgu yazmak korlemesine olur.
        result["foreign_keys"] = [
            {"column": r[3], "references_table": r[2],
             "references_column": r[4], "on_update": r[5], "on_delete": r[6]}
            for r in con.execute(
                "PRAGMA foreign_key_list(" + _identifier(table) + ")"
            ).fetchall()
        ]
        indexes = []
        for r in con.execute(
                "PRAGMA index_list(" + _identifier(table) + ")").fetchall():
            index_name = r[1]
            index_cols = [c[2] for c in con.execute(
                "PRAGMA index_info(" + _identifier(index_name) + ")"
            ).fetchall()]
            indexes.append({"name": index_name, "unique": bool(r[2]),
                            "columns": index_cols})
        result["indexes"] = indexes
        ddl = con.execute(
            "SELECT sql FROM sqlite_master WHERE name = ?", (table,)
        ).fetchone()
        result["sql"] = ddl[0] if ddl else None
        try:
            result["row_count"] = con.execute(
                "SELECT COUNT(*) FROM " + _identifier(table)).fetchone()[0]
        except sqlite3.Error:
            result["row_count"] = None
        if a.get("with_column_stats"):
            stats = []
            for column in result["columns"]:
                quoted = _identifier(column["name"])
                try:
                    row = con.execute(
                        "SELECT COUNT(*) - COUNT(" + quoted + "), "
                        "COUNT(DISTINCT " + quoted + "), "
                        "MIN(" + quoted + "), MAX(" + quoted + ") FROM "
                        + _identifier(table)).fetchone()
                except sqlite3.Error:
                    continue
                stats.append({"column": column["name"], "nulls": row[0],
                              "distinct": row[1], "min": row[2],
                              "max": row[3]})
            result["column_stats"] = stats
        return result
    finally:
        con.close()


def _bind_params(a):
    """Kullanici parametrelerini guvenli baglama icin normalize et."""
    params = a.get("params")
    if params is None:
        return ()
    if isinstance(params, dict):
        return {str(k): v for k, v in params.items()}
    if isinstance(params, (list, tuple)):
        return tuple(params)
    return (params,)


def run_select(a):
    sql = _read_query(a["sql"])
    if a.get("explain") and not sql.lower().startswith("explain"):
        sql = "EXPLAIN QUERY PLAN " + sql
    con = _con(a["db"])
    try:
        limit = max(1, min(5000, _iget(a, "limit", 200)))
        offset = max(0, _iget(a, "offset", 0))
        cur = con.execute(sql, _bind_params(a))
        cols = [d[0] for d in cur.description] if cur.description else []
        # offset'i SQL'i degistirmeden imlecten atlayarak uygula (her SELECT
        # icin gecerli; kullanici sorgusu oldugu gibi calisir).
        remaining = offset
        while remaining > 0:
            batch = cur.fetchmany(min(1000, remaining))
            if not batch:
                break
            remaining -= len(batch)
        rows = cur.fetchmany(limit)
        more = cur.fetchone() is not None
        max_cell = max(0, _iget(a, "max_cell_chars", 0))

        def shape(value):
            if max_cell and isinstance(value, str) and len(value) > max_cell:
                return value[:max_cell] + "..."
            if isinstance(value, bytes):
                return "<" + str(len(value)) + " bayt ikili veri>"
            return value

        shaped = [[shape(v) for v in r] for r in rows]
        return {"columns": cols,
                "rows": ([dict(zip(cols, r)) for r in shaped]
                         if not a.get("as_arrays") else shaped),
                "count": len(rows), "offset": offset, "truncated": more}
    finally:
        con.close()


def table_stats(a):
    con = _con(a["db"])
    try:
        kinds = ["table"] + (["view"] if a.get("include_views") else [])
        placeholders = ",".join("?" for _ in kinds)
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type IN (" + placeholders
            + ") AND name NOT LIKE 'sqlite_%' ORDER BY name",
            kinds).fetchall()]
        wanted = {str(t).lower() for t in (a.get("tables") or [])}
        if wanted:
            names = [n for n in names if str(n).lower() in wanted]
        out = []
        for n in names:
            try:
                count = con.execute(
                    "SELECT COUNT(*) FROM " + _identifier(n)
                ).fetchone()[0]
            except sqlite3.Error:
                continue
            row = {"table": n, "rows": count}
            columns = con.execute(
                "PRAGMA table_info(" + _identifier(n) + ")").fetchall()
            row["columns"] = len(columns)
            if a.get("with_size"):
                # Yaklasik veri hacmi: hangi tablonun agir oldugunu satir
                # sayisi tek basina soylemez.
                expression = " + ".join(
                    "COALESCE(LENGTH(" + _identifier(c[1]) + "),0)"
                    for c in columns) or "0"
                try:
                    row["approx_bytes"] = con.execute(
                        "SELECT SUM(" + expression + ") FROM " + _identifier(n)
                    ).fetchone()[0] or 0
                except sqlite3.Error:
                    row["approx_bytes"] = None
            out.append(row)
        order = str(a.get("order_by") or "name").lower()
        if order == "rows":
            out.sort(key=lambda item: item["rows"], reverse=True)
        elif order == "size":
            out.sort(key=lambda item: item.get("approx_bytes") or 0,
                     reverse=True)
        return {"tables": out, "count": len(out),
                "total_rows": sum(item["rows"] for item in out)}
    finally:
        con.close()


def sample_rows(a):
    con = _con(a["db"])
    try:
        n = max(1, min(1000, _iget(a, "limit", 10)))
        offset = max(0, _iget(a, "offset", 0))
        columns = a.get("columns") or []
        if isinstance(columns, str):
            columns = [columns]
        selection = (", ".join(_identifier(c) for c in columns)
                     if columns else "*")
        sql = "SELECT " + selection + " FROM " + _identifier(a["table"])
        params = []
        where = str(a.get("where") or "").strip()
        if where:
            # Kosul metni kullanicidan gelir; baglanti SALT-OKUNUR acilir ve
            # yalniz WHERE parcasina izin verilir (noktali virgulle ikinci
            # ifade eklenemez).
            if ";" in where:
                raise RuntimeError("where kosulunda ';' kullanilamaz.")
            sql += " WHERE " + where
            bound = _bind_params(a)
            if isinstance(bound, dict):
                raise RuntimeError(
                    "sample_rows icin params dizi olmali (? yer tutucusu).")
            params.extend(bound)
        order_by = str(a.get("order_by") or "").strip()
        if a.get("random"):
            sql += " ORDER BY RANDOM()"
        elif order_by:
            if ";" in order_by:
                raise RuntimeError("order_by icinde ';' kullanilamaz.")
            sql += " ORDER BY " + order_by
        sql += " LIMIT ? OFFSET ?"
        params.extend([n, offset])
        cur = con.execute(sql, params)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return {"table": a["table"], "columns": cols, "offset": offset,
                "count": len(rows), "sql": sql,
                "rows": [dict(zip(cols, r)) for r in rows]}
    finally:
        con.close()


def export_csv(a):
    con = _con(a["db"])
    try:
        if not a.get("sql") and not a.get("table"):
            raise RuntimeError("CSV aktarimi icin table veya sql gerekli.")
        sql = (
            _read_query(a["sql"]) if a.get("sql")
            else "SELECT * FROM " + _identifier(a["table"])
        )
        limit = max(0, _iget(a, "limit", 0))     # 0 = tumu
        cur = con.execute(sql, _bind_params(a))
        cols = [d[0] for d in cur.description]
        path = os.path.abspath(a["path"])
        if os.path.exists(path) and not a.get("overwrite", True):
            raise RuntimeError("Dosya zaten var: " + path)
        delimiter = str(a.get("delimiter") or ",")[:1] or ","
        encoding = str(a.get("encoding") or "utf-8")
        fd, temporary = tempfile.mkstemp(
            prefix="mcp-sqlite-", suffix=".csv"
        )
        preview = []
        try:
            with os.fdopen(fd, "w", newline="", encoding=encoding,
                           errors="replace") as fh:
                w = csv.writer(fh, delimiter=delimiter)
                if a.get("header", True):
                    w.writerow(cols)
                n = 0
                for row in cur:
                    w.writerow(row)
                    if len(preview) < 5:
                        preview.append(dict(zip(cols, row)))
                    n += 1
                    if limit and n >= limit:
                        break
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            shutil.copyfile(temporary, path)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
        # Onizleme: aktarimin dogru veriyi yazdigini dosyayi ayrica okumadan
        # dogrulayabilmek icin ilk satirlar geri donulur.
        return {"path": path, "rows": n, "columns": cols,
                "bytes": os.path.getsize(path), "preview": preview}
    finally:
        con.close()


TOOLS = [
    {"name": "list_tables",
     "description": "Tablo/view envanteri: sutun sayisi, istege bagli satir "
                    "sayisi (with_counts), DDL (with_ddl), indeks ve "
                    "trigger'lar; pattern ile ad filtresi.",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"},
         "pattern": {"type": "string",
                     "description": "Ad icinde gecen metin filtresi."},
         "with_counts": {"type": "boolean",
                         "description": "Her nesnenin satir sayisini da al."},
         "with_ddl": {"type": "boolean", "description": "CREATE ifadesi."},
         "with_columns": {"type": "boolean",
                          "description": "Sutun sayisi (vars. true)."},
         "include_indexes": {"type": "boolean"},
         "include_triggers": {"type": "boolean"}},
      "required": ["db"]}},
    {"name": "table_schema",
     "description": "Tam sema: sutunlar (tip, notnull, varsayilan, PK), "
                    "yabanci anahtarlar, indeksler, CREATE ifadesi ve satir "
                    "sayisi. with_column_stats ile sutun basina null/distinct/"
                    "min/max profili.",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"}, "table": {"type": "string"},
         "with_column_stats": {"type": "boolean",
                               "description": "Sutun profili de cikar."}},
      "required": ["db", "table"]}},
    {"name": "run_select",
     "description": "Salt-okunur SELECT/WITH/EXPLAIN calistirir (yazma "
                    "reddedilir); limit+offset ile sayfalanir. params ile "
                    "guvenli parametre baglama, explain=true ile sorgu plani, "
                    "max_cell_chars ile uzun hucre kirpma.",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"}, "sql": {"type": "string"},
         "params": {"description": "? veya :ad yer tutuculari icin dizi/nesne."},
         "explain": {"type": "boolean",
                     "description": "Sorguyu calistirmadan planini goster."},
         "as_arrays": {"type": "boolean",
                       "description": "Satirlari nesne yerine dizi dondur."},
         "max_cell_chars": {"type": "integer",
                            "description": "Uzun metin hucrelerini kirp."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N satiri atla (sayfalama)."}},
      "required": ["db", "sql"]}},
    {"name": "table_stats",
     "description": "Tablo basina satir ve sutun sayisi; with_size ile "
                    "yaklasik veri hacmi, order_by=rows|size ile siralama, "
                    "tables ile secili tablolar.",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"},
         "tables": {"type": "array", "items": {"type": "string"}},
         "with_size": {"type": "boolean"},
         "include_views": {"type": "boolean"},
         "order_by": {"type": "string",
                      "description": "name (vars.), rows veya size."}},
      "required": ["db"]}},
    {"name": "sample_rows",
     "description": "Bir tablodan ornek satirlar; where/order_by/columns ile "
                    "daraltilir, random=true ile rastgele ornekleme yapar "
                    "(limit+offset ile sayfalanir).",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"}, "table": {"type": "string"},
         "columns": {"type": "array", "items": {"type": "string"},
                     "description": "Yalniz bu sutunlar."},
         "where": {"type": "string",
                   "description": "WHERE kosulu (? yer tutuculari + params)."},
         "params": {"type": "array",
                    "description": "where icindeki ? degerleri."},
         "order_by": {"type": "string"},
         "random": {"type": "boolean",
                    "description": "Rastgele satir ornekle."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N satiri atla (sayfalama)."}},
      "required": ["db", "table"]}},
    {"name": "export_csv",
     "description": "Tabloyu/sorguyu CSV'ye aktarir; ayrac, kodlama, baslik, "
                    "satir siniri ve uzerine yazma denetimi ile. Sonuc ilk "
                    "satirlarin onizlemesini ve dosya boyutunu dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "db": {"type": "string"}, "table": {"type": "string"},
         "sql": {"type": "string"}, "path": {"type": "string"},
         "params": {"description": "sql icindeki yer tutucu degerleri."},
         "limit": {"type": "integer",
                   "description": "Azami satir (0 = tumu)."},
         "delimiter": {"type": "string", "description": "Vars. ','"},
         "encoding": {"type": "string", "description": "Vars. utf-8"},
         "header": {"type": "boolean", "description": "Basligi yaz (vars.)."},
         "overwrite": {"type": "boolean",
                       "description": "Var olan dosyanin uzerine yaz "
                                      "(vars. true)."}},
      "required": ["db", "path"]}},
]

HANDLERS = {"list_tables": list_tables, "table_schema": table_schema,
            "run_select": run_select, "table_stats": table_stats,
            "sample_rows": sample_rows, "export_csv": export_csv}
''' + _RPC_BOILERPLATE

# --- Web Power (stdlib urllib) --------------------------------------------
WEB_SERVER = r'''"""Web Power — kurulu Fetch MCP'sini guclendiren web araclari.

HTTP istek calistirma (her metod), JSON API cagrisi, baglanti/metin
cikarma, URL durumu ve boyut sinirli dosya indirme.
"""

import base64
import gzip
import hashlib
import html as _html
import io
import json
import os
import re as _re
import shutil
import ssl
import sys
import tempfile
import time as _time
import urllib.error
import urllib.parse
import urllib.request
import zlib

SERVER_NAME = "web-power"
TOOL_PREFIX = "web_"
READ_ONLY_TOOLS = {
    "fetch_json", "url_status", "extract_links", "extract_text",
}
DESTRUCTIVE_TOOLS = {"http_request"}
OPEN_WORLD_TOOLS = {
    "http_request", "fetch_json", "url_status", "extract_links",
    "extract_text", "download_file",
}
_UA = {"User-Agent": "mcp-web-power/1.0"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _with_params(url, params):
    if not params:
        return url
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    for key, value in (params.items() if isinstance(params, dict)
                       else params):
        query.append((str(key), str(value)))
    return urllib.parse.urlunsplit(
        parts._replace(query=urllib.parse.urlencode(query)))


def _auth_headers(a, headers):
    """bearer/basic_auth kisayollarini Authorization basligina cevir."""
    if a.get("bearer"):
        headers.setdefault("Authorization", "Bearer " + str(a["bearer"]))
    basic = a.get("basic_auth")
    if basic:
        if isinstance(basic, dict):
            pair = str(basic.get("user", "")) + ":" + str(basic.get("password", ""))
        else:
            pair = str(basic)
        token = base64.b64encode(pair.encode("utf-8")).decode("ascii")
        headers.setdefault("Authorization", "Basic " + token)
    return headers


def _decode_body(resp, raw):
    """gzip/deflate govdeleri coz — aksi halde metin bozuk gorunuyordu.

    max_bytes ile KISMI okunan sikistirilmis govde, tek seferlik cozucude
    "stream sonuna ulasilmadi" hatasi verip tum cagriyi cokertiyordu; artik
    akis cozucusuyle eldeki kadari cozulur."""
    encoding = (resp.headers.get("Content-Encoding") or "").lower()
    if not raw or ("gzip" not in encoding and "deflate" not in encoding):
        return raw
    wbits = (16 + zlib.MAX_WBITS) if "gzip" in encoding else -zlib.MAX_WBITS
    try:
        return zlib.decompressobj(wbits).decompress(raw)
    except zlib.error:
        try:
            return zlib.decompressobj(zlib.MAX_WBITS).decompress(raw)
        except zlib.error:
            return raw


def _charset(resp, default="utf-8"):
    content_type = resp.headers.get("Content-Type", "")
    match = _re.search(r"charset=([\w\-]+)", content_type, _re.I)
    return match.group(1) if match else default


def _open(url, method=None, headers=None, data=None, timeout=30,
          insecure_tls=False, follow_redirects=True, retries=0,
          retry_delay=1.0):
    handlers = []
    if insecure_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    if not follow_redirects:
        handlers.append(_NoRedirect())
    opener = (urllib.request.build_opener(*handlers) if handlers
              else urllib.request.build_opener())
    request = urllib.request.Request(
        url, method=method, data=data,
        headers={**_UA, "Accept-Encoding": "gzip, deflate",
                 **(headers or {})})
    attempts = max(0, min(5, int(retries))) + 1
    last = None
    for attempt in range(attempts):
        try:
            return opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            # 4xx/5xx bir CEVAPTIR: yutup istisna atmak yerine cagirana ver;
            # yalniz 429/5xx yeniden denenir.
            if exc.code in (429, 500, 502, 503, 504) and attempt < attempts - 1:
                last = exc
                _time.sleep(retry_delay * (attempt + 1))
                continue
            return exc
        except (urllib.error.URLError, OSError) as exc:
            last = exc
            if attempt < attempts - 1:
                _time.sleep(retry_delay * (attempt + 1))
                continue
            raise
    raise last if last else RuntimeError("Istek basarisiz")


def _request_options(a, default_timeout=30):
    return {
        "timeout": max(1, min(600, _iget(a, "timeout", default_timeout))),
        "insecure_tls": bool(a.get("insecure_tls", False)),
        "follow_redirects": bool(a.get("follow_redirects", True)),
        "retries": max(0, min(5, _iget(a, "retries", 0))),
    }


def http_request(a):
    url = _with_params(a["url"], a.get("params"))
    method = (a.get("method") or "GET").upper()
    headers = _auth_headers(a, dict(a.get("headers") or {}))
    body = a.get("body")
    data = None
    if a.get("json") is not None:
        data = json.dumps(a["json"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif a.get("form") is not None:
        data = urllib.parse.urlencode(a["form"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif body is not None:
        data = body.encode("utf-8")
    limit = max(1, min(20_000_000, _iget(a, "max_bytes", 2_000_000)))
    started = _time.time()
    resp = _open(url, method, headers, data, **_request_options(a))
    raw = _decode_body(resp, resp.read(limit + 1))
    text = raw[:limit].decode(_charset(resp), "replace")
    result = {"status": getattr(resp, "status", None) or resp.getcode(),
              "final_url": resp.url,
              "headers": dict(resp.headers.items()),
              "elapsed_ms": round((_time.time() - started) * 1000, 1),
              "body": text,
              "truncated": len(raw) > limit}
    if "json" in (resp.headers.get("Content-Type") or "").lower():
        try:
            result["json"] = json.loads(text)
        except ValueError:
            pass
    return result


def fetch_json(a):
    url = _with_params(a["url"], a.get("params"))
    headers = _auth_headers(a, dict(a.get("headers") or {}))
    headers.setdefault("Accept", "application/json")
    data = None
    method = (a.get("method") or "GET").upper()
    if a.get("json") is not None:
        data = json.dumps(a["json"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
        method = (a.get("method") or "POST").upper()
    resp = _open(url, method=method, headers=headers, data=data,
                 **_request_options(a))
    limit = max(1, min(20_000_000, _iget(a, "max_bytes", 5_000_000)))
    raw = _decode_body(resp, resp.read(limit + 1))
    if len(raw) > limit:
        raise RuntimeError("JSON yaniti boyut sinirini asti.")
    payload = json.loads(raw.decode(_charset(resp), "replace"))
    status = getattr(resp, "status", None) or resp.getcode()
    # path: iri yanitlarda ilgili dali secip baglami sismeden dondur
    # (or. "data.items.0.name").
    selector = str(a.get("path") or "").strip()
    if selector:
        node = payload
        for part in [p for p in selector.split(".") if p]:
            if isinstance(node, list):
                try:
                    node = node[int(part)]
                except (ValueError, IndexError):
                    raise RuntimeError("path bulunamadi: " + selector)
            elif isinstance(node, dict) and part in node:
                node = node[part]
            else:
                raise RuntimeError("path bulunamadi: " + selector)
        return {"status": status, "path": selector, "json": node}
    return {"status": status, "json": payload}


def url_status(a):
    started = _time.time()
    options = _request_options(a, default_timeout=15)
    try:
        resp = _open(a["url"], method="HEAD", **options)
    except (urllib.error.URLError, OSError):
        resp = _open(a["url"], method="GET", **options)
    status = getattr(resp, "status", None) or resp.getcode()
    if status in (405, 501):            # HEAD desteklenmiyorsa GET'e dus
        resp = _open(a["url"], method="GET", **options)
        status = getattr(resp, "status", None) or resp.getcode()
    return {"status": status, "final_url": resp.url,
            "redirected": resp.url != a["url"],
            "elapsed_ms": round((_time.time() - started) * 1000, 1),
            "content_type": resp.headers.get("Content-Type", ""),
            "content_length": resp.headers.get("Content-Length", ""),
            "server": resp.headers.get("Server", ""),
            "last_modified": resp.headers.get("Last-Modified", "")}


def _fetch_html(a, max_bytes=3_000_000):
    resp = _open(_with_params(a["url"], a.get("params")),
                 headers=_auth_headers(a, dict(a.get("headers") or {})),
                 **_request_options(a))
    raw = _decode_body(resp, resp.read(max_bytes))
    return resp, raw.decode(_charset(resp), "replace")


def extract_links(a):
    resp, html = _fetch_html(a)
    base = resp.url
    pairs = _re.findall(
        r'(?is)<a\b[^>]*href=["\']([^"\'>]+)["\'][^>]*>(.*?)</a>', html)
    if not pairs:
        pairs = [(href, "") for href in
                 _re.findall(r'href=["\']([^"\'>]+)', html)]
    base_host = urllib.parse.urlsplit(base).netloc
    seen = {}
    for href, label in pairs:
        href = _html.unescape(href.strip())
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        # Goreli baglantilari MUTLAK yap: eskiden yalniz http(s) ile baslayan
        # href'ler bulunuyordu, site ici baglantilarin cogu kaciyordu.
        absolute = urllib.parse.urljoin(base, href)
        if not absolute.startswith(("http://", "https://")):
            continue
        internal = urllib.parse.urlsplit(absolute).netloc == base_host
        if a.get("internal_only") and not internal:
            continue
        if a.get("external_only") and internal:
            continue
        pattern = str(a.get("pattern") or "")
        if pattern and not _re.search(pattern, absolute, _re.I):
            continue
        if absolute not in seen:
            text = _re.sub(r"(?s)<[^>]+>", " ", label)
            seen[absolute] = {
                "url": absolute, "internal": internal,
                "text": _re.sub(r"\s+", " ", _html.unescape(text)).strip()[:200],
            }
    uniq = list(seen.values())
    limit = max(1, min(5000, _iget(a, "limit", 300)))
    offset = max(0, _iget(a, "offset", 0))
    window = uniq[offset:offset + limit]
    return {"url": base, "count": len(window), "offset": offset,
            "total": len(uniq),
            "links": ([item["url"] for item in window]
                      if not a.get("with_text", True) else window),
            "truncated": offset + limit < len(uniq)}


def extract_text(a):
    resp, html = _fetch_html(a)
    title = _re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    description = _re.search(
        r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)',
        html)
    html = _re.sub(r"(?is)<(script|style|noscript|template)[^>]*>.*?</\1>",
                   " ", html)
    if a.get("preserve_lines", True):
        # Blok etiketleri satir sonuna cevir: paragraf yapisi korunsun.
        html = _re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h[1-6])[^>]*>", "\n", html)
    text = _re.sub(r"(?s)<[^>]+>", " ", html)
    text = _html.unescape(text)          # &amp; &#39; vb. DOGRU cozulur
    if a.get("preserve_lines", True):
        text = _re.sub(r"[ \t\f\v]+", " ", text)
        text = _re.sub(r"\s*\n\s*", "\n", text)
        text = _re.sub(r"\n{3,}", "\n\n", text).strip()
    else:
        text = _re.sub(r"\s+", " ", text).strip()
    limit = max(1, min(1_000_000, _iget(a, "max_chars", 8000)))
    offset = max(0, _iget(a, "offset", 0))
    chunk = text[offset:offset + limit]
    return {"url": resp.url, "text": chunk, "offset": offset,
            "title": _html.unescape(title.group(1)).strip() if title else None,
            "description": (_html.unescape(description.group(1)).strip()
                            if description else None),
            "total_chars": len(text),
            "truncated": offset + limit < len(text)}


def download_file(a):
    resp = _open(_with_params(a["url"], a.get("params")),
                 headers=_auth_headers(a, dict(a.get("headers") or {})),
                 **_request_options(a, default_timeout=120))
    path = os.path.abspath(a["path"])
    if os.path.isdir(path):
        # Hedef klasorse dosya adini URL'den (ya da Content-Disposition'dan) al.
        name = ""
        disposition = resp.headers.get("Content-Disposition", "")
        match = _re.search(r'filename="?([^";]+)', disposition)
        if match:
            name = match.group(1)
        if not name:
            name = os.path.basename(
                urllib.parse.urlsplit(resp.url).path) or "download.bin"
        path = os.path.join(path, name)
    if os.path.exists(path) and not a.get("overwrite", True):
        raise RuntimeError("Dosya zaten var: " + path)
    limit = max(1, min(
        2_000_000_000, _iget(a, "max_bytes", 100_000_000)
    ))
    total = 0
    digest = hashlib.sha256()
    started = _time.time()
    fd, temporary = tempfile.mkstemp(prefix="mcp-web-download-", suffix=".tmp")
    os.close(fd)
    try:
        with open(temporary, "wb") as fh:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise RuntimeError("Indirme boyut sinirini asti.")
                digest.update(chunk)
                fh.write(chunk)
        expected = str(a.get("expected_sha256") or "").lower().strip()
        if expected and digest.hexdigest() != expected:
            raise RuntimeError(
                "SHA-256 dogrulamasi basarisiz: beklenen " + expected
                + ", bulunan " + digest.hexdigest())
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        shutil.copyfile(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    elapsed = max(0.001, _time.time() - started)
    return {"path": path, "bytes": total, "sha256": digest.hexdigest(),
            "source_url": resp.url,
            "content_type": resp.headers.get("Content-Type", ""),
            "elapsed_ms": round(elapsed * 1000, 1),
            "bytes_per_second": int(total / elapsed)}


_NET_OPTIONS = {
    "timeout": {"type": "integer", "description": "Saniye (vars. 30)."},
    "retries": {"type": "integer",
                "description": "Ag hatasi/429/5xx'te yeniden deneme (0-5)."},
    "follow_redirects": {"type": "boolean",
                         "description": "Yonlendirmeleri izle (vars. true)."},
    "insecure_tls": {"type": "boolean"},
    "params": {"type": "object",
               "description": "URL'e eklenecek sorgu parametreleri."},
    "headers": {"type": "object"},
    "bearer": {"type": "string", "description": "Authorization: Bearer <token>"},
    "basic_auth": {"type": "object",
                   "description": "{user, password} — Basic yetkilendirme."},
}

TOOLS = [
    {"name": "http_request",
     "description": "Herhangi bir HTTP istegi (GET/POST/PUT/DELETE...). "
                    "Durum, baslikler, son adres, sure ve govde doner; JSON "
                    "yanitlar ayrica cozulur. Hata kodlari (4xx/5xx) istisna "
                    "degil CEVAP olarak donulur; form/json govde, kimlik "
                    "dogrulama, yeniden deneme desteklenir.",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"}, "method": {"type": "string"},
         "body": {"type": "string"},
         "json": {"description": "JSON govde (Content-Type otomatik)."},
         "form": {"type": "object",
                  "description": "form-urlencoded govde."},
         "max_bytes": {"type": "integer"},
         **_NET_OPTIONS}, "required": ["url"]}},
    {"name": "fetch_json",
     "description": "Bir JSON API'sini cagirir (GET ya da json govdesiyle "
                    "POST) ve cozulmus JSON doner. path ile yanitin yalniz "
                    "bir dali secilebilir (or. 'data.items.0.name').",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"}, "method": {"type": "string"},
         "json": {"description": "Govde verilirse vars. metod POST."},
         "path": {"type": "string",
                  "description": "Yanittan secilecek nokta yolu."},
         "max_bytes": {"type": "integer"},
         **_NET_OPTIONS},
      "required": ["url"]}},
    {"name": "url_status",
     "description": "URL durum kodu, son adres, yonlendirme bilgisi, yanit "
                    "suresi, icerik tipi/boyutu, sunucu ve son degisiklik "
                    "basliklari (once HEAD, gerekirse GET).",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"}, **_NET_OPTIONS}, "required": ["url"]}},
    {"name": "extract_links",
     "description": "Sayfadaki baglantilari cikarir: goreli adresler mutlak "
                    "hale getirilir, baglanti METNI de doner, ic/dis ayrimi "
                    "ve desen filtresi uygulanabilir (offset ile sayfalanir).",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"},
         "internal_only": {"type": "boolean",
                           "description": "Yalniz ayni alan adi."},
         "external_only": {"type": "boolean",
                           "description": "Yalniz dis baglantilar."},
         "pattern": {"type": "string",
                     "description": "URL'de aranacak regex."},
         "with_text": {"type": "boolean",
                       "description": "Baglanti metnini de dondur (vars. true)."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N baglantiyi atla (sayfalama)."},
         **_NET_OPTIONS}, "required": ["url"]}},
    {"name": "extract_text",
     "description": "Sayfayi okunabilir duz metne indirger: HTML varliklari "
                    "cozulur, paragraf yapisi korunur, sayfa basligi ve "
                    "aciklamasi ayrica doner (offset+max_chars ile sayfalanir).",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"}, "max_chars": {"type": "integer"},
         "preserve_lines": {"type": "boolean",
                            "description": "Satir/paragraf yapisini koru "
                                           "(vars. true)."},
         "offset": {"type": "integer",
                    "description": "Metnin ilk N karakterini atla (sayfalama)."},
         **_NET_OPTIONS},
      "required": ["url"]}},
    {"name": "download_file",
     "description": "Bir URL'i yerel dosyaya indirir. path klasor ise dosya "
                    "adi URL/Content-Disposition'dan alinir; SHA-256 hesaplar "
                    "ve expected_sha256 ile dogrular, hiz/sure bilgisi doner.",
     "inputSchema": {"type": "object", "properties": {
         "url": {"type": "string"}, "path": {"type": "string"},
         "max_bytes": {"type": "integer"},
         "overwrite": {"type": "boolean",
                       "description": "Var olan dosyanin uzerine yaz (vars.)."},
         "expected_sha256": {"type": "string",
                             "description": "Indirilen icerigin dogrulanmasi."},
         **_NET_OPTIONS},
      "required": ["url", "path"]}},
]

HANDLERS = {"http_request": http_request, "fetch_json": fetch_json,
            "url_status": url_status, "extract_links": extract_links,
            "extract_text": extract_text, "download_file": download_file}
''' + _RPC_BOILERPLATE

# --- System Power (stdlib + subprocess) -----------------------------------
SYSTEM_SERVER = r'''"""System Power — kurulu Windows-MCP'yi guclendiren sistem araclari.

Salt-okunur sistem gozlemi: sistem bilgisi, surec listesi, disk kullanimi,
dinlenen portlar, ortam degiskenleri. Yikici islem yoktur.
"""

import json
import os
import platform
import shutil
import sys
''' + _SUBPROC_HELPER + r'''
SERVER_NAME = "system-power"
TOOL_PREFIX = "system_"
READ_ONLY_TOOLS = {
    "system_info", "process_list", "disk_usage", "listening_ports", "env_get",
}


def _memory_status():
    """Toplam/bos RAM — bagimliliksiz (Windows: ctypes, POSIX: /proc)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = _MemStatus()
            status.dwLength = ctypes.sizeof(_MemStatus)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(
                    ctypes.byref(status)):
                return {}
            return {"total_mb": round(status.ullTotalPhys / 1048576),
                    "available_mb": round(status.ullAvailPhys / 1048576),
                    "used_percent": status.dwMemoryLoad}
        values = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                values[key.strip()] = int(rest.split()[0]) // 1024
        total = values.get("MemTotal", 0)
        available = values.get("MemAvailable", 0)
        return {"total_mb": total, "available_mb": available,
                "used_percent": (round(100 * (total - available) / total)
                                 if total else None)}
    except Exception:
        return {}


def _uptime_seconds():
    try:
        if sys.platform == "win32":
            import ctypes
            return int(ctypes.windll.kernel32.GetTickCount64() / 1000)
        with open("/proc/uptime", "r", encoding="utf-8") as fh:
            return int(float(fh.read().split()[0]))
    except Exception:
        return None


def system_info(a):
    import getpass
    import time as _time
    uptime = _uptime_seconds()
    info = {"os": platform.platform(), "machine": platform.machine(),
            "architecture": platform.architecture()[0],
            "processor": platform.processor(),
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "hostname": platform.node(),
            "cpu_count": os.cpu_count(),
            "cwd": os.getcwd(),
            "local_time": _time.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": _time.tzname[0] if _time.tzname else None,
            "uptime_seconds": uptime,
            "uptime_human": (None if uptime is None else
                             f"{uptime // 86400}g {uptime % 86400 // 3600}s "
                             f"{uptime % 3600 // 60}dk")}
    try:
        info["user"] = getpass.getuser()
    except Exception:
        info["user"] = os.environ.get("USERNAME") or os.environ.get("USER")
    memory = _memory_status()
    if memory:
        info["memory"] = memory
    return info


def _memory_kb(text):
    """'12.345 K' / '12,345 K' / '%mem' degerini sayiya cevir."""
    digits = "".join(ch for ch in str(text) if ch.isdigit())
    return int(digits) if digits else 0


def process_list(a):
    limit = max(1, min(5000, _iget(a, "limit", 40)))
    offset = max(0, _iget(a, "offset", 0))
    name_filter = str(a.get("name") or "").lower()
    pid_filter = str(a.get("pid") or "").strip()
    min_mb = max(0, _iget(a, "min_memory_mb", 0))
    rows = []
    if sys.platform == "win32":
        import csv
        import io
        code, out, _ = _run(["tasklist", "/FO", "CSV", "/NH"])
        for r in csv.reader(io.StringIO(out)):
            if len(r) >= 5:
                kb = _memory_kb(r[4])
                rows.append({"name": r[0], "pid": r[1], "memory": r[4],
                             "memory_mb": round(kb / 1024, 1),
                             "session": r[2] if len(r) > 2 else ""})
    else:
        code, out, _ = _run(["ps", "-eo", "pid,comm,%mem,rss",
                             "--sort=-%mem"])
        for ln in out.splitlines()[1:]:
            parts = ln.split(None, 3)
            if len(parts) >= 3:
                rss = _memory_kb(parts[3]) if len(parts) > 3 else 0
                rows.append({"pid": parts[0], "name": parts[1],
                             "memory": parts[2],
                             "memory_mb": round(rss / 1024, 1)})
    if name_filter:
        rows = [r for r in rows if name_filter in str(r["name"]).lower()]
    if pid_filter:
        rows = [r for r in rows if str(r["pid"]) == pid_filter]
    if min_mb:
        rows = [r for r in rows if (r.get("memory_mb") or 0) >= min_mb]
    # Bellege gore siralama varsayilan: "hangi surec makineyi yiyor"
    # sorusu, alfabetik listeden cok daha sik sorulur.
    if str(a.get("sort") or "memory").lower() == "memory":
        rows.sort(key=lambda r: r.get("memory_mb") or 0, reverse=True)
    elif str(a.get("sort")).lower() == "name":
        rows.sort(key=lambda r: str(r["name"]).lower())
    window = rows[offset:offset + limit]
    return {"processes": window, "count": len(window), "offset": offset,
            "total": len(rows), "truncated": offset + limit < len(rows),
            "total_memory_mb": round(
                sum(r.get("memory_mb") or 0 for r in rows), 1)}


def _disk_entry(root):
    usage = shutil.disk_usage(root)
    return {"drive": root,
            "total_gb": round(usage.total / 1e9, 1),
            "used_gb": round(usage.used / 1e9, 1),
            "free_gb": round(usage.free / 1e9, 1),
            "used_percent": (round(100 * usage.used / usage.total, 1)
                             if usage.total else None)}


def disk_usage(a):
    if a.get("path"):
        # Belirli bir yolun bagli oldugu birim: "bu klasor icin yer var mi?"
        return {"disks": [_disk_entry(os.path.abspath(a["path"]))]}
    drives = []
    if sys.platform == "win32":
        import string
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(root):
                try:
                    drives.append(_disk_entry(root))
                except OSError:
                    continue
    else:
        drives.append(_disk_entry("/"))
    if a.get("min_free_gb") is not None:
        threshold = float(a["min_free_gb"])
        drives = [d for d in drives if d["free_gb"] < threshold]
    return {"disks": drives, "count": len(drives),
            "total_free_gb": round(sum(d["free_gb"] for d in drives), 1)}


def _process_names():
    names = {}
    if sys.platform != "win32":
        return names
    import csv
    import io
    code, out, _ = _run(["tasklist", "/FO", "CSV", "/NH"])
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2:
            names[row[1]] = row[0]
    return names


def listening_ports(a):
    if sys.platform == "win32":
        code, out, _ = _run(["netstat", "-ano", "-p", "TCP"])
    else:
        code, out, _ = _run(["netstat", "-tlnp"])
    port_filter = str(a.get("port") or "").strip()
    names = _process_names() if a.get("with_process", True) else {}
    rows = []
    for line in out.splitlines():
        if "LISTEN" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        # Ham netstat satiri yerine YAPILI kayit: adres/port/pid/surec adi
        # ayri alanlar olarak doner, AI'in metin ayristirmasi gerekmez.
        local = parts[1]
        port = local.rsplit(":", 1)[-1]
        pid = parts[-1] if parts[-1].isdigit() else ""
        entry = {"protocol": parts[0], "local_address": local, "port": port,
                 "pid": pid, "raw": line.strip()}
        if pid and pid in names:
            entry["process"] = names[pid]
        if port_filter and port != port_filter:
            continue
        rows.append(entry)
    limit = max(1, min(2000, _iget(a, "limit", 200)))
    offset = max(0, _iget(a, "offset", 0))
    window = rows[offset:offset + limit]
    return {"listening": window, "count": len(window), "offset": offset,
            "total": len(rows), "truncated": offset + limit < len(rows)}


def env_get(a):
    pref = (a.get("prefix") or "").upper()
    contains = (a.get("contains") or "").upper()
    wanted = {str(n).upper() for n in (a.get("names") or [])}
    data = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if pref and not upper.startswith(pref):
            continue
        if contains and contains not in upper:
            continue
        if wanted and upper not in wanted:
            continue
        data[key] = value
    # gizli olabilecek degerleri maskele
    masked = []
    for k in list(data):
        if any(s in k.upper() for s in (
                "KEY", "TOKEN", "SECRET", "PASS", "CREDENTIAL",
                "AUTH", "COOKIE", "DATABASE_URL", "CONNECTION_STRING")):
            data[k] = "***"
            masked.append(k)
    ordered = {k: data[k] for k in sorted(data)}
    result = {"env": ordered, "count": len(ordered), "masked": masked}
    if a.get("split_path", True) and "PATH" in ordered:
        # PATH tek satirda okunmaz; parcalanmis hali gercekten kullanilabilir.
        result["path_entries"] = [p for p in ordered["PATH"].split(os.pathsep)
                                  if p]
    return result


TOOLS = [
    {"name": "system_info",
     "description": "Isletim sistemi, mimari, islemci, kullanici, yerel saat "
                    "ve saat dilimi, calisma suresi (uptime) ve RAM "
                    "kullanimi.",
     "inputSchema": {"type": "object", "properties": {}, "required": []}},
    {"name": "process_list",
     "description": "Calisan surecler; varsayilan olarak BELLEGE gore "
                    "siralanir ve MB cinsinden sayisal deger doner. name/pid "
                    "ile filtrelenir, min_memory_mb ile esik uygulanir "
                    "(offset ile sayfalanir).",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Ad icinde gecen metin."},
         "pid": {"type": "string"},
         "min_memory_mb": {"type": "integer"},
         "sort": {"type": "string",
                  "description": "memory (vars.) veya name."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N sureci atla (sayfalama)."}},
      "required": []}},
    {"name": "disk_usage",
     "description": "Suruculerin disk kullanimi (doluluk yuzdesiyle). path "
                    "verilirse o yolun bagli oldugu birim, min_free_gb ile "
                    "yalniz bos alani azalan surucular donulur.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string",
                  "description": "Bu yolun bulundugu birimi raporla."},
         "min_free_gb": {"type": "number",
                         "description": "Bos alani bunun altinda olanlar."}},
      "required": []}},
    {"name": "listening_ports",
     "description": "Dinlenen TCP portlari; protokol, yerel adres, port, PID "
                    "ve PROSES ADI ayri alanlar olarak doner. port ile tek "
                    "bir port sorgulanabilir.",
     "inputSchema": {"type": "object", "properties": {
         "port": {"type": "string", "description": "Yalniz bu port."},
         "with_process": {"type": "boolean",
                          "description": "PID'i surec adina cevir (vars.)."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer"}},
      "required": []}},
    {"name": "env_get",
     "description": "Ortam degiskenleri (sir benzeri degerler maskelenir). "
                    "prefix/contains/names ile filtrelenir; PATH ayrica "
                    "parcalanmis liste olarak doner.",
     "inputSchema": {"type": "object", "properties": {
         "prefix": {"type": "string"},
         "contains": {"type": "string",
                      "description": "Ad icinde gecen metin."},
         "names": {"type": "array", "items": {"type": "string"},
                   "description": "Yalniz bu degiskenler."},
         "split_path": {"type": "boolean",
                        "description": "PATH'i listeye ayir (vars. true)."}},
      "required": []}},
]

HANDLERS = {"system_info": system_info, "process_list": process_list,
            "disk_usage": disk_usage, "listening_ports": listening_ports,
            "env_get": env_get}
''' + _RPC_BOILERPLATE

# --- Knowledge Power (stdlib, kalici notlar) ------------------------------
MEMORY_SERVER = r'''"""Knowledge Power — kurulu Memory MCP'sini guclendiren KALICI not deposu.

Gecici grafik bellekten farkli olarak; baslik+etiketli notlari diske yazar
ve tam-metin arar. Notlar bu MCP'nin kendi state/ klasorunde tutulur
(kapsama: mcps/<id>/ silinirse notlar da gider).
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time

SERVER_NAME = "knowledge-power"
TOOL_PREFIX = "knowledge_"
READ_ONLY_TOOLS = {"search_notes", "list_notes", "get_note"}
DESTRUCTIVE_TOOLS = {"delete_note"}
_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "state", "notes.json")
_STORE_LOCK = threading.Lock()


def _load():
    try:
        with open(_STORE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"seq": 0, "notes": []}


def _save(db):
    os.makedirs(os.path.dirname(_STORE), exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="mcp-knowledge-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(db, fh, ensure_ascii=False, indent=2)
        shutil.copyfile(temporary, _STORE)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _tags(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [str(t).strip() for t in value if str(t).strip()]


def save_note(a):
    """Not kaydet, GUNCELLE ya da var olanin sonuna EKLE.

    Eskiden her cagri yeni bir kayit uretiyordu; ayni notu duzeltmek isteyen
    AI once silmek zorundaydi ve kopya notlar birikiyordu."""
    with _STORE_LOCK:
        db = _load()
        note_id = a.get("id")
        target = None
        if note_id is not None:
            target = next((n for n in db["notes"]
                           if n["id"] == int(note_id)), None)
            if target is None:
                raise RuntimeError("Guncellenecek not bulunamadi: "
                                   + str(note_id))
        elif a.get("update_by_title") and a.get("title"):
            wanted = str(a["title"]).strip().lower()
            target = next((n for n in db["notes"]
                           if str(n.get("title", "")).strip().lower()
                           == wanted), None)
        if target is not None:
            if a.get("append"):
                target["content"] = (target.get("content", "").rstrip()
                                     + "\n" + a["content"])
            else:
                target["content"] = a["content"]
            if a.get("title"):
                target["title"] = a["title"]
            if a.get("tags") is not None:
                merged = _tags(a.get("tags"))
                if a.get("append_tags"):
                    merged = list(dict.fromkeys(
                        _tags(target.get("tags")) + merged))
                target["tags"] = merged
            target["updated"] = time.time()
            _save(db)
            return {"saved": target["id"], "updated": True, "note": target}
        db["seq"] += 1
        note = {"id": db["seq"], "title": a.get("title", ""),
                "content": a["content"],
                "tags": _tags(a.get("tags")), "ts": time.time(),
                "updated": time.time()}
        if a.get("source"):
            note["source"] = str(a["source"])
        db["notes"].append(note)
        _save(db)
    return {"saved": note["id"], "updated": False, "note": note}


def _snippet(text, needle, width=160):
    position = text.lower().find(needle.lower()) if needle else -1
    if position < 0:
        return text[:width]
    start = max(0, position - width // 2)
    return ("..." if start else "") + text[start:start + width] + "..."


def search_notes(a):
    q = (a.get("query") or "").lower()
    tags = [t.lower() for t in _tags(a.get("tags") or a.get("tag"))]
    match_all = bool(a.get("match_all_tags"))
    since = a.get("since_ts")
    until = a.get("until_ts")
    fields = [str(f).lower() for f in (a.get("fields") or
                                       ["title", "content", "tags"])]
    limit = max(1, min(1000, _iget(a, "limit", 100)))
    offset = max(0, _iget(a, "offset", 0))
    max_content = max(0, _iget(a, "max_content_chars", 0))
    out = []
    for n in _load()["notes"]:
        parts = []
        if "title" in fields:
            parts.append(n.get("title", ""))
        if "content" in fields:
            parts.append(n.get("content", ""))
        if "tags" in fields:
            parts.extend(n.get("tags", []))
        hay = " ".join(parts).lower()
        note_tags = [t.lower() for t in n.get("tags", [])]
        if q and q not in hay:
            continue
        if tags:
            hits = [t in note_tags for t in tags]
            if (all(hits) if match_all else any(hits)) is False:
                continue
        stamp = n.get("updated") or n.get("ts") or 0
        if since is not None and stamp < float(since):
            continue
        if until is not None and stamp > float(until):
            continue
        out.append(n)
    order = str(a.get("sort") or "newest").lower()
    if order == "oldest":
        out.sort(key=lambda n: n.get("ts") or 0)
    elif order == "title":
        out.sort(key=lambda n: str(n.get("title", "")).lower())
    else:
        out.sort(key=lambda n: n.get("updated") or n.get("ts") or 0,
                 reverse=True)
    window = out[offset:offset + limit]
    shaped = []
    for n in window:
        item = dict(n)
        # Eslesme baglami: uzun notlarda hangi kisim eslesti gorunsun.
        if q:
            item["snippet"] = _snippet(n.get("content", ""), q)
        if max_content and len(item.get("content", "")) > max_content:
            item["content"] = item["content"][:max_content] + "..."
            item["content_truncated"] = True
        shaped.append(item)
    return {"count": len(shaped), "offset": offset, "total": len(out),
            "truncated": offset + limit < len(out), "notes": shaped}


def list_notes(a):
    notes = list(_load()["notes"])
    tags = [t.lower() for t in _tags(a.get("tags") or a.get("tag"))]
    if tags:
        notes = [n for n in notes
                 if any(t in [x.lower() for x in n.get("tags", [])]
                        for t in tags)]
    order = str(a.get("sort") or "id").lower()
    if order == "newest":
        notes.sort(key=lambda n: n.get("updated") or n.get("ts") or 0,
                   reverse=True)
    elif order == "title":
        notes.sort(key=lambda n: str(n.get("title", "")).lower())
    limit = max(1, min(2000, _iget(a, "limit", 200)))
    offset = max(0, _iget(a, "offset", 0))
    window = notes[offset:offset + limit]
    preview = max(0, _iget(a, "preview_chars", 0))
    rows = []
    for n in window:
        row = {"id": n["id"], "title": n["title"], "tags": n.get("tags", []),
               "ts": n.get("ts"), "updated": n.get("updated"),
               "length": len(n.get("content", ""))}
        if preview:
            row["preview"] = n.get("content", "")[:preview]
        rows.append(row)
    counts = {}
    for n in _load()["notes"]:
        for tag in n.get("tags", []):
            counts[tag] = counts.get(tag, 0) + 1
    return {"count": len(rows), "offset": offset, "total": len(notes),
            "truncated": offset + limit < len(notes), "notes": rows,
            "all_tags": sorted(
                ({"tag": k, "notes": v} for k, v in counts.items()),
                key=lambda item: item["notes"], reverse=True)}


def get_note(a):
    notes = _load()["notes"]
    if a.get("id") is not None:
        for n in notes:
            if n["id"] == int(a["id"]):
                return n
    title = str(a.get("title") or "").strip().lower()
    if title:
        for n in notes:
            if str(n.get("title", "")).strip().lower() == title:
                return n
    raise RuntimeError("Not bulunamadi")


def delete_note(a):
    ids = a.get("ids")
    if ids is None and a.get("id") is not None:
        ids = [a["id"]]
    ids = {int(i) for i in (ids or [])}
    tag = str(a.get("tag") or "").strip().lower()
    if not ids and not tag:
        raise RuntimeError("Silmek icin id, ids ya da tag verin.")
    with _STORE_LOCK:
        db = _load()
        removed = [n for n in db["notes"]
                   if n["id"] in ids
                   or (tag and tag in [t.lower() for t in n.get("tags", [])])]
        if a.get("dry_run"):
            # Etikete gore toplu silmede once NE silinecegi gorunsun.
            return {"dry_run": True, "would_delete": len(removed),
                    "notes": [{"id": n["id"], "title": n.get("title", "")}
                              for n in removed]}
        keep = [n for n in db["notes"] if n not in removed]
        db["notes"] = keep
        _save(db)
    return {"deleted": len(removed),
            "notes": [{"id": n["id"], "title": n.get("title", "")}
                      for n in removed]}


TOOLS = [
    {"name": "save_note",
     "description": "Kalici not kaydeder, GUNCELLER ya da sonuna EKLER. "
                    "id (veya update_by_title) verilirse var olan not "
                    "degistirilir; append=true icerigi ekler, append_tags "
                    "etiketleri birlestirir. Kopya not birikmesini onler.",
     "inputSchema": {"type": "object", "properties": {
         "title": {"type": "string"}, "content": {"type": "string"},
         "tags": {"type": "array", "items": {"type": "string"}},
         "id": {"type": "integer",
                "description": "Verilirse bu not guncellenir."},
         "update_by_title": {"type": "boolean",
                             "description": "Ayni baslikli not varsa onu "
                                            "guncelle."},
         "append": {"type": "boolean",
                    "description": "Icerigi mevcut notun sonuna ekle."},
         "append_tags": {"type": "boolean",
                         "description": "Etiketleri degistirmek yerine ekle."},
         "source": {"type": "string",
                    "description": "Notun kaynagi (URL, dosya, konusma)."}},
      "required": ["content"]}},
    {"name": "search_notes",
     "description": "Notlarda tam-metin/etiket aramasi; coklu etiket (VE/VEYA), "
                    "tarih araligi, alan secimi ve siralama destekler. "
                    "Eslesen notlarda baglam parcasi (snippet) doner.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"},
         "tag": {"type": "string"},
         "tags": {"type": "array", "items": {"type": "string"}},
         "match_all_tags": {"type": "boolean",
                            "description": "Tum etiketler eslesmeli (VE)."},
         "fields": {"type": "array", "items": {"type": "string"},
                    "description": "Aranacak alanlar: title, content, tags."},
         "since_ts": {"type": "number",
                      "description": "Bu unix zamanindan sonra guncellenenler."},
         "until_ts": {"type": "number"},
         "sort": {"type": "string",
                  "description": "newest (vars.), oldest veya title."},
         "max_content_chars": {"type": "integer",
                               "description": "Uzun icerikleri kirp."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N notu atla (sayfalama)."}},
      "required": []}},
    {"name": "list_notes",
     "description": "Not envanteri: baslik, etiketler, uzunluk, zaman "
                    "damgalari ve istege bagli onizleme; etiketle filtreler, "
                    "siralar ve tum etiketlerin dagilimini dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "tags": {"type": "array", "items": {"type": "string"}},
         "tag": {"type": "string"},
         "sort": {"type": "string",
                  "description": "id (vars.), newest veya title."},
         "preview_chars": {"type": "integer",
                           "description": "Her not icin onizleme uzunlugu."},
         "limit": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N notu atla (sayfalama)."}},
      "required": []}},
    {"name": "get_note",
     "description": "Bir notu id ile ya da tam basligiyla getirir.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "integer"}, "title": {"type": "string"}},
      "required": []}},
    {"name": "delete_note",
     "description": "Not siler: tek id, ids listesi ya da tag ile toplu. "
                    "dry_run=true once neyin silinecegini gosterir; sonuc "
                    "silinen notlarin kimlik/basliklarini dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "integer"},
         "ids": {"type": "array", "items": {"type": "integer"}},
         "tag": {"type": "string",
                 "description": "Bu etikete sahip tum notlari sil."},
         "dry_run": {"type": "boolean"}},
      "required": []}},
]

HANDLERS = {"save_note": save_note, "search_notes": search_notes,
            "list_notes": list_notes, "get_note": get_note,
            "delete_note": delete_note}
''' + _RPC_BOILERPLATE


# --- Word Power (python-docx) ---------------------------------------------
WORD_SERVER = r'''"""Word Power — LibreOffice MCP'ye ileri toplu DOCX araclari."""

import copy
import difflib
import glob
import json
import os
import re
import shutil
import sys
import time

from docx import Document

SERVER_NAME = "word-power"


def _paths(a):
    import fnmatch
    paths = [str(p) for p in a.get("paths", []) if str(p).strip()]
    root = str(a.get("root") or "").strip()
    if root:
        pattern = str(a.get("glob") or "**/*.docx")
        paths.extend(glob.glob(os.path.join(root, pattern), recursive=True))
    excludes = [str(p) for p in (a.get("exclude_globs") or []) if str(p)]
    since = a.get("modified_since_ts")
    unique = []
    seen = set()
    for path in paths:
        full = os.path.abspath(path)
        identity = os.path.normcase(full)
        if not full.lower().endswith(".docx") or identity in seen:
            continue
        name = os.path.basename(full)
        if any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(
                full.replace(os.sep, "/"), p.replace("\\", "/"))
               for p in excludes):
            continue
        if since is not None:
            try:
                if os.path.getmtime(full) < float(since):
                    continue
            except OSError:
                continue
        seen.add(identity)
        unique.append(full)
    unique.sort()
    skip = max(0, _iget(a, "document_offset", 0))
    return unique[skip:skip + max(1, _iget(a, "max_documents", 50))]


def _table_paragraphs(table):
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                yield paragraph
            for nested in cell.tables:
                yield from _table_paragraphs(nested)


def _paragraphs(doc, include_headers=True):
    yield from doc.paragraphs
    for table in doc.tables:
        yield from _table_paragraphs(table)
    if include_headers:
        for section in doc.sections:
            for part in (section.header, section.footer,
                         section.first_page_header,
                         section.first_page_footer):
                yield from part.paragraphs
                for table in part.tables:
                    yield from _table_paragraphs(table)


def _plain_text(doc):
    return "\n".join(p.text for p in _paragraphs(doc) if p.text)


def _markdown(doc):
    lines = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style else "").lower()
        match = re.match(r"heading\s+(\d+)", style)
        lines.append(("#" * int(match.group(1)) + " " + text)
                     if match else text)
    for table in doc.tables:
        rows = [[cell.text.replace("\n", " ").strip()
                 for cell in row.cells] for row in table.rows]
        if not rows:
            continue
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        lines.append("| " + " | ".join(rows[0]) + " |")
        lines.append("| " + " | ".join(["---"] * width) + " |")
        lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
    return "\n\n".join(lines)


def _backup(path):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path + "." + stamp + ".bak"
    shutil.copy2(path, target)
    return target


def _outline(doc):
    """Basliklardan belge iskeleti — uzun belgede once yapiyi gormek gerekir."""
    lines = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style else "").lower()
        match = re.match(r"heading\s+(\d+)", style)
        if match:
            level = int(match.group(1))
            lines.append("  " * (level - 1) + "- " + text)
    return "\n".join(lines)


def _word_count(text):
    return len([w for w in re.split(r"\s+", text) if w])


def batch_read_documents(a):
    mode = str(a.get("mode") or "text").lower()
    max_chars = max(1000, _iget(a, "max_chars_per_document", 100000))
    offset = max(0, _iget(a, "content_offset", 0))
    documents = []
    for path in _paths(a):
        try:
            doc = Document(path)
            if mode == "markdown":
                content = _markdown(doc)
            elif mode == "outline":
                content = _outline(doc)
            else:
                content = _plain_text(doc)
            chunk = content[offset:offset + max_chars]
            documents.append({
                "path": path, "characters": len(content),
                "words": _word_count(content),
                "offset": offset,
                "truncated": offset + max_chars < len(content),
                "content": chunk,
                "paragraphs": len(doc.paragraphs),
                "tables": len(doc.tables),
                "sections": len(doc.sections),
                "modified": os.path.getmtime(path),
            })
        except Exception as exc:
            documents.append({"path": path, "error": str(exc)})
    return {"count": len(documents), "documents": documents,
            "total_words": sum(d.get("words", 0) for d in documents)}


def inspect_document(a):
    path = os.path.abspath(a["path"])
    doc = Document(path)
    styles = {}
    headings = []
    placeholders = {}
    pattern = re.compile(a.get("placeholder_regex") or r"\{\{[^{}]+\}\}")
    words = 0
    characters = 0
    for paragraph in _paragraphs(doc):
        style = paragraph.style.name if paragraph.style else "(none)"
        styles[style] = styles.get(style, 0) + 1
        text = paragraph.text
        words += _word_count(text)
        characters += len(text)
        if style.lower().startswith("heading") and text.strip():
            match = re.match(r"heading\s+(\d+)", style.lower())
            headings.append({"style": style, "text": text.strip(),
                             "level": int(match.group(1)) if match else None})
        for found in pattern.findall(text):
            # Yer tutucu SAYISI da onemli: kac kez gectigini bilmeden
            # doldurma sonrasi dogrulama yapilamiyordu.
            placeholders[found] = placeholders.get(found, 0) + 1
    props = doc.core_properties
    return {
        "path": path, "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables), "sections": len(doc.sections),
        "inline_shapes": len(doc.inline_shapes),
        "words": words, "characters": characters,
        "styles": styles, "headings": headings,
        "outline": _outline(doc),
        "placeholders": sorted(placeholders),
        "placeholder_counts": placeholders,
        "tables_summary": [
            {"index": i, "rows": len(t.rows),
             "columns": len(t.columns),
             "first_row": [c.text.strip()[:60] for c in t.rows[0].cells]
             if t.rows else []}
            for i, t in enumerate(doc.tables, 1)
        ],
        "hyperlinks": sorted({
            rel.target_ref for rel in doc.part.rels.values()
            if "hyperlink" in rel.reltype
        }),
        "images": len([rel for rel in doc.part.rels.values()
                       if "image" in rel.reltype]),
        "page_setup": [
            {"width_cm": round(s.page_width.cm, 2) if s.page_width else None,
             "height_cm": round(s.page_height.cm, 2) if s.page_height else None,
             "orientation": str(s.orientation)}
            for s in doc.sections
        ],
        "properties": {
            "title": props.title, "subject": props.subject,
            "author": props.author, "keywords": props.keywords,
            "comments": props.comments,
            "created": str(props.created) if props.created else None,
            "modified": str(props.modified) if props.modified else None,
            "revision": props.revision,
        },
    }


def search_documents(a):
    raw = str(a["query"])
    if a.get("literal"):
        raw = re.escape(raw)
    if a.get("whole_word"):
        raw = r"\b(?:" + raw + r")\b"
    query = re.compile(
        raw, re.IGNORECASE if a.get("ignore_case", True) else 0
    )
    limit = max(1, _iget(a, "max_results", 200))
    offset = max(0, _iget(a, "offset", 0))
    per_doc = max(1, _iget(a, "max_matches_per_document", 10000))
    include_headers = bool(a.get("include_headers", True))
    results = []
    matched = 0
    documents_matched = 0
    truncated = False
    for path in _paths(a):
        try:
            doc = Document(path)
            in_doc = 0
            for index, paragraph in enumerate(
                    _paragraphs(doc, include_headers), 1):
                text = paragraph.text.strip()
                if not text or not query.search(text):
                    continue
                in_doc += 1
                if in_doc > per_doc:
                    break
                matched += 1
                if matched <= offset:
                    continue
                hit = {"path": path, "paragraph": index,
                       "text": text[:1000],
                       "style": (paragraph.style.name
                                 if paragraph.style else None)}
                found = query.search(text)
                if found:
                    start = max(0, found.start() - 80)
                    hit["match"] = found.group(0)[:200]
                    hit["context"] = text[start:found.end() + 80]
                results.append(hit)
                if len(results) >= limit:
                    truncated = True
                    break
            if in_doc:
                documents_matched += 1
        except Exception as exc:
            results.append({"path": path, "error": str(exc)})
        if truncated:
            break
    return {"count": len(results), "offset": offset,
            "total_matches": matched,
            "documents_matched": documents_matched,
            "truncated": truncated, "results": results}


def extract_tables(a):
    path = os.path.abspath(a["path"])
    doc = Document(path)
    wanted = a.get("index")
    max_rows = max(0, _iget(a, "max_rows", 0))
    as_records = bool(a.get("as_records"))
    tables = []
    for index, table in enumerate(doc.tables, 1):
        if wanted is not None and int(wanted) != index:
            continue
        rows = [[cell.text.strip() if a.get("strip", True) else cell.text
                 for cell in row.cells] for row in table.rows]
        total_rows = len(rows)
        if max_rows:
            rows = rows[:max_rows]
        item = {"index": index, "row_count": total_rows,
                "column_count": max((len(r) for r in rows), default=0),
                "truncated": bool(max_rows) and total_rows > max_rows}
        if as_records and rows:
            # Ilk satiri baslik kabul edip kayit listesi uret: tablo verisini
            # dogrudan islenebilir hale getirir.
            header = [h or ("col%d" % (i + 1))
                      for i, h in enumerate(rows[0])]
            item["header"] = header
            item["records"] = [dict(zip(header, r)) for r in rows[1:]]
        else:
            item["rows"] = rows
        tables.append(item)
    return {"path": path, "count": len(tables), "tables": tables}


def compare_documents(a):
    left = os.path.abspath(a["left"])
    right = os.path.abspath(a["right"])
    left_lines = _plain_text(Document(left)).splitlines()
    right_lines = _plain_text(Document(right)).splitlines()

    def normalize(lines):
        out = []
        for line in lines:
            if a.get("ignore_whitespace", True):
                line = re.sub(r"\s+", " ", line).strip()
            if a.get("ignore_case"):
                line = line.lower()
            out.append(line)
        return out

    left_norm = normalize(left_lines)
    right_norm = normalize(right_lines)
    diff = list(difflib.unified_diff(
        left_norm, right_norm, fromfile=left, tofile=right, lineterm="",
        n=max(0, _iget(a, "context_lines", 3))
    ))
    limit = max(100, _iget(a, "max_diff_lines", 3000))
    added = len([d for d in diff if d.startswith("+") and not d.startswith("+++")])
    removed = len([d for d in diff
                   if d.startswith("-") and not d.startswith("---")])
    ratio = difflib.SequenceMatcher(
        None, "\n".join(left_norm), "\n".join(right_norm)).quick_ratio()
    result = {"left": left, "right": right, "different": bool(diff),
              "added_lines": added, "removed_lines": removed,
              "similarity": round(ratio, 4),
              "truncated": len(diff) > limit}
    if str(a.get("mode") or "diff").lower() != "summary":
        result["diff"] = diff[:limit]
    return result


def _replace_paragraph(paragraph, replacements):
    count = 0
    for source, target in replacements.items():
        if not source:
            continue
        target = str(target)
        cursor = 0
        while True:
            runs = list(paragraph.runs)
            if not runs:
                text = paragraph.text
                index = text.find(source, cursor)
                if index < 0:
                    break
                paragraph.add_run(
                    text[:index] + target + text[index + len(source):]
                )
                count += 1
                cursor = index + len(target)
                continue

            texts = [run.text for run in runs]
            full = "".join(texts)
            index = full.find(source, cursor)
            if index < 0:
                break
            end = index + len(source)

            offsets = []
            position = 0
            for text in texts:
                offsets.append((position, position + len(text)))
                position += len(text)

            start_run = next(
                i for i, (_, stop) in enumerate(offsets) if index < stop
            )
            end_run = next(
                i for i, (start, stop) in enumerate(offsets)
                if start < end <= stop
            )
            start_offset = index - offsets[start_run][0]
            end_offset = end - offsets[end_run][0]
            prefix = runs[start_run].text[:start_offset]
            suffix = runs[end_run].text[end_offset:]
            if start_run == end_run:
                runs[start_run].text = prefix + target + suffix
            else:
                runs[start_run].text = prefix + target
                for run_index in range(start_run + 1, end_run):
                    runs[run_index].text = ""
                runs[end_run].text = suffix
            count += 1
            cursor = index + len(target)
    return count


def replace_placeholders(a):
    path = os.path.abspath(a["path"])
    replacements = {str(k): str(v)
                    for k, v in dict(a["replacements"]).items()}
    dry_run = bool(a.get("dry_run", True))
    doc = Document(path)
    # Once mevcut yer tutucularin dokumunu cikar: hangi anahtar kac kez
    # gecti, hangi yer tutucu KARSILIKSIZ kaldi — doldurma sonrasi "eksik
    # kaldi mi?" sorusu ayrica belge acmadan yanitlansin.
    pattern = re.compile(a.get("placeholder_regex") or r"\{\{[^{}]+\}\}")
    before = {}
    for paragraph in _paragraphs(doc):
        for found in pattern.findall(paragraph.text):
            before[found] = before.get(found, 0) + 1
    per_key = {}
    changed = 0
    for paragraph in _paragraphs(doc):
        for key, value in replacements.items():
            hits = _replace_paragraph(paragraph, {key: value})
            if hits:
                per_key[key] = per_key.get(key, 0) + hits
                changed += hits
    remaining = {}
    for paragraph in _paragraphs(doc):
        for found in pattern.findall(paragraph.text):
            remaining[found] = remaining.get(found, 0) + 1
    output = os.path.abspath(a.get("output") or path)
    backup = None
    if changed and not dry_run:
        if output == path and a.get("backup", True):
            backup = _backup(path)
        os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
        doc.save(output)
    return {"path": path, "output": output, "replacements": changed,
            "per_key": per_key,
            "unused_keys": sorted(set(replacements) - set(per_key)),
            "placeholders_before": before,
            "placeholders_remaining": remaining,
            "dry_run": dry_run, "backup": backup}


def merge_documents(a):
    sources = [os.path.abspath(p) for p in a["paths"]]
    if not sources:
        raise ValueError("En az bir kaynak belge gerekli")
    output = os.path.abspath(a["output"])
    if os.path.exists(output) and not a.get("overwrite", True):
        raise RuntimeError("Cikti dosyasi zaten var: " + output)
    heading_level = _iget(a, "heading_level", 0)
    merged = Document(sources[0])
    if heading_level and a.get("heading_from_filename", True):
        pass                       # ilk belgenin basligi kaynak dosyada kalir
    for path in sources[1:]:
        if a.get("page_break", True):
            merged.add_page_break()
        if heading_level:
            # Birlestirilmis belgede hangi bolumun nereden geldigi kaybolmasin.
            merged.add_heading(
                os.path.splitext(os.path.basename(path))[0],
                level=max(1, min(9, heading_level)))
        source = Document(path)
        for element in source.element.body:
            if element.tag.endswith("}sectPr"):
                continue
            merged.element.body.append(copy.deepcopy(element))
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    merged.save(output)
    result = Document(output)
    return {"output": output, "documents": len(sources),
            "paragraphs": len(result.paragraphs),
            "tables": len(result.tables),
            "bytes": os.path.getsize(output)}


def set_document_properties(a):
    path = os.path.abspath(a["path"])
    dry_run = bool(a.get("dry_run", True))
    doc = Document(path)
    props = doc.core_properties
    allowed = ("title", "subject", "author", "keywords", "comments",
               "category", "last_modified_by")
    changes = {}
    ignored = []
    for key, value in dict(a.get("properties", {})).items():
        if key in allowed:
            changes[key] = {"from": getattr(props, key), "to": str(value)}
            setattr(props, key, str(value))
        else:
            ignored.append(key)
    # clear: bir ozelligi bosaltmak icin bos deger yazmak yerine acik liste
    # (belge paylasmadan once yazar/yorum temizleme sik ihtiyac).
    for key in [str(k) for k in (a.get("clear") or [])]:
        if key in allowed:
            changes[key] = {"from": getattr(props, key), "to": ""}
            setattr(props, key, "")
        else:
            ignored.append(key)
    backup = None
    output = os.path.abspath(a.get("output") or path)
    if changes and not dry_run:
        if output == path and a.get("backup", True):
            backup = _backup(path)
        doc.save(output)
    return {"path": path, "output": output, "dry_run": dry_run,
            "changes": changes, "ignored_keys": sorted(set(ignored)),
            "supported_keys": list(allowed), "backup": backup}


_DOC_SELECTION = {
    "paths": {"type": "array", "items": {"type": "string"}},
    "root": {"type": "string"}, "glob": {"type": "string"},
    "exclude_globs": {"type": "array", "items": {"type": "string"},
                      "description": "Bu desenlere uyan belgeleri atla."},
    "modified_since_ts": {"type": "number",
                          "description": "Yalniz bu unix zamanindan sonra "
                                         "degistirilen belgeler."},
    "max_documents": {"type": "integer"},
    "document_offset": {"type": "integer",
                        "description": "Ilk N belgeyi atla (belge sayfalama)."},
}

TOOLS = [
    {"name": "word_batch_read_documents",
     "description": "Birden fazla DOCX'i toplu okur: text, markdown ya da "
                    "outline (yalniz baslik iskeleti) modunda. Kelime "
                    "sayisi, bolum sayisi ve degisiklik zamani da doner; "
                    "content_offset ile uzun belge parca parca alinir.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "mode": {"type": "string", "enum": ["text", "markdown", "outline"]},
         "max_chars_per_document": {"type": "integer"},
         "content_offset": {"type": "integer",
                            "description": "Metnin ilk N karakterini atla."},
         **_DOC_SELECTION}, "required": []}},
    {"name": "word_inspect_document",
     "description": "Belge roentgeni: baslik iskeleti, stil dagilimi, tablo "
                    "ozetleri, koprular, gorsel sayisi, sayfa duzeni, kelime/"
                    "karakter sayisi, belge ozellikleri ve placeholder'lar "
                    "(kac kez gectikleriyle).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "placeholder_regex": {"type": "string"}}, "required": ["path"]}},
    {"name": "word_search_documents",
     "description": "Bir veya cok DOCX icinde arama: regex ya da duz metin "
                    "(literal), tam kelime secenegi, eslesme baglami ve stil "
                    "bilgisi ile. Belge basina eslesme siniri konulabilir "
                    "(offset ile sayfalanir).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"},
         "literal": {"type": "boolean",
                     "description": "Sorguyu duz metin olarak ara."},
         "whole_word": {"type": "boolean"},
         "ignore_case": {"type": "boolean"},
         "include_headers": {"type": "boolean",
                             "description": "Ust/alt bilgileri de tara "
                                            "(vars. true)."},
         "max_matches_per_document": {"type": "integer"},
         "max_results": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N eslesmeyi atla (sayfalama)."},
         **_DOC_SELECTION},
      "required": ["query"]}},
    {"name": "word_extract_tables",
     "description": "DOCX tablolarini cikarir. index ile tek tablo, "
                    "as_records=true ile ilk satiri baslik kabul edip kayit "
                    "listesi, max_rows ile satir siniri.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "index": {"type": "integer", "description": "Yalniz bu tablo (1'den)."},
         "as_records": {"type": "boolean",
                        "description": "Basliklarla kayit listesi uret."},
         "max_rows": {"type": "integer"},
         "strip": {"type": "boolean",
                   "description": "Hucre bosluklarini kirp (vars. true)."}},
      "required": ["path"]}},
    {"name": "word_compare_documents",
     "description": "Iki DOCX'i karsilastirir: eklenen/silinen satir sayisi, "
                    "benzerlik orani ve unified diff. Bosluk/buyuk-kucuk harf "
                    "farklari yok sayilabilir; mode=summary ile yalniz ozet.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "left": {"type": "string"}, "right": {"type": "string"},
         "ignore_whitespace": {"type": "boolean",
                               "description": "Vars. true."},
         "ignore_case": {"type": "boolean"},
         "context_lines": {"type": "integer"},
         "mode": {"type": "string", "enum": ["diff", "summary"]},
         "max_diff_lines": {"type": "integer"}},
      "required": ["left", "right"]}},
    {"name": "word_replace_placeholders",
     "description": "Paragraf, tablo, header ve footer placeholder'larini "
                    "toplu doldurur; varsayilan onizleme ve yedeklidir. "
                    "Sonuc anahtar basina degisiklik sayisini, KULLANILMAYAN "
                    "anahtarlari ve GERIDE KALAN placeholder'lari dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "replacements": {"type": "object"},
         "placeholder_regex": {"type": "string",
                               "description": "Kalan yer tutucu tespiti icin."},
         "output": {"type": "string"}, "dry_run": {"type": "boolean"},
         "backup": {"type": "boolean"}},
      "required": ["path", "replacements"]}},
    {"name": "word_merge_documents",
     "description": "Birden fazla DOCX'i tek dosyada birlestirir; "
                    "heading_level verilirse her belgenin onune dosya adiyla "
                    "baslik ekler. Sonuc paragraf/tablo sayisi ve boyut doner.",
     "inputSchema": {"type": "object", "properties": {
         "paths": {"type": "array", "items": {"type": "string"}},
         "output": {"type": "string"}, "page_break": {"type": "boolean"},
         "heading_level": {"type": "integer",
                           "description": "1-9; 0 = baslik ekleme."},
         "overwrite": {"type": "boolean"}},
      "required": ["paths", "output"]}},
    {"name": "word_set_document_properties",
     "description": "Baslik, yazar, konu, anahtar kelime gibi belge "
                    "ozelliklerini onizlemeli/yedekli gunceller; clear ile "
                    "secili ozellikler temizlenir, output ile kopyaya yazilir.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "properties": {"type": "object"},
         "clear": {"type": "array", "items": {"type": "string"},
                   "description": "Temizlenecek ozellik adlari."},
         "output": {"type": "string"},
         "dry_run": {"type": "boolean"}, "backup": {"type": "boolean"}},
      "required": ["path"]}},
]

HANDLERS = {
    "word_batch_read_documents": batch_read_documents,
    "word_inspect_document": inspect_document,
    "word_search_documents": search_documents,
    "word_extract_tables": extract_tables,
    "word_compare_documents": compare_documents,
    "word_replace_placeholders": replace_placeholders,
    "word_merge_documents": merge_documents,
    "word_set_document_properties": set_document_properties,
}
''' + _RPC_BOILERPLATE


# --- Excel Power (openpyxl) -----------------------------------------------
EXCEL_SERVER = r'''"""Excel Power — LibreOffice MCP'ye toplu XLSX analiz araclari."""

import csv
import glob
import json
import os
import re
import shutil
import statistics
import sys
import time

from openpyxl import Workbook, load_workbook

SERVER_NAME = "excel-power"


def _paths(a):
    import fnmatch
    paths = [str(p) for p in a.get("paths", []) if str(p).strip()]
    root = str(a.get("root") or "").strip()
    if root:
        pattern = str(a.get("glob") or "**/*.xlsx")
        paths.extend(glob.glob(os.path.join(root, pattern), recursive=True))
    excludes = [str(p) for p in (a.get("exclude_globs") or []) if str(p)]
    since = a.get("modified_since_ts")
    unique = []
    seen = set()
    for path in paths:
        full = os.path.abspath(path)
        identity = os.path.normcase(full)
        if (not full.lower().endswith((".xlsx", ".xlsm"))
                or identity in seen):
            continue
        name = os.path.basename(full)
        if any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(
                full.replace(os.sep, "/"), p.replace("\\", "/"))
               for p in excludes):
            continue
        if since is not None:
            try:
                if os.path.getmtime(full) < float(since):
                    continue
            except OSError:
                continue
        seen.add(identity)
        unique.append(full)
    unique.sort()
    skip = max(0, _iget(a, "workbook_offset", 0))
    return unique[skip:skip + max(1, _iget(a, "max_workbooks", 50))]


def _backup(path):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path + "." + stamp + ".bak"
    shutil.copy2(path, target)
    return target


def _sheet(wb, name=None):
    if name:
        if name not in wb.sheetnames:
            raise KeyError("Sayfa bulunamadi: " + str(name))
        return wb[name]
    return wb.active


def _cell_value(cell, include_formulas):
    if include_formulas and cell.data_type == "f":
        return "=" + str(cell.value).lstrip("=")
    return cell.value


def batch_read_workbooks(a):
    include_formulas = bool(a.get("include_formulas", False))
    max_rows = max(1, _iget(a, "max_rows", 500))
    max_cols = max(1, _iget(a, "max_columns", 100))
    start_row = max(1, _iget(a, "start_row", 1))
    as_records = bool(a.get("as_records"))
    skip_empty = bool(a.get("skip_empty_rows", False))
    requested_sheets = [str(s) for s in a.get("sheets", [])]
    books = []
    for path in _paths(a):
        try:
            wb = load_workbook(
                path, read_only=True, data_only=not include_formulas
            )
            sheet_names = requested_sheets or wb.sheetnames
            sheets = {}
            for name in sheet_names:
                if name not in wb.sheetnames:
                    sheets[name] = {"error": "Sayfa bulunamadi"}
                    continue
                ws = wb[name]
                rows = []
                for row in ws.iter_rows(
                        min_row=start_row,
                        max_row=min(ws.max_row, start_row + max_rows - 1),
                        max_col=min(ws.max_column, max_cols)):
                    values = [_cell_value(c, include_formulas) for c in row]
                    if skip_empty and all(v in (None, "") for v in values):
                        continue
                    rows.append(values)
                entry = {
                    "max_row": ws.max_row, "max_column": ws.max_column,
                    "start_row": start_row,
                    # read_only sayfalarda 'dimensions' her surumde yok;
                    # olmadiginda kirilmak yerine atlanir.
                    "dimensions": getattr(ws, "dimensions", None),
                    "truncated": (ws.max_row > start_row + max_rows - 1
                                  or ws.max_column > max_cols),
                }
                if as_records and rows:
                    # Basliktan kayit uret: sayisal indeksli dizi yerine
                    # dogrudan anlamli alan adlariyla calisilir.
                    header = [str(h) if h is not None else "column_%d" % (i + 1)
                              for i, h in enumerate(rows[0])]
                    entry["header"] = header
                    entry["records"] = [dict(zip(header, r)) for r in rows[1:]]
                else:
                    entry["rows"] = rows
                sheets[name] = entry
            available = list(wb.sheetnames)
            wb.close()
            books.append({"path": path, "sheets": sheets,
                          "sheet_names": available,
                          "modified": os.path.getmtime(path)})
        except Exception as exc:
            books.append({"path": path, "error": str(exc)})
    return {"count": len(books), "workbooks": books}


def search_workbooks(a):
    raw = str(a["query"])
    if a.get("literal"):
        raw = re.escape(raw)
    if a.get("whole_word"):
        raw = r"\b(?:" + raw + r")\b"
    query = re.compile(
        raw, re.IGNORECASE if a.get("ignore_case", True) else 0
    )
    limit = max(1, _iget(a, "max_results", 500))
    offset = max(0, _iget(a, "offset", 0))
    per_file = max(1, _iget(a, "max_matches_per_workbook", 100000))
    wanted_sheets = {str(s) for s in (a.get("sheets") or [])}
    with_row = bool(a.get("with_row"))
    results = []
    matched = 0
    truncated = False
    for path in _paths(a):
        try:
            wb = load_workbook(path, read_only=True,
                               data_only=not a.get("include_formulas", True))
            in_file = 0
            for ws in wb.worksheets:
                if wanted_sheets and ws.title not in wanted_sheets:
                    continue
                for row in ws.iter_rows():
                    for cell in row:
                        value = cell.value
                        if value is None or not query.search(str(value)):
                            continue
                        in_file += 1
                        if in_file > per_file:
                            break
                        matched += 1
                        if matched <= offset:
                            continue
                        hit = {"path": path, "sheet": ws.title,
                               "cell": cell.coordinate, "value": value,
                               "row": cell.row, "column": cell.column}
                        if with_row:
                            # Eslesen hucrenin SATIRI: tek hucre degeri
                            # cogu zaman tek basina anlamsizdir.
                            hit["row_values"] = [c.value for c in row]
                        results.append(hit)
                        if len(results) >= limit:
                            truncated = True
                            break
                    if truncated or in_file > per_file:
                        break
                if truncated:
                    break
            wb.close()
        except Exception as exc:
            results.append({"path": path, "error": str(exc)})
        if truncated:
            break
    return {"count": len(results), "offset": offset,
            "total_matches": matched,
            "truncated": truncated, "results": results}


def profile_sheet(a):
    path = os.path.abspath(a["path"])
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = _sheet(wb, a.get("sheet"))
    max_rows = max(2, _iget(a, "max_rows", 10000))
    rows = list(ws.iter_rows(values_only=True, max_row=max_rows))
    if not rows:
        wb.close()
        return {"path": path, "sheet": ws.title, "rows": 0, "columns": []}
    has_header = bool(a.get("has_header", True))
    if has_header:
        headers = [str(v) if v is not None else "column_" + str(i + 1)
                   for i, v in enumerate(rows[0])]
        data_rows = rows[1:]
    else:
        headers = ["column_" + str(i + 1) for i in range(len(rows[0]))]
        data_rows = rows
    wanted = {str(c).lower() for c in (a.get("columns") or [])}
    top_n = max(0, _iget(a, "top_values", 5))
    samples = max(0, _iget(a, "sample_values", 3))
    columns = []
    for index, header in enumerate(headers):
        if wanted and header.lower() not in wanted:
            continue
        values = [row[index] for row in data_rows if index < len(row)]
        nonempty = [v for v in values if v not in (None, "")]
        numeric = [float(v) for v in nonempty
                   if isinstance(v, (int, float)) and not isinstance(v, bool)]
        entry = {
            "column": header, "index": index + 1, "non_empty": len(nonempty),
            "empty": len(values) - len(nonempty),
            "unique": len({str(v) for v in nonempty}),
            "fill_rate": (round(len(nonempty) / len(values), 4)
                          if values else None),
            "types": sorted({type(v).__name__ for v in nonempty}),
        }
        if samples:
            entry["samples"] = [str(v)[:80] for v in nonempty[:samples]]
        if top_n and nonempty:
            # En sik degerler: veri kalitesi ve kategorik dagilim icin
            # ozet istatistikten daha aciklayici.
            counts = {}
            for value in nonempty:
                key = str(value)
                counts[key] = counts.get(key, 0) + 1
            entry["top_values"] = [
                {"value": k, "count": v}
                for k, v in sorted(counts.items(), key=lambda kv: kv[1],
                                   reverse=True)[:top_n]]
        if numeric:
            entry["numeric"] = {
                "count": len(numeric),
                "min": min(numeric), "max": max(numeric),
                "sum": sum(numeric),
                "mean": statistics.fmean(numeric),
                "median": statistics.median(numeric),
                "stdev": (statistics.pstdev(numeric)
                          if len(numeric) > 1 else 0.0),
            }
        columns.append(entry)
    result = {"path": path, "sheet": ws.title,
              "rows": len(data_rows), "columns": columns,
              "column_count": len(headers),
              "sheet_names": wb.sheetnames,
              "truncated": ws.max_row > max_rows}
    wb.close()
    return result


def compare_sheets(a):
    left_path = os.path.abspath(a["left_path"])
    right_path = os.path.abspath(a["right_path"])
    left_wb = load_workbook(left_path, read_only=True, data_only=False)
    right_wb = load_workbook(right_path, read_only=True, data_only=False)
    left = _sheet(left_wb, a.get("left_sheet"))
    right = _sheet(right_wb, a.get("right_sheet"))
    max_rows = min(max(left.max_row, right.max_row),
                   max(1, _iget(a, "max_rows", 100000)))
    max_cols = min(max(left.max_column, right.max_column),
                   max(1, _iget(a, "max_columns", 1000)))
    limit = max(1, _iget(a, "max_differences", 1000))
    tolerance = float(a.get("tolerance") or 0)
    ignore_case = bool(a.get("ignore_case"))
    trim = bool(a.get("trim", True))

    def same(lv, rv):
        if lv == rv:
            return True
        if isinstance(lv, str) and isinstance(rv, str):
            if trim:
                lv, rv = lv.strip(), rv.strip()
            if ignore_case:
                lv, rv = lv.lower(), rv.lower()
            return lv == rv
        if tolerance and isinstance(lv, (int, float)) and isinstance(
                rv, (int, float)):
            # Sayisal tolerans: yuvarlama farklari "degisiklik" sayilmasin.
            return abs(float(lv) - float(rv)) <= tolerance
        return False

    differences = []
    rows_with_diff = set()
    columns_with_diff = set()
    truncated = False
    for row in range(1, max_rows + 1):
        for col in range(1, max_cols + 1):
            lv = left.cell(row, col).value
            rv = right.cell(row, col).value
            if same(lv, rv):
                continue
            rows_with_diff.add(row)
            columns_with_diff.add(col)
            if len(differences) < limit:
                differences.append({
                    "cell": left.cell(row, col).coordinate,
                    "row": row, "column": col,
                    "left": lv, "right": rv,
                })
            else:
                truncated = True
    left_title, right_title = left.title, right.title
    left_wb.close(); right_wb.close()
    return {"count": len(differences), "truncated": truncated,
            "left_sheet": left_title, "right_sheet": right_title,
            "rows_with_differences": len(rows_with_diff),
            "columns_with_differences": sorted(columns_with_diff)[:50],
            "identical": not rows_with_diff,
            "differences": differences}


def audit_formulas(a):
    path = os.path.abspath(a["path"])
    wb = load_workbook(path, read_only=True, data_only=False)
    formulas = []
    suspicious = []
    external = []
    volatile = []
    functions = {}
    wanted_sheets = {str(s) for s in (a.get("sheets") or [])}
    pattern = re.compile(r"#(?:REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!)",
                         re.IGNORECASE)
    volatile_pattern = re.compile(
        r"\b(NOW|TODAY|RAND|RANDBETWEEN|INDIRECT|OFFSET|CELL|INFO)\s*\(",
        re.IGNORECASE)
    function_pattern = re.compile(r"\b([A-Z][A-Z0-9\.]{1,30})\s*\(")
    for ws in wb.worksheets:
        if wanted_sheets and ws.title not in wanted_sheets:
            continue
        for row in ws.iter_rows():
            for cell in row:
                value = cell.value
                if cell.data_type == "f":
                    text = "=" + str(value).lstrip("=")
                    item = {"sheet": ws.title, "cell": cell.coordinate,
                            "formula": text}
                    formulas.append(item)
                    if pattern.search(text):
                        suspicious.append(item)
                    # Dis baglantili ([Kitap.xlsx] ya da http) formuller
                    # tasinan dosyalarda sessizce kirilir; ayrica raporla.
                    if "[" in text or "http://" in text or "https://" in text:
                        external.append(item)
                    if volatile_pattern.search(text):
                        volatile.append(item)
                    for name in function_pattern.findall(text.upper()):
                        functions[name] = functions.get(name, 0) + 1
                elif isinstance(value, str) and pattern.search(value):
                    suspicious.append({"sheet": ws.title,
                                       "cell": cell.coordinate,
                                       "value": value})
    wb.close()
    limit = max(1, _iget(a, "max_formulas", 5000))
    return {"path": path, "formula_count": len(formulas),
            "formulas": formulas[:limit],
            "truncated": len(formulas) > limit,
            "suspicious_count": len(suspicious),
            "suspicious": suspicious,
            "external_link_count": len(external),
            "external_links": external[:200],
            "volatile_count": len(volatile),
            "volatile": volatile[:200],
            "functions_used": sorted(
                ({"function": k, "count": v} for k, v in functions.items()),
                key=lambda item: item["count"], reverse=True)[:50]}


def bulk_update_cells(a):
    path = os.path.abspath(a["path"])
    output = os.path.abspath(a.get("output") or path)
    dry_run = bool(a.get("dry_run", True))
    keep_vba = path.lower().endswith(".xlsm")
    wb = load_workbook(path, keep_vba=keep_vba)
    changes = []
    for update in a["updates"]:
        sheet_name = update.get("sheet")
        if sheet_name and sheet_name not in wb.sheetnames and \
                a.get("create_sheets"):
            wb.create_sheet(str(sheet_name))
        ws = _sheet(wb, sheet_name)
        # Tek hucre yerine ARALIK: "B2:D10 alanini temizle/doldur" gibi
        # istekler icin tek tek hucre yazmak gerekmesin.
        target = str(update.get("range") or update["cell"])
        cells = []
        if ":" in target:
            for row in ws[target]:
                cells.extend(row)
        else:
            cells.append(ws[target])
        value = update.get("formula", update.get("value"))
        if "formula" in update:
            value = "=" + str(value).lstrip("=")
        number_format = update.get("number_format")
        for cell in cells:
            old = cell.value
            change = {"sheet": ws.title, "cell": cell.coordinate,
                      "from": old, "to": value}
            cell.value = value
            if number_format:
                cell.number_format = str(number_format)
                change["number_format"] = str(number_format)
            changes.append(change)
    backup = None
    if changes and not dry_run:
        if output == path and a.get("backup", True):
            backup = _backup(path)
        os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
        wb.save(output)
    wb.close()
    return {"path": path, "output": output, "dry_run": dry_run,
            "changes": changes, "backup": backup}


def consolidate_workbooks(a):
    sources = [os.path.abspath(p) for p in a["paths"]]
    output = os.path.abspath(a["output"])
    destination = Workbook()
    ws_out = destination.active
    ws_out.title = str(a.get("output_sheet") or "Consolidated")
    include_source = bool(a.get("include_source", True))
    skip_empty = bool(a.get("skip_empty_rows", True))
    max_rows = max(0, _iget(a, "max_rows_per_workbook", 0))
    all_sheets = bool(a.get("all_sheets"))
    header_written = False
    rows_written = 0
    per_workbook = []
    for path in sources:
        wb = load_workbook(path, read_only=True, data_only=True)
        sheets = wb.worksheets if all_sheets else [_sheet(wb, a.get("sheet"))]
        written_here = 0
        for ws in sheets:
            for row_index, row in enumerate(ws.iter_rows(values_only=True), 1):
                if row_index == 1 and header_written and a.get("header", True):
                    continue
                values = list(row)
                if skip_empty and all(v in (None, "") for v in values):
                    continue
                if include_source:
                    values.insert(0, os.path.basename(path))
                    if all_sheets:
                        values.insert(1, ws.title)
                ws_out.append(values)
                rows_written += 1
                written_here += 1
                if max_rows and written_here >= max_rows:
                    break
            header_written = True
            if max_rows and written_here >= max_rows:
                break
        # Hangi dosyadan kac satir geldi: birlestirme sonrasi eksik dosya
        # tespiti icin tek gerekli bilgi.
        per_workbook.append({"path": path, "rows": written_here})
        wb.close()
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    destination.save(output)
    destination.close()
    return {"output": output, "workbooks": len(sources),
            "rows_written": rows_written, "per_workbook": per_workbook,
            "bytes": os.path.getsize(output)}


def deduplicate_rows(a):
    path = os.path.abspath(a["path"])
    dry_run = bool(a.get("dry_run", True))
    wb = load_workbook(path, keep_vba=path.lower().endswith(".xlsm"))
    ws = _sheet(wb, a.get("sheet"))
    sheet_name = ws.title
    columns = [int(v) for v in a.get("columns", [])]
    start = max(1, _iget(a, "start_row", 2))
    ignore_case = bool(a.get("ignore_case"))
    trim = bool(a.get("trim", True))
    keep = str(a.get("keep") or "first").lower()

    def key_for(row):
        indexes = columns or range(1, ws.max_column + 1)
        values = []
        for col in indexes:
            value = ws.cell(row, col).value
            if isinstance(value, str):
                if trim:
                    value = value.strip()
                if ignore_case:
                    value = value.lower()
            values.append(value)
        return tuple(values)

    rows = list(range(start, ws.max_row + 1))
    if keep == "last":
        # keep=last: kopya gruplarinin SON kaydini birak (guncel veri
        # genelde en altta olur).
        rows = list(reversed(rows))
    seen = set()
    remove = []
    for row in rows:
        key = key_for(row)
        if key in seen:
            remove.append(row)
        else:
            seen.add(key)
    remove.sort()
    samples = [{"row": row,
                "values": [ws.cell(row, col).value
                           for col in (columns or range(
                               1, min(ws.max_column, 10) + 1))]}
               for row in remove[:20]]
    backup = None
    output = os.path.abspath(a.get("output") or path)
    if remove and not dry_run:
        if output == path and a.get("backup", True):
            backup = _backup(path)
        for row in reversed(remove):
            ws.delete_rows(row, 1)
        wb.save(output)
    wb.close()
    return {"path": path, "output": output, "sheet": sheet_name,
            "duplicates": remove, "count": len(remove),
            "kept": keep, "removed_preview": samples,
            "dry_run": dry_run, "backup": backup}


def export_sheet_csv(a):
    path = os.path.abspath(a["path"])
    output = os.path.abspath(a["output"])
    if os.path.exists(output) and not a.get("overwrite", True):
        raise RuntimeError("Cikti dosyasi zaten var: " + output)
    wb = load_workbook(path, read_only=True, data_only=True)
    sheets = (wb.worksheets if a.get("all_sheets")
              else [_sheet(wb, a.get("sheet"))])
    delimiter = str(a.get("delimiter") or ",")[:1] or ","
    max_rows = max(0, _iget(a, "max_rows", 0))
    skip_empty = bool(a.get("skip_empty_rows", False))
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    written = []
    for index, ws in enumerate(sheets):
        # all_sheets: her sayfa icin ayri dosya (cikti adina sayfa eklenir).
        target = output
        if len(sheets) > 1:
            stem, extension = os.path.splitext(output)
            target = stem + "-" + re.sub(r"[^\w\-]+", "_", ws.title) + extension
        count = 0
        with open(target, "w", encoding=a.get("encoding", "utf-8-sig"),
                  newline="") as fh:
            writer = csv.writer(fh, delimiter=delimiter)
            for row in ws.iter_rows(values_only=True):
                values = list(row)
                if skip_empty and all(v in (None, "") for v in values):
                    continue
                writer.writerow(values)
                count += 1
                if max_rows and count >= max_rows:
                    break
        written.append({"sheet": ws.title, "output": target, "rows": count,
                        "bytes": os.path.getsize(target)})
    wb.close()
    first = written[0] if written else {"sheet": None, "output": output,
                                        "rows": 0}
    return {"path": path, "sheet": first["sheet"],
            "output": first["output"], "rows": first["rows"],
            "files": written}


_BOOK_SELECTION = {
    "paths": {"type": "array", "items": {"type": "string"}},
    "root": {"type": "string"}, "glob": {"type": "string"},
    "exclude_globs": {"type": "array", "items": {"type": "string"}},
    "modified_since_ts": {"type": "number",
                          "description": "Yalniz bu unix zamanindan sonra "
                                         "degistirilen kitaplar."},
    "max_workbooks": {"type": "integer"},
    "workbook_offset": {"type": "integer",
                        "description": "Ilk N kitabi atla (sayfalama)."},
}

TOOLS = [
    {"name": "excel_batch_read_workbooks",
     "description": "Birden fazla XLSX/XLSM dosyasini toplu okur. start_row "
                    "ile buyuk sayfalar parca parca alinir, as_records=true "
                    "basliklarla kayit listesi uretir, skip_empty_rows bos "
                    "satirlari atar; sayfa boyutlari ve degisiklik zamani da "
                    "doner.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "sheets": {"type": "array", "items": {"type": "string"}},
         "include_formulas": {"type": "boolean"},
         "as_records": {"type": "boolean"},
         "skip_empty_rows": {"type": "boolean"},
         "start_row": {"type": "integer",
                       "description": "Okumaya bu satirdan basla."},
         "max_rows": {"type": "integer"},
         "max_columns": {"type": "integer"},
         **_BOOK_SELECTION}, "required": []}},
    {"name": "excel_search_workbooks",
     "description": "Kitaplarda hucre/formul metni arar; duz metin (literal), "
                    "tam kelime, sayfa filtresi ve kitap basina eslesme "
                    "siniri destekler. with_row=true eslesen satirin TAMAMINI "
                    "dondurur (offset ile sayfalanir).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"},
         "literal": {"type": "boolean"},
         "whole_word": {"type": "boolean"},
         "ignore_case": {"type": "boolean"},
         "sheets": {"type": "array", "items": {"type": "string"}},
         "include_formulas": {"type": "boolean",
                              "description": "Formul metinlerinde de ara "
                                             "(vars. true)."},
         "with_row": {"type": "boolean"},
         "max_matches_per_workbook": {"type": "integer"},
         "max_results": {"type": "integer"},
         "offset": {"type": "integer",
                    "description": "Ilk N eslesmeyi atla (sayfalama)."},
         **_BOOK_SELECTION},
      "required": ["query"]}},
    {"name": "excel_profile_sheet",
     "description": "Kolon profili: doluluk orani, tekil deger sayisi, veri "
                    "tipleri, ornek degerler, EN SIK degerler ve sayisal "
                    "istatistik (min/max/toplam/ortalama/medyan/std).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "sheet": {"type": "string"},
         "has_header": {"type": "boolean",
                        "description": "Ilk satir baslik mi (vars. true)."},
         "columns": {"type": "array", "items": {"type": "string"},
                     "description": "Yalniz bu kolonlar."},
         "top_values": {"type": "integer",
                        "description": "Kolon basina en sik N deger (vars. 5)."},
         "sample_values": {"type": "integer"},
         "max_rows": {"type": "integer"}}, "required": ["path"]}},
    {"name": "excel_compare_sheets",
     "description": "Iki sayfayi hucre bazinda karsilastirir; sayisal "
                    "tolerans, bosluk/buyuk-kucuk harf yok sayma secenekleri "
                    "ve farkli satir/kolon ozeti ile.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "left_path": {"type": "string"}, "left_sheet": {"type": "string"},
         "right_path": {"type": "string"}, "right_sheet": {"type": "string"},
         "tolerance": {"type": "number",
                       "description": "Sayilarda kabul edilen fark."},
         "ignore_case": {"type": "boolean"},
         "trim": {"type": "boolean", "description": "Vars. true."},
         "max_rows": {"type": "integer"}, "max_columns": {"type": "integer"},
         "max_differences": {"type": "integer"}},
      "required": ["left_path", "right_path"]}},
    {"name": "excel_audit_formulas",
     "description": "Formul envanteri ve risk raporu: #REF/#DIV0 gibi hatali "
                    "ifadeler, DIS BAGLANTILI formuller, ucucu (NOW/RAND/"
                    "INDIRECT...) formuller ve en cok kullanilan fonksiyonlar.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "sheets": {"type": "array", "items": {"type": "string"}},
         "max_formulas": {"type": "integer"}}, "required": ["path"]}},
    {"name": "excel_bulk_update_cells",
     "description": "Hucreleri/formulleri toplu gunceller; varsayilan "
                    "onizleme ve yedeklidir. Her guncelleme tek hucre "
                    "(cell) ya da ARALIK (range, or. B2:D10) hedefleyebilir, "
                    "number_format ile bicim atanir, create_sheets ile eksik "
                    "sayfa acilir.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "output": {"type": "string"},
         "updates": {"type": "array", "items": {"type": "object"},
                     "description": "[{sheet, cell|range, value|formula, "
                                    "number_format}]"},
         "create_sheets": {"type": "boolean"},
         "dry_run": {"type": "boolean"}, "backup": {"type": "boolean"}},
      "required": ["path", "updates"]}},
    {"name": "excel_consolidate_workbooks",
     "description": "Birden fazla kitabi tek sayfada alt alta birlestirir; "
                    "all_sheets ile her kitabin TUM sayfalari, kaynak dosya "
                    "(ve sayfa) kolonu, bos satir atlama ve kitap basina "
                    "satir siniri secenekleriyle. Sonuc dosya basina satir "
                    "sayisini dondurur.",
     "inputSchema": {"type": "object", "properties": {
         "paths": {"type": "array", "items": {"type": "string"}},
         "sheet": {"type": "string"}, "output": {"type": "string"},
         "output_sheet": {"type": "string"},
         "header": {"type": "boolean"},
         "all_sheets": {"type": "boolean"},
         "skip_empty_rows": {"type": "boolean"},
         "max_rows_per_workbook": {"type": "integer"},
         "include_source": {"type": "boolean"}},
      "required": ["paths", "output"]}},
    {"name": "excel_deduplicate_rows",
     "description": "Secilen kolonlara gore kopya satirlari bulur veya "
                    "onizlemeli/yedekli siler. keep=first|last ile hangi "
                    "kaydin kalacagi secilir; trim/ignore_case ile bicimsel "
                    "farklar yok sayilir, output ile kopyaya yazilir.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "sheet": {"type": "string"},
         "columns": {"type": "array", "items": {"type": "integer"}},
         "start_row": {"type": "integer"},
         "keep": {"type": "string", "enum": ["first", "last"]},
         "trim": {"type": "boolean"}, "ignore_case": {"type": "boolean"},
         "output": {"type": "string"},
         "dry_run": {"type": "boolean"}, "backup": {"type": "boolean"}},
      "required": ["path"]}},
    {"name": "excel_export_sheet_csv",
     "description": "Excel sayfasini CSV'ye aktarir; ayrac/kodlama secilir, "
                    "all_sheets=true ile her sayfa ayri dosyaya yazilir, "
                    "max_rows ve bos satir atlama uygulanabilir.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "sheet": {"type": "string"},
         "output": {"type": "string"}, "encoding": {"type": "string"},
         "delimiter": {"type": "string"},
         "all_sheets": {"type": "boolean"},
         "skip_empty_rows": {"type": "boolean"},
         "max_rows": {"type": "integer"},
         "overwrite": {"type": "boolean"}},
      "required": ["path", "output"]}},
]

HANDLERS = {
    "excel_batch_read_workbooks": batch_read_workbooks,
    "excel_search_workbooks": search_workbooks,
    "excel_profile_sheet": profile_sheet,
    "excel_compare_sheets": compare_sheets,
    "excel_audit_formulas": audit_formulas,
    "excel_bulk_update_cells": bulk_update_cells,
    "excel_consolidate_workbooks": consolidate_workbooks,
    "excel_deduplicate_rows": deduplicate_rows,
    "excel_export_sheet_csv": export_sheet_csv,
}
''' + _RPC_BOILERPLATE

# --- Input Power (saf stdlib ctypes) --------------------------------------
# AI'in klavye simulasyonu sanal-tus kodlariyla yazinca Turkce (s/g/I/i) ve
# Unicode karakterler klavye DUZENINE bagli oldugu icin bozulur. Cozum:
# SendInput + KEYEVENTF_UNICODE (her Unicode karakteri DUZENDEN BAGIMSIZ
# yazar) ve pano+Ctrl+V (uzun/Turkce metin icin en saglam, anlik). ctypes
# ile bagimliliksiz calisir.
INPUT_SERVER = r'''"""Input Power — AI'in Turkce/Unicode yazim ve kisayol sorunlarini cozer.

Kurulu Windows/ekran kontrol MCP'sini guclendirir. Klavye duzeninden
BAGIMSIZ Unicode yazim (SendInput KEYEVENTF_UNICODE), pano uzerinden
yapistirma (Ctrl+V) ve guvenilir kisayol/tus gonderimi saglar.
"""

import json
import sys
import time

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:
    ctypes = None

SERVER_NAME = "input-power"
TOOL_PREFIX = "input_"
READ_ONLY_TOOLS = {"get_clipboard", "active_target"}

if sys.platform == "win32":
    _PUL = ctypes.POINTER(ctypes.c_ulong)

    class _KBD(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                    ("dwExtraInfo", _PUL)]

    class _MOUSE(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", _PUL)]

    class _HW(ctypes.Structure):
        _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_short),
                    ("wParamH", ctypes.c_ushort)]

    class _IUN(ctypes.Union):
        _fields_ = [("ki", _KBD), ("mi", _MOUSE), ("hi", _HW)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("ii", _IUN)]

    _KEYBOARD = 1
    _KEYUP = 0x0002
    _UNICODE = 0x0004

    # 64-bit'te isaretci/handle donus tipleri c_int'e DUSURULURSE kirpilir;
    # etkin-pencere tespiti icin imzalari acikca tanimla.
    _PROCESS_QUERY_LIMITED = 0x1000
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, _PUL]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR,
                                       ctypes.c_int]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                      wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, _PUL]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def _need_win():
    if sys.platform != "win32" or ctypes is None:
        raise RuntimeError("Bu arac yalniz Windows'ta calisir.")


def _send(inputs):
    n = len(inputs)
    arr = (_INPUT * n)(*inputs)
    sent = _user32.SendInput(n, arr, ctypes.sizeof(_INPUT))
    if sent != n:
        raise RuntimeError("SendInput basarisiz (odakli pencere yok olabilir).")


# RDP/uzak-masaustu/sanal-makine istemcileri tus vurusunu TARAMA-KODU ile uzaga
# tasir; KEYEVENTF_UNICODE (wVk=0) bu pencerelerde dusurulur ya da bozulur. Bu
# hedeflerde pano yonlendirmesi + Ctrl+V tek guvenilir yoldur.
_REMOTE_PROCESSES = {
    "mstsc.exe", "msrdc.exe", "msrdcw.exe", "cmrcviewer.exe", "rdcman.exe",
    "mremoteng.exe", "remotedesktopmanager.exe", "wfica32.exe",
    "selfservice.exe", "vmware-view.exe", "vmconnect.exe", "vmplayer.exe",
    "vmware.exe", "virtualbox.exe", "vncviewer.exe", "tvnviewer.exe",
    "uvncviewer.exe", "teamviewer.exe", "anydesk.exe", "rustdesk.exe",
    "parsecd.exe", "dwservice.exe", "sunlogin.exe",
}
_REMOTE_TITLE_HINTS = ("remote desktop", "uzak masaust", "- rdp", "(rdp)",
                       "azure virtual desktop", "windows app", "citrix")


def _foreground_window():
    return _user32.GetForegroundWindow()


def _window_process_name(hwnd):
    if not hwnd:
        return ""
    pid = ctypes.c_ulong(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(buf))
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf,
                                                ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _window_title(hwnd):
    if not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _foreground_target():
    """(process_adi, baslik, uzak_mi): etkin pencereyi tanir; uzak oturum
    (RDP/VM/uzaktan-yardim) ise yazim yontemi panoya cevrilir."""
    _need_win()
    hwnd = _foreground_window()
    proc = _window_process_name(hwnd)
    title = _window_title(hwnd)
    low = title.lower()
    remote = (proc in _REMOTE_PROCESSES
              or any(hint in low for hint in _REMOTE_TITLE_HINTS))
    return proc, title, remote


def _char_events(ch):
    code = ord(ch)
    units = ([0xD800 + ((code - 0x10000) >> 10),
              0xDC00 + ((code - 0x10000) & 0x3FF)]
             if code > 0xFFFF else [code])
    ev = []
    for u in units:
        ev.append(_INPUT(type=_KEYBOARD,
                         ii=_IUN(ki=_KBD(0, u, _UNICODE, 0, None))))
        ev.append(_INPUT(type=_KEYBOARD,
                         ii=_IUN(ki=_KBD(0, u, _UNICODE | _KEYUP, 0, None))))
    return ev


_VK_RETURN = 0x0D
_VK_TAB = 0x09


def _tap_vk(vk):
    return [_key_event(vk), _key_event(vk, up=True)]


def _type_unicode(text, delay=0.0):
    """KEYEVENTF_UNICODE ile DUZENDEN BAGIMSIZ yazar. Satir sonu (\\n, \\r\\n)
    gercek Enter, sekme (\\t) gercek Tab olarak gonderilir — ham U+000A/U+0009
    cogu Win32 denetiminde yok sayilir ya da kutu basar (yanlis yazimin
    asil nedeni). delay>0 yavas uygulamalar icin karakter arasi bekler."""
    batch = []

    def flush():
        # SendInput cok buyuk dizilerde takilabilir; 200'luk parcalara bol
        for i in range(0, len(batch), 200):
            _send(batch[i:i + 200])
        batch.clear()

    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\r" or ch == "\n":
            ev = _tap_vk(_VK_RETURN)
            if ch == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1                      # \r\n -> tek Enter
        elif ch == "\t":
            ev = _tap_vk(_VK_TAB)
        else:
            ev = _char_events(ch)
        if delay:
            _send(ev)
            time.sleep(delay)
        else:
            batch.extend(ev)
        i += 1
    flush()


def _prepare_field(a):
    """clear_first: yazmadan once alani temizle (Ctrl+A, Delete).

    AI'in en sik hatalarindan biri var olan metnin UZERINE yazmak yerine
    sonuna eklemesiydi; tek bayrakla cozulur."""
    if a.get("clear_first"):
        _send_chord("ctrl+a")
        _send_chord("delete")


def _finish_field(a):
    if a.get("press_enter_after"):
        _send_chord("enter")
    if a.get("press_tab_after"):
        _send_chord("tab")


def _type_chunked(text, delay, chunk_size, chunk_delay):
    """Uzun metni parca parca yaz: bazi uygulamalar tek seferde gelen buyuk
    girdide karakter dusuruyor."""
    if not chunk_size or chunk_size >= len(text):
        _type_unicode(text, delay)
        return 1
    parts = 0
    for start in range(0, len(text), chunk_size):
        _type_unicode(text[start:start + chunk_size], delay)
        parts += 1
        if chunk_delay:
            time.sleep(chunk_delay)
    return parts


def type_text(a):
    """Metni klavye DUZENINDEN BAGIMSIZ yazar (Turkce/emoji dogru basilir);
    satir sonu Enter, sekme Tab olur. RDP/uzak oturumda smart_type ya da
    paste_text daha guvenilirdir."""
    _need_win()
    text = a["text"]
    _prepare_field(a)
    parts = _type_chunked(text, float(a.get("delay", 0) or 0),
                          max(0, _iget(a, "chunk_size", 0)),
                          float(a.get("chunk_delay", 0.05) or 0))
    _finish_field(a)
    return {"typed": len(text), "chunks": parts}


def _set_clipboard(text):
    _need_win()
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    if not _user32.OpenClipboard(None):
        raise RuntimeError("Pano acilamadi.")
    try:
        _user32.EmptyClipboard()
        # Windows panosu (CF_UNICODETEXT) CRLF bekler; cok satirli metin dogru
        # yapissin diye satir sonlarini \r\n'e normalize et (cift CRLF yapmadan)
        normalized = (text.replace("\r\n", "\n").replace("\r", "\n")
                      .replace("\n", "\r\n"))
        data = normalized.encode("utf-16-le") + b"\x00\x00"
        _kernel32.GlobalAlloc.restype = ctypes.c_void_p
        _kernel32.GlobalLock.restype = ctypes.c_void_p
        _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        _kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise RuntimeError("Pano bellegi ayrilamadi.")
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            _kernel32.GlobalFree(handle)
            raise RuntimeError("Pano bellegi kilitlenemedi.")
        ctypes.memmove(ptr, data, len(data))
        _kernel32.GlobalUnlock(handle)
        if not _user32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(handle)):
            _kernel32.GlobalFree(handle)
            raise RuntimeError("Panoya yazilamadi.")
    finally:
        _user32.CloseClipboard()


def _get_clipboard():
    _need_win()
    CF_UNICODETEXT = 13
    if not _user32.OpenClipboard(None):
        raise RuntimeError("Pano acilamadi.")
    try:
        if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        _user32.GetClipboardData.restype = ctypes.c_void_p
        _kernel32.GlobalLock.restype = ctypes.c_void_p
        _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        ptr = _kernel32.GlobalLock(handle)
        text = ctypes.c_wchar_p(ptr).value if ptr else ""
        _kernel32.GlobalUnlock(handle)
        return text or ""
    finally:
        _user32.CloseClipboard()


_VK = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12,
       "shift": 0x10, "win": 0x5B, "cmd": 0x5B, "enter": 0x0D,
       "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
       "backspace": 0x08, "bksp": 0x08, "delete": 0x2E, "del": 0x2E,
       "space": 0x20, "home": 0x24, "end": 0x23, "pageup": 0x21,
       "pagedown": 0x22, "insert": 0x2D, "up": 0x26, "down": 0x28,
       "left": 0x25, "right": 0x27, "capslock": 0x14, "printscreen": 0x2C}
_VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})
_MODS = {"ctrl", "control", "alt", "menu", "shift", "win", "cmd"}


def _vk(name):
    name = str(name).strip().lower()
    if name in _VK:
        return _VK[name]
    if len(name) == 1:
        return ord(name.upper())
    raise RuntimeError(f"Bilinmeyen tus: {name}")


def _key_event(vk, up=False):
    return _INPUT(type=_KEYBOARD,
                  ii=_IUN(ki=_KBD(vk, 0, _KEYUP if up else 0, 0, None)))


def _send_chord(combo):
    parts = [p for p in str(combo).replace(" ", "").split("+") if p]
    if not parts:
        return
    mods = [p for p in parts if p.lower() in _MODS]
    keys = [p for p in parts if p.lower() not in _MODS] or [parts[-1]]
    if not [p for p in parts if p.lower() not in _MODS]:
        mods = parts[:-1]
        keys = [parts[-1]]
    ev = [_key_event(_vk(m)) for m in mods]
    for k in keys:
        ev.append(_key_event(_vk(k)))
        ev.append(_key_event(_vk(k), up=True))
    ev += [_key_event(_vk(m), up=True) for m in reversed(mods)]
    _send(ev)


def press(a):
    """Tek bir kisayol/tus gonderir: 'ctrl+c', 'alt+tab', 'enter', 'ctrl+shift+s'.

    repeat ile ayni tus N kez gonderilir (or. 5 kez 'down'); tekrar icin
    ayri ayri cagri yapmak gerekmez."""
    _need_win()
    repeat = max(1, min(200, _iget(a, "repeat", 1)))
    delay = float(a.get("delay", 0.03) or 0)
    for index in range(repeat):
        _send_chord(a["keys"])
        if delay and index < repeat - 1:
            time.sleep(delay)
    return {"pressed": a["keys"], "repeat": repeat}


def press_sequence(a):
    """Sirayla birden cok kisayol: ['ctrl+a','delete','enter'].

    Ogeler metin ya da {keys, repeat, delay} nesnesi olabilir; boylece tek
    cagrida farkli bekleme/tekrar gerektiren akislar kurulabilir."""
    _need_win()
    delay = float(a.get("delay", 0.05) or 0)
    done = []
    for item in a["chords"]:
        if isinstance(item, dict):
            combo = str(item.get("keys", ""))
            repeat = max(1, min(200, int(item.get("repeat", 1) or 1)))
            step_delay = float(item.get("delay", delay) or 0)
        else:
            combo, repeat, step_delay = str(item), 1, delay
        if not combo:
            continue
        for _ in range(repeat):
            _send_chord(combo)
            if step_delay:
                time.sleep(step_delay)
        done.append({"keys": combo, "repeat": repeat})
    return {"pressed": done, "count": len(done)}


def _paste(text, restore_clipboard, settle, remote):
    """Pano + Ctrl+V cekirdegi. settle=None ise uzak oturumda pano yonlendirme
    senkronu icin daha uzun bekler. restore istenirse uzakta GEC geri yukler ki
    remote Ctrl+V'yi cekmeden eski pano icerigi geri donmesin."""
    prev = None
    if restore_clipboard:
        try:
            prev = _get_clipboard()
        except Exception:
            prev = None
    _set_clipboard(text)
    time.sleep(settle if settle is not None else (0.18 if remote else 0.04))
    _send_chord("ctrl+v")
    if prev is not None:
        time.sleep(0.35 if remote else 0.08)
        try:
            _set_clipboard(prev)
        except Exception:
            pass


def paste_text(a):
    """Metni panoya koyup Ctrl+V ile yapistirir — uzun/Turkce metin ve RDP/uzak
    oturum icin EN SAGLAM yontem (tus tus yazmaz, anlik gelir). settle ile pano
    senkron suresi saniye olarak zorlanabilir."""
    _need_win()
    proc, _title, remote = _foreground_target()
    s = a.get("settle")
    _prepare_field(a)
    _paste(a["text"], a.get("restore_clipboard", False),
           float(s) if s is not None else None, remote)
    _finish_field(a)
    return {"pasted_chars": len(a["text"]), "remote": remote, "target": proc}


def smart_type(a):
    """Etkin pencereyi tanir ve EN GUVENILIR yazim yontemini secer: RDP/uzak
    oturum ya da sanal-makine penceresinde pano+Ctrl+V (tarama-kodu iletiminden
    bagimsiz, Turkce dogru gelir), yerel pencerede duzenden BAGIMSIZ Unicode
    yazim. method ile zorlanir: auto (vars.) | unicode | paste."""
    _need_win()
    text = a["text"]
    method = str(a.get("method", "auto")).lower()
    if method not in ("auto", "unicode", "paste"):
        raise RuntimeError("method: auto | unicode | paste")
    proc, title, remote = _foreground_target()
    if a.get("expect_title"):
        # Yanlis pencereye yazmayi onle: beklenen baslik tutmuyorsa YAZMA.
        wanted = str(a["expect_title"]).lower()
        if wanted not in str(title or "").lower():
            raise RuntimeError(
                "Etkin pencere beklenenle uyusmuyor: '" + str(title)
                + "' (beklenen: '" + str(a["expect_title"]) + "')")
    _prepare_field(a)
    if method == "paste" or (method == "auto" and remote):
        s = a.get("settle")
        _paste(text, a.get("restore_clipboard", True),
               float(s) if s is not None else None, remote)
        used = "paste"
        chunks = 1
    else:
        chunks = _type_chunked(text, float(a.get("delay", 0) or 0),
                               max(0, _iget(a, "chunk_size", 0)),
                               float(a.get("chunk_delay", 0.05) or 0))
        used = "unicode"
    _finish_field(a)
    return {"typed": len(text), "method": used, "remote": remote,
            "chunks": chunks, "target": proc, "title": title}


def active_target(a):
    """Etkin pencereyi ve uzak (RDP/VM) olup olmadigini bildirir; smart_type'in
    neden o yontemi sececegini onceden gosterir."""
    proc, title, remote = _foreground_target()
    return {"process": proc, "title": title, "remote": remote,
            "recommended": "paste" if remote else "unicode"}


def set_clipboard(a):
    _set_clipboard(a["text"])
    return {"ok": True, "length": len(a["text"])}


def get_clipboard(a):
    text = _get_clipboard()
    max_chars = max(0, _iget(a, "max_chars", 0))
    return {"text": text[:max_chars] if max_chars else text,
            "length": len(text),
            "truncated": bool(max_chars) and len(text) > max_chars}


TOOLS = [
    {"name": "smart_type",
     "description": "Turkce/Unicode metni yazmak icin ONERILEN arac. Etkin "
                    "pencereyi tanir; RDP/uzak masaustu ya da sanal-makine "
                    "penceresinde otomatik pano+Ctrl+V (tarama-kodu "
                    "iletiminden bagimsiz), yerel pencerede duzenden BAGIMSIZ "
                    "Unicode yazim kullanir. Boylece s/g/I/i/c/o/u ve aksanli/ "
                    "emoji karakterler hem RDP'de hem yerelde dogru basilir. "
                    "method: auto (vars.) | unicode | paste.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"},
         "method": {"type": "string", "enum": ["auto", "unicode", "paste"],
                    "description": "Vars. auto: uzak oturumda paste, yerelde "
                                   "unicode."},
         "delay": {"type": "number",
                   "description": "unicode modunda karakter arasi saniye."},
         "settle": {"type": "number",
                    "description": "paste modunda pano senkron suresi (sn)."},
         "clear_first": {"type": "boolean",
                         "description": "Yazmadan once alani temizle "
                                        "(Ctrl+A, Delete)."},
         "press_enter_after": {"type": "boolean",
                               "description": "Yazdiktan sonra Enter gonder."},
         "press_tab_after": {"type": "boolean"},
         "expect_title": {"type": "string",
                          "description": "Etkin pencere basligi bunu "
                                         "icermiyorsa YAZMA (yanlis pencereye "
                                         "yazmayi onler)."},
         "chunk_size": {"type": "integer",
                        "description": "Uzun metni N karakterlik parcalar "
                                       "halinde yaz."},
         "chunk_delay": {"type": "number",
                         "description": "Parcalar arasi bekleme (sn)."},
         "restore_clipboard": {"type": "boolean",
                               "description": "paste modunda onceki panoyu "
                                              "geri yukle (vars. acik)."}},
      "required": ["text"]}},
    {"name": "type_text",
     "description": "Metni klavye duzeninden BAGIMSIZ Unicode yazar; Turkce "
                    "(s/g/I/i), aksanli ve emoji dogru basilir, satir sonu "
                    "Enter / sekme Tab olur. YERELDE idealdir; RDP/uzak "
                    "oturumda smart_type veya paste_text tercih edin.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"},
         "delay": {"type": "number",
                   "description": "Karakter arasi saniye (yavas uygulamalar "
                                  "icin, or. 0.01). Vars. 0 = anlik."},
         "clear_first": {"type": "boolean"},
         "press_enter_after": {"type": "boolean"},
         "press_tab_after": {"type": "boolean"},
         "chunk_size": {"type": "integer"},
         "chunk_delay": {"type": "number"}},
      "required": ["text"]}},
    {"name": "paste_text",
     "description": "Metni panoya koyup Ctrl+V ile yapistirir. Uzun veya "
                    "Turkce metin icin EN SAGLAM yontem; anlik gelir. "
                    "clear_first ile alan once temizlenir, press_enter_after "
                    "ile yapistirdiktan sonra Enter gonderilir.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"},
         "clear_first": {"type": "boolean"},
         "press_enter_after": {"type": "boolean"},
         "press_tab_after": {"type": "boolean"},
         "settle": {"type": "number"},
         "restore_clipboard": {"type": "boolean",
                               "description": "Onceki pano icerigini geri "
                                              "yukle."}},
      "required": ["text"]}},
    {"name": "press",
     "description": "Tek bir kisayol/tus gonderir: 'ctrl+c', 'alt+tab', "
                    "'enter', 'ctrl+shift+s', 'f5', 'win+d'. repeat ile ayni "
                    "tus N kez gonderilir (or. 10 kez 'down').",
     "inputSchema": {"type": "object", "properties": {
         "keys": {"type": "string"},
         "repeat": {"type": "integer", "description": "Tekrar sayisi (1-200)."},
         "delay": {"type": "number",
                   "description": "Tekrarlar arasi saniye (vars. 0.03)."}},
      "required": ["keys"]}},
    {"name": "press_sequence",
     "description": "Sirayla birden cok kisayol gonderir. Ogeler metin "
                    "('ctrl+a') ya da nesne ({keys, repeat, delay}) olabilir; "
                    "boylece adim basina bekleme ve tekrar verilebilir.",
     "inputSchema": {"type": "object", "properties": {
         "chords": {"type": "array",
                    "items": {"type": ["string", "object"]}},
         "delay": {"type": "number"}}, "required": ["chords"]}},
    {"name": "set_clipboard",
     "description": "Panoya Unicode metin yazar (Turkce dahil).",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}}, "required": ["text"]}},
    {"name": "get_clipboard",
     "description": "Panodaki metni okur; uzunlugu bildirir, max_chars ile "
                    "kirpar.",
     "inputSchema": {"type": "object", "properties": {
         "max_chars": {"type": "integer"}}, "required": []}},
    {"name": "active_target",
     "description": "Etkin pencereyi ve uzak (RDP/VM) oturum olup olmadigini "
                    "bildirir; smart_type'in hangi yazim yontemini sececegini "
                    "onceden gosterir.",
     "inputSchema": {"type": "object", "properties": {}, "required": []}},
]

HANDLERS = {"smart_type": smart_type, "type_text": type_text,
            "paste_text": paste_text, "press": press,
            "press_sequence": press_sequence, "set_clipboard": set_clipboard,
            "get_clipboard": get_clipboard, "active_target": active_target}
''' + _RPC_BOILERPLATE

# --- SSH Power (paramiko) -------------------------------------------------
# Temel SSH MCP'si adlandirilmis baglanti, komut ve SFTP saglar. Bu boost ayni
# profilleri kullanarak paralel filo komutu, script, toplu host ozeti ve log
# tail icin bagimsiz fallback sunar. Paramiko saf-Python'dur.
SSH_SERVER = r'''"""SSH Power — kurulu SSH MCP'sini guclendiren filo araclari.

COKLU sunucuda PARALEL komut, uzaktan script, SFTP aktarimi, host ozeti ve
uzak log tail. Hedef MCP manifestindeki adlandirilmis SSH profillerini
otomatik kullanir; geriye uyumluluk icin satir-ici baglanti da kabul eder.
"""

import concurrent.futures
import json
import os
import shlex
import shutil
import sys
import tempfile
import uuid

try:
    import paramiko
except ImportError:
    paramiko = None

SERVER_NAME = "ssh-power"
TOOL_PREFIX = "ssh_"
READ_ONLY_TOOLS = {"remote_info", "tail_file"}
DESTRUCTIVE_TOOLS = {
    "run_command", "run_on_many", "upload_file", "download_file", "run_script",
}
OPEN_WORLD_TOOLS = {
    "run_command", "run_on_many", "upload_file", "download_file",
    "run_script", "remote_info", "tail_file",
}


def _load_profiles():
    path = os.environ.get("MCP_POWER_TARGET_MANIFEST", "")
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        return {}
    args = list((manifest.get("install") or {}).get("args") or [])
    values = []
    index = 0
    while index < len(args):
        value = str(args[index])
        if value == "--ssh" and index + 1 < len(args):
            values.append(str(args[index + 1]))
            index += 2
            continue
        if value.startswith("--ssh="):
            values.append(value.split("=", 1)[1])
        index += 1
    profiles = {}
    for raw in values:
        try:
            item = json.loads(raw) if raw.lstrip().startswith("{") else {
                key.strip(): value.strip()
                for key, value in (
                    part.split("=", 1) for part in raw.split(",") if "=" in part
                )
            }
        except (TypeError, ValueError):
            continue
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("host") or "").strip()
        if not name:
            continue
        normalized = dict(item)
        if normalized.get("privateKey") and not normalized.get("key_path"):
            normalized["key_path"] = normalized["privateKey"]
        if normalized.get("username") and not normalized.get("user"):
            normalized["user"] = normalized["username"]
        profiles[name] = normalized
    return profiles


_PROFILES = _load_profiles()


def _connection(value):
    if isinstance(value, str):
        value = {"connection": value}
    data = dict(value or {})
    profile_name = str(data.get("connection") or "").strip()
    profile = dict(_PROFILES.get(profile_name, {}))
    profile.update({
        key: val for key, val in data.items()
        if key != "connection" and val not in (None, "")
    })
    if not profile.get("host"):
        known = ", ".join(sorted(_PROFILES)) or "yok"
        raise RuntimeError(
            "SSH host/profil bulunamadi. Bilinen profiller: " + known
        )
    return profile


def _label(connection):
    return str(connection.get("name") or connection.get("host"))


def _connect(c):
    if paramiko is None:
        raise RuntimeError("paramiko kurulu degil; boost'un venv'ine kurun.")
    c = _connection(c)
    cl = paramiko.SSHClient()
    cl.load_system_host_keys()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kw = {"hostname": c["host"], "port": int(c.get("port", 22)),
          "username": c.get("user") or c.get("username"),
          "timeout": float(c.get("timeout", 15)),
          "auth_timeout": float(c.get("timeout", 15)),
          "banner_timeout": float(c.get("timeout", 15))}
    if c.get("key_path"):
        kw["key_filename"] = c["key_path"]
    if c.get("password"):
        kw["password"] = c["password"]
    cl.connect(**kw)
    return cl, c


def _wrap_command(command, a):
    """cwd/env/sudo sarmalayicisi — her calistirma aracinda ORTAK.

    Eskiden bunlar icin komutu elle 'cd X && VAR=1 sudo ...' diye kurmak
    gerekiyordu; kacislar kolayca hatali oluyordu."""
    parts = []
    cwd = str(a.get("cwd") or "").strip()
    if cwd:
        parts.append("cd " + shlex.quote(cwd) + " && ")
    env = a.get("env") or {}
    if env:
        parts.append(" ".join(
            "%s=%s" % (str(k), shlex.quote(str(v))) for k, v in env.items())
            + " ")
    if a.get("sudo"):
        # -n: parola isterse beklemek yerine hata versin (takilma olmasin).
        parts.append("sudo -n ")
    return "".join(parts) + command


def _exec(cl, command, timeout=60, a=None):
    import time as _time
    options = a or {}
    max_out = max(1000, _iget(options, "max_output_chars", 200000))
    started = _time.time()
    _in, out, err = cl.exec_command(_wrap_command(command, options),
                                    timeout=timeout)
    stdin_data = options.get("stdin")
    if stdin_data:
        try:
            _in.write(str(stdin_data))
            _in.channel.shutdown_write()
        except Exception:
            pass
    so = out.read().decode("utf-8", "replace")
    se = err.read().decode("utf-8", "replace")
    code = out.channel.recv_exit_status()
    return {"exit_code": code, "ok": code == 0,
            "stdout": so[:max_out], "stderr": se[:20000],
            "stdout_truncated": len(so) > max_out,
            "duration_ms": round((_time.time() - started) * 1000, 1)}


def run_command(a):
    cl, connection = _connect(a)
    try:
        return {"host": _label(connection),
                **_exec(cl, a["command"], float(a.get("timeout", 60)), a)}
    finally:
        cl.close()


def run_on_many(a):
    hosts = a.get("connections") or a.get("hosts") or []
    if not hosts:
        raise RuntimeError("En az bir connection/host gerekli.")
    command = a["command"]
    timeout = float(a.get("timeout", 60))

    def one(h):
        try:
            cl, connection = _connect(h)
            try:
                options = dict(a)
                if isinstance(h, dict):
                    options.update(h)
                r = _exec(cl, command, timeout, options)
            finally:
                cl.close()
            return {"host": _label(connection), "ok": r["exit_code"] == 0, **r}
        except Exception as exc:
            item = h if isinstance(h, dict) else {}
            label = h if isinstance(h, str) else (
                item.get("connection") or item.get("host")
            )
            return {"host": label, "ok": False, "error": str(exc)}

    results = []
    workers = max(1, min(32, _iget(a, "max_workers", min(16, len(hosts)))))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(one, hosts):
            results.append(r)
    ok = sum(1 for r in results if r.get("ok"))
    # Filo ozeti: 40 sunucudan 38'i ayni ciktiyi verdiginde tek tek okumak
    # yerine "hangi cikti kac hostta" gorunumu gerekir.
    groups = {}
    for item in results:
        key = (item.get("stdout") or item.get("error") or "").strip()[:2000]
        bucket = groups.setdefault(key, {"output": key, "hosts": []})
        bucket["hosts"].append(item.get("host"))
    summary = sorted(groups.values(), key=lambda g: len(g["hosts"]),
                     reverse=True)
    return {"command": command, "hosts": len(results),
            "succeeded": ok, "failed": len(results) - ok,
            "distinct_outputs": len(summary),
            "output_groups": [{"hosts": g["hosts"], "count": len(g["hosts"]),
                               "output": g["output"][:1000]}
                              for g in summary[:20]],
            "results": results}


def upload_file(a):
    import hashlib
    cl, connection = _connect(a)
    try:
        sftp = cl.open_sftp()
        remote_path = a["remote_path"]
        if a.get("make_dirs", True):
            # Uzak klasor yoksa SFTP put ham hata veriyordu; gerekli
            # klasorleri sirayla olustur.
            parts = remote_path.rsplit("/", 1)
            if len(parts) == 2 and parts[0]:
                current = ""
                for segment in parts[0].split("/"):
                    current = (current + "/" + segment) if current or \
                        remote_path.startswith("/") else segment
                    if not segment:
                        continue
                    try:
                        sftp.stat(current)
                    except IOError:
                        try:
                            sftp.mkdir(current)
                        except IOError:
                            pass
        attributes = sftp.put(a["local_path"], remote_path)
        if a.get("mode"):
            try:
                sftp.chmod(remote_path, int(str(a["mode"]), 8))
            except Exception:
                pass
        digest = None
        if a.get("verify_checksum"):
            digest = hashlib.sha256(
                open(a["local_path"], "rb").read()).hexdigest()
            remote_sum = _exec(
                cl, "sha256sum " + shlex.quote(remote_path), 60, a)
            remote_digest = (remote_sum["stdout"] or "").split(" ")[0].strip()
            if remote_digest and remote_digest != digest:
                raise RuntimeError(
                    "Yuklenen dosyanin SHA-256 ozeti uyusmuyor: yerel "
                    + digest + ", uzak " + remote_digest)
        sftp.close()
        return {"host": _label(connection), "uploaded_to": remote_path,
                "bytes": getattr(attributes, "st_size", None),
                "sha256": digest}
    finally:
        cl.close()


def download_file(a):
    import hashlib
    cl, connection = _connect(a)
    try:
        sftp = cl.open_sftp()
        local_path = os.path.abspath(a["local_path"])
        if os.path.isdir(local_path):
            local_path = os.path.join(
                local_path, a["remote_path"].rstrip("/").rsplit("/", 1)[-1])
        if os.path.exists(local_path) and not a.get("overwrite", True):
            raise RuntimeError("Yerel dosya zaten var: " + local_path)
        fd, temporary = tempfile.mkstemp(
            prefix="mcp-ssh-download-", suffix=".tmp"
        )
        os.close(fd)
        try:
            sftp.get(a["remote_path"], temporary)
            os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
            shutil.copyfile(temporary, local_path)
        finally:
            sftp.close()
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
        digest = None
        if a.get("with_checksum"):
            digest = hashlib.sha256(open(local_path, "rb").read()).hexdigest()
        return {"host": _label(connection), "downloaded_to": local_path,
                "bytes": os.path.getsize(local_path), "sha256": digest}
    finally:
        cl.close()


def run_script(a):
    cl, connection = _connect(a)
    remote = None
    try:
        interp = a.get("interpreter", "bash")
        remote = "/tmp/mcp_ssh_power_" + uuid.uuid4().hex
        sftp = cl.open_sftp()
        with sftp.open(remote, "w") as fh:
            fh.write(a["script"])
        sftp.close()
        arguments = " ".join(shlex.quote(str(x)) for x in (a.get("args") or []))
        command = "%s %s%s; code=$?; rm -f %s; exit $code" % (
            shlex.quote(interp), shlex.quote(remote),
            (" " + arguments) if arguments else "", shlex.quote(remote)
        )
        r = _exec(cl, command, float(a.get("timeout", 120)), a)
        return {"host": _label(connection), **r}
    finally:
        if remote:
            try:
                cleanup = cl.open_sftp()
                cleanup.remove(remote)
                cleanup.close()
            except Exception:
                pass
        cl.close()


def remote_info(a):
    cl, connection = _connect(a)
    try:
        cmds = {"uname": "uname -a", "uptime": "uptime",
                "disk": "df -h --total 2>/dev/null | tail -6",
                "mem": "free -m 2>/dev/null | head -2",
                "cpu": "nproc 2>/dev/null", "who": "who",
                # Dagitim, yuk ve dinlenen portlar: "bu sunucu ne?" sorusunun
                # asil cevabi bunlarda.
                "os_release": "cat /etc/os-release 2>/dev/null | head -4",
                "load": "cat /proc/loadavg 2>/dev/null",
                "listening": "(ss -tlnp || netstat -tlnp) 2>/dev/null | head -20"}
        if not a.get("extended", True):
            for key in ("os_release", "load", "listening"):
                cmds.pop(key, None)
        for name, command in dict(a.get("commands") or {}).items():
            cmds[str(name)] = str(command)
        info = {}
        for k, c in cmds.items():
            try:
                info[k] = _exec(cl, c, 20, a)["stdout"].strip()
            except Exception as exc:
                info[k] = "hata: %s" % exc
        return {"host": _label(connection), "info": info}
    finally:
        cl.close()


def tail_file(a):
    cl, connection = _connect(a)
    try:
        n = max(1, min(10000, _iget(a, "lines", 100)))
        command = "tail -n %d -- %s" % (n, shlex.quote(a["path"]))
        if a.get("head"):
            command = "head -n %d -- %s" % (n, shlex.quote(a["path"]))
        grep = str(a.get("grep") or "").strip()
        if grep:
            # Uzakta filtrele: 10 bin satiri cekip yerelde aramak yerine
            # yalniz ilgili satirlar gelsin.
            flags = "-i " if a.get("ignore_case", True) else ""
            command += " | grep %s-- %s" % (flags, shlex.quote(grep))
        r = _exec(cl, command, float(a.get("timeout", 30)), a)
        lines = [ln for ln in (r["stdout"] or "").splitlines()]
        return {"host": _label(connection), "path": a["path"],
                "tail": r["stdout"], "lines": len(lines),
                "stderr": r["stderr"]}
    finally:
        cl.close()


_CONN_PROPS = {
    "connection": {
        "type": "string",
        "description": "Hedef SSH MCP manifestindeki adlandirilmis profil.",
    },
    "host": {"type": "string"}, "port": {"type": "integer"},
    "user": {"type": "string"},
    "password": {"type": "string"},
    "key_path": {"type": "string",
                 "description": "Ozel anahtar dosyasi (parola yerine)."},
    "timeout": {"type": "number"},
}


def _schema(extra, required):
    props = dict(_CONN_PROPS)
    props.update(extra)
    return {"type": "object", "properties": props, "required": required}


_EXEC_PROPS = {
    "cwd": {"type": "string", "description": "Komutun calisacagi uzak dizin."},
    "env": {"type": "object",
            "description": "Komuta verilecek ortam degiskenleri."},
    "sudo": {"type": "boolean",
             "description": "sudo -n ile calistir (parola isterse hata verir)."},
    "stdin": {"type": "string", "description": "Komuta gonderilecek girdi."},
    "max_output_chars": {"type": "integer",
                         "description": "stdout kirpma siniri (vars. 200000)."},
}

TOOLS = [
    {"name": "run_command",
     "description": "Tek bir uzak sunucuda komut calistirir; stdout/stderr, "
                    "cikis kodu ve SURE doner. cwd, env, sudo ve stdin "
                    "desteklenir (komutu elle sarmalamaya gerek yok).",
     "inputSchema": _schema({"command": {"type": "string"}, **_EXEC_PROPS},
                            ["command"])},
    {"name": "run_on_many",
     "description": "AYNI komutu BIRDEN COK sunucuda PARALEL calistirir. "
                    "Sonuclar host bazinda doner ve AYNI ciktiyi veren "
                    "sunucular gruplanir (40 sunucuyu tek tek okumak yerine "
                    "'su 38'i ayni, su 2'si farkli' gorunumu).",
     "inputSchema": {"type": "object", "properties": {
         "hosts": {"type": "array", "items": {"type": "object"},
                   "description": "Her oge: host,user,password/key_path,port."},
         "connections": {"type": "array", "items": {"type": "string"},
                         "description": "Manifestteki profil adlari."},
         "command": {"type": "string"}, "timeout": {"type": "number"},
         "max_workers": {"type": "integer",
                         "description": "Es zamanli baglanti sayisi (1-32)."},
         **_EXEC_PROPS},
      "required": ["command"]}},
    {"name": "upload_file",
     "description": "Yerel dosyayi SFTP ile yukler; eksik uzak klasorleri "
                    "olusturur, mode ile izin atar, verify_checksum ile "
                    "SHA-256 dogrulamasi yapar.",
     "inputSchema": _schema({"local_path": {"type": "string"},
                             "remote_path": {"type": "string"},
                             "make_dirs": {"type": "boolean",
                                           "description": "Vars. true."},
                             "mode": {"type": "string",
                                      "description": "Sekizlik izin, or. 750."},
                             "verify_checksum": {"type": "boolean"}},
                            ["local_path", "remote_path"])},
    {"name": "download_file",
     "description": "Uzak dosyayi SFTP ile indirir; local_path klasor ise "
                    "dosya adi korunur, overwrite=false var olan dosyayi "
                    "korur, with_checksum SHA-256 dondurur.",
     "inputSchema": _schema({"remote_path": {"type": "string"},
                             "local_path": {"type": "string"},
                             "overwrite": {"type": "boolean"},
                             "with_checksum": {"type": "boolean"}},
                            ["remote_path", "local_path"])},
    {"name": "run_script",
     "description": "Verilen script metnini uzak sunucuya yukleyip "
                    "calistirir, sonra siler (vars. bash). args ile "
                    "parametre, cwd/env/sudo ile calisma baglami verilir.",
     "inputSchema": _schema({"script": {"type": "string"},
                             "interpreter": {"type": "string"},
                             "args": {"type": "array",
                                      "items": {"type": "string"}},
                             **_EXEC_PROPS},
                            ["script"])},
    {"name": "remote_info",
     "description": "Uzak host ozeti: uname, uptime, disk, bellek, cpu, "
                    "oturum acanlar, dagitim (os-release), yuk ortalamasi ve "
                    "dinlenen portlar — tek cagrida. commands ile kendi "
                    "sorgularinizi ekleyebilirsiniz.",
     "inputSchema": _schema({
         "extended": {"type": "boolean",
                      "description": "os-release/yuk/portlar (vars. true)."},
         "commands": {"type": "object",
                      "description": "{ad: komut} — ek bilgi sorgulari."}}, [])},
    {"name": "tail_file",
     "description": "Uzak dosyanin son N satirini dondurur; head=true ile "
                    "bastan okur, grep ile UZAKTA filtreler (yalniz ilgili "
                    "satirlar aktarilir).",
     "inputSchema": _schema({"path": {"type": "string"},
                             "lines": {"type": "integer"},
                             "head": {"type": "boolean"},
                             "grep": {"type": "string"},
                             "ignore_case": {"type": "boolean"},
                             **_EXEC_PROPS},
                            ["path"])},
]

HANDLERS = {"run_command": run_command, "run_on_many": run_on_many,
            "upload_file": upload_file, "download_file": download_file,
            "run_script": run_script, "remote_info": remote_info,
            "tail_file": tail_file}
''' + _RPC_BOILERPLATE


# ==========================================================================
# BOOST KATALOGU — her boost bir HEDEF curated MCP'yi guclendirir.
# match: kurulu manifest'in id/source_id/paketinde aranacak ipuclari.
# ==========================================================================
BOOSTS: list[dict[str, Any]] = [
    {
        "id": "word-power",
        "name": "Word Power",
        "target": "LibreOffice Belgeleri",
        "target_ids": ["libreoffice-suite"],
        "match": ["libreoffice-suite", "libreoffice-mcp-tools", "libreoffice"],
        "desc": "Toplu DOCX okuma/arama, belge yapisi ve placeholder analizi, "
                "tablo cikarma, belge karsilastirma, yedekli placeholder "
                "doldurma, belge birlestirme ve metadata guncelleme.",
        "code": WORD_SERVER, "pip": ["python-docx==1.2.0"],
    },
    {
        "id": "excel-power",
        "name": "Excel Power",
        "target": "LibreOffice Belgeleri",
        "target_ids": ["libreoffice-suite"],
        "match": ["libreoffice-suite", "libreoffice-mcp-tools", "libreoffice"],
        "desc": "Toplu XLSX okuma/arama, kolon profili, sayfa karsilastirma, "
                "formul denetimi, onizlemeli toplu guncelleme, kitap "
                "birlestirme, satir tekillestirme ve CSV aktarimi.",
        "code": EXCEL_SERVER, "pip": ["openpyxl==3.1.5"],
    },
    {
        "id": "filesystem-power",
        "name": "Filesystem Power",
        "target": "Filesystem (resmi)",
        "target_ids": ["filesystem-resmi"],
        "match": ["filesystem", "server-filesystem"],
        "desc": "Ozyinelemeli icerik arama (grep), kopya dosya bulma, dizin "
                "agaci, en buyuk dosyalar, toplu yeniden adlandirma.",
        "code": FILESYSTEM_SERVER, "pip": [],
    },
    {
        "id": "outlook-power",
        "name": "Outlook Power",
        "target": "Outlook (yerel masaustu)",
        "target_ids": ["outlook-yerel"],
        "match": ["outlook-yerel", "outlook-desktop", "outlook-desktop-mcp"],
        "desc": "50 maili tek seferde TAM govdesiyle oku, klasorler arasi "
                "govde aramasi, dosyaya disa aktar, klasor istatistikleri.",
        "code": OUTLOOK_SERVER, "pip": ["pywin32==312"],
    },
    {
        "id": "windows-power",
        "name": "Windows Power",
        "target": "Windows Kontrol / Bilgisayar Kontrol + OCR",
        "target_ids": ["windows-control", "computer-control-ocr"],
        "match": ["windows-control", "windows-mcp", "windows-kontrol",
                   "computer-control", "computer-control-mcp",
                   "bilgisayar-kontrol"],
        "desc": "Pano oku/yaz, acik pencereleri listele, etkin pencere, "
                "pencereyi basa getir.",
        "code": WINDOWS_SERVER, "pip": ["pywin32==312"],
    },
    {
        "id": "input-power",
        "name": "Input Power (Turkce yazim + kisayol)",
        "target": "Windows Kontrol / Bilgisayar Kontrol + OCR",
        "target_ids": ["windows-control", "computer-control-ocr"],
        "match": ["windows-control", "windows-mcp", "windows-kontrol",
                   "computer-control", "computer-control-mcp",
                   "bilgisayar-kontrol"],
        "desc": "AI'in Turkce/Unicode yazim ve kopyala-yapistir sorununu "
                "cozer: duzenden BAGIMSIZ Unicode yazim (type_text), "
                "pano+Ctrl+V yapistirma (paste_text), guvenilir kisayol "
                "gonderimi (press / press_sequence), Unicode pano oku/yaz. "
                "Bagimliliksiz (ctypes).",
        "code": INPUT_SERVER, "pip": [],
    },
    {
        "id": "git-power",
        "name": "Git Power",
        "target": "Git (resmi)",
        "target_ids": ["git-resmi"],
        "match": ["git-resmi", "mcp-server-git"],
        "desc": "Depo ozeti, dosya gecmisi, satir blame, commit arama, dal "
                "karsilastirma, en cok degisen dosyalar, katkici sayilari.",
        "code": GIT_SERVER, "pip": [],
    },
    {
        "id": "ssh-power",
        "name": "SSH Power",
        "target": "SSH",
        "target_ids": ["ssh"],
        "match": ["ssh", "ssh-mcp-server", "fangjunjie"],
        "desc": "Coklu sunucuda PARALEL komut (filo yonetimi), uzaktan script "
                "calistirma, SFTP yukle/indir, tek cagrida host ozeti, uzak "
                "log tail. Hedef MCP'deki adlandirilmis profilleri kullanir.",
        "code": SSH_SERVER, "pip": ["paramiko==5.0.0"],
    },
    {
        "id": "sqlite-power",
        "name": "SQLite Power",
        "target": "SQLite",
        "target_ids": ["sqlite"],
        "match": ["sqlite", "mcp-sqlite"],
        "desc": "Tablo/sema kesfi, salt-okunur SELECT, tablo istatistikleri, "
                "ornek satir, CSV disa aktarma.",
        "code": SQLITE_SERVER, "pip": [],
    },
    {
        "id": "web-power",
        "name": "Web Power",
        "target": "Fetch (resmi)",
        "target_ids": ["fetch-resmi"],
        "match": ["fetch-resmi", "mcp-server-fetch", "fetch"],
        "desc": "Her metodla HTTP istegi, JSON API cagrisi, baglanti/metin "
                "cikarma, URL durumu, boyut sinirli dosya indirme.",
        "code": WEB_SERVER, "pip": [],
    },
    {
        "id": "system-power",
        "name": "System Power",
        "target": "Windows-MCP",
        "target_ids": ["windows-control"],
        "match": ["windows-control", "windows-mcp"],
        "desc": "Sistem bilgisi, surec listesi, disk kullanimi, dinlenen "
                "portlar, ortam degiskenleri (salt-okunur).",
        "code": SYSTEM_SERVER, "pip": [],
    },
    {
        "id": "knowledge-power",
        "name": "Knowledge Power",
        "target": "Memory (resmi)",
        "target_ids": ["memory-resmi"],
        "match": ["memory-resmi", "server-memory", "basic-memory", "memory"],
        "desc": "Kalici not deposu: baslik+etiketli not kaydet, tam-metin "
                "ara, listele, getir, sil (diske yazilir, kalicidir).",
        "code": MEMORY_SERVER, "pip": [],
    },
]


# -- uzanti kurulumu -------------------------------------------------------
def _managed_pythons() -> list[Path]:
    base = paths.runtimes_root() / "python"
    if not base.exists():
        return []
    relative = Path("python.exe" if sys.platform == "win32" else "bin/python3")
    candidates = [
        directory / relative
        for directory in base.iterdir()
        if directory.is_dir() and (directory / relative).is_file()
    ]
    def version_key(path: Path) -> tuple[int, ...]:
        match = re.search(r"(?<!\d)(\d+)\.(\d+)(?:\.(\d+))?", path.parent.name)
        return tuple(int(part or 0) for part in match.groups()) if match else ()
    return sorted(candidates, key=version_key, reverse=True)


def python_candidates() -> list[list[str]]:
    """venv olusturabilecek TUM yorumlayici adaylari (oncelik sirali).

    Tek aday donmek kirilgandi: yonetilen runtime bir gomulu (embeddable) ya
    da ensurepip'siz dagitimsa ``python -m venv`` her boost'ta ayni hatayla
    coker ve kullanicinin sistem Python'i hic denenmez."""
    out: list[list[str]] = []

    def add(cmd: list[str]) -> None:
        if cmd and cmd not in out:
            out.append(cmd)

    for managed in _managed_pythons():
        add([str(managed)])

    if not getattr(sys, "frozen", False) and Path(sys.executable).is_file():
        add([sys.executable])

    py_launcher = shutil.which("py")
    if py_launcher:
        add([py_launcher, "-3"])

    python_exe = shutil.which("python")
    if python_exe:
        add([python_exe])

    python3_exe = shutil.which("python3")
    if python3_exe:
        add([python3_exe])

    common_roots = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        common_roots.append(
            Path(local_app_data) / "Programs" / "Python")
    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_name)
        if base:
            common_roots.extend(
                Path(base) / version
                for version in (
                    "Python314", "Python313", "Python312",
                    "Python311", "Python310",
                )
            )

    candidates: list[Path] = []

    for root in common_roots:
        if not str(root):
            continue
        if root.name.lower() == "python":
            candidates.extend(root.glob("Python*/python.exe"))
        else:
            candidates.append(root / "python.exe")

    for candidate in candidates:
        if candidate.exists():
            add([str(candidate)])

    if not out:
        raise RuntimeError(
            "Python 3 bulunamadi. Python 3 kurulu olmali ve PATH'e eklenmeli."
        )
    return out


def python_for_venv() -> list[str]:
    """Windows dahil her ortamda venv olusturabilecek gercek Python'i bul."""
    return python_candidates()[0]


def _log_tail(log_path: Path, lines: int = 12) -> str:
    """Kurulum/probe gunlugunun son anlamli satirlari (hata mesajina eklenir).

    Kurulum bir alt surecte (venv/pip) coktugunde ham CalledProcessError
    yalniz cikis kodunu gosterir; asil neden (ag hatasi, eksik ensurepip,
    tekerlek bulunamadi, uzun yol) gunlukte kalir ve kullanici onu asla
    gormez. Sebebi hatanin ICINE tasi."""
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    meaningful = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    return "\n".join(meaningful[-lines:])


def _run_logged(command: list[str], log_path: Path, *,
                timeout: int = 900) -> None:
    no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if sys.platform == "win32" else 0)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8", errors="replace") as log:
        log.write("\n$ " + subprocess.list2cmdline(command) + "\n")
        log.flush()
        try:
            subprocess.run(
                command,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                creationflags=no_window,
            )
        except subprocess.TimeoutExpired as exc:
            log.flush()
            raise RuntimeError(
                f"Komut {timeout} sn icinde bitmedi: "
                f"{subprocess.list2cmdline(command)}"
                + _detail_suffix(_log_tail(log_path))
            ) from exc
        except subprocess.CalledProcessError as exc:
            log.flush()
            raise RuntimeError(
                f"Komut basarisiz (cikis kodu {exc.returncode}): "
                f"{subprocess.list2cmdline(command)}"
                + _detail_suffix(_log_tail(log_path))
            ) from exc


def _detail_suffix(detail: str) -> str:
    return f"\n--- gunluk sonu ---\n{detail}" if detail else ""


def make_venv(extension_dir: Path,
              pips: list[str]) -> tuple[Path, dict[str, str]]:
    """Her boost icin yalitilmis Python ortami ve bagimlilik kaydi kur."""
    venv = extension_dir / "venv"
    py = venv / ("Scripts/python.exe" if sys.platform == "win32"
                 else "bin/python")
    install_log = extension_dir / "logs" / "install.log"

    print(f"{C['dim']}Yalitilmis Python ortami hazirlaniyor.{C['r']}")
    # Adaylari SIRAYLA dene: yonetilen runtime venv/ensurepip'siz olabilir;
    # boyle bir kurulumda tek adayla her boost ayni hatayla coker. Ilk basarili
    # yorumlayici kullanilir, hepsi coktuyse TUM sebepler birlikte bildirilir.
    failures: list[str] = []
    for candidate in python_candidates():
        if venv.exists():
            _remove_tree(venv)
        try:
            _run_logged(
                [*candidate, "-m", "venv", str(venv)],
                install_log,
                timeout=300,
            )
        except (RuntimeError, OSError) as exc:
            failures.append(f"{subprocess.list2cmdline(candidate)}: {exc}")
            continue
        if py.exists():
            break
        failures.append(
            f"{subprocess.list2cmdline(candidate)}: venv olustu ama "
            f"{py.name} uretilmedi"
        )
    else:
        raise RuntimeError(
            "Hicbir Python yorumlayicisiyla yalitilmis ortam kurulamadi:\n"
            + "\n".join(failures)
        )

    if pips:
        print(f"{C['dim']}Bagimliliklar yukleniyor: "
              f"{', '.join(pips)}.{C['r']}")
        _run_logged(
            # --prefer-binary: derleyicisi olmayan makinede kaynak paketten
            # derleme denemesi kurulumu bosuna cokertmesin.
            [str(py), "-m", "pip", "install", "--no-input", "--prefer-binary",
             "--disable-pip-version-check", *pips],
            install_log,
        )
        _run_logged(
            [str(py), "-m", "pip", "check"],
            install_log,
            timeout=120,
        )

    if not py.exists():
        raise RuntimeError("Uzanti Python ortami olusturulamadi")

    no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if sys.platform == "win32" else 0)
    result = subprocess.run(
        [str(py), "-m", "pip", "list", "--format=json",
         "--disable-pip-version-check"],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=no_window,
    )
    installed = {
        str(item["name"]): str(item["version"])
        for item in json.loads(result.stdout)
        if isinstance(item, dict) and item.get("name") and item.get("version")
    }
    return py, installed


async def _probe_extension(
        command: list[str], root: Path,
        env: dict[str, str] | None = None) -> dict[str, Any]:
    """Uzantiyi gercek MCP protokoluyle initialize + tools/list test et.

    Hafif inline istemci — mcpcore'a bagimlilik yok; EXE farkli makinede
    de calisir.
    """
    log_path = root / "logs" / "probe.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if sys.platform == "win32" else 0)
    stderr_log = open(log_path, "ab")
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=stderr_log,
            env={**os.environ, **(env or {})},
            cwd=str(root),
            creationflags=no_window,
            limit=32 * 1024 * 1024,
        )
    finally:
        stderr_log.close()
    stdin = proc.stdin
    stdout = proc.stdout
    if stdin is None or stdout is None:
        proc.terminate()
        await proc.wait()
        raise RuntimeError("Uzanti probe stdio kanallari acilamadi")
    msg_id = 0

    async def _rpc(method: str, params: dict, timeout: float = 30):
        nonlocal msg_id
        msg_id += 1
        line = json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method,
                           "params": params}, ensure_ascii=False) + "\n"
        stdin.write(line.encode("utf-8"))
        await stdin.drain()
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise RuntimeError(f"{method}: {timeout}s zaman asimi")
            raw_bytes = await asyncio.wait_for(stdout.readline(),
                                               timeout=remaining)
            if not raw_bytes:
                raise RuntimeError(f"{method}: surec yanit vermeden kapandi")
            raw_text = raw_bytes.decode("utf-8", "replace").strip()
            if not raw_text:
                continue
            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(msg["error"].get("message", "MCP hatasi"))
                return msg.get("result", {})

    try:
        init_result = await _rpc("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "clientInfo": {
                "name": "mcp-power-boost",
                "version": EXTENDER_VERSION,
            },
        }, timeout=90)
        server_info = init_result.get("serverInfo", {})
        notify = json.dumps({"jsonrpc": "2.0",
                              "method": "notifications/initialized",
                              "params": {}}) + "\n"
        stdin.write(notify.encode("utf-8"))
        await stdin.drain()
        result = await _rpc("tools/list", {}, timeout=30)
        tools = result.get("tools", [])
        names = [str(tool.get("name", "")) for tool in tools]
        if not tools or any(not name for name in names):
            raise RuntimeError("Uzanti gecerli tool listesi dondurmedi")
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise RuntimeError(
                "Uzanti icinde yinelenen tool adlari: "
                + ", ".join(duplicates)
            )
        return {"server_info": dict(server_info), "tools": names}
    except Exception as exc:
        # Uzanti surecinin stderr'i probe.log'a akar. Ham mesaj ("surec yanit
        # vermeden kapandi") sebebi gizler; gercek traceback'i (eksik modul,
        # DLL, sozdizimi) hatanin icine tasi.
        raise RuntimeError(str(exc) + _detail_suffix(_log_tail(log_path))) \
            from exc
    finally:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        await asyncio.sleep(0)


def _gateway_candidate_ports() -> list[int]:
    """Calisan/ayarlanmis gateway portlarini otoriter kaynaklardan bul.

    Eski Boost Center yalniz 8787-8797 araligini tarardi. Kullanici tercih
    edilen portu degistirdiyse extension diske kuruluyor fakat calisan hedef
    MCP yeniden yuklenmedigi icin UI ile AI katalogu ayrisiyordu.
    """
    ports: list[int] = []

    def add(value: Any, *, window: bool = False) -> None:
        try:
            port = int(str(value).strip())
        except (TypeError, ValueError):
            return
        candidates = range(port, min(port + 11, 65536)) if window else (port,)
        for candidate in candidates:
            if 1 <= candidate <= 65535 and candidate not in ports:
                ports.append(candidate)

    add(os.environ.get("MCPCORE_PORT"), window=True)
    homes: list[Path] = []
    for home in [_Paths.home(), *_Paths._probe_homes()]:
        if home not in homes:
            homes.append(home)
    for home in homes:
        lock_path = home / "runtime" / "app.lock.json"
        try:
            lock_data = json.loads(lock_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            lock_data = {}
        if isinstance(lock_data, dict):
            add(lock_data.get("port"))
            try:
                dashboard = urllib.parse.urlparse(
                    str(lock_data.get("dashboard_url") or ""))
                add(dashboard.port)
            except ValueError:
                pass

        db = home / "history" / "core.db"
        try:
            connection = sqlite3.connect(
                f"file:{db}?mode=ro", uri=True, timeout=0.5)
            try:
                row = connection.execute(
                    "SELECT v FROM kv WHERE ns='settings' "
                    "AND k='preferred_port'"
                ).fetchone()
            finally:
                connection.close()
            raw = json.loads(row[0]) if row and row[0] else None
            add(raw, window=True)
        except (OSError, sqlite3.Error, json.JSONDecodeError):
            pass

    # Varsayilan/legacy aralik her zaman son fallback'tir.
    add(8787, window=True)
    return ports


def _gateway_status(target_id: str) -> dict[str, Any] | None:
    for port in _gateway_candidate_ports():
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/overview",
                    timeout=0.5) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError, urllib.error.URLError):
            continue
        target = next((m for m in data.get("mcps", [])
                       if m.get("id") == target_id), None)
        if target is not None:
            return {"port": port, "running": bool(target.get("running"))}
    return None


def _gateway_action(port: int, target_id: str, action: str) -> None:
    payload = json.dumps(
        {"id": target_id, "action": action}
    ).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/mcps/action",
        data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(
            f"MCP-CORE {action} islemi basarisiz: {detail or exc}"
        ) from exc
    if not result.get("ok"):
        raise RuntimeError(
            f"MCP-CORE {action} islemi basarisiz: {result}"
        )


def _gateway_tools(port: int, target_id: str) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"id": target_id})
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/mcps/tools?{query}",
                timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        raise RuntimeError(
            "MCP-CORE tool envanteri okunamadi: " + str(exc)
        ) from exc
    return [
        tool for tool in result.get("tools", [])
        if isinstance(tool, dict) and tool.get("name")
    ]


def _assert_no_tool_collisions(
        candidate_tools: list[str], live_tools: list[dict[str, Any]],
        replaced_tools: list[str] | None = None) -> None:
    occupied = {
        str(tool["name"]) for tool in live_tools
        if str(tool["name"]) not in set(replaced_tools or [])
    }
    collisions = sorted(occupied.intersection(candidate_tools))
    if collisions:
        raise RuntimeError(
            "Tool adi hedef MCP veya baska bir uzantiyla cakisti: "
            + ", ".join(collisions)
        )


def _remove_tree(path: Path) -> None:
    for attempt in range(4):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if attempt == 3:
                raise
            time.sleep(0.15 * (attempt + 1))


def generate(boost: dict, target_mf: dict) -> dict[str, Any]:
    """Boost'u geri alinabilir transaction ile kur ve calisan hedefi yenile."""
    target_id = str(target_mf["id"])
    target_root = Path(target_mf.get("_root") or
                       (resolve_mcps_root() / target_id))
    if not (target_root / "manifest.json").exists():
        raise RuntimeError(
            f"Hedef MCP artik kurulu degil: {target_id}"
        )
    extensions_dir = target_root / "extensions"
    extensions_dir.mkdir(parents=True, exist_ok=True)
    final_root = extensions_dir / boost["id"]
    existing_descriptor = None
    if (final_root / "extension.json").exists():
        try:
            existing_descriptor = json.loads(
                (final_root / "extension.json").read_text(encoding="utf-8-sig")
            )
        except (OSError, json.JSONDecodeError):
            existing_descriptor = None
        if not isinstance(existing_descriptor, dict):
            existing_descriptor = None

    gateway = _gateway_status(target_id)
    was_running = bool(gateway and gateway["running"])
    temp_base = (
        Path(tempfile.gettempdir()) / "mcp-core-personal" / "power-boost"
    )
    temp_base.mkdir(parents=True, exist_ok=True)
    tx_root = Path(tempfile.mkdtemp(
        prefix=f"{slug(boost['id'])}-", dir=temp_base
    ))
    stage_root = tx_root / "stage"
    backup_root = tx_root / "backup"
    promoted = False
    old_moved = False
    cleanup_transaction = True
    try:
        probe_env = {
            "MCP_POWER_TARGET_MANIFEST": str(target_root / "manifest.json")
        }
        for sub in ("logs", "state"):
            (stage_root / sub).mkdir(parents=True, exist_ok=True)
        server_path = stage_root / "server.py"
        server_path.write_text(boost["code"], encoding="utf-8")
        python, dependency_versions = make_venv(
            stage_root, list(boost.get("pip", []))
        )
        probe = asyncio.run(
            _probe_extension(
                [str(python), str(server_path)], stage_root, probe_env
            )
        )
        print(f"{C['ok']}OK{C['r']} Protokol dogrulamasi: "
              f"{len(probe['tools'])} tool")

        if final_root.exists() and (final_root / "state").exists():
            shutil.copytree(
                final_root / "state",
                stage_root / "state",
                dirs_exist_ok=True,
            )

        if was_running and gateway:
            _assert_no_tool_collisions(
                probe["tools"],
                _gateway_tools(gateway["port"], target_id),
                list((existing_descriptor or {}).get("tools", [])),
            )

        relative_python = ("venv/Scripts/python.exe" if sys.platform == "win32"
                           else "venv/bin/python")
        now = time.time()
        descriptor = {
            "schema_version": 2,
            "id": boost["id"],
            "name": boost["name"],
            "version": boost.get("version", EXTENDER_VERSION),
            "extender_version": EXTENDER_VERSION,
            "target_id": target_id,
            "target_source_id": target_mf.get("source_id", ""),
            "target_package": dict(
                target_mf.get("install") or {}
            ).get("package", ""),
            "target_name": target_mf.get("name", target_id),
            "description": boost["desc"],
            "enabled": True,
            "content_sha256": hashlib.sha256(
                server_path.read_bytes()
            ).hexdigest(),
            "requirements": list(boost.get("pip", [])),
            "dependency_versions": dependency_versions,
            "dependency_check": (
                "ok" if boost.get("pip") else "not_required"
            ),
            "tools": probe["tools"],
            "server_info": probe["server_info"],
            "install": {
                "type": "stdio",
                "package": "",
                "command": [
                    "${EXTENSION_ROOT}/" + relative_python,
                    "${EXTENSION_ROOT}/server.py",
                ],
                "args": [],
                "env": {
                    "MCP_POWER_TARGET_MANIFEST":
                        "${TARGET_ROOT}/manifest.json",
                },
                "cwd": "${EXTENSION_ROOT}",
                "initialize_timeout": 90,
            },
            "created": (
                existing_descriptor.get("created", now)
                if isinstance(existing_descriptor, dict) else now
            ),
            "updated": now,
        }
        (stage_root / "extension.json").write_text(
            json.dumps(descriptor, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if was_running and gateway:
            print(f"{C['dim']}Hedef MCP durduruluyor...{C['r']}")
            _gateway_action(gateway["port"], target_id, "stop")
        if final_root.exists():
            shutil.move(str(final_root), str(backup_root))
            old_moved = True
        shutil.move(str(stage_root), str(final_root))
        promoted = True
        final_python = final_root / relative_python
        final_probe = asyncio.run(
            _probe_extension(
                [str(final_python), str(final_root / "server.py")],
                final_root,
                probe_env,
            )
        )
        if final_probe["tools"] != probe["tools"]:
            raise RuntimeError(
                "Nihai yoldaki tool listesi staging sonucuyla uyusmuyor"
            )
        if was_running and gateway:
            print(f"{C['dim']}Hedef MCP uzantiyla baslatiliyor...{C['r']}")
            _gateway_action(gateway["port"], target_id, "start")
            live_names = {
                str(tool["name"])
                for tool in _gateway_tools(gateway["port"], target_id)
            }
            missing = sorted(set(probe["tools"]) - live_names)
            if missing:
                raise RuntimeError(
                    "Uzanti basladi ancak tool'lar yayinlanmadi: "
                    + ", ".join(missing)
                )
        return descriptor
    except Exception as original:
        if was_running and gateway:
            try:
                current = _gateway_status(target_id)
                if current and current["running"]:
                    _gateway_action(gateway["port"], target_id, "stop")
            except Exception:
                pass
        rollback_errors = []
        if promoted:
            try:
                _remove_tree(final_root)
            except Exception as exc:
                rollback_errors.append("yeni uzanti kaldirilamadi: " + str(exc))
        if old_moved and backup_root.exists():
            try:
                if final_root.exists():
                    raise RuntimeError("nihai hedef hala dolu")
                shutil.move(str(backup_root), str(final_root))
            except Exception as exc:
                rollback_errors.append("eski uzanti geri alinamadi: " + str(exc))
        if was_running and gateway:
            try:
                _gateway_action(gateway["port"], target_id, "start")
            except Exception as exc:
                rollback_errors.append("hedef yeniden baslatilamadi: " + str(exc))
        if rollback_errors:
            cleanup_transaction = False
            raise RuntimeError(
                f"{original}; rollback tamamlanamadi: "
                + "; ".join(rollback_errors)
                + f". Korunan transaction: {tx_root}"
            ) from original
        cleanup_transaction = False
        raise RuntimeError(
            f"{original}. Tani transaction'i korundu: {tx_root}"
        ) from original
    finally:
        if cleanup_transaction:
            try:
                _remove_tree(tx_root)
            except OSError:
                pass


def remove_extension(extension: dict) -> None:
    root = Path(extension["_root"])
    target_id = str(extension["target_id"])
    gateway = _gateway_status(target_id)
    was_running = bool(gateway and gateway["running"])
    temp_base = (
        Path(tempfile.gettempdir()) / "mcp-core-personal" / "power-boost"
    )
    temp_base.mkdir(parents=True, exist_ok=True)
    tx_root = Path(tempfile.mkdtemp(
        prefix=f"remove-{slug(root.name)}-", dir=temp_base
    ))
    backup = tx_root / "backup"
    cleanup_transaction = True
    if was_running and gateway:
        _gateway_action(gateway["port"], target_id, "stop")
    try:
        shutil.move(str(root), str(backup))
        if was_running and gateway:
            _gateway_action(gateway["port"], target_id, "start")
    except Exception as original:
        rollback_errors = []
        if backup.exists() and not root.exists():
            try:
                shutil.move(str(backup), str(root))
            except Exception as exc:
                rollback_errors.append("uzanti geri alinamadi: " + str(exc))
        if was_running and gateway:
            try:
                _gateway_action(gateway["port"], target_id, "start")
            except Exception as exc:
                rollback_errors.append("hedef yeniden baslatilamadi: " + str(exc))
        if rollback_errors:
            cleanup_transaction = False
            raise RuntimeError(
                f"{original}; rollback tamamlanamadi: "
                + "; ".join(rollback_errors)
                + f". Korunan transaction: {tx_root}"
            ) from original
        raise
    finally:
        if cleanup_transaction:
            try:
                _remove_tree(tx_root)
            except OSError:
                pass


def diagnose_extension(extension: dict, *, probe: bool = False) -> dict:
    """Kurulu uzantinin dosya, hedef, butunluk ve protokol durumunu denetle."""
    root = Path(extension["_root"])
    target_id = str(extension.get("target_id") or "")
    errors: list[str] = [
        str(item) for item in extension.get("_descriptor_errors", [])
        if str(item).strip()
    ]
    warnings: list[str] = []
    targets = {str(item["id"]): item for item in installed_mcps()}
    target = targets.get(target_id)
    owner_target_id = str(extension.get("_owner_target_id") or "")
    if owner_target_id and target_id != owner_target_id:
        errors.append(
            "Descriptor hedef kimligi uzantinin bulundugu MCP ile uyusmuyor"
        )
    if target is None:
        errors.append(f"Hedef MCP kurulu degil: {target_id or '?'}")
    elif root.parent.parent.resolve() != Path(target["_root"]).resolve():
        errors.append("Uzanti hedef MCP klasorunun disinda")
    elif (extension.get("target_source_id")
          and extension.get("target_source_id") != target.get("source_id")):
        warnings.append("Hedef MCP kaynak kimligi kurulumdan sonra degismis")
    elif (extension.get("target_package")
          and extension.get("target_package")
          != dict(target.get("install") or {}).get("package", "")):
        warnings.append("Hedef MCP paket tarifi kurulumdan sonra degismis")

    try:
        current_boost = boost_by_id(str(extension.get("id") or root.name))
    except RuntimeError:
        current_boost = None
        warnings.append("Bu uzanti artik extender katalogunda tanimli degil")
    # Uyumluluk kurulumla AYNI olcutle denetlenir: descriptor.target_id'yi
    # target_ids'te birebir aramak yanlis pozitif uretir (kurulum id/source_id/
    # paket VEYA match alt-dizesi ile eslesebilir). Hedef hala boost'un
    # kimligiyle eslesiyorsa uyumludur.
    if (current_boost is not None and target is not None
            and not target_matches_boost(target, current_boost)):
        errors.append("Uzanti artik bu hedef MCP kimligiyle uyumlu degil")

    try:
        schema_version = int(extension.get("schema_version", 1))
    except (TypeError, ValueError):
        schema_version = 0
        errors.append("Extension descriptor schema_version gecersiz")
    if schema_version < 2:
        warnings.append("Eski extension descriptor semasi; yeniden kurulum onerilir")
    if extension.get("extender_version") != EXTENDER_VERSION:
        warnings.append(
            "Uzanti guncel extender surumuyle yeniden uretilmeli"
        )
    if extension.get("requirements") and not extension.get("dependency_versions"):
        warnings.append("Cozulmus bagimlilik surum kaydi yok")
    if (extension.get("requirements")
            and extension.get("dependency_check") != "ok"):
        warnings.append("Bagimlilik dogrulama kaydi eksik veya basarisiz")
    recorded_tools = [str(item) for item in extension.get("tools", [])]
    duplicates = sorted({
        item for item in recorded_tools if recorded_tools.count(item) > 1
    })
    if duplicates:
        errors.append("Descriptor yinelenen tool adi iceriyor: "
                      + ", ".join(duplicates))

    server = root / "server.py"
    if not server.is_file():
        errors.append("server.py eksik")
    expected_hash = str(extension.get("content_sha256") or "")
    if expected_hash and server.is_file():
        try:
            actual_hash = hashlib.sha256(server.read_bytes()).hexdigest()
        except OSError as exc:
            errors.append("server.py okunamadi: " + str(exc))
        else:
            if actual_hash != expected_hash:
                errors.append("server.py butunluk ozeti uyusmuyor")
    elif not expected_hash:
        warnings.append("Butunluk ozeti yok; eski uzanti surumu")

    command: list[str] = []
    probe_env: dict[str, str] = {}
    if target is not None:
        try:
            recipe = dict(extension.get("install") or {})
            if not recipe:
                raise RuntimeError("install tarifi yok")
            replacements = {
                "${EXTENSION_ROOT}": str(root),
                "${TARGET_ROOT}": str(Path(target["_root"])),
            }
            def _resolve(value):
                if not isinstance(value, str):
                    return value
                replaced = False
                for marker, path_val in replacements.items():
                    if marker in value:
                        value = value.replace(marker, path_val)
                        replaced = True
                if replaced:
                    value = os.path.normpath(value)
                return value
            command = (
                [_resolve(v) for v in recipe.get("command", [])]
                + [_resolve(v) for v in recipe.get("args", [])]
            )
            probe_env = {
                str(key): str(_resolve(value))
                for key, value in dict(recipe.get("env") or {}).items()
            }
            if not command:
                errors.append("Calistirma komutu bos")
            elif os.path.isabs(command[0]) and not Path(command[0]).is_file():
                errors.append(f"Calistirici bulunamadi: {command[0]}")
        except Exception as exc:
            errors.append(f"Calistirma tarifi gecersiz: {exc}")

    discovered: list[str] = []
    if probe and not errors:
        try:
            result = asyncio.run(
                _probe_extension(command, root, probe_env)
            )
            discovered = list(result["tools"])
            recorded = recorded_tools
            if recorded and discovered != recorded:
                warnings.append("Kayitli ve canli tool listeleri farkli")
        except Exception as exc:
            errors.append(f"Protokol dogrulamasi basarisiz: {exc}")
    return {
        "id": extension.get("id", root.name),
        "name": extension.get("name", root.name),
        "target_id": target_id,
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "tools": discovered or recorded_tools,
    }


def _scanned_roots_note() -> str:
    """Taranan mcps/ kokleri — "kurulu MCP/boost gorunmuyor" sikayetinin
    tek cozumu hangi klasorlere bakildigini SOYLEMEKTIR."""
    lines = []
    for root in candidate_mcps_roots():
        count = len(_mcps_in_root(root)) if root.exists() else 0
        state = f"{count} MCP" if root.exists() else "yok"
        lines.append(f"  - {root} ({state})")
    return "Taranan konumlar:\n" + "\n".join(lines)


def print_inventory() -> None:
    mcps = installed_mcps()
    if not mcps:
        print("Hic MCP kurulu degil.")
        print(_scanned_roots_note())
        return
    print(_scanned_roots_note() + "\n")
    for manifest in mcps:
        print(f"{manifest.get('name', manifest['id'])} [{manifest['id']}]")
        extensions = installed_extensions(manifest)
        if not extensions:
            print("  - Power-Boost yok")
        for extension in extensions:
            if extension.get("_descriptor_errors"):
                state = "bozuk"
            else:
                state = "etkin" if extension.get("enabled", True) else "kapali"
            print(
                f"  - {extension.get('name', extension['id'])} "
                f"[{extension['id']}] ({state}, "
                f"{len(extension.get('tools', []))} tool)"
            )


def print_diagnostics(*, probe: bool = False) -> bool:
    extensions = installed_extensions()
    if not extensions:
        print("Kurulu Power-Boost yok.")
        print(_scanned_roots_note())
        return True
    all_ok = True
    for extension in extensions:
        try:
            result = diagnose_extension(extension, probe=probe)
        except Exception as exc:
            result = {
                "id": extension.get("id", "?"),
                "name": extension.get("name", extension.get("id", "?")),
                "target_id": extension.get("target_id", ""),
                "ok": False,
                "errors": ["Saglik denetimi tamamlanamadi: " + str(exc)],
                "warnings": [],
                "tools": [],
            }
        all_ok = all_ok and result["ok"]
        marker = "OK" if result["ok"] else "HATA"
        print(
            f"[{marker}] {result['name']} -> {result['target_id']} "
            f"({len(result['tools'])} tool)"
        )
        for warning in result["warnings"]:
            print(f"  UYARI: {warning}")
        for error in result["errors"]:
            print(f"  HATA: {error}")
    return all_ok


def _catalog_path() -> Path | None:
    candidates = [
        Path(__file__).resolve().parents[1] / "mcpcore" / "catalog"
        / "curated.json",
    ]
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.insert(
            0, Path(bundle_root) / "mcpcore" / "catalog" / "curated.json"
        )
    return next((path for path in candidates if path.is_file()), None)


def audit_catalog() -> bool:
    """Boost hedeflerini, tanimlarini ve server kodlarini statik denetle."""
    errors: list[str] = []
    warnings: list[str] = []
    ids = [str(boost.get("id") or "") for boost in BOOSTS]
    if any(not item for item in ids):
        errors.append("Kimligi bos Power-Boost tanimi var")
    duplicate_boosts = sorted({item for item in ids if ids.count(item) > 1})
    if duplicate_boosts:
        errors.append("Yinelenen boost kimligi: " + ", ".join(duplicate_boosts))

    catalog_path = _catalog_path()
    if catalog_path is None:
        warnings.append("curated.json bulunamadi; hedef katalog denetimi atlandi")
        catalog_ids: set[str] = set()
    else:
        try:
            catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
            entries = catalog.get("entries", [])
            catalog_ids = {
                str(entry["id"]) for entry in entries
                if isinstance(entry, dict) and entry.get("id")
            }
        except (OSError, ValueError) as exc:
            errors.append("curated.json okunamadi: " + str(exc))
            catalog_ids = set()

    server_names: dict[str, str] = {}
    tool_prefixes: dict[str, str] = {}
    tool_names: dict[str, str] = {}
    for boost in BOOSTS:
        boost_id = str(boost.get("id") or "<kimlik-yok>")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,59})", boost_id):
            errors.append(f"{boost_id}: gecersiz boost kimligi")
        for field in ("name", "target", "desc"):
            if not str(boost.get(field) or "").strip():
                errors.append(f"{boost_id}: {field} bos")
        target_ids = [str(item) for item in boost.get("target_ids", [])]
        if not target_ids:
            errors.append(f"{boost_id}: target_ids bos")
        matches = [str(item) for item in boost.get("match", []) if str(item)]
        if not matches:
            errors.append(f"{boost_id}: match ipuclari bos")
        stale = sorted(set(target_ids) - catalog_ids) if catalog_ids else []
        if stale:
            errors.append(
                f"{boost_id}: katalogda olmayan hedef: {', '.join(stale)}"
            )
        requirements = [str(item) for item in boost.get("pip", [])]
        unpinned = [
            item for item in requirements
            if not re.fullmatch(r"[A-Za-z0-9_.-]+==[^=<>!~\s]+", item)
        ]
        if unpinned:
            errors.append(
                f"{boost_id}: tam sabitlenmemis bagimlilik: "
                + ", ".join(unpinned)
            )

        code = boost.get("code")
        if not isinstance(code, str) or not code.strip():
            errors.append(f"{boost_id}: server kodu bos")
            continue
        try:
            tree = ast.parse(code, filename=f"<{boost_id}>")
            compile(tree, f"<{boost_id}>", "exec")
        except (SyntaxError, ValueError, TypeError) as exc:
            errors.append(f"{boost_id}: server kodu derlenemedi: {exc}")
            continue

        assignments: dict[str, Any] = {}
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            for target in targets:
                if isinstance(target, ast.Name):
                    if value is None:
                        assignments.setdefault(target.id, None)
                        continue
                    try:
                        assignments[target.id] = ast.literal_eval(value)
                    except (ValueError, TypeError):
                        assignments.setdefault(target.id, None)
        for symbol in ("SERVER_NAME", "TOOLS", "HANDLERS"):
            if symbol not in assignments:
                errors.append(f"{boost_id}: server sembolu eksik: {symbol}")
        server_name = assignments.get("SERVER_NAME")
        prefix = assignments.get("TOOL_PREFIX", "")
        if not isinstance(server_name, str) or not server_name:
            errors.append(f"{boost_id}: SERVER_NAME gecersiz")
        elif server_name in server_names:
            errors.append(
                f"{boost_id}: SERVER_NAME {server_names[server_name]} ile cakisti"
            )
        else:
            server_names[server_name] = boost_id
        if not isinstance(prefix, str):
            errors.append(f"{boost_id}: TOOL_PREFIX gecersiz")
            prefix = ""
        elif prefix and prefix in tool_prefixes:
            errors.append(
                f"{boost_id}: TOOL_PREFIX {tool_prefixes[prefix]} ile cakisti"
            )
        elif prefix:
            tool_prefixes[prefix] = boost_id
        tools = assignments.get("TOOLS")
        if isinstance(tools, list):
            if not tools:
                errors.append(f"{boost_id}: statik TOOLS listesi bos")
            local_names: set[str] = set()
            for tool in tools:
                raw_name = str(tool.get("name") or "") \
                    if isinstance(tool, dict) else ""
                if not raw_name:
                    errors.append(f"{boost_id}: adi bos tool tanimi")
                    continue
                final_name = (
                    prefix + raw_name
                    if prefix and not raw_name.startswith(prefix) else raw_name
                )
                if final_name in local_names:
                    errors.append(f"{boost_id}: yinelenen tool: {final_name}")
                local_names.add(final_name)
                if final_name in tool_names:
                    errors.append(
                        f"{boost_id}: tool {final_name} "
                        f"{tool_names[final_name]} ile cakisti"
                    )
                else:
                    tool_names[final_name] = boost_id
        if "_validate_tools()" not in code:
            errors.append(f"{boost_id}: baslangicta tool dogrulamasi yok")

    covered = {
        str(target)
        for boost in BOOSTS
        for target in boost.get("target_ids", [])
    }
    print(
        f"Katalog: {len(catalog_ids)} MCP, {len(BOOSTS)} boost, "
        f"{len(covered)} guclendirilen hedef"
    )
    for warning in warnings:
        print("UYARI: " + warning)
    for error in errors:
        print("HATA: " + error)
    if not errors:
        print("OK: Boost hedefleri, tanimlari ve server kodlari uyumlu.")
    return not errors


# -- akislar --------------------------------------------------------------
def flow_boost() -> None:
    labels = [f"{b['name']}  {C['dim']}-> {b['target']}{C['r']}"
              for b in BOOSTS]
    choice = menu("Power-Boost Sec", labels)
    if choice == 0:
        return
    boost = BOOSTS[choice - 1]

    header(f"Boost: {boost['name']}")
    print(f"{boost['desc']}\n")
    print(f"{C['b']}Hedef MCP:{C['r']} {boost['target']}")

    targets = find_targets(boost["match"], boost.get("target_ids"))
    if not targets:
        # KURALA UYGUN: hedef kurulu degilse HATA ver, uretme.
        print(f"\n{C['bad']}HATA:{C['r']} '{boost['target']}' kurulu degil.")
        print(f"{C['dim']}Once MCP-CORE panelinden 'MCP Ara' ile bu MCP'yi "
              f"kurun, sonra bu boost'u tekrar calistirin.{C['r']}")
        print(f"{C['dim']}{_scanned_roots_note()}{C['r']}")
        pause()
        return
    if len(targets) > 1:
        target_choice = menu(
            "Hedef MCP Sec",
            [
                f"{item.get('name', item['id'])} [{item['id']}]"
                for item in targets
            ],
        )
        if target_choice == 0:
            return
        target = targets[target_choice - 1]
    else:
        target = targets[0]

    print(f"{C['ok']}Bulundu:{C['r']} {target.get('name')} "
          f"{C['dim']}(v{target.get('version', '?')}){C['r']}")
    if boost.get("pip"):
        print(f"\n{C['warn']}Gereksinim:{C['r']} {', '.join(boost['pip'])} "
              f"(boost'un kendi venv'ine kurulur)")

    current = extension_root(target, boost["id"])
    if current.exists():
        if menu("Bu boost zaten kurulu", ["Ustune yaz (yeniden uret)"],
                back="Vazgec") != 1:
            return

    if menu("Onayla", [f"'{boost['name']}' uret ve etkinlestir"],
            back="Vazgec") != 1:
        return
    print()
    try:
        descriptor = generate(boost, target)
    except Exception as exc:
        print(f"\n{C['bad']}HATA:{C['r']} {exc}")
        print(f"{C['dim']}Uzanti etkinlestirilmedi; onceki surum varsa "
              f"geri yuklendi.{C['r']}")
        pause()
        return
    tool_count = len(descriptor.get("tools", []))
    print(f"\n{C['b']}Hazir!{C['r']} '{descriptor['name']}' -> "
          f"'{descriptor['target_name']}' ({C['ok']}+{tool_count} tool{C['r']})")
    gw = _gateway_status(target["id"])
    if gw and gw["running"]:
        print(f"{C['ok']}MCP baslatildi{C['r']} — tool'lar panelde gorunuyor.")
    elif gw:
        print(f"{C['warn']}MCP-CORE acik ama hedef MCP baslamadi.{C['r']} "
              f"Panelden elle baslatin.")
    else:
        print(f"{C['dim']}MCP-CORE kapali — sonraki acilista "
              f"tool'lar otomatik yuklenir.{C['r']}")
    pause()


def flow_list() -> None:
    header("Kurulu MCP'ler ve Boost'lar")
    print_inventory()
    pause()


def flow_remove() -> None:
    extensions = installed_extensions()
    if not extensions:
        header("Power-Boost Kaldir")
        print(f"{C['dim']}Kurulu Power-Boost yok.{C['r']}")
        pause()
        return
    labels = [f"{ext['name']}  {C['dim']}<- "
              f"{ext.get('_target_name', ext.get('target_id'))}{C['r']}"
              for ext in extensions]
    choice = menu("Power-Boost Kaldir", labels)
    if choice == 0:
        return
    extension = extensions[choice - 1]
    if menu("Kaldirmayi Onayla",
            [f"'{extension['name']}' uzantisini kaldir"],
            back="Vazgec") != 1:
        return
    try:
        remove_extension(extension)
        print(f"\n{C['ok']}Kaldirildi:{C['r']} {extension['name']}")
    except Exception as exc:
        print(f"\n{C['bad']}HATA:{C['r']} {exc}")
    pause()


def flow_check() -> None:
    header("Power-Boost Saglik Denetimi")
    print(f"{C['dim']}Descriptor, dosya butunlugu ve MCP protokolu "
          f"denetleniyor...{C['r']}\n")
    print_diagnostics(probe=True)
    pause()


def flow_audit() -> None:
    header("Power-Boost Katalog Denetimi")
    audit_catalog()
    pause()


def main() -> None:
    while True:
        choice = menu(
            "Ana Menu",
            ["Power-Boost Ekle (kurulu bir MCP'yi guclendir)",
             "Power-Boost Kaldir",
             "Kurulu MCP'leri ve Boost'lari Listele",
             "Power-Boost Saglik Denetimi",
             "Onerilenler Katalog Uyumunu Denetle"],
            back="Cikis")
        if choice == 0:
            clear()
            return
        if choice == 1:
            flow_boost()
        elif choice == 2:
            flow_remove()
        elif choice == 3:
            flow_list()
        elif choice == 4:
            flow_check()
        elif choice == 5:
            flow_audit()


def command_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Kurulu MCP'lere hedefe bagli Power-Boost ekler."
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("list", help="Kurulu MCP ve boost'lari listele")
    sub.add_parser("audit", help="Boost katalog uyumunu statik denetle")
    check = sub.add_parser("check", help="Kurulu boost'lari denetle")
    check.add_argument(
        "--probe", action="store_true",
        help="Uzanti surecini initialize + tools/list ile de dogrula",
    )
    install = sub.add_parser("install", help="Bir boost kur veya guncelle")
    install.add_argument("boost_id", choices=[b["id"] for b in BOOSTS])
    install.add_argument(
        "--target",
        help="Eslesen kurulu hedeflerden kullanilacak kesin MCP kimligi",
    )
    remove = sub.add_parser("remove", help="Kurulu bir boost'u kaldir")
    remove.add_argument("boost_id")
    remove.add_argument("--target", help="Ayni boost birden cok hedefteyse")
    args = parser.parse_args(argv)

    if args.command is None:
        main()
        return 0
    if args.command == "list":
        print_inventory()
        return 0
    if args.command == "audit":
        return 0 if audit_catalog() else 1
    if args.command == "check":
        return 0 if print_diagnostics(probe=args.probe) else 1
    if args.command == "install":
        boost = boost_by_id(args.boost_id)
        target = find_target(
            boost["match"], boost.get("target_ids"), args.target
        )
        if target is None:
            suffix = f" (istenen hedef: {args.target})" if args.target else ""
            raise RuntimeError(
                f"'{boost['target']}' kurulu degil{suffix}; "
                "boost olusturulmadi\n" + _scanned_roots_note()
            )
        descriptor = generate(boost, target)
        print(
            f"{descriptor['name']} -> {descriptor['target_name']} "
            f"({len(descriptor['tools'])} tool)"
        )
        return 0
    if args.command == "remove":
        matches = [
            extension for extension in installed_extensions()
            if extension.get("id") == args.boost_id
            and (not args.target
                 or extension.get("target_id") == args.target)
        ]
        if not matches:
            raise RuntimeError("Kurulu Power-Boost bulunamadi")
        if len(matches) > 1:
            raise RuntimeError(
                "Birden cok eslesme var; --target ile hedef kimligini verin"
            )
        remove_extension(matches[0])
        print(f"Kaldirildi: {matches[0].get('name', args.boost_id)}")
        return 0
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(command_main(sys.argv[1:]))
    except KeyboardInterrupt:
        clear()
    except RuntimeError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
