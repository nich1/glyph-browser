# Upstream watcher

Glyph is a patch set on Firefox release source, so it has to notice new Firefox releases quickly, security releases above all.

## What it does

`.github/workflows/upstream-watch.yml` runs every 6 hours, and on demand from the Actions tab. It runs `scripts/upstream.sh`, which:

1. reads the pinned version from `version`;
2. reads `LATEST_FIREFOX_VERSION` from Mozilla's product-details (https://product-details.mozilla.org/1.0/firefox_versions.json);
3. compares the two numerically (161.0.1 < 161.0.2 < 162.0);
4. if the latest is newer, checks that its source tarball and `.asc` signature are on archive.mozilla.org (the URLs `scripts/fetch.sh` uses). Product-details can lead the archive briefly; until both files are there, the release is not reported.

When there is a newer release, the workflow opens an issue titled "Firefox <new> is out (Glyph is on <old>)", with links to the release notes and Mozilla's security advisories. It skips this if an open issue with that title already exists. The issue gets the `upstream` label if the repository has one.

## Exit codes of scripts/upstream.sh

| Code | Meaning |
|---|---|
| 0 | Up to date, or the newer release is not on the archive yet |
| 10 | A newer release is out and downloadable; the last line of output is `latest=<version>` |
| 1 | Error: network failure, bad JSON, missing `curl` or `python3`, or a bad `version` file |

It needs only `curl` and `python3`. Run it locally with `scripts/upstream.sh`. For testing, `GLYPH_PRODUCT_DETAILS_URL`, `GLYPH_ARCHIVE_BASE` and `GLYPH_VERSION_FILE` override the product-details URL, the archive base and the version file.

## Trying the patches on the new release

When the watcher opens an issue, the same run calls `.github/workflows/upstream-trial.yml`, which runs `scripts/try-version.sh <new version>`, opens an issue for each patch that does not apply (below), and posts the report as a comment on the release's issue, with links to those patch issues at the top. The run fails (red) if anything does not apply, so the issue and the run both say which patch needs work. Run the trial by hand from the Actions tab ("Upstream trial", input `version`, optional `issue`, optional `dry_run`) for any release; without `issue` it comments on the open "Firefox <version> is out" issue if there is one, and always puts the report in the run summary. With `dry_run` it opens no issue and posts no comment; the summary lists the patch issues it would open.

### One issue per patch that does not apply

For each patch the report's table marks as failing, alone or in order, `scripts/patch-issues.py open` opens an issue titled "Patch <path> does not apply to Firefox <version>", for an agent to fix. Its body has the patch path, the version, both statuses, the release's upstream issue, the run's URL, and that patch's section of the report (git apply's output, `patch --dry-run`'s, the failing hunks), cut to 40,000 characters at a line end. It gets the `upstream` label if the repository has one, as the watcher's issue does.

It is idempotent: before opening one, it lists the repository's open issues and reuses an open issue with exactly that title, so a rerun opens no duplicate. A closed issue does not count: if a patch breaks again after its issue was closed, a new one opens. It reads the open issues with `gh issue list`, not GitHub search, whose index can lag behind an issue opened a minute earlier.

The version, the paths and the output reach shell only through `env:`, and the script passes them to `gh` as arguments, never through a shell. It refuses a version that is not a release version, a path outside `patches/`, an upstream issue that is not a number, and a report it cannot read (no summary line, no `## Patches` table, a table row count that does not match the summary, a failing patch with no section) rather than opening nothing.

`scripts/patch-issues.py selftest` (`scripts/check.sh` runs it) checks the title character for character, that a rerun against a fake GitHub opens nothing and reuses the issues, that a closed issue, a longer title or another version's title is not taken for a duplicate, the label, the dry run, the trimming, each refusal, and that `scripts/try-version.sh` still writes the report lines the parser reads. Removing any of its `raise` lines fails the selftest. Change the two scripts together.

`scripts/try-version.sh <version>` does not build. In a scratch directory (`--work DIR`, default `$RUNNER_TEMP` or `$TMPDIR`/`glyph-try`; never `firefox-src/`) it:

1. downloads and verifies that release's source with `scripts/fetch.sh` (through `GLYPH_FETCH_VERSION`, `GLYPH_FETCH_DOWNLOADS` and `GLYPH_FETCH_DEST`);
2. checks each `patches/**/*.patch`, in `scripts/apply.sh`'s order, with `git apply --check` against the untouched source: applies cleanly, applies at an offset (fine, but worth refreshing), or fails. A patch git rejects is retried with `patch --dry-run -F3` to tell "applies only with fuzz" (a trivial refresh) from a real conflict, and the report quotes each failing hunk;
3. checks the settings in the untouched source (`scripts/try-checks.py settings`). Each line of `settings/glyph.cfg` must be a `//` comment or a pref call in the one form the check reads. Each preference there, and each `general.config.*` one `apply.sh` writes, must still have a desktop default. That means a definition line: `- name:` in `StaticPrefList.yaml`, `pref(...)` outside comments in a default-prefs file, or an entry of the new tab's `PREFS_CONFIG`. Comments, test directories and Android-only `#ifdef` blocks don't count. A preference with no default fails, unless it is on the short `READ_ONLY_OK` list in `scripts/try-checks.py` and is still read in code. Every key and value of `settings/policies.json` is checked against Firefox's policy schema. Firefox drops unknown keys silently, so unknown keys fail, and so do wrong types, enum and const values, `anyOf`/`oneOf`, `required`, `pattern`, URLs and lengths. A schema keyword the check doesn't understand fails rather than being skipped;
4. applies the patches in order, as `apply.sh` would, and runs `scripts/apply-fixups.py` on the result;
5. checks, on that patched tree, the anchors `apply.sh` relies on (`scripts/try-checks.py anchors`, which reads them from `apply.sh`): the `@RESPATH@/browser/defaults/settings` line in `browser/installer/package-manifest.in`, the unofficial branding's Mac files, the root `moz.build`.

It writes a Markdown report (`--report FILE`, default in the work directory) and exits 0 if everything applies, 1 if anything fails, 2 if the source could not be fetched. It needs `curl`, `gpg`, `tar`, `git`, `patch`, `python3` and about 6 GB of disk per version.

`scripts/try-checks.py selftest` builds small fixture trees and checks that each guard rejects the input it should (`scripts/check.sh` runs it). When you change a check, add a case for it to `CASES` in that file.

## Bumping is still manual

To move to the new release, open a PR that bumps `version`, fixes the patches the trial report and the patch issues name, and re-runs the patch pipeline (fetch, apply the patches, build). Read the security advisories first: a security release takes the fast lane. Automating the bump is part of M5 in `docs/PLAN.md`.

A patch that applies is not proof that it still works. Before opening the PR:

- Diff, between the two releases, every Firefox file a patch's header cites, and re-read each changed passage the patch relies on: a module path, a group id, a pref default, an observer, an order.
- Re-read every validator, schema or parser that checks data Glyph writes (for example the fingerprinting overrides schema in `FingerprintingWebCompatService.sys.mjs`), and test Glyph's own values against the new one. A validator that starts working drops entries silently.
- Move every `path:line` citation to the new release's lines, in patches, settings, docs and tests, and change the version a sentence names along with its numbers.
