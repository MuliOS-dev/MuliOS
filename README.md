<div align="center">

<img width="140" height="140" alt="MuliOS Arch logo" src="https://github.com/user-attachments/assets/47400f57-be23-4a2a-be01-9e26ac0c9a1d">

# MuliOS Arch

**The Arch Linux edition of MuliOS, built with Archiso.**

*People change, your OS too.*

[Overview](#overview) • [Screenshots](#screenshots) • [Building](#building) • [Updating](#updating) • [Documentation](#documentation) • [Contributing](#contributing)

</div>

---

## Overview

MuliOS Arch combines the flexibility of Arch Linux with a customized KDE Plasma experience, designed around **choice, performance, customization and simplicity**.

This repository contains the configurations, packages, scripts and system components used to build the installation media.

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

## Building

A working Arch Linux environment with `sudo` access is required.

```bash
sudo pacman -S --needed git
git clone https://github.com/MuliOS-dev/MuliOS-Arch.git
cd MuliOS-Arch
./scripts/glowbuild.sh
```

The script installs its build dependencies, asks for a release channel (`stable`, `beta`, `indev`, ...) and writes the ISO to `output/`.

For a clean rebuild:

```bash
sudo rm -rf temp output
./scripts/glowbuild.sh
```

`./scripts/build.sh` remains available to build the legacy ROUNDED-DARK comparison variant.

## Testing

Run the static profile checks, no ISO build needed:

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
