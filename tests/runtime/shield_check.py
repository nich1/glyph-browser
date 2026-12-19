#!/usr/bin/env python3
"""Runtime check of Glyph's shield section in the trust panel, in a built browser.

    tests/runtime/shield_check.py --browser PATH [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser. It loads a page from a local HTTP server on
127.0.0.1 and opens the panel the address bar's shield opens in Firefox 162,
the trust panel (gTrustPanelHandler.showPopup), as a script in the browser
window's chrome context.

First, the harness: the profile starts with only the prefs start_prefs()
lists, none of them a pref this check judges (JUDGED_PREFIXES), and the
browser starts with none of those set (aside from what Firefox writes in a
new profile: the "standard" tracking protection category and the one-time
privacy.trackingprotection.allow_list.hasMigratedCategoryPrefs marker),
without Marionette's recommended prefs, and with
no site on Firefox's tracker allow list. Then it reads back what
patches/ui/090-shield-section.patch adds:

- the section #glyph-shield-section is in the panel and shown, after the
  tracking protection switch's #trustpanel-toggle-section;
- the uBlock Origin row is shown while the bundled uBlock Origin runs; its
  accessible name, read through nsIAccessibilityService, includes the host
  the panel shows, and its accessible description says it opens uBlock
  Origin; Firefox's own tracker switch's accessible name includes the host
  too;
- Tab reaches the row and Return on it closes the panel and opens uBlock
  Origin's own popup (keys through nsITextInputProcessor);
- in a normal window there is no private-window note, and an element of
  class glyph-shield-per-site (what the per-site fingerprinting switches of
  later patches use), added for the test, is shown;
- with uBlock Origin disabled (AddonManager), the row and the section are
  hidden; enabled again, the row is back;
- on about:preferences, which the allow list cannot handle, the section is
  hidden although uBlock Origin runs;
- in a private window, on the same page, the note is shown and its
  accessible name is its text, the glyph-shield-per-site element is hidden,
  and the uBlock Origin row is still shown (Glyph's policy allows uBlock
  Origin in private windows);
- with uBlock Origin's private-browsing permission removed, the row is
  hidden in the private window and the note still shows; with uBlock Origin
  disabled, the private window's section shows only the note;
- in the private window, Firefox's tracker switch, whose accessible name
  includes the host, writes a session permission (trackingprotection-pb)
  for the private principal and nothing for the normal-window one;
- no glyph.* pref was written while the private window was used; once it
  is closed, no judged pref has changed, the test hosts have exactly the
  permissions they had before (the private one is gone), and no site is on
  Firefox's tracker allow list.

What patches/ui/100-shield-stricter.patch adds, on a page of
http://glyph-stricter.test with a frame from http://glyph-frame.test, a
third party (network.dns.localDomains maps both to this machine):

- the "Stricter fingerprinting protection" switch is shown, off; its
  accessible name, read through nsIAccessibilityService, includes the host
  the panel shows, and its accessible description says the site may break;
- Tab reaches it and Space turns it on: glyph.shield.stricterSites holds the
  site, and privacy.fingerprintingProtection.granularOverrides holds an
  entry the test wrote before, followed by Glyph's two entries for the site
  (first party, and third party "*"); the panel closes, the tab reloads and
  Firefox gives the page and the third-party frame every fingerprinting
  protection target (WindowContext.overriddenFingerprintingSettings with
  HttpUserAgent; the frame's comes from the thirdPartyDomain "*" entry);
- the switch shows on when the panel opens again, its accessible name still
  with the host; glyph.shield.stricterWritten records Glyph's two entries,
  and no permission is written for the site; Glyph's entries come back when
  Firefox's pref is edited by hand to drop them;
- turning it off clears glyph.shield.stricterSites and
  glyph.shield.stricterWritten, leaves only the test's own entry in Firefox's
  pref, reloads the tab, and the page and the frame have the default
  targets again;
- editing glyph.shield.stricterSites by hand writes Glyph's two entries, and
  clearing it leaves Firefox's pref without a user value;
- the switch is hidden while the site is on Firefox's allow list, while
  privacy.resistFingerprinting is on, while Firefox's pref or
  glyph.shield.stricterSites is locked, and while Firefox's pref or the
  baseline pref Firefox reads before it holds something other than a JSON
  array;
- on http://glyph-stricter.example, whose top-level part is longer than the
  6 letters Firefox 161's schema pattern allowed, the switch is shown and
  works: Firefox 162 checks each entry and its pattern accepts 2 to 63
  letters (see docs/shield.md, section 3.1);
- GlyphShield.setStricter refuses glyph_stricter.example, whose underscore
  Firefox 162's domain pattern rejects, and writes nothing;
- on 127.0.0.1, an IP address with no base domain, the switch is hidden and
  GlyphShield.setStricter refuses the address;
- in a private window on the same site the switch is hidden, and a click on
  it writes neither pref.

What patches/ui/110-shield-strict.patch adds, on the same page of
http://glyph-stricter.test, with GlyphStrict turned on and off by the script:

- with Strict off, there is no Strict line and no "Resist fingerprinting on
  this site" switch, and Firefox's tracking protection switch keeps its own
  line; the same after Strict is turned off again;
- with Strict on, the page resists fingerprinting
  (WindowContext.shouldResistFingerprinting); the "Strict mode is on" line
  and its Settings button are shown, the button's accessible name says what
  it opens, and Firefox's switch has Glyph's line saying what it does under
  Strict;
- the switch is shown, on; its accessible name, read through
  nsIAccessibilityService, includes the host, and its accessible description
  says turning it off removes the site's fingerprinting protection;
- Tab reaches it and Space turns it off: glyph.strict.exemptedDomains holds
  an exception the test wrote before, then the site and "*.site";
  privacy.resistFingerprinting.exemptedDomains holds Firefox's default entry
  and both; the panel closes, the tab reloads and the page no longer
  resists fingerprinting; Settings' Strict card lists both sites;
- the switch shows off, its accessible name still with the host, and no
  permission is written for the site; a click turns it on: only the site's
  entries go, the page resists fingerprinting again, and Settings lists only
  the other site;
- Firefox's tracker switch under Strict: its accessible name includes the
  host, on and off; turned off, it writes the trackingprotection permission
  for the site, kept (EXPIRE_NEVER), and no judged pref; the page still
  resists fingerprinting, and the line under that switch says trackers
  aren't blocked and resisting fingerprinting stays on; turned on again, the
  permission is gone, no judged pref has changed, and the line is the
  "Blocks trackers" one;
- Tab reaches the Settings button and Return opens
  about:preferences#privacy-glyphStrict in a new tab (Settings then rewrites
  the hash to #privacy), whose Strict card carries that subcategory and is
  highlighted;
- the switch is hidden while glyph.strict.exemptedDomains or
  privacy.resistFingerprinting.exemptedDomains is locked, and on an IP
  address, where GlyphStrict.setExempted refuses to write;
- with uBlock Origin disabled, the section still shows the Strict line and
  the switch;
- in a private window the Strict line shows, the switch is hidden, and a
  click on it writes no glyph.* pref and leaves Firefox's exempted domains
  as they were;
- Strict turned off again, with Glyph's list cleared: neither
  glyph.strict.exemptedDomains nor Firefox's exempted domains has a user
  value left.

uBlock Origin missing takes the same path as disabled (no WebExtensionPolicy)
and is not run separately: Glyph's policy does not allow uninstalling it.

Stock Firefox 162.0.1, or a Glyph build without patch 090, fails "the trust
panel has #glyph-shield-section" (and stock Firefox, with no uBlock Origin
bundled, "the bundled uBlock Origin is running"), while the harness checks
pass; tests/runtime/shield.md shows the run. A build without patch
100 fails "stricter: the switch is shown", and one without patch 110 fails
"strict on: the Strict line is shown".

With --out, a screenshot of the window with the panel open is saved there as
shield.png.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import functools
import http.server
import importlib.util
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

UBO_ID = "uBlock0@raymondhill.net"

# Test hosts for the Stricter switch. Their base domains are themselves (no
# public suffix list entry for .test or .example). The frame host is a third
# party to the site. The long host's top-level part is longer than the 6
# letters the schema's pattern allows.
STRICTER_HOST = "glyph-stricter.test"
FRAME_HOST = "glyph-frame.test"
LONG_TLD_HOST = "glyph-stricter.example"

# What the shield's switches write, and what decides whether they are shown or
# take effect: prefs whose name starts with one of these. The harness sets
# none of them (start_prefs), and the browser must start with none set
# (HARNESS_CHECKS), or the harness, not the build, would decide the result.
# Each switch's writes are judged against them, and a private window must
# leave every one as it found it.
JUDGED_PREFIXES = [
    "glyph.shield.",
    "glyph.strict.",
    "privacy.fingerprintingProtection",
    "privacy.baselineFingerprintingProtection",
    "privacy.resistFingerprinting",
    "privacy.trackingprotection",
    "browser.contentblocking.category",
    "network.cookie.cookieBehavior",
]
# Firefox's own tracker switch writes these permissions: the first in a normal
# window, the second, for the session only, in a private one
# (toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs:52-62).
TRACKER_PERMISSIONS = ["trackingprotection", "trackingprotection-pb"]


def start_prefs():
    """The profile's prefs at start, and nothing else.

    remote.prefs.recommended false: Marionette's recommended prefs would set
    privacy.trackingprotection.enabled and .pbmode.enabled false on the
    default branch (remote/shared/RecommendedPreferences.sys.mjs:382-383,
    applied at :519-575), which makes Firefox's ContentBlockingPrefs re-derive
    the tracking protection category (browser/components/protections/
    ContentBlockingPrefs.sys.mjs:384-397) and turns off tracking protection in
    private windows: what this check judges. It also stops them turning off
    distribution add-ons (:300); uBlock Origin is installed from the package's
    distribution/ folder, which Firefox does unless
    extensions.installDistroAddons is false (toolkit/mozapps/extensions/
    internal/XPIProvider.sys.mjs:3371).
    network.dns.localDomains resolves the three test hosts to this machine
    (netwerk/dns/nsDNSService2.cpp); it decides no switch.
    dom.security.https_first false: the test pages are http:// only; it
    decides no switch.
    """
    prefs = {
        "remote.prefs.recommended": False,
        "network.dns.localDomains": f"{STRICTER_HOST},{FRAME_HOST},{LONG_TLD_HOST}",
        "dom.security.https_first": False,
    }
    leaked = sorted(n for n in prefs if n.startswith(tuple(JUDGED_PREFIXES)))
    if leaked:
        raise SystemExit(f"the harness would set prefs this check judges: {leaked}")
    return prefs


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# uBlock Origin is installed from the package's distribution/ folder at the
# first start and then starts; its WebExtensionPolicy exists while it runs.
UBO_RUNNING = """
return !!WebExtensionPolicy.getByID(arguments[0]);
"""

# Helpers shared by the check scripts, run in the first browser window.
HEAD = """
const [UBO_ID, URL] = arguments;
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
const tick = () => new Promise(r => setTimeout(r, 100));
async function until(fn, ms = 10000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      if (await fn()) {
        return true;
      }
    } catch (e) {}
    await tick();
  }
  try {
    return !!(await fn());
  } catch (e) {
    return false;
  }
}
const a11y = Cc["@mozilla.org/accessibilityService;1"].getService(
  Ci.nsIAccessibilityService);
