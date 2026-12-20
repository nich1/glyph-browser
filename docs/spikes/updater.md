# Spike S3: the auto-updater recipe

**Question:** can Firefox's built-in updater install updates signed with Glyph's key from a static feed, with no Mozilla update servers?

**Status:** the build side is in place behind a gate: `scripts/updater.sh` turns the updater on only when `keys/update/` holds Glyph's certificates, under the names of Firefox's six updater certificates (`release_primary.der` and so on) (`keys/update/README.md`, `docs/BUILDING.md`, "The updater gate"). `.github/workflows/updater-proof.yml` runs section 6's signature, channel and downgrade tests on Linux with throwaway TEST keys, by applying MARs with the built updater directly. The in-browser flow (feed check, download, staging, restart; steps 8 to 11 and 14 to 17) and the Windows steps are still to do.

**Replay of older Glyph MARs: fixed** (owner decision 2026-12-07, `patches/updater/030-update-version.patch`). Before the fix, every Glyph build on Firefox 161.0.1 had the version 161.0.1. The updater refuses only a MAR whose version is lower than its own (`toolkit/mozapps/update/updater/updater.cpp:3427-3428`, `VerifyProductInformation` with `MOZ_APP_VERSION`; `archivereader.cpp:161-165`), and the browser skips an offered update only when its version is lower, or equal with the same build ID (`toolkit/mozapps/update/UpdateService.sys.mjs:1955-1964`, `updateIsAtLeastAsOldAs`), so an older Glyph MAR, properly signed, for the same Firefox version passed both checks. Now each build has its own update version, Firefox's version and the commit count (`161.0.1.812`, `scripts/updater.sh`), compiled into the updater and the update service; the MAR is stamped with it and the feed gives it as `appVersion`. The updater refuses a MAR that is not newer, an equal one included (error 23), and the browser skips an offered update that is not newer, whatever its build ID. `Services.appinfo.version` stays Firefox's. `updater-proof.yml` proves both.

