"""scripts/check-package.py checks that the running browser is Glyph to itself and Firefox to websites.

In the running browser: Services.appinfo names the application Glyph and the
vendor Glyph, while the user agent says Firefox and not Glyph.

The package's own name checks (application.ini, the executable, where the
first start makes its profile) are in scripts/check-package.py itself: it
needs them to find and start the browser.
"""

READ_BACK = """
out.appName = Services.appinfo.name;
out.appVendor = Services.appinfo.vendor;
out.userAgent = Cc["@mozilla.org/network/protocol;1?name=http"]
  .getService(Ci.nsIHttpProtocolHandler).userAgent;
"""


def check_read_back(got, core):
    ok, fail = core.ok, core.fail
    if (got["appName"], got["appVendor"]) != ("Glyph", "Glyph"):
        fail(f"Services.appinfo says name {got['appName']!r}, vendor {got['appVendor']!r}; "
             "want Glyph, Glyph")
    else:
        ok("Services.appinfo: name Glyph, vendor Glyph")
    ua = got["userAgent"]
    if " Firefox/" not in ua or "Glyph" in ua:
        fail(f"the user agent should say Firefox and not Glyph: {ua}")
    else:
        ok(f"the user agent says Firefox: {ua}")
