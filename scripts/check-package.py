#!/usr/bin/env python3
"""Check that a packaged Glyph build carries Glyph's branding, settings and patches, and that they work.

    scripts/check-package.py PACKAGE [--run] [--binary NAME]

PACKAGE is the archive `./mach package` makes on Linux (glyph-*.tar.xz) or an
unpacked installation directory (the glyph/ folder of glyph-*.win64.zip, or an
installed copy), or on macOS the Glyph.app bundle, whose files are read from
Contents/Resources and whose executable is Contents/MacOS/NAME. NAME is the
executable, glyph by default (build/mozconfig, --with-app-name); on Windows
NAME.exe.

Without --run, checks that application.ini names the vendor Glyph and the
application Glyph (these decide the profile folder) with remoting name glyph,
that the executable is NAME (or NAME.exe) and no firefox or firefox.exe is
left, and that the files scripts/apply.sh installs are in the package where
Firefox reads them:

  glyph.cfg                          identical to settings/glyph.cfg
  defaults/pref/glyph-autoconfig.js  inside omni.ja (or loose), pointing
                                     general.config.filename at glyph.cfg
  distribution/policies.json         identical to settings/policies.json
  distribution/extensions/<id>.xpi   for each extension pinned in
                                     extensions/extensions.json, with the
                                     pinned size and SHA-256
  no pingsender                      patches/privacy/telemetry-remove-pingsender.patch
                                     took it out (stock Firefox ships it)

With --run, also starts the browser headless with a fresh profile, connects
over Marionette (a minimal client is built in, no packages needed) and reads
back, in the browser's own chrome context:

  - every lockPref("name", value) line of glyph.cfg: the pref is locked and
    has that value;
  - the enterprise policy engine is active and every top-level policy in
    policies.json was accepted, and if DisableFirefoxStudies is set, studies
    (the "Shield" feature) are disallowed; if DisableSystemAddonUpdate is
    set, system add-on updates ("SysAddonUpdate") are disallowed;
  - telemetry is compiled out: Services.telemetry.canRecordBase and
    canRecordExtended are false and stay false when set to true (stock
    Firefox turns canRecordBase on at startup and lets chrome code set both;
    patches/privacy/telemetry-recording-off.patch), AppConstants.MOZ_NORMANDY
    is false (patches/privacy/telemetry-no-healthreport-normandy.patch), and
    AppConstants.MOZ_TELEMETRY_REPORTING is false (build/mozconfig);
  - the browser calls itself Glyph by Glyph (Services.appinfo), while its
    user agent says Firefox and not Glyph;
  - each pinned extension is installed in the new profile from the package's
    distribution/ directory, at the pinned version, signed and enabled; its
    ExtensionSettings entry (uninstall, disable, private windows) is in effect;
    the browser serves its "3rdparty" policy as the extension's managed
    storage; and the extension has started and saved its filter-list
    selection, which includes every list the policy turns on.

and, before that, starts it once with no --profile and checks where it made
its profile:

  - Linux: with an empty home directory, in ~/.config/glyph/glyph and
    nothing in Firefox's ~/.mozilla or ~/.config/mozilla;
  - Windows: in %APPDATA%\\Glyph\\Glyph (the vendor and name from
    application.ini, toolkit/xre/nsXREDirProvider.cpp AppendProfilePath),
    and no file added or changed in Firefox's %APPDATA%\\Mozilla\\Firefox or
    %LOCALAPPDATA%\\Mozilla\\Firefox. Windows takes these folders from the
    user's account, not the environment, so the check uses the real ones:
    it is skipped if Glyph already has a profile there (run it on an account
    where Glyph has never started, such as a fresh CI runner).

The runtime check needs no network: the extension comes from the package and
uBlock Origin's first-run list selection uses the catalogue inside its XPI.

A settings file missing from settings/ is not checked. Exits 1 on any failure.
"""

import argparse
import configparser
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "settings" / "glyph.cfg"
POLICIES = ROOT / "settings" / "policies.json"
EXTENSIONS = ROOT / "extensions" / "extensions.json"
AUTOCONFIG = "defaults/pref/glyph-autoconfig.js"

