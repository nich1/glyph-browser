"""scripts/check-package.py checks that telemetry is gone.

In the package: no pingsender (patches/privacy/telemetry-remove-pingsender.patch
took it out; stock Firefox ships it).

In the running browser: telemetry is compiled out. Services.telemetry.canRecordBase
and canRecordExtended are false and stay false when set to true (stock
Firefox turns canRecordBase on at startup and lets chrome code set both;
patches/privacy/telemetry-recording-off.patch), AppConstants.MOZ_NORMANDY is
false (patches/privacy/telemetry-no-healthreport-normandy.patch), and
AppConstants.MOZ_TELEMETRY_REPORTING is false (build/mozconfig).
"""


def static_checks(pkg, core):
    names = ("pingsender", "pingsender.exe")
    found = [n for n in names if pkg.read(n) is not None]
    if found:
        core.fail(f"{found[0]} is in the package: patches/privacy/telemetry-remove-pingsender.patch did not take effect")
    else:
        core.ok("pingsender is not in the package")


# Runs after every other module's READ_BACK: it tries to turn recording on.
READ_BACK = """
out.telemetry = (() => {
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
})();
out.appConstants = (() => {
  const { AppConstants } = ChromeUtils.importESModule(
    "resource://gre/modules/AppConstants.sys.mjs"
  );
  return {
    MOZ_NORMANDY: AppConstants.MOZ_NORMANDY,
    MOZ_TELEMETRY_REPORTING: AppConstants.MOZ_TELEMETRY_REPORTING,
  };
})();
"""


def check_read_back(got, core):
    ok, fail = core.ok, core.fail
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
