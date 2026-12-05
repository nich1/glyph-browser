# Factory ledger

One row for every problem found in a pull request after its author called it
done: a verifier finding, a CI failure that needed another push, a merge
conflict, something found after merging. The ledger turns them into process
fixes and shows whether the factory is getting better.

Whoever merges a pull request adds its rows before merging (the `merge`
skill). `scripts/ledger.py stats` summarises the table; `scripts/check.sh`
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
| PR | `#n`, the pull request it was found in |
| Pattern | kebab-case name for the kind of mistake |
| What went wrong | One sentence a later reader understands without the session |
| Caught by | Where it was found: `check`, `preflight`, `verifier`, `ci-build`, `merge-conflict`, `owner`, `after-merge` |
| Earliest | The earliest of those that could have found it, the same words. Where it was caught minus where it could have been caught is the cost |
| Class | `wrong`, `unguarded`, `observation` (the verifier's classes), or `friction` for process problems such as conflicts |
| Process fix | What stops it coming back, with the pull request that adds it, or `none` |

## Entries

| Date | PR | Pattern | What went wrong | Caught by | Earliest | Class | Process fix |
|---|---|---|---|---|---|---|---|
| 2026-12-05 | #13 | main-builds-cancelled | `cancel-in-progress: true` let each merge cancel the running Linux build on main, so after a few merges main had no build | after-merge | check | wrong | none |
| 2026-12-05 | #18 | main-builds-cancelled | The Windows workflow from #2 copied the old concurrency setting, so Windows builds on main were cancelled the same way | after-merge | check | wrong | `scripts/check.sh` checks every build workflow for the same `cancel-in-progress`, `paths-ignore` and `persist-credentials` (#20) |
| 2026-12-05 | #2 | glob-matches-many | The smoke test's `firefox-*.zip` also matched `firefox-*.win64.xpt_artifacts.zip`, failing only after a 1h38m build | ci-build | check | wrong | `scripts/ci/one-file.sh` fails when a glob does not match exactly one file (#20) |
| 2026-12-05 | #15 | untrusted-artifact | `compat.yml` could have tested build artifacts from a pull request from a fork | verifier | check | unguarded | zizmor runs on every workflow in CI (#20) |
| 2026-12-05 | #15 | http-error-counted-loaded | The compat test counted a page that answered with HTTP 400 or above as loaded | verifier | verifier | wrong | none |
| 2026-12-05 | #16 | shared-hot-file | Parallel tracks conflicted in `docs/map.md`, `scripts/apply.sh` and `scripts/check-package.py`, each needing a manual merge | merge-conflict | merge-conflict | friction | none |
| 2026-12-05 | #2 | shared-hot-file | The same three files conflicted again when the Windows build merged | merge-conflict | merge-conflict | friction | `apply.sh` and `check-package.py` split into one file per feature (#21) |
| 2026-12-05 | #20 | wrong-comment | The reason given for zizmor's `dangerous-triggers` exception in `compat.yml` described the wrong trigger | verifier | verifier | observation | none |
