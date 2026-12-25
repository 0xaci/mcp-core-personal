"""mcpcore.runtimes paketi testleri (sozlesmeleri).

Kapsam: runtime gereksinim normalizasyonu, runtime_hash degisim kurallari,
yol dogrulama (ag/OneDrive/mod kurallari), guvenli uv env/cwd katmani ve
surum-bagimsiz Python cozumu. Calistirma: python -m pytest tests -q
"""

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    from mcpcore import paths

    monkeypatch.setenv("MCPCORE_HOME", str(tmp_path / "home"))
    paths.reset_resolver()
    yield tmp_path / "home"
    paths.reset_resolver()


# -- gereksinim modeli ------------------------------------------------

def test_pip_recipe_requires_python_and_uv_not_node():
    from mcpcore.runtimes import normalize_requirement

    req = normalize_requirement(
        {"type": "pip", "package": "example-server",
         "runtime_requirements": {"python": {"specifier": ">=3.10,<3.14"}}},
        package_id="example", package_version="1.2.0")

    assert req.package_type == "pip"
    assert req.python.required and req.uv.required
    assert not req.node.required
    assert req.python.version_range == ">=3.10,<3.14"


def test_npm_recipe_requires_node_not_python():
    from mcpcore.runtimes import normalize_requirement

    req = normalize_requirement(
        {"type": "npx", "package": "@scope/server",
         "runtime_requirements": {"node": {"preferred": "22"}}})

    assert req.package_type == "npm"
    assert req.node.required and req.node.version == "22"
    assert not req.python.required
    assert req.npm_tool.name == "npm"


def test_npm_tool_selection_follows_recipe():
    from mcpcore.runtimes import normalize_requirement

    for tool in ("pnpm", "yarn"):
        req = normalize_requirement(
            {"type": "npm", "package": "x", "package_manager": tool})
        assert req.npm_tool.name == tool
    # bilinmeyen arac guvenli varsayilana duser
    req = normalize_requirement(
        {"type": "npm", "package": "x", "package_manager": "bower"})
    assert req.npm_tool.name == "npm"


def test_docker_and_binary_recipes_require_no_python_node():
    from mcpcore.runtimes import normalize_requirement

    docker = normalize_requirement({"type": "docker", "package": "img:tag"})
    assert docker.docker.required
    assert not docker.python.required and not docker.node.required

    binary = normalize_requirement(
        {"type": "binary",
         "binary": {"platform_assets": {"win32-x64": "https://x/a.zip"}}})
    assert binary.binary.required
    assert binary.binary.platform_assets
    assert not binary.python.required and not binary.node.required


# -- runtime hash -----------------------------------------------------

def _pip_req(version="1.0"):
    from mcpcore.runtimes import normalize_requirement

    return normalize_requirement(
        {"type": "pip", "package": "demo"},
        package_id="demo", package_version=version)


def test_runtime_hash_changes_with_python_version():
    from mcpcore.runtimes import runtime_hash

    req = _pip_req()
    a = runtime_hash(req, {"python": "3.12.4"})
    b = runtime_hash(req, {"python": "3.13.1"})
    assert a != b
    assert len(a) == 16


def test_runtime_hash_changes_with_node_version():
    from mcpcore.runtimes import normalize_requirement, runtime_hash

    req = normalize_requirement({"type": "npm", "package": "x"},
                                package_id="x", package_version="1.0")
    assert runtime_hash(req, {"node": "20.11.0"}) != \
        runtime_hash(req, {"node": "22.3.0"})


def test_runtime_hash_changes_with_package_version():
    from mcpcore.runtimes import runtime_hash

    assert runtime_hash(_pip_req("1.0"), {"python": "3.12"}) != \
        runtime_hash(_pip_req("1.1"), {"python": "3.12"})


def test_runtime_hash_stable_for_same_inputs():
    from mcpcore.runtimes import runtime_hash

    assert runtime_hash(_pip_req(), {"python": "3.12"}) == \
        runtime_hash(_pip_req(), {"python": "3.12"})


# -- yol dogrulama ------------------------------------------------------

