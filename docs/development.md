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
│   ├── packages/               # Ignored local repo (cosmic-settings, essential-de, kernel)
│   ├── airootfs/               # Files copied into the live root filesystem
│   ├── efiboot/                # UEFI GRUB boot configuration
│   ├── grub/                   # GRUB configuration
│   └── syslinux/               # BIOS (legacy) boot configuration
│
├── packaging/                  # Local package recipes built from source
│   └── linux-mulios-profiles/PKGBUILD
│
├── taskmanager/                # Rust task manager source
│
├── scripts/                    # Build and maintenance automation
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

2. **`profile/packages/`** holds the local `cosmic-settings`, `essential-de`,
   `vitrine` and kernel archives built from the MuliOS Essential and kernel
   sources. `scripts/refresh-local-repo.sh` rebuilds `mulios.db`. These packages
   are installed into the live image and are present on installed systems because
   the installer copies the live system.

3. **`airootfs/`** is overlaid onto the live filesystem after packages are
   installed. It supplies:
   - **Installers and tools:** `opt/mulios-installer/`, `opt/mulios-changelog/`,
     `usr/local/bin/mupdate`, `usr/local/bin/mulios-taskmanager`,
     `usr/local/bin/mulios-credits` and the launcher wrappers.
   - **Login and session:** `etc/greetd/cosmic-greeter.toml` (live autologin),
     `usr/local/bin/mulios-polkit-agent`, the display-manager enablement and
     COSMIC session defaults.
   - **Desktop defaults:** `etc/skel/.config/cosmic/` (panel and dock layout)
     plus MuliOS theme overrides and wallpapers supplied by `essential-de`.
   - **System integration:** `etc/xdg/xdg-desktop-portal/` portal configuration,
     systemd service enablement symlinks, Fastfetch configuration, desktop
     entries, branding, wallpaper and Plymouth assets.

4. **`scripts/`** ties everything together. `refresh-local-repo.sh` maintains
   `mulios.db`, `build.sh` renders the staged profile and invokes `mkarchiso`,
   and `test.sh` validates requirements and contracts.

In short: **`profile/`** defines what goes into the ISO, the local package
archives supply COSMIC and the kernel, **`airootfs/`** configures MuliOS behavior
and defaults, and **`scripts/`** automate build and verification.

## Desktop Configuration Locations

When changing the desktop experience, edit the installed defaults in the overlay
rather than patching the live user's home directory:

| Area | Path |
|---|---|
| MuliOS COSMIC defaults, icon theme and wallpapers | `essential-de` package (built from the MuliOS Essential sources) |
| COSMIC theme, panel and dock overrides | `/usr/local/share/cosmic/` and `profile/airootfs/etc/skel/.config/cosmic/` |
| Live and installed greetd flow | `profile/airootfs/etc/greetd/cosmic-greeter.toml`, installer worker `configure_desktop` |
| Desktop portals | `profile/airootfs/etc/xdg/xdg-desktop-portal/portals.conf` and `xdg-desktop-portal-cosmic` |
| Enabled system services | `profile/airootfs/etc/systemd/system/` |

Verify changes with `scripts/test.sh`, the staged-root checks and a live VM
boot, and check that the MuliOS wallpapers, icon theme and panel layout persist
in a new user session.

## Development Workflow

A typical development cycle looks like this:

1. **Identify the area of change.** Determine whether it belongs in the ArchISO
   profile (`profile/`), package recipes (`packaging/`), MuliOS components
   (`profile/airootfs/opt/`, `taskmanager/`) or build automation (`scripts/`).
   COSMIC package additions and MuliOS defaults belong in the MuliOS Essential
   sources and are consumed through `cosmic-settings` and `essential-de`.
2. **Make the change locally** on a feature branch, following existing
   conventions.
3. **Run static checks:** `bash scripts/test.sh`.
4. **Refresh the local package repository** if package archives changed:
   `bash scripts/refresh-local-repo.sh profile/packages`.
5. **Rebuild the ISO** using `MULIOS_CHANNEL=indev bash scripts/build.sh` (see
   [`building.md`](building.md)).
6. **Test in a VM:** boot the ISO, check live COSMIC startup with MuliOS defaults without KDE,
   complete a fresh installation, boot the installed system, test logout/reboot,
   persistence, services/portals and software-rendering fallback.
7. **Iterate and submit a pull request** following [`contributing.md`](contributing.md).

## Moving Changes from Development to Testing

Because MuliOS-Arch produces a bootable system image, changes cannot be verified
through static tests alone:

1. **Static checks** — `scripts/test.sh` validates profile structure, KDE-free
   contracts, cosmic-greeter/COSMIC/MuliOS defaults, installer/MUpdate behavior,
   syntax and desktop entries.
2. **Installer tests** — `QT_QPA_PLATFORM=offscreen python3 profile/airootfs/opt/mulios-installer/tests/test_profiles.py`.
3. **Package repository** — `scripts/refresh-local-repo.sh` proves the local
   package archives resolve and refresh `mulios.db`.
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
