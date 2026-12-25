"""App self-update sonuc-izleme testleri.

'Installer baslatildi' != basari: bekleyici sonuc JSON'u (installer PID,
cikis kodu, hata) okunur ve verify_post_update KESIN neden raporlar.
Calistirma: python -m pytest tests -q
"""

import asyncio
import hashlib
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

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


class _FakeBus:
    def __init__(self):
        self.events = []

    async def publish(self, topic, payload, source=""):
        self.events.append((topic, payload, source))


async def _make_module():
    from mcpcore.modules.app_update import AppUpdateModule
    from mcpcore.modules.state import StateModule

    state = StateModule()
    await state.start()
    module = AppUpdateModule()
    module.kernel = SimpleNamespace(
        get_module=lambda name, expected=None: state,
        invalidate_health=lambda: None,
        bus=_FakeBus(),
    )
    return module, state


def test_download_targets_update_staging_and_records_mode(monkeypatch):
    """Indirme home()/downloads'a DEGIL, mod-farkindalikli update staging
    dizinine yapilir; install_mode kalici duruma yazilir."""
    from mcpcore import paths
    from mcpcore.modules import app_update as au

    async def run():
        module, state = await _make_module()
        module._set("last_result", {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "sha256": hashlib.sha256(b"exe").hexdigest(),
        })
        seen = {}

        def fake_download(url, target, timeout=0, max_bytes=None):
            seen["target"] = Path(target)
            seen["max_bytes"] = max_bytes
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_text("exe", encoding="utf-8")

        monkeypatch.setattr(au, "download", fake_download)
        monkeypatch.setattr(
            module, "_installer_has_expected_signer", lambda _path: True
        )
        status = await module.download_update()

        staging = paths.resolver().update_staging_root
        assert seen["target"].parent == staging
        assert seen["max_bytes"] == au.MAX_INSTALLER_BYTES
        assert status["downloaded"]
        assert status["install_mode"] == paths.resolver().install_mode
        assert Path(status["download_path"]).parent == staging
        await state.stop()

    asyncio.run(run())


def test_download_rejects_untrusted_installer(monkeypatch):
    """SHA alone is insufficient; Windows must trust the Authenticode chain."""
    from mcpcore.modules import app_update as au

    async def run():
        module, state = await _make_module()
        module._set("last_result", {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "sha256": hashlib.sha256(b"unsigned").hexdigest(),
        })

        seen = {}

        def fake_download(_url, target, timeout=0, max_bytes=None):
            seen["target"] = Path(target)
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_bytes(b"unsigned")

        monkeypatch.setattr(au, "download", fake_download)
        monkeypatch.setattr(
            module, "_installer_has_expected_signer", lambda _path: False
        )
        with pytest.raises(RuntimeError, match="Authenticode"):
            await module.download_update()
        assert not seen["target"].exists()
        await state.stop()

    asyncio.run(run())


def test_authenticode_verifier_uses_non_interpolated_path(tmp_path, monkeypatch):
    from mcpcore.update import verifier

    target = tmp_path / "Setup 'quoted' $dollar.exe"
    target.write_bytes(b"signed-placeholder")
    seen = {}

    class Completed:
        returncode = 0
        stdout = "AB" * 20

    def fake_run(command, **kwargs):
        seen["command"] = command
        seen["env"] = kwargs["env"]
        return Completed()

    monkeypatch.setattr(verifier, "_is_windows", lambda: True)
    monkeypatch.setattr(verifier._helper, "powershell_exe", lambda: "powershell.exe")
    monkeypatch.setattr(verifier.subprocess, "run", fake_run)

    assert verifier.has_valid_authenticode_signature(target)
    assert str(target.resolve()) not in " ".join(seen["command"])
    assert seen["env"]["MCPCORE_AUTHENTICODE_PATH"] == str(target.resolve())


@pytest.mark.parametrize("url, checksum", [
    ("http://example.test/setup.exe", "ab" * 32),
    ("https://example.test/setup.exe", ""),
    ("https://example.test/setup.exe", "abcdef"),
])
def test_latest_payload_requires_https_and_full_sha256(url, checksum):
    from mcpcore.update.downloader import parse_latest_payload

    with pytest.raises(ValueError):
        parse_latest_payload({
            "version": "99.0.0",
            "download_url": url,
            "sha256": checksum,
        })


