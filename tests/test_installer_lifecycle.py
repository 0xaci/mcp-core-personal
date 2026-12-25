"""Fault-injection coverage for transactional MCP lifecycle operations."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mcpcore.modules.installer import _user_env_from_manifest


def test_update_preserves_only_explicit_env_overrides_not_source_defaults():
    legacy = {
        "install": {
            "env": {"MODE": "old", "CUSTOM": "mine", "API_TOKEN": "secret"},
            "config_fields": [{"key": "API_TOKEN", "kind": "env"}],
        },
        "source_recipe": {"env": {"MODE": "old"}},
        "field_values": {"API_TOKEN": "secret"},
    }
    assert _user_env_from_manifest(legacy) == {"CUSTOM": "mine"}
    current = {"install": {
        "env": {"MODE": "old", "CUSTOM": "mine"},
        "user_env": {"CUSTOM": "mine"},
    }}
    assert _user_env_from_manifest(current) == {"CUSTOM": "mine"}

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    from mcpcore import i18n, paths

    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path / "home"))
    paths.reset_resolver()
    i18n.set_language("tr")
    yield tmp_path / "home"
    paths.reset_resolver()
    i18n.set_language("tr")


def _attached_installer(runtime):
    from mcpcore.modules.installer import InstallerModule

    async def publish(*_args, **_kwargs):
        return None

    installer = InstallerModule()
    installer.kernel = SimpleNamespace(
        modules={"runtime": runtime},
        get_module=lambda name, expected=None: runtime,
        invalidate_health=lambda: None,
        bus=SimpleNamespace(publish=publish),
    )
    return installer


def test_same_version_repair_pins_npm_and_pypi_packages():
    from mcpcore.modules.installer import _pin_package_version

    assert _pin_package_version("npx", "tool", "1.2.3") == "tool@1.2.3"
    assert _pin_package_version("npx", "@scope/tool@latest", "2.4.0") == \
        "@scope/tool@2.4.0"
    assert _pin_package_version("pip", "tool[fast]>=1", "1.2.3") == \
        "tool[fast]==1.2.3"
    assert _pin_package_version("pip", "tool; python_version>'3.10'", "1.2.3") == \
        "tool==1.2.3; python_version>'3.10'"
    assert _pin_package_version("pip", "https://example.invalid/tool.whl", "1.2.3") == \
        "https://example.invalid/tool.whl"


def test_update_check_uses_actual_installed_version_not_stale_catalog(
        monkeypatch):
    """Eski manifest 0.2.42 yazsa da kurulu 0.2.47 yeniden update gorunmez."""
    from mcpcore import paths
    from mcpcore.modules import installer as installer_module
    from mcpcore.modules.installer import InstallerModule

    class Runtimes:
        @staticmethod
        def installed_package_version(_rtype, _package, _root):
            return "0.2.47"

    class Adapter:
        @staticmethod
        def get_details(_source_id):
            return SimpleNamespace(
                # Katalog etiketi paket surumunden daha buyuk olsa bile
                # unconstrained npm'de update otoritesi registry'dir.
                version="1.0.0",
                install=SimpleNamespace(
                    type="npx", package="@wonderwhy-er/desktop-commander"
                ),
            )

    class Sources:
        @staticmethod
        def adapter(_source):
            return Adapter()

    class State:
        def __init__(self):
            self.saved = None

        def set(self, namespace, key, value):
            self.saved = (namespace, key, value)

    async def run():
        installer = InstallerModule()
        state = State()
        modules = {"runtimes": Runtimes(), "sources": Sources(),
                   "state": state}
        installer.kernel = SimpleNamespace(
            get_module=lambda name, expected=None: modules[name]
        )
        root = paths.mcp_dir("desktop-commander")
        (root / "manifest.json").write_text(json.dumps({
            "id": "desktop-commander", "name": "Desktop Commander",
            "source": "curated", "source_id": "desktop-commander",
            "version": "0.2.42",
            "install": {"type": "npx", "package":
                        "@wonderwhy-er/desktop-commander"},
        }), encoding="utf-8")
        monkeypatch.setattr(
            installer_module, "live_latest_version",
            lambda *_args, **_kwargs: "0.2.47",
        )

        result = await installer.check_update("desktop-commander")
        assert result == {
            "update_available": False,
            "latest": "0.2.47",
            "current": "0.2.47",
        }
        assert state.saved == ("updates", "desktop-commander", result)

    asyncio.run(run())


def test_source_recipe_change_is_detected_independent_of_version_label():
    from mcpcore.modules.installer import _source_recipe_changed
    from mcpcore.modules.sources import InstallRecipe

    old = InstallRecipe(
        type="npx", package="demo-mcp", args=["serve"],
        runtime_requirements={"node": {"specifier": ">=18"}},
    )
    new = InstallRecipe(
        type="npx", package="demo-mcp", args=["server", "start"],
        runtime_requirements={"node": {"specifier": ">=20"}},
    )
    manifest = {"install": old.__dict__, "source_recipe": old.__dict__}

    assert _source_recipe_changed(manifest, new) is True
    assert _source_recipe_changed(manifest, old) is False


def test_repair_pins_actual_installed_version_instead_of_stale_manifest(
        monkeypatch):
    """Repair eski katalog etiketine downgrade etmeden kurulu surumu pinler."""
    from mcpcore import paths
    from mcpcore.modules.installer import InstallerModule

    class Runtime:
        @staticmethod
        def is_running(_mcp_id):
            return False

        async def stop_mcp(self, _mcp_id):
            return None

    class Runtimes:
        @staticmethod
        def installed_package_version(_rtype, _package, _root):
            return "0.2.47"

    class State:
        def set(self, *_args):
            return None

    async def run():
        installer = InstallerModule()
        runtime = Runtime()
        modules = {"runtime": runtime, "runtimes": Runtimes(),
                   "state": State()}
        installer.kernel = SimpleNamespace(
            modules={"runtime": runtime},
            get_module=lambda name, expected=None: modules[name],
            invalidate_health=lambda: None,
            bus=SimpleNamespace(publish=lambda *_a, **_k: None),
        )
        root = paths.mcp_dir("desktop-commander")
        (root / "package" / "old.txt").write_text("old", encoding="utf-8")
        installer._write_manifest("desktop-commander", {
            "id": "desktop-commander", "name": "Desktop Commander",
            "source": "manual", "source_id": "Desktop Commander",
            "version": "0.2.42", "enabled": True,
            "install": {
                "type": "npx",
                "package": "@wonderwhy-er/desktop-commander",
                "args": [], "env": {}, "url": "", "command": [],
            },
        })

        async def fake_install_manual(name, recipe, **_kwargs):
            assert name == "Desktop Commander"
            assert recipe.package == "@wonderwhy-er/desktop-commander@0.2.47"
            (root / "package").mkdir(parents=True, exist_ok=True)
            (root / "package" / "new.txt").write_text("new", encoding="utf-8")
            manifest = installer.manifest("desktop-commander")
            manifest.update({
                "version": "0.2.47",
                "install": recipe.__dict__,
                "probe": {"initialize": "ok", "tools_list": "ok"},
            })
            installer._write_manifest("desktop-commander", manifest)
            return manifest

        async def publish(*_args, **_kwargs):
            return None

        installer.kernel.bus.publish = publish
        monkeypatch.setattr(installer, "install_manual", fake_install_manual)
        result = await installer.update("desktop-commander", pin_version=True)

        assert result["ok"] is True
        assert result["version"] == "0.2.47"
        assert installer.manifest("desktop-commander")["version"] == "0.2.47"

    asyncio.run(run())


def test_concurrent_mutation_of_same_mcp_fails_fast():
    from mcpcore.modules.installer import InstallerModule

    async def run():
        installer = InstallerModule()
        entered = asyncio.Event()
        release = asyncio.Event()

        async def owner():
            async with installer._operation("demo"):
                entered.set()
                await release.wait()

        task = asyncio.create_task(owner())
        await entered.wait()
        try:
            with pytest.raises(RuntimeError, match="zaten suruyor"):
                async with installer._operation("demo"):
                    pass
        finally:
            release.set()
            await task

    asyncio.run(run())


def test_failed_uninstall_preserves_manifest_for_retry(monkeypatch):
    from mcpcore import paths
    from mcpcore.modules import installer as installer_module

    class Runtime:
        async def stop_mcp(self, _mcp_id):
            return None

    async def run():
        installer = _attached_installer(Runtime())
        root = paths.mcp_dir("locked")
        manifest_path = root / "manifest.json"
        manifest_path.write_text(json.dumps({
            "id": "locked", "name": "Locked", "source": "manual",
            "source_id": "Locked", "version": "1.0.0",
            "install": {"type": "stdio"},
        }), encoding="utf-8")
        monkeypatch.setattr(installer_module, "_rmtree_force", lambda _p: None)

        with pytest.raises(RuntimeError, match="korundu"):
            await installer.uninstall("locked")
        assert manifest_path.exists()
        assert installer.manifest("locked")["version"] == "1.0.0"

    asyncio.run(run())


def test_source_reinstall_keeps_stable_id_when_display_name_changes(monkeypatch):
    from mcpcore import paths

    class Runtime:
        def is_running(self, _mcp_id):
            return False

    async def run():
        installer = _attached_installer(Runtime())
        root = paths.mcp_dir("stable-id")
        (root / "manifest.json").write_text(json.dumps({
            "id": "stable-id", "name": "Old Name", "source": "catalog",
            "source_id": "server-1", "version": "1.0.0",
            "install": {"type": "http", "url": "https://example.invalid"},
        }), encoding="utf-8")

        async def fake_install(**kwargs):
            assert kwargs["target_id"] == "stable-id"
            return {
                "id": "stable-id", "name": kwargs["name"],
                "source": kwargs["source"], "source_id": kwargs["source_id"],
                "version": kwargs["version"],
                "install": kwargs["recipe"].__dict__,
            }

        monkeypatch.setattr(installer, "_install", fake_install)
        result = await installer.install_from_source(
            "catalog", "server-1", recipe_dict={
                "type": "http", "url": "https://example.invalid"},
            name="Renamed Server", version="2.0.0", reinstall=True,
            target_id="stable-id")

        assert result["id"] == "stable-id"
        assert installer.manifest("stable-id")["name"] == "Renamed Server"
        assert not (paths.mcps_root() / "renamed-server").exists()

    asyncio.run(run())


def test_automatic_rollback_restarts_previously_running_mcp():
    from mcpcore import paths

    class Runtime:
        def __init__(self):
            self.starts = 0

        def is_running(self, _mcp_id):
            return False

        async def stop_mcp(self, _mcp_id):
            return None

        async def start_mcp(self, _mcp_id):
            self.starts += 1

    async def run():
        runtime = Runtime()
        installer = _attached_installer(runtime)
        root = paths.mcp_dir("demo")
        (root / "package" / "new.txt").write_text("new", encoding="utf-8")
        backup = root / "state" / "backups" / "old"
        (backup / "package").mkdir(parents=True)
        (backup / "package" / "old.txt").write_text("old", encoding="utf-8")
        old_manifest = {
            "id": "demo", "name": "Demo", "source": "manual",
            "source_id": "Demo", "version": "1.0.0",
            "install": {"type": "pip", "package": "demo==1.0.0"},
        }
        (backup / "manifest.json").write_text(
            json.dumps(old_manifest), encoding="utf-8")
        current = dict(old_manifest)
        current.update({
            "version": "2.0.0",
            "last_known_good": {"version": "1.0.0", "backup": str(backup)},
        })
        (root / "manifest.json").write_text(
            json.dumps(current), encoding="utf-8")

        result = await installer.rollback_mcp("demo", restart=True)
        assert result == {
            "ok": True, "version": "1.0.0", "restored": True,
            "running": True, "error": "",
        }
        assert runtime.starts == 1
        assert (root / "package" / "old.txt").exists()

    asyncio.run(run())
