# Contributing to MuliOS-Arch

Thank you for your interest in contributing to MuliOS-Arch. This document
explains how to contribute effectively, what is expected of contributors, and
how changes are reviewed and merged.

MuliOS-Arch is maintained by a small team, and consistent, well-tested
contributions help keep the ISO reliable for everyone who builds and uses it.

## Ways to Contribute

You can contribute to MuliOS-Arch in several ways:

- Fixing bugs in build scripts, packaging, or configuration.
- Improving or updating the ArchISO profile (`profile/`).
- Improving Essential-DE/niri/Aluminium defaults, greetd login, boot branding,
  Plymouth, or Fastfetch configuration under `profile/airootfs/`.
- Developing or improving MuliOS components such as the installer, MUpdate,
  Task Manager and MuliOS Credits.
- Improving local package recipes under `packaging/`.
- Improving documentation.
- Reporting issues with clear reproduction steps.

Changes to the desktop shell, compositor patch or rendering engine belong in the
independent Essential-DE, Aluminium or niri source repositories. Keep
Essential-DE independent of MuliOS-specific behavior. MuliOS-Arch should consume
the packaged components and configure the distribution around them.

## Before You Start

1. Check open issues and pull requests to avoid duplicating work.
2. For significant changes (new tools, structural profile changes, packaging
   changes or installer changes), open an issue first to discuss the approach
   with maintainers before writing code.
3. Make sure you can successfully build the packages and ISO locally by
   following [`building.md`](building.md).
4. Do not reintroduce KDE Plasma, KWin, SDDM or KDE-only packages as desktop
   dependencies. MuliOS uses a native Wayland stack: Essential-DE + niri +
   Aluminium + greetd.

## Development Setup

Fork the repository, clone your fork, and create a feature branch:

```bash
git clone https://github.com/<your-username>/MuliOS-Arch.git
cd MuliOS-Arch
git checkout -b fix/example-change
```

Use descriptive branch names that reflect the change:

- `fix/...` for bug fixes
- `feature/...` for new functionality
- `docs/...` for documentation-only changes

## Commit Quality

Clear commit history makes the project easier to maintain and debug over time.
When committing changes:

- Write commit messages in the imperative mood (for example, "Update greetd session wrapper").
- Keep the first line under 72 characters, with additional detail in the body if needed.
- Make focused commits and avoid bundling unrelated changes.
- Reference related issues where applicable, e.g. `Fixes #42`.

Example:

```
Update the installed greetd configuration

The installed system must show a tuigreet login prompt instead of reusing
the live ISO autologin session. Write the installed config from the
installer and verify the session wrapper path.
```

## Testing Before Submitting Changes

All changes must be tested locally before submitting a pull request. At minimum:

1. Run `bash scripts/test.sh` and confirm it passes.
2. Rebuild affected local packages with `scripts/build-packages.sh` when
   `packaging/` or desktop defaults change.
3. Build the ISO with `MULIOS_CHANNEL=indev bash scripts/build.sh` to confirm
   the profile still builds successfully.
4. Boot the resulting ISO in a virtual machine to confirm the live session
   starts Essential-DE without KDE and, for installer/desktop changes, complete
   a fresh installation and boot into the installed desktop.
5. For installer UI changes, run the installer tests with
   `QT_QPA_PLATFORM=offscreen python3 profile/airootfs/opt/mulios-installer/tests/test_profiles.py`.
6. Test desktop persistence, logout, reboot, service/portal startup and
   software-rendering fallback as applicable.

Include a summary of how you tested your change in the pull request
description, including whether testing was in a VM with software rendering.
Changes that cannot be reasonably tested (for example physical GPU hardware)
should clearly state that limitation.

## Pull Requests

When you are ready to submit your change:

1. Push your branch to your fork.
2. Open a pull request against the `main` branch of MuliOS-Arch.
3. Fill out the pull request description with:
   - A summary of the change and why it is needed.
   - Any related issue numbers.
   - Steps taken to test the change.
   - Known limitations or follow-up work.

### Review Process

- Maintainers review pull requests for correctness, build reliability, and
  consistency with the rest of the project.
- Keep pull requests reasonably small and focused.
- Pull requests that break the build, fail to boot, weaken tests, or lack
  testing information may be sent back for revision.

## Code and Configuration Style

- Follow the existing structure in `profile/`, `packaging/` and `scripts/`.
- Shell scripts should fail loudly on errors (use `set -Eeuo pipefail` or
  explicit error handling).
- Keep configuration changes minimal and well-commented in `airootfs/`,
  installer code and bootloader configuration, because these areas can break in
  ways that only appear at boot or install time.
- Do not weaken tests in `scripts/test.sh` or the installer test suite to hide
  failures; fix the implementation or adjust a contract only when the
  requirement itself has legitimately changed.

## Getting Help

If you are unsure how something works, open a discussion or issue rather than
guessing, especially around ArchISO internals, installer code, or bootloader
behavior. See [`development.md`](development.md) for an overview of how the
repository pieces fit together.
