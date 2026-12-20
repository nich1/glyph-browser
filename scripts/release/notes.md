Glyph @VERSION@, a privacy-focused desktop browser, based on Firefox @FIREFOX@.@BETA_LINE@

**Changes since @PREV@**

@CHANGES@

**Windows** (10 and 11, 64-bit): `glyph-@VERSION@-win64-setup.exe`. Builds aren't code-signed yet, so Windows SmartScreen may warn you: choose More info, then Run anyway. Glyph installs for your account only. To install it for all users, in Program Files, see [Installing for all users](https://github.com/@REPO@#installing-for-all-users); every update will then ask for administrator permission.

**macOS**: `glyph-@VERSION@-macos-arm64.dmg` for Macs with Apple silicon (M1 and later), `glyph-@VERSION@-macos-x86_64.dmg` for Intel Macs. Not sure which Mac you have? Apple menu, About This Mac: "Chip" means Apple silicon, "Processor" means Intel.

> **macOS: the first time you open Glyph.** Glyph isn't signed by Apple yet, so macOS stops it the first time. Open the disk image, drag Glyph to Applications and open it. When macOS says it can't verify Glyph, choose Done. Open System Settings, then Privacy & Security, scroll down to Security, and choose Open Anyway next to the message about Glyph. Confirm with your password. You only do this once per install.

Glyph on macOS doesn't update itself yet: install each new release from its disk image.

**Linux** (x86-64): `glyph-@VERSION@-linux-x86_64.tar.xz`. Extract it and run `glyph` in the extracted folder. Or install the Flatpak, `glyph-@VERSION@-linux-x86_64.flatpak`, with `flatpak install --user glyph-@VERSION@-linux-x86_64.flatpak` (Flatpak offers the runtime it needs from Flathub) and start Glyph from your applications menu. Glyph isn't on Flathub, and the Flatpak doesn't update itself: install each new release's bundle the same way.

**Updates.** Installed Glyph on Windows and the Linux tarball check for a new release every 6 hours, download it in the background and install it when you restart Glyph. The `.complete.mar` files are those updates, signed with Glyph's key.

**Verify the download** against `SHA256SUMS`:
- Windows (PowerShell): `Get-FileHash .\glyph-@VERSION@-win64-setup.exe`
- macOS: `shasum -a 256 glyph-@VERSION@-macos-arm64.dmg` (or `-macos-x86_64.dmg` on an Intel Mac)
- Linux: `sha256sum -c --ignore-missing SHA256SUMS`

Built by CI from @SHA@ (run @RUN@).