# application.ini [App] values set by build/mozconfig and patches/branding/.
# Vendor and Name make the profile folder; a Profile= line would override them.
APP_INI = {"Vendor": "Glyph", "Name": "Glyph", "RemotingName": "glyph"}

failures = []


def ok(msg):
    print(f"PASS  {msg}")


def fail(msg):
    print(f"FAIL  {msg}")
    failures.append(msg)


def bundle_dirs(path):
    """Where an installation keeps its files: a macOS .app splits them between
    Contents/Resources (glyph.cfg, distribution/, omni.ja) and Contents/MacOS
    (the executables); elsewhere they share one folder."""
    path = Path(path)
    if path.suffix == ".app":
        return [path / "Contents" / "Resources", path / "Contents" / "MacOS"]
    return [path]


class Package:
    """Read files from a tarball or an installation directory by relative path."""

    def __init__(self, path):
        self.path = Path(path)
        self.tar = None
        if self.path.is_dir():
            self.top = ""
        else:
            self.tar = tarfile.open(self.path)
            names = self.tar.getnames()
            self.top = names[0].split("/")[0] + "/"
            self.names = set(names)

    def read(self, rel):
        if self.tar is None:
            for d in bundle_dirs(self.path):
                f = d / rel
                if f.is_file():
                    return f.read_bytes()
            return None
        name = self.top + rel
        if name not in self.names:
            return None
        return self.tar.extractfile(name).read()


def read_omni(pkg, rel):
    data = pkg.read("omni.ja")
    if data is None:
        return None
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        try:
            return z.read(rel)
        except KeyError:
            return None


def pinned_extensions():
    if not EXTENSIONS.is_file():
        return []
    return json.loads(EXTENSIONS.read_text(encoding="utf-8"))["extensions"]


def check_branding(pkg):
    data = pkg.read("application.ini")
    if data is None:
        fail("application.ini is not in the package root")
        return
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    ini.read_string(data.decode())
    app = ini["App"] if ini.has_section("App") else {}
    bad = [f"{k}={app.get(k)!r}, want {v!r}" for k, v in APP_INI.items() if app.get(k) != v]
    if "Profile" in app:
        bad.append(f"Profile={app['Profile']!r} is set; it would override Vendor and Name")
    if bad:
        fail("application.ini: " + "; ".join(bad))
    else:
        ok("application.ini names vendor Glyph, application Glyph, remoting name glyph")


def check_executable(pkg, binary):
    # Package.read returns None for a missing file; a directory is not a file.
    found = [n for n in (binary, binary + ".exe") if pkg.read(n) is not None]
    stale = [n for n in ("firefox", "firefox.exe") if n not in (binary, binary + ".exe")
             and pkg.read(n) is not None]
    if not found:
        fail(f"no executable {binary} or {binary}.exe in the package root "
             "(build/mozconfig sets it with --with-app-name)")
    elif stale:
        fail(f"{stale[0]} is in the package next to {found[0]}: the executable was not renamed")
    else:
        ok(f"the executable is {found[0]}, with no firefox or firefox.exe")


