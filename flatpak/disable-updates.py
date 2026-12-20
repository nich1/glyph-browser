#!/usr/bin/env python3
"""Turns Glyph's own updater off in the Flatpak's copy of the Linux package.

    python3 disable-updates.py DIR     DIR is the unpacked package (glyph/)
    python3 disable-updates.py selftest

The Flatpak updates through Flatpak, not through Glyph's feed
(docs/DECISIONS.md, Updates: other Linux formats update through their own
channel). Firefox 162.0.1 already turns its updater off inside any Flatpak:
nsSystemInfo sets isPackagedApp when /.flatpak-info exists
(xpcom/base/nsSystemInfo.cpp:1759-1761, widget/gtk/WidgetUtilsGtk.cpp:
191-196), UpdateServiceStub.updateDisabled is then true
(toolkit/mozapps/update/UpdateServiceStub.sys.mjs:210-216), so the update
service never starts (:132-135) and the background check returns before
checking (UpdateService.sys.mjs:3585-3608), and the About window's check
stops with "no updater" before it makes a checker
(AppUpdater.sys.mjs:253-262). This script adds two more locks, either of
which turns the updater off by itself, and removes the program that would
apply an update:

1. DIR/is-packaged-app, an empty file. Firefox sets isPackagedApp when it
   exists in the program's folder too (WidgetUtilsGtk.cpp:267-288), so the
   updater stays off even where /.flatpak-info cannot be seen.
2. "DisableAppUpdate": true in DIR/distribution/policies.json. The policy
   disallows the appUpdate feature (browser/components/enterprisepolicies/
   Policies.sys.mjs:1133-1139), which UpdateServiceStub.updateDisabled also
   reads (:212).
3. DIR/updater, DIR/updater.ini and DIR/icons/updater.png deleted: the
   program that applies a downloaded update and its settings
   (browser/installer/package-manifest.in:61-63, :253-260, :379-385).

It refuses (exit 1) a folder that is not a Glyph package (no glyph program
or no distribution/policies.json, which Glyph's package always has,
scripts/apply.d/60-settings.sh), a policies.json that is not a JSON object
with a "policies" object, and a DisableAppUpdate already set to anything
but true.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

REMOVE = ["updater", "updater.ini", os.path.join("icons", "updater.png")]


def disable(root):
    if not os.path.isfile(os.path.join(root, "glyph")):
        sys.exit(f"disable-updates.py: {root} has no glyph program: not a Glyph package")
    path = os.path.join(root, "distribution", "policies.json")
    if not os.path.isfile(path):
        sys.exit(f"disable-updates.py: {path} is missing; Glyph's package always has it")
    with open(path, encoding="utf-8") as f:
        try:
            doc = json.load(f)
        except ValueError as e:
            sys.exit(f"disable-updates.py: {path} is not JSON: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("policies"), dict):
        sys.exit(f'disable-updates.py: {path} has no "policies" object')
    policies = doc["policies"]
    if "DisableAppUpdate" in policies and policies["DisableAppUpdate"] is not True:
        sys.exit(f"disable-updates.py: {path} sets DisableAppUpdate to {policies['DisableAppUpdate']!r}")
    policies["DisableAppUpdate"] = True
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    print(f"{path}: DisableAppUpdate true")

    with open(os.path.join(root, "is-packaged-app"), "w", encoding="utf-8"):
        pass
    print(f"{os.path.join(root, 'is-packaged-app')}: written")

    for rel in REMOVE:
        p = os.path.join(root, rel)
        if os.path.lexists(p):
            os.remove(p)
            print(f"{p}: removed")
        else:
            print(f"{p}: not in the package")


def selftest():
    fails = 0
    me = os.path.abspath(__file__)

    def make(t, policies='{"policies": {"DisableTelemetry": true}}', program=True):
        root = os.path.join(t, "glyph")
        shutil.rmtree(root, ignore_errors=True)
        os.makedirs(os.path.join(root, "distribution"))
        os.makedirs(os.path.join(root, "icons"))
        if program:
            open(os.path.join(root, "glyph"), "w").close()
        for rel in REMOVE + ["update-settings.ini"]:
            open(os.path.join(root, rel), "w").close()
        if policies is not None:
            with open(os.path.join(root, "distribution", "policies.json"), "w") as f:
                f.write(policies)
        return root

    def run(root):
        return subprocess.run([sys.executable, "-I", me, root], capture_output=True, text=True)

    def check(name, ok, detail=""):
        nonlocal fails
        if ok:
            print(f"ok   {name}")
        else:
            fails += 1
            print(f"FAIL {name} {detail}")

    with tempfile.TemporaryDirectory() as t:
        root = make(t)
        r = run(root)
        check("a package: exit 0", r.returncode == 0, r.stderr)
        with open(os.path.join(root, "distribution", "policies.json")) as f:
            doc = json.load(f)
        check("DisableAppUpdate is true", doc["policies"].get("DisableAppUpdate") is True, str(doc))
        check("the other policies stay", doc["policies"].get("DisableTelemetry") is True, str(doc))
        check("is-packaged-app is written", os.path.isfile(os.path.join(root, "is-packaged-app")))
        for rel in REMOVE:
            check(f"{rel} is removed", not os.path.lexists(os.path.join(root, rel)))
        check("update-settings.ini stays", os.path.isfile(os.path.join(root, "update-settings.ini")))
        check("the glyph program stays", os.path.isfile(os.path.join(root, "glyph")))

        root = make(t, '{"policies": {"DisableAppUpdate": true}}')
        r = run(root)
        check("DisableAppUpdate already true: exit 0", r.returncode == 0, r.stderr)

        for name, text, want in [
            ("DisableAppUpdate false", '{"policies": {"DisableAppUpdate": false}}', "sets DisableAppUpdate"),
            ('DisableAppUpdate "true" as a string', '{"policies": {"DisableAppUpdate": "true"}}', "sets DisableAppUpdate"),
            ("no policies object", '{"other": {}}', '"policies" object'),
            ("policies is a list", '{"policies": []}', '"policies" object'),
            ("not JSON", '{"policies": ', "not JSON"),
            ("a JSON list", "[]", '"policies" object'),
        ]:
            root = make(t, text)
            r = run(root)
            check(f"{name}: refused", r.returncode != 0 and want in r.stderr, r.stderr)
            check(f"{name}: no is-packaged-app", not os.path.exists(os.path.join(root, "is-packaged-app")))

        root = make(t, None)
        r = run(root)
        check("no policies.json: refused", r.returncode != 0 and "is missing" in r.stderr, r.stderr)
        root = make(t, program=False)
        r = run(root)
        check("no glyph program: refused", r.returncode != 0 and "not a Glyph package" in r.stderr, r.stderr)

    if fails:
        print(f"disable-updates.py selftest: {fails} failed")
        return 1
    print("disable-updates.py selftest: all passed")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__.split("\n\n")[1])
    if sys.argv[1] == "selftest":
        sys.exit(selftest())
    disable(sys.argv[1])
