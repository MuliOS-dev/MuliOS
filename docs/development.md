# Development Guide

This document explains how the MuliOS-Arch repository is organized, how its
components interact, and how the day-to-day development workflow operates. It is
intended for developers who are building, modifying, or extending MuliOS-Arch.

## Repository Structure

```
MuliOS-Arch/
├── profile/                    # ArchISO profile used to build the ISO
│   ├── profiledef.sh           # ISO metadata, boot modes, file permissions
│   ├── packages.x86_64         # Packages installed into the live environment
│   ├── pacman.conf.in          # Pacman template rendered by build.sh
│   ├── packages/               # Ignored local repo (aluminium, essential-de, niri-mulios, kernel)
│   ├── airootfs/               # Files copied into the live root filesystem
│   ├── efiboot/                # UEFI GRUB boot configuration
│   ├── grub/                   # GRUB configuration
│   └── syslinux/               # BIOS (legacy) boot configuration
│
├── packaging/                  # Local package recipes built from source
│   ├── aluminium/PKGBUILD
│   ├── essential-de/PKGBUILD
│   └── niri-mulios/PKGBUILD
│
├── taskmanager/                # Rust task manager source
│
├── scripts/                    # Build and maintenance automation
│   ├── build-packages.sh       # Builds local desktop packages and refreshes repo
│   ├── build.sh                # Builds the ISO using mkarchiso
│   ├── refresh-local-repo.sh   # Selects newest archives and rebuilds mulios.db
│   ├── prepare.sh              # Delegates to build.sh
│   └── test.sh                 # Static checks, integration contracts and cleanup
│
├── docs/                       # Project documentation and test evidence
│   └── evidence/phase7/        # Phase 7 VM and installation evidence
│
└── output/                     # Generated ISO images (ignored)
```

## How the Components Interact

MuliOS-Arch assembles an Arch Linux live/install image from several pieces:

1. **`profile/`** defines the base of the ISO. `profiledef.sh` controls ISO
   metadata and file permissions. `packages.x86_64` determines what is installed
   into the live root filesystem, and `pacman.conf.in` controls repositories,
   including the rendered `file://` URL for `profile/packages/`.

2. **`packaging/`** defines the source-built MuliOS desktop packages. They are
   installed into the live image and are then present on installed systems
   because the installer copies the live system. `scripts/build-packages.sh`
   builds `aluminium`, `essential-de` and `niri-mulios` and refreshes the local
   package database.

3. **`airootfs/`** is overlaid onto the live filesystem after packages are
   installed. It supplies:
   - **Installers and tools:** `opt/mulios-installer/`, `opt/mulios-changelog/`,
     `usr/local/bin/mupdate`, `usr/local/bin/mulios-taskmanager`,
     `usr/local/bin/mulios-credits` and the launcher wrappers.
   - **Login and session:** `etc/greetd/config.toml` (live autologin),
     `usr/local/bin/essential-session` (and compatibility wrapper `mulios-session`), `usr/local/bin/mulios-logout`,
     `usr/local/bin/mulios-polkit-agent`, the greetd/display-manager symlink
     and `usr/share/wayland-sessions/essential.desktop`.
   - **Desktop defaults:** `etc/skel/.config/niri/` (config and
     `essential-glass.kdl`), `etc/skel/.config/essential-de/` (layout and
     appearance), and `/usr/share/mulios/niri/` fallback configuration.
   - **System integration:** `etc/xdg/xdg-desktop-portal/` portal configuration,
     systemd service enablement symlinks, Fastfetch configuration, desktop
     entries, branding, wallpaper and Plymouth assets.

4. **`scripts/`** ties everything together. `build-packages.sh` builds the
   local packages, `refresh-local-repo.sh` maintains `mulios.db`, `build.sh`
   renders the staged profile and invokes `mkarchiso`, and `test.sh` validates
   requirements and contracts.

In short: **`profile/`** defines what goes into the ISO, **`packaging/`**
produces the desktop stack from source, **`airootfs/`** configures MuliOS
behavior and defaults, and **`scripts/`** automate build and verification.

