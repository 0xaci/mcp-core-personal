"""MCP-CORE Personal birim testleri.

Calistirma (mcp-core-personal klasorunden):  python -m pytest tests -q
"""

import asyncio
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    from mcpcore import i18n

    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path / "home"))
    i18n.set_language("tr")
    yield tmp_path / "home"
    i18n.set_language("tr")


# ---------------------------------------------------------------- i18n
def test_i18n_catalog_and_fallbacks():
    from mcpcore import i18n

    assert all(set(entry) == {"tr", "en"}
               for entry in i18n.MESSAGES.values())
    assert i18n.normalize("en-US") == "en"
    assert i18n.normalize("tr_TR") == "tr"
    assert i18n.normalize("de") == "tr"

    i18n.set_language("en")
    assert i18n.t("installer.required_field", field="Token") == (
        "Required field is empty: Token"
    )
    assert i18n.t("missing.key") == "missing.key"


def test_load_language_reads_persisted_setting(temp_home):
    import sqlite3

    from mcpcore import i18n, paths
    from run import load_language

    db = paths.home() / "history" / "core.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    try:
        con.execute("CREATE TABLE kv (ns TEXT, k TEXT, v TEXT)")
        con.execute(
            "INSERT INTO kv(ns, k, v) VALUES ('settings', 'language', '\"en\"')"
        )
        con.commit()
    finally:
        con.close()

    assert load_language()
    assert i18n.get_language() == "en"


def test_app_version_metadata_is_consistent():
    import tomllib

    import mcpcore
    from mcpcore.appmeta import APP_VERSION, app_info

    pyproject = tomllib.loads(Path("pyproject.toml").read_text(
        encoding="utf-8"))
    assert APP_VERSION == "2.1.1"
    assert mcpcore.__version__ == APP_VERSION
    assert app_info()["version"] == APP_VERSION
    assert pyproject["project"]["version"] == APP_VERSION


def test_app_update_latest_json_aliases(monkeypatch):
    from mcpcore.modules import app_update
    from mcpcore.modules.app_update import AppUpdateModule

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _size=-1):
            return json.dumps({
                "latest_version": "1.9.0",
                "installer_url": "https://example.test/setup.exe",
                "release_notes_url": "https://example.test/notes",
                "sha256": "AB" * 32,
            }).encode("utf-8")

    monkeypatch.setattr(app_update, "urlopen_robust",
                        lambda *a, **k: FakeResponse())

    latest = AppUpdateModule()._fetch_latest()

    assert latest["version"] == "1.9.0"
    assert latest["download_url"] == "https://example.test/setup.exe"
    assert latest["release_notes_url"] == "https://example.test/notes"
    assert latest["sha256"] == "ab" * 32


def test_app_update_check_launch_debounce(temp_home, monkeypatch):
    from types import SimpleNamespace

    from mcpcore.modules.app_update import AppUpdateModule
    from mcpcore.modules.state import StateModule

    async def run():
        state = StateModule()
        await state.start()
        events = []

        class FakeBus:
            async def publish(self, topic, payload, source=""):
                events.append((topic, payload, source))

        module = AppUpdateModule()
        module.kernel = SimpleNamespace(
            get_module=lambda name, expected=None: state,
            invalidate_health=lambda: None,
            bus=FakeBus(),
        )
        calls = {"count": 0}

        def fake_latest():
            calls["count"] += 1
            return {
                "version": "2.2",
                "download_url": "https://example.test/setup.exe",
                "release_notes_url": "",
                "release_notes": "",
                "sha256": "",
                "published_at": "",
            }

        monkeypatch.setattr(module, "_fetch_latest", fake_latest)

        # Acilis (launch) kontrolu debounce'lanir: ikinci launch atlanir.
        # Manuel kontrol her zaman calisir (gunluk/same-day cache YOK).
        first = await module.check(reason="launch")    # fetch (1)
        second = await module.check(reason="launch")   # debounce: atlanir
        manual = await module.check(reason="manual")   # her zaman fetch (2)

        assert calls["count"] == 2
        assert first["update_available"]
        assert second["latest_version"] == "2.2"
        assert manual["latest_version"] == "2.2"
        assert not second["checking"]
        assert events
        await state.stop()

    asyncio.run(run())


def test_dashboard_app_update_contract():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    assert "/api/app-update" in DASHBOARD_HTML
    assert "/api/app-update/check" in DASHBOARD_HTML
    assert "/api/app-update/download" in DASHBOARD_HTML
    assert "/api/app-update/install" in DASHBOARD_HTML
    assert "/api/app-update/remind-later" in DASHBOARD_HTML
    assert "Güncelleme mevcut" in DASHBOARD_HTML
    assert "Kur ve Yeniden Başlat" in DASHBOARD_HTML
    assert "Installer başlatılacak ve uygulama kapanacak" in DASHBOARD_HTML


def test_dashboard_functional_readiness_contract():
    """UI akislari dashboard'da mevcut kalir
    (install/preflight/health regresyonu erken yakalanir)."""
    from mcpcore.modules.dashboard import DASHBOARD_HTML as h

    # eksik runtime "kur ve devam et" akisi (409 action_required)
    assert "installMissingRuntimesAndRetry" in h
    assert "Eksikleri kur ve devam et" in h
    assert "install_runtime" in h
    # api() hata govdesini (status/body) cagirana tasir
    assert "err.status" in h and "err.body" in h
    # config alani format dogrulamasi (url/bearer client-side)
    assert 'f.validate === "url"' in h
    assert 'f.validate === "bearer"' in h
    # coercion + kirpildi/maskelendi kayit notu
    assert "Düzeltilen argümanlar" in h
    assert "_kisaltildi" in h and "***redacted***" in h
    # EN modu kirilmasin: yeni TR->EN cevirileri tabloda var
    for pair in ('"Düzeltilen argümanlar":"Coerced arguments"',
                 '"Kayıt notu":"Record note"',
                 '"Kırpıldı (büyük yanıt)":"Truncated (large response)"'):
        assert pair in h


def test_dashboard_dates_use_active_locale():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    assert 'toLocaleString("tr-TR")' not in DASHBOARD_HTML
    assert 'toLocaleDateString("tr-TR")' not in DASHBOARD_HTML
    assert "toLocaleString(locale())" in DASHBOARD_HTML
    assert "toLocaleDateString(locale())" in DASHBOARD_HTML
    assert (
        "Object.keys(EN_FRAG).sort((a, b) => b.length - a.length)"
        in DASHBOARD_HTML
    )
    assert "for (const f of EN_FRAG_KEYS)" in DASHBOARD_HTML


def test_dashboard_nav_routes_have_renderers():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    nav_pages = set(re.findall(r'data-p="([^"]+)"', DASHBOARD_HTML))
    routes_match = re.search(r"const routes = \{(?P<body>.*?)\};",
                             DASHBOARD_HTML, re.S)
    assert routes_match, "dashboard routes map missing"
    route_pages = set(re.findall(r"([a-zA-Z][a-zA-Z0-9]*)\s*:",
                                 routes_match.group("body")))

    assert nav_pages <= route_pages
    for page in nav_pages:
        renderer = re.search(rf"\b{re.escape(page)}\s*:\s*(render\w+)",
                             routes_match.group("body")).group(1)
        assert f"async function {renderer}(" in DASHBOARD_HTML


def test_dashboard_navigation_uses_deferred_spinner():
    """Menuler arasi gecis takilmasin: render spinner'i HEMEN basmaz (gecikmeli
    setTimeout), eski icerigi yukleme bitene kadar korur; arka plan home
    tazelemesi bir render uctaysa araya girmez (renderInFlight)."""
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    render_match = re.search(
        r"async function render\(.*?\n\}", DASHBOARD_HTML, re.S)
    assert render_match, "render() bulunamadi"
    body = render_match.group(0)
    # spinner artik dogrudan degil, gecikmeli zamanlayiciyla basilir
    assert "spinnerTimer = setTimeout(" in body
    assert "clearTimeout(spinnerTimer)" in body
    # in-flight bayragi yonetilir
    assert "renderInFlight = true" in body
    assert "renderInFlight = false" in body
    # 5sn home oto-tazeleme aktif bir render sirasinda atlanir
    assert "drawerOpen || document.hidden || renderInFlight" in DASHBOARD_HTML


def test_dashboard_static_button_handlers_are_defined():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    function_names = set(re.findall(
        r"(?:^|\n)(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
        DASHBOARD_HTML,
    ))
    function_names.update({"$", "setTimeout"})
    routes_match = re.search(r"const routes = \{(?P<body>.*?)\};",
                             DASHBOARD_HTML, re.S)
    route_pages = set(re.findall(r"([a-zA-Z][a-zA-Z0-9]*)\s*:",
                                 routes_match.group("body")))
    handlers = re.findall(r"onclick=(['\"])(.*?)\1", DASHBOARD_HTML, re.S)

    missing: list[str] = []
    bad_routes: list[str] = []
    for _, handler in handlers:
        if "${" in handler:
            continue
        for route in re.findall(r"\bgo\(['\"]([^'\"]+)['\"]\)", handler):
            if route not in route_pages:
                bad_routes.append(f"{route}: {handler}")
        calls = re.findall(r"(?<![.\w$])([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
                           handler)
        for name in calls:
            if name in {"if", "return"}:
                continue
            if name not in function_names:
                missing.append(f"{name}: {handler}")

    assert not bad_routes
    assert not missing


def test_dashboard_literal_api_calls_have_gateway_handlers():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    gateway_src = (Path(__file__).resolve().parents[1]
                   / "mcpcore" / "modules" / "gateway.py").read_text(
                       encoding="utf-8")
    endpoints = set()
    patterns = [
        r"\b(?:api|post)\(\s*['\"]([^'\"]+)['\"]",
        r"\bfetch\(\s*['\"]([^'\"]+)['\"]",
        r"\bEventSource\(\s*['\"]([^'\"]+)['\"]",
        r"\bapi\(\s*`([^`]+)`",
        r"\bpost\(\s*`([^`]+)`",
        r"\bfetch\(\s*`([^`]+)`",
    ]
    for pattern in patterns:
        endpoints.update(re.findall(pattern, DASHBOARD_HTML))

    missing: list[str] = []
    for endpoint in sorted(ep for ep in endpoints if ep.startswith("/")):
        path = endpoint.split("?", 1)[0].split("${", 1)[0]
        if path == "/mcp":
            handled = "_is_mcp_path(path)" in gateway_src
        else:
            handled = (
                f'path == "{path}"' in gateway_src
                or f'path.startswith("{path}")' in gateway_src
                or f'urlparse(target).path == "{path}"' in gateway_src
            )
        if not handled:
            missing.append(endpoint)

    assert not missing


def test_dashboard_runtime_center_managed_only_copy():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    assert "Runtime / Ayarlar" in DASHBOARD_HTML
    assert "Uygulama Ayarları" in DASHBOARD_HTML
    assert "settings-subnav" not in DASHBOARD_HTML
    assert "scrollIntoView({behavior:'smooth',block:'start'})" not in DASHBOARD_HTML
    assert "margin:16px auto 14px" in DASHBOARD_HTML
    assert "Yönetimli Sürümü Kur" not in DASHBOARD_HTML
    assert "Sistem kurulumu" not in DASHBOARD_HTML
    assert "Günceli Kur" not in DASHBOARD_HTML
    assert "Yeniden Denetle" not in DASHBOARD_HTML
    assert "Güncellemeleri Denetle" in DASHBOARD_HTML
    assert '<button class="p" onclick="checkRuntimeCenter(this)">' in DASHBOARD_HTML
    assert "function runtimeVersionHtml(item)" in DASHBOARD_HTML
    assert "Kurulacak" in DASHBOARD_HTML
    assert "item.last_result && item.last_result.status" not in DASHBOARD_HTML


# ---------------------------------------------------------------- installer
def test_slug():
    from mcpcore.modules.installer import _slug
    assert _slug("Toy MCP!") == "toy-mcp"
    assert _slug("  ") == "mcp"
    assert len(_slug("x" * 100)) <= 60


def test_apply_field_values_env_and_args(tmp_path):
    from mcpcore.modules.installer import apply_field_values
    workdir = str(tmp_path)   # var olan dizin (cwd dogrulamasi)
    fields = [
        {"key": "API_KEY", "kind": "env", "required": True},
        {"key": "db", "kind": "arg_named", "flag": "--db-path"},
        {"key": "dir", "kind": "arg_positional", "default": "C:/varsayilan"},
        {"key": "workspaceRoot", "kind": "config_json"},
    ]
    fields.append({"key": "calisma", "kind": "cwd"})
    env, args, cfg, cwd = apply_field_values(fields, {"API_KEY": "sk-1",
                                                      "db": "C:/a.db",
                                                      "workspaceRoot": "C:/is",
                                                      "calisma": workdir})
    assert env == {"API_KEY": "sk-1"}
    assert args == ["--db-path", "C:/a.db", "C:/varsayilan"]
    assert cfg == {"workspaceRoot": "C:/is"}
    assert cwd == workdir


def test_config_json_written_and_arg_added(temp_home):
    import json as _json
    from mcpcore import paths
    from mcpcore.modules.installer import _write_config_json
    args = _write_config_json("ornek", {"workspaceRoot": "C:/is"})
    cfg = paths.mcp_dir("ornek") / "config" / "config.json"
    assert args == ["--config", str(cfg)]
    assert _json.loads(cfg.read_text(encoding="utf-8"))["workspaceRoot"] == "C:/is"
    # ikinci yazim mevcut anahtarlari korur (merge)
    _write_config_json("ornek", {"blocked": "x"})
    data = _json.loads(cfg.read_text(encoding="utf-8"))
    assert data["workspaceRoot"] == "C:/is" and data["blocked"] == "x"


def test_prepare_env_filters_empty():
    from mcpcore.modules.runtime import prepare_env
    env = prepare_env({"DOLU": "deger", "BOS": "", "BOSLUK": "  "})
    assert env["DOLU"] == "deger"
    assert "BOS" not in env and "BOSLUK" not in env


def test_registry_recipe_depends_on_metadata_not_package_name():
    """Paket adi ayni metadata icin kurulum davranisini degistirmemeli."""
    from mcpcore.modules.sources import RegistryAdapter
    recipes = []
    for identifier in ("@vendor/filesystem-tool", "@vendor/neutral-tool"):
        server = {
            "name": f"io.test/{identifier.rsplit('/', 1)[-1]}",
            "version": "1.0.0",
            "packages": [{
                "registryType": "npm",
                "identifier": identifier,
                "version": "1.0.0",
                "environmentVariables": [
                    {"name": "ROOT", "isRequired": True}],
            }],
        }
        recipe, _ = RegistryAdapter._recipe_from(server)
        recipes.append(recipe)

    assert recipes[0].config_fields == recipes[1].config_fields
    assert recipes[0].env == recipes[1].env == {"ROOT": ""}
    assert recipes[0].config_fields[0]["kind"] == "env"


def test_apply_field_values_required_missing():
    from mcpcore.modules.installer import apply_field_values
    with pytest.raises(RuntimeError, match="Zorunlu"):
        apply_field_values([{"key": "T", "kind": "env", "required": True,
                             "label": "Token"}], {})


# ---------------------------------------------------------------- sources
def test_catalog_uses_only_declared_config_fields(tmp_path):
    from mcpcore.modules.sources import CustomAdapter
    catalog = tmp_path / "cat.json"
    catalog.write_text(json.dumps({"entries": [
        {"id": "fs-tools", "name": "Filesystem Tools",
         "description": "dosya islemleri", "version": "1.2.0",
         "install": {
             "type": "npx", "package": "@x/filesystem",
             "config_fields": [{
                 "key": "target", "kind": "arg_positional",
                 "required": True,
             }],
         }},
        {"id": "diger", "name": "Baska", "description": "alakasiz",
         "install": {"type": "pip", "package": "baska"}},
    ]}), encoding="utf-8")
    adapter = CustomAdapter(str(catalog))
    results = adapter.search("filesystem")
    assert len(results) == 1
    r = results[0]
    assert r.id == "fs-tools"
    assert len(r.install.config_fields) == 1
    assert r.install.config_fields[0]["key"] == "target"
    assert r.install.config_fields[0]["kind"] == "arg_positional"
    assert r.install.config_fields[0]["required"]

    catalog.write_text(json.dumps({"entries": [{
        "id": "filesystem-without-metadata",
        "name": "Filesystem Without Metadata",
        "install": {"type": "npx", "package": "@x/filesystem"},
    }]}), encoding="utf-8")
    assert adapter.search("filesystem")[0].install.config_fields == []


def test_install_recipe_validates_generic_metadata():
    from mcpcore.modules.sources import InstallRecipe

    recipe = InstallRecipe.from_dict({
        "type": "stdio",
        "command": ["tool"],
        "cwd": "C:/work",
        "initialize_timeout": 45,
        "config_fields": [{
            "key": "MODE", "kind": "env", "choices": [1, "safe"],
        }],
        "source_extension": "ignored",
    })
    assert recipe.cwd == "C:/work"
    assert recipe.initialize_timeout == 45
    assert recipe.config_fields[0]["choices"] == ["1", "safe"]

    with pytest.raises(ValueError, match="Bilinmeyen"):
        InstallRecipe(config_fields=[{"key": "X", "kind": "service_magic"}])
    with pytest.raises(ValueError, match="Yinelenen"):
        InstallRecipe(config_fields=[
            {"key": "X", "kind": "env"},
            {"key": "X", "kind": "arg_positional"},
        ])


def test_catalog_skips_invalid_entry_without_losing_valid_results(tmp_path):
    from mcpcore.modules.sources import CustomAdapter

    catalog = tmp_path / "cat.json"
    catalog.write_text(json.dumps({"entries": [
        {
            "id": "invalid",
            "name": "Tool Invalid",
            "install": {
                "type": "npx",
                "package": "invalid",
                "config_fields": [{"key": "X", "kind": "service_magic"}],
            },
        },
        {
            "id": "valid",
            "name": "Tool Valid",
            "install": {
                "type": "stdio",
                "command": ["tool"],
                "cwd": "C:/work",
                "initialize_timeout": 75,
            },
        },
    ]}), encoding="utf-8")

    results = CustomAdapter(str(catalog)).search("tool")
    assert [result.id for result in results] == ["valid"]
    assert results[0].install.cwd == "C:/work"
    assert results[0].install.initialize_timeout == 75


def test_catalog_structured_requirements_parse():
    """curated katalogdaki structured requirement alanlari InstallRecipe'e
    parse olur ve search->preflight yolculugunda korunur (platform_requirements
    dahil). Onceden bu alanlar yalniz serbest metin 'requirements' idi."""
    from mcpcore.modules.sources import CuratedAdapter
    results = {r.id: r for r in CuratedAdapter().search("")}
    lo = results["libreoffice-suite"].install
    assert lo.runtime_requirements.get("node", {}).get("specifier") == ">=20"
    assert any(s.get("id") == "soffice" for s in lo.system_requirements)
    wc = results["windows-control"].install
    assert wc.platform_requirements.get("os") == ["win32"]
    pw = results["playwright"].install
    assert pw.postinstall and pw.postinstall[0]["command"][0] == "npx"
    # platform_requirements search->dict->preflight yolculugunda korunmali
    assert "platform_requirements" in wc.__dict__


def test_catalog_structured_requirements_processed_by_preflight():
    """eklenen structured alanlar evaluate_preflight tarafindan islenir;
    serbest metin degil makine-okunur sonuc uretir."""
    from mcpcore.modules.sources import CuratedAdapter
    from mcpcore.modules.installer import evaluate_preflight
    results = {r.id: r for r in CuratedAdapter().search("")}
    # windows-control: win32-only -> baska OS'ta manual_action (kurulum bloklanir)
    wc = results["windows-control"].install.__dict__
    pf = evaluate_preflight(wc, runtime_installed={"python": True},
                            has_executable=lambda c: True,
                            current_os="linux", current_arch="x64")
    assert pf["can_install"] is False
    assert any(a["type"] == "platform" for a in pf["manual_actions"])
    # win32'de platform engeli kalkar
    pf_win = evaluate_preflight(wc, runtime_installed={"python": True},
                               has_executable=lambda c: True,
                               current_os="win32", current_arch="x64")
    assert pf_win["can_install"] is True
    # libreoffice: soffice eksikse warning (required:false -> bloklamaz)
    lo = results["libreoffice-suite"].install.__dict__
    pf_lo = evaluate_preflight(lo, runtime_installed={"node": True},
                              has_executable=lambda c: False,
                              current_os="win32", current_arch="x64")
    assert pf_lo["can_install"] is True
    assert any(w.get("id") == "soffice" for w in pf_lo["warnings"])


def test_registry_recipe_parsing():
    from mcpcore.modules.sources import RegistryAdapter
    server = {
        "name": "io.test/demo", "description": "d", "version": "1.0.0",
        "packages": [{
            "registryType": "npm", "identifier": "@test/demo",
            "version": "1.0.0",
            "environmentVariables": [
                {"name": "API_KEY", "description": "anahtar",
                 "isRequired": True, "isSecret": True}],
            "packageArguments": [
                {"type": "positional", "valueHint": "target_dir",
                 "description": "hedef dizin", "isRequired": True},
                {"type": "named", "name": "--mode", "value": "fast"}],
        }],
    }
    recipe, reqs = RegistryAdapter._recipe_from(server)
    assert recipe.type == "npx"
    assert recipe.args == ["--mode", "fast"]          # sabit deger dogrudan
    keys = {f["key"]: f for f in recipe.config_fields}
    assert keys["API_KEY"]["secret"] and keys["API_KEY"]["required"]
    assert any(f["kind"] == "arg_positional" for f in recipe.config_fields)
    assert any("API_KEY" in r for r in reqs)


def test_version_compare():
    from mcpcore.modules.sources import _ver
    assert _ver("1.2.10") > _ver("1.2.9")
    assert _ver("bozuk") < _ver("0.0.1")   # gecersiz surum en dusuk siralanir


def test_dedupe_keeps_highest_version():
    from mcpcore.modules.sources import SearchResult, dedupe_results
    results = [
        SearchResult(id="a", source="registry", name="A", version="0.1.0"),
        SearchResult(id="b", source="registry", name="B", version="2.0.0"),
        SearchResult(id="a", source="registry", name="A", version="0.1.9"),
    ]
    out = dedupe_results(results)
    assert [r.id for r in out] == ["a", "b"]      # sira korunur
    assert out[0].version == "0.1.9"              # yuksek surum kazanir


def test_install_uses_gui_recipe(temp_home):
    """GUI'nin gosterdigi tarif kuruluma aynen tasinmali (recipe_dict)."""
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule()))
        await k.start()
        installer = k.get_module("installer", InstallerModule)
        recipe = {"type": "stdio", "command": ["python", "-c", "pass"],
                  "config_fields": [{"key": "WORKSPACE_ROOT", "kind": "env",
                                     "label": "Workspace Root",
                                     "required": True}]}
        # zorunlu alan bos -> reddedilmeli
        with pytest.raises(RuntimeError, match="Zorunlu"):
            await installer.install_from_source(
                "registry", "x/y", recipe_dict=recipe, field_values={},
                name="Test MCP", version="0.1.9")
        # deger verilince adapter'a HIC gitmeden kurulmali
        manifest = await installer.install_from_source(
            "registry", "x/y", recipe_dict=recipe,
            field_values={"WORKSPACE_ROOT": "C:/"},
            name="Test MCP", version="0.1.9")
        assert manifest["install"]["env"]["WORKSPACE_ROOT"] == "C:/"
        assert manifest["version"] == "0.1.9"
        await k.stop()

    asyncio.run(run())


# ---------------------------------------------------------------- state
def test_state_tool_calls_and_export():
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        st.record_tool_call(client="Claude Desktop", mcp="toy", tool="echo",
                            operation="test", input_summary="{'a':1}",
                            output_summary="ok", status="Basarili",
                            duration_ms=12.5,
                            request_json={"a": 1}, response_json={"r": "ok"})
        st.record_tool_call(client="Cursor", mcp="toy", tool="echo",
                            operation="test", input_summary="{'b':2}",
                            output_summary="ok", status="Basarili",
                            duration_ms=8.0,
                            request_json={"b": 2}, response_json={"r": "ok"})
        calls = st.tool_calls()
        assert len(calls) == 2
        assert st.tool_calls(client="Claude Desktop")[0]["client"] == "Claude Desktop"
        assert set(st.tool_call_clients()) == {"Cursor", "Claude Desktop"}
        usage = st.tool_usage_by_tool()[("toy", "echo")]
        assert usage["call_count"] == 2 and usage["last_client"] in {
            "Claude Desktop", "Cursor"}
        detail = st.tool_call_detail(st.tool_calls(client="Cursor")[0]["id"])
        assert detail["request_json"] == {"b": 2}
        csv_out = st.export_tool_calls("csv")
        assert csv_out.splitlines()[0].startswith("id,ts,client")
        assert st.tool_calls(status="Hata") == []
        await st.stop()

    asyncio.run(run())


def test_gateway_bookkeep_bounded_queue():
    """tool kayit defteri BOUNDED kuyruk + tek consumer; kuyruk
    dolunca dusurur (drop policy), worker sirayla isler."""
    from mcpcore.modules.gateway import GatewayModule

    async def run():
        gw = GatewayModule()
        # worker yokken dogrudan calistirilir (fallback)
        out = []
        gw._enqueue_bookkeep(lambda: out.append("direct"))
        assert out == ["direct"]

        gw._bookkeep_queue = asyncio.Queue(maxsize=2)
        processed = []
        gw._enqueue_bookkeep(lambda: processed.append(1))
        gw._enqueue_bookkeep(lambda: processed.append(2))
        gw._enqueue_bookkeep(lambda: processed.append(3))   # dolu -> dusur
        assert gw._bookkeep_dropped == 1
        worker = asyncio.create_task(gw._bookkeep_loop())
        await asyncio.wait_for(gw._bookkeep_queue.join(), timeout=2)
        worker.cancel()
        assert processed == [1, 2]

    asyncio.run(run())


def test_argument_coercion_metadata_saved():
    """coerce edilen alanlar tool detail'de kalici gorunur."""
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        # record yolu (on-yazim basarisiz dustugunde kullanilan tek-seferlik)
        cid = st.record_tool_call(
            client="Cursor", mcp="toy", tool="run", operation="",
            input_summary="{}", output_summary="ok", status="Basarili",
            duration_ms=1.0, request_json={"a": 1}, response_json={"r": 1},
            coercion={"changed": True, "fields": ["depth", "items"]})
        detail = st.tool_call_detail(cid)
        assert detail["coercion"]["changed"] is True
        assert detail["coercion"]["fields"] == ["depth", "items"]
        # begin/finish yolu (canli akis): coercion begin'de yazilir, korunur
        bid = st.begin_tool_call(
            client="Cursor", mcp="toy", tool="run", operation="",
            input_summary="{}", request_json={"a": 1},
            coercion={"changed": False, "fields": []})
        st.finish_tool_call(bid, output_summary="ok", status="Basarili",
                            duration_ms=1.0, response_json={"r": 1})
        assert st.tool_call_detail(bid)["coercion"] == {
            "changed": False, "fields": []}
        await st.stop()

    asyncio.run(run())


def test_entrypoint_no_run_import():
    """`python -m mcpcore` farkli cwd'de `ModuleNotFoundError: run`
    vermemeli. __main__._import_cli paket UST dizinini yola ekleyip run.cli'yi
    bulabilmeli; modul yuklenirken top-level `from run import` YAPMAMALI."""
    import importlib
    main_mod = importlib.import_module("mcpcore.__main__")
    # modul govdesinde dogrudan run import edilmemeli (lazy olmali)
    assert not hasattr(main_mod, "cli")
    cli = main_mod._import_cli()
    assert callable(cli)
    # run modulu artik import edilebilir durumda
    import run
    assert hasattr(run, "cli")


def test_bench_tool_calls_percentile():
    """benchmark script percentile (nearest-rank) ve argparse
    dogrulamasi importable + dogru."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "bench_tool_calls",
        Path(__file__).resolve().parents[1] / "scripts" / "bench_tool_calls.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)

    vals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    assert bench.percentile([], 50) == 0.0
    assert bench.percentile([42], 50) == 42
    assert bench.percentile(vals, 50) == 50      # nearest-rank: ceil(.5*10)=5 -> 50
    assert bench.percentile(vals, 95) == 100
    assert bench.percentile(vals, 99) == 100
    assert bench.percentile(vals, 0) == 10
    assert bench.percentile(vals, 100) == 100
    # gecersiz --args -> exit 2 (canli gateway gerektirmez)
    assert bench.main(["--tool", "x", "--args", "not-json"]) == 2
    assert bench.main(["--tool", "x", "--args", "[1,2]"]) == 2


def test_cold_start_policy_bounded_wait_and_fail_fast():
    """bounded_wait sinirli sure bekler, hazir olmazsa hizli
    McpError; fail_fast hic beklemeden hata doner; ikisi de arka plan warm'i
    iptal etmez (ensure_start_task)."""
    import pytest as _pytest
    from mcpcore.modules.gateway import GatewayModule
    from mcpcore.modules.runtime import McpError
    gw = GatewayModule()

    class FakeState:
        def __init__(self, policy):
            self.policy = policy
        def get(self, ns, key, default=None):
            if key == "tool_cold_start_policy":
                return self.policy
            if key == "tool_cold_start_wait_ms":
                return 30
            return default

    async def run():
        never = asyncio.get_event_loop().create_future()

        class RT:
            def ensure_start_task(self, mid):
                return never
            async def start_mcp(self, mid):
                return await never

        with _pytest.raises(McpError):       # bounded_wait -> timeout -> hata
            await gw._cold_start_with_policy(RT(), FakeState("bounded_wait"), "x")
        assert not never.cancelled()         # arka plan warm IPTAL EDILMEDI
        with _pytest.raises(McpError):       # fail_fast -> hemen hata
            await gw._cold_start_with_policy(RT(), FakeState("fail_fast"), "x")
        assert not never.cancelled()
        never.cancel()

    asyncio.run(run())


def test_ensure_start_task_singleflight_survives_awaiter_cancel(temp_home):
    """ensure_start_task singleflight; awaiter iptal edilse de
    gorev _start_tasks'tan DUSMEZ (cift start onlenir)."""
    from mcpcore.modules.runtime import RuntimeModule
    rt = RuntimeModule()

    async def run():
        started = {"n": 0}
        ev = asyncio.Event()

        async def fake_inner(mid):
            started["n"] += 1
            await ev.wait()
            return "running"

        rt._start_mcp_inner = fake_inner
        rt._running = {}
        t1 = rt.ensure_start_task("x")
        t2 = rt.ensure_start_task("x")
        assert t1 is t2                             # singleflight (ayni gorev)
        await asyncio.sleep(0)                      # inner ilk satirini calistir
        assert started["n"] == 1
        # awaiter iptali (bounded_wait gibi) gorevi kaldirmamali
        try:
            await asyncio.wait_for(asyncio.shield(t1), timeout=0.01)
        except asyncio.TimeoutError:
            pass
        t3 = rt.ensure_start_task("x")
        assert t3 is t1 and started["n"] == 1       # ayni gorev, cift start yok
        ev.set()
        assert await t1 == "running"

    asyncio.run(run())


def test_http_persistent_cooldown():
    """kalici HTTP hata alinca KALICI degil cooldown ile gecici
    devre disi; cooldown icinde fallback, sonrasinda tekrar denenir."""
    import time as _time
    from mcpcore.modules.runtime import HttpClient

    async def run():
        c = HttpClient("m", "http://x/mcp", {}, persistent=True)
        calls = {"keep": 0, "post": 0}

        def bad_keep(msg, timeout):
            calls["keep"] += 1
            raise OSError("connection reset")

        def ok_post(msg, timeout):
            calls["post"] += 1
            return {"result": {"ok": True}}

        c._post_keepalive = bad_keep
        c._post = ok_post
        c._close_conn = lambda: None
        msg = {"jsonrpc": "2.0", "method": "tools/list"}
        r1 = await c._send(dict(msg), "tools/list", 5)
        assert r1 == {"result": {"ok": True}}
        assert calls["keep"] == 1 and calls["post"] == 1
        assert c._persistent_disabled_until > _time.monotonic()  # cooldown set
        # cooldown icinde keepalive DENENMEZ (kalici kapanma degil)
        await c._send(dict(msg), "tools/list", 5)
        assert calls["keep"] == 1 and calls["post"] == 2
        # cooldown bitince persistent tekrar denenir
        c._persistent_disabled_until = 0.0
        await c._send(dict(msg), "tools/list", 5)
        assert calls["keep"] == 2

    asyncio.run(run())


def test_gateway_bookkeeping_stats_and_cancel():
    """bookkeeping kuyruk metrikleri (drop gizlenmez) +
    cancel_tool_call aktif gorevi iptal eder."""
    from mcpcore.modules.gateway import GatewayModule

    async def run():
        gw = GatewayModule()
        s = gw.bookkeeping_stats()
        assert s["queue_max"] == gw._BOOKKEEP_MAXSIZE
        assert s["queue_size"] == 0 and s["dropped"] == 0
        gw._bookkeep_queue = asyncio.Queue(maxsize=1)
        gw._enqueue_bookkeep(lambda: None)   # dolu
        gw._enqueue_bookkeep(lambda: None)   # dusurulur
        s2 = gw.bookkeeping_stats()
        assert s2["dropped"] == 1 and s2["queue_size"] == 1

        ev = asyncio.Event()
        task = asyncio.ensure_future(ev.wait())
        gw._active_tool_tasks["7"] = task
        res = gw.cancel_tool_call("7")
        assert res["cancelled"] == 1 and "7" in gw._cancelled_calls
        await asyncio.sleep(0)
        assert task.cancelled()

    asyncio.run(run())


