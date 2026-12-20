#!/usr/bin/env python3
"""Write the update feed's update.xml files (docs/release.md, section 1.7).

    scripts/release/feed.py --channel C --out DIR --empty [--platform P]...
    scripts/release/feed.py --channel C --out DIR --platform P
                            --application-ini FILE --app-version U
                            --mar FILE --tag TAG [--display-version V]
    scripts/release/feed.py targets      print every path the feed serves
    scripts/release/feed.py selftest     the XML, the target list and each
                                         refusal behave

Files go to DIR/update/<channel>/<target>/update.xml, the layout of the
nich1/glyph-updates repository (docs/release.md, section 5), which the build
asks for at FEED_URL below (patches/updater/010-update-url.patch).

--empty writes `<updates></updates>`, which offers nothing, for every target
of the channel (repeat --channel for both), or of the --platform given. It is
how the feed is seeded and how the owner stops a bad release spreading.

Otherwise it writes one complete update for every target of one platform:
- appVersion is U, the build's update version: Firefox's version as three
  numbers, then the build number (161.0.1.812), as the build wrote it to
  firefox-src/.glyph-updater and stamped it on the MAR (#68,
  patches/updater/030-update-version.patch and scripts/updater.sh). Its
  first three numbers must be the build's Firefox version;
- buildID and platformVersion come from the build's application.ini
  ([App] BuildID, [Gecko] MaxVersion);
- the size is the MAR's, and the MAR's and the release page's addresses are
  under TAG.
A release's TAG is v<display version>, its display version is Glyph's
(0.1.1-161.0.1: Glyph's number, then the Firefox base, which must be the
build's) and its MAR is glyph-<display version>-<platform>.complete.mar. The
nightly's TAG is `nightly`, its display version is optional and its MAR is
glyph-nightly-<YYYYMMDD>-<sha7>-<platform>.complete.mar (docs/release.md,
sections 1.6 and 2). Complete MARs only, no partial ones (docs/DECISIONS.md,
Updates). macOS, Apple silicon and Intel alike, is always empty until the
owner has tested a real update on a Mac (docs/DECISIONS.md, Releases), so
this script refuses to offer one there.

Why each attribute is written: the Firefox 161.0.1 client code that reads
it, at FIREFOX_161_0_1_RELEASE on hg.mozilla.org. U is
toolkit/mozapps/update/UpdateService.sys.mjs.

  <updates>         U:5862-5868 throws unless the document element is
                    `updates`; U:5870-5876 reads its `update` children. The
                    response's MIME type does not matter (U:5657).
  update type       U:3842-3869 keeps `minor` or `major` and skips any other
                    value, a missing one included.
  appVersion        U:1955-1963 skips an update older than the running
                    version, or equal with the same buildID; #68's patch
                    compares it with the build's update version instead and
                    skips an equal one. U:6986 writes it to update.version,
                    which toolkit/xre/nsUpdateDriver.cpp:771-772 reads at the
                    next start (IsOlderVersion, :286-316): a staged update
                    older than the running version is not applied. The
                    updater's own downgrade check reads the MAR's version,
                    not this (updater.cpp:3427-3428, archivereader.cpp:161-165).
  buildID           U:1956 and U:1962, as above.
  displayVersion    browser/base/content/aboutDialog-appUpdater.js:210 shows
                    it while downloading; U:2483 puts it in the update's
                    name, shown by toolkit/mozapps/update/content/history.js.
                    Missing, it falls back to appVersion (U:2472-2473).
  platformVersion   browser/components/BrowserContentHandler.sys.mjs:905
                    compares it before a post-update page; U:4754-4755
                    replaces it with the running Gecko version after an
                    update, so the feed sends that same version.
  detailsURL        toolkit/mozapps/update/content/history.js:46-50 and
                    updateElevation.js:46-47 link to it. Missing, it falls
                    back to the app.update.url.details pref (U:2460-2469).
  patch type        U:1800-1807 and U:6211 select the `complete` patch.
  patch URL         U:6445 downloads it.
  patch size        U:2160-2163 drops a patch whose size is 0; U:6103
                    rejects a download of another size.

Not written, because nothing in the client reads them: hashFunction and
hashValue (an unknown attribute goes to a property bag, U:2182-2186, and no
code in UpdateService.sys.mjs or the update UI reads those two; the MAR
signature is what the updater checks), actions and openURL (they open pages
after an update, docs/spikes/updater.md, section 3.4), and unsupported and
promptWaitTime (Glyph uses neither). The selftest fails if an attribute is
added or dropped without changing WRITES.

Every value is checked with fullmatch, so a trailing newline never reaches a
file or a URL.
"""

