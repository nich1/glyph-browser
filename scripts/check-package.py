#!/usr/bin/env python3
"""Check that a packaged Glyph build carries Glyph's branding, settings and patches, and that they work.

    scripts/check-package.py PACKAGE [--run] [--binary NAME]
    scripts/check-package.py selftest

PACKAGE is the archive `./mach package` makes on Linux (glyph-*.tar.xz) or an
unpacked installation directory (the glyph/ folder of glyph-*.win64.zip, or an
installed copy), or on macOS the Glyph.app bundle, whose files are read from
Contents/Resources and whose executable is Contents/MacOS/NAME. NAME is the
executable, glyph by default (build/mozconfig, --with-app-name); on Windows
NAME.exe.

This file is the core: it reads the package, starts the browser and talks to
it, and checks what it needs to do that. The checks for each feature are in
scripts/checks/, one module per feature, run in byte-wise order of file name;
each module's docstring lists its checks. A new feature adds a module; it
does not edit this file. The run fails if a module in REQUIRED_CHECKS is
missing (`selftest` proves it).

Without --run, checks that application.ini names the vendor Glyph and the
application Glyph (these decide the profile folder) with remoting name glyph,
and that the executable is NAME (or NAME.exe) and no firefox or firefox.exe
is left; then each module's static checks, such as that the files
scripts/apply.sh installs are in the package where Firefox reads them.

With --run, also starts the browser once with no --profile and checks where
it made its profile:

  - Linux: with an empty home directory, in ~/.config/glyph/glyph and
    nothing in Firefox's ~/.mozilla or ~/.config/mozilla;
  - Windows: in %APPDATA%\\Glyph\\Glyph (the vendor and name from
    application.ini, toolkit/xre/nsXREDirProvider.cpp AppendProfilePath),
    and no file added or changed in Firefox's %APPDATA%\\Mozilla\\Firefox or
    %LOCALAPPDATA%\\Mozilla\\Firefox. Windows takes these folders from the
    user's account, not the environment, so the check uses the real ones:
    it is skipped if Glyph already has a profile there (run it on an account
    where Glyph has never started, such as a fresh CI runner);
  - macOS: in ~/Library/Application Support/Glyph (the name from
    application.ini; macOS leaves the vendor out), and no file added or
    changed in Firefox's ~/Library/Application Support/Firefox,
    ~/Library/Caches/Firefox or ~/Library/Application Support/Mozilla. The
    folders are the account's, as on Windows, and the check is skipped the
    same way.

and then starts it headless with a fresh profile, connects over Marionette (a
minimal client is built in, no packages needed) and runs the modules' runtime
checks in the browser's own chrome context. The runtime check needs no
network.

A module (scripts/checks/NN-feature.py) may define:

  static_checks(pkg, core)    checks on the package's files
  READ_BACK                   JavaScript run in the browser: it sets fields on
                              `out` and reads its own `args`. Every module's
                              READ_BACK runs in one script, in module order
  read_back_args(core)        the value its READ_BACK gets as `args`
  check_read_back(got, core)  checks on `out`, as got back from the browser
  check_live(client, core)    runtime checks that talk to the browser
                              themselves (client is the Marionette client);
                              they run after every check_read_back

`core` is this module: core.ok(msg), core.fail(msg), core.read_omni(pkg, rel),
core.LOCKPREF. Exits 1 on any failure.
"""

import argparse
import configparser
import contextlib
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = ROOT / "scripts" / "checks"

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
    # A build with profile-guided optimisation packages omni.ja in the
    # optimized layout, which zipfile cannot read: scripts/ci/omnija.py
    # reads both. Imported here, so that a copy of this file with no
    # omni.ja to read (selftest) needs nothing else.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))
    import omnija

    return omnija.read(data, rel)


# The modules every run needs. Without them a package with none of Glyph's
# settings, and with pingsender, would pass: a copy of this file run on its
# own, or a checkout missing a module, must fail instead (#86). A new module
# is loaded without being listed here; list it to make it required.
REQUIRED_CHECKS = ("10-settings", "20-branding", "30-extensions", "40-telemetry")


class ChecksMissing(Exception):
    pass