**Language packs across a Glyph update: kept, no change needed** (checked 2026-12-07 for the replay fix's follow-up). Glyph ships no language pack: it is built en-US only (`docs/first-run.md`, "Language packs"), and nothing in `build/`, `settings/` or `scripts/` adds one; a user can still install one from addons.mozilla.org (`ExtensionSettings` `"*"` is `allowed`, `settings/policies.json`). When the browser starts downloading an update it calls `_startLangPackUpdates` (`UpdateService.sys.mjs:6629`), which runs only when `app.update.langpack.enabled` is true (`:6285`; true at `browser/app/profile/firefox.js:183`, and Glyph does not set it) and passes the offered update's `appVersion`, now Glyph's update version such as `161.0.1.812`, as both versions (`:6306-6308`). The add-ons manager looks only at installed language packs (`getAddonsByTypes(["locale"])`, `toolkit/mozapps/extensions/internal/XPIInstall.sys.mjs:4284`) and runs each one's ordinary extension update check for that version (`:4286-4291`), with the version as `%APP_VERSION%` in the request (`AddonManager.sys.mjs:1282`): an extension update check, which `docs/DECISIONS.md` keeps, made only when a language pack is installed; the update version adds no connection. An offered language pack is staged only if it is newer than the installed one and its range holds the version (`AddonUpdateChecker.sys.mjs:575-589`; `matchesVersions`, `:456-460`, with `Services.vc.compare`). Firefox gives a language pack the range `<major>.0` to `<major>.*` (`python/mozbuild/mozbuild/action/langpack_manifest.py:578-587`; `MOZ_APP_MAXVERSION`, `build/moz.configure/init.configure:1150-1158`, passed in `toolkit/locales/l10n.mk:79`). The comparator reads a missing part as 0 and `*` as the largest number (`xpcom/base/nsVersionComparator.cpp:78-98`, compared part by part at `:386-396`), so `161.0.1.812` lies in `161.0` to `161.*` and `162.0.0.5` in `162.0` to `162.*`, as `161.0.1` and `162.0` do: the same language pack is staged, or not, as for Firefox's own version. Whatever happens, the update goes on: a failure is caught and logged (`UpdateService.sys.mjs:6309-6313`), and the wait is raced with a timeout, 300000 ms by default (`:6323-6326`, `:7330-7341`, `:280`). After the restart an installed language pack is checked against `Services.appinfo.version` (`XPIDatabase.sys.mjs:479-480`, `:570-572`, strictly for language packs at `:584-597`), which stays Firefox's: a Glyph update on the same Firefox version leaves it enabled, and one to a new Firefox version disables an un-updated language pack exactly as Firefox does. Not run: no language pack was installed into a Glyph build and updated; this is read from the source. How addons.mozilla.org answers a four-number `%APP_VERSION%` was not checked beyond its version parser accepting a fourth part (`minor3`, `src/olympia/versions/compare.py` in mozilla/addons-server); if it answered nothing, no language pack would be staged and, on a new Firefox version, the installed one would stay disabled until the next extension update check.

**Short answer:** yes. The client does the version filtering itself, so a static `update.xml` per platform works. The signing key is a pair of DER files compiled into the updater, so swapping in Glyph's key means replacing those files before the build. Three things need care: the Windows maintenance service can't be used, the update URL is a build-time patch rather than a pref, and the updater accepts exactly one signature per MAR, which shapes key rotation.

Source citations are paths in the Firefox 161.0.1 source (`firefox-161.0.1/`), with line numbers where they help. Citations to other forks link to their GitHub repositories.

## The recipe in ten lines

1. Build with `--enable-updater --enable-update-channel=release`, `--disable-maintenance-service` (Windows mozconfig only) and `--disable-update-agent` (Windows and macOS mozconfigs only: configure rejects both options on targets they don't apply to). Never use `--enable-unverified-updates`.
2. Set `MAR_CHANNEL_ID=glyph-release` and `ACCEPTED_MAR_CHANNEL_IDS=glyph-release` in the mozconfig, so Mozilla's MARs are rejected by a second check after the signature check.
3. Before configuring, overwrite all six non-test `.der` files in `toolkit/mozapps/update/updater/` with Glyph's two public certificates, so no Glyph build trusts a Mozilla key on any channel.
4. Patch `build/application.ini.in` so the update URL is `https://<feed>/update/%CHANNEL%/%BUILD_TARGET%/update.xml`. That drops locale, OS version, CPU and RAM from the request.
5. Make complete MARs with `./mach repackage mar`, then sign them with `signmar` on a Linux job, using an RSA-4096 key held in a GitHub secret.
6. Publish the MARs as GitHub Release assets and one `update.xml` per target and channel on GitHub Pages. Each `update.xml` names only the newest build.
7. Clients skip any update that isn't newer than what they run, so serving only the latest build is enough. Skip partial MARs for v1.
8. Give each build a strictly increasing version for its MAR and the feed's `appVersion`. That lets the updater's downgrade check block replays of older signed MARs. Glyph's is Firefox's version and the build number, and it also refuses an equal version (see the status above).
9. Keep two keys: a signing key in the primary slot and an offline recovery key in the secondary slot. Rotate through a release that trusts both the old and new key.
10. Telemetry around updates (the update ping, the background-update ping, Nimbus) disappears with the update agent off and Glyph's telemetry removal. The only connections left are the feed check and the MAR download, both to GitHub.

## 1. How the Firefox updater works

### 1.1 The parts

| Part | Where | Role |
|---|---|---|
| Update service | `toolkit/mozapps/update/UpdateService.sys.mjs` | Checks the feed, picks an update, downloads the MAR, starts staging, shows the restart prompt. |
| Update utilities | `toolkit/modules/UpdateUtils.sys.mjs` | Fills in the `%VARIABLES%` in the update URL and reads the channel. |
| Updater binary | `toolkit/mozapps/update/updater/` (`updater.cpp`, `archivereader.cpp`) | A separate native program. It verifies the MAR's signature, channel and version, then applies it. |
| MAR library and tools | `modules/libmar/` | MAR reading, writing, signing (`signmar`) and verification. |
| Update packaging | `tools/update-packaging/`, `python/mozbuild/mozbuild/repackaging/mar.py` | Builds complete and partial MARs. |
| Maintenance service (Windows) | `toolkit/components/maintenanceservice/` | A Windows service that runs the updater with admin rights so updates don't show a UAC prompt. |
| Background update task (Windows) | `toolkit/mozapps/update/BackgroundUpdate.sys.mjs`, `BackgroundTask_backgroundupdate.sys.mjs` | Updates while the browser is closed. |
| Process docs | `toolkit/mozapps/update/docs/` | `InAppUpdateProcess.md`, `MarFiles.md`, `SettingUpAnUpdateServer.md`, `BackgroundUpdates.md`. |

The end-to-end flow (`toolkit/mozapps/update/docs/InAppUpdateProcess.md`):

1. Shortly after start, and then every `app.update.interval` seconds, the update service fetches `update.xml` from the update URL.
2. If the feed offers something newer, it downloads the MAR into the update directory. On Windows it uses BITS when available. Glyph builds without BITS (`build/mozconfig.win64`, `--disable-bits-download`).
3. With staging on (`app.update.staging.enabled`, `browser/app/profile/firefox.js:161`), it runs the updater in the background. The updater applies the MAR to a copy of the install inside the update directory, and the status becomes `applied`.
4. The browser shows "Restart to update". On the next start, the updater swaps in the staged files, writes `succeeded` or `failed: <code>` to `update.status`, and relaunches the browser.

The updater that runs is the one in the current installation (`toolkit/xre/nsUpdateDriver.cpp:363-364`). So the keys that verify an update are the keys of the version being updated **from**. Key rotation in section 5 depends on this.

### 1.2 The update check URL

`app.update.url` is no longer a pref. It was removed in bug 1568994 (comment at `browser/app/profile/firefox.js:163-166`). The URL is baked into `application.ini` at build time:

```
; build/application.ini.in:54-55
[AppUpdate]
URL=https://@MOZ_APPUPDATE_HOST@/update/6/%PRODUCT%/%VERSION%/%BUILD_ID%/%BUILD_TARGET%/%LOCALE%/%CHANNEL%/%OS_VERSION%/%SYSTEM_CAPABILITIES%/%DISTRIBUTION%/%DISTRIBUTION_VERSION%/update.xml
```

`build/moz.build:95-97` sets the host to `aus5.mozilla.org` unless `CONFIG["MOZ_APPUPDATE_HOST"]` is set. In 161.0.1 no configure option sets that value; there is no `MOZ_APPUPDATE_HOST` in any `moz.configure` file. Exporting it from a mozconfig therefore does nothing, and the host has to be patched. Zen patches this line (see Prior art below).

At runtime, `CheckerService.getUpdateURL()` (`toolkit/mozapps/update/UpdateService.sys.mjs:5494-5542`) does the following:

- It reads `Services.appinfo.updateURL`, the `[AppUpdate] URL` above.
- If the `AppUpdateURL` enterprise policy is set, the policy wins (`UpdateService.sys.mjs:5507-5508`; the policy is declared at `browser/components/enterprisepolicies/Policies.sys.mjs:354`).
- It replaces the `%VARIABLES%` (`toolkit/modules/UpdateUtils.sys.mjs:72-114`). Every value is URL-encoded.
- It appends `?force=1` for a manual check, `mig64=1` if a 32-to-64-bit migration is possible, and `pin=<version>` if the `AppUpdatePin` policy is set.

The variables, and what each one tells the server:

| Variable | Value | Sends |
|---|---|---|
| `%PRODUCT%` | `Services.appinfo.name` | App name |
| `%VERSION%` | `Services.appinfo.version` | App version |
| `%BUILD_ID%` | `Services.appinfo.appBuildID` | Build timestamp |
| `%BUILD_TARGET%` | `OS + "_" + ABI`, for example `Linux_x86_64-gcc3` | OS and architecture |
| `%LOCALE%` | From `default.locale` | UI language |
| `%CHANNEL%` | `UpdateUtils.UpdateChannel` (default pref `app.update.channel`, plus `-cck-<partner>` suffixes if `app.partner.*` prefs exist, `UpdateUtils.sys.mjs:36-58`) | Channel |
| `%OS_VERSION%` | `UpdateUtils.OSVersion` | Detailed OS version |
| `%SYSTEM_CAPABILITIES%` | `ISET:<cpu feature>,MEM:<RAM in MB>` (`UpdateUtils.sys.mjs:958-` ) | CPU instruction set and RAM size |
| `%DISTRIBUTION%`, `%DISTRIBUTION_VERSION%` | Default-branch prefs `distribution.id` and `distribution.version` | Repackager ID |
| `%PLATFORM_VERSION%` | `Services.appinfo.platformVersion` | Gecko version |

A static feed only needs `%CHANNEL%` and `%BUILD_TARGET%`. Section 3 drops the rest.

### 1.3 The update.xml format

A minimal response that offers a complete MAR:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<updates>
  <update type="minor" appVersion="0.0.2" displayVersion="0.0.2"
          platformVersion="161.0.1" buildID="20261210120000"
          detailsURL="https://github.com/nich1/glyph-browser/releases/tag/v0.0.2">
    <patch type="complete"
           URL="https://github.com/nich1/glyph-browser/releases/download/v0.0.2/glyph-0.0.2.linux-x86_64.complete.mar"
           size="83886080"/>
  </update>
</updates>
```

An empty `<updates></updates>` means no update is available.

How the client reads it:

- **`<update>` attributes** (`UpdateService.sys.mjs:2400-2450`): `appVersion`, `buildID`, `displayVersion`, `platformVersion`, `type` (`minor` or `major`; `major` only changes the prompt), `detailsURL`, `promptWaitTime`, `unsupported`. Any other attribute, such as `actions` or `openURL`, is kept as a property and drives post-update pages. Glyph shouldn't set those.
- **`<patch>` attributes** (`UpdateService.sys.mjs:2140-2185`): `type` (`complete` or `partial`), `URL`, and `size`, which must be non-zero. One `<update>` may carry one complete patch and one partial patch.
- **`hashFunction` and `hashValue` are not read by the client in 161.0.1.** The string `hash` doesn't appear in `UpdateService.sys.mjs`; an attribute the parser doesn't know goes into a property bag (`UpdateService.sys.mjs:2182-2186`), and nothing reads those two back. Balrog and Zen still send them; Glyph's feed doesn't, because every attribute it writes is one the client reads (`scripts/release/feed.py`). Integrity rests on the MAR signature.
- **Which update is chosen** (`#selectUpdate`, `UpdateService.sys.mjs:3793-`): the client skips any update where `updateIsAtLeastAsOldAs(update, currentVersion, currentBuildID)` is true (`UpdateService.sys.mjs:1955-1964`). That means its `appVersion` is lower than the running version, or equal with the same `buildID`. It then picks the newest remaining `minor` or `major` update. Because of this, one static file that always names the latest build serves every client correctly. Clients on the latest build see an update that isn't newer and ignore it. Glyph compares `appVersion` with its own update version instead and treats an equal one as not newer, whatever the build ID (`patches/updater/030-update-version.patch`).
- A test feed can serve the same build over and over by advertising a buildID in the far future. That is what `./mach update serve` does (`tools/update-programs/mach_commands.py:152-`, default buildID `22221010555555`).

### 1.4 MAR files: complete and partial

From `toolkit/mozapps/update/docs/MarFiles.md`:

- A MAR has a header, up to 8 signatures, optional extra sections, the files, and an index. A product-information section holds the **MAR channel ID** and the **product version**. The updater uses both (section 1.5). Constraints: at most 500 MB, at most 8 signatures, and each signature at most 2048 bytes (`modules/libmar/src/mar_private.h:38`, `modules/libmar/src/mar.h:22`).
- The `updatev3.manifest` inside lists the actions: `add`, `add-if`, `patch`, `remove`, `rmdir` and so on.
- A **complete** MAR contains the whole installation and can update from any version.
- A **partial** MAR contains binary diffs (bspatch or Zucchini, `build/moz.configure/update-programs.configure:336-358`) against one exact earlier version. It is much smaller, but you need one per starting version, and it fails if files on disk were modified. The client then falls back to the complete MAR.

Making a complete MAR from a packaged build:

```sh
./mach package
./mach repackage mar --input <objdir>/dist/glyph-*.tar.xz \
  --mar <objdir>/dist/host/bin/mar --arch x86_64 \
  --mar-channel-id glyph-release --output glyph-0.0.2.linux-x86_64.complete.mar
```

`repackage mar` (`python/mozbuild/mozbuild/mach_commands.py:3642-3660`, `python/mozbuild/mozbuild/repackaging/mar.py:29-79`) unpacks the package, reads the version from its `application.ini`, and runs `tools/update-packaging/make_full_update.sh` with `MAR_CHANNEL_ID` set. The `mar` host tool is built without signing support (`modules/libmar/tool/moz.build:21`), so the output is unsigned. Signing is a separate step (section 2).

### 1.5 The updater binary and its checks

The updater (`toolkit/mozapps/update/updater/updater.cpp`) refuses a MAR unless all three checks pass:

1. **Signature** (`archivereader.cpp:72-95`): the MAR must verify against the compiled-in primary certificate, or else the secondary one. A failure is error 19, `CERT_VERIFY_ERROR` (`toolkit/mozapps/update/common/updatererrors.h:42`).
2. **MAR channel** (`archivereader.cpp:119-149`): the MAR's channel ID must be in `ACCEPTED_MAR_CHANNEL_IDS`. The updater reads that list at runtime from `update-settings.ini` in the install directory (`updater.cpp:3341-3396`). The file is generated from `build/update-settings.ini` (`build/moz.build:120`) and is itself replaced by each MAR, so a release can move users to another channel. A mismatch is error 22, `MAR_CHANNEL_MISMATCH_ERROR`.
3. **No downgrade** (`archivereader.cpp:150-165`): the MAR's product version must not be lower than the installed `MOZ_APP_VERSION`. A lower version is error 23, `VERSION_DOWNGRADE_ERROR`. An equal version passes. Glyph compares with its update version instead of `MOZ_APP_VERSION`, and refuses an equal one too (`patches/updater/030-update-version.patch`).

The result goes into `update.status` in the update directory. The updater's log is rotated to `last-update.log` in the parent `updates/` folder.

### 1.6 The channel

There are two separate notions of channel:

- **The update channel.** `--enable-update-channel=<name>` (`build/moz.configure/init.configure:1183-1201`; default `default`) sets `MOZ_UPDATE_CHANNEL`. That value becomes the default pref `app.update.channel` through `browser/app/profile/channel-prefs.js:9`, and then the URL's `%CHANNEL%`. It also decides **which certificates are compiled into the updater** (section 2.1), and it turns on release-only defaults in `modules/libpref/init/all.js` (for example `#if MOZ_UPDATE_CHANNEL != release` at lines 2996, 4016, 4027).
- **The MAR channel ID.** The `MAR_CHANNEL_ID` and `ACCEPTED_MAR_CHANNEL_IDS` environment options (`build/moz.configure/update-programs.configure:146-160`) stamp the MAR and set the updater's accept list. Mozilla sets these in its CI configuration, which isn't in the source tarball; Firefox release uses an ID like `firefox-mozilla-release`.

Glyph's current `build/mozconfig` (from S1) sets no channel, so it builds as `default`. On `default`, the updater would trust `dep1.der` and `dep2.der`, Mozilla's CI keys (section 2.1). Section 3 fixes this.

### 1.7 Background updates

- **In-app checks** run while the browser is open, every `app.update.interval` seconds. The interval is a branding pref: 21600 (6 h) in `browser/branding/official/pref/firefox-branding.js:11`, and 86400 (24 h) in `browser/branding/unofficial/pref/firefox-branding.js:11`. `app.update.auto` (`firefox.js:156`) decides whether to download without asking. On Windows this setting lives in a per-install file, not the profile (`UpdateUtils.sys.mjs:176-216`).
- **The background update task** updates while the browser is closed. Firefox's docs call it Windows-only (`toolkit/mozapps/update/docs/BackgroundUpdates.md`), but configure builds it on macOS too (`update-programs.configure:228-233`, `when=target_is_windows | target_is_osx`) and runs every 7 hours (`app.update.background.interval`, `firefox.js:189`). It is built when `--enable-update-agent` is on, which is the default when background tasks and the updater are on (`update-programs.configure:223-253`). It needs the maintenance service (`firefox.js:193-204`). It also starts Nimbus and the Firefox Messaging System (`BackgroundTask_backgroundupdate.sys.mjs:246-352`), and submits a `background-update` Glean ping (`BackgroundTask_backgroundupdate.sys.mjs:241`, `toolkit/mozapps/update/pings.yaml:8`).
- **BITS** (Windows): `--enable-bits-download` is on by default on Windows (`toolkit/moz.configure:2181-2196`), with the pref `app.update.BITS.enabled` (`firefox.js:180`). Downloads go through Windows' BITS service to the same URL. No other data is sent. Glyph turns it off (decided 2026-12-07; `build/mozconfig.win64`): without `MOZ_BITS_DOWNLOAD`, `getCanUseBits` returns `NoBits_FeatureOff` (`UpdateService.sys.mjs:855-858`) and the download goes through `nsIIncrementalDownload` (`:6447`, `:6506-6518`). `updater-proof.yml` downloads an update on Windows and checks no BITS job was used.

### 1.8 The Windows maintenance service

- `--enable-maintenance-service` is on by default whenever the updater is (`update-programs.configure:189-214`). The installer includes it (`browser/moz.configure:57-61`).
- The service is named `MozillaMaintenance`, with its registry state under `HKLM\SOFTWARE\Mozilla\MaintenanceService` (`toolkit/mozapps/update/common/updatehelper.h:30-41`). Every Mozilla-based product on the machine shares that service.
- It only runs an `updater.exe` whose **Authenticode signature** matches certificate attributes stored in the registry (`toolkit/mozapps/update/common/registrycertificates.cpp:36-`, `toolkit/components/maintenanceservice/workmonitor.cpp:800-830`). It only serves installs under Program Files.
- The only build switch that skips the Authenticode check is `DISABLE_UPDATER_AUTHENTICODE_CHECK`. That switch comes only from `--enable-unverified-updates` (`update-programs.configure:70-74`), which also turns off MAR signature checks.

**Conclusion:** Glyph's Windows builds are unsigned for now (DECISIONS.md, "Code signing: later"), so the service can't work for Glyph. It would also collide with Firefox's own service. Turn it off. Without it, the updater for a Program Files install asks for elevation, which shows a UAC prompt (`InAppUpdateProcess.md`, step 9). A per-user install needs no elevation.

## 2. MAR signing

### 2.1 What the updater trusts

`toolkit/mozapps/update/updater/moz.build:84-132` turns `.der` certificates into C headers (`gen_cert_header.py`) and compiles them into the updater. The channel decides which files are used:

| `MOZ_UPDATE_CHANNEL` | Primary | Secondary |
|---|---|---|
| `beta`, `release`, `esr` (line 110) | `release_primary.der` | `release_secondary.der` |
| `nightly`, `aurora` and a fixed list of `nightly-...` names (lines 113-125; not a wildcard) | `nightly_aurora_level3_primary.der` | `nightly_aurora_level3_secondary.der` |
| anything else, including `default` (lines 126-128) | `dep1.der` | `dep2.der` |

`dep1.der`, `dep2.der` and `xpcshellCertificate.der` are also compiled into test updaters (`updater-dep`, `updater-xpcshell`; `archivereader.cpp:19-31`). The shipped updater doesn't use those.

Facts that matter for Glyph:

- **Only the public key is used.** Every certificate shipped in 161.0.1 is long expired (checked with `openssl x509 -inform DER -noout -subject -enddate`). For example, `release_primary.der` is "CN=Release MAR signing key 1", valid until 13 March 2017, and `xpcshellCertificate.der` expired in 2016. The updater still trusts them, so certificate expiry and the issuer chain are irrelevant.
- **Algorithm:** RSA PKCS#1 v1.5 with SHA-384. Signing uses `SEC_OID_PKCS1_SHA384_WITH_RSA_ENCRYPTION` (`modules/libmar/sign/mar_sign.c:92`), and verification rejects any signature algorithm ID other than 2 (`modules/libmar/verify/mar_verify.c:262`). All of Mozilla's MAR keys are RSA-4096. Use RSA-4096.
- **Exactly one signature per MAR.** The updater verifies with one certificate at a time (`archivereader.cpp:50-63`). `mar_verify_signatures` succeeds only if the number of signatures in the MAR equals the number of keys passed in (`mar_verify.c:282`). So a MAR signed by both an old and a new key fails everywhere. A MAR carries one signature, from whichever key the installed updater holds in its primary or secondary slot.
- Verification uses NSS on Linux. On Windows and macOS it uses system crypto unless `--enable-nss-mar` is set (`update-programs.configure:166-183`). The same key works for all of them.

### 2.2 Substituting Glyph's key

Recommended setup, close to what Zen does:

1. Build with `--enable-update-channel=release`. That uses Firefox release's defaults, which Glyph tracks anyway, and selects the `release_*.der` slots.
2. Before `./mach configure`, a script (for example `scripts/apply-updater-keys.sh`) copies Glyph's two public certificates over:
   - `release_primary.der` and `release_secondary.der`, the slots that matter;
   - `nightly_aurora_level3_primary.der`, `nightly_aurora_level3_secondary.der`, `dep1.der` and `dep2.der`, so a mistyped channel can never fall back to a Mozilla key.

   Leave `xpcshellCertificate.der` alone. It only feeds the test updater, and `--disable-tests` means it isn't built.

   Do this with a script, not a patch file: these are binary files, and a copy from `keys/update/` is easy to review (as built, `scripts/updater.sh` copies the six slot-named files there). Zen's `import_cert` replaces `release_primary`, `release_secondary`, `dep1`, `dep2` and `xpcshellCertificate` the same way ([zen-browser/desktop `scripts/mar_sign.sh`](https://github.com/zen-browser/desktop/blob/dev/scripts/mar_sign.sh)).
3. In `build/mozconfig`, set:
   ```sh
   export MAR_CHANNEL_ID=glyph-release
   export ACCEPTED_MAR_CHANNEL_IDS=glyph-release
   ```
   With these, a genuine Mozilla MAR fails the channel check with error 22, a second barrier after the signature. Zen sets both in its mozconfig template ([zen-browser/surfer `src/constants/mozconfig.ts`](https://github.com/zen-browser/surfer/blob/main/src/constants/mozconfig.ts)).
4. Never ship `--enable-unverified-updates`. It turns off MAR signature checks (`update-programs.configure:46-74`), and `SettingUpAnUpdateServer.md` uses it for local hacking only.

A check that the key landed: after the build, `<objdir>/toolkit/mozapps/update/updater/primaryCert.h` holds the bytes of the DER file as a C array. A short script can compare them with `keys/update/release_primary.der`.

### 2.3 Creating a key pair

Generate the keys with OpenSSL on an offline machine. The PEM files are what gets backed up.

```sh
# Signing key (primary slot). Encrypted at rest with a passphrase.
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -aes-256-cbc -out glyph-mar-1.key.pem
# Self-signed certificate. Its dates don't matter (section 2.1), only the key.
openssl req -new -x509 -key glyph-mar-1.key.pem -sha384 -days 36500 \
  -subj "/CN=Glyph MAR signing key 1" -out glyph-mar-1.crt.pem
# DER copy to embed in the updater; this is public and goes in keys/update/
# under the slot names (scripts/keys/new-update-keys.sh writes them).
openssl x509 -in glyph-mar-1.crt.pem -outform DER -out glyph-mar-1.der
openssl x509 -in glyph-mar-1.der -inform DER -noout -fingerprint -sha256
```

Repeat with `glyph-mar-2` for the recovery key, which goes in the secondary slot.

Mozilla's own way generates the key inside an NSS database with `certutil` and exports the DER with `certutil -L -d <db> -n <name> -r > cert.der` (comment at `toolkit/mozapps/update/updater/moz.build:97-99`). The OpenSSL route above gives a plain PEM backup that is easier to keep offline.

### 2.4 Signing a MAR

**With signmar and NSS (Mozilla's tool, and Zen's CI flow).** `signmar` is built with the browser at `<objdir>/dist/bin/signmar` (`modules/libmar/tool/moz.build:23-24`). Its usage is printed by `modules/libmar/tool/mar.c:36`. Run it on a Linux job, where it always uses NSS. NSS's `certutil` and `pk12util` come from Ubuntu's `libnss3-tools`.

```sh
mkdir nssdb && certutil -N -d nssdb --empty-password
openssl pkcs12 -export -inkey glyph-mar-1.key.pem -in glyph-mar-1.crt.pem \
  -name glyph-mar-1 -passin env:KEY_PASS -passout env:P12_PASS -out glyph-mar-1.p12
pk12util -i glyph-mar-1.p12 -d nssdb -W "$P12_PASS"
signmar -d nssdb -n glyph-mar-1 -s unsigned.mar signed.mar
```

**With the Python `mar` tool** ([mozilla-releng/build-mar](https://github.com/mozilla-releng/build-mar), which `MarFiles.md` recommends for manual MAR work). `mar -c out.mar -k key.pem -H <channel> -V <version> <files>` creates and signs a MAR in one step. A 4096-bit key selects SHA-384 and a 2048-bit key selects SHA-1 ([`src/mardor/cli.py`](https://github.com/mozilla-releng/build-mar/blob/master/src/mardor/cli.py), `get_key_from_cmdline`); only the 4096-bit form is accepted by the updater. It can also print a hash for external signing and inject the signature (`--hash sha384`, `--add-signature`), which would let an offline machine or a hardware key sign without the private key ever reaching CI. Not tested yet; S3 should try it as an alternative.

Signing changes the file's size, so write `update.xml` **after** signing. Zen's `update_manifests` step fixes them up after signing for the same reason.

### 2.5 Verifying

| Check | Command | Expected |
|---|---|---|
| Signature with Glyph's key | `signmar -d nssdb -n glyph-mar-1 -v signed.mar` | exit 0 |
| One signature, right algorithm, right channel and version | `mar -T signed.mar` (the in-tree `<objdir>/dist/host/bin/mar -T` prints the signature count, channel and version but not the algorithm; the algorithm check is `signmar -v` passing, since `mar_verify.c:262` only accepts algorithm 2) | 1 signature, product info `glyph-release` / `<version>` |
| Wrong key is rejected | Import the `glyph-mar-2` public certificate into a scratch copy of `nssdb` first (otherwise the command fails only because the name is unknown), (`certutil -A -d nssdb-copy -n glyph-mar-2 -t ",," -i glyph-mar-2.der`), then `signmar -d nssdb-copy -n glyph-mar-2 -v signed.mar` | fails with a verification error |
| End to end | Section 6, steps 9 to 12 | `update.status` shows `succeeded`; bad MARs log `refreshUpdateStatus - status = failed: 19`, `22` or `23` |

## Prior art: how other forks ship an updater

- **Zen** ([zen-browser/desktop](https://github.com/zen-browser/desktop), built with [zen-browser/surfer](https://github.com/zen-browser/surfer)):
  - **Key.** It generates an RSA-4096 key and self-signed certificate with OpenSSL. It stores the PEM base64-encoded in CI secrets, rebuilds an NSS database on CI with `certutil -N` and `pk12util`, and signs each MAR with `signmar -s`, then checks it with `signmar -v` ([`scripts/mar_sign.sh`](https://github.com/zen-browser/desktop/blob/dev/scripts/mar_sign.sh)). `import_cert` copies the public DER over the updater's `.der` files.
  - **Channel.** Its mozconfig sets `--enable-update-channel=<brand>` and exports `MAR_CHANNEL_ID` and `ACCEPTED_MAR_CHANNEL_IDS` ([`mozconfig.ts`](https://github.com/zen-browser/surfer/blob/main/src/constants/mozconfig.ts)).
  - **Update URL.** It rewrites the URL in `build/application.ini.in` to `https://@MOZ_APPUPDATE_HOST@/updates/browser/%BUILD_TARGET%/%CHANNEL%/update.xml` (`setUpdateURLs` in [`branding-patch.ts`](https://github.com/zen-browser/surfer/blob/main/src/commands/patches/branding-patch.ts)). It patches `build/moz.build` to replace `aus5.mozilla.org` with its own host ([`src/build/moz-build.patch`](https://github.com/zen-browser/desktop/blob/dev/src/build/moz-build.patch)).
  - **Feed.** It is static: a GitHub Pages repository with a custom domain, `updates.zen-browser.app` ([zen-browser/updates-server](https://github.com/zen-browser/updates-server)). Its layout is `updates/browser/<BUILD_TARGET>/<channel>/update.xml`, with one copy per target alias (for example both `WINNT_x86_64-msvc` and `WINNT_x86_64-msvc-x64`, and four Darwin aliases). Each file names only the latest complete MAR, and that MAR is a GitHub Release asset. The generator writes complete patches only ([`src/commands/updates/browser.ts`](https://github.com/zen-browser/surfer/blob/main/src/commands/updates/browser.ts)).
  - **Version.** Its live `update.xml` uses Zen's own version as `appVersion` (`1.24.3b`) and Firefox's as `platformVersion` (`160.0.1`).
- **Floorp** ([Floorp-Projects/Floorp-Runtime](https://github.com/Floorp-Projects/Floorp-Runtime)):
  - **Update URL.** Its build script replaces the whole Mozilla URL in `build/application.ini.in` with `https://%NORA_UPDATE_HOST%update.xml`, a single static file with no per-platform path ([`.github/workflows/scripts/setup-floorp.sh`](https://github.com/Floorp-Projects/Floorp-Runtime/blob/nora-0.2.0/.github/workflows/scripts/setup-floorp.sh), lines 160-165).
  - **Feed and version.** Its tooling generates a complete-only `update.xml` and writes Floorp's own version into the version files ([Floorp-Projects/Floorp `tools/src/update.ts`](https://github.com/Floorp-Projects/Floorp/blob/main/tools/src/update.ts)). I didn't confirm how Floorp swaps the MAR certificates; GitHub code search was rate-limited.
- **LibreWolf** ships no built-in updater, which is why it doesn't settle this question for Glyph.

## 3. What Glyph must change

### 3.1 Build options (`build/mozconfig`)

| Option | Why |
|---|---|
| `--enable-updater` (replaces today's `--disable-updater`) | Builds the updater, `update-settings.ini` and the `[AppUpdate]` section. |
| `--enable-update-channel=release` | Release defaults, and the `release_*.der` key slots. Side effects: `MOZ_APP_REMOTINGNAME` becomes the bare app name (`toolkit/moz.configure:3363-3369`), which is "firefox" until branding lands and so collides with stock Firefox; and on 32-bit Windows a release build also builds the stub installer (`browser/moz.configure:27-52`), in addition to the full one. Its download URL comes from branding (`browser/branding/unofficial/branding.nsi:17-19` points at Mozilla), so Glyph branding must supply the stub branding files (`browser/moz.configure:66-74`), and CI must set `USE_STUB_INSTALLER` (`browser/moz.configure:41-45`). Shipping 64-bit only avoids this; that is a choice, not a requirement. |
| `export MAR_CHANNEL_ID=glyph-release` and `export ACCEPTED_MAR_CHANNEL_IDS=glyph-release` | Glyph's own MAR channel. Rejects Mozilla's MARs. |
| `--disable-maintenance-service` (Windows mozconfig only; on other targets configure fails with "not available in this configuration", `python/mozbuild/mozbuild/configure/__init__.py:686-692`) | Unusable without Authenticode signing, and it collides with Firefox's service (section 1.8). |
| `--disable-update-agent` (Windows and macOS mozconfigs only, same reason) | The background task needs the maintenance service, and it turns on Nimbus and a Glean ping (section 1.7). |
| `--disable-default-browser-agent` | Not part of the updater, but it lives in the same configure file and is a scheduled Windows task that reports telemetry. It belongs on S4's list. |
| `--disable-bits-download` (Windows) | Off: one download path, Firefox's own (open question 6, decided 2026-12-07). |
| **Never** `--enable-unverified-updates` | It turns off signature checks. |

### 3.2 Patches and scripts

- **`patches/updater/update-url.patch`.** Change line 55 of `build/application.ini.in` to:
  ```
  URL=https://<feed-host>/update/%CHANNEL%/%BUILD_TARGET%/update.xml
  ```
  Write the host directly instead of using `@MOZ_APPUPDATE_HOST@`; then `build/moz.build` needs no change. This removes `%PRODUCT%`, `%VERSION%`, `%BUILD_ID%`, `%LOCALE%`, `%OS_VERSION%`, `%SYSTEM_CAPABILITIES%` and the distribution fields from the request. A static host doesn't use them, and they describe the user's machine.
- **`scripts/apply-updater-keys.sh`.** Copies Glyph's certificates over the six `.der` files (section 2.2). As built, this is `scripts/updater.sh`, from the six slot-named files in `keys/update/`. It runs after `fetch.sh`, before configure.
- **Why a patch and not the `AppUpdateURL` policy.** The policy also works (`UpdateService.sys.mjs:5507`), and S3 uses it for local testing. But if an administrator or user supplies their own `policies.json` (for example a system-wide one on Linux), Glyph's bundled policy file may be replaced. The URL would then quietly fall back to `aus5.mozilla.org`, Mozilla's server. A baked-in URL has no such failure mode.
- **Branding prefs (M1 branding work).** The unofficial branding points `app.update.url.manual` and `app.update.url.details` at `https://nightly.mozilla.org` (`browser/branding/unofficial/pref/firefox-branding.js:16-19`). Glyph's branding must point them at Glyph's releases page. It also sets `app.update.interval`, `app.update.promptWaitTime` and `app.update.badgeWaitTime`.

### 3.3 Prefs (`settings/glyph.cfg`)

- `app.update.auto`: true by default, matching the decision for a built-in auto-updater. Users can switch to "check but let me choose" in Settings (Firefox's `toolkit/mozapps/update/docs/HowToDisable.md`).
- `app.update.staging.enabled`: keep true.
- `app.update.log`: false in releases, true for S3 debugging.
- Leave `app.update.channel` alone. It comes from the build via `channel-prefs.js`.
- Don't put an update URL in prefs; no pref is read for it (section 1.2).

### 3.4 Network and privacy inventory

| Component | Sends | To | Glyph action |
|---|---|---|---|
| Update check | IP address, user agent, and every URL variable | Feed host | Keep it (DECISIONS.md lists it under Keep). Trim the URL to `%CHANNEL%` and `%BUILD_TARGET%`. |
| MAR download (Firefox's own downloader; BITS is off on Windows) | IP address | GitHub Releases, which redirects to `objects.githubusercontent.com` | Keep. |
| `update` Glean ping and legacy update telemetry (`toolkit/mozapps/update/shared_pings.yaml:11`, `UpdateTelemetry.sys.mjs`) | Update health | Mozilla telemetry | Removed along with all telemetry. S3 confirms nothing goes out. |
| Background update task: `background-update` ping, Nimbus, Remote Settings, Messaging System | Update health, experiment enrolment | Mozilla | `--disable-update-agent` |
| Maintenance service | Nothing over the network, but installs a system service | — | `--disable-maintenance-service` |
| Post-update pages (`actions` and `openURL` in `update.xml`; `startup.homepage_override_url`) | A page load after updating | Whatever URL is set | Don't set them in Glyph's feed. Release notes stay a click away (`detailsURL`). |
| `app.update.url.manual` and `app.update.url.details` | Only opened when the user clicks | Glyph's site | Rebrand them. |
| `force=1`, `mig64=1`, `pin=` query parameters | One bit each, or the pinned version | Feed host | Harmless. Static hosting ignores them. |

## 4. Hosting the feed

### 4.1 Why a static feed works

Mozilla's Balrog is a dynamic server. It reads the URL variables and chooses a response: a partial MAR for your exact version, holding back some users for a staged rollout, refusing old OS versions, stepping through "watershed" versions. The Firefox client needs none of that. It discards anything that isn't newer (section 1.3), so a static file naming the newest complete MAR serves every client correctly.

### 4.2 URL layout

The MAR is too large for a Pages repository, which has a 100 MB per-file limit, so files are split:

- **Feed on GitHub Pages**, in a separate repository (proposed `nich1/glyph-updates`) so that publishing doesn't add commits to the source repository:
  ```
  https://<pages-host>/update/release/Linux_x86_64-gcc3/update.xml
  https://<pages-host>/update/release/WINNT_x86_64-msvc-x64/update.xml
  https://<pages-host>/update/release/WINNT_x86_64-msvc/update.xml     (alias; Zen publishes both)
  https://<pages-host>/update/release/Darwin_aarch64-gcc3/update.xml   (plus the Darwin x86_64 aliases)
  ```
  S3 logs the actual `%BUILD_TARGET%` each platform produces. The value is `OS + "_" + UpdateUtils.ABI` and is printed when `app.update.log` is on. Publish one file for each alias seen.
- **MARs as GitHub Release assets** in the source repository:
  ```
  https://github.com/nich1/glyph-browser/releases/download/v0.0.2/glyph-0.0.2.linux-x86_64.complete.mar
  ```
- **A Releases-only alternative.** `https://github.com/nich1/glyph-browser/releases/latest/download/update-%BUILD_TARGET%.xml` follows the newest non-prerelease release with no Pages site at all. The costs: a second channel (beta) isn't possible, since prereleases are never "latest"; the redirect chain gets longer; and there's a window during release upload when some files are missing.
- **The host is permanent.** Every build bakes in the feed URL. A custom domain (as Zen uses) lets Glyph leave GitHub later without stranding installed users. With a `github.io` address, moving means a release that changes the URL, shipped from the old address.

### 4.3 Publishing a release (for the M4 workflow, not built now)

1. Build every platform. Run `./mach repackage mar` per platform.
2. A separate signing job, the only one holding the key, signs every MAR and verifies it with `signmar -v`.
3. Upload the MARs to the GitHub release.
4. Generate `update.xml` per target from each build's `application.ini` (`BuildID`, `Version`), the signed MAR's size, and the release URL.
5. Commit the `update.xml` files to the Pages repository **last**, after the MAR URLs resolve. Clients never see a feed pointing at a missing file.
6. Rollback: you can't roll back to an older build (clients ignore older versions, and the updater refuses a downgrade). Fix forward with a new, higher version. To stop a bad release spreading, replace the feed with an empty `<updates></updates>`.

### 4.4 Limits

| Limit | Effect |
|---|---|
| No partial MARs in practice | Every update downloads the complete MAR, roughly the size of the installer (tens of MB). With a static feed, partials would need one file per starting build (put `%BUILD_ID%` in the URL), and any build without a file gets a 404, which is a failed check. Skip partials for v1. |
| No staged rollout or throttling | Everyone gets the update at the next check. |
| No OS gating | Balrog uses `%OS_VERSION%` to send `unsupported="true"` to machines a new version drops. A static per-target file can't tell those machines apart. Handle it when Firefox drops an OS. |
| No watersheds | If a future release must be installed before later ones, the static feed can't route only old clients to it. Hold the feed on that release long enough instead. |
| GitHub Pages | Published site up to 1 GB, soft bandwidth limit of 100 GB per month, soft limit of 10 builds per hour; on the Free plan the repository must be public ([GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)). `update.xml` files are tiny. Pages responses are cached about 10 minutes, so a new release appears within minutes. |
| GitHub Releases | Each asset under 2 GiB, up to 1000 assets per release ([About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)). The 500 MB MAR limit in `MarFiles.md` is the tighter one. |
| Trust | The feed is trusted only through HTTPS to GitHub. Someone who controls the feed can withhold updates, but can't install code without a MAR signed by Glyph's key. With a strictly increasing update version per build (open question 1, `patches/updater/030-update-version.patch`), they also can't replay an older or the same signed build: the browser skips it, and the updater's downgrade check (error 23) refuses it. Protect the feed repository with 2FA and branch protection. |

## 5. Key management

- **Two keys from day one.**
  - `glyph-mar-1` is the signing key, in the primary slot. CI uses it.
  - `glyph-mar-2` is the recovery key, in the secondary slot. It never goes near CI.

  Both public certificates go in `keys/update/` (the six updater `.der` files), with their SHA-256 fingerprints in `docs/keys.md`. Private keys never go in the repository: the root `.gitignore` and `scripts/key-guard.py` (the "no private key material" check in `scripts/check.sh`) keep them out. `docs/keys.md` and `scripts/keys/new-update-keys.sh` are the current procedure.
- **Where the signing key lives.**
  - A GitHub Actions secret holds the key as a passphrase-encrypted PKCS#12 file, base64-encoded. A second secret holds the passphrase (`docs/keys.md`, "What CI gets").
  - Both are secrets of the `release` and `nightly` environments, not of the repository: `release` requires the owner's approval, and each environment gives them only to jobs on the refs it allows (`docs/release.md`, section 4). Workflows triggered from forks get no secrets.
  - Only the small signing job reads them; the long build jobs never do.
- **Offline backup.** Keep both private keys, passphrase-encrypted, in at least two offline places, for example an encrypted USB drive plus the owner's password manager. The owner decides where (open question 4).
- **Planned rotation (old key A to new key C, with recovery key B).** Because each MAR carries one signature, and the *installed* updater verifies it (section 1.1), rotation goes through a bridge:
  1. Release N embeds A as primary and C as secondary, and is signed with A. Everyone can install it.
  2. Keep signing with A while N's population grows. Then release M embeds C as primary and B as secondary, and is still signed with A. Clients on N or later accept A (via N's secondary) or C.
  3. From M+1 on, sign with C.

  A client still older than N when signing switches to C fails with error 19. The browser then tells the user to download manually (`InAppUpdateProcess.md`, step 12), which opens `app.update.url.manual`. A long bridge makes that rare.
- **Signing key lost.** Sign the next release with recovery key B, taken from offline storage. That release embeds a new signing key as primary and B as secondary. Installed users notice nothing.
- **Both keys lost.** Installed copies can't update automatically again. Users must reinstall from a download, and the README and release notes need to say so. This is the case the offline backup exists to prevent.
- **Signing key leaked.** An attacker also needs control of the feed or of TLS to the feed host to deliver anything. Ship a release signed with A that drops A from both slots (new primary, B secondary), and push it fast. Installed copies trust A until they take that release.

## 6. Test plan for spike S3

Prerequisite: S1 produces a runnable Linux x64 build. Use **throwaway test keys** made with section 2.3, named `s3-test-1` and `s3-test-2`. Never use the production keys for the spike.

Versioning for the test: build 0.0.1 with `browser/config/version.txt` set to `0.0.1`, and build 0.0.2 with `0.0.2`. This is Zen's model (open question 1). Give each a visible marker: a pref `glyph.s3.build` with the build's version, set in a source file that is packaged into the build, for example a new line in `browser/app/profile/firefox.js` (or in `glyph.cfg` once the settings pipeline installs it). A file dropped into the install folder by hand would not be in the 0.0.2 MAR, and step 10 would fail. The second build can be incremental: change those two files, set `MOZ_BUILD_DATE` to a later timestamp, and run `./mach build` again.

### Linux

| # | Step | How to verify |
|---|---|---|
| 1 | Fetch and patch: `scripts/fetch.sh`, apply `update-url.patch`, copy the test `.der` files into the six slots, apply the mozconfig changes from section 3.1 that apply to Linux (not the two Windows/macOS-only options). | `firefox-src` is not a git repository, so check the patch with `grep -n '^URL=' firefox-src/build/application.ini.in`. `cmp` each slot against `s3-test-1.der` or `s3-test-2.der`. |
| 2 | Build and package 0.0.1: `./mach build && ./mach package`. | The `dist/*.tar.xz` contains `updater`, `update-settings.ini` with `ACCEPTED_MAR_CHANNEL_IDS=glyph-release`, `precomplete`, and an `application.ini` whose `[AppUpdate] URL` is Glyph's. `primaryCert.h` matches `s3-test-1.der` (section 2.2). |
| 3 | Build and package 0.0.2, as above. | Its `application.ini` shows `Version=0.0.2` and a later `BuildID`. |
| 4 | Make the MAR: `./mach repackage mar --input <0.0.2 tarball> --mar <objdir>/dist/host/bin/mar --arch x86_64 --mar-channel-id glyph-release --output glyph-0.0.2.linux-x86_64.complete.mar`. | `mar -T` lists files and the product info `glyph-release` / `0.0.2`, with 0 signatures. |
| 5 | Sign with `signmar` (section 2.4). Also try the Python tool's hash-and-inject path. | `signmar -v` exits 0 (which also means algorithm 2). `mar -T` shows exactly 1 signature. |
| 6 | Write `feed/update/release/Linux_x86_64-gcc3/update.xml` (section 1.3) using 0.0.2's `BuildID` and the **signed** MAR's size. Put the MAR under `feed/`. | `xmllint --noout` passes. The size equals `stat -c %s` of the signed MAR. |
| 7 | Serve it: `python3 -m http.server 8000 --directory feed`. | `curl -sI http://127.0.0.1:8000/update/release/Linux_x86_64-gcc3/update.xml` returns 200. The MAR returns 200 with the right `Content-Length`. |
| 8 | Install 0.0.1: extract the tarball into a user-writable folder, `~/s3/glyph`. Add `distribution/policies.json` with `{"policies": {"AppUpdateURL": "http://127.0.0.1:8000/update/release/%BUILD_TARGET%/update.xml"}}` (`SettingUpAnUpdateServer.md`). Start it with a fresh profile (`-profile ~/s3/p1`) and `app.update.log=true`. | `about:policies` shows `AppUpdateURL`. The About dialog shows 0.0.1. |
| 9 | Check for updates from the About dialog. | The Browser Console logs `getUpdateURL - update URL:` with `Linux_x86_64-gcc3` and `force=1`. The server log shows `GET .../update.xml`, then `GET` for the MAR. The dialog offers "Restart to update". `update.status` in the update directory (find it with the command in `SettingUpAnUpdateServer.md`) reads `applied`. |
| 10 | Restart. | The About dialog shows 0.0.2. `about:support` shows 0.0.2's Build ID. `glyph.s3.build` is `0.0.2`. `last-update.log` ends in success. `update.status` reads `succeeded`, or the update directory is cleaned up. |
| 11 | Check again from 0.0.2. | The log shows `skipping update because the update's application version is not greater` (`UpdateService.sys.mjs:3809-3820`). Nothing is downloaded. |
| 12 | Negative tests, each on a fresh 0.0.1 install: (a) a MAR signed with an unrelated key; (b) an unsigned MAR; (c) a MAR made with `--mar-channel-id firefox-mozilla-release`; (d) a 0.0.0 MAR offered with a higher feed `appVersion`; (e) Mozilla's official 161.0.1 complete MAR. | Sign (c) and (d) with `s3-test-1`, or they fail the signature check with 19 first. `repackage mar` takes the version from the package (`repackaging/mar.py:65`), so make (d) by rewriting an unsigned MAR's product info with the in-tree tool before signing: `<objdir>/dist/host/bin/mar -H glyph-release -V 0.0.0 -i unsigned.mar` (`mar.c:94-97`, `262-277`; a signed MAR can't be refreshed), then sign it with `signmar`. (a), (b) and (e) fail with 19, (c) with 22, (d) with 23. Read the code from the Browser Console line `refreshUpdateStatus - status = failed: N`, the `errorCode` in `updates.xml`, or `updates/last-update.log`: the failed patch directory, and its `update.status`, is deleted on fallback (`UpdateService.sys.mjs:1528-1545`). In every case the install stays at 0.0.1 and starts normally. |
| 13 | Swap the recovery key in: sign the 0.0.2 MAR with `s3-test-2` (secondary slot) and update a fresh 0.0.1. | Succeeds. This proves recovery from a lost signing key. |
| 14 | Check the trimmed URL: remove the policy so the baked-in URL is used, and read the `getUpdateURL - update URL:` line in the Browser Console (an `/etc/hosts` redirect would need an HTTPS server with a trusted test certificate, since the baked-in URL is `https://`). | The request path has only channel and target. The logged URL has no locale, OS version, CPU or RAM. |
| 15 | Real hosting: put `update.xml` on a test Pages site and the MAR on a draft or prerelease GitHub Release, then repeat steps 8 to 10 against them. | The update succeeds through GitHub's redirect to its release-asset host. |
| 16 | Privacy check during steps 9 and 10: run with a proxy or `ss -tp` / Wireshark. | The only connections are to the feed host and the MAR host. Nothing goes to `*.mozilla.org` or `*.mozilla.com` for updates or telemetry. |
| 17 | Side effects of the version scheme on 0.0.2: user agent, add-on install from addons.mozilla.org, `about:support` Gecko version. | The UA still says `Firefox/161.0`, uBlock Origin installs and updates, and the platform version is 161.0.1. If any of these break, fall back to `appVersion` = the Firefox version and record the result under open question 1. |

### Windows

Repeat steps 1 to 12 with the Windows build from S1, with these differences:

| # | Step | How to verify |
|---|---|---|
| W1 | Build with `--disable-maintenance-service --disable-update-agent`. | No `maintenanceservice*.exe` in `dist/bin` or the installer. |
| W2 | Per-user install: unpack into `%LOCALAPPDATA%\Glyph-s3` and update 0.0.1 to 0.0.2 as in steps 8 to 10. | No UAC prompt. The About dialog shows 0.0.2. |
| W3 | Program Files install: install 0.0.1 under `C:\Program Files\Glyph-s3` and update. | A UAC prompt appears at restart. After you accept, the version is 0.0.2. If you decline, the version stays 0.0.1 and the browser offers the update again. |
| W4 | BITS: leave `app.update.BITS.enabled` on and serve from the GitHub Release (step 15). | The Browser Console shows the BITS downloader in use, and the redirect is followed. Repeat with the pref off. |
| W5 | Coexistence with Firefox: run W2 and W3 on a machine with stock Firefox installed. | `sc query MozillaMaintenance` shows only Firefox's service, unchanged. Firefox's update directory and profiles are untouched. |
| W6 | Record the actual `%BUILD_TARGET%` from the log. | It is listed in section 4.2. |

**S3 is done when** steps 9 to 13 pass on Linux and W2 and W3 pass on Windows, with the results written into a "Results" section at the end of this document.

## 7. Open questions for the owner

1. **Version scheme.** What is `appVersion`?
   - (a) Glyph's own version (`0.0.2`), with Firefox's in `platformVersion`. This is Zen's model. Every release has a higher version, so the updater blocks replays of older builds.
   - (b) Firefox's version (`161.0.1`), with releases told apart only by `buildID`. Any different build ID of the same version is accepted, older ones included, which leaves a replay gap.
   - (c) Firefox's version plus a fourth part (`161.0.1.2`).

   Decided 2026-12-07: (c), for the MAR and the feed only, with the build number as the fourth part; the in-browser version stays Firefox's (DECISIONS.md, Versions and Updates; `patches/updater/030-update-version.patch`).

   Step 17 tests (a) for side effects.
2. **Feed host.** A separate Pages repository (`glyph-updates`), a `gh-pages` branch, or Releases-only `latest/download`? And a custom domain, which matters because the URL is permanent in every build?
3. **Channels.** Only `glyph-release` for v1, or also a beta channel? The MAR channel name is hard to change later without a bridge release.
4. **Key custody.** Where the offline copies of both keys live, who else (if anyone) holds a copy, and whether the `release` environment should require your approval for every release. That conflicts a little with "security releases within days, through automation".
5. **Windows install location.** With the maintenance service off, Program Files installs show a UAC prompt on every update. Should the installer default to a per-user install (`%LOCALAPPDATA%`, as Chrome does) so updates are silent?
6. **BITS.** Keep BITS downloads on Windows (the default; no extra data, but a system service does the download) or turn them off for one simpler download path? Decided 2026-12-07: off (`build/mozconfig.win64`).
7. **Partial MARs.** Agree to ship complete MARs only for v1?
8. **Linux packaging.** The updater fits the tarball only. If Glyph ships Flatpak, AppImage or distro packages, those turn the updater off (the `DisableAppUpdate` policy) and update through their own channel. Which formats ship? Answered 2026-12-19: a Flatpak bundle, with the updater off (docs/release.md, section 1.8).
9. **Check interval and prompting.** Should `app.update.interval` be 6 h, like official Firefox? Silent download and install on restart (Firefox's default), or ask first?
10. **macOS (outside S3).** Unsigned builds plus the updater are untested. An in-place update may trigger Gatekeeper's approval again. Elevated updates check Mozilla's Apple team ID (`update-programs.configure:86-111`), so they need `--enable-mac-elevated-updates-with-generic-certs` or no elevation. Defer the macOS updater until code signing?
11. **Losing both keys.** Is "users reinstall manually" an acceptable worst case, given the two-key backup plan?
