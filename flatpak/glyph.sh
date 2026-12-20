#!/bin/bash
# Starts Glyph inside the Flatpak, as Firefox 162.0.1's Flatpak starts Firefox
# (browser/installer/linux/app/flatpak/files/bin/firefox.in): temporary
# files in the app's own cache folder, and the app ID as the window's
# class and Wayland app ID, so desktops match the window to
# io.github.nich1.Glyph.desktop.
export TMPDIR="$XDG_CACHE_HOME/tmp"
exec /app/lib/glyph/glyph --name io.github.nich1.Glyph "$@"