def load_checks(checks_dir=None):
    """(name, module) for each scripts/checks/*.py, in byte-wise order of file name.

    Raises ChecksMissing if the folder is missing or lacks a required module."""
    checks_dir = Path(checks_dir or CHECKS)
    if not checks_dir.is_dir():
        raise ChecksMissing(f"{checks_dir} is not a folder: check-package.py runs the checks in "
                            "scripts/checks/, so run it from a Glyph checkout")
    paths = sorted(checks_dir.glob("*.py"), key=lambda p: p.name.encode())
    missing = [n for n in REQUIRED_CHECKS if n not in {p.stem for p in paths}]
    if missing:
        raise ChecksMissing(f"{checks_dir} lacks the check module(s) "
                            + ", ".join(f"{n}.py" for n in missing))
    checks = []
    for path in paths:
        name = path.stem
        spec = importlib.util.spec_from_file_location(
            "glyph_check_" + re.sub(r"\W", "_", name), path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        checks.append((name, module))
    return checks


def read_back_script(checks):
    """The one script that runs every module's READ_BACK, in module order.

    Each READ_BACK runs in its own block, with `args` its read_back_args value
    and `out` the object the script returns."""
    parts = ["const [all] = arguments;", "const out = {};"]
    for name, m in checks:
        if hasattr(m, "READ_BACK"):
            parts.append(f"{{\n// scripts/checks/{name}.py\nconst args = all[{json.dumps(name)}];{m.READ_BACK}}}")
    parts.append("return out;")
    return "\n".join(parts) + "\n"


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




LOCKPREF = re.compile(
    r'^\s*lockPref\(\s*"([^"]+)"\s*,\s*(true|false|-?\d+|"(?:[^"\\]|\\.)*")\s*\)\s*;',
    re.M,
)


def run_check(pkg_path, binary, checks):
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

        # One script reads back what every module asks for, in module order;
        # then each module checks its part, and then talks to the browser
        # itself if it needs to.
        core = sys.modules[__name__]
        args = {name: m.read_back_args(core) for name, m in checks if hasattr(m, "read_back_args")}
        got = client.send(
            "WebDriver:ExecuteScript",
            {"script": read_back_script(checks), "args": [args]},
        )["value"]
        for _, m in checks:
            if hasattr(m, "check_read_back"):
                m.check_read_back(got, core)
        for _, m in checks:
            if hasattr(m, "check_live"):
                m.check_live(client, core)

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
    elif sys.platform == "darwin":
        profile_location_macos(pkg_path, binary)
    else:
        print(f"SKIP  profile location: not checked on {sys.platform}")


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
    shown = {appdata: "%APPDATA%\\", local: "%LOCALAPPDATA%\\"}
    work = Path(tempfile.mkdtemp(prefix="glyph-first-start-"))
    try:
        install = unpacked(pkg_path, work)
        exe = install / (binary + ".exe")
        # --wait-for-browser: the launcher process would otherwise exit at once
        # (browser/app/winlauncher/LauncherProcessWin.cpp).
        cmd = [str(exe), "--headless", "--screenshot", str(work / "shot.png"), "--wait-for-browser", "about:blank"]
        first_start(cmd, appdata / "Glyph" / "Glyph",
                    [appdata / "Mozilla" / "Firefox", local / "Mozilla" / "Firefox"],
                    shown, "Windows account")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def profile_location_macos(pkg_path, binary, home=None, launcher=()):
    # Firefox asks macOS for the user's Application Support folder
    # (FSFindFolder kApplicationSupportFolderType, and kCachedDataFolderType
    # for the local folder, toolkit/xre/nsXREDirProvider.cpp:1137-1153 in
    # Firefox 162.0.1) and appends the application's Name alone: macOS ignores
    # the vendor (AppendProfilePath, :1601-1610). FSFindFolder takes the
    # folder from the user's account, so this checks the account's real
    # folders. home and launcher are for the selftest only.
    home = Path(home) if home else Path.home()
    support = home / "Library" / "Application Support"
    caches = home / "Library" / "Caches"
    shown = {support: "~/Library/Application Support/", caches: "~/Library/Caches/"}
    install = Path(pkg_path)
    shot = Path(tempfile.mkdtemp(prefix="glyph-first-start-")) / "shot.png"
    try:
        exe = bundle_dirs(install)[-1] / binary
        cmd = [*launcher, str(exe), "--headless", "--screenshot", str(shot), "about:blank"]
        first_start(cmd, support / "Glyph",
                    [support / "Firefox", caches / "Firefox", support / "Mozilla"],
                    shown, "Mac account")
    finally:
        shutil.rmtree(shot.parent, ignore_errors=True)


def first_start(cmd, ours, theirs, shown, account):
    """Starts the browser once with cmd, no --profile, and checks that it made
    its profile under ours and added or changed no file under theirs. shown
    maps a base folder to how messages write it."""

    def show(p):
        for base, name in shown.items():
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            return name + (rel.as_posix() if name.endswith("/") else str(rel))
        return str(p)

    if (ours / "profiles.ini").exists():
        print(f"SKIP  profile location: {show(ours / 'profiles.ini')} already exists, so a start "
              f"would reuse that profile; run on a {account} where Glyph has never started")
        return
    before = file_states(theirs)
    env = dict(os.environ, MOZ_HEADLESS="1")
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
           + " or ".join(show(t) for t in theirs))