import argparse
import configparser
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

CHANNELS = ("release", "nightly")

# %BUILD_TARGET% is Services.appinfo.OS + "_" + UpdateUtils.ABI
# (toolkit/modules/UpdateUtils.sys.mjs:87-88). The ABI is TARGET_XPCOM_ABI,
# <cpu>-msvc for clang-cl and <cpu>-gcc3 otherwise
# (build/moz.configure/toolchain.configure:2512-2520); on Windows it gains
# "-" and the machine's CPU from GetNativeSystemInfo, or "unknown"
# (UpdateUtils.sys.mjs:1005-1071, :1081-1084). x86 and IA64 Windows cannot
# run an x64 build. macOS adds nothing to the ABI (UpdateUtils.sys.mjs:
# 1073-1091 at 162.0.1), so the Intel build asks for Darwin_x86_64-gcc3, also
# when it runs under Rosetta 2 on Apple silicon (the ABI is the build's, not
# the machine's). docs/release.md, section 1.7, has the table. The keys are
# the platform names in the release's asset names (section 1.6).
TARGETS = {
    "win64": (
        "WINNT_x86_64-msvc-x64",
        "WINNT_x86_64-msvc-aarch64",
        "WINNT_x86_64-msvc-unknown",
    ),
    "linux-x86_64": ("Linux_x86_64-gcc3",),
    "macos-arm64": ("Darwin_aarch64-gcc3",),
    "macos-x86_64": ("Darwin_x86_64-gcc3",),
}

# Platforms whose feed may offer an update. macOS, both builds, stays empty
# until the owner has tested a real update on a Mac (decision of 2026-12-07).
OFFERS_UPDATES = {"win64": True, "linux-x86_64": True, "macos-arm64": False, "macos-x86_64": False}

# The update URL every build asks (patches/updater/010-update-url.patch).
# %CHANNEL% is the default branch's app.update.channel
# (UpdateUtils.sys.mjs:36-41).
FEED_URL = "https://nich1.github.io/glyph-updates/update/%CHANNEL%/%BUILD_TARGET%/update.xml"
URL_PATCH = "patches/updater/010-update-url.patch"

RELEASES = "https://github.com/nich1/glyph-browser/releases"

# The attributes written, in order; the selftest holds the docstring to them.
WRITES = {
    "update": ("type", "appVersion", "displayVersion", "platformVersion", "buildID", "detailsURL"),
    "patch": ("type", "URL", "size"),
}

# All used with fullmatch: `$` would also match before a trailing newline.
FIREFOX_VERSION_RE = re.compile(r"([0-9]+)\.([0-9]+)(?:\.([0-9]+))?")
BUILD_ID_RE = re.compile(r"[0-9]{14}")
# The build's update version: Firefox's version as three numbers, then the
# build number (#68, scripts/updater.sh, decide_update_version).
UPDATE_VERSION_RE = re.compile(r"([0-9]+\.[0-9]+\.[0-9]+)\.([1-9][0-9]*)")
# Glyph's number, then the Firefox base: 0.1.1-161.0.1 (docs/DECISIONS.md,
# Versions, as of 2026-12-07).
DISPLAY_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-([0-9]+\.[0-9]+(\.[0-9]+)?)")
# The nightly's asset stem (docs/release.md, section 2).
NIGHTLY_STEM_RE = re.compile(r"nightly-[0-9]{8}-[0-9a-f]{7}")

HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n'
EMPTY = HEADER + "<updates></updates>\n"


class FeedError(Exception):
    pass


def feed_path(channel, target):
    return os.path.join("update", channel, target, "update.xml")


def feed_url(channel, target):
    return FEED_URL.replace("%CHANNEL%", channel).replace("%BUILD_TARGET%", target)


def three_numbers(version):
    """161.0.1 stays 161.0.1; 162.0 becomes 162.0.0, as scripts/updater.sh does."""
    m = FIREFOX_VERSION_RE.fullmatch(version)
    return f"{m.group(1)}.{m.group(2)}.{m.group(3) or 0}"


def read_application_ini(path):
    ini = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as f:
            ini.read_file(f)
    except (OSError, configparser.Error) as e:
        raise FeedError(f"{path}: cannot read: {e}")
    values = {}
    for key, section, name in (
        ("buildID", "App", "BuildID"),
        ("platformVersion", "Gecko", "MaxVersion"),
    ):
        value = ini.get(section, name, fallback="").strip()
        if not value:
            raise FeedError(f"{path}: no [{section}] {name}")
        values[key] = value
    if not FIREFOX_VERSION_RE.fullmatch(values["platformVersion"]):
        raise FeedError(f"{path}: [Gecko] MaxVersion {values['platformVersion']!r} is not a version like 161.0.1")
    if not BUILD_ID_RE.fullmatch(values["buildID"]):
        raise FeedError(f"{path}: [App] BuildID {values['buildID']!r} is not 14 digits")
    return values