def test_validate_rejects_relative_and_network_paths(tmp_path):
    from mcpcore.runtimes import RuntimePathError, validate_runtime_path

    with pytest.raises(RuntimePathError, match="mutlak"):
        validate_runtime_path("goreli/yol", probe=False)
    with pytest.raises(RuntimePathError, match="ag yolu"):
        validate_runtime_path(r"\\sunucu\paylasim\runtime", probe=False)


def test_validate_rejects_onedrive(monkeypatch, tmp_path):
    from mcpcore.runtimes import RuntimePathError, validate_runtime_path

    od = tmp_path / "OneDrive"
    od.mkdir()
    monkeypatch.setenv("OneDrive", str(od))
    with pytest.raises(RuntimePathError, match="OneDrive"):
        validate_runtime_path(od / "runtimes", probe=False)


def test_validate_user_mode_rejects_system_roots(monkeypatch, tmp_path):
    from mcpcore import paths
    from mcpcore.runtimes import RuntimePathError, validate_runtime_path

    if sys.platform != "win32":
        pytest.skip("Windows sistem koku kurali")
    pf = tmp_path / "Program Files"
    pf.mkdir()
    monkeypatch.setenv("ProgramFiles", str(pf))
    with pytest.raises(RuntimePathError, match="kullanici kurulum modu"):
        validate_runtime_path(pf / "MCP", mode=paths.MODE_USER, probe=False)
    # machine modda ayni yol serbesttir (statik kontroller gecer).
    validate_runtime_path(pf / "MCP", mode=paths.MODE_MACHINE, probe=False)


def test_validate_probes_io_on_good_path(tmp_path):
    from mcpcore.runtimes import validate_runtime_path

    target = tmp_path / "runtimes" / "python"
    result = validate_runtime_path(target, purpose="test")
    assert result == target
    assert target.is_dir()
    assert not list(target.iterdir())        # probe dosyalari temizlendi


# -- guvenli uv katmani -------------------------------------------------

def test_uv_env_comes_from_central_resolver(temp_home):
    from mcpcore import paths
    from mcpcore.runtimes import build_safe_uv_env

    env = build_safe_uv_env()
    r = paths.resolver()
    assert env["UV_DATA_DIR"] == str(r.uv_data_dir)
    assert env["UV_PYTHON_INSTALL_DIR"] == str(r.uv_python_install_dir)
    assert env["UV_CACHE_DIR"] == str(r.uv_cache_dir)
    assert env["UV_TOOL_DIR"] == str(r.uv_tool_dir)
    assert env["UV_PYTHON_BIN_DIR"] == str(r.uv_bin_dir)
    assert env["UV_LINK_MODE"] == "copy"
    assert env["UV_NO_CONFIG"] == "1"
    assert env["UV_VENV_RELOCATABLE"] == "0"
    # kullanici env'i deterministik davranisi BOZAMAZ
    assert str(r.runtime_root) in env["UV_DATA_DIR"]


def test_uv_cwd_is_runtime_root(temp_home):
    from mcpcore import paths
    from mcpcore.runtimes import safe_uv_cwd

    assert safe_uv_cwd() == paths.resolver().runtime_root
    assert safe_uv_cwd().is_dir()


def test_run_uv_uses_safe_env_and_cwd(monkeypatch, temp_home):
    from mcpcore import paths
    from mcpcore.runtimes import run_uv

    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr("subprocess.run", fake_run)
    proc = run_uv(["--version"])

    assert proc.returncode == 0
    assert seen["cmd"][0] == "uv"
    assert seen["cwd"] == str(paths.resolver().runtime_root)
    assert seen["env"]["UV_LINK_MODE"] == "copy"


def test_run_uv_raises_typed_untrusted_mount_error(monkeypatch):
    from mcpcore.runtimes import run_uv
    from mcpcore.runtimes.uv import UvError, UvUntrustedMountError

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, 1, "",
            "error: Failed to create Python minor version link directory; "
            "The path cannot be traversed because it contains an untrusted "
            "mount point. (os error 448)")

    monkeypatch.setattr("subprocess.run", fake_run)
    with pytest.raises(UvUntrustedMountError):
        run_uv(["python", "install", "3.11"])

    def fake_run_other(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "compiler not found")

    monkeypatch.setattr("subprocess.run", fake_run_other)
    with pytest.raises(UvError) as exc_info:
        run_uv(["pip", "install", "x"])
    assert not isinstance(exc_info.value, UvUntrustedMountError)


