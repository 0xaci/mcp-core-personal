"""UI i18n tamlik regresyonu: EN modda Turkce SIZMAZ.

app.js'teki ceviri mekanizmasinin (_tphrase: exact -> normalize -> fragment
longest-first) Python simulasyonu ile tum kullanici-gorunur literaller
(toast/t/confirm + dashboard.html metin/placeholder'lari) cevrilir; sonucta
Turkce'ye ozgu karakter kaliyorsa test KIRMIZI olur ve sizan dizeyi bildirir.
Boylece gelecekte eklenen her cevirisiz dize aninda yakalanir.
Calistirma: python -m pytest tests -q
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "mcpcore" / "web" / "static" / "js" / "app.js").read_text(
    encoding="utf-8")
HTML = (ROOT / "mcpcore" / "web" / "templates" / "dashboard.html").read_text(
    encoding="utf-8")

#: Turkce'ye ozgu karakterler (EN ciktisinda gorulmemeli).
TR_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")

#: EN modda Turkce KALMASI DOGRU olan istisnalar (dil adinin kendisi vb.).
ALLOWLIST = {"Türkçe"}

_STR = r'"((?:[^"\\]|\\.)+)"'


def _pairs_of(block_name: str) -> dict[str, str]:
    """`const <NAME> = {...}` + tum `Object.assign(<NAME>, {...})` bloklarini
    ayikla (tablolar app.js'te bolum bolum genisletiliyor)."""
    bodies = re.findall(
        rf"(?:const {block_name} =|Object\.assign\({block_name},)\s*\{{(.*?)\n\}}",
        APP_JS, re.S)
    assert bodies, f"{block_name} tablosu bulunamadi"
    pairs: dict[str, str] = {}
    for body in bodies:
        for k, v in re.findall(_STR + r"\s*:\s*" + _STR, body):
            pairs[_unescape(k)] = _unescape(v)
    assert pairs, f"{block_name} tablosu bos ayiklandi"
    return pairs


def _unescape(s: str) -> str:
    return (s.replace('\\"', '"').replace("\\n", "\n")
            .replace("\\t", "\t").replace("\\\\", "\\"))


EN = _pairs_of("EN")
EN_FRAG = _pairs_of("EN_FRAG")
EN_NORM = {re.sub(r"\s+", " ", k): v for k, v in EN.items()}
FRAG_KEYS = sorted(EN_FRAG, key=len, reverse=True)


def tphrase(s: str) -> str:
    """app.js _tphrase()'in birebir Python karsiligi (EN modu)."""
    if not s:
        return s
    k = s.strip()
    if k in EN:
        return s.replace(k, EN[k])
    kc = re.sub(r"\s+", " ", k)
    if kc in EN_NORM:
        return EN_NORM[kc]
    out = s
    for f in FRAG_KEYS:
        if f in out:
            out = out.replace(f, EN_FRAG[f])
    return out


def _js_user_literals() -> list[str]:
    """Kullanici-gorunur JS literalleri: toast(...), t(...), confirm(...)."""
    out: list[str] = []
    for call in ("toast", "t", "confirm"):
        for m in re.findall(rf"\b{call}\(\s*{_STR}", APP_JS):
            out.append(_unescape(m))
    # sablon literalleri (backtick): ${...} kisimlari degisken — cikar,
    # sabit TR parcalarin fragment'larla cevrilebilir olmasi gerekir.
    for call in ("toast", "t", "confirm"):
        for m in re.findall(rf"\b{call}\(\s*`((?:[^`\\]|\\.)+)`", APP_JS):
            out.append(re.sub(r"\$\{[^}]*\}", "", m))
    return out


def _js_template_texts() -> list[str]:
    """JS sablonlarindaki STATIK DOM metinleri: `>metin<` dugumleri ve
    title/aria-label/placeholder oznitelikleri. translateTree bunlari calisma
    zamaninda dugum-bazli cevirir; tabloda karsiliksiz TR metin EN modda
    aynen sizar (canli taramada yakalanan sinifin kalici testi)."""
    out: list[str] = []
    for m in re.findall(r">([^<>`{}]+?)<", APP_JS):
        text = m.strip()
        if text:
            out.append(text)
    for attr in ("title", "aria-label", "placeholder"):
        for m in re.findall(rf'{attr}="([^"${{}}<>]+)"', APP_JS):
            out.append(m)
    return out


def _leaks(strings: list[str]) -> list[str]:
    seen: set[str] = set()
    leaks: list[str] = []
    for s in strings:
        if s in seen or s.strip() in ALLOWLIST:
            continue
        seen.add(s)
        if TR_CHARS.search(s) and TR_CHARS.search(tphrase(s)):
            leaks.append(s)
    return leaks


def test_js_user_strings_fully_translated():
    leaks = _leaks(_js_user_literals())
    assert not leaks, (
        f"{len(leaks)} JS dizesi EN modda Turkce kaliyor "
        f"(EN/EN_FRAG tablosuna ekleyin):\n" + "\n".join(
            f"  - {s!r}" for s in sorted(leaks)))


def test_js_template_texts_fully_translated():
    leaks = _leaks(_js_template_texts())
    assert not leaks, (
        f"{len(leaks)} sablon metni EN modda Turkce kaliyor "
        f"(EN/EN_FRAG tablosuna ekleyin):\n" + "\n".join(
            f"  - {s!r}" for s in sorted(leaks)))


def test_html_texts_fully_translated():
    texts = [t.strip() for t in re.findall(r">([^<>{}]+)<", HTML) if t.strip()]
    for attr in ("placeholder", "title", "aria-label"):
        texts += re.findall(rf'{attr}="([^"]+)"', HTML)
    leaks = _leaks(texts)
    assert not leaks, (
        f"{len(leaks)} HTML metni EN modda Turkce kaliyor:\n" + "\n".join(
            f"  - {s!r}" for s in sorted(leaks)))


def test_html_lang_attribute_follows_language():
    """<html lang> sabit 'tr' olamaz; gateway'in degistirdigi token olmali."""
    assert '<html lang="__MCPCORE_LANG__">' in HTML


def test_backend_failure_messages_follow_language():
    """Kurulum/guncelleme hata metinleri AKTIF DILDE uretilir: EN arayuzde
    Turkce hata sizmasi olmaz (kullanicinin bildirdigi 'Ne oldu: ... Kurulum
    etkinlestirilmedi ...' sinifi)."""
    from mcpcore import i18n
    from mcpcore.modules.installer import _install_failure_message
    from mcpcore.update.verifier import helper_failure_reason

    try:
        i18n.set_language("en")
        msg = _install_failure_message(
            "pip", RuntimeError("untrusted mount point (os error 448)"))
        assert "was not activated" in msg
        assert "guvenilmeyen" not in msg
        assert "os error 448" in msg          # teknik ayrinti korunur
        reason = helper_failure_reason({"installer_exit_code": 2})
        assert "exited with code 2" in reason

        i18n.set_language("tr")
        msg_tr = _install_failure_message(
            "pip", RuntimeError("untrusted mount point"))
        assert "guvenilmeyen baglama" in msg_tr
        assert "Kurulum etkinlestirilmedi" in msg_tr
    finally:
        i18n.set_language("tr")


def test_backend_i18n_catalog_complete():
    """Her katalog anahtari hem tr hem en icerir (eksik ceviri = kirmizi)."""
    from mcpcore.i18n import LANGS, MESSAGES

    missing = [key for key, entry in MESSAGES.items()
               if not all(entry.get(lang) for lang in LANGS)]
    assert not missing, f"eksik dil girdileri: {missing}"


def test_curated_catalog_is_translated_and_searchable_in_english():
    """Katalog aciklamalari EN arayuzde Ingilizce gorunur ve aranir."""
    import json

    from mcpcore.modules.sources import CuratedAdapter

    entries = json.loads((ROOT / "mcpcore" / "catalog" / "curated.json")
                         .read_text(encoding="utf-8"))["entries"]
    for entry in entries:
        assert tphrase(entry["description"]) == entry["description_en"], (
            entry["id"])
    for word in ("file", "database", "browser"):
        assert CuratedAdapter().search(word), word
