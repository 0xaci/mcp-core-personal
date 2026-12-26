"""Paketleme sozlesmeleri + dashboard web/ ayrimi.

Calistirma: python -m pytest tests -q
"""

import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]


def test_web_assets_exist_and_have_markers():
    html = (ROOT / "mcpcore" / "web" / "templates" / "dashboard.html")
    css = (ROOT / "mcpcore" / "web" / "static" / "css" / "app.css")
    js = (ROOT / "mcpcore" / "web" / "static" / "js" / "app.js")
    for path in (html, css, js):
        assert path.is_file(), f"eksik web varligi: {path}"
    text = html.read_text(encoding="utf-8")
    assert text.count("__MCPCORE_INLINE_CSS__") == 1
    assert text.count("__MCPCORE_INLINE_JS__") == 1
    # buyuk govdeler iskelette DEGIL ayri dosyalarda
    assert len(text) < 20_000
    assert len(css.read_text(encoding="utf-8")) > 50_000
    assert len(js.read_text(encoding="utf-8")) > 100_000


def test_public_site_counters_and_endpoints_fail_safely():
    site = ROOT / "web page"
    config = (site / "includes" / "config.php").read_text(encoding="utf-8")
    changelog = (site / "changelog.php").read_text(encoding="utf-8")
    index = (site / "index.php").read_text(encoding="utf-8")
    i18n = (site / "includes" / "i18n.php").read_text(encoding="utf-8")
    stats = (site / "includes" / "stats.php").read_text(encoding="utf-8")
    rating = (site / "rate.php").read_text(encoding="utf-8")
    download = (site / "download.php").read_text(encoding="utf-8")
    metadata = json.loads(
        (site / "downloads" / "mcp-core-personal" / "latest.json").read_text(
            encoding="utf-8"
        )
    )
    installer_name = metadata["download_url"].rsplit("/", 1)[-1]
    checksum = (
        site / "downloads" / "mcp-core-personal" / f"{installer_name}.sha256"
    ).read_text(encoding="ascii").strip()

    assert "STATS_LOCK_FILE" in stats
    assert "LOCK_SH" in stats and "LOCK_EX" in stats
    assert "tempnam($dir" in stats and "rename($temporary, STATS_FILE)" in stats
    assert "max(0," in stats
    assert "FILTER_VALIDATE_INT" in stats
    assert "$value >= 1 && $value <= 5" in stats

    assert "method_not_allowed" in rating
    assert "'secure'   => true" in rating
    assert "'httponly' => true" in rating
    assert "'samesite' => 'Lax'" in rating
    assert "$updated !== null" in rating

    assert "header('Allow: GET, HEAD')" in download
    assert "if ($method === 'GET')" in download
    assert "const APP_VERSION    = '2.1.2';" in config
    assert "const STABLE_VERSION = '2.1.2';" in config
    assert "const DEFAULT_LANG    = 'tr';" in i18n
    assert "session_start()" not in index
    assert changelog.index("'version' => '2.1.2'") < changelog.index(
        "'version' => '2.1.0'"
    )
    assert metadata["latest_version"] == "2.1.2"
    assert metadata["download_url"].startswith("https://")
    assert len(metadata["sha256"]) == 64
    assert checksum == f"{metadata['sha256'].upper()}  {installer_name}"