def test_state_begin_finish_tool_call_live_stream():
    """Canli akis: cagri BASLARKEN 'Çalışıyor' satiri yazilir, bitince AYNI
    satir guncellenir (yeni satir eklenmez, baslangic ts'si korunur)."""
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        call_id = st.begin_tool_call(
            client="Claude Desktop", mcp="toy", tool="slow",
            operation="uzun islem", input_summary="{'a':1}",
            request_json={"a": 1})
        pending = st.tool_calls()[0]
        assert pending["id"] == call_id
        assert pending["status"] == "Çalışıyor"
        assert pending["duration_ms"] == 0
        start_ts = pending["ts"]

        st.finish_tool_call(
            call_id, output_summary="tamam", status="Basarili",
            duration_ms=4321.0, response_json={"r": "ok"})
        rows = st.tool_calls()
        assert len(rows) == 1, "tamamlama YENI satir eklememeli"
        done = rows[0]
        assert done["id"] == call_id
        assert done["status"] == "Basarili"
        assert done["duration_ms"] == 4321.0
        assert done["output_summary"] == "tamam"
        assert done["ts"] == start_ts, "baslangic ts'si korunmali"
        # canli satir durum filtresiyle bulunabilir olmali
        orphan = st.begin_tool_call(client="Cursor", mcp="toy", tool="x",
                                    operation="", input_summary="{}",
                                    request_json={})
        running = st.tool_calls(status="Çalışıyor")
        assert len(running) == 1 and running[0]["tool"] == "x"
        await st.stop()

        # Yeniden baslatmada yarim "Çalışıyor" satir terminal duruma cekilir
        # (cagri ortasinda kapanma sonrasi sonsuz "calisiyor" kalmasin).
        st2 = StateModule()
        await st2.start()
        assert st2.tool_calls(status="Çalışıyor") == []
        assert "Kesildi" in st2.tool_call_detail(orphan)["error"]
        await st2.stop()

    asyncio.run(run())


def test_state_kv():
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        st.set("settings", "x", {"a": 1})
        assert st.get("settings", "x") == {"a": 1}
        st.delete("settings", "x")
        assert st.get("settings", "x") is None
        await st.stop()

    asyncio.run(run())


def test_state_skips_corrupt_kv_values():
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        try:
            st._db.execute(
                "INSERT INTO kv(ns,k,v,updated) VALUES (?,?,?,?)",
                ("settings", "broken", "{", 0),
            )
            st._db.execute(
                "INSERT INTO kv(ns,k,v,updated) VALUES (?,?,?,?)",
                ("settings", "valid", '"ok"', 0),
            )
            st._db.commit()
            assert st.get("settings", "broken", "fallback") == "fallback"
            assert st.items("settings") == {"valid": "ok"}
        finally:
            await st.stop()

    asyncio.run(run())


def test_event_bus_stop_drops_stuck_and_pending_events():
    from mcpcore.events import EventBus

    async def run():
        bus = EventBus(handler_timeout=60, drain_timeout=0.01)
        entered = asyncio.Event()

        async def stuck(_event):
            entered.set()
            await asyncio.Event().wait()

        bus.subscribe("*", stuck)
        await bus.start()
        await bus.publish("one")
        await bus.publish("two")
        await asyncio.wait_for(entered.wait(), timeout=0.1)
        await asyncio.wait_for(bus.stop(), timeout=0.2)
        assert not bus.running
        assert bus._queue.empty()
        assert bus._queue._unfinished_tasks == 0

    asyncio.run(run())


def test_coerce_arguments_from_stringified_json():
    """ChatGPT tarzi string'lenmis degerler semaya gore gercek tipe doner."""
    from mcpcore.modules.gateway import coerce_arguments
    schema = {"type": "object", "properties": {
        "operations": {"type": "array"},
        "depth": {"type": "integer"},
        "ratio": {"type": "number"},
        "groupByType": {"type": "boolean"},
        "name": {"type": "string"},
        "meta": {"type": "object"},
        "mixed": {"type": ["string", "null"]},
    }}
    out = coerce_arguments({
        "operations": '[{"type":"create","path":"a.txt"}]',
        "depth": "2", "ratio": "0.5", "groupByType": "false",
        "name": "[bu string kalmali]", "meta": '{"k":1}',
        "mixed": "[1,2]", "bilinmeyen": "[3]",
    }, schema)
    assert out["operations"] == [{"type": "create", "path": "a.txt"}]
    assert out["depth"] == 2 and out["ratio"] == 0.5
    assert out["groupByType"] is False
    assert out["name"] == "[bu string kalmali]"      # string tipi dokunulmaz
    assert out["meta"] == {"k": 1}
    assert out["mixed"] == "[1,2]"                   # union string icerir
    assert out["bilinmeyen"] == "[3]"                # semada yok -> dokunma
    # arguments'in tamami string gelirse de cozulur
    assert coerce_arguments('{"depth":"3"}', schema)["depth"] == 3
    # bozuk deger oldugu gibi kalir
    assert coerce_arguments({"depth": "abc"}, schema)["depth"] == "abc"


def test_retry_helpers_for_broken_schemas():
    """Sema 'string' dese de tip hatasi donen sunucular icin yeniden deneme."""
    from mcpcore.modules.gateway import (_is_type_mismatch_error,
                                         _parse_json_strings)
    out = _parse_json_strings({
        "operations": '[{"type":"create"}]',
        "note": "duz metin", "num": "5", "broken": "[gecersiz"})
    assert out["operations"] == [{"type": "create"}]
    assert out["note"] == "duz metin" and out["num"] == "5"
    assert out["broken"] == "[gecersiz"
    assert _is_type_mismatch_error("INVALID_OPERATION Operations must be an array")
    assert _is_type_mismatch_error("expected object, got string")
    assert not _is_type_mismatch_error("File not found: x.txt")


# ---------------------------------------------------------------- gateway yardimcilari
def test_friendly_client_and_content_text():
    from mcpcore.modules.gateway import _content_text, _friendly_client
    assert _friendly_client("claude-desktop-test") == "Claude Desktop"
    assert _friendly_client("Cursor 1.2") == "Cursor"
    assert _friendly_client("ozel") == "ozel"
    assert _content_text({"content": [{"type": "text", "text": "merhaba"}]}) == "merhaba"
    assert _content_text({"content": []}) == "0 icerik blogu"


def test_gateway_management_access_is_local_only():
    from mcpcore.modules.gateway import GatewayModule

    gateway = GatewayModule()
    assert gateway._management_allowed({"host": "127.0.0.1:8787"})
    assert gateway._management_allowed({
        "host": "localhost:8787",
        "origin": "http://localhost:8787",
    })
    assert gateway._management_allowed({"host": "[::1]:8787"})
    assert not gateway._management_allowed({"host": "public.example.com"})
    assert not gateway._management_allowed({
        "host": "localhost:8787",
        "origin": "https://attacker.example",
    })
    # Host basligi taklit edilse bile uzak socket yonetim API'sine giremez.
    assert not gateway._management_allowed({
        "host": "localhost:8787",
        "_mcpcore_peer": "192.0.2.10",
    })


def test_toolcalls_stream_pushes_event_without_polling():
    """/api/toolcalls/stream: 'tool.called' yayinlanir yayinlanmaz SSE
    govdesine satir yazilir — 5 saniyelik polling beklenmez."""
    from types import SimpleNamespace

    from mcpcore.events import EventBus
    from mcpcore.modules.gateway import GatewayModule

    class FakeWriter:
        def __init__(self):
            self.chunks: list[bytes] = []

        def write(self, data: bytes) -> None:
            self.chunks.append(data)

        async def drain(self) -> None:
            pass

    async def run():
        bus = EventBus()
        await bus.start()
        gateway = GatewayModule()
        gateway.kernel = SimpleNamespace(bus=bus)
        writer = FakeWriter()

        task = asyncio.create_task(gateway._stream_tool_calls(writer))
        await asyncio.sleep(0.05)   # SSE basliklari yazilsin
        head = b"".join(writer.chunks)
        assert b"text/event-stream" in head

        await bus.publish("tool.called", {
            "id": 1, "client": "Claude Desktop", "mcp": "toy",
            "tool": "echo", "status": "Basarili", "duration_ms": 4.2,
        })
        for _ in range(50):
            await asyncio.sleep(0.02)
            if b"data: " in b"".join(writer.chunks):
                break
        body = b"".join(writer.chunks)
        assert b'"tool": "echo"' in body

        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await bus.stop()

    asyncio.run(run())


def test_runtime_job_append_queues_second_runtime(temp_home):
    from mcpcore.modules.gateway import GatewayModule
    from mcpcore.modules.state import StateModule

    async def run():
        state = StateModule()
        await state.start()
        try:
            gateway = GatewayModule()
            job = gateway._runtime_job_create(state, "install_runtime", [{
                "runtime_id": "python", "action": "install"}])
            job["status"] = "running"
            state.set("runtime_jobs", job["job_id"], job)

            queued = gateway._runtime_job_append(state, job, [{
                "runtime_id": "node", "action": "install"}])

            assert queued["queued_behind"] is True
            saved = state.get("runtime_jobs", job["job_id"])
            assert [item["runtime_id"] for item in saved["items"]] == [
                "python", "node"]
            assert saved["items"][1]["status"] == "queued"
            job["items"][0]["status"] = "installed"
            saved = gateway._runtime_job_save_item(
                state, job["job_id"], 0, job["items"][0], job)
            assert [item["runtime_id"] for item in saved["items"]] == [
                "python", "node"]
            assert saved["items"][0]["status"] == "installed"
            assert saved["items"][1]["status"] == "queued"
        finally:
            await state.stop()

    asyncio.run(run())


# ---------------------------------------------------------------- npm yerel kurulum
def test_npm_pkg_name_parsing():
    from mcpcore.modules.runtimes import RuntimesModule
    f = RuntimesModule.npm_pkg_name
    assert f("@scope/ad@1.2.3") == "@scope/ad"
    assert f("@scope/ad") == "@scope/ad"
    assert f("ad@latest") == "ad"
    assert f("chrome-devtools-mcp@latest") == "chrome-devtools-mcp"
    assert f("mongodb-mcp-server") == "mongodb-mcp-server"


def test_local_node_command_resolves_bin(temp_home, monkeypatch):
    """Yerel kurulmus paket dogrudan node ile calistirilmali."""
    import json as _json
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "get",
                        lambda name: "C:/fake/node.exe" if name == "node" else None)
    root = paths.mcp_dir("ornek")
    pkg = root / "package" / "node_modules" / "@scope" / "araci"
    pkg.mkdir(parents=True)
    (pkg / "cli.js").write_text("// bin", encoding="utf-8")
    (pkg / "package.json").write_text(_json.dumps(
        {"name": "@scope/araci", "bin": {"araci": "cli.js"}}),
        encoding="utf-8")
    cmd = rt.local_node_command("@scope/araci@2.0.0", root)
    assert cmd == ["C:/fake/node.exe", str(pkg / "cli.js")]
    # Kurulu degilse None; command_for agdan npx fallback yapmaz.
    assert rt.local_node_command("baska-paket", root) is None


def test_desktop_commander_prefers_server_bin_over_setup_helpers(
        temp_home, monkeypatch):
    """Coklu npm bin tablosunda setup/remove degil MCP sunucusu secilir."""
    import json as _json
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    monkeypatch.setattr(
        rt, "select_node_for_engine",
        lambda _spec: {"node": "C:/managed/node.exe", "compatible": True,
                       "reason": "engine-match:>=18"},
    )
    monkeypatch.setattr(rt, "get", lambda _name: "C:/managed/node.exe")
    root = paths.mcp_dir("desktop-commander-terminal-dosya-office")
    pkg = (root / "package" / "node_modules" / "@wonderwhy-er"
           / "desktop-commander")
    (pkg / "dist").mkdir(parents=True)
    for script in ("setup.js", "remove.js", "index.js"):
        (pkg / "dist" / script).write_text("// test", encoding="utf-8")
    (pkg / "package.json").write_text(_json.dumps({
        "name": "@wonderwhy-er/desktop-commander",
        "engines": {"node": ">=18"},
        "bin": {
            "setup": "dist/setup.js",
            "remove": "dist/remove.js",
            "desktop-commander": "dist/index.js",
        },
    }), encoding="utf-8")

    cmd = rt.command_for(
        "npx", "@wonderwhy-er/desktop-commander", [], root
    )
    assert cmd == ["C:/managed/node.exe", str(pkg / "dist" / "index.js")]


def test_npx_command_never_downloads_missing_package_at_initialize(
        temp_home, monkeypatch):
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    monkeypatch.setattr(rt, "get", lambda name: f"C:/managed/{name}.exe")
    with pytest.raises(RuntimeError, match="yerel MCP calistirma girisi"):
        rt.command_for("npx", "missing-package", [], paths.mcp_dir("missing"))


def test_pip_command_uses_package_entry_point(temp_home):
    """Import-adi paket adindan farkliysa (or. office-word-mcp-server ->
    word_mcp_server), command_for paketin dist-info console_scripts giris
    noktasini kullanmali; bozuk '-m <paket>' tahminine DUSMEMELI."""
    import sys as _sys
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    root = paths.mcp_dir("ornek-word")
    venv = root / "package" / "venv"
    binname = "Scripts" if _sys.platform == "win32" else "bin"
    bin_dir = venv / binname
    bin_dir.mkdir(parents=True)
    di = venv / "Lib" / "site-packages" / "office_word_mcp_server-1.1.11.dist-info"
    di.mkdir(parents=True)
    (di / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: office-word-mcp-server\nVersion: 1.1.11\n",
        encoding="utf-8")
    (di / "entry_points.txt").write_text(
        "[console_scripts]\nword_mcp_server = word_document_server.main:run\n",
        encoding="utf-8")
    # venv'de cok betik var; dogru olani entry point belirler
    exe = ".exe" if _sys.platform == "win32" else ""
    for s in ("python", "pip", "pytest", "uvicorn", "word_mcp_server"):
        (bin_dir / f"{s}{exe}").write_text("x", encoding="utf-8")
    cmd = rt.command_for("pip", "office-word-mcp-server", ["--x"], root)
    assert cmd[0].endswith(f"word_mcp_server{exe}"), cmd
    assert "-m" not in cmd, cmd
    assert cmd[-1] == "--x"


def test_computer_control_ocr_uses_declared_console_entry(temp_home):
    """computer-control-mcp iki giris ilan eder; ana CLI tam adla secilir."""
    import sys as _sys
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    root = paths.mcp_dir("bilgisayar-kontrol-ocr")
    venv = root / "package" / "venv"
    bin_dir = venv / ("Scripts" if _sys.platform == "win32" else "bin")
    bin_dir.mkdir(parents=True)
    dist = (venv / "Lib" / "site-packages"
            / "computer_control_mcp-0.3.10.dist-info")
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: computer-control-mcp\nVersion: 0.3.10\n",
        encoding="utf-8")
    (dist / "entry_points.txt").write_text(
        "[console_scripts]\n"
        "computer-control-mcp = computer_control_mcp.cli:main\n"
        "computer-control-mcp-server = computer_control_mcp.server:main\n",
        encoding="utf-8")
    suffix = ".exe" if _sys.platform == "win32" else ""
    for name in ("computer-control-mcp", "computer-control-mcp-server"):
        (bin_dir / f"{name}{suffix}").write_text("test", encoding="utf-8")

    command = rt.command_for("pip", "computer-control-mcp", [], root)
    assert command == [str(bin_dir / f"computer-control-mcp{suffix}")]
    assert "-m" not in command


def test_pip_command_refuses_unverified_module_guess(temp_home):
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    root = paths.mcp_dir("broken-python-entry")
    venv = root / "package" / "venv"
    bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
    bin_dir.mkdir(parents=True)
    python = bin_dir / ("python.exe" if sys.platform == "win32" else "python")
    python.write_text("test", encoding="utf-8")

    with pytest.raises(RuntimeError, match="yerel MCP calistirma girisi"):
        rt.command_for("pip", "distribution-name>=1", [], root)


def test_pip_requirement_name_parsing():
    from mcpcore.modules.runtimes import RuntimesModule

    parse = RuntimesModule.pip_package_name
    assert parse("computer-control-mcp") == "computer-control-mcp"
    assert parse("demo_pkg[fast]>=2,<3; python_version>'3.10'") == "demo_pkg"
    assert parse("demo-pkg @ https://example.invalid/demo.whl") == "demo-pkg"


def test_initialize_timeout_is_normalized_for_all_transports():
    from mcpcore.modules.runtime import (
        DEFAULT_INITIALIZE_TIMEOUT,
        HttpClient,
        StdioClient,
        initialize_timeout,
    )

    assert initialize_timeout(None) == DEFAULT_INITIALIZE_TIMEOUT
    assert initialize_timeout("bozuk") == DEFAULT_INITIALIZE_TIMEOUT
    assert initialize_timeout(1) == 5
    assert initialize_timeout(9999) == 600
    assert HttpClient("http", "http://localhost", {},
                      initialize_timeout_s=75).initialize_timeout == 75
    assert StdioClient("stdio", ["x"], {}, Path("runtime.log"),
                       initialize_timeout_s=75).initialize_timeout == 75


def test_sweep_by_path_protects_current_and_live_pids(monkeypatch):
    """Yol-bazli yetim supurmesi kendi PID'imizi ve CANLI MCP PID'lerini
    KORUR; aksi halde probe->start devrinde yeni baslayan gercek sunucu
    (komut satirinda ayni yolu tasir) oldurulurdu — ilk kurulum hatasi."""
    import os
    import subprocess

    from mcpcore.modules import runtime as runtime_module

    captured = {}
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kwargs: captured.update(script=cmd[-1]))
    runtime_module._sweep_by_path("C:/x/mcps/foo", lambda: {4321, 8765})
    script = captured["script"]
    assert "-notin @(" in script
    assert "*C:/x/mcps/foo*" in script
    for pid in (os.getpid(), 4321, 8765):
        assert str(pid) in script


def test_runtime_pid_tracking_feeds_sweep_excludes():
    from mcpcore.modules.runtime import RuntimeModule

    rt = RuntimeModule()
    assert rt._sweep_excludes() == set()
    rt._track_pid(111)
    rt._track_pid(222)
    rt._track_pid(0)            # 0/yok deger yok sayilir
    assert rt._sweep_excludes() == {111, 222}
    rt._untrack_pid(111)
    assert rt._sweep_excludes() == {222}


def test_probe_install_disables_orphan_sweep(tmp_path, monkeypatch):
    """Probe istemcisi sweep_orphans=False ile olusturulur: dogrulama bitince
    yol supurmesi YAPILMAZ, hemen ardindan ayni yolda baslayan gercek sunucu
    yanlislikla oldurulmez."""
    from mcpcore.modules.runtime import RuntimeModule

    captured = {}

    class FakeClient:
        server_info = {"name": "x"}

        async def open(self):
            pass

        async def close(self):
            pass

    def fake_client_for_recipe(mcp_id, recipe, root, *, log_path=None,
                               on_notification=None, sweep_orphans=True):
        captured["sweep_orphans"] = sweep_orphans
        return FakeClient()

    rt = RuntimeModule()
    monkeypatch.setattr(rt, "_client_for_recipe", fake_client_for_recipe)
    root = tmp_path / "mcp"
    (root / "logs").mkdir(parents=True)

    asyncio.run(rt.probe_install("foo", {"type": "stdio"}, root))
    assert captured["sweep_orphans"] is False


def test_stdio_initialize_reports_early_process_exit(tmp_path):
    from mcpcore.modules.runtime import McpError, StdioClient

    async def run():
        log = tmp_path / "runtime.log"
        client = StdioClient(
            "erken-kapanan",
            [sys.executable, "-c",
             "import sys; print('gercek baslatma hatasi', file=sys.stderr)"],
            {},
            log,
            initialize_timeout_s=5,
        )
        started = asyncio.get_running_loop().time()
        with pytest.raises(McpError, match="yanit vermeden kapandi") as err:
            await client.open()
        elapsed = asyncio.get_running_loop().time() - started
        # Erken cikis, initialize zaman asimini (5s) BEKLEMEDEN raporlanmali.
        # Marj, soguk subprocess spawn maliyetini tolere eder (Windows'ta
        # python.exe ilk acilis ~2s surebilir); onemli olan 5s'i beklememesi.
        assert elapsed < 4.5
        assert "gercek baslatma hatasi" in str(err.value)
        assert client.process is None
        assert client._pending == {}

    asyncio.run(run())


def test_http_initialize_sends_initialized_notification(monkeypatch):
    from mcpcore.modules.runtime import HttpClient

    sent = []
    client = HttpClient("http-test", "http://localhost/mcp", {})

    def fake_post(msg, timeout):
        sent.append((msg, timeout))
        if msg.get("method") == "initialize":
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "serverInfo": {"name": "test"}}}
        return {}

    monkeypatch.setattr(client, "_post", fake_post)

    async def run():
        await client.open()
        assert client.alive
        assert [msg["method"] for msg, _ in sent] == [
            "initialize", "notifications/initialized"]
        assert "id" not in sent[1][0]

    asyncio.run(run())


def test_select_node_for_engine_picks_managed_major(monkeypatch):
    """Task 5/6: birden cok yonetilen Node arasindan engines.node'a uyan en
    yuksek major secilir; uyumsuzlukta compatible=False; bilinmeyen spec ->
    varsayilan (hard fail degil)."""
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    # 3 yonetilen Node (v20/v22/v24) — versiyonlar _cached_version'dan gelir
    nodes = {20: "/n/v20/node", 22: "/n/v22/node", 24: "/n/v24/node"}
    rt._node_versions = nodes
    monkeypatch.setattr(rt, "available_nodes", lambda: [
        {"major": 24, "version": "v24.1.0", "node": nodes[24], "npx": ""},
        {"major": 22, "version": "v22.5.0", "node": nodes[22], "npx": ""},
        {"major": 20, "version": "v20.9.0", "node": nodes[20], "npx": ""},
    ])
    # >=20 <23 -> 22 (24 disarida, 20 ve 22 uyar -> en yuksek 22)
    sel = rt.select_node_for_engine(">=20 <23")
    assert sel["compatible"] and sel["major"] == 22
    # >=24 -> 24
    assert rt.select_node_for_engine(">=24")["major"] == 24
    # ^20 -> 20
    assert rt.select_node_for_engine("^20")["major"] == 20
    # bos spec -> varsayilan (ilk = en yuksek)
    assert rt.select_node_for_engine("")["major"] == 24


def test_select_node_for_engine_incompatible_and_unknown(monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "available_nodes", lambda: [
        {"major": 22, "version": "v22.5.0", "node": "/n/v22/node", "npx": ""},
    ])
    # >=24 ama yalniz 22 var -> KESIN uyumsuz (compatible False -> start blok)
    sel = rt.select_node_for_engine(">=24")
    assert sel["compatible"] is False
    # cozulemeyen spec -> varsayilan + compatible True (hard fail degil)
    sel2 = rt.select_node_for_engine("garbage||range")
    assert sel2["compatible"] is True


def test_local_node_command_blocks_incompatible_engine(tmp_path, monkeypatch):
    """Task 5: kurulu paketin engines.node'unu hicbir yonetilen Node
    saglamiyorsa NodeEngineError (yanlis Node ile calistirma yok)."""
    import json as _json
    import pytest as _pytest
    from mcpcore.modules.runtimes import RuntimesModule, NodeEngineError
    rt = RuntimesModule()
    # tek yonetilen Node: v22
    monkeypatch.setattr(rt, "get", lambda k: "/n/node" if k == "node" else None)
    monkeypatch.setattr(rt, "available_nodes", lambda: [
        {"major": 22, "version": "v22.5.0", "node": "/n/node", "npx": ""}])
    # paket node_modules'a kurulu; engines.node >=24 istiyor
    pkg = tmp_path / "package" / "node_modules" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(
        _json.dumps({"name": "demo", "bin": "cli.js",
                     "engines": {"node": ">=24"}}), encoding="utf-8")
    (pkg / "cli.js").write_text("//", encoding="utf-8")
    with _pytest.raises(NodeEngineError):
        rt.local_node_command("demo", tmp_path)


def test_runtime_version_cache_skips_repeat_subprocess(tmp_path, monkeypatch):
    """Menü geç yükleme düzeltmesi: değişmeyen executable için '--version'
    alt-süreci tekrar çalıştırılmaz (path+mtime önbelleği); executable
    değişince (mtime) yeniden sorgulanır."""
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    exe = tmp_path / "node.exe"
    exe.write_text("x", encoding="utf-8")
    found = {"node": str(exe)}
    monkeypatch.setattr(rt, "rescan", lambda: found)
    rt._found = found

    calls = {"n": 0}

    def fake_version(cmd):
        calls["n"] += 1
        return "20.0.0"

    monkeypatch.setattr(RuntimesModule, "_run_version",
                        staticmethod(fake_version))

    assert rt._versions_for(found)["node"] == "20.0.0"
    assert calls["n"] == 1
    # ikinci çağrı: mtime değişmedi -> önbellekten, alt-süreç YOK
    assert rt._versions_for(found)["node"] == "20.0.0"
    assert calls["n"] == 1
    # force -> yeniden sorgular
    assert rt._versions_for(found, force=True)["node"] == "20.0.0"
    assert calls["n"] == 2
    # executable değişti (mtime) -> yeniden sorgular
    import os
    st = exe.stat()
    os.utime(exe, (st.st_atime, st.st_mtime + 5))
    assert rt._versions_for(found)["node"] == "20.0.0"
    assert calls["n"] == 3


def test_missing_runtime_labels(monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "rescan", lambda: rt._found)
    rt._found = {}  # hicbir runtime yok
    assert rt.missing_runtime("npx") == "Node.js"
    # pip, gerekirse uv ile yonetilen Python'i kendi indirir.
    assert rt.missing_runtime("pip") is None
    assert rt.missing_runtime("docker") == "Docker"
    # http/stdio runtime gerektirmez
    assert rt.missing_runtime("http") is None
    assert rt.missing_runtime("stdio") is None
    # npx icin CALISABILIR kombinasyon sart: tek basina node/npm yetmez
    rt._found = {"node": "C:/x/node"}
    assert rt.missing_runtime("npx") == "Node.js"
    rt._found = {"npm": "C:/x/npm"}
    assert rt.missing_runtime("npx") == "Node.js"
    rt._found = {"npx": "C:/x/npx"}
    assert rt.missing_runtime("npx") == "Node.js"
    rt._found = {"npm": "C:/x/npm", "node": "C:/x/node"}
    assert rt.missing_runtime("npx") is None
    # pip: python varsa yeterli
    rt._found = {"python": "C:/x/python"}
    assert rt.missing_runtime("pip") is None


def test_runtime_rescan_uses_only_managed_runtime_dirs(temp_home, monkeypatch):
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    system_bin = temp_home / "system-bin"
    system_bin.mkdir(parents=True)
    for name in ("node.exe", "npm.cmd", "npx.cmd", "python.exe",
                 "uv.exe", "uvx.exe", "docker.exe", "docker"):
        path = system_bin / name
        path.write_text("", encoding="utf-8")
        path.chmod(0o755)
    monkeypatch.setenv("PATH", str(system_bin))

    rt = RuntimesModule()
    found = rt.rescan()
    assert set(found) == {"docker"}
    assert Path(found["docker"]).resolve().parent == system_bin.resolve()

    managed = paths.home() / "runtimes"
    node_dir = managed / "node"
    node_dir.mkdir(parents=True)
    for name in ("node.exe", "npm.cmd", "npx.cmd"):
        (node_dir / name).write_text("", encoding="utf-8")
    uv_dir = managed / "uv"
    uv_dir.mkdir(parents=True)
    for name in ("uv.exe", "uvx.exe"):
        (uv_dir / name).write_text("", encoding="utf-8")
    py_exe = "python.exe" if sys.platform == "win32" else "bin/python3"
    py_path = managed / "python" / "cpython-3.14.6-x" / py_exe
    py_path.parent.mkdir(parents=True)
    py_path.write_text("", encoding="utf-8")

    found = rt.rescan()
    assert set(found) == {"node", "npm", "npx", "python", "uv", "uvx",
                          "docker"}
    for key, resolved in found.items():
        if key == "docker":
            continue
        assert Path(resolved).resolve().is_relative_to(managed.resolve())


def test_runtime_update_queue_only_updates_available_items():
    from mcpcore.modules.gateway import GatewayModule

    view = {"items": [
        {"id": "node", "installed": True, "updatable": True,
         "update_available": False},
        {"id": "uv", "installed": True, "updatable": False,
         "update_available": True, "can_install_managed": True},
        {"id": "python", "installed": False, "updatable": True,
         "update_available": True},
        {"id": "docker", "installed": True, "updatable": True,
         "update_available": False, "system_managed": True},
        {"id": "build-tools", "installed": True, "updatable": True,
         "update_available": True, "system_managed": True},
    ]}

    assert GatewayModule()._runtime_update_queue(view) == [
        {"runtime_id": "build-tools", "action": "update"},
    ]


def test_runtime_update_available_requires_newer_target_version():
    from mcpcore.modules.gateway import GatewayModule

    gateway = GatewayModule()

    assert gateway._runtime_update_available(
        "3.14.6", "3.14.7", True) is True
    assert gateway._runtime_update_available(
        "3.14.6", "3.14.6", True) is False
    assert gateway._runtime_update_available(
        "17.14.35", "17.14.35 (June 2026)", True) is False
    assert gateway._runtime_update_available("", "3.14.7", True) is False
    assert gateway._runtime_update_available("3.14.6", "", True) is False


def test_runtime_view_treats_unhealthy_managed_runtime_as_installable(temp_home):
    from mcpcore.modules.gateway import GatewayModule

    class FakeRuntimes:
        def info(self, *, force=False):
            return {
                "found": {
                    "node": str(temp_home / "runtimes/node/node.exe"),
                    "npm": str(temp_home / "runtimes/node/npm.cmd"),
                    "npx": str(temp_home / "runtimes/node/npx.cmd"),
                    "uv": str(temp_home / "runtimes/uv/uv.exe"),
                    "uvx": str(temp_home / "runtimes/uv/uvx.exe"),
                },
                # node/uv dosyalari var ama surum okunamiyor: sagliksiz.
                "versions": {"node": "", "npm": "10.0.0", "npx": "10.0.0",
                             "uv": "", "uvx": "0.1.0"},
                "missing": [],
                "managed_dir": str(temp_home / "runtimes"),
                "native_build_tools": {"found": False, "path": ""},
            }

        def runtime_updates(self, *, force=False):
            return {
                "node": {"latest": "24.0.0", "managed": True,
                         "update_available": True},
                "uv": {"latest": "0.2.0", "managed": True,
                       "update_available": True},
                "python": {"latest": "", "managed": False,
                           "update_available": False},
                "docker": {"latest": "", "managed": False,
                           "system_managed": True,
                           "update_available": False},
                "build_tools": {"latest": "", "installed": "",
                                "managed": False,
                                "system_managed": True,
                                "update_available": False},
            }

    class FakeInstaller:
        def list_installed(self):
            return []

    class FakeState:
        def get(self, *_args):
            return {}

    class FakeKernel:
        def get_module(self, name, _type=None):
            return {
                "runtimes": FakeRuntimes(),
                "installer": FakeInstaller(),
                "state": FakeState(),
            }[name]

    async def run():
        gateway = GatewayModule()
        gateway.kernel = FakeKernel()
        view = await gateway._runtime_view(force=True)
        node = next(item for item in view["items"] if item["id"] == "node")
        uv = next(item for item in view["items"] if item["id"] == "uv")
        assert node["status"] == "missing"
        assert node["installed"] is False
        assert node["installable"] is True
        assert node["update_available"] is False
        assert uv["status"] == "missing"
        assert uv["installed"] is False
        assert uv["installable"] is True
        assert uv["update_available"] is False

    asyncio.run(run())


def test_runtime_view_includes_system_managed_docker_and_build_tools(temp_home):
    from mcpcore.modules.gateway import GatewayModule

    class FakeRuntimes:
        def info(self, *, force=False):
            return {
                "found": {
                    "node": str(temp_home / "runtimes/node/node.exe"),
                    "npm": str(temp_home / "runtimes/node/npm.cmd"),
                    "npx": str(temp_home / "runtimes/node/npx.cmd"),
                    "docker": "C:/Program Files/Docker/Docker/resources/bin/docker.exe",
                },
                "versions": {"node": "1.0.0", "npm": "1.0.0",
                             "npx": "1.0.0", "docker": "24.0.0"},
                "missing": ["python"],
                "managed_dir": str(temp_home / "runtimes"),
                "native_build_tools": {"found": True,
                                       "path": "C:/VS/BuildTools"},
            }

        def runtime_updates(self, *, force=False):
            return {
                "node": {"latest": "2.0.0", "managed": True,
                         "update_available": True},
                "uv": {"latest": "", "managed": False,
                       "update_available": False},
                "python": {"latest": "", "managed": False,
                           "update_available": False},
                "docker": {"latest": "99.0.0", "managed": False,
                           "system_managed": True,
                           "update_available": True},
                "build_tools": {"latest": "99.0.0",
                                "installed": "17.0.0",
                                "managed": True,
                                "system_managed": True,
                                "update_available": True},
            }

    class FakeInstaller:
        def list_installed(self):
            return [{"install": {"type": "npx"}},
                    {"install": {"type": "docker"}}]

    class FakeState:
        def get(self, *_args):
            return {}

    class FakeKernel:
        def get_module(self, name, _type=None):
            return {
                "runtimes": FakeRuntimes(),
                "installer": FakeInstaller(),
                "state": FakeState(),
            }[name]

    async def run():
        gateway = GatewayModule()
        gateway.kernel = FakeKernel()
        view = await gateway._runtime_view(force=True)
        ids = [item["id"] for item in view["items"]]
        assert ids == ["node", "npm", "npx", "python", "uv", "uvx",
                       "docker", "build-tools"]
        docker = next(item for item in view["items"]
                      if item["id"] == "docker")
        build_tools = next(item for item in view["items"]
                           if item["id"] == "build-tools")
        assert docker["system_managed"] and docker["updatable"]
        assert build_tools["system_managed"] and build_tools["updatable"]
        assert all("can_install_managed" not in item
                   for item in view["items"])

    asyncio.run(run())


