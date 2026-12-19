# Phase 7 validation evidence

Date: 2026-12-19

Phase 7 makes Essential-DE, Aluminium and the patched niri (`niri-mulios`)
the default native Wayland desktop and removes the KDE Plasma dependency and
launch path. All checks below ran locally in QEMU/KVM on the MuliOS-Arch build
host. See [Limitations](#limitations) for what was not tested.

## Artifacts

- ISO: `output/MuliOS-26.12.19-stable-x86_64.iso` (not stored in the repository)
- ISO size: 1810546688 bytes
- ISO SHA-256: `5eec875a318e24ddba90f5dd60893b3bfdddf3645a5aea4f88ce640097680df3`
- ISO build: `MULIOS_CHANNEL=stable bash scripts/build.sh`, exit status 0
  (`logs/iso-build.log`, `logs/iso-sha256.txt`)
- Static checks: `bash scripts/test.sh`, exit status 0 (`logs/static-tests.log`)
- Local desktop packages: `aluminium 0.1.0-1` (source commit `4f2ffe6`),
  `essential-de 0.1.0-1` (source commit `1677218`), `niri-mulios 26.04-1`.
  The Essential-DE and Aluminium source repositories were clean and needed no
  Phase 7 changes.

## Fixes found during installed-disk validation

- **Installed UEFI boot / tuigreet input:** the profile symlinked
  `plymouth-quit.service` and `plymouth-quit-wait.service` to `/dev/null`.
  Because of that, `plymouthd` stayed alive, kept tty1 in graphics mode and
  tuigreet received no keyboard input. The mask symlinks were removed from
  `profile/airootfs/etc/systemd/system/`, a static regression check was added to
  `scripts/test.sh`, and the boot/login troubleshooting note was updated in
  `docs/troubleshooting.md` and `docs/architecture.md`.
- **Installed defaults:** `profile/airootfs/etc/skel/.config/essential-de/appearance.toml`
  now defaults to `mode = "dark"` to match the dark Liquid Glass wallpaper.
- **Live-only logind override:** the installer worker now removes
  `/etc/systemd/logind.conf.d/do-not-suspend.conf` from the installed system.

## Validation results

### Final ISO boot (UEFI CD-ROM)

- Booted `output/MuliOS-26.12.19-stable-x86_64.iso` with UEFI CD-ROM and the
  default GRUB/kernel command line (`quiet splash`, no debug edits).
- `liveuser` autologin session started, `niri` and `essential-de` ran, and
  Plymouth exited (`plymouth-quit` and `plymouth-quit-wait` exited; no
  `plymouthd` process).
- Log: `logs/final-iso-boot-check.log`. Screenshot:
  `screenshots/final-iso-live-desktop.png`.

### Fresh installation and package closure

- Installed offline from the live ISO with the real `InstallWorker`: result
  `{"done": true, "ok": true, "error": ""}`
  (`logs/install-result.json`, `logs/install-run.log`).
- Installed system has 638 packages, a 501-package desktop dependency closure,
  zero unresolved dependencies and zero KDE/Plasma matches in the closure
  (`logs/installed-kde-closure.log`, `logs/installed-packages.txt`).
- Installed repositories no longer include the live local repository; greetd
  has no `initial_session`; `display-manager.service` points at greetd; the
  `[mulios]` repository and live-only user are removed (see
  `logs/installed-logs.log`, `logs/installed-core.log`).

### Installed system boot and desktop

- After the Plymouth mask fix, the installed disk boots through UEFI with the
  default command line (no debug arguments). Plymouth exits, tuigreet accepts
  the password login, and niri plus Essential-DE start. The VM was configured
  with 16 GB RAM and 12 vCPU (guest reports 15 GiB usable and 12 CPUs).
- Log: `logs/installed-final-state.log`. Clean desktop screenshot:
  `screenshots/installed-final-desktop.png`.
- Verified desktop functions: niri Wayland session, Essential-DE panel and
  desktop icons/layers, launcher/menu, Essential Settings, Thunar file manager,
  notifications (mako), portals, PipeWire/WirePlumber audio, NetworkManager
  wired link, Bluetooth/Blueman presence, polkit agent, xwayland-satellite,
  lock/idle with password unlock, logout, and niri configuration recovery
  (`logs/installed-core.log`, `logs/installed-logs.log`,
  `logs/installed-controls.log`, `logs/installed-apps.log`,
  `logs/installed-recovery.log`, `logs/installed-launcher.log`).
- Software rendering fallback: under `virtio-vga-gl`/`egl-headless` with
  llvmpipe Vulkan, Aluminium reported the tier 3 software overlay path,
  overlay fallback and live background snapshots
  (`logs/installed-launcher.log`). Screenshots:
  `screenshots/installed-settings-overview.png`,
  `screenshots/installed-launcher.png`, `screenshots/installed-thunar.png`,
  `screenshots/installed-notification.png`,
  `screenshots/installed-recovered.png`.

### Settings persistence, logout and reboot

- Appearance theme was changed from Dark to Light by clicking the control in
  Essential Settings; `appearance.toml` changed from `mode = "dark"` to
  `mode = "light"` (`screenshots/installed-appearance-dark.png`,
  `screenshots/installed-appearance-light.png`).
- After logout and a fresh tuigreet login, the light theme was still active
  and `appearance.toml` still contained `mode = "light"`
  (`screenshots/installed-persisted-light.png`).
- The theme was restored to Dark through the same UI control; the file returned
  to `mode = "dark"` (`screenshots/installed-dark-restored.png`).
- A home-directory persistence marker and settings survived logout/login and
  a clean guest reboot (`logs/installed-final-state.log`).

## Limitations

- **No physical GPU:** all validation ran in a QEMU/KVM VM with
  `virtio-vga-gl` on `egl-headless` and llvmpipe (software Vulkan). Hardware
  GPU acceleration and real display output were not tested and are not claimed.
- **VM hardware gaps:** the VM has no Bluetooth adapter, no backlight device and
  no Wi-Fi hardware. `bluetooth.service` is enabled but inactive because
  `/sys/class/bluetooth` does not exist. Changing the power profile through the
  CLI was denied by polkit even though the polkit agent was running. The
  swaylock lock screen renders as a plain grey screen in this VM; password
  unlock was verified.
- **Fresh install from the final ISO:** installed-system validation started
  from the installed disk produced by the first Phase 7 ISO build. The Plymouth
  fix was applied to that installed disk with
  `systemctl unmask plymouth-quit plymouth-quit-wait` to match the corrected
  profile. The final rebuilt ISO was booted through UEFI CD-ROM as a live
  desktop; a second fresh installation from the final ISO was not run.
- **Welcome app version label:** the Welcome window header still shows
  `26.12.06 stable` while Essential Settings Overview and the release metadata
  show `26.12.19-stable`.
