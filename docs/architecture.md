# Architecture

This document describes the technical architecture of MuliOS-Arch: how the Arch
Linux base, ArchISO profile, MuliOS desktop packages, installer and MuliOS
tooling fit together to produce a bootable, installable operating system image.

## Overview

MuliOS-Arch is a **custom ArchISO profile and system layer** built on top of
standard Arch Linux packages, assembled with `archiso`. In addition to stock Arch
packages, MuliOS builds a small local package repository from source for the
desktop stack and layers configuration, branding and tools on top of it.

```
┌──────────────────────────────────────────────────────┐
│                    Arch Linux Base                    │
│            (official packages & repositories)         │
└──────────────────────────┬───────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────┐
│              MuliOS Local Packages                   │
│  aluminium · essential-de · niri-mulios · linux-mulios│
│  (built from source with packaging/*/PKGBUILD)        │
└──────────────────────────┬───────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────┐
│                   ArchISO Profile                    │
│  profile/ (profiledef.sh, packages.x86_64,           │
│  pacman.conf.in, airootfs/, boot configs)            │
└──────────────────────────┬───────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────┐
│                  MuliOS ISO Image                    │
│  live Essential-DE session + MuliOS Installer        │
└──────────────────────────────────────────────────────┘
```

## Arch Linux Base

MuliOS-Arch uses official Arch Linux packages as its foundation through the
repositories configured in `profile/pacman.conf.in`. A local repository at
`profile/packages/` (using `file://` during image builds) provides the MuliOS
packages built from source:

* **`aluminium`** — native Rust graphics engine, shaders, protocols and QA helper from the Aluminium source tree.
* **`essential-de`** — Essential-DE shell, panel, launcher and settings binaries from the Essential-DE source tree, linked against Aluminium.
* **`niri-mulios`** — niri v26.04 built with the Aluminium `ext-background-snapshot-v1` patch; it provides and conflicts with `niri`.
* **`linux-mulios*`** — MuliOS kernel packages already present in the local repository.

Package recipes live under `packaging/`. `scripts/build-packages.sh` builds the
three desktop packages from their source checkouts, copies the archives into
`profile/packages/` and refreshes `mulios.db` with `scripts/refresh-local-repo.sh`.
The archives and local database are build inputs and are ignored by Git.

## ArchISO Profile

