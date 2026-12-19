#!/usr/bin/env python3
"""Runtime check: canvas readback noise (patches/fingerprinting/canvas-randomize-readback.patch
and canvas-randomize-webgl-todataurl.patch).

    tests/runtime/canvas_noise_check.py --browser PATH
    tests/runtime/canvas_noise_check.py selftest

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser. A local HTTP server on 127.0.0.1 serves one
page, opened as two sites: http://127.0.0.1:PORT/ and http://localhost:PORT/.
Nothing else is loaded.

The page draws a fixed 64x64 image of opaque rectangles on a 2D canvas, and
the same rectangles (scissored clears) on a WebGL canvas and on a WebGL
OffscreenCanvas, then reads them back with getImageData(), the 2D
toDataURL() (PNG, decoded here), WebGL readPixels(), the WebGL canvas's
toDataURL() and toBlob(), and the OffscreenCanvas's convertToBlob() (PNGs).
Checks 1 to 3 cover each of those six readbacks:

1. The noise is on: each readback differs from the drawn pixels. A site
   reads the same pixels on a reload (one browsing session), and the two
   sites read different pixels.
2. The noise is small, as nsRFPService::RandomizeElements allows
   (toolkit/components/resistfingerprinting/nsRFPService.cpp in Firefox
   162.0.1): each change XORs 0x1 or 0x2 into one byte (:1997), so a channel
   moves by at most 3; the byte is a colour channel, never alpha (:1967-1976,
   with the B8G8R8A8 offset at :1857-1858, which is what A8R8G8B8_UINT32
   means on little-endian machines, gfx/2d/Types.h:116); and there are at
   most 255 changes per readback (:1952), so at most 255 of the 4096 pixels
   (6.2%) change.
3. The two exits: with the "canvas" permission for the site
   (dom/canvas/CanvasUtils.cpp:45, read at :385-389 and in
   nsRFPService.cpp:1893) every readback is exact; with the site on the
   tracking protection allow list (ContentBlockingAllowList.add, what the
   address bar's tracking protection switch calls) every readback is exact
   (dom/base/nsContentUtils.cpp:3042, unless resistFingerprinting is on,
   :2810). The other site keeps its noise, and removing the exception brings
   the noise back.
4. toDataURL is noised once: the PNG's pixels are exactly getImageData()'s.
   Both run RandomizePixels once on the same bytes, so the same noise; a
   second round in the encoder would change them. (Stock Firefox's encoder
   adds no pixel noise for EfficientRandomize: nsPNGEncoder adds a 16-byte
   deBG chunk after the image data, image/encoders/png/nsPNGEncoder.cpp:106-107,
   :586; the JPEG, WebP and BMP encoders ignore the key.)
5. WebGL is noised once on every encode path: toDataURL(), toBlob() and
   convertToBlob() return the same pixels on each site. toBlob() and
   convertToBlob() noise in ClientWebGLContext::GetImageBuffer
   (canvas-randomize-readback.patch), toDataURL() in GetInputStream
   (canvas-randomize-webgl-todataurl.patch; stock 162.0.1 noises there only
   for Randomize, dom/canvas/ClientWebGLContext.cpp:1466), both through
   nsRFPService::RandomizePixels on the same snapshot buffer
   (gfx/thebes/gfxUtils.cpp:1563-1577, :1602-1629). Its noise depends only
   on the cookie jar's randomization key and the bytes
   (GenerateCanvasKeyFromImageData, nsRFPService.cpp:1676, called at
   :1917), so a path that skips the noise, or adds a second round, breaks
   the agreement. Without canvas-randomize-webgl-todataurl.patch, check 1
   fails for WebGL toDataURL and this check fails on both sites.
   Reported, not checked: which chunks each PNG has. Only the pixels are
   compared; whether the encoder was given the key, and so adds the deBG
   chunk, differs by path (gfxUtils.cpp:1629 passes none).

Two controls: with privacy.fingerprintingProtection false the noise stays,
because EfficientCanvasRandomization is in the baseline set
(RFPTargetsDefaultBaseline.inc:8, privacy.baselineFingerprintingProtection
true, modules/libpref/init/StaticPrefList.yaml:18827); with the baseline off
too, every readback is exact. The second shows the measurement sees exact
pixels when there is no noise, as in stock Firefox 161.0.1, where
getImageData() and readPixels() skip EfficientRandomize (the lines the patch
changes) and so fail check 1.

The selftest feeds the checks made-up readbacks, one fault at a time, and
needs no browser.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import functools
import http.server
import importlib.util
import json
import os
import random
import struct
import sys
import tempfile
import threading
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

W = H = 64
# Opaque rectangles, x, y, w, h, (r, g, b), drawn in order. 0 and 255 are in
# there on purpose: the noise flips low bits, so it must not clip.
RECTS = [
    (0, 0, 64, 64, (10, 20, 30)),
    (0, 0, 32, 64, (200, 100, 50)),
    (8, 8, 16, 16, (0, 255, 128)),
    (40, 36, 20, 20, (255, 0, 255)),
]
# nsRFPService.cpp:1997 (XOR 0x1 or 0x2, so at most 3), :1952 (at most 255).
MAX_CHANNEL_DIFF = 3
MAX_CHANGED_PIXELS = 255


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- The image and the page ----------------------------------------------------


def expected_rgba(bottom_up=False):
    """The drawn image as RGBA bytes, rows top down (2D canvas, PNG) or
    bottom up (WebGL readPixels)."""
    px = bytearray(W * H * 4)
    for x0, y0, w, h, (r, g, b) in RECTS:
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                i = (y * W + x) * 4
                px[i:i + 4] = bytes((r, g, b, 255))
    if bottom_up:
        rows = [px[y * W * 4:(y + 1) * W * 4] for y in range(H)]
        px = bytearray(b"".join(reversed(rows)))
    return bytes(px)


PAGE = """<!doctype html>
<meta charset="utf-8">
<title>canvas readback</title>
<pre id="out"></pre>
<script>
const RECTS = %(rects)s;
const W = %(w)d, H = %(h)d;
function b64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(s);
}
function blobToDataURL(blob) {
  return new Promise((resolve, reject) => {
    if (!blob) { reject(new Error("no blob")); return; }
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}
function drawGL(gl) {
  gl.enable(gl.SCISSOR_TEST);
  for (const [x, y, w, h, [r, g, b]] of RECTS) {
    gl.scissor(x, H - y - h, w, h);
    gl.clearColor(r / 255, g / 255, b / 255, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
  }
}
const GL_OPTIONS = {preserveDrawingBuffer: true, antialias: false};
const out = {};
(async () => {
try {
  const c = document.createElement("canvas");
  c.width = W; c.height = H;
  const ctx = c.getContext("2d");
  for (const [x, y, w, h, [r, g, b]] of RECTS) {
    ctx.fillStyle = `rgb(${r}, ${g}, ${b})`;
    ctx.fillRect(x, y, w, h);
  }
  const first = ctx.getImageData(0, 0, W, H).data;
  const second = ctx.getImageData(0, 0, W, H).data;
  out.gid = b64(first);
  out.gid_twice_equal = first.every((v, i) => v === second[i]);
  out.png = c.toDataURL("image/png");
} catch (e) {
  out.error_2d = String(e);
}
try {
  const g = document.createElement("canvas");
  g.width = W; g.height = H;
  let why = "";
  g.addEventListener("webglcontextcreationerror", e => { why = e.statusMessage; });
  const gl = g.getContext("webgl", GL_OPTIONS);
  if (!gl) throw new Error("no WebGL context: " + (why || "no statusMessage"));
  drawGL(gl);
  const px = new Uint8Array(W * H * 4);
  gl.readPixels(0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, px);
  out.gl = b64(px);
  out.gl_png = g.toDataURL("image/png");
  try {
    out.gl_blob = await blobToDataURL(await new Promise(r => g.toBlob(r, "image/png")));
  } catch (e) {
    out.error_gl_blob = String(e);
  }
} catch (e) {
  out.error_gl = String(e);
}
try {
  const oc = new OffscreenCanvas(W, H);
  const ogl = oc.getContext("webgl", GL_OPTIONS);
  if (!ogl) throw new Error("no WebGL context on an OffscreenCanvas");
  drawGL(ogl);
  out.off_blob = await blobToDataURL(await oc.convertToBlob({type: "image/png"}));
} catch (e) {
  out.error_off = String(e);
}
document.getElementById("out").textContent = JSON.stringify(out);
})();
</script>
"""

# The page writes its result when its last readback (a blob, read back as a
# data URL) is done. Marionette waits for the returned promise.
READ_OUT = """
return new Promise(resolve => {
  const start = Date.now();
  const poll = () => {
    const text = document.getElementById("out").textContent;
    if (text) resolve(text);
    else if (Date.now() - start > 20000) resolve(JSON.stringify({error_page: "no result after 20 s"}));
    else setTimeout(poll, 50);
  };
  poll();
});
"""

# The canvas permission (dom/canvas/CanvasUtils.cpp:45) for the page in the
# selected tab, or removed.
CANVAS_PERMISSION = """
const [allow] = arguments;
const p = gBrowser.selectedBrowser.contentPrincipal;
if (allow) {
  Services.perms.addFromPrincipal(p, "canvas", Services.perms.ALLOW_ACTION);
} else {
  Services.perms.removeFromPrincipal(p, "canvas");
}
return p.origin;
"""

# The tracking protection allow list, through the module the address bar's
# tracking protection switch uses
# (toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs:75-89).
ETP_EXCEPTION = """
const [allow] = arguments;
const { ContentBlockingAllowList } = ChromeUtils.importESModule(
  "moz-src:///toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs");
const b = gBrowser.selectedBrowser;
if (allow) ContentBlockingAllowList.add(b); else ContentBlockingAllowList.remove(b);
return ContentBlockingAllowList.includes(b);
"""

SET_BOOL = """
const [name, value] = arguments;
Services.prefs.setBoolPref(name, value);
return Services.prefs.getBoolPref(name);
"""

CLEAR_PREF = """
Services.prefs.clearUserPref(arguments[0]);
"""


# --- PNG -----------------------------------------------------------------------


def decode_png(data):
    """Decode an 8-bit RGBA or RGB, non-interlaced PNG. Returns
    (width, height, rgba bytes, chunk names)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, chunks, idat, ihdr = 8, [], b"", None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        name = data[pos + 4:pos + 8].decode("latin-1")
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length:
            raise ValueError(f"chunk {name} is cut short")
        chunks.append(name)
        if name == "IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif name == "IDAT":
            idat += body
        pos += 12 + length
    if ihdr is None:
        raise ValueError("no IHDR")
    width, height, depth, colour, _, _, interlace = ihdr
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError(f"unsupported PNG: depth {depth}, colour type {colour}, interlace {interlace}")
    bpp = 4 if colour == 6 else 3
    raw = zlib.decompress(idat)
    stride = width * bpp
    if len(raw) != height * (stride + 1):
        raise ValueError("image data has the wrong length")
    out = bytearray()
    prev = bytearray(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if kind == 0:
                p = 0
            elif kind == 1:
                p = a
            elif kind == 2:
                p = b
            elif kind == 3:
                p = (a + b) // 2
            elif kind == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            else:
                raise ValueError(f"unknown filter {kind}")
            line[i] = (line[i] + p) & 0xFF
        prev = line
        if bpp == 4:
            out += line
        else:
            for i in range(0, stride, 3):
                out += line[i:i + 3] + b"\xff"
    return width, height, bytes(out), chunks


def png_from_data_url(url):
    prefix = "data:image/png;base64,"
    if not url or not url.startswith(prefix):
        raise ValueError(f"not a PNG data URL: {str(url)[:40]!r}")
    return base64.b64decode(url[len(prefix):])


# --- Measuring -----------------------------------------------------------------


def diff_stats(expected, got):
    """(pixels changed, largest change of a colour channel, pixels whose alpha changed)."""
    if got is None or len(got) != len(expected):
        return None
    changed = alpha = biggest = 0
    for i in range(0, len(expected), 4):
        if got[i:i + 4] != expected[i:i + 4]:
            changed += 1
            biggest = max(biggest, *(abs(got[i + k] - expected[i + k]) for k in range(3)))
            alpha += got[i + 3] != expected[i + 3]
    return changed, biggest, alpha


# Readbacks the page returns as PNG data URLs: 2D toDataURL, WebGL toDataURL,
# WebGL toBlob, and convertToBlob on a WebGL OffscreenCanvas.
PNG_KEYS = ("png", "gl_png", "gl_blob", "off_blob")


def parse_measurement(text):
    """The page's JSON into {"gid", "png", "png_chunks", "gl", "gl_png",
    "gl_blob", "off_blob", ...}
    with pixels as RGBA bytes (None where the page could not read them)."""
    raw = json.loads(text)
    m = {"errors": {k: v for k, v in raw.items() if k.startswith("error")}}
    m["gid"] = base64.b64decode(raw["gid"]) if "gid" in raw else None
    m["gid_twice_equal"] = raw.get("gid_twice_equal")
    m["gl"] = base64.b64decode(raw["gl"]) if "gl" in raw else None
    for key in PNG_KEYS:
        m[key] = m[key + "_chunks"] = None
        if key in raw:
            try:
                w, h, px, chunks = decode_png(png_from_data_url(raw[key]))
                if (w, h) == (W, H):
                    m[key], m[key + "_chunks"] = px, chunks
                else:
                    m["errors"][key] = f"{w}x{h}"
            except (ValueError, zlib.error) as e:
                m["errors"][key] = str(e)
    return m


def evaluate(r):
    """The checks, from the readbacks of each phase. r maps a phase name to a
    measurement (parse_measurement's dict). Returns [(name, ok, detail)]."""
    exp, exp_gl = expected_rgba(), expected_rgba(bottom_up=True)
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    def stats(m, api):
        return diff_stats(exp_gl if api == "gl" else exp, m.get(api))

    def noised(m, api):
        s = stats(m, api)
        return s is not None and s[0] > 0

    def exact(m, api):
        s = stats(m, api)
        return s is not None and s[0] == 0

    def show(m, api):
        s = stats(m, api)
        if s is None:
            return f"not read: {m['errors'] or 'missing'}"
        return f"{s[0]} pixels changed, max channel change {s[1]}, alpha changed in {s[2]}"

    apis = (("gid", "getImageData"), ("png", "toDataURL PNG"), ("gl", "WebGL readPixels"),
            ("gl_png", "WebGL toDataURL PNG"), ("gl_blob", "WebGL toBlob PNG"),
            ("off_blob", "WebGL OffscreenCanvas convertToBlob PNG"))

    a1, a2, b1 = r["a1"], r["a2"], r["b1"]
    # 1. The noise is on.
    for api, label in apis:
        check(f"noise on: {label} differs from the drawn pixels", noised(a1, api), show(a1, api))
    check("noise on: two getImageData() calls in one page agree", a1.get("gid_twice_equal") is True,
          a1.get("gid_twice_equal"))
    for api, label in apis:
        check(f"noise on: {label} is the same on a reload of the same site",
              a1.get(api) is not None and a1.get(api) == a2.get(api), "")
    for api, label in apis:
        check(f"noise on: {label} differs between the two sites",
              noised(a1, api) and noised(b1, api) and a1.get(api) != b1.get(api), "")

    # 2. The noise is small.
    for phase in ("a1", "a2", "b1"):
        for api, label in apis:
            s = stats(r[phase], api)
            ok = (s is not None and s[1] <= MAX_CHANNEL_DIFF and s[2] == 0
                  and s[0] <= MAX_CHANGED_PIXELS)
            share = f", {100 * s[0] / (W * H):.2f}% of pixels" if s else ""
            check(f"noise small ({phase}): {label} within {MAX_CHANNEL_DIFF} per channel, "
                  f"alpha untouched, at most {MAX_CHANGED_PIXELS} pixels", ok, show(r[phase], api) + share)

    # 3. The exits.
    for phase, what in (("perm_a", "with the canvas permission"),
                        ("etp_b", "with tracking protection off for the site")):
        for api, label in apis:
            check(f"exit {what}: {label} is exact", exact(r[phase], api), show(r[phase], api))
    for phase, what in (("perm_b", "the other site, without the canvas permission"),
                        ("perm_a_after", "the canvas permission removed again"),
                        ("etp_a", "the other site, tracking protection on"),
                        ("etp_b_after", "tracking protection on again")):
        check(f"exit only where given: {what}, getImageData is noised", noised(r[phase], "gid"),
              show(r[phase], "gid"))

    # 4. toDataURL is noised once.
    check("toDataURL noised once: the PNG's pixels are getImageData()'s exactly",
          a1.get("png") is not None and a1.get("png") == a1.get("gid"), "")
    # The WebGL encoders all start from the same y-flipped snapshot of the
    # drawing buffer and noise it once with the site's key, and the noise
    # depends only on the key and the bytes (nsRFPService::RandomizeElements),
    # so the three agree. A path left un-noised, or noised twice, does not.
    for phase in ("a1", "b1"):
        m = r[phase]
        check(f"WebGL noised once ({phase}): toDataURL, toBlob and OffscreenCanvas convertToBlob agree",
              m.get("gl_png") is not None and m.get("gl_png") == m.get("gl_blob") == m.get("off_blob"),
              "; ".join(f"{label}: {show(m, api)}" for api, label in apis[3:]))

    # Controls.
    check("control: Fingerprinting Protection off, the baseline keeps getImageData noised",
          noised(r["fpp_off"], "gid"), show(r["fpp_off"], "gid"))
    for api, label in apis:
        check(f"control: Fingerprinting Protection and its baseline off, {label} is exact",
              exact(r["all_off"], api), show(r["all_off"], api))
    return results


def report(r):
    """Lines that are recorded, not checked."""
    a1 = r["a1"]
    return [f"INFO: {label} PNG chunks: {a1.get(key + '_chunks')}"
            for key, label in (("png", "2D toDataURL"), ("gl_png", "WebGL toDataURL"),
                               ("gl_blob", "WebGL toBlob"), ("off_blob", "WebGL OffscreenCanvas convertToBlob"))]


# --- The run -------------------------------------------------------------------


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run_browser(browser_path):
    run = _load_run()
    phases = {}
    with tempfile.TemporaryDirectory(prefix="glyph-canvas-") as work:
        site = Path(work) / "site"
        site.mkdir()
        (site / "index.html").write_text(PAGE % {
            "rects": json.dumps([[x, y, w, h, list(c)] for x, y, w, h, c in RECTS]), "w": W, "h": H})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        site_a, site_b = f"http://127.0.0.1:{port}/", f"http://localhost:{port}/"

        browser = run.Browser(browser_path, Path(work) / "browser")
        try:
            # WebGL without a GPU (Firefox 162, dom/canvas/WebGLContext.cpp).
            # webgl.force-enabled (modules/libpref/init/StaticPrefList.yaml:21039)
            # only skips the WEBGL_OPENGL blocklist entry that would stop
            # native GL (:371-382); it does not choose a software renderer.
            # On Linux a headless browser has no X display, so native GL
            # (GLX) fails; MOZ_WEBGL_FORCE_EGL (:342, :400-401) makes it use
            # EGL, which with no display opens a software or surfaceless
            # Mesa display (gfx/gl/GLLibraryEGL.cpp:1149-1158): llvmpipe,
            # which build-linux.yml installs. Windows uses ANGLE (:347-349).
            if sys.platform.startswith("linux"):
                os.environ["MOZ_WEBGL_FORCE_EGL"] = "1"
            browser.start(prefs={"webgl.force-enabled": True})
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            server.shutdown()
            return None

        def load(url):
            # A new document each time: a page's protections and its
            # cookie jar settings are fixed when it loads.
            browser.send("Marionette:SetContext", {"value": "content"})
            browser.send("WebDriver:Navigate", {"url": url})
            return parse_measurement(browser.script("content", READ_OUT))

        try:
            phases["a1"] = load(site_a + "?1")
            phases["a2"] = load(site_a + "?2")
            phases["b1"] = load(site_b + "?1")

            load(site_a + "?grant")
            print(f"canvas permission given to {browser.script('chrome', CANVAS_PERMISSION, [True])}")
            phases["perm_a"] = load(site_a + "?perm")
            phases["perm_b"] = load(site_b + "?perm")
            load(site_a + "?revoke")
            browser.script("chrome", CANVAS_PERMISSION, [False])
            phases["perm_a_after"] = load(site_a + "?perm-after")

            load(site_b + "?etp")
            print(f"tracking protection exception for {site_b}: "
                  f"{browser.script('chrome', ETP_EXCEPTION, [True])}")
            phases["etp_b"] = load(site_b + "?etp-off")
            phases["etp_a"] = load(site_a + "?etp-off")
            load(site_b + "?etp-on")
            browser.script("chrome", ETP_EXCEPTION, [False])
            phases["etp_b_after"] = load(site_b + "?etp-after")

            # Pref names: modules/libpref/init/StaticPrefList.yaml:18797, :18827.
            browser.script("chrome", SET_BOOL, ["privacy.fingerprintingProtection", False])
            phases["fpp_off"] = load(site_a + "?fpp-off")
            browser.script("chrome", SET_BOOL, ["privacy.baselineFingerprintingProtection", False])
            phases["all_off"] = load(site_a + "?all-off")
            for name in ("privacy.fingerprintingProtection", "privacy.baselineFingerprintingProtection"):
                browser.script("chrome", CLEAR_PREF, [name])
        finally:
            browser.stop()
            server.shutdown()
    return phases


def print_results(results, extra=()):
    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail != "" else ""))
        failed += not ok
    for line in extra:
        print(line)
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return failed


# --- Selftest ------------------------------------------------------------------


def _encode_png(rgba, width, height, filters):
    """A PNG of RGBA rows, each row stored with the filter filters[y % len]."""
    stride = width * 4
    raw, prev = bytearray(), bytearray(stride)
    for y in range(height):
        line = rgba[y * stride:(y + 1) * stride]
        kind = filters[y % len(filters)]
        enc = bytearray()
        for i in range(stride):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if kind == 0:
                p = 0
            elif kind == 1:
                p = a
            elif kind == 2:
                p = b
            elif kind == 3:
                p = (a + b) // 2
            else:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            enc.append((line[i] - p) & 0xFF)
        raw += bytes([kind]) + enc
        prev = bytearray(line)

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"deBG", b"0" * 16) + chunk(b"IEND", b""))