def test_no_uv_call_hardcodes_python_313(monkeypatch):
    """run_uv_python_install istenen HERHANGI surumu kurar."""
    from mcpcore.runtimes import run_uv_python_install

    seen = []
    monkeypatch.setattr(
        "subprocess.run",
        lambda cmd, **kw: (seen.append(cmd),
                           subprocess.CompletedProcess(cmd, 0, "", ""))[1])
    for version in ("3.10", "3.11.9", "3.14"):
        run_uv_python_install(version)
    requested = [c[3] for c in seen if c[1:3] == ["python", "install"]]
    assert requested == ["3.10", "3.11.9", "3.14"]


def test_uv_diagnostics_reports_paths_no_secrets(temp_home):
    from mcpcore import paths
    from mcpcore.runtimes.uv import uv_diagnostics

    diag = uv_diagnostics()
    assert diag["UV_DATA_DIR"] == str(paths.resolver().uv_data_dir)
    assert diag["uv_cwd"] == str(paths.resolver().runtime_root)
    for value in diag.values():
        assert "token" not in str(value).lower()


# -- surum-bagimsiz Python cozumu ---------------------------------------

def test_default_python_minor_is_configurable(monkeypatch):
    from mcpcore.runtimes import versions

    monkeypatch.delenv("MCPCORE_DEFAULT_PYTHON", raising=False)
    assert versions.default_python_minor() == versions.DEFAULT_STABLE_PYTHON
    monkeypatch.setenv("MCPCORE_DEFAULT_PYTHON", "3.12")
    assert versions.default_python_minor() == (3, 12)
    monkeypatch.setenv("MCPCORE_DEFAULT_PYTHON", "sacma")
    assert versions.default_python_minor() == versions.DEFAULT_STABLE_PYTHON


def test_resolve_python_prefers_matching_managed(monkeypatch, temp_home):
    from mcpcore.runtimes import resolve_python
    from mcpcore.runtimes import python as pymod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(pymod, "scan_managed_pythons",
                        lambda: [("3.12.4", "C:/managed/py312/python.exe"),
                                 ("3.11.9", "C:/managed/py311/python.exe")])
    resolved = resolve_python(RuntimeSpec(required=True, version="3.11"),
                              allow_uv_install=False)
    assert resolved.source == "managed"
    assert resolved.version == "3.11.9"


def test_resolve_python_range_resolved_dynamically(monkeypatch, temp_home):
    from mcpcore.runtimes import resolve_python
    from mcpcore.runtimes import python as pymod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(pymod, "scan_managed_pythons",
                        lambda: [("3.14.0", "X"), ("3.12.4", "Y")])
    resolved = resolve_python(
        RuntimeSpec(required=True, version_range=">=3.10,<3.14"),
        allow_uv_install=False)
    assert resolved.version == "3.12.4"      # 3.14 aralik DISI, atlandi


def test_resolve_python_wrong_version_rejected(monkeypatch, temp_home):
    from mcpcore.runtimes import resolve_python
    from mcpcore.runtimes import python as pymod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(pymod, "scan_managed_pythons",
                        lambda: [("3.12.4", "X")])
    monkeypatch.setattr(pymod, "scan_system_pythons",
                        lambda: [("3.12.4", "Y")])
    with pytest.raises(RuntimeError, match="3.13"):
        resolve_python(RuntimeSpec(required=True, version="3.13"),
                       allow_uv_install=False)


def test_validate_venv_interpreter_rejects_mismatch(monkeypatch, tmp_path):
    from mcpcore.runtimes import validate_venv_interpreter
    from mcpcore.runtimes import python as pymod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(pymod, "_exe_version", lambda _exe: "3.12.4")
    with pytest.raises(RuntimeError, match="uyusmuyor"):
        validate_venv_interpreter(tmp_path / "venv" / "python.exe",
                                  RuntimeSpec(required=True, version="3.11"))
    # eslesen surum sorunsuz doner
    got = validate_venv_interpreter(tmp_path / "venv" / "python.exe",
                                    RuntimeSpec(required=True, version="3.12"))
    assert got == "3.12.4"


