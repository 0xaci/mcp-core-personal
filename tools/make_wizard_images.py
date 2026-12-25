"""Inno Setup sihirbaz gorselleri ureticisi (saf stdlib, bagimlilik yok).

Uretir:
  installer/wizard.bmp        164x314  (Welcome/Finished sol seridi)
  installer/wizard-small.bmp   55x58   (ust-sag kose logosu)

Tasarim panel temasiyla ayni: dikey mor degrade zemin + beyaz altigen halka
ve merkez dugum (MCP = baglanti merkezi). 24-bit BMP (Inno ile tam uyumlu).
"""

import math
import struct
from pathlib import Path

C_TOP = (0x9D, 0x7B, 0xFF)     # acik mor (ust)
C_BOTTOM = (0x46, 0x30, 0xB0)  # koyu mor (alt)
ACCENT = (0xC7, 0xB6, 0xFF)    # parlak vurgu


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _hex_sd(px, py):
    """Duz-tepeli altigene isaretli mesafe (birim: yaricap=1)."""
    x, y = abs(px), abs(py)
    return max(x * 0.8660254 + y * 0.5, y) - 1.0


def _cov(signed_px, soft=1.3):
    """Kenar yumusatma: negatif (ic) -> 1, pozitif (dis) -> 0."""
    if signed_px <= -soft:
        return 1.0
    if signed_px >= soft:
        return 0.0
    return (soft - signed_px) / (2 * soft)


def _compose(w, h, logo_cx, logo_cy, logo_r):
    """Degrade zemin + beyaz altigen halka/dugum; rows top->bottom (r,g,b)."""
    ring_w = logo_r * 0.115
    dot_r = logo_r * 0.30
    img = []
    for yy in range(h):
        t = yy / (h - 1) if h > 1 else 0.0
        base = _lerp(C_TOP, C_BOTTOM, t)
        row = []
        for xx in range(w):
            r, g, b = base
            nx = (xx - logo_cx) / logo_r
            ny = (yy - logo_cy) / logo_r
            # altigen halka: |SDF| ~ 0 cevresinde beyaz
            d_px = _hex_sd(nx, ny) * logo_r
            ring = _cov(abs(d_px) - ring_w)
            # merkez dugum
            dot = _cov(math.hypot(nx, ny) * logo_r - dot_r)
            a = ring if ring > dot else dot
            if a > 0.0:
                r = round(r + (255 - r) * a)
                g = round(g + (255 - g) * a)
                b = round(b + (255 - b) * a)
            row.append((r, g, b))
        img.append(row)
    return img


def _write_bmp(path: Path, img) -> None:
    """24-bit BMP (alttan-uste, satir 4 bayta hizali)."""
    h = len(img)
    w = len(img[0]) if h else 0
    pad = (4 - (w * 3) % 4) % 4
    raw = bytearray()
    for yy in range(h - 1, -1, -1):
        for (r, g, b) in img[yy]:
            raw += bytes((b, g, r))
        raw += b"\x00" * pad
    size = len(raw)
    file_hdr = b"BM" + struct.pack("<IHHI", 14 + 40 + size, 0, 0, 54)
    info_hdr = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, size,
                           2835, 2835, 0, 0)
    path.write_bytes(file_hdr + info_hdr + raw)


def main() -> None:
    out_dir = Path(__file__).resolve().parent.parent / "installer"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Buyuk: logo ustte, yatay ortali
    big = _compose(164, 314, logo_cx=82, logo_cy=104, logo_r=46)
    _write_bmp(out_dir / "wizard.bmp", big)

    # Kucuk: ortali logo
    small = _compose(55, 58, logo_cx=27.5, logo_cy=29, logo_r=21)
    _write_bmp(out_dir / "wizard-small.bmp", small)

    print(f"Sihirbaz gorselleri yazildi: {out_dir / 'wizard.bmp'} (164x314), "
          f"{out_dir / 'wizard-small.bmp'} (55x58)")


if __name__ == "__main__":
    main()
