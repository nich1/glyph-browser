# Manual compatibility checklist

The second part of M2 (`docs/PLAN.md`): sites the automated smoke test
(`run.py`, see `README.md`) cannot check, because they need a login, DRM
playback or a human. Run it **before every release**, on a release candidate
build, on at least one platform per release and on every platform for a
Firefox major version bump.

The promise it checks is the one in `docs/DECISIONS.md` (Philosophy): *works
by default, stricter on demand*. Every check runs on **first launch with a
fresh profile and nothing changed**. A site that only works after you change
a setting is a failure.

## Before you start

1. **Build.** Install the release candidate. Write down the Glyph version, the
   Firefox version (`version` in the repository) and the commit.
2. **Fresh profile.** Start Glyph with a new profile
   (`glyph --ProfileManager` from the install folder, `glyph.exe` on
   Windows; then *Create Profile*), or on a clean user
   account. Do not import anything from another browser.
3. **Stock Firefox next to it.** Have stock Firefox 162.0.1 (the version in
   `version`) installed with its own fresh profile. When a step fails in
   Glyph, repeat it there: if it fails in stock Firefox too, the problem is
   not Glyph's (record it, but it does not block a release).
4. **Test accounts.** Use accounts made for testing where the site allows it
   (Claude, Spotify, Google, GitHub, Discord, Microsoft). Never use a real
   bank login: the bank check stops at the login page.
5. **Sanity of the built-in fixes.** Open `about:compat`. Pass: the
   *Interventions* tab lists entries (for example `docs.google.com` and
   `discord.com`) and the *SmartBlock Fixes* tab lists entries. An empty page
   means Firefox's WebCompat add-on is not running in this build, which makes
   many site failures below expected; stop and file it first. See
   `docs/site-interventions.md` for what that add-on does.
6. **Check the settings are Glyph's.** In `about:config`:
   `media.eme.enabled` is `false` (until you allow DRM),
   `privacy.fingerprintingProtection` is `true`,
   `privacy.resistFingerprinting` is `false`,
   `doh-rollout.mode` is `2` (or `0` on a network that filters DNS) and
   `network.trr.mode` is `0` unless the first-run screen or Settings chose
   otherwise. If not, the build did not install
   `settings/glyph.cfg`; stop and file it.

## How to find the cause of a failure

Each site below names the Glyph setting most likely to break it. To confirm a
suspect, change **one** thing in the same fresh profile, reload, and retry
the step. Undo it before the next site (or start a new profile).

| Suspect | How to turn it off for one test | Glyph sets it in |
|---|---|---|
| uBlock Origin | uBlock Origin's toolbar popup, the large power button (off for this site), reload | `settings/policies.json:3-23` (filter lists), `:53-57` (installed, private windows) |
| Fingerprinting Protection (FPP) in normal windows | `about:config`: `privacy.fingerprintingProtection` to `false` | `settings/glyph.cfg:75` (upstream default `false`, `StaticPrefList.yaml:18670`, see `docs/DEFAULTS.md` "Privacy: Fingerprinting") |
| DNS over HTTPS (Quad9) | `about:config`: `network.trr.mode` to `5` | `settings/glyph.cfg`, Privacy > DNS (`doh-rollout.mode` and the `network.trr.*` URIs) |
| DRM off until asked | Click *Enable DRM* in the bar, or Settings > General > *Play DRM-controlled content* | `settings/glyph.cfg:168` |
| Prefetch and speculative connections off | `about:config`: `network.prefetch-next` and `network.preconnect` to `true` | `settings/glyph.cfg:109-116` (slower first loads only; should never break a site) |
| Canvas readback noise | Shield icon in the address bar > turn Enhanced Tracking Protection off for this site, reload. Turning Fingerprinting Protection off does not remove it (see section X) | `patches/fingerprinting/canvas-randomize-readback.patch` |
| Total Cookie Protection | Shield icon in the address bar > turn Enhanced Tracking Protection off for this site | `settings/glyph.cfg:84-85` (upstream default, pinned) |
| Network location | Only for sites that ask for your location | `settings/glyph.cfg:125` |
| The user agent | `about:support` > *User Agent* must contain `Firefox/162.0` and not `Glyph` | `patches/branding/020-ua-name-firefox.patch` |

None of the 18 preferences that `docs/librewolf-audit.md` marks **BREAKS
SITES** is set by Glyph (section 3 of the audit, every row is "skip"; Glyph
pins two of them, `privacy.sanitize.sanitizeOnShutdown` and
`privacy.resistFingerprinting`, to Firefox's own default at
`settings/glyph.cfg:86` and `:77`). If one of them shows a non-default value
in `about:config` on a fresh profile, that is a bug in itself.

