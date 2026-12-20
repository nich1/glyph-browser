---
name: merge
description: Merge a pull request the owner has allowed to be merged, and record what went wrong in it in the factory ledger. Use only when the owner has said pull requests may be merged.
---

# Merge a pull request

Merging is the owner's call (`AGENTS.md`, "Merging"). This procedure is for a
session the owner has allowed to merge. It is also where the factory learns:
every problem the pull request had goes in its own ledger file,
`docs/ledger/<n>.md`, first (`docs/ledger.md`, "Where rows go").

1. **Check it is ready.** An independent verifier passed it (no open *wrong
   behaviour* findings), every check is green on the head commit
   (`gh pr checks <n>`), except the macOS ones, which do not gate a merge:
   `Build (macOS)` (its `build (macos-arm64)` and `build (macos-x86_64)`
   jobs and `smoke test (macos-x86_64 on Intel)`), `Preflight / configure
   (macos)` and `configure (macos-x86_64)`, and `macOS runtime test` (its
   `pick macOS build`, `runtime (macos-arm64)` and `runtime (macos-x86_64)` jobs) (owner,
   2026-12-09: GitHub's macOS runners often take hours to start; the macOS
   build still runs on `main` after the merge), and it does not conflict with `main`.
   *Check:* the verifier's verdict and the green checks are for the same
   head commit. A push after the verdict needs the changed part verified
   again, except a commit that only writes its ledger file (step 4).

2. **List what went wrong in it.** Every verifier finding that was fixed,
   every CI failure that needed another push, every merge conflict, and
   anything the owner corrected. Read the pull request's commits and checks
   (`gh pr view <n> --comments`, `gh run list --branch <branch>`), not memory.
   *Check:* each row has evidence you looked at, not remembered: the commit,
   the run, or `git merge-tree` showing the conflict. A pull request with
   retries has rows; one that went straight through has none, and that is
   fine.

3. **Write the rows** in `docs/ledger/<n>.md`, `<n>` being the pull
   request's number: the header and separator copied from any file there,
   then one row per problem, each with `#<n>` in its PR column, following
   the columns in `docs/ledger.md`. If the branch already has a file named
   after itself (`docs/ledger/<branch with / as ->.md`), rename it with
   `git mv` to `<n>.md` and write `#<n>` for `new`. Write nothing in any
   other file of `docs/ledger/` or in `docs/ledger.md`. Reuse an existing
   pattern when the mistake is the same kind (`scripts/ledger.py stats`
   lists them). When a pattern comes back, name a process fix in the newest
   row, and make that fix in its own pull request if this one does not
   already contain it.
   *Check:* `scripts/check.sh` passes, including the ledger check, and
   `scripts/ledger.py fixes` lists only fixes still in flight that you know
   about (it reports every process fix whose pull request is not merged).

4. **Commit the rows to the pull request's branch** (`docs: record #<n> in
   the factory ledger`) and push. The docs-only change does not start a
   build. Never rebase or force-push. A commit that only writes the pull
   request's own ledger file needs no new verdict; any other push after the
   verdict does (step 1).
   *Check:* the checks on the new head are green (macOS ones aside, step 1).

5. **Retarget anything stacked on it.** `gh pr list --base <branch>` lists
   pull requests whose base is this one's branch. Change each to `main`
   (`gh pr edit <m> --base main`) first: deleting the branch on merge closes
   them, and a closed pull request with a deleted base cannot be reopened.
   *Check:* `gh pr list --base <branch>` prints nothing.

6. **Merge:** `gh pr merge <n> --squash --delete-branch`.
   *Check:* `gh pr view <n> --json state` says `MERGED`.

## When a step fails

| Situation | Do this |
|---|---|
| The pull request conflicts with `main` | Merge `main` into the branch, resolve, push, and add a `shared-hot-file` row if the conflict came from parallel work. A resolution that changed more than the conflicting lines needs a new verdict |
| A check failed and was fixed by rerunning | Still a row: a flaky check is a problem. Pattern names what flaked |
| Two pull requests are being merged together | Each writes only its own `docs/ledger/<n>.md`, so their rows cannot conflict |
| The branch adds rows to `docs/ledger.md` (opened before the ledger was split) | Merge `main` in, take `main`'s `docs/ledger.md`, and move the branch's rows to `docs/ledger/<n>.md` |
| You cannot tell where a problem could have been caught first | Put where it was caught in both columns. Guessing earlier hides nothing useful |
