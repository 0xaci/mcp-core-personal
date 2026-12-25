"""Surum ayristirma ve aralik eslestirme (python + node/semver).

Saf fonksiyonlar; hicbir mcpcore moduluna bagimli degildir. Node aralik
mantigi `mcpcore.modules.runtimes` icindeki eski statik metodlardan buraya
tasinmistir (oradaki adlar buraya delege eder — mevcut davranis korunur).
"""

from __future__ import annotations

import os
import re

VersionTuple = tuple[int, ...]

#: Uygulama-geneli GUVENLI varsayilan Python minor'u — TEK tanim noktasi.
#: Yalniz tarif/metadata hicbir kisit vermediginde kullanilan fallback'tir;
#: hicbir zaman "tek desteklenen surum" degildir. En yeni minor bilerek
#: secilmez (pip MCP'lerinde wheel/transitif bagimlilik uyum riski).
DEFAULT_STABLE_PYTHON: tuple[int, int] = (3, 13)


def default_python_minor() -> tuple[int, int]:
    """Yapilandirilabilir uygulama varsayilani (kisitsiz tariflerde fallback).

    MCPCORE_DEFAULT_PYTHON=3.12 gibi bir env degeriyle degistirilebilir;
    tarifin istedigi surum/aralik HER ZAMAN onceliklidir."""
    raw = os.environ.get("MCPCORE_DEFAULT_PYTHON", "").strip()
    if raw:
        v = parse_version(raw)
        if v is not None and len(v) >= 2 and v[0] == 3:
            return (v[0], v[1])
    return DEFAULT_STABLE_PYTHON


def parse_version(text: str) -> VersionTuple | None:
    """'v22.3.1' / '3.12' / '1.2.3-beta' -> (22,3,1) / (3,12) / (1,2,3)."""
    m = re.match(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text or "").strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups() if g is not None)


def _pad3(t: VersionTuple) -> tuple[int, int, int]:
    return (t + (0, 0, 0))[:3]  # type: ignore[return-value]


# -- Node / semver ----------------------------------------------------------

def node_range_bounds(raw: str) -> tuple | None:
    """Tek bir semver araligini (low_inclusive, high_exclusive) sinirlarina
    cevir; cozulemezse None. ``^``/``~``/``x``/kesin surum/karsilastiricilar
    (>=,<=,>,<) desteklenir. ``>``/``<=`` patch seviyesinde yaklasiktir
    (engine kontrolu icin yeterli)."""
    raw = str(raw or "").strip()
    m = re.fullmatch(r"\^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", raw)
    if m:
        a, b, c = int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)
        if a > 0:
            return ((a, b, c), (a + 1, 0, 0))
        if b > 0:
            return ((a, b, c), (a, b + 1, 0))
        return ((a, b, c), (a, b, c + 1))
    m = re.fullmatch(r"~v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", raw)
    if m:
        a, b, c = int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)
        if m.group(2) is not None:
            return ((a, b, c), (a, b + 1, 0))
        return ((a, b, c), (a + 1, 0, 0))
    # X / X.x / X.Y / X.Y.Z (tek token, karsilastirici yok)
    m = re.fullmatch(r"v?(\d+)(?:\.(\d+|x|\*))?(?:\.(\d+|x|\*))?", raw)
    if m:
        a = int(m.group(1))
        g2, g3 = m.group(2), m.group(3)
        if g2 in (None, "x", "*"):
            return ((a, 0, 0), (a + 1, 0, 0))
        b = int(g2)
        if g3 in (None, "x", "*"):
            return ((a, b, 0), (a, b + 1, 0))
        c = int(g3)
        return ((a, b, c), (a, b, c + 1))
    # karsilastirici tabanli AND araligi: ">=20 <23" gibi
    if re.fullmatch(r"(\s*(>=|<=|>|<)\s*v?\d+(\.\d+){0,2}\s*)+", raw):
        low = high = None
        for op, mj, mn, pt in re.findall(
                r"(>=|<=|>|<)\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", raw):
            t = (int(mj), int(mn or 0), int(pt or 0))
            if op == ">=":
                low = t if low is None or t > low else low
            elif op == ">":
                tt = (t[0], t[1], t[2] + 1)
                low = tt if low is None or tt > low else low
            elif op == "<":
                high = t if high is None or t < high else high
            elif op == "<=":
                tt = (t[0], t[1], t[2] + 1)
                high = tt if high is None or tt < high else high
        return (low, high)
    return None


