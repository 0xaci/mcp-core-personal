"""Zaman-capali bagimlilik onarimi (import-kirilmasi sinifi, MCP-bagimsiz).

Pip MCP'lerinin cogu bagimliliklarini sabitlemez. MCP'nin yayinindan SONRA
cikan bir bagimlilik surumu API kirarsa (or. bir sinifin adi degisir),
kurulum "Successfully installed" der ama surec import aninda coker:

    ImportError: cannot import name 'X' from 'Y' (...venv...site-packages...)

Bu modul o sinifi HATA IMZASINDAN tanir ve suclu dagitimi, UST PAKETIN
KURULU SURUMUNUN YAYIN TARIHINDE var olan en yeni surumune indirger —
yani gelistiricinin fiilen test ettigi kombinasyona doner. Paket adina
ozel hicbir kural yoktur (INVARIANTS: error-signature based, data-driven);
her pip MCP'si ve her Windows makinesi icin ayni mantik calisir.

Saf/parcali tasarim: imza cikarma, modul->dagitim eslemesi, PyPI yayin
tarihcesi ve surum secimi ayri fonksiyonlardir; ag ve pip cagrilari test
icin enjekte edilebilir.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Callable

from .. import net

#: PyPI JSON API (stdlib urllib ile okunur; ek bagimlilik yok).
PYPI_JSON = "https://pypi.org/pypi/{name}/json"

#: Tek kurulumda en fazla kac farkli dagitim indirgenir (sonsuz dongu yok).
MAX_REPAIRS = 3

# Import-kirilmasi imzalari. Yalniz venv icindeki koddan gelen hatalari
# hedefleriz; modul adi Python tanimlayicisidir (paket adi DEGIL).
_RE_CANNOT_IMPORT = re.compile(
    r"cannot import name '[^']+' from '([A-Za-z_][\w.]*)'")
_RE_NO_MODULE = re.compile(r"No module named '([A-Za-z_][\w.]*)'")
_RE_ATTR_MODULE = re.compile(
    r"module '([A-Za-z_][\w.]*)' has no attribute '[^']+'")


def extract_import_offenders(text: str) -> list[str]:
    """Hata metninden suclu UST-SEVIYE modul adlarini cikar (sirali, tekil).

    Imza-tabanli: 'cannot import name', 'No module named' ve
    "module ... has no attribute" kaliplari. Donen adlar ust-seviye pakete
    indirgenir ('a.b.c' -> 'a')."""
    seen: list[str] = []
    for rx in (_RE_CANNOT_IMPORT, _RE_ATTR_MODULE, _RE_NO_MODULE):
        for match in rx.finditer(text or ""):
            top = match.group(1).split(".")[0]
            if top not in seen:
                seen.append(top)
    return seen


def spec_name(package_spec: str) -> str:
    """Pip spec'inden ('pkg[extra]==1.2', 'pkg>=1') dagitim adini cikar."""
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", package_spec or "")
    return m.group(1) if m else (package_spec or "").strip()


def _norm(name: str) -> str:
    """PEP 503 normalizasyonu (karsilastirma icin)."""
    return re.sub(r"[-_.]+", "-", (name or "").strip()).lower()


def venv_distributions(venv_py: Path, *, runner=subprocess.run,
                       no_window: int = 0) -> dict[str, Any]:
    """Venv'den {modul -> [dagitim...]} + {dagitim -> surum} haritalari.

    Venv'in KENDI yorumlayicisiyla calisir (importlib.metadata); ana surecin
    site-packages'i karismaz."""
    code = (
        "import json, importlib.metadata as md\n"
        "pd = md.packages_distributions()\n"
        "vers = {}\n"
        "for dists in pd.values():\n"
        "    for d in dists:\n"
        "        if d not in vers:\n"
        "            try: vers[d] = md.version(d)\n"
        "            except Exception: pass\n"
        "print(json.dumps({'modules': pd, 'versions': vers}))\n"
    )
    proc = runner([str(venv_py), "-c", code], capture_output=True,
                  text=True, timeout=120, creationflags=no_window)
    if proc.returncode != 0:
        raise RuntimeError(
            f"venv dagitim haritasi okunamadi: {proc.stderr.strip()[:400]}")
    return json.loads(proc.stdout.strip() or "{}")


def pypi_release_history(dist: str, *, timeout: float = 30.0,
                         opener: Callable[..., Any] | None = None
                         ) -> dict[str, datetime]:
    """PyPI'dan {surum -> ilk yukleme zamani (UTC)}; yanked dosyalar atlanir."""
    opener = opener or net.urlopen_robust
    with opener(PYPI_JSON.format(name=dist), timeout=timeout,
                headers={"Accept": "application/json"}) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    history: dict[str, datetime] = {}
    for version, files in (payload.get("releases") or {}).items():
        stamps = []
        for f in files or []:
            if f.get("yanked"):
                continue
            ts = f.get("upload_time_iso_8601") or f.get("upload_time")
            if not ts:
                continue
            try:
                dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            stamps.append(dt)
        if stamps:
            history[version] = min(stamps)
    return history


_PRERELEASE = re.compile(r"(a|b|rc|dev)\d*", re.IGNORECASE)


