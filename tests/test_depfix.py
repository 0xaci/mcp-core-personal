"""Zaman-capali bagimlilik onarimi testleri (mcpcore/runtimes/depfix.py).

Ag ve pip cagrilarinin tamami sahtedir; PyPI'a cikilmaz. Senaryo, sahada
gorulen sinifin birebir modeli: ust paket yayinlandiktan SONRA cikan bir
bagimlilik surumu import'u kirar (or. rapidocr_onnxruntime 1.2.3'un
VisRes'i kaldirmasi) — onarim sucluyu ust paketin yayin tarihindeki
surume indirger. Paket adlari testte rastgeledir: mantik ad-bagimsizdir.
"""

from __future__ import annotations

import io
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mcpcore.runtimes import depfix


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- imzalar --

def test_extract_offenders_cannot_import_name():
    text = ("ImportError: cannot import name 'VisRes' from "
            "'rapidocr_onnxruntime' (C:\\...\\venv\\Lib\\site-packages\\"
            "rapidocr_onnxruntime\\__init__.py)")
    assert depfix.extract_import_offenders(text) == ["rapidocr_onnxruntime"]


def test_extract_offenders_no_module_and_attribute():
    text = ("ModuleNotFoundError: No module named 'foo.bar'\n"
            "AttributeError: module 'baz.qux' has no attribute 'Thing'")
    assert depfix.extract_import_offenders(text) == ["baz", "foo"]


def test_extract_offenders_none():
    assert depfix.extract_import_offenders("exit code 1, timeout") == []
    assert depfix.extract_import_offenders("") == []


def test_spec_name_variants():
    assert depfix.spec_name("computer-control-mcp") == "computer-control-mcp"
    assert depfix.spec_name("pkg[extra]==1.2.3") == "pkg"
    assert depfix.spec_name("Pkg_Name>=2,<3") == "Pkg_Name"


# ------------------------------------------------------------ surum secimi --

HISTORY = {
    "1.0.0": _dt("2024-01-01T00:00:00"),
    "1.1.0": _dt("2024-06-01T00:00:00"),
    "1.2.0rc1": _dt("2024-07-01T00:00:00"),
    "1.2.3": _dt("2025-01-01T00:00:00"),   # capadan SONRA cikan kirici surum
}


def test_pick_downgrade_respects_anchor():
    # Ust paket 2024-09'da yayinlandi: o gun var olan en yeni stabil = 1.1.0
    got = depfix.pick_downgrade(HISTORY, _dt("2024-09-01T00:00:00"), "1.2.3")
    assert got == "1.1.0"


def test_pick_downgrade_prefers_stable_over_prerelease():
    got = depfix.pick_downgrade(HISTORY, _dt("2024-08-01T00:00:00"), "1.2.3")
    assert got == "1.1.0"          # 1.2.0rc1 daha yeni ama on-surum


def test_pick_downgrade_prerelease_when_only_option():
    history = {"1.2.0rc1": _dt("2024-07-01T00:00:00"),
               "1.2.3": _dt("2025-01-01T00:00:00")}
    got = depfix.pick_downgrade(history, _dt("2024-08-01T00:00:00"), "1.2.3")
    assert got == "1.2.0rc1"


def test_pick_downgrade_without_anchor_uses_previous_release():
    got = depfix.pick_downgrade(HISTORY, None, "1.2.3")
    assert got == "1.1.0"


def test_pick_downgrade_no_candidate():
    history = {"1.2.3": _dt("2025-01-01T00:00:00")}
    assert depfix.pick_downgrade(history, _dt("2024-01-01T00:00:00"),
                                 "1.2.3") is None


# --------------------------------------------------------- PyPI tarihcesi --

class _FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_opener(catalog):
    def opener(url, timeout=30.0, headers=None):
        for name, payload in catalog.items():
            if f"/pypi/{name}/json" in url:
                return _FakeResponse(payload)
        raise OSError(f"beklenmeyen URL: {url}")
    return opener


def _pypi_payload(uploads, yanked=()):
    return {"releases": {
        ver: [{"upload_time_iso_8601": ts + "Z",
               "yanked": ver in yanked}]
        for ver, ts in uploads.items()
    }}


def test_release_history_parses_and_skips_yanked():
    opener = _fake_opener({"some-dist": _pypi_payload(
        {"1.0.0": "2024-01-01T00:00:00", "1.1.0": "2024-06-01T00:00:00"},
        yanked={"1.1.0"})})
    got = depfix.pypi_release_history("some-dist", opener=opener)
    assert set(got) == {"1.0.0"}
    assert got["1.0.0"].tzinfo is not None


# ------------------------------------------------- uctan uca onarim akisi --

TOP = "fake-mcp-server"           # ust paket (MCP)
BAD = "fake_ocr_dep"              # import'u kirilan bagimlilik (modul adi)
BAD_DIST = "fake-ocr-dep"         # PyPI dagitim adi (normalize eslesir)