def check_channel(channel):
    if channel not in CHANNELS:
        raise FeedError(f"channel {channel!r} is not one of {', '.join(CHANNELS)}")


def check_platform(platform):
    if platform not in TARGETS:
        raise FeedError(f"platform {platform!r} is not one of {', '.join(TARGETS)}")


def update_xml(channel, platform, ini, app_version, mar, tag, display=None):
    """The update.xml text offering MAR for one platform's targets."""
    check_channel(channel)
    check_platform(platform)
    if not OFFERS_UPDATES[platform]:
        raise FeedError(f"{platform}'s feed stays empty until a real update is tested there (use --empty)")
    values = read_application_ini(ini)

    base = three_numbers(values["platformVersion"])
    m = UPDATE_VERSION_RE.fullmatch(app_version)
    if not m:
        raise FeedError(f"update version {app_version!r} is not Firefox's version and a build number, like {base}.812")
    if m.group(1) != base:
        raise FeedError(f"update version {app_version!r} is not on Firefox {base}, the build's version")
    values["appVersion"] = app_version

    if channel == "release":
        if display is None:
            raise FeedError("a release needs --display-version, like 0.1.1-161.0.1")
        if tag != "v" + display:
            raise FeedError(f"a release's tag is v<display version>, v{display}, not {tag!r}")
    elif tag != "nightly":
        raise FeedError(f"the nightly's tag is nightly, not {tag!r}")
    if display is not None:
        d = DISPLAY_RE.fullmatch(display)
        if not d:
            raise FeedError(f"display version {display!r} is not Glyph's number then the Firefox base, like 0.1.1-161.0.1")
        if d.group(4) != values["platformVersion"]:
            raise FeedError(f"display version {display!r} names Firefox {d.group(4)}, the build is {values['platformVersion']}")
        values["displayVersion"] = display

    name = os.path.basename(mar)
    suffix = f"-{platform}.complete.mar"
    if channel == "release":
        if name != f"glyph-{display}{suffix}":
            raise FeedError(f"the MAR is {name!r}; this release's {platform} MAR is glyph-{display}{suffix}")
    elif not (name.startswith("glyph-") and name.endswith(suffix)
              and NIGHTLY_STEM_RE.fullmatch(name[len("glyph-"):-len(suffix)])):
        raise FeedError(f"the MAR is {name!r}; a nightly's {platform} MAR is glyph-nightly-<YYYYMMDD>-<sha7>{suffix}")
    try:
        size = os.path.getsize(mar)
    except OSError as e:
        raise FeedError(f"{mar}: {e}")
    if size == 0:
        raise FeedError(f"{mar}: is empty; the client drops a patch of size 0")

    values["type"] = "minor"
    values["detailsURL"] = f"{RELEASES}/tag/{tag}"
    patch = {"type": "complete", "URL": f"{RELEASES}/download/{tag}/{name}", "size": str(size)}

    # Every value was checked above against a pattern of letters, digits
    # and . _ - / :, so none needs escaping in an attribute.
    def attrs(names, source, indent):
        present = [n for n in names if n in source]
        return ("\n" + " " * indent).join(f'{n}="{source[n]}"' for n in present)

    return (
        HEADER
        + "<updates>\n"
        + "  <update " + attrs(WRITES["update"], values, 10) + ">\n"
        + "    <patch " + attrs(WRITES["patch"], patch, 11) + "/>\n"
        + "  </update>\n"
        + "</updates>\n"
    )


def write(out, channel, target, text):
    path = os.path.join(out, feed_path(channel, target))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path.replace(os.sep, "/")


