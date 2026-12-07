#!/usr/bin/env python3
"""Write the update feed's update.xml files (docs/release.md, section 1.7).

    scripts/release/feed.py --channel C --out DIR --empty [--platform P]...
    scripts/release/feed.py --channel C --out DIR --platform P
                            --application-ini FILE --mar FILE --tag TAG
                            [--display-version V]
    scripts/release/feed.py targets      print every path the feed serves
    scripts/release/feed.py selftest     the XML, the target list and each
                                         refusal behave

Files go to DIR/update/<channel>/<target>/update.xml, the layout of the
nich1/glyph-updates repository (docs/release.md, section 5), which the build
asks for at FEED_URL below (#57's patches/updater/010-update-url.patch).

--empty writes `<updates></updates>`, which offers nothing, for every target
of the channel (repeat --channel for both), or of the --platform given. It is
how the feed is seeded and how the owner stops a bad release spreading.

Otherwise it writes one complete update for every target of one platform:
appVersion and buildID from the build's application.ini ([App] Version and
BuildID), platformVersion from its [Gecko] MaxVersion, the MAR's size, and
the MAR's and the release page's addresses under TAG. A release's TAG is
v<display version> and its display version is Glyph's (0.1.1-161.0.1:
Glyph's number, then the Firefox base, which must be the build's); the
nightly's TAG is `nightly` and its display version is optional. Complete MARs
only, no partial ones (docs/DECISIONS.md, Updates). macOS is always empty
until the owner has tested a real update on a Mac (docs/DECISIONS.md,
Releases), so this script refuses to offer one there.

Why each attribute is written: the Firefox 161.0.1 client code that reads
it, at FIREFOX_161_0_1_RELEASE on hg.mozilla.org. U is
toolkit/mozapps/update/UpdateService.sys.mjs.

  <updates>         U:5862-5868 throws unless the document element is
                    `updates`; U:5870-5876 reads its `update` children. The
                    response's MIME type does not matter (U:5657).
  update type       U:3842-3869 keeps `minor` or `major` and skips any other
                    value, a missing one included.
  appVersion        U:1955-1963 skips an update older than the running
                    version, or equal with the same buildID; U:6986 writes it
                    to the version file the updater's downgrade check reads.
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
# run an x64 build. docs/release.md, section 1.7, has the table.
TARGETS = {
    "win64": (
        "WINNT_x86_64-msvc-x64",
        "WINNT_x86_64-msvc-aarch64",
        "WINNT_x86_64-msvc-unknown",
    ),
    "linux-x86_64": ("Linux_x86_64-gcc3",),
    "macos-arm64": ("Darwin_aarch64-gcc3",),
}

# Platforms whose feed may offer an update. macOS stays empty until the
# owner has tested a real update on a Mac (decision of 2026-12-07).
OFFERS_UPDATES = {"win64": True, "linux-x86_64": True, "macos-arm64": False}

# The update URL every build asks (#57, patches/updater/010-update-url.patch).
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

FIREFOX_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+(\.[0-9]+)?$")
BUILD_ID_RE = re.compile(r"^[0-9]{14}$")
# Glyph's number, then the Firefox base: 0.1.1-161.0.1 (docs/DECISIONS.md,
# Versions, as of 2026-12-07).
DISPLAY_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-([0-9]+\.[0-9]+(\.[0-9]+)?)$")
MAR_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.complete\.mar$")

HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n'
EMPTY = HEADER + "<updates></updates>\n"


class FeedError(Exception):
    pass


def feed_path(channel, target):
    return os.path.join("update", channel, target, "update.xml")


def feed_url(channel, target):
    return FEED_URL.replace("%CHANNEL%", channel).replace("%BUILD_TARGET%", target)


def read_application_ini(path):
    ini = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as f:
            ini.read_file(f)
    except (OSError, configparser.Error) as e:
        raise FeedError(f"{path}: cannot read: {e}")
    values = {}
    for key, section, name in (
        ("appVersion", "App", "Version"),
        ("buildID", "App", "BuildID"),
        ("platformVersion", "Gecko", "MaxVersion"),
    ):
        value = ini.get(section, name, fallback="").strip()
        if not value:
            raise FeedError(f"{path}: no [{section}] {name}")
        values[key] = value
    if not FIREFOX_VERSION_RE.match(values["appVersion"]):
        raise FeedError(f"{path}: [App] Version {values['appVersion']!r} is not a version like 161.0.1")
    if not FIREFOX_VERSION_RE.match(values["platformVersion"]):
        raise FeedError(f"{path}: [Gecko] MaxVersion {values['platformVersion']!r} is not a version like 161.0.1")
    if not BUILD_ID_RE.match(values["buildID"]):
        raise FeedError(f"{path}: [App] BuildID {values['buildID']!r} is not 14 digits")
    return values


def check_channel(channel):
    if channel not in CHANNELS:
        raise FeedError(f"channel {channel!r} is not one of {', '.join(CHANNELS)}")


def check_platform(platform):
    if platform not in TARGETS:
        raise FeedError(f"platform {platform!r} is not one of {', '.join(TARGETS)}")


def update_xml(channel, platform, ini, mar, tag, display=None):
    """The update.xml text offering MAR for one platform's targets."""
    check_channel(channel)
    check_platform(platform)
    if not OFFERS_UPDATES[platform]:
        raise FeedError(f"{platform}'s feed stays empty until a real update is tested there (use --empty)")
    values = read_application_ini(ini)

    if channel == "release":
        if display is None:
            raise FeedError("a release needs --display-version, like 0.1.1-161.0.1")
        if tag != "v" + display:
            raise FeedError(f"a release's tag is v<display version>, v{display}, not {tag!r}")
    elif tag != "nightly":
        raise FeedError(f"the nightly's tag is nightly, not {tag!r}")
    if display is not None:
        m = DISPLAY_RE.match(display)
        if not m:
            raise FeedError(f"display version {display!r} is not Glyph's number then the Firefox base, like 0.1.1-161.0.1")
        if m.group(4) != values["platformVersion"]:
            raise FeedError(f"display version {display!r} names Firefox {m.group(4)}, the build is {values['platformVersion']}")
        values["displayVersion"] = display

    name = os.path.basename(mar)
    if not MAR_NAME_RE.match(name):
        raise FeedError(f"MAR name {name!r} must be letters, digits, '.', '_' or '-' and end in .complete.mar")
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
        extra = [n for n in ("application_ini", "mar", "tag", "display_version") if getattr(a, n)]
        if extra:
            raise FeedError("--empty takes only --channel, --out and --platform, not --" + extra[0].replace("_", "-"))
        for c in a.channel:
            for pl in a.platform or TARGETS:
                for t in TARGETS[pl]:
                    written.append(write(a.out, c, t, EMPTY))
    else:
        if len(a.channel) != 1 or len(a.platform or []) != 1:
            raise FeedError("an update is written for one --channel and one --platform")
        missing = [n for n in ("application_ini", "mar", "tag") if not getattr(a, n)]
        if missing:
            raise FeedError("missing --" + missing[0].replace("_", "-"))
        text = update_xml(a.channel[0], a.platform[0], a.application_ini, a.mar, a.tag, a.display_version)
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
        patches = [pt for pt in update if pt.tag == "patch" and pt.get("size") and int(pt.get("size")) != 0]  # U:2160
        if not patches:  # U:2387-2389
            continue
        if update.get("type") not in ("minor", "major"):  # U:3842-3869
            continue
        if not update.get("appVersion") or not update.get("buildID"):  # U:1956
            continue
        complete = [pt for pt in patches if pt.get("type") == "complete"]  # U:6211
        if not complete:
            continue
        found.append((update.get("appVersion"), update.get("buildID"), complete[0]))
    return found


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
    }, f"the target list changed: {TARGETS}")
    expect(CHANNELS == ("release", "nightly"), f"the channels changed: {CHANNELS}")
    expect(OFFERS_UPDATES == {"win64": True, "linux-x86_64": True, "macos-arm64": False},
           f"which platforms offer updates changed: {OFFERS_UPDATES}")
    paths = sorted(feed_path(c, t).replace(os.sep, "/") for c in CHANNELS for ts in TARGETS.values() for t in ts)
    expect(len(set(paths)) == 10, f"expected 10 feed paths, got {paths}")
    expect(feed_url("release", "Linux_x86_64-gcc3")
           == "https://nich1.github.io/glyph-updates/update/release/Linux_x86_64-gcc3/update.xml",
           f"the feed URL is {feed_url('release', 'Linux_x86_64-gcc3')}")
    for c in CHANNELS:
        for ts in TARGETS.values():
            for t in ts:
                expect(feed_url(c, t).endswith("/" + feed_path(c, t).replace(os.sep, "/")),
                       f"{feed_path(c, t)} is not where {feed_url(c, t)} points")
    # Once the update URL patch is in the tree, it must ask for FEED_URL.
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    url_patch = os.path.join(root, URL_PATCH)
    if os.path.exists(url_patch):
        with open(url_patch, encoding="utf-8") as f:
            expect("\n+URL=" + FEED_URL + "\n" in f.read(), f"{URL_PATCH} does not set URL={FEED_URL}")

    # The docstring justifies exactly the attributes written.
    doc = __doc__
    for element, names in WRITES.items():
        for n in names:
            needle = ("patch " + n) if element == "patch" else ("update type" if n == "type" else n)
            expect(re.search(r"^  " + re.escape(needle) + r"\s", doc, re.M),
                   f"the docstring cites no client line for {element} {n}")

    with tempfile.TemporaryDirectory() as tmp:
        ini = os.path.join(tmp, "application.ini")

        def make_ini(text, name="application.ini"):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path

        good_ini = "[App]\nVendor=Glyph\nName=Glyph\nVersion=161.0.1\nBuildID=20261207120000\n\n[Gecko]\nMinVersion=161.0.1\nMaxVersion=161.0.1\n"
        make_ini(good_ini)
        mar = os.path.join(tmp, "glyph-0.1.1-161.0.1-linux-x86_64.complete.mar")
        with open(mar, "wb") as f:
            f.write(b"MAR1" + b"\0" * 1020)
        empty_mar = os.path.join(tmp, "empty.complete.mar")
        open(empty_mar, "wb").close()

        # A release update, as the client reads it.
        text = update_xml("release", "linux-x86_64", ini, mar, "v0.1.1-161.0.1", "0.1.1-161.0.1")
        root_el = ET.fromstring(text)
        expect(text.startswith(HEADER), "no XML declaration")
        expect(root_el.tag == "updates" and len(root_el) == 1, "not one update in <updates>")
        u = root_el[0]
        expect(u.tag == "update", f"child is {u.tag}")
        expect(tuple(u.attrib) == WRITES["update"], f"update attributes are {tuple(u.attrib)}")
        expect(u.attrib == {
            "type": "minor", "appVersion": "161.0.1", "displayVersion": "0.1.1-161.0.1",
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
            expect(len(seen) == 1 and seen[0][:2] == ("161.0.1", "20261207120000"),
                   f"the client would see {seen}")
        except FeedError as e:
            failures.append(f"the client would throw: {e}")

        # The nightly: tag nightly, display version optional.
        night = update_xml("nightly", "win64", ini, mar, "nightly")
        n = ET.fromstring(night)[0]
        expect("displayVersion" not in n.attrib, "a nightly without a display version still wrote one")
        expect(n.get("detailsURL") == RELEASES + "/tag/nightly", f"nightly detailsURL is {n.get('detailsURL')}")
        expect(n[0].get("URL", "").startswith(RELEASES + "/download/nightly/"), f"nightly URL is {n[0].get('URL')}")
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
             "--mar", mar, "--tag", "v0.1.1-161.0.1", "--display-version", "0.1.1-161.0.1"])
        for c in CHANNELS:
            for pl, ts in TARGETS.items():
                for t in ts:
                    with open(os.path.join(out, feed_path(c, t)), encoding="utf-8") as f:
                        body = f.read()
                    want_update = c == "release" and pl == "win64"
                    expect((body != EMPTY) == want_update, f"{feed_path(c, t)}: update written is {body != EMPTY}")
        run(["--channel", "release", "--out", out, "--empty", "--platform", "win64"])
        with open(os.path.join(out, feed_path("release", "WINNT_x86_64-msvc-aarch64")), encoding="utf-8") as f:
            expect(f.read() == EMPTY, "--empty --platform win64 did not empty the Arm target")

        # Each refusal.
        def mk(channel="release", platform="linux-x86_64", ini_=ini, mar_=mar, tag="v0.1.1-161.0.1", display="0.1.1-161.0.1"):
            return lambda: update_xml(channel, platform, ini_, mar_, tag, display)

        refuses(mk(channel="beta"), "is not one of", "channel beta")
        refuses(mk(channel="Release"), "is not one of", "channel Release")
        refuses(mk(platform="win32"), "is not one of", "platform win32")
        refuses(mk(platform="macos-arm64"), "stays empty", "an update for macOS")
        refuses(mk(display=None), "needs --display-version", "a release without a display version")
        refuses(mk(tag="v0.1.0-beta.2", display="0.1.0-161.0.1"), "v<display version>", "tag and display version disagree")
        refuses(mk(tag="v0.1.0 Beta 2", display="0.1.0 Beta 2"), "Glyph's number then the Firefox base", "display 0.1.0 Beta 2")
        refuses(mk(tag="v0.1.0-beta.2", display="0.1.0-beta.2"), "Glyph's number then the Firefox base", "display 0.1.0-beta.2")
        refuses(mk(tag="v0.1.1-161.0.1 Beta 1", display="0.1.1-161.0.1 Beta 1"), "Glyph's number then the Firefox base", "display with Beta after it")
        refuses(mk(tag="vv0.1.1-161.0.1",display="v0.1.1-161.0.1"), "Glyph's number then the Firefox base", "display with a v")
        refuses(mk(tag="v0.1.1", display="0.1.1"), "Glyph's number then the Firefox base", "display without the Firefox base")
        refuses(mk(tag="v0.01.1-161.0.1", display="0.01.1-161.0.1"), "Glyph's number then the Firefox base", "display with a leading zero")
        refuses(mk(tag="v0.1.1-161.0.1 ", display="0.1.1-161.0.1 "), "Glyph's number then the Firefox base", "display with a trailing space")
        refuses(mk(tag="v0.1.1-162.0", display="0.1.1-162.0"), "the build is 161.0.1", "display naming another Firefox")
        refuses(mk(channel="nightly", tag="v0.1.1-161.0.1"), "tag is nightly", "a nightly under a release tag")
        refuses(mk(channel="nightly", tag="nightly", display="nightly"), "Glyph's number then the Firefox base", "a nightly display of nightly")
        refuses(mk(mar_=empty_mar), "size 0", "an empty MAR")
        refuses(mk(mar_=os.path.join(tmp, "missing.complete.mar")), "missing.complete.mar", "a missing MAR")
        bad_name = os.path.join(tmp, "glyph.partial.mar")
        with open(bad_name, "wb") as f:
            f.write(b"x")
        refuses(mk(mar_=bad_name), "end in .complete.mar", "a partial MAR")
        amp_name = os.path.join(tmp, "a&b.complete.mar")
        with open(amp_name, "wb") as f:
            f.write(b"x")
        refuses(mk(mar_=amp_name), "end in .complete.mar", "a MAR name XML would need to escape")
        for label, body, frag in (
            ("no BuildID", good_ini.replace("BuildID=20261207120000\n", ""), "no [App] BuildID"),
            ("a short BuildID", good_ini.replace("20261207120000", "2026120712"), "not 14 digits"),
            ("an empty BuildID", good_ini.replace("20261207120000", ""), "no [App] BuildID"),
            ("no Version", good_ini.replace("Version=161.0.1\nBuildID", "BuildID"), "no [App] Version"),
            ("a Glyph Version", good_ini.replace("Version=161.0.1\nBuildID", "Version=0.1.1-161.0.1\nBuildID"), "[App] Version"),
            ("no [Gecko]", good_ini.split("[Gecko]")[0], "no [Gecko] MaxVersion"),
            ("a bad MaxVersion", good_ini.replace("MaxVersion=161.0.1", "MaxVersion=161.0.1a1"), "[Gecko] MaxVersion"),
            ("not an ini file", "Version=161.0.1\n", "cannot read"),
        ):
            refuses(mk(ini_=make_ini(body, "bad.ini")), frag, f"application.ini with {label}")
        refuses(lambda: run(["--channel", "release", "--out", out, "--empty", "--tag", "nightly"]),
                "--empty takes only", "--empty with --tag")
        refuses(lambda: run(["--channel", "release", "--channel", "nightly", "--out", out, "--platform", "win64",
                             "--application-ini", ini, "--mar", mar, "--tag", "nightly"]),
                "one --channel and one --platform", "an update for two channels")
        refuses(lambda: run(["--channel", "release", "--out", out, "--platform", "win64",
                             "--application-ini", ini, "--tag", "v0.1.1-161.0.1"]),
                "missing --mar", "an update without --mar")
        refuses(lambda: run(["--channel", "beta", "--out", out, "--empty"]), "is not one of", "--empty on channel beta")
        refuses(lambda: run(["--channel", "release", "--out", out, "--empty", "--platform", "win32"]),
                "is not one of", "--empty on platform win32")

    # The client model itself rejects what Firefox rejects, or it proves nothing.
    update_like = (
        '<updates><update type="minor" appVersion="161.0.1" buildID="20261207120000">'
        '<patch type="complete" URL="https://example.invalid/a.complete.mar" size="1"/></update></updates>'
    )
    expect(len(client_reads(update_like)) == 1, "the client model rejects a good update")
    for label, bad in (
        ("no type", update_like.replace('type="minor" ', "")),
        ("type beta", update_like.replace('type="minor"', 'type="beta"')),
        ("no appVersion", update_like.replace('appVersion="161.0.1" ', "")),
        ("no buildID", update_like.replace(' buildID="20261207120000"', "")),
        ("size 0", update_like.replace('size="1"', 'size="0"')),
        ("a partial patch only", update_like.replace('type="complete"', 'type="partial"')),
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