def node_satisfies(version: str, spec: str) -> bool | None:
    """Kurulu node ``version`` (or. ``v22.3.1``), ``spec`` (engines.node)
    araligini sagliyor mu? ``>=,>,<=,<``, ``^``, ``~``, ``X.x`` ve ``||``
    desteklenir. Cozulemeyen durumda ``None`` (bilinmiyor) -> cagiran ZORLA
    bloklamaz; yalniz uyarir."""
    vm = parse_version(version)
    raw = str(spec or "").strip()
    if vm is None:
        return None
    if not raw:
        return None                       # spec yok -> bilinmiyor
    if raw in ("*", "x") or raw.lower() == "latest":
        return True                       # acik 'herhangi' -> saglanir
    cur = _pad3(vm)
    if "||" in raw:
        res = [node_satisfies(version, part)
               for part in (p.strip() for p in raw.split("||")) if part]
        if any(r is True for r in res):
            return True
        if res and all(r is False for r in res):
            return False
        return None
    bounds = node_range_bounds(raw)
    if bounds is None:
        return None
    low, high = bounds
    if low is not None and cur < low:
        return False
    if high is not None and cur >= high:
        return False
    return True


# -- Python -----------------------------------------------------------------

def python_in_range(value: tuple[int, int],
                    lo: tuple[int, int] | None,
                    hi: tuple[int, int] | None) -> bool:
    """minor-tuple ``value``, [lo, hi) araliginda mi? (hi haric ust sinir)"""
    if lo is not None and value < lo:
        return False
    if hi is not None and value >= hi:
        return False
    return True


def parse_python_specifier(spec: str) -> tuple[tuple[int, int] | None,
                                               tuple[int, int] | None]:
    """pip tarzi requires-python belirtecini (lo_incl, hi_excl) minor
    sinirlarina indir. Desteklenen operatorler: >=, >, <=, <, ==, ~=.
    Cozulemez parcalar atlanir (yumusak); hic sinir cikmazsa (None, None).

    HERHANGI bir Python surumu icin gecerlidir — 3.13'e ozel kural yok.
    """
    lo: tuple[int, int] | None = None
    hi: tuple[int, int] | None = None
    for op, mj, mn in re.findall(
            r"(>=|<=|==|~=|>|<)\s*(\d+)(?:\.(\d+))?", str(spec or "")):
        t = (int(mj), int(mn or 0))
        if op == ">=":
            lo = t if lo is None or t > lo else lo
        elif op == ">":
            tt = (t[0], t[1] + 1)
            lo = tt if lo is None or tt > lo else lo
        elif op == "<":
            hi = t if hi is None or t < hi else hi
        elif op == "<=":
            tt = (t[0], t[1] + 1)
            hi = tt if hi is None or tt < hi else hi
        elif op == "==":
            lo = t if lo is None or t > lo else lo
            tt = (t[0], t[1] + 1)
            hi = tt if hi is None or tt < hi else hi
        elif op == "~=":                    # ~=3.11 -> >=3.11,<4.0
            lo = t if lo is None or t > lo else lo
            tt = (t[0] + 1, 0)
            hi = tt if hi is None or tt < hi else hi
    return lo, hi


def python_satisfies(version: str | tuple, specifier: str) -> bool | None:
    """Verilen python surumu (or. '3.12' / (3,12,4)) belirteci sagliyor mu?
    Belirtec bos -> None (kisit yok)."""
    if not str(specifier or "").strip():
        return None
    v = version if isinstance(version, tuple) else parse_version(str(version))
    if v is None:
        return None
    lo, hi = parse_python_specifier(specifier)
    return python_in_range((v[0], v[1] if len(v) > 1 else 0), lo, hi)
