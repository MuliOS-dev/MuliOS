# Phase 8 evidence — MuliOS integration

Date: 20 December 2026. Environment: WSL2 Arch Linux, software rendering
(lavapipe/llvmpipe), headless patched niri harness at 1440x900. No physical
hardware validation is claimed.

## Changes verified

- Niri configs (`profile/airootfs/etc/skel/.config/niri/config.kdl` and
  `profile/airootfs/usr/share/mulios/niri/config.kdl`) start `essential-de`,
  `essential-notifications`, `essential-widgets`, `essential-idle`,
  `mulios-polkit-agent` and `blueman-applet`; `Mod+Alt+L` runs
  `essential-de --lock`; Vitrine has a Liquid Glass window rule.
- `essential-lock.desktop` runs `essential-lock`.
- `profile/packages.x86_64` adds `vitrine` and the GStreamer stack
  (`gst-plugins-base/good/bad/ugly`, `gst-libav`, `gst-plugin-va`) and removes
  `mako`, `swaylock` and `swayidle`.
- `packaging/essential-de/PKGBUILD` builds/installs all six Essential binaries
  and declares their runtime dependencies; new `packaging/vitrine/PKGBUILD`;
  `scripts/build-packages.sh` builds Vitrine from `MULIOS_VITRINE_SRC` or
  `$source_root/Vitrine`.
- Installer worker requires the `vitrine` package and binaries; desktop page
  reflects the new stack.
- Default `~/.config/essential-de/wallpaper.toml` added to skel.
- `scripts/test.sh` checks the new packages, binaries, configs and scripts.

## Validation

- `bash scripts/test.sh` — all static checks passed
  (`logs/mulios-static-test.log`).
- `niri validate` on both niri configs — passed
  (`logs/mulios-niri-validate.log`).
- `python3 -m py_compile` on modified installer files and `bash -n` on
  `scripts/build-packages.sh` — passed.
- Live nested QA under `dbus-run-session` with headless niri: shell panel,
  desktop icons, widgets, notification toast, Settings, Vitrine and lock screen
  all rendered; screenshots in `screenshots/` and full log in
  `logs/nested-qa.log`.

## Limits

- The MuliOS ISO was not rebuilt and no VM/physical boot was run in this phase.
- Package builds (`makepkg`) were not run; packaging changes were validated by
  static checks and by `cargo build --release --locked` in the source repos.
- Live validation used software rendering and a headless nested compositor.
  Wi-Fi, Bluetooth, power profiles, PAM unlock success and privileged package
  installation were not exercised against physical hardware.