def _noise(rgba, seed, count=100, flips=(1, 2)):
    """Firefox's kind of noise: count XORs into colour bytes of random pixels."""
    rng = random.Random(seed)
    px = bytearray(rgba)
    for _ in range(count):
        i = rng.randrange(len(px) // 4) * 4 + rng.randrange(3)
        px[i] ^= rng.choice(flips)
    return bytes(px)


def _measurement(gid, png, gl, gl_png=None):
    """gl_png stands for all three WebGL encodes, which agree in a good run."""
    return {"gid": gid, "png": png, "gl": gl, "gid_twice_equal": True, "errors": {},
            "gl_png": gl_png, "gl_blob": gl_png, "off_blob": gl_png,
            **{k + "_chunks": ["IHDR", "IDAT", "IEND"] for k in PNG_KEYS}}


def _good_phases():
    exp, exp_gl = expected_rgba(), expected_rgba(bottom_up=True)

    def noisy(site):
        g = _noise(exp, f"{site}-2d")
        return _measurement(g, g, _noise(exp_gl, f"{site}-gl"), _noise(exp, f"{site}-gl-png"))

    clean = _measurement(exp, exp, exp_gl, exp)
    return {"a1": noisy("a"), "a2": noisy("a"), "b1": noisy("b"),
            "perm_a": dict(clean), "perm_b": noisy("b"), "perm_a_after": noisy("a"),
            "etp_b": dict(clean), "etp_a": noisy("a"), "etp_b_after": noisy("b"),
            "fpp_off": noisy("a"), "all_off": dict(clean)}


def selftest():
    problems = []

    # The PNG decoder, every filter, against a known image.
    img = _noise(expected_rgba(), "png", count=300)
    for filters in ([0], [1], [2], [3], [4], [0, 1, 2, 3, 4]):
        w, h, px, chunks = decode_png(_encode_png(img, W, H, filters))
        if (w, h, px) != (W, H, img) or "deBG" not in chunks:
            problems.append(f"decode_png got a different image with filters {filters}")
    for bad, why in ((b"GIF89a", "not a PNG"), (_encode_png(img, W, H, [0])[:60], "cut short")):
        try:
            decode_png(bad)
            problems.append(f"decode_png accepted a broken file ({why})")
        except (ValueError, zlib.error):
            pass

    # A good run passes every check.
    good = _good_phases()
    failed = [n for n, ok, _ in evaluate(good) if not ok]
    if failed:
        problems.append(f"a good run fails: {failed}")

    exp, exp_gl = expected_rgba(), expected_rgba(bottom_up=True)
    clean = _measurement(exp, exp, exp_gl, exp)

    def faulty(change):
        r = {k: dict(v) for k, v in _good_phases().items()}
        change(r)
        return r

    def double(r):
        r["a1"]["png"] = _noise(r["a1"]["gid"], "encoder")

    def big(r):
        r["a1"]["gid"] = _noise(exp, "big", flips=(4,))
        r["a1"]["png"] = r["a1"]["gid"]

    def alpha(r):
        px = bytearray(r["b1"]["gl"])
        px[3] ^= 1
        r["b1"]["gl"] = bytes(px)

    def many(r):
        r["a2"]["png"] = _noise(exp, "many", count=2000)

    # Each fault, and a word the check it must fail has in its name.
    faults = [
        ("no noise anywhere (stock Firefox)", lambda r: r.update(
            {k: dict(clean) for k in ("a1", "a2", "b1")}), "noise on: getImageData differs"),
        ("no noise in readPixels", lambda r: [r[k].update(gl=exp_gl) for k in ("a1", "a2", "b1")],
         "noise on: WebGL readPixels differs"),
        ("no noise in toDataURL", lambda r: r["a1"].update(png=exp), "noise on: toDataURL PNG differs"),
        ("noise changes on a reload", lambda r: r["a2"].update(gid=_noise(exp, "other")),
         "getImageData is the same on a reload"),
        ("noise changes between two calls", lambda r: r["a1"].update(gid_twice_equal=False),
         "two getImageData() calls"),
        ("the same noise on both sites", lambda r: r["b1"].update(gid=r["a1"]["gid"]),
         "getImageData differs between the two sites"),
        ("a channel moves by 4", big, "noise small (a1): getImageData"),
        ("alpha changed", alpha, "noise small (b1): WebGL readPixels"),
        ("too many pixels changed", many, "noise small (a2): toDataURL PNG"),
        ("the canvas permission leaves noise", lambda r: r["perm_a"].update(gl=_noise(exp_gl, "p")),
         "exit with the canvas permission: WebGL readPixels is exact"),
        ("the canvas permission applies to every site", lambda r: r["perm_b"].update(gid=exp),
         "the other site, without the canvas permission"),
        ("the canvas permission stays after removal", lambda r: r["perm_a_after"].update(gid=exp),
         "the canvas permission removed again"),
        ("tracking protection off leaves noise", lambda r: r["etp_b"].update(png=_noise(exp, "e")),
         "exit with tracking protection off for the site: toDataURL PNG is exact"),
        ("the exception applies to every site", lambda r: r["etp_a"].update(gid=exp),
         "the other site, tracking protection on"),
        ("the exception stays after removal", lambda r: r["etp_b_after"].update(gid=exp),
         "tracking protection on again"),
        ("toDataURL noised twice", double, "toDataURL noised once"),
        ("the baseline does not keep the noise", lambda r: r["fpp_off"].update(gid=exp),
         "the baseline keeps getImageData noised"),
        ("noise with everything off", lambda r: r["all_off"].update(gid=_noise(exp, "x")),
         "its baseline off, getImageData is exact"),
        ("a readback missing", lambda r: r["a1"].update(gl=None), "noise on: WebGL readPixels differs"),
        ("no noise in WebGL toDataURL (Glyph before canvas-randomize-webgl-todataurl.patch)",
         lambda r: [r[k].update(gl_png=exp) for k in ("a1", "a2", "b1")],
         "noise on: WebGL toDataURL PNG differs"),
        ("no noise in WebGL toBlob", lambda r: [r[k].update(gl_blob=exp) for k in ("a1", "a2", "b1")],
         "noise on: WebGL toBlob PNG differs"),
        ("no noise in OffscreenCanvas convertToBlob",
         lambda r: [r[k].update(off_blob=exp) for k in ("a1", "a2", "b1")],
         "noise on: WebGL OffscreenCanvas convertToBlob PNG differs"),
        ("the same WebGL toDataURL noise on both sites",
         lambda r: r["b1"].update(gl_png=r["a1"]["gl_png"], gl_blob=r["a1"]["gl_png"],
                                  off_blob=r["a1"]["gl_png"]),
         "WebGL toDataURL PNG differs between the two sites"),
        ("WebGL toDataURL noise changes on a reload", lambda r: r["a2"].update(gl_png=_noise(exp, "re")),
         "WebGL toDataURL PNG is the same on a reload"),
        ("the canvas permission leaves WebGL toDataURL noised",
         lambda r: r["perm_a"].update(gl_png=_noise(exp, "p2")),
         "exit with the canvas permission: WebGL toDataURL PNG is exact"),
        ("tracking protection off leaves WebGL toBlob noised",
         lambda r: r["etp_b"].update(gl_blob=_noise(exp, "e2")),
         "exit with tracking protection off for the site: WebGL toBlob PNG is exact"),
        ("tracking protection off leaves convertToBlob noised",
         lambda r: r["etp_b"].update(off_blob=_noise(exp, "e3")),
         "exit with tracking protection off for the site: WebGL OffscreenCanvas convertToBlob PNG is exact"),
        ("WebGL toDataURL noised twice", lambda r: r["a1"].update(gl_png=_noise(r["a1"]["gl_blob"], "twice")),
         "WebGL noised once (a1)"),
        ("convertToBlob missing", lambda r: r["b1"].update(off_blob=None), "WebGL noised once (b1)"),
    ]
    for what, change, expect in faults:
        failed = [n for n, ok, _ in evaluate(faulty(change)) if not ok]
        if not any(expect in n for n in failed):
            problems.append(f"{what}: no failing check names {expect!r} (failed: {failed})")

    for p in problems:
        print(f"FAIL: {p}")
    print("selftest " + ("failed" if problems else f"passed ({len(faults)} faults caught)"))
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", nargs="?", choices=["selftest"], help="run the selftest instead")
    ap.add_argument("--browser", help="browser executable")
    args = ap.parse_args(argv)
    if args.mode == "selftest":
        return selftest()
    if not args.browser:
        ap.error("--browser is required")
    phases = run_browser(args.browser)
    if phases is None:
        return 2
    for name, m in phases.items():
        if m["errors"]:
            print(f"page errors in {name}: {m['errors']}")
    failed = print_results(evaluate(phases), report(phases))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