# -- yonetilen runtime staging + atomik terfi ---------------------------

def test_install_node_stages_under_runtime_root(monkeypatch, temp_home):
    """Indirme/cikarma hedefle AYNI kokteki .staging altinda yapilir,
    dogrulama sonrasi atomik terfi edilir ve staging temizlenir."""
    import zipfile

    from mcpcore import net, paths
    from mcpcore.modules.runtimes import RuntimesModule

    if sys.platform != "win32":
        pytest.skip("zip yerlesimi Windows asset'ine gore")

    rt = RuntimesModule()
    monkeypatch.setattr(rt, "rescan", lambda: {})
    rt._found = {"node": "node.exe", "npx": "npx.cmd"}
    staging_seen = {}

    def fake_download(url, target, **kw):
        staging_seen["archive"] = Path(target)
        with zipfile.ZipFile(target, "w") as zf:
            for name in ("node.exe", "npm.cmd", "npx.cmd"):
                zf.writestr(f"node-v22.3.0-win-x64/{name}", "bin")

    monkeypatch.setattr(net, "download", fake_download)
    rt.install_node(version="v22.3.0")

    runtime_root = paths.resolver().runtime_root
    # arsiv .staging altina indirildi (home()/downloads DEGIL)
    assert staging_seen["archive"].is_relative_to(runtime_root / ".staging")
    # hedef aktive edildi, staging temizlendi
    assert (runtime_root / "node" / "node.exe").is_file()
    assert not list((runtime_root / ".staging").glob("node-*"))


# -- uv'suz dogrudan CPython kurulumu (os error 448 kesin cozumu) ---------------

def _fake_assets():
    mk = lambda v: {  # noqa: E731
        "name": f"cpython-{v}+20260702-x86_64-pc-windows-msvc-install_only.tar.gz",
        "browser_download_url": f"https://example.test/{v}.tar.gz"}
    return [
        mk("3.13.2"), mk("3.13.9"), mk("3.12.7"),
        {"name": "cpython-3.13.9+20260702-x86_64-pc-windows-msvc-"
                 "install_only_stripped.tar.gz",
         "browser_download_url": "https://example.test/strip.tar.gz"},
        {"name": "cpython-3.13.9+20260702-aarch64-pc-windows-msvc-"
                 "install_only.tar.gz",
         "browser_download_url": "https://example.test/arm.tar.gz"},
    ]


def test_python_fetch_resolves_minor_to_newest_patch(monkeypatch):
    from mcpcore.runtimes import python_fetch as pf

    monkeypatch.setattr(pf.platform, "machine", lambda: "AMD64")
    version, url = pf.resolve_windows_asset("3.13", assets=_fake_assets())
    assert version == "3.13.9"                    # en yeni yama; stripped/arm elenir
    assert url.endswith("3.13.9.tar.gz")
    version, _ = pf.resolve_windows_asset("3.12.7", assets=_fake_assets())
    assert version == "3.12.7"                    # kesin surum birebir
    with pytest.raises(RuntimeError, match="9.9"):
        pf.resolve_windows_asset("9.9", assets=_fake_assets())


