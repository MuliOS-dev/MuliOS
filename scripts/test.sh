#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${MULIOS_ROOT:-$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel 2>/dev/null || true)}"
if [[ -z "$ROOT" ]]; then
    ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
fi
PROFILE="$ROOT/profile"
AIROOTFS="$PROFILE/airootfs"

usage() {
    cat <<'EOF'
Usage:
  ./scripts/test.sh
  ./scripts/test.sh --clean

Runs static MuliOS profile checks without building the ISO.
--clean removes generated build output and temporary directories.

The checks cover the COSMIC desktop with Essential defaults, cosmic-greeter
boot/login configuration, the COSMIC live session, Plymouth, the MuliOS
installer/MUpdate integration and the installed desktop service contract.
EOF
}

if [[ "${1:-}" == "--clean" ]]; then
    rm -rf "$ROOT/output" "$ROOT/temp" "$ROOT/work" "$ROOT/out"
    echo "[OK] Build artifacts removed."
    exit 0
fi

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

fail=0

ok() {
    echo "[OK] $*"
}

bad() {
    echo "[FAIL] $*"
    fail=1
}

check_file() {
    local path="$1"
    if [[ ! -e "$path" && ! -L "$path" ]]; then
        bad "Missing: $path"
    else
        ok "$path"
    fi
}

check_absent() {
    local path="$1"
    if [[ -e "$path" || -L "$path" ]]; then
        bad "KDE or retired artifact still present: $path"
    else
        ok "absent: $path"
    fi
}

check_executable() {
    local path="$1"
    if [[ ! -x "$path" ]]; then
        bad "Not executable: $path"
    else
        ok "executable: $path"
    fi
}

check_desktop_launcher() {
    local desktop_file="$1"
    local expected="$2"
    local exec_value tryexec_value
    exec_value="$(sed -n 's/^Exec=//p' "$desktop_file" | head -n 1)"
    tryexec_value="$(sed -n 's/^TryExec=//p' "$desktop_file" | head -n 1)"
    if [[ "$exec_value" == "$expected" && "$tryexec_value" == "$expected" && -x "$AIROOTFS$expected" ]]; then
        ok "desktop entry launches its executable: $desktop_file"
    else
        bad "desktop entry does not point to its executable: $desktop_file"
    fi
}

echo "== MuliOS static profile checks =="

if ! command -v python3 >/dev/null 2>&1; then
    bad "python3 is required for the static validation script"
fi

# ---------------------------------------------------------------------------
# MUpdate syntax and bundled/installed copy parity
# ---------------------------------------------------------------------------
for mupdate in \
    "$AIROOTFS/usr/local/bin/mupdate" \
    "$AIROOTFS/opt/mulios-installer/mupdate"
do
    if bash -n "$mupdate"; then
        ok "shell syntax: $mupdate"
    else
        bad "shell syntax: $mupdate"
    fi
done

if cmp -s "$AIROOTFS/usr/local/bin/mupdate" "$AIROOTFS/opt/mulios-installer/mupdate"; then
    ok "bundled and installed MUpdate copies are identical"
else
    bad "bundled and installed MUpdate copies differ"
fi

# ---------------------------------------------------------------------------
# Required files for the COSMIC + Essential stack
# ---------------------------------------------------------------------------
for path in \
    "$PROFILE/profiledef.sh" \
    "$PROFILE/packages.x86_64" \
    "$PROFILE/version" \
    "$PROFILE/grub/grub.cfg" \
    "$PROFILE/efiboot/loader" \
    "$PROFILE/syslinux/syslinux.cfg" \
    "$AIROOTFS/usr/share/applications/taskmanager.desktop" \
    "$AIROOTFS/usr/share/applications/mulios-credits.desktop" \
    "$AIROOTFS/usr/share/applications/mulios-installer.desktop" \
    "$AIROOTFS/etc/greetd/cosmic-greeter.toml" \
    "$AIROOTFS/etc/polkit-1/rules.d/50-mulios-power.rules" \
    "$AIROOTFS/etc/systemd/system/display-manager.service" \
    "$AIROOTFS/etc/systemd/system/mulios-first-pacman-sync.service" \
    "$AIROOTFS/etc/NetworkManager/dispatcher.d/90-mulios-first-sync" \
    "$AIROOTFS/etc/xdg/autostart/mulios-welcome.desktop" \
    "$AIROOTFS/etc/plymouth/plymouthd.conf" \
    "$AIROOTFS/etc/mkinitcpio.conf.d/archiso.conf" \
    "$AIROOTFS/etc/mkinitcpio.conf.d/plymouth.conf" \
    "$AIROOTFS/usr/share/themes/Mulios-Polkit/index.theme" \
    "$AIROOTFS/usr/share/themes/Mulios-Polkit/gtk-3.0/gtk.css" \
    "$AIROOTFS/usr/share/plymouth/themes/mulios/mulios.plymouth" \
    "$AIROOTFS/usr/share/plymouth/themes/mulios/mulios.script" \
    "$AIROOTFS/usr/share/plymouth/themes/mulios/logo.png" \
    "$AIROOTFS/usr/share/mulios/fastfetch/logo.txt" \
    "$AIROOTFS/usr/share/mulios-policy/profiles.json" \
    "$AIROOTFS/usr/share/mulios-policy/bundles.json" \
    "$AIROOTFS/etc/skel/.config/fastfetch/config.jsonc" \
    "$AIROOTFS/etc/skel/.config/kitty/kitty.conf" \
    "$AIROOTFS/etc/skel/Desktop/mulios-installer.desktop" \
    "$AIROOTFS/etc/skel/Desktop/taskmanager.desktop" \
    "$AIROOTFS/usr/local/bin/mulios-live-session" \
    "$AIROOTFS/usr/local/bin/mulios-polkit-agent" \
    "$AIROOTFS/usr/local/bin/mulios-first-pacman-sync" \
    "$AIROOTFS/usr/local/bin/cosmic-comp" \
    "$AIROOTFS/usr/local/bin/cosmic-launcher" \
    "$AIROOTFS/usr/local/bin/cosmic-app-library" \
    "$AIROOTFS/usr/local/bin/cosmic-workspaces"
do
    check_file "$path"
done

for path in \
    "$AIROOTFS/usr/local/bin/mulios-installer" \
    "$AIROOTFS/usr/local/bin/mulios-taskmanager" \
    "$AIROOTFS/usr/local/bin/mulios-credits" \
    "$AIROOTFS/usr/local/bin/mulios-polkit-agent" \
    "$AIROOTFS/usr/local/bin/mulios-first-pacman-sync" \
    "$AIROOTFS/usr/local/bin/mulios-live-session" \
    "$AIROOTFS/usr/local/bin/cosmic-comp" \
    "$AIROOTFS/usr/local/bin/cosmic-launcher" \
    "$AIROOTFS/usr/local/bin/cosmic-app-library" \
    "$AIROOTFS/usr/local/bin/cosmic-workspaces" \
    "$AIROOTFS/etc/NetworkManager/dispatcher.d/90-mulios-first-sync"
do
    check_executable "$path"
done

