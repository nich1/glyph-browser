#!/usr/bin/env python3
"""Check that a packaged Glyph build carries Glyph's settings and patches, and that they work.

    scripts/check-package.py PACKAGE [--run] [--binary NAME]

PACKAGE is the archive `./mach package` makes on Linux (firefox-*.tar.xz) or an
unpacked installation directory.

Without --run, checks that the files scripts/apply.sh installs are in the
package where Firefox reads them:

  glyph.cfg                          identical to settings/glyph.cfg
  defaults/pref/glyph-autoconfig.js  inside omni.ja (or loose), pointing
                                     general.config.filename at glyph.cfg
  distribution/policies.json         identical to settings/policies.json
  no pingsender                      patches/privacy/telemetry-remove-pingsender.patch
                                     took it out (stock Firefox ships it)

With --run, also starts the browser headless with a fresh profile, connects
over Marionette (a minimal client is built in, no packages needed) and reads
back, in the browser's own chrome context:

  - every lockPref("name", value) line of glyph.cfg: the pref is locked and
    has that value;
  - the enterprise policy engine is active and every top-level policy in
    policies.json was accepted, and if DisableFirefoxStudies is set, studies
    (the "Shield" feature) are disallowed;
  - telemetry is compiled out: Services.telemetry.canRecordBase and
    canRecordExtended are false and stay false when set to true (stock
    Firefox turns canRecordBase on at startup and lets chrome code set both;
    patches/privacy/telemetry-recording-off.patch), AppConstants.MOZ_NORMANDY
    is false (patches/privacy/telemetry-no-healthreport-normandy.patch), and
    AppConstants.MOZ_TELEMETRY_REPORTING is false (build/mozconfig).

A settings file missing from settings/ is not checked. Exits 1 on any failure.
"""

import argparse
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
AUTOCONFIG = "defaults/pref/glyph-autoconfig.js"

failures = []


def ok(msg):
    print(f"PASS  {msg}")


def fail(msg):
    print(f"FAIL  {msg}")
    failures.append(msg)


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
            f = self.path / rel
            return f.read_bytes() if f.is_file() else None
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
        exe = install / binary
        if not exe.exists() and (install / (binary + ".exe")).exists():
            exe = install / (binary + ".exe")
        profile = work / "profile"
        profile.mkdir()
        # Port 0: Marionette picks a free port and writes it to the profile.
        (profile / "user.js").write_text('user_pref("marionette.port", 0);\n')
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


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("package", help="firefox-*.tar.xz from ./mach package, or an installation directory")
    parser.add_argument("--run", action="store_true", help="also start the browser and read the settings back")
    parser.add_argument("--binary", default="firefox", help="executable name in the package (default: firefox)")
    args = parser.parse_args()

    pkg = Package(args.package)
    check_files(pkg)
    check_telemetry_files(pkg)
    if args.run:
        run_check(args.package, args.binary)

    if failures:
        print(f"check-package FAILED: {len(failures)} check(s) failed")
        return 1
    print("check-package passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