def test_python_fetch_installs_direct_without_uv(monkeypatch, temp_home):
    """Arsiv indirilir, guvenli acilir, hedefe JUNCTION'SIZ tasinir; ikinci
    cagri indirme yapmadan mevcut kurulumu dondurur."""
    import io
    import tarfile

    from mcpcore import net, paths
    from mcpcore.runtimes import python_fetch as pf

    monkeypatch.setattr(pf.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(pf, "fetch_release_assets", _fake_assets)
    downloads = {"n": 0}

    def fake_download(url, target, **kw):
        downloads["n"] += 1
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            data = b"exe"
            for name in ("python/python.exe", "python/Lib/os.py"):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        Path(target).write_bytes(buf.getvalue())

    monkeypatch.setattr(net, "download", fake_download)

    exe = Path(pf.install_python_direct("3.13"))

    root = paths.resolver().python_runtime_root
    assert exe == root / "cpython-3.13.9-windows-x86_64-direct" / "python.exe"
    assert exe.is_file()
    assert (exe.parent / "Lib" / "os.py").is_file()
    assert not list((paths.resolver().runtime_root / ".staging").glob("*"))
    # Ikinci cagri: indirme YOK, ayni yol doner.
    assert Path(pf.install_python_direct("3.13")) == exe
    assert downloads["n"] == 1


def test_python_fetch_rejects_unsafe_archive(monkeypatch, temp_home, tmp_path):
    import io
    import tarfile

    from mcpcore.runtimes import python_fetch as pf

    evil = tmp_path / "evil.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"x"))
    evil.write_bytes(buf.getvalue())
    with pytest.raises(RuntimeError, match="Guvensiz"):
        pf._safe_extract_tar(evil, tmp_path / "out")


@pytest.mark.parametrize("member_type", [tarfile.SYMTYPE, tarfile.LNKTYPE])
def test_python_fetch_rejects_archive_links(tmp_path, member_type):
    """A link member cannot redirect a later runtime file outside staging."""
    import io
    from mcpcore.runtimes import python_fetch as pf

    archive = tmp_path / "linked.tar"
    with tarfile.open(archive, "w") as tf:
        link = tarfile.TarInfo("python/link")
        link.type = member_type
        link.linkname = "../../outside"
        tf.addfile(link)
        payload = tarfile.TarInfo("python/link/escaped.exe")
        payload.size = 1
        tf.addfile(payload, io.BytesIO(b"x"))

    with pytest.raises(RuntimeError, match="Guvensiz"):
        pf._safe_extract_tar(archive, tmp_path / "out")
    assert not (tmp_path / "outside" / "escaped.exe").exists()


# -- surum-bagimsiz Node cozumu -----------------------------------------

def test_resolve_node_exact_and_range(monkeypatch, temp_home):
    from mcpcore.runtimes import resolve_node
    from mcpcore.runtimes import node as nodemod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(nodemod, "scan_managed_nodes",
                        lambda: [("22.3.0", "N22"), ("20.11.1", "N20")])
    monkeypatch.setattr(nodemod, "find_npm_tool",
                        lambda tool, exe: f"{tool}.cmd")

    exact = resolve_node(RuntimeSpec(required=True, version="20"))
    assert exact.version == "20.11.1" and exact.source == "managed"

    ranged = resolve_node(RuntimeSpec(required=True, version_range=">=21"))
    assert ranged.version == "22.3.0"


def test_resolve_node_wrong_version_rejected(monkeypatch, temp_home):
    from mcpcore.runtimes import resolve_node
    from mcpcore.runtimes import node as nodemod
    from mcpcore.runtimes.requirements import RuntimeSpec

    monkeypatch.setattr(nodemod, "scan_managed_nodes",
                        lambda: [("18.19.0", "N18")])
    monkeypatch.setattr(nodemod, "scan_system_node", lambda: None)
    with pytest.raises(RuntimeError):
        resolve_node(RuntimeSpec(required=True, version_range=">=22"))


def test_installed_package_version_reads_npm_package_json(tmp_path):
    from mcpcore.modules.runtimes import RuntimesModule

    meta = (tmp_path / "package" / "node_modules" / "@scope" / "demo"
            / "package.json")
    meta.parent.mkdir(parents=True)
    meta.write_text('{"name":"@scope/demo","version":"3.4.5"}',
                    encoding="utf-8")

    assert RuntimesModule.installed_package_version(
        "npx", "@scope/demo@latest", tmp_path) == "3.4.5"


def test_installed_package_version_reads_pip_dist_info(tmp_path):
    from mcpcore.modules.runtimes import RuntimesModule

    dist = (tmp_path / "package" / "venv" / "Lib" / "site-packages"
            / "demo_pkg-2.7.1.dist-info")
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: demo-pkg\nVersion: 2.7.1\n",
        encoding="utf-8")

    assert RuntimesModule.installed_package_version(
        "pip", "demo_pkg[extra]>=2,<3", tmp_path) == "2.7.1"
