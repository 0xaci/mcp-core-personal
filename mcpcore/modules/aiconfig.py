"""AI Config Manager — bilinen AI uygulamalarina tek tik baglama.

Her degisiklikten once mevcut config configs/ai-clients/ altina yedeklenir.
Otomatik yapilamayan istemciler icin GUI'de URL + snippet gosterilir.

Desteklenen istemciler:
  claude-desktop : %APPDATA%/Claude/claude_desktop_config.json (Win)
                   ~/Library/Application Support/Claude/... (macOS)
                   URL dogrudan desteklenmedigi icin 'npx mcp-remote <url>'
                   koprusuyle eklenir.
  cursor         : ~/.cursor/mcp.json  ("url" alanini dogrudan destekler)
  claude-code    : ~/.claude.json  (mcpServers.url)
  vscode         : otomatik degil; snippet gosterilir
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .. import paths
from ..i18n import t
from ..module import CoreModule, Health

SERVER_KEY = "mcp-core"          # yerel gateway icin server adi
PUBLIC_KEY = "mcp-core-public"   # public (tunel) gateway icin server adi


def _config_valid(path: Path, mode: str) -> bool:
    """Yazilan istemci config'ini TEKRAR okuyup parse ederek dogrula.

    'ok: True' demeden once dosyanin gercekten gecerli JSON/TOML oldugunu teyit
    eder; aksi halde istemci config'i okuyamaz ama kullaniciya basari gosterilir."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    if mode == "toml":
        try:
            import tomllib
            tomllib.loads(text)
            return True
        except ModuleNotFoundError:
            return bool(text.strip())   # parser yoksa en azindan bos degil
        except Exception:
            return False
    try:
        json.loads(text)
        return True
    except (ValueError, TypeError):
        return False


def _validate_config_text(text: str, mode: str, *, allow_jsonc: bool = False) -> bool:
    try:
        if mode == "toml":
            import tomllib
            tomllib.loads(text)
        else:
            json.loads(_strip_jsonc(text) if allow_jsonc else text)
        return True
    except (ValueError, TypeError):
        return False


def _strip_jsonc(text: str) -> str:
    """JSONC -> JSON: string DISINDAKI // ve /* */ yorumlarini ve sonda kalan
    virgulleri temizle. String-bilincli (URL'lerdeki '//' ve string icindeki
    '/*' bozulmaz)."""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:   # kacis: sonraki karakteri aynen al
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
            i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":   # // satir yorumu
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":   # /* blok yorumu */
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2; continue
        out.append(c); i += 1
    cleaned = "".join(out)
    # sonda kalan virguller: ,} ve ,]  (arada bosluk olabilir)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    return cleaned


def _atomic_write_text(path: Path, text: str) -> None:
    """Dis AI istemci config'ini ATOMIK yaz (ayni dizinde tmp + os.replace).

    Dogrudan write_text yazma ortasinda cokerse/kesilirse istemcinin (Claude
    Desktop/Code, Cursor, Codex, VS Code) config'ini yarim veya bozuk
    birakabilir. os.replace ayni dosya sistemi icinde atomik degistirme verir;
    boylece config ya tamamen eski ya tamamen yeni halde kalir."""
    # Yazim BASARISIZLIGINI sessizce yutma: kullanici "config dosyasina
    # yazamadi" yasadiginda NEDEN'i net gormeli (izin yok / yol yok / kilitli).
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.mcpcore-{os.getpid()}.tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError as exc:
        raise RuntimeError(t(
            "aiconfig.write_failed", path=path, error=exc)) from exc


def _roaming_appdata() -> Path:
    """Windows Roaming AppData kokunu SAGLAM coz.

    ``%APPDATA%`` ortam degiskeni bazi baglamlarda (otomatik baslatma, servis,
    env devralmayan launcher) BOS/eksik olabilir. Bos olursa ``Path("")`` ->
    GORELI yol uretir ve config yanlis yere yazilir ("config dosyasina
    yazamadi"). Bos/gecersizse ``~/AppData/Roaming``'e dus."""
    val = os.environ.get("APPDATA", "").strip()
    if val:
        return Path(val)
    return Path.home() / "AppData" / "Roaming"