def check_files(pkg):
    if CFG.is_file():
        got = pkg.read("glyph.cfg")
        if got is None:
            fail("glyph.cfg is not in the package root (next to the executable)")
        elif got != CFG.read_bytes():
            fail("glyph.cfg in the package differs from settings/glyph.cfg")
        else:
            ok("glyph.cfg is next to the executable and matches settings/glyph.cfg")

        where, text = "omni.ja!/" + AUTOCONFIG, read_omni(pkg, AUTOCONFIG)
        if text is None:
            where, text = AUTOCONFIG, pkg.read(AUTOCONFIG)
        if text is None:
            fail(f"{AUTOCONFIG} is neither inside omni.ja nor in the package")
        else:
            text = text.decode()
            want = [
                'pref("general.config.filename", "glyph.cfg");',
                'pref("general.config.obscure_value", 0);',
            ]
            missing = [w for w in want if w not in text]
            if missing:
                fail(f"{where} lacks: {' '.join(missing)}")
            else:
                ok(f"{where} points autoconfig at glyph.cfg")
    else:
        print("SKIP  settings/glyph.cfg does not exist")

    if POLICIES.is_file():
        got = pkg.read("distribution/policies.json")
        if got is None:
            fail("distribution/policies.json is not in the package")
        elif got != POLICIES.read_bytes():
            fail("distribution/policies.json differs from settings/policies.json")
        else:
            ok("distribution/policies.json matches settings/policies.json")
    else:
        print("SKIP  settings/policies.json does not exist")

    for ext in pinned_extensions():
        rel = f"distribution/extensions/{ext['id']}.xpi"
        got = pkg.read(rel)
        if got is None:
            fail(f"{rel} is not in the package")
        elif hashlib.sha256(got).hexdigest() != ext["sha256"] or len(got) != ext["size"]:
            fail(f"{rel} is not the pinned {ext['name']} {ext['version']} "
                 f"(sha256 {hashlib.sha256(got).hexdigest()}, {len(got)} bytes)")
        else:
            ok(f"{rel} is the pinned {ext['name']} {ext['version']} (sha256 {ext['sha256'][:16]}...)")


def check_telemetry_files(pkg):
    names = ("pingsender", "pingsender.exe")
    found = [n for n in names if pkg.read(n) is not None]
    if found:
        fail(f"{found[0]} is in the package: patches/privacy/telemetry-remove-pingsender.patch did not take effect")
    else:
        ok("pingsender is not in the package")


# --- Runtime check over Marionette ---------------------------------------------