@pytest.mark.parametrize("version", ["", "2.1", "2.1.0-beta.1", "../2.1.0"])
def test_latest_payload_requires_strict_release_version(version):
    from mcpcore.update.downloader import parse_latest_payload

    with pytest.raises(ValueError, match="X.Y.Z"):
        parse_latest_payload({
            "version": version,
            "download_url": "https://example.test/setup.exe",
            "sha256": "ab" * 32,
        })


def test_latest_payload_rejects_insecure_release_notes_url():
    from mcpcore.update.downloader import parse_latest_payload

    with pytest.raises(ValueError, match="release notes"):
        parse_latest_payload({
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "release_notes_url": "http://example.test/notes",
            "sha256": "ab" * 32,
        })


def test_helper_result_has_hard_size_limit(tmp_path):
    from mcpcore.update.verifier import read_helper_result

    result = tmp_path / "oversized-result.json"
    result.write_bytes(b" " * (1024 * 1024 + 1))
    assert read_helper_result(result) == {}


def test_cleanup_never_deletes_path_outside_update_staging(tmp_path):
    async def run():
        module, state = await _make_module()
        unrelated = tmp_path / "important.exe"
        unrelated.write_bytes(b"keep")
        module._set("download_path", str(unrelated))

        module._cleanup_downloaded_installer()

        assert unrelated.read_bytes() == b"keep"
        assert module._get("download_path") == ""
        await state.stop()

    asyncio.run(run())


def test_new_metadata_prunes_previous_staged_installer(monkeypatch):
    from mcpcore import paths

    async def run():
        module, state = await _make_module()
        old = (paths.resolver().update_staging_root /
               "MCP-CORE-Personal-Setup-98.0.0.exe")
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(b"old")
        module._set("download_path", str(old))
        module._set("downloaded_version", "98.0.0")
        monkeypatch.setattr(module, "_fetch_latest_with_retry", lambda: {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "release_notes_url": "",
            "release_notes": "",
            "sha256": "ab" * 32,
            "published_at": "",
        })

        status = await module.check(force=True)

        assert status["latest_version"] == "99.0.0"
        assert not old.exists()
        assert module._get("downloaded_version") == ""
        await state.stop()

    asyncio.run(run())


def test_check_and_download_use_one_metadata_snapshot(monkeypatch):
    from mcpcore.modules import app_update as au

    async def run():
        module, state = await _make_module()
        fetch_started = threading.Event()
        allow_fetch = threading.Event()
        download_started = threading.Event()
        payload = {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "release_notes_url": "",
            "release_notes": "",
            "sha256": hashlib.sha256(b"exe").hexdigest(),
            "published_at": "",
        }

        def fetch():
            fetch_started.set()
            assert allow_fetch.wait(2)
            return payload

        def fake_download(_url, target, **_kwargs):
            download_started.set()
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_bytes(b"exe")

        monkeypatch.setattr(module, "_fetch_latest_with_retry", fetch)
        monkeypatch.setattr(au, "download", fake_download)
        monkeypatch.setattr(
            module, "_installer_has_expected_signer", lambda _path: True)
        check_task = asyncio.create_task(module.check(force=True))
        assert await asyncio.to_thread(fetch_started.wait, 2)
        download_task = asyncio.create_task(module.download_update())
        await asyncio.sleep(0.05)
        assert not download_started.is_set()
        allow_fetch.set()
        await check_task
        status = await download_task
        assert download_started.is_set() and status["downloaded"]
        await state.stop()

    asyncio.run(run())


def test_launch_requires_real_helper_pid(monkeypatch):
    from mcpcore import paths

    async def run():
        module, state = await _make_module()
        installer = (paths.resolver().update_staging_root /
                     "MCP-CORE-Personal-Setup-99.0.0.exe")
        installer.parent.mkdir(parents=True, exist_ok=True)
        installer.write_bytes(b"signed")
        module._set("last_result", {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "sha256": hashlib.sha256(b"signed").hexdigest(),
        })
        module._set("download_path", str(installer))
        module._set("downloaded_version", "99.0.0")
        monkeypatch.setattr(
            module, "_installer_has_expected_signer", lambda _path: True)
        monkeypatch.setattr(
            "mcpcore.modules.app_update._verifier.authenticode_signer_thumbprint",
            lambda _path: "A" * 40)
        monkeypatch.setattr(
            module, "_update_signer_reference", lambda: installer)
        monkeypatch.setattr(
            module, "_spawn_detached_installer", lambda *_args: None)

        with pytest.raises(RuntimeError, match="PID"):
            await module.launch_installer()
        assert not module.status()["installing"]
        assert module.status()["phase"] == "failed"
        await state.stop()

    asyncio.run(run())


