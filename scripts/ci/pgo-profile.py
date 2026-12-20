#!/usr/bin/env python3
"""The training run of a profile-guided (PGO) build, on local pages only.

    scripts/ci/pgo-profile.py paths SRC
        prints the Firefox source paths the run reads, one per line, for a
        tarball the Windows profile job unpacks (build-windows.yml)
    scripts/ci/pgo-profile.py run --src SRC --binary BROWSER --out DIR
        [--llvm-profdata PATH]
        runs Firefox's own training run, build/pgo/profileserver.py, with
        the instrumented BROWSER; DIR receives the profile and the jar log
    scripts/ci/pgo-profile.py selftest

`run` is what `./mach build` does between its two builds when the mozconfig
has MOZ_PGO=1 (python/mozbuild/mozbuild/build_commands.py:309-371 at 162.0.1),
without mach: Firefox's Windows profile job needs MozillaBuild for mach, and
Glyph's Windows build is cross-compiled, so its training run happens on a
Windows runner that has only Python and this tarball. It:

- puts Firefox's own Python packages on the path (testing/mozbase/*,
  third_party/python/*, python/* and build/pgo), after the
  interpreter's, and stands in for mozbuild.base, the one module
  profileserver.py needs from a configured tree: it reads only
  MozbuildObject.from_environment().topsrcdir, and get_binary_path() when no
  --binary is given (build/pgo/profileserver.py, `__main__`);
- adds proxy prefs to the profile profileserver.py makes, so every request
  the browser makes to anything but this machine goes to
  tests/runtime/newtab_network_check.py's RefusingProxy, which records it
  and answers 403. The training pages are on localhost:8888 and :8000,
  which never go through a proxy while network.proxy.allow_hijacking_localhost
  is false, its default (netwerk/base/nsProtocolProxyService.cpp:1178-1188,
  modules/libpref/init/StaticPrefList.yaml:15636-15638). The proxy is a
  setting, not a guard: the workflow also runs this under
  scripts/ci/net_guard.py on Linux and behind a firewall rule on Windows;
- sets JARLOG_FILE to DIR/en-US.log and, with --llvm-profdata, LLVM_PROFDATA,
  as build_commands.py:355-360 does, and runs from DIR: profileserver.py
  writes each process's .profraw file to its working directory and, given
  LLVM_PROFDATA, merges them into merged.profdata there;
- fails unless DIR then holds a non-empty jar log and, with
  --llvm-profdata, a non-empty merged.profdata, or without it at least one
  non-empty .profraw file. It lists the requests the proxy refused.

profileserver.py serves its pages itself, from build/pgo, testing/talos/talos
and third_party/webkit/PerformanceTests in SRC, on 127.0.0.1 (MozHttpd).
"""

import argparse
import glob
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# Firefox's list of the source paths its profile job checks out
# (build/sparse-profiles/profile-generate), and the packages profileserver.py
# imports, which that list takes from build/sparse-profiles/mach.
SPARSE = "build/sparse-profiles/profile-generate"
PACKAGES = ["testing/mozbase", "third_party/python", "python"]


def sparse_paths(text):
    """The `path:` entries of a sparse profile's [include] section, without
    the %include lines (mach's own list, which PACKAGES replaces) and
    without taskcluster/, Mozilla's CI scripts."""
    out, section = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("%"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section != "include":
            continue
        if not line.startswith("path:"):
            raise ValueError(f"unexpected line in {SPARSE}: {raw!r}")
        path = line[len("path:"):].strip().rstrip("/")
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"unexpected path in {SPARSE}: {raw!r}")
        if path.split("/")[0] != "taskcluster":
            out.append(path)
    if not out:
        raise ValueError(f"{SPARSE} has no [include] paths")
    return out


def paths(src):
    with open(os.path.join(src, SPARSE), encoding="utf-8") as f:
        want = sparse_paths(f.read()) + PACKAGES
    missing = [p for p in want if not os.path.exists(os.path.join(src, p))]
    if missing:
        raise SystemExit("pgo-profile.py: not in the source: " + ", ".join(missing))
    return want


def package_dirs(src):
    """Directories to append to sys.path: every package folder of
    testing/mozbase, third_party/python and python (mozlog needs
    python/mozterm), and build/pgo."""
    dirs = []
    for parent in ("testing/mozbase", "third_party/python", "python"):
        base = os.path.join(src, parent)
        dirs += sorted(os.path.join(base, d) for d in os.listdir(base)
                       if os.path.isdir(os.path.join(base, d)))
    return dirs + [os.path.join(src, "build", "pgo")]


class BinaryNotFoundException(Exception):
    def help(self):
        return "pgo-profile.py always passes --binary."


