"""MCP-CORE Personal ikon ureticisi (saf stdlib, bagimlilik yok).

Tasarim: mor degrade yuvarlak kare zemin + beyaz altigen halka + merkez
dugum ve baglanti kollari (MCP = baglanti merkezi metaforu).

Cikti: assets/icon.ico (16, 24, 32, 48, 64, 128, 256 px; 256px PNG-sikistirmali
saklanir -- Windows'un buyuk ikon onbellegi (Explorer/gorev cubugu) klasik
BMP-in-ICO formatinda 256px kareyi guvenilir okuyamayabilir; digerleri klasik
BMP-in-ICO, PyInstaller ve Windows ile tam uyumlu).
"""

import math
import struct
import zlib
from pathlib import Path

# panel temasiyla ayni mor tonlar
C_TOP = (0x9D, 0x7B, 0xFF)     # acik mor
C_BOTTOM = (0x5B, 0x3F, 0xC9)  # koyu mor
WHITE = (255, 255, 255)


def _hex_dist(px: float, py: float) -> float:
    """Duz-tepeli altigene isaretli mesafe (birim: yaricap=1)."""
    x, y = abs(px), abs(py)
    return max(x * 0.8660254 + y * 0.5, y) - 1.0


def draw(size: int) -> bytearray:
    """RGBA (satir satir, ustten alta) tampon ciz."""
    buf = bytearray(size * size * 4)
    s = size
    corner = s * 0.22          # yuvarlak kose yaricapi
    cx = cy = (s - 1) / 2
    hex_r = s * 0.30           # altigen yaricapi
    ring_w = max(s * 0.055, 1.2)
    dot_r = s * 0.085
    arm_w = max(s * 0.04, 1.0)

    for yy in range(s):
        for xx in range(s):
            # --- zemin: yuvarlak kare (SDF) ---
            qx = abs(xx - cx) - (s / 2 - corner - s * 0.04)
            qy = abs(yy - cy) - (s / 2 - corner - s * 0.04)
            d_box = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - corner
            a_bg = max(0.0, min(1.0, 0.5 - d_box))      # kenar AA
            if a_bg <= 0:
                continue
            t = yy / s
            r = C_TOP[0] + (C_BOTTOM[0] - C_TOP[0]) * t
            g = C_TOP[1] + (C_BOTTOM[1] - C_TOP[1]) * t
            b = C_TOP[2] + (C_BOTTOM[2] - C_TOP[2]) * t

            # --- on plan: altigen halka + merkez dugum + 6 kol ---
            ux, uy = (xx - cx) / hex_r, (yy - cy) / hex_r
            d_hex = _hex_dist(ux, uy) * hex_r
            a_fg = max(0.0, min(1.0, 0.75 - abs(d_hex) / ring_w))  # halka
            d_dot = math.hypot(xx - cx, yy - cy) - dot_r
            a_fg = max(a_fg, max(0.0, min(1.0, 0.5 - d_dot)))      # merkez
            for k in range(6):                                      # kollar
                ang = math.pi / 6 + k * math.pi / 3
                dxr = (xx - cx) * math.cos(ang) + (yy - cy) * math.sin(ang)
                dyr = -(xx - cx) * math.sin(ang) + (yy - cy) * math.cos(ang)
                if 0 <= dxr <= hex_r * 0.97:
                    a_fg = max(a_fg, max(0.0, min(1.0, 0.75 - abs(dyr) / arm_w)))

            r = r + (WHITE[0] - r) * a_fg
            g = g + (WHITE[1] - g) * a_fg
            b = b + (WHITE[2] - b) * a_fg

            i = (yy * s + xx) * 4
            buf[i:i + 4] = bytes((int(r), int(g), int(b), int(255 * a_bg)))
    return buf


def _ico_image(size: int, rgba: bytearray) -> bytes:
    """Tek boyutu klasik (BMP) ICO girdisi olarak paketle."""
    # BITMAPINFOHEADER: yukseklik 2x (XOR + AND maskesi), bottom-up
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                         size * size * 4, 0, 0, 0, 0)
    xor = bytearray()
    for yy in range(size - 1, -1, -1):          # bottom-up
        for xx in range(size):
            i = (yy * size + xx) * 4
            r, g, b, a = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
            xor += bytes((b, g, r, a))           # BGRA
    and_mask = bytes(((size + 31) // 32) * 4 * size)  # alpha var; maske bos
    return header + bytes(xor) + and_mask


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def _png_bytes(size: int, rgba: bytearray) -> bytes:
    raw = bytearray()
    stride = size * 4
    for yy in range(size):
        raw.append(0)
        raw.extend(rgba[yy * stride:(yy + 1) * stride])
    return b"".join([
        b"\x89PNG\r\n\x1a\n",
        _png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)),
        _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)),
        _png_chunk(b"IEND", b""),
    ])


def write_png(path: Path, size: int, rgba: bytearray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png_bytes(size, rgba))


def main() -> Path:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    png_sizes = [16, 32, 48, 128, 256, 512]
    rendered = {s: draw(s) for s in sorted(set(sizes + png_sizes))}
    # 256px kare PNG-sikistirmali saklanir (Windows buyuk ikon onbellegi
    # icin zorunlu/onerilen bicim); digerleri klasik BMP-in-ICO kalir.
    images = [
        (s, _png_bytes(s, rendered[s]) if s == 256 else _ico_image(s, rendered[s]))
        for s in sizes
    ]
    out = bytearray(struct.pack("<HHH", 0, 1, len(images)))  # ICONDIR
    offset = 6 + 16 * len(images)
    body = bytearray()
    for s, data in images:
        dim = 0 if s == 256 else s
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32,
                           len(data), offset)
        body += data
        offset += len(data)
    target = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes(out) + bytes(body))
    icons_dir = target.parent / "icons"
    for s in png_sizes:
        write_png(icons_dir / f"icon-{s}.png", s, rendered[s])
    print(f"ikon yazildi: {target} ({target.stat().st_size // 1024} KB)")
    return target


if __name__ == "__main__":
    main()