VENV_MAP = {"modules": {BAD: [BAD_DIST], "fake_mcp_server": [TOP]},
            "versions": {BAD_DIST: "1.2.3", TOP: "0.2.7"}}

CATALOG = {
    TOP: _pypi_payload({"0.2.7": "2024-09-01T00:00:00"}),
    BAD_DIST: _pypi_payload({
        "1.1.0": "2024-06-01T00:00:00",
        "1.2.3": "2025-01-01T00:00:00",   # ust paketten SONRA cikti — kirici
    }),
}

ERROR = (f"MCP sureci kapandi (cikis kodu 1) | ImportError: cannot import "
         f"name 'VisRes' from '{BAD}' (...site-packages...)")


def _fake_runner(commands, *, pip_rc=0):
    def runner(cmd, **kwargs):
        commands.append(list(cmd))
        if "-c" in cmd:               # venv dagitim haritasi sorgusu
            return subprocess.CompletedProcess(
                cmd, 0, stdout=json.dumps(VENV_MAP), stderr="")
        rc = pip_rc if "install" in cmd else 0
        return subprocess.CompletedProcess(cmd, rc, stdout="", stderr="")
    return runner


def test_repair_pins_offender_to_anchor_version(tmp_path):
    commands: list[list[str]] = []
    log = io.StringIO()
    applied = depfix.repair_import_conflict(
        tmp_path / "python.exe", TOP, ERROR, log,
        runner=_fake_runner(commands),
        opener=_fake_opener(CATALOG), no_window=0)
    assert applied == [f"{BAD_DIST}==1.1.0"]
    pin = [c for c in commands if "install" in c]
    assert pin and f"{BAD_DIST}==1.1.0" in pin[0]
    assert any("check" in c for c in commands)       # pip check kosuldu
    assert "1.2.3 -> 1.1.0" in log.getvalue()


def test_repair_noop_without_signature(tmp_path):
    commands: list[list[str]] = []
    applied = depfix.repair_import_conflict(
        tmp_path / "python.exe", TOP, "timeout beklenirken kapandi",
        io.StringIO(), runner=_fake_runner(commands),
        opener=_fake_opener(CATALOG), no_window=0)
    assert applied == []
    assert commands == []             # imza yoksa venv'e hic dokunulmaz


def test_repair_skips_when_offender_is_top_package(tmp_path):
    err = ("ImportError: cannot import name 'X' from 'fake_mcp_server' "
           "(...site-packages...)")
    applied = depfix.repair_import_conflict(
        tmp_path / "python.exe", TOP, err, io.StringIO(),
        runner=_fake_runner([]), opener=_fake_opener(CATALOG), no_window=0)
    assert applied == []              # ust paketin kendisi indirgenmez


def test_repair_network_failure_is_silent(tmp_path):
    def opener(url, timeout=30.0, headers=None):
        raise OSError("ag yok")
    log = io.StringIO()
    applied = depfix.repair_import_conflict(
        tmp_path / "python.exe", TOP, ERROR, log,
        runner=_fake_runner([]), opener=opener, no_window=0)
    assert applied == []              # onarim iptal, hata yukari sizmaz


def test_repair_pip_failure_returns_empty(tmp_path):
    commands: list[list[str]] = []
    applied = depfix.repair_import_conflict(
        tmp_path / "python.exe", TOP, ERROR, io.StringIO(),
        runner=_fake_runner(commands, pip_rc=1),
        opener=_fake_opener(CATALOG), no_window=0)
    assert applied == []


# ----------------------------------------------- RuntimesModule seam'i ----

def test_runtimes_module_seam(tmp_path, monkeypatch):
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    root = tmp_path / "mcp"
    venv_bin = root / "package" / "venv" / (
        "Scripts" if __import__("sys").platform == "win32" else "bin")
    venv_bin.mkdir(parents=True)
    py = venv_bin / ("python.exe" if __import__("sys").platform == "win32"
                     else "python")
    py.write_text("")
    log_file = tmp_path / "install.log"
    log_file.write_text("", encoding="utf-8")

    calls = {}

    def fake_repair(venv_py, package, error_text, log, **kw):
        calls["venv_py"] = Path(venv_py)
        calls["package"] = package
        return ["dep==1.0"]

    monkeypatch.setattr(depfix, "repair_import_conflict", fake_repair)
    ok = rt.repair_pip_import_conflict(root, "fake-mcp-server",
                                       log_file, ERROR)
    assert ok is True
    assert calls["package"] == "fake-mcp-server"
    assert "onarimi uygulandi" in log_file.read_text(encoding="utf-8")


def test_runtimes_module_seam_no_venv(tmp_path):
    from mcpcore.modules.runtimes import RuntimesModule
    rt = RuntimesModule()
    assert rt.repair_pip_import_conflict(
        tmp_path / "yok", "pkg", tmp_path / "l.log", ERROR) is False
