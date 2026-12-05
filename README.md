# Glyph

A browser built on Firefox. No telemetry. uBlock Origin included. Defaults that don't break the sites you use.

Early development. Not ready for daily use yet.

## Status

Glyph is at its first milestone: proving that it can be built and updated on free infrastructure before any changes land. See [the plan](docs/PLAN.md) and [the decisions behind it](docs/DECISIONS.md).

## How it's built

Glyph is a set of changes applied to Firefox's release source, not a copy of Firefox. The build downloads the Firefox version pinned in [`version`](version), checks it against Mozilla's signing key, applies Glyph's changes and compiles it.

```sh
scripts/fetch.sh   # download and verify the Firefox source into firefox-src/
scripts/apply.sh   # apply patches/ and install settings/ into firefox-src/
```

Building needs about 40 GB of free disk and a couple of hours. Linux is the supported build host for now. [docs/BUILDING.md](docs/BUILDING.md) has the full steps, how CI builds, and how to download a CI build instead.

## Licence

[MPL 2.0](LICENSE), the same as Firefox. The licence doesn't cover the Glyph name or logo. Firefox is a trademark of the Mozilla Foundation; Glyph is not affiliated with Mozilla.
