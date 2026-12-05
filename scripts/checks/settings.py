"""Settings: glyph.cfg and policies.json are shipped where Firefox reads them, and take effect.

Static, for each file present in settings/ (scripts/apply.d/40-settings.sh
installs them):

  glyph.cfg                          identical to settings/glyph.cfg
  defaults/pref/glyph-autoconfig.js  inside omni.ja (or loose), pointing
                                     general.config.filename at glyph.cfg
  distribution/policies.json         identical to settings/policies.json

Runtime:

  - every lockPref("name", value) line of glyph.cfg: the pref is locked and
    has that value;
  - the enterprise policy engine is active and every top-level policy in
    policies.json was accepted, and if DisableFirefoxStudies is set, studies
    (the "Shield" feature) are disallowed.
"""

import json

AUTOCONFIG = "defaults/pref/glyph-autoconfig.js"


def static_checks(pkg, core):
    if core.CFG.is_file():
        got = pkg.read("glyph.cfg")
        if got is None:
            core.fail("glyph.cfg is not in the package root (next to the executable)")
        elif got != core.CFG.read_bytes():
            core.fail("glyph.cfg in the package differs from settings/glyph.cfg")
        else:
            core.ok("glyph.cfg is next to the executable and matches settings/glyph.cfg")

        where, text = "omni.ja!/" + AUTOCONFIG, core.read_omni(pkg, AUTOCONFIG)
        if text is None:
            where, text = AUTOCONFIG, pkg.read(AUTOCONFIG)
        if text is None:
            core.fail(f"{AUTOCONFIG} is neither inside omni.ja nor in the package")
        else:
            text = text.decode()
            want = [
                'pref("general.config.filename", "glyph.cfg");',
                'pref("general.config.obscure_value", 0);',
            ]
            missing = [w for w in want if w not in text]
            if missing:
                core.fail(f"{where} lacks: {' '.join(missing)}")
            else:
                core.ok(f"{where} points autoconfig at glyph.cfg")
    else:
        print("SKIP  settings/glyph.cfg does not exist")

    if core.POLICIES.is_file():
        got = pkg.read("distribution/policies.json")
        if got is None:
            core.fail("distribution/policies.json is not in the package")
        elif got != core.POLICIES.read_bytes():
            core.fail("distribution/policies.json differs from settings/policies.json")
        else:
            core.ok("distribution/policies.json matches settings/policies.json")
    else:
        print("SKIP  settings/policies.json does not exist")


def locks(core):
    """The (name, value) of every lockPref line in settings/glyph.cfg."""
    if not core.CFG.is_file():
        return []
    return [(m[1], json.loads(m[2])) for m in core.LOCKPREF.finditer(core.CFG.read_text())]


def read_back_args(core):
    return [name for name, _ in locks(core)]


READ_BACK = """
const names = args;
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
};
"""


def runtime_checks(got, client, core):
    want_locks = locks(core)
    if core.CFG.is_file() and not want_locks:
        core.fail("found no lockPref(\"name\", value); lines in settings/glyph.cfg to check")
    bad = [
        f"{name}: locked={locked}, value={value!r}, want locked {want!r}"
        for (name, want), (_, locked, value) in zip(want_locks, got["prefs"])
        # type() too: in Python True == 1, so a bool pref would match lockPref(..., 1).
        if not locked or type(value) is not type(want) or value != want
    ]
    if bad:
        core.fail("lockPref values from glyph.cfg not in effect:\n      " + "\n      ".join(bad))
    elif want_locks:
        first = want_locks[0]
        core.ok(f"all {len(want_locks)} lockPref values from glyph.cfg are locked and set "
                f"(e.g. {first[0]} = {json.dumps(first[1])})")

    if core.POLICIES.is_file():
        wanted = json.loads(core.POLICIES.read_text())["policies"]
        if got["policyStatus"] != got["policyActive"]:
            core.fail(f"the enterprise policy engine is not active (status {got['policyStatus']})")
        else:
            missing = sorted(set(wanted) - set(got["policies"]))
            if missing:
                core.fail(f"policies in policies.json the browser did not accept: {', '.join(missing)}")
            else:
                core.ok(f"policy engine active with all {len(wanted)} policies from policies.json")
        if wanted.get("DisableFirefoxStudies"):
            if got["shieldAllowed"]:
                core.fail("DisableFirefoxStudies is set but studies (Shield) are still allowed")
            else:
                core.ok("DisableFirefoxStudies took effect: studies (Shield) are disallowed")
