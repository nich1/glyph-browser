# Release workflow: design

**Status:** designed 2026-12-06; `release.yml` (plan step 6) and the nightly
(step 7) are built, see "As built" in sections 1 and 2. The pull requests
that build it are listed at the end. Part of M4 (release pipeline) and M5
(upstream factory) in [PLAN.md](PLAN.md).

**What it builds on:**

- [DECISIONS.md](DECISIONS.md): Versions (tags `v<Glyph's number>-<Firefox
  version>`, like `v0.1.1-161.0.1`, since 2026-12-07; the in-browser version
  stays Firefox's), Channels (releases, labelled Beta before 1.0, and a nightly),
  Updates (feed at `nich1.github.io/glyph-updates`, release and nightly update
  channels, per-user Windows install, complete MARs only, only the Linux
  tarball updates itself, signing key in a GitHub secret), Code signing
  (later; unsigned Mac builds need a one-time approval, explained in the
  release notes).
- [spikes/updater.md](spikes/updater.md): how the updater, MARs, signing and
  the static feed work. Its section 4.3 is the outline this page fills in.
- Open pull requests this design depends on: #57 (the updater build, gated on
  the certificates in `keys/update/`; `GLYPH_UPDATE_CHANNEL`, default `release`), #55
  (the key script, the two signing secrets, `docs/keys.md`), #49 (the
  nightly), #4 (the macOS build).
- The first release, `v0.1.0-beta.1`: made by hand from main's build run
  47702040964 (Windows installer and `SHA256SUMS` only, no updater).

Firefox source citations are paths in the Firefox 161.0.1 source, read at
`FIREFOX_161_0_1_RELEASE` on hg.mozilla.org, or the section of
`spikes/updater.md` that cites them.

## In one paragraph

A tag `v<version>`, like `v0.1.1-161.0.1`, starts `.github/workflows/release.yml`. It
rebuilds the tagged commit for Windows, macOS and Linux with the **release**
update channel, runs the same tests main's builds get, and makes one unsigned
complete MAR per platform inside each build job. After the owner approves the
`release` environment, a small signing job, the only job that sees the
signing secret, signs the MARs and verifies them. A Flatpak job repackages
the Linux tarball as a Flatpak bundle and tests it (section 1.8). A publish
job writes `SHA256SUMS` and the notes, and publishes the GitHub release. A feed job,
the only job holding the feed repository's deploy key, writes `update.xml` for
each target of the `release` channel to `nich1/glyph-updates`, last, once every
MAR URL resolves. The nightly does the same daily with the **nightly** channel
from main's tested builds, without the approval.

## 1. The release workflow

### 1.1 Trigger and inputs

