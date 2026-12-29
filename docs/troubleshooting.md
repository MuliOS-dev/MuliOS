# Troubleshooting

This guide covers common issues developers encounter while building, testing, or
modifying MuliOS-Arch, along with steps to diagnose and resolve them. If you run
into an issue not covered here, open an issue on GitHub with as much detail as
possible, including your build environment and full error output.

## General Debugging Approach

When something goes wrong, follow this general process before diving into
specific fixes:

1. **Reproduce with a clean environment.** Remove `temp/`, `.build/` and
   `output/` (or run `bash scripts/test.sh --clean`) and rebuild from scratch.
   Many issues stem from stale work directories left over from a previous build.
2. **Read the full build output.** `mkarchiso` and pacman output can be verbose,
   but the actual error is usually near the point where the build stopped.
3. **Isolate the change.** If a build worked before your changes and fails now,
   check whether reverting your most recent edit resolves the issue. This narrows
   whether the problem is in `profile/`, `packaging/` or `scripts/`.
4. **Check upstream Arch Linux status.** Since MuliOS-Arch depends on official
   Arch repositories, temporary mirror issues or upstream package changes can
   cause failures unrelated to your changes.

## ISO Build Failures

**Symptom:** `scripts/build.sh` exits with an error, or `mkarchiso` fails partway through.

Steps to diagnose:

- Confirm you are on an up-to-date Arch Linux system with the build dependencies
  from [`building.md`](building.md) installed.
- Confirm `profile/packages/` contains the local `cosmic-settings`,
  `essential-de`, `vitrine` and `linux-mulios*` archives. If the local repository
  database is stale or missing, run `bash scripts/refresh-local-repo.sh profile/packages`.
- Check that you have sufficient disk space (at least 15 GB free is recommended).
- Ensure the build is run with `sudo` (or as root). `mkarchiso` needs root
  privileges for mounts and image creation.
- If the build stops with a mounted-filesystem error for `temp/`, unmount files
  under `temp/` and retry.
- If the build fails at a specific stage, narrow down whether the issue lies in
  `profile/packages.x86_64`, `profile/pacman.conf.in`, the staged profile under
  `.build/profile`, or the `airootfs/` overlay.

## Missing Packages

**Symptom:** The build fails because a package cannot be found, or a package is
missing from the live environment.

Steps to diagnose:

- Confirm the package name in `profile/packages.x86_64` matches the exact Arch
  repository name or local package name.
- For local packages (`cosmic-settings`, `essential-de`, `vitrine`,
  `linux-mulios*`), confirm their archives exist in `profile/packages/` and are
  listed in `mulios.db`. Run `bash scripts/refresh-local-repo.sh profile/packages`
  and check the output.
- If a local package fails to build, build it from the MuliOS Essential or
  kernel sources, copy the archive into `profile/packages/` and refresh the
  repository as described in [`building.md`](building.md).
- Run `sudo pacman -Sy` to refresh the host package database before building in
  case mirrors are out of date.

## ArchISO Errors

**Symptom:** `mkarchiso` reports errors related to the profile itself.

Steps to diagnose:

- Verify `profile/profiledef.sh` has valid shell syntax (`bash -n profile/profiledef.sh`).
- Confirm all directories referenced by the profile (`airootfs/`, `efiboot/`,
  `grub/`, `syslinux/`) exist.
- Check file permissions inside `airootfs/`; executable helpers such as
  `/usr/local/bin/mulios-installer` and `/usr/local/bin/mulios-taskmanager` must
  be executable, and `profiledef.sh` defines their permissions.
- Run `bash scripts/test.sh` for profile and contract checks.
- Consult the [ArchISO documentation](https://wiki.archlinux.org/title/Archiso)
  if the error references ArchISO internals.

## Boot and Login Problems

**Symptom:** The ISO builds and boots, but the live desktop or installed login
screen does not start.

Steps to diagnose:

- Check `/etc/greetd/cosmic-greeter.toml`. The live ISO uses `[initial_session]`
  with `command = "start-cosmic"` and `user = "liveuser"`; the installed system
  has no `initial_session` and starts `start-cosmic` after cosmic-greeter login.
- Confirm `display-manager.service` points to `cosmic-greeter.service` and check
  `systemctl status cosmic-greeter` and `journalctl -u cosmic-greeter -b`.
- If the greeter draws but ignores keyboard input, check whether Plymouth is
  still running (`ps -C plymouthd`, `systemctl status plymouth-start
  plymouth-quit plymouth-quit-wait`) and review the graphics output.
- Check the COSMIC session processes with
  `pgrep -u <user> -a 'cosmic-session|cosmic-comp|cosmic-panel'`, and verify
  `/usr/bin/cosmic-session` and `/usr/bin/start-cosmic` exist.
- Check logs from the session in the journal and inspect startup for
  cosmic-comp, cosmic-panel, wireplumber, pipewire and cosmic-applet-bluetooth.
- If MuliOS defaults are missing, check `scripts/test.sh`, the staged root, and
  `/usr/local/share/cosmic/`, `/etc/skel/.config/cosmic/`,
  `/usr/share/icons/MuliOS` and `/usr/share/backgrounds/mulios`. Verify the
  graphics fallback path (llvmpipe/lavapipe in a VM) when hardware GL is absent.
- If the ISO fails under UEFI but works under BIOS (or vice versa), check
  `efiboot/` and `grub/` for UEFI, `syslinux/` for BIOS.

## Configuration and Desktop Problems

**Symptom:** The system boots, but MuliOS defaults do not apply, the installer
shows unexpected behavior, or a desktop feature is missing.

Steps to diagnose:

- Remember that MuliOS ships installed defaults through `profile/airootfs/`.
  Desktop defaults live in:
  - `/etc/skel/.config/cosmic/` and `/usr/local/share/cosmic/`
  - `/usr/share/cosmic/` for COSMIC theme and panel defaults
  - `/etc/xdg/xdg-desktop-portal/` for portal backends
  - `/etc/greetd/cosmic-greeter.toml` for login
- The installer copies skeleton desktop configuration into the new user's home
  directory and writes the installed cosmic-greeter configuration. For installer issues,
  check `profile/airootfs/opt/mulios-installer/` and review
  `/var/log/mulios/install.log`.
- For portal problems (file chooser, screen sharing, secrets), inspect
  `/etc/xdg/xdg-desktop-portal/portals.conf`, and check
  `systemctl --user status xdg-desktop-portal` and xdg-desktop-portal-cosmic.
- For audio, networking, Bluetooth, power or removable devices, check the
  corresponding services: `NetworkManager`, `bluetooth`, `pipewire`,
  `wireplumber`, `upower`, `power-profiles-daemon` and `udisks2`. Authenticated
  actions use the polkit-gnome agent started by cosmic-session.
- For KDE-related leftovers in third-party files, note that MuliOS itself no
  longer ships KDE components. Do not add KDE packages or services as a
  workaround; use the standard Wayland/Linux service alternatives listed above.
- When in doubt, compare against a clean checkout of `main` and run
  `bash scripts/test.sh`.

## Still Stuck?

If the issue persists:

1. Reproduce with a clean build (see [`building.md`](building.md)).
2. Collect full error output, your Arch Linux version, and the exact steps taken.
3. Open an issue on GitHub with this information so maintainers and contributors
   can help investigate.