def _claude_desktop_path() -> Path:
    if sys.platform == "win32":
        return _roaming_appdata() / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def _vscode_mcp_path() -> Path:
    """VS Code kullanici MCP yapilandirmasi (1.102+: User/mcp.json).

    VS Code MCP sunucularini ust-duzey "servers" anahtariyla tutar (JSON'daki
    diger istemcilerin "mcpServers"indan farkli). Bu dosyaya yazdigimiz icin
    baglanti durumu GERCEKTEN tespit edilebilir (manuel snippet degil)."""
    if sys.platform == "win32":
        return _roaming_appdata() / "Code" / "User" / "mcp.json"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Code/User/mcp.json"
    return Path.home() / ".config/Code/User/mcp.json"


def _servers_key(mode: str) -> str:
    """JSON config'te MCP sunucularinin tutuldugu ust-duzey anahtar.

    VS Code "servers" kullanir; diger JSON istemcileri "mcpServers"."""
    return "servers" if mode == "vscode" else "mcpServers"


CLIENTS: dict[str, dict[str, Any]] = {
    "claude-desktop": {"name": "Claude Desktop", "path": _claude_desktop_path,
                       "mode": "command", "restart_note": True},
    "cursor": {"name": "Cursor", "path": lambda: Path.home() / ".cursor" / "mcp.json",
               "mode": "url", "restart_note": True},
    "claude-code": {"name": "Claude Code", "path": lambda: Path.home() / ".claude.json",
                    "mode": "url", "restart_note": False},
    "codex": {"name": "Codex (CLI ve Masaüstü)",
              "path": lambda: Path.home() / ".codex" / "config.toml",
              "mode": "toml", "restart_note": False,
              "note": "Codex CLI ve Codex masaustu uygulamasi ayni "
                      "config.toml dosyasini kullanir; tek eklemeyle "
                      "ikisi de baglanir."},
    "chatgpt": {"name": "ChatGPT", "path": None, "mode": "manual",
                "restart_note": False, "remote_only": True,
                "note": "ChatGPT yalniz uzak (public) MCP baglayici destekler: "
                        "Gateway ekranindan Public URL acin, cikan adresi "
                        "ChatGPT > Settings > Connectors bolumune ekleyin."},
    "vscode": {"name": "VS Code", "path": _vscode_mcp_path, "mode": "vscode",
               "restart_note": True,
               "note": "Gateway, VS Code kullanici mcp.json dosyasina HTTP "
                       "sunucusu olarak eklenir; baglanti durumu otomatik "
                       "tespit edilir."},
}

def toml_header(key: str = SERVER_KEY) -> str:
    return f"[mcp_servers.{key}]"


def upsert_toml_block(text: str, gateway_url: str,
                      key: str = SERVER_KEY) -> str:
    """Codex config.toml icinde ilgili blogu ekle/guncelle.

    TOML ayristirici kullanmadan guvenli blok degisimi: mevcut
    [mcp_servers.<key>] bolumu (bir sonraki tablo basligina kadar)
    cikarilir, dosya sonuna guncel blok eklenir; diger iceriklere dokunulmaz.
    """
    text = remove_toml_block(text, key)
    block = (f"\n{toml_header(key)}\n"
             f'command = "npx"\n'
             f'args = ["-y", "mcp-remote", "{gateway_url}"]\n')
    return text.rstrip("\n") + "\n" + block if text.strip() else block.lstrip("\n")


def remove_toml_block(text: str, key: str = SERVER_KEY) -> str:
    import re
    # bolum: basligimizdan bir sonraki tablo basligina (satir basi '[') kadar
    pattern = re.compile(
        r"(?ms)^\[mcp_servers\." + re.escape(key)
        + r"\].*?(?=^\[|\Z)")
    return pattern.sub("", text)


def purge_all_clients() -> list[str]:
    """Tum dis AI istemci config'lerinden mcp-core girdilerini soker.

    Kernel'siz, modul ornegi olmadan calisir — kaldirma (`run.py --purge`)
    yolunda kullanilir. Her istemci dosyasindan hem yerel (mcp-core) hem
    public (mcp-core-public) girdileri cikarilir (JSON: mcpServers anahtari;
    Codex TOML: blok). Yedek ALINMAZ — purge zaten tam temizlik ister.
    Degistirilen dosya yollari dondurulur.
    """
    cleaned: list[str] = []
    for meta in CLIENTS.values():
        getter = meta.get("path")
        path = getter() if getter else None
        if path is None or not path.exists():
            continue
        try:
            if meta["mode"] == "toml":
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                new = text
                for key in (SERVER_KEY, PUBLIC_KEY):
                    new = remove_toml_block(new, key)
                if new != text:
                    _atomic_write_text(path, new)
                    cleaned.append(str(path))
            elif meta["mode"] in ("url", "command", "vscode"):
                cfg = json.loads(path.read_text(encoding="utf-8-sig"))
                servers = cfg.get(_servers_key(meta["mode"]), {})
                removed = False
                for key in (SERVER_KEY, PUBLIC_KEY):
                    if key in servers:
                        del servers[key]
                        removed = True
                if removed:
                    _atomic_write_text(
                        path, json.dumps(cfg, ensure_ascii=False, indent=2))
                    cleaned.append(str(path))
        except (OSError, json.JSONDecodeError):
            continue
    return cleaned


