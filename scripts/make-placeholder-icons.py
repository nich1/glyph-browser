#!/usr/bin/env python3
"""Draw Glyph's placeholder icons: a white letter G on a solid colour.

    scripts/make-placeholder-icons.py [--out DIR]

Writes every image file the branding directory needs (PNG, ICO, ICNS, BMP and
SVG, at the sizes Firefox's browser/branding/unofficial uses) into DIR,
default branding/glyph/. Uses only the Python standard library, and the
output is the same on every run.

These are stand-ins until the real logo set arrives; branding/glyph/README.md
says how to replace them. Once the real files are in, this script is no
longer needed (running it again would overwrite them).
"""

import argparse
import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Colours, as (R, G, B).
INDIGO = (79, 70, 229)
DARK = (46, 16, 101)
WHITE = (255, 255, 255)
PAGE = (244, 244, 245)
PALE = (238, 242, 255)

# Each style: background colour, letter colour, and the background shape:
# "tile" fills the whole image (Windows tiles, installer art), "icon" is a
# rounded square with a margin (application icons).
STYLES = {
    "app": (INDIGO, WHITE, "icon"),
    "private": (DARK, WHITE, "icon"),
    "document": (PAGE, INDIGO, "icon"),
    "tile": (INDIGO, WHITE, "tile"),
    "private-tile": (DARK, WHITE, "tile"),
    "plain": (PALE, None, "tile"),
}

# The letter, in units of the image's shorter side, y pointing down:
# a ring open at the upper right, and a bar from the centre to the right.
CX = CY = 0.5
R_OUT, R_IN = 0.30, 0.22
GAP_FROM, GAP_TO = 8.0, 60.0  # degrees, counterclockwise from the +x axis
BAR_TOP, BAR_BOTTOM, BAR_LEFT = 0.46, 0.54, 0.56

MARGIN, CORNER = 0.06, 0.20  # rounded square of "icon" style


def in_letter(u, v):
    if BAR_LEFT <= u <= CX + R_OUT and BAR_TOP <= v <= BAR_BOTTOM:
        return True
    dx, dy = u - CX, v - CY
    r = math.hypot(dx, dy)
    if not R_IN <= r <= R_OUT:
        return False
    angle = math.degrees(math.atan2(-dy, dx))
    return not GAP_FROM < angle < GAP_TO


def in_rounded_square(u, v):
    half = 0.5 - MARGIN
    dx = max(abs(u - 0.5) - (half - CORNER), 0.0)
    dy = max(abs(v - 0.5) - (half - CORNER), 0.0)
    if abs(u - 0.5) > half or abs(v - 0.5) > half:
        return False
    return dx * dx + dy * dy <= CORNER * CORNER


def render(width, height, style):
    """Return rows of (R, G, B, A) tuples."""
    bg, fg, shape = STYLES[style]
    side = min(width, height)
    ox, oy = (width - side) / 2, (height - side) / 2
    if fg is None:
        return [[bg + (255,)] * width for _ in range(height)]
    ss = 4 if side <= 64 else 2  # samples per axis, for anti-aliasing
    n = ss * ss
    offsets = [(i + 0.5) / ss for i in range(ss)]
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            back = letter = 0
            for sy in offsets:
                v = (y + sy - oy) / side
                for sx in offsets:
                    u = (x + sx - ox) / side
                    inside = shape == "tile" or in_rounded_square(u, v)
                    if inside:
                        back += 1
                        if 0 <= u <= 1 and 0 <= v <= 1 and in_letter(u, v):
                            letter += 1
            if back == 0:
                row.append((0, 0, 0, 0))
                continue
            t = letter / back
            rgb = tuple(round(b + (f - b) * t) for b, f in zip(bg, fg))
            row.append(rgb + (round(255 * back / n),))
        rows.append(row)
    return rows


_cache = {}


def image(width, height, style):
    key = (width, height, style)
    if key not in _cache:
        _cache[key] = render(width, height, style)
    return _cache[key]


# --- Encoders -------------------------------------------------------------------


