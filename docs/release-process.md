# Release Process

This document describes how MuliOS-Arch releases are prepared, tested, and published. It is intended for maintainers and contributors involved in cutting a new release.

A release of MuliOS-Arch consists of a built and verified ISO image, along with accompanying release notes and documentation updates, made available to the community.

## Version Naming

MuliOS OS versions use the date on which the ISO build is started, followed by a channel/suffix. `scripts/build.sh` reads `MULIOS_CHANNEL` when set, or prompts for the channel when unset, and writes the generated version to `profile/version`.

Examples:
- `MULIOS_CHANNEL=stable` → `YY.MM.DD-stable`, for example `26.12.19-stable`.
- `MULIOS_CHANNEL=beta` → `YY.MM.DD-beta`, for example `26.12.19-beta`.
- `MULIOS_CHANNEL=indev` → `YY.MM.DD-indev`, for example `26.12.19-indev`.
- `MULIOS_CHANNEL=indev.11` → `YY.MM.DD-indev.11`.

The channel must start with a lowercase letter and may contain lowercase letters, numbers, and hyphens; an optional numeric sequence can follow after a dot. Use the generated version in ISO metadata and boot-menu labels. MUpdate's beta channel accepts only `-beta` versions, optionally followed by a numeric sequence.

## Overview of the Release Cycle

```
main branch
   │
   ▼
Package Build ──► Clean ISO Build ──► Verification
   │                                      │
   ▼                                      ▼
Documentation Updates ────────────► Release Notes
                                          │
                                          ▼
                                  Publishing Process
```

## 1. Testing Phase

Before a release is prepared, the current state of the `main` branch should be
feature-complete and stable for the intended release.

During this phase:

- Place the intended `cosmic-settings` and `essential-de` archives from the
  MuliOS Essential sources in `profile/packages/` and refresh the local
  repository with `bash scripts/refresh-local-repo.sh profile/packages`.
- Run `bash scripts/test.sh` and the installer tests
  (`QT_QPA_PLATFORM=offscreen python3 profile/airootfs/opt/mulios-installer/tests/test_profiles.py`).
- Build the ISO from a clean environment with
  `MULIOS_CHANNEL=stable sudo bash scripts/build.sh`, following
  [`building.md`](building.md).
- Boot the resulting ISO in a virtual machine to confirm the live environment
  starts directly into COSMIC with MuliOS defaults and without KDE, and
  Plymouth displays correctly during boot.
- Confirm the desktop stack (panel, launcher, settings, app launching,
  network/audio, notifications/tray, display/power controls, lock/session,
  file manager, portals) and KDE absence in the live session.
- Walk through the full MuliOS Installer flow to confirm the installer completes
  successfully and produces a bootable installed system that shows the
  cosmic-greeter login screen.
- Boot the installed system into COSMIC with MuliOS defaults without KDE; test logout, reboot,
  user settings persistence, enabled services and portals.
- Verify graphics fallback (software rendering / reduced effects) in the VM and
  explicitly record that physical GPU hardware was not tested when unavailable.
- Test on both UEFI and legacy BIOS boot modes if possible, since bootloader
  configuration (`efiboot/`, `grub/`, `syslinux/`) differs between them.
- Where feasible, test on real hardware in addition to virtual machines, since
  some issues (particularly around graphics drivers, boot and firmware) do not
  always surface in virtualized environments.

Any issues found during this phase should be fixed and re-tested before moving forward. Testing should be repeated after any fix to confirm the fix did not introduce a new regression. Reproducible evidence is kept under `docs/evidence/`.

## 2. ISO Verification

Once testing is complete and the build is considered stable:

- Perform a final clean build of the ISO intended for release, ensuring no leftover work directories or uncommitted local changes are included (see [`building.md`](building.md) for cleaning build files).
- Generate checksums (for example SHA-256) for the final ISO so downstream users can verify the integrity of downloaded images.
- Confirm the ISO filename and internal versioning (as defined in `profile/profiledef.sh`) matches the intended release version.
- Boot the final release candidate ISO one more time as a sanity check before publishing, since this should be the exact artifact that gets released.

## 3. Documentation Updates

Before publishing, review and update documentation as needed:

- Confirm `docs/building.md`, `docs/development.md`, and `docs/architecture.md` still accurately reflect the current state of the repository, especially if the release includes structural changes.
- Update `docs/troubleshooting.md` with any new known issues or workarounds discovered during the testing phase.
- Ensure any newly added tools, configuration options, or workflow changes introduced in this release are documented.

## 4. Release Notes

Prepare release notes summarizing the release in `docs/release-notes/` and copy
them to the GitHub release. Every bullet must map to a file, package, or command
that exists in this repository, the kernel repository, or MuliOS Settings; do not
repeat claims for removed features (per-profile kernels, SELinux integration, or
MUpdate-managed profiles). Release notes should include:

- **Summary** — a short overview of what this release represents.
- **Changes** — notable changes since the previous release, each mapped to a file or command.
- **Known limitations** — unresolved limitations and hardware that was not tested. Include at least: NVIDIA Pascal requires a legacy proprietary driver branch; `nvidia-open` requires Turing or newer; APU/handheld devices are UNTESTED; mark any uncompiled or hardware-dependent item as UNTESTED.
- **Upgrade/installation notes** — installation/upgrade steps, profile migration, offline profile-package handling, and rollback guidance.

See [`release-notes/26.12.06-stable.md`](release-notes/26.12.06-stable.md)
(corrected historical notes) and
[`release-notes/26.12.20-stable.md`](release-notes/26.12.20-stable.md) (next
release).

## 5. Publishing Process

Once the ISO is verified and documentation and release notes are ready:

1. Tag the release in Git using a version number consistent with the project's versioning scheme, and push the tag to the repository.
2. Attach the final ISO image and its checksum file to the corresponding GitHub release.
3. Publish the release notes alongside the release on GitHub.
4. Announce the release through the project's usual communication channels, if applicable.

After publishing, monitor incoming issue reports closely for the first period following release.

## Related Documentation

- [`building.md`](building.md) — building the ISO that will become the release candidate.
- [`architecture.md`](architecture.md) — current architecture, profiles, and security boundaries.
- [`release-notes/`](release-notes/26.12.20-stable.md) — release notes mapped to files and commands.
- [`contributing.md`](contributing.md) — how contributions leading up to a release are submitted and reviewed.
- [`troubleshooting.md`](troubleshooting.md) — resolving issues found during the testing phase.
