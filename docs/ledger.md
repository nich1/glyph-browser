# Factory ledger

One row for every problem found in a pull request after its author called it
done: a verifier finding, a CI failure that needed another push, a merge
conflict, something found after merging. The ledger turns them into process
fixes and shows whether the factory is getting better.

The rows live in `docs/ledger/`, one file per pull request, so pull requests
running in parallel never edit the same file. This page explains them and
holds no rows. `scripts/ledger.py stats` summarises all the files, `fixes`
lists process fixes whose pull request has not merged, and `scripts/check.sh`
checks them (the check "the factory ledger (docs/ledger/) is well formed and
repeats have a process fix").

## Where rows go

Whoever merges a pull request writes its rows before merging (the `merge`
skill), in `docs/ledger/<n>.md`, where `<n>` is the pull request's number:
`docs/ledger/57.md` for #57. Never add rows to another pull request's file or
to this page.

- **The file** is only the table: the header and `|---|` separator copied
  from any other file in `docs/ledger/`, then the rows, appended in the order
  they were found. No title, no text, no blank line inside it. A pull request
  that went straight through has no file.
- **Every row's PR column** is `#<n>`, the number in the file's name.
- **Before the pull request exists** (rows written while a task is still on
  its branch), name the file after the branch with `/` written as `-`
  (`fix/foo-bar` becomes `docs/ledger/fix-foo-bar.md`) and write the word
  `new` in each row's PR column. Once the pull request is open, rename the
  file to `<n>.md` (`git mv`) and write `#<n>` for `new`. `scripts/check.sh`
  accepts a branch-named file on your machine and fails it on GitHub Actions,
  where checks only run for a pull request that exists or for `main`.
- **A problem with no pull request of its own** (found after merging) goes in
  the file of the pull request that fixes it, as the PR column says. Every
  row moved from the old single table had a pull request number, so no other
  file exists.

## The rule

Each row has a **pattern**: a short kebab-case name for the kind of mistake,
reused whenever the same kind comes back. Use an existing pattern if one fits
(`scripts/ledger.py stats` lists them all).

When a pattern appears a **second time**, the newest row for it must name a
process fix, as high on the trust ladder as it fits (`AGENTS.md`, "When
something goes wrong"): a check in `scripts/check.sh` or CI, then a script, a
skill step, a role line, and last an `AGENTS.md` rule. `scripts/check.sh`
fails if it names none.

**Newest** is the row with the latest date; on the same date, the one with
the highest pull request number (a `new` row counts as higher than any
number); in the same pull request, the later line in its file. The order the
files are read in never matters.

## Columns

| Column | What goes in it |
|---|---|
| Date | When it was found, `YYYY-MM-DD` |
| PR | `#n`: the pull request it was found in; for a problem found after merging, the one that fixed it. It is the number in the file's name, or the word `new` in a file still named after its branch |
| Pattern | kebab-case name for the kind of mistake |
| What went wrong | One sentence a later reader understands without the session |
| Caught by | Where it was found: `check`, `preflight`, `verifier`, `ci-build`, `merge-conflict`, `owner`, `after-merge` |
| Earliest | The earliest of those that could have found it, the same words. Where it was caught minus where it could have been caught is the cost |
| Class | `wrong`, `unguarded`, `observation` (the verifier's classes), or `friction` for process problems such as conflicts |
| Process fix | What stops it coming back, naming the pull request that adds it (`#n`), or the bare word none. A fix counts once that pull request merges |