The `profile/` directory is a standard [ArchISO](https://wiki.archlinux.org/title/Archiso)
profile, built using `mkarchiso`:

- **`profiledef.sh`** — ISO metadata, build modes, boot modes and file permissions for installed helpers.
- **`packages.x86_64`** — package list for the live image. It includes the local `aluminium`, `essential-de` and `niri-mulios` packages, greetd/tuigreet, Thunar/GVFS, BlueZ/Blueman, PipeWire/WirePlumber, portals, the MuliOS kernel and system tools. It does not include KDE Plasma, KWin, SDDM or KDE applications.
- **`pacman.conf.in`** — template rendered by `scripts/build.sh` with the local repository path.
- **`airootfs/`** — overlay copied into the live root filesystem and used as the source for installed system files. It contains the installer, MuliOS helpers, desktop defaults, service enablement, portals and branding.
- **`efiboot/`, `grub/`, `syslinux/`** — UEFI GRUB and legacy BIOS syslinux boot configuration, with version tokens rendered by the build script.

## Desktop Stack

MuliOS uses a native Wayland desktop stack with no KDE components:

| Layer | Component | Integration |
|---|---|---|
| Compositor | niri (patched as `niri-mulios`) | Scrollable tiling Wayland compositor with `ext-background-snapshot-v1` |
| Shell / UI | Essential-DE | Panel, launcher, app menu, window interaction and settings |
| Rendering | Aluminium | Liquid Glass material, background snapshots, shader assets and GPU/software fallback |
| Login | greetd + tuigreet | Live autologin to `liveuser`; installed system shows a tuigreet login prompt after Plymouth quits and releases tty1 |
| Session | `/usr/local/bin/mulios-session` | Validates/reloads niri config, falls back to `/usr/share/mulios/niri/`, exports session environment and starts `niri-session` |
| Lock / idle | swaylock + swayidle | Lock screen, idle timeout and lock before sleep |
| Notifications / tray | mako, Blueman applet | Notification daemon and Bluetooth status/tray integration |
| Portals | xdg-desktop-portal + gnome/gtk | File chooser, app chooser, access, notifications, settings, secret and screen cast |
| Services | NetworkManager, PipeWire/WirePlumber, BlueZ, UPower, power-profiles-daemon, udisks2 | Enabled desktop-independent system services |

Default user configuration is shipped in `/etc/skel/.config/niri/` and
`/etc/skel/.config/essential-de/`. The MuliOS appearance preset selects the
Liquid Glass material, a clear transparency setting, and the MuliOS wallpaper.
Fallback niri configuration and glass parameters are stored under
`/usr/share/mulios/niri/` for startup recovery.

The full KDE Plasma stack that earlier MuliOS builds used — Plasma packages,
KWin effects, SDDM, Breeze/Darkly styles, WhiteSur icons, Aurorae decorations
and KDE configuration/autostart files — has been removed from the profile and
overlay.

## Login and Session Flow

* **Live ISO:** `/etc/greetd/config.toml` starts greetd with an `initial_session`
  that logs `liveuser` directly into `/usr/local/bin/mulios-session` for the live
  desktop. `display-manager.service` points at `greetd.service`.
* **Installed system:** the MuliOS Installer writes `/etc/greetd/config.toml`
  without `initial_session`; the `default_session` runs `tuigreet` and launches
  `/usr/local/bin/mulios-session` after login. The installer seeds the new user's
  niri and Essential-DE configuration from `/etc/skel`, enables greetd and the
  required desktop services, and verifies that the desktop packages are present.
* **Recovery:** `mulios-session` checks the user's niri configuration with
  `niri validate`; an invalid configuration is moved aside and the fallback
  configuration is used so the session can still start.

## MuliOS Installer

MuliOS-Arch uses the native PySide6 MuliOS Installer under
`profile/airootfs/opt/mulios-installer/`. It installs directly against the
selected disk: partitioning, filesystem creation, package installation, user and
account setup, Essential-DE configuration, service enablement, greetd
configuration and GRUB bootloader setup. Desktop and bootloader choices are
fixed to Essential-DE + niri + Aluminium and GRUB. The legacy live installer and
desktop shortcut are removed from the installed system.

## MuliOS Tools and Components

* **`/usr/local/bin/mupdate`** (and installer copy) synchronizes MuliOS-owned files from the repository to an installed system, with protection for machine-specific and live-only files.
* **Task Manager** — built from `taskmanager/`, included in the live image via the local repository.
* **MuliOS Credits** — launcher and Python UI using standard GTK/zenity dialogs rather than KDE tools.
* **MuliOS Welcome / changelog** — local Qt application launched at first login.
* **Fastfetch** — MuliOS terminal system banner configuration.

## Custom Branding

Branding is applied across the profile and overlay:

- Boot/desktop configuration is defined through the ArchISO profile and `profile/airootfs/`.
- Installer UI and behavior are defined by `profile/airootfs/opt/mulios-installer/`.
- Wallpaper and desktop defaults live in `/usr/share/backgrounds/mulios/` and `/etc/skel/.config/essential-de/`.
- Fastfetch and welcome assets are maintained in the overlay.

## Build-Time Assembly

`scripts/build.sh` orchestrates the ISO build:

1. Parse `MULIOS_CHANNEL` (or prompt) and derive the version/channel metadata.
2. Install build dependencies and remove an old work directory.
3. Refresh the local package repository from `profile/packages/` with `refresh-local-repo.sh`.
4. Write `profile/version` and stage a copy of `profile/` into `.build/profile`, rendering the local repository URL, version tokens and `os-release`.
5. Run `mkarchiso` with the staged profile into `temp/`, producing the ISO in `output/`.

See [`building.md`](building.md) for practical build steps and
[`development.md`](development.md) for the day-to-day workflow.