def test_native_build_tools_status(monkeypatch, tmp_path):
    from mcpcore.modules import runtimes as runtimes_module
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    monkeypatch.setattr(runtimes_module.sys, "platform", "win32")
    missing = tmp_path / "missing-vswhere.exe"
    monkeypatch.setattr(rt, "_vswhere_path", lambda: missing)
    status = rt.native_build_tools_info()
    assert status["applicable"] and not status["found"]
    assert "C++" in status["note"]

    vswhere = tmp_path / "vswhere.exe"
    vswhere.write_text("", encoding="utf-8")
    monkeypatch.setattr(rt, "_vswhere_path", lambda: vswhere)

    class Result:
        stdout = "C:/BuildTools\n"

    monkeypatch.setattr("subprocess.run", lambda *a, **k: Result())
    status = rt.native_build_tools_info()
    assert status["found"]
    assert status["path"] == "C:/BuildTools"


def test_install_blocked_when_runtime_missing(temp_home, monkeypatch):
    """Gereken runtime yoksa kurulum HIC olmamali (yarim kurulum yok)."""
    import mcpcore.paths as P
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule()))
        await k.start()
        try:
            rt = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(rt, "rescan", lambda: rt._found)
            for key in ("node", "npm", "npx"):
                rt._found.pop(key, None)
            inst = k.get_module("installer", InstallerModule)
            with pytest.raises(RuntimeError, match="Node.js"):
                await inst.install_manual(
                    "Bozuk", InstallRecipe(type="npx", package="@x/y"))
            # hicbir klasor olusmamali
            assert [c.name for c in P.mcps_root().iterdir()] == [] \
                if P.mcps_root().exists() else True
        finally:
            await k.stop()

    asyncio.run(run())


def test_uninstall_is_manifest_first(temp_home):
    """Manifest once silinir: bir dosya kilitli kalsa bile MCP listeden gider."""
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtime import RuntimeModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(RuntimeModule()))
        await k.start()
        try:
            inst = k.get_module("installer", InstallerModule)
            mf = await inst.install_manual(
                "Silinecek", InstallRecipe(type="stdio",
                                           command=["python", "-c", "pass"]))
            assert inst.manifest(mf["id"]) is not None
            ok = await inst.uninstall(mf["id"])
            assert ok and inst.manifest(mf["id"]) is None
            assert mf["id"] not in [m["id"] for m in inst.list_installed()]
        finally:
            await k.stop()

    asyncio.run(run())


# ---------------------------------------------------------------- curated & aiconfig
def test_curated_catalog_loads():
    from mcpcore.modules.sources import CuratedAdapter
    results = CuratedAdapter().search("")
    ids = {r.id for r in results}
    assert len(results) >= 20
    assert {"filesystem-resmi", "github-resmi", "kubernetes",
            "jira-atlassian", "desktop-commander"} <= ids
    # her girdinin kurulum tarifi olmali
    assert all(r.install is not None for r in results)
    # arama filtreler
    assert all("jenkins" in (r.id + r.name).lower()
               for r in CuratedAdapter().search("jenkins"))


def test_codex_toml_upsert_and_remove():
    from mcpcore.modules.aiconfig import remove_toml_block, upsert_toml_block
    base = '[model]\nname = "gpt"\n\n[mcp_servers.diger]\ncommand = "x"\n'
    out = upsert_toml_block(base, "http://localhost:8787/mcp")
    assert "[mcp_servers.mcp-core]" in out
    assert "mcp-remote" in out and "[mcp_servers.diger]" in out
    # tekrar upsert cogaltmaz
    out2 = upsert_toml_block(out, "http://localhost:9999/mcp")
    assert out2.count("[mcp_servers.mcp-core]") == 1
    assert "9999" in out2 and "8787" not in out2
    # kaldirma digerlerine dokunmaz
    cleaned = remove_toml_block(out2)
    assert "[mcp_servers.mcp-core]" not in cleaned
    assert "[mcp_servers.diger]" in cleaned and "[model]" in cleaned


# ---------------------------------------------------------------- kapsama & tasima
def test_npx_cache_contained_in_mcp_dir(temp_home):
    """npm cache MCP'nin kendi klasorunde olmali (kapsama ilkesi)."""
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule
    root = paths.mcp_dir("ornek")
    env = RuntimesModule().npx_env(root)
    assert env["npm_config_cache"].startswith(str(root))
    assert Path(env["npm_config_cache"]).parent == root / "state"
    assert root / "package" not in Path(env["npm_config_cache"]).parents


def test_pip_install_runs_dependency_check(tmp_path, monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"python": "python", "uv": "uv"}
    calls = []
    # Sistem Python VARSAYILAN hedefe (3.13) esit -> yeniden kullanilir.
    monkeypatch.setattr(rt, "_python_version", lambda _: (3, 13))
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "demo-package", log)

    # venv NIHAI yolda olusturulur; --relocatable KULLANILMAZ.
    assert calls[0][:4] == ["uv", "venv", "--python", "python"]
    assert "--relocatable" not in calls[0]
    # venv Python'u uv'den BAGIMSIZ dogrulanir (untrusted-mount teshisi).
    assert calls[1][1] == "-c"
    # pip install copy link modu kullanir.
    assert calls[2][:3] == ["uv", "pip", "install"]
    assert "--link-mode" in calls[2]
    assert calls[2][calls[2].index("--link-mode") + 1] == "copy"
    assert calls[2][-2:] == ["--upgrade", "demo-package"]
    assert calls[3][:3] == ["uv", "pip", "check"]


def test_pip_uses_managed_python_when_system_differs(tmp_path, monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"python": "python", "uv": "uv"}
    calls = []
    # Sistem 3.12 ama VARSAYILAN pip hedefi 3.13 -> yonetilen 3.13 indirilir.
    monkeypatch.setattr(rt, "_python_version", lambda _: (3, 12))
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "demo-package", log)

    assert calls[0][0][:4] == ["uv", "python", "install", "3.13"]
    assert calls[1][0][:4] == ["uv", "venv", "--python", "3.13"]
    assert "--relocatable" not in calls[1][0]
    assert calls[2][0][1] == "-c"   # venv Python dogrulamasi
    assert calls[3][0][1] == "-c"   # venv surumu == istenen surum dogrulamasi
    assert calls[4][0][:3] == ["uv", "pip", "install"]
    assert calls[5][0][:3] == ["uv", "pip", "check"]
    for command, kwargs in calls:
        # venv Python dogrulamasi env'siz cagrilabilir; uv komutlari env tasir.
        if command[0] == "uv":
            assert kwargs["env"]["UV_PYTHON_INSTALL_DIR"].endswith(
                "runtimes\\python"
            ) or kwargs["env"]["UV_PYTHON_INSTALL_DIR"].endswith(
                "runtimes/python"
            )
            assert kwargs["env"]["UV_LINK_MODE"] == "copy"


def test_pip_target_python_defaults_to_safe_minor(monkeypatch):
    """pip MCP hedefi VARSAYILAN 3.13; paket araligi sinir koyarsa
    yukari/asagi cekilir. En yeni minor (3.14) varsayilan DEGILDIR (wheel/
    transitif uyum riski)."""
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    monkeypatch.delenv("MCPCORE_PIP_LATEST_PYTHON", raising=False)
    # kisitsiz -> guvenli varsayilan 3.13
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    assert rt._target_python("x") == (3, 13)
    # >=3.13 -> varsayilan zaten karsiliyor
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: ((3, 13), None))
    assert rt._target_python("x") == (3, 13)
    # >=3.10,<3.13 -> ust sinir nedeniyle 3.12
    monkeypatch.setattr(rt, "_package_python_range",
                        lambda _p: ((3, 10), (3, 13)))
    assert rt._target_python("x") == (3, 12)
    # alt sinir varsayilandan yeni -> alt siniri kullan (paket 3.15 zorunlu)
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: ((3, 15), None))
    assert rt._target_python("x") == (3, 15)


def test_pip_target_python_latest_opt_in(monkeypatch):
    """MCPCORE_PIP_LATEST_PYTHON acikken aralik izin verirse uv'nin
    en guncel stabil minor'u tercih edilir."""
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    monkeypatch.setenv("MCPCORE_PIP_LATEST_PYTHON", "1")
    monkeypatch.setattr(rt, "latest_stable_python", lambda: (3, 14))
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    assert rt._target_python("x") == (3, 14)
    # en guncel paket ust sinirini asarsa varsayilan/aralik gecerli kalir
    monkeypatch.setattr(rt, "_package_python_range",
                        lambda _p: ((3, 10), (3, 14)))
    assert rt._target_python("x") == (3, 13)


def test_incompatible_python_cap_is_service_independent():
    """uv surum-uyumsuzluk ciktisindan izin verilen en yuksek minor okunur;
    surum-disi hatalarda None (paket adina ozel kural YOK)."""
    from mcpcore.modules.runtimes import RuntimesModule as R

    # kullanicinin gercek hatasi: litellm <3.14 ama 3.14 kurulu -> 3.13
    msg = ("The package `litellm` requires Python >=3.10, <3.14, "
           "but `3.14.6` is installed")
    assert R._incompatible_python_cap(msg) == (3, 13)
    # birden cok tavan -> en kisitlayici
    assert R._incompatible_python_cap(
        "no solution found; requires Python <3.13 and <3.14") == (3, 12)
    # surum-disi gercek hata -> None (gereksiz geri-dusus yok)
    assert R._incompatible_python_cap(
        "gyp ERR! build error: node-gyp failed") is None
    # uyumsuzluk imzasi var ama tavan yok -> None
    assert R._incompatible_python_cap("requires Python >=3.10 only") is None


def test_pip_install_falls_back_to_lower_python_on_incompatibility(
        tmp_path, monkeypatch):
    """SERVIS-BAGIMSIZ: en yeni Python (3.14) bir (transitif) bagimlilik icin
    uyumsuzsa, kurulum kullanici tekrar denemeden bir alt minor'a (3.13) inip
    ayni cagride basariyla kurar."""
    import subprocess

    from mcpcore.modules.runtimes import RuntimesModule

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"uv": "uv"}
    # En guncel 3.14'ten basla (opt-in) ki uyumsuzluk geri-dususu test edilsin.
    monkeypatch.setenv("MCPCORE_PIP_LATEST_PYTHON", "1")
    monkeypatch.setattr(rt, "_python_version", lambda _p: None)
    monkeypatch.setattr(rt, "latest_stable_python", lambda: (3, 14))
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")
    monkeypatch.setattr(rt, "rescan", lambda: {})

    venv_requests = []

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["uv", "venv", "--python"]:
            venv_requests.append(cmd[3])
        if cmd[:3] == ["uv", "pip", "check"] and venv_requests[-1] == "3.14":
            # run_uv sozlesmesi: hata, cikti + returncode ile raporlanir;
            # run_uv ciktiyi log dosyasina yazar ve UvError yukseltir.
            return subprocess.CompletedProcess(
                cmd, 1,
                "The package `litellm` requires Python >=3.10, "
                "<3.14, but `3.14.6` is installed\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "basic-memory", log)
    assert venv_requests == ["3.14", "3.13"]


def test_pip_install_does_not_retry_on_non_version_error(
        tmp_path, monkeypatch):
    """Surum-disi gercek hatada (or. derleme hatasi) bos yere alt Python'a
    inilmez; hata hemen yukseltilir."""
    import subprocess

    from mcpcore.modules.runtimes import RuntimesModule

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"uv": "uv"}
    monkeypatch.setattr(rt, "_python_version", lambda _p: None)
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")
    monkeypatch.setattr(rt, "rescan", lambda: {})

    venv_requests = []

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["uv", "venv", "--python"]:
            venv_requests.append(cmd[3])
        if cmd[:3] == ["uv", "pip", "install"]:
            return subprocess.CompletedProcess(
                cmd, 1,
                "error: failed building wheel; compiler not found\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    from mcpcore.runtimes.uv import UvError
    with pytest.raises(UvError):
        rt.create_venv_and_install(root, "demo-package", log)
    assert venv_requests == ["3.13"]   # tek deneme; alt surume inilmedi


def test_managed_pythons_newest_first_by_version(temp_home):
    # Dizin adi STRING'iyle siralama '3.9' > '3.14' yanlisina yol aciyordu;
    # parse edilmis surume gore en guncel BASTA gelmeli.
    from mcpcore import paths
    from mcpcore.modules.runtimes import RuntimesModule

    base = paths.home() / "runtimes" / "python"
    exe = "python.exe" if sys.platform == "win32" else "bin/python3"
    for ver in ("3.9.21", "3.14.6", "3.12.13", "3.10.5"):
        target = base / f"cpython-{ver}-x" / exe
        target.parent.mkdir(parents=True)
        target.write_text("", encoding="utf-8")
    found = RuntimesModule._managed_pythons()
    assert "cpython-3.14.6-" in found[0], found
    assert "cpython-3.9.21-" in found[-1], found


def test_update_python_installs_specific_latest_patch(temp_home, monkeypatch):
    # 'uv python install 3.x' ayni minor zaten kuruluysa NO-OP olur; tam yama
    # surumu ('3.x.y') hedeflenmeli ki yeni yama gercekten gelsin.
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")
    monkeypatch.setattr(rt, "latest_python_patch", lambda: "3.14.7")
    monkeypatch.setattr(rt, "rescan", lambda: {})
    monkeypatch.setattr(rt, "get",
                        lambda key: "py" if key == "python" else None)
    captured = {}
    def fake_run(command, **kw):
        captured.update(command=command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.update_python()
    assert captured["command"][:3] == ["uv", "python", "install"]
    assert captured["command"][3] == "3.14.7"   # bare minor "3.14" DEGIL


def test_build_tools_update_handles_annotated_version(tmp_path, monkeypatch):
    # productDisplayVersion "17.14.35 (June 2026)" _ver'i (0,)'a dusurup
    # guncellemeyi gizliyordu; sayisal surum ayiklanip dogru saptanmali.
    if sys.platform != "win32":
        pytest.skip("Build Tools denetimi yalniz Windows'ta calisir")
    from mcpcore import net
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    fake_vswhere = tmp_path / "vswhere.exe"
    fake_vswhere.write_text("", encoding="utf-8")
    monkeypatch.setattr(rt, "_vswhere_path", lambda: fake_vswhere)

    class _Run:
        stdout = json.dumps([{"catalog": {
            "productDisplayVersion": "17.14.34"}, "installationPath": "C:\\BT"}])
    monkeypatch.setattr("subprocess.run", lambda *a, **k: _Run())

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"info": {
                "productDisplayVersion": "17.14.35 (June 2026)"}}).encode()
    monkeypatch.setattr(net, "urlopen_robust", lambda *a, **k: _Resp())

    info = rt.build_tools_update_info()
    assert info["installed"] == "17.14.34"
    assert info["latest"] == "17.14.35 (June 2026)"
    assert info["update_available"] is True


def test_npm_install_uses_clean_non_persistent_prefix(tmp_path, monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"npm": "npm", "node": "node"}
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.npm_install(root, "@vendor/demo", log)

    command, kwargs = calls[0]
    assert command[:4] == [
        "npm", "install", "--prefix", str(root / "package")
    ]
    assert "--no-save" in command
    assert "--package-lock=false" in command
    assert kwargs["env"]["npm_config_cache"] == str(
        root / "state" / "npm-cache"
    )


def test_install_failure_classifies_generic_cleanup_and_import_errors():
    from mcpcore.modules.installer import _install_failure_message

    npm = _install_failure_message(
        "npx", RuntimeError("npm warn cleanup ENOTEMPTY")
    )
    assert "dosya kilidi veya izin" in npm
    assert "onceki calisan surum korundu" in npm

    pip = _install_failure_message(
        "pip", RuntimeError("ImportError: cannot import name 'X'")
    )
    assert "bagimlilik surumleri uyumsuz" in pip
    assert "onceki calisan surum korundu" in pip

    native = _install_failure_message(
        "npx", RuntimeError("npm error gyp ERR! node-gyp rebuild")
    )
    assert "Visual Studio Build Tools" in native
    assert "Windows SDK" in native


def test_install_failure_message_reports_correct_phase():
    """hata hangi asamada olustuysa o gosterilir; pip install hatasi
    'protokol dogrulamasi' gibi YANLIS fazla raporlanmaz."""
    from mcpcore.modules.installer import _install_failure_message

    dep = _install_failure_message(
        "pip", RuntimeError("returned non-zero exit status 2"),
        phase="dependency_install")
    assert "Paket kurulumu tamamlanamadi" in dep
    assert "protokol" not in dep.lower()

    probe = _install_failure_message(
        "pip", RuntimeError("initialize zaman asimi"),
        phase="protocol_probe")
    assert "protokol dogrulamasi tamamlanamadi" in probe.lower()

    post = _install_failure_message(
        "npx", RuntimeError("playwright install failed"),
        phase="postinstall")
    assert "hazirlik tamamlanamadi" in post.lower()

    # untrusted-mount imzasi faza bakmaksizin net gerekce verir
    um = _install_failure_message(
        "pip", RuntimeError("Failed to inspect Python interpreter: "
                            "untrusted mount point (os error 448)"),
        phase="dependency_install")
    assert "guvenilmeyen baglama" in um.lower()


def test_pip_untrusted_mount_falls_back_to_venv_pip(tmp_path, monkeypatch):
    """uv venv Python'u 'untrusted mount point' ile inceleyemezse,
    kurulum venv'in kendi pip'ine duser (servis-bagimsiz, MCP'den bagimsiz)."""
    import subprocess

    from mcpcore.modules import runtimes as rtmod
    from mcpcore.modules.runtimes import RuntimesModule

    monkeypatch.setattr(rtmod.sys, "platform", "win32")
    root = tmp_path / "candidate"
    venv_dir = root / "package" / "venv"
    log_file = root / "logs" / "install.log"
    log_file.parent.mkdir(parents=True)
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")

    seen = []

    def fake_run(cmd, **kwargs):
        seen.append([str(c) for c in cmd])
        if cmd[:3] == ["uv", "pip", "install"]:
            # run_uv bu ciktiyi log'a yazar ve UvUntrustedMountError yukseltir.
            return subprocess.CompletedProcess(
                cmd, 2, "",
                "error: Failed to inspect Python interpreter; "
                "untrusted mount point (os error 448)\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    with open(log_file, "a", encoding="utf-8") as log:
        rt._create_uv_venv(root, venv_dir, "demo", "3.13", False, log, log_file)

    joined = [" ".join(c) for c in seen]
    # uv pip install denendi, untrusted-mount sonrasi venv pip fallback calisti
    assert any(j.startswith("uv pip install") for j in joined)
    assert any("ensurepip" in j for j in joined)
    assert any("-m pip install --upgrade demo" in j for j in joined)


def test_uv_python_install_448_falls_back_to_existing_interpreter(
        tmp_path, monkeypatch):
    """Kullanicinin gercek hatasi: 'uv python install 3.13' iki denemede de
    'untrusted mount point (os error 448)' ile cokuyordu ve kurulum
    VAZGECIYORDU (sistemde araligi saglayan 3.14 varken). Artik kurulum,
    paketin requires-python araligini saglayan MEVCUT yorumlayiciya duser.
    SERVIS-BAGIMSIZ + SURUM-BAGIMSIZ: paket adi/istenen minor fark etmez."""
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.runtimes import python as pyres

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    rt = RuntimesModule()
    rt._found = {"uv": "uv"}
    monkeypatch.setattr(rt, "_python_version", lambda _p: None)
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")
    monkeypatch.setattr(rt, "rescan", lambda: {})
    monkeypatch.setattr(pyres, "scan_managed_pythons", lambda: [])
    monkeypatch.setattr(pyres, "scan_system_pythons",
                        lambda: [("3.14.1", "C:/sys/py314/python.exe")])

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append([str(c) for c in cmd])
        if cmd[:3] == ["uv", "python", "install"]:
            return subprocess.CompletedProcess(
                cmd, 2, "",
                "error: Failed to create Python minor version link directory\n"
                "Caused by: The path cannot be traversed because it contains "
                "an untrusted mount point. (os error 448)\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "demo-package", log)

    installs = [c for c in calls if c[:3] == ["uv", "python", "install"]]
    assert len(installs) == 2            # bir kez temiz yeniden deneme
    venv_cmd = next(c for c in calls if c[:2] == ["uv", "venv"])
    assert venv_cmd[3] == "C:/sys/py314/python.exe"   # fallback yorumlayici
    text = log.read_text(encoding="utf-8")
    assert "untrusted mount point" in text
    assert "3.14.1" in text              # kullaniciya secim raporlanir


def test_fallback_python_respects_package_range_any_version(monkeypatch):
    """Fallback secimi surum-BAGIMSIZ: requires-python araligi disindaki
    yorumlayici (or. en yeni sistem 3.14) SECILMEZ; araliktaki en yeni
    yonetilen surum secilir. Istenen minor mevcutsa o birebir tercih edilir."""
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.runtimes import python as pyres

    rt = RuntimesModule()
    monkeypatch.setattr(pyres, "scan_managed_pythons",
                        lambda: [("3.11.9", "P311"), ("3.10.2", "P310")])
    monkeypatch.setattr(pyres, "scan_system_pythons",
                        lambda: [("3.14.1", "P314")])

    # aralik <3.13: sistem 3.14 elenir, yonetilen 3.11 (en yeni uygun) secilir
    monkeypatch.setattr(rt, "_package_python_range",
                        lambda _p: ((3, 10), (3, 13)))
    assert rt._fallback_python_for("x", "3.12") == ("3.11.9", "P311")

    # istenen minor zaten mevcutsa birebir o doner (3.10 istegi -> 3.10)
    assert rt._fallback_python_for("x", "3.10") == ("3.10.2", "P310")

    # kisitsiz aralikta en yeni (3.14) secilir — 3.13'e ozel kural yok
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    assert rt._fallback_python_for("x", "3.13") == ("3.14.1", "P314")

    # uygun aday yoksa None (cagiran net hatayla surer)
    monkeypatch.setattr(pyres, "scan_managed_pythons", lambda: [])
    monkeypatch.setattr(pyres, "scan_system_pythons", lambda: [])
    assert rt._fallback_python_for("x", "3.13") is None


def test_uv_python_install_448_without_candidate_downloads_direct(
        tmp_path, monkeypatch):
    """Makinede HIC uygun yorumlayici yoksa bile 448 kurulumdan vazgecirmez:
    istenen surum python-build-standalone'dan uv'suz DOGRUDAN indirilir ve
    kurulum onunla surer (kesin cozum)."""
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.runtimes import python as pyres
    from mcpcore.runtimes import python_fetch

    root = tmp_path / "candidate"
    log = root / "logs" / "install.log"
    log.parent.mkdir(parents=True)
    dl_exe = tmp_path / "direct" / "python.exe"
    dl_exe.parent.mkdir()
    dl_exe.write_text("", encoding="utf-8")
    rt = RuntimesModule()
    rt._found = {"uv": "uv"}
    monkeypatch.setattr(rt, "_python_version", lambda _p: None)
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")
    monkeypatch.setattr(rt, "rescan", lambda: {})
    monkeypatch.setattr(pyres, "scan_managed_pythons", lambda: [])
    monkeypatch.setattr(pyres, "scan_system_pythons", lambda: [])
    fetched = {}

    def fake_fetch(version, log=None):
        fetched["version"] = version
        return str(dl_exe)

    monkeypatch.setattr(python_fetch, "install_python_direct", fake_fetch)

    calls = []

    def fake_run(cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        calls.append(cmd)
        if cmd[:3] == ["uv", "python", "install"]:
            return subprocess.CompletedProcess(
                cmd, 2, "", "untrusted mount point (os error 448)")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "demo-package", log)

    assert fetched["version"] == "3.13"           # istenen minor indirilir
    venv_cmd = next(c for c in calls if c[:2] == ["uv", "venv"])
    assert venv_cmd[3] == str(dl_exe)             # indirilen exe kullanildi


def test_uv_venv_448_falls_back_to_stdlib_venv(tmp_path, monkeypatch):
    """uv venv'in KENDISI yol/mount hatasi verirse uv tamamen baypas edilir:
    venv, cozulen yorumlayicinin stdlib -m venv'iyle olusturulur ve kurulum
    surer (surum/paket bagimsiz kurtarma)."""
    from mcpcore.modules import runtimes as rtmod
    from mcpcore.modules.runtimes import RuntimesModule

    monkeypatch.setattr(rtmod.sys, "platform", "win32")
    root = tmp_path / "candidate"
    venv_dir = root / "package" / "venv"
    log_file = root / "logs" / "install.log"
    log_file.parent.mkdir(parents=True)
    exe = tmp_path / "py" / "python.exe"
    exe.parent.mkdir()
    exe.write_text("", encoding="utf-8")     # Path.exists() gecsin
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")

    seen = []

    def fake_run(cmd, **kwargs):
        seen.append([str(c) for c in cmd])
        if cmd[:2] == ["uv", "venv"]:
            return subprocess.CompletedProcess(
                cmd, 2, "",
                "error: untrusted mount point (os error 448)")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    with open(log_file, "a", encoding="utf-8") as log:
        rt._create_uv_venv(root, venv_dir, "demo", str(exe), False,
                           log, log_file)

    assert any(c[1:3] == ["-m", "venv"] and c[0] == str(exe) for c in seen)
    # uv baypas: pip asamasinda uv HIC denenmez (ayni 448 doner); dogrudan
    # venv pip + pip check kullanilir.
    assert not any(c[:3] == ["uv", "pip", "install"] for c in seen)
    assert any("ensurepip" in c for c in seen)
    assert any(c[1:] == ["-m", "pip", "install", "--upgrade", "demo"]
               for c in seen)
    assert any(c[1:] == ["-m", "pip", "check"] for c in seen)


def test_uv_trampoline_broken_venv_rebuilt_with_stdlib(tmp_path, monkeypatch):
    """Kullanicinin gercek senaryosu (astral-sh/uv#19616 sinifi): 'uv venv'
    BASARILI gorunur ama urettigi trampoline python.exe calismaz ('uv
    trampoline failed to spawn ... os error 2' / inceleme 448). Kurulum
    vazgecmek yerine venv'i GERCEK yorumlayiciyla stdlib -m venv olarak
    yeniden kurar ve pip'i venv icinden kullanir. SERVIS/SURUM-BAGIMSIZ."""
    from mcpcore.modules import runtimes as rtmod
    from mcpcore.modules.runtimes import RuntimesModule

    monkeypatch.setattr(rtmod.sys, "platform", "win32")
    root = tmp_path / "candidate"
    venv_dir = root / "package" / "venv"
    log_file = root / "logs" / "install.log"
    log_file.parent.mkdir(parents=True)
    base_exe = tmp_path / "py" / "python.exe"
    base_exe.parent.mkdir()
    base_exe.write_text("", encoding="utf-8")
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "_ensure_uv", lambda: "uv")

    seen = []
    state = {"stdlib_rebuilt": False}

    def fake_run(cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        if cmd[1:3] == ["-m", "venv"]:
            state["stdlib_rebuilt"] = True
        if cmd[1:2] == ["-c"] and "python.exe" in cmd[0].lower():
            # venv trampoline'i: stdlib yeniden kurulum YAPILANA KADAR calismaz
            if cmd[0] != str(base_exe) and not state["stdlib_rebuilt"]:
                raise subprocess.CalledProcessError(2, cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    with open(log_file, "a", encoding="utf-8") as log:
        rt._create_uv_venv(root, venv_dir, "demo", str(base_exe), False,
                           log, log_file)

    assert state["stdlib_rebuilt"]
    assert any(c[:2] == ["uv", "venv"] for c in seen)      # once uv denendi
    assert not any(c[:3] == ["uv", "pip", "install"] for c in seen)
    assert any("ensurepip" in c for c in seen)
    assert any(c[1:] == ["-m", "pip", "install", "--upgrade", "demo"]
               for c in seen)
    text = log_file.read_text(encoding="utf-8")
    assert "trampoline" in text
    assert "uv baypas" in text
    # KESIN COZUM: 448 goruldugunde makine KALICI isaretlenir; sonraki
    # kurulumlar uv'ye hic ugramaz.
    from mcpcore import paths as _p
    assert (_p.resolver().runtime_root / ".uv-untrusted.json").is_file()


def test_uv_blocked_marker_skips_uv_entirely(tmp_path, monkeypatch, temp_home):
    """Isaret varken pip kurulumu uv'ye HIC ugramaz: mevcut/indirilen gercek
    yorumlayici + stdlib venv + venv pip (SERVIS+SURUM-BAGIMSIZ)."""
    from mcpcore.modules import runtimes as rtmod
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.runtimes import python as pyres

    monkeypatch.setattr(rtmod.sys, "platform", "win32")
    root = tmp_path / "candidate"
    log_file = root / "logs" / "install.log"
    log_file.parent.mkdir(parents=True)
    sys_py = tmp_path / "syspy" / "python.exe"
    sys_py.parent.mkdir()
    sys_py.write_text("", encoding="utf-8")
    rt = RuntimesModule()
    monkeypatch.setattr(rt, "rescan", lambda: {})
    monkeypatch.setattr(rt, "_package_python_range", lambda _p: (None, None))
    monkeypatch.setattr(pyres, "scan_managed_pythons", lambda: [])
    monkeypatch.setattr(pyres, "scan_system_pythons",
                        lambda: [("3.13.7", str(sys_py))])
    rt._mark_uv_blocked("test")

    seen = []

    def fake_run(cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    rt.create_venv_and_install(root, "demo-package", log_file)

    assert not any(c[0] == "uv" for c in seen)          # uv HIC cagirilmadi
    assert any(c[0] == str(sys_py) and c[1:3] == ["-m", "venv"] for c in seen)
    assert any("ensurepip" in c for c in seen)
    assert any(c[1:] == ["-m", "pip", "install", "--upgrade", "demo-package"]
               for c in seen)
    assert any(c[1:] == ["-m", "pip", "check"] for c in seen)
    assert "uv'suz kurulum" in log_file.read_text(encoding="utf-8")


def test_native_npm_failure_is_not_retried_with_npx(temp_home, monkeypatch):
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    class TrackingRuntime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        def __init__(self):
            super().__init__()
            self.probed = False

        async def start(self): ...
        async def stop(self): ...

        async def probe_install(self, mcp_id, recipe, candidate_root):
            self.probed = True

    async def run():
        runtime = TrackingRuntime()
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(runtime))
        await k.start()
        try:
            runtimes = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(runtimes, "missing_runtime", lambda _: None)

            def fail_native(candidate_root, package, log_file):
                with open(log_file, "a", encoding="utf-8") as log:
                    log.write("npm error gyp ERR! node-gyp rebuild failed\n")
                raise RuntimeError("npm install failed")

            monkeypatch.setattr(runtimes, "npm_install", fail_native)
            installer = k.get_module("installer", InstallerModule)
            with pytest.raises(RuntimeError, match="Visual Studio Build Tools"):
                await installer._install(
                    name="Native Demo", source="manual",
                    source_id="Native Demo", version="1.0.0",
                    recipe=InstallRecipe(
                        type="npx", package="@vendor/native-demo"
                    ),
                )

            assert not runtime.probed
            assert not (paths.mcps_root() / "native-demo").exists()
            archives = list(
                (paths.home() / "logs" / "install-failures").glob(
                    "native-demo-*.log"
                )
            )
            assert len(archives) == 1
            assert "node-gyp rebuild failed" in archives[0].read_text(
                encoding="utf-8"
            )
        finally:
            await k.stop()

    asyncio.run(run())


def test_failed_package_probe_preserves_existing_install(
        temp_home, monkeypatch):
    """Aday import/baslatma hatasi eski package agacina dokunmamali."""
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    class RejectingRuntime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        async def start(self): ...
        async def stop(self): ...

        async def probe_install(self, mcp_id, recipe, candidate_root):
            marker = candidate_root / "package" / "candidate.txt"
            assert marker.read_text(encoding="utf-8") == "new"
            raise RuntimeError(
                "ImportError: cannot import name 'RemovedSymbol'"
            )

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(RejectingRuntime()))
        await k.start()
        try:
            root = paths.mcp_dir("ornek")
            (root / "package" / "current.txt").write_text(
                "old", encoding="utf-8"
            )
            installer = k.get_module("installer", InstallerModule)
            installer._write_manifest("ornek", {
                "id": "ornek", "name": "Ornek", "source": "manual",
                "source_id": "Ornek", "version": "1.0.0",
                "install": {"type": "pip", "package": "old-package"},
                "enabled": True, "created": 0,
            })
            runtimes = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(runtimes, "missing_runtime", lambda _: None)

            def fake_install(candidate_root, package, log_file):
                (candidate_root / "package" / "candidate.txt").write_text(
                    "new", encoding="utf-8"
                )

            monkeypatch.setattr(
                runtimes, "create_venv_and_install", fake_install
            )
            with pytest.raises(RuntimeError, match="bagimlilik surumleri"):
                await installer._install(
                    name="Ornek", source="manual", source_id="Ornek",
                    version="2.0.0",
                    recipe=InstallRecipe(type="pip", package="new-package"),
                )

            assert (root / "package" / "current.txt").read_text(
                encoding="utf-8"
            ) == "old"
            assert installer.manifest("ornek")["version"] == "1.0.0"
            assert not list((root / "state").glob(".install-*"))
        finally:
            await k.stop()

    asyncio.run(run())


def test_failed_pip_install_preserves_existing_install(
        temp_home, monkeypatch):
    """bagimlilik kurulumu (pip) asamasindaki hata da eski calisan
    paketi geri koymali (probe-red senaryosundan farkli faz)."""
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    class NeverProbedRuntime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        def __init__(self):
            super().__init__()
            self.probed = False

        async def start(self): ...
        async def stop(self): ...

        async def probe_install(self, mcp_id, recipe, candidate_root):
            self.probed = True

    async def run():
        runtime = NeverProbedRuntime()
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(runtime))
        await k.start()
        try:
            root = paths.mcp_dir("ornek-pip")
            (root / "package" / "current.txt").write_text(
                "old", encoding="utf-8")
            installer = k.get_module("installer", InstallerModule)
            installer._write_manifest("ornek-pip", {
                "id": "ornek-pip", "name": "Ornek Pip", "source": "manual",
                "source_id": "Ornek Pip", "version": "1.0.0",
                "install": {"type": "pip", "package": "old-package"},
                "enabled": True, "created": 0,
            })
            runtimes = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(runtimes, "missing_runtime", lambda _: None)

            def fail_install(candidate_root, package, log_file):
                with open(log_file, "a", encoding="utf-8") as log:
                    log.write("error: paket cozulemedi\n")
                raise RuntimeError("pip install failed")

            monkeypatch.setattr(
                runtimes, "create_venv_and_install", fail_install)
            with pytest.raises(RuntimeError):
                await installer._install(
                    name="Ornek Pip", source="manual", source_id="Ornek Pip",
                    version="2.0.0",
                    recipe=InstallRecipe(type="pip", package="new-package"),
                )

            # eski paket agaci geri geldi; probe hic kosmadi; yedek kalmadi
            assert (root / "package" / "current.txt").read_text(
                encoding="utf-8") == "old"
            assert not runtime.probed
            assert installer.manifest("ornek-pip")["version"] == "1.0.0"
            assert not list((root / "state").glob(".package-backup-*"))
        finally:
            await k.stop()

    asyncio.run(run())


def test_successful_package_probe_activates_candidate(temp_home, monkeypatch):
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    class AcceptingRuntime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        async def start(self): ...
        async def stop(self): ...

        async def probe_install(self, mcp_id, recipe, candidate_root):
            assert (candidate_root / "package" / "candidate.txt").exists()
            return {"name": "test"}

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(AcceptingRuntime()))
        await k.start()
        try:
            root = paths.mcp_dir("ornek")
            (root / "package" / "current.txt").write_text(
                "old", encoding="utf-8"
            )
            installer = k.get_module("installer", InstallerModule)
            runtimes = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(runtimes, "missing_runtime", lambda _: None)

            def fake_install(candidate_root, package, log_file):
                (candidate_root / "package" / "candidate.txt").write_text(
                    "new", encoding="utf-8"
                )

            monkeypatch.setattr(
                runtimes, "create_venv_and_install", fake_install
            )
            manifest = await installer._install(
                name="Ornek", source="manual", source_id="Ornek",
                version="2.0.0",
                recipe=InstallRecipe(type="pip", package="new-package"),
            )

            assert manifest["version"] == "2.0.0"
            assert (root / "package" / "candidate.txt").read_text(
                encoding="utf-8"
            ) == "new"
            assert not (root / "package" / "current.txt").exists()
            assert not list((root / "state").glob(".install-*"))
            assert not list((root / "state").glob(".package-backup-*"))
        finally:
            await k.stop()

    asyncio.run(run())


