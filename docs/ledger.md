# Factory ledger

One row for every problem found in a pull request after its author called it
done: a verifier finding, a CI failure that needed another push, a merge
conflict, something found after merging. The ledger turns them into process
fixes and shows whether the factory is getting better.

Whoever merges a pull request adds its rows before merging (the `merge`
skill). `scripts/ledger.py stats` summarises the table, `fixes` lists
process fixes whose pull request has not merged, and `scripts/check.sh`
checks it.

## The rule

Each row has a **pattern**: a short kebab-case name for the kind of mistake,
reused whenever the same kind comes back. Use an existing pattern if one fits.

When a pattern appears a **second time**, the newest row for it must name a
process fix, as high on the trust ladder as it fits (`AGENTS.md`, "When
something goes wrong"): a check in `scripts/check.sh` or CI, then a script, a
skill step, a role line, and last an `AGENTS.md` rule. `scripts/check.sh`
fails if it names none.

## Columns

| Column | What goes in it |
|---|---|
| Date | When it was found, `YYYY-MM-DD` |
| PR | `#n`: the pull request it was found in; for a problem found after merging, the one that fixed it |
| Pattern | kebab-case name for the kind of mistake |
| What went wrong | One sentence a later reader understands without the session |
| Caught by | Where it was found: `check`, `preflight`, `verifier`, `ci-build`, `merge-conflict`, `owner`, `after-merge` |
| Earliest | The earliest of those that could have found it, the same words. Where it was caught minus where it could have been caught is the cost |
| Class | `wrong`, `unguarded`, `observation` (the verifier's classes), or `friction` for process problems such as conflicts |
| Process fix | What stops it coming back, naming the pull request that adds it (`#n`), or the bare word none. A fix counts once that pull request merges |

## Entries

| Date | PR | Pattern | What went wrong | Caught by | Earliest | Class | Process fix |
|---|---|---|---|---|---|---|---|
| 2026-12-05 | #13 | main-builds-cancelled | `cancel-in-progress: true` let each merge cancel the running Linux build on main, so after a few merges main had no build | after-merge | check | wrong | none |
| 2026-12-05 | #18 | main-builds-cancelled | The Windows workflow from #2 copied the old concurrency setting, so Windows builds on main were cancelled the same way | after-merge | check | wrong | `scripts/check.sh` checks every build workflow for the same `cancel-in-progress`, `paths-ignore` and `persist-credentials` (#20) |
| 2026-12-05 | #2 | glob-matches-many | The smoke test's `firefox-*.zip` also matched `firefox-*.win64.xpt_artifacts.zip`, failing only after a two-hour build (run 47506387313) | ci-build | check | wrong | `scripts/ci/one-file.sh` fails when a glob does not match exactly one file (#20) |
| 2026-12-05 | #15 | untrusted-artifact | `compat.yml` could have tested build artifacts from a pull request from a fork | verifier | check | unguarded | zizmor runs on every workflow in CI (#20) |
| 2026-12-05 | #15 | http-error-counted-loaded | The compat test counted a page that answered with HTTP 400 or above as loaded | verifier | verifier | wrong | none |
| 2026-12-05 | #13 | shared-hot-file | `docs/map.md` conflicted with main and needed a manual merge (cb369c8) | merge-conflict | merge-conflict | friction | none |
| 2026-12-05 | #15 | shared-hot-file | `docs/map.md` conflicted with main twice (ebbf0ae, a50d3ac) | merge-conflict | merge-conflict | friction | none |
| 2026-12-05 | #16 | shared-hot-file | `docs/map.md`, `scripts/apply.sh` and `scripts/check-package.py` conflicted with parallel tracks and needed a manual merge (23f0ce6) | merge-conflict | merge-conflict | friction | `apply.sh` and `check-package.py` split into one file per feature (#21); `docs/map.md` still needs a fix (one row file per area, or rows only for top-level folders) |
| 2026-12-05 | #20 | wrong-comment | The reason given for zizmor's `dangerous-triggers` exception in `compat.yml` described the wrong trigger | verifier | verifier | observation | none |
| 2026-12-05 | #25 | ledger-row-unverified | A seed row said #2 conflicted in three shared files; #2 touched none of them and merged cleanly. The row was written from memory | verifier | verifier | wrong | The `merge` skill's step 2 asks for the evidence (commit, run, `git merge-tree`) behind each row (#25) |
| 2026-12-05 | #25 | validator-accepts-bad-input | `ledger.py check` passed a ledger with no separator line, an indented row, a fix written `` `none` ``, a fix naming no pull request, an impossible date, or Earliest later than Caught by | verifier | check | unguarded | none |
| 2026-12-05 | #25 | validator-accepts-bad-input | The first fixes loosened the date check (`20261205` passed) and still skipped rows without a leading pipe and empty fixes | verifier | check | wrong | `ledger.py selftest` runs every bad ledger the check once missed, from `scripts/check.sh` (#25) |
| 2026-12-05 | #24 | doc-command-unrun | The manual checklist said to run `glyph --ProfileManager`; the executable is still `firefox` | verifier | verifier | wrong | none |
| 2026-12-05 | #24 | citation-unchecked-condition | The checklist named the Google Docs intervention as the fix for broken menus; on 161 it only applies when a preference that defaults to true is false | verifier | verifier | observation | none |
| 2026-12-05 | #24 | stale-map | `docs/map.md` did not mention the new `MANUAL.md` and `site-interventions.md`; `check_map` only checks top-level folders | verifier | check | observation | none |
| 2026-12-05 | #25 | validator-accepts-bad-input | The selftest covered only past misses: removing 12 other guards in `ledger.py` (PR, stage, class, cell count, header, separator, newest-by-date, escaped pipes and more) still passed it | verifier | check | unguarded | every guard in `ledger.py` has its own selftest case that expects its own message, and removing any one fails the selftest (#25) |
| 2026-12-05 | #25 | shared-hot-file | `docs/map.md` conflicted with main again when #24 landed: both added a file to the `docs/` row (merge-tree of a85be56 and fb6ea6c) | merge-conflict | merge-conflict | friction | map rows describe folders and their entry points, not every file, so adding a file no longer edits the map (#32, reopening #28) |
| 2026-12-05 | #28 | stale-map | The rewritten `.github/` row said `build-*.yml` build each platform; there is no macOS build on main | verifier | verifier | wrong | rows no longer list files, so a new file cannot leave the map stale (the #24 case), and every backticked path in a row must exist (#32, reopening #28); a wrong claim about what a file does still needs the verifier |
| 2026-12-05 | #28 | validator-accepts-bad-input | The new row-length check skipped rows it could not match (no space before a pipe, a trailing space, a missing column), so a long row passed | verifier | check | unguarded | the `verify` skill's step 1 makes every new or changed check be fed malformed input it should reject (#32, reopening #28) |
| 2026-12-05 | #28 | stacked-pr-closed | #28 was stacked on #25's branch; merging #25 with `--delete-branch` deleted that branch and GitHub closed #28 instead of retargeting it, so it had to be reopened as #32 | after-merge | after-merge | friction | the `merge` skill retargets pull requests stacked on the branch to `main` before merging (#32) |
| 2026-12-05 | #23 | validator-accepts-bad-input | The upstream trial passed a pref that survived only in tests and a policy sub-key the new schema had dropped | verifier | check | unguarded | the `verify` skill's step 1 makes every new or changed check be fed malformed input it should reject (#32, reopening #28) |
| 2026-12-05 | #23 | validator-accepts-bad-input | After the first fixes, schema keywords the walker ignored, prefs found only in comments, and pref lines it could not parse still passed; there was no selftest | verifier | check | unguarded | `try-checks.py selftest`, run by `scripts/check.sh`, with one case per guard; removing any of 39 guards fails it (#23) |
| 2026-12-05 | #23 | check-wrong-stage | The anchor check ran on the unpatched tree, while `apply.sh` looks for the anchors after the patches | verifier | verifier | unguarded | none |
| 2026-12-05 | #23 | workflow-input-echo | An invalid version input was echoed into a `::error::` workflow command; zizmor did not flag it | verifier | verifier | unguarded | none |
| 2026-12-05 | #31 | workflow-outside-drift-check | `test-windows.yml` and `compat.yml` fall outside `scripts/check.sh` check 9, so nothing enforces their `cancel-in-progress` and `persist-credentials` | verifier | check | unguarded | none |
| 2026-12-05 | #31 | stale-comment | A comment written for a temporary pull-request test path stayed after the test was removed | verifier | verifier | observation | none |
| 2026-12-05 | #33 | noisy-signal | The compatibility test counted a site's Report-Only CSP warnings, which block nothing, as console errors, so Wikipedia showed 250 errors on Windows and 0 on Linux and sent us investigating (Windows runtime run 47545323025, compat run 47552424657) | owner | verifier | observation | none |
| 2026-12-05 | #33 | crlf-from-windows-edit | Python's write_text on Windows wrote CRLF into tests/compat/run.py; check 1 caught it, but the push was chained with ; after check.sh and went out anyway (git normalized the commit to LF) | check | check | friction | none |
| 2026-12-05 | #33 | stale-doc | `tests/compat/README.md` still said every error-level console message is counted after the count began leaving out report-only CSP | verifier | verifier | observation | none |
| 2026-12-05 | #33 | untested-wiring | Replacing the line in `visit()` that stores the console summary with `pass` still passed every unit test: the run-loop tests never read the console fields | verifier | check | unguarded | the fake-browser run test asserts the console fields `visit()` stores (#33) |
| 2026-12-05 | #33 | citation-unchecked-condition | The `report_only` docstring said `CSP_tooManyReports` is logged once; the flag that stops repeats resets every 2 s window (`nsCSPContext.cpp:1232`) | verifier | verifier | observation | AGENTS.md: claims about Firefox's behaviour are checked against the conditions around the cited lines (#33) |
| 2026-12-05 | #34 | upstream-feature-unaudited | The new Windows installer shipped Firefox's install ping to incoming.telemetry.mozilla.org (`installer.nsi:860-863`, `telemetry.nsh:48-53`) and the uninstaller its uninstall ping (`uninstaller.nsi:330-402`); nobody grepped the installer for network calls before shipping it | verifier | verifier | wrong | the `verify` skill's self-check audits a newly shipped Firefox component for network calls and Firefox's names before the pull request opens, and `scripts/try-checks.py pings` fails the Windows build and the upstream trial on installer ping code (#34) |
| 2026-12-05 | #34 | partial-rename | The installer was renamed to Glyph, but the uninstaller still wrote `HKCU Software\Mozilla\Firefox Uninstalled-<channel>` (`uninstaller.nsi:744`), read by `ReinstallCheck.sys.mjs:30-39`, while the pull request said nothing wrote Firefox's key | verifier | verifier | wrong | the same `verify` self-check greps a newly shipped component for Firefox's names and keys (#34); the remaining mismatches are in issue 35 |
| 2026-12-05 | #34 | parallel-check-not-extended | `apply.sh` began relying on two lines of `firefox.exe.manifest`, but `scripts/try-checks.py anchors` (#23), which checks each new Firefox release for the lines apply.sh relies on, was not extended to them | verifier | verifier | unguarded | none |
| 2026-12-05 | #34 | untested-wiring | Nothing checked that `glyph.exe` embeds the `glyph.exe.manifest` that `apply.sh` writes; without it Windows starts the browser with no app manifest and no check fails | verifier | verifier | unguarded | the `verify` skill's self-check has generated files read back from the built package or binary by CI, as `build-windows.yml` now greps `glyph.exe` for its manifest (#34) |
| 2026-12-05 | #34 | pr-head-vs-merge-sha | For a pull request's build, `test-windows.yml` compared the package with settings from the pull request's head, but the build had checked out the merge with main | verifier | verifier | observation | `build-windows.yml` uploads the settings it built with and `test-windows.yml` compares with those (#34) |
| 2026-12-05 | #34 | tool-output-assumed | `check-installer.py` expected `Folder =` lines in 7-Zip's `l -slt` listing; 7-Zip 26 prints none for 7z archives, so the check found no files and failed after a two-hour build (run 47556612660). Its test used a fake 7-Zip written from memory | ci-build | check | wrong | none |
| 2026-12-05 | #34 | brief-wrong-premise | The brief called the up-scratch Firefox tree clean, but main's patches were already applied to it, so new patches checked against it were checked against the wrong base; found when they would not apply | check | check | friction | none |
| 2026-12-05 | #36 | partial-rename | After #34 merged, the Windows installer's Properties still said Firefox and Mozilla: its prebuilt 7-Zip self-extractor (`other-licenses/7zstub/firefox/7zSD.Win32.sfx`) carries its own version strings, which no patch reaches and no check read | after-merge | ci-build | wrong | `check-installer.py` reads the finished installer's version strings and fails on Firefox or Mozilla, and `apply-fixups.py` renames them (#36) |
| 2026-12-05 | #36 | validator-accepts-bad-input | `winversion.py`'s selftest missed 9 of 19 guards the verifier removed, among them the duplicate-key check `check-installer.py` relies on, the resource-relative padding and the case-insensitive name match; the PR was written by the orchestrator, which skipped the `verify` skill's self-checks | verifier | check | unguarded | `winversion.py selftest` removes each `raise VersionError` in turn and fails if its own selftest still passes, run by `scripts/check.sh` (#36) |
| 2026-12-05 | #36 | fingerprint-input-missing | `apply-fixups.py` began importing `scripts/winversion.py`, but `apply.sh`'s repeat-run fingerprint did not list it, so a changed rename would be skipped as "nothing to do" | verifier | check | wrong | none |
| 2026-12-05 | #38 | new-background-connection | New tab default tiles without a bundled icon (x.com, ground.news) would make Firefox load those sites in a hidden browser to screenshot them, a connection no decision allows | verifier | verifier | wrong | none |
| 2026-12-05 | #38 | citation-unchecked-condition | DEFAULTS.md said Firefox's remote top-sites list has no search shortcuts; it flags Baidu for China. The claim came from a filtered read of the file | verifier | verifier | observation | `AGENTS.md`'s rule on claims about Firefox adds that a claim about a data file is checked against every entry (#38) |
| 2026-12-06 | #41 | exec-bit-missing | `scripts/winicon.py` starts with `#!` but was committed without its executable bit; `scripts/check.sh` had been run before the file was staged, when check 10 could not see it | verifier | check | wrong | none |
| 2026-12-06 | #44 | startup-ordering-assumed | The patch looked up the default theme when the add-on database was ready, but on a new profile Dark is installed later (final-ui-startup), so the first session could still restore the System theme | verifier | verifier | unguarded | none |
| 2026-12-06 | #46 | claim-wrong-source | The PR body said `scripts/check.sh` confirms the bookmarks pref has a Firefox default; check.sh runs only `try-checks.py selftest`, and the settings check runs in the try workflow | verifier | verifier | wrong | none |
| 2026-12-06 | #51 | claim-wrong-source | The README described decided-but-unbuilt behaviour as current: updates from Glyph's feed (the build has `--disable-updater`), OpenH264 and push connecting only when needed, and a nightly that was not yet published | verifier | verifier | wrong | verify self-check "Say what the build does, not what was decided" (#51) |
| 2026-12-06 | #51 | claim-overstated | The README said nothing checks a downloaded file; on Windows Firefox marks saved files so SmartScreen and Defender can check them (`DownloadIntegration.sys.mjs:699-711`) | verifier | verifier | unguarded | none |
| 2026-12-06 | #51 | unmeasured-number | "About 40 GB" of build disk was carried over from the old README though `docs/BUILDING.md` said it was never measured | verifier | verifier | unguarded | none |
| 2026-12-06 | #54 | claim-overstated | The Strict design said an excepted site gets no fingerprinting protection at all; window rounding and letterboxing still apply, and the canvas permission is a second per-site exception | verifier | verifier | observation | verify self-check "An absolute needs a search for exceptions" (#54) |
| 2026-12-06 | #61 | claim-wrong-source | The release design said #57 sets `GLYPH_UPDATE_CHANNEL=nightly` for main's builds; #57's `scripts/updater.sh` defaults to `release`, and the nightly default is a later plan step | verifier | verifier | wrong | none |
| 2026-12-06 | #61 | claim-wrong-source | The release design said #57 writes the channel into `channel-prefs.js` for every build; it does so only for the nightly channel, and a release build gets its channel from `--enable-update-channel=release` | verifier | verifier | wrong | none |
| 2026-12-06 | #61 | claim-wrong-source | The release design said `scripts/check.sh` runs zizmor and that actions are SHA-pinned; zizmor runs in `checks.yml`, and `.github/zizmor.yml` lets `actions/*` stay on tags | verifier | verifier | wrong | verify self-check "Say what the build does, not what was decided" (#51), applied to other PRs' code |
| 2026-12-06 | #61 | claim-overstated | The release design said the signing job runs nothing downloaded except `signmar`; it also needs the host `mar` tool and `certutil`/`pk12util` from `libnss3-tools` | verifier | verifier | wrong | verify self-check "An absolute needs a search for exceptions" (#54) |
| 2026-12-06 | #61 | unmeasured-number | The release design gave build and release durations ("about two hours", "about three hours", "about 10 hours") without measured runs | verifier | verifier | unguarded | verify self-check on numbers, extended to comments and carried-over numbers (#4) |
| 2026-12-06 | #61 | stale-doc | The release design's `./mach repackage mar` command dropped `--output`, which the updater spike's command has | verifier | verifier | wrong | none |
| 2026-12-06 | #61 | stale-doc | The release design said #57 reads `primary.der` and `secondary.der`; #57 is being changed to consume #55's six slot-named files | verifier | verifier | observation | verify self-check "Grep the docs for what you changed" (#55) |
