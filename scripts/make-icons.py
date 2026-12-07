#!/usr/bin/env python3
"""Draw Glyph's icons from its logo.

    scripts/make-icons.py [--out DIR]

Writes every image file the branding directory needs (PNG, ICO, ICNS, BMP and
SVG, at the sizes Firefox's browser/branding/unofficial uses) into DIR,
default branding/glyph/. Uses only the Python standard library, and the
output is the same on every run.

The logo is a ring in three arcs (cyan, yellow, magenta) around an angular
letter G shaded from cyan through purple and pink to yellow, on black. It is
drawn here from its geometry, measured on the owner's 1254 px artwork, so
every size is drawn sharp rather than scaled down from one picture. In the
coordinates below the ring's outer radius is 1 and y points down. Taskbar
sizes (32 px and under) get a thicker ring and wider gaps so the three arcs
still read at 16 px.

Application icons are the logo on a black disc, so it shows on light and dark
taskbars alike; tiles and installer art put it on a black field; the private
window variant uses a deep purple. Edit the geometry or colours here and run
the script again; branding/glyph/README.md lists what each file is for.
"""

import argparse
import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# --- The logo -------------------------------------------------------------------

# Artwork pixels -> logo units: centre of the ring and its outer radius.
ART_CX, ART_CY, ART_R = 620.5, 616.0, 399.0

CYAN = (0, 250, 254)
YELLOW = (255, 214, 30)
MAGENTA = (252, 41, 202)
BLACK = (0, 0, 0)
PURPLE_NIGHT = (36, 8, 64)
WHITE = (255, 255, 255)
PAGE = (244, 244, 245)
PALE = (238, 242, 255)

R_IN = 341.0 / ART_R  # inner edge of the ring
# The ring's three arcs, in degrees counterclockwise from +x (the gaps between
# them sit at about 84, 203 and 337 degrees).
ARCS = ((87.0, 200.5, CYAN), (206.0, 334.5, MAGENTA), (340.5, 441.5, YELLOW))


def _art(x, y):
    return ((x - ART_CX) / ART_R, (y - ART_CY) / ART_R)


# The letter G, one polygon, traced on the artwork.
G = [_art(x, y) for x, y in (
    (467, 418), (868, 418), (818, 488), (497, 488), (470, 521), (659, 731),
    (665, 626), (628, 578), (767, 578), (735, 628), (705, 885), (379, 524),
)]
G_BOX = (min(p[0] for p in G), min(p[1] for p in G), max(p[0] for p in G), max(p[1] for p in G))
G_EDGES = [(G[i], G[i - 1]) for i in range(len(G))]

# The letter's shading runs along (0.6, 0.8) in artwork pixels: position
# t = 0.6 x + 0.8 y, colour stops sampled from the artwork.
G_STOPS = ((620, (0, 245, 255)), (740, (60, 158, 251)), (856, (186, 29, 252)),
           (900, (253, 68, 187)), (992, (253, 144, 97)), (1111, (255, 240, 8)))


def g_colour(u, v):
    t = 0.6 * (u * ART_R + ART_CX) + 0.8 * (v * ART_R + ART_CY)
    if t <= G_STOPS[0][0]:
        return G_STOPS[0][1]
    for (t0, c0), (t1, c1) in zip(G_STOPS, G_STOPS[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            return tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))
    return G_STOPS[-1][1]


