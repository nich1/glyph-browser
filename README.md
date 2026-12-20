# Glyph

Glyph is a privacy browser. It sends no telemetry, comes with uBlock Origin
built in, and turns on Fingerprinting Protection and encrypted DNS (Quad9 by
default). Its defaults are chosen so that mainstream sites keep working on
first launch.

## Download

The current release is **Glyph 1.0, based on Firefox 162.0** (tag
`v1.0.0-162.0`). Download it from
[GitHub Releases](https://github.com/nich1/glyph-browser/releases/tag/v1.0.0-162.0),
which also has a `SHA256SUMS` file to check the download against.

- **Windows** (10 and 11, 64-bit): `glyph-1.0.0-162.0-win64-setup.exe`. The
  installer is not code-signed yet, so Windows SmartScreen warns you before it
  runs. Click **More info**, then **Run anyway**.
- **macOS** (Apple silicon): `glyph-1.0.0-162.0-macos-arm64.dmg`. Glyph 1.0
  has no build for Intel Macs; releases after it add one,
  `glyph-<version>-macos-x86_64.dmg`. Glyph is not signed by Apple yet, so
  macOS stops it the first time. Open the disk image, drag Glyph to
  Applications and open it. When macOS says it can't verify Glyph, choose
  **Done**. Open System Settings, then Privacy & Security, scroll down to
  Security, and choose **Open Anyway** next to the message about Glyph.
  Confirm with your password. You do this once per install.
- **Linux** (x86-64): `glyph-1.0.0-162.0-linux-x86_64.tar.xz`. Extract it and
  run `glyph` in the extracted folder. Releases after 1.0 and the nightlies
  also carry a Flatpak bundle, `glyph-<version>-linux-x86_64.flatpak`: install
  it with `flatpak install --user glyph-<version>-linux-x86_64.flatpak`
  (Flatpak offers the runtime it needs from Flathub), and start Glyph from
  your applications menu or with `flatpak run io.github.nich1.Glyph`. Glyph is
  not on Flathub, and the Flatpak does not update itself: install each new
  release's bundle the same way.
- **Updates:** Glyph on Windows and the Linux tarball check for a new release
  every 6 hours, download it in the background and install it when you
  restart Glyph. Glyph on macOS does not update itself yet: install each new
  release from its disk image. 0.1.0 Beta 1 has no updater, so install 1.0
  over it by hand.
- **Testers:** nightly pre-releases are under the `nightly` tag: each is the
  newest nightly build of `main` that passed the Windows test, with the
  Linux tarball, the Flatpak bundle and the macOS disk images (Apple
  silicon and Intel) of the same build when they are there (macOS only if
  it passed the macOS tests). On Windows and in the Linux tarball they update themselves on their
  own nightly channel; with the Flatpak or on macOS, install each new
  nightly by hand. They are for testing, not daily use.

## Installing for all users

The installer installs Glyph for your Windows account only, in
`%LOCALAPPDATA%\Programs\Glyph`, so it needs no administrator permission. It
offers no Program Files choice. (This is the installer of 1.0 and of the
nightlies built from 7 December 2026 on; the 0.1.0 Beta 1 installer still
installs in Program Files.)

To install for every account on the PC instead, open PowerShell in the folder
with the installer and run it with the install folder on its command line:

```powershell
Start-Process .\glyph-setup.exe -ArgumentList '/InstallDirectoryPath="C:\Program Files\Glyph"'
```

where `glyph-setup.exe` is the installer you downloaded (for example
`glyph-1.0.0-162.0-win64-setup.exe`). With this option the installer
runs without its window, and Windows asks once for administrator permission,
because your account cannot write to Program Files
(`toolkit/mozapps/installer/windows/nsis/common.nsh:5439-5443` and
`:5473-5510` in Firefox 161.0.1: a folder on the command line means a silent
install, which asks to run as administrator when it cannot write there).
Installers you run later find this copy and install over it, asking for
permission each time (`patches/updater/020-windows-per-user-install.patch`).

**Every update will then ask for administrator permission too.** Glyph's
updater must write to the folder Glyph is installed in, and when it cannot,
it asks Windows to run it as administrator
(`toolkit/mozapps/update/updater/updater.cpp:4336-4339` and `:4602`). Firefox
avoids that prompt with the Mozilla Maintenance Service, which it uses only for
installs in Program Files (`updater.cpp:4341-4347`), but that service runs only
an updater signed by Mozilla (`docs/spikes/updater.md`, section 1.8), so Glyph
builds without it (`build/mozconfig.win64`) until its own builds are
code-signed (`docs/DECISIONS.md`, Security > Updates).

## Glyph does not use Google Safe Browsing

Most browsers check the sites you visit and the files you download against
Google's Safe Browsing lists, and show a warning page when one matches. Glyph
turns Safe Browsing off, including its check of downloaded files, so you won't
see those warnings.

What protects you instead is uBlock Origin, which is on by default and blocks
known malware and phishing sites with these lists:

- uBlock filters: Badware risks;
- Online Malicious URL Blocklist;
- Phishing URL Blocklist. uBlock Origin downloads this list the first time
  Glyph starts, so phishing protection begins once that download finishes.

These lists block addresses; Glyph itself does not check a file once it has
downloaded. On Windows, files you save are marked as coming from the internet,
so Windows' own SmartScreen and Microsoft Defender can still check them when
you open them. Be careful with downloads from sites you don't know. If you
would like Safe Browsing back as an option, say so in an issue: the decision
will be revisited if users ask for it.

## What Glyph connects to in the background

- **Kept:** certificate revocation data
  (CRLite) and blocklists from Mozilla, including its site-fix lists; extension
  update checks; uBlock Origin list updates; the captive portal check that
  detects hotel and airport Wi-Fi sign-in pages.
- **On:** search suggestions from DuckDuckGo, the default search engine. A
  choice to turn them off at first run is planned.
- **Still as in Firefox, for now:** Firefox's check for the OpenH264 video
  codec after startup, the push notification service connection at startup,
  and Firefox's region lookup. Making these happen only when needed is
  planned ([docs/DEFAULTS.md](docs/DEFAULTS.md)).
- **Only when you allow it:** your location comes from your operating system,
  and only after you allow a site to use it.
- **Off:** link prefetching and speculative connections.
- **Removed:** telemetry, studies, crash report upload, Pocket, sponsored
  content, Mozilla's sponsored and online address-bar suggestions, Mozilla
  account, VPN and Relay promotions, Mozilla's system add-on updates, and the
  uninstaller's survey.

[docs/DECISIONS.md](docs/DECISIONS.md) is the full list of product decisions.

## Report a problem

Open an issue on [GitHub](https://github.com/nich1/glyph-browser/issues). Say
which Glyph version you use, your operating system, and the steps that show
the problem.

## Contributing

Glyph is a set of changes applied to an upstream release source, not a copy of
it. The build downloads the release pinned in [`version`](version), checks it
against Mozilla's signing key, applies Glyph's changes and compiles it.

```sh
scripts/fetch.sh   # download and verify the source into firefox-src/
scripts/apply.sh   # apply patches/ and install settings/ into firefox-src/
scripts/check.sh   # the checks CI runs on every pull request
```

Building needs tens of gigabytes of free disk; Linux is the build host.
[docs/BUILDING.md](docs/BUILDING.md) has the full steps, measured build times
and how CI builds. Start with [AGENTS.md](AGENTS.md) for how the repository is
organised and its rules, and [docs/PLAN.md](docs/PLAN.md) for what comes next.

## Licence

[MPL 2.0](LICENSE). The licence doesn't cover the Glyph name or logo. Glyph is
not affiliated with Mozilla.