## The checks

Each check has an ID for the results table. "Likely cause" is a starting
point for triage, not a verdict.

### C. Claude (claude.ai)

| ID | Steps | Pass |
|---|---|---|
| C1 | Open `https://claude.ai/`, sign in (email code, or *Continue with Google*) | Signed in, chat list visible. Any "verify you are human" check passes without a loop |
| C2 | Start a chat, send "Reply with the word ok" | A streamed reply appears; no "network error" or stuck spinner |
| C3 | Attach a small PDF and a PNG with the paperclip, ask "What is in these files?" | Both upload (thumbnails, no error), the reply refers to their content |
| C4 | Quit Glyph, start it again, open `https://claude.ai/` | Still signed in (clearing on exit is off by decision, `docs/DECISIONS.md` Privacy / Cookies) |

**Likely cause.** A human-check loop at C1: FPP canvas randomization
(`settings/glyph.cfg:75`); the audit notes that fingerprint protection is a
common cause of failed bot checks such as Cloudflare Turnstile (audit
section 1, finding 1, row `privacy.resistFingerprinting` **BREAKS SITES**,
which Glyph does not set; FPP is the milder protection Glyph does set). A
Google sign-in popup that never returns: uBlock Origin
(`settings/policies.json:7-19`). C4 signed out: `privacy.sanitize.sanitizeOnShutdown`
should be `false` (`settings/glyph.cfg:86`, audit row **BREAKS SITES**).

### S. Spotify Web Player (open.spotify.com)

| ID | Steps | Pass |
|---|---|---|
| S1 | Open `https://open.spotify.com/`, log in | Home page with your library |
| S2 | Play any track | A notification bar appears: "You must enable DRM to play some audio or video on this page." with an **Enable DRM** button. Exactly one prompt, on this first DRM site |
| S3 | Click **Enable DRM** | A bar says the DRM component is installing, then the page reloads; play the track again and audio plays, the progress bar moves |
| S4 | Pause, skip, seek, change volume | All respond |
| S5 | Quit and restart Glyph, play a track | Plays without asking again |