def test_manifest_write_failure_preserves_previous_file(
        temp_home, monkeypatch):
    import json as _json

    from mcpcore import paths
    from mcpcore.modules import installer as installer_module
    from mcpcore.modules.installer import InstallerModule

    root = paths.mcp_dir("atomic")
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        _json.dumps({"id": "atomic", "version": "1"}),
        encoding="utf-8",
    )

    def fail_replace(_source, _target):
        raise OSError("disk full")

    monkeypatch.setattr(installer_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="disk full"):
        InstallerModule()._write_manifest(
            "atomic", {"id": "atomic", "version": "2"})

    assert _json.loads(manifest_path.read_text(
        encoding="utf-8"))["version"] == "1"
    assert not list(root.glob(".manifest.json.write-*.tmp"))


def test_update_start_failure_restores_package_manifest_and_config(
        temp_home, monkeypatch):
    """Yeni paket baslayamazsa guncelleme tum kurulumu geri almali."""
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules import installer as installer_module
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    class Runtime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        def __init__(self):
            super().__init__()
            self.start_calls = 0

        async def start(self): ...
        async def stop(self): ...
        async def stop_mcp(self, _mcp_id): ...
        def is_running(self, _mcp_id): return True

        async def probe_install(self, _mcp_id, _recipe, root):
            assert (root / "package" / "marker.txt").read_text(
                encoding="utf-8"
            ) == "new"

        async def start_mcp(self, _mcp_id):
            self.start_calls += 1
            if self.start_calls == 1:
                raise RuntimeError("new package failed after activation")

    async def run():
        runtime = Runtime()
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(runtime))
        await k.start()
        try:
            root = paths.mcp_dir("ornek")
            (root / "package" / "marker.txt").write_text(
                "old", encoding="utf-8"
            )
            (root / "config" / "settings.json").write_text(
                "old-config", encoding="utf-8"
            )
            installer = k.get_module("installer", InstallerModule)
            installer._write_manifest("ornek", {
                "id": "ornek", "name": "Ornek", "source": "manual",
                "source_id": "Ornek", "version": "1.0.0",
                "install": InstallRecipe(
                    type="pip", package="demo-package"
                ).__dict__,
                "enabled": True, "created": 0,
            })
            runtimes = k.get_module("runtimes", RuntimesModule)
            monkeypatch.setattr(runtimes, "missing_runtime", lambda _: None)
            monkeypatch.setattr(
                installer_module, "live_latest_version",
                lambda *_args, **_kwargs: "2.0.0"
            )

            def fake_install(candidate_root, _package, _log_file):
                (candidate_root / "package" / "marker.txt").write_text(
                    "new", encoding="utf-8"
                )
                (candidate_root / "config" / "settings.json").write_text(
                    "new-config", encoding="utf-8"
                )

            monkeypatch.setattr(
                runtimes, "create_venv_and_install", fake_install
            )
            result = await installer.update("ornek")

            assert not result["ok"] and result["rolled_back"]
            assert (root / "package" / "marker.txt").read_text(
                encoding="utf-8"
            ) == "old"
            assert (root / "config" / "settings.json").read_text(
                encoding="utf-8"
            ) == "old-config"
            assert installer.manifest("ornek")["version"] == "1.0.0"
            assert runtime.start_calls == 2
        finally:
            await k.stop()

    asyncio.run(run())


def test_runtime_directory_activation_rolls_back_on_invalid_candidate(
        tmp_path):
    from mcpcore.modules.runtimes import RuntimesModule

    target = tmp_path / "node"
    target.mkdir()
    (target / "node.exe").write_text("old", encoding="utf-8")
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "node.exe").write_text("new", encoding="utf-8")

    with pytest.raises(RuntimeError, match="eksik"):
        RuntimesModule()._activate_runtime_dir(
            candidate, target, ("node.exe", "npm.cmd")
        )

    assert (target / "node.exe").read_text(encoding="utf-8") == "old"
    assert not list(tmp_path.glob(".node-backup-*"))


def test_runtime_archive_extraction_rejects_path_traversal(tmp_path):
    import io
    import tarfile
    import zipfile

    from mcpcore.modules.runtimes import (
        _safe_extract_tar,
        _safe_extract_zip,
    )

    zip_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("../outside.txt", "owned")
    with zipfile.ZipFile(zip_path) as zf:
        with pytest.raises(RuntimeError, match="Gecersiz|disina"):
            _safe_extract_zip(zf, tmp_path / "zip-out")

    tar_path = tmp_path / "bad.tar"
    with tarfile.open(tar_path, "w") as tf:
        data = b"owned"
        info = tarfile.TarInfo("../outside.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with tarfile.open(tar_path) as tf:
        with pytest.raises(RuntimeError, match="Gecersiz|disina"):
            _safe_extract_tar(tf, tmp_path / "tar-out")

    assert not (tmp_path / "outside.txt").exists()


def test_mcps_root_configurable(temp_home):
    from mcpcore import paths
    paths.ensure_layout()
    assert paths.mcps_root() == paths.home() / "mcps"
    custom = temp_home / "baska-yer"
    paths.set_mcps_root(custom)
    try:
        assert paths.mcps_root() == custom
        assert paths.mcp_dir("x") == custom / "x"
    finally:
        paths.set_mcps_root(None)


def test_installed_data_home_prefers_localappdata(monkeypatch):
    """per-user frozen veri dizini %LOCALAPPDATA% altindadir."""
    from mcpcore import paths
    monkeypatch.setattr(paths.os, "name", "nt")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\X\AppData\Local")
    assert paths.installed_data_home() == (
        Path(r"C:\Users\X\AppData\Local") / "MCP-CORE Personal")


def test_frozen_home_prefers_localappdata_for_fresh_install(
        tmp_path, monkeypatch):
    """taze frozen kurulumda veri %LOCALAPPDATA% altina gider,
    Program Files\\data DEGIL (orasi binary alanidir)."""
    from mcpcore import paths
    exe_dir = tmp_path / "Program Files" / "MCP-CORE Personal"
    exe_dir.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    legacy = tmp_path / ".legacy"
    monkeypatch.setattr(paths, "_frozen_home", None)
    monkeypatch.setattr(paths.sys, "executable", str(exe_dir / "app.exe"))
    monkeypatch.setattr(paths, "installed_data_home", lambda: local)
    monkeypatch.setattr(paths, "default_home", lambda: legacy)
    chosen = paths._frozen_home_dir()
    assert chosen == local
    assert chosen.exists()
    # Program Files\data taze kurulumda kullanilmaz
    assert chosen != exe_dir / "data"


def test_frozen_home_ignores_empty_install_data_for_fresh_install(
        tmp_path, monkeypatch):
    """Bos {app}/data account-private taze kurulum kokunu degistirmemeli."""
    from mcpcore import paths

    install = tmp_path / "Program Files" / "MCP-CORE Personal"
    (install / "data").mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    legacy = tmp_path / ".legacy"
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(install))
    monkeypatch.setattr(paths, "_frozen_home", None)
    monkeypatch.setattr(paths, "installed_data_home", lambda: local)
    monkeypatch.setattr(paths, "default_home", lambda: legacy)

    assert paths._frozen_home_dir() == local
    assert local.is_dir()


def test_frozen_home_preserves_existing_legacy_data(tmp_path, monkeypatch):
    """zaten VERI iceren legacy dizin varsa kullanicinin MCP'leri
    'kaybolmasin' diye o korunur (geriye uyumluluk)."""
    from mcpcore import paths
    exe_dir = tmp_path / "Program Files" / "MCP-CORE Personal"
    exe_dir.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    legacy = tmp_path / ".legacy"
    # legacy'de gercek veri var (core.db markeri)
    (legacy / "history").mkdir(parents=True)
    (legacy / "history" / "core.db").write_text("", encoding="utf-8")
    monkeypatch.setattr(paths, "_frozen_home", None)
    monkeypatch.setattr(paths.sys, "executable", str(exe_dir / "app.exe"))
    monkeypatch.setattr(paths, "installed_data_home", lambda: local)
    monkeypatch.setattr(paths, "default_home", lambda: legacy)
    assert paths._frozen_home_dir() == legacy


def test_frozen_home_persists_redirect_for_external_tools(tmp_path, monkeypatch):
    """Boost Center (tools/mcp_extender.py) mcpcore'u import ETMEZ; frozen
    kurulumda otomatik secilen LOCALAPPDATA konumunu ancak legacy redirect
    dosyasindan ogrenebilir. _frozen_home_dir() taze kurulumda LOCALAPPDATA'yi
    secince bu dosyayi YAZMALI, aksi halde harici araclar 'kurulu MCP
    bulunamadi' regresyonuna geri duser."""
    from mcpcore import paths
    exe_dir = tmp_path / "Program Files" / "MCP-CORE Personal"
    exe_dir.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    legacy = tmp_path / ".legacy"
    monkeypatch.setattr(paths, "_frozen_home", None)
    monkeypatch.setattr(paths.sys, "executable", str(exe_dir / "app.exe"))
    monkeypatch.setattr(paths, "installed_data_home", lambda: local)
    monkeypatch.setattr(paths, "default_home", lambda: legacy)

    chosen = paths._frozen_home_dir()
    assert chosen == local

    marker = legacy / paths.REDIRECT_FILE
    assert marker.exists()
    assert marker.read_text(encoding="utf-8-sig").strip() == str(local)


def test_frozen_home_existing_legacy_data_does_not_write_redirect(
        tmp_path, monkeypatch):
    """Veri zaten legacy'deyse (resolved == legacy) redirect dosyasi
    yazilmamali; legacy zaten herkesin bildigi varsayilan konumdur."""
    from mcpcore import paths
    exe_dir = tmp_path / "Program Files" / "MCP-CORE Personal"
    exe_dir.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    legacy = tmp_path / ".legacy"
    (legacy / "history").mkdir(parents=True)
    (legacy / "history" / "core.db").write_text("", encoding="utf-8")
    monkeypatch.setattr(paths, "_frozen_home", None)
    monkeypatch.setattr(paths.sys, "executable", str(exe_dir / "app.exe"))
    monkeypatch.setattr(paths, "installed_data_home", lambda: local)
    monkeypatch.setattr(paths, "default_home", lambda: legacy)

    assert paths._frozen_home_dir() == legacy
    assert not (legacy / paths.REDIRECT_FILE).exists()


def test_machine_data_home_splits_runtimes_to_localappdata(
        tmp_path, monkeypatch):
    """Gercek kurulumda runtime/ + runtimes/ %LOCALAPPDATA%\\MCP-CORE Personal
    altinda; geri kalan veri (mcps/history/configs) home() altinda. ProgramData
    KULLANILMAZ: bazi makinelerde uv 'untrusted mount point (os error 448)'
    uretiyor ve izinleri kirilgandi."""
    from mcpcore import paths

    local = tmp_path / "LocalAppData"
    program_data = tmp_path / "ProgramData"
    install_data = tmp_path / "Program Files" / "MCP-CORE Personal" / "data"
    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("MCPCORE_INSTALL_DIR",
                       str(tmp_path / "Program Files" / "MCP-CORE Personal"))
    monkeypatch.setenv("PROGRAMDATA", str(program_data))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(paths.os, "name", "nt")
    monkeypatch.setattr(paths, "_home_override", install_data)

    assert paths.home() == install_data
    assert paths.machine_data_home() == local / "MCP-CORE Personal"
    assert paths.runtimes_root() == local / "MCP-CORE Personal" / "runtimes"
    assert paths.runtime_state_dir() == (
        local / "MCP-CORE Personal" / "runtime")
    assert str(program_data) not in str(paths.runtimes_root())
    # mcps/history home altinda kalir (split karistmaz)
    assert paths.mcps_root() == install_data / "mcps"


def test_migrate_legacy_programdata_runtimes(tmp_path, monkeypatch):
    """Eski %PROGRAMDATA% runtime icerigi ilk aciliste %LOCALAPPDATA%'ya
    TASINIR (yuzlerce MB runtime yeniden indirilmez); hedefte ayni klasor
    varsa dokunulmaz."""
    from mcpcore import paths

    local = tmp_path / "LocalAppData"
    legacy = tmp_path / "ProgramData" / "MCP-CORE Personal"
    (legacy / "runtimes" / "node").mkdir(parents=True)
    (legacy / "runtimes" / "node" / "node.exe").write_text(
        "bin", encoding="utf-8")
    (legacy / "runtime").mkdir()
    (legacy / "runtime" / "app.lock.json").write_text("{}", encoding="utf-8")
    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(paths.os, "name", "nt")

    paths.migrate_legacy_machine_root()

    moved = local / "MCP-CORE Personal"
    assert (moved / "runtimes" / "node" / "node.exe").read_text(
        encoding="utf-8") == "bin"
    assert (moved / "runtime" / "app.lock.json").is_file()
    assert not (legacy / "runtimes").exists()
    # Ikinci cagri (hedef dolu) hatasiz no-op olmali.
    paths.migrate_legacy_machine_root()


def test_machine_data_home_unified_under_mcpcore_home(tmp_path, monkeypatch):
    """MCPCORE_HOME set ise (test/dev) TUM veri o kokte toplanir; runtimes
    PROGRAMDATA'ya SICRAMAZ (test izolasyonu korunur)."""
    from mcpcore import paths

    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    monkeypatch.setattr(paths.os, "name", "nt")
    assert paths.machine_data_home() == tmp_path / "h"
    assert paths.runtimes_root() == tmp_path / "h" / "runtimes"
    assert paths.runtime_state_dir() == tmp_path / "h" / "runtime"


def test_mcp_id_validation_blocks_path_escape(temp_home):
    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    paths.ensure_layout()
    for invalid in ("../outside", "a/b", "a\\b", "", "-bad", "UPPER"):
        with pytest.raises(ValueError, match="Gecersiz MCP"):
            paths.mcp_dir(invalid)
        with pytest.raises(ValueError, match="Gecersiz MCP"):
            InstallerModule().manifest(invalid)


def test_move_mcps_root(temp_home):
    """Dizin degisince kurulumlar tasinmali ve ayar kalici olmali."""
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtime import RuntimeModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(RuntimeModule()))
        await k.start()
        try:
            installer = k.get_module("installer", InstallerModule)
            await installer.install_manual(
                "Tasinacak", InstallRecipe(type="stdio",
                                           command=["python", "-c", "pass"]))
            new_dir = temp_home / "yeni-mcps"
            result = await installer.move_mcps_root(str(new_dir))
            assert result["moved"] == 1
            assert (new_dir / "tasinacak" / "manifest.json").exists()
            assert not (paths.home() / "mcps" / "tasinacak").exists()
            # envanter yeni kokten okunuyor
            assert installer.manifest("tasinacak") is not None
            # ayar kalici
            state = k.get_module("state", StateModule)
            assert state.get("settings", "mcps_dir") == str(new_dir.resolve())
        finally:
            await k.stop()
            paths.set_mcps_root(None)

    asyncio.run(run())


def test_move_mcps_root_rolls_back_partial_failure(
        temp_home, monkeypatch):
    """Ikinci tasima patlarsa ilk klasor geri alinip surec geri baslamali."""
    import shutil

    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules import installer as installer_module
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import SourcesModule
    from mcpcore.modules.state import StateModule

    class Runtime(CoreModule):
        name = "runtime"
        requires = ("installer",)

        def __init__(self):
            super().__init__()
            self.started = []
            self.stopped = []

        async def start(self): ...
        async def stop(self): ...
        def is_running(self, mcp_id): return mcp_id == "one"
        async def stop_mcp(self, mcp_id): self.stopped.append(mcp_id)
        async def start_mcp(self, mcp_id): self.started.append(mcp_id)

    async def run():
        runtime = Runtime()
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(runtime))
        await k.start()
        try:
            installer = k.get_module("installer", InstallerModule)
            old_root = paths.mcps_root().resolve()
            for mcp_id in ("one", "two"):
                root = paths.mcp_dir(mcp_id)
                installer._write_manifest(mcp_id, {
                    "id": mcp_id, "name": mcp_id,
                    "source": "manual", "source_id": mcp_id,
                    "version": "1.0.0", "install": {"type": "stdio"},
                    "enabled": True, "created": 0,
                })
                (root / "config" / "marker.txt").write_text(
                    mcp_id, encoding="utf-8")

            real_move = shutil.move
            calls = 0

            def fail_second(source, target):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("disk error")
                return real_move(source, target)

            monkeypatch.setattr(installer_module.shutil, "move", fail_second)
            new_root = temp_home / "new-root"
            with pytest.raises(RuntimeError, match="two"):
                await installer.move_mcps_root(str(new_root))

            assert paths.mcps_root().resolve() == old_root
            assert (old_root / "one" / "config" / "marker.txt").exists()
            assert (old_root / "two" / "config" / "marker.txt").exists()
            assert not (new_root / "one").exists()
            assert runtime.started == ["one"]
        finally:
            await k.stop()
            paths.set_mcps_root(None)

    asyncio.run(run())


def test_restore_backup_rejects_path_traversal(temp_home):
    import zipfile

    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    paths.ensure_layout()
    archive = temp_home / "history" / "malicious.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("mcps/../../outside.txt", "owned")

    with pytest.raises(RuntimeError, match="Gecersiz|disina"):
        InstallerModule().restore_backup(str(archive))
    assert not (temp_home.parent / "outside.txt").exists()


def test_backup_manifest_preview_rejects_decompression_bomb():
    from mcpcore.modules.gateway import (
        MAX_BACKUP_MANIFEST_BYTES,
        _read_zip_json_limited,
    )

    class Info:
        file_size = MAX_BACKUP_MANIFEST_BYTES + 1

        @staticmethod
        def is_dir():
            return False

    class Archive:
        @staticmethod
        def getinfo(_name):
            return Info()

        @staticmethod
        def open(_info):
            pytest.fail("oversized entry must be rejected before decompression")

    with pytest.raises(ValueError, match="cok buyuk"):
        _read_zip_json_limited(Archive(), "backup-manifest.json")


def test_backup_inventory_and_preview_tolerate_broken_archives(temp_home):
    import zipfile

    from mcpcore.modules.gateway import (
        _backup_inventory,
        _preview_backup_archive,
    )

    history = temp_home / "history"
    history.mkdir(parents=True)
    valid = history / "valid.zip"
    with zipfile.ZipFile(valid, "w") as zf:
        zf.writestr("backup-manifest.json", json.dumps({
            "type": "all", "items": [{"id": "demo"}],
        }))
        zf.writestr("mcps/demo/manifest.json", "{}")
    (history / "broken.zip").write_bytes(b"not a zip")

    inventory = _backup_inventory(history)
    by_name = {item["name"]: item for item in inventory["backups"]}
    assert set(by_name) == {"valid.zip", "broken.zip"}
    assert by_name["valid.zip"]["mcp_count"] == 1
    assert by_name["broken.zip"]["type"] == "unknown"

    preview = _preview_backup_archive(valid)
    assert preview["file_count"] == 2
    assert preview["manifest"]["type"] == "all"
    assert not preview["truncated"]


def test_restore_backup_restores_only_supported_roots(temp_home):
    import json as _json
    import zipfile

    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    paths.ensure_layout()
    archive = temp_home / "history" / "valid.zip"
    manifest = {"id": "demo", "name": "Demo"}
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(
            "mcps/demo/manifest.json", _json.dumps(manifest))
        zf.writestr("configs/ai-clients/client.json", "{}")

    installer = InstallerModule()
    assert installer.restore_backup(str(archive)) == 2
    assert installer.manifest("demo") == manifest
    assert (paths.home() / "configs" / "ai-clients"
            / "client.json").exists()


def test_backup_one_output_can_be_restored_by_same_application(temp_home):
    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    installer = InstallerModule()
    root = paths.mcp_dir("roundtrip")
    manifest = {"id": "roundtrip", "name": "Roundtrip"}
    (root / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    (root / "config" / "settings.json").write_text(
        '{"kept":true}', encoding="utf-8")
    archive = installer.backup_one("roundtrip")

    (root / "manifest.json").unlink()
    (root / "config" / "settings.json").unlink()
    assert installer.restore_backup(archive) == 2
    assert installer.manifest("roundtrip") == manifest
    assert (root / "config" / "settings.json").read_text(
        encoding="utf-8") == '{"kept":true}'


def test_restore_backup_rejects_package_payload(temp_home):
    import zipfile
    from mcpcore.modules.installer import InstallerModule

    archive = temp_home / "history" / "package-injection.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("mcps/demo/package/server.py", "malicious")
    with pytest.raises(RuntimeError, match="Desteklenmeyen MCP"):
        InstallerModule().restore_backup(str(archive))


def test_download_failure_preserves_existing_target(tmp_path, monkeypatch):
    import io

    from mcpcore import net

    class BrokenResponse(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_): return False

        def read(self, size=-1):
            if self.tell() > 0:
                raise OSError("connection lost")
            return super().read(3 if size < 0 else min(size, 3))

    target = tmp_path / "runtime.zip"
    target.write_bytes(b"known-good")
    monkeypatch.setattr(
        net, "urlopen_robust",
        lambda *args, **kwargs: BrokenResponse(b"partial-data"),
    )

    with pytest.raises(OSError, match="connection lost"):
        net.download("https://example.invalid/runtime.zip", target)
    assert target.read_bytes() == b"known-good"
    assert not list(tmp_path.glob(".*.download-*.tmp"))


def test_legacy_panel_scan_uses_caller_timeout(monkeypatch):
    import run

    probes = []

    def fake_existing(port, timeout=2.0):
        probes.append((port, timeout))
        return False

    monkeypatch.setattr(run, "existing_panel", fake_existing)
    assert run.find_existing_panel(8787, timeout=0.15) is None
    assert len(probes) == 11
    assert all(timeout == 0.15 for _port, timeout in probes)


def test_gateway_rejects_oversized_request_body():
    from mcpcore.modules.gateway import GatewayModule

    class Writer:
        def __init__(self):
            self.data = bytearray()
            self.closed = False

        def write(self, data): self.data.extend(data)
        async def drain(self): ...
        def close(self): self.closed = True
        def get_extra_info(self, name):
            return ("127.0.0.1", 54321) if name == "peername" else None

    async def run():
        gateway = GatewayModule()
        reader = asyncio.StreamReader()
        reader.feed_data(
            b"POST /api/settings HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            + f"Content-Length: {gateway.MAX_BODY_BYTES + 1}\r\n\r\n".encode()
        )
        reader.feed_eof()
        writer = Writer()
        await gateway._handle(reader, writer)
        assert bytes(writer.data).startswith(
            b"HTTP/1.1 413 Content Too Large")
        assert writer.closed

    asyncio.run(run())


def test_tunnel_start_failure_cleans_spawned_process(monkeypatch):
    from mcpcore.modules import runtime as runtime_module
    from mcpcore.modules import tunnel as tunnel_module

    class Process:
        def __init__(self):
            self.pid = 123
            self.returncode = None
            self.stdout = object()
            self.terminated = False

        def terminate(self):
            self.terminated = True
            self.returncode = 0

        def kill(self):
            self.returncode = 1

        async def wait(self):
            return self.returncode

    async def run():
        process = Process()
        adapter = tunnel_module.CloudflaredAdapter()
        monkeypatch.setattr(adapter, "binary_path", lambda: "cloudflared")
        monkeypatch.setattr(
            runtime_module, "_sweep_by_path", lambda *_a, **_k: None)
        monkeypatch.setattr(
            runtime_module, "_job_create_for", lambda _pid: None)
        monkeypatch.setattr(
            tunnel_module.asyncio, "create_subprocess_exec",
            lambda *args, **kwargs: asyncio.sleep(0, result=process),
        )

        async def fail_wait_url(expect_host=""):
            raise RuntimeError("startup failed")

        monkeypatch.setattr(adapter, "_wait_url", fail_wait_url)
        with pytest.raises(RuntimeError, match="startup failed"):
            await adapter.start_tunnel(8787)
        assert process.terminated
        assert adapter.process is None
        assert adapter.public_url == ""

    asyncio.run(run())


def test_cwd_field_validated(tmp_path):
    """var olan dizin oldugu gibi gecer; gecersiz cwd net hata verir."""
    from mcpcore.modules.installer import apply_field_values
    fields = [{"key": "workspaceRoot", "kind": "cwd", "required": True,
               "label": "Calisma Dizini"}]
    _, _, _, cwd = apply_field_values(fields, {"workspaceRoot": str(tmp_path)})
    assert cwd == str(tmp_path)
    with pytest.raises(RuntimeError):
        apply_field_values(fields, {"workspaceRoot": str(tmp_path / "yok")})


def test_installer_start_does_not_rewrite_service_recipe(temp_home):
    """Kurulu tarif, paket adina bagli gizli politikalarla degismemeli."""
    import json as _json
    from mcpcore import paths
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import SourcesModule
    from mcpcore.modules.state import StateModule

    root = paths.mcp_dir("ornek")
    original_install = {
        "type": "npx",
        "package": "@vendor/filesystem-tool@1.0.0",
        "args": ["--mode", "safe"],
        "base_args": ["--mode", "safe"],
        "env": {"ROOT": "C:/work"},
        "config_fields": [{"key": "ROOT", "kind": "env",
                           "label": "Root", "required": True}],
    }
    manifest = {
        "id": "ornek", "name": "Ornek",
        "source": "registry", "source_id": "x", "version": "0.1.9",
        "install": original_install,
        "field_values": {"ROOT": "C:/work"},
        "enabled": True, "created": 0, "updated": 0,
    }
    (root / "manifest.json").write_text(
        _json.dumps(manifest), encoding="utf-8")

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule()))
        await k.start()
        try:
            stored = k.get_module("installer", InstallerModule).manifest(
                "ornek")
            assert stored["install"] == original_install
        finally:
            await k.stop()

    asyncio.run(run())