def test_public_site_seo_accessibility_and_performance_contracts():
    site = ROOT / "web page"
    header = (site / "includes" / "header.php").read_text(encoding="utf-8")
    index = (site / "index.php").read_text(encoding="utf-8")
    script = (site / "assets" / "js" / "app.js").read_text(encoding="utf-8")
    robots = (site / "robots.txt").read_text(encoding="utf-8")
    sitemap = (site / "sitemap.xml").read_text(encoding="utf-8")
    download = (site / "download.php").read_text(encoding="utf-8")
    rating = (site / "rate.php").read_text(encoding="utf-8")
    release_script = (site / "build-release.ps1").read_text(encoding="utf-8")
    htaccess = (site / ".htaccess").read_text(encoding="utf-8")
    og_image = site / "assets" / "img" / "og-mcp-core-personal-2.1.2.png"

    for marker in (
        'rel="canonical"', 'hreflang="tr"', 'hreflang="en"',
        "'@type' => 'Organization'", "'@type' => 'WebSite'",
        "JSON_HEX_TAG", "og:image:width", "og:updated_time",
        "og-mcp-core-personal-2.1.2.png", 'twitter:card" content="summary_large_image',
    ):
        assert marker in header
    assert "aria-controls=\"site-nav\"" in header
    assert "onclick=\"toggleNav" not in header

    for marker in (
        "'@type'           => 'SoftwareApplication'",
        "'featureList'", "'softwareRequirements'", "'screenshot'",
        'class="value-grid"', 'class="cta-panel"',
        'width="1600" height="1000"', 'decoding="async"',
    ):
        assert marker in index

    assert 'e.key === "Escape"' in script
    assert 'aria-pressed' in script
    assert "X-Robots-Tag: noindex, nofollow" in download
    assert "X-Robots-Tag: noindex, nofollow" in rating
    for path in ("/downloads/", "/data/", "/download.php", "/rate.php"):
        assert f"Disallow: {path}" in robots
    assert sitemap.count("<lastmod>2026-08-25</lastmod>") == 4
    assert "RewriteRule ^data" in htaccess
    assert 'Header always set X-Frame-Options "DENY"' in htaccess
    assert "[switch]$AllowUnsignedInstaller" in release_script
    assert "-RequireSignature:(-not $AllowUnsignedInstaller)" in release_script
    assert "data\\stats.json" in release_script
    png = og_image.read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert int.from_bytes(png[16:20], "big") == 1200
    assert int.from_bytes(png[20:24], "big") == 630


def test_public_site_translation_keys_are_complete():
    site = ROOT / "web page"
    source = (site / "includes" / "i18n.php").read_text(encoding="utf-8")
    tr_start = source.index("$s['tr']")
    en_start = source.index("$s['en']")
    key_pattern = re.compile(r"^\s*'([^']+)'\s*=>", re.MULTILINE)
    tr_keys = set(key_pattern.findall(source[tr_start:en_start]))
    en_keys = set(key_pattern.findall(source[en_start:]))
    assert tr_keys == en_keys

    referenced: set[str] = set()
    call_pattern = re.compile(r"\b(?:e?t)\('([^']+)'\)")
    for path in site.rglob("*.php"):
        if path.name != "i18n.php":
            referenced.update(call_pattern.findall(path.read_text(encoding="utf-8")))
    assert referenced <= tr_keys


def test_dashboard_assembles_from_web_files():
    from mcpcore.modules.dashboard import DASHBOARD_HTML

    assert DASHBOARD_HTML.startswith("<!DOCTYPE html>")
    assert "__MCPCORE_INLINE_CSS__" not in DASHBOARD_HTML
    assert "__MCPCORE_INLINE_JS__" not in DASHBOARD_HTML
    # token degisim noktalari (gateway servis sozlesmesi) yerinde
    for token in ("__MCPCORE_LANG__", "__MCPCORE_VERSION__",
                  "__MCPCORE_I18N_JSON__"):
        assert token in DASHBOARD_HTML


def test_pyproject_packages_and_data_cover_new_modules():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    packages = cfg["tool"]["setuptools"]["packages"]
    for pkg in ("mcpcore", "mcpcore.modules", "mcpcore.runtimes",
                "mcpcore.update"):
        assert pkg in packages, f"pyproject packages eksik: {pkg}"
    data = cfg["tool"]["setuptools"]["package-data"]["mcpcore"]
    assert "catalog/curated.json" in data
    assert any("web/templates" in d for d in data)
    assert any("web/static/css" in d for d in data)
    assert any("web/static/js" in d for d in data)


def test_build_script_bundles_web_assets():
    src = (ROOT / "scripts" / "build_exe.ps1").read_text(encoding="utf-8")
    assert r"mcpcore\web" in src                       # $DataFiles girdisi
    assert r"mcpcore\web\templates\dashboard.html" in src   # paket dogrulama
    assert r"mcpcore\web\static\css\app.css" in src
    assert r"mcpcore\web\static\js\app.js" in src


def test_required_entry_files_exist():
    for rel in ("run.py", "mcpcore/__main__.py", "README.md", "LICENSE.txt",
                "pyproject.toml"):
        assert (ROOT / rel).exists(), f"eksik giris/paket dosyasi: {rel}"


