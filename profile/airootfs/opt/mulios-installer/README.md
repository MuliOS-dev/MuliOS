# MuliOS Native Installer

The MuliOS Installer is a native PySide6 installer for the MuliOS Arch ISO.

It performs the installation directly against the selected disk. It does not
use Calamares or Archinstall.

## Structure

- `main.py` — installer window and navigation
- `theme.py` — dark, translucent frosted-glass UI
- `config/settings.py` — MuliOS profiles and fixed Essential-DE/GRUB choices
- `pages/` — installer wizard pages
- `backend/native_installer_worker.py` — disk, filesystem, package, user,
  initramfs, service, driver and bootloader installation
- `backend/disk_plan.py` — pure disk-layout and dual-boot planning helpers
- `utils/validators.py` — hostname, username and password validation

## Installation flow

Welcome -> Language -> Keyboard -> Timezone -> Network -> Disk -> Partitioning
-> Bootloader -> Account -> Desktop -> Packages -> Profile -> Advanced
-> Summary -> Install -> Finished

MuliOS installs Essential-DE on the niri Wayland compositor with Aluminium
Liquid Glass rendering and GRUB. These are fixed choices and are not presented
as alternative desktop environments or bootloaders. The installed desktop does
not include or require KDE Plasma.

## Disk modes

The Disk page offers two modes:

- **Erase disk** — creates a new GPT layout with a 1 GiB EFI System Partition
  and one MuliOS root partition. This destroys all data on the disk.
- **Install alongside existing systems (dual-boot)** — keeps all existing
  partitions, reuses the existing EFI System Partition, and creates MuliOS on
  a new root partition in unallocated free space (at least 20 GiB). GRUB
  detects other operating systems through os-prober. The existing fallback
  bootloader is not overwritten.

## Desktop and login

The live image starts Essential-DE automatically through greetd. During
installation the installer:

- copies the MuliOS live system and removes the live user;
- seeds the new user's niri and Essential-DE configuration from `/etc/skel`;
- writes `/etc/greetd/config.toml` for the graphical ReGreet login under Cage
  without live autologin;
- installs drivers matching the detected GPU, Wi-Fi and audio hardware when
  the network is available (common drivers and firmware are already included
  for offline installs);
- verifies the Essential-DE desktop packages are installed;
- enables greetd, NetworkManager, bluetooth, upower, power-profiles-daemon and
  udisks2;
- updates the desktop application database.

## First Internet connection

The live and installed systems include a NetworkManager dispatcher hook and
`mulios-first-pacman-sync.service`. As soon as the first Internet connection is
verified, `pacman -Sy` runs once in the background and records the result in
`/var/lib/mulios/first-pacman-sync.done`.

## Password handling

A password mismatch is still an error.

An empty or short user password is accepted with a warning. If no user
password is selected, the installed wheel account is configured for
passwordless sudo so the account remains usable.

## Pacman

The installer initializes and populates the target Arch keyring before using
pacman. The keyring is initialized explicitly instead of testing an empty
keyring with `pacman-key --list-keys`, which can return exit code 1.

The live ISO also includes `archlinux-keyring`.

## Logging

Installation output is shown in the installer and written to:

```
/var/log/mulios/install.log
```

## Testing

Run the installer from a MuliOS live session:

```bash
sudo python3 /opt/mulios-installer/main.py
```