class AiConfigModule(CoreModule):
    name = "aiconfig"
    requires = ("state",)

    #: clients_view her istemci icin config dosyasi okur; panel sicak
    #: yolunda (overview her 5 sn) diski surekli taramasin diye kisa
    #: onbellek. Baglama/kaldirma islemleri aninda invalidasyon yapar.
    _VIEW_TTL = 4.0

    def __init__(self) -> None:
        super().__init__()
        self._view_cache: list[dict[str, Any]] | None = None
        self._view_at = 0.0

    def _invalidate_view(self) -> None:
        self._view_cache = None

    @staticmethod
    def _client_meta(client_id: str) -> dict[str, Any]:
        meta = CLIENTS.get(client_id)
        if meta is None:
            raise RuntimeError(t("aiconfig.unknown_client", client=client_id))
        return meta

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def health(self) -> Health:
        return Health()

    # -- gorunum -----------------------------------------------------------------
    def gateway_url(self) -> str:
        gw = self.kernel.modules.get("gateway")
        port = getattr(gw, "port", 8787)
        # 127.0.0.1 (localhost DEGIL): gateway IPv4 127.0.0.1'i dinler; Node 17+
        # (mcp-remote) ve bazi istemciler "localhost"u once IPv6 ::1'e cozer ve
        # baglanamaz. Sabit IPv4 ile istemci her zaman dogru adrese gider.
        return f"http://127.0.0.1:{port}/mcp"

    def snippet(self) -> dict[str, Any]:
        return {"mcpServers": {SERVER_KEY: {"url": self.gateway_url()}}}

    def public_url(self) -> str:
        """Acik tuneldeki anahtarli public URL; tunel kapaliysa ""."""
        from .state import StateModule
        state = self.kernel.get_module("state", StateModule)
        return state.get("settings", "public_url") or ""

    def _targets(self, target: str) -> list[tuple[str, str]]:
        """(server adi, URL) ciftleri: local | public | both."""
        out: list[tuple[str, str]] = []
        if target in ("local", "both"):
            out.append((SERVER_KEY, self.gateway_url()))
        if target in ("public", "both"):
            pub = self.public_url()
            if not pub:
                raise RuntimeError(t("aiconfig.public_url_missing"))
            out.append((PUBLIC_KEY, pub))
        if not out:
            raise RuntimeError(t("aiconfig.unknown_target", target=target))
        return out

    def clients_view(self) -> list[dict[str, Any]]:
        import time
        now = time.time()
        if (self._view_cache is not None
                and now - self._view_at <= self._VIEW_TTL):
            return [dict(c) for c in self._view_cache]
        out = []
        for cid, meta in CLIENTS.items():
            path = meta["path"]() if meta["path"] else None
            connected, exists = False, False
            if path is not None and path.exists():
                exists = True
                try:
                    if meta["mode"] == "toml":
                        text = path.read_text(encoding="utf-8-sig",
                                              errors="replace")
                        connected = (toml_header(SERVER_KEY) in text
                                     or toml_header(PUBLIC_KEY) in text)
                    else:
                        cfg = json.loads(_strip_jsonc(path.read_text(
                            encoding="utf-8-sig")))
                        servers = cfg.get(_servers_key(meta["mode"]), {})
                        if isinstance(servers, dict):
                            connected = (SERVER_KEY in servers
                                         or PUBLIC_KEY in servers)
                except (json.JSONDecodeError, OSError):
                    pass
            out.append({
                "id": cid, "name": meta["name"], "mode": meta["mode"],
                "config_path": str(path) if path else None,
                "config_exists": exists, "connected": connected,
                "restart_note": meta["restart_note"],
                "remote_only": meta.get("remote_only", False),
                "note": meta.get("note", ""),
            })
        self._view_cache = out
        self._view_at = now
        return [dict(c) for c in out]

    def _bridge_runtime_ready(self) -> bool:
        """mcp-remote koprusu (command modu) icin istemci sistem npx'ini cagirir;
        npx PATH'te yoksa kopru kurulamaz."""
        import shutil
        return any(shutil.which(exe) for exe in ("npx", "npx.cmd"))

    def _gateway_reachable(self, target: str) -> bool:
        """Yerel gateway portu dinliyor mu? (local/both). public-only hedefte
        tunel acik mi (public_url) ile yetinilir — dis erisim burada olculmez."""
        import socket
        ok_local = True
        if target in ("local", "both"):
            ok_local = False
            try:
                port = getattr(self.kernel.modules.get("gateway"), "port", 8787)
                with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
                    ok_local = True
            except OSError:
                ok_local = False
        ok_public = (bool(self.public_url())
                     if target in ("public", "both") else True)
        return ok_local and ok_public

    def _connect_status(self, client_id: str, meta: dict, target: str,
                        path, config_valid: bool) -> dict[str, Any]:
        """connect() donusunu zenginlestir: yazildi diye baglandi
        sayma — config_valid + gateway_reachable + bridge_runtime hazirligi +
        restart ihtiyaci + uyarilar birlikte raporlanir."""
        config_written = bool(path is not None and path.exists())
        gateway_reachable = self._gateway_reachable(target)
        needs_bridge = meta["mode"] == "command"
        bridge_ready = self._bridge_runtime_ready() if needs_bridge else True
        warnings: list[str] = []
        if not config_valid:
            warnings.append(t("aiconfig.warn_config_invalid"))
        if not gateway_reachable:
            warnings.append(t("aiconfig.warn_gateway_unreachable"))
        if needs_bridge and not bridge_ready:
            warnings.append(t("aiconfig.warn_bridge_missing"))
        return {
            "config_written": config_written,
            "config_valid": config_valid,
            "gateway_reachable": gateway_reachable,
            "requires_restart": bool(meta.get("restart_note", True)),
            "bridge_runtime_ready": bridge_ready,
            "warnings": warnings,
        }

    # -- baglama / kaldirma ----------------------------------------------------------
    def connect(self, client_id: str,
                target: str = "local") -> dict[str, Any]:
        """Gateway'i istemci config'ine yaz.

        target: "local" (bu bilgisayar) | "public" (tunel URL'i) | "both".
        Public hedef ayri server adiyla (mcp-core-public) yazilir; ikisi
        bir arada sorunsuz durur.
        """
        meta = self._client_meta(client_id)
        if meta["mode"] == "manual":
            return {"ok": False, "manual": True, "snippet": self.snippet(),
                    "url": self.gateway_url(),
                    "public_url": self.public_url(),
                    "note": meta.get("note", "")}
        targets = self._targets(target)
        path = meta["path"]()
        if meta["mode"] == "toml":
            text = path.read_text(encoding="utf-8-sig", errors="replace") \
                if path.exists() else ""
            for key, url in targets:
                text = upsert_toml_block(text, url, key)
            if not _validate_config_text(text, "toml"):
                raise RuntimeError(t("aiconfig.invalid_toml", path=path))
            self._backup(client_id, path)
            _atomic_write_text(path, text)
            self._invalidate_view()
            self.bus.publish_nowait("aiconfig.connected",
                                    {"client": client_id, "target": target},
                                    source=self.name)
            return {"ok": True, "restart_note": meta["restart_note"],
                    "path": str(path),
                    **self._connect_status(client_id, meta, target, path,
                                           _config_valid(path, "toml"))}
        cfg = self._load_config(path)
        servers_key = _servers_key(meta["mode"])
        existing_servers = cfg.get(servers_key)
        if existing_servers is None:
            servers: dict[str, Any] = {}
            cfg[servers_key] = servers
        elif isinstance(existing_servers, dict):
            servers = existing_servers
        else:
            raise RuntimeError(t(
                "aiconfig.invalid_servers", path=path,
                servers_key=servers_key))
        self._backup(client_id, path)
        for key, url in targets:
            if meta["mode"] == "vscode":
                # VS Code (1.102+) HTTP MCP sunucusunu boyle bekler.
                servers[key] = {"type": "http", "url": url}
            elif meta["mode"] == "url":
                # Claude Code "type": "http" bekler (yoksa stdio sanabilir);
                # Cursor ise "type"siz "url"u kendisi cozer — ona dokunma
                entry: dict[str, Any] = {"url": url}
                if client_id == "claude-code":
                    entry = {"type": "http", **entry}
                servers[key] = entry
            else:  # command modu: mcp-remote koprusu
                servers[key] = {"command": "npx",
                                "args": ["-y", "mcp-remote", url]}
        _atomic_write_text(path, json.dumps(cfg, ensure_ascii=False, indent=2))
        self._invalidate_view()
        self.bus.publish_nowait("aiconfig.connected",
                                {"client": client_id, "target": target},
                                source=self.name)
        return {"ok": True, "restart_note": meta["restart_note"],
                "path": str(path),
                **self._connect_status(client_id, meta, target, path,
                                       _config_valid(path, meta["mode"]))}

    def disconnect(self, client_id: str) -> dict[str, Any]:
        meta = self._client_meta(client_id)
        if meta["mode"] == "manual":
            return {"ok": False, "manual": True}
        path = meta["path"]()
        if not path.exists():
            return {"ok": True, "note": t("aiconfig.config_missing")}
        if meta["mode"] == "toml":
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            for key in (SERVER_KEY, PUBLIC_KEY):
                text = remove_toml_block(text, key)
            if not _validate_config_text(text, "toml"):
                raise RuntimeError(t("aiconfig.invalid_toml", path=path))
            self._backup(client_id, path)
            _atomic_write_text(path, text)
            self._invalidate_view()
            self.bus.publish_nowait("aiconfig.disconnected",
                                    {"client": client_id}, source=self.name)
            return {"ok": True, "restart_note": meta["restart_note"]}
        cfg = self._load_config(path)
        servers_key = _servers_key(meta["mode"])
        servers = cfg.get(servers_key, {})
        if not isinstance(servers, dict):
            raise RuntimeError(t(
                "aiconfig.invalid_servers", path=path,
                servers_key=servers_key))
        self._backup(client_id, path)
        removed = False
        for key in (SERVER_KEY, PUBLIC_KEY):
            if key in servers:
                del servers[key]
                removed = True
        if removed:
            _atomic_write_text(
                path, json.dumps(cfg, ensure_ascii=False, indent=2))
        self._invalidate_view()
        self.bus.publish_nowait("aiconfig.disconnected", {"client": client_id},
                                source=self.name)
        return {"ok": True, "restart_note": meta["restart_note"]}

    def restore_backup(self, client_id: str) -> dict[str, Any]:
        """Son yedegi geri yukle."""
        meta = self._client_meta(client_id)
        if meta["mode"] == "manual" or meta["path"] is None:
            return {"ok": False, "manual": True}
        path = meta["path"]()
        backups = sorted((paths.home() / "configs" / "ai-clients").glob(
            f"{client_id}-*.*"), reverse=True)
        if not backups:
            return {"ok": False, "error": t("aiconfig.backup_missing")}
        text = backups[0].read_text(encoding="utf-8-sig")
        if not _validate_config_text(text, meta["mode"], allow_jsonc=True):
            return {"ok": False, "error": t("aiconfig.backup_invalid")}
        _atomic_write_text(path, text)
        self._invalidate_view()
        return {"ok": True, "restored_from": str(backups[0])}

    # -- yardimcilar -----------------------------------------------------------------
    @staticmethod
    def _load_config(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        raw = path.read_text(encoding="utf-8-sig")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Cursor/VS Code gibi istemcilerin config'i cogu zaman JSONC'dir
            # (// yorum, /* */ blok, sonda virgul). Strict parse patlayinca
            # toleransli olarak coz; basariliysa connect IPTAL OLMAZ (degisiklik
            # oncesi yedek zaten alinir, gateway girdisi yine de eklenir).
            try:
                return json.loads(_strip_jsonc(raw))
            except json.JSONDecodeError as exc:
                raise RuntimeError(t(
                    "aiconfig.invalid_json", path=path, error=exc,
                )) from exc

    @staticmethod
    def _backup(client_id: str, path: Path) -> None:
        if path.exists():
            suffix = path.suffix or ".json"
            backup_dir = paths.home() / "configs" / "ai-clients"
            # ensure_layout normalde olusturur ama dizin silinmis/eksikse
            # shutil.copy2 FileNotFoundError verip connect/disconnect'i kirar.
            backup_dir.mkdir(parents=True, exist_ok=True)
            target = backup_dir / f"{client_id}-{time.time_ns()}{suffix}"
            shutil.copy2(path, target)
            # Bir istemci icin son 20 kopya yeterli; sik bagla/kaldir islemleri
            # configs dizinini sinirsiz buyutmesin.
            backups = sorted(backup_dir.glob(f"{client_id}-*.*"), reverse=True)
            for stale in backups[20:]:
                try:
                    stale.unlink()
                except OSError:
                    pass