# ---------------------------------------------------------------------------
# KDE artifacts and retired desktop overlay files that must not remain
# ---------------------------------------------------------------------------
for path in \
    "$AIROOTFS/etc/sddm.conf" \
    "$AIROOTFS/etc/sddm.conf.d" \
    "$AIROOTFS/usr/share/sddm" \
    "$AIROOTFS/usr/share/plasma" \
    "$AIROOTFS/usr/share/kwin" \
    "$AIROOTFS/usr/share/aurorae" \
    "$AIROOTFS/usr/share/kstyle" \
    "$AIROOTFS/usr/share/kservices6" \
    "$AIROOTFS/usr/share/color-schemes" \
    "$AIROOTFS/usr/share/icons/WhiteSur" \
    "$AIROOTFS/usr/share/icons/WhiteSur-dark" \
    "$AIROOTFS/usr/share/icons/WhiteSur-light" \
    "$AIROOTFS/usr/lib/qt6/plugins/kwin" \
    "$AIROOTFS/usr/lib/qt6/plugins/kstyle_config" \
    "$AIROOTFS/usr/lib/qt6/plugins/styles/darkly6.so" \
    "$AIROOTFS/usr/lib/qt6/plugins/org.kde.kdecoration3" \
    "$AIROOTFS/usr/lib/qt6/plugins/org.kde.kdecoration3.kcm" \
    "$AIROOTFS/usr/lib/libbreezeenhancedcommon6.so.6" \
    "$AIROOTFS/usr/lib/libbreezeenhancedcommon6.so.6.5.0" \
    "$AIROOTFS/usr/lib/cmake/Darkly" \
    "$AIROOTFS/usr/bin/darkly-settings6" \
    "$AIROOTFS/usr/share/applications/darklystyleconfig.desktop" \
    "$AIROOTFS/usr/share/applications/kcm_darklydecoration.desktop" \
    "$AIROOTFS/usr/share/applications/kcm_breezeenhanced.desktop" \
    "$AIROOTFS/etc/mulios/theme-variant" \
    "$AIROOTFS/usr/local/bin/mulios-apply-wallpaper" \
    "$AIROOTFS/usr/local/bin/mulios-wallpaper-autostart" \
    "$AIROOTFS/etc/xdg/autostart/mulios-wallpaper.desktop" \
    "$AIROOTFS/etc/xdg/kdeglobals" \
    "$AIROOTFS/etc/xdg/kwinrc" \
    "$AIROOTFS/etc/xdg/plasmarc" \
    "$AIROOTFS/etc/xdg/ksplashrc" \
    "$AIROOTFS/etc/xdg/plasma-org.kde.plasma.desktop-appletsrc" \
    "$AIROOTFS/etc/skel/.config/kdeglobals" \
    "$AIROOTFS/etc/skel/.config/kwinrc" \
    "$AIROOTFS/etc/skel/.config/plasmarc" \
    "$AIROOTFS/etc/skel/.config/ksplashrc" \
    "$AIROOTFS/etc/skel/.config/plasma-org.kde.plasma.desktop-appletsrc" \
    "$AIROOTFS/etc/skel/.config/baloofilerc" \
    "$AIROOTFS/etc/skel/.config/niri" \
    "$AIROOTFS/usr/share/mulios/niri" \
    "$AIROOTFS/usr/local/bin/essential-session" \
    "$AIROOTFS/usr/local/bin/mulios-session" \
    "$AIROOTFS/usr/local/bin/mulios-logout" \
    "$AIROOTFS/usr/share/wayland-sessions/essential.desktop"
do
    check_absent "$path"
done

for legacy_script in \
    "$ROOT/scripts/build-kwin-effects.sh" \
    "$ROOT/scripts/glowbuild.sh" \
    "$ROOT/scripts/liquidbuild.sh" \
    "$ROOT/scripts/install-glow-material.sh" \
    "$ROOT/scripts/install-liquid-glass-theme.sh" \
    "$ROOT/scripts/install-rounded-theme.sh"
do
    check_absent "$legacy_script"
done

# ---------------------------------------------------------------------------
# Shell syntax: scripts/ and airootfs launchers
# ---------------------------------------------------------------------------
if command -v bash >/dev/null 2>&1; then
    while IFS= read -r -d '' file; do
        [[ "$file" == "$SCRIPT_DIR/test.sh" ]] && continue
        first_line="$(head -n 1 "$file" 2>/dev/null || true)"
        case "$first_line" in
            '#!/usr/bin/env bash'*|'#!/bin/bash'*|'#!/bin/sh'*|'#!/usr/bin/env sh'*)
                if bash -n "$file"; then
                    ok "shell syntax: $file"
                else
                    bad "shell syntax: $file"
                fi
                ;;
        esac
    done < <(find "$ROOT/scripts" "$AIROOTFS/usr/local/bin" "$AIROOTFS/root" -type f -print0)
fi

# ---------------------------------------------------------------------------
# Python syntax without writing __pycache__ into the profile
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    while IFS= read -r -d '' file; do
        if python3 -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8-sig").read(), filename=sys.argv[1])' "$file"; then
            ok "python syntax: $file"
        else
            bad "python syntax: $file"
        fi
    done < <(find "$AIROOTFS/opt" -type f -name '*.py' -not -path '*/__pycache__/*' -print0)
fi

if [[ -s "$AIROOTFS/usr/bin/mulios-taskmanager" && -x "$AIROOTFS/usr/bin/mulios-taskmanager" ]]; then
    ok "compiled Rust task manager binary is installed"
else
    bad "compiled Rust task manager binary is missing or not executable"
fi

# ---------------------------------------------------------------------------
# Desktop entry validation
# ---------------------------------------------------------------------------
if command -v desktop-file-validate >/dev/null 2>&1; then
    while IFS= read -r -d '' file; do
        if desktop-file-validate "$file"; then
            ok "desktop entry: $file"
        else
            bad "desktop entry: $file"
        fi
    done < <(find \
        "$AIROOTFS/usr/share/applications" \
        "$AIROOTFS/etc/xdg/autostart" \
        "$AIROOTFS/etc/skel/Desktop" \
        -type f -name '*.desktop' -print0 2>/dev/null)
fi

# ---------------------------------------------------------------------------
# Wallpaper and launcher invariants
# ---------------------------------------------------------------------------
if grep -RInE 'wallpaper\.(jpg|jpeg)' "$AIROOTFS" "$ROOT/docs" >/dev/null 2>&1; then
    bad "stale wallpaper.jpg reference found"
else
    ok "no stale wallpaper.jpg references"
fi

if grep -RInE 'Exec=/usr/bin/python3 /opt/(taskmanager|credits)' "$AIROOTFS/usr/share/applications" >/dev/null 2>&1; then
    bad "application desktop entries bypass the MuliOS launch wrappers"
else
    ok "application desktop entries use MuliOS launch wrappers"
fi

if grep -q '^webkit2gtk-4\.1$' "$PROFILE/packages.x86_64"; then
    ok "WebKitGTK runtime for the Rust task manager is included"
else
    bad "WebKitGTK runtime for the Rust task manager is missing from the live package set"
fi

check_desktop_launcher "$AIROOTFS/usr/share/applications/taskmanager.desktop" "/usr/bin/mulios-taskmanager"
check_desktop_launcher "$AIROOTFS/usr/share/applications/mulios-credits.desktop" "/usr/local/bin/mulios-credits"