def run(argv):
    p = argparse.ArgumentParser(prog="feed.py", description="Write the update feed's update.xml files.")
    p.add_argument("--channel", action="append", required=True, help="release or nightly; repeat with --empty")
    p.add_argument("--out", required=True, help="the feed repository's root")
    p.add_argument("--empty", action="store_true", help="offer nothing")
    p.add_argument("--platform", action="append", help=", ".join(TARGETS))
    p.add_argument("--application-ini")
    p.add_argument("--app-version", help="the build's update version, like 161.0.1.812")
    p.add_argument("--mar")
    p.add_argument("--tag")
    p.add_argument("--display-version")
    a = p.parse_args(argv)
    for c in a.channel:
        check_channel(c)
    for pl in a.platform or []:
        check_platform(pl)
    written = []
    if a.empty:
        extra = [n for n in ("application_ini", "app_version", "mar", "tag", "display_version") if getattr(a, n)]
        if extra:
            raise FeedError("--empty takes only --channel, --out and --platform, not --" + extra[0].replace("_", "-"))
        for c in a.channel:
            for pl in a.platform or TARGETS:
                for t in TARGETS[pl]:
                    written.append(write(a.out, c, t, EMPTY))
    else:
        if len(a.channel) != 1 or len(a.platform or []) != 1:
            raise FeedError("an update is written for one --channel and one --platform")
        missing = [n for n in ("application_ini", "app_version", "mar", "tag") if not getattr(a, n)]
        if missing:
            raise FeedError("missing --" + missing[0].replace("_", "-"))
        text = update_xml(a.channel[0], a.platform[0], a.application_ini, a.app_version, a.mar, a.tag,
                          a.display_version)
        for t in TARGETS[a.platform[0]]:
            written.append(write(a.out, a.channel[0], t, text))
    return written


# ---------------------------------------------------------------- selftest


def client_reads(text):
    """What Firefox 161.0.1's checker takes from TEXT, as a list of
    (appVersion, buildID, patch) for each update it would consider, following
    the lines cited in the module docstring. Raises if it would throw."""
    root = ET.fromstring(text)
    if root.tag != "updates":  # U:5862-5868
        raise FeedError(f"document element is {root.tag}, not updates")
    found = []
    for update in root:
        if update.tag != "update":  # U:5871-5876
            continue
        # U:2160 drops a patch of size 0; U:2387-2389 drops an update left
        # without one, which the `complete` test below also does.
        patches = [pt for pt in update if pt.tag == "patch" and pt.get("size") and int(pt.get("size")) != 0]
        if update.get("type") not in ("minor", "major"):  # U:3842-3869
            continue
        if not update.get("appVersion") or not update.get("buildID"):  # U:1956
            continue
        complete = [pt for pt in patches if pt.get("type") == "complete"]  # U:6211
        if not complete:
            continue
        found.append((update.get("appVersion"), update.get("buildID"), complete[0]))
    return found