async function accessible(el) {
  let acc = null;
  await until(() => (acc = a11y.getAccessibleFor(el)));
  return acc ? { name: acc.name, description: acc.description } : {};
}
const { ViewPopup } = ChromeUtils.importESModule(
  "resource:///modules/ExtensionPopups.sys.mjs");

// Loads url (by default URL) in win's selected tab and waits until the trust
// panel's handler knows the page (the allow list can handle it once its
// window global has a content principal).
async function load(win, url = URL) {
  win.gBrowser.loadURI(Services.io.newURI(url), {
    triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
  });
  return until(() => {
    const b = win.gBrowser.selectedBrowser;
    return b.currentURI.spec == url &&
      b.browsingContext.currentWindowGlobal?.contentBlockingAllowListPrincipal
        ?.isContentPrincipal;
  }, 30000);
}
async function openPanel(win) {
  const shown = new Promise(r => win.document.addEventListener("popupshown", function f(e) {
    if (e.target.id == "trustpanel-popup") {
      win.document.removeEventListener("popupshown", f);
      r();
    }
  }));
  await win.gTrustPanelHandler.showPopup();
  await Promise.race([shown, new Promise(r => setTimeout(r, 10000))]);
  return win.document.getElementById("trustpanel-popup");
}
async function closePanel(win) {
  const popup = win.document.getElementById("trustpanel-popup");
  if (popup && popup.state != "closed") {
    const { PanelMultiView } = ChromeUtils.importESModule(
      "moz-src:///browser/components/customizableui/PanelMultiView.sys.mjs");
    PanelMultiView.hidePopup(popup);
    await until(() => popup.state == "closed");
  }
}
const $ = (win, id) => win.document.getElementById(id);
const shown = el => !!el && !el.hidden && el.getBoundingClientRect().height > 0;
const P = Services.prefs;
const OVR = "privacy.fingerprintingProtection.granularOverrides";
const SITES = "glyph.shield.stricterSites";
const WRITTEN = "glyph.shield.stricterWritten";
const userValue = n => P.prefHasUserValue(n) ? P.getStringPref(n) : null;
// Every pref this check judges that has a user value, as name=value.
const JUDGED = @@JUDGED@@;
const TRACKER_PERMISSIONS = @@TRACKER@@;
function judgedPrefs() {
  const names = new Set();
  for (const prefix of JUDGED) {
    for (const n of P.getChildList(prefix)) {
      if (P.prefHasUserValue(n)) {
        names.add(n);
      }
    }
  }
  return [...names].sort().map(n => {
    switch (P.getPrefType(n)) {
      case P.PREF_BOOL: return `${n}=${P.getBoolPref(n)}`;
      case P.PREF_INT: return `${n}=${P.getIntPref(n)}`;
      default: return `${n}=${P.getStringPref(n)}`;
    }
  }).join(";");
}
// Firefox's tracker switch: the permission it writes for a page's principal
// (ContentBlockingAllowList.sys.mjs:52-62, :71-86).
const allowPrincipal = (w = window) =>
  w.gBrowser.selectedBrowser.browsingContext.currentWindowGlobal?.contentBlockingAllowListPrincipal;
function permissionOf(prin, type) {
  const perm = prin ? Services.perms.getPermissionObject(prin, type, true) : null;
  return perm ? { capability: perm.capability, expireType: perm.expireType } : null;
}
// Every permission of a test host's principal, private ones included.
function sitePermissions(hosts) {
  return Services.perms.all.filter(p => {
    try {
      return hosts.includes(p.principal.host);
    } catch (e) {
      return false;
    }
  }).map(p => `${p.principal.origin}|${p.type}|${p.capability}|${p.expireType}`).sort().join(";");
}
"""

# Before anything else: the browser starts with none of the prefs this check
# judges set, Marionette's recommended prefs were not applied, and no site is
# on Firefox's allow list. Firefox itself writes two judged prefs in a new
# profile, and only these values of them are allowed: the tracking protection
# category "standard", for a profile whose prefs match it (browser/components/
# protections/ContentBlockingPrefs.sys.mjs:384-397, from init at :519-521),
# and, once its exception list service starts, the one-time migration marker,
# after which it writes nothing more while the category is "standard"
# (netwerk/url-classifier/UrlClassifierExceptionListService.sys.mjs:219,
# :264-285).
HARNESS_CHECKS = HEAD + """
const FIREFOX_OWN = [
  "browser.contentblocking.category=standard",
  "privacy.trackingprotection.allow_list.hasMigratedCategoryPrefs=true",
];
const set = judgedPrefs();
const unexpected = set.split(";").filter(e => e && !FIREFOX_OWN.includes(e));
check("harness: the profile starts with no judged pref set, except what Firefox writes in a new profile",
      unexpected.length == 0, set);
check("harness: Marionette's recommended prefs were not applied",
      P.getBoolPref("remote.prefs.recommended.applied", false) === false);
const trackerPerms = Services.perms.getAllByTypes(TRACKER_PERMISSIONS);
check("harness: no site is on Firefox's tracker allow list",
      trackerPerms.length == 0, trackerPerms.map(p => p.principal.origin).join(","));
