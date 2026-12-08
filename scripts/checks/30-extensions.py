"""scripts/check-package.py checks for the bundled extensions (scripts/apply.d/70-extensions.sh).

In the package: distribution/extensions/<id>.xpi for each extension pinned in
extensions/extensions.json, with the pinned size and SHA-256.

In the running browser: each pinned extension is installed in the new profile
from the package's distribution/ directory, at the pinned version, signed and
enabled; its ExtensionSettings entry (uninstall, disable, private windows) is
in effect; the browser serves its "3rdparty" policy as the extension's managed
storage; and the extension has started and saved its filter-list selection,
which includes every list the policy turns on. This needs no network: the
extension comes from the package and uBlock Origin's first-run list selection
uses the catalogue inside its XPI.
"""

import hashlib
import json
import time

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
POLICIES = ROOT / "settings" / "policies.json"
EXTENSIONS = ROOT / "extensions" / "extensions.json"


def pinned_extensions():
    if not EXTENSIONS.is_file():
        return []
    return json.loads(EXTENSIONS.read_text(encoding="utf-8"))["extensions"]


def static_checks(pkg, core):
    ok, fail = core.ok, core.fail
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


def check_live(client, core):
    ok, fail = core.ok, core.fail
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
