# Glyph branding

Glyph's names, icons and installer art. `scripts/apply.sh` copies this
directory to `browser/branding/glyph/` in the Firefox source, and
`build/mozconfig` selects it with `--with-branding=browser/branding/glyph`.
Its layout follows Firefox's `browser/branding/unofficial/`.

## The icons

Every image here is drawn from Glyph's logo by `scripts/make-icons.py`: a
ring in three arcs (cyan, yellow, magenta) around an angular G shaded from
cyan to yellow. The script holds the logo as geometry measured on the owner's
artwork, so each size is drawn sharp; taskbar sizes (32 px and under) get a
thicker ring and wider gaps so it still reads at 16 px. Application icons put
the logo on a black disc, which shows on light and dark taskbars; tiles and
installer art put it on black; private-window files use deep purple
(`#240840`). `content/about-logo.svg` is the logo as vector art.

To change an icon, change the script and run it again, then commit the files
it writes. Firefox's build looks the files up by name, so the names stay even
where they say `firefox` (`firefox.ico`, `firefox.icns`,
`content/firefox-wordmark.svg`). The wordmarks are still plain text in a
system font.

| File | Size and format | Shown |
|---|---|---|
| `default16.png` ... `default256.png` | 16, 22, 24, 32, 48, 64, 128, 256 px square PNG | Linux window and taskbar icon; also `chrome://branding/content/icon*.png` in the UI |
| `firefox.ico` | ICO with 16, 20, 24, 32, 40, 48, 64 (32-bit) and 256 (PNG) | Windows executable, taskbar and shortcut icon; its 16, 32, 48 and 256 images also replace the installer file's icon (`scripts/winicon.py`) |
| `firefox64.ico` | ICO with 16, 32, 48, 64 | Windows installer icon |
| `document.ico`, `document_pdf.ico` | ICO with 16, 32, 48, 256 / 256 only | Windows icon for HTML and PDF files |
| `newtab.ico`, `newwindow.ico` | ICO with 16, 32 | Windows jump-list entries |
| `pbmode.ico` | ICO with 16, 20, 24, 32, 40, 48, 256 | Windows private-window icon |
| `firefox.icns`, `document.icns`, `disk.icns` | ICNS, 16 to 1024 px | macOS app, document and disk-image icons |
| `VisualElements_150.png`, `VisualElements_70.png` | 300 and 142 px | Windows Start tiles |
| `PrivateBrowsing_150.png`, `PrivateBrowsing_70.png` | 300 and 142 px | Windows Start tiles, private window |
| `msix/Assets/*.png` | sizes as named | Windows MSIX package (not built yet) |
| `wizHeader.bmp`, `wizHeaderRTL.bmp` | 150 x 57, 24-bit BMP | Windows installer header |
| `wizWatermark.bmp` | 164 x 314, 24-bit BMP | Windows installer side panel |
| `background.png` | 1440 x 880 | macOS disk-image window background |
| `content/about-logo.png`, `@2x` | 192 and 384 px | About dialog, about: pages |
| `content/about-logo-private.png`, `@2x` | 192 and 384 px | Private-window pages |
| `content/about-logo.svg` | SVG | about: pages |
| `content/about-wordmark.svg`, `content/firefox-wordmark.svg` | SVG drawn with `fill="context-fill"` | Name in the About dialog and on the private-window page |
| `content/about.png` | 300 x 236 | About dialog background |
| `content/document_pdf.svg` | SVG | PDF download prompt |

The Windows tile colours are in `firefox.VisualElementsManifest.xml` and
`private_browsing.VisualElementsManifest.xml`, and the About dialog colours in
`content/aboutDialog.css`; they match the black and deep purple above.

## Files not here

- `Assets.car`, the macOS app-icon catalogue (Firefox 161 copies it into the
  app, `browser/app/moz.build`), and `dsstore`, the disk-image window layout,
  can only be made on a Mac (`actool`, Finder). Until Glyph has its own,
  `scripts/apply.sh` copies them from Firefox's `browser/branding/unofficial/`,
  which carries no Firefox trademark. On recent macOS the app icon comes from
  `Assets.car`, so a Mac build shows unofficial's icon there, not Glyph's.
- `stubinstaller/`: Firefox only builds the stub installer for 32-bit Windows
  (`browser/moz.configure`, `requires_stub_installer`), which Glyph doesn't ship.

## Names

| Name | Value | Set in |
|---|---|---|
| Display name (`MOZ_APP_DISPLAYNAME`) | Glyph | `configure.sh` |
| macOS bundle (`MOZ_MACBUNDLE_ID`) | `glyph`, so `org.mozilla.glyph`, `Glyph.app` | `configure.sh` |
| Strings in the UI | Glyph | `locales/en-US/brand.ftl`, `brand.properties` |
| Basename (`MOZ_APP_BASENAME`, application.ini `Name`) | Glyph | `build/mozconfig` |
| Vendor (`MOZ_APP_VENDOR`, application.ini `Vendor`) | Glyph | `patches/branding/010-app-vendor-glyph.patch` |
| Remoting name (`MOZ_APP_REMOTINGNAME`) | `glyph` | `build/mozconfig` |
| Executable and package (`MOZ_APP_NAME`) | `glyph`: `glyph.exe`, `glyph-*.tar.xz`, `glyph-*.win64.zip`, `glyph-*.win64.installer.exe` | `build/mozconfig` |
| Windows app manifest | `glyph.exe.manifest`, Firefox's with the names changed | `scripts/apply.sh` |
| Windows installer: folder, Start menu, Settings > Apps, publisher | Glyph (`%LOCALAPPDATA%\Programs\Glyph`, per user: `patches/updater/020-windows-per-user-install.patch`) | `branding.nsi`, `patches/branding/040-installer-names-glyph.patch` |
| Windows registry keys of the installer and browser | `Software\Glyph\Glyph` (launcher, installer prefs), `Software\Mozilla\Glyph` (taskbar IDs) | `patches/branding/060-registry-keys-glyph.patch` |
| Name in the user agent (`MOZ_APP_UA_NAME`) | Firefox | `patches/branding/020-ua-name-firefox.patch` |

Vendor and basename decide where the profile lives, so Glyph never shares
a folder with Firefox: `%APPDATA%\Glyph\Glyph` on Windows,
`~/Library/Application Support/Glyph` on macOS, and `~/.config/glyph/glyph`
on Linux.
