"""Branding: the build calls itself Glyph by Glyph, and its user agent still says Firefox.

Static: application.ini names the vendor Glyph and the application Glyph
(these decide the profile folder) with remoting name glyph, and has no
Profile= line (build/mozconfig, patches/branding/).

Runtime: Services.appinfo says name Glyph, vendor Glyph; the user agent says
Firefox and not Glyph (patches/branding/020-ua-name-firefox.patch).
"""

import configparser

# application.ini [App] values set by build/mozconfig and patches/branding/.
# Vendor and Name make the profile folder; a Profile= line would override them.
APP_INI = {"Vendor": "Glyph", "Name": "Glyph", "RemotingName": "glyph"}


def static_checks(pkg, core):
    data = pkg.read("application.ini")
    if data is None:
        core.fail("application.ini is not in the package root")
        return
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    ini.read_string(data.decode())
    app = ini["App"] if ini.has_section("App") else {}
    bad = [f"{k}={app.get(k)!r}, want {v!r}" for k, v in APP_INI.items() if app.get(k) != v]
    if "Profile" in app:
        bad.append(f"Profile={app['Profile']!r} is set; it would override Vendor and Name")
    if bad:
        core.fail("application.ini: " + "; ".join(bad))
    else:
        core.ok("application.ini names vendor Glyph, application Glyph, remoting name glyph")


READ_BACK = """
return {
  appName: Services.appinfo.name,
  appVendor: Services.appinfo.vendor,
  userAgent: Cc["@mozilla.org/network/protocol;1?name=http"]
    .getService(Ci.nsIHttpProtocolHandler).userAgent,
};
"""


def runtime_checks(got, client, core):
    if (got["appName"], got["appVendor"]) != ("Glyph", "Glyph"):
        core.fail(f"Services.appinfo says name {got['appName']!r}, vendor {got['appVendor']!r}; "
                  "want Glyph, Glyph")
    else:
        core.ok("Services.appinfo: name Glyph, vendor Glyph")
    ua = got["userAgent"]
    if " Firefox/" not in ua or "Glyph" in ua:
        core.fail(f"the user agent should say Firefox and not Glyph: {ua}")
    else:
        core.ok(f"the user agent says Firefox: {ua}")