def test_authenticode_signer_must_match_installed_shell(monkeypatch, tmp_path):
    from mcpcore.update import verifier

    candidate = tmp_path / "candidate.exe"
    reference = tmp_path / "installed.exe"
    candidate.write_bytes(b"candidate")
    reference.write_bytes(b"reference")
    signer = {candidate: "AA" * 20, reference: "AA" * 20}
    monkeypatch.setattr(
        verifier,
        "authenticode_signer_thumbprint",
        lambda path: signer.get(Path(path)),
    )
    assert verifier.has_matching_authenticode_signer(candidate, reference)
    signer[candidate] = "BB" * 20
    assert not verifier.has_matching_authenticode_signer(candidate, reference)


def test_update_metadata_has_hard_size_limit(monkeypatch):
    from mcpcore.modules import app_update as au

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size=-1):
            assert size == au.MAX_METADATA_BYTES + 1
            return b"x" * size

    monkeypatch.setattr(au, "urlopen_robust", lambda *_a, **_kw: Response())
    with pytest.raises(ValueError, match="boyut sinirini"):
        au.AppUpdateModule()._fetch_latest()


def test_launch_rechecks_sha_before_spawning_installer(tmp_path, monkeypatch):
    async def run():
        module, state = await _make_module()
        installer = tmp_path / "MCP-CORE-Personal-Setup-99.0.0.exe"
        installer.write_bytes(b"tampered-after-download")
        module._set("last_result", {
            "version": "99.0.0",
            "download_url": "https://example.test/setup.exe",
            "sha256": hashlib.sha256(b"original").hexdigest(),
        })
        module._set("download_path", str(installer))
        module._set("downloaded_version", "99.0.0")
        monkeypatch.setattr(
            module, "_installer_has_expected_signer", lambda _path: True
        )
        monkeypatch.setattr(
            module,
            "_spawn_detached_installer",
            lambda *_args: pytest.fail("tampered installer must not launch"),
        )

        with pytest.raises(RuntimeError, match="sha256"):
            await module.launch_installer()
        await state.stop()

    asyncio.run(run())


def test_helper_script_contract(tmp_path):
    """Bekleyici betigi: PID bekler, installer'i -PassThru baslatir, cikisini
    bekler ve sonucu (PID/cikis kodu/zamanlar) JSON'a yazar."""
    from mcpcore.modules.app_update import AppUpdateModule

    script = AppUpdateModule._build_helper_script(
        4242, tmp_path / "Setup 2.1.exe", tmp_path / "result.json",
        tmp_path / "helper.log", installer_args=["/SILENT"],
        restart_exe=tmp_path / "App" / "MCP-CORE-Personal.exe",
        expected_sha256="B" * 64, signer_thumbprint="A" * 40)

    assert "Get-Process -Id $p" in script          # ana surec bekleme
    assert "backend sureci 5 dakika icinde kapanmadi" in script
    assert "4242" in script
    assert "Setup 2.1.exe" in script
    assert "-PassThru" in script                    # installer PID yakalanir
    assert "$proc.WaitForExit(900000)" in script    # 15 dk ust sinir
    assert "taskkill.exe" in script                 # timeout process agaci
    assert "installer_exit_code" in script
    assert "ConvertTo-Json" in script
    assert "result.json" in script
    assert "@('/SILENT')" in script                 # manifest installer arglari
    # Yol tek-tirnak literalidir; bosluklu yollar guvenli aktarilir.
    assert "'{0}'".format(str(tmp_path / "result.json")) in script
    # Sessiz kurulum sonrasi uygulama GERI GELIR: yalniz cikis kodu 0 ise ve
    # uygulama zaten calismiyorsa yeniden baslatilir.
    assert "$proc.ExitCode -eq 0" in script
    assert "Get-Process -Name 'MCP-CORE-Personal'" in script
    assert "kabuk 45 saniye icinde kapanmadi" in script
    assert "--open" in script
    # Backend PID'i olmesi YETMEZ: .NET kabugu (asil EXE) kapanana kadar da
    # beklenir; ancak o zaman mutex + dosya kilidi installer'a birakilmistir.
    assert "kabuk sureci" in script
    assert script.index("kabuk sureci") < script.index("installer baslatiliyor")
    assert "Get-FileHash -Algorithm SHA256" in script
    assert "Get-AuthenticodeSignature" in script
    assert script.index("installer son kez dogrulaniyor") < script.index(
        "installer baslatiliyor")