class Marionette:
    """Just enough of the Marionette protocol: length-prefixed JSON over TCP."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=120)
        self.buf = b""
        self.msg_id = 0
        self._recv()  # the server's hello

    def _recv(self):
        while b":" not in self.buf:
            self._fill()
        length, self.buf = self.buf.split(b":", 1)
        length = int(length)
        while len(self.buf) < length:
            self._fill()
        body, self.buf = self.buf[:length], self.buf[length:]
        return json.loads(body)

    def _fill(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("Marionette closed the connection")
        self.buf += chunk

    def send(self, command, params=None):
        self.msg_id += 1
        body = json.dumps([0, self.msg_id, command, params or {}]).encode()
        self.sock.sendall(str(len(body)).encode() + b":" + body)
        while True:
            kind, msg_id, error, result = self._recv()
            if kind == 1 and msg_id == self.msg_id:
                break
        if error:
            raise RuntimeError(f"{command}: {error.get('error')}: {error.get('message')}")
        return result


READ_BACK = """
const [names] = arguments;
const P = Services.prefs;
function read(n) {
  switch (P.getPrefType(n)) {
    case P.PREF_BOOL: return P.getBoolPref(n);
    case P.PREF_INT: return P.getIntPref(n);
    case P.PREF_STRING: return P.getStringPref(n);
    default: return null;
  }
}
return {
  prefs: names.map(n => [n, P.prefIsLocked(n), read(n)]),
  policyStatus: Services.policies.status,
  policyActive: Services.policies.ACTIVE,
  policies: Object.keys(Services.policies.getActivePolicies() || {}),
  shieldAllowed: Services.policies.isAllowed("Shield"),
  sysAddonUpdateAllowed: Services.policies.isAllowed("SysAddonUpdate"),
  appName: Services.appinfo.name,
  appVendor: Services.appinfo.vendor,
  userAgent: Cc["@mozilla.org/network/protocol;1?name=http"]
    .getService(Ci.nsIHttpProtocolHandler).userAgent,
  telemetry: (() => {
    const t = Services.telemetry;
    const before = [t.canRecordBase, t.canRecordExtended];
    let setError = null;
    try {
      t.canRecordBase = true;
      t.canRecordExtended = true;
    } catch (e) {
      setError = String(e);
    }
    return { before, after: [t.canRecordBase, t.canRecordExtended], setError };
  })(),
  appConstants: (() => {
    const { AppConstants } = ChromeUtils.importESModule(
      "resource://gre/modules/AppConstants.sys.mjs"
    );
    return {
      MOZ_NORMANDY: AppConstants.MOZ_NORMANDY,
      MOZ_TELEMETRY_REPORTING: AppConstants.MOZ_TELEMETRY_REPORTING,
    };
  })(),
};
"""

# Reads one bundled extension's state. Returns a promise, which Marionette
# awaits. Firefox serves the "3rdparty" policy to the extension as
# storage.managed through Services.policies.getExtensionPolicy
# (toolkit/components/extensions/parent/ext-storage.js:83-86).
READ_EXTENSION = """
const [id, storageKey] = arguments;
return (async () => {
  const { AddonManager } = ChromeUtils.importESModule(
    "resource://gre/modules/AddonManager.sys.mjs");
  const addon = await AddonManager.getAddonByID(id);
  const out = {
    installed: !!addon,
    version: addon ? addon.version : null,
    isActive: addon ? addon.isActive : false,
    userDisabled: addon ? addon.userDisabled : null,
    appDisabled: addon ? addon.appDisabled : null,
    signedState: addon ? addon.signedState : null,
    signedMissing: AddonManager.SIGNEDSTATE_MISSING,
    installSource: addon && addon.installTelemetryInfo
      ? addon.installTelemetryInfo.source : null,
    uninstallAllowed: Services.policies.isAllowed("uninstall-extension:" + id),
    disableAllowed: Services.policies.isAllowed("disable-extension:" + id),
    managed: JSON.stringify(Services.policies.getExtensionPolicy(id)),
    running: false,
    privateAllowed: null,
    stored: null,
  };
  const policy = WebExtensionPolicy.getByID(id);
  if (!policy) {
    return out;
  }
  out.running = true;
  out.privateAllowed = policy.privateBrowsingAllowed;
  if (storageKey) {
    const { ExtensionParent } = ChromeUtils.importESModule(
      "resource://gre/modules/ExtensionParent.sys.mjs");
    const { ExtensionStorageIDB } = ChromeUtils.importESModule(
      "resource://gre/modules/ExtensionStorageIDB.sys.mjs");
    const extension = ExtensionParent.GlobalManager.getExtension(id);
    let bin = null;
    if (extension && ExtensionStorageIDB.isMigratedExtension(extension)) {
      const db = await ExtensionStorageIDB.open(
        ExtensionStorageIDB.getStoragePrincipal(extension));
      bin = await db.get([storageKey]);
    } else if (extension) {
      const { ExtensionStorage } = ChromeUtils.importESModule(
        "resource://gre/modules/ExtensionStorage.sys.mjs");
      bin = await ExtensionStorage.get(id, [storageKey]);
    }
    if (bin && bin[storageKey] !== undefined) {
      out.stored = JSON.stringify(bin[storageKey]);
    }
  }
  return out;
})();
"""

# uBlock Origin keeps its list selection under this storage.local key
# (js/storage.js loadSelectedFilterLists in the XPI).
UBO_ID = "uBlock0@raymondhill.net"
UBO_LISTS_KEY = "selectedFilterLists"


def check_extensions(client):
    exts = pinned_extensions()
    if not exts:
        return
    policies = json.loads(POLICIES.read_text())["policies"] if POLICIES.is_file() else {}
    settings = policies.get("ExtensionSettings", {})
    third_party = policies.get("3rdparty", {}).get("Extensions", {})

    for ext in exts:
        ext_id, name = ext["id"], ext["name"]
        key = UBO_LISTS_KEY if ext_id == UBO_ID else None
        managed = third_party.get(ext_id)
        want_lists = []
        if ext_id == UBO_ID and isinstance(managed, dict):
            want_lists = managed.get("toOverwrite", {}).get("filterLists", [])

        # The add-on manager installs distribution add-ons at startup, and the
        # extension then starts and writes its first-run state: poll for it.
        deadline = time.time() + 120
        got = stored = None
        while True:
            try:
                got = client.send(
                    "WebDriver:ExecuteScript", {"script": READ_EXTENSION, "args": [ext_id, key]}
                )["value"]
            except RuntimeError as e:
                # A script error (the add-on manager or the extension's storage
                # not ready yet): try again until the deadline.
                if time.time() > deadline:
                    fail(f"{name}: could not read its state: {e}")
                    break
                time.sleep(2)
                continue
            stored = json.loads(got["stored"]) if got["stored"] else None
            settled = got["isActive"] and (
                key is None
                or (isinstance(stored, list) and stored and set(want_lists) <= set(stored))
            )
            if settled or time.time() > deadline:
                break
            time.sleep(2)

        if got is None:
            continue
        if not got["installed"]:
            fail(f"{name} ({ext_id}) is not installed in a new profile")
            continue
        problems = []
        if got["version"] != ext["version"]:
            problems.append(f"version {got['version']}, want {ext['version']}")
        if not got["isActive"]:
            problems.append(f"not active (userDisabled={got['userDisabled']}, "
                            f"appDisabled={got['appDisabled']})")
        if got["signedState"] is None or got["signedState"] <= got["signedMissing"]:
            problems.append(f"not signed (signedState {got['signedState']})")
        if got["installSource"] != "distribution":
            problems.append(f"installed from {got['installSource']!r}, not the package's distribution/")
        if problems:
            fail(f"{name}: " + "; ".join(problems))
        else:
            ok(f"{name} {got['version']} is installed from distribution/, signed and enabled")

        entry = settings.get(ext_id)
        if isinstance(entry, dict):
            mode = entry.get("installation_mode")
            want_uninstall = mode not in ("normal_installed", "force_installed")
            want_disable = mode != "force_installed"
            bad = []
            if got["uninstallAllowed"] != want_uninstall:
                bad.append(f"uninstall allowed={got['uninstallAllowed']}, want {want_uninstall}")
            if got["disableAllowed"] != want_disable:
                bad.append(f"disable allowed={got['disableAllowed']}, want {want_disable}")
            if "private_browsing" in entry and got["privateAllowed"] != entry["private_browsing"]:
                bad.append(f"private windows={got['privateAllowed']}, want {entry['private_browsing']}")
            if bad:
                fail(f"{name}: ExtensionSettings not in effect: " + "; ".join(bad))
            else:
                ok(f"{name}: ExtensionSettings {mode} in effect (uninstall allowed={want_uninstall}, "
                   f"disable allowed={want_disable}, private windows={got['privateAllowed']})")

        if managed is not None:
            served = json.loads(got["managed"]) if got["managed"] else None
            if served != managed:
                fail(f"{name}: the browser serves managed storage {served!r}, "
                     f"not the 3rdparty policy from policies.json")
            else:
                ok(f"{name}: the 3rdparty policy is served as its managed storage")

        if key:
            if not isinstance(stored, list) or not stored:
                fail(f"{name} did not save a filter-list selection within 120 seconds "
                     f"(running={got['running']}, {key}={stored!r})")
            else:
                missing = [t for t in want_lists if t not in stored]
                if missing:
                    fail(f"{name}: lists from the 3rdparty policy not selected: {', '.join(missing)} "
                         f"(selected: {', '.join(stored)})")
                else:
                    ok(f"{name} started and selected {len(stored)} filter lists: {', '.join(stored)}")


LOCKPREF = re.compile(
    r'^\s*lockPref\(\s*"([^"]+)"\s*,\s*(true|false|-?\d+|"(?:[^"\\]|\\.)*")\s*\)\s*;',
    re.M,
)


def run_check(pkg_path, binary):
    work = Path(tempfile.mkdtemp(prefix="glyph-check-"))
    proc = None
    try:
        if Path(pkg_path).is_dir():
            install = Path(pkg_path)
        else:
            with tarfile.open(pkg_path) as t:
                if hasattr(tarfile, "data_filter"):
                    t.extractall(work / "pkg", filter="data")
                else:
                    t.extractall(work / "pkg")
            (install,) = [p for p in (work / "pkg").iterdir() if p.is_dir()]
        # macOS: start Contents/MacOS/NAME by its plain path. Firefox finds
        # libxul from CFBundleGetMainBundle (xpcom/build/BinaryPath.h:97-130);
        # started as Contents/Resources/../MacOS/firefox it printed "Couldn't
        # load XPCOM" and exited (runs 47552448997 and 47579532707).
        exe = bundle_dirs(install)[-1] / binary
        if not exe.is_file() and (install / (binary + ".exe")).is_file():
            exe = install / (binary + ".exe")
        profile = work / "profile"
        profile.mkdir()
        # Port 0: Marionette picks a free port and writes it to the profile.
        (profile / "user.js").write_text(
            'user_pref("marionette.port", 0);\n'
            # Belt and braces: Marionette's recommended preferences turn off
            # distribution add-ons (remote/shared/RecommendedPreferences.sys.mjs:300),
            # though they apply after the add-on manager's first-run install,
            # so this keeps the test profile like a user's either way.
            'user_pref("extensions.installDistroAddons", true);\n'
        )
        env = dict(os.environ)
        env["MOZ_HEADLESS"] = "1"
        # Lets Marionette run scripts in the chrome (privileged) context
        # (remote/components/RemoteAgent.sys.mjs, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS).
        env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
        log = open(work / "browser.log", "wb")
        cmd = [str(exe), "--headless", "--marionette", "--no-remote", "--profile", str(profile)]
        if sys.platform == "win32":
            # Windows starts the browser through a launcher process that exits
            # at once unless told to wait.
            cmd.append("--wait-for-browser")
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        port_file = profile / "MarionetteActivePort"
        deadline = time.time() + 120
        while not (port_file.exists() and port_file.read_text().strip()):
            if proc.poll() is not None or time.time() > deadline:
                log.close()
                sys.stdout.write((work / "browser.log").read_text(errors="replace")[-4000:])
                fail("the browser did not start Marionette within 120 seconds")
                return
            time.sleep(0.5)
        client = Marionette(int(port_file.read_text().strip()))
        client.send("WebDriver:NewSession", {"capabilities": {}})
        client.send("Marionette:SetContext", {"value": "chrome"})

        locks = []
        if CFG.is_file():
            locks = [(m[1], json.loads(m[2])) for m in LOCKPREF.finditer(CFG.read_text())]
            if not locks:
                fail("found no lockPref(\"name\", value); lines in settings/glyph.cfg to check")
        got = client.send(
            "WebDriver:ExecuteScript",
            {"script": READ_BACK, "args": [[name for name, _ in locks]]},
        )["value"]

        bad = [
            f"{name}: locked={locked}, value={value!r}, want locked {want!r}"
            for (name, want), (_, locked, value) in zip(locks, got["prefs"])
            # type() too: in Python True == 1, so a bool pref would match lockPref(..., 1).
            if not locked or type(value) is not type(want) or value != want
        ]
        if bad:
            fail("lockPref values from glyph.cfg not in effect:\n      " + "\n      ".join(bad))
        elif locks:
            first = locks[0]
            ok(f"all {len(locks)} lockPref values from glyph.cfg are locked and set "
               f"(e.g. {first[0]} = {json.dumps(first[1])})")

        if POLICIES.is_file():
            wanted = json.loads(POLICIES.read_text())["policies"]
            if got["policyStatus"] != got["policyActive"]:
                fail(f"the enterprise policy engine is not active (status {got['policyStatus']})")
            else:
                missing = sorted(set(wanted) - set(got["policies"]))
                if missing:
                    fail(f"policies in policies.json the browser did not accept: {', '.join(missing)}")
                else:
                    ok(f"policy engine active with all {len(wanted)} policies from policies.json")
            if wanted.get("DisableFirefoxStudies"):
                if got["shieldAllowed"]:
                    fail("DisableFirefoxStudies is set but studies (Shield) are still allowed")
                else:
                    ok("DisableFirefoxStudies took effect: studies (Shield) are disallowed")
            if wanted.get("DisableSystemAddonUpdate"):
                if got["sysAddonUpdateAllowed"]:
                    fail("DisableSystemAddonUpdate is set but system add-on updates are still allowed")
                else:
                    ok("DisableSystemAddonUpdate took effect: system add-on updates are disallowed")

        if (got["appName"], got["appVendor"]) != ("Glyph", "Glyph"):
            fail(f"Services.appinfo says name {got['appName']!r}, vendor {got['appVendor']!r}; "
                 "want Glyph, Glyph")
        else:
            ok("Services.appinfo: name Glyph, vendor Glyph")
        ua = got["userAgent"]
        if " Firefox/" not in ua or "Glyph" in ua:
            fail(f"the user agent should say Firefox and not Glyph: {ua}")
        else:
            ok(f"the user agent says Firefox: {ua}")
        tel = got["telemetry"]
        if tel["before"] != [False, False] or tel["after"] != [False, False]:
            fail("Telemetry can record: canRecordBase/canRecordExtended were "
                 f"{tel['before']} at startup and {tel['after']} after setting them to true"
                 + (f" (setting threw {tel['setError']})" if tel["setError"] else ""))
        else:
            ok("Telemetry recording is compiled out: canRecordBase and canRecordExtended "
               "are false and stay false when set to true")
        for name, value in sorted(got["appConstants"].items()):
            if value is False:
                ok(f"AppConstants.{name} is false")
            else:
                fail(f"AppConstants.{name} is {value!r}, want false")
        check_extensions(client)

        try:
            client.send("Marionette:Quit", {"flags": ["eForceQuit"]})
        except (ConnectionError, OSError, RuntimeError):
            pass
        proc.wait(timeout=60)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        shutil.rmtree(work, ignore_errors=True)


def unpacked(pkg_path, work):
    """The installation directory: PACKAGE itself, or the top folder of the tarball unpacked into work."""
    if Path(pkg_path).is_dir():
        return Path(pkg_path)
    with tarfile.open(pkg_path) as t:
        if hasattr(tarfile, "data_filter"):
            t.extractall(work / "pkg", filter="data")
        else:
            t.extractall(work / "pkg")
    (install,) = [p for p in (work / "pkg").iterdir() if p.is_dir()]
    return install


def check_profile_location(pkg_path, binary):
    """A first start with no --profile makes Glyph's profile, not Firefox's."""
    if sys.platform.startswith("linux"):
        profile_location_linux(pkg_path, binary)
    elif sys.platform == "win32":
        profile_location_windows(pkg_path, binary)
    else:
        print("SKIP  profile location: checked on Linux and Windows only")


def profile_location_linux(pkg_path, binary):
    work = Path(tempfile.mkdtemp(prefix="glyph-home-"))
    try:
        install = unpacked(pkg_path, work)
        home = work / "home"
        home.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        env.update(HOME=str(home), MOZ_HEADLESS="1")
        env.pop("MOZ_LEGACY_HOME", None)
        shot = work / "shot.png"
        cmd = [str(install / binary), "--headless", "--screenshot", str(shot), "about:blank"]
        try:
            result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=120)
        except subprocess.TimeoutExpired:
            fail("profile location: the headless first start did not finish within 120 seconds")
            return
        made = sorted(p.relative_to(home).as_posix() for p in home.rglob("profiles.ini"))
        foreign = [p for p in made if p.startswith((".mozilla/", ".config/mozilla/"))]
        if foreign:
            fail(f"a first start wrote a profile in Firefox's folder: {', '.join(foreign)}")
        elif made != [".config/glyph/glyph/profiles.ini"]:
            fail(f"want exactly ~/.config/glyph/glyph/profiles.ini after a first start, found "
                 f"{made or 'none'} (exit {result.returncode}):\n"
                 + result.stdout.decode(errors="replace")[-2000:])
        else:
            ok("a first start made its profile in ~/.config/glyph/glyph, nothing in "
               "~/.mozilla or ~/.config/mozilla")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def file_states(roots):
    """(path, size, mtime) of every file under each existing root."""
    states = set()
    for root in roots:
        if root.is_dir():
            for f in root.rglob("*"):
                try:
                    if f.is_file():
                        st = f.stat()
                        states.add((str(f), st.st_size, st.st_mtime_ns))
                except OSError:
                    pass
    return states


def profile_location_windows(pkg_path, binary):
    # Firefox asks Windows for the Roaming and Local AppData folders
    # (SHGetKnownFolderPath, toolkit/xre/nsXREDirProvider.cpp GetUserDataDirectoryHome)
    # and appends <Vendor>\<Name> (AppendProfilePath). %APPDATA% and
    # %LOCALAPPDATA% name the same folders, but setting them does not move
    # Firefox, so this checks the account's real folders.
    appdata = Path(os.environ["APPDATA"])
    local = Path(os.environ["LOCALAPPDATA"])
    ours = appdata / "Glyph" / "Glyph"
    theirs = [appdata / "Mozilla" / "Firefox", local / "Mozilla" / "Firefox"]
    shown = {appdata: "%APPDATA%", local: "%LOCALAPPDATA%"}

    def show(p):
        for base, name in shown.items():
            try:
                return name + "\\" + str(p.relative_to(base))
            except ValueError:
                pass
        return str(p)

    if (ours / "profiles.ini").exists():
        print(f"SKIP  profile location: {show(ours)}\\profiles.ini already exists, so a start "
              "would reuse that profile; run on a Windows account where Glyph has never started")
        return
    before = file_states(theirs)
    work = Path(tempfile.mkdtemp(prefix="glyph-first-start-"))
    try:
        install = unpacked(pkg_path, work)
        exe = install / (binary + ".exe")
        env = dict(os.environ, MOZ_HEADLESS="1")
        shot = work / "shot.png"
        # --wait-for-browser: the launcher process would otherwise exit at once
        # (browser/app/winlauncher/LauncherProcessWin.cpp).
        cmd = [str(exe), "--headless", "--screenshot", str(shot), "--wait-for-browser", "about:blank"]
        try:
            result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=120)
        except subprocess.TimeoutExpired:
            fail("profile location: the headless first start did not finish within 120 seconds")
            return
        output = result.stdout.decode(errors="replace")[-2000:]

        changed = sorted({path for path, _, _ in file_states(theirs) - before})
        if changed:
            fail("a first start added or changed files in Firefox's folders: "
                 + ", ".join(show(Path(p)) for p in changed[:10]))
        ini_path = ours / "profiles.ini"
        if not ini_path.is_file():
            fail(f"no {show(ini_path)} after a first start (exit {result.returncode}):\n{output}")
            return
        ini = configparser.ConfigParser(interpolation=None)
        ini.optionxform = str
        ini.read(ini_path, encoding="utf-8")
        dirs = []
        for section in ini.sections():
            if section.startswith("Profile") and "Path" in ini[section]:
                rel = ini[section].get("IsRelative", "1") == "1"
                path = ini[section]["Path"]
                dirs.append(ours / path if rel else Path(path))
        inside = [d for d in dirs if d.is_dir() and ours.resolve() in d.resolve().parents]
        if not inside:
            fail(f"{show(ini_path)} names no profile folder inside {show(ours)}: "
                 f"{[str(d) for d in dirs] or 'none'}")
        elif not changed:
            ok(f"a first start made its profile in {show(inside[0])}, nothing in "
               "%APPDATA%\\Mozilla\\Firefox or %LOCALAPPDATA%\\Mozilla\\Firefox")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("package", help="glyph-*.tar.xz from ./mach package, or an installation directory")
    parser.add_argument("--run", action="store_true", help="also start the browser and read the settings back")
    parser.add_argument("--binary", default="glyph",
                        help="executable name in the package, without .exe (default: glyph)")
    args = parser.parse_args()

    pkg = Package(args.package)
    check_branding(pkg)
    check_executable(pkg, args.binary)
    check_files(pkg)
    check_telemetry_files(pkg)
    if args.run:
        # The first start goes first: on Windows it needs an account where
        # Glyph has never run (see profile_location_windows).
        check_profile_location(args.package, args.binary)
        run_check(args.package, args.binary)

    if failures:
        print(f"check-package FAILED: {len(failures)} check(s) failed")
        return 1
    print("check-package passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