def _is_prerelease(version: str) -> bool:
    tail = re.sub(r"^[\d.]+", "", version)
    return bool(tail) and bool(_PRERELEASE.search(tail))


def pick_downgrade(history: dict[str, datetime], anchor: datetime | None,
                   current: str | None) -> str | None:
    """Capa tarihinde (ust paketin yayini) var olan EN YENI surumu sec.

    Kurali: yayin zamani <= capa; mevcut kurulu surumun kendisi degil;
    on-surumler ancak baska aday yoksa. Capa yoksa (PyPI'da ust paket
    bulunamadi) mevcut surumden onceki en yeni yayin secilir."""
    def candidates(allow_pre: bool) -> list[tuple[datetime, str]]:
        out = []
        for ver, ts in history.items():
            if current is not None and ver == current:
                continue
            if not allow_pre and _is_prerelease(ver):
                continue
            if anchor is not None and ts > anchor:
                continue
            if anchor is None and current is not None:
                cur_ts = history.get(current)
                if cur_ts is not None and ts >= cur_ts:
                    continue
            out.append((ts, ver))
        return sorted(out, reverse=True)
    for allow_pre in (False, True):
        found = candidates(allow_pre)
        if found:
            return found[0][1]
    return None


def repair_import_conflict(venv_py: Path, package_spec: str,
                           error_text: str, log: IO[str], *,
                           runner=subprocess.run,
                           opener: Callable[..., Any] | None = None,
                           no_window: int | None = None) -> list[str]:
    """Import-kirilmasi imzasini onar; uygulanan pin'leri doner ([] = onarim yok).

    Akis: imzadan suclu modul(ler) -> venv'de dagitima esle -> ust paketin
    kurulu surumunun PyPI yayin tarihini capa al -> sucluyu capada var olan
    en yeni surume indirger (venv pip, uv'suz — 448 makinelerinde de ayni
    yol) -> pip check. Ag/pip hatalari onarimi sessizce iptal eder (bos
    liste); asil kurulum hatasi cagirana aynen kalir."""
    if no_window is None:
        no_window = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if sys.platform == "win32" else 0)
    offenders = extract_import_offenders(error_text)
    if not offenders:
        return []
    try:
        maps = venv_distributions(venv_py, runner=runner,
                                  no_window=no_window)
        modules: dict[str, list[str]] = maps.get("modules") or {}
        versions: dict[str, str] = maps.get("versions") or {}
    except (RuntimeError, OSError, subprocess.SubprocessError,
            json.JSONDecodeError) as exc:
        log.write(f"[bilgi] Bagimlilik onarimi atlandi (venv haritasi): "
                  f"{exc}\n")
        return []
    top_name = spec_name(package_spec)
    top_version = None
    for installed_dist, ver in versions.items():
        if _norm(installed_dist) == _norm(top_name):
            top_version = ver
            break
    anchor: datetime | None = None
    try:
        if top_version is not None:
            anchor = pypi_release_history(
                top_name, opener=opener).get(top_version)
    except Exception as exc:                      # ag hatasi: capasiz devam
        log.write(f"[bilgi] Ust paket yayin tarihi alinamadi ({top_name}): "
                  f"{exc}\n")
    applied: list[str] = []
    for module in offenders[:MAX_REPAIRS]:
        dists = modules.get(module) or []
        # Modul adi dogrudan dagitim adiyla eslesiyorsa onu tercih et.
        dist: str | None = next(
            (d for d in dists if _norm(d) == _norm(module)),
            dists[0] if dists else None)
        if dist is None or _norm(dist) == _norm(top_name):
            continue                              # ust paketin kendisi/harici
        current = versions.get(dist)
        try:
            history = pypi_release_history(dist, opener=opener)
        except Exception as exc:
            log.write(f"[bilgi] PyPI tarihcesi alinamadi ({dist}): {exc}\n")
            continue
        target = pick_downgrade(history, anchor, current)
        if target is None:
            log.write(f"[bilgi] {dist} icin uyumlu eski surum bulunamadi.\n")
            continue
        log.write(
            f"[bilgi] Import kirilmasi onarimi: {dist} {current} -> {target} "
            f"(capa: {top_name} {top_version} yayin tarihi"
            f"{' yok, onceki yayin' if anchor is None else ''}).\n")
        log.flush()
        proc = runner(
            [str(venv_py), "-m", "pip", "install", f"{dist}=={target}"],
            stdout=log, stderr=log, timeout=600, creationflags=no_window)
        if getattr(proc, "returncode", 1) != 0:
            log.write(f"[bilgi] {dist}=={target} kurulamadi; onarim "
                      "uygulanmadi.\n")
            continue
        applied.append(f"{dist}=={target}")
    if applied:
        # pip check BILGI amaclidir: ust paket suclu icin minimum pinlemis
        # olsaydi cozumleyici zaten eski surumu secerdi; yeni pin metadata
        # geregi celiski gosterebilir ama calisan kombinasyon esastir.
        runner([str(venv_py), "-m", "pip", "check"],
               stdout=log, stderr=log, timeout=120,
               creationflags=no_window)
    return applied