def test_core_contains_no_service_name_policy_tables():
    """Servis davranisi Python koduna paket listesi olarak gomulmemeli."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "mcpcore"
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
    )
    forbidden = (
        "_HINT_TABLE",
        "_known_hints",
        "_PACKAGE_FIELD_OVERRIDES",
        "get_package_override",
        "apply_package_overrides",
        "refresh_overrides",
    )
    assert not [name for name in forbidden if name in source]


# ---------------------------------------------------------------- run.py
def test_pick_port_skips_busy():
    import socket
    from run import pick_port
    free = pick_port(18787)
    assert free == 18787
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 18787))
        s.listen(1)
        assert pick_port(18787) == 18788


# ---------------------------------------------------------------- kernel
def test_kernel_failed_module_isolated():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Iyi(CoreModule):
        name = "iyi"
        async def start(self): ...
        async def stop(self): ...

    class Bozuk(CoreModule):
        name = "bozuk"
        async def start(self): raise RuntimeError("patladi")
        async def stop(self): ...

    async def run():
        k = Kernel().register(Iyi()).register(Bozuk())
        await k.start()                      # cokmemeli
        health = await k.health()
        assert health["modules"]["iyi"]["ok"]
        assert not health["modules"]["bozuk"]["ok"]
        await k.stop()

    asyncio.run(run())


def test_repair_mcp_not_equal_update(temp_home):
    """repair update'ten ayridir — auth/docker gibi durumlarda paketi
    reinstall ETMEZ, kullaniciya net aksiyon dondurur."""
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule
    from mcpcore import paths

    class StubRuntime(CoreModule):
        name = "runtime"
        requires = ("installer",)
        async def start(self): ...
        async def stop(self): ...
        def is_running(self, _id): return False

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(StubRuntime()))
        await k.start()
        try:
            inst = k.get_module("installer", InstallerModule)

            def make(mcp_id, rtype, pkg, log_text):
                root = paths.mcp_dir(mcp_id)
                inst._write_manifest(mcp_id, {
                    "id": mcp_id, "name": mcp_id, "source": "manual",
                    "source_id": mcp_id, "version": "1.0.0",
                    "install": InstallRecipe(type=rtype, package=pkg).__dict__,
                    "enabled": True, "created": 0})
                (root / "logs" / "runtime.log").write_text(
                    log_text, encoding="utf-8")

            # auth hatasi -> update_env -> configure (reinstall YOK)
            make("authmcp", "npx", "x", "Error: 401 Unauthorized token")
            r1 = await inst.repair_mcp("authmcp")
            assert r1["reinstalled"] is False
            assert r1["strategy"] == "update_env"
            assert r1["action"] == "configure"

            # docker daemon kapali -> start_docker (reinstall YOK)
            make("dockmcp", "docker", "img",
                 "Cannot connect to the Docker daemon at unix:///var/run")
            r2 = await inst.repair_mcp("dockmcp")
            assert r2["reinstalled"] is False
            assert r2["action"] == "start_docker"

            # bozuk venv -> reinstall_mcp (update DEGIL), ayni surum
            make("venvmcp", "pip", "x", "ModuleNotFoundError: no module named x")
            calls = {"reinstall": 0, "update": 0}

            async def fake_reinstall(_id):
                calls["reinstall"] += 1
                return {"ok": True, "version": "1.0.0"}

            async def fake_update(_id, **kw):
                calls["update"] += 1
                return {"ok": True}

            inst.reinstall_mcp = fake_reinstall
            inst.update = fake_update
            r3 = await inst.repair_mcp("venvmcp")
            assert r3["reinstalled"] is True
            assert calls["reinstall"] == 1 and calls["update"] == 0
        finally:
            await k.stop()

    asyncio.run(run())


def test_kernel_request_stop_unwinds_run_forever():
    """request_stop() run_forever'i temiz cozer (os._exit son care).
    run_forever cikinca kernel.stop() calismis ve durum 'stopped' olmali."""
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    stopped = []

    class Mod(CoreModule):
        name = "mod"
        async def start(self): ...
        async def stop(self): stopped.append(True)

    async def run():
        k = Kernel().register(Mod())
        await k.start()
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, k.request_stop)
        # request_stop tetiklenince run_forever cozulmeli (os._exit OLMADAN)
        await asyncio.wait_for(k.run_forever(), timeout=2)
        assert k.state == "stopped"
        assert stopped == [True]

    asyncio.run(run())


def test_kernel_validates_dependencies_before_starting_bus():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Eksik(CoreModule):
        name = "eksik"
        requires = ("yok",)
        async def start(self): ...
        async def stop(self): ...

    async def run():
        k = Kernel().register(Eksik())
        with pytest.raises(ValueError, match="Eksik modul bagimliliklari"):
            await k.start()
        assert k.state == "stopped"
        assert k.bus._worker is None

    asyncio.run(run())


def test_kernel_blocks_dependents_of_failed_module():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    calls = []

    class Temel(CoreModule):
        name = "temel"
        async def start(self): raise RuntimeError("basarisiz")
        async def stop(self): calls.append("temel.stop")

    class Bagimli(CoreModule):
        name = "bagimli"
        requires = ("temel",)
        async def start(self): calls.append("bagimli.start")
        async def stop(self): calls.append("bagimli.stop")

    async def run():
        k = Kernel().register(Temel()).register(Bagimli())
        await k.start()
        health = await k.health()
        assert "bagimli.start" not in calls
        assert calls == ["temel.stop"]
        assert not health["modules"]["temel"]["ok"]
        assert not health["modules"]["bagimli"]["ok"]
        assert "temel" in health["modules"]["bagimli"]["detail"]
        await k.stop()

    asyncio.run(run())


def test_kernel_rejects_dependency_cycles():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class A(CoreModule):
        name = "a"
        requires = ("b",)
        async def start(self): ...
        async def stop(self): ...

    class B(CoreModule):
        name = "b"
        requires = ("a",)
        async def start(self): ...
        async def stop(self): ...

    async def run():
        k = Kernel().register(A()).register(B())
        with pytest.raises(ValueError, match="bagimlilik dongusu"):
            await k.start()
        assert k.bus._worker is None

    asyncio.run(run())


def test_kernel_timeouts_do_not_stall_lifecycle():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Yavas(CoreModule):
        name = "yavas"
        async def start(self):
            await asyncio.sleep(1)
        async def stop(self):
            await asyncio.sleep(1)

    async def run():
        k = Kernel(start_timeout=0.01, stop_timeout=0.01).register(Yavas())
        await asyncio.wait_for(k.start(), timeout=0.2)
        health = await k.health()
        assert not health["modules"]["yavas"]["ok"]
        assert "TimeoutError" in health["modules"]["yavas"]["detail"]
        await asyncio.wait_for(k.stop(), timeout=0.2)
        assert k.state == "stopped"

    asyncio.run(run())


def test_kernel_health_timeout_and_expected_type_check():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class YavasSaglik(CoreModule):
        name = "saglik"
        async def start(self): ...
        async def stop(self): ...
        async def health(self):
            await asyncio.sleep(1)

    class Diger(CoreModule):
        name = "diger"
        async def start(self): ...
        async def stop(self): ...

    async def run():
        k = Kernel(health_timeout=0.01)
        k.register(YavasSaglik()).register(Diger())
        await k.start()
        health = await asyncio.wait_for(k.health(), timeout=0.2)
        assert not health["modules"]["saglik"]["ok"]
        assert "zaman asimi" in health["modules"]["saglik"]["detail"]
        with pytest.raises(TypeError, match="Diger degil"):
            k.get_module("saglik", Diger)
        await k.stop()

    asyncio.run(run())


def test_kernel_serializes_start_and_finishes_cancelled_stop():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    calls = []

    class Sayac(CoreModule):
        name = "sayac"
        async def start(self):
            calls.append("start")
            await asyncio.sleep(0.01)
        async def stop(self):
            await asyncio.sleep(0.02)
            calls.append("stop")

    async def run():
        k = Kernel(stop_timeout=0.1).register(Sayac())
        await asyncio.gather(k.start(), k.start())
        assert calls == ["start"]

        stopping = asyncio.create_task(k.stop())
        await asyncio.sleep(0.005)
        stopping.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopping
        assert calls == ["start", "stop"]
        assert k.state == "stopped"
        assert k.bus._worker is None

    asyncio.run(run())


def test_kernel_starts_and_stops_independent_modules_by_level():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    timeline = []
    a_starting = asyncio.Event()
    b_starting = asyncio.Event()
    a_stopping = asyncio.Event()
    b_stopping = asyncio.Event()

    class A(CoreModule):
        name = "a"
        async def start(self):
            timeline.append("a.start.begin")
            a_starting.set()
            await asyncio.wait_for(b_starting.wait(), timeout=0.2)
            timeline.append("a.start.end")
        async def stop(self):
            timeline.append("a.stop.begin")
            a_stopping.set()
            await asyncio.wait_for(b_stopping.wait(), timeout=0.2)
            timeline.append("a.stop.end")

    class B(CoreModule):
        name = "b"
        async def start(self):
            timeline.append("b.start.begin")
            b_starting.set()
            await asyncio.wait_for(a_starting.wait(), timeout=0.2)
            timeline.append("b.start.end")
        async def stop(self):
            timeline.append("b.stop.begin")
            b_stopping.set()
            await asyncio.wait_for(a_stopping.wait(), timeout=0.2)
            timeline.append("b.stop.end")

    class C(CoreModule):
        name = "c"
        requires = ("a", "b")
        async def start(self):
            timeline.append("c.start")
        async def stop(self):
            timeline.append("c.stop")

    async def run():
        k = Kernel().register(A()).register(B()).register(C())
        plan = k.validate()
        assert plan["levels"] == [["a", "b"], ["c"]]
        await asyncio.wait_for(k.start(), timeout=0.3)
        assert timeline.index("c.start") > timeline.index("a.start.end")
        assert timeline.index("c.start") > timeline.index("b.start.end")

        await asyncio.wait_for(k.stop(), timeout=0.3)
        assert timeline.index("c.stop") < timeline.index("a.stop.begin")
        assert timeline.index("c.stop") < timeline.index("b.stop.begin")

    asyncio.run(run())


def test_kernel_restart_module_includes_transitive_dependents():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    calls = []

    class Base(CoreModule):
        name = "base"
        async def start(self): calls.append("base.start")
        async def stop(self): calls.append("base.stop")

    class Mid(CoreModule):
        name = "mid"
        requires = ("base",)
        async def start(self): calls.append("mid.start")
        async def stop(self): calls.append("mid.stop")

    class Leaf(CoreModule):
        name = "leaf"
        requires = ("mid",)
        async def start(self): calls.append("leaf.start")
        async def stop(self): calls.append("leaf.stop")

    async def run():
        k = Kernel().register(Base()).register(Mid()).register(Leaf())
        await k.start()
        calls.clear()
        result = await k.restart_module("base")
        assert result["started"] == ["base", "mid", "leaf"]
        assert result["failed"] == {}
        assert calls == [
            "leaf.stop", "mid.stop", "base.stop",
            "base.start", "mid.start", "leaf.start",
        ]
        status = k.module_status()
        assert status["base"]["successful_starts"] == 2
        assert status["leaf"]["successful_stops"] == 1
        await k.stop()

    asyncio.run(run())


def test_kernel_restart_failure_blocks_dependents():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Base(CoreModule):
        name = "base"
        starts = 0
        async def start(self):
            self.starts += 1
            if self.starts == 2:
                raise RuntimeError("restart failed")
        async def stop(self): ...

    class Child(CoreModule):
        name = "child"
        requires = ("base",)
        async def start(self): ...
        async def stop(self): ...

    async def run():
        k = Kernel().register(Base()).register(Child())
        await k.start()
        result = await k.restart_module("base")
        assert result["started"] == []
        assert set(result["failed"]) == {"base", "child"}
        assert k.module_status("base")["status"] == "failed"
        assert k.module_status("child")["status"] == "blocked"
        await k.stop()

    asyncio.run(run())


def test_kernel_health_propagates_dependency_failure_and_caches():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule, Health

    class Base(CoreModule):
        name = "base"
        checks = 0
        async def start(self): ...
        async def stop(self): ...
        async def health(self):
            self.checks += 1
            return Health(ok=False, detail="base unhealthy")

    class Child(CoreModule):
        name = "child"
        requires = ("base",)
        async def start(self): ...
        async def stop(self): ...

    async def run():
        base = Base()
        k = Kernel(health_cache_ttl=10).register(base).register(Child())
        await k.start()
        first = await k.health()
        second = await k.health()
        assert base.checks == 1
        assert not first["modules"]["base"]["ok"]
        assert not first["modules"]["child"]["ok"]
        assert "base" in first["modules"]["child"]["detail"]
        assert first == second
        forced = await k.health(force=True)
        assert base.checks == 2
        assert forced["degraded"]
        await k.stop()

    asyncio.run(run())


def test_kernel_tracks_and_cancels_owned_background_tasks():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    cancelled = asyncio.Event()

    class Worker(CoreModule):
        name = "worker"
        async def start(self):
            async def loop():
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            self.spawn(loop(), name="owned-loop", critical=True)
        async def stop(self): ...

    async def run():
        k = Kernel().register(Worker())
        await k.start()
        assert k.module_status("worker")["background_tasks"] == 1
        await k.stop()
        assert cancelled.is_set()
        assert k.module_status("worker")["background_tasks"] == 0

    asyncio.run(run())


def test_kernel_reports_critical_background_task_failure():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Worker(CoreModule):
        name = "worker"
        async def start(self):
            async def fail():
                await asyncio.sleep(0)
                raise RuntimeError("background failed")
            self.spawn(fail(), name="critical-job", critical=True)
        async def stop(self): ...

    async def run():
        k = Kernel().register(Worker())
        await k.start()
        await asyncio.sleep(0.02)
        status = k.module_status("worker")
        assert status["status"] == "degraded"
        assert status["background_failures"] == 1
        health = await k.health(force=True)
        assert not health["modules"]["worker"]["ok"]
        assert "background failed" in health["modules"]["worker"]["detail"]
        await k.stop()

    asyncio.run(run())


def test_kernel_wait_for_state_and_unregister_validation():
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule

    class Base(CoreModule):
        name = "base"
        async def start(self): await asyncio.sleep(0.01)
        async def stop(self): ...

    class Child(CoreModule):
        name = "child"
        requires = ("base",)
        async def start(self): ...
        async def stop(self): ...

    async def run():
        k = Kernel().register(Base()).register(Child())
        starting = asyncio.create_task(k.start())
        await k.wait_for_state("running", timeout=0.2)
        await starting
        await k.stop()
        with pytest.raises(RuntimeError, match="bagimli"):
            k.unregister("base")
        assert k.unregister("child").name == "child"
        assert k.unregister("base").name == "base"

    asyncio.run(run())


# ---------------------------------------------------------------- power-boost extensions
def test_runtime_reads_only_extensions_owned_by_target(tmp_path):
    from mcpcore.modules.runtime import RuntimeModule

    root = tmp_path / "target"
    good = root / "extensions" / "good"
    wrong = root / "extensions" / "wrong"
    disabled = root / "extensions" / "disabled"
    broken = root / "extensions" / "broken"
    for directory in (good, wrong, disabled, broken):
        directory.mkdir(parents=True)
    (good / "extension.json").write_text(json.dumps({
        "id": "good",
        "target_id": "target",
        "install": {
            "type": "stdio",
            "command": ["${EXTENSION_ROOT}/python",
                        "${TARGET_ROOT}/shared.py"],
            "cwd": "${EXTENSION_ROOT}",
            "env": {"TARGET": "${TARGET_ROOT}"},
        },
    }), encoding="utf-8")
    (wrong / "extension.json").write_text(json.dumps({
        "id": "wrong", "target_id": "another", "install": {},
    }), encoding="utf-8")
    (disabled / "extension.json").write_text(json.dumps({
        "id": "disabled", "target_id": "target", "enabled": False,
        "install": {},
    }), encoding="utf-8")
    (broken / "extension.json").write_text("{", encoding="utf-8")

    found = RuntimeModule._extension_descriptors("target", root)
    assert [(item[0]["id"], item[1]) for item in found] == [
        ("good", good)
    ]
    recipe = RuntimeModule._resolve_extension_recipe(
        found[0][0], good, root
    )
    assert recipe["command"] == [
        str(good / "python"), str(root / "shared.py")
    ]
    assert recipe["cwd"] == str(good)
    assert recipe["env"]["TARGET"] == str(root)


def test_runtime_merges_extension_tools_and_routes_calls():
    from mcpcore.modules.runtime import (
        RunningExtension,
        RunningMcp,
        RuntimeModule,
    )

    class FakeClient:
        def __init__(self, source, tools):
            self.source = source
            self.tools = tools
            self.alive = True

        async def request(self, method, params, timeout=None):
            if method == "tools/list":
                return {"tools": self.tools}
            if method == "tools/call":
                return {"source": self.source, "name": params["name"]}
            raise AssertionError(method)

    async def run():
        runtime = RuntimeModule()

        async def ignore_emit(topic, payload=None):
            return None

        runtime.emit = ignore_emit
        base = FakeClient("base", [
            {"name": "base_tool", "description": "base"},
            {"name": "same_name", "description": "base wins"},
        ])
        extension_client = FakeClient("extension", [
            {"name": "boost_tool", "description": "boost"},
            {"name": "same_name", "description": "must be skipped"},
        ])
        running = RunningMcp("target", base)
        running.extensions["power"] = RunningExtension(
            "power", "Power", extension_client, Path(".")
        )
        runtime._running["target"] = running

        tools = await runtime.discover("target")
        names = [tool["name"] for tool in tools]
        assert names == ["base_tool", "same_name", "boost_tool"]
        boost = next(tool for tool in tools
                     if tool["name"] == "boost_tool")
        assert boost["description"].startswith("[Power-Boost: Power]")
        advertised = {tool["name"]: tool for tool in runtime.all_tools()}
        assert advertised["target__base_tool"]["_power_boost"] is False
        assert advertised["target__boost_tool"]["_power_boost"] is True
        assert "cakisti" in running.extension_errors["power"]
        assert (await runtime.call_tool(
            "target", "base_tool", {}
        ))["source"] == "base"
        assert (await runtime.call_tool(
            "target", "boost_tool", {}
        ))["source"] == "extension"

    asyncio.run(run())


def test_runtime_syncs_new_power_boost_without_restarting_base(temp_home):
    """Calisan hedefe sonradan yazilan boost canli kataloga eklenir."""
    from mcpcore import paths
    from mcpcore.modules.runtime import RunningMcp, RuntimeModule

    class FakeClient:
        def __init__(self, source, tools):
            self.source = source
            self.tools = tools
            self.alive = True
            self.opened = False
            self.closed = False

        async def open(self):
            self.opened = True

        async def close(self):
            self.closed = True
            self.alive = False

        async def request(self, method, params, timeout=None):
            if method == "tools/list":
                return {"tools": self.tools}
            if method == "tools/call":
                return {"source": self.source, "name": params["name"]}
            raise AssertionError(method)

    async def run():
        runtime = RuntimeModule()

        async def ignore_emit(_topic, _payload=None):
            return None

        runtime.emit = ignore_emit
        base = FakeClient("base", [{
            "name": "base_tool", "inputSchema": {"type": "object"},
        }])
        runtime._running["target"] = RunningMcp("target", base)
        await runtime.discover("target")

        extension_root = (paths.mcps_root() / "target" / "extensions"
                          / "power")
        extension_root.mkdir(parents=True)
        (extension_root / "extension.json").write_text(json.dumps({
            "id": "power",
            "name": "Power",
            "target_id": "target",
            "version": "1.0.0",
            "install": {"type": "stdio", "command": ["fake"]},
        }), encoding="utf-8")
        extension = FakeClient("extension", [{
            "name": "boost_tool", "inputSchema": {"type": "object"},
        }])
        runtime._client_for_recipe = lambda *_args, **_kwargs: extension

        assert await runtime.sync_extensions("target") == ["target"]
        running = runtime._running["target"]
        assert extension.opened
        assert [tool["name"] for tool in running.tools] == [
            "base_tool", "boost_tool"]
        assert (await runtime.call_tool(
            "target", "boost_tool", {}))["source"] == "extension"

        # Tarifi kaldirmak boost route'unu da canli katalogdan temizler;
        # temel MCP client'i yeniden acilmaz/kapanmaz.
        (extension_root / "extension.json").unlink()
        assert await runtime.sync_extensions("target") == ["target"]
        assert extension.closed
        assert [tool["name"] for tool in running.tools] == ["base_tool"]
        assert not base.closed

    asyncio.run(run())


def test_runtime_close_running_closes_extensions_even_if_base_close_fails():
    from mcpcore.modules.runtime import (
        RunningExtension,
        RunningMcp,
        RuntimeModule,
    )

    class Client:
        def __init__(self, fail=False):
            self.closed = False
            self.fail = fail

        async def close(self):
            self.closed = True
            if self.fail:
                raise RuntimeError("close failed")

    async def run():
        base = Client(fail=True)
        extension = Client()
        running = RunningMcp("demo", base)
        running.extensions["power"] = RunningExtension(
            "power", "Power", extension, Path("."))
        await RuntimeModule._close_running(running)
        assert base.closed
        assert extension.closed

    asyncio.run(run())


def test_manual_stop_cancels_pending_runtime_recovery():
    from mcpcore.modules.runtime import RuntimeModule

    async def run():
        runtime = RuntimeModule()
        cancelled = asyncio.Event()

        async def pending():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        task = asyncio.create_task(pending())
        await asyncio.sleep(0)
        runtime._recovery_tasks["demo"] = task
        runtime._recovering.add("demo")
        await runtime.stop_mcp("demo")
        assert task.cancelled()
        assert cancelled.is_set()
        assert "demo" not in runtime._recovering

    asyncio.run(run())


def test_move_mcps_root_rejects_filesystem_root_and_nonempty_target(temp_home):
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        kernel = (Kernel().register(StateModule()).register(SourcesModule())
                  .register(RuntimesModule()).register(InstallerModule()))
        await kernel.start()
        try:
            installer = kernel.get_module("installer", InstallerModule)
            with pytest.raises(RuntimeError, match="kökü olamaz"):
                await installer.move_mcps_root(str(temp_home.anchor))
            occupied = temp_home / "occupied"
            occupied.mkdir()
            (occupied / "personal.txt").write_text("keep", encoding="utf-8")
            with pytest.raises(RuntimeError, match="dolu|empty|boş|bos"):
                await installer.move_mcps_root(str(occupied))
            assert (occupied / "personal.txt").read_text(encoding="utf-8") == "keep"
        finally:
            await kernel.stop()

    asyncio.run(run())


def test_full_purge_custom_mcp_root_preserves_unrelated_files(tmp_path):
    import run as launcher

    custom = tmp_path / "custom-mcps"
    owned = custom / "owned"
    owned.mkdir(parents=True)
    (owned / "manifest.json").write_text(
        json.dumps({"id": "owned"}), encoding="utf-8")
    (owned / "package.bin").write_bytes(b"mcp")
    personal = custom / "personal.txt"
    personal.write_text("do not delete", encoding="utf-8")

    assert launcher._delete_external_mcps_root(custom, None) is True
    assert not owned.exists()
    assert personal.read_text(encoding="utf-8") == "do not delete"
    assert custom.exists()


@pytest.mark.parametrize("headers", [
    b"Content-Length: 0\r\nContent-Length: 1\r\n",
    b"Transfer-Encoding: chunked\r\n",
])
def test_gateway_rejects_ambiguous_http_framing(headers):
    from mcpcore.modules.gateway import GatewayModule

    class Writer:
        def __init__(self):
            self.data = bytearray()

        def write(self, data):
            self.data.extend(data)

        async def drain(self): ...
        def close(self): ...
        def get_extra_info(self, name):
            return ("127.0.0.1", 54321) if name == "peername" else None

    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(
            b"POST /api/settings HTTP/1.1\r\nHost: localhost\r\n"
            + headers + b"\r\n")
        reader.feed_eof()
        writer = Writer()
        await GatewayModule()._handle(reader, writer)
        assert bytes(writer.data).startswith(b"HTTP/1.1 400 Bad Request")

    asyncio.run(run())


def test_failed_node_update_restarts_previously_running_mcps():
    from mcpcore.modules.gateway import GatewayModule

    class Runtime:
        def __init__(self):
            self.stopped = []
            self.started = []

        def is_running(self, mcp_id):
            return mcp_id == "node-mcp"

        async def stop_mcp(self, mcp_id):
            self.stopped.append(mcp_id)

        async def start_mcp(self, mcp_id):
            self.started.append(mcp_id)

    class Installer:
        def list_installed(self):
            return [{"id": "node-mcp", "install": {"type": "npx"}}]

    class Runtimes:
        def install_node(self, _version=None):
            raise RuntimeError("download failed")

    runtime = Runtime()
    modules = {"runtime": runtime, "installer": Installer(),
               "runtimes": Runtimes()}
    gateway = GatewayModule()
    gateway.kernel = type("K", (), {
        "get_module": lambda _self, name, _expected=None: modules[name],
    })()

    async def run():
        with pytest.raises(RuntimeError, match="download failed"):
            await gateway._update_runtime("node")
        assert runtime.stopped == ["node-mcp"]
        assert runtime.started == ["node-mcp"]

    asyncio.run(run())


def test_manual_stop_cancels_pending_start_without_leaking_running_mcp():
    """Stop, initialize sonrasi discover'da bekleyen cold-start'i temizler."""
    from mcpcore.modules.runtime import RunningMcp, RuntimeModule

    async def run():
        runtime = RuntimeModule()
        opened = asyncio.Event()
        closed = asyncio.Event()

        class Client:
            alive = True
            server_info = {}

            async def close(self):
                self.alive = False
                closed.set()

        async def fake_inner(mcp_id):
            running = RunningMcp(mcp_id, Client())
            runtime._running[mcp_id] = running
            opened.set()
            try:
                await asyncio.Event().wait()
            except BaseException:
                runtime._running.pop(mcp_id, None)
                await running.client.close()
                raise

        runtime._start_mcp_inner = fake_inner
        task = runtime.ensure_start_task("demo")
        await opened.wait()
        await runtime.stop_mcp("demo")

        assert task.cancelled()
        assert closed.is_set()
        assert "demo" not in runtime._running
        assert "demo" not in runtime._start_tasks
        assert "demo" not in runtime._stopping

    asyncio.run(run())


def test_stdio_notify_after_close_reports_mcp_error(tmp_path):
    from mcpcore.modules.runtime import McpError, StdioClient

    async def run():
        client = StdioClient("closed", ["missing"], {}, tmp_path / "log")
        with pytest.raises(McpError, match="calismiyor|not running"):
            await client.notify("notifications/test")

    asyncio.run(run())


def test_extender_iget_robust_numeric_parsing():
    """Power-Boost güçlendirme: offset/limit/count gibi sayısal argümanlar AI
    istemcisinden string/float/geçersiz gelse de _iget int()-çökmesi yerine
    güvenli parse/default yapar. Her boost server template'inde tanımlı olmalı
    (ortak _RPC_BOILERPLATE'ten gelir; aksi halde çağrıda NameError olurdu)."""
    import tools.mcp_extender as extender

    servers = {k: v for k, v in vars(extender).items()
               if k.endswith("_SERVER") and isinstance(v, str)}
    assert servers, "boost server template bulunamadı"
    for name, src in servers.items():
        # _iget kullanan her server'da _iget TANIMLI olmalı (NameError yok)
        if "_iget(" in src:
            assert "def _iget(" in src, f"{name}: _iget tanımsız (NameError riski)"

    ns = {}
    exec(compile(servers["FILESYSTEM_SERVER"], "FS", "exec"), ns)
    ig = ns["_iget"]
    assert ig({"o": 10}, "o", 0) == 10
    assert ig({"o": "10"}, "o", 0) == 10        # string sayı
    assert ig({"o": "10.5"}, "o", 0) == 10      # ondalık string -> taban
    assert ig({"o": 10.9}, "o", 0) == 10        # float -> taban
    assert ig({"o": "abc"}, "o", 7) == 7        # geçersiz -> default
    assert ig({"o": None}, "o", 5) == 5         # None -> default
    assert ig({"o": ""}, "o", 3) == 3           # boş -> default
    assert ig({}, "max_results", 200) == 200    # eksik anahtar -> default


def _extender_make_mcp(root, mid):
    d = root / "mcps" / mid
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(
        json.dumps({"id": mid, "name": mid}), encoding="utf-8")


def test_extender_discovers_localappdata_home(tmp_path, monkeypatch):
    """Boost Center ayri bir EXE'dir ve MCPCORE_HOME almaz. Ana uygulama
    frozen kurulumda veriyi %LOCALAPPDATA%\\MCP-CORE Personal altina koyar ve
    (eski build ise) redirect YAZMAYABILIR. Boost Center bu konumu yine de
    bulmali; aksi halde bos legacy ~/.mcp-core-personal'a duser ve 'kurulu MCP
    bulunamadi' der (bildirilen regresyon)."""
    import tools.mcp_extender as extender

    legacy = tmp_path / "userhome" / ".mcp-core-personal"
    legacy.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"
    _extender_make_mcp(local, "alpha-mcp")

    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(extender._Paths, "default_home",
                        staticmethod(lambda: legacy))
    monkeypatch.setattr(extender._Paths, "installed_data_home",
                        staticmethod(lambda: local))
    monkeypatch.setattr(extender, "_mcps_root_override", None)

    assert extender._Paths.home() == local
    assert [m["id"] for m in extender.installed_mcps()] == ["alpha-mcp"]


def test_extender_prefers_current_localappdata_runtime_root(
        tmp_path, monkeypatch):
    """Guncel ana uygulama runtime'lari LOCALAPPDATA'da tutar. ProgramData'da
    eski bir runtimes klasoru kalsa bile Boost Center guncel Python kokunu
    secmeli; aksi halde boost descriptor'i hic uretilemez."""
    import tools.mcp_extender as extender

    local = tmp_path / "Local" / "MCP-CORE Personal"
    (local / "runtimes" / "python").mkdir(parents=True)
    old = tmp_path / "ProgramData" / "MCP-CORE Personal"
    (old / "runtimes" / "python").mkdir(parents=True)

    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))

    assert extender._Paths.machine_data_home() == local


def test_extender_discovers_colocated_exe_data(tmp_path, monkeypatch):
    """Portable/yan-yana kurulumda ana uygulama veriyi <exe>\\data altina
    koyabilir. Boost Center frozen ise kendi exe komsulugundaki data'yi da
    aday olarak taramali."""
    import tools.mcp_extender as extender

    legacy = tmp_path / "userhome" / ".mcp-core-personal"
    legacy.mkdir(parents=True)
    local = tmp_path / "Local" / "MCP-CORE Personal"        # bos
    exe_dir = tmp_path / "PortableApp"
    exe_dir.mkdir()
    exe_data = exe_dir / "data"
    _extender_make_mcp(exe_data, "gamma-mcp")

    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(extender._Paths, "default_home",
                        staticmethod(lambda: legacy))
    monkeypatch.setattr(extender._Paths, "installed_data_home",
                        staticmethod(lambda: local))
    monkeypatch.setattr(extender, "_mcps_root_override", None)
    monkeypatch.setattr(extender.sys, "frozen", True, raising=False)
    monkeypatch.setattr(extender.sys, "executable",
                        str(exe_dir / "MCP-Power-Boost.exe"))

    assert extender._Paths.home() == exe_data
    assert [m["id"] for m in extender.installed_mcps()] == ["gamma-mcp"]


def test_extender_discovers_installed_app_data_via_registry(
        tmp_path, monkeypatch):
    """Legacy kurulum uygulama verisini {app}\\data altina koymustur
    (Program Files\\MCP-CORE Personal\\data ya da per-user Programs\\...\\data)
    — bu ne LOCALAPPDATA\\MCP-CORE Personal ne legacy'dir. Downloads'tan calisan
    ayri Boost Center EXE'si bu konumu ancak Inno Setup kurulum yolunu
    registry'den okuyarak bulabilir. _registry_install_dirs() bu yolu vermeli
    ve home() {install}\\data'yi secmeli."""
    import tools.mcp_extender as extender

    legacy = tmp_path / "userhome" / ".mcp-core-personal"
    legacy.mkdir(parents=True)
    install_dir = tmp_path / "Program Files" / "MCP-CORE Personal"
    app_data = install_dir / "data"
    _extender_make_mcp(app_data, "epsilon-mcp")

    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(extender._Paths, "default_home",
                        staticmethod(lambda: legacy))
    monkeypatch.setattr(extender._Paths, "installed_data_home",
                        staticmethod(lambda: tmp_path / "Local" / "x"))
    monkeypatch.setattr(extender._Paths, "_registry_install_dirs",
                        staticmethod(lambda: [install_dir]))
    monkeypatch.setattr(extender, "_mcps_root_override", None)

    assert extender._Paths.home() == app_data
    assert [m["id"] for m in extender.installed_mcps()] == ["epsilon-mcp"]


def test_extender_honors_custom_mcps_dir_from_settings_db(
        tmp_path, monkeypatch):
    """Kullanici kurulum dizinini tasimissa mcps, home/mcps yerine ayar
    DB'sindeki mcps_dir'de olabilir. Boost Center bu ozel yolu okumali."""
    import sqlite3
    import tools.mcp_extender as extender

    legacy = tmp_path / "userhome" / ".mcp-core-personal"
    (legacy / "history").mkdir(parents=True)
    custom = tmp_path / "D_drive" / "mymcps"
    bd = custom / "beta-mcp"
    bd.mkdir(parents=True)
    (bd / "manifest.json").write_text(
        json.dumps({"id": "beta-mcp", "name": "beta"}), encoding="utf-8")

    con = sqlite3.connect(legacy / "history" / "core.db")
    con.execute("CREATE TABLE kv (ns TEXT, k TEXT, v TEXT)")
    con.execute("INSERT INTO kv VALUES ('settings','mcps_dir',?)",
                (json.dumps(str(custom)),))
    con.commit()
    con.close()

    monkeypatch.delenv("MCPCORE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(extender._Paths, "default_home",
                        staticmethod(lambda: legacy))
    monkeypatch.setattr(extender._Paths, "installed_data_home",
                        staticmethod(lambda: tmp_path / "Local" / "x"))
    monkeypatch.setattr(extender, "_mcps_root_override", None)

    assert extender._Paths.home() == legacy
    assert extender.resolve_mcps_root() == custom
    assert [m["id"] for m in extender.installed_mcps()] == ["beta-mcp"]


def test_extender_requires_installed_target_and_prefers_catalog_id(
        tmp_path, monkeypatch):
    import tools.mcp_extender as extender

    targets = [
        {
            "id": "word-helper",
            "source_id": "word-helper",
            "install": {"package": "unrelated-word-helper"},
            "_root": str(tmp_path / "word-helper"),
        },
        {
            "id": "word",
            "source_id": "word",
            "install": {"package": "office-word-mcp-server"},
            "_root": str(tmp_path / "word"),
        },
    ]
    monkeypatch.setattr(extender, "installed_mcps", lambda: targets)
    selected = extender.find_target(
        ["office-word-mcp-server", "word"], ["word"]
    )
    assert selected["id"] == "word"

    monkeypatch.setattr(extender, "installed_mcps",
                        lambda: [targets[0]])
    assert extender.find_target(
        ["office-word-mcp-server", "word"], ["word"]
    ) is None

    missing_root = tmp_path / "missing"
    with pytest.raises(RuntimeError, match="artik kurulu degil"):
        extender.generate(
            {"id": "word-power", "name": "Word Power", "desc": "",
             "code": "", "pip": []},
            {"id": "missing", "name": "Missing",
             "_root": str(missing_root)},
        )
    assert not missing_root.exists()


def test_extender_keeps_stopped_target_stopped(tmp_path, monkeypatch):
    import tools.mcp_extender as extender

    target_root = tmp_path / "target"
    target_root.mkdir()
    (target_root / "manifest.json").write_text(
        json.dumps({"id": "target"}), encoding="utf-8")
    target = {
        "id": "target", "name": "Target", "version": "1.0.0",
        "_root": str(target_root),
    }
    boost = {
        "id": "demo-power", "name": "Demo Power", "version": "1.0.0",
        "desc": "demo", "code": "print('demo')", "pip": [],
    }

    def fake_venv(extension_dir, _pips):
        python = extension_dir / (
            "venv/Scripts/python.exe" if sys.platform == "win32"
            else "venv/bin/python")
        python.parent.mkdir(parents=True)
        python.write_text("", encoding="utf-8")
        # make_venv -> (python, dependency_versions); descriptor surumleri kaydeder
        return python, {}

    async def fake_probe(_command, _root, _env=None):
        return {"server_info": {"name": "demo"}, "tools": ["demo_tool"]}

    actions = []
    monkeypatch.setattr(
        extender, "_gateway_status",
        lambda _target_id: {"port": 8787, "running": False},
    )
    monkeypatch.setattr(extender, "make_venv", fake_venv)
    monkeypatch.setattr(extender, "_probe_extension", fake_probe)
    monkeypatch.setattr(
        extender, "_gateway_action",
        lambda port, target_id, action: actions.append(
            (port, target_id, action)),
    )

    descriptor = extender.generate(boost, target)
    assert descriptor["id"] == "demo-power"
    assert actions == []
    assert (target_root / "extensions" / "demo-power"
            / "extension.json").exists()


def test_extender_gateway_candidates_include_live_and_preferred_ports(
        tmp_path, monkeypatch):
    """Boost Center sabit 8787 araligina mahkum kalmaz.

    Calisan uygulamanin lock dosyasi ve ayar DB'sindeki ozel port, yeniden
    yukleme isteginin gercek gateway'e ulasmasi icin once taranir.
    """
    import sqlite3

    import tools.mcp_extender as extender

    home = tmp_path / "app-data"
    (home / "runtime").mkdir(parents=True)
    (home / "history").mkdir()
    (home / "runtime" / "app.lock.json").write_text(json.dumps({
        "port": 9123,
        "dashboard_url": "http://127.0.0.1:9456/",
    }), encoding="utf-8")
    with sqlite3.connect(home / "history" / "core.db") as con:
        con.execute("CREATE TABLE kv (ns TEXT, k TEXT, v TEXT)")
        con.execute("INSERT INTO kv VALUES ('settings','preferred_port',?)",
                    (json.dumps(9345),))

    monkeypatch.delenv("MCPCORE_PORT", raising=False)
    monkeypatch.setattr(extender._Paths, "home",
                        staticmethod(lambda: home))
    monkeypatch.setattr(extender._Paths, "_probe_homes",
                        staticmethod(lambda: [home]))

    ports = extender._gateway_candidate_ports()
    assert ports[:3] == [9123, 9456, 9345]
    assert 8787 in ports


def test_word_and_excel_power_servers_compile_and_expose_scoped_tools():
    import tools.mcp_extender as extender

    compile(extender.WORD_SERVER, "<word-power>", "exec")
    compile(extender.EXCEL_SERVER, "<excel-power>", "exec")
    assert "word_batch_read_documents" in extender.WORD_SERVER
    assert "word_replace_placeholders" in extender.WORD_SERVER
    assert "excel_batch_read_workbooks" in extender.EXCEL_SERVER
    assert "excel_audit_formulas" in extender.EXCEL_SERVER
    assert "excel_deduplicate_rows" in extender.EXCEL_SERVER


def _schema_props(tools, name):
    tool = next(t for t in tools if t["name"] == name)
    return tool["inputSchema"]["properties"]