return results;
"""

NORMAL_CHECKS = HEAD + """
check("the page loaded", await load(window), gBrowser.currentURI.spec);
let popup = await openPanel(window);
check("the trust panel opened", popup?.state == "open", popup?.state);
const section = $(window, "glyph-shield-section");
check("the trust panel has #glyph-shield-section", !!section);
if (!section) {
  await closePanel(window);
  return results;
}
check("the section follows the tracking protection switch's section",
      section.previousElementSibling?.id == "trustpanel-toggle-section",
      section.previousElementSibling?.id);
check("the section is shown on a web page", shown(section));

const row = $(window, "glyph-shield-ublock");
check("the uBlock Origin row is shown", shown(row));
const host = $(window, "trustpanel-popup-host").getAttribute("value");
await until(() => row.getAttribute("aria-label"));
const acc = await accessible(row);
check("the panel shows the page's host", host && host.includes("127.0.0.1"), host);
check("the row's accessible name includes the host",
      host && (acc.name || "").includes(host) && /uBlock Origin/.test(acc.name || ""),
      acc.name);
check("the row's accessible description says it opens uBlock Origin",
      /Opens uBlock Origin/.test(acc.description || ""), acc.description);
// Firefox's tracker switch: Firefox names it with the host
// (browser-trustPanel.js:871-879, browser.ftl:1759-1764).
let etpAcc = {};
await until(async () => {
  etpAcc = await accessible($(window, "trustpanel-toggle").buttonEl);
  return host && (etpAcc.name || "").includes(host);
});
check("Firefox's tracker switch's accessible name includes the host",
      host && (etpAcc.name || "").includes(host) && /On for/.test(etpAcc.name || ""), etpAcc.name);
check("normal window: no private-window note",
      !shown($(window, "glyph-shield-private-note")));

// The per-site fingerprinting switches of later patches carry this class.
const perSite = document.createXULElement("label");
perSite.className = "glyph-shield-per-site";
perSite.id = "glyph-test-per-site";
perSite.setAttribute("value", "per-site test element");
section.appendChild(perSite);
await closePanel(window);
popup = await openPanel(window);
check("normal window: a per-site switch is shown", shown(perSite));

// Keyboard: Tab reaches the row; Return closes the panel and opens uBlock
// Origin's popup through its browser action.
window.focus();
const tip = Cc["@mozilla.org/text-input-processor;1"].createInstance(
  Ci.nsITextInputProcessor);
tip.beginInputTransactionForTests(window);
function press(key, code, keyCode) {
  const ev = new KeyboardEvent("", { key, code, keyCode });
  tip.keydown(ev);
  tip.keyup(ev);
}
let tabs = 0;
while (document.activeElement != row && tabs < 30) {
  press("Tab", "Tab", KeyboardEvent.DOM_VK_TAB);
  tabs++;
  await tick();
}
check("keyboard: Tab reaches the uBlock Origin row",
      document.activeElement == row, `${tabs} presses, on ${document.activeElement?.id}`);
const ext = WebExtensionPolicy.getByID(UBO_ID)?.extension;
const action = gUnifiedExtensions.browserActionFor(WebExtensionPolicy.getByID(UBO_ID));
if (document.activeElement == row) {
  press("Enter", "Enter", KeyboardEvent.DOM_VK_RETURN);
} else {
  row.doCommand();
}
const opened = await until(() => ViewPopup.for(ext, window) || action?.pendingPopup);
check("the row opens uBlock Origin's popup", opened);
check("the row closes the trust panel",
      await until(() => $(window, "trustpanel-popup").state == "closed"));
const ubo = ViewPopup.for(ext, window);
if (ubo) {
  ubo.closePopup();
  await tick();
}
perSite.remove();
return results;
"""

DISABLED_CHECKS = HEAD + """
const { AddonManager } = ChromeUtils.importESModule(
  "resource://gre/modules/AddonManager.sys.mjs");
const addon = await AddonManager.getAddonByID(UBO_ID);
await addon.disable();
check("uBlock Origin disabled", await until(() => !WebExtensionPolicy.getByID(UBO_ID)));
let popup = await openPanel(window);
check("disabled: the trust panel opened", popup?.state == "open", popup?.state);
check("disabled: the uBlock Origin row is hidden",
      !shown($(window, "glyph-shield-ublock")));
check("disabled: the section is hidden in a normal window",
      !shown($(window, "glyph-shield-section")));
await closePanel(window);
await addon.enable();
check("uBlock Origin enabled again",
      await until(() => WebExtensionPolicy.getByID(UBO_ID), 30000));
popup = await openPanel(window);
check("enabled again: the uBlock Origin row is back",
      shown($(window, "glyph-shield-ublock")));
await closePanel(window);

// A page the allow list cannot handle (about:preferences has the system
// principal): the section is hidden although uBlock Origin runs.
const ABOUT = "about:preferences";
gBrowser.loadURI(Services.io.newURI(ABOUT), {
  triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
});
check("about: page loaded", await until(() =>
  gBrowser.currentURI.spec == ABOUT &&
  gBrowser.selectedBrowser.browsingContext.currentWindowGlobal?.documentURI?.spec == ABOUT,
  30000), gBrowser.currentURI.spec);
const { ContentBlockingAllowList } = ChromeUtils.importESModule(
  "moz-src:///toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs");
check("about: page: the allow list cannot handle it",
      !ContentBlockingAllowList.canHandle(gBrowser.selectedBrowser));
popup = await openPanel(window);
check("about: page: the trust panel opened", popup?.state == "open", popup?.state);
check("about: page: uBlock Origin runs", !!WebExtensionPolicy.getByID(UBO_ID));
check("about: page: the section is hidden", !shown($(window, "glyph-shield-section")));
await closePanel(window);
check("back on the web page", await load(window));
return results;
"""

STRICTER_CHECKS = HEAD + """
const [, , SITE_URL, LONG_URL] = arguments;
const SITE = Services.io.newURI(SITE_URL).host;
const LONG_SITE = Services.io.newURI(LONG_URL).host;
const { GlyphShield } = ChromeUtils.importESModule(
  "moz-src:///browser/components/protections/GlyphShield.sys.mjs");
const { ContentBlockingAllowList } = ChromeUtils.importESModule(
  "moz-src:///toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs");
const USER_ENTRY = { firstPartyDomain: "user-entry.example.org", overrides: "-AllTargets" };
const GLYPH = [
  { firstPartyDomain: SITE, overrides: "+AllTargets" },
  { firstPartyDomain: SITE, thirdPartyDomain: "*", overrides: "+AllTargets" },
];
const same = (a, b) => JSON.stringify(a) == JSON.stringify(b);
const overrides = () => {
  const v = userValue(OVR);
  try {
    return v === null ? null : JSON.parse(v);
  } catch (e) {
    return v;
  }
};
const toggle = () => $(window, "glyph-shield-stricter");
const toggleShown = () => shown($(window, "glyph-shield-stricter-box")) && shown(toggle());
const windowContext = () => gBrowser.selectedBrowser.browsingContext.currentWindowContext;
// Whether Firefox gives the page every target: HttpUserAgent is not in the
// default Fingerprinting Protection set (RFPTargetsDefault.inc).
const hasEveryTarget = wc => {
  const set = wc?.overriddenFingerprintingSettings;
  return !!set && ChromeUtils.shouldResistFingerprinting("HttpUserAgent", set, false);
};
const everyTarget = () => hasEveryTarget(windowContext());
// The page's third-party frame, loaded from FRAME_HOST.
const frameContext = () => {
  const wc = gBrowser.selectedBrowser.browsingContext.children[0]?.currentWindowContext;
  return wc?.documentURI?.host == "glyph-frame.test" ? wc : null;
};
const frameEveryTarget = () => hasEveryTarget(frameContext());
const reloaded = (before, url = SITE_URL) => until(() => {
  const wc = windowContext();
  return wc && wc != before && wc.documentURI?.spec == url;
}, 30000);

