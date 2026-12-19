# Building MuliOS-Arch

This guide explains how to build MuliOS-Arch packages and an ISO image from
source. It is intended for developers and contributors who need to produce a
bootable image for testing or release.

## Requirements

Build on **Arch Linux** or an Arch-based system with access to the official Arch
repositories. Building on non-Arch systems is not supported because the build
uses `archiso`, `pacman`, `makepkg` and Arch packaging tooling.

Install the required packages:

```bash
sudo pacman -S --needed archiso git base-devel squashfs-tools mtools \
    dosfstools libisoburn curl python cargo rust pkgconf
```

| Requirement | Purpose |
|---|---|
| `archiso` | Provides `mkarchiso` and ISO tooling |
| `git` | Clone the repository and source trees |
| `base-devel` | `makepkg`, `fakeroot`, compiler and packaging tools |
| `squashfs-tools`, `mtools`, `dosfstools`, `libisoburn`, `curl`, `python` | ISO and filesystem build dependencies |
| `cargo`, `rust`, `pkgconf` | Build the local Rust desktop packages |

You also need:

- Network access to download Arch packages for the live environment.
- At least 15 GB of free disk space for package caches, build work directories and the ISO.
- Root privileges (`sudo`) for `mkarchiso` and for the root package-building path.
- Source checkouts of Aluminium, Essential-DE and patched niri for local package builds.

## Cloning the Repository

```bash
git clone https://github.com/MuliOS-dev/MuliOS-Arch.git
cd MuliOS-Arch
```

For contributions, fork the repository and clone your fork, then optionally add
the upstream remote:

```bash
git remote add upstream https://github.com/MuliOS-dev/MuliOS-Arch.git
```

## Building Local Desktop Packages

The ISO requires the local packages `aluminium`, `essential-de` and
`niri-mulios` in `profile/packages/`. The source trees are expected at these
default locations relative to the repository:

| Variable | Default path | Source |
|---|---|---|
| `MULIOS_ALUMINIUM_SRC` | `../aluminium` | Aluminium workspace |
| `MULIOS_ESSENTIAL_DE_SRC` | `../essential-de` | Essential-DE workspace |
| `MULIOS_NIRI_SRC` | `../aluminium/.work/niri` | Patched niri v26.04 checkout |
| `MULIOS_PACKAGES_OUT` | `./profile/packages` | Output package repository |
| `MULIOS_BUILD_USER` | `muliosbuild` | Non-root user for `makepkg` when run as root |

Run the package build:

```bash
sudo bash ./scripts/build-packages.sh
```

Override paths when your checkouts live elsewhere:

```bash
sudo MULIOS_ALUMINIUM_SRC=/srv/src/aluminium \
     MULIOS_ESSENTIAL_DE_SRC=/srv/src/essential-de \
     MULIOS_NIRI_SRC=/srv/src/niri \
     bash ./scripts/build-packages.sh
```

When run as root the script copies source trees to a `muliosbuild` work
directory, invokes `makepkg` as that non-root user, copies the resulting
`.pkg.tar.zst` archives to `profile/packages/`, and refreshes `mulios.db` with
`scripts/refresh-local-repo.sh`. When run as a regular user it uses a temporary
directory and your Cargo home.

The existing MuliOS kernel packages and other local archives in
`profile/packages/` are preserved; the repository refresh selects the newest
archive for each package name.

## Building the ISO

### 1. Prepare the build environment (optional)

```bash
bash ./scripts/prepare.sh
```

This checks that the repository exists and delegates to `scripts/build.sh`.

### 2. Run the build

```bash
MULIOS_CHANNEL=stable sudo bash ./scripts/build.sh
```

`MULIOS_CHANNEL` selects the version suffix. Examples: `stable`, `beta`, `indev`,
`indev.2`. If omitted, the script prompts for a channel. The channel must start
with a lowercase letter and may contain lowercase letters, numbers and hyphens,
optionally followed by `.NUMBER`.

The build creates `profile/version` with the current date and channel (for
example `26.12.19-stable`), stages the profile under `.build/profile`, and runs
`mkarchiso`. Internally it:

1. Installs missing build dependencies.
2. Removes an old `temp/` work directory (after checking for mounted filesystems).
3. Refreshes the local `mulios.db` repository from `profile/packages/`.
4. Copies `profile/` to `.build/profile` and renders the local repository URL,
   version labels in boot menus and `/etc/os-release`.
5. Runs `mkarchiso`, installing packages from `profile/packages.x86_64`,
   applying the `airootfs/` overlay and bootloaders, and compressing the ISO.

A full build can take several minutes to over an hour depending on hardware and
network speed.

## Build Output

Artifacts are written to `output/` (with `mkarchiso` work data in `temp/` and the
staged profile in `.build/`):

- `output/MuliOS-YY.MM.DD-<channel>-x86_64.iso` — bootable UEFI + BIOS ISO.
- Any checksum files or metadata produced by the profile.

Boot test in a VM, for example QEMU with OVMF (UEFI) and a blank disk:

```bash
qemu-system-x86_64 -enable-kvm -m 4096 -smp 4 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file=vm_vars.fd \
  -drive file=disk.qcow2,if=virtio,format=qcow2 \
  -cdrom output/MuliOS-26.12.19-stable-x86_64.iso
```

Use software rendering (for example `-vga virtio` with llvmpipe/lavapipe inside
the guest) to test the Aluminium fallback path. VM testing does not validate
physical GPU drivers.

## Static Validation

Run the profile and integration checks before building:

```bash
bash scripts/test.sh
```

The checks validate required files and permissions, KDE artifact absence,
local package recipes, greetd login configuration, niri/Essential-DE defaults,
portals, service enablement, MUpdate and installer contracts, Python and shell
syntax, desktop entries and active overlay references. The installer tests can
also be run directly with:

```bash
QT_QPA_PLATFORM=offscreen python3 profile/airootfs/opt/mulios-installer/tests/test_profiles.py
```

## Cleaning Build Files

ArchISO builds generate large temporary work directories that should not be
committed. To remove `output/`, `temp/`, `work/` and `out/`:

```bash
bash ./scripts/test.sh --clean
```

Or manually remove generated directories:

```bash
sudo rm -rf temp/ output/ .build/
```

Clean your build environment before switching branches or pulling changes,
because stale work directories can cause inconsistent builds.

## Next Steps

- See [`development.md`](development.md) for repository layout and development workflow.
- See [`architecture.md`](architecture.md) for the desktop stack and build architecture.
- See [`troubleshooting.md`](troubleshooting.md) if a build or boot fails.
