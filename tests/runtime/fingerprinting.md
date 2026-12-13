# Runtime check: fingerprinting patches

How to verify by hand, in a built Glyph, the patches described in
[docs/DEFAULTS.md](../../docs/DEFAULTS.md#privacy-fingerprinting) under
"Patches". Each check says what stock Firefox 161.0.1 does, so the same steps
tell a patched build from an unpatched one. These steps are meant to become an
automated check module; until then they are run by hand.

Use a fresh profile. Serve a blank page over plain HTTP from a local server,
for example `python3 -m http.server 8000` in an empty folder, open
`http://127.0.0.1:8000/` and run the snippets in the Web Console (Ctrl+Shift+K).
A real website works too; `about:blank` and `data:` pages do not, because their
principal differs from a normal web page.

## 1. Web pages cannot load `chrome://branding/`

Patch: `patches/fingerprinting/branding-not-web-accessible.patch`.

```js
await new Promise(resolve => {
  const img = new Image();
  img.onload = () => resolve(`FAIL: loaded, ${img.naturalWidth}x${img.naturalHeight}`);
  img.onerror = () => resolve("PASS: blocked");
  img.src = "chrome://branding/content/about-logo.png";
});
```

- Glyph: `PASS: blocked`, and the console shows a security error for the
  `chrome://branding/` load.
- Stock Firefox 161.0.1: `FAIL: loaded, ...` (the folder is
  `contentaccessible=yes`, `browser/branding/official/content/jar.mn:6`).

Privileged pages must still show the logo: open the About Glyph dialog (Help >
About Glyph) and `about:welcome`; both use `chrome://branding/` and should show
Glyph's art, not a broken image.

Also probe `about:logo`, which Firefox marks safe for web content
(`docshell/base/nsAboutRedirector.cpp:146-147`) and which serves
`chrome://branding/content/about.png`. The patch does not touch it, so record
the result; if it loads, a page can still read the logo that way and the gap
needs its own fix:

```js
await new Promise(resolve => {
  const img = new Image();
  img.onload = () => resolve(`about:logo loads, ${img.naturalWidth}x${img.naturalHeight}`);
  img.onerror = () => resolve("about:logo blocked");
  img.src = "about:logo";
});
```

## 2. Canvas readback is randomised

Patches: `patches/fingerprinting/canvas-randomize-readback.patch` and
`patches/fingerprinting/canvas-randomize-webgl-todataurl.patch`. Automated in
`tests/runtime/canvas_noise_check.py`, which CI runs on every Linux and
Windows build: the noise on `getImageData()`, a 2D canvas's `toDataURL()`,
WebGL `readPixels()`, a WebGL canvas's `toDataURL()` and `toBlob()`, and a
WebGL `OffscreenCanvas`'s `convertToBlob()`; its bound, its two exits, that
it differs between two sites, and that each `toDataURL()` is noised once. The steps below do the same by hand. Firefox skips
the noise for a canvas whose pixels are all the same, so the test draws two
colours.

```js
(() => {
  const c = document.createElement("canvas");
  c.width = 64; c.height = 64;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "rgb(10, 20, 30)"; ctx.fillRect(0, 0, 64, 64);
  ctx.fillStyle = "rgb(200, 100, 50)"; ctx.fillRect(0, 0, 32, 64);
  const d = ctx.getImageData(0, 0, 64, 64).data;
  let changed = 0;
  for (let i = 0; i < d.length; i += 4) {
    const x = (i / 4) % 64;
    const want = x < 32 ? [200, 100, 50] : [10, 20, 30];
    if (d[i] !== want[0] || d[i + 1] !== want[1] || d[i + 2] !== want[2]) changed++;
  }
  return changed > 0 ? `PASS: ${changed} pixels randomised` : "FAIL: exact pixels";
})();
```

- Glyph (Fingerprinting Protection on in all windows): `PASS`.
- Stock Firefox 161.0.1, normal window: `FAIL: exact pixels`, because
  `getImageData()` adds no noise under `EfficientRandomize`.

Per site: run the snippet on a second origin (for example
`http://localhost:8000/` against `http://127.0.0.1:8000/`), print a few
changed pixel indexes on each, and check they differ between the two.

WebGL: the same check with `gl.readPixels()` on a WebGL canvas cleared to two
colours with `gl.scissor` should also report changed pixels, and so should
the pixels of its `toDataURL("image/png")` and `toBlob()` (draw the PNG on a
2D canvas of a site with the canvas permission, or decode it outside the
browser, to read them exactly).

Exempting the site (shield icon in the address bar, turn off Enhanced Tracking
Protection for the site, reload) must make the snippet return
`FAIL: exact pixels`: that is how a user fixes a canvas editor the noise
breaks.

## 3. Strict-switch fixes (resistFingerprinting only)

Patches: `patches/fingerprinting/letterboxing-restore.patch` and
`patches/fingerprinting/window-round-gtk.patch`. They change nothing with
Glyph's defaults. To exercise them, set in `about:config`
`privacy.resistFingerprinting` and `privacy.resistFingerprinting.letterboxing`
to true and restart.

- Letterboxing: open five tabs on different sites, quit, start again with
  session restore on (Settings > General > Open previous windows and tabs),
  select each tab and resize the window. Every tab's content area should snap
  to the letterbox steps (grey margins). Without the patch, tabs selected for
  the first time after the restore may keep their unrounded size.
- Window rounding (Linux only): open a new window; in the console of a web
  page, `innerWidth` and `innerHeight` should be multiples of 200 and 100 (or
  1000x1000 when the screen is large enough).

Reset both preferences afterwards.

## 4. Alt-Svc cleared with the cache on shutdown

Patch: `patches/privacy/clear-alt-svc-on-shutdown.patch`. Only active when
Settings > Privacy & Security > "Delete cookies and site data when Glyph is
closed" (or a custom clear-on-exit that includes the cache) is on.

With clearing on exit on, visit a site that sends an `Alt-Svc` response
header (most large sites advertise `h3`; check in the Network panel), quit
Glyph, and search the profile's `AlternateServices` data file (the Alt-Svc
store, `security/manager/ssl/DataStorageManager.cpp:35-40`) for the site's
host name: it must not be there. With clearing on exit off (Glyph's default)
the entry stays, as in stock Firefox.