def png(rows, alpha=True):
    height, width = len(rows), len(rows[0])
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for px in row:
            raw.extend(px if alpha else px[:3])

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def ico_dib(rows):
    """A 32-bit BGRA DIB with an empty AND mask, as stored inside .ico."""
    height, width = len(rows), len(rows[0])
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = bytearray()
    for row in reversed(rows):
        for r, g, b, a in row:
            pixels.extend((b, g, r, a))
    mask_row = ((width + 31) // 32) * 4
    return header + bytes(pixels) + bytes(mask_row * height)


def ico(sizes, style):
    """Sizes below 256 as DIBs, 256 as PNG, like Firefox's own icons."""
    entries = []
    for s in sizes:
        rows = image(s, s, style)
        entries.append((s, png(rows) if s >= 256 else ico_dib(rows)))
    out = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    for s, data in entries:
        dim = 0 if s >= 256 else s
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(data for _, data in entries)


# PNG-based ICNS element types and their pixel sizes.
ICNS_TYPES = [
    (b"icp4", 16), (b"icp5", 32), (b"ic11", 32), (b"ic12", 64),
    (b"ic07", 128), (b"ic13", 256), (b"ic08", 256), (b"ic14", 512),
    (b"ic09", 512), (b"ic10", 1024),
]


def icns(style):
    body = b""
    for kind, s in ICNS_TYPES:
        data = png(image(s, s, style))
        body += kind + struct.pack(">I", len(data) + 8) + data
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def bmp(rows):
    """24-bit uncompressed BMP, as the NSIS installer expects."""
    height, width = len(rows), len(rows[0])
    stride = (width * 3 + 3) // 4 * 4
    pixels = bytearray()
    for row in reversed(rows):
        line = bytearray()
        for r, g, b, a in row:
            # Flatten onto white: BMP here has no alpha.
            line.extend(round(c * a / 255 + 255 * (1 - a / 255)) for c in (b, g, r))
        line.extend(bytes(stride - len(line)))
        pixels.extend(line)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    head = b"BM" + struct.pack("<IHHI", 14 + len(info) + len(pixels), 0, 0, 14 + len(info))
    return head + info + bytes(pixels)


# --- SVG --------------------------------------------------------------------------

MPL_XML = (
    "<!-- This Source Code Form is subject to the terms of the Mozilla Public\n"
    "   - License, v. 2.0. If a copy of the MPL was not distributed with this\n"
    "   - file, You can obtain one at http://mozilla.org/MPL/2.0/. -->\n"
)


def hexcolour(rgb):
    return "#%02x%02x%02x" % rgb


def letter_svg_paths(size, colour):
    """The same letter as in_letter(), as SVG elements in a size x size box."""
    c = CX * size
    r_mid = (R_OUT + R_IN) / 2 * size
    width = (R_OUT - R_IN) * size
    # From the gap's lower edge, clockwise on screen (sweep 1), the long way
    # round (large arc 1) to its upper edge.
    start, end = math.radians(GAP_FROM), math.radians(GAP_TO)
    x0, y0 = c + r_mid * math.cos(start), c - r_mid * math.sin(start)
    x1, y1 = c + r_mid * math.cos(end), c - r_mid * math.sin(end)
    bar_x, bar_y = BAR_LEFT * size, BAR_TOP * size
    bar_w, bar_h = (CX + R_OUT - BAR_LEFT) * size, (BAR_BOTTOM - BAR_TOP) * size
    return (
        f'  <path d="M{x0:.1f} {y0:.1f}A{r_mid:.1f} {r_mid:.1f} 0 1 1 {x1:.1f} {y1:.1f}" '
        f'fill="none" stroke="{colour}" stroke-width="{width:.1f}"/>\n'
        f'  <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
        f'fill="{colour}"/>\n'
    )


def logo_svg():
    size = 256
    half = (0.5 - MARGIN) * size
    corner = CORNER * size
    return (
        MPL_XML
        + f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {size} {size}">\n'
        f'  <rect x="{size / 2 - half:.1f}" y="{size / 2 - half:.1f}" width="{2 * half:.1f}" '
        f'height="{2 * half:.1f}" rx="{corner:.1f}" fill="{hexcolour(INDIGO)}"/>\n'
        + letter_svg_paths(size, hexcolour(WHITE))
        + "</svg>\n"
    )


def wordmark_svg():
    # context-fill: the about dialog and about:privatebrowsing colour it.
    return (
        MPL_XML
        + '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 372 99">\n'
        '  <text x="0" y="80" fill="context-fill" font-family="sans-serif" '
        'font-size="96" font-weight="bold">Glyph</text>\n'
        "</svg>\n"
    )


def document_pdf_svg():
    return (
        MPL_XML
        + '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">\n'
        '  <path d="M38 9h126l54 54v185H38z" fill="#fafafa" stroke="#80808e" stroke-width="3"/>\n'
        f'  <rect x="38" y="150" width="180" height="60" fill="{hexcolour(INDIGO)}"/>\n'
        '  <text x="128" y="196" text-anchor="middle" fill="#fff" font-family="sans-serif" '
        'font-size="44" font-weight="bold">PDF</text>\n'
        "</svg>\n"
    )


# --- The file list ----------------------------------------------------------------


def files():
    """(path relative to the branding directory, bytes), mirroring unofficial/."""
    out = []

    def add_png(path, w, h, style, alpha=True):
        out.append((path, png(image(w, h, style), alpha)))

    for s in (16, 22, 24, 32, 48, 64, 128, 256):
        add_png(f"default{s}.png", s, s, "app")
    add_png("VisualElements_150.png", 300, 300, "tile")
    add_png("VisualElements_70.png", 142, 142, "tile")
    add_png("PrivateBrowsing_150.png", 300, 300, "private-tile")
    add_png("PrivateBrowsing_70.png", 142, 142, "private-tile")
    add_png("background.png", 1440, 880, "plain")
    add_png("content/about.png", 300, 236, "tile", alpha=False)
    add_png("content/about-logo.png", 192, 192, "app")
    add_png("content/about-logo@2x.png", 384, 384, "app")
    add_png("content/about-logo-private.png", 192, 192, "private")
    add_png("content/about-logo-private@2x.png", 384, 384, "private")
    for name, w, h in (
        ("Document44x44.png", 44, 44),
        ("LargeTile.scale-200.png", 620, 620),
        ("MedTile.scale-200.png", 300, 300),
        ("SmallTile.scale-200.png", 142, 142),
        ("Square150x150Logo.scale-200.png", 300, 300),
        ("Square44x44Logo.altform-lightunplated_targetsize-256.png", 256, 256),
        ("Square44x44Logo.altform-unplated_targetsize-256.png", 256, 256),
        ("Square44x44Logo.scale-200.png", 88, 88),
        ("Square44x44Logo.targetsize-256.png", 256, 256),
        ("StoreLogo.scale-200.png", 100, 100),
        ("Wide310x150Logo.scale-200.png", 620, 300),
    ):
        add_png(f"msix/Assets/{name}", w, h, "document" if name.startswith("Document") else "tile")

    # File names are fixed by Firefox's build (browser/app/moz.build,
    # python/mozbuild/mozbuild/nsis.py), whatever the product is called.
    out.append(("firefox.ico", ico((16, 32, 48, 256), "app")))
    out.append(("firefox64.ico", ico((16, 32, 48, 64), "app")))
    out.append(("document.ico", ico((16, 32, 48, 256), "document")))
    out.append(("document_pdf.ico", ico((256,), "document")))
    out.append(("newtab.ico", ico((16, 32), "app")))
    out.append(("newwindow.ico", ico((16, 32), "app")))
    out.append(("pbmode.ico", ico((16, 32, 48, 256), "private")))

    out.append(("firefox.icns", icns("app")))
    out.append(("document.icns", icns("document")))
    out.append(("disk.icns", icns("app")))

    out.append(("wizHeader.bmp", bmp(image(150, 57, "tile"))))
    out.append(("wizHeaderRTL.bmp", bmp(image(150, 57, "tile"))))
    out.append(("wizWatermark.bmp", bmp(image(164, 314, "tile"))))

    out.append(("content/about-logo.svg", logo_svg().encode()))
    out.append(("content/about-wordmark.svg", wordmark_svg().encode()))
    out.append(("content/firefox-wordmark.svg", wordmark_svg().encode()))
    out.append(("content/document_pdf.svg", document_pdf_svg().encode()))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", default=str(ROOT / "branding" / "glyph"),
                        help="branding directory to write into (default: branding/glyph)")
    args = parser.parse_args()
    out = Path(args.out)
    for rel, data in files():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"wrote {path.relative_to(out).as_posix()} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
