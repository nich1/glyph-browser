---
name: merge
description: Merge a pull request the owner has allowed to be merged, and record what went wrong in it in the factory ledger. Use only when the owner has said pull requests may be merged.
---

# Merge a pull request

Merging is the owner's call (`AGENTS.md`, "Merging"). This procedure is for a
session the owner has allowed to merge. It is also where the factory learns:
every problem the pull request had goes in `docs/ledger.md` first.

1. **Check it is ready.** An independent verifier passed it (no open *wrong
   behaviour* findings), every check is green on the head commit
   (`gh pr checks <n>`), and it does not conflict with `main`.
   *Check:* the verifier's verdict and the green checks are for the same
   head commit. A push after the verdict needs the changed part verified
   again, except a commit that only adds ledger rows (step 4).

2. **List what went wrong in it.** Every verifier finding that was fixed,
   every CI failure that needed another push, every merge conflict, and
   anything the owner corrected. Read the pull request's commits and checks
   (`gh pr view <n> --comments`, `gh run list --branch <branch>`), not memory.
   *Check:* each row has evidence you looked at, not remembered: the commit,
   the run, or `git merge-tree` showing the conflict. A pull request with
   retries has rows; one that went straight through has none, and that is
   fine.

3. **Write the rows** in `docs/ledger.md`, following its columns. Reuse an
   existing pattern when the mistake is the same kind. When a pattern comes
   back, name a process fix in the newest row, and make that fix in its own
   pull request if this one does not already contain it.
   *Check:* `scripts/check.sh` passes, including the ledger check, and
   `scripts/ledger.py fixes` lists only fixes still in flight that you know
   about (it reports every process fix whose pull request is not merged).

4. **Commit the rows to the pull request's branch** (`docs: record #<n> in
   the factory ledger`) and push. The docs-only change does not start a
   build. Never rebase or force-push. A commit that only adds ledger rows
   needs no new verdict; any other push after the verdict does (step 1).
   *Check:* the checks on the new head are green.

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
| Two pull requests are being merged together | Rows go in each one's own branch; resolve the ledger conflict by keeping both sets of rows |
| You cannot tell where a problem could have been caught first | Put where it was caught in both columns. Guessing earlier hides nothing useful |
