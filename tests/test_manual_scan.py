"""Manual MCP scan-first installation contract."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mcpcore.kernel import Kernel
from mcpcore.modules.installer import (
    InstallerModule,
    _resolve_manual_templates,
    apply_runtime_plan_to_preflight,
    runtime_plan_for_recipe,
)
from mcpcore.modules.runtime import RuntimeModule
from mcpcore.modules.runtimes import RuntimesModule
from mcpcore.modules.sources import (
    InstallRecipe,
    SourcesModule,
    _PinnedHTTPSConnection,
    _public_https_url,
    extract_fields_from_placeholders,
    recipe_matches_manual_input,
    resolve_server_json,
)
from mcpcore.modules.state import StateModule


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_placeholder_scan_is_conservative_and_marks_secrets():
    recipe = InstallRecipe(
        "http",
        url="https://{tenant_id}.example.test/mcp",
        env={"Authorization": "Bearer ${API_TOKEN}"},
    )
    fields = {field["key"]: field
              for field in extract_fields_from_placeholders(recipe)}
    assert set(fields) == {"tenant_id", "API_TOKEN"}
    assert fields["API_TOKEN"]["secret"] is True
    assert fields["API_TOKEN"]["kind"] == "env"
    assert fields["tenant_id"]["kind"] == "template"
    assert fields["tenant_id"]["required"] is True


def test_server_json_remote_variables_and_headers_are_fields():
    recipe, _warnings = resolve_server_json({
        "name": "example/remote",
        "remotes": [{
            "url": "https://{tenant}.example.test/mcp",
            "headers": [{"name": "Authorization", "isRequired": True}],
            "variables": [{"name": "tenant", "isRequired": True}],
        }],
    })
    assert recipe is not None
    fields = {field["key"]: field for field in recipe.config_fields}
    assert fields["Authorization"]["required"] is True
    assert fields["Authorization"]["secret"] is True
    assert fields["tenant"]["required"] is True


def test_server_json_is_sufficient_without_duplicate_manual_command(temp_home):
    async def run() -> None:
        kernel = _kernel()
        await kernel.start()
        try:
            sources = kernel.get_module("sources", SourcesModule)
            resolved = await sources.resolve_manual({
                "name": "Metadata Only",
                "type": "stdio",
                "server_json": {
                    "mcpServers": {"toy": {
                        "command": sys.executable,
                        "args": ["-m", "example_server"],
                    }},
                },
            })
            assert resolved["matched_source"] == "server_json"
            assert resolved["recipe"].command == [sys.executable]
            assert resolved["recipe"].args == ["-m", "example_server"]
        finally:
            await kernel.stop()

    asyncio.run(run())


def test_server_json_url_rejects_non_https_and_local_hosts(monkeypatch):
    with pytest.raises(ValueError, match="HTTPS"):
        _public_https_url("http://example.test/server.json")
    with pytest.raises(ValueError, match="Yerel"):
        _public_https_url("https://localhost/server.json")

    monkeypatch.setattr(
        "mcpcore.modules.sources.socket.getaddrinfo",
        lambda *_args, **_kwargs: [
            (2, 1, 6, "", ("93.184.216.34", 443)),
        ],
    )
    assert (_public_https_url("https://example.test/server.json")
            == "https://example.test/server.json")


def test_server_json_tls_connection_pins_vetted_ip_but_keeps_hostname(monkeypatch):
    calls = {}

    class Raw:
        def close(self):
            calls["closed"] = True

    class Context:
        def wrap_socket(self, raw, *, server_hostname):
            calls["raw"] = raw
            calls["server_hostname"] = server_hostname
            return object()

    def connect(address, timeout, source_address):
        calls["address"] = address
        calls["timeout"] = timeout
        calls["source_address"] = source_address
        return Raw()

    monkeypatch.setattr("mcpcore.modules.sources.socket.create_connection", connect)
    connection = _PinnedHTTPSConnection(
        "metadata.example.test", "93.184.216.34", 443,
        timeout=4, context=Context())
    connection.connect()
    assert calls["address"] == ("93.184.216.34", 443)
    assert calls["server_hostname"] == "metadata.example.test"


def test_manual_metadata_match_requires_exact_execution_identity():
    assert recipe_matches_manual_input(
        InstallRecipe("npx", package="example@2.0.0"),
        {"type": "npx", "package": "example@1.0.0"},
    )
    assert not recipe_matches_manual_input(
        InstallRecipe("pip", package="example"),
        {"type": "npx", "package": "example"},
    )
    assert not recipe_matches_manual_input(
        InstallRecipe("stdio", command=["python", "-m", "trusted"]),
        {"type": "stdio", "command": ["python", "-m", "other"]},
    )


def test_manual_templates_substitute_nested_url_command_and_docker_values():
    recipe = {
        "url": "https://{tenant}.example.test/${route}",
        "command": ["tool", "--token", "<TOKEN>"],
        "docker": {"volumes": ["__DATA_DIR__:/data"]},
    }
    resolved = _resolve_manual_templates(recipe, {
        "tenant": "acme", "route": "mcp", "TOKEN": "secret",
        "DATA_DIR": "C:/Data",
    })
    assert resolved["url"] == "https://acme.example.test/mcp"
    assert resolved["command"][-1] == "secret"
    assert resolved["docker"]["volumes"] == ["C:/Data:/data"]


def test_template_only_fields_never_become_environment_or_http_headers():
    from mcpcore.modules.installer import apply_field_values

    fields = extract_fields_from_placeholders(InstallRecipe(
        "http", url="https://{tenant}.example.test/${route}"))
    env, args, config, cwd = apply_field_values(
        fields, {"tenant": "acme", "route": "mcp"})
    assert env == {}
    assert args == []
    assert config == {}
    assert cwd is None


def test_type_implied_runtime_is_an_actionable_preflight_requirement():
    for recipe_type, runtime, auto_installable in (
        ("npx", "node", True),
        ("pip", "python", True),
        ("docker", "docker", False),
    ):
        plan = runtime_plan_for_recipe(
            {"type": recipe_type},
            {"node": False, "python": False, "docker": False},
        )
        result = apply_runtime_plan_to_preflight({
            "missing": [], "auto_installable": [], "manual_actions": [],
            "can_install": True,
        }, plan)
        assert any(item.get("runtime") == runtime
                   for item in result["missing"])
        bucket = "auto_installable" if auto_installable else "manual_actions"
        assert any(item.get("runtime") == runtime
                   for item in result[bucket])
        assert result["can_install"] is auto_installable


def _kernel() -> Kernel:
    return (Kernel().register(StateModule()).register(SourcesModule())
            .register(RuntimesModule()).register(InstallerModule())
            .register(RuntimeModule()))


def test_manual_scan_does_not_execute_target_command(temp_home, monkeypatch):
    async def run() -> None:
        kernel = _kernel()
        await kernel.start()
        try:
            sources = kernel.get_module("sources", SourcesModule)
            # No remote adapters: exercise deterministic heuristic fallback.
            sources._adapters = {}
            called = False
            real_run = subprocess.run

            def forbidden(*args, **kwargs):
                nonlocal called
                command = args[0] if args else kwargs.get("args")
                command_head = (
                    command[0] if isinstance(command, (list, tuple))
                    and command else command
                )
                if command_head == "dangerous-command":
                    called = True
                    raise AssertionError("scan must not run target command")
                # Kernel runtime discovery may legitimately finish a background
                # system probe while this assertion is active. Do not mistake
                # that unrelated process for execution of the supplied target.
                return real_run(*args, **kwargs)

            monkeypatch.setattr(subprocess, "run", forbidden)
            installer = kernel.get_module("installer", InstallerModule)
            result = await installer.scan_manual({
                "name": "unknown",
                "type": "stdio",
                "command": ["dangerous-command"],
            })
            assert result["phase"] == "uncertain"
            assert result["confidence"] == "low"
            assert result["fields"] == []
            assert called is False
        finally:
            await kernel.stop()

    asyncio.run(run())


def test_manual_resolved_install_uses_cached_recipe(temp_home, monkeypatch):
    async def run() -> None:
        kernel = _kernel()
        await kernel.start()
        try:
            sources = kernel.get_module("sources", SourcesModule)
            toy = Path(__file__).resolve().parents[1] / "examples" / "toy_mcp_server.py"

            async def resolved(_payload):
                return {
                    "recipe": InstallRecipe(
                        "stdio",
                        command=[sys.executable, str(toy)],
                        env={"API_TOKEN": ""},
                        config_fields=[{
                            "key": "API_TOKEN", "kind": "env",
                            "label": "API Token", "required": True,
                            "secret": True,
                        }],
                    ),
                    "matched_source": "server_json",
                    "matched_name": "toy",
                    "description": "test",
                    "confidence": "high",
                    "warnings": [],
                }

            monkeypatch.setattr(sources, "resolve_manual", resolved)
            installer = kernel.get_module("installer", InstallerModule)
            scan = await installer.scan_manual({
                "name": "Scanned Toy", "type": "stdio",
                "command": [sys.executable, str(toy)],
            })
            assert scan["phase"] == "needs_config"
            with pytest.raises(RuntimeError, match="API Token"):
                await installer.install_manual_resolved(scan["scan_id"], {})
            manifest = await installer.install_manual_resolved(
                scan["scan_id"], {"API_TOKEN": "secret-value"})
            assert manifest["install"]["env"]["API_TOKEN"] == "secret-value"
            assert manifest["field_values"] == {"API_TOKEN": "secret-value"}
            assert manifest["manual_scan"]["source"] == "server_json"
            assert installer.manifest(manifest["id"]) is not None
        finally:
            await kernel.stop()

    asyncio.run(run())


def test_expired_manual_scan_is_rejected_before_install(temp_home):
    async def run() -> None:
        kernel = _kernel()
        await kernel.start()
        try:
            installer = kernel.get_module("installer", InstallerModule)
            installer._manual_scan_cache["manual-expired"] = {
                "cached_at": time.monotonic() - installer._MANUAL_SCAN_TTL - 1,
            }
            with pytest.raises(RuntimeError, match="Tarama süresi doldu"):
                await installer.install_manual_resolved("manual-expired", {})
        finally:
            await kernel.stop()

    asyncio.run(run())
