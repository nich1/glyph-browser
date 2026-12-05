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

## Bumping is still manual

The watcher only opens an issue. To move to the new release, open a PR that bumps `version` and re-runs the patch pipeline (fetch, apply the patches, build). Read the security advisories first: a security release takes the fast lane. Automating the bump is part of M5 in `docs/PLAN.md`.
