<div align="center">

<img width="140" height="140" alt="MuliOS Arch logo" src="https://github.com/user-attachments/assets/47400f57-be23-4a2a-be01-9e26ac0c9a1d">

# MuliOS Arch

**The Arch Linux edition of MuliOS, built with Archiso.**

*People change, your OS too.*

[Overview](#overview) • [Screenshots](#screenshots) • [Building](#building) • [Updating](#updating) • [Documentation](#documentation) • [Contributing](#contributing)

</div>

---

## Overview

<<<<<<< HEAD
MuliOS Arch combines the flexibility of Arch Linux with the **Essential-DE** desktop on the **niri** Wayland compositor and the **Aluminium** rendering engine.
=======
MuliOS Arch combines the flexibility of Arch Linux with a customized KDE Plasma experience, designed around **choice, performance, customization and simplicity**.
>>>>>>> origin/main

This repository contains the configurations, packages, scripts and system components used to build the installation media.

<<<<<<< HEAD
* Custom Archiso configuration
* Essential-DE desktop shell, panel, launcher and settings
* niri Wayland compositor with Aluminium background-snapshot support
* Aluminium Liquid Glass rendering with hardware-aware fallback
* greetd + tuigreet Wayland login flow
* MuliOS Installer
* MUpdate
* MuliOS Welcome and changelog
* Task Manager and MuliOS Credits
* Fastfetch integration
* Local MuliOS packages built from source
* Profile infrastructure
* Custom kernel and system configuration
* Customized boot and UEFI configuration

MuliOS does **not** install, launch, depend on or require KDE Plasma. The live
image and installed system use native Wayland components and desktop-independent
Linux services (NetworkManager, PipeWire/WirePlumber, BlueZ/Blueman, UPower,
power-profiles-daemon, udisks2, polkit-gnome, GStreamer, Vitrine and the
Essential notification, lock, idle and widget services).

---

## System Information

| Component           | Details                               |
| ------------------- | ------------------------------------- |
| Base Distribution   | Arch Linux                            |
| ISO Builder         | Archiso                               |
| Desktop Environment | Essential-DE (niri Wayland, Aluminium)|
| Login Manager       | greetd + tuigreet                     |
| Installer           | MuliOS Installer                      |
| Architecture        | x86_64                                |
| Init System         | systemd                               |
| Package Manager     | pacman + local MuliOS package repo    |
| Update System       | MUpdate                               |
| Profiles            | MuliOS Profiles                       |
| Development Status  | Active Development                    |
| License             | GNU GPL v3.0                          |
| Repository Type     | Open Source                           |
=======
> [!NOTE]
> MuliOS Arch is under active development. Features, components and internal structure may change between releases.

## Screenshots

<div align="center">

<img src="docs/screenshots/welcome.png" alt="MuliOS Welcome" width="90%">

<img src="docs/screenshots/installer.png" alt="MuliOS Installer" width="90%">

<img src="docs/screenshots/task-manager.png" alt="MuliOS Task Manager" width="45%"> <img src="docs/screenshots/settings.png" alt="MuliOS Settings, About Device" width="45%">

</div>

## Features

| Component | Description |
| --- | --- |
| **MuliOS Installer** | Graphical installer to set up and configure the system |
| **MUpdate** | Updates supported files on an installed system |
| **MuliOS Welcome** | Introduces the release and its changelog |
| **Task Manager** | Monitors CPU, memory, GPU, disk, network and processes |
| **MuliOS Credits** | Lists contributors and project information |
| **Desktop integration** | Glow Material window decoration, Breeze shell styling and SDDM login screen, wallpapers, Fastfetch |

## Profiles

Profiles can influence installed software, system configuration and performance settings. The profile system is still evolving.
The profile system helps the hardware fit the needs of the user, adapting itself to any situation.

| Profile | Intended for |
| --- | --- |
| **AI** | AI development and machine-learning workloads |
| **Code** | Programming, software development and build tools |
| **Gaming** | Gaming workloads and gaming-focused kernel packages |
| **Study** | Learning and everyday schoolwork, laptop use and battery life |
| **Privacy** | Privacy-focused configuration |
| **Casual** (default) | Everyday computing and browsing |

## System Information

| Component | Details |
| --- | --- |
| Base distribution | Arch Linux |
| Architecture | x86_64 |
| Desktop environment | KDE Plasma |
| Init system | systemd |
| Package manager | pacman |
| Bootloader | GRUB (installed system) |
| ISO builder | Archiso |
>>>>>>> origin/main

## Building

<<<<<<< HEAD
## Repository Structure

```text
MuliOS-Arch/
├── packaging/
│   ├── aluminium/PKGBUILD
│   ├── essential-de/PKGBUILD
│   ├── niri-mulios/PKGBUILD
│   └── vitrine/PKGBUILD
├── profile/
│   ├── airootfs/
│   ├── efiboot/
│   ├── grub/
│   ├── syslinux/
│   ├── packages/
│   ├── packages.x86_64
│   ├── pacman.conf.in
│   ├── profiledef.sh
│   └── version
├── scripts/
│   ├── build-packages.sh
│   ├── build.sh
│   ├── prepare.sh
│   ├── refresh-local-repo.sh
│   └── test.sh
├── taskmanager/
├── docs/
├── temp/
└── output/
```

`profile/airootfs/` is the overlay installed into the live environment and points
the installer at the MuliOS desktop defaults.

---

## Building for Developers

### Requirements

A working Arch Linux environment is required. Install the required build tools:

```bash
sudo pacman -S --needed archiso git base-devel squashfs-tools mtools dosfstools libisoburn curl cargo rust pkgconf
```

Clone the repository:
=======
A working Arch Linux environment with `sudo` access is required.
>>>>>>> origin/main

```bash
sudo pacman -S --needed git
git clone https://github.com/MuliOS-dev/MuliOS-Arch.git
cd MuliOS-Arch
./scripts/build.sh
```

<<<<<<< HEAD
### Build the local desktop packages

The ISO uses four local package recipes under `packaging/`:

* `aluminium` — built from the Aluminium source tree.
* `essential-de` — built from the Essential-DE source tree, linking the sibling Aluminium checkout.
* `niri-mulios` — built from the patched niri v26.04 source tree (Aluminium background-snapshot protocol).
* `vitrine` — built from the Vitrine source tree, the Essential application store.

By default `scripts/build-packages.sh` looks for the source checkouts at
`../aluminium`, `../essential-de`, `../aluminium/.work/niri` and `../Vitrine`.
Override the paths when your checkouts are elsewhere:

```bash
sudo MULIOS_ALUMINIUM_SRC=/path/to/aluminium \
     MULIOS_ESSENTIAL_DE_SRC=/path/to/essential-de \
     MULIOS_NIRI_SRC=/path/to/niri \
     MULIOS_VITRINE_SRC=/path/to/Vitrine \
     bash scripts/build-packages.sh
```

When run as root the script builds with the non-root `muliosbuild` user (set
`MULIOS_BUILD_USER` to change it), copies the resulting `.pkg.tar.zst` files to
`profile/packages/` and refreshes the local `mulios.db` repository with
`scripts/refresh-local-repo.sh`.

### Build the ISO

```bash
MULIOS_CHANNEL=stable sudo bash scripts/build.sh
```

`MULIOS_CHANNEL` accepts a lowercase channel such as `stable`, `beta`, `indev`
or `indev.2`. Without it, `build.sh` prompts for the channel. The builder writes
`profile/version`, stages the profile, renders boot-menu labels and the local
repository URL, and invokes `mkarchiso`. `scripts/prepare.sh` delegates to the
same build pipeline.

The generated ISO is placed in:

```text
output/MuliOS-YY.MM.DD-<channel>-x86_64.iso
```
=======
The script installs its build dependencies, asks for a release channel (`stable`, `beta`, `indev`, ...) and writes the ISO to `output/`.
>>>>>>> origin/main

For a clean rebuild:

```bash
sudo rm -rf temp output .build
MULIOS_CHANNEL=stable sudo bash scripts/build.sh
```

<<<<<<< HEAD
Do not commit generated `temp/`, `.build/` or `output/` build data, or the
ignored package archives in `profile/packages/`.

---

## Testing

Run the static profile checks and contract tests:

```bash
bash scripts/test.sh
```

The checks cover the KDE-free Essential-DE + niri + Aluminium profile, greetd
login configuration, session/runtime files, desktop defaults, local package
recipes, the installer contract, MUpdate, desktop entries and active overlay
scans. Use `bash scripts/test.sh --clean` to remove generated build and output
directories.

MuliOS Arch can be tested in a virtual machine before being deployed to physical
hardware. Boot the ISO with QEMU/KVM, for example:

```bash
qemu-system-x86_64 -enable-kvm -m 4096 -smp 4 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file=vm_vars.fd \
  -drive file=disk.qcow2,if=virtio,format=qcow2 \
  -cdrom output/MuliOS-<version>-x86_64.iso
```

Always test major changes to boot configuration, the live session, the installer,
installed desktop startup, package dependencies, services/portals, graphics
fallback, MUpdate and profiles before considering them ready for release.

---

## MUpdate

MuliOS Arch uses **MUpdate** to update supported files on an installed MuliOS
system.
=======
`./scripts/build.sh` remains available to build the legacy ROUNDED-DARK comparison variant.

## Testing

Run the static profile checks, no ISO build needed:
>>>>>>> origin/main

```bash
./scripts/test.sh
```

Then boot the ISO in QEMU or another virtual machine before using real hardware. Before a release, check boot configuration, installer, packages, desktop, MUpdate, profiles and hardware support.

## Updating

Installed systems are updated with **MUpdate**, which synchronizes files from `profile/airootfs/` and uses Git blob verification to detect changes.
Some old versions of MuliOS are prone to reach thier end of support sooner than more recent builds. this is due to major changes needing new architectures we cannot risk to apply on older versions.

```bash
sudo mupdate update --dry-run   # preview
sudo mupdate update             # apply
```

It also supports `--safe` and `--force` / `-f`, backs up replaced files, updates itself, and protects machine-specific and sensitive files. It does not rebuild or flash an ISO. See [docs/mupdate.md](docs/mupdate.md).

## Repository Structure

```text
MuliOS-Arch/
├── profile/          # Archiso profile
│   └── airootfs/     # Live and installed system files
├── packaging/        # Packaging sources
├── taskmanager/      # Task Manager sources
├── scripts/          # Build and test scripts
└── docs/             # Project documentation
```

## Documentation

<<<<<<< HEAD
MUpdate supports:

* `--dry-run`
* `--safe`
* `--force` / `-f`
* Automatic backups of replaced files
* Git blob verification
* Self-updating
* Resilient update handling
* Desktop configuration synchronization (Essential-DE, niri and Aluminium defaults)

Machine-specific and live-ISO-only files are protected from synchronization,
including the live greetd autologin configuration, installer, live services and
account databases. MUpdate does not install packages. See
[`docs/mupdate.md`](docs/mupdate.md) for details.

---

## MuliOS Components

### MuliOS Installer

A standalone graphical installer used to install and configure MuliOS Arch. It
installs the Essential-DE + niri + Aluminium desktop, configures greetd for the
installed system and enables the required system services.

### MuliOS Welcome

A local application that introduces users to MuliOS and displays release and
changelog information.

### Task Manager

A built-in system monitoring application providing information about CPU,
memory, GPU, disk, network, and running processes.

### MuliOS Credits

Displays project contributors and MuliOS project information.

### Desktop Integration

MuliOS ships Essential-DE defaults (Liquid Glass material, layout and wallpaper),
niri configuration with Aluminium background-snapshot layer rules, fallback niri
configuration, greetd/tuigreet login and Wayland session wrapper, desktop portals,
polkit authentication, audio, networking, Bluetooth, power and removable-device
services, the Essential notification daemon, lock screen, idle daemon and
desktop widgets, the Vitrine application store, and Fastfetch integration.
KDE Plasma is not part of the desktop stack.

---

## Profiles

MuliOS Arch uses one universal kernel with configurable runtime profiles. The
installer offers six profiles:

* **Gaming**
* **Code**
* **AI**
* **Study**
* **Privacy**
* **Casual**

**Custom** is not shown in the installer. It is configured after installation with
`sudo mulios-profile custom --set KEY=VALUE` and then applied with
`sudo mulios-profile apply custom`.

Profile definitions, validated runtime key ranges, repo packages, explicitly
marked AUR packages, services, and optional groups live in the
`linux-mulios-profiles` package schema
(`/usr/share/mulios-profile/profile-schema.json`). Runtime settings are applied
by `mulios-profile`; the profile engine writes only the current profile keys,
captures a safe baseline, and can restore or inspect state with
`mulios-profile doctor`, `diff`, `reset`, `export`, and `import`.

During installation, the profile is applied live with packages, services, and
scheduler switching skipped, so the selected sysctl/sysfs state is copied into
the target. The installer profile page reads `mulios-profile list`,
`mulios-profile preview <profile> --json`, and `mulios-profile status --json`
to show profile names, descriptions, packages, services, scheduler, warnings,
and current status; it has no duplicated local profile description map and
still hides custom. After
the system copy, the installer reads `mulios-profile preview <profile> --json`
inside the live environment and installs repo packages in the target chroot
only when the network is available. If the install is offline, it logs the
`pacman -S --needed ...` command to run after first boot. AUR packages (for
example `protonup-qt` in Gaming) are never installed automatically and are
listed for manual installation. The live ISO `packages.x86_64` stays lean and
does not include per-profile software such as Steam, Docker, or ROCm/CUDA.

`mulios-profile apply` (when run on an installed system without `--no-packages`)
installs repo packages with `pacman -S --needed --noconfirm`, warns instead of
failing when offline, never removes packages from the previous profile, and
disables services that belong only to the previous profile. `apply --boot`
always skips package and service changes.

Profiles also select an optional sched_ext scheduler: Gaming requests
`scx_lavd`, Code/AI/Study/Casual request `scx_bpfland`, and Privacy/Custom keep
the kernel default EEVDF. The optional group `sched_ext` installs `scx-scheds`
and `scx-tools` (`mulios-profile apply gaming --group sched_ext`). Without
`scxctl` or when a switch fails, the engine warns and keeps the profile runtime
settings with the kernel default scheduler. Gaming ships a GameMode
`[custom]` start/end hook in `/usr/share/gamemode/gamemode.ini` (no process
watcher); the hook uses `scxctl` best-effort and may require polkit
authorization. Scheduler switching and GameMode hooks are UNTESTED on target
hardware. MUpdate does not manage profile state or profile package manifests,
and profile settings do not promise benchmarked performance improvements.

The profile system is actively evolving.

---

## Development

MuliOS Arch follows a build-and-test development workflow:

1. Changes are made in the repository or in the Essential-DE/Aluminium source trees.
2. Local packages are rebuilt with `scripts/build-packages.sh`.
3. The ISO is built with Archiso via `scripts/build.sh`.
4. The resulting system is tested with `scripts/test.sh` and in a VM.
5. Problems are identified and corrected.
6. Changes are reviewed before release.

Development is primarily focused on improving reliability, usability,
customization, and hardware compatibility.

---

## Contributing

Contributions are welcome.

Before contributing:

* Read the documentation in `docs/`.
* Test your changes with `scripts/test.sh` and, for desktop/system changes, an ISO boot in a VM.
* Keep commits clear and descriptive.
* Avoid unnecessary changes.
* Do not commit generated build files.
* Keep Essential-DE independent of MuliOS-specific behavior.

For major architectural changes, discuss the change with the development team
before implementation.

---

## Related Projects

MuliOS Arch is part of the wider MuliOS ecosystem.

* **MuliOS** — Main project and organization
* **MuliOS Installer** — Graphical installation system
* **MUpdate** — MuliOS update system
* **MuliOS-Ubuntu** — Ubuntu-based MuliOS edition
* **MuliOS Profiles** — Profile and configuration infrastructure
* **Essential-DE** — Desktop shell, panel, launcher and settings
* **Aluminium** — Background-aware Liquid Glass rendering engine

Additional projects are available under the [MuliOS-dev organization](https://github.com/MuliOS-dev).

---

## License

MuliOS Arch is licensed under the **GNU General Public License v3.0**.

See the `LICENSE` file for the full license text.

---

## Status

**MuliOS Arch is under active development.**

The project is continuously evolving. Features, system components, profiles,
installer behavior, and internal structure may change between releases.

The Arch edition is currently the primary actively developed MuliOS distribution.

---

<div align="center">

## MuliOS Arch

**People change, your OS too.**

`Build • Customize • Experiment • Use`

</div>
=======
- [Architecture](docs/architecture.md)
- [Building](docs/building.md)
- [Development](docs/development.md)
- [MUpdate](docs/mupdate.md)
- [Release process](docs/release-process.md)
- [Troubleshooting](docs/troubleshooting.md)

## Contributing

Contributions are welcome. Read the [contributing guide](docs/contributing.md), test your changes (especially installer, boot and desktop), keep commits clear and focused, and do not commit `temp/` or `output/`. Discuss major architectural changes with the team first.

## Related Projects

MuliOS Arch is part of the [MuliOS-dev](https://github.com/MuliOS-dev) ecosystem, alongside MuliOS-Ubuntu, the Ubuntu-based edition.

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
>>>>>>> origin/main
