# COSMIC MuliOS icon replacement test (2026-12-28)

Base: fresh Arch Linux x86_64 cloud VM (Arch cloud image), not the MuliOS
live ISO. The VM was started with SSH access for automation only.

Packages:

- Arch packages: `cosmic-session 1:1.12.0-1`, `cosmic-greeter 1:1.12.0-1`,
  `cosmic-theme-bundles 0.r4.g792870f-1`, `cosmic-terminal`, `cosmic-store`,
  `cosmic-text-editor`, `cosmic-viewer`, `cosmic-player`, `cosmic-monitor`,
  `firefox`, `greetd`, `networkmanager`, `pipewire`, `wireplumber`, `bluez`,
  `power-profiles-daemon`, `polkit`, `vulkan-swrast`.
- Local packages: `cosmic-settings 1:1.12.0-5` (default `icon_theme = "MuliOS"`
  in Dark and Light schemas) and `essential-de 0.1.0-5` (MuliOS icon theme
  with 64 symlink aliases, six MuliOS wallpapers, background defaults,
  Settings wallpaper default and 16 theme bundle background overrides).
- `cosmic-wallpapers` is not installed.

Result: `essential-de-check` passed. The icon theme is `MuliOS`
(`Inherits=Cosmic,hicolor`), with 64 valid symlinks and no dangling links.
The installed directory has 968 files: 967 regular files from the package
plus the generated `icon-theme.cache`. The pack has 964 audited SVGs and
64 relative symlink aliases.

Battery mapping verified in the VM: the COSMIC panel name
`cosmic-applet-battery-level-0-charging-symbolic`, the freedesktop name
`battery-level-0-charging-symbolic` and
`battery-empty-charging-symbolic.svg` are all present; the first two have
the same MD5 `b9a74aca494ef824215455385b138932`, and the coloured pack icon
`scalable/status/battery-empty-charging.svg` is present.

Screenshots:

- `01-cosmic-desktop-dark.png` - new user COSMIC desktop in Dark mode. Dock
  icons are MuliOS: Launcher (magnifier), Workspaces, Applications grid,
  Files (folder), Text Editor (orange pencil), Terminal (black >_), Store
  (green bag) and Settings (gear). Firefox uses its own third-party icon
  because the pack has no `firefox.svg`. The wallpaper is the stock COSMIC
  wallpaper because this test VM is not the MuliOS live image.
- `02-cosmic-greeter.png` - cosmic-greeter in the Arch test VM.
- `03-cosmic-settings-mulios-icons.png` - Settings > Desktop with MuliOS
  sidebar and page icons. The Panel, Dock and Window Management rows share
  the same drive-like pack glyph because those pack SVGs are byte-identical.
- `04-cosmic-files-mulios-icons.png` - COSMIC Files with MuliOS sidebar,
  view controls and window icons, including the Pop alias names
  (`view-grid-symbolic`, `view-list-symbolic`, folder-public).
- `05-cosmic-app-library-mulios-icons.png` - COSMIC app library showing
  MuliOS icons for Files, Media Player, Store, Terminal, Text Editor, Viewer
  and Settings, plus group folder icons.
- `dock-icons-zoom.png` - 2x crop of the desktop dock.
- `icon-audit/icon-audit.md` and `icon-audit.md` - full SVG audit report.
- `icon-audit/` - 26 contact sheets for all 964 SVGs, duplicate list
  (`duplicates.json`, 199 groups / 582 files), alias map
  (`icon-aliases.tsv`, 64 entries), comparison images, render report and
  battery mapping image.

Logs:

- `essential-de-check.log` - full passing check from the VM.
- `pacman-install-essential-de-5.log` - install of local
  `cosmic-settings 1:1.12.0-5` and `essential-de 0.1.0-5`.
- `vm-state.log` - package versions, icon theme counts, battery file and MD5
  checks, default dock favorites, dock icon lookups, all 64 aliases and the
  session process list.
- `cloud-init.log` - cloud-init completion.