P.setStringPref(OVR, JSON.stringify([USER_ENTRY]));
check("stricter: the page loaded", await load(window, SITE_URL), gBrowser.currentURI.spec);
let popup = await openPanel(window);
check("stricter: the trust panel opened", popup?.state == "open", popup?.state);
check("stricter: the switch is shown", toggleShown());
if (!toggle()) {
  await closePanel(window);
  P.clearUserPref(OVR);
  return results;
}
check("stricter: the switch is off at first", !toggle().pressed);
const host = $(window, "trustpanel-popup-host").getAttribute("value");
let acc = {};
await until(async () => {
  acc = await accessible(toggle().buttonEl);
  return host && (acc.name || "").includes(host);
});
check("stricter: the switch's accessible name includes the host",
      host && host.includes(SITE) && (acc.name || "").includes(host) &&
        /Stricter fingerprinting protection/.test(acc.name || ""),
      `${acc.name} (host ${host})`);
check("stricter: the switch's accessible description says the site may break",
      /may break/.test(acc.description || ""), acc.description);

// Keyboard: Tab reaches the switch, Space turns it on.
window.focus();
const tip = Cc["@mozilla.org/text-input-processor;1"].createInstance(
  Ci.nsITextInputProcessor);
tip.beginInputTransactionForTests(window);
function press(key, code, keyCode) {
  const ev = new KeyboardEvent("", { key, code, keyCode });
  tip.keydown(ev);
  tip.keyup(ev);
}
let tabs = 0;
while (document.activeElement != toggle() && tabs < 30) {
  press("Tab", "Tab", KeyboardEvent.DOM_VK_TAB);
  tabs++;
  await tick();
}
check("stricter: keyboard: Tab reaches the switch",
      document.activeElement == toggle(), `${tabs} presses, on ${document.activeElement?.id}`);
let before = windowContext();
if (document.activeElement == toggle()) {
  press(" ", "Space", KeyboardEvent.DOM_VK_SPACE);
} else {
  toggle().buttonEl.click();
}
check("stricter: on: glyph.shield.stricterSites holds the site",
      await until(() => userValue(SITES) == SITE), userValue(SITES));
check("stricter: on: Firefox's pref keeps the other entry and adds Glyph's two",
      same(overrides(), [USER_ENTRY, ...GLYPH]), JSON.stringify(overrides()));
check("stricter: on: the panel closed",
      await until(() => $(window, "trustpanel-popup").state == "closed"));
check("stricter: on: the tab reloaded", await reloaded(before));
check("stricter: on: Firefox gives the page every target", await until(everyTarget));
check("stricter: on: Firefox gives the third-party frame every target",
      await until(frameEveryTarget), frameContext()?.documentURI?.spec ?? "no frame");
popup = await openPanel(window);
check("stricter: on: the switch shows on", toggleShown() && toggle().pressed);
acc = await accessible(toggle().buttonEl);
check("stricter: on: the switch's accessible name still includes the host",
      host && (acc.name || "").includes(host), acc.name);
check("stricter: on: glyph.shield.stricterWritten records Glyph's two entries",
      (() => { try { return same(JSON.parse(userValue(WRITTEN)), GLYPH); } catch (e) { return false; } })(),
      userValue(WRITTEN));
check("stricter: on: no permission is written for the site",
      sitePermissions([SITE]) == "", sitePermissions([SITE]));
await closePanel(window);

// Firefox's pref edited by hand: Glyph's entries come back.
P.setStringPref(OVR, JSON.stringify([USER_ENTRY]));
check("stricter: on: Glyph's entries come back after a hand edit of Firefox's pref",
      await until(() => same(overrides(), [USER_ENTRY, ...GLYPH])), JSON.stringify(overrides()));

// Off, with the mouse.
popup = await openPanel(window);
before = windowContext();
toggle().buttonEl.click();
check("stricter: off: glyph.shield.stricterSites is cleared",
      await until(() => userValue(SITES) === null), userValue(SITES));
check("stricter: off: glyph.shield.stricterWritten is cleared", userValue(WRITTEN) === null,
      userValue(WRITTEN));
check("stricter: off: Firefox's pref keeps only the other entry",
      same(overrides(), [USER_ENTRY]), JSON.stringify(overrides()));
check("stricter: off: the tab reloaded", await reloaded(before));
check("stricter: off: the page has the default targets again",
      await until(() => !everyTarget()));
check("stricter: off: the third-party frame has the default targets again",
      await until(() => frameContext() && !frameEveryTarget()),
      frameContext()?.documentURI?.spec ?? "no frame");

// The list edited by hand, with no other entry.
P.clearUserPref(OVR);
P.setStringPref(SITES, SITE);
check("stricter: a hand-edited list writes Glyph's two entries",
      await until(() => same(overrides(), GLYPH)), JSON.stringify(overrides()));
P.clearUserPref(SITES);
check("stricter: clearing the list leaves Firefox's pref without a user value",
      await until(() => userValue(OVR) === null && userValue(WRITTEN) === null),
      `${userValue(OVR)} / ${userValue(WRITTEN)}`);

// Where the switch would change nothing, it is hidden.
async function hiddenWhile(name, setup, undo) {
  try {
    setup();
  } catch (e) {
    check(`stricter: hidden ${name}: set up`, false, e);
    return;
  }
  const p = await openPanel(window);
  check(`stricter: hidden ${name}`, p?.state == "open" && !toggleShown());
  await closePanel(window);
  undo();
}
await hiddenWhile("while the site is on Firefox's allow list",
  () => ContentBlockingAllowList.add(gBrowser.selectedBrowser),
  () => ContentBlockingAllowList.remove(gBrowser.selectedBrowser));
await hiddenWhile("while privacy.resistFingerprinting is on",
  () => P.setBoolPref("privacy.resistFingerprinting", true),
  () => P.clearUserPref("privacy.resistFingerprinting"));
await hiddenWhile("while Firefox's pref is locked",
  () => P.lockPref(OVR), () => P.unlockPref(OVR));
// Libpref locks only a pref that exists: lockPref on glyph.shield.stricterSites,
// which has no value of any kind in a fresh profile, throws
// NS_ERROR_INVALID_ARG (modules/libpref/Preferences.cpp:3973-3976). A default
// value makes it exist, as autoconfig's lockPref() or a policy would; the
// empty default is the module's own fallback.
await hiddenWhile("while glyph.shield.stricterSites is locked",
  () => {
    P.getDefaultBranch("").setStringPref(SITES, "");
    P.lockPref(SITES);
  },
  () => P.unlockPref(SITES));
await hiddenWhile("while Firefox's pref is not a JSON array",
  () => P.setStringPref(OVR, "not json"), () => P.clearUserPref(OVR));
// Firefox reads the baseline pref first; in 162 it skips a pref that is not
// a JSON array and still imports the other
// (FingerprintingWebCompatService.sys.mjs:181-200). The module hides the
// switch anyway, as it did when Firefox 161 imported nothing after it.
const BASELINE = "privacy.baselineFingerprintingProtection.granularOverrides";
await hiddenWhile("while the baseline overrides pref is not a JSON array",
  () => P.setStringPref(BASELINE, "not json"), () => P.clearUserPref(BASELINE));
popup = await openPanel(window);
check("stricter: shown again once those are undone", toggleShown());
await closePanel(window);

// A top-level part longer than Firefox 161's 6 letters: Firefox 162 checks
// each entry (FingerprintingWebCompatService.sys.mjs:209-215), and its domain
// pattern (:24-25) accepts it and the thirdPartyDomain "*".
check("stricter: long top-level part: the page loaded", await load(window, LONG_URL),
      gBrowser.currentURI.spec);
popup = await openPanel(window);
check("stricter: long top-level part: the switch is shown",
      popup?.state == "open" && toggleShown());
before = windowContext();
toggle()?.buttonEl.click();
check("stricter: long top-level part: on: the list holds the site",
      await until(() => userValue(SITES) == LONG_SITE), userValue(SITES));
check("stricter: long top-level part: on: the tab reloaded", await reloaded(before, LONG_URL));
check("stricter: long top-level part: on: Firefox gives the page every target",
      await until(everyTarget));
GlyphShield.setStricter(LONG_SITE, false);
check("stricter: long top-level part: off: both prefs cleared",
      userValue(SITES) === null && userValue(OVR) === null,
      `${userValue(SITES)} / ${userValue(OVR)}`);
await closePanel(window);