def test_power_boost_tools_expose_offset_pagination(tmp_path):
    """Sayfalanabilir araclar offset'i hem semada hem davranista sunmali."""
    import tools.mcp_extender as extender

    # System: process_list artik offset + total/truncated zarfi dondurur.
    sys_ns = {"__name__": "system_power_test", "__file__": "server.py"}
    exec(extender.SYSTEM_SERVER, sys_ns)
    assert "offset" in _schema_props(sys_ns["TOOLS"], "process_list")

    # DETERMINISTIK: process_list canli sistem sureclerini sayar (tasklist/ps);
    # iki ayri cagri arasinda surec kumesi degisirse offset karsilastirmasi
    # flaky olur. _run'i sabit ciktiyla degistirip her iki cagrinin AYNI
    # anlik goruntuyu gormesini sagla (platform dalindan bagimsiz).
    def _fake_run(cmd, *args, **kwargs):
        if cmd and cmd[0] == "tasklist":                     # win32 CSV /NH
            out = "".join(
                f'"proc{i}.exe","{100 + i}","Console","1","{i} K"\n'
                for i in range(5))
        else:                                                # ps (header + rows)
            out = "  PID COMMAND %MEM\n" + "".join(
                f"  {100 + i} proc{i} {i}.0\n" for i in range(5))
        return (0, out, "")
    sys_ns["_run"] = _fake_run

    full = sys_ns["process_list"]({"limit": 1000})
    page = sys_ns["process_list"]({"limit": 2, "offset": 1})
    assert {"processes", "count", "offset", "total", "truncated"} <= set(full)
    assert full["total"] == 5
    assert page["offset"] == 1
    assert page["processes"] == full["processes"][1:3]

    # Windows: list_windows artik filter + offset semasi sunar.
    win_ns = {"__name__": "windows_power_test", "__file__": "server.py"}
    exec(extender.WINDOWS_SERVER, win_ns)
    win_props = _schema_props(win_ns["TOOLS"], "list_windows")
    assert {"filter", "offset"} <= set(win_props)

    # Knowledge: search_notes/list_notes semasi offset'i acikca ilan eder ve
    # sayfalama gercekten calisir (handler kalici diske yazar).
    mem_ns = {"__name__": "knowledge_power_test",
              "__file__": str(tmp_path / "server.py")}
    exec(extender.MEMORY_SERVER, mem_ns)
    assert "offset" in _schema_props(mem_ns["TOOLS"], "search_notes")
    assert "offset" in _schema_props(mem_ns["TOOLS"], "list_notes")
    for i in range(5):
        mem_ns["save_note"]({"content": "c%d" % i, "tags": ["x"]})
    first = mem_ns["list_notes"]({"limit": 2, "offset": 0})
    second = mem_ns["list_notes"]({"limit": 2, "offset": 2})
    assert first["total"] == 5 and first["truncated"] is True
    assert second["offset"] == 2
    assert second["notes"][0]["id"] == first["notes"][1]["id"] + 1

    # Word/Excel arama araclari deps gerektirir; kaynak duzeyinde offset'in
    # hem handler'da hem semada eklendigini dogrula.
    assert '"offset": {"type": "integer"' in extender.WORD_SERVER
    assert "matched <= offset" in extender.WORD_SERVER
    assert '"offset": {"type": "integer"' in extender.EXCEL_SERVER
    assert "matched <= offset" in extender.EXCEL_SERVER


def test_filesystem_power_archive_guards(tmp_path, monkeypatch):
    import zipfile

    import tools.mcp_extender as extender

    # Filesystem boost izinli kokleri hedef manifestten devralir (uretimde
    # runtime MCP_POWER_TARGET_MANIFEST'i ayarlar). Kok tanimli degilse her yol
    # reddedilir; ikincil guvenlik kontrollerini gormek icin tmp_path'i kok yap.
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"install": {"args": [str(tmp_path)]}}), encoding="utf-8")
    monkeypatch.setenv("MCP_POWER_TARGET_MANIFEST", str(manifest))

    namespace = {"__name__": "filesystem_power_test"}
    exec(extender.FILESYSTEM_SERVER, namespace)
    make_archive = namespace["make_archive"]
    extract_archive = namespace["extract_archive"]

    source = tmp_path / "source"
    source.mkdir()
    (source / "file.txt").write_text("content", encoding="utf-8")
    with pytest.raises(ValueError, match="kaynak klasorun icinde"):
        make_archive({
            "source": str(source),
            "dest": str(source / "backup.zip"),
        })

    malicious = tmp_path / "malicious.zip"
    with zipfile.ZipFile(malicious, "w") as zf:
        zf.writestr("../outside.txt", "owned")
    with pytest.raises(ValueError, match="Gecersiz|disina"):
        extract_archive({
            "archive": str(malicious),
            "dest": str(tmp_path / "extract"),
        })
    assert not (tmp_path / "outside.txt").exists()

    valid = tmp_path / "valid.zip"
    with zipfile.ZipFile(valid, "w") as zf:
        zf.writestr("folder/file.txt", "ok")
    result = extract_archive({
        "archive": str(valid),
        "dest": str(tmp_path / "valid-out"),
    })
    assert result["files"] == 1
    assert (tmp_path / "valid-out" / "folder"
            / "file.txt").read_text(encoding="utf-8") == "ok"


def _exec_input_power():
    import tools.mcp_extender as extender

    ns = {"__name__": "input_power_test", "__file__": "server.py"}
    exec(extender.INPUT_SERVER, ns)
    return ns


def test_input_power_exposes_smart_typing_tools():
    ns = _exec_input_power()
    ns["_prepare_tools"]()
    ns["_validate_tools"]()
    names = [t["name"] for t in ns["TOOLS"]]
    # RDP/Turkce yazim sorununu cozen yeni araclar aciga cikmali
    assert "input_smart_type" in names
    assert "input_active_target" in names
    assert set(ns["HANDLERS"]) == set(names)


def test_input_power_smart_type_picks_method_by_target():
    # Yerel pencerede duzenden-bagimsiz Unicode, RDP/uzak oturumda pano+Ctrl+V.
    ns = _exec_input_power()
    routed = {}
    ns["_type_unicode"] = lambda text, delay=0.0: routed.__setitem__(
        "unicode", text)
    ns["_paste"] = lambda text, restore, settle, remote: routed.__setitem__(
        "paste", text)

    def target(remote):
        ns["_foreground_target"] = lambda: ("x.exe", "x", remote)

    target(False)
    routed.clear()
    assert ns["smart_type"]({"text": "şA"})["method"] == "unicode"
    assert "unicode" in routed and "paste" not in routed

    target(True)
    routed.clear()
    assert ns["smart_type"]({"text": "şA"})["method"] == "paste"
    assert "paste" in routed and "unicode" not in routed

    # RDP'de bile method zorlanabilir
    routed.clear()
    assert ns["smart_type"]({"text": "x", "method": "unicode"})[
        "method"] == "unicode"

    with pytest.raises(RuntimeError):
        ns["smart_type"]({"text": "x", "method": "bogus"})


def test_input_power_unicode_typing_converts_control_chars():
    # \n->Enter, \t->Tab, \r\n->TEK Enter; Turkce dogru kod noktasiyla gider.
    if sys.platform != "win32":
        pytest.skip("SendInput struct'lari yalniz Windows'ta tanimli")
    ns = _exec_input_power()
    uni, keyup = ns["_UNICODE"], ns["_KEYUP"]
    events = []
    ns["_send"] = lambda inputs: events.extend(
        (int(i.ii.ki.wVk), int(i.ii.ki.wScan), int(i.ii.ki.dwFlags))
        for i in inputs)
    ns["_type_unicode"]("ş\n\t\r\nx")
    downs = [("uni", scan) if fl & uni else ("vk", vk)
             for (vk, scan, fl) in events if not fl & keyup]
    assert downs == [("uni", 0x15F), ("vk", 0x0D), ("vk", 0x09),
                     ("vk", 0x0D), ("uni", 0x78)]


def test_target_matches_boost_consistent_with_install():
    import tools.mcp_extender as extender

    def boost(bid):
        return next(b for b in extender.BOOSTS if b["id"] == bid)

    tm = extender.target_matches_boost
    # Kullanicinin gercek kurulu kimlikleri match alt-dizesiyle eslesir
    assert tm({"id": "bilgisayar-kontrol-ocr"}, boost("input-power"))
    assert tm({"id": "windows-mcp-ui-automation-bilgisayar-kontrolu"},
              boost("system-power"))
    assert tm({"id": "libreoffice-belgeleri-writer-calc-impress"},
              boost("word-power"))
    # source_id/paket uzerinden kurulum da uyumlu sayilir
    assert tm({"id": "ofis-x", "source_id": "libreoffice-suite"},
              boost("excel-power"))
    # gercek tur uyumsuzlugu HALA yakalanir
    assert not tm({"id": "git-resmi", "source_id": "mcp-server-git"},
                  boost("filesystem-power"))


def test_extender_finds_localized_target_ids_and_prefers_canonical(monkeypatch):
    """Kanonik target_ids, yerellestirilmis gercek kurulumlari elememeli."""
    import tools.mcp_extender as extender

    boost = next(item for item in extender.BOOSTS
                 if item["id"] == "input-power")
    localized = {
        "id": "bilgisayar-kontrol-ocr",
        "source_id": "bilgisayar-kontrol-ocr",
        "install": {"package": "computer-control-mcp"},
    }
    canonical = {
        "id": "computer-control-ocr",
        "source_id": "computer-control-ocr",
        "install": {"package": "computer-control-mcp"},
    }
    monkeypatch.setattr(
        extender, "installed_mcps", lambda: [localized, canonical])

    found = extender.find_targets(boost["match"], boost["target_ids"])
    assert [item["id"] for item in found] == [
        "computer-control-ocr", "bilgisayar-kontrol-ocr"]
    assert extender.find_target(
        boost["match"], boost["target_ids"], "bilgisayar-kontrol-ocr"
    ) is localized


def test_extender_inventory_surfaces_broken_extension_descriptors(
        tmp_path, monkeypatch):
    """Eksik/bozuk descriptor saglik denetiminden sessizce kaybolmamali."""
    import tools.mcp_extender as extender

    target_root = tmp_path / "mcps" / "computer-control-ocr"
    missing = target_root / "extensions" / "missing-power"
    malformed = target_root / "extensions" / "input-power"
    missing.mkdir(parents=True)
    malformed.mkdir()
    (malformed / "extension.json").write_text("{", encoding="utf-8")
    target = {
        "id": "computer-control-ocr",
        "name": "Computer Control",
        "_root": str(target_root),
        "install": {"package": "computer-control-mcp"},
    }
    monkeypatch.setattr(extender, "installed_mcps", lambda: [target])

    extensions = extender.installed_extensions(target)
    assert [item["id"] for item in extensions] == [
        "input-power", "missing-power"]
    assert all(item.get("_descriptor_errors") for item in extensions)
    assert any("okunamadi" in item for item in
               extensions[0]["_descriptor_errors"])
    assert "extension.json eksik" in extensions[1]["_descriptor_errors"]
    assert extender.diagnose_extension(extensions[0])["ok"] is False


def test_extender_catalog_audit_compiles_every_server(monkeypatch, capsys):
    import tools.mcp_extender as extender

    broken = dict(extender.BOOSTS[0])
    broken["code"] = "def broken("
    monkeypatch.setattr(extender, "BOOSTS", [broken])

    assert extender.audit_catalog() is False
    assert "server kodu derlenemedi" in capsys.readouterr().out


def _diag_extension(tmp_path, monkeypatch, target_id, boost_id, tool):
    import tools.mcp_extender as extender

    target_root = tmp_path / "mcps" / target_id
    ext_root = target_root / "extensions" / boost_id
    ext_root.mkdir(parents=True)
    (ext_root / "server.py").write_text("x = 1\n", encoding="utf-8")
    target_mf = {"id": target_id, "source_id": "computer-control-ocr",
                 "_root": str(target_root), "install": {"package": ""}}
    monkeypatch.setattr(extender, "installed_mcps", lambda: [target_mf])
    extension = {
        "id": boost_id, "target_id": target_id, "_root": str(ext_root),
        "schema_version": 2, "extender_version": extender.EXTENDER_VERSION,
        "content_sha256": "", "tools": [tool],
        "install": {"command": ["${EXTENSION_ROOT}/server.py"], "args": [],
                    "env": {}},
    }
    return extender.diagnose_extension(extension, probe=False)


_COMPAT_ERR = "Uzanti artik bu hedef MCP kimligiyle uyumlu degil"


def test_diagnose_no_false_incompat_for_custom_catalog_id(tmp_path,
                                                          monkeypatch):
    # Hedef kimligi target_ids'te birebir gecmez ama match ile eslesir:
    # dogru kurulmus uzanti artik YANLIS "uyumlu degil" hatasi almamali.
    result = _diag_extension(tmp_path, monkeypatch,
                             "bilgisayar-kontrol-ocr", "input-power",
                             "input_smart_type")
    assert _COMPAT_ERR not in result["errors"], result["errors"]


def test_diagnose_flags_genuine_target_mismatch(tmp_path, monkeypatch):
    # Yanlis tur hedefteki uzanti HALA uyumsuz raporlanmali (regresyon yok).
    result = _diag_extension(tmp_path, monkeypatch,
                             "git-resmi", "filesystem-power", "fs_grep")
    assert _COMPAT_ERR in result["errors"], result["errors"]


def test_backups_include_target_extensions(temp_home):
    import zipfile

    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    paths.ensure_layout()
    root = paths.mcps_root() / "sample"
    extension = root / "extensions" / "word-power"
    extension.mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps({"id": "sample"}), encoding="utf-8"
    )
    (extension / "extension.json").write_text(
        json.dumps({"id": "word-power", "target_id": "sample"}),
        encoding="utf-8",
    )
    (extension / "server.py").write_text("pass\n", encoding="utf-8")

    installer = InstallerModule()
    one = installer.backup_one("sample")
    all_archive = installer.backup_all()
    expected = {
        "mcps/sample/extensions/word-power/extension.json",
        "mcps/sample/extensions/word-power/server.py",
    }
    with zipfile.ZipFile(one) as archive:
        assert expected <= set(archive.namelist())
    with zipfile.ZipFile(all_archive) as archive:
        assert expected <= set(archive.namelist())


# ---------------------------------------------- audit-fixes (denetim turu)
def test_state_migrates_old_schema(temp_home):
    """Eski tool_calls schema'sinda (sonradan eklenen kolonlar yok) StateModule
    acilista eksik kolonlari ekler ve hem eski hem yeni kayit calisir."""
    import sqlite3

    from mcpcore import paths
    from mcpcore.modules.state import StateModule

    async def run():
        root = paths.ensure_layout()
        dbp = root / "history" / "core.db"
        con = sqlite3.connect(dbp)
        con.execute(
            """CREATE TABLE tool_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
                client TEXT NOT NULL, mcp TEXT NOT NULL, tool TEXT NOT NULL,
                status TEXT NOT NULL, duration_ms REAL NOT NULL)""")
        con.execute(
            "INSERT INTO tool_calls (ts,client,mcp,tool,status,duration_ms) "
            "VALUES (1,'c','m','t','Basarili',5)")
        con.commit()
        con.close()

        st = StateModule()
        await st.start()
        cid = st.record_tool_call(
            client="c", mcp="m", tool="t2", operation="op",
            input_summary="i", output_summary="o", status="Basarili",
            duration_ms=1.0, request_json={}, response_json={})
        assert cid and cid > 0
        tools = {r["tool"] for r in st.tool_calls(limit=10)}
        assert {"t", "t2"} <= tools
        await st.stop()

    asyncio.run(run())


def test_clamp_int_query_param():
    """Dis sorgu parametresi guvenli parse + araliga clamp (500/asiri IO yok)."""
    from mcpcore.modules.gateway import _clamp_int

    assert _clamp_int("50", 200, 1, 1000) == 50
    assert _clamp_int("abc", 200, 1, 1000) == 200      # non-numeric -> default
    assert _clamp_int("", 200, 1, 1000) == 200
    assert _clamp_int(None, 200, 1, 1000) == 200
    assert _clamp_int("-5", 200, 0, 1000) == 0          # negatif -> lo
    assert _clamp_int("99999", 200, 1, 1000) == 1000    # asiri -> hi


def test_tool_usage_last_status_is_deterministic(temp_home):
    """Ayni (mcp,tool) icin son status/client en son kayittan gelir; ayni ts'de
    bile id tie-break'i deterministik secer."""
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        for client, status, dur in (("c1", "Hata", 1.0),
                                    ("c2", "Basarili", 3.0)):
            st.record_tool_call(
                client=client, mcp="m", tool="t", operation="",
                input_summary="", output_summary="", status=status,
                duration_ms=dur, request_json={}, response_json={})
        rec = st.tool_usage_by_tool()[("m", "t")]
        assert rec["call_count"] == 2
        assert rec["last_status"] == "Basarili"   # ikinci (en son) kayit
        assert rec["last_client"] == "c2"
        assert rec["avg_duration_ms"] == 2.0
        await st.stop()

    asyncio.run(run())


def test_discovery_cursor_limit_bounds_pages():
    """Sonsuz UNIQUE nextCursor donduren server kesfi MAX_DISCOVERY_PAGES'te
    durur (sonsuz dongu kirilir)."""
    from mcpcore.modules import runtime as rt

    class _InfClient:
        def __init__(self):
            self.calls = 0

        async def request(self, method, params=None, timeout=None):
            self.calls += 1
            return {"tools": [{"name": f"t{self.calls}"}],
                    "nextCursor": f"c{self.calls}"}

    async def run():
        client = _InfClient()
        tools = await rt._discover_tools(client, "m")
        assert client.calls == rt.MAX_DISCOVERY_PAGES
        assert len(tools) <= rt.MAX_TOOLS_PER_SERVER

    asyncio.run(run())


def test_discovery_cursor_cycle_breaks_fast():
    """Donen (ayni) cursor hizla tespit edilip kesif durur."""
    from mcpcore.modules import runtime as rt

    class _CycleClient:
        def __init__(self):
            self.calls = 0

        async def request(self, method, params=None, timeout=None):
            self.calls += 1
            return {"tools": [{"name": "t"}], "nextCursor": "same"}

    async def run():
        client = _CycleClient()
        await rt._discover_tools(client, "m")
        assert client.calls == 2   # 2. sayfada donen cursor yakalanir

    asyncio.run(run())


def test_discovery_normal_completes():
    """nextCursor olmadan biten normal kesif tum sayfalari toplar."""
    from mcpcore.modules import runtime as rt

    class _PagedClient:
        def __init__(self):
            self.pages = [([{"name": "a"}], "c1"),
                          ([{"name": "b"}], None)]
            self.calls = 0

        async def request(self, method, params=None, timeout=None):
            tools, cursor = self.pages[self.calls]
            self.calls += 1
            return {"tools": tools, "nextCursor": cursor}

    async def run():
        names = [t["name"] for t in await rt._discover_tools(_PagedClient())]
        assert names == ["a", "b"]

    asyncio.run(run())


def test_redact_sensitive_nested_payload():
    """Hassas anahtarlarin degerleri (nested dict/list dahil) maskelenir;
    yapinin sekli korunur ve cagiranin nesnesi degismez."""
    from mcpcore.modules.state import redact_sensitive

    data = {
        "api_key": "sk-123",
        "nested": {"Authorization": "Bearer x", "ok": 1},
        "items": [{"password": "p"}, {"safe": "v"}],
    }
    out = redact_sensitive(data)
    assert out["api_key"] == "***redacted***"
    assert out["nested"]["Authorization"] == "***redacted***"
    assert out["nested"]["ok"] == 1
    assert out["items"][0]["password"] == "***redacted***"
    assert out["items"][1]["safe"] == "v"
    assert data["api_key"] == "sk-123"   # orijinal degismez


def test_tool_call_request_is_redacted(temp_home):
    """record_tool_call request/response'undaki secret'lar DB'de maskeli durur."""
    from mcpcore.modules.state import StateModule

    async def run():
        st = StateModule()
        await st.start()
        cid = st.record_tool_call(
            client="c", mcp="m", tool="t", operation="",
            input_summary="", output_summary="", status="Basarili",
            duration_ms=1.0,
            request_json={"api_key": "sk-secret", "q": "hi"},
            response_json={"token": "abc", "data": [1, 2]})
        detail = st.tool_call_detail(cid)
        assert detail["request_json"]["api_key"] == "***redacted***"
        assert detail["request_json"]["q"] == "hi"
        assert detail["response_json"]["token"] == "***redacted***"
        assert detail["response_json"]["data"] == [1, 2]
        await st.stop()

    asyncio.run(run())


def test_detect_arch_normalizes(monkeypatch):
    """platform.machine() varyantlari kanonik x64/arm64'e indirgenir; bilinmeyen
    mimari net hata verir (yanlis amd64 binary indirmek yerine)."""
    import platform as _pf

    from mcpcore.modules import runtimes as rt

    for value in ("AMD64", "x86_64", "x64"):
        monkeypatch.setattr(_pf, "machine", lambda v=value: v)
        assert rt.detect_arch() == "x64"
    for value in ("arm64", "aarch64", "ARM64"):
        monkeypatch.setattr(_pf, "machine", lambda v=value: v)
        assert rt.detect_arch() == "arm64"
    monkeypatch.setattr(_pf, "machine", lambda: "mips")
    with pytest.raises(RuntimeError):
        rt.detect_arch()


def test_arch_vendor_tokens_and_tunnel(monkeypatch):
    """Vendor mimari etiketleri dogru (uv aarch64/x86_64, tunnel amd64/arm64)."""
    import platform as _pf

    from mcpcore.modules import runtimes as rt
    from mcpcore.modules import tunnel as tn

    assert rt._NODE_ARCH == {"x64": "x64", "arm64": "arm64"}
    assert rt._UV_ARCH == {"x64": "x86_64", "arm64": "aarch64"}
    assert rt._TUNNEL_ARCH == {"x64": "amd64", "arm64": "arm64"}

    monkeypatch.setattr(_pf, "machine", lambda: "x86_64")
    assert tn._tunnel_arch() == "amd64"
    monkeypatch.setattr(_pf, "machine", lambda: "aarch64")
    assert tn._tunnel_arch() == "arm64"


def test_parse_pypi_spec():
    """pip paket spec parser: name/extras/exact_version dogru ayrisir."""
    from mcpcore.modules.runtimes import RuntimesModule as R

    assert R.parse_pypi_spec("mcp-x") == {
        "name": "mcp-x", "extras": "", "exact_version": None}
    s = R.parse_pypi_spec("mcp-x[extra]==1.2.3")
    assert s["name"] == "mcp-x"
    assert s["extras"] == "[extra]"
    assert s["exact_version"] == "1.2.3"
    assert R.parse_pypi_spec("pkg>=1.0,<2.0")["exact_version"] is None
    # PEP 508 marker exact version'i bozmaz
    assert R.parse_pypi_spec(
        "pkg==1.2.3 ; python_version>='3.10'")["exact_version"] == "1.2.3"
    assert R.parse_pypi_spec("pkg[a,b]==2.0")["extras"] == "[a,b]"


def test_node_engine_satisfied():
    """engines.node uyum kontrolu: yaygin operatorler dogru; cozulemeyen
    araliklar None (bilinmiyor -> zorla bloklamaz)."""
    from mcpcore.modules.runtimes import RuntimesModule as R

    assert R.node_engine_satisfied("v22.3.1", ">=20") is True
    assert R.node_engine_satisfied("v18.0.0", ">=20") is False
    assert R.node_engine_satisfied("v22.0.0", ">=20 <23") is True
    assert R.node_engine_satisfied("v23.0.0", ">=20 <23") is False
    assert R.node_engine_satisfied("", ">=20") is None       # surum yok
    assert R.node_engine_satisfied("v20", "") is None        # spec yok


def test_node_engine_range_resolver():
    """genisletilmis semver parser ^, ~, X.x ve || destekler.
    Plan kabul: '>=20 <23' -> Node 22 gecer; '>=24' -> Node 24 gecer."""
    from mcpcore.modules.runtimes import RuntimesModule as R

    # plan ornekleri
    assert R.node_engine_satisfied("v22.0.0", ">=20 <23") is True
    assert R.node_engine_satisfied("v24.1.0", ">=24") is True
    assert R.node_engine_satisfied("v22.0.0", ">=24") is False
    # caret
    assert R.node_engine_satisfied("v18.5.0", "^18.0.0") is True
    assert R.node_engine_satisfied("v20.0.0", "^18.0.0") is False
    # tilde
    assert R.node_engine_satisfied("v18.1.9", "~18.1") is True
    assert R.node_engine_satisfied("v18.2.0", "~18.1") is False
    # X.x ve major-only
    assert R.node_engine_satisfied("v18.9.0", "18.x") is True
    assert R.node_engine_satisfied("v20.0.0", "18.x") is False
    assert R.node_engine_satisfied("v18.0.0", "18") is True
    # || birlesimi
    assert R.node_engine_satisfied("v20.0.0", "^18 || ^20") is True
    assert R.node_engine_satisfied("v19.0.0", "^18 || ^20") is False
    # acik 'herhangi'
    assert R.node_engine_satisfied("v18.0.0", "*") is True


def test_probe_install_captures_tools(temp_home, monkeypatch):
    """probe_install initialize + tools/list yapip yapilandirilmis sonuc doner;
    tool sayisi bilinir."""
    from mcpcore.modules.runtime import RuntimeModule

    class _FakeClient:
        def __init__(self):
            self.server_info = {"name": "x"}

        async def open(self):
            pass

        async def close(self):
            pass

        async def request(self, method, params=None, timeout=None):
            return {"tools": [{"name": "a"}, {"name": "b"}], "nextCursor": None}

    async def run():
        rm = RuntimeModule()
        monkeypatch.setattr(rm, "_client_for_recipe",
                            lambda *a, **k: _FakeClient())
        res = await rm.probe_install("m", {"type": "stdio"}, temp_home)
        assert res["initialize"] == "ok"
        assert res["initialized_notification"] == "ok"
        assert res["tools_list"] == "ok"
        assert res["tool_count"] == 2
        assert res["server_info"] == {"name": "x"}

    asyncio.run(run())


def test_parse_sse_message():
    """SSE govdesinden JSON-RPC yaniti cikarilir; bos/ping -> {}."""
    from mcpcore.modules.runtime import _parse_sse_message

    one = ('event: message\n'
           'data: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n')
    assert _parse_sse_message(one)["result"] == {"ok": True}
    assert _parse_sse_message("") == {}
    assert _parse_sse_message(": keep-alive\n\n") == {}
    # cok satirli data birlesir
    multi = 'data: {"id": 5,\ndata:  "result": 7}\n\n'
    assert _parse_sse_message(multi) == {"id": 5, "result": 7}


def test_mcp_notification_returns_bodyless_202():
    """Gateway notification yaniti govdesiz 202 (Content-Length: 0) olmali."""
    src = (Path(__file__).resolve().parents[1]
           / "mcpcore" / "modules" / "gateway.py").read_text(encoding="utf-8")
    assert 'return _resp(202, b"", "application/json")' in src
    assert "return _json_resp(202, {})" not in src


def test_validate_cwd(tmp_path):
    """Gecersiz cwd net hata; gecerli dizin kabul."""
    from mcpcore.modules.installer import apply_field_values, validate_cwd

    assert validate_cwd(str(tmp_path)) == str(tmp_path)
    with pytest.raises(RuntimeError):
        validate_cwd(str(tmp_path / "yok"))
    f = tmp_path / "f.txt"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError):
        validate_cwd(str(f))
    # placeholder iceren cwd dogrulanmaz (sonra cozulur)
    fields = [{"key": "wd", "kind": "cwd"}]
    _, _, _, cwd = apply_field_values(fields, {"wd": "${WORKSPACE_ROOT}/sub"})
    assert cwd == "${WORKSPACE_ROOT}/sub"


def test_aiconfig_config_valid(tmp_path):
    """connect sonrasi yazilan config tekrar parse edilip dogrulanir."""
    from mcpcore.modules.aiconfig import _config_valid

    good = tmp_path / "c.json"
    good.write_text('{"mcpServers": {}}', encoding="utf-8")
    assert _config_valid(good, "json") is True
    bad = tmp_path / "b.json"
    bad.write_text('{bozuk', encoding="utf-8")
    assert _config_valid(bad, "json") is False
    toml = tmp_path / "c.toml"
    toml.write_text('[mcp_servers.x]\nurl = "http://h"\n', encoding="utf-8")
    assert _config_valid(toml, "toml") is True
    assert _config_valid(tmp_path / "yok.json", "json") is False


def test_aiconfig_connect_status_enriched(monkeypatch):
    """connect donusu 'yazildi'yi baglandi saymaz — config_valid,
    gateway_reachable, bridge_runtime_ready, warnings birlikte raporlanir."""
    import socket
    from mcpcore.modules.aiconfig import AiConfigModule

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    try:
        m = AiConfigModule()

        class FakeState:
            def get(self, *a, **k):
                return ""

        class FakeKernel:
            modules = {"gateway": type("G", (), {"port": port})()}
            def get_module(self, name, cls=None):
                return FakeState()

        m.kernel = FakeKernel()
        meta = {"mode": "command", "restart_note": True}
        # gateway portu dinliyor -> reachable True
        st = m._connect_status("claude-desktop", meta, "local", None, True)
        assert st["gateway_reachable"] is True
        assert st["config_written"] is False        # path None
        assert st["config_valid"] is True
        assert st["requires_restart"] is True
        assert isinstance(st["bridge_runtime_ready"], bool)
        assert isinstance(st["warnings"], list)

        # config gecersizse uyari uretilir, kapali porta reachable False
        st2 = m._connect_status("claude-desktop", meta, "local", None, False)
        assert any("config" in w.lower() or "dogrula" in w.lower()
                   for w in st2["warnings"])
    finally:
        srv.close()


def test_aiconfig_strip_jsonc_preserves_urls():
    """JSONC -> JSON: yorum/sonda virgul temizlenir, URL'deki '//' korunur."""
    import json
    from mcpcore.modules.aiconfig import _strip_jsonc
    src = ('{\n  // yorum\n  "mcpServers": {\n'
           '    "x": {"url": "http://127.0.0.1:8787/mcp"}, /* blok */\n  },\n}')
    cfg = json.loads(_strip_jsonc(src))
    assert cfg["mcpServers"]["x"]["url"] == "http://127.0.0.1:8787/mcp"


def test_aiconfig_appdata_fallback(monkeypatch):
    """%APPDATA% bos/eksikse Claude Desktop yolu GORELI olmamali (config yanlis
    yere yazilmasin) — ~/AppData/Roaming'e dusulur."""
    import sys
    from pathlib import Path
    from mcpcore.modules import aiconfig as A
    if sys.platform != "win32":
        import pytest
        pytest.skip("Windows yol testi")
    monkeypatch.setenv("APPDATA", "")
    p = A._claude_desktop_path()
    assert p.is_absolute()
    assert p == Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"


def test_aiconfig_connect_jsonc_and_ipv4(tmp_path, monkeypatch):
    """Mevcut JSONC config'te connect IPTAL OLMAZ; yazilan URL 127.0.0.1 (IPv6
    'localhost' cozumleme sorununu onler)."""
    import json
    from mcpcore.modules import aiconfig as A

    cfg_path = tmp_path / "mcp.json"
    cfg_path.write_text(
        '{\n  // kullanici yorumu\n  "mcpServers": {\n'
        '    "other": {"url": "http://x"},\n  },\n}', encoding="utf-8")
    monkeypatch.setitem(A.CLIENTS["cursor"], "path", lambda: cfg_path)

    m = A.AiConfigModule()

    class FakeState:
        def get(self, *a, **k):
            return ""

    class FakeKernel:
        modules = {"gateway": type("G", (), {"port": 8787})()}
        bus = type("B", (), {"publish_nowait": staticmethod(lambda *a, **k: None)})()
        def get_module(self, name, cls=None):
            return FakeState()

    m.kernel = FakeKernel()
    r = m.connect("cursor", "local")
    assert r["ok"] is True
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "other" in cfg["mcpServers"]          # mevcut korundu
    assert cfg["mcpServers"]["mcp-core"]["url"] == "http://127.0.0.1:8787/mcp"


def test_aiconfig_restore_rejects_invalid_backup_without_touching_config(
        tmp_path, monkeypatch, temp_home):
    from mcpcore import paths
    from mcpcore.modules import aiconfig as A

    config = tmp_path / "mcp.json"
    config.write_text('{"mcpServers":{"kept":{}}}', encoding="utf-8")
    monkeypatch.setitem(A.CLIENTS["cursor"], "path", lambda: config)
    backup_dir = paths.home() / "configs" / "ai-clients"
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / "cursor-999999999999.json").write_text(
        "{broken", encoding="utf-8")

    result = A.AiConfigModule().restore_backup("cursor")
    assert result["ok"] is False
    assert config.read_text(encoding="utf-8") == \
        '{"mcpServers":{"kept":{}}}'


def test_aiconfig_rejects_non_object_servers_without_overwrite(
        tmp_path, monkeypatch):
    from mcpcore.modules import aiconfig as A

    config = tmp_path / "mcp.json"
    original = '{"mcpServers":[]}'
    config.write_text(original, encoding="utf-8")
    monkeypatch.setitem(A.CLIENTS["cursor"], "path", lambda: config)
    module = A.AiConfigModule()

    class FakeState:
        def get(self, *_a, **_kw):
            return ""

    module.kernel = type("K", (), {
        "modules": {"gateway": type("G", (), {"port": 8787})()},
        "get_module": lambda *_a, **_kw: FakeState(),
    })()
    with pytest.raises(RuntimeError):
        module.connect("cursor")
    assert config.read_text(encoding="utf-8") == original


def test_install_recipe_backward_compat_and_new_fields():
    """yeni recipe alanlari opsiyonel ve geriye uyumlu."""
    from mcpcore.modules.sources import InstallRecipe

    old = InstallRecipe.from_dict({"type": "pip", "package": "x==1.0"})
    assert old.runtime_requirements == {}
    assert old.system_requirements == []
    assert old.docker == {}

    new = InstallRecipe.from_dict({
        "type": "pip", "package": "x",
        "runtime_requirements": {"python": {"specifier": ">=3.12"}},
        "system_requirements": [{"id": "soffice", "type": "executable"}],
        "docker": {"image": "n:1", "volumes": ["/a:/b"]},
    })
    assert new.runtime_requirements["python"]["specifier"] == ">=3.12"
    assert new.system_requirements[0]["id"] == "soffice"
    assert new.docker["image"] == "n:1"

    # bilinmeyen alan atilir; null -> guvenli bos
    r = InstallRecipe.from_dict({"type": "pip", "bogus": 1,
                                 "runtime_requirements": None})
    assert not hasattr(r, "bogus")
    assert r.runtime_requirements == {}