if command -v python3 >/dev/null 2>&1; then
    if python3 -m py_compile "$AIROOTFS"/usr/lib/mulios_policy/*.py; then
        ok "policy engine compiles"
    else
        bad "policy engine compile"
    fi
    find "$AIROOTFS/usr/lib/mulios_policy" -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# MUpdate invariants
# ---------------------------------------------------------------------------
capacity_fail=0
for mupdate in \
    "$AIROOTFS/usr/local/bin/mupdate" \
    "$AIROOTFS/opt/mulios-installer/mupdate"
do
    if ! grep -q 'check_writable_capacity' "$mupdate" ||
       ! grep -q 'Failure writing output to destination' "$mupdate"; then
        bad "MUpdate does not diagnose local storage write failures"
        capacity_fail=1
        break
    fi
done
if [[ "$capacity_fail" -eq 0 ]]; then
    ok "MUpdate checks storage capacity before profile installation"
fi

if ! grep -q "geo.mirror.pkgbuild.com/\$repo/os/\$arch" "$AIROOTFS/etc/pacman.d/mirrorlist" ||
   ! grep -q "geo.mirror.pkgbuild.com/\$repo/os/\$arch" "$AIROOTFS/opt/mulios-installer/backend/native_installer_worker.py" ||
   ! grep -q 'configure_arch_mirrors' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -q 'configure_arch_mirrors' "$AIROOTFS/opt/mulios-installer/mupdate"; then
    bad "Installer and MUpdate do not prefer official Arch mirrors"
else
    ok "Installer and MUpdate configure official Arch mirrors with fallbacks"
fi

if ! grep -q 'prepare_profile_kernel_conflicts' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -q 'Refusing to move game-kernel header files' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -q 'prepare_profile_kernel_conflicts' "$AIROOTFS/opt/mulios-installer/mupdate"; then
    bad "MUpdate does not safely quarantine unowned game-kernel header conflicts"
else
    ok "MUpdate guards and quarantines stale unowned game-kernel header conflicts"
fi

if ! grep -q 'media.githubusercontent.com/media' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -q 'Git LFS profile package integrity check failed' "$AIROOTFS/usr/local/bin/mupdate"; then
    bad "MUpdate does not verify and retrieve Git LFS profile archives"
else
    ok "MUpdate verifies and retrieves Git LFS profile archive payloads"
fi

if ! grep -Fq 'optional sh/packages.sh' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -Fq 'No bundled Arch package files were found' "$AIROOTFS/usr/local/bin/mupdate" ||
   ! grep -Fq 'continuing profile installation' "$AIROOTFS/usr/local/bin/mupdate"; then
    bad "MUpdate must treat profile package archives and package-script failures as optional"
else
    ok "MUpdate continues when optional profile packages are missing or fail"
fi

if ! grep -Fq 'cmd_profile' "$AIROOTFS/usr/local/bin/mupdate"; then
    bad "MUpdate profile subcommand is missing"
else
    ok "MUpdate keeps its profile subcommand"
fi

# ---------------------------------------------------------------------------
# Installer invariants carried over from previous phases
# ---------------------------------------------------------------------------
WORKER="$AIROOTFS/opt/mulios-installer/backend/native_installer_worker.py"

if ! grep -q 'local_storage_failure' "$WORKER" ||
   ! grep -q 'INSUFFICIENT SPACE' "$WORKER"; then
    bad "Installer does not distinguish local storage failures from mirror outages"
else
    ok "Installer diagnoses local storage failures before pacman refresh"
fi

if ! grep -q 'See /var/log/mulios/install.log' "$WORKER"; then
    bad "Installer does not expose the underlying profile failure details"
else
    ok "Installer profile errors include the underlying failure details"
fi

if ! grep -q 'mulios-state-' "$AIROOTFS/usr/local/bin/mulios-credits"; then
    bad "Credits launcher has no writable fallback for its log directory"
else
    ok "Credits launcher falls back when the user's state directory is not writable"
fi

if [[ -f "$ROOT/taskmanager/src-tauri/tauri.conf.json" &&
      -f "$ROOT/taskmanager/Cargo.lock" &&
      ! -e "$AIROOTFS/opt/taskmanager" ]]; then
    ok "Rust task manager source is retained outside the ISO filesystem"
else
    bad "Rust task manager source is missing or is still included in the ISO filesystem"
fi

if grep -Fq '/usr/bin/python3' "$AIROOTFS/usr/local/bin/mulios-credits" &&
   [[ -f "$AIROOTFS/opt/credits/main.py" ]]; then
    ok "Credits launcher invokes its Python 3 interpreter explicitly"
else
    bad "Credits launcher does not invoke /usr/bin/python3 explicitly"
fi

if ! grep -Fq 'module_dir / "pkgbase"' "$WORKER" ||
   ! grep -Fq 'package.startswith("linux-mulios")' "$WORKER" ||
   ! grep -Fq 'self.kernel_image_name = f"vmlinuz-{self.kernel_package}"' "$WORKER" ||
   ! grep -Fq 'ALL_kver="/boot/{kernel_name}"' "$WORKER"; then
    bad "Installer does not detect the MuliOS kernel release/package dynamically"
else
    ok "Installer derives kernel image, release, and mkinitcpio preset from package metadata"
fi

for template in \
    "$PROFILE/grub/grub.cfg" \
    "$PROFILE/efiboot/loader/entries/01-archiso-linux.conf" \
    "$PROFILE/efiboot/loader/entries/02-archiso-speech-linux.conf" \
    "$PROFILE/syslinux/archiso_sys-linux.cfg"
do
    if grep -q '@MULIOS_VERSION@' "$template"; then
        ok "version placeholder: $template"
    else
        bad "boot menu template lost its version placeholder: $template"
    fi
done

if ! grep -Fq 'pacman_conf="pacman.conf"' "$PROFILE/profiledef.sh" ||
   ! grep -Fq 'Server = @MULIOS_PACKAGE_REPO@' "$PROFILE/pacman.conf.in" ||
   [[ -e "$PROFILE/pacman.conf" ]]; then
    bad "profile must provide only the pacman.conf.in template"
else
    ok "pacman.conf is generated from pacman.conf.in"
fi

if ! grep -Eq '^ParallelDownloads[[:space:]]*=[[:space:]]*3$' "$AIROOTFS/etc/pacman.conf"; then
    bad "Pacman parallel downloads are not limited to a conservative value"
else
    ok "Pacman uses conservative parallel downloads"
fi

for boot_config in \
    "$PROFILE/grub/grub.cfg" \
    "$PROFILE/efiboot/loader/entries/01-archiso-linux.conf" \
    "$PROFILE/efiboot/loader/entries/02-archiso-speech-linux.conf" \
    "$PROFILE/syslinux/archiso_sys-linux.cfg"
do
    if ! grep -q 'cow_spacesize=4G' "$boot_config"; then
        bad "Live ISO writable overlay is not configured to 4 GiB: $boot_config"
    else
        ok "Live ISO writable overlay is configured to 4 GiB: $boot_config"
    fi
done

if ! python3 "$ROOT/scripts/check-installer-order.py" "$WORKER" install; then
    bad "Installer must install the kernel image before copying the live airootfs"
else
    ok "Installer installs the kernel image before copying the live airootfs"
fi

if ! grep -Fq 'source = Path("/usr/local/bin/mupdate")' "$WORKER" ||
   grep -Fq 'Path("/opt/mulios-installer/mupdate")' "$WORKER"; then
    bad "Installer must use the canonical /usr/local/bin/mupdate"
else
    ok "Installer uses the canonical MUpdate executable"
fi

if ! grep -Fq 'package.startswith("linux-mulios")' "$WORKER" ||
   ! grep -Fq 'def verify_selected_kernel' "$WORKER" ||
   ! grep -Fq 'self.verify_selected_kernel()' "$WORKER"; then
    bad "Installer must detect and verify the universal MuliOS kernel for every profile"
else
    ok "All profiles use and verify the detected universal MuliOS kernel"
fi

if ! python3 "$ROOT/scripts/check-installer-order.py" "$WORKER" profile; then
    bad "Profile kernel is installed before initramfs and GRUB generation"
else
    ok "Profile kernel is installed before initramfs and GRUB generation"
fi

# ---------------------------------------------------------------------------
# KDE-free runtime overlay scan
# ---------------------------------------------------------------------------
KDE_RUNTIME_RE='plasma|sddm|KWin|kwin|kdialog|kbuildsycoca|qdbus|kwriteconfig|kdeglobals|kwinrc|plasmarc|ksplash|kscreenlocker|org\.kde|WhiteSur|darkly|systemsettings'
if grep -RInE --binary-files=without-match "$KDE_RUNTIME_RE" \
    "$AIROOTFS/etc" \
    "$AIROOTFS/usr/local/bin" \
    "$AIROOTFS/usr/share/applications" \
    --exclude='mupdate' \
    >/tmp/mulios-kde-runtime-scan.$$ 2>/dev/null; then
    bad "active MuliOS overlay files still reference KDE components:"
    sed 's/^/    /' /tmp/mulios-kde-runtime-scan.$$
    fail=1
else
    ok "no KDE component references in active overlay configs, launchers or desktop entries"
fi
rm -f /tmp/mulios-kde-runtime-scan.$$

if grep -RInE 'OnlyShowIn=.*KDE' "$AIROOTFS/etc" "$AIROOTFS/usr/share" >/dev/null 2>&1; then
    bad "KDE-only desktop autostart entries remain"
else
    ok "no KDE-only desktop autostart entries remain"
fi

# ---------------------------------------------------------------------------
# Current COSMIC/Settings/installer contract checks in Python
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    if ! MULIOS_TEST_ROOT="$ROOT" python3 - <<'PY'
import ast
import json
import os
import re
import sys
import tomllib
from pathlib import Path

root = Path(os.environ["MULIOS_TEST_ROOT"])
profile = root / "profile"
ai = profile / "airootfs"
errors = []


def check(condition, ok_message, fail_message=None):
    if condition:
        print(f"[OK] {ok_message}")
    else:
        message = fail_message or ok_message
        print(f"[FAIL] {message}")
        errors.append(message)


def text(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError):
        return ""


def file_exists(path):
    return path.is_file() or path.is_symlink()


# --- package set -----------------------------------------------------------
packages_text = text(profile / "packages.x86_64")
packages = {
    line.strip()
    for line in packages_text.splitlines()
    if line.strip() and not line.strip().startswith("#")
}
required_packages = [
    "linux-mulios", "linux-mulios-profiles", "archiso", "mkinitcpio",
    "grub", "efibootmgr", "os-prober",
    "cosmic-session", "cosmic-greeter", "cosmic-settings-daemon",
    "cosmic-settings", "cosmic-terminal", "cosmic-store", "cosmic-text-editor",
    "cosmic-viewer", "cosmic-player", "cosmic-monitor", "cosmic-sound-theme",
    "cosmic-theme-bundles", "xdg-desktop-portal-cosmic", "essential-de",
    "vitrine", "greetd", "plymouth",
    "xdg-desktop-portal", "xdg-desktop-portal-gtk", "gnome-keyring",
    "pipewire", "pipewire-pulse", "wireplumber",
    "networkmanager", "upower", "power-profiles-daemon", "brightnessctl",
    "polkit", "polkit-gnome", "zenity", "xdg-utils", "xdg-terminal-exec",
    "qt6-wayland", "wl-clipboard", "grim", "slurp", "mesa", "vulkan-swrast",
    "webkit2gtk-4.1", "gstreamer", "gst-plugins-base", "gst-plugins-good",
    "gst-plugins-bad", "gst-plugins-ugly", "gst-libav", "gst-plugin-va",
    "python", "pyside6", "jq", "unzip", "7zip", "fastfetch", "kitty", "git",
    "intel-media-driver", "libva-intel-driver", "alsa-ucm-conf",
    "bluez", "bluez-utils", "udisks2", "gvfs", "gvfs-mtp", "tumbler",
]
missing_packages = sorted(p for p in required_packages if p not in packages)
check(
    not missing_packages,
    "COSMIC, Essential Desktop, greetd, Plymouth and required system packages are listed",
    "missing required packages in packages.x86_64: " + ", ".join(missing_packages),
)

for obsolete in ("niri-mulios", "aluminium", "cage", "xdg-desktop-portal-gnome"):
    check(
        obsolete not in packages,
        f"retired package is no longer listed: {obsolete}",
        f"retired pre-COSMIC package is still listed: {obsolete}",
    )

forbidden_pkg_re = re.compile(
    r"^(?:plasma(?:$|-)|kwin(?:$|-)|sddm(?:$|-)|kde(?:$|-)|kf6(?:-|$)|"
    r"polkit-kde(?:-|$)|dolphin$|kdialog$|kservice$|systemsettings$|"
    r"breeze(?:$|-)|aurorae(?:$|-)|kdecoration(?:$|-)|darkly(?:$|-)|"
    r"kio(?:$|-)|kconfig(?:$|-)|kcoreaddons(?:$|-)|ki18n(?:$|-)|"
    r"kirigami(?:$|-)|kcmutils(?:$|-)|kscreen(?:$|-)|kwallet(?:$|-)|"
    r"kpackage(?:$|-)|kwindowsystem(?:$|-)|kglobalaccel(?:$|-)|"
    r"knotifications(?:$|-)|kcrash(?:$|-)|knewstuff$|baloo(?:$|-)|solid$)"
)
forbidden_packages = sorted(p for p in packages if forbidden_pkg_re.search(p))
check(
    not forbidden_packages,
    "package list contains no KDE Plasma, KWin, SDDM or KDE framework packages",
    "KDE packages still listed in packages.x86_64: " + ", ".join(forbidden_packages),
)

# --- profiledef file permissions and build script --------------------------
profiledef = text(profile / "profiledef.sh")
for permission_entry in (
    '["/usr/local/bin/mulios-installer"]="0:0:0755"',
    '["/usr/local/bin/mulios-taskmanager"]="0:0:0755"',
    '["/usr/bin/mulios-taskmanager"]="0:0:0755"',
    '["/usr/local/bin/mulios-credits"]="0:0:0755"',
    '["/etc/polkit-1/rules.d/50-mulios-power.rules"]="0:0:0644"',
    '["/usr/local/bin/mulios-polkit-agent"]="0:0:0755"',
    '["/usr/local/bin/mulios-first-pacman-sync"]="0:0:0755"',
    '["/etc/NetworkManager/dispatcher.d/90-mulios-first-sync"]="0:0:0755"',
):
    check(
        permission_entry in profiledef,
        f"profiledef.sh sets permissions for {permission_entry.split(']')[0].lstrip('[\"')}",
        f"profiledef.sh is missing file_permissions entry: {permission_entry}",
    )
check(
    "mulios-apply-wallpaper" not in profiledef and "mulios-wallpaper-autostart" not in profiledef,
    "profiledef.sh has no retired KDE wallpaper helper permissions",
    "profiledef.sh still references retired KDE wallpaper helpers",
)

build_sh = root / "scripts" / "build.sh"
build_text = text(build_sh)
check(
    os.access(build_sh, os.X_OK),
    "scripts/build.sh is executable",
    "scripts/build.sh is not executable",
)
check(
    "mkarchiso" in build_text and "refresh-local-repo.sh" in build_text and "stage_profile" in build_text,
    "scripts/build.sh refreshes the local repository, stages the profile and invokes mkarchiso",
    "scripts/build.sh no longer refreshes the local repository, stages the profile or invokes mkarchiso",
)
check(
    "MULIOS_RELEASE_BRANCH=" in build_text and "RELEASE_BRANCH" in build_text,
    "scripts/build.sh writes the release branch into the ISO os-release",
    "scripts/build.sh does not write MULIOS_RELEASE_BRANCH into os-release",
)
for forbidden_build_word in (
    "MULIOS_THEME_VARIANT", "kwin", "KWin", "glowbuild", "liquidbuild",
    "install-glow-material", "install-rounded-theme", "install-liquid-glass-theme",
    "build-kwin-effects",
):
    check(
        forbidden_build_word not in build_text,
        f"scripts/build.sh no longer references KDE theme build input: {forbidden_build_word}",
        f"scripts/build.sh still references KDE theme build input: {forbidden_build_word}",
    )

# --- current MuliOS-owned packaging ----------------------------------------
profiles_pkgbuild = text(root / "packaging" / "linux-mulios-profiles" / "PKGBUILD")
check(
    all(token in profiles_pkgbuild for token in (
        "pkgname=linux-mulios-profiles", "mulios-profile.py",
        "/usr/bin/mulios-profile", "/usr/bin/mulios-benchmark",
        "profile-schema.json", "builder", "mulios-profile.service",
        "gamemode-hook", "gamemode.ini",
    )),
    "linux-mulios-profiles PKGBUILD installs the profile engine, schema, builder, service and gamemode hook",
    "linux-mulios-profiles PKGBUILD is missing runtime profile engine pieces",
)
schema_path = root / "packaging" / "linux-mulios-profiles" / "profile-schema.json"
try:
    schema_data = json.loads(text(schema_path))
    schema_ok = isinstance(schema_data, dict) and schema_data.get("schema_version") == 1 and "schedulers" in schema_data
except (ValueError, TypeError):
    schema_ok = False
check(
    schema_ok,
    "linux-mulios-profiles profile-schema.json is valid schema version 1",
    "linux-mulios-profiles profile-schema.json is missing or invalid",
)
profile_py = root / "packaging" / "linux-mulios-profiles" / "mulios-profile.py"
try:
    ast.parse(text(profile_py))
    profile_py_ok = True
except SyntaxError:
    profile_py_ok = False
check(
    profile_py_ok and profile_py.is_file(),
    "linux-mulios-profiles mulios-profile.py parses as Python",
    "linux-mulios-profiles mulios-profile.py is missing or has a syntax error",
)
check(
    not file_exists(ai / "usr" / "local" / "bin" / "mulios-profile")
    and "linux-mulios-profiles" in packages,
    "MuliOS profiles are provided by the packaged linux-mulios-profiles engine",
)
check(
    not (root / "packaging" / "vitrine").exists()
    and not (root / "packaging" / "essential-de").exists(),
    "desktop application packaging is owned outside MuliOS-Arch",
    "obsolete duplicate vitrine or essential-de packaging remains in MuliOS-Arch",
)

# --- greetd live session config --------------------------------------------
greetd_path = ai / "etc/greetd/cosmic-greeter.toml"
try:
    greetd = tomllib.loads(text(greetd_path))
except Exception as exc:  # noqa: BLE001
    greetd = {}
    check(False, "cosmic-greeter live config is valid TOML", f"cosmic-greeter live config is invalid TOML: {exc}")

default_session = greetd.get("default_session", {}) if isinstance(greetd, dict) else {}
initial_session = greetd.get("initial_session", {}) if isinstance(greetd, dict) else {}
default_command = str(default_session.get("command", ""))
initial_command = str(initial_session.get("command", ""))
check(
    "cosmic-greeter-start" in default_command
    and "cage" not in default_command
    and "essential-greeter" not in default_command
    and "regreet" not in default_command
    and "tuigreet" not in default_command,
    "greetd default_session runs cosmic-greeter without cage or legacy greeters",
    f"greetd default_session is not the COSMIC Greeter: {default_command!r}",
)
check(
    default_session.get("user") == "cosmic-greeter",
    "greetd default_session runs as the cosmic-greeter user",
    f"greetd default_session user is not cosmic-greeter: {default_session.get('user')!r}",
)
check(
    initial_session.get("user") == "liveuser"
    and initial_command == "/usr/local/bin/mulios-live-session",
    "greetd live initial_session autologs liveuser into the COSMIC live session",
    f"greetd initial_session is not the live COSMIC autologin: user={initial_session.get('user')!r} command={initial_command!r}",
)
check(
    not (ai / "etc/greetd/config.toml").exists(),
    "legacy /etc/greetd/config.toml is removed from the live overlay",
    "legacy /etc/greetd/config.toml is still present",
)

power_rules = ai / "etc/polkit-1/rules.d/50-mulios-power.rules"
check(
    power_rules.is_file()
    and "polkit.addRule" in text(power_rules)
    and "org.freedesktop.login1.reboot" in text(power_rules)
    and "org.freedesktop.login1.power-off" in text(power_rules)
    and "org.freedesktop.login1.suspend" in text(power_rules)
    and "org.freedesktop.login1.hibernate" in text(power_rules),
    "lock-screen power actions have a local wheel polkit rule",
    "lock-screen power polkit rule is missing or incomplete",
)

# --- display manager and enabled system services ---------------------------
dm = ai / "etc/systemd/system/display-manager.service"
dm_target = os.readlink(dm) if dm.is_symlink() else ""
check(
    dm.is_symlink() and Path(dm_target).name == "cosmic-greeter.service",
    "display-manager.service points to cosmic-greeter.service",
    f"display-manager.service must be a symlink to cosmic-greeter.service (got {dm_target!r})",
)

check(
    (ai / "etc/NetworkManager/dispatcher.d/90-mulios-first-sync").is_file()
    and (ai / "usr/local/bin/mulios-first-pacman-sync").is_file()
    and "pacman -Sy" in text(ai / "usr/local/bin/mulios-first-pacman-sync")
    and "mulios-first-pacman-sync.service" in text(ai / "etc/NetworkManager/dispatcher.d/90-mulios-first-sync"),
    "first Internet connection triggers pacman -Sy through NetworkManager dispatcher",
    "first-Internet pacman sync hook is missing or incomplete",
)

for service in (
    "NetworkManager.service", "bluetooth.service", "upower.service",
    "power-profiles-daemon.service", "udisks2.service",
):
    link = ai / "etc/systemd/system/multi-user.target.wants" / service
    target = os.readlink(link) if link.is_symlink() else ""
    check(
        link.is_symlink() and Path(target).name == service,
        f"{service} is enabled for multi-user.target",
        f"{service} enablement symlink is missing or wrong (got {target!r})",
    )

# --- portals and COSMIC session --------------------------------------------
portal_conf = ai / "etc/xdg/xdg-desktop-portal/portals.conf"
if portal_conf.exists():
    portal_text = text(portal_conf)
    check(
        "cosmic" in portal_text,
        "desktop portal configuration selects the COSMIC backend",
        "desktop portal configuration does not select the COSMIC backend",
    )
else:
    check(
        "xdg-desktop-portal-cosmic" in packages
        and "xdg-desktop-portal" in packages
        and "xdg-desktop-portal-gtk" in packages,
        "COSMIC portal packages are selected without a conflicting portals.conf override",
        "COSMIC portal packages are missing",
    )

live_session = text(ai / "usr/local/bin/mulios-live-session")
check(
    "MULIOS_LIVE_SESSION=1" in live_session and "/usr/bin/start-cosmic" in live_session,
    "mulios-live-session starts the COSMIC session",
    "mulios-live-session does not start the COSMIC session",
)
for wrapper, target in (
    ("cosmic-comp", "/usr/bin/cosmic-comp"),
    ("cosmic-launcher", "/usr/bin/cosmic-launcher"),
    ("cosmic-app-library", "/usr/bin/cosmic-app-library"),
    ("cosmic-workspaces", "/usr/bin/cosmic-workspaces"),
):
    wrapper_text = text(ai / "usr/local/bin" / wrapper)
    check(
        target in wrapper_text,
        f"{wrapper} wrapper invokes the packaged COSMIC binary",
        f"{wrapper} wrapper does not invoke {target}",
    )
check(
    "MULIOS_LIVE_SESSION" in text(ai / "usr/local/bin/cosmic-comp")
    and "--no-xwayland" in text(ai / "usr/local/bin/cosmic-comp"),
    "cosmic-comp wrapper applies the live-session XWayland policy",
    "cosmic-comp wrapper does not apply the live-session XWayland policy",
)

# --- skel and shell configuration ------------------------------------------
for cfg_path in (
    ai / "etc/skel/.config/fastfetch/config.jsonc",
    ai / "etc/fastfetch/config.jsonc",
):
    try:
        cfg_data = json.loads(text(cfg_path))
        cfg_ok = (
            isinstance(cfg_data, dict)
            and isinstance(cfg_data.get("logo"), dict)
            and cfg_data["logo"].get("source") == "/usr/share/mulios/fastfetch/logo.txt"
            and isinstance(cfg_data.get("modules"), list)
            and len(cfg_data["modules"]) > 0
        )
    except (ValueError, TypeError):
        cfg_ok = False
    check(
        cfg_ok,
        f"fastfetch config is valid JSON and uses the MuliOS logo: {cfg_path.relative_to(ai)}",
        f"fastfetch config is invalid or lacks the MuliOS logo: {cfg_path.relative_to(ai)}",
    )
check(
    (ai / "usr/share/mulios/fastfetch/logo.txt").is_file()
    and (ai / "usr/share/mulios/fastfetch/logo.txt").stat().st_size > 0,
    "MuliOS fastfetch logo is present and non-empty",
    "MuliOS fastfetch logo is missing or empty",
)
kitty_cfg = text(ai / "etc/skel/.config/kitty/kitty.conf")
check(
    len(kitty_cfg.strip()) > 0,
    "default kitty configuration is present",
    "default kitty configuration is missing or empty",
)
for desktop_rel in (
    "etc/skel/Desktop/mulios-installer.desktop",
    "etc/skel/Desktop/taskmanager.desktop",
):
    check(
        (ai / desktop_rel).is_file(),
        f"live desktop shortcut exists: {desktop_rel}",
        f"live desktop shortcut is missing: {desktop_rel}",
    )
check(
    (ai / "etc/xdg/autostart/mulios-welcome.desktop").is_file()
    and "mulios-changelog" in text(ai / "etc/xdg/autostart/mulios-welcome.desktop"),
    "MuliOS welcome autostart entry launches the changelog application",
    "MuliOS welcome autostart entry is missing or wrong",
)

# --- Plymouth logo and throbber theme --------------------------------------
plymouth_dir = ai / "usr/share/plymouth/themes/mulios"
plymouth_script = text(plymouth_dir / "mulios.script")
plymouth_theme = text(plymouth_dir / "mulios.plymouth")
plymouth_daemon = text(ai / "etc/plymouth/plymouthd.conf")
plymouth_hook = text(ai / "etc/mkinitcpio.conf.d/archiso.conf")
plymouth_plymouth = text(ai / "etc/mkinitcpio.conf.d/plymouth.conf")
plymouth_assets_ok = all(
    (plymouth_dir / f"throbber-{index:04d}.png").is_file()
    and (plymouth_dir / f"throbber-{index:04d}.png").stat().st_size > 0
    for index in range(1, 37)
)
check(
    "Theme=mulios" in plymouth_daemon
    and "Name=MuliOS" in plymouth_theme
    and "ModuleName=script" in plymouth_theme
    and "ScriptFile=/usr/share/plymouth/themes/mulios/mulios.script" in plymouth_theme,
    "Plymouth theme configuration selects the MuliOS script theme",
    "Plymouth theme configuration is missing or incomplete",
)
check(
    "Window.SetBackgroundTopColor(0, 0, 0)" in plymouth_script
    and "Window.SetBackgroundBottomColor(0, 0, 0)" in plymouth_script
    and 'Image("logo.png")' in plymouth_script
    and "for (i = 1; i <= 36; i++)" in plymouth_script
    and "throbber-" in plymouth_script,
    "Plymouth MuliOS theme intentionally renders the black background with logo and throbber animation",
    "Plymouth MuliOS theme no longer renders the expected logo and throbber animation",
)
check(
    plymouth_assets_ok
    and (plymouth_dir / "logo.png").is_file()
    and (plymouth_dir / "logo.png").stat().st_size > 0,
    "Plymouth logo and all 36 throbber frames are present and non-empty",
    "Plymouth logo or throbber frames are missing or empty",
)
check(
    "plymouth" in plymouth_hook
    and "HOOKS=(base udev microcode modconf kms plymouth" in plymouth_hook
    and "filesystems" in plymouth_hook
    and "logo.png" in plymouth_hook
    and "throbber-0001.png" in plymouth_hook
    and "throbber-0036.png" in plymouth_hook,
    "archiso mkinitcpio hook embeds the Plymouth theme assets",
    "archiso mkinitcpio hook does not embed the Plymouth assets",
)
check(
    plymouth_plymouth.strip() != "" and "Theme" not in plymouth_plymouth,
    "Plymouth drop-in keeps the archiso hooks intact without overriding them",
    "Plymouth mkinitcpio drop-in is missing or overrides the archiso config",
)
for plymouth_unit in ("plymouth-quit.service", "plymouth-quit-wait.service"):
    check(
        not (ai / "etc/systemd/system" / plymouth_unit).is_symlink(),
        f"profile does not mask {plymouth_unit}",
        f"profile masks {plymouth_unit}; installed graphical greeter cannot start while plymouthd holds tty1",
    )

# --- system helper scripts and policy assets -------------------------------
polkit_agent = text(ai / "usr/local/bin/mulios-polkit-agent")
check(
    "polkit-gnome" in polkit_agent,
    "mulios-polkit-agent launches polkit-gnome authentication",
    "mulios-polkit-agent does not launch polkit-gnome authentication",
)
polkit_theme = text(ai / "usr/share/themes/Mulios-Polkit/gtk-3.0/gtk.css")
check(
    "GTK_THEME=Mulios-Polkit" in polkit_agent,
    "mulios-polkit-agent applies the polkit-only GTK theme",
    "mulios-polkit-agent does not apply the polkit-only GTK theme",
)
check(
    "gtk-contained-dark.css" in polkit_theme and "window" in polkit_theme,
    "polkit theme inherits Adwaita dark and styles the prompt",
    "polkit theme does not inherit Adwaita dark",
)
check(
    not (ai / "etc/gtk-3.0/gtk.css").exists()
    and not (ai / "etc/skel/.config/gtk-3.0/gtk.css").exists(),
    "global GTK CSS overrides are removed so GTK applications keep their UI",
    "global GTK CSS overrides still affect every GTK application",
)
pacman_init = text(ai / "etc/systemd/system/pacman-init.service")
check(
    re.search(r"(?m)^After=.*time-sync\.target", pacman_init) is None
    and re.search(r"(?m)^Before=.*cosmic-greeter\.service", pacman_init) is not None
    and re.search(r"(?m)^Before=.*greetd\.service", pacman_init) is not None,
    "pacman-init does not wait for time sync and finishes before cosmic-greeter/greetd",
    "pacman-init can stall on time-sync.target or race cosmic-greeter/greetd",
)

for policy_file in (
    "usr/share/mulios-policy/profiles.json",
    "usr/share/mulios-policy/bundles.json",
):
    try:
        policy_data = json.loads(text(ai / policy_file))
        policy_ok = isinstance(policy_data, dict) and policy_data.get("schema_version") == 1
    except (ValueError, TypeError):
        policy_ok = False
    check(
        policy_ok,
        f"System Policy Engine data is valid JSON: {policy_file}",
        f"System Policy Engine data is missing or invalid: {policy_file}",
    )

credits_wrapper = text(ai / "usr/local/bin/mulios-credits")
taskmanager_wrapper = text(ai / "usr/local/bin/mulios-taskmanager")
check(
    "kdialog" not in credits_wrapper and "zenity" in credits_wrapper,
    "Credits launcher uses zenity instead of kdialog for diagnostics",
    "Credits launcher still uses kdialog or lacks zenity fallback",
)
check(
    "kdialog" not in taskmanager_wrapper and "zenity" in taskmanager_wrapper,
    "Task Manager launcher uses zenity instead of kdialog for diagnostics",
    "Task Manager launcher still uses kdialog or lacks zenity fallback",
)

# --- MUpdate KDE-free contract ---------------------------------------------
mupdate_text = text(ai / "usr/local/bin/mupdate")
check(
    "profile/airootfs/etc/greetd/cosmic-greeter.toml" in mupdate_text
    and "profile/airootfs/etc/greetd/config.toml" in mupdate_text,
    "MUpdate protects the live greetd cosmic-greeter and legacy config paths",
    "MUpdate does not protect the live greetd configuration paths",
)
for forbidden_mupdate_token in (
    "sync_glow_material", "migrate_rounded_user_configs", "install-glow-material",
    "GLOW_MATERIAL_COMMIT", "kwinrc", "kdeglobals", "plasmarc", "aurorae",
    "ROUNDED-DARK",
):
    check(
        forbidden_mupdate_token not in mupdate_text,
        f"MUpdate contains no KDE theme logic: {forbidden_mupdate_token}",
        f"MUpdate still references KDE theme logic: {forbidden_mupdate_token}",
    )

# --- installer Python contract ---------------------------------------------
installer_dir = ai / "opt/mulios-installer"
main_py = text(installer_dir / "main.py")
desktop_py = text(installer_dir / "pages/desktop_page.py")
summary_py = text(installer_dir / "pages/summary_page.py")
settings_py = text(installer_dir / "config/settings.py")
profile_page_py = text(installer_dir / "pages/profile_page.py")
worker_py = text(installer_dir / "backend/native_installer_worker.py")
readme = text(installer_dir / "README.md")

check(
    re.search(r"COSMIC", desktop_py, re.IGNORECASE) is not None
    and re.search(r"Essential", desktop_py, re.IGNORECASE) is not None
    and not re.search(r"KWin|kwin|Better Blur|refresh_effects", desktop_py),
    "installer desktop page describes the fixed COSMIC + Essential DE desktop",
    "installer desktop page does not describe COSMIC + Essential DE or references KWin",
)
check(
    "desktop_effect" not in summary_py and not re.search(r"KWin|kwin", summary_py),
    "installer summary has no KDE desktop effect field",
    "installer summary still contains desktop effect or KWin fields",
)
check(
    "COSMIC" in readme
    and "cosmic-greeter" in readme
    and "greetd" in readme
    and "niri" not in readme.lower(),
    "installer README describes the COSMIC + cosmic-greeter installation",
    "installer README is not updated for the COSMIC + cosmic-greeter installation",
)

try:
    settings_tree = ast.parse(settings_py)
    settings_value = None
    for node in settings_tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "DESKTOP_ENVIRONMENTS"
            for target in node.targets
        ):
            settings_value = node.value
            break
    settings_repr = ast.unparse(settings_value) if settings_value is not None else ""
    check(
        bool(settings_repr) and "essential" in settings_repr.lower()
        and "cosmic" in settings_repr.lower()
        and "kde" not in settings_repr.lower() and "plasma" not in settings_repr.lower(),
        "installer settings list COSMIC with Essential DE as the only desktop environment",
        f"DESKTOP_ENVIRONMENTS is not fixed to COSMIC + Essential DE: {settings_repr!r}",
    )
except SyntaxError as exc:
    check(False, "installer settings.py parses", f"installer settings.py syntax error: {exc}")

for forbidden_ui_token in (
    "preview_desktop_effect", "org.kde.kwin", "qdbus", "kwriteconfig",
    "refresh_effects", "desktop_effect", "preview_button", "refresh_effects_button",
):
    check(
        forbidden_ui_token not in main_py,
        f"installer main.py no longer contains KWin preview code: {forbidden_ui_token}",
        f"installer main.py still contains KWin preview code: {forbidden_ui_token}",
    )
check(
    "self.profile_refresh_button.setVisible(index == IDX_PROFILE)" in main_py,
    "installer main.py keeps the profile refresh button in the navigation footer",
    "installer main.py lost the profile refresh footer button",
)
check(
    "desktop_environment" in main_py and "selected_effect" not in main_py,
    "installer main.py collects desktop_environment without a desktop_effect choice",
    "installer main.py still collects desktop_effect or lacks desktop_environment",
)
check(
    "_ProfileFetchWorker" in profile_page_py
    and "thread.started.connect(worker.run)" in profile_page_py
    and "mulios-profile" in profile_page_py
    and not re.search(r"api\.github\.com|MuliOS-dev/update|urllib", profile_page_py),
    "profile refresh runs mulios-profile list asynchronously without network access",
    "profile refresh is not the asynchronous local mulios-profile implementation",
)

try:
    worker_tree = ast.parse(worker_py)
    worker_functions = {
        node.name for node in ast.walk(worker_tree)
        if isinstance(node, ast.FunctionDef)
    }
    required_worker_functions = [
        "configure_installed_essential", "configure_desktop",
        "remove_live_environment", "create_user", "enable_services", "finalize",
    ]
    missing_functions = [name for name in required_worker_functions if name not in worker_functions]
    check(
        not missing_functions,
        "installer worker implements COSMIC + Essential customization methods",
        "installer worker is missing methods: " + ", ".join(missing_functions),
    )
    for removed_function in (
        "configure_installed_plasma", "install_desktop_effect", "configure_desktop_effect",
    ):
        check(
            removed_function not in worker_functions,
            f"installer worker removed KDE method: {removed_function}",
            f"installer worker still defines KDE method: {removed_function}",
        )

    pacman_forbidden_packages = {
        "plasma-desktop", "plasma-workspace", "plasma-nm", "sddm", "sddm-kcm",
        "dolphin", "kdialog", "kservice", "kde-cli-tools", "systemsettings", "kwin",
    }
    pacman_bad_packages = set()
    for node in ast.walk(worker_tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "pacman_install"
        ):
            for child in ast.walk(node):
                if isinstance(child, ast.Constant) and isinstance(child.value, str):
                    if child.value in pacman_forbidden_packages:
                        pacman_bad_packages.add(child.value)
    check(
        not pacman_bad_packages,
        "installer worker pacman_install calls contain no KDE packages",
        "installer worker pacman_install still requests KDE packages: "
        + ", ".join(sorted(pacman_bad_packages)),
    )
    check(
        "cosmic-greeter-start" in worker_py
        and "cosmic-greeter.service" in worker_py
        and "GREETER_CONFIG_TOML" in worker_py
        and "essential-greeter" not in worker_py
        and "cage" not in worker_py,
        "installer worker writes the COSMIC Greeter login config and display manager alias",
        "installer worker lacks the COSMIC Greeter config, display manager alias or contains legacy greeter code",
    )
    check(
        "cosmic-greeter.toml" in worker_py
        and "/usr/lib/systemd/system/cosmic-greeter.service" in worker_py,
        "installer worker targets /etc/greetd/cosmic-greeter.toml and cosmic-greeter.service",
        "installer worker does not target the COSMIC Greeter paths",
    )
    check(
        "systemctl" in worker_py
        and re.search(r'enable.{0,200}cosmic-greeter', worker_py, re.DOTALL) is not None,
        "installer enables cosmic-greeter as the display manager",
        "installer does not enable cosmic-greeter",
    )
    for service_token in (
        "cosmic-session", "cosmic-greeter", "cosmic-comp", "cosmic-panel",
        "essential-de", "vitrine", "plymouth", "greetd",
    ):
        check(
            f'"{service_token}"' in worker_py or f"'{service_token}'" in worker_py,
            f"installer verifies or installs required package: {service_token}",
            f"installer worker does not reference required package: {service_token}",
        )
    check(
        "update-desktop-database" in worker_py and "kbuildsycoca" not in worker_py and "ksycoca" not in worker_py,
        "installer finalize refreshes the desktop database without KDE caches",
        "installer finalize still uses KDE caches or lacks update-desktop-database",
    )
    check(
        "driver_packages_for_lspci" in worker_py
        and "install_hardware_drivers" in worker_py,
        "installer detects and installs hardware drivers",
        "installer worker lacks hardware driver installation",
    )
    check(
        "install_mode" in worker_py
        and "partition_disk_alongside" in worker_py
        and "GRUB_DISABLE_OS_PROBER=false" in worker_py,
        "installer worker supports dual-boot installs and other OS detection",
        "installer worker lacks dual-boot support",
    )
    check(
        "plan_alongside_install" in worker_py
        and "plan_alongside_install" in text(installer_dir / "pages/disk_page.py"),
        "installer disk page offers dual-boot planning",
        "installer disk page lacks dual-boot planning",
    )
    check(
        "do-not-suspend.conf" in worker_py,
        "installer removes the live-only logind do-not-suspend override",
        "installer worker does not remove etc/systemd/logind.conf.d/do-not-suspend.conf",
    )
except SyntaxError as exc:
    check(False, "installer worker parses", f"installer worker syntax error: {exc}")

# --- desktop shortcut, quiet boot, UEFI first boot and naming ---------------
desktop_installer = text(ai / "etc/skel/Desktop/mulios-installer.desktop")
check(
    re.search(r"(?m)^Exec=sudo -E /usr/local/bin/mulios-installer(?:\s|$)", desktop_installer) is not None
    and re.search(r"(?m)^Terminal=false$", desktop_installer) is not None,
    "desktop installer shortcut uses the privileged launcher silently",
    "desktop installer shortcut is not the privileged Terminal=false launcher",
)
for boot_name in (
    "grub/grub.cfg",
    "grub/loopback.cfg",
    "efiboot/loader/entries/01-archiso-linux.conf",
    "efiboot/loader/entries/02-archiso-speech-linux.conf",
    "syslinux/archiso_sys-linux.cfg",
):
    boot_text = text(profile / boot_name)
    check(
        "quiet" in boot_text
        and "splash" in boot_text
        and "systemd.show_status=false" in boot_text
        and "vt.global_cursor_default=0" in boot_text,
        f"live boot hides command lines behind the black screen: {boot_name}",
        f"live boot still shows command lines: {boot_name}",
    )
check(
    "efibootmgr" in worker_py
    and "--bootorder" in worker_py
    and "--bootnext" in worker_py
    and "plan_mulios_boot_order" in worker_py,
    "installer sets UEFI BootOrder and BootNext so restart and cold boot enter MuliOS",
    "installer lacks UEFI first-boot BootOrder/BootNext handling",
)
check(
    "plymouth" in worker_py
    and "DEFAULT_KERNEL_CMDLINE" in worker_py
    and "systemd.show_status=false" in worker_py
    and "PLYMOUTH_SCRIPT" in worker_py
    and '"plymouth",' in worker_py,
    "installer installs the quiet Plymouth cmdline and hook",
    "installer does not configure the quiet installed boot",
)
check(
    "self.configure_installed_essential(" in worker_py,
    "installer create_user applies the installed Essential configuration",
    "installer create_user does not call configure_installed_essential",
)
for forbidden_worker_token in (
    "configure_installed_plasma", "install_desktop_effect", "configure_desktop_effect",
    "kdeglobals", "kwinrc", "plasmarc", "ksplashrc", "kscreenlockerrc", "org.kde",
    "BreezeDark", "kwin", "KWin",
):
    check(
        forbidden_worker_token not in worker_py,
        f"installer worker has no KDE/KWin reference: {forbidden_worker_token}",
        f"installer worker still references KDE/KWin: {forbidden_worker_token}",
    )

if errors:
    sys.exit(1)
PY
    then
        fail=1
    fi
fi

# ---------------------------------------------------------------------------
# Check result
# ---------------------------------------------------------------------------
if [[ "$fail" -ne 0 ]]; then
    echo "Static checks failed."
    exit 1
fi

echo "All static checks passed."