def url_patch_problem(root):
    """None if ROOT's update URL patch asks for FEED_URL, else what is wrong."""
    try:
        with open(os.path.join(root, URL_PATCH), encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return f"{URL_PATCH} cannot be read, so the feed URL is unchecked: {e}"
    if "\n+URL=" + FEED_URL + "\n" not in text:
        return f"{URL_PATCH} does not set URL={FEED_URL}"
    return None


def selftest():
    failures = []

    def expect(cond, what):
        if not cond:
            failures.append(what)

    def refuses(fn, fragment, what):
        try:
            fn()
        except FeedError as e:
            if fragment not in str(e):
                failures.append(f"{what}: refused with {e!r}, expected {fragment!r}")
            return
        failures.append(f"{what}: was accepted")

    # The target list and the paths it makes.
    expect(TARGETS == {
        "win64": ("WINNT_x86_64-msvc-x64", "WINNT_x86_64-msvc-aarch64", "WINNT_x86_64-msvc-unknown"),
        "linux-x86_64": ("Linux_x86_64-gcc3",),
        "macos-arm64": ("Darwin_aarch64-gcc3",),
        "macos-x86_64": ("Darwin_x86_64-gcc3",),
    }, f"the target list changed: {TARGETS}")
    expect(CHANNELS == ("release", "nightly"), f"the channels changed: {CHANNELS}")
    expect(OFFERS_UPDATES == {"win64": True, "linux-x86_64": True, "macos-arm64": False, "macos-x86_64": False},
           f"which platforms offer updates changed: {OFFERS_UPDATES}")
    paths = sorted(feed_path(c, t).replace(os.sep, "/") for c in CHANNELS for ts in TARGETS.values() for t in ts)
    expect(len(set(paths)) == 12, f"expected 12 feed paths, got {paths}")
    expect(feed_url("release", "Linux_x86_64-gcc3")
           == "https://nich1.github.io/glyph-updates/update/release/Linux_x86_64-gcc3/update.xml",
           f"the feed URL is {feed_url('release', 'Linux_x86_64-gcc3')}")
    for c in CHANNELS:
        for ts in TARGETS.values():
            for t in ts:
                expect(feed_url(c, t).endswith("/" + feed_path(c, t).replace(os.sep, "/")),
                       f"{feed_path(c, t)} is not where {feed_url(c, t)} points")
    # The update URL patch must ask for FEED_URL; a missing patch fails.
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    problem = url_patch_problem(root)
    expect(problem is None, problem)
    with tempfile.TemporaryDirectory() as tmp:
        expect(url_patch_problem(tmp) is not None and "cannot be read" in url_patch_problem(tmp),
               "a tree without the update URL patch passed")
        os.makedirs(os.path.join(tmp, os.path.dirname(URL_PATCH)))
        with open(os.path.join(tmp, URL_PATCH), "w", encoding="utf-8") as f:
            f.write("-URL=old\n+URL=" + FEED_URL.replace("/update/", "/u/") + "\n")
        expect("does not set" in (url_patch_problem(tmp) or ""), "a patch with another URL passed")

    # The docstring justifies exactly the attributes written.
    doc = __doc__
    for element, names in WRITES.items():
        for n in names:
            needle = ("patch " + n) if element == "patch" else ("update type" if n == "type" else n)
            expect(re.search(r"^  " + re.escape(needle) + r"\s", doc, re.M),
                   f"the docstring cites no client line for {element} {n}")

    expect(three_numbers("161.0.1") == "161.0.1" and three_numbers("162.0") == "162.0.0",
           f"three_numbers gives {three_numbers('161.0.1')}, {three_numbers('162.0')}")

    with tempfile.TemporaryDirectory() as tmp:
        ini = os.path.join(tmp, "application.ini")

        def make_ini(text, name="application.ini"):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path

        def make_mar(name, data=b"MAR1" + b"\0" * 1020):
            path = os.path.join(tmp, name)
            with open(path, "wb") as f:
                f.write(data)
            return path

        good_ini = "[App]\nVendor=Glyph\nName=Glyph\nVersion=161.0.1\nBuildID=20261207120000\n\n[Gecko]\nMinVersion=161.0.1\nMaxVersion=161.0.1\n"
        make_ini(good_ini)
        mar = make_mar("glyph-0.1.1-161.0.1-linux-x86_64.complete.mar")
        win_mar = make_mar("glyph-0.1.1-161.0.1-win64.complete.mar")
        night_mar = make_mar("glyph-nightly-20261207-0123abc-win64.complete.mar")

        # A release update, as the client reads it.
        text = update_xml("release", "linux-x86_64", ini, "161.0.1.812", mar, "v0.1.1-161.0.1", "0.1.1-161.0.1")
        root_el = ET.fromstring(text)
        expect(text.startswith(HEADER), "no XML declaration")
        expect(root_el.tag == "updates" and len(root_el) == 1, "not one update in <updates>")
        u = root_el[0]
        expect(u.tag == "update", f"child is {u.tag}")
        expect(tuple(u.attrib) == WRITES["update"], f"update attributes are {tuple(u.attrib)}")
        expect(u.attrib == {
            "type": "minor", "appVersion": "161.0.1.812", "displayVersion": "0.1.1-161.0.1",
            "platformVersion": "161.0.1", "buildID": "20261207120000",
            "detailsURL": "https://github.com/nich1/glyph-browser/releases/tag/v0.1.1-161.0.1",
        }, f"update attributes are {u.attrib}")
        expect(len(u) == 1 and u[0].tag == "patch", "not one patch in the update")
        pt = u[0]
        expect(tuple(pt.attrib) == WRITES["patch"], f"patch attributes are {tuple(pt.attrib)}")
        expect(pt.attrib == {
            "type": "complete",
            "URL": "https://github.com/nich1/glyph-browser/releases/download/v0.1.1-161.0.1/"
                   "glyph-0.1.1-161.0.1-linux-x86_64.complete.mar",
            "size": "1024",
        }, f"patch attributes are {pt.attrib}")
        try:
            seen = client_reads(text)
            expect(len(seen) == 1 and seen[0][:2] == ("161.0.1.812", "20261207120000"),
                   f"the client would see {seen}")
        except FeedError as e:
            failures.append(f"the client would throw: {e}")

        # A Firefox version with two numbers: the update version has three.
        ini162 = make_ini(good_ini.replace("161.0.1", "162.0"), "162.ini")
        mar162 = make_mar("glyph-0.1.2-162.0-linux-x86_64.complete.mar")
        t162 = ET.fromstring(update_xml("release", "linux-x86_64", ini162, "162.0.0.900", mar162,
                                        "v0.1.2-162.0", "0.1.2-162.0"))[0]
        expect(t162.get("appVersion") == "162.0.0.900" and t162.get("platformVersion") == "162.0",
               f"on Firefox 162.0 the update is {t162.attrib}")

        # The nightly: tag nightly, display version optional.
        night = update_xml("nightly", "win64", ini, "161.0.1.813", night_mar, "nightly")
        n = ET.fromstring(night)[0]
        expect("displayVersion" not in n.attrib, "a nightly without a display version still wrote one")
        expect(n.get("detailsURL") == RELEASES + "/tag/nightly", f"nightly detailsURL is {n.get('detailsURL')}")
        expect(n[0].get("URL") == RELEASES + "/download/nightly/glyph-nightly-20261207-0123abc-win64.complete.mar",
               f"nightly URL is {n[0].get('URL')}")
        expect(len(client_reads(night)) == 1, "the client would not see the nightly update")

        # Empty: offers nothing, and the client takes it as no update.
        expect(EMPTY == '<?xml version="1.0" encoding="UTF-8"?>\n<updates></updates>\n', f"EMPTY is {EMPTY!r}")
        expect(client_reads(EMPTY) == [], "the client would see an update in the empty feed")

        # The command line: --empty writes every target of the channel, an
        # update every target of its platform, and nothing else.
        out = os.path.join(tmp, "feed")
        listed = run(["--channel", "release", "--channel", "nightly", "--out", out, "--empty"])
        written = sorted(os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
                         for d, _, fs in os.walk(out) for f in fs)
        expect(written == paths, f"--empty for both channels wrote {written}")
        expect(sorted(listed or []) == sorted(out.replace(os.sep, "/") + "/" + w for w in paths),
               f"--empty listed {listed}")
        run(["--channel", "release", "--out", out, "--platform", "win64", "--application-ini", ini,
             "--app-version", "161.0.1.812", "--mar", win_mar, "--tag", "v0.1.1-161.0.1",
             "--display-version", "0.1.1-161.0.1"])
        for c in CHANNELS:
            for pl, ts in TARGETS.items():
                for t in ts:
                    with open(os.path.join(out, feed_path(c, t)), encoding="utf-8") as f:
                        body = f.read()
                    want_update = c == "release" and pl == "win64"
                    expect((body != EMPTY) == want_update, f"{feed_path(c, t)}: update written is {body != EMPTY}")
        with open(os.path.join(out, feed_path("release", "WINNT_x86_64-msvc-x64")), encoding="utf-8") as f:
            expect('appVersion="161.0.1.812"' in f.read(), "--app-version did not reach the file")
        run(["--channel", "release", "--out", out, "--empty", "--platform", "win64"])
        with open(os.path.join(out, feed_path("release", "WINNT_x86_64-msvc-aarch64")), encoding="utf-8") as f:
            expect(f.read() == EMPTY, "--empty --platform win64 did not empty the Arm target")

        # Each refusal.
        def mk(channel="release", platform="linux-x86_64", ini_=ini, app="161.0.1.812", mar_=mar,
               tag="v0.1.1-161.0.1", display="0.1.1-161.0.1"):
            return lambda: update_xml(channel, platform, ini_, app, mar_, tag, display)

        refuses(mk(channel="beta"), "is not one of", "channel beta")
        refuses(mk(channel="Release"), "is not one of", "channel Release")
        refuses(mk(platform="win32"), "is not one of", "platform win32")
        refuses(mk(platform="macos-arm64"), "stays empty", "an update for macOS")
        refuses(mk(platform="macos-x86_64"), "stays empty", "an update for Intel Macs")

        # The update version (#68): Firefox's three numbers, then a build number.
        bad_app = "is not Firefox's version and a build number"
        refuses(mk(app="161.0.1"), bad_app, "update version without a build number (Firefox's own)")
        refuses(mk(app="161.0.1.0"), bad_app, "update version with build number 0")
        refuses(mk(app="161.0.1.0812"), bad_app, "update version with a leading zero")
        refuses(mk(app="161.0.1.812\n"), bad_app, "update version with a trailing newline")
        refuses(mk(app=" 161.0.1.812"), bad_app, "update version with a leading space")
        refuses(mk(app="161.0.1.812.1"), bad_app, "update version with five numbers")
        refuses(mk(app="161.0.1.8a"), bad_app, "update version with a letter")
        refuses(mk(app="0.1.1-161.0.1"), bad_app, "Glyph's display version as the update version")
        refuses(mk(app="161.0.2.812"), "not on Firefox 161.0.1", "update version on another Firefox")
        refuses(mk(app="162.0.0.812"), "not on Firefox 161.0.1", "update version on a newer Firefox")
        refuses(mk(app="161.0.812"), bad_app, "update version with Firefox's part cut to two numbers")
        refuses(lambda: update_xml("release", "linux-x86_64", ini162, "162.0.900", mar162, "v0.1.2-162.0",
                                   "0.1.2-162.0"), bad_app, "on 162.0, an update version 162.0.n")

        refuses(mk(display=None), "needs --display-version", "a release without a display version")
        refuses(mk(tag="v0.1.0-beta.2", display="0.1.0-161.0.1"), "v<display version>", "tag and display version disagree")
        refuses(mk(tag="v0.1.0 Beta 2", display="0.1.0 Beta 2"), "Glyph's number then the Firefox base", "display 0.1.0 Beta 2")
        refuses(mk(tag="v0.1.0-beta.2", display="0.1.0-beta.2"), "Glyph's number then the Firefox base", "display 0.1.0-beta.2")
        refuses(mk(tag="v0.1.1-161.0.1 Beta 1", display="0.1.1-161.0.1 Beta 1"), "Glyph's number then the Firefox base", "display with Beta after it")
        refuses(mk(tag="vv0.1.1-161.0.1", display="v0.1.1-161.0.1"), "Glyph's number then the Firefox base", "display with a v")
        refuses(mk(tag="v0.1.1", display="0.1.1"), "Glyph's number then the Firefox base", "display without the Firefox base")
        refuses(mk(tag="v0.01.1-161.0.1", display="0.01.1-161.0.1"), "Glyph's number then the Firefox base", "display with a leading zero")
        refuses(mk(tag="v0.1.1-161.0.1 ", display="0.1.1-161.0.1 "), "Glyph's number then the Firefox base", "display with a trailing space")
        refuses(mk(tag="v0.1.1-161.0.1\n", display="0.1.1-161.0.1\n"), "Glyph's number then the Firefox base", "display with a trailing newline")
        refuses(mk(tag="v0.1.1-162.0", display="0.1.1-162.0"), "the build is 161.0.1", "display naming another Firefox")
        refuses(mk(channel="nightly", tag="v0.1.1-161.0.1"), "tag is nightly", "a nightly under a release tag")
        refuses(mk(channel="nightly", tag="nightly", display="nightly"), "Glyph's number then the Firefox base", "a nightly display of nightly")

        # The MAR: non-empty, and named for this release (or nightly) and platform.
        refuses(mk(mar_=make_mar("glyph-0.1.1-161.0.1-linux-x86_64.complete.mar", b"")), "size 0", "an empty MAR")
        make_mar("glyph-0.1.1-161.0.1-linux-x86_64.complete.mar")
        refuses(mk(mar_=os.path.join(tmp, "x", "glyph-0.1.1-161.0.1-linux-x86_64.complete.mar")),
                "glyph-0.1.1-161.0.1-linux-x86_64.complete.mar", "a missing MAR")
        this_release = "this release's linux-x86_64 MAR is glyph-0.1.1-161.0.1-linux-x86_64.complete.mar"
        for label, name in (
            ("another platform's", "glyph-0.1.1-161.0.1-win64.complete.mar"),
            ("another version's", "glyph-0.1.0-161.0.1-linux-x86_64.complete.mar"),
            ("another Firefox base's", "glyph-0.1.1-161.0.0-linux-x86_64.complete.mar"),
            ("a partial", "glyph-0.1.1-161.0.1-linux-x86_64.partial.mar"),
            ("a nightly's", "glyph-nightly-20261207-0123abc-linux-x86_64.complete.mar"),
            ("an unprefixed", "0.1.1-161.0.1-linux-x86_64.complete.mar"),
            ("a trailing-newline", "glyph-0.1.1-161.0.1-linux-x86_64.complete.mar\n"),
        ):
            refuses(mk(mar_=os.path.join(tmp, name)), this_release, f"{label} MAR in a release")
        a_nightly = "a nightly's win64 MAR is glyph-nightly-<YYYYMMDD>-<sha7>-win64.complete.mar"
        for label, name in (
            ("another platform's", "glyph-nightly-20261207-0123abc-linux-x86_64.complete.mar"),
            ("a release's", "glyph-0.1.1-161.0.1-win64.complete.mar"),
            ("a short date", "glyph-nightly-2026127-0123abc-win64.complete.mar"),
            ("an upper-case sha", "glyph-nightly-20261207-0123ABC-win64.complete.mar"),
            ("a long sha", "glyph-nightly-20261207-0123abcd-win64.complete.mar"),
            ("a no-prefix", "nightly-20261207-0123abc-win64.complete.mar"),
            ("a partial", "glyph-nightly-20261207-0123abc-win64.partial.mar"),
            ("a trailing-newline", "glyph-nightly-20261207-0123abc-win64.complete.mar\n"),
            ("a newline in the stem", "glyph-nightly-20261207-0123abc\n-win64.complete.mar"),
        ):
            refuses(lambda name=name: update_xml("nightly", "win64", ini, "161.0.1.813", os.path.join(tmp, name),
                                                 "nightly"), a_nightly, f"{label} MAR in the nightly")

        for label, body, frag in (
            ("no BuildID", good_ini.replace("BuildID=20261207120000\n", ""), "no [App] BuildID"),
            ("a short BuildID", good_ini.replace("20261207120000", "2026120712"), "not 14 digits"),
            ("an empty BuildID", good_ini.replace("20261207120000", ""), "no [App] BuildID"),
            ("no [Gecko]", good_ini.split("[Gecko]")[0], "no [Gecko] MaxVersion"),
            ("a bad MaxVersion", good_ini.replace("MaxVersion=161.0.1", "MaxVersion=161.0.1a1"), "[Gecko] MaxVersion"),
            ("not an ini file", "Version=161.0.1\n", "cannot read"),
        ):
            refuses(mk(ini_=make_ini(body, "bad.ini")), frag, f"application.ini with {label}")
        refuses(lambda: run(["--channel", "release", "--out", out, "--empty", "--tag", "nightly"]),
                "--empty takes only", "--empty with --tag")
        refuses(lambda: run(["--channel", "release", "--out", out, "--empty", "--app-version", "161.0.1.812"]),
                "--empty takes only", "--empty with --app-version")
        refuses(lambda: run(["--channel", "release", "--channel", "nightly", "--out", out, "--platform", "win64",
                             "--application-ini", ini, "--app-version", "161.0.1.812", "--mar", mar,
                             "--tag", "nightly"]),
                "one --channel and one --platform", "an update for two channels")
        refuses(lambda: run(["--channel", "release", "--out", out, "--platform", "win64", "--application-ini", ini,
                             "--app-version", "161.0.1.812", "--tag", "v0.1.1-161.0.1"]),
                "missing --mar", "an update without --mar")
        refuses(lambda: run(["--channel", "release", "--out", out, "--platform", "win64", "--application-ini", ini,
                             "--mar", win_mar, "--tag", "v0.1.1-161.0.1"]),
                "missing --app-version", "an update without --app-version")
        refuses(lambda: run(["--channel", "beta", "--out", out, "--empty"]), "is not one of", "--empty on channel beta")
        refuses(lambda: run(["--channel", "release", "--out", out, "--empty", "--platform", "win32"]),
                "is not one of", "--empty on platform win32")

    # The client model itself rejects what Firefox rejects, or it proves nothing.
    update_like = (
        '<updates><update type="minor" appVersion="161.0.1.812" buildID="20261207120000">'
        '<patch type="complete" URL="https://example.invalid/a.complete.mar" size="1"/></update></updates>'
    )
    expect(len(client_reads(update_like)) == 1, "the client model rejects a good update")
    for label, bad in (
        ("no type", update_like.replace('type="minor" ', "")),
        ("type beta", update_like.replace('type="minor"', 'type="beta"')),
        ("no appVersion", update_like.replace('appVersion="161.0.1.812" ', "")),
        ("no buildID", update_like.replace(' buildID="20261207120000"', "")),
        ("size 0", update_like.replace('size="1"', 'size="0"')),
        ("a partial patch only", update_like.replace('type="complete"', 'type="partial"')),
        ("an <item> in place of <update>", update_like.replace("<update ", "<item ").replace("</update>", "</item>")),
        ("an <update> outside <updates>", update_like.replace("<updates>", "<feed>").replace("</updates>", "</feed>")),
    ):
        try:
            if client_reads(bad):
                failures.append(f"the client model takes an update with {label}")
        except FeedError:
            pass

    if failures:
        for f in failures:
            print("feed selftest: " + f, file=sys.stderr)
        return 1
    print("feed selftest: ok")
    return 0


def main(argv):
    if argv[:1] == ["selftest"]:
        return selftest()
    if argv[:1] == ["targets"]:
        for c in CHANNELS:
            for pl, ts in TARGETS.items():
                for t in ts:
                    note = "" if OFFERS_UPDATES[pl] else "  (always empty)"
                    print(feed_path(c, t).replace(os.sep, "/") + note)
        return 0
    try:
        for path in run(argv):
            print(path)
    except FeedError as e:
        print(f"feed.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