// An IP address has no base domain, so Firefox can match no entry.
check("back on the first page", await load(window));
popup = await openPanel(window);
check("stricter: hidden on an IP address", popup?.state == "open" && !toggleShown());
await closePanel(window);
check("stricter: IP address: the module refuses it and writes nothing",
      GlyphShield.setStricter("127.0.0.1", true) === false &&
        userValue(SITES) === null && userValue(OVR) === null,
      `${userValue(SITES)} / ${userValue(OVR)}`);
// Firefox 162 drops an entry whose domain its pattern rejects, such as one
// with an underscore (FingerprintingWebCompatService.sys.mjs:24-25, :209-215),
// so the module refuses such a site rather than write an entry that does
// nothing.
check("stricter: a domain Firefox's pattern rejects: the module refuses it",
      GlyphShield.isValidSite("glyph-stricter.example") &&
        !GlyphShield.isValidSite("glyph_stricter.example") &&
        GlyphShield.setStricter("glyph_stricter.example", true) === false &&
        userValue(SITES) === null && userValue(OVR) === null,
      `${userValue(SITES)} / ${userValue(OVR)}`);
return results;
"""

PRIVATE_CHECKS = HEAD + """
const glyphUserPrefs = () => Services.prefs.getChildList("glyph.")
  .filter(n => Services.prefs.prefHasUserValue(n)).sort().join(",");
const prefsBefore = glyphUserPrefs();
// Everything a shield switch could write: the judged prefs, and the test
// hosts' permissions.
const HOSTS = ["127.0.0.1", Services.io.newURI(arguments[2]).host];
const judgedBefore = judgedPrefs();
const permsBefore = sitePermissions(HOSTS);
// Resolves at the new window's browser-delayed-startup-finished
// (browser/modules/BrowserWindowTracker.sys.mjs, promiseOpenWindow). Each
// wait is bounded and recorded, so a stall names its step.
const { BrowserWindowTracker } = ChromeUtils.importESModule(
  "resource:///modules/BrowserWindowTracker.sys.mjs");
const win = await Promise.race([
  BrowserWindowTracker.promiseOpenWindow({ private: true }),
  new Promise(r => setTimeout(() => r(null), 60000)),
]);
check("private: the window opened and finished its startup", !!win);
if (!win) {
  return results;
}
check("a private window opened", PrivateBrowsingUtils.isWindowPrivate(win));
const pageLoaded = await load(win);
check("private: the page loaded", pageLoaded, win.gBrowser?.currentURI.spec);
if (!pageLoaded) {
  win.close();
  return results;
}
win.focus();
let popup = await openPanel(win);
check("private: the trust panel opened", popup?.state == "open", popup?.state);
const section = $(win, "glyph-shield-section");
const perSite = win.document.createXULElement("label");
perSite.className = "glyph-shield-per-site";
perSite.setAttribute("value", "per-site test element");
section?.appendChild(perSite);
await closePanel(win);
popup = await openPanel(win);
check("private: the section is shown", shown(section));
check("private: the note is shown", shown($(win, "glyph-shield-private-note")));
await until(() => $(win, "glyph-shield-private-note").textContent);
check("private: the note says settings are not saved",
      /not saved from private windows/.test($(win, "glyph-shield-private-note").textContent),
      $(win, "glyph-shield-private-note").textContent);
check("private: a per-site switch is hidden", !shown(perSite));
check("private: the uBlock Origin row is shown (allowed in private windows)",
      shown($(win, "glyph-shield-ublock")));
const note = await accessible($(win, "glyph-shield-private-note"));
check("private: the note's accessible name is its text",
      /not saved from private windows/.test(note.name || ""), note.name);
await closePanel(win);

// uBlock Origin running but not allowed in private windows: the row is
// hidden there (the privateBrowsingAllowed guard), the note still shows.
// The permission is the one ExtensionSettings' private_browsing grants
// (toolkit/components/extensions/Extension.sys.mjs:178, :4331-4382);
// removing it updates the policy at once (remove-permissions, :3562-3587).
const { ExtensionPermissions } = ChromeUtils.importESModule(
  "resource://gre/modules/ExtensionPermissions.sys.mjs");
const PB = { permissions: ["internal:privateBrowsingAllowed"], origins: [], data_collection: [] };
await ExtensionPermissions.remove(UBO_ID, PB, WebExtensionPolicy.getByID(UBO_ID).extension);
check("private permission removed: the policy says so",
      await until(() => !WebExtensionPolicy.getByID(UBO_ID).privateBrowsingAllowed));
popup = await openPanel(win);
check("private permission removed: the uBlock Origin row is hidden",
      !shown($(win, "glyph-shield-ublock")));
check("private permission removed: the section and the note still show",
      shown(section) && shown($(win, "glyph-shield-private-note")));
await closePanel(win);
await ExtensionPermissions.add(UBO_ID, PB, WebExtensionPolicy.getByID(UBO_ID).extension);
check("private permission restored",
      await until(() => WebExtensionPolicy.getByID(UBO_ID).privateBrowsingAllowed));

// No uBlock Origin at all: in a private window only the note shows.
const { AddonManager } = ChromeUtils.importESModule(
  "resource://gre/modules/AddonManager.sys.mjs");
const addon = await AddonManager.getAddonByID(UBO_ID);
await addon.disable();
check("private: uBlock Origin disabled", await until(() => !WebExtensionPolicy.getByID(UBO_ID)));
popup = await openPanel(win);
check("private, no uBlock Origin: the section shows with only the note",
      shown(section) && shown($(win, "glyph-shield-private-note")) &&
      !shown($(win, "glyph-shield-ublock")));
await closePanel(win);
await addon.enable();
check("private: uBlock Origin enabled again",
      await until(() => WebExtensionPolicy.getByID(UBO_ID), 30000));

// The Stricter switch on a site that would have it in a normal window.
const SITE_URL = arguments[2];
check("private: the Stricter site loaded", await load(win, SITE_URL), win.gBrowser?.currentURI.spec);
popup = await openPanel(win);
check("private: the Stricter switch is hidden",
      popup?.state == "open" && !shown($(win, "glyph-shield-stricter-box")));
const overridesBefore = userValue(OVR);
const stricterButton = $(win, "glyph-shield-stricter")?.buttonEl;
stricterButton?.click();
await new Promise(r => setTimeout(r, 1000));
check("private: a click on the Stricter switch writes neither pref",
      !!stricterButton && userValue(SITES) === null && userValue(OVR) === overridesBefore,
      `${userValue(SITES)} / ${userValue(OVR)}`);
await closePanel(win);

// Firefox's tracker switch, the one switch a private window offers: it
// writes a permission for the private principal only, for the session
// (ContentBlockingAllowList.sys.mjs:52-62; PermissionManager.cpp:2025-2033
// makes any private principal's permission a session one, and :2157-2161
// writes only lasting ones to disk).
const privatePrincipal = allowPrincipal(win);
const normalPrincipal = privatePrincipal ? Services.scriptSecurityManager
  .principalWithOA(privatePrincipal, { ...privatePrincipal.originAttributes, privateBrowsingId: 0 }) : null;
popup = await openPanel(win);
const etpButton = $(win, "trustpanel-toggle")?.buttonEl;
const host = $(win, "trustpanel-popup-host")?.getAttribute("value");
let etpAcc = {};
await until(async () => {
  etpAcc = etpButton ? await accessible(etpButton) : {};
  return host && (etpAcc.name || "").includes(host);
});
check("private: Firefox's tracker switch's accessible name includes the host",
      host && (etpAcc.name || "").includes(host), etpAcc.name);
const pbBefore = win.gBrowser.selectedBrowser.browsingContext.currentWindowContext;
etpButton?.click();
check("private: Firefox's switch writes a session permission for the private principal",
      await until(() => {
        const p = permissionOf(privatePrincipal, "trackingprotection-pb");
        return p?.capability == Services.perms.ALLOW_ACTION &&
          p?.expireType == Ci.nsIPermissionManager.EXPIRE_SESSION;
      }),
      JSON.stringify(permissionOf(privatePrincipal, "trackingprotection-pb")));
check("private: Firefox's switch writes nothing for the normal-window principal",
      !!normalPrincipal && permissionOf(normalPrincipal, "trackingprotection") === null &&
        permissionOf(normalPrincipal, "trackingprotection-pb") === null,
      JSON.stringify(permissionOf(normalPrincipal, "trackingprotection")));
