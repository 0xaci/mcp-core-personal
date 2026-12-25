"""i18n kapsam denetimi (genis): render bolgesindeki TUM Turkce-iceren statik
metin parcalarini (backtick HTML metni dahil) cikarir ve EN + EN_FRAG kapsamini
test eder. translateTree calisma aninda text node'lari cevirir; bir parca ne tam
EN anahtari ne de EN_FRAG ile kapsanmiyorsa EN modunda Turkce kalir."""
import re

lines = open("mcpcore/modules/dashboard.py", encoding="utf-8").read().split("\n")


def seg(a, b):
    return "\n".join(lines[a - 1:b])


def find(marker):
    for i, ln in enumerate(lines, 1):
        if ln.startswith(marker):
            return i
    return -1


en_start = find("const EN = {")
frag_start = find("const EN_FRAG = {")
norm_start = find("const EN_NORM")
icons_start = find("const ICONS = {")
en_block = seg(en_start, frag_start - 1)
frag_block = seg(frag_start, norm_start - 1)

key_re = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')


def unesc(s):
    try:
        return s.encode().decode("unicode_escape") if "\\" in s else s
    except Exception:
        return s


EN_keys = set(unesc(m.group(1)) for m in key_re.finditer(en_block))
EN_norm = {re.sub(r"\s+", " ", k) for k in EN_keys}
FRAG = {}
for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"', frag_block):
    FRAG[unesc(m.group(1))] = m.group(2)
frag_keys = sorted(FRAG, key=len, reverse=True)

TR = set("çğışöüÇĞİŞÖÜ")


def has_tr(s):
    return any(c in TR for c in s)


def covered(s):
    k = s.strip()
    if not has_tr(k):
        return True
    if k in EN_keys or re.sub(r"\s+", " ", k) in EN_norm:
        return True
    out = s
    for f in frag_keys:
        if f in out:
            out = out.replace(f, FRAG[f])
    return not has_tr(out)


# --- render bolgesi: ICONS'tan sonrasi (ceviri sozlukleri haric) ---
render = "\n".join(lines[icons_start:])
# JS yorumlarini cikar (Turkce yorumlar gorunur metin DEGIL)
render = re.sub(r"/\*.*?\*/", " ", render, flags=re.S)
render = re.sub(r"//[^\n]*", " ", render)
# ${...} interpolasyonlarini placeholder ile degistir (ic ice olmayan -> en ic)
prev = None
while prev != render:
    prev = render
    render = re.sub(r"\$\{[^{}]*\}", "\x00", render)

# statik metin parcalari: tag/string/interp sinirlari arasi.
# NOT: tek tirnak (') AYIRICI DEGIL — Turkce ek kesmesi (MCP'leri, Runtime'lari)
# kelimeyi bolmesin; aksi halde sahte parca uretir.
runs = re.split(r'[<>"`\x00\n]', render)
cands = set()
for r in runs:
    t = r.strip()
    if len(t) >= 2 and has_tr(t) and not t.startswith(("http", "api", "/", "$")):
        cands.add(t)

miss = sorted(s for s in cands if not covered(s))
print(f"EN={len(EN_keys)} FRAG={len(frag_keys)} aday={len(cands)} KAPSANMAYAN={len(miss)}")
for s in miss:
    print(repr(s[:96]))