def test_no_pycache_or_pyc_tracked_in_git():
    import subprocess

    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
        timeout=30)
    tracked = out.stdout.splitlines()
    bad = [f for f in tracked
           if "__pycache__" in f or f.endswith(".pyc")
           or f.startswith(("build/", "dist/"))]
    assert not bad, f"git'te derleme kalintisi: {bad}"


def test_all_build_metadata_matches_app_version():
    """Native file properties and installer fallback cannot silently drift."""
    from mcpcore.appmeta import APP_VERSION

    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert cfg["project"]["version"] == APP_VERSION

    project = ET.parse(
        ROOT / "desktop-shell" / "McpCorePersonal.Desktop.csproj"
    ).getroot()
    assert project.findtext(".//Version") == APP_VERSION
    assert project.findtext(".//FileVersion") == APP_VERSION + ".0"

    manifest = (ROOT / "desktop-shell" / "app.manifest").read_text(
        encoding="utf-8"
    )
    assert f'version="{APP_VERSION}.0"' in manifest

    installer = (ROOT / "installer" / "MCP-CORE-Personal.iss").read_text(
        encoding="utf-8"
    )
    assert f'#define AppVersion "{APP_VERSION}"' in installer

    extender = (ROOT / "tools" / "mcp_extender.py").read_text(
        encoding="utf-8"
    )
    assert f'EXTENDER_VERSION = "{APP_VERSION}"' in extender

    build_exe = (ROOT / "scripts" / "build_exe.ps1").read_text(
        encoding="utf-8"
    )
    assert "-p:Version=$expectedVersion" in build_exe
    assert '-p:FileVersion="$expectedVersion.0"' in build_exe


def test_windows_shell_and_installer_prerequisites_are_current_and_mandatory():
    project = ET.parse(
        ROOT / "desktop-shell" / "McpCorePersonal.Desktop.csproj"
    ).getroot()
    webview = project.find(".//PackageReference[@Include='Microsoft.Web.WebView2']")
    assert webview is not None
    assert webview.attrib["Version"] == "1.0.4129.50"

    installer = (ROOT / "installer" / "MCP-CORE-Personal.iss").read_text(
        encoding="utf-8"
    )
    assert "if not netdl then" in installer
    assert "if not IsDotNetDesktopRuntimePresent() then" in installer
    assert "WindowsBase.dll" in installer
    assert "PresentationFramework.dll" in installer
    assert "if not IsWebView2RuntimeInstalled() then" in installer
    assert "(rc <> 3010) and (rc <> 1641)" in installer
    assert "Setup cannot continue" in installer
    assert "Kurulum devam edemez" in installer
    assert "Get-AuthenticodeSignature" in installer
    assert installer.count("if not HasTrustedMicrosoftSignature(f) then") == 2
    assert "O=Microsoft Corporation" in installer
    assert not any(line.lstrip().startswith("[") for line in installer.splitlines()
                   if line[:1].isspace())


def test_embedded_backend_cache_uses_content_identity():
    source = (ROOT / "desktop-shell" / "PythonBackendService.cs").read_text(
        encoding="utf-8"
    )
    assert "SHA256.HashData(stream)" in source
    assert "SHA256.HashData(existing)" in source
    assert "CryptographicOperations.FixedTimeEquals" in source
    assert '$"{stem}-{hash}{ext}"' in source
    assert "new FileInfo(target).Length == stream.Length" not in source
    assert "PruneOldEmbeddedBackends" in source


def test_shell_cli_cleanup_uses_normal_environment_and_bounded_wait():
    app = (ROOT / "desktop-shell" / "App.xaml.cs").read_text(encoding="utf-8")
    backend = (ROOT / "desktop-shell" / "PythonBackendService.cs").read_text(
        encoding="utf-8"
    )
    assert "ConfigureBackendEnvironment" in app
    assert "WaitForExit(120_000)" in app
    assert "process.Kill(entireProcessTree: true)" in app
    assert "Shutdown(exitCode)" in app
    assert 'a.Equals("--version-file"' in app
    assert "public static void ConfigureBackendEnvironment" in backend
    assert "ResolveLogsDirectory" in app
    assert "psi.ArgumentList.Add(argument)" in app
    assert "QuoteArg" not in backend