await until(() => {
  const wc = win.gBrowser.selectedBrowser.browsingContext.currentWindowContext;
  return wc && wc != pbBefore;
}, 30000);
await closePanel(win);

check("private: no glyph.* pref was written",
      glyphUserPrefs() == prefsBefore, `before [${prefsBefore}], after [${glyphUserPrefs()}]`);
await BrowserTestUtils_close(win);
// The last private window gone, Firefox drops every private permission
// (PermissionManager.cpp:3213-3216; ContentBlockingAllowList.sys.mjs:21-38).
check("private: once the window is closed, no judged pref has changed",
      judgedPrefs() == judgedBefore, `before [${judgedBefore}], after [${judgedPrefs()}]`);
check("private: once the window is closed, the test hosts have no new permission",
      await until(() => sitePermissions(HOSTS) == permsBefore, 30000),
      `before [${permsBefore}], after [${sitePermissions(HOSTS)}]`);
check("private: once the window is closed, no site is on Firefox's tracker allow list",
      Services.perms.getAllByTypes(TRACKER_PERMISSIONS).length == 0,
      Services.perms.getAllByTypes(TRACKER_PERMISSIONS).map(p => p.principal.origin).join(","));
return results;

async function BrowserTestUtils_close(w) {
  const closed = new Promise(r => w.addEventListener("unload", r, { once: true }));
  w.close();
  await Promise.race([closed, new Promise(r => setTimeout(r, 5000))]);
}
"""

STRICT_CHECKS = HEAD + """
const [, , SITE_URL] = arguments;
const SITE = Services.io.newURI(SITE_URL).host;
const { GlyphStrict } = ChromeUtils.importESModule(
  "moz-src:///browser/components/protections/GlyphStrict.sys.mjs");
const GEX = "glyph.strict.exemptedDomains";
const EX = "privacy.resistFingerprinting.exemptedDomains";
const D = P.getDefaultBranch("");
const firefoxDefault = D.getStringPref(EX, "");
// An exception that was there before, as a user would have added it.
const OTHER = "other.test,*.other.test";
const PAIR = `${SITE},*.${SITE}`;
const strictBox = (w = window) => $(w, "glyph-shield-strict-box");
const strictShown = (w = window) => shown(strictBox(w)) && shown($(w, "glyph-shield-strict-on"));
const settingsButton = () => $(window, "glyph-shield-strict-settings");
const rfp = (w = window) => $(w, "glyph-shield-rfp");
const rfpShown = (w = window) => shown($(w, "glyph-shield-rfp-box")) && shown(rfp(w));
const etpLine = () => $(window, "trustpanel-etp-description");
const windowContext = () => gBrowser.selectedBrowser.browsingContext.currentWindowContext;
// Whether Firefox resists fingerprinting on the page: the document's own
// answer, sent to the parent with its window context
// (dom/ipc/WindowGlobalChild.cpp:451).
const resists = () => windowContext()?.shouldResistFingerprinting;
const reloaded = (before, url = SITE_URL) => until(() => {
  const wc = windowContext();
  return wc && wc != before && wc.documentURI?.spec == url;
}, 30000);
async function reloadTab() {
  const before = windowContext();
  gBrowser.reload();
  return reloaded(before);
}
const tip = Cc["@mozilla.org/text-input-processor;1"].createInstance(
  Ci.nsITextInputProcessor);
function press(key, code, keyCode) {
  const ev = new KeyboardEvent("", { key, code, keyCode });
  tip.keydown(ev);
  tip.keyup(ev);
}
async function tabTo(el) {
  window.focus();
  tip.beginInputTransactionForTests(window);
  let tabs = 0;
  while (el && document.activeElement != el && tabs < 30) {
    press("Tab", "Tab", KeyboardEvent.DOM_VK_TAB);
    tabs++;
    await tick();
  }
  return [!!el && document.activeElement == el, `${tabs} presses, on ${document.activeElement?.id}`];
}
// The Strict card's exception list in Settings (patches/ui/085), opened in a
// new tab: the sites its rows show, in order.
async function settingsSites() {
  const siteTab = gBrowser.selectedTab;
  const tab = gBrowser.addTrustedTab("about:preferences#privacy");
  gBrowser.selectedTab = tab;
  let doc = null;
  await until(() => {
    doc = gBrowser.selectedBrowser.contentDocument;
    return doc?.readyState == "complete" && doc.getElementById("glyphStrictExceptions");
  }, 30000);
  const rows = () => [...(doc?.getElementById("glyphStrictExceptions")
    ?.querySelectorAll("moz-box-item") ?? [])]
    .filter(i => i.getAttribute("slot") != "header" && i.id != "glyphStrictExceptionsNone")
    .map(i => i.label);
  await until(() => rows().length || doc?.getElementById("glyphStrictExceptionsNone"));
  const sites = rows().join(",");
  gBrowser.removeTab(tab);
  gBrowser.selectedTab = siteTab;
  return sites;
}
const glyphUserPrefs = () => Services.prefs.getChildList("glyph.")
  .filter(n => P.prefHasUserValue(n)).sort()
  .map(n => `${n}=${P.getPrefType(n) == P.PREF_STRING ? P.getStringPref(n) : "?"}`).join(";");

// Strict off: no Strict line, no switch, Firefox's own line under its switch.
check("strict: the page loaded", await load(window, SITE_URL), gBrowser.currentURI.spec);
let popup = await openPanel(window);
check("strict off: the trust panel opened", popup?.state == "open", popup?.state);
check("strict off: no Strict line", !strictShown());
check("strict off: the Resist fingerprinting switch is hidden", !rfpShown());
check("strict off: Firefox's switch keeps its own line",
      etpLine()?.getAttribute("data-l10n-id")?.startsWith("trustpanel-etp-description"),
      etpLine()?.getAttribute("data-l10n-id"));
await closePanel(window);