- **Push of a tag** `v<Glyph's number>-<Firefox version>` (DECISIONS.md,
  Versions; the workflow's filter is `v[0-9]*.[0-9]*.[0-9]*-[0-9]*`), by the owner:
  `git tag v0.1.1-161.0.1 <commit> && git push origin v0.1.1-161.0.1`.
  This section first said `v<version>-beta.<n>`; the version format chosen on
  2026-12-07 replaced it, and `scripts/ci/make-mar.sh` and
  `scripts/release/feed.py` refuse the old form.
- **`workflow_dispatch`** with inputs `tag` and `commit` (default: main's
  head), for the M5 automation (section 3). Events made with the workflow's
  own token don't start new runs, except `workflow_dispatch` and
  `repository_dispatch`
  ([GitHub docs](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication#using-the-github_token-in-a-workflow)),
  so automation can dispatch this workflow but could not start it by pushing
  a tag. This section first had the dispatch create the tag. Since
  2026-12-11 only the owner may create `v*` tags (section 4), so a
  dispatch needs a tag the owner already pushed at main's head; `meta`
  refuses a missing one with "push the tag first". A dispatch now serves to
  run a release again after a failed run.

The first job, `meta`, refuses anything else: the tag must be `v` and a
version `scripts/release/glyph-version.sh` accepts (the one pattern the builds
and release scripts share), checked before the tag is used anywhere, with the
Firefox part equal to `version` at the commit, its commit must be on main
(`git merge-base --is-ancestor`), and the tag must not have a release yet. It
reads `version` at that commit (the Firefox base) and outputs:

| Output | Example |
|---|---|
| `tag` | `v0.1.1-161.0.1` |
| `version` | `0.1.1-161.0.1` (file names, `displayVersion`; the builds' `glyph_version`) |
| `firefox` | `161.0.1` |
| `sha` | the tagged commit |

### 1.2 Jobs

```
meta ──► build-linux ───► compat (information) ─┐
     ├─► build-windows ─► test-windows ─────────┤
     └─► build-macos ───► test-macos ───────────┴─► sign ──► publish ──► feed
                                                   [release env,      [feed env,
                                                    owner approves]    deploy key]
```

| Job | Runs on | Permissions | Secrets | What it does |
|---|---|---|---|---|
| `meta` | ubuntu | `contents: read` | none | Section 1.1 |
| `build-linux` | ubuntu | `contents: read` | none | `build-linux.yml` called with `channel: release` and `pgo: true` (profile-guided optimisation, [BUILDING.md](BUILDING.md)). Uploads the tarball, `glyph-<v>-linux-x86_64.complete.mar` (unsigned), `application.ini`, and `mar-tools` (below) |
| `build-windows` | ubuntu (cross), its training run on windows-2025 | `contents: read` | none | `build-windows.yml` called with `channel: release` and `pgo: true`. Uploads the installer, the zip, the unsigned MAR, `application.ini` |
| `build-macos` | macos-15 | `contents: read` (and `actions: write` as a ceiling, as for `build-windows`) | none | `build-macos.yml` (#4) called with `channel: release`: two jobs in parallel, Apple silicon and Intel, and the Intel smoke test (section 1.5). Each build uploads its `.dmg`, its unsigned MAR, `application.ini` |
| `test-windows` | windows-2025 | `contents: read`, `actions: read` | none | `test-windows.yml` called on this run's installer and zip. Must pass |
| `test-macos` | macos-15 and macos-15-intel | `contents: read`, `actions: read` | none | `test-macos.yml` called on this run's two `.dmg` files, each on a runner of its CPU: installs `Glyph.app` into `/Applications` and runs the runtime checks. Both must pass |
| `compat` | ubuntu | `contents: read` | none | The top-sites smoke test on the Linux build, for information, as on main today |
| `sign` | ubuntu | `contents: read` | `GLYPH_MAR_SIGNING_P12`, `GLYPH_MAR_SIGNING_P12_PASSWORD` | Environment `release`. Signs and verifies the four MARs: Windows, Linux and both macOS builds (section 1.4) |
| `flatpak` | ubuntu | `contents: read` | none | `flatpak.yml` called on the staged Linux tarball: the Flatpak bundle, tested (section 1.8). `sign` waits for it |
| `publish` | ubuntu | `contents: write` | none | `SHA256SUMS`, notes, the GitHub release (section 1.6) |
| `feed` | ubuntu | `contents: read` | `GLYPH_FEED_DEPLOY_KEY` | Environment `feed`. Writes the `release` channel's `update.xml` files (section 1.7) |

The three builds run in parallel, so the run takes about as long as the
slowest build, plus the slower of the Windows and macOS tests and the wait
for approval. Measured wall
times of today's build jobs: Windows 2h02m (run 47702040964), 1h14m
(47732122947) and 3h02m (47687268054); macOS 1h58m (47731317597). The
release builds have not run yet, so their time is not measured.

### 1.3 Rebuild at tag time, or reuse main's tested build?

**Recommendation: rebuild at tag time** (decision 1 below).

The deciding fact is that **the update channel is fixed when Glyph is
built**. #57 sets `MAR_CHANNEL_ID` and `ACCEPTED_MAR_CHANNEL_IDS` in the
mozconfig (configure options, `build/moz.configure/update-programs.configure:146-160`).
The update URL's `%CHANNEL%` is the `app.update.channel` pref: a release
build gets it from `--enable-update-channel=release`, and for a nightly #57's
`scripts/updater.sh` makes `browser/app/generate_channel_prefs.py` write
`nightly` into `channel-prefs.js` (only for the nightly channel; editing the
template itself stopped the build, run 47977302087). A release build and a nightly build of
the same commit are therefore different builds. Main's builds can be one
channel or the other, not both.

| | Rebuild at tag (recommended) | Reuse main's tested build |
|---|---|---|
| Channel | Main's builds are **nightly** channel and feed the nightly as they are (section 2). The tag build is **release** channel | Main's builds are **release** channel. The nightly then needs its own daily nightly-channel builds of all three platforms (about 5 build-hours a day), or a repack that rewrites channel files inside finished packages and installers, which is fragile and breaks once builds are code-signed |
| What was tested | The same commit, rebuilt; the release workflow runs the same tests on the exact files it ships before anything is signed | The exact bytes that were tested |
| Artifacts | Fresh | Main's artifacts are kept 7 days (`retention-days: 7` in the build workflows), so a release must come from a build less than a week old, or retention must grow and eat storage |
| Commit and provenance | The tag's commit is the build's commit, by construction | The workflow must find the build run of exactly that commit; the nightly's fix in #49 (matching the test run by name) shows this is easy to get wrong |
| macOS | Built for the release | Main's macOS builds (push and daily scheduled, `build-macos.yml`) are not made with profile-guided optimisation, and none is made for a docs-only push |
| Time to release | One more build, whose wall time was 1h14m to 3h02m in the Windows runs above | Minutes |
| Cost | Three builds per release | Nothing per release, but see Channel |

The rebuild is not bit-for-bit what the nightly testers ran: the channel
differs and the build ID is new. Both are what the release workflow's own
tests then cover. Caches don't cross from pull requests: a run on a tag or on
main can only restore caches made on its own ref or the default branch, so a
tag build restores main's caches only, and saves none (as `updater-proof.yml`
in #57 does).

### 1.4 MARs and signing

**Making the MAR** happens in each build job, which has the `mar` host tool
in its objdir: `./mach repackage mar --input <package> --mar <objdir>/dist/host/bin/mar --arch <arch> --mar-channel-id glyph-release --output <name>.complete.mar`
(spikes/updater.md, section 1.4). `repackage mar` takes only a `.zip` or a
`.tar` holding a single top-level folder
(`python/mozbuild/mozbuild/repackaging/mar.py:29-58`), so:

| Platform | MAR input | `--arch` |
|---|---|---|
| Linux | the `glyph-*.tar.xz` package | `x86_64` |
| Windows | the `glyph-*.win64.zip` package (not the installer) | `x86_64` |
| macOS, Apple silicon | a `.tar` of `Glyph.app` made in the job from the disk image (the `.dmg` is not accepted) | `aarch64` |
| macOS, Intel | the same, from the Intel build | `x86_64` |

`mar.py` reads the MAR's product version from the package's
`application.ini` (`mar.py:65`), which is Firefox's version (DECISIONS.md,
Versions). The job then stamps the build's update version on the unsigned
MAR: `<objdir>/dist/host/bin/mar -H glyph-<channel> -V <update_version> -i <name>.complete.mar`
(`modules/libmar/tool/mar.c`, `-i`; a signed MAR can't be changed), with
`update_version` from `firefox-src/.glyph-updater`. It is Firefox's version and
the build number, the commit count (`161.0.1.812`, `scripts/updater.sh`), and
the updater refuses a MAR that is not newer than its own
(`patches/updater/030-update-version.patch`). The same string is
compiled into the build as `GLYPH_UPDATE_VERSION`, which the browser compares
offered updates with, so the MAR's version, the build's and the feed's
`appVersion` are one value. The job writes it, alone on one line, to
`update-version.txt` and uploads it beside `application.ini`; the feed job
passes it to `scripts/release/feed.py` as `appVersion` (`--app-version`, which
must be `<[Gecko] MaxVersion>.<n>`). `scripts/apply.sh` also logs it
(`update version 161.0.1.812`), and `bash scripts/updater.sh state` prints it
(`update_version=`). The build checks out the full history (`fetch-depth: 0`),
or `apply.sh` stops.

**The `sign` job** is the only job with the signing secret. It:

1. runs in environment `release`, so it waits for the owner's approval
   (section 4); the run summary already shows the notes and every artifact's
   SHA-256 when the approval is asked for;
2. downloads the four unsigned MARs and `mar-tools`: `signmar` and the
   shared libraries beside it in the Linux build's `dist/bin`, and the host
   `mar` tool (`dist/host/bin/mar`), which the signature-count, channel and
   version check uses (spikes/updater.md, sections 2.4 and 2.5; #57's
   `scripts/ci/updater-proof.sh` runs `signmar` the same way, with
   `LD_LIBRARY_PATH` set to that folder);
   it installs `certutil` and `pk12util` from Ubuntu's `libnss3-tools`
   (`apt-get`);
3. imports the PKCS#12 into a fresh NSS database in `$RUNNER_TEMP` exactly
   as `docs/keys.md` (#55) shows, never putting the passphrase on a command
   line, and deletes the `.p12` at once;
4. signs each MAR with `signmar -d nssdb -n glyph-mar-1 -s`;
5. verifies each: `signmar -v` passes with `glyph-mar-1`, the MAR has one
   signature, channel `glyph-release` and the expected version
   (spikes/updater.md, section 2.5), and the file changed size;
6. uploads the signed MARs and deletes the NSS database.

It checks out the tag (for `scripts/release/sign-mars.sh`) with
`persist-credentials: false` and restores no cache. The programs it runs
are `signmar` and `mar` from this same run's Linux build, `certutil` and
`pk12util` from Ubuntu's package archive, and the runner's own tools.

### 1.5 macOS: the `.dmg`, unsigned

- Two builds, both on `macos-15` Apple-silicon runners, in parallel: Apple
  silicon (`aarch64`), native, as #4 does, and Intel (`x86_64`),
  cross-compiled with `--target=x86_64-apple-darwin` (`build/mozconfig.macos`,
  `GLYPH_MACOS_ARCH`). Two downloads, not one universal app (owner,
  2026-12-19), so neither build waits for the other. The release notes name
  both and say how to tell which Mac you have. The Intel build's smoke test
  runs on a `macos-15-intel` runner (build-macos.yml's `smoke-intel` job),
  and so do its full runtime checks (test-macos.yml's `macos-x86_64` row),
  until GitHub retires that image in fall 2027.
- The macOS run succeeds only if all three jobs pass, `smoke-intel`
  included. If no Intel runner starts the job (GitHub cancels a job queued
  for 24 hours) or the job fails, the release's `build-macos` fails and
  blocks the release, arm64 included. The same holds for `test-macos`: it
  succeeds only if both its rows pass, so an Intel runtime failure, or an
  Intel row no runner picks up, blocks the release too.
- Unsigned (DECISIONS.md, Code signing). The release notes carry the
  approval steps, in the template `scripts/release/notes.md`:

  > **macOS: the first time you open Glyph.** Glyph isn't signed by Apple
  > yet, so macOS stops it the first time. Open the disk image, drag Glyph to
  > Applications and open it. When macOS says it can't verify Glyph, choose
  > Done. Open System Settings, then Privacy & Security, scroll down to
  > Security, and choose Open Anyway next to the message about Glyph. Confirm
  > with your password. You only do this once per install.

- **The macOS updater is not on by default** in this design (decision 3).
  Two things are unproven for macOS: an update to an unsigned app
  (spikes/updater.md, open question 10), and the channel files, which macOS
  packages differently: `update-settings.ini` and `channel-prefs.js` are not
  installed as files there (`browser/installer/package-manifest.in:167-171`
  and `:276-283`). macOS sets `app.update.channel`, locked, from the
  `ChannelPrefs` framework (`modules/libpref/Preferences.cpp:6175-6194`);
  `scripts/updater.sh` makes that framework return `nightly` for a nightly
  build (`toolkit/mozapps/macos-frameworks/ChannelPrefs/ChannelPrefs.mm:9-18`),
  and, with the updater on, `scripts/ci/make-mar.sh` fails a build whose
  packaged channel is not its own. Until
  a macOS updater proof passes, the release still makes and signs the macOS
  MAR and attaches it, but the feed serves the macOS targets an empty
  `<updates></updates>`. macOS users install a new release from the `.dmg`.
- `build/mozconfig.macos` (#4) also needs `--disable-update-agent` once the
  updater is on: configure offers that option on Windows and macOS only
  (`update-programs.configure:223-233`), and the update agent needs the
  maintenance service and starts Nimbus (spikes/updater.md, section 1.7).

### 1.6 Assets, `SHA256SUMS` and the release

Names follow `v0.1.0-beta.1`'s pattern, with the version of DECISIONS.md, Versions:

| Asset | Example |
|---|---|
| Windows installer | `glyph-0.1.1-161.0.1-win64-setup.exe` |
| macOS disk images | `glyph-0.1.1-161.0.1-macos-arm64.dmg` (Apple silicon), `glyph-0.1.1-161.0.1-macos-x86_64.dmg` (Intel) |
| Linux tarball | `glyph-0.1.1-161.0.1-linux-x86_64.tar.xz` |
| Linux Flatpak bundle (section 1.8) | `glyph-0.1.1-161.0.1-linux-x86_64.flatpak` |
| Signed complete MARs | `glyph-0.1.1-161.0.1-win64.complete.mar`, `-macos-arm64.complete.mar`, `-macos-x86_64.complete.mar`, `-linux-x86_64.complete.mar` |
| Checksums | `SHA256SUMS`: every file above, in `sha256sum` format |

The `publish` job:

1. writes `SHA256SUMS` over the **signed** MARs, the four packages and the
   Flatpak bundle;
2. fills the notes template: the title "Glyph 1.0.0 (Firefox 162.0)", or
   "Glyph 0.1.1 Beta (Firefox 161.0.1)" before 1.0 ("Beta" is a label until
   1.0, DECISIONS.md, Versions),
   what changed since the previous `v*` tag (first lines of the commits),
   install notes per platform (SmartScreen on Windows, the macOS approval
   above, "extract and run `glyph`" or `flatpak install --user` on Linux),
   and how to check
   `SHA256SUMS` on each platform. The Windows notes carry this line, pointing
   at the README section that `test-windows.yml` keeps honest: "Glyph
   installs for your account only. To install it for all users, in Program
   Files, see [Installing for all users](https://github.com/nich1/glyph-browser#installing-for-all-users);
   every update will then ask for administrator permission.";
3. creates the release as a **draft** with every asset, then publishes it,
   so the release page never shows half the files. Before 1.0 it is marked
   pre-release, as `v0.1.0-beta.1` is; from 1.0 on it is not, and the notes
   leave out the beta line.

The owner can edit the notes afterwards; nothing reads them back.

### 1.7 The feed job

Runs in environment `feed`, after `publish`. It:

1. generates one `update.xml` per target with `scripts/release/feed.py`,
   from each build's `application.ini` (`BuildID` and `[Gecko] MaxVersion`),
   its update version (`--app-version`, section 1.4), the signed MAR's size, and the
   release's tag (spikes/updater.md, sections 1.3 and 4.3). `appVersion` is
   the build's update version, Firefox's version and the build number
   (`161.0.1.812`), which a browser with #68's
   `patches/updater/030-update-version.patch` compares with its own;
   `platformVersion` is Firefox's version; `displayVersion` is Glyph's, in
   the format of DECISIONS.md, Versions (`0.1.1-161.0.1`, so the tag is
   `v0.1.1-161.0.1`); `detailsURL` is the release page. The MAR must be the
   release's asset for that platform (section 1.6). The script writes only
   attributes Firefox's client reads, each cited in its header: no
   `hashFunction` or `hashValue` (nothing reads them), no `actions` or
   `openURL` (spikes/updater.md, section 3.4). It refuses to offer a macOS
   update, Apple silicon or Intel, while decision 3 keeps that feed empty;
2. checks every MAR URL in those files resolves to a file of the stated size
   (`curl -sIL`), so the feed never points at a missing file;
3. clones `nich1/glyph-updates` with the deploy key, replaces
   `update/release/<target>/update.xml` for each target, commits as the
   owner with the message `release: v0.1.1-161.0.1 (Firefox 161.0.1)`, and
   pushes; if another publish pushed first, it puts the release files on
   top of that publish's commit and pushes again (below, "Two publishes at
   once");
4. waits (up to 15 minutes) until `https://nich1.github.io/glyph-updates/update/release/<target>/update.xml`
   serves the files it wrote, byte for byte, and writes the result to the
   run summary.

**Targets.** `%BUILD_TARGET%` is `Services.appinfo.OS + "_" + UpdateUtils.ABI`
(`toolkit/modules/UpdateUtils.sys.mjs:87-88`). On Windows the ABI ends in the
**machine's** CPU, from `GetNativeSystemInfo` (`UpdateUtils.sys.mjs:1006-1062`,
`:1073-1092`), so the x64 build running on an Arm Windows PC asks for its own
target. On Windows a suffix is always appended (`UpdateUtils.sys.mjs:1083`),
so a bare `WINNT_x86_64-msvc` never occurs; when the CPU type is not one of
the four known values it is `unknown` (`:1008`). Each file is published under
every target the build can ask for:

| Build | Targets (each confirmed from the updater proof's log before the first release) |
|---|---|
| Windows x64 | `WINNT_x86_64-msvc-x64`; `WINNT_x86_64-msvc-aarch64` for Arm PCs running it under emulation; `WINNT_x86_64-msvc-unknown` |
| Linux x86_64 | `Linux_x86_64-gcc3` |
| macOS arm64 | `Darwin_aarch64-gcc3` (empty until decision 3 says otherwise) |
| macOS x86_64 (Intel) | `Darwin_x86_64-gcc3`, also under Rosetta 2 on Apple silicon: macOS adds nothing to the ABI (`UpdateUtils.sys.mjs:1073-1091`) (empty until decision 3 says otherwise) |

A target with no file is a 404, which the client counts as a failed check
(spikes/updater.md, section 4.4), so every target of both channels exists
from the day the feed is created, with `<updates></updates>` if nothing is
offered. `Darwin_x86_64-gcc3` came later, with the Intel build: each
channel's next feed push writes it (`push-feed.sh` replaces every target of
its channel, `feed.py targets`), the nightly's before any Intel nightly is
published and the release channel's with the first release that has an
Intel download.

**Rollback.** There is none: fix forward with a newer build. To stop a bad
release spreading, the owner runs the feed job's script by hand with `--empty`
(or edits the files on GitHub) to serve `<updates></updates>`
(spikes/updater.md, section 4.3).

**Two publishes at once.** Each channel's files are its own
(`update/release/`, `update/nightly/`), but both go to the one `main` branch
of `nich1/glyph-updates`, and `scripts/release/push-feed.sh` clones, commits
and pushes. A push made after another publish's clone and before its push is
not a fast-forward, and GitHub rejects it. The two workflows' concurrency
groups keep two nightlies apart (`nightly`) and two releases apart
(`release`), but a release and the nightly are in different groups, and the
owner can run the script by hand (Rollback, above). So the script retries:
when its push is rejected and `main` has moved, it fetches the new `main`,
keeps every file there as it is, replaces only its own channel's folder,
commits again and pushes, up to 5 attempts in all, pausing 5, 10, 20 and 40
seconds (`FEED_BACKOFF`, plus up to 5 seconds at random so two retrying runs
part) before each retry. It never force-pushes (the feed repository's
ruleset blocks that anyway, section 5), and a push rejected while `main` has
not moved fails at once. If the publish that moved `main` changed this
run's own channel folder (a rollback run by hand while a release's `feed` job
retries, say), the script stops instead of overwriting it: decide which feed
should win and run again. The Pages wait compares what Pages serves with this
run's files, not with whatever `main` holds. Its selftest runs the race on a
local bare repository that refuses non-fast-forward pushes: the release
channel lands while the nightly's push waits, the nightly's push is rejected,
retries on top, and both channels' files are served.

A shared concurrency group for the three `feed` jobs (job-level
`concurrency: glyph-feed`) is not used, as the fix or beside it:

- it would not cover a run by hand, so the script needs the retry anyway;
- GitHub keeps one running and one pending job per group and cancels the
  pending one when another is queued, even with `cancel-in-progress: false`
  (`test-windows.yml`'s comment on its own group). With today's `nightly`
  and `release` groups at most two `feed` jobs exist at once, one per
  workflow, so none would be dropped; but a third writer added to the group
  later would make one end cancelled, not failed: a feed that silently never
  updates;
- each `feed` job would wait for the other channel's Pages wait (up to 15
  minutes, `FEED_WAIT`) before it starts.

The existing `nightly` and `release` groups stay as they are.

**Replays are refused.** The in-browser version is Firefox's (DECISIONS.md,
Versions), but each build's MAR and feed entry carry its own update version
(section 1.4). The browser skips an offered update that is not newer than its
own update version, whatever the build ID, and the updater refuses such a MAR
with error 23 (`patches/updater/030-update-version.patch`;
`updater-proof.yml` tests both). So someone who controls the feed can withhold
updates, but can't serve an older Glyph build, or the same one, signed by
Glyph. Before the fix this was the "replay gap" of the spike's open question 1.

### As built

Pull request 6 of section 7: `.github/workflows/release.yml` runs `meta`,
the three build workflows called with `channel: release` and
`glyph_version`, `test-windows` and `test-macos` (`test-windows.yml` and
`test-macos.yml` called with the commit built), `stage`, `sign`
(environment `release`), `feed-files`, `publish` and `feed` (environment
`feed`). The steps after the builds share the nightly's
scripts: `scripts/release/stage.sh` (packages renamed, each build's MAR for
this version, the MAR tools; a release needs all three platforms),
`sign-mars.sh` (checked against `keys/update/release_primary.der`),
`write-feed.sh` (the signed MAR's signature count, channel and update
version, then `feed.py`; a release without a Windows or Linux MAR fails),
`check-feed-urls.sh` and `push-feed.sh`. `flatpak` calls `flatpak.yml` on
the staged tarball (section 1.8), and `sign` waits for it. `scripts/release/publish.sh` writes
the notes from `scripts/release/notes.md` in `stage`, where the run summary
shows them with every file's SHA-256 before the approval, and makes the
release in `publish`. Differences from the design above:

- In dispatch mode the builds check out the run's own commit (the build
  workflows build `github.sha`, and `test-windows.yml` requires it), so the
  `commit` input, if given, must be main's head, and the run must be
  dispatched on main. `publish` first made a missing tag (`gh release create
  --target`). Since 2026-12-11 the ruleset of section 4 refuses that to the
  workflow's token, so `meta` refuses a dispatch whose tag does not exist
  yet, and `scripts/release/publish.sh release` checks the tag before
  anything else, failing with "push the tag first"; it always passes
  `--verify-tag`.
- `compat` is not called: `compat.yml` runs only on `workflow_run` of main's
  Linux build and has no `workflow_call` yet. It was for information only.
- No dry run: the workflow has no `pull_request` trigger. Its scripts have
  selftests in `scripts/check.sh`, and `scripts/check.sh` checks that no two
  workflows of its run upload the same artifact name
  (`scripts/ci/artifact-names.py`).

### 1.8 The Linux Flatpak

The owner chose Flatpak as Glyph's Linux package on 2026-12-19
([DECISIONS.md](DECISIONS.md), Linux package): a bundle file attached to
each release and each nightly, installed by hand, not on Flathub, and with
no Flatpak repository for updates yet.

- **What it is.** `flatpak/io.github.nich1.Glyph.yml` repackages the Linux
  tarball, as Mozilla's own Flatpak repackages Firefox's
  (`python/mozbuild/mozbuild/repackaging/flatpak.py` in Firefox 162.0.1): the
  runtime `org.freedesktop.Platform` 25.08 and Mozilla's base app
  `org.mozilla.firefox.BaseApp` 25.08 (that file's lines 25-28), the tarball
  in `/app/lib/glyph`, a desktop file, the icons of `branding/glyph`,
  metainfo, and Firefox's own Flatpak permissions (`flatpak.py:241-272`)
  without `--persist=.mozilla`, with Glyph's D-Bus name. The app ID is
  `io.github.nich1.Glyph`. Releases are on the Flatpak branch `stable`,
  nightlies on `nightly`.
- **Glyph's updater is off in it.** Firefox turns its updater off inside
  any Flatpak (`isPackagedApp`, `xpcom/base/nsSystemInfo.cpp:1759-1761`;
  `toolkit/mozapps/update/UpdateServiceStub.sys.mjs:210-216`), and
  `flatpak/disable-updates.py` adds `is-packaged-app` and the
  `DisableAppUpdate` policy, each of which turns it off alone, and deletes
  the `updater` program. The feed is never asked from the Flatpak; users
  install the next bundle by hand.
- **The build.** `.github/workflows/flatpak.yml`, called by `release.yml`
  and `nightly.yml` on the tarball `stage` staged, installs flatpak and
  flatpak-builder from Ubuntu's archive and the runtime, SDK and base app
  from Flathub at the commits pinned in `flatpak/flathub-pins.txt` (the
  `.flatpakrepo` file, with Flathub's key, pinned by SHA-256), runs
  `scripts/ci/flatpak.sh build`, then installs the bundle and tests it:
  no updater files, it starts and quits when asked, a local page loads,
  the profile is made in the app's data folder, and
  `tests/runtime/flatpak_check.py` sees no request to the feed from the
  Flatpak (while its proxy does see the browser's other traffic) and sees
  the unchanged tarball ask it. Its run summary shows the bundle's
  SHA-256. On a pull request that changes the Flatpak it builds from the
  published nightly's tarball, checked against that nightly's `SHA256SUMS`
  first.

## 2. The nightly feeds the nightly channel

#49 publishes the newest tested build of main as the `nightly` pre-release
(gated on `test-windows.yml`), with the Linux and macOS builds of the same
commit when they are there. With the updater, the same workflow also feeds
the `nightly` update channel:

1. **Main's push builds are nightly-channel builds**: the build workflows set
   `GLYPH_UPDATE_CHANNEL=nightly` unless called with `channel: release`
   (plan step 3; #57's `scripts/updater.sh` defaults to `release`).
   Pull-request builds use the nightly channel too; nothing publishes them.
   Each build job also makes its unsigned MAR with `--mar-channel-id glyph-nightly`.
2. `nightly.yml` picks the Windows build run as today, and the Linux and
   macOS build runs **of the same commit**, if they succeeded; the macOS one
   only if the macOS runtime test (`test-macos.yml`) passed for it too
   (`scripts/release/nightly-macos.sh`). A missing or failed Linux or macOS
   build leaves that platform out of the day's nightly; it never stops the
   Windows one. A macOS run counts as succeeded only if both build jobs and
   `smoke-intel` passed, so a failed Intel job, or one no Intel runner picks
   up, leaves that night's nightly without both macOS disk images, arm64
   included. A `test-macos.yml` run counts as passed only if both its rows,
   Apple silicon on `macos-15` and Intel on `macos-15-intel`, passed, so an
   Intel runtime failure, or an Intel row no runner picks up, also leaves
   both disk images out. When the build and its test passed but only the
   Intel artifacts cannot be downloaded (`scripts/release/nightly-download.sh`), only Intel is left
   out. The Windows and Linux runs it picks are the scheduled ones,
   built with profile-guided optimisation (docs/DECISIONS.md, Channels,
   chosen 2026-12-13; docs/BUILDING.md, "Profile-guided optimisation").
   macOS is built without it, by its own scheduled run at 00:17 UTC, or by
   the push build of the same commit, which the scheduled run then leaves
   alone (a push build is skipped for a docs-only commit, so it is not
   always there). If a macOS build passes but its `test-macos.yml` run
   fails, nothing tests that build again by itself, so macOS stays out of
   the nightlies until `main` moves or someone re-runs that test by hand.
   The Windows and Linux scheduled builds run once a day at 00:17 UTC and
   skip themselves (the run cancels itself) when main has not changed
   since the last successful one, and the pick then does nothing.
   Without a scheduled Windows build of a newer commit that passed the
   Windows runtime test there is no nightly that day; when main did change,
   the pick says so with a warning. A merge after 00:17 UTC reaches the next day's nightly.
3. A `sign` job in environment `nightly` (no approval, `main` only) signs
   those MARs with the same key; nightly MARs are stamped `glyph-nightly`,
   so a release install refuses them (error 22, spikes/updater.md, section
   1.5) and the reverse.
4. Replacing the release deletes the previous nightly's MARs, so the order
   is: the `feed` job empties `update/nightly/*/update.xml`; the release is
   replaced with installer, tarball, Flatpak bundle (section 1.8), `.dmg`,
   the signed MARs (the macOS one included, though its feed offers nothing)
   and `SHA256SUMS`; then the `feed` job writes the new nightly files. A client
   that checks in between sees no update, which is harmless; one that is
   mid-download retries at its next check.
5. A platform whose build of that commit failed gets an empty file for that
   day.

Asset names keep #49's pattern: `glyph-nightly-YYYYMMDD-<sha7>-win64-setup.exe`,
and the same stem for the others. `YYYYMMDD` is the UTC date of the commit
built, not of the build or the publishing, so the build's MARs and
`nightly.yml`'s installer get the same stem from
`scripts/ci/make-mar.sh nightly-stem`.

**As built** (pull request 7 of section 7): `.github/workflows/nightly.yml`
runs `pick`, `stage` (no secrets), `flatpak` (`flatpak.yml` on the staged
tarball, no secrets; a night whose bundle fails publishes without it, with
a warning), `sign` (environment `nightly`, the two
signing secrets, `scripts/release/sign-mars.sh --cert
keys/update/nightly_aurora_level3_primary.der`), `feed-files`
(`scripts/release/feed.py`, no secrets), `feed-empty`, `publish` and `feed`
(environment `feed`, `GLYPH_FEED_DEPLOY_KEY`, `scripts/release/push-feed.sh`).
The `feed` job first checks that every MAR address answers with the size the
feed states (`scripts/release/check-feed-urls.sh`). The MAR tools come from
the Linux build of the same commit, so a night without one signs nothing and
its feed offers nothing; the check passes such a feed. `publish` waits 630
seconds before it replaces the release, longer than the 600 seconds Pages
lets caches keep the old feed, so no installed build is still offered a MAR
that is about to go. The owner steps of section 5 (the feed repository,
Pages, the deploy key and the environments) were done on 2026-12-09.

On a pull request that changes the pipeline, the workflow runs as a dry
run: `sign-test` signs with a TEST key made on the runner, nothing is
published or pushed, and `proof` installs the current nightly from its own
installer on a Windows runner and lets it check the feed `feed-files` wrote,
served from 127.0.0.1 (`tests/runtime/update_check.py --feed`): it must ask
for `update/nightly/WINNT_x86_64-msvc-x64/update.xml`, choose the newer
build and download its MAR, and must not choose its own update version. The
dry run tests this pipeline, not the build. It offers main's newest build,
push or scheduled, that passed the Windows runtime test: the newest commit,
since an update version's build number is the commit count
(`scripts/updater.sh`). When the published nightly is not older than that
build (once a build is published it is usually the newest, and a docs-only
commit gets a scheduled build but no push build), `proof` installs an older
build of main instead: the newest successful Windows build of an older
commit whose installer artifact has not expired (7 days). It fails when there
is none, and it fails before the update check if the offered update version
is not higher than the installed one, since refusing such an offer is right
and proves nothing. `scripts/release/dry-run-builds.sh` chooses the two
builds; its selftest (`scripts/check.sh`) covers the day it was written for,
2026-12-19, when main's newest push build (fd58113, update version
162.0.0.118) was offered to the nightly of 8695111 (162.0.0.119), which
rightly refused it (run 50532276994).

## 3. What M5 needs from it

Today, `upstream-watch.yml` opens a "Firefox <new> is out" issue and calls
`upstream-trial.yml`, which reports whether the patches apply
([upstream.md](upstream.md)); #52 opens an issue per failing patch. Bumping is
manual. M5 hands a new Firefox version to a bump, build, release flow:

1. **Bump.** When the trial passes, it dispatches a new
   `upstream-bump.yml` with the version and the issue number. That workflow
   (`contents: write`, `pull-requests: write`, no secrets) pushes a branch
   `chore/firefox-<version>` that changes only `version`, committed as the
   owner, and opens a pull request that closes the issue and carries the
   trial report. A pull request opened with the workflow's token starts no
   `pull_request` workflows (GitHub docs above), so the bump workflow
   dispatches the checks, the three builds and `updater-proof.yml` on the
   branch (`checks.yml` gains `workflow_dispatch` for this). Their checks
   attach to the branch's commit, which the pull request shows.
2. **Fix.** When the trial fails, the bump pull request is opened as a draft
   with the report, and #52's per-patch issues name what to fix; an agent
   fixes the patches on that branch with the `task` procedure.
3. **Merge.** As today: the owner, or a session the owner allowed to merge
   (AGENTS.md, Merging).
4. **Release.** An ordinary Firefox release waits for the owner to tag. A
   security release was to be dispatched automatically: on merge of a bump
   pull request labelled `security`, a small job would dispatch
   `release.yml` with the next tag (decision 4) and main's head. Since
   2026-12-11 only the owner may create `v*` tags (section 4), so that job
   cannot make the tag; it can only tell the owner the tag to push.

**Which releases are security releases.** The watcher's issue already links
Mozilla's security advisories. Detecting them automatically (the version
named in a Mozilla advisory) is part of M5's pull request below; until then
the owner adds the `security` label to the issue, and the bump pull request
copies it.

**The 72-hour lane**, from Mozilla's release to a Glyph release in users'
feed:

| Step | Who | Typical time |
|---|---|---|
| Source and signature on archive.mozilla.org (product-details can lead it briefly, [upstream.md](upstream.md)) | Mozilla | Varies |
| The watcher notices | `upstream-watch.yml`, every 6 hours | 0 to 6 h |
| Trial | `upstream-trial.yml` | About 30 min |
| Bump pull request and its builds | `upstream-bump.yml` | The slowest build: 1h14m to 3h02m measured (section 1.2) |
| Patch fixes, if any | An agent | Hours; this is where the margin goes |
| Merge | The owner, or an allowed session | Owner's time |
| Release builds and tests | `release.yml` | The slowest build plus the Windows test; with PGO the Windows build took 3h54m once (BUILDING.md, "Profile-guided optimisation"); the whole flow is not measured yet |
| Approval | The owner | Owner's time |
| Feed live | `feed` job and Pages | Minutes |
| Clients update | Each install checks every 6 hours and installs on restart | 0 to 6 h, plus a restart |

Without patch fixes, the automated steps take a few build lengths (an
estimate from the build times above; the flow has not run). Of the rest, two
steps need the owner (merge and approval); decision 2 is about whether the
approval stays.

## 4. Permissions and secrets

**Environments** (Settings, Environments, made once by the owner):

| Environment | Required reviewer | Deployment refs | Secrets |
|---|---|---|---|
| `release` | the owner | tags `v*.*.*-*` (`v0.1.1-161.0.1`) and `v*-beta.*`, and `main` (for the dispatch mode) | `GLYPH_MAR_SIGNING_P12`, `GLYPH_MAR_SIGNING_P12_PASSWORD` |
| `nightly` | none (decision 2) | `main` | the same two secrets |
| `feed` | none | `main`, tags `v*.*.*-*` and `v*-beta.*` | `GLYPH_FEED_DEPLOY_KEY` |

The environments were made on 2026-12-09 with tags `v*-beta.*`, the form
this page first used. On 2026-12-11 the owner added `v*.*.*-*` to `release`
and `feed`, for the version form of DECISIONS.md, Versions, so a pushed
release tag and a release dispatched on `main` are both allowed; `v*-beta.*`
is still listed and matches no new tag. `release` keeps its required
reviewer. Who may create those tags is set by the tag ruleset below (Fork
safety): only the owner.

The signing secrets live in the `release` and `nightly` environments, not at
the repository level, where any workflow on any branch of this repository
could read them (the owner moved them on 2026-12-09). The key script uploads
them with `gh secret set --env release` and `--env nightly` (plan step 0).

**Which job sees what:**

- Only the `sign` jobs (one in `release.yml`, one in `nightly.yml`) see the
  signing secrets. They have `contents: read` only, restore no cache, and
  delete the key material before they end.
- Only the `feed` jobs see the deploy key, which can write to
  `nich1/glyph-updates` and nothing else.
- The build jobs, which run the most code (all of Firefox's build), see no
  secret at all.
- Each workflow sets `permissions: {}` at the top and grants per job.

**Fork safety:**

- `release.yml` runs on tag pushes and `workflow_dispatch`; `nightly.yml`
  on its schedule and `workflow_dispatch`, and as a dry run, with no
  secrets and nothing published, on pull requests that change it. The
  publishing runs need write access to this repository. Neither uses `pull_request_target` or `workflow_run` on pull
  requests.
- Environment secrets are only given to jobs on the allowed refs, and
  workflows run for a fork's pull request receive no secrets at all.
- No job consumes an artifact made by a pull-request run: the release builds
  its own; the nightly picks scheduled builds of main, and its dry run
  push or scheduled builds of main.
- Caches: tag and main runs cannot restore a pull request's caches (section
  1.3); release builds save none.
- Every event value reaches scripts through `env:`, and `checks.yml`'s
  zizmor run covers these workflows like the others. Today
  `.github/zizmor.yml` lets `actions/*` stay on version tags; whether the
  release workflows pin actions to a commit SHA is a question for the owner,
  not current policy.
- A repository ruleset on tags `v*`, "Release tags: owner only" (id
  29336843, made by the owner on 2026-12-11), blocks creating, moving and
  deleting them; only the repository admin role, the owner, bypasses it.
  Why: the `feed` environment has no required reviewer and gives its deploy
  key to jobs on tags `v*.*.*-*`, so whoever creates such a tag can run a job
  with that key. Only the owner may create release tags, so the key reaches
  only runs on the owner's tags. The workflows' own token is refused too, so
  `release.yml` never creates a tag (section 1.1).

## 5. The feed repository, `nich1/glyph-updates`

**Layout** (served from the `main` branch's root; the address is fixed in
every build by #57's `patches/updater/010-update-url.patch`):

```
glyph-updates/
  .nojekyll                     serve files as they are, no Jekyll build
  README.md                     what this is; "managed by glyph-browser's release workflow"
  update/
    release/
      WINNT_x86_64-msvc-x64/update.xml
      WINNT_x86_64-msvc-aarch64/update.xml
      WINNT_x86_64-msvc-unknown/update.xml
      Linux_x86_64-gcc3/update.xml
      Darwin_aarch64-gcc3/update.xml
      Darwin_x86_64-gcc3/update.xml
    nightly/
      (the same six)
```

Only `update.xml` files and the two above. MARs stay release assets in
`nich1/glyph-browser` (a Pages repository allows files up to 100 MB,
spikes/updater.md, section 4.2). Every commit is made by a `feed` job, so the
history is the record of what the feed offered and when.

**What creates it:** a one-time seed: the owner creates the empty repository
(or approves an agent doing it), then a seed pull request adds `.nojekyll`,
the README and an empty `<updates></updates>` at all ten paths, using the
same `scripts/release/feed.py --empty`.

**What the owner does once:**

1. Create the public repository `nich1/glyph-updates`, empty (GitHub Pages
   on the Free plan needs a public repository). Or approve an agent running
   `gh repo create nich1/glyph-updates --public`.
2. Merge the seed pull request (or let it be pushed as the first commit).
3. Settings, Pages: deploy from branch `main`, folder `/`. Check that
   `https://nich1.github.io/glyph-updates/update/release/Linux_x86_64-gcc3/update.xml`
   shows `<updates></updates>`.
4. Settings, Rules: a ruleset on `main` that blocks force pushes and
   deletion (normal pushes stay allowed, so the deploy key can publish).
5. In your own terminal, make the deploy key and hand it over without it
   touching a file anyone else reads:
   `ssh-keygen -t ed25519 -N "" -C glyph-feed -f glyph-feed`,
   `gh repo deploy-key add glyph-feed.pub -R nich1/glyph-updates --allow-write --title release-workflow`,
   `gh secret set GLYPH_FEED_DEPLOY_KEY --env feed -R nich1/glyph-browser < glyph-feed`,
   then delete both files. No agent handles it (#55's rules deny agents
   `gh secret`).
6. In `nich1/glyph-browser`, Settings, Environments: create `release`,
   `nightly` and `feed` as in section 4; move the two signing secrets into
   `release` and `nightly` and delete the repository-level ones.
7. Settings, Rules: the tag ruleset on `v*` from section 4.
8. Two-factor authentication stays on for the account; it guards both
   repositories.

## 6. Decisions for the owner

**1. Where do release builds come from?**
- (a) Rebuild the tagged commit with the release channel, and run the same
  tests on it before signing. Main's builds become nightly-channel builds and
  feed the nightly as they are.
- (b) Reuse main's tested build of that commit, so the bytes shipped are the
  bytes tested. Main's builds are release-channel, and the nightly gets its
  own daily build of all three platforms.
- (c) Reuse main's build and rewrite its channel files after the build.

Recommendation: **(a)**. The channel is fixed at build time (section 1.3);
(a) costs three builds per release instead of three a day, keeps provenance
simple, and doesn't depend on 7-day artifacts. (c) breaks once builds are
code-signed.

**2. Which publishing steps wait for your approval?**
- (a) Every release waits for your approval of the `release` environment,
  security releases included; nightlies sign and publish unattended.
- (b) Nothing waits: releases and nightlies publish once tests pass.
- (c) Both wait, so the nightly needs a click every day.

Recommendation: **(a)**. One click per release is the last check before
every installed copy updates, and it fits inside 72 hours. The nightly
reaches testers only, and a daily click would stall it.

**3. Does the macOS build update itself before code signing?**
- (a) Not yet: the release attaches a signed macOS MAR, but the feed serves
  macOS nothing until a macOS updater proof passes on a Mac runner; users
  reinstall from the `.dmg` until then.
- (b) Yes, from the first release with the updater, untested on macOS.
- (c) Not until code signing lands; build macOS without the updater.

Recommendation: **(a)**. It keeps one build recipe on all platforms, and
macOS can turn on with a feed change once proven, without a new release.

**4. What tag does an automated Firefox bump get?**
- (a) The next beta number on the current version (`v0.1.0-beta.2` to
  `v0.1.0-beta.3`); you change the version itself by hand.
- (b) The next patch version (`v0.1.1-beta.1`).
- (c) Automation never picks a tag: a security release waits for you to tag
  it.

Recommendation: **(a)**. It needs no judgement from automation, keeps
`v<version>-beta.<n>`, and the notes already name the new Firefox base.

**Not asked, chosen in this design:** a deploy key (one repository only, no
expiry) rather than a personal access token for writing the feed; nightlies
carry all three platforms when their builds of the same commit succeed.

## 7. Implementation plan

Small pull requests, in order. Each passes `scripts/check.sh`; the ones that
touch builds prove themselves on a CI run.

| # | Pull request | Files | Needs |
|---|---|---|---|
| 0 | Certificate names: #57 consumes #55's six slot-named `.der` files in `keys/update/` (they agree: `scripts/updater.sh` and `scripts/keys/new-update-keys.sh` name the same six); `docs/spikes/updater.md` no longer says `keys/mar/`. #55's script uploads its secrets with `--env release` and `--env nightly` (built) | `scripts/keys/new-update-keys.sh`, `docs/keys.md`, `docs/spikes/updater.md` | #55, #57 |
| 1 | `scripts/release/feed.py`: writes `update.xml` per channel and target, or `--empty`; selftest of the XML and target list, run by `scripts/check.sh` | `scripts/release/feed.py`, `scripts/check.sh` | none |
| 2 | Seed `nich1/glyph-updates` (in that repository) | `.nojekyll`, `README.md`, `update/**/update.xml` | owner steps 1 to 3 |
| 3 | Build workflows become callable (`workflow_call` with `channel`), default to the nightly channel, make the unsigned MAR, and upload `application.ini` and (Linux) `mar-tools` | `.github/workflows/build-linux.yml`, `build-windows.yml`, `build-macos.yml`, `scripts/ci/make-mar.sh`, `build/mozconfig.macos` | #4, #57 |
| 4 | `test-windows.yml` callable on the calling run's artifacts (built: `workflow_call` with input `sha`, the commit the caller's Windows build checked out; the caller grants `contents: read` and `actions: read`) | `.github/workflows/test-windows.yml` | 3 |
| 5 | `scripts/release/sign-mars.sh`, and `updater-proof.yml` signs through it so the proof covers it | `scripts/release/sign-mars.sh`, `.github/workflows/updater-proof.yml`, `scripts/ci/updater-proof.sh` | #57 |
| 6 | `release.yml` with notes and the feed job; first real run is `v0.1.1-161.0.1` (built, section 1, "As built") | `.github/workflows/release.yml`, `scripts/release/notes.md`, `scripts/release/publish.sh`, `scripts/release/stage.sh`, `scripts/release/write-feed.sh`, `docs/release.md` (status), `docs/map.md` (`.github/` row) | 1 to 5, owner steps 4 to 7 |
| 7 | The nightly signs and feeds the nightly channel, all three platforms (built; owner steps 1 to 6 of section 5 done 2026-12-09) | `.github/workflows/nightly.yml` | #49, 3, 5, 6 |
| 8 | macOS updater proof on a Mac runner; then the feed serves Darwin (decision 3) | `.github/workflows/updater-proof.yml`, `scripts/ci/updater-proof.sh` | 3 |
| 9 | M5 bump: trial dispatches the bump pull request and its builds | `.github/workflows/upstream-bump.yml`, `.github/workflows/upstream-trial.yml`, `.github/workflows/checks.yml`, `scripts/upstream-bump.sh`, `docs/upstream.md` | 6, #52 |
| 10 | M5 security lane: security detection, the label, release dispatch on merge | `.github/workflows/upstream-watch.yml`, `.github/workflows/upstream-bump.yml`, `docs/upstream.md` | 9 |

Pull requests 1, 2 and 5 can start now and run in parallel; 3 waits for #4
and #57.