**Likely cause.** No prompt at S2 and no sound: `media.eme.enabled` is
locked or `browser.eme.ui.enabled` is false. Glyph sets the first with
`defaultPref` and must never lock it (`settings/glyph.cfg:161-168`; Firefox
shows the bar only when EME is off and the pref is unlocked,
`dom/media/eme/MediaKeySystemAccessManager.cpp:424-433` and
`browser/actors/EncryptedMediaParent.sys.mjs:94-146`, text in
`browser/locales/en-US/browser/browser.ftl:1261-1263`;
`browser.eme.ui.enabled` is true only in builds with Widevine,
`browser/app/profile/firefox.js:242-246`). Audit: section 1 finding 1 and
section 4 row `EncryptedMediaExtensions` (**breaks Netflix and Spotify**,
which is why Glyph skipped it), section 3 rows `media.eme.enabled` and
`media.gmp-widevinecdm.enabled`. Stuck at "installing" at S3: the Widevine
download (Firefox's media plugin update, left at upstream defaults; which
Widevine source Glyph allows is still audit owner decision 7). Plays but
stops after a few seconds: autoplay (Glyph leaves `media.autoplay.default` at
Firefox's 1, audit row **BREAKS SITES**).

### N. Netflix (netflix.com)

| ID | Steps | Pass |
|---|---|---|
| N1 | Fresh profile again (so DRM is still off). Open `https://www.netflix.com/`, sign in, pick a profile | Browse page with artwork |
| N2 | Start any title | The same **Enable DRM** bar as S2. After enabling and the reload, the title plays with sound |
| N3 | While playing, press Ctrl+Shift+Alt+D (Netflix's playback info overlay). Write down the resolution and the video bitrate shown | A resolution is shown; record it in the table. Do the same in stock Firefox 162.0 on the same machine and account and record that too |
| N4 | Seek, pause, full screen, exit full screen | All respond, no black screen |

**Likely cause.** No playback: as S2/S3. Playback at a lower resolution than
stock Firefox: not a setting. Glyph's build has no Mozilla VMP signature for
the Widevine host check, so Netflix may serve a lower resolution (audit
section 1, finding 6). A lower N3 resolution than stock Firefox is expected
and is recorded, not a failure; no playback is a failure.

### Y. YouTube (youtube.com)

| ID | Steps | Pass |
|---|---|---|
| Y1 | Open `https://www.youtube.com/`, play a video | Plays with sound after you click play. No "ad blockers are not allowed" wall that stops playback |
| Y2 | Change quality to 1080p, seek, full screen, Picture-in-Picture (the PiP button on the video) | All work |
| Y3 | Sign in with a Google test account | Signed in, avatar shown, history recorded |
| Y4 | Open a members-only or rental title, if the account has one | DRM prompt as S2 (skip if not available) |

**Likely cause.** A playback wall or a black player: uBlock Origin
(`settings/policies.json:7-19`; `ublock-quick-fixes` is on for exactly this),
check whether its lists are up to date in its dashboard. Sign-in failures: see
G1.

### G. Google (accounts.google.com, docs.google.com)

| ID | Steps | Pass |
|---|---|---|
| G1 | Open `https://accounts.google.com/`, sign in with a test account | Signed in. No "This browser or app may not be secure" page |
| G2 | Open `https://docs.google.com/document/`, create a blank document, type a paragraph, bold a word, change the font from the toolbar menu | Text appears as you type, menus open fully, "Saved to Drive" appears |
| G3 | Copy text from the document and paste it into the same document; right-click > Paste | Paste works (Docs may ask for clipboard permission: allow) |
| G4 | Share the document with a second account and open it there in a private window | Opens and edits live |

**Likely cause.** G1 "browser may not be secure": the user agent does not say
Firefox. Check `about:support` > User Agent; Glyph names Firefox in it with
`patches/branding/020-ua-name-firefox.patch` (audit section 2,
`firefox-in-UA.patch`, take; section 3 row
`general.useragent.compatMode.firefox`). G2 broken menus: Firefox lists a WebCompat
intervention for this page in `about:compat` (`docs.google.com`, Mozilla bug
1836872), but on 161 it only applies when
`layout.css.fake-webkit-scrollbar.enabled` is false, and that preference
defaults to true, so it is listed but inactive. A G2 failure is not explained
by a missing intervention: compare with stock Firefox before suspecting one.

### H. GitHub (github.com)

| ID | Steps | Pass |
|---|---|---|
| H1 | Open `https://github.com/login`, sign in with username, password and the account's 2FA code | Signed in, dashboard shown |
| H2 | Sign out. On the login page choose **Sign in with a passkey**, using a passkey registered on this account (security key, or the operating system's authenticator: Windows Hello, macOS iCloud Keychain, or a phone) | The browser's WebAuthn dialog appears, you are signed in |
| H3 | Settings > Password and authentication > *Add a passkey* | Registration completes |
| H4 | Open a pull request's *Files changed* view and leave a review comment | Comment posted |

**Likely cause.** Glyph changes no WebAuthn setting
(`security.webauth.webauthn` stays at its default,
`modules/libpref/init/StaticPrefList.yaml:19317`), so an H2/H3 failure that
does not happen in stock Firefox points at the build rather than a pref.
On macOS, check whether the system passkey sheet appears at all: if only the
macOS platform authenticator fails, suspect the unsigned build (Code signing
is "later" in `docs/DECISIONS.md`); this is unverified, so note what you see.

### B. A bank (public pages and login page)

Use Chase (`https://www.chase.com/`, the bank in `sites.json`), and one bank
the tester uses locally. **Do not enter real credentials.**

| ID | Steps | Pass |
|---|---|---|
| B1 | Open the home page, accept or decline the cookie banner (decline non-essential), open two product pages | Pages load fully, no "unsupported browser" banner |
| B2 | Open the sign-in page | The username and password fields and the sign-in button render and accept typing. Do not submit |
| B3 | Open the bank's "find a branch" or ATM locator and allow location when asked | A map shows near you, or the site falls back to asking for a postcode |

**Likely cause.** Missing login form or an "unsupported browser" notice:
uBlock Origin's privacy lists blocking the bank's anti-fraud script
(`settings/policies.json:7-19`, `ublock-privacy` and `easyprivacy`), then FPP
(`settings/glyph.cfg:75`). A page that does not resolve at all: Quad9's
filtering resolver (`settings/glyph.cfg:94`; audit section 3 row
`network.trr.uri`, which endpoint is owner decision 4). B3 location: Glyph
uses only the operating system's location (`settings/glyph.cfg:125`); with OS
location services off, the site must fall back. Audit rows to rule out on a
corporate network: `security.enterprise_roots.enabled` and
`security.cert_pinning.enforcement_level` (**BREAKS SITES**, not set by Glyph).

### D. Discord (discord.com/app)

| ID | Steps | Pass |
|---|---|---|
| D1 | Open `https://discord.com/login`, sign in with email and password (Discord may show an hCaptcha) | Signed in; the captcha, if shown, is solvable in one or two rounds |
| D2 | Open a server, send a message, upload an image, add a reaction | All work; the channel list scrolls |
| D3 | Join a voice channel and allow the microphone | Connected (green), the speaking indicator lights when you talk |

**Likely cause.** Endless captcha rounds at D1: FPP (`settings/glyph.cfg:75`),
then uBlock Origin. Scrollbars missing: Firefox ships a WebCompat
intervention for discord.com (Mozilla bug 2029246). D3: WebRTC is unchanged by
Glyph; check the site permission in the address bar.

### M. Microsoft 365 and Outlook on the web (outlook.office.com, office.com)

| ID | Steps | Pass |
|---|---|---|
| M1 | Open `https://outlook.office.com/`, sign in with a Microsoft test account (personal accounts land on outlook.live.com) | Inbox loads; no redirect loop between login.microsoftonline.com / login.live.com and Outlook |
| M2 | Open a message, reply, attach a file, send | Sent |
| M3 | Open `https://www.office.com/`, create a Word document, type a line | The editor loads and saves |
| M4 | Quit and restart Glyph, open Outlook | Still signed in |

**Likely cause.** Redirect loop or "we couldn't sign you in": cross-site
cookies in the sign-in frames (Total Cookie Protection,
`settings/glyph.cfg:84`, Firefox's own default; SmartBlock and storage-access
fixes for Microsoft sign-in ship in the WebCompat add-on, see
`docs/site-interventions.md`), then uBlock Origin. Audit rows not set by
Glyph but worth checking in `about:config` if the sign-in popup misbehaves:
`browser.link.open_newwindow.restriction` and
`network.http.referer.XOriginTrimmingPolicy` (**BREAKS SITES**).

### K. Captchas

| ID | Steps | Pass |
|---|---|---|
| K1 | Open `https://accounts.hcaptcha.com/demo`, solve the hCaptcha, submit | Accepted within three challenge rounds |
| K2 | Open `https://www.google.com/recaptcha/api2/demo`, tick "I'm not a robot", submit | Accepted with the tick alone, or after one image challenge |
| K3 | Repeat K1 and K2 in a private window | Same |
| K4 | If a Cloudflare "Verify you are human" check appeared anywhere in this run, note the site and whether it passed | Passed without a loop |

**Likely cause.** Repeated or unsolvable challenges: FPP canvas randomization
(`settings/glyph.cfg:75-76`); turn it off (see the triage table) and retry to
confirm. The stronger protection, `privacy.resistFingerprinting`, is a known
cause of failed bot checks (audit section 1, finding 1, row **BREAKS SITES**);
it must be `false` here (`settings/glyph.cfg:77-78`). Captchas also score
clean profiles and new IP addresses lower: compare with stock Firefox in a
fresh profile on the same network before calling it a Glyph failure.

### X. Canvas readback (canvas-randomize-readback.patch, canvas-randomize-webgl-todataurl.patch)

Every window gives a page that reads canvas pixels back (`getImageData`, a
2D or WebGL canvas's `toDataURL` and `toBlob`, WebGL `readPixels`) a few slightly
changed pixels: up
to 255 pixels per read, each colour channel by at most 3, alpha never.
`tests/runtime/canvas_noise_check.py` checks that on every build, in a local
page. A canvas handed to a worker with `transferControlToOffscreen()` is not
noised yet (issue #128). These rows check what it cannot: whether real sites still work. Do each
in Glyph and in stock Firefox 162.0.1, side by side.

| ID | Steps | Pass |
|---|---|---|
| X1 | Canvas editors and drawing apps: in Photopea (`https://www.photopea.com/`) and Excalidraw (`https://excalidraw.com/`), draw shapes in a few solid colours, use the fill (paint bucket) tool inside a shape, export a PNG | Fills cover the whole shape with no specks or gaps; colours match what was picked; the export looks the same as Firefox's |
| X2 | Colour pickers that sample the canvas: Photopea's eyedropper on a solid colour you drew, and an online image colour picker on an uploaded image | The sampled value matches the colour (Glyph may differ from Firefox by at most 3 per channel on a few pixels; a picker that averages matches, or is within 1) |
| X3 | QR and barcode readers: an online QR reader with the camera (allow it when asked) and with an uploaded image of a QR code and of a barcode | Each code decodes, as quickly as in Firefox |
| X4 | Pixel-exact canvas and WebGL games: a canvas puzzle or pixel-art game and a WebGL game (for example a game on `https://www.crazygames.com/`). Play a minute; open `about:support` in another tab only if you need the graphics details | Sprites, hit tests and colours behave as in Firefox; the frame rate (the game's own counter, or how smooth it feels) is no worse. The patch copies and changes the pixels on every readback call, so a game that reads back every frame is where a slowdown shows |
| X5 | `toDataURL` output: on a page that exports its canvas (for example "Save as image" in Excalidraw), save a PNG in each browser and open both in an image viewer | Both look the same; no visible noise or colour shift. The automated check shows the pixels are changed once, not twice |
| X6 | Canva (`https://www.canva.com/`, a test account): make a design with a large solid colour block, Share > Download as PNG, in Glyph and in Firefox. Open both, sample the block's colour at a few points | The block is one flat colour in both, the same colour in both files (a few pixels off by at most 3 per channel is expected in Glyph and passes) |

**Likely cause.** Specks in fills, wrong picked colours or unreadable codes:
the canvas noise. Confirm with the triage row "Canvas readback noise" (turn
Enhanced Tracking Protection off for the site): if that fixes it, it is the
noise. The options are then the canvas permission prompt (the Strict
switch), a per-site override, or dropping the readback part of the patch
(issue #29); that is the owner's decision.

## Recording results

Copy this table into the release's tracking issue (or the release pull
request), one row per check. Results: **pass**, **fail**, **flaky** (failed
then passed on retry: say how often), **n/a** (could not run: say why), or
**fail (also in Firefox)**.

```markdown
Glyph <version> (Firefox <version>, commit <sha>) on <OS and version>, <date>, tester <name>
Fresh profile: yes. Stock Firefox <version> for comparison: yes/no.

| ID | Result | Notes (what you saw; suspect confirmed by which toggle) |
|---|---|---|
| Setup 5 (about:compat) | | |
| Setup 6 (prefs) | | |
| C1 | | |
| C2 | | |
| C3 | | |
| C4 | | |
| S1 | | |
| S2 | | |
| S3 | | |
| S4 | | |
| S5 | | |
| N1 | | |
| N2 | | |
| N3 | | Glyph: <resolution> <bitrate>; Firefox: <resolution> <bitrate> |
| N4 | | |
| Y1 | | |
| Y2 | | |
| Y3 | | |
| Y4 | | |
| G1 | | |
| G2 | | |
| G3 | | |
| G4 | | |
| H1 | | |
| H2 | | authenticator used: |
| H3 | | |
| H4 | | |
| B1 | | bank(s): |
| B2 | | |
| B3 | | |
| D1 | | |
| D2 | | |
| D3 | | |
| M1 | | |
| M2 | | |
| M3 | | |
| M4 | | |
| K1 | | |
| K2 | | |
| K3 | | |
| K4 | | |
| X1 | | |
| X2 | | |
| X3 | | |
| X4 | | |
| X5 | | |
| X6 | | |
```

A release is blocked by any **fail** that does not also happen in stock
Firefox, except N3's resolution (recorded, not blocking).

## Filing a "site breaks" issue

One issue per site and symptom. Search first
(`gh issue list --search "<site> in:title"`). Then:

```sh
gh issue create --label bug --title "site breaks: <site>: <symptom in a few words>" --body-file issue.md
```

with this body:

```markdown
**Site and page:** <URL, with any personal parts removed>
**Check ID:** <for example S2, or "not in the checklist">
**Glyph:** <version>, Firefox <version>, commit <sha>, <OS and version>
**Fresh profile:** yes/no. **Settings changed from the defaults:** none / <list>

**Steps**
1.
2.

**Expected:** <what pass looks like>
**What happened:** <what you saw; console errors from Ctrl+Shift+K if any>

**Stock Firefox <version>, fresh profile:** works / also breaks
**Suspect confirmed:** <the one toggle from the triage table that made it work, or "none of them">
**about:compat:** <does it list an intervention for this site?>
```

Leave out screenshots of personal data (inboxes, account pages). A failure
confirmed against one toggle points at a fix: a site-specific intervention
(`docs/site-interventions.md`), a change of default (an owner decision,
`docs/DECISIONS.md`), or an upstream bug at Mozilla's webcompat tracker when
stock Firefox breaks too.
