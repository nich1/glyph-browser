# Glyph: product decisions

Decided on 2026-12-04; system add-on updates and the uninstall survey removed, and the new tab shortcuts chosen, on 2026-12-05; the shortcuts narrowed to Ground News, with its logo bundled, and the dark theme, the bookmarks toolbar, Glyph's own version and the nightly channel chosen, the updater's feed, install location, channels and key backup, and the Strict switch chosen, on 2026-12-06; the release workflow, the updater's replay fix, download and manual link, Strict's off behaviour, the cyan accents, the Windows install location, the version format, the shield and the first-run screen chosen on 2026-12-07; Spotify dropped from the sites that must work, and Strict's handling of hand changes, the new tab's network widgets, push, OpenH264, the region lookup and Widevine chosen, on 2026-12-08; OpenH264 and push after first use, the DNS menu until first run, and the shield in Firefox's trust panel, on 2026-12-09; the About window, on 2026-12-10; every AI feature turned off, as LibreWolf does, and the connectivity service's DNS lookups, Remote Settings' backup domain, the DNS menu in Settings and the message-groups provider, on 2026-12-11; page translation turned off and Smart Window's prompts removed, on 2026-12-12; the remaining AI startup code, data collections, about:translations and new-tab inferred personalization removed or locked off, and the nightly as the daily optimised build, on 2026-12-13; the Picture-in-Picture button on videos hidden, on 2026-12-16; Glyph 1.0 as the first release through the release workflow, on 2026-12-17; Flatpak as the Linux package, on 2026-12-19. Each line is a product decision; how it maps to Firefox preferences and patches goes in DEFAULTS.md, which is checked against the pinned Firefox source.

## Foundation

- **Base:** fork Firefox (Gecko) as a patch set, cherry-picking LibreWolf's patches where they fit.
- **Release train:** track Firefox's rapid releases; ship security releases within days, through automation.
- **Platforms:** Windows, macOS, Linux.
- **Build:** GitHub Actions.
- **Name and licence:** Glyph, under MPL 2.0. No Firefox name or logo, except to say which Firefox version a release is based on.
- **Versions:** Glyph's own number, then the Firefox version it is based on: `0.1.1-161.0.1`, tagged `v0.1.1-161.0.1` (chosen 2026-12-07; 0.1.0 Beta 1 keeps its old tag). Glyph's last number goes up by one with every release, including the automatic release for a new Firefox, because that release also carries whatever Glyph changes merged since the last one. Until 1.0, "Beta" is a label on the releases page and in the About dialog, not part of the number. Inside the browser the version stays Firefox's (`version`), because extensions and the updater compare it. The first release through the release workflow is Glyph 1.0, `1.0.0-162.0`, tagged `v1.0.0-162.0`, with no Beta label (chosen 2026-12-17). It ships without code signing, macOS updates or a Linux distribution package (Linux gets the tarball); those stay goals for later releases (chosen 2026-12-17).
- **Releases** (chosen 2026-12-07; design in `docs/release.md`): each release is built from scratch at its tag, not copied from a nightly, so the download matches the tagged code. Publishing a release waits for the owner's approval; nightlies publish without it. macOS gets no updates until the owner has tested a real update on a Mac.
- **Linux package:** Flatpak (chosen 2026-12-19). For now, a `.flatpak` bundle file is attached to each release and each nightly and installed by hand (`flatpak install --user glyph-….flatpak`). It is not on Flathub: publishing there needs the owner's OK and Flathub's review. There is no Flatpak repository for updates yet; choosing one is the owner's decision, left open.
- **Intel Macs:** Intel Mac as a separate x86_64 .dmg, no Mac updates (chosen 2026-12-19).
- **Channels:** releases (labelled Beta before 1.0), and a nightly, published as the `nightly` pre-release for testers (started 2026-12-07). The nightly is the daily optimised (profile-guided) build of main, made once a day at 00:17 UTC and skipped when main has not changed, and published after it passes the Windows runtime test (chosen 2026-12-13). A nightly's version reads like `0.1.1-161.0.1-nightly.20261207`: the next release's number, then the build date (chosen 2026-12-07).

## Philosophy

- **Works by default, stricter on demand.** Mainstream sites (Claude, Netflix) must work on first launch. Spotify is not promised: in the owner's test on 2026-12-08, Spotify's license server refused about half of Glyph's audio license requests (HTTP 403), and LibreWolf has the same problem. Fixing it would need Google to verify Glyph's builds for Widevine, which Glyph does not pursue. A per-site shield lowers or raises protection, and a Strict switch adds resistFingerprinting.
- **Shield** (chosen 2026-12-07; design in `docs/shield.md`): the per-site panel by the address bar. It is built into Firefox's trust panel, the panel the address bar opens in Firefox 161 (chosen 2026-12-09).
  - Raising protection on a site: a "Stricter fingerprinting protection" switch, and a row that opens uBlock Origin's own popup for its per-site switches. The row shows no uBlock Origin state of its own.
  - Lowering protection under Strict: two switches, Firefox's tracker switch and "Resist fingerprinting on this site", each with a line saying what it does.
  - "Report broken site" is hidden, because it reports to Mozilla. Sending reports to Glyph's GitHub issues instead is a later change.
  - The per-site fingerprinting switches are hidden in private windows, with a note, because their lists are saved to disk and apply to every window.

