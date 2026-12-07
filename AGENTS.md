# Working on Glyph

Glyph is a privacy browser built on Firefox: no telemetry, uBlock Origin
bundled, defaults that keep mainstream sites working. It is a **patch set**
on top of Firefox's release source, not a copy of it.

Read these first, in this order:

1. [docs/map.md](docs/map.md): what exists, where, and each milestone's status.
2. [docs/DECISIONS.md](docs/DECISIONS.md): the product decisions. Authoritative.
3. [docs/PLAN.md](docs/PLAN.md): milestones, spikes and who owns which files.

## The patch-set model

The build downloads the Firefox release pinned in `version`, verifies it with
the key in `keys/` (`scripts/fetch.sh`, into `firefox-src/`), then applies
Glyph's changes and compiles. Never commit Firefox source: `firefox-src/` and
`downloads/` are ignored. Glyph's changes live in:

- `patches/<area>/`: one small patch per change (`branding/`, `privacy/`, `ui/`);
- `settings/`: preferences (`glyph.cfg`) and enterprise policies (`policies.json`);
- `branding/glyph/`: names, icons, installer art.

Prefer a setting over a patch, and a small patch over a large one: every
patch has to be re-applied on each Firefox release.

## Whatever tool you are

The roles in `.claude/agents/` and the procedures in
`.claude/skills/<name>/SKILL.md` are plain text and hold for any agent. If
your tool does not load them, read your role's file before starting, and the
procedure for the step you are on: `task` to take an issue, `verify` before a
pull request, `open-pr` to open one, `handoff` when you stop part way,
`papercut` when something gets in your way, and `merge` for a session the
owner has allowed to merge.

## Commands

| Command | What it does |
|---|---|
| `scripts/check.sh` | The one verification command: workflows, scripts, `version`, the key's fingerprint, settings JSON, line endings, attribution, the map, the factory ledger. Seconds; CI runs it on every pull request |
| `scripts/fetch.sh` | Downloads and verifies the pinned Firefox source into `firefox-src/`. Needs `curl`, `gpg`, `tar` and several GB of disk |
| `gh issue list`, `gh issue view <n> --comments` | The backlog, and one issue with its resume notes |
| `gh pr create`, `gh pr checks --watch` | Open a pull request, wait for its checks |

A full build runs only on CI (`.github/workflows/build-linux.yml`, about 80
minutes). Do not start one locally unless the task says to.
[docs/BUILDING.md](docs/BUILDING.md) has the steps, the caches and troubleshooting.

## Hard rules

**Authorship.** Everything is authored as the repository owner. No credit
line for an AI tool anywhere: no co-author trailers, no "generated with"
lines, no session links, in commits, pull requests, code or documents.
`scripts/check.sh` checks files; check your commit messages yourself.

**Decisions.** `docs/DECISIONS.md` belongs to the owner. Never change a
product decision or build something that contradicts one. If a task needs a
decision that is not there, stop and report, with options and a
recommendation.

**Preference and policy names.** Every Firefox preference or enterprise
policy name you use is checked against the Firefox source at the version in
`version` (searchfox.org/firefox-release, hg.mozilla.org, or `firefox-src/`
after `scripts/fetch.sh`). Never write one from memory. Cite where you found
it in the pull request.

**Claims about Firefox's behaviour.** A comment or doc that says what Firefox
does (when something is logged, applied or skipped) cites the lines, and you
have read the conditions around them first: the guarding `if`, the
preference that gates it, any flag that resets. Write what the code does
under those conditions, not what a name or a single line suggests. A claim
about one of Firefox's data files (a Remote Settings dump, a JSON list) is
checked against every entry in it, not a filtered view.

**Zero telemetry.** No new network connection, of any kind, unless a line in
`docs/DECISIONS.md` ("Background connections") allows it. If unsure, stop and
ask.

**Licence.** MPL 2.0, like Firefox. New files carry no other licence. Do not
add the Firefox name or logo, except to say which Firefox version a release
is based on (`docs/DECISIONS.md`, Name and licence).

**Text.** LF line endings (`.gitattributes` enforces it). Names:
branches `type/short-description`, commits and pull request titles
`type: description` (Conventional Commits: `feat`, `fix`, `docs`, `chore`,
`ci`, `build`, `refactor`, `test`).

**Verification.** Every change passes `scripts/check.sh` and says what proves
it: a command and its output. Say what was not run. Never call an unverified
change working.

**Merging.** Never push to `main`, merge, force-push or enable auto-merge
unless the owner says to. Your work ends at a pull request. A session the
owner allows to merge follows the `merge` skill, which records the pull
request's problems in its own ledger file, `docs/ledger/<number>.md`, first.

## When something goes wrong

**Something gets in your way** (a stale document, a failing tool, an unclear
rule): file a `papercut` issue. Do not work around it quietly.

**You are corrected:** record the correction as high on the trust ladder as
it fits. From strongest to weakest: a check in `scripts/check.sh` or CI, a
script, a step in a skill, a line in an agent's role, a rule in this file.
A rule here is the last resort.

**The same kind of problem comes back:** the factory ledger records every
problem found after a change was called done, one file per pull request in
`docs/ledger/` (`docs/ledger.md` explains it; never add rows there). A
pattern seen twice gets a process fix on that ladder; `scripts/check.sh`
enforces it.