def test_release_build_is_compatibility_first_and_smoke_is_bounded():
    build_exe = (ROOT / "scripts" / "build_exe.ps1").read_text(
        encoding="utf-8"
    )
    installer = (ROOT / "scripts" / "build_installer.ps1").read_text(
        encoding="utf-8"
    )
    boost = (ROOT / "scripts" / "build_boost.ps1").read_text(
        encoding="utf-8"
    )
    assert "$NoObfuscation = -not $EnableObfuscation" in build_exe
    assert "WaitForExit(30000)" in build_exe
    assert "taskkill.exe /PID $smokeProc.Id /T /F" in build_exe
    assert "$RequireSigning -and $AllowUnsignedSmokeFallback" in build_exe
    assert "artifact unverified" in build_exe
    assert "shell-version-smoke.txt" in build_exe
    assert "Final shell smoke testi 30 saniyede bitmedi" in build_exe
    assert "not verified (unsigned artifact blocked or failed)" in build_exe
    # Hashtable splatting preserves named switch binding; a string array did not.
    assert "$exeArgs = @{}" in installer
    assert '$exeArgs["AllowUnsignedSmokeFallback"] = $true' in installer
    assert installer.index("$iscc = Find-Iscc") < installer.index("[1/6]")
    assert "$env:LOCALAPPDATA\\Programs\\Inno Setup 6\\ISCC.exe" in installer
    assert "build_boost.ps1" in installer
    assert '$boostArgs["AllowUnsignedSmokeFallback"] = $true' in installer
    assert "--version-file $versionFile" in boost
    assert "Start-Process -FilePath" in boost
    assert '-ArgumentList @("audit")' in boost


def test_installer_always_contains_current_power_boost_manager():
    installer = (ROOT / "installer" / "MCP-CORE-Personal.iss").read_text(
        encoding="utf-8"
    )
    assert 'Source: "..\\dist\\MCP-Power-Boost.exe"' in installer
    assert 'Filename: "{app}\\MCP-Power-Boost.exe"' in installer
    assert "MCP-CORE Power-Boost" in installer
    dashboard = (ROOT / "mcpcore" / "web" / "templates" /
                 "dashboard.html").read_text(encoding="utf-8")
    app = (ROOT / "mcpcore" / "web" / "static" / "js" /
           "app.js").read_text(encoding="utf-8")
    gateway = (ROOT / "mcpcore" / "modules" /
               "gateway.py").read_text(encoding="utf-8")
    assert 'data-p="powerBoost"' in dashboard
    assert "powerBoost:renderPowerBoost" in app
    assert '"/api/desktop/power-boost"' in gateway


def test_release_signs_every_executable_layer_without_pfx_passwords():
    build_exe = (ROOT / "scripts" / "build_exe.ps1").read_text(
        encoding="utf-8"
    )
    installer = (ROOT / "scripts" / "build_installer.ps1").read_text(
        encoding="utf-8"
    )
    boost = (ROOT / "scripts" / "build_boost.ps1").read_text(
        encoding="utf-8"
    )
    signing = (ROOT / "scripts" / "signing.ps1").read_text(encoding="utf-8")

    assert "CurrentUser\\My" in signing
    assert "Get-AuthenticodeSignature" in signing
    assert "ExpectedThumbprint" in signing
    assert "$actual -ne $expected" in signing
    assert "HasPrivateKey" in signing
    assert "/fd\", \"SHA256" in signing
    assert "Pfx" not in signing
    assert "Password" not in signing
    assert "Invoke-McpCodeSign -Path $OutputExe" in build_exe
    assert "Invoke-McpCodeSign -Path $SingleExe" in build_exe
    assert 'Invoke-McpCodeSign -Path "dist\\MCP-Power-Boost.exe"' in boost
    assert "$RequireSigning = -not $AllowUnsigned" in installer
    assert "Invoke-McpCodeSign -Path $out" in installer
    # Each hash/smoke must cover the exact bytes that will be distributed.
    assert build_exe.index("Invoke-McpCodeSign -Path $OutputExe") < build_exe.index(
        "$smokeProc = $null"
    )
    assert build_exe.index("Invoke-McpCodeSign -Path $SingleExe") < build_exe.index(
        "$shaShell ="
    )
    assert installer.index("Invoke-McpCodeSign -Path $out") < installer.index(
        "$sha ="
    )