## Desktop Configuration Locations

When changing the desktop experience, edit the installed defaults in the overlay
rather than patching the live user's home directory:

| Area | Path |
|---|---|
| niri user defaults (layout, keybinds, background-snapshot rules) | `profile/airootfs/etc/skel/.config/niri/config.kdl` |
| Aluminium blur parameters written by Essential Settings | `profile/airootfs/etc/skel/.config/niri/essential-glass.kdl` |
| Fallback niri configuration used on startup recovery | `profile/airootfs/usr/share/mulios/niri/` |
| Essential-DE layout and Liquid Glass appearance | `profile/airootfs/etc/skel/.config/essential-de/` |
| Live and installed greetd flow | `profile/airootfs/etc/greetd/config.toml`, `profile/airootfs/usr/local/bin/mulios-session`, installer worker `configure_desktop` |
| Desktop portals | `profile/airootfs/etc/xdg/xdg-desktop-portal/{portals.conf,niri-portals.conf}` |
| Enabled system services | `profile/airootfs/etc/systemd/system/` and `multi-user.target.wants/` |

Keep `config.kdl` and the fallback copy in sync, and run
`niri validate --config <path>` on both after editing. The installed slow/fallback
behavior and settings persistence must continue to work.

## Development Workflow

A typical development cycle looks like this:

1. **Identify the area of change.** Determine whether it belongs in the ArchISO
   profile (`profile/`), package recipes (`packaging/`), MuliOS components
   (`profile/airootfs/opt/`, `taskmanager/`) or build automation (`scripts/`).
   Shell, compositor and rendering engine changes belong in the independent
   Essential-DE/Aluminium/niri repositories and are consumed through packages.
2. **Make the change locally** on a feature branch, following existing
   conventions.
3. **Run static checks:** `bash scripts/test.sh`.
4. **Rebuild local packages** if packaging or source dependencies changed:
   `sudo bash scripts/build-packages.sh`.
5. **Rebuild the ISO** using `MULIOS_CHANNEL=indev bash scripts/build.sh` (see
   [`building.md`](building.md)).
6. **Test in a VM:** boot the ISO, check live Essential-DE startup without KDE,
   complete a fresh installation, boot the installed system, test logout/reboot,
   persistence, services/portals and software-rendering fallback.
7. **Iterate and submit a pull request** following [`contributing.md`](contributing.md).

## Moving Changes from Development to Testing

Because MuliOS-Arch produces a bootable system image, changes cannot be verified
through static tests alone:

1. **Static checks** — `scripts/test.sh` validates profile structure, KDE-free
   contracts, greetd/niri/Essential-DE defaults, installer/MUpdate behavior,
   syntax and desktop entries.
2. **Installer tests** — `QT_QPA_PLATFORM=offscreen python3 profile/airootfs/opt/mulios-installer/tests/test_profiles.py`.
3. **Package build** — `scripts/build-packages.sh` proves the local packages
   build reproducibly from source and refresh `mulios.db`.
4. **ISO build** — `scripts/build.sh` confirms the staged profile and package
   set compose into bootable media.
5. **VM functional test** — boot the ISO, exercise live login/desktop, install
   to a virtual disk, boot the installed system, and check desktop services,
   portals, persistence, logout and reboot. Test software-rendering fallback;
   physical GPU drivers require physical hardware testing.
6. **Review and integration** — maintainers review the change and may ask for
   additional testing. Once merged, it becomes part of the next build from
   `main`.

## Related Documentation

- [`building.md`](building.md) — how to build packages and the ISO.
- [`architecture.md`](architecture.md) — the desktop stack and build architecture.
- [`contributing.md`](contributing.md) — contribution guidelines.
- [`troubleshooting.md`](troubleshooting.md) — common issues during development.
- [`mupdate.md`](mupdate.md) — how MUpdate synchronizes files.
- [`release-process.md`](release-process.md) — preparing a release.