def test_verify_post_update_success_records_result(tmp_path):
    """Surum hedefe ulasti + sonuc JSON'unda cikis kodu 0 -> completed;
    verified_version ve last_update_result kaydedilir, durum temizlenir."""

    async def run():
        module, state = await _make_module()
        result_file = tmp_path / "update-result.json"
        result_file.write_text(json.dumps({
            "installer_pid": 777,
            "installer_exit_code": 0,
            "helper_started_at": 1,
            "helper_finished_at": 2,
        }), encoding="utf-8")
        module._set("installing_version", "1.0")     # calisan surum daha yeni
        module._set("install_started_at", time.time())
        module._set("previous_version", "1.0")
        module._set("helper_result_path", str(result_file))

        status = module.verify_post_update()

        assert status["phase"] == "completed"
        assert status["verified_version"] == status["current_version"]
        assert status["installer_exit_code"] == 0
        assert status["last_update_result"]["ok"] is True
        assert status["last_update_result"]["installer_exit_code"] == 0
        assert not status["installing"]
        assert status["last_error"] == ""
        await state.stop()

    asyncio.run(run())


def test_verify_post_update_fails_fast_on_nonzero_exit(tmp_path):
    """Surum degismedi + installer 0 disi cikis kodu bildirdi -> STALE suresi
    BEKLENMEDEN failed; neden cikis kodunu icerir."""

    async def run():
        module, state = await _make_module()
        result_file = tmp_path / "update-result.json"
        result_file.write_text(json.dumps({
            "installer_pid": 777,
            "installer_exit_code": 2,               # Inno: kullanici iptali
        }), encoding="utf-8")
        module._set("installing_version", "99.0")   # hedefe ULASILMADI
        module._set("install_started_at", time.time())  # taze; stale degil
        module._set("helper_result_path", str(result_file))

        status = module.verify_post_update()

        assert status["phase"] == "failed"
        assert "2" in status["last_error"]
        assert status["last_update_result"]["ok"] is False
        assert status["installer_exit_code"] == 2
        assert not status["installing"]              # durum kurtarildi
        await state.stop()

    asyncio.run(run())


def test_verify_post_update_fails_fast_on_helper_error(tmp_path):
    async def run():
        module, state = await _make_module()
        result_file = tmp_path / "update-result.json"
        result_file.write_text(json.dumps({
            "error": "Start-Process erisim reddedildi",
        }), encoding="utf-8")
        module._set("installing_version", "99.0")
        module._set("install_started_at", time.time())
        module._set("helper_result_path", str(result_file))

        status = module.verify_post_update()

        assert status["phase"] == "failed"
        assert "erisim reddedildi" in status["last_error"]
        await state.stop()

    asyncio.run(run())


def test_verify_post_update_in_progress_is_untouched(tmp_path):
    """Sonuc dosyasi yok + kurulum taze -> kurulum surebilir; niyet korunur."""

    async def run():
        module, state = await _make_module()
        module._set("installing_version", "99.0")
        module._set("install_started_at", time.time())
        module._set("helper_result_path", str(tmp_path / "yok.json"))

        status = module.verify_post_update()

        assert status["phase"] == "installing"
        assert status["installing"]                  # niyet SILINMEDI
        assert status["last_error"] == ""
        await state.stop()

    asyncio.run(run())


def test_verify_post_update_stale_without_result_reports_reason():
    """Sonuc dosyasi hic yazilmadi ve sure asildi -> failed; neden 'sonuc
    bildirilmedi' der (eski davranistaki sessiz genel hata DEGIL)."""

    async def run():
        module, state = await _make_module()
        module._set("installing_version", "99.0")
        module._set("install_started_at", time.time() - 16 * 60)

        status = module.verify_post_update()

        assert status["phase"] == "failed"
        assert "99.0" in status["last_error"]
        assert "bildirilmedi" in status["last_error"]
        await state.stop()

    asyncio.run(run())


