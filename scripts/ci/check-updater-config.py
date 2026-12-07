#!/usr/bin/env python3
"""Check what configure decided about the updater, from its own record.

    scripts/ci/check-updater-config.py OBJDIR CHANNEL [--windows]

Reads OBJDIR/config.status.json, which `./mach configure` writes with every
value it set (configure.py, config_status), and checks the build has the
updater the way build/mozconfig asks once scripts/updater.sh opened the gate:

  - MOZ_UPDATER on, on Firefox's release update channel;
  - MAR_CHANNEL_ID and ACCEPTED_MAR_CHANNEL_IDS both glyph-CHANNEL
    (build/moz.configure/update-programs.configure:146-160);
  - MAR signatures verified (MOZ_VERIFY_MAR_SIGNATURE), so not
    --enable-unverified-updates (update-programs.configure:46-74);
  - with --windows: no maintenance service and no update agent
    (build/mozconfig.win64; update-programs.configure:189-253), and no BITS
    downloads (toolkit/moz.configure:2181-2196).

Exits 1 on any failure.
"""

import json
import sys
from pathlib import Path


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    windows = "--windows" in argv
    if len(args) != 2 or set(a for a in argv if a.startswith("--")) - {"--windows"}:
        print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
        return 2
    objdir, channel = Path(args[0]), args[1]
    substs = json.loads((objdir / "config.status.json").read_text(encoding="utf-8"))["substs"]

    def value(name):
        v = substs.get(name)
        return "" if v in (None, False) else str(v)

    expect = [
        ("MOZ_UPDATER", lambda v: v not in ("", "0"), "on"),
        ("MOZ_UPDATE_CHANNEL", lambda v: v == "release", "release"),
        ("MAR_CHANNEL_ID", lambda v: v == f"glyph-{channel}", f"glyph-{channel}"),
        ("ACCEPTED_MAR_CHANNEL_IDS", lambda v: v == f"glyph-{channel}", f"glyph-{channel}"),
        ("MOZ_VERIFY_MAR_SIGNATURE", lambda v: v not in ("", "0"), "on"),
        ("DISABLE_UPDATER_AUTHENTICODE_CHECK", lambda v: v in ("", "0"), "off"),
    ]
    if windows:
        expect += [
            ("MOZ_MAINTENANCE_SERVICE", lambda v: v in ("", "0"), "off"),
            ("MOZ_UPDATE_AGENT", lambda v: v in ("", "0"), "off"),
            ("MOZ_BITS_DOWNLOAD", lambda v: v in ("", "0"), "off"),
        ]
    failures = 0
    for name, good, want in expect:
        v = value(name)
        if good(v):
            print(f"PASS  {name} = {v!r} ({want})")
        else:
            print(f"FAIL  {name} = {v!r}, expected {want}")
            failures += 1
    if failures:
        print(f"check-updater-config FAILED: {failures}")
        return 1
    print("check-updater-config passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
