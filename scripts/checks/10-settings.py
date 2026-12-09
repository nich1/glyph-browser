"""scripts/check-package.py checks for Glyph's settings (scripts/apply.d/60-settings.sh).

In the package:

  glyph.cfg                          identical to settings/glyph.cfg
  defaults/pref/glyph-autoconfig.js  inside omni.ja (or loose), pointing
                                     general.config.filename at glyph.cfg
  distribution/policies.json         identical to settings/policies.json

In the running browser:

  - every lockPref("name", value) line of glyph.cfg: the pref is locked and
    has that value;
  - the enterprise policy engine is active and every top-level policy in
    policies.json was accepted, and if DisableFirefoxStudies is set, studies
    (the "Shield" feature) are disallowed; if DisableSystemAddonUpdate is
    set, system add-on updates ("SysAddonUpdate") are disallowed; if
    DisableFeedbackCommands is set, "feedbackCommands" (Report broken site
    and the Help menu's feedback items) is disallowed.

A settings file missing from settings/ is not checked.
"""

import json

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CFG = ROOT / "settings" / "glyph.cfg"
POLICIES = ROOT / "settings" / "policies.json"
AUTOCONFIG = "defaults/pref/glyph-autoconfig.js"


def static_checks(pkg, core):
    ok, fail = core.ok, core.fail
    if CFG.is_file():
        got = pkg.read("glyph.cfg")
        if got is None:
            fail("glyph.cfg is not in the package root (next to the executable)")
        elif got != CFG.read_bytes():
            fail("glyph.cfg in the package differs from settings/glyph.cfg")
        else:
            ok("glyph.cfg is next to the executable and matches settings/glyph.cfg")

        where, text = "omni.ja!/" + AUTOCONFIG, core.read_omni(pkg, AUTOCONFIG)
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


# The lockPref lines of glyph.cfg, worked out by read_back_args.
_locks = []

READ_BACK = """
const names = args;
const P = Services.prefs;
const read = n => {
  switch (P.getPrefType(n)) {
    case P.PREF_BOOL: return P.getBoolPref(n);
    case P.PREF_INT: return P.getIntPref(n);
    case P.PREF_STRING: return P.getStringPref(n);
    default: return null;
  }
};
out.prefs = names.map(n => [n, P.prefIsLocked(n), read(n)]);
out.policyStatus = Services.policies.status;
out.policyActive = Services.policies.ACTIVE;
out.policies = Object.keys(Services.policies.getActivePolicies() || {});
out.shieldAllowed = Services.policies.isAllowed("Shield");
out.sysAddonUpdateAllowed = Services.policies.isAllowed("SysAddonUpdate");
out.feedbackAllowed = Services.policies.isAllowed("feedbackCommands");
"""


def read_back_args(core):
    _locks.clear()
    if CFG.is_file():
        _locks.extend((m[1], json.loads(m[2])) for m in core.LOCKPREF.finditer(CFG.read_text()))
        if not _locks:
            core.fail("found no lockPref(\"name\", value); lines in settings/glyph.cfg to check")
    return [name for name, _ in _locks]


def check_read_back(got, core):
    ok, fail = core.ok, core.fail
    locks = _locks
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
        if wanted.get("DisableFeedbackCommands"):
            if got["feedbackAllowed"]:
                fail("DisableFeedbackCommands is set but feedbackCommands is still allowed")
            else:
                ok("DisableFeedbackCommands took effect: feedbackCommands is disallowed")