check("strict: GlyphStrict turned Strict on", GlyphStrict.enable() && GlyphStrict.enabled);
try {
  P.setStringPref(GEX, OTHER);
  check("strict on: the tab reloaded", await reloadTab());
  check("strict on: Firefox resists fingerprinting on the page", await until(() => resists() === true),
        resists());
  popup = await openPanel(window);
  check("strict on: the trust panel opened", popup?.state == "open", popup?.state);
  check("strict on: the Strict line is shown", strictShown());
  await until(() => $(window, "glyph-shield-strict-on")?.textContent);
  check("strict on: the line says Strict mode is on",
        /Strict mode is on/.test($(window, "glyph-shield-strict-on")?.textContent || ""),
        $(window, "glyph-shield-strict-on")?.textContent);
  check("strict on: the Settings button is shown", shown(settingsButton()));
  const sb = settingsButton() ? await accessible(settingsButton()) : {};
  check("strict on: the Settings button's accessible name says what it opens",
        sb.name == "Strict mode settings", sb.name);
  await until(() => etpLine()?.textContent.includes("resisting fingerprinting"));
  check("strict on: Firefox's switch has a line saying what it does under Strict",
        etpLine()?.getAttribute("data-l10n-id") == "glyph-shield-etp-strict-description" &&
          /Blocks trackers on this site/.test(etpLine()?.textContent || ""),
        etpLine()?.textContent);
  check("strict on: the Resist fingerprinting switch is shown", rfpShown());
  if (!rfp()) {
    await closePanel(window);
    return results;
  }
  check("strict on: the switch is on for a site without an exception", rfp().pressed === true);
  const host = $(window, "trustpanel-popup-host").getAttribute("value");
  let acc = {};
  await until(async () => {
    acc = await accessible(rfp().buttonEl);
    return host && (acc.name || "").includes(host);
  });
  check("strict on: the switch's accessible name includes the host",
        host && host.includes(SITE) && (acc.name || "").includes(host) &&
          /Resist fingerprinting/.test(acc.name || ""),
        `${acc.name} (host ${host})`);
  check("strict on: the switch's accessible description says off removes the protection",
        /no fingerprinting protection on this site/.test(acc.description || ""), acc.description);

  // Off, by the keyboard: Tab reaches the switch, Space turns it off.
  const [reached, how] = await tabTo(rfp());
  check("strict on: keyboard: Tab reaches the switch", reached, how);
  let before = windowContext();
  if (reached) {
    press(" ", "Space", KeyboardEvent.DOM_VK_SPACE);
  } else {
    rfp().buttonEl.click();
  }
  check("rfp off: the site is added to Glyph's exceptions after the others",
        await until(() => userValue(GEX) == `${OTHER},${PAIR}`), userValue(GEX));
  check("rfp off: Firefox's exempted domains hold them after its own entry",
        await until(() => userValue(EX) == `${firefoxDefault},${OTHER},${PAIR}`), userValue(EX));
  check("rfp off: the panel closed",
        await until(() => $(window, "trustpanel-popup").state == "closed"));
  check("rfp off: the tab reloaded", await reloaded(before));
  check("rfp off: Firefox no longer resists fingerprinting on the page",
        await until(() => resists() === false), resists());
  const listed = await settingsSites();
  check("rfp off: Settings lists the site with the other exception",
        listed == ["other.test", SITE].sort().join(","), listed);
  popup = await openPanel(window);
  check("rfp off: the switch shows off", rfpShown() && rfp().pressed === false);
  acc = await accessible(rfp().buttonEl);
  check("rfp off: the switch's accessible name still includes the host",
        host && (acc.name || "").includes(host), acc.name);
  check("rfp off: no permission is written for the site",
        sitePermissions([SITE]) == "", sitePermissions([SITE]));

  // On again, with the mouse.
  before = windowContext();
  rfp().buttonEl.click();
  check("rfp on: the site is removed from Glyph's exceptions, the other stays",
        await until(() => userValue(GEX) == OTHER), userValue(GEX));
  check("rfp on: Firefox's exempted domains lose the site",
        await until(() => userValue(EX) == `${firefoxDefault},${OTHER}`), userValue(EX));
  check("rfp on: the tab reloaded", await reloaded(before));
  check("rfp on: Firefox resists fingerprinting on the page again",
        await until(() => resists() === true), resists());
  const after = await settingsSites();
  check("rfp on: Settings no longer lists the site", after == "other.test", after);

  // Firefox's tracker switch turned off under Strict: its line says trackers
  // are not blocked, and the page still resists fingerprinting.
  const { ContentBlockingAllowList } = ChromeUtils.importESModule(
    "moz-src:///toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs");
  const etp = () => $(window, "trustpanel-toggle");
  async function etpName() {
    let a = {};
    await until(async () => {
      a = await accessible(etp().buttonEl);
      return host && (a.name || "").includes(host);
    });
    return a.name || "";
  }
  popup = await openPanel(window);
  let etpAcc = await etpName();
  check("etp under Strict: Firefox's switch's accessible name includes the host, on",
        host && etpAcc.includes(host) && /On for/.test(etpAcc), etpAcc);
  check("etp under Strict: no tracker permission for the site yet",
        permissionOf(allowPrincipal(), "trackingprotection") === null,
        JSON.stringify(permissionOf(allowPrincipal(), "trackingprotection")));
  const prefsBeforeEtp = judgedPrefs();
  before = windowContext();
  etp()?.buttonEl?.click();
  check("etp off under Strict: the site is on Firefox's allow list",
        await until(() => ContentBlockingAllowList.includes(gBrowser.selectedBrowser)));
  const written = permissionOf(allowPrincipal(), "trackingprotection");
  check("etp off under Strict: Firefox's switch writes the trackingprotection permission, kept",
        written?.capability == Services.perms.ALLOW_ACTION &&
          written?.expireType == Ci.nsIPermissionManager.EXPIRE_NEVER,
        JSON.stringify(written));
  check("etp off under Strict: the tab reloaded", await reloaded(before));
  check("etp off under Strict: Firefox's switch writes no judged pref",
        judgedPrefs() == prefsBeforeEtp, `before [${prefsBeforeEtp}], after [${judgedPrefs()}]`);
  check("etp off under Strict: Firefox still resists fingerprinting on the page",
        await until(() => resists() === true), resists());
  popup = await openPanel(window);
  await until(() => etpLine()?.textContent.includes("aren"));
  check("etp off under Strict: the line under Firefox's switch says trackers aren't blocked",
        etpLine()?.getAttribute("data-l10n-id") == "glyph-shield-etp-strict-description-off" &&
          /Trackers aren.t blocked on this site[.] Resisting fingerprinting stays on[.]/
            .test(etpLine()?.textContent || ""),
        etpLine()?.textContent);
  etpAcc = await etpName();
  check("etp off under Strict: Firefox's switch's accessible name includes the host, off",
        host && etpAcc.includes(host) && /Off for/.test(etpAcc), etpAcc);
  before = windowContext();
  etp()?.buttonEl?.click();
  check("etp on again: the site is off Firefox's allow list",
        await until(() => !ContentBlockingAllowList.includes(gBrowser.selectedBrowser)));
  check("etp on again: the trackingprotection permission is cleared",
        await until(() => Services.perms.getAllByTypes(TRACKER_PERMISSIONS).length == 0),
        Services.perms.getAllByTypes(TRACKER_PERMISSIONS).map(p => p.principal.origin).join(","));
  check("etp on again: the tab reloaded", await reloaded(before));
  check("etp on again: no judged pref changed",
        judgedPrefs() == prefsBeforeEtp, `before [${prefsBeforeEtp}], after [${judgedPrefs()}]`);
  popup = await openPanel(window);
  await until(() => etpLine()?.textContent.includes("Blocks trackers"));
  check("etp on again: the line says the switch blocks trackers",
        etpLine()?.getAttribute("data-l10n-id") == "glyph-shield-etp-strict-description",
        etpLine()?.getAttribute("data-l10n-id"));
  await closePanel(window);

  // The Settings button opens Strict mode's card, by the keyboard.
  popup = await openPanel(window);
  const tabsBefore = gBrowser.tabs.length;
  const [reachedSettings, howSettings] = await tabTo(settingsButton());
  check("settings link: keyboard: Tab reaches the Settings button", reachedSettings, howSettings);
  if (reachedSettings) {
    press("Enter", "Enter", KeyboardEvent.DOM_VK_RETURN);
  } else {
    settingsButton()?.doCommand();
  }
  check("settings link: the trust panel closed",
        await until(() => $(window, "trustpanel-popup").state == "closed"));
  // openPreferences loads #privacy-glyphStrict; gotoPref then replaces the
  // hash with the pane's own, #privacy (browser/components/preferences/
  // preferences.js:825-840), so either may be read here.
  check("settings link: Settings opened on the privacy pane in a new tab",
        await until(() => gBrowser.tabs.length == tabsBefore + 1 &&
          ["about:preferences#privacy-glyphStrict", "about:preferences#privacy"]
            .includes(gBrowser.selectedBrowser.currentURI.spec), 30000),
        gBrowser.selectedBrowser.currentURI.spec);
  const strictGroup = () => gBrowser.selectedBrowser.contentDocument
    ?.getElementById("glyphStrictEnabled")?.closest("setting-group");
  check("settings link: the card is the anchor's target",
        await until(() => strictGroup()?.getAttribute("data-subcategory") == "glyphStrict", 30000));
  // gotoPref's spotlight marks the element with that data-subcategory
  // (preferences.js:1028-1054): the link landed on Strict mode's card.
  check("settings link: Settings highlights Strict mode's card",
        await until(() => strictGroup()?.classList.contains("spotlight"), 30000),
        strictGroup()?.className);
  if (gBrowser.tabs.length == tabsBefore + 1) {
    gBrowser.removeTab(gBrowser.selectedTab);
  }
  check("back on the Strict test page", await load(window, SITE_URL));

  // Where the switch could not take effect, it is hidden.
  async function hiddenWhile(name, setup, undo) {
    try {
      setup();
    } catch (e) {
      check(`rfp: hidden ${name}: set up`, false, e);
      return;
    }
    try {
      const p = await openPanel(window);
      check(`rfp: hidden ${name}`, p?.state == "open" && strictShown() && !rfpShown());
      await closePanel(window);
    } finally {
      undo();
    }
  }
  // Libpref locks only a pref that exists (shield_check's Stricter checks);
  // glyph.strict.exemptedDomains has no default, so it gets one first. The
  // lock hides the user value OTHER behind the empty default.
  await hiddenWhile("while glyph.strict.exemptedDomains is locked",
    () => {
      D.setStringPref(GEX, "");
      P.lockPref(GEX);
    },
    () => P.unlockPref(GEX));
  // Firefox's pref has a default (modules/libpref/init/all.js:787).
  await hiddenWhile("while privacy.resistFingerprinting.exemptedDomains is locked",
    () => P.lockPref(EX), () => P.unlockPref(EX));
  popup = await openPanel(window);
  check("rfp: shown again once the locks are gone", rfpShown());
  await closePanel(window);
  // An IP address has no base domain.
  check("rfp: the IP address page loaded", await load(window));
  popup = await openPanel(window);
  check("rfp: hidden on an IP address", popup?.state == "open" && strictShown() && !rfpShown());
  await closePanel(window);
  check("rfp: GlyphStrict refuses an IP address and writes nothing",
        GlyphStrict.setExempted("127.0.0.1", true) === false && userValue(GEX) == OTHER,
        userValue(GEX));

  // Strict on, uBlock Origin disabled: the section still shows the Strict line.
  const { AddonManager } = ChromeUtils.importESModule(
    "resource://gre/modules/AddonManager.sys.mjs");
  const addon = await AddonManager.getAddonByID(UBO_ID);
  await addon.disable();
  check("strict on: uBlock Origin disabled", await until(() => !WebExtensionPolicy.getByID(UBO_ID)));
  check("strict on, no uBlock Origin: the Strict page loaded", await load(window, SITE_URL));
  popup = await openPanel(window);
  check("strict on, no uBlock Origin: the section shows the Strict line and the switch",
        shown($(window, "glyph-shield-section")) && strictShown() && rfpShown());
  await closePanel(window);
  await addon.enable();
  check("strict on: uBlock Origin enabled again",
        await until(() => WebExtensionPolicy.getByID(UBO_ID), 30000));

  // A private window: the Strict line shows, the switch is hidden, and a
  // click on it writes nothing.
  const prefsBefore = `${glyphUserPrefs()}|${userValue(EX)}`;
  const { BrowserWindowTracker } = ChromeUtils.importESModule(
    "resource:///modules/BrowserWindowTracker.sys.mjs");
  const win = await Promise.race([
    BrowserWindowTracker.promiseOpenWindow({ private: true }),
    new Promise(r => setTimeout(() => r(null), 60000)),
  ]);
  check("strict, private: the window opened", !!win && PrivateBrowsingUtils.isWindowPrivate(win));
  if (win) {
    check("strict, private: the page loaded", await load(win, SITE_URL), win.gBrowser?.currentURI.spec);
    win.focus();
    popup = await openPanel(win);
    check("strict, private: the Strict line is shown", popup?.state == "open" && strictShown(win));
    check("strict, private: the Resist fingerprinting switch is hidden", !rfpShown(win));
    const button = rfp(win)?.buttonEl;
    button?.click();
    await new Promise(r => setTimeout(r, 1000));
    const prefsAfter = `${glyphUserPrefs()}|${userValue(EX)}`;
    check("strict, private: a click on the switch writes no pref",
          !!button && prefsAfter == prefsBefore, `before [${prefsBefore}], after [${prefsAfter}]`);
    await closePanel(win);
    const closed = new Promise(r => win.addEventListener("unload", r, { once: true }));
    win.close();
    await Promise.race([closed, new Promise(r => setTimeout(r, 5000))]);
  }
} finally {
  GlyphStrict.disable();
  P.clearUserPref(GEX);
}
check("strict: turned off again", !GlyphStrict.enabled);
// disable() gives each pref Strict owns, Firefox's exempted domains among
// them, the value it had before (GlyphStrict._restore, saved.owned, in
// patches/ui/040-strict-mode-module.patch); with Glyph's list cleared too,
// no exception is left in either pref.
check("strict off again: no exception is left in Glyph's or Firefox's pref",
      await until(() => userValue(GEX) === null && userValue(EX) === null),
      `${userValue(GEX)} / ${userValue(EX)}`);