def test_gateway_runtime_diagnostics_summary(tmp_path):
    """/api/diagnostics/runtime ozeti — mod + cozulen yollar +
    uv env + guncelleme izleme alanlari; sir icermez."""
    from mcpcore import paths
    from mcpcore.modules.gateway import GatewayModule

    async def run():
        module, state = await _make_module()
        module._set("helper_result_path", str(tmp_path / "r.json"))
        module._set("installer_exit_code", 0)

        gw = GatewayModule()
        gw.kernel = SimpleNamespace(
            get_module=lambda name, expected=None: module,
            invalidate_health=lambda: None,
        )
        diag = gw._runtime_diagnostics()

        assert diag["paths"]["install_mode"] == paths.resolver().install_mode
        assert diag["paths"]["update_staging_root"]
        assert diag["uv"]["UV_LINK_MODE"] == "copy"
        assert diag["update"]["installer_exit_code"] == 0
        assert diag["update"]["helper_result_path"] == str(tmp_path / "r.json")
        assert "token" not in json.dumps(diag).lower()
        await state.stop()

    asyncio.run(run())


def test_spawn_writes_helper_script_and_paths(tmp_path, monkeypatch):
    """_spawn_detached_installer betigi diske yazar, yollari kalici duruma
    koyar ve bekleyici PID'ini dondurur (Windows yolu)."""
    from mcpcore.modules import app_update as au

    async def run():
        from mcpcore.update import helper as uhelper

        module, state = await _make_module()
        monkeypatch.setattr(au.os, "name", "nt", raising=False)
        monkeypatch.setattr(uhelper, "powershell_exe",
                            lambda: "powershell.exe")
        popen_calls = {}

        class FakeProc:
            pid = 5150

        def fake_popen(cmd, **kwargs):
            popen_calls["cmd"] = cmd
            return FakeProc()

        monkeypatch.setattr(uhelper.subprocess, "Popen", fake_popen)
        installer = tmp_path / "Setup.exe"
        installer.write_text("exe", encoding="utf-8")
        module._set("last_result", {
            "installer_args": ["/DIR=C:\\Windows", "/ALLUSERS"],
        })

        pid = module._spawn_detached_installer(
            installer, "9.9", "B" * 64, "A" * 40)

        assert pid == 5150
        script_path = Path(module._get("helper_script_path"))
        assert script_path.is_file()
        assert "-File" in popen_calls["cmd"]
        assert str(script_path) in popen_calls["cmd"]
        content = script_path.read_text(encoding="utf-8-sig")
        assert str(installer) in content
        # Uzak metadata argumanlari kullanilmaz; updater'in sabit, tamamen
        # sessiz ve mesaj-kutusu bekletmeyen parametreleri uygulanir.
        assert "@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')" in content
        assert "/DIR=C:\\Windows" not in content
        assert "/ALLUSERS" not in content
        assert "Get-FileHash -Algorithm SHA256" in content
        assert "Get-AuthenticodeSignature" in content
        assert module._get("helper_result_path")
        assert module._get("helper_log_path")
        # Sonuc/log yollari mod-farkindalikli updates kokundedir.
        from mcpcore import paths
        assert Path(module._get("helper_result_path")).is_relative_to(
            paths.resolver().updates_root)
        # Kapanis isareti bekleyici dogmadan yazilmis olmali (.NET kabugu
        # bunu gorup hata ekrani yerine sessizce tam kapanir).
        from mcpcore.update import state as ustate
        marker = ustate.read_restart_marker()
        assert marker.get("target_version") == "9.9"
        await state.stop()

    asyncio.run(run())


def test_restart_marker_roundtrip_and_location():
    """Isaret app.lock.json ile AYNI dizine yazilir (kabuk ayni yerden okur);
    yaz/oku/temizle dongusu calisir."""
    from mcpcore import paths
    from mcpcore.update import state as ustate

    ustate.write_restart_marker("2.0.4")
    marker_path = ustate.restart_marker_path()
    assert marker_path.parent == paths.runtime_state_dir()
    assert marker_path.name == "update-restart.json"
    assert ustate.read_restart_marker()["target_version"] == "2.0.4"
    ustate.clear_restart_marker()
    assert ustate.read_restart_marker() == {}
    ustate.clear_restart_marker()          # idempotent


def test_verify_post_update_clears_restart_marker(tmp_path):
    """Basari YA DA kesin basarisizlik: kurulum niyetiyle birlikte kapanis
    isareti de temizlenir (sonraki backend kapanisi yine crash sayilmali)."""

    async def run():
        from mcpcore.update import state as ustate

        module, state = await _make_module()
        ustate.write_restart_marker("1.0")
        module._set("installing_version", "1.0")     # calisan surum daha yeni
        module.verify_post_update()                  # basari yolu
        assert ustate.read_restart_marker() == {}
        await state.stop()

    asyncio.run(run())