def test_embedded_backend_excludes_legacy_python_ui_stack():
    build_exe = (ROOT / "scripts" / "build_exe.ps1").read_text(
        encoding="utf-8"
    )
    assert '"--exclude-module", "webview"' in build_exe
    assert '"--exclude-module", "pythonnet"' in build_exe
    assert '"--exclude-module", "pystray"' in build_exe
    assert '"--exclude-module", "PIL"' in build_exe
    assert '"--exclude-module", "numpy"' in build_exe
    assert '"--collect-all", "webview"' not in build_exe


def test_native_shell_user_visible_surfaces_are_bilingual():
    strings = (ROOT / "desktop-shell" / "ShellStrings.cs").read_text(
        encoding="utf-8"
    )
    app = (ROOT / "desktop-shell" / "App.xaml.cs").read_text(encoding="utf-8")
    window = (ROOT / "desktop-shell" / "MainWindow.xaml").read_text(
        encoding="utf-8"
    )
    gateway = (ROOT / "mcpcore" / "modules" / "gateway.py").read_text(
        encoding="utf-8"
    )

    assert '"Open MCP Core"' in strings
    assert '"MCP Core\'u Aç"' in strings
    assert "CultureInfo.CurrentUICulture" in strings
    assert "ShellStrings.FromArgs(rawArgs)" in app
    assert "_window?.ApplyStrings(_strings)" in app
    assert "LanguageChangedRequested += ApplyShellLanguage" in app
    assert '"language": normalize(s.get("language", "tr"))' in gateway
    assert 'Text="Baslatiliyor..."' not in window
    assert 'Content="Yeniden Dene"' not in window
    js = (ROOT / "mcpcore" / "web" / "static" / "js" / "app.js").read_text(
        encoding="utf-8"
    )
    security = (ROOT / "desktop-shell" / "WebViewSecurityService.cs").read_text(
        encoding="utf-8"
    )
    assert "window.mcpHost.setLanguage(lang)" in js
    assert '"language.set"' in security
    assert 'language is not ("tr" or "en")' in security


def test_single_instance_pipe_is_current_user_only_and_strict():
    source = (ROOT / "desktop-shell" / "SingleInstanceService.cs").read_text(
        encoding="utf-8"
    )
    assert "PipeOptions.CurrentUserOnly" in source
    assert "MaxPayloadChars = 1024" in source
    assert "CancelAfter(TimeSpan.FromSeconds(2))" in source
    assert 'payload.Contains("show"' not in source


def test_shell_backend_arguments_are_structured_and_config_is_normalized():
    config = (ROOT / "desktop-shell" / "AppConfig.cs").read_text(
        encoding="utf-8"
    )
    backend = (ROOT / "desktop-shell" / "PythonBackendService.cs").read_text(
        encoding="utf-8"
    )
    settings = json.loads(
        (ROOT / "desktop-shell" / "appsettings.json").read_text(encoding="utf-8")
    )

    assert settings["Backend"]["Arguments"] == ["--desktop-mode"]
    assert "StringOrArrayConverter" in config
    assert "return Normalize(cfg)" in config
    assert "backend.Port is < 1 or > 65535" in config
    assert 'Contains("--desktop-mode"' in config
    assert "psi.ArgumentList.Add(argument)" in backend
    assert "Arguments = $" not in backend
    assert 'EnvironmentVariables["MCPCORE_DESKTOP_TOKEN"]' in backend
    assert "RandomNumberGenerator.GetBytes(32)" in backend
    assert "IsAllowedLocalDashboardUri(uri)" in backend
    assert 'TryGetProperty("desktop_token"' in backend


def test_manual_mcp_dashboard_is_scan_first_and_uses_reviewed_token():
    js = (ROOT / "mcpcore" / "web" / "static" / "js" / "app.js").read_text(
        encoding="utf-8")
    scan_call = 'post("/api/install/manual/scan", payload'
    install_call = 'post("/api/install/manual", {'
    assert "function manualWizard()" in js
    assert "Tara ve Devam Et" in js
    assert "function renderManualConfigStep(scan)" in js
    assert "validateFields(fields, values)" in js
    assert "scan_id: scan.scan_id" in js
    assert js.index(scan_call) < js.index(install_call)