check("strict off again: the page loaded", await load(window, SITE_URL), gBrowser.currentURI.spec);
popup = await openPanel(window);
check("strict off again: the Strict line and the switch are hidden",
      popup?.state == "open" && !strictShown() && !rfpShown());
check("strict off again: Firefox's switch has its own line back",
      etpLine()?.getAttribute("data-l10n-id")?.startsWith("trustpanel-etp-description"),
      etpLine()?.getAttribute("data-l10n-id"));
await closePanel(window);
return results;
"""

SCREENSHOT_STATE = HEAD + """
const popup = await openPanel(window);
await new Promise(r => setTimeout(r, 500));
return popup?.state;
"""

SCREENSHOT_OFF = HEAD + """
await closePanel(window);
return true;
"""


def _async(body):
    # ExecuteScript waits for the promise an async body returns. The judged
    # prefs and the tracker permissions are filled in from this file's lists.
    body = body.replace("@@JUDGED@@", json.dumps(JUDGED_PREFIXES))
    body = body.replace("@@TRACKER@@", json.dumps(TRACKER_PERMISSIONS))
    return "return (async () => {" + body + "})();"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--out", help="directory for shield.png")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []
    with tempfile.TemporaryDirectory(prefix="glyph-shield-") as work:
        site = Path(work) / "site"
        site.mkdir()
        (site / "index.html").write_text("<!doctype html><title>shield</title><p>test</p>\n")
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Quiet, directory=str(site))
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/"
        site_url = f"http://{STRICTER_HOST}:{port}/stricter.html"
        long_url = f"http://{LONG_TLD_HOST}:{port}/"
        (site / "stricter.html").write_text(
            "<!doctype html><title>stricter</title><p>site</p>"
            f'<iframe src="http://{FRAME_HOST}:{port}/frame.html"></iframe>\n'
        )
        (site / "frame.html").write_text("<!doctype html><title>frame</title><p>frame</p>\n")

        browser = run.Browser(args.browser, Path(work) / "browser")
        try:
            # Only the prefs start_prefs lists, and why each cannot change
            # the answer.
            browser.start(prefs=start_prefs())
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            server.shutdown()
            return 2
        try:
            # Each check script waits for windows, pages and panels in bounded
            # steps of up to 30 seconds; Marionette's default script timeout
            # is 30 seconds in all.
            browser.send("WebDriver:SetTimeouts", {"script": 240000})
            script_args = [UBO_ID, url, site_url, long_url]
            results += browser.script("chrome", _async(HARNESS_CHECKS), script_args)
            deadline = time.time() + 120
            running = browser.script("chrome", UBO_RUNNING, [UBO_ID])
            while not running and time.time() < deadline:
                time.sleep(1)
                running = browser.script("chrome", UBO_RUNNING, [UBO_ID])
            results.append(["the bundled uBlock Origin is running", running, ""])
            normal = browser.script("chrome", _async(NORMAL_CHECKS), script_args)
            results += normal
            if all(ok for _, ok, _ in normal):
                if args.out:
                    out = Path(args.out)
                    out.mkdir(parents=True, exist_ok=True)
                    try:
                        state = browser.script("chrome", _async(SCREENSHOT_STATE), script_args)
                        print(f"Screenshot taken with the panel {state}.")
                        png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                        (out / "shield.png").write_bytes(base64.b64decode(png))
                        print(f"Screenshot: {out / 'shield.png'}")
                    except RuntimeError as e:
                        # Evidence only: the behaviour is checked above.
                        print(f"No screenshot: {e}")
                    browser.script("chrome", _async(SCREENSHOT_OFF), script_args)
            if any(name == "the trust panel has #glyph-shield-section" and ok for name, ok, _ in normal):
                for name, body in (("uBlock Origin disabled", DISABLED_CHECKS),
                                   ("Stricter switch", STRICTER_CHECKS),
                                   ("private window", PRIVATE_CHECKS),
                                   ("Strict mode", STRICT_CHECKS)):
                    try:
                        results += browser.script("chrome", _async(body), script_args)
                    except RuntimeError as e:
                        # Keep the results so far; name the script that broke.
                        results.append([f"{name}: the check script finished", False, str(e)])
        finally:
            browser.stop()
            server.shutdown()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