## Security

- **Updates:** built-in auto-updater, with our own signing key and feed (chosen 2026-12-06):
  - Feed: a separate `glyph-updates` repository on GitHub Pages (`nich1.github.io/glyph-updates`). Moving it later takes a release that points to the new address.
  - Channels: release and nightly, each with its own update channel, so nightly installs update daily and release installs get releases only.
  - Windows installs per user (in the user's own folder, as Chrome does), so updates install without an administrator prompt.
  - The installer offers no Program Files choice. An install there is possible only with the installer's `/InstallDirectoryPath` option, because without Mozilla's maintenance service (which needs code signing) every update there asks for administrator permission. Revisit once builds are signed.
  - Complete updates only, no partial ones. Checked every 6 hours, downloaded in the background, installed on the next restart.
  - Linux updates itself only in the plain tarball; other Linux formats, if any, update through their own channel.
  - Each build's update carries its own build number, so an older update with the same version cannot be offered again (fixed before the first signed release).
  - Updates download over a plain connection, not Windows' background download service (BITS), which is simpler to audit.
  - "Download manually" points to the GitHub Releases page.
  - Keys: a signing key held as a GitHub secret, and an offline recovery key. Offline copies of both are kept in the owner's Vaultwarden only. If both keys are ever lost, users reinstall by hand.
- **Safe Browsing:** off. The README says so plainly. uBlock Origin's malware and phishing lists are on by default instead. Revisit if users ask for it.
- **Certificate revocation:** CRLite.
- **JIT:** on everywhere for v1. A hardened mode that turns it off for unfamiliar sites is a candidate for v2.
- **Site isolation:** Firefox's per-site isolation, unchanged.
- **Code signing:** later, on every platform, macOS included. Unsigned Mac builds need a one-time approval in System Settings, and the release notes explain how.

## Privacy

- **Telemetry:** none. No telemetry, studies or crash upload. Crash reports stay local, with a button to copy one for a GitHub issue.
- **Ad and tracker blocking:** uBlock Origin, bundled.
- **Fingerprinting:** randomize per site (Firefox's Fingerprinting Protection) in all windows. resistFingerprinting only through the Strict switch.
- **Strict switch** (chosen 2026-12-06; design in `docs/strict-switch.md`): Firefox's Strict tracking protection plus resistFingerprinting.
  - It lives in Settings; the shield shows whether it is on and offers the per-site exception.
  - Turning Strict off undoes only the settings Strict itself changed; settings the user changed by hand stay.
  - Letterboxing is off under Strict, with a "Letterbox pages" checkbox to opt in.
  - While Strict is on, a change made by hand to letterboxing or to the sites exempted from resistFingerprinting is put back by Strict (chosen 2026-12-08).
  - Websites keep the dark theme under Strict, accepting that dark-mode users stand out a little.
  - A per-site exception removes that site's fingerprinting protection, and the shield says so. A fallback to Standard's protection is a later improvement.
- **Cookies:** partitioned per site (Total Cookie Protection). Clearing on exit is off by default.
- **DNS:** DNS over HTTPS to a provider chosen at first run (Quad9 preselected), falling back to system DNS. The first-run screen offers Quad9, Mullvad, Cloudflare and a custom provider (chosen 2026-12-07). Until that screen shipped, the provider menu in Settings offered only "Custom", showing Quad9 (chosen 2026-12-09; superseded on 2026-12-11 by the following sentence). The provider menu in Settings lists Quad9 (the default), Mullvad and Cloudflare, plus Custom, as the first-run screen does (chosen 2026-12-11).
  - Encrypted DNS is on from the first launch, before the choice, except on networks that signal they filter DNS (schools, workplaces, parental controls), where Glyph uses the network's DNS, as Firefox's own rollout does. The welcome screen says so, and Settings can override it (chosen 2026-12-07). Detection runs all of Firefox's own checks (canary domain, Google and YouTube SafeSearch, Zscaler, parental controls, enterprise policy, VPN, DNS proxy, NRPT). Each check sends 14 plain DNS queries to the network's own resolver, and only these names: `firefox.com`, `use-application-dns.net`, `mozilla.org`, `www.google.com`, `google.com`, `forcesafesearch.google.com`, `www.youtube.com`, `m.youtube.com`, `youtubei.googleapis.com`, `youtube.googleapis.com`, `www.youtube-nocookie.com`, `restrict.youtube.com`, `restrictmoderate.youtube.com` and `sitereview.zscaler.com`. Until a launch's check finishes, Glyph uses the last result, stored on the device only as a yes or no (chosen 2026-12-07).
  - The first-run screen's custom provider choice opens Settings to enter it (chosen 2026-12-07).
- **First-run screen** (chosen 2026-12-07; design in `docs/first-run.md`): Glyph's pages inside Firefox's own welcome screen. Profiles made before the screen existed see it once, on the first launch after the update.
  - Its first question is where Glyph will mostly be used: a personal device, school or work, or a shared or family computer. Each answer presets settings (personal: encrypted DNS always; school or work: the network's DNS; shared or family: encrypted DNS except on filtering networks). The next screen shows every preset setting with a line on why it is recommended for that use, and each can be changed there or later in Settings. For now the presets cover DNS only (chosen 2026-12-07). Detection of filtering networks stays on for anyone who skips the question. The screen says, next to the question, that the answer is used only to suggest settings: it stays on the device and is never sent anywhere (chosen 2026-12-07).
  - Firefox's `message-groups` messaging provider stays on, beside the locked remote message providers (#114). It loads group settings, not messages, and its groups keep some of Firefox's local messages hidden (chosen 2026-12-11, issue #80).
- **Default search:** DuckDuckGo.
- **AI features:** off. Every AI feature is turned off, as LibreWolf does (chosen 2026-12-11). Page translation is off too, and Smart Window's prompt list is removed (chosen 2026-12-12). The remaining AI startup code, data collections, about:translations and new-tab inferred personalization are removed or locked off (chosen 2026-12-13).

## Background connections

- **Keep:** update checks to Glyph's feed, CRLite and blocklists from Mozilla (including its two site-fix lists, WebCompat interventions and Fingerprinting Protection overrides), extension update checks, uBlock Origin list updates, the captive portal check.
  - Next to the captive portal check: Firefox's network connectivity service looks up `example.org`, `cloudflare-dns.com` and `ipv4only.arpa` in plain DNS to check the network. These lookups stay (chosen 2026-12-11, issue #119).
  - Remote Settings, which brings the blocklists, tries its backup domain `firefox-settings.mozilla-backup.org` when Mozilla's server cannot be reached. The backup domain is part of Remote Settings and stays (chosen 2026-12-11, issue #121).
- **On, with a first-run toggle:** search suggestions to DuckDuckGo.
- **Only when needed:** the OpenH264 codec downloads when a site first needs it, never at startup (chosen 2026-12-08). Push notifications connect only once a site has permission: no connection to Mozilla's push server at startup, only once a site the user allowed uses push (chosen 2026-12-08). After that first use, both connect at startup as in Firefox: OpenH264 checks for updates and push reconnects (chosen 2026-12-09). Widevine updates and downloads only after the user turns DRM on (chosen 2026-12-08).
- **Location:** use the operating system's location services, only after a site is given permission.
- **Off:** link prefetch and speculative connections; the region lookup (chosen 2026-12-08).
- **To remove:** Mozilla's Remote Settings collections `doh-config` and `doh-providers` (DNS over HTTPS configuration and provider list) and `ms-action-allowlists` (loaded by the welcome screen). Each gets an issue, what it fetches is confirmed on the wire, then it is patched out (chosen 2026-12-07).
- **Removed:** telemetry, studies, crash upload, Pocket, sponsored content, Firefox Suggest, Mozilla account, VPN and Relay promotions, Mozilla's system add-on updates (Glyph's built-in add-ons update with each Glyph release instead), the Windows uninstaller's "Tell Mozilla why you uninstalled" survey.

## Usability

- **DRM:** asks on the first site that needs it. Spotify skips some songs (see *Works by default*).
- **Extensions:** on, anything from addons.mozilla.org.
- **Sync:** none.
- **New tab shortcuts:** Ground News only, in every region, in place of Firefox's (in the US: Wikipedia, YouTube, AP News, Reddit). Its logo ships with Glyph, so the shortcut shows it from the first launch.
- **Theme:** dark by default, for the browser and for websites that offer a dark version. Users can pick another theme. Glyph's accent ends in cyan: the toolbar gradient, the selected tab's border, the Firefox View button and menu lines. The owner confirmed on 2026-12-07 that the tab strip's violet-to-orange fade is what should be cyan (done in #65); the new tab page has no such background.
- **New tab widgets:** widgets that load from the network (weather and the like) are hidden, not just turned off: neither the widget nor its entry in Settings or the new tab's customize panel shows (chosen 2026-12-08).
- **Bookmarks toolbar:** always shown, so starred pages are in reach on every page. Users can hide it.
- **Picture-in-Picture:** the button that appears over a video is hidden by default (chosen 2026-12-16). Picture-in-Picture stays available from the video's right-click menu, and users can turn the button back on in Settings.
- **About window:** The About window is Glyph's own. It reads 'Glyph is an easy-to-use, privacy-focused browser made by Nich, based on Firefox.' Mozilla's community text and the donation, feedback, terms and privacy links are removed (chosen 2026-12-10). Naming Firefox there is the owner's exception to the rule that Firefox is named only to say which version a release is based on (Name and licence).