def selftest():
    """Every way the check modules can go missing fails a run, which would
    otherwise pass a package with pingsender and none of Glyph's settings; the
    full set runs them. Each case copies this file into a scratch checkout."""
    problems = []
    cases = 0
    tmp = Path(tempfile.mkdtemp(prefix="glyph-check-package-selftest-"))
    try:
        pkg = tmp / "pkg"
        pkg.mkdir()
        (pkg / "application.ini").write_text("[App]\nVendor=Glyph\nName=Glyph\nRemotingName=glyph\n")
        (pkg / "glyph").write_bytes(b"")
        (pkg / "pingsender").write_bytes(b"")

        def case(label, modules, want):
            nonlocal cases
            cases += 1
            repo = tmp / f"case{cases}"
            (repo / "scripts").mkdir(parents=True)
            shutil.copy(Path(__file__), repo / "scripts" / "check-package.py")
            if modules is not None:
                (repo / "scripts" / "checks").mkdir()
                for name in modules:
                    shutil.copy(CHECKS / f"{name}.py", repo / "scripts" / "checks")
            r = subprocess.run([sys.executable, "-I", str(repo / "scripts" / "check-package.py"), str(pkg)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if r.returncode != 1 or want not in r.stdout:
                problems.append(f"selftest: {label}: want exit 1 and '{want}', got exit {r.returncode}:\n"
                                + r.stdout[-1500:])

        case("no scripts/checks/", None, "is not a folder")
        case("empty scripts/checks/", [], "lacks the check module(s) "
             + ", ".join(f"{n}.py" for n in REQUIRED_CHECKS))
        for gone in REQUIRED_CHECKS:
            case(f"no {gone}.py", [n for n in REQUIRED_CHECKS if n != gone], f"lacks the check module(s) {gone}.py")
        case("every module", list(REQUIRED_CHECKS), "FAIL  pingsender is in the package")

        # The macOS profile-location check, with a stand-in browser that
        # writes into a scratch home what a first start would.
        fake = tmp / "fake-browser.py"
        fake.write_text(FAKE_FIRST_START, encoding="utf-8")
        for label, mode, want in MACOS_PROFILE_CASES:
            cases += 1
            home = tmp / f"home{cases}"
            (home / "Library").mkdir(parents=True)
            if mode == "untouched":
                old = home / "Library" / "Application Support" / "Firefox"
                old.mkdir(parents=True)
                (old / "profiles.ini").write_text("[General]\n", encoding="utf-8")
            if mode == "existing":
                ours = home / "Library" / "Application Support" / "Glyph"
                ours.mkdir(parents=True)
                (ours / "profiles.ini").write_text("[General]\n", encoding="utf-8")
            out = io.StringIO()
            saved = failures[:]
            try:
                with contextlib.redirect_stdout(out):
                    os.environ["GLYPH_FAKE_FIRST_START"] = mode
                    os.environ["GLYPH_FAKE_HOME"] = str(home)
                    profile_location_macos(tmp / "Glyph.app", "glyph", home=home,
                                           launcher=(sys.executable, "-I", str(fake)))
            finally:
                os.environ.pop("GLYPH_FAKE_FIRST_START", None)
                os.environ.pop("GLYPH_FAKE_HOME", None)
                failures[:] = saved
            if want not in out.getvalue():
                problems.append(f"selftest: macOS profile location, {label}: want '{want}', got:\n"
                                + out.getvalue()[-1500:])

        # check_profile_location picks each platform's check by sys.platform.
        saved_platform = sys.platform
        g = globals()
        names = ("profile_location_linux", "profile_location_windows", "profile_location_macos")
        saved_funcs = {n: g[n] for n in names}
        try:
            for platform, want in (("linux", "profile_location_linux"), ("win32", "profile_location_windows"),
                                   ("darwin", "profile_location_macos"), ("freebsd14", "SKIP")):
                cases += 1
                called = []
                for n in names:
                    g[n] = lambda *a, n=n, **k: called.append(n)
                sys.platform = platform
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    check_profile_location(tmp / "pkg", "glyph")
                got = called or (["SKIP"] if out.getvalue().startswith("SKIP  profile location") else [])
                if got != [want]:
                    problems.append(f"selftest: profile location on {platform}: want {want}, got {got or 'nothing'}")
        finally:
            sys.platform = saved_platform
            g.update(saved_funcs)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return cases, problems


# A stand-in for the browser's first start on macOS: writes under
# $GLYPH_FAKE_HOME what $GLYPH_FAKE_FIRST_START names.
FAKE_FIRST_START = r"""
import os, sys
from pathlib import Path
mode, home = os.environ["GLYPH_FAKE_FIRST_START"], Path(os.environ["GLYPH_FAKE_HOME"])
support, caches = home / "Library" / "Application Support", home / "Library" / "Caches"
def profile(base, path="Profiles/abcd1234.default-release", relative=True):
    base.mkdir(parents=True, exist_ok=True)
    (base / "profiles.ini").write_text(
        f"[Profile0]\nName=default-release\nIsRelative={int(relative)}\nPath={path}\n")
    if relative:
        (base / path).mkdir(parents=True, exist_ok=True)
if mode in ("good", "untouched", "firefox", "firefox-caches", "mozilla"):
    profile(support / "Glyph")
if mode == "firefox":
    profile(support / "Firefox")
if mode == "firefox-caches":
    (caches / "Firefox" / "Profiles").mkdir(parents=True)
    (caches / "Firefox" / "Profiles" / "x").write_text("x")
if mode == "mozilla":
    (support / "Mozilla").mkdir(parents=True)
    (support / "Mozilla" / "x").write_text("x")
if mode == "vendor":
    profile(support / "Glyph" / "Glyph")
if mode == "outside":
    elsewhere = home / "elsewhere"
    elsewhere.mkdir()
    profile(support / "Glyph", path=str(elsewhere), relative=False)
if mode == "no-folder":
    (support / "Glyph").mkdir(parents=True)
    (support / "Glyph" / "profiles.ini").write_text("[Profile0]\nIsRelative=1\nPath=Profiles/gone\n")
"""

# (label, what the stand-in writes, what the check must print)
MACOS_PROFILE_CASES = [
    ("profile in Application Support/Glyph", "good",
     "PASS  a first start made its profile in ~/Library/Application Support/Glyph/Profiles/abcd1234.default-release"),
    ("Firefox's folder there before, untouched", "untouched",
     "PASS  a first start made its profile in ~/Library/Application Support/Glyph/Profiles/abcd1234.default-release"),
    ("a profile in Firefox's folder too", "firefox",
     "FAIL  a first start added or changed files in Firefox's folders: ~/Library/Application Support/Firefox/"),
    ("a file in Firefox's cache folder", "firefox-caches",
     "FAIL  a first start added or changed files in Firefox's folders: ~/Library/Caches/Firefox/"),
    ("a file in Application Support/Mozilla", "mozilla",
     "FAIL  a first start added or changed files in Firefox's folders: ~/Library/Application Support/Mozilla/"),
    ("no profile made", "nothing", "FAIL  no ~/Library/Application Support/Glyph/profiles.ini after a first start"),
    ("vendor/name layout, as on Windows", "vendor",
     "FAIL  no ~/Library/Application Support/Glyph/profiles.ini after a first start"),
    ("profile outside the folder", "outside",
     "FAIL  ~/Library/Application Support/Glyph/profiles.ini names no profile folder inside"),
    ("profiles.ini names a missing folder", "no-folder",
     "FAIL  ~/Library/Application Support/Glyph/profiles.ini names no profile folder inside"),
    ("Glyph started before on this account", "existing",
     "SKIP  profile location: ~/Library/Application Support/Glyph/profiles.ini already exists"),
]


def main():
    if sys.argv[1:] == ["selftest"]:
        cases, problems = selftest()
        for p in problems:
            print(p)
        if not problems:
            print(f"selftest: all {cases} cases behave")
        return 1 if problems else 0

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("package", help="glyph-*.tar.xz from ./mach package, or an installation directory")
    parser.add_argument("--run", action="store_true", help="also start the browser and read the settings back")
    parser.add_argument("--binary", default="glyph",
                        help="executable name in the package, without .exe (default: glyph)")
    args = parser.parse_args()

    try:
        checks = load_checks()
    except ChecksMissing as e:
        print(f"check-package FAILED: {e}")
        return 1
    pkg = Package(args.package)
    check_branding(pkg)
    check_executable(pkg, args.binary)
    core = sys.modules[__name__]
    for _, m in checks:
        if hasattr(m, "static_checks"):
            m.static_checks(pkg, core)
    if args.run:
        # The first start goes first: on Windows it needs an account where
        # Glyph has never run (see profile_location_windows).
        check_profile_location(args.package, args.binary)
        run_check(args.package, args.binary, checks)

    if failures:
        print(f"check-package FAILED: {len(failures)} check(s) failed")
        return 1
    print("check-package passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