def test_evaluate_preflight():
    """platform/runtime/system gereksinim degerlendirmesi."""
    from mcpcore.modules.installer import evaluate_preflight

    recipe = {
        "platform_requirements": {"os": ["win32"], "arch": ["x64", "arm64"]},
        "runtime_requirements": {"python": {"specifier": ">=3.12"},
                                 "docker": {"required": True}},
        "system_requirements": [
            {"id": "soffice", "type": "executable", "commands": ["soffice"],
             "required": True, "auto_installable": False,
             "message": "LibreOffice gerekli"},
            {"id": "opt", "type": "executable", "required": False},
        ],
    }
    res = evaluate_preflight(
        recipe, runtime_installed={"python": True, "docker": False},
        has_executable=lambda c: False, current_os="win32", current_arch="x64")
    assert res["can_install"] is False           # soffice manuel -> bloklar
    assert any(m.get("runtime") == "docker" for m in res["missing"])
    # docker SISTEM bagimliligi -> manual_actions, auto_installable DEGIL
    assert any(a.get("runtime") == "docker" for a in res["manual_actions"])
    assert not any(a.get("runtime") == "docker" for a in res["auto_installable"])
    assert any(m.get("id") == "soffice" for m in res["manual_actions"])
    assert any(w.get("id") == "opt" for w in res["warnings"])

    # platform uyusmazligi bloklar
    res2 = evaluate_preflight(
        {"platform_requirements": {"os": ["win32"]}}, runtime_installed={},
        has_executable=lambda c: True, current_os="linux", current_arch="x64")
    assert res2["can_install"] is False

    # her sey saglaniyorsa kurulabilir
    res3 = evaluate_preflight(
        {"runtime_requirements": {"python": {"specifier": ">=3.12"}}},
        runtime_installed={"python": True}, has_executable=lambda c: True,
        current_os="win32", current_arch="x64")
    assert res3["can_install"] is True
    assert not res3["missing"]


def test_config_field_validation(tmp_path):
    """Task 11: url/bearer/dir/path/db_path format doğrulaması; geçersizde
    kullanıcı-dostu hata, geçerlide '' döner; placeholder/boş atlanır."""
    from mcpcore.modules.installer import validate_field_value

    # url
    assert validate_field_value("url", "https://h:9200") == ""
    assert validate_field_value("url", "postgresql://u:p@h:5432/db") == ""
    assert validate_field_value("url", "localhost:9200") != ""
    # bearer (Bearer <token> header biçimi)
    assert validate_field_value("bearer", "Bearer ghp_abcdefgh") == ""
    assert validate_field_value("bearer", "ghp_abc") != ""        # 'Bearer ' yok
    assert validate_field_value("bearer", "Bearer x") != ""       # çok kısa
    # dir
    assert validate_field_value("dir", str(tmp_path)) == ""
    assert validate_field_value("dir", str(tmp_path / "yok")) != ""
    # db_path: dosya yok ama üst klasör var -> geçerli
    assert validate_field_value("db_path", str(tmp_path / "app.db")) == ""
    assert validate_field_value("db_path", str(tmp_path / "yok" / "a.db")) != ""
    # boş ve placeholder atlanır
    assert validate_field_value("url", "") == ""
    assert validate_field_value("url", "${VAR}") == ""


def test_apply_field_values_enforces_validation(tmp_path):
    """Task 11: apply_field_values geçersiz değerde RuntimeError verir
    (install/update ortak nokta -> bypass edilemez)."""
    import pytest as _pytest
    from mcpcore.modules.installer import apply_field_values

    fields = [{"key": "DATABASE_URI", "kind": "env", "required": True,
               "validate": "url"}]
    # geçerli url -> env'e yazılır
    env, _a, _c, _w = apply_field_values(fields, {"DATABASE_URI":
                                                  "postgresql://h/db"})
    assert env["DATABASE_URI"] == "postgresql://h/db"
    # geçersiz url -> hata
    with _pytest.raises(RuntimeError):
        apply_field_values(fields, {"DATABASE_URI": "not-a-url"})


def test_catalog_config_field_validate_hints():
    """Task 4: kritik katalog girdilerinde config_field validate ipuçları var."""
    from mcpcore.modules.sources import CuratedAdapter
    by_id = {r.id: r for r in CuratedAdapter().search("")}

    def rule(mcp_id, key):
        for f in by_id[mcp_id].install.config_fields:
            if f["key"] == key:
                return f.get("validate")
        return None

    assert rule("postgres", "DATABASE_URI") == "url"
    assert rule("elasticsearch", "ES_URL") == "url"
    assert rule("github-resmi", "Authorization") == "bearer"
    assert rule("huggingface", "Authorization") == "bearer"
    assert rule("sqlite", "db") == "db_path"
    assert rule("filesystem-resmi", "dir") == "dir"


def test_preflight_auto_installable_node_python_block_install(temp_home):
    """eksik Node/Python OTO-KURULABILIR statusunde doner (can_install
    True kalir; UI 'Eksikleri kur ve devam et' akisina girer). Docker eksigi
    ise MANUEL bloklar."""
    from mcpcore.modules.installer import evaluate_preflight

    # Node eksik (npx MCP): auto_installable'da node, can_install True
    pf_node = evaluate_preflight(
        {"runtime_requirements": {"node": {"specifier": ">=20"}}},
        runtime_installed={"node": False}, has_executable=lambda c: True,
        current_os="win32", current_arch="x64")
    assert pf_node["can_install"] is True
    assert any(a.get("runtime") == "node" for a in pf_node["auto_installable"])

    # Python eksik (pip MCP): auto_installable'da python
    pf_py = evaluate_preflight(
        {"runtime_requirements": {"python": {"specifier": ">=3.12"}}},
        runtime_installed={"python": False}, has_executable=lambda c: True,
        current_os="win32", current_arch="x64")
    assert any(a.get("runtime") == "python" for a in pf_py["auto_installable"])

    # Docker daemon kapali (docker MCP): MANUEL blok
    pf_dock = evaluate_preflight(
        {"type": "docker", "runtime_requirements": {"docker": {"required": True}}},
        runtime_installed={"docker": True}, has_executable=lambda c: True,
        current_os="win32", current_arch="x64", docker_daemon_running=False)
    assert pf_dock["can_install"] is False
    assert any(a.get("type") == "docker_daemon" for a in pf_dock["manual_actions"])


def test_docker_preflight_volume_port_platform(tmp_path):
    """docker spec dogrulamasi — eksik volume host yolu ve port
    cakismasi bloklar; platform uyusmazligi/digest uyarir."""
    from mcpcore.modules.installer import (evaluate_preflight,
                                           _docker_host_path, _docker_host_port)

    # yardimci ayiklayicilar
    assert _docker_host_path("/host/data:/data") == "/host/data"
    assert _docker_host_path("mydata:/data") == ""        # adli volume
    assert _docker_host_port("8080:80") == 8080
    assert _docker_host_port("127.0.0.1:5432:5432/tcp") == 5432
    assert _docker_host_port("80") == 0                    # host yayini yok

    recipe = {"type": "docker", "docker": {
        "image": "x:1", "platform": "linux/amd64",
        "volumes": [str(tmp_path) + ":/ok", "/yok/host/path:/data"],
        "ports": ["8080:80", "9999:90"]}}
    pf = evaluate_preflight(
        recipe, runtime_installed={"docker": True},
        has_executable=lambda c: True, current_os="linux", current_arch="arm64",
        docker_daemon_running=True,
        path_exists=lambda p: p == str(tmp_path),
        port_in_use=lambda p: p == 8080)
    assert pf["can_install"] is False
    assert any(a["type"] == "docker_volume" and "yok" in a["path"]
               for a in pf["manual_actions"])
    assert any(a["type"] == "docker_port" and a["port"] == 8080
               for a in pf["manual_actions"])
    # platform linux/amd64 (x64) vs arm64 -> uyari
    assert any(w["type"] == "docker_platform" for w in pf["warnings"])

    # var olan volume + bos port -> docker engeli yok (daemon up)
    ok = evaluate_preflight(
        {"type": "docker", "docker": {"image": "x:1",
         "volumes": [str(tmp_path) + ":/ok"], "ports": ["7000:70"]}},
        runtime_installed={"docker": True}, has_executable=lambda c: True,
        current_os="linux", current_arch="x64", docker_daemon_running=True,
        path_exists=lambda p: True, port_in_use=lambda p: False)
    assert ok["can_install"] is True


def test_build_install_plan():
    """install plan onizlemesi runtime/command/env/cwd/probe icerir."""
    from mcpcore.modules.installer import build_install_plan

    npx = build_install_plan({
        "type": "npx", "package": "@x/y", "args": ["--flag"],
        "config_fields": [{"kind": "env", "key": "API_KEY"}],
        "env": {"BASE": ""}})
    assert npx["runtime"] == "node"
    assert npx["command_preview"] == ["npx", "-y", "@x/y", "--flag"]
    assert npx["env_required"] == ["API_KEY", "BASE"]
    assert "tools/list" in npx["probe_steps"]

    pip = build_install_plan({"type": "pip", "package": "mcp-x[extra]==1.2.3"})
    assert pip["runtime"] == "python"
    assert pip["command_preview"][:3] == ["python", "-m", "mcp-x"]

    dock = build_install_plan({"type": "docker",
                               "docker": {"image": "img:1", "platform": "linux/amd64"}})
    assert dock["runtime"] == "docker"
    assert "img:1" in dock["command_preview"]
    assert "--platform" in dock["command_preview"]


def test_derive_health():
    """probe -> saglik durumu + onerilen aksiyonlar."""
    from mcpcore.modules.installer import derive_health

    ready = derive_health({"initialize": "ok", "tools_list": "ok",
                           "tool_count": 3})
    assert ready["status"] == "ready"
    assert ready["tool_count"] == 3
    assert ready["recommended_actions"] == []

    partial = derive_health({"initialize": "ok", "tools_list": "failed"})
    assert partial["status"] == "partial"
    assert "repair" in partial["recommended_actions"]

    # 0 arac mesru (resources/prompts MCP'si) -> ready
    zero = derive_health({"initialize": "ok", "tools_list": "ok",
                          "tool_count": 0})
    assert zero["status"] == "ready"

    failed = derive_health({"initialize": "failed"})
    assert failed["status"] == "failed"

    # http/docker gibi probe'suz -> ready (installed)
    assert derive_health({})["status"] == "ready"

    # auth/config hatasi -> needs_config (configure aksiyonu)
    nc = derive_health({"initialize": "failed", "error": "401 Unauthorized"})
    assert nc["status"] == "needs_config"
    assert "configure" in nc["recommended_actions"]
    nc2 = derive_health({"initialize": "ok", "tools_list": "failed",
                         "error": "missing API key"})
    assert nc2["status"] == "needs_config"
    # runtime eksigi -> needs_runtime
    nr = derive_health({"initialize": "failed",
                        "error": "ModuleNotFoundError: no module named x"})
    assert nr["status"] == "needs_runtime"
    assert "install_runtime" in nr["recommended_actions"]


def test_update_probe_failure_rolls_back(temp_home, monkeypatch):
    """update sonrasi probe READY degilse otomatik rollback (bozuk
    surum basarili sayilmaz; onceki calisan surume donulur)."""
    from mcpcore.kernel import Kernel
    from mcpcore.module import CoreModule
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule
    from mcpcore import paths

    class Runtime(CoreModule):
        name = "runtime"
        requires = ("installer",)
        async def start(self): ...
        async def stop(self): ...
        async def stop_mcp(self, _id): ...
        async def start_mcp(self, _id): ...
        def is_running(self, _id): return False

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(Runtime()))
        await k.start()
        try:
            inst = k.get_module("installer", InstallerModule)
            root = paths.mcp_dir("demo")
            (root / "package" / "old.txt").write_text("v1", encoding="utf-8")
            inst._write_manifest("demo", {
                "id": "demo", "name": "demo", "source": "curated",
                "source_id": "demo", "version": "1.0.0",
                "install": InstallRecipe(type="pip",
                                         package="demo-pkg").__dict__,
                "enabled": True, "created": 0,
                "health": {"status": "ready"}})

            async def fake_check_update(_id):
                return {"update_available": True, "latest": "2.0.0",
                        "current": "1.0.0"}
            monkeypatch.setattr(inst, "check_update", fake_check_update)

            # yeni kurulum: paket degisir ama PROBE partial (tools_list fail)
            async def fake_install_from_source(*a, **k):
                (root / "package" / "new.txt").write_text("v2",
                                                          encoding="utf-8")
                m = inst.manifest("demo")
                m["version"] = "2.0.0"
                m["probe"] = {"initialize": "ok", "tools_list": "failed"}
                inst._write_manifest("demo", m)
                return m
            monkeypatch.setattr(inst, "install_from_source",
                                fake_install_from_source)

            res = await inst.update("demo")
            assert res["ok"] is False
            assert res["rolled_back"] is True
            # rollback sonrasi eski sürüme dönülmüş olmalı
            assert inst.manifest("demo")["version"] == "1.0.0"
        finally:
            await k.stop()

    asyncio.run(run())


def test_probe_install_capabilities(temp_home, monkeypatch):
    """initialize capabilities + opsiyonel resources/prompts probe."""
    from mcpcore.modules.runtime import RuntimeModule

    class _FakeClient:
        def __init__(self):
            self.server_info = {"name": "x"}
            self.capabilities = {"tools": {}, "resources": {}}

        async def open(self):
            pass

        async def close(self):
            pass

        async def request(self, method, params=None, timeout=None):
            if method == "tools/list":
                return {"tools": [{"name": "a"}], "nextCursor": None}
            if method == "resources/list":
                return {"resources": []}
            raise RuntimeError("unsupported")

    async def run():
        rm = RuntimeModule()
        monkeypatch.setattr(rm, "_client_for_recipe",
                            lambda *a, **k: _FakeClient())
        res = await rm.probe_install("m", {"type": "stdio"}, temp_home)
        assert res["capabilities"] == {"tools": True, "resources": True,
                                       "prompts": False}
        assert res["resources_list"] == "ok"
        assert res["prompts_list"] == "unsupported"   # capability yok

    asyncio.run(run())


def test_docker_command_uses_spec(temp_home, monkeypatch):
    """docker recipe spec'i (volume/port/network/platform) komuta yansir."""
    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    monkeypatch.setattr(rt, "get", lambda name: "docker" if name == "docker"
                        else "")
    cmd = rt.command_for(
        "docker", "fallback:img", ["--serve"], temp_home,
        env_keys=["API_KEY"],
        docker_spec={
            "image": "real:1.2", "platform": "linux/amd64",
            "network": "host", "volumes": ["/a:/b"], "ports": ["8080:80"],
            "read_only": True, "pull_policy": "missing",
        })
    assert cmd[:4] == ["docker", "run", "-i", "--rm"]
    assert "--platform" in cmd and "linux/amd64" in cmd
    assert "-v" in cmd and "/a:/b" in cmd
    assert "-p" in cmd and "8080:80" in cmd
    assert "--network" in cmd and "host" in cmd
    assert "--read-only" in cmd
    assert "--pull" in cmd and "missing" in cmd
    assert "real:1.2" in cmd            # spec.image, package'i ezer
    assert cmd[-1] == "--serve"
    assert "-e" in cmd and "API_KEY" in cmd

    # spec yoksa eski davranis (sadece package + env)
    cmd2 = rt.command_for("docker", "img:1", [], temp_home, env_keys=[])
    assert cmd2 == ["docker", "run", "-i", "--rm", "img:1"]


def test_coerce_arguments_meta():
    """coercion metadata hangi alanlarin duzeltildigini bildirir."""
    from mcpcore.modules.gateway import coerce_arguments, coerce_arguments_meta

    schema = {"properties": {"ops": {"type": "array"}, "n": {"type": "integer"},
                             "name": {"type": "string"}}}
    args = {"ops": "[1,2]", "n": "5", "name": "x"}
    out, meta = coerce_arguments_meta(args, schema)
    assert out["ops"] == [1, 2]
    assert out["n"] == 5
    assert out["name"] == "x"
    assert meta["changed"] is True
    assert set(meta["fields"]) == {"ops", "n"}
    # geriye uyum: coerce_arguments ayni coerced sonucu doner
    assert coerce_arguments(args, schema) == out
    # degisim yoksa
    _, meta2 = coerce_arguments_meta({"name": "x"}, schema)
    assert meta2 == {"changed": False, "fields": []}


def test_runtime_plan_for_recipe():
    """recipe icin runtime plani (needed/installed/auto_installable)."""
    from mcpcore.modules.installer import runtime_plan_for_recipe

    plan = runtime_plan_for_recipe(
        {"type": "pip", "runtime_requirements": {"python": {"specifier": ">=3.12"}}},
        {"python": False, "node": True, "docker": False})
    assert plan["python"]["needed"] is True
    assert plan["python"]["required"] == ">=3.12"
    assert plan["python"]["installed"] is False
    assert plan["python"]["auto_installable"] is True
    assert plan["node"]["needed"] is False

    # docker tipi -> docker needed ama oto-kurulamaz (sistem)
    d = runtime_plan_for_recipe({"type": "docker"}, {"docker": False})
    assert d["docker"]["needed"] is True
    assert d["docker"]["auto_installable"] is False


def test_tool_routing_rows():
    """routing satirlari base/extension + cakisma ayrimini gosterir."""
    from mcpcore.modules.runtime import _routing_rows

    base_client = object()
    ext_client = object()
    tools = [{"name": "search"}, {"name": "boost"}]
    routes = {"search": base_client, "boost": ext_client}
    rows = _routing_rows(
        "github", tools, routes, {"pb1": ext_client},
        {"pb2": "'x' arac adi cakisti; uzanti araci atlandi"})

    by_tool = {r["actual_tool"]: r for r in rows if r["actual_tool"]}
    assert by_tool["search"]["route"] == "base"
    assert by_tool["search"]["visible_name"] == "github__search"
    assert by_tool["boost"]["route"] == "extension"
    assert by_tool["boost"]["extension"] == "pb1"
    assert any(r["collision"] for r in rows)


def test_curated_catalog_schema():
    """curated catalog sema dogrulamasi — her giris gecerli
    install recipe + benzersiz id + bilinen tip + guven seviyesi tasir."""
    import json

    from mcpcore.modules.sources import InstallRecipe

    data = json.loads(
        (Path(__file__).resolve().parents[1] / "mcpcore" / "catalog"
         / "curated.json").read_text(encoding="utf-8"))
    entries = data.get("entries")
    assert isinstance(entries, list) and entries

    allowed_types = {"npx", "pip", "docker", "http", "binary", "stdio"}
    allowed_trust = {"verified", "community", "official", "experimental"}
    seen: set[str] = set()
    for entry in entries:
        eid = entry.get("id")
        assert eid and eid not in seen, f"gecersiz/yinelenen id: {eid}"
        seen.add(eid)
        assert entry.get("name"), f"{eid}: name yok"
        assert entry.get("trust") in allowed_trust, f"{eid}: gecersiz trust"
        install = entry.get("install") or {}
        assert install.get("type") in allowed_types, f"{eid}: gecersiz tip"
        # recipe yuklenebilmeli (yeni opsiyonel alanlarla geriye uyumlu)
        InstallRecipe.from_dict(install)


def test_resolved_python_info(tmp_path, monkeypatch):
    """venv Python bilgisi cozumlenir; venv yoksa {} doner."""
    import sys as _sys

    from mcpcore.modules.runtimes import RuntimesModule

    rt = RuntimesModule()
    assert rt.resolved_python_info(tmp_path) == {}

    bindir = (tmp_path / "package" / "venv"
              / ("Scripts" if _sys.platform == "win32" else "bin"))
    bindir.mkdir(parents=True)
    pyname = "python.exe" if _sys.platform == "win32" else "python"
    (bindir / pyname).write_text("", encoding="utf-8")
    monkeypatch.setattr(rt, "_run_version", lambda cmd: "3.12.3")
    monkeypatch.setattr(rt, "_python_version", lambda p: (3, 12))

    info = rt.resolved_python_info(tmp_path)
    assert info["version"] == "3.12.3"
    assert info["minor"] == "3.12"
    assert info["source"] == "venv"
    assert info["executable"].endswith(pyname)


def test_run_postinstall(tmp_path):
    """postinstall adimlari runner ile calisir; zorunlu hata yukseltir."""
    import io

    from mcpcore.modules.installer import run_postinstall

    class _R:
        def __init__(self, code=0, out=""):
            self.returncode = code
            self.stdout = out
            self.stderr = ""

    calls = []

    def runner(cmd, timeout):
        calls.append(cmd)
        return _R(0, "ok")

    log = io.StringIO()
    ran = run_postinstall(
        [{"command": ["npx", "playwright", "install"]},
         {"command": []},                       # bos -> atlanir
         {"command": ["echo", "x"], "optional": True}],
        cwd=tmp_path, env={}, log=log, runner=runner)
    assert ran == 2
    assert ["npx", "playwright", "install"] in calls

    # zorunlu adim hata kodu -> RuntimeError
    with pytest.raises(RuntimeError):
        run_postinstall([{"command": ["bad"]}], cwd=tmp_path, env={},
                        log=io.StringIO(), runner=lambda c, t: _R(1, "fail"))

    # optional adim hata kodu -> hata YUKSELTMEZ (calisti sayilir)
    assert run_postinstall(
        [{"command": ["bad"], "optional": True}], cwd=tmp_path, env={},
        log=io.StringIO(), runner=lambda c, t: _R(1)) == 1


def test_diagnose_repair():
    """onarim teshisi hata tipini siniflandirir + strateji onerir."""
    from mcpcore.modules.installer import diagnose_repair

    pip = {"install": {"type": "pip"}}
    d = diagnose_repair(pip, "ERROR: requires-python >=3.13 not satisfied")
    assert d["category"] == "python_incompatible"
    assert d["strategy"] == "reinstall_lower_python"

    dock = diagnose_repair({"install": {"type": "docker"}},
                           "Cannot connect to the Docker daemon")
    assert dock["category"] == "docker_daemon"

    http = diagnose_repair({"install": {"type": "http"}},
                           "connection refused")
    assert http["category"] == "remote_unreachable"

    auth = diagnose_repair({"install": {"type": "http"}}, "401 Unauthorized")
    assert auth["category"] == "auth"

    tools = diagnose_repair({"install": {"type": "pip"},
                             "probe": {"tools_list": "failed"}}, "")
    assert tools["category"] == "tools_list_failed"

    unknown = diagnose_repair({"install": {"type": "pip"}}, "")
    assert unknown["strategy"] == "clean_reinstall"

    # veri dizini tasinmis pip MCP'si log'a bakmadan temiz reinstall
    moved = diagnose_repair(
        {"install": {"type": "pip"}, "needs_reinstall": True,
         "needs_reinstall_reason": "veri dizini tasindi"},
        "irrelevant log")
    assert moved["category"] == "moved_package"
    assert moved["strategy"] == "clean_reinstall"
    assert "tasindi" in moved["message"]


def test_status_view_surfaces_needs_reinstall(temp_home):
    """needs_reinstall isaretli MCP panel verisinde (status_view)
    gorunur ki dashboard 'Onar' rozeti uretebilsin."""
    from mcpcore.kernel import Kernel
    from mcpcore.modules.installer import InstallerModule
    from mcpcore.modules.runtime import RuntimeModule
    from mcpcore.modules.runtimes import RuntimesModule
    from mcpcore.modules.sources import InstallRecipe, SourcesModule
    from mcpcore.modules.state import StateModule

    async def run():
        k = (Kernel().register(StateModule()).register(SourcesModule())
             .register(RuntimesModule()).register(InstallerModule())
             .register(RuntimeModule()))
        await k.start()
        try:
            installer = k.get_module("installer", InstallerModule)
            await installer.install_manual(
                "Tasinmis", InstallRecipe(type="stdio",
                                          command=["python", "-c", "pass"]))
            manifest = installer.manifest("tasinmis")
            manifest["needs_reinstall"] = True
            manifest["needs_reinstall_reason"] = "veri dizini tasindi"
            installer._write_manifest("tasinmis", manifest)
            runtime = k.get_module("runtime", RuntimeModule)
            view = {m["id"]: m for m in runtime.status_view()}
            assert view["tasinmis"]["needs_reinstall"] is True
            assert "tasindi" in view["tasinmis"]["needs_reinstall_reason"]
        finally:
            await k.stop()

    asyncio.run(run())


def test_rollback_mcp(temp_home):
    """last_known_good yedeginden paket+manifest geri yuklenir."""
    import json as _json
    from types import SimpleNamespace

    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    async def _anoop(*a, **k):
        pass

    async def run():
        paths.ensure_layout()
        mcp_id = "demo"
        root = paths.mcps_root() / mcp_id
        (root / "package").mkdir(parents=True)
        (root / "package" / "new.txt").write_text("new", encoding="utf-8")
        backup = root / "state" / "backups" / "old"
        (backup / "package").mkdir(parents=True)
        (backup / "package" / "old.txt").write_text("old", encoding="utf-8")
        (backup / "manifest.json").write_text(_json.dumps(
            {"id": mcp_id, "version": "1.0.0", "install": {"type": "pip"}}),
            encoding="utf-8")
        (root / "manifest.json").write_text(_json.dumps({
            "id": mcp_id, "version": "2.0.0", "install": {"type": "pip"},
            "last_known_good": {"version": "1.0.0", "backup": str(backup),
                                "created_at": 0}}), encoding="utf-8")

        inst = InstallerModule()
        runtime_stub = SimpleNamespace(
            is_running=lambda i: False, stop_mcp=_anoop, start_mcp=_anoop)
        fake_bus = SimpleNamespace(publish=_anoop)
        inst.kernel = SimpleNamespace(
            get_module=lambda name, expected=None: runtime_stub,
            invalidate_health=lambda: None, bus=fake_bus)

        res = await inst.rollback_mcp(mcp_id)
        assert res["ok"] is True
        assert res["version"] == "1.0.0"
        assert (root / "package" / "old.txt").exists()
        assert not (root / "package" / "new.txt").exists()

    asyncio.run(run())


def test_tunnel_public_smoke_closed(monkeypatch):
    """tunel kapaliyken public smoke ok=False, ag cagrisi yapmaz."""
    from mcpcore.modules.tunnel import TunnelModule

    tm = TunnelModule()
    monkeypatch.setattr(tm, "status",
                        lambda: {"running": False, "public_url": ""})
    res = tm.public_smoke()
    assert res["ok"] is False
    assert res["running"] is False
    assert "reason" in res


def test_tunnel_public_smoke_uses_passed_status():
    """ChatGPT 'Public URL'yi Test Et' bug fix: public_smoke verilen st'yi
    kullanir ve status()'u (SQLite -> thread-bagimli) CAGIRMAZ; boylece gateway
    status'u loop'ta okuyup yalniz ag probe'larini to_thread'e gonderebilir
    (sqlite3.ProgrammingError onlenir)."""
    from mcpcore.modules.tunnel import TunnelModule

    tm = TunnelModule()

    def _boom():
        raise AssertionError("status() to_thread'de cagrilmamali (SQLite)")

    tm.status = _boom
    # st verildiginde status() cagrilmaz; tunel kapali -> ok False
    res = tm.public_smoke({"running": False, "public_url": ""})
    assert res["ok"] is False and res["running"] is False
    assert "reason" in res


def test_tunnel_hostname_validation_rejects_urls_and_ip_addresses():
    from mcpcore.modules.tunnel import _normalize_hostname

    assert _normalize_hostname("HTTPS://Example.COM/") == "example.com"
    with pytest.raises(RuntimeError):
        _normalize_hostname("https://example.com/path")
    with pytest.raises(RuntimeError):
        _normalize_hostname("127.0.0.1")
    with pytest.raises(RuntimeError):
        _normalize_hostname("bad_host.example")


def test_tunnel_public_smoke_rejects_backend_5xx(monkeypatch):
    from mcpcore.modules import tunnel as tunnel_mod
    from mcpcore.modules.tunnel import TunnelModule

    class Response:
        status = 503

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(tunnel_mod.net, "urlopen_robust",
                        lambda *_a, **_kw: Response())
    result = TunnelModule().public_smoke({
        "running": True,
        "public_url": "https://safe.example/mcp?key=secret",
    })
    assert result["mcp_reachable"] is False
    assert result["ok"] is False


def test_negotiate_protocol_version():
    """desteklenen surum echo; desteklenmeyen/eksik -> sunucu surumu."""
    from mcpcore.modules.gateway import (PROTOCOL_VERSION,
                                         SUPPORTED_PROTOCOL_VERSIONS,
                                         negotiate_protocol_version)

    assert PROTOCOL_VERSION in SUPPORTED_PROTOCOL_VERSIONS
    assert negotiate_protocol_version("2025-03-26") == "2025-03-26"
    assert negotiate_protocol_version("2099-01-01") == PROTOCOL_VERSION
    assert negotiate_protocol_version(None) == PROTOCOL_VERSION
    assert negotiate_protocol_version("") == PROTOCOL_VERSION


def test_semver_ordering():
    """SemVer siralama — pre-release < release, build metadata yok sayilir."""
    from mcpcore.modules.sources import _ver

    assert _ver("1.2.3") > _ver("1.2.2")
    assert _ver("1.2.3") > _ver("1.2.3-beta")     # release > prerelease
    assert _ver("1.2.3-rc.2") > _ver("1.2.3-rc.1")
    assert _ver("1.2.3-beta") > _ver("1.2.3-alpha")
    assert _ver("1.2.3+build5") == _ver("1.2.3+build9")  # build metadata yok sayilir
    assert _ver("v1.2.3") == _ver("1.2.3")          # v oneki
    assert _ver("1.2") < _ver("1.2.1")              # eksik parca 0
    assert _ver("2.0.0") > _ver("1.9.9")
    # pre-release sayisal < alfasayisal
    assert _ver("1.0.0-1") < _ver("1.0.0-alpha")
    assert _ver("0.0.1a5") > _ver("0.0.1a4")
    assert _ver("1.0rc2") > _ver("1.0rc1")
    assert _ver("1.0.dev2") < _ver("1.0a1") < _ver("1.0")
    assert _ver("1.0.post1") > _ver("1.0")


def test_json_capped_bounded():
    """kucuk payload aynen, buyuk payload sinirli+gecerli JSON."""
    import json as _json

    from mcpcore.modules.state import _json_capped

    small = {"a": 1, "b": "kisa"}
    assert _json.loads(_json_capped(small)) == small

    # buyuk string -> kisaltildi sarmalayici, gecerli JSON
    big = {"data": "x" * 200000}
    out = _json.loads(_json_capped(big, cap=1000))
    assert out.get("_kisaltildi") is True
    assert "onizleme" in out

    # buyuk liste -> gecerli JSON, cap'i asmaz
    biglist = {"items": list(range(100000))}
    s = _json_capped(biglist, cap=2000)
    assert len(s) <= 3000   # sarmalayici + onizleme cap'le sinirli
    assert _json.loads(s)   # gecerli JSON


def test_preflight_docker_daemon():
    """docker recipe + daemon kapali -> kurulum bloklanir."""
    from mcpcore.modules.installer import evaluate_preflight

    base = dict(runtime_installed={"docker": True}, has_executable=lambda c: True,
                current_os="linux", current_arch="x64")
    # daemon kapali -> bloklar
    r = evaluate_preflight({"type": "docker"}, docker_daemon_running=False, **base)
    assert r["can_install"] is False
    assert any(m["type"] == "docker_daemon" for m in r["manual_actions"])
    # daemon acik -> bloklamaz
    r2 = evaluate_preflight({"type": "docker"}, docker_daemon_running=True, **base)
    assert r2["can_install"] is True
    # None (kontrol atlandi) -> bloklamaz
    r3 = evaluate_preflight({"type": "docker"}, **base)
    assert r3["can_install"] is True
    # docker olmayan recipe etkilenmez
    r4 = evaluate_preflight({"type": "pip"}, docker_daemon_running=False, **base)
    assert r4["can_install"] is True


def test_stored_browser_mode_reads_setting(temp_home):
    """Kayitli tarayici secimi DB'den okunur (run.stored_browser_mode)."""
    from mcpcore.modules.state import StateModule
    import run

    async def setup():
        st = StateModule()
        await st.start()
        st.set("settings", "browser_mode", "firefox-browser")
        await st.stop()

    assert run.stored_browser_mode() is None      # henuz ayar yok / DB yok
    asyncio.run(setup())
    assert run.stored_browser_mode() == "firefox-browser"


def test_single_instance_guard(tmp_path):
    """atomik tek-instance guard — ikinci acquire False,
    release sonrasi tekrar alinabilir (race yok)."""
    from mcpcore.desktop.single_instance import SingleInstanceGuard

    lf = tmp_path / "singleton.lock"
    g1 = SingleInstanceGuard(name="MCPCoreUnitTest", lock_file=lf)
    g2 = SingleInstanceGuard(name="MCPCoreUnitTest", lock_file=lf)
    assert g1.acquire() is True
    assert g2.acquire() is False
    assert g2.already_running() is True
    g1.release()
    assert g2.acquire() is True            # release sonrasi serbest
    g2.release()


def test_startup_decision_table():
    """baslangic karar tablosu (saf fonksiyon)."""
    from mcpcore.desktop.startup import decide_startup as d

    # open_dashboard_on_start=true -> pencere acilir
    r = d({"open_dashboard_on_start": True, "browser_mode": "native-webview"})
    assert r["show_window"] is True and r["mode"] == "native-webview"
    # open_dashboard_on_start=false -> tray'de kalir
    assert d({"open_dashboard_on_start": False})["show_window"] is False
    # start_minimized_to_tray=true, open_on_start'i GECERSIZ kilar
    r2 = d({"open_dashboard_on_start": True, "start_minimized_to_tray": True})
    assert r2["show_window"] is False and r2["reason"] == "start-minimized"
    # ilk acilis -> pencere DAIMA gosterilir (min_to_tray olsa bile)
    r3 = d({"start_minimized_to_tray": True}, first_run=True)
    assert r3["show_window"] is True and r3["reason"] == "first-run"
    # CLI --background (cli_open=False) -> pencere acilmaz
    assert d({"open_dashboard_on_start": True}, cli_open=False)["show_window"] \
        is False
    # ACIK kullanici acilisi (force_show): open_dashboard_on_start=false olsa
    # bile pencere acilir (cift tiklama / --open). Regresyon: aksi halde uygulama
    # yalniz tray'e acilip "acilmiyor" gibi gorunur.
    r4 = d({"open_dashboard_on_start": False}, force_show=True)
    assert r4["show_window"] is True and r4["reason"] == "explicit-open"
    # force_show, start_minimized_to_tray'i EZMEZ (kullanici tray tercihi korunur)
    r5 = d({"start_minimized_to_tray": True}, force_show=True)
    assert r5["show_window"] is False and r5["reason"] == "start-minimized"
    # force_show, cli_open=False (otostart) iken etkisiz
    assert d({}, cli_open=False, force_show=True)["show_window"] is False
    # restore_last_page tasinir
    assert d({"restore_last_page": True})["restore_page"] is True


