# MUpdate: direct repository merge

MUpdate synchronizes MuliOS-owned files from the MuliOS-dev/MuliOS-Arch repository into an installed MuliOS Arch system. It does not download an ISO, unpack an ISO, or use a recovery environment.

## Commands

```bash
sudo mupdate update
sudo mupdate update --dry-run
sudo mupdate update --safe
sudo mupdate status
```

- `update` compares the repository tree and merges new or changed files.
- `--dry-run` downloads candidate files for validation and reports changes without writing them.
- `--safe` lists changes without applying them.
- `status` displays the last synchronized repository tree and version.

## Source mapping

Each file under `profile/airootfs/` maps to the same path under the installed root:

- `profile/airootfs/usr/share/backgrounds/mulios/wallpaper.png` maps to `/usr/share/backgrounds/mulios/wallpaper.png`.
- `profile/airootfs/usr/local/bin/mupdate` maps to `/usr/local/bin/mupdate`.
- `profile/airootfs/etc/skel/.config/niri/config.kdl` maps to `/etc/skel/.config/niri/config.kdl`.
- `profile/airootfs/etc/skel/.config/essential-de/appearance.toml` maps to `/etc/skel/.config/essential-de/appearance.toml`.

MUpdate compares local file content using Git blob hashes. Downloads are checked against the blob hash returned by GitHub before installation. The updater's own file is deferred until the other files have been processed.

## Safety rules

MUpdate never removes repository-untracked files. It protects machine-specific
state and excludes live-ISO-only content. Protected paths include:

- Account databases, hostname, hosts, machine ID, timezone and clock links,
  filesystem tables (fstab/crypttab), SSH host configuration, `/var`, `/home`,
  `/root`, `/boot` and `/efi`.
- The live greetd autologin configuration
  (`/etc/greetd/config.toml`), live systemd units and enablement symlinks,
  initramfs/resolved live configuration, live pacman hooks and mirrors.
- The live installer sudoers override, live installer files and desktop
  shortcut, first-run welcome/changelog files and the live user helper.
- ArchISO-specific initramfs and cleanup configuration.

These protections ensure an installed system keeps its own greetd login
configuration (tuigreet without live autologin), its enabled services and
machine-specific files during an update.

New files are non-executable by default. Existing permissions are preserved, and
known executable directories receive executable permissions for new files.

MUpdate includes no KDE theme or KWin effect synchronization. Desktop defaults
for Essential-DE, niri and Aluminium are ordinary overlay files and are updated
through the normal repository merge. Package changes (for example new versions
of `aluminium`, `essential-de` or `niri-mulios`) are not installed by MUpdate;
they are delivered through the local package repository and pacman.

## Important limitations

This synchronizer is a file overlay, not a package manager. It does not install packages merely because a package was added to `profile/packages.x86_64`, because that list contains live-ISO and installer dependencies as well as desktop packages. Kernel and package upgrades must be handled by an explicit installed-system package workflow.

Files are not deleted automatically. If a file is removed from the repository, MUpdate leaves the installed copy in place. This avoids accidentally deleting user or locally managed data.

MUpdate requires network access to GitHub and administrator privileges. Review repository changes before using it on a production system.
