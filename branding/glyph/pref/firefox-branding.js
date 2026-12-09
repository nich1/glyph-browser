/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

// Glyph's branding-specific prefs. Firefox's build requires this file name
// (browser/branding/branding-common.mozbuild).

pref("startup.homepage_override_url", "");
// A new profile opens about:welcome, which shows Glyph's first-run screens
// (patches/ui/120-first-run-screens.patch), as Firefox's official branding
// does.
pref("startup.homepage_welcome_url", "about:welcome");
pref("startup.homepage_welcome_url.additional", "");

// Number of usages of the web console.
// If this is less than 5, then pasting code into the web console is disabled.
// 0 keeps Firefox's self-XSS protection, as Firefox's release branding does.
pref("devtools.selfxss.count", 0);

// No app.update.* prefs here: settings/glyph.cfg sets the ones Firefox keeps
// in branding (interval, wait times, manual and details URLs), next to the
// other update settings.
