#!/usr/bin/env python3
"""Check that a packaged Glyph build carries Glyph's branding, settings and patches, and that they work.

    scripts/check-package.py PACKAGE [--run] [--binary NAME]

PACKAGE is the archive `./mach package` makes on Linux (firefox-*.tar.xz) or an
unpacked installation directory.

This file is the core: the package reader, a minimal Marionette client (no
packages needed), the browser launch, the profile-location test and the
command line. The checks themselves live in scripts/checks/, one module per
feature, run in sorted order of their file names; each module's docstring
says what it checks. A new feature adds a module there; it does not edit this
file. A module may define:

  static_checks(pkg, core)    checks on the package's files, without running
                              it. pkg is a Package (pkg.read("rel/path")
                              returns bytes or None); core holds ok, fail,
                              read_omni, ROOT, CFG, POLICIES, EXTENSIONS and
                              LOCKPREF.
  READ_BACK                   the body of a JavaScript function, run in the
                              browser's chrome context with one argument,
                              args, and returning a JSON-able value. Every
                              module's READ_BACK runs in one script, right
                              after the browser starts.
  read_back_args(core)        the JSON-able value passed as args (default None).
  runtime_checks(got, client, core)
                              checks on the running browser (with --run). got
                              is what READ_BACK returned (None without one),
                              client the Marionette client, in chrome context.

Without --run, runs every module's static checks. With --run, also starts the
browser headless with a fresh profile, connects over Marionette and runs every
module's runtime checks, then, on Linux, starts it once more with an empty
home directory and no --profile, and checks it made its profile in
~/.config/glyph/glyph and nothing in Firefox's ~/.mozilla or ~/.config/mozilla.

The runtime check needs no network. A settings file missing from settings/ is
not checked. Exits 1 on any failure.
"""

import argparse
import importlib.util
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
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "settings" / "glyph.cfg"
POLICIES = ROOT / "settings" / "policies.json"
EXTENSIONS = ROOT / "extensions" / "extensions.json"
CHECKS = Path(__file__).resolve().parent / "checks"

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


# A lockPref("name", value); line of glyph.cfg. tests/compat/run.py uses it too.
LOCKPREF = re.compile(
    r'^\s*lockPref\(\s*"([^"]+)"\s*,\s*(true|false|-?\d+|"(?:[^"\\]|\\.)*")\s*\)\s*;',
    re.M,
)


# --- Check modules -----------------------------------------------------------


def load_checks():
    """The modules in scripts/checks/, in sorted order of their file names."""
    modules = []
    for path in sorted(CHECKS.glob("*.py")):
        if path.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"glyph_checks_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.check_name = path.stem
        modules.append(module)
    return modules


def core():
    """What a check module gets as its core argument."""
    return types.SimpleNamespace(
        ok=ok, fail=fail, read_omni=read_omni,
        ROOT=ROOT, CFG=CFG, POLICIES=POLICIES, EXTENSIONS=EXTENSIONS, LOCKPREF=LOCKPREF,
    )


def read_back_script(modules):
    """One script that runs every module's READ_BACK; returns their results by module name."""
    parts = ["const [allArgs] = arguments;", "const out = {};"]
    for m in modules:
        body = getattr(m, "READ_BACK", None)
        if body:
            key = json.dumps(m.check_name)
            parts.append(f"out[{key}] = (function (args) {{\n{body}\n}})(allArgs[{key}]);")
    parts.append("return out;")
    return "\n".join(parts)


def run_check(pkg_path, binary, modules):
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

        ctx = core()
        args = {}
        for m in modules:
            if hasattr(m, "READ_BACK") and hasattr(m, "read_back_args"):
                args[m.check_name] = m.read_back_args(ctx)
        got = client.send(
            "WebDriver:ExecuteScript",
            {"script": read_back_script(modules), "args": [args]},
        )["value"]
        for m in modules:
            if hasattr(m, "runtime_checks"):
                m.runtime_checks(got.get(m.check_name), client, ctx)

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


def check_profile_location(pkg_path, binary):
    """Linux: a first start with an empty home makes Glyph's profile, not Firefox's."""
    if not sys.platform.startswith("linux"):
        print("SKIP  profile location: checked on Linux only")
        return
    work = Path(tempfile.mkdtemp(prefix="glyph-home-"))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("package", help="firefox-*.tar.xz from ./mach package, or an installation directory")
    parser.add_argument("--run", action="store_true", help="also start the browser and read the settings back")
    parser.add_argument("--binary", default="firefox", help="executable name in the package (default: firefox)")
    args = parser.parse_args()

    modules = load_checks()
    pkg = Package(args.package)
    ctx = core()
    for m in modules:
        if hasattr(m, "static_checks"):
            m.static_checks(pkg, ctx)
    if args.run:
        run_check(args.package, args.binary, modules)
        check_profile_location(args.package, args.binary)

    if failures:
        print(f"check-package FAILED: {len(failures)} check(s) failed")
        return 1
    print("check-package passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