def in_g(u, v):
    if not (G_BOX[0] <= u <= G_BOX[2] and G_BOX[1] <= v <= G_BOX[3]):
        return False
    inside = False
    for (x0, y0), (x1, y1) in G_EDGES:
        if (y0 > v) != (y1 > v) and u < x0 + (v - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def ring_colour(u, v, small):
    """The arc's colour at (u, v), or None between and outside the arcs."""
    r = math.hypot(u, v)
    inner = R_IN - (0.07 if small else 0.0)  # thicker ring at taskbar sizes
    if not inner <= r <= 1.0:
        return None
    angle = math.degrees(math.atan2(-v, u)) % 360
    widen = 2.5 if small else 0.0  # wider gaps at taskbar sizes
    for start, end, colour in ARCS:
        for a in (angle, angle + 360):
            if start + widen <= a <= end - widen:
                return colour
    return None


def logo_colour(u, v, small):
    """The logo's colour at (u, v), or None where its background shows."""
    if in_g(u, v):
        return g_colour(u, v)
    return ring_colour(u, v, small)


# --- Styles ---------------------------------------------------------------------

# Each style: field colour, the shape it fills ("disc" for application icons,
# "tile" for the whole image, "page" for a document's rounded square), and the
# logo's ring radius as a fraction of the image's shorter side (0: no logo).
STYLES = {
    "app": (BLACK, "disc", 0.44),
    "private": (PURPLE_NIGHT, "disc", 0.44),
    "document": (PAGE, "page", 0.30),
    "tile": (BLACK, "tile", 0.32),
    "private-tile": (PURPLE_NIGHT, "tile", 0.32),
    "plain": (PALE, "tile", 0),
}
DISC = 1.12  # the black disc's radius, in ring radii
PAGE_MARGIN, PAGE_CORNER = 0.06, 0.20  # document style's rounded square


def in_page(x, y):
    half = 0.5 - PAGE_MARGIN
    if abs(x - 0.5) > half or abs(y - 0.5) > half:
        return False
    dx = max(abs(x - 0.5) - (half - PAGE_CORNER), 0.0)
    dy = max(abs(y - 0.5) - (half - PAGE_CORNER), 0.0)
    return dx * dx + dy * dy <= PAGE_CORNER * PAGE_CORNER


def render(width, height, style):
    """Return rows of (R, G, B, A) tuples."""
    field, shape, ring = STYLES[style]
    side = min(width, height)
    small = side <= 32
    if shape == "disc":
        # Fill the image with the disc, less a hairline margin.
        ring = 0.5 / (DISC + (0.01 if small else 0.04))
    scale = ring * side  # pixels per logo unit
    cx, cy = width / 2, height / 2
    ss = 8 if side <= 32 else 4 if side <= 64 else 3 if side <= 256 else 2
    n = ss * ss
    offsets = [(i + 0.5) / ss for i in range(ss)]
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            r = g = b = a = 0
            for sy in offsets:
                py = y + sy
                for sx in offsets:
                    px = x + sx
                    u, v = (px - cx) / scale if scale else 0, (py - cy) / scale if scale else 0
                    if shape == "tile":
                        inside = True
                    elif shape == "disc":
                        inside = math.hypot(u, v) <= DISC
                    else:
                        inside = in_page((px - (width - side) / 2) / side, (py - (height - side) / 2) / side)
                    if not inside:
                        continue
                    colour = field
                    if scale:
                        mark = logo_colour(u, v, small)
                        if mark is not None:
                            colour = mark
                        elif shape == "page" and math.hypot(u, v) <= DISC:
                            colour = BLACK
                    r += colour[0]; g += colour[1]; b += colour[2]; a += 1
            if a == 0:
                row.append((0, 0, 0, 0))
            else:
                row.append((round(r / a), round(g / a), round(b / a), round(255 * a / n)))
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


def _arc_path(r_mid, start, end):
    # From start to end degrees counterclockwise on screen (y up), i.e. SVG
    # sweep 0 in y-down coordinates.
    a0, a1 = math.radians(start), math.radians(end)
    x0, y0 = r_mid * math.cos(a0), -r_mid * math.sin(a0)
    x1, y1 = r_mid * math.cos(a1), -r_mid * math.sin(a1)
    large = 1 if (end - start) % 360 > 180 else 0
    return f"M{x0:.4f} {y0:.4f}A{r_mid:.4f} {r_mid:.4f} 0 {large} 0 {x1:.4f} {y1:.4f}"


def logo_svg():
    """The logo as vector art: disc, three arcs and the shaded letter."""
    r_mid, width = (1 + R_IN) / 2, 1 - R_IN
    # The gradient axis in logo units: the (0.6, 0.8) direction, through the
    # first and last stops.
    def at(t):
        # Point on the axis line through the ring centre's t-value.
        t_c = 0.6 * ART_CX + 0.8 * ART_CY
        d = (t - t_c) / ART_R
        return 0.6 * d, 0.8 * d
    (x1, y1), (x2, y2) = at(G_STOPS[0][0]), at(G_STOPS[-1][0])
    span = G_STOPS[-1][0] - G_STOPS[0][0]
    stops = "".join(
        f'      <stop offset="{(t - G_STOPS[0][0]) / span:.4f}" stop-color="{hexcolour(c)}"/>\n'
        for t, c in G_STOPS)
    arcs = "".join(
        f'  <path d="{_arc_path(r_mid, s, e)}" fill="none" stroke="{hexcolour(c)}" '
        f'stroke-width="{width:.4f}"/>\n' for s, e, c in ARCS)
    points = " ".join(f"{u:.4f},{v:.4f}" for u, v in G)
    return (
        MPL_XML
        + f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" '
        f'viewBox="{-DISC - 0.04:.2f} {-DISC - 0.04:.2f} {2 * DISC + 0.08:.2f} {2 * DISC + 0.08:.2f}">\n'
        "  <defs>\n"
        f'    <linearGradient id="g" gradientUnits="userSpaceOnUse" x1="{x1:.4f}" y1="{y1:.4f}" '
        f'x2="{x2:.4f}" y2="{y2:.4f}">\n'
        + stops
        + "    </linearGradient>\n"
        "  </defs>\n"
        f'  <circle r="{DISC}" fill="{hexcolour(BLACK)}"/>\n'
        + arcs
        + f'  <polygon points="{points}" fill="url(#g)"/>\n'
        "</svg>\n"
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
        f'  <rect x="38" y="150" width="180" height="60" fill="{hexcolour(BLACK)}"/>\n'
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
    # The taskbar picks 16, 20, 24, 32, 40 or 48 px by display scale.
    out.append(("firefox.ico", ico((16, 20, 24, 32, 40, 48, 64, 256), "app")))
    out.append(("firefox64.ico", ico((16, 32, 48, 64), "app")))
    out.append(("document.ico", ico((16, 32, 48, 256), "document")))
    out.append(("document_pdf.ico", ico((256,), "document")))
    out.append(("newtab.ico", ico((16, 32), "app")))
    out.append(("newwindow.ico", ico((16, 32), "app")))
    out.append(("pbmode.ico", ico((16, 20, 24, 32, 40, 48, 256), "private")))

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