def test_app_shell_fallback_and_ipc(monkeypatch):
    """Opsiyonel pywebview: bu ortamda pywebview yok -> AppShell fallback.
    native False; window_state mode 'browser-fallback'; show/open_in_browser
    tarayici fallback'ini cagirir. ipc register/get/clear calisir."""
    from mcpcore.desktop import app_shell as shell_mod
    from mcpcore.desktop import ipc

    opened = []
    monkeypatch.setattr(shell_mod, "open_dashboard_fallback",
                        lambda url, mode="default": opened.append((url, mode)) or True)
    # pywebview kurulu olsa bile bu testte native'i kapat (deterministik)
    monkeypatch.setattr(shell_mod.AppShell, "available", staticmethod(lambda: False))

    sh = shell_mod.AppShell("http://127.0.0.1:9/", title="T",
                            fallback_mode="edge-app")
    assert sh.native is False
    st = sh.window_state()
    assert st["mode"] == "browser-fallback"
    # start(show=True) fallback -> browser acilir
    assert sh.start(show=True) is False
    assert opened and opened[-1] == ("http://127.0.0.1:9/", "edge-app")
    # native-disi pencere kontrolu no-op/fallback
    sh.hide(); sh.focus(); sh.close_to_tray()   # patlamamali
    sh.show()                                   # fallback -> browser
    assert sh.open_in_browser("chrome-app") is True

    ipc.clear()
    assert ipc.get_app_shell() is None
    ipc.register_app_shell(sh)
    assert ipc.get_app_shell() is sh
    ipc.clear()
    assert ipc.get_app_shell() is None


def test_app_shell_open_external_only_http(monkeypatch):
    """harici link koprusu yalniz http(s)'yi sistem
    tarayicisinda acar; diger semalari (javascript:/file:) reddeder."""
    from mcpcore.desktop.app_shell import _ShellApi
    opened = []
    import mcpcore.desktop.app_shell as m
    monkeypatch.setattr(m.webbrowser, "open",
                        lambda u: opened.append(u) or True)
    assert _ShellApi.open_external("https://example.com") is True
    assert _ShellApi.open_external("http://example.com/x") is True
    assert _ShellApi.open_external("javascript:alert(1)") is False
    assert _ShellApi.open_external("file:///etc/passwd") is False
    assert _ShellApi.open_external("") is False
    assert opened == ["https://example.com", "http://example.com/x"]


def test_open_app_uses_own_profile_for_icon(tmp_path, monkeypatch):
    """EdgeView ikon fix: Edge/Chrome --app penceresi KENDI profiliyle acilir
    (--user-data-dir) -> tarayici altinda gruplanmaz, favicon dogru uygulama
    ikonu olur. Komutta --app + --user-data-dir bulunur."""
    from mcpcore.desktop import browser as b
    from pathlib import Path
    captured = {}

    class FakePopen:
        def __init__(self, args, **kw):
            captured["args"] = args

    monkeypatch.setattr(b.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(b, "_app_profile_dir", lambda: str(tmp_path / "prof"))
    assert b._open_app(Path("C:/x/msedge.exe"), "http://127.0.0.1:8787/") is True
    args = captured["args"]
    assert any(a.startswith("--app=") for a in args)
    assert any(a.startswith("--user-data-dir=") for a in args)
    # exe None -> profil/komut hic olusmadan False
    assert b._open_app(None, "http://x/") is False


def test_app_shell_apply_window_icon_safe_noop():
    """Pencere/icon yokken _apply_window_icon patlamamali (Win32 cagrisi gate'li,
    HWND yoksa sessizce doner). 64-bit handle truncation'a karsi wintypes."""
    from mcpcore.desktop.app_shell import AppShell
    sh = AppShell.__new__(AppShell)
    sh.icon_path = None
    sh._window = None
    sh.title = "MCP Core Personal Nonexistent Window XYZ"
    sh._apply_window_icon()                 # icon_path None -> erken donus
    assert sh._native_hwnd() == 0           # eslesen pencere yok -> 0


def test_browser_mode_native_webview_falls_back(monkeypatch):
    """native-webview modu browser.py'da fallback app-mode zincirine duser
    (native pencere app_shell'de yonetilir; browser.py yalniz fallback)."""
    from mcpcore.desktop import browser as b
    calls = []
    # edge/chrome KURULU DEGIL -> gercek _open_app(None) False doner; fallback
    # zinciri webbrowser.open'a kadar iner.
    monkeypatch.setattr(b, "_edge_path", lambda: None)
    monkeypatch.setattr(b, "_chrome_path", lambda: None)
    monkeypatch.setattr(b, "_firefox_path", lambda: None)
    monkeypatch.setattr(b, "_notify_opened", lambda url: None)
    monkeypatch.setattr(b.webbrowser, "open", lambda url: calls.append("web") or True)
    # native-webview browser.py'da varsayilan fallback zincirine duser ->
    # edge/chrome yok -> webbrowser.open
    assert b.open_dashboard("http://x/", "native-webview") is True
    assert "web" in calls


def test_tray_manager_uses_live_provider():
    """TrayManager provider'i HER cagrida okur; bos donerse sabit moda duser."""
    from mcpcore.modules.tray import TrayManager

    holder = ["edge-app"]
    tm = TrayManager("http://x/", browser_mode="default",
                     browser_mode_provider=lambda: holder[0])
    assert tm._current_mode() == "edge-app"
    holder[0] = "firefox-browser"
    assert tm._current_mode() == "firefox-browser"   # canli degisim
    holder[0] = ""
    assert tm._current_mode() == "default"           # bos -> sabit mod
    assert TrayManager("http://x/", browser_mode="chrome-app")._current_mode() \
        == "chrome-app"


def test_app_update_fetch_retry(monkeypatch):
    """Gecici ag hatasinda check tekrar dener; bozuk payload tekrar denemez."""
    from mcpcore.modules import app_update as au

    m = au.AppUpdateModule()
    monkeypatch.setattr(au.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("network down")
        return {"version": "9.9"}

    monkeypatch.setattr(m, "_fetch_latest", flaky)
    assert m._fetch_latest_with_retry(retries=2)["version"] == "9.9"
    assert calls["n"] == 3

    calls["n"] = 0

    def bad_payload():
        calls["n"] += 1
        raise ValueError("latest.json bozuk")

    monkeypatch.setattr(m, "_fetch_latest", bad_payload)
    with pytest.raises(ValueError):
        m._fetch_latest_with_retry(retries=2)
    assert calls["n"] == 1   # ValueError -> tekrar yok


def test_powershell_exe_resolution(monkeypatch):
    """_powershell_exe PATH + System32 fallback; hicbiri yoksa None."""
    import shutil

    from mcpcore.modules import app_update as au

    monkeypatch.setattr(au.os.path, "exists", lambda p: False)
    monkeypatch.setattr(
        shutil, "which",
        lambda n: r"C:\ps\powershell.exe" if "powershell" in n else None)
    assert au._powershell_exe() == r"C:\ps\powershell.exe"

    monkeypatch.setattr(shutil, "which", lambda n: None)
    monkeypatch.setattr(au.os.path, "exists", lambda p: True)
    assert au._powershell_exe()                      # System32 fallback
    monkeypatch.setattr(au.os.path, "exists", lambda p: False)
    assert au._powershell_exe() is None


def test_app_update_download_retry(monkeypatch, tmp_path):
    """Gecici ag hatasinda installer indirme tekrar dener (atomik -> guvenli)."""
    from mcpcore.modules import app_update as au

    m = au.AppUpdateModule()
    monkeypatch.setattr(au.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def flaky_download(url, target, timeout=0, max_bytes=None):
        calls["n"] += 1
        if calls["n"] < 2:
            raise OSError("connection reset")
        Path(target).write_text("ok", encoding="utf-8")

    monkeypatch.setattr(au, "download", flaky_download)
    target = tmp_path / "setup.exe"
    m._download_with_retry("http://x/setup.exe", target, retries=2)
    assert calls["n"] == 2
    assert target.exists()


# ============================================================ WebView2 native shell
# Bu testler statik kaynak-sozlesmesidir (canli .NET/WebView2 ortami gerektirmez):
# Python tarafi (desktop_mode, desktop endpointleri, UI sadelestirme, ikon) ve .NET shell proje dosyalarinin varligini dogrular.

def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_desktop_mode_backend_flag_wired():
    """run.py: --desktop-mode CLI argumani + main() desktop_mode parametresi +
    native pencere yolunun bu modda devre disi olmasi."""
    src = (_repo_root() / "run.py").read_text(encoding="utf-8")
    assert '"--desktop-mode"' in src
    assert "desktop_mode: bool = False" in src
    assert "desktop_mode=args.desktop_mode" in src
    # use_native desktop_mode'da kapali olmali (tarayici/pywebview acilmaz).
    assert "and not args.desktop_mode" in src


def test_gateway_desktop_shell_endpoints_present():
    """Gateway desktop shell endpointleri: settings/shutdown/logs/open."""
    src = (_repo_root() / "mcpcore" / "modules" / "gateway.py").read_text(
        encoding="utf-8")
    assert '"/api/desktop/settings"' in src
    assert '"/api/desktop/shutdown"' in src
    assert '"/api/desktop/logs/open"' in src
    # settings payload WebView2 shell anahtarlarini icermeli.
    assert '"desktop_shell": "webview2"' in src
    assert '"language": normalize(s.get("language", "tr"))' in src
    assert '"close_to_tray"' in src
    assert '"desktop_token": os.environ.get("MCPCORE_DESKTOP_TOKEN", "")' in src


def test_gateway_long_tool_alias_is_bounded_deterministic_and_collision_resistant():
    from mcpcore.modules.gateway import MCP_TOOL_NAME_MAX, _short_tool_name

    first = "mcp/" + "a" * 100
    second = "mcp/" + "a" * 99 + "b"
    alias = _short_tool_name(first)
    assert alias == _short_tool_name(first)
    assert alias != _short_tool_name(second)
    assert len(alias) <= MCP_TOOL_NAME_MAX
    assert alias.rsplit("_", 1)[-1].isalnum()
    assert len(alias.rsplit("_", 1)[-1]) == 16


def test_gateway_large_catalog_keeps_all_237_tools_and_core_fallbacks():
    """UI'daki 237 canli tool, gateway tools/list snapshot'inda kaybolmaz.

    Limit uygulayan AI istemcileri icin katalog/dispatch araclari listenin
    basinda kalir ve katalog aramasi tam sayiyi deterministik raporlar.
    """
    from mcpcore.modules.gateway import (
        GatewayModule, _CATALOG_TOOL_NAME, _DISPATCH_TOOL_NAME)

    class Runtime:
        tool_catalog_revision = 7

        @staticmethod
        def active_tool_count():
            return 237

        @staticmethod
        def all_tools():
            return [{
                "name": f"mcp-{i % 11}__tool-{i}",
                "description": (
                    f"[mcp-{i % 11}] "
                    + ("[Power-Boost: test] " if i >= 186 else "")
                    + f"Tool number {i}"
                ),
                "inputSchema": {"type": "object", "properties": {
                    "value": {"type": "string"}}},
                "_mcp": f"mcp-{i % 11}", "_tool": f"tool-{i}",
                "_power_boost": i >= 186,
            } for i in range(237)]

    gateway = GatewayModule()
    tools, aliases = gateway._runtime_tool_snapshot(Runtime())
    assert len(tools) == 237
    assert len({tool["name"] for tool in tools}) == 237
    assert all(len(tool["name"]) <= 64 for tool in tools)
    assert [tool["name"] for tool in tools[:51]] == [
        f"mcp-{i % 11}__tool-{i}" for i in range(186, 237)]
    assert all("_power_boost" not in tool for tool in tools)
    assert gateway._catalog_power_boost_count == 51
    assert len(aliases) == 0

    result = gateway._catalog_tool_result(Runtime(), {
        "query": "number 236", "limit": 10})
    payload = result["structuredContent"]
    assert payload["catalog_total"] == 237
    assert payload["power_boost_total"] == 51
    assert payload["match_total"] == 1
    assert payload["tools"][0]["name"] == "mcp-5__tool-236"
    assert [_CATALOG_TOOL_NAME, _DISPATCH_TOOL_NAME] == [
        tool["name"] for tool in __import__(
            "mcpcore.modules.gateway", fromlist=["_CORE_CATALOG_TOOLS"]
        )._CORE_CATALOG_TOOLS]


def test_power_boost_launcher_prefers_installed_build(tmp_path, monkeypatch):
    from mcpcore.modules import gateway as gateway_module

    installed = tmp_path / "installed"
    installed.mkdir()
    executable = installed / "MCP-Power-Boost.exe"
    executable.write_bytes(b"MZ")
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(installed))

    launched = {}

    class Process:
        pid = 42

    def fake_popen(command, **kwargs):
        launched["command"] = command
        launched.update(kwargs)
        return Process()

    monkeypatch.setattr(gateway_module.subprocess, "Popen", fake_popen)
    assert gateway_module._power_boost_executable() == executable
    result = gateway_module._launch_power_boost()
    assert result["ok"] is True
    assert result["pid"] == 42
    assert launched["command"] == [str(executable)]
    assert launched["cwd"] == str(installed)


def test_gateway_dispatch_reaches_tool_hidden_by_client_limit():
    """Generic dispatcher katalogdaki dogrudan gorunmeyen araci cagirir."""
    from types import SimpleNamespace

    from mcpcore.modules.gateway import GatewayModule, _DISPATCH_TOOL_NAME

    class Runtime:
        tool_catalog_revision = 1

        def __init__(self):
            self.client = SimpleNamespace(alive=True)
            self._running = {"mcp": SimpleNamespace(
                client=self.client,
                tool_index={"hidden": {"name": "hidden",
                    "description": "hidden op",
                    "inputSchema": {"type": "object", "properties": {}}}},
            )}
            self.called = None

        def all_tools(self):
            return [{"name": "mcp__hidden", "description": "[mcp] hidden",
                     "inputSchema": {"type": "object", "properties": {}},
                     "_mcp": "mcp", "_tool": "hidden"}]

        def active_tool_count(self):
            return 1

        def is_running(self, _mcp):
            return True

        async def call_tool(self, mcp, tool, arguments, *, metrics=None):
            self.called = (mcp, tool, arguments)
            if metrics is not None:
                metrics["queue_wait_ms"] = 0
            return {"content": [{"type": "text", "text": "ok"}]}

    class State:
        def get(self, _ns, _key, default=None):
            return default

        def begin_tool_call(self, **_kwargs):
            return 1

        def finish_tool_call(self, *_args, **_kwargs):
            pass

        def record_tool_call(self, **_kwargs):
            return 1

    class Bus:
        def publish_nowait(self, *_args, **_kwargs):
            pass

    runtime, state = Runtime(), State()
    gateway = GatewayModule()
    gateway.kernel = SimpleNamespace(
        bus=Bus(),
        get_module=lambda name, _kind: runtime if name == "runtime" else state,
    )

    async def run():
        result = await gateway._proxy_tool_call("", {"params": {
            "name": _DISPATCH_TOOL_NAME,
            "arguments": {"name": "mcp__hidden", "arguments": {"x": 1}},
        }})
        assert result["content"][0]["text"] == "ok"
        assert runtime.called == ("mcp", "hidden", {"x": 1})

    asyncio.run(run())


def test_gateway_routes_jsonrpc_invocation_from_connector_suffix():
    """Kesif /mcp'den, invocation proxy suffix'inden gelse de 404 olmaz."""
    from types import SimpleNamespace

    from mcpcore.modules.gateway import GatewayModule

    class Runtime:
        tool_catalog_revision = 1

        def __init__(self):
            client = SimpleNamespace(alive=True)
            self._running = {"playwright": SimpleNamespace(
                client=client,
                tool_index={"browser_tabs": {
                    "name": "browser_tabs",
                    "inputSchema": {"type": "object", "properties": {}},
                }},
            )}
            self.called = None

        def all_tools(self):
            return [{
                "name": "playwright__browser_tabs",
                "inputSchema": {"type": "object", "properties": {}},
                "_mcp": "playwright", "_tool": "browser_tabs",
            }]

        def active_tool_count(self):
            return 1

        def is_running(self, _mcp):
            return True

        async def call_tool(self, mcp, tool, arguments, *, metrics=None):
            self.called = (mcp, tool, arguments)
            if metrics is not None:
                metrics["queue_wait_ms"] = 0
            return {"content": [{"type": "text", "text": "tabs"}]}

    class State:
        def get(self, _ns, _key, default=None):
            return default

        def begin_tool_call(self, **_kwargs):
            return 1

        def finish_tool_call(self, *_args, **_kwargs):
            pass

        def record_tool_call(self, **_kwargs):
            return 1

    class Bus:
        def publish_nowait(self, *_args, **_kwargs):
            pass

    runtime, state = Runtime(), State()
    gateway = GatewayModule()
    gateway.kernel = SimpleNamespace(
        bus=Bus(),
        get_module=lambda name, _kind: runtime if name == "runtime" else state,
    )

    async def run():
        connector_path = "/connector/netas/playwright/browser_tabs"
        body = json.dumps({
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {
                "name": "playwright__browser_tabs",
                "arguments": {"action": "list"},
            },
        }).encode()
        response = await gateway._route(
            "POST", connector_path, {"host": "localhost:8787"}, body)
        assert response.startswith(b"HTTP/1.1 200 OK")
        payload = json.loads(response.split(b"\r\n\r\n", 1)[1])
        assert payload["result"]["content"][0]["text"] == "tabs"
        assert runtime.called == (
            "playwright", "browser_tabs", {"action": "list"})
        assert connector_path in gateway._mcp_compat_paths

        ordinary = await gateway._route(
            "POST", "/not-an-mcp-route", {"host": "localhost:8787"},
            b'{"ordinary":true}')
        assert ordinary.startswith(b"HTTP/1.1 404 Not Found")

    asyncio.run(run())


def test_mcp_notification_stream_pushes_tool_list_changed():
    """listChanged=True ilani gercek SSE bildirimiyle desteklenir."""
    from types import SimpleNamespace

    from mcpcore.events import EventBus
    from mcpcore.modules.gateway import GatewayModule

    class FakeWriter:
        def __init__(self):
            self.chunks = []

        def write(self, data):
            self.chunks.append(data)

        async def drain(self):
            pass

    async def run():
        bus = EventBus()
        await bus.start()
        gateway = GatewayModule()
        gateway.kernel = SimpleNamespace(bus=bus)
        writer = FakeWriter()
        task = asyncio.create_task(
            gateway._stream_mcp_notifications(writer, "session-1"))
        await asyncio.sleep(0.03)
        await bus.publish("mcp.discovered", {"id": "mcp", "count": 237})
        for _ in range(50):
            await asyncio.sleep(0.01)
            if b"notifications/tools/list_changed" in b"".join(writer.chunks):
                break
        wire = b"".join(writer.chunks)
        assert b"text/event-stream" in wire
        assert b"Mcp-Session-Id: session-1" in wire
        assert b"notifications/tools/list_changed" in wire
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await bus.stop()

    asyncio.run(run())


def test_http_tool_calls_use_parallel_keepalive_pool(monkeypatch):
    """HTTP concurrency limiti tek _conn_lock yuzunden serilestirilmez."""
    import threading
    import time as _time

    from mcpcore.modules.runtime import HttpClient

    client = HttpClient("http", "http://localhost/mcp", {}, persistent=True)
    active = 0
    peak = 0
    slots = set()
    lock = threading.Lock()

    def fake_tool_post(_msg, _timeout, slot):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            slots.add(slot)
        _time.sleep(0.05)
        with lock:
            active -= 1
        return {"result": {"ok": True}}

    monkeypatch.setattr(client, "_post_keepalive_tool", fake_tool_post)

    async def run():
        replies = await asyncio.gather(*(
            client._send({"jsonrpc": "2.0", "id": i,
                          "method": "tools/call"}, "tools/call", 2)
            for i in range(4)))
        assert all(reply["result"]["ok"] for reply in replies)

    asyncio.run(run())
    assert peak >= 2
    assert len(slots) >= 2


def test_cancelled_http_tool_keeps_slot_until_worker_finishes(monkeypatch):
    """Iptal, calisan to_thread bitmeden keep-alive slotunu tekrar kullandirmamali."""
    import threading

    from mcpcore.modules.runtime import HttpClient

    client = HttpClient("http", "http://localhost/mcp", {}, persistent=True)
    client._tool_pool_size = 1
    client._tool_conns = [None]
    client._tool_slots = None
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def blocking_tool_post(_msg, _timeout, slot):
        calls.append(slot)
        started.set()
        assert release.wait(2)
        return {"result": {"ok": True}}

    monkeypatch.setattr(client, "_post_keepalive_tool", blocking_tool_post)

    async def run():
        first = asyncio.create_task(client._send(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call"},
            "tools/call", 2))
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.005)
        assert started.is_set()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first

        second = asyncio.create_task(client._send(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call"},
            "tools/call", 2))
        await asyncio.sleep(0.05)
        assert calls == [0]
        release.set()
        assert (await asyncio.wait_for(second, 1))["result"]["ok"]

    asyncio.run(run())
    assert calls == [0, 0]


def test_cancelled_http_request_keeps_connection_lock(monkeypatch):
    """Genel keep-alive worker'i surerken iptal kilidi erken birakmamali."""
    import threading

    from mcpcore.modules.runtime import HttpClient

    client = HttpClient("http", "http://localhost/mcp", {}, persistent=True)
    started = threading.Event()
    release = threading.Event()
    calls = 0

    def blocking_post(_msg, _timeout):
        nonlocal calls
        calls += 1
        started.set()
        assert release.wait(2)
        return {"result": {"ok": True}}

    monkeypatch.setattr(client, "_post_keepalive", blocking_post)

    async def run():
        first = asyncio.create_task(client._send(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            "tools/list", 2))
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.005)
        assert started.is_set()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first

        second = asyncio.create_task(client._send(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            "tools/list", 2))
        await asyncio.sleep(0.05)
        assert calls == 1
        release.set()
        assert (await asyncio.wait_for(second, 1))["result"]["ok"]

    asyncio.run(run())
    assert calls == 2


def test_http_tool_404_is_reported_and_never_retried(monkeypatch):
    """HTTP yaniti alinan yan etkili tools/call fallback'te tekrarlanmaz."""
    from mcpcore.modules.runtime import HttpClient, McpError

    class Response:
        status = 404
        reason = "Not Found"

        @staticmethod
        def getheader(_name):
            return None

        @staticmethod
        def read():
            return b"Resource not found"

    class Connection:
        def __init__(self):
            self.sock = self
            self.requests = 0

        def connect(self):
            pass

        def settimeout(self, _timeout):
            pass

        def request(self, *_args, **_kwargs):
            self.requests += 1

        def getresponse(self):
            return Response()

        def close(self):
            pass

    client = HttpClient(
        "remote-playwright",
        "https://example.invalid/wrong-route?key=do-not-leak",
        {}, persistent=True)
    connection = Connection()
    fallback_calls = 0
    monkeypatch.setattr(client, "_new_conn", lambda _timeout: connection)

    def fallback(_msg, _timeout):
        nonlocal fallback_calls
        fallback_calls += 1
        return {}

    monkeypatch.setattr(client, "_post", fallback)

    async def run():
        with pytest.raises(McpError, match="HTTP 404") as error:
            await client._send({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "browser_tabs", "arguments": {}},
            }, "tools/call", 2)
        detail = str(error.value)
        assert "example.invalid/wrong-route" in detail
        assert "Resource not found" in detail
        assert "do-not-leak" not in detail

    asyncio.run(run())
    assert connection.requests == 1
    assert fallback_calls == 0


def test_http_tool_transport_failure_is_never_retried(monkeypatch):
    """Yanit oncesi kopmada sonuc belirsizdir; yan etkili tool yinelenmemeli."""
    from mcpcore.modules.runtime import HttpClient, McpError

    client = HttpClient(
        "remote", "https://example.invalid/mcp", {}, persistent=True)
    pool_calls = 0
    fallback_calls = 0

    def broken_pool(_msg, _timeout, _slot):
        nonlocal pool_calls
        pool_calls += 1
        raise ConnectionResetError("connection reset after send")

    def fallback(_msg, _timeout):
        nonlocal fallback_calls
        fallback_calls += 1
        return {"result": {}}

    monkeypatch.setattr(client, "_post_keepalive_tool", broken_pool)
    monkeypatch.setattr(client, "_post", fallback)

    async def run():
        with pytest.raises(McpError, match="remote"):
            await client._send({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            }, "tools/call", 2)

    asyncio.run(run())
    assert pool_calls == 1
    assert fallback_calls == 0


def test_tool_calls_ui_reconciles_sse_without_database_refetch():
    src = (_repo_root() / "mcpcore" / "web" / "static" / "js" /
           "app.js").read_text(encoding="utf-8")
    handler = src.split("callsStream.onmessage = event =>", 1)[1].split(
        "};\n}", 1)[0]
    assert "applyLiveToolCall(JSON.parse(event.data))" in handler
    assert 'api("/api/overview")' not in handler
    assert 'api("/api/tools")' not in handler


def test_dashboard_browser_mode_ui_removed():
    """tarayici modu secici UI'dan kalkti; masaustu penceresi ayari
    (close_to_tray) geldi; eski yardimci fonksiyonlar silindi."""
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    assert "browserPicker(" not in DASHBOARD_HTML
    assert "function setBrowserMode" not in DASHBOARD_HTML
    assert "v2_browser" not in DASHBOARD_HTML
    assert "v2_close_tray" in DASHBOARD_HTML
    assert "close_to_tray:" in DASHBOARD_HTML


def test_dotnet_shell_project_files_exist():
    """desktop-shell WPF WebView2 projesi dosyalari."""
    shell = _repo_root() / "desktop-shell"
    required = [
        "McpCorePersonal.Desktop.csproj",
        "App.xaml", "App.xaml.cs",
        "MainWindow.xaml", "MainWindow.xaml.cs",
        "TrayService.cs", "SingleInstanceService.cs",
        "PythonBackendService.cs", "WebViewSecurityService.cs",
        "AppConfig.cs", "appsettings.json", "AppIcon.ico",
    ]
    missing = [name for name in required if not (shell / name).exists()]
    assert not missing, f"eksik shell dosyalari: {missing}"


def test_dotnet_shell_security_contract():
    """WebView2 guvenlik ayarlari + allowlist host komutlari."""
    src = (_repo_root() / "desktop-shell" / "WebViewSecurityService.cs").read_text(
        encoding="utf-8")
    assert "AreDefaultContextMenusEnabled = false" in src
    assert "AreBrowserAcceleratorKeysEnabled = false" in src
    assert "IsAllowedLocalDashboardUri" in src
    assert "SetDashboardOrigin" in src
    assert "e.Source" in src
    assert "uri.Port == _dashboardOrigin.Port" in src
    for cmd in ("window.show", "window.hide", "window.focus",
                "app.quit", "logs.open", "external.open"):
        assert cmd in src


def test_dotnet_single_instance_names():
    r"""named mutex Local\MCPCorePersonal + named pipe CurrentUser."""
    cfg = json.loads(
        (_repo_root() / "desktop-shell" / "appsettings.json").read_text(
            encoding="utf-8"))
    si = cfg["SingleInstance"]
    assert si["MutexName"] == r"Local\MCPCorePersonal"
    assert si["PipeName"] == "MCPCorePersonal.CurrentUser"


def test_generate_icons_requires_appicon():
    """ikon pipeline desktop-shell/AppIcon.ico'yu zorunlu sayar."""
    import scripts.generate_icons as gi

    assert gi.DESKTOP_SHELL_ICON in gi.REQUIRED


def test_installer_checks_webview2_runtime():
    """installer WebView2 Runtime kontrolu + bootstrapper kurulumu.

    Not: 'ensure' mantigi son installer refactorunde ayri fonksiyondan
    wpReady (gorunur indirme sayfasi) icine tasindi; burada FONKSIYON ADI
    degil DAVRANIS dogrulanir (kontrol + indir + sessiz kur + hata uyarisi)."""
    src = (_repo_root() / "installer" / "MCP-CORE-Personal.iss").read_text(
        encoding="utf-8")
    assert "IsWebView2RuntimeInstalled" in src       # runtime kurulu mu?
    assert "WebView2BootstrapperUrl" in src           # bootstrapper indirme
    assert "needWv2" in src                            # kurulu degilse indir/kur
    assert "WebView2InstallFail" in src                # kurulum hatasi guvencesi


# ------------------------------------------- stdio: asili kalan tool cagrilari
#: initialize'a cevap verip SONRA istemciye ping SORAN alt MCP; ping yaniti
#: gelmeden tool sonucunu uretmez (gercek sunucularin yaptigi gibi).
_CHILD_PINGS_CLIENT = r"""
import sys, json
def send(o): sys.stdout.write(json.dumps(o) + chr(10)); sys.stdout.flush()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    m = json.loads(line)
    if m.get("method") == "initialize":
        send({"jsonrpc": "2.0", "id": m["id"], "result": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "serverInfo": {"name": "p", "version": "1"}}})
    elif m.get("method") == "tools/call":
        send({"jsonrpc": "2.0", "id": 9001, "method": "ping", "params": {}})
        pending = m["id"]
        for reply in sys.stdin:
            reply = reply.strip()
            if not reply:
                continue
            if json.loads(reply).get("id") == 9001:
                send({"jsonrpc": "2.0", "id": pending, "result": {
                    "content": [{"type": "text", "text": "ok"}]}})
                break
"""

#: initialize'dan SONRA stdin'i okumayi tamamen birakan alt MCP (asili
#: handler / dolu boru tamponu senaryosu).
_CHILD_STOPS_READING = r"""
import sys, json, time
line = sys.stdin.readline()
m = json.loads(line)
sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "serverInfo": {"name": "x", "version": "1"}}}) + chr(10))
sys.stdout.flush()
time.sleep(120)
"""


def test_stdio_answers_peer_request_instead_of_hanging(tmp_path):
    """Alt MCP istemciye istek (ping) yollarsa YANIT almali.

    Yanitsiz birakilinca sunucu bekler ve tool cagrisi TOOL_CALL_TIMEOUT'a
    (300 sn) kadar asili kalirdi."""
    from mcpcore.modules.runtime import StdioClient

    async def run():
        client = StdioClient(
            "ping-eden", [sys.executable, "-u", "-c", _CHILD_PINGS_CLIENT],
            {}, tmp_path / "runtime.log", initialize_timeout_s=10)
        await client.open()
        try:
            result = await client.request(
                "tools/call", {"name": "t", "arguments": {}}, timeout=10)
        finally:
            await client.close()
        assert result["content"][0]["text"] == "ok"

    asyncio.run(run())


def test_stdio_request_times_out_when_child_stops_reading(tmp_path):
    """stdin'i okumayan alt MCP'de drain() sonsuza kadar bekliyordu.

    write+drain de zaman asimi KAPSAMINDA: cagri asili kalmak yerine
    verilen surede McpError ile donmeli."""
    from mcpcore.modules.runtime import McpError, StdioClient

    async def run():
        client = StdioClient(
            "stdin-okumayan", [sys.executable, "-u", "-c",
                               _CHILD_STOPS_READING],
            {}, tmp_path / "runtime.log", initialize_timeout_s=10)
        await client.open()
        # boru tamponunu tasiracak kadar buyuk govde -> drain bloklar
        payload = {"name": "t", "arguments": {"blob": "x" * (8 * 1024 * 1024)}}
        try:
            with pytest.raises(McpError, match="yanit vermedi|did not respond"):
                await asyncio.wait_for(
                    client.request("tools/call", payload, timeout=2),
                    timeout=20)
        finally:
            await client.close()

    asyncio.run(run())


# --------------------------------------------- tool cagri yolu: ozet maliyeti
def test_json_summary_is_bounded_for_huge_arguments():
    """Arguman ozeti girdi BOYUTUNDAN BAGIMSIZ maliyette olmali.

    Eskiden json.dumps(arguments)[:500] MB'larca argumani tam serilestirip
    neredeyse hepsini atiyordu; bu maliyet tool RPC'sinden ONCE, yanit
    yolunda oduneniyordu (5 MB icin ~12 ms)."""
    import time

    from mcpcore.modules.gateway import _json_summary

    huge = {"path": "a.txt", "content": "x" * (5 * 1024 * 1024)}
    started = time.perf_counter()
    summary = _json_summary(huge, 500)
    elapsed_ms = (time.perf_counter() - started) * 1000

    assert len(summary) <= 500
    assert '"path": "a.txt"' in summary
    # Tam serilestirme ~12 ms; sinirli ozet mikrosaniyeler surer. Marj
    # yavas/yuklu CI makinelerini tolere eder, buyuklugu sabitler.
    assert elapsed_ms < 2, f"ozet cikarma cok pahali: {elapsed_ms:.2f} ms"


def test_json_summary_bounds_wide_and_deep_structures():
    """Genis/derin arguman agaci ozet ugruna CPU yakmamali (dugum butcesi)."""
    import time

    from mcpcore.modules.gateway import _json_summary

    wide = {f"k{i}": "v" * 200 for i in range(20000)}
    deep: dict = {"leaf": "son"}
    for _ in range(50):
        deep = {"nested": deep}

    started = time.perf_counter()
    assert len(_json_summary(wide, 500)) <= 500
    assert len(_json_summary(deep, 500)) <= 500
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms < 5, f"ozet cikarma cok pahali: {elapsed_ms:.2f} ms"


def test_json_summary_survives_unserializable_arguments():
    """JSON'a cevrilemeyen arguman ozeti COKMEMELI (cagri yolu kirilmasin)."""
    from mcpcore.modules.gateway import _json_summary

    summary = _json_summary({"f": object()}, 120)
    assert summary and len(summary) <= 120