def stand_in_mozbuild_base(src):
    """A mozbuild.base with what profileserver.py uses of it."""
    class MozbuildObject:
        def __init__(self):
            self.topsrcdir = src

        @classmethod
        def from_environment(cls, *args, **kwargs):
            return cls()

        def get_binary_path(self, *args, **kwargs):
            raise BinaryNotFoundException("no --binary")

    mod = types.ModuleType("mozbuild.base")
    mod.MozbuildObject = MozbuildObject
    mod.BinaryNotFoundException = BinaryNotFoundException
    return mod


def check_outputs(out, merged):
    """Problems with what the run left in out, as a list of strings."""
    bad = []
    jarlog = os.path.join(out, "en-US.log")
    if not os.path.isfile(jarlog) or os.path.getsize(jarlog) == 0:
        bad.append("no jar log, or an empty one: en-US.log")
    if merged:
        prof = os.path.join(out, "merged.profdata")
        if not os.path.isfile(prof) or os.path.getsize(prof) == 0:
            bad.append("no merged.profdata, or an empty one")
    else:
        raws = [p for p in glob.glob(os.path.join(out, "*.profraw")) if os.path.getsize(p) > 0]
        if not raws:
            bad.append("no non-empty .profraw file")
    return bad


def run(args):
    # Lines in the order they happen, with profileserver.py's and the
    # browser's in the same log.
    sys.stdout.reconfigure(line_buffering=True)
    src = os.path.abspath(args.src)
    out = os.path.abspath(args.out)
    binary = os.path.abspath(args.binary)
    script = os.path.join(src, "build", "pgo", "profileserver.py")
    for p in (script, binary):
        if not os.path.isfile(p):
            print(f"pgo-profile.py: not found: {p}", file=sys.stderr)
            return 2
    os.makedirs(out, exist_ok=True)
    if os.listdir(out):
        print(f"pgo-profile.py: {out} is not empty", file=sys.stderr)
        return 2

    sys.path.extend(package_dirs(src))
    sys.path.insert(0, os.path.join(ROOT, "tests", "runtime"))
    try:
        import mozbuild  # noqa: F401  python/mozbuild/mozbuild/__init__.py
    except ImportError:
        pkg = types.ModuleType("mozbuild")
        pkg.__path__ = []
        sys.modules["mozbuild"] = pkg
    sys.modules["mozbuild.base"] = stand_in_mozbuild_base(src)

    import threading

    import mozprofile
    from newtab_network_check import RefusingProxy, proxy_prefs

    proxy = RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    extra = proxy_prefs(proxy.server_address[1])

    class GuardedProfile(mozprofile.FirefoxProfile):
        def __init__(self, *a, preferences=None, **kw):
            prefs = dict(preferences or {})
            prefs.update(extra)
            print(f"pgo-profile.py: {len(prefs)} prefs in the training profile, with "
                  f"{', '.join(f'{k}={v!r}' for k, v in extra.items())}", flush=True)
            super().__init__(*a, preferences=prefs, **kw)

    # profileserver.py does `from mozprofile import FirefoxProfile`.
    mozprofile.FirefoxProfile = GuardedProfile

    os.environ["JARLOG_FILE"] = os.path.join(out, "en-US.log")
    if args.llvm_profdata:
        os.environ["LLVM_PROFDATA"] = os.path.abspath(args.llvm_profdata)
    else:
        os.environ.pop("LLVM_PROFDATA", None)
    os.chdir(out)
    sys.argv = [script, "--binary", binary]
    print(f"pgo-profile.py: {script} --binary {binary}, in {out}", flush=True)
    code = 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        proxy.shutdown()

    with proxy.lock:
        seen = list(proxy.seen)
    print(f"pgo-profile.py: the refusing proxy turned away {len(seen)} request(s)")
    for t, method, host, target in seen:
        print(f"pgo-profile.py:   {t:7.1f}s {method} {host} {target[:120]}")
    for name in sorted(os.listdir(out)):
        print(f"pgo-profile.py:   {name} {os.path.getsize(os.path.join(out, name))} bytes")
    if code:
        print(f"pgo-profile.py: profileserver.py exited {code}", file=sys.stderr)
        return 1
    bad = check_outputs(out, bool(args.llvm_profdata))
    for b in bad:
        print(f"pgo-profile.py: {b}", file=sys.stderr)
    return 1 if bad else 0


def mozconfig_options(env):
    """(exit code, ac_add_options lines, stderr) of build/mozconfig sourced
    in bash with env, and ac_add_options printing its arguments."""
    script = (
        'ac_add_options() { printf "%s\\n" "$*"; }\n'
        'mk_add_options() { :; }\n'
        'topsrcdir="$1"\n'
        '. "$2"\n'
    )
    full = {"PATH": os.environ.get("PATH", "")}
    full.update(env)
    # The bash on PATH: on Windows, a bare "bash" would start WSL's, which
    # CreateProcess finds in System32 before PATH.
    bash = shutil.which("bash") or "bash"
    with tempfile.TemporaryDirectory() as top:
        r = subprocess.run([bash, "-c", script, "bash", top, os.path.join(ROOT, "build", "mozconfig")],
                           env=full, capture_output=True, text=True)
    return r.returncode, r.stdout.splitlines(), r.stderr


