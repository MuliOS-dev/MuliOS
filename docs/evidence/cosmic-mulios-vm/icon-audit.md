# MuliOS icon pack audit and COSMIC mapping

Date: 2026-12-28

## Pack audit

Path audited: `C:\Users\Delfraissy\Pictures\27.xx-design\icons\MuliOS`
(copied in the project as `assets/icons/MuliOS`).

- 964 regular SVG files: all parse as XML, all render with `rsvg-convert`,
  0 failures, 0 blank images. Every SVG was rendered into a labeled contact
  sheet (26 sheets, all cells checked in a four-worker visual/name review).
- 199 groups of byte-identical files cover 582 of the 964 SVGs. This includes
  intentional per-size/state sets, but also mismatched artwork.
- Pack files were not modified. The only additions are 64 relative symlink
  aliases under `assets/icons/MuliOS` (see `icon-aliases.tsv`).

### Name and appearance problems found in the pack

The review found no misspelled or truncated labels, but many pack SVGs reuse
the same drawing under unrelated names or show a picture that does not match
the name:

- Battery levels share artwork between distinct states (for example
  `battery-level-50-charging` and `battery-level-60-charging` are identical;
  limited levels 5 and 10 share art in several places).
- `network-wired-*` names reuse wireless/status glyphs or unrelated circle
  glyphs (`network-wired-no-route` equals `dialog-question`, `system-help`
  and `help-browser`; symbolic `network-wired-acquiring` equals
  `view-more-horizontal`).
- `preferences-dock`, `preferences-touchpad`, `input-touchpad`, `disks` and
  hard-disk icons are byte-identical (drive glyph where a dock or touchpad
  icon is expected).
- `scanner-symbolic` uses crop/zoom brackets (same as `view-fit`,
  `zoom-original`, `screenshot-selection`).
- `audio-card-usb-symbolic` uses a floppy/disk glyph (same as save and drive
  icons).
- `radio`, `toggle-off` and `user-offline` share the same circle glyph, which
  also matches `media-record-symbolic`.
- Mail marks conflict: `mail-mark-important` equals `mail-mark-unread`, and
  `mail-mark-junk` equals `process-stop`.
- `x-office` duplicates generic text-document artwork.
- `cosmic-applet-battery-display-brightness-*` equals display-brightness and
  `weather-clear-symbolic`.

The full byte-identical list is in `duplicates.json`.

## COSMIC mapping

COSMIC 1.12 packages and the Pop theme were extracted for lookup analysis
(`cosmic-icon-analysis.json`, `pop-missing-in-binaries.json`):

- Stock Cosmic theme names: 665/665 already present in MuliOS.
- Missing hicolor names used by COSMIC: 40 (22 COSMIC app/panel IDs,
  3 screenshot action names, 15 illustration names).
- Pop-only names still looked up by COSMIC 1.12 binaries: 24.

The 64 aliases map those names to genuine pack SVGs. Highlights:

- `com.system76.CosmicSettings` -> `scalable/categories/preferences-system.svg`
- `com.system76.CosmicFiles` -> `scalable/apps/system-file-manager.svg`
- `com.system76.CosmicTerm` -> `scalable/apps/utilities-terminal.svg`
- `com.system76.CosmicStore` -> `scalable/apps/system-software-install.svg`
- `com.system76.CosmicLauncher` / `PanelLauncherButton` ->
  `scalable/actions/zoom-in.svg`
- `com.system76.CosmicPanelWorkspacesButton` ->
  `scalable/categories/preferences-workspaces.svg`
- `com.system76.CosmicAppletMinimize` ->
  `scalable/apps/preferences-dock.svg`
- `com.system76.CosmicAppletStatusArea` ->
  `scalable/status/notification-new.svg`
- `illustration-*` names -> existing MuliOS app/category/weather icons.
- `image-missing` -> `scalable/status/dialog-error.svg`, playlist repeat
  names -> MuliOS media-repeat icons, and other Pop-only names map to the
  closest existing pack SVG (see `icon-aliases.tsv`).

### Drained battery charging example

COSMIC's battery applet formats the icon name
`cosmic-applet-battery-level-<percent>-<limited><charging>-symbolic`.
For 0% charging it requests
`cosmic-applet-battery-level-0-charging-symbolic` (also
`battery-level-0-charging-symbolic` and
`battery-empty-charging-symbolic`). The pack already contains those names in
`symbolic/status/`, and all three files have the same artwork as
`battery-empty-charging-symbolic.svg`. The pack also contains the coloured
`scalable/status/battery-empty-charging.svg`. See
`battery-charging-mapping.png`.

## Package and verification

- `assets/icons/MuliOS`: 967 regular files + 64 relative symlinks.
- `essential-de 0.1.0-5` built with `makepkg`; `check()` requires 64 valid
  symlinks with present targets and the battery icon files.
- `essential-de-check` validates all 64 aliases and no dangling links.
- Fresh Arch cloud VM test with local `cosmic-settings 1:1.12.0-5` and
  `essential-de 0.1.0-5`: `essential-de-check` passed; the installed theme
  has 64 aliases with no dangling links, and the dock, Settings, Files and
  app library show MuliOS artwork for COSMIC apps. The COSMIC battery name
  `cosmic-applet-battery-level-0-charging-symbolic` has the same MD5 as
  `battery-empty-charging-symbolic.svg` (`b9a74aca494ef824215455385b138932`).
  Logs and screenshots are in the parent folder; the report is also at
  `../icon-audit.md`.
- The pack has no `firefox.svg`, so Firefox in the clean Arch VM uses its
  own icon from the inherited hicolor theme. `firefox` is a third-party app,
  not a COSMIC icon.

## Evidence index

- `contact-sheets/`: 26 labeled sheets of all 964 pack SVGs.
- `duplicates.json`: 199 duplicate groups.
- `icon-aliases.tsv`: all 64 name-to-SVG mappings.
- `compare-missing-*.png`, `compare-pop-extra-*.png`: visual checks of the
  missing and Pop-only names before aliasing.
- `battery-charging-mapping.png`: the drained charging battery names.
- `render-report.json`: render result for every SVG.
