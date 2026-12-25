"""Kurulum modu kaliciliginin testleri.

Oncelik zinciri: MCPCORE_HOME (dev) > MCPCORE_INSTALL_MODE (env) >
{app}\\install-mode.txt (installer isareti) > konumdan sezgisel turetim.
Calistirma: python -m pytest tests -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def clean_mode_env(monkeypatch):
    from mcpcore import paths

    for var in ("MCPCORE_HOME", "MCPCORE_INSTALL_MODE", "MCPCORE_INSTALL_DIR"):
        monkeypatch.delenv(var, raising=False)
    paths.reset_resolver()
    yield
    paths.reset_resolver()


def test_mcpcore_home_forces_dev_mode(monkeypatch, tmp_path):
    from mcpcore import paths

    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path))
    monkeypatch.setenv("MCPCORE_INSTALL_MODE", "machine")
    assert paths.detect_install_mode() == paths.MODE_DEV


def test_env_mode_wins_over_marker(monkeypatch, tmp_path):
    from mcpcore import paths

    (tmp_path / paths.INSTALL_MODE_FILE).write_text("user", encoding="utf-8")
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(tmp_path))
    monkeypatch.setenv("MCPCORE_INSTALL_MODE", "machine")
    assert paths.detect_install_mode() == paths.MODE_MACHINE


def test_marker_file_persists_user_mode(monkeypatch, tmp_path):
    """Installer'in yazdigi isaret, konum sezgiselini EZER: LocalAppData
    disindaki bir per-user kurulum bile user modu korur."""
    from mcpcore import paths

    install = tmp_path / "SomeCustomDir" / "MCP-CORE Personal"
    install.mkdir(parents=True)
    (install / paths.INSTALL_MODE_FILE).write_text("user\n", encoding="utf-8")
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(install))
    assert paths.detect_install_mode() == paths.MODE_USER


def test_marker_file_persists_machine_mode(monkeypatch, tmp_path, ):
    from mcpcore import paths

    install = tmp_path / "apps"
    install.mkdir()
    # BOM'lu yazim da okunur (PowerShell/installer utf8 cikti uyumu).
    (install / paths.INSTALL_MODE_FILE).write_text(
        "machine", encoding="utf-8-sig")
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(install))
    assert paths.detect_install_mode() == paths.MODE_MACHINE


def test_invalid_marker_falls_back_to_heuristic(monkeypatch, tmp_path):
    from mcpcore import paths

    install = tmp_path / "apps"
    install.mkdir()
    (install / paths.INSTALL_MODE_FILE).write_text("bozuk", encoding="utf-8")
    monkeypatch.setenv("MCPCORE_INSTALL_DIR", str(install))
    # tmp_path LocalAppData\MCP-CORE Personal / Programs altinda degil ->
    # sezgisel turetim machine der (mevcut davranis korunur).
    assert paths.detect_install_mode() == paths.MODE_MACHINE


def test_user_mode_resolver_never_uses_programdata(monkeypatch, tmp_path):
    """user modda runtime/update kokleri LOCALAPPDATA altindadir;
    ProgramData ASLA kullanilmaz."""
    import os

    from mcpcore import paths

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    r = paths.PathResolver(mode=paths.MODE_USER)
    program_data = os.environ.get("PROGRAMDATA", "")
    for p in (r.machine_root, r.runtime_root, r.updates_root,
              r.update_staging_root, r.logs_root):
        assert str(p).startswith(str(tmp_path / "lad"))
        if program_data:
            assert not str(p).startswith(program_data)


def test_machine_mode_resolver_uses_localappdata(monkeypatch, tmp_path):
    """Machine modda da runtime/update kokleri LOCALAPPDATA'dadir: ProgramData
    bazi makinelerde uv'nin 'untrusted mount point (os error 448)' hatasina
    yol aciyordu; artik hicbir modda kullanilmaz."""
    from mcpcore import paths

    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    r = paths.PathResolver(mode=paths.MODE_MACHINE)
    assert r.runtime_root == tmp_path / "lad" / "MCP-CORE Personal" / "runtimes"
    assert r.update_staging_root == (
        tmp_path / "lad" / "MCP-CORE Personal" / "updates" / "staging")
    assert str(tmp_path / "pd") not in str(r.runtime_root)


def test_installed_resolver_data_root_uses_central_home(monkeypatch, tmp_path):
    from mcpcore import paths

    private = tmp_path / "account-private"
    monkeypatch.setenv("MCPCORE_HOME", str(private))
    assert paths.PathResolver(mode=paths.MODE_MACHINE).data_root == private
    assert paths.PathResolver(mode=paths.MODE_USER).data_root == private


def test_installer_persists_mode_and_validates_user_dirs():
    """Statik sozlesme: .iss mod isaretini yazar, per-user hedef dogrulamasi
    yapar ve ProgramData dizinlerini yalniz admin (machine) modda olusturur."""
    src = (Path(__file__).resolve().parents[1]
           / "installer" / "MCP-CORE-Personal.iss").read_text(encoding="utf-8")

    assert "install-mode.txt" in src
    assert "IsAdminInstallMode" in src
    assert "IsUnsafeUserModeDir" in src
    assert "UserModeDirRejected" in src
    assert "Permissions: users-modify" not in src
    # ProgramData [Dirs] girdileri machine moduna kilitli.
    for line in src.splitlines():
        if line.startswith('Name: "{commonappdata}'):
            assert "Check: IsAdminInstallMode" in line, line


def test_installer_upgrade_aware_and_responsive():
    """Statik sozlesme: installer taze kurulum / guncelleme ayrimi yapar,
    calismayan uygulama icin taskkill/bekleme kosmaz, uzun adimlarda gorunur
    ilerleme/durum gosterir ve kaldirici LOCALAPPDATA kalintilarini siler."""
    src = (Path(__file__).resolve().parents[1]
           / "installer" / "MCP-CORE-Personal.iss").read_text(encoding="utf-8")

    # Guncelleme algilama + akis kisaltma + karsilama metni
    assert "function IsUpgrade()" in src
    assert "function PreviousVersion()" in src
    assert "ShouldSkipPage" in src
    assert "UpgradeWelcome" in src
    assert "DisableWelcomePage=no" in src
    # "Donma" duzeltmeleri: calismiyorsa hizli yol + gorunur hazirlik sayfasi
    assert "function IsAppRunning()" in src
    assert "CheckForMutexes" in src
    assert "if not IsAppRunning() then" in src
    assert "CreateOutputProgressPage" in src
    assert "ClosingRunningApp" in src
    # Taze kurulumda purge/taskkill atlanir
    assert "if not (IsUpgrade() or IsAppRunning()) then" in src
    # Kaldirici: durum etiketi + backend onbellek kalintisi temizligi
    assert "UninstallProgressForm.StatusLabel.Caption" in src
    assert r'Name: "{localappdata}\MCPCorePersonal"' in src
    assert r'Name: "{localappdata}\MCP-CORE Personal"; Check: WantFullPurge' in src
    assert "if UninstallSilent() then" in src
    assert "PurgeArgs := '--purge --keep-data'" in src
    assert 'Type: filesandordirs; Name: "{app}"' not in src
    assert "ResultCode <> 0" in src
    # Yayinci/destek metadata'si (profesyonel gorunum)
    assert "AppPublisherURL=" in src and "AppSupportURL=" in src
    # Downgrade korumasi: daha yeni surumun ustune ACIK onay olmadan kurulmaz
    assert "DowngradeWarning" in src
    assert "CompareVersions" in src
    assert "MB_DEFBUTTON2" in src           # varsayilan secim: vazgec


def test_launcher_passes_install_mode_env():
    """Statik sozlesme: C# launcher install-mode.txt'i okuyup
    MCPCORE_INSTALL_MODE olarak backend'e gecirir."""
    src = (Path(__file__).resolve().parents[1]
           / "desktop-shell" / "PythonBackendService.cs").read_text(
        encoding="utf-8")

    assert "MCPCORE_INSTALL_MODE" in src
    assert "ReadPersistedInstallMode" in src
    assert "install-mode.txt" in src