def selftest():
    fails = 0

    def case(name, ok, detail=""):
        nonlocal fails
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
        fails += 0 if ok else 1

    sample = "%include build/sparse-profiles/mach\n\n[include]\npath:build/\n# c\npath:testing/profiles/\npath:taskcluster/scripts/misc\n"
    got = sparse_paths(sample)
    case("sparse profile: include paths, %include and taskcluster dropped", got == ["build", "testing/profiles"], got)
    for bad in ("[include]\nbuild/\n", "[include]\npath:\n", "[include]\npath:../x\n", "[include]\npath:/etc\n", "%include x\n"):
        try:
            sparse_paths(bad)
            case(f"sparse profile refuses {bad!r}", False, "accepted")
        except ValueError:
            case(f"sparse profile refuses {bad!r}", True)

    with tempfile.TemporaryDirectory() as d:
        case("outputs: empty folder fails twice", len(check_outputs(d, False)) == 2, check_outputs(d, False))
        open(os.path.join(d, "en-US.log"), "w").close()
        open(os.path.join(d, "a.profraw"), "w").close()
        case("outputs: empty jar log and empty .profraw fail", len(check_outputs(d, False)) == 2, check_outputs(d, False))
        with open(os.path.join(d, "en-US.log"), "w") as f:
            f.write("omni.ja chrome/x\n")
        with open(os.path.join(d, "a.profraw"), "wb") as f:
            f.write(b"\x81")
        case("outputs: a jar log and a .profraw pass", check_outputs(d, False) == [], check_outputs(d, False))
        case("outputs: --llvm-profdata wants merged.profdata", check_outputs(d, True) == ["no merged.profdata, or an empty one"],
             check_outputs(d, True))
        with open(os.path.join(d, "merged.profdata"), "wb") as f:
            f.write(b"\x81")
        case("outputs: merged.profdata passes", check_outputs(d, True) == [], check_outputs(d, True))

    rc, opts, err = mozconfig_options({})
    case("mozconfig: no GLYPH_PGO, no PGO option", rc == 0 and opts and not any("profile" in o for o in opts),
         (rc, opts, err))
    rc, opts, err = mozconfig_options({"GLYPH_PGO": "generate"})
    case("mozconfig: generate", rc == 0 and "--enable-profile-generate" in opts
         and not any("profile-use" in o or "pgo" in o for o in opts), (rc, opts, err))
    rc, opts, err = mozconfig_options({"GLYPH_PGO": "use", "GLYPH_PGO_PROFILE": "/p/merged.profdata",
                                       "GLYPH_PGO_JARLOG": "/p/en-US.log"})
    case("mozconfig: use", rc == 0 and "--enable-profile-use" in opts
         and "--with-pgo-profile-path=/p/merged.profdata" in opts
         and "--with-pgo-jarlog=/p/en-US.log" in opts
         and "--enable-profile-generate" not in opts, (rc, opts, err))
    rc, _, err = mozconfig_options({"GLYPH_PGO": "use", "GLYPH_PGO_JARLOG": "/p/en-US.log"})
    case("mozconfig: use without a profile fails", rc != 0 and "needs GLYPH_PGO_PROFILE" in err, (rc, err))
    rc, _, err = mozconfig_options({"GLYPH_PGO": "use", "GLYPH_PGO_PROFILE": "/p/merged.profdata"})
    case("mozconfig: use without a jar log fails", rc != 0 and "needs GLYPH_PGO_JARLOG" in err, (rc, err))
    rc, _, err = mozconfig_options({"GLYPH_PGO": "yes"})
    case("mozconfig: another value fails", rc != 0 and "must be empty, generate or use" in err, (rc, err))

    print("pgo-profile.py selftest: " + (f"{fails} failed" if fails else "all passed"))
    return 1 if fails else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("paths")
    s.add_argument("src")
    r = sub.add_parser("run")
    r.add_argument("--src", required=True, help="the Firefox source, or the tarball of `paths` unpacked")
    r.add_argument("--binary", required=True, help="the instrumented browser's executable")
    r.add_argument("--out", required=True, help="an empty or new folder for the profile and the jar log")
    r.add_argument("--llvm-profdata", help="merge the profile with this llvm-profdata")
    sub.add_parser("selftest")
    args = p.parse_args(argv)
    if args.cmd == "paths":
        print("\n".join(paths(os.path.abspath(args.src))))
        return 0
    if args.cmd == "run":
        return run(args)
    return selftest()


if __name__ == "__main__":
    sys.exit(main())
