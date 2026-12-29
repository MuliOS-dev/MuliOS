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

The checks cover the KDE-free Essential-DE + niri + Aluminium stack, greetd
boot/login configuration, the MuliOS installer/MUpdate integration and the
installed desktop service contract.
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
        bad "KDE artifact still present: $path"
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
# Required files (KDE-free Essential-DE stack)
# ---------------------------------------------------------------------------
for path in \
    "$PROFILE/profiledef.sh" \
    "$PROFILE/packages.x86_64" \
    "$PROFILE/version" \
    "$PROFILE/grub/grub.cfg" \
    "$PROFILE/efiboot/loader" \
    "$PROFILE/syslinux/syslinux.cfg" \
    "$AIROOTFS/usr/share/backgrounds/mulios/wallpaper.png" \
    "$AIROOTFS/usr/share/applications/taskmanager.desktop" \
    "$AIROOTFS/usr/share/applications/mulios-credits.desktop" \
    "$AIROOTFS/usr/share/applications/mulios-installer.desktop" \
    "$AIROOTFS/etc/greetd/config.toml" \
    "$AIROOTFS/etc/polkit-1/rules.d/50-mulios-power.rules" \
    "$AIROOTFS/etc/systemd/system/display-manager.service" \
    "$AIROOTFS/etc/systemd/system/mulios-first-pacman-sync.service" \
    "$AIROOTFS/etc/NetworkManager/dispatcher.d/90-mulios-first-sync" \
    "$AIROOTFS/usr/share/themes/Mulios-Polkit/index.theme" \
    "$AIROOTFS/usr/share/themes/Mulios-Polkit/gtk-3.0/gtk.css" \
    "$AIROOTFS/usr/local/bin/mulios-first-pacman-sync" \
    "$AIROOTFS/usr/local/bin/essential-session" \
    "$AIROOTFS/usr/local/bin/essential-session" \
    "$AIROOTFS/usr/local/bin/mulios-session" \
    "$AIROOTFS/usr/local/bin/mulios-polkit-agent" \
    "$AIROOTFS/usr/local/bin/mulios-logout" \
    "$AIROOTFS/usr/share/wayland-sessions/essential.desktop" \
    "$AIROOTFS/etc/skel/.config/niri/config.kdl" \
    "$AIROOTFS/etc/skel/.config/niri/essential-glass.kdl" \
    "$AIROOTFS/etc/skel/.config/niri/aluminium-glass.kdl" \
    "$AIROOTFS/usr/share/mulios/niri/config.kdl" \
    "$AIROOTFS/usr/share/mulios/niri/aluminium-glass.kdl" \
    "$AIROOTFS/etc/skel/.config/essential-de/layout.toml" \
    "$AIROOTFS/etc/skel/.config/essential-de/appearance.toml" \
    "$AIROOTFS/etc/skel/.config/essential-de/wallpaper.toml" \
    "$AIROOTFS/etc/skel/.config/essential-de/widgets.toml" \
    "$AIROOTFS/usr/share/essential-de/distros/mulios.png" \
    "$AIROOTFS/etc/xdg/xdg-desktop-portal/portals.conf" \
    "$AIROOTFS/usr/share/applications/essential-lock.desktop" \
    "$AIROOTFS/usr/share/applications/essential-logout.desktop"
do
    check_file "$path"
done

for path in \
    "$AIROOTFS/usr/local/bin/mulios-installer" \
    "$AIROOTFS/usr/local/bin/mulios-taskmanager" \
    "$AIROOTFS/usr/local/bin/mulios-credits" \
    "$AIROOTFS/usr/local/bin/mulios-session" \
    "$AIROOTFS/usr/local/bin/mulios-polkit-agent" \
    "$AIROOTFS/usr/local/bin/mulios-logout" \
    "$AIROOTFS/usr/local/bin/mulios-first-pacman-sync" \
    "$AIROOTFS/etc/NetworkManager/dispatcher.d/90-mulios-first-sync"
do
    check_executable "$path"
done

# ---------------------------------------------------------------------------
# KDE artifacts that must not remain in the overlay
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
    "$AIROOTFS/usr/share/wallpapers/MuliOS/metadata.json" \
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
    "$AIROOTFS/etc/skel/.config/baloofilerc"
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
# Shell syntax: every shell helper in scripts/ and the airootfs launchers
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
        "$AIROOTFS/usr/share/wayland-sessions" \
        -type f -name '*.desktop' -print0 2>/dev/null)
fi

# ---------------------------------------------------------------------------
# Wallpaper and launcher invariants carried over from previous phases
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

<<<<<<< HEAD
if ! grep -Fq 'module_dir / "pkgbase"' "$WORKER" ||
   ! grep -Fq 'package.startswith("linux-mulios")' "$WORKER" ||
   ! grep -Fq 'self.kernel_image_name = f"vmlinuz-{self.kernel_package}"' "$WORKER" ||
   ! grep -Fq 'ALL_kver="/boot/{kernel_name}"' "$WORKER"; then
    bad "Installer does not detect the MuliOS kernel release/package dynamically"
else
    ok "Installer derives kernel image, release, and mkinitcpio preset from package metadata"
=======
PROFILE_PAGE="$PROFILE/airootfs/opt/mulios-installer/pages/profile_page.py"
if ! grep -Fq '["mulios-profile", "list"]' "$PROFILE_PAGE" ||
   ! grep -q 'class _ProfileFetchWorker' "$PROFILE_PAGE" ||
   ! grep -q 'thread.started.connect(worker.run)' "$PROFILE_PAGE" ||
   grep -q 'api.github.com' "$PROFILE_PAGE"; then
    echo "[FAIL] Profile refresh must use the local mulios-profile command asynchronously"
    fail=1
else
    echo "[OK] Profile refresh uses the local mulios-profile command and runs asynchronously"
fi

INSTALLER_MAIN="$PROFILE/airootfs/opt/mulios-installer/main.py"
if ! grep -q 'org.kde.kwin.Effects.loadEffect' "$INSTALLER_MAIN" ||
   ! grep -q 'org.kde.kwin.Effects.isEffectLoaded' "$INSTALLER_MAIN"; then
    echo "[FAIL] Desktop effect preview does not load and verify the effect through KWin D-Bus"
    fail=1
else
    echo "[OK] Desktop effect preview loads and verifies KWin effects through D-Bus"
fi

if ! grep -q 'self.profile_refresh_button.setVisible(index == IDX_PROFILE)' "$INSTALLER_MAIN" ||
   ! grep -q 'self.refresh_effects_button.setVisible(index == IDX_DESKTOP)' "$INSTALLER_MAIN"; then
    echo "[FAIL] Profile and desktop refresh buttons are not placed in the navigation footer"
    fail=1
else
    echo "[OK] Profile and desktop refresh buttons are shown in the navigation footer"
fi

KSPLASH="$PROFILE/airootfs/etc/skel/.config/ksplashrc"
if ! grep -Fxq 'Engine=none' "$KSPLASH" || ! grep -Fxq 'Theme=None' "$KSPLASH"; then
    echo "[FAIL] KDE splash animation is not disabled in the default user configuration"
    fail=1
else
    echo "[OK] KDE splash animation defaults to None"
fi

if ! grep -Fq '"\n".join(lines) + "\n"' "$PROFILE/airootfs/opt/mulios-installer/backend/native_installer_worker.py"; then
    echo "[FAIL] Installer worker does not join generated configuration lines with newline escapes"
    fail=1
else
    echo "[OK] Installer worker joins generated configuration lines with newline escapes"
fi

if ! grep -q 'DBUS_SESSION_BUS_ADDRESS=unix:path=' "$PROFILE/airootfs/opt/mulios-installer/main.py" ||
   ! grep -q 'runuser, "-u", desktop_user.pw_name' "$PROFILE/airootfs/opt/mulios-installer/main.py"; then
    echo "[FAIL] KWin preview does not target the active desktop user's D-Bus session"
    fail=1
else
    echo "[OK] KWin preview targets the active desktop user's D-Bus session"
fi

if ! head -n 1 "$PROFILE/airootfs/opt/credits/main.py" | grep -q '^#!/usr/bin/env python3$'; then
    echo "[FAIL] Credits must declare its Python interpreter"
    fail=1
else
    echo "[OK] Credits declares its Python interpreter"
fi

if ! grep -q 'def preview_desktop_effect' "$PROFILE/airootfs/opt/mulios-installer/main.py"; then
    echo "[FAIL] Desktop effect preview handler is missing"
    fail=1
else
    echo "[OK] Desktop effect preview handler exists"
fi

KERNEL_WORKER="$PROFILE/airootfs/opt/mulios-installer/backend/native_installer_worker.py"
if ! grep -Fq 'module_dir / "pkgbase"' "$KERNEL_WORKER" ||
   ! grep -Fq 'package.startswith("linux-mulios")' "$KERNEL_WORKER" ||
   ! grep -Fq 'self.kernel_image_name = f"vmlinuz-{self.kernel_package}"' "$KERNEL_WORKER" ||
   ! grep -Fq 'ALL_kver="/boot/{kernel_name}"' "$KERNEL_WORKER"; then
    echo "[FAIL] Installer does not detect the MuliOS kernel release/package dynamically"
    fail=1
else
    echo "[OK] Installer derives kernel image, release, and mkinitcpio preset from package metadata"
>>>>>>> origin/main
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

<<<<<<< HEAD
if ! grep -Fq 'source = Path("/usr/local/bin/mupdate")' "$WORKER" ||
   grep -Fq 'Path("/opt/mulios-installer/mupdate")' "$WORKER"; then
    bad "Installer must use the canonical /usr/local/bin/mupdate"
else
    ok "Installer uses the canonical MUpdate executable"
=======
if ! grep -Fq 'source = Path("/usr/local/bin/mupdate")' "$PROFILE/airootfs/opt/mulios-installer/backend/native_installer_worker.py" ||
   grep -Fq 'Path("/opt/mulios-installer/mupdate")' "$PROFILE/airootfs/opt/mulios-installer/backend/native_installer_worker.py" ||
   ! grep -Fq '["sudo", "mulios-profile", "apply", profile]' "$PROFILE/airootfs/opt/mulios-installer/backend/native_installer_worker.py"; then
    echo "[FAIL] Installer must apply the profile with mulios-profile and use the canonical /usr/local/bin/mupdate"
    fail=1
else
    echo "[OK] Installer applies profiles with mulios-profile and uses canonical MUpdate"
>>>>>>> origin/main
fi

if ! grep -Fq 'package.startswith("linux-mulios")' "$WORKER" ||
   ! grep -Fq 'def verify_selected_kernel' "$WORKER" ||
   ! grep -Fq 'self.verify_selected_kernel()' "$WORKER"; then
    bad "Installer must detect and verify the universal MuliOS kernel for every profile"
else
    ok "All profiles use and verify the detected universal MuliOS kernel"
fi

if ! python3 "$ROOT/scripts/check-installer-order.py" "$WORKER" profile; then
    bad "Profile kernel must be installed before initramfs and GRUB generation"
else
    ok "Profile kernel is installed before initramfs and GRUB generation"
fi

# ---------------------------------------------------------------------------
# KDE-free runtime overlay scan (active configs, launchers and desktop files)
# ---------------------------------------------------------------------------
KDE_RUNTIME_RE='plasma|sddm|KWin|kwin|kdialog|kbuildsycoca|qdbus|kwriteconfig|kdeglobals|kwinrc|plasmarc|ksplash|kscreenlocker|org\.kde|WhiteSur|darkly|systemsettings'
if grep -RInE --binary-files=without-match "$KDE_RUNTIME_RE" \
    "$AIROOTFS/etc" \
    "$AIROOTFS/usr/local/bin" \
    "$AIROOTFS/usr/share/applications" \
    "$AIROOTFS/usr/share/wayland-sessions" \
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
# niri config validation when a niri binary is available
# ---------------------------------------------------------------------------
NIRI_BIN=""
if [[ -n "${MULIOS_NIRI_BIN:-}" && -x "${MULIOS_NIRI_BIN}" ]]; then
    NIRI_BIN="$MULIOS_NIRI_BIN"
elif [[ -x /usr/local/bin/niri ]]; then
    NIRI_BIN=/usr/local/bin/niri
elif command -v niri >/dev/null 2>&1; then
    NIRI_BIN="$(command -v niri)"
fi

if [[ -n "$NIRI_BIN" ]]; then
    for cfg in \
        "$AIROOTFS/etc/skel/.config/niri/config.kdl" \
        "$AIROOTFS/usr/share/mulios/niri/config.kdl"
    do
        if [[ -f "$cfg" ]] && "$NIRI_BIN" validate --config "$cfg" >/dev/null 2>&1; then
            ok "niri config validates: $cfg"
        else
            bad "niri config is missing or invalid: $cfg"
        fi
    done
else
    ok "niri binary not available; skipped KDL validation"
fi

# ---------------------------------------------------------------------------
# Contract checks that are clearer and safer in Python (TOML, AST, symlinks)
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    if ! MULIOS_TEST_ROOT="$ROOT" python3 - <<'PY'
import ast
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
    except FileNotFoundError:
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
    "niri-mulios", "aluminium", "essential-de", "greetd", "cage", "plymouth",
    "thunar", "gvfs", "gvfs-mtp", "tumbler", "udisks2", "os-prober",
    "intel-media-driver", "libva-intel-driver", "alsa-ucm-conf",
    "bluez", "bluez-utils", "blueman",
    "pipewire", "pipewire-pulse", "wireplumber",
    "networkmanager", "upower", "power-profiles-daemon", "brightnessctl",
    "vitrine", "gstreamer", "gst-plugins-base", "gst-plugins-good",
    "gst-plugins-bad", "gst-plugins-ugly", "gst-libav", "gst-plugin-va",
    "polkit", "polkit-gnome",
    "xdg-desktop-portal", "xdg-desktop-portal-gtk", "xdg-desktop-portal-gnome",
    "gnome-keyring", "zenity", "xdg-utils", "xdg-terminal-exec",
    "qt6-wayland", "wl-clipboard", "grim", "slurp",
    "xwayland-satellite", "vulkan-swrast", "mesa", "webkit2gtk-4.1",
]
missing_packages = sorted(p for p in required_packages if p not in packages)
check(
    not missing_packages,
    "Essential-DE, Aluminium, niri, greetd and required system integration packages are listed",
    "missing required packages in packages.x86_64: " + ", ".join(missing_packages),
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
    '["/usr/local/bin/mulios-session"]="0:0:0755"',
    '["/usr/local/bin/essential-session"]="0:0:0755"',
    '["/etc/polkit-1/rules.d/50-mulios-power.rules"]="0:0:0644"',
    '["/usr/local/bin/mulios-polkit-agent"]="0:0:0755"',
    '["/usr/local/bin/mulios-logout"]="0:0:0755"',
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
    "mkarchiso" in build_text and "refresh-local-repo" in build_text,
    "scripts/build.sh runs local repository refresh and mkarchiso",
    "scripts/build.sh no longer refreshes the local repository or invokes mkarchiso",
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

packaging_vitrine = root / "packaging" / "vitrine" / "PKGBUILD"
check(
    packaging_vitrine.is_file(),
    "Vitrine local package recipe exists",
    "missing packaging/vitrine/PKGBUILD",
)
build_packages_text = text(root / "scripts" / "build-packages.sh")
check(
    "MULIOS_VITRINE_SRC" in build_packages_text and "vitrine" in build_packages_text,
    "scripts/build-packages.sh builds the Vitrine package",
    "scripts/build-packages.sh does not build vitrine",
)
essential_pkgbuild = text(root / "packaging" / "essential-de" / "PKGBUILD")
check(
    all(token in essential_pkgbuild for token in (
        "--bin essential-lock", "--bin essential-pam-helper", "--bin essential-idle",
        "--bin essential-widgets", "--bin essential-notifications",
        "essential-pam-helper", "greeter/Cargo.toml", "essential-greeter",
        "gstreamer", "pam", "bluez", "udisks2", "power-profiles-daemon",
    )),
    "essential-de PKGBUILD installs all Phase 8 binaries, the Essential Greeter and declares real dependencies",
    "essential-de PKGBUILD is missing Phase 8 binaries, the Essential Greeter or dependencies",
)

# --- greetd live session config --------------------------------------------
greetd_path = ai / "etc/greetd/config.toml"
try:
    greetd = tomllib.loads(text(greetd_path))
except Exception as exc:  # noqa: BLE001
    greetd = {}
    check(False, "greetd live config is valid TOML", f"greetd live config is invalid TOML: {exc}")

default_session = greetd.get("default_session", {}) if isinstance(greetd, dict) else {}
initial_session = greetd.get("initial_session", {}) if isinstance(greetd, dict) else {}
default_command = str(default_session.get("command", ""))
initial_command = str(initial_session.get("command", ""))
check(
    "essential-greeter" in default_command
    and "cage" in default_command
    and "regreet" not in default_command
    and "tuigreet" not in default_command,
    "greetd default_session runs Essential Greeter under Cage",
    f"greetd default_session is not set up for cage + essential-greeter: {default_command!r}",
)
check(
    default_session.get("user") == "greeter",
    "greetd default_session runs as the greeter user",
    f"greetd default_session user is not greeter: {default_session.get('user')!r}",
)
check(
    initial_session.get("user") == "liveuser"
    and "/usr/local/bin/essential-session" in initial_command
    and "tuigreet" not in initial_command
    and "regreet" not in initial_command,
    "greetd live initial_session autologs liveuser into essential-session",
    f"greetd initial_session is not the live autologin: user={initial_session.get('user')!r} command={initial_command!r}",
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
    dm.is_symlink() and Path(dm_target).name == "greetd.service",
    "display-manager.service points to greetd.service",
    f"display-manager.service must be a symlink to greetd.service (got {dm_target!r})",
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

# --- portals ----------------------------------------------------------------
portal_conf = ai / "etc/xdg/xdg-desktop-portal/portals.conf"
portal_text = text(portal_conf)
check(
    portal_conf.is_file()
    and "[preferred]" in portal_text
    and "gnome" in portal_text
    and "gtk" in portal_text
    and "gnome-keyring" in portal_text,
    "desktop portal configuration selects gnome, gtk and gnome-keyring backends",
    "desktop portal configuration is missing or lacks gnome/gtk/gnome-keyring backends",
)

# --- session/niri/essential configuration ------------------------------------
niri_cfg_path = ai / "etc/skel/.config/niri/config.kdl"
niri_cfg = text(niri_cfg_path)
niri_active = "\n".join(re.sub(r"//.*$", "", line) for line in niri_cfg.splitlines())
niri_spawns = [
    line.strip() for line in niri_active.splitlines()
    if line.strip().startswith("spawn-at-startup")
]
check(
    "include" in niri_active and "essential-glass.kdl" in niri_active,
    "niri config includes essential-glass.kdl",
    "niri config does not include essential-glass.kdl",
)
check(
    "include" in niri_active
    and "aluminium-glass.kdl" in niri_active
    and "essential-widgets-editor" in niri_active
    and "essential-notifications" in niri_active
    and "aluminium-glass" in niri_active
    and re.search(r"aluminium-glass\s*\{\s*enabled\s+false", niri_active),
    "niri config includes shared aluminium-glass.kdl, authorizes all shell layers and disables duplicate automatic glass",
    "niri config lacks aluminium-glass include, shell layer authorization or automatic-glass exclusion",
)
for spawn_token, label in (
    ("essential-de", "Essential-DE shell"),
    ("essential-notifications", "notification daemon"),
    ("mulios-polkit-agent", "polkit authentication agent"),
    ("essential-idle", "idle/lock manager"),
    ("essential-widgets", "desktop widgets"),
    ("blueman-applet", "Bluetooth tray applet"),
):
    check(
        any(spawn_token in line for line in niri_spawns),
        f"niri config starts {label} ({spawn_token})",
        f"niri config has no spawn-at-startup entry for {spawn_token}",
    )
for legacy_token in ("mako", "swaylock", "swayidle"):
    check(
        legacy_token not in niri_active,
        f"niri config no longer references legacy tool ({legacy_token})",
        f"niri config still references legacy tool: {legacy_token}",
    )
check(
    "layer-rule" in niri_active
    and "essential-panel" in niri_active
    and "background-snapshot" in niri_active
    and re.search(r"background-snapshot\s+true", niri_active),
    "niri config enables background-snapshot for Essential-DE layer surfaces",
    "niri config lacks the Essential-DE background-snapshot layer rule",
)
check(
    "essential-settings" in niri_active
    and "geometry-corner-radius" in niri_active
    and "background-effect" in niri_active,
    "niri config has the glass window rule for essential-settings",
    "niri config lacks the essential-settings window rule",
)
check(
    niri_active.count("geometry-corner-radius 22") >= 4
    and niri_active.count("open-floating true") >= 4
    and "essential-widgets" in niri_active,
    "niri config rounds all windows with the shared 22px radius, opens them floating and includes widgets",
    "niri config lacks global window rounding, floating windows or the widgets layer rule",
)
check(
    "Mod+Return" in niri_active and "kitty" in niri_active,
    "niri config binds Mod+Return to kitty",
    "niri config does not bind Mod+Return to kitty",
)
check(
    "Mod+D" in niri_active and "essential-de" in niri_active and "--launcher" in niri_active,
    "niri config binds the Essential-DE launcher",
    "niri config does not bind the Essential-DE launcher",
)
check(
    "essential-de" in niri_active and "--lock" in niri_active and "quit" in niri_active,
    "niri config binds the Essential lock screen and quit",
    "niri config lacks the Essential lock or quit binds",
)

glass_text = text(ai / "etc/skel/.config/niri/essential-glass.kdl")
check(
    "blur" in glass_text and "passes" in glass_text and "offset" in glass_text,
    "essential-glass.kdl defines niri blur parameters",
    "essential-glass.kdl is missing blur parameters",
)

fallback_cfg = ai / "usr/share/mulios/niri/config.kdl"
fallback_text = text(fallback_cfg)
check(
    fallback_cfg.is_file() and "essential-de" in fallback_text,
    "fallback niri config exists and starts Essential-DE",
    "fallback niri config is missing or incomplete",
)
check(
    "essential-glass.kdl" not in fallback_text
    or (fallback_cfg.parent / "essential-glass.kdl").is_file(),
    "fallback niri config resolves its glass include when present",
    "fallback niri config includes essential-glass.kdl but the fallback directory lacks it",
)

session_script = text(ai / "usr/local/bin/essential-session")
check(
    "niri-session" in session_script and "config.kdl" in session_script,
    "essential-session starts niri-session and references the niri config",
    "essential-session does not start niri-session or reference config.kdl",
)
check(
    any(token in session_script for token in (
        "niri validate", "config.kdl.broken", "/usr/share/mulios/niri/config.kdl",
        "fallback", "Fallback",
    )),
    "essential-session handles niri config startup/recovery",
    "essential-session lacks niri config startup/recovery handling",
)
check(
    "XDG_SESSION_DESKTOP=essential" in session_script
    and "MuliOS Essential" not in session_script,
    "essential-session uses the Essential desktop identity",
    "essential-session still uses the old MuliOS Essential identity",
)

for plymouth_unit in ("plymouth-quit.service", "plymouth-quit-wait.service"):
    check(
        not (ai / "etc/systemd/system" / plymouth_unit).is_symlink(),
        f"profile does not mask {plymouth_unit}",
        f"profile masks {plymouth_unit}; installed graphical greeter cannot start while plymouthd holds tty1",
    )

# --- Essential-DE default look and layout ----------------------------------
appearance_path = ai / "etc/skel/.config/essential-de/appearance.toml"
layout_path = ai / "etc/skel/.config/essential-de/layout.toml"
try:
    appearance = tomllib.loads(text(appearance_path))
except Exception as exc:  # noqa: BLE001
    appearance = {}
    check(False, "Essential-DE default appearance.toml is valid TOML",
          f"appearance.toml is invalid TOML: {exc}")
check(
    appearance.get("mode") == "dark",
    "MuliOS defaults Essential-DE to the dark palette on the dark Liquid Glass wallpaper",
    f"appearance.toml mode is {appearance.get('mode')!r}, expected 'dark'",
)
check(
    appearance.get("material") == "liquid_glass",
    "MuliOS defaults Essential-DE to the Liquid Glass material",
    f"appearance.toml material is {appearance.get('material')!r}, expected 'liquid_glass'",
)
try:
    blur_value = float(appearance.get("blur", -1.0))
except (TypeError, ValueError):
    blur_value = -1.0
check(
    0.0 <= blur_value <= 0.05,
    "Liquid Glass default blur slider matches the Liquid Glass preset",
    f"appearance.toml blur is {appearance.get('blur')!r}, expected 0.0",
)
try:
    transparency_value = float(appearance.get("transparency", 0.0))
except (TypeError, ValueError):
    transparency_value = 0.0
check(
    transparency_value >= 0.85,
    "Liquid Glass default transparency is clear-lens",
    f"appearance.toml transparency is {appearance.get('transparency')!r}, expected >= 0.85",
)
check(
    appearance.get("hardware_acceleration") is True
    and appearance.get("reduced_effects") is False
    and appearance.get("fallback") == "auto",
    "Essential-DE defaults to hardware acceleration with automatic fallback",
    "appearance.toml hardware acceleration/fallback defaults are wrong",
)

try:
    layout = tomllib.loads(text(layout_path))
except Exception as exc:  # noqa: BLE001
    layout = {}
    check(False, "Essential-DE default layout.toml is valid TOML",
          f"layout.toml is invalid TOML: {exc}")
check(
    layout.get("wallpaper") == "/usr/share/backgrounds/mulios/wallpaper.png",
    "Essential-DE default layout uses the MuliOS wallpaper",
    f"layout.toml wallpaper is {layout.get('wallpaper')!r}",
)
check(
    isinstance(layout.get("monitors"), dict),
    "Essential-DE default layout defines the monitors table",
    "layout.toml has no monitors table",
)
wallpaper_path = ai / "etc/skel/.config/essential-de/wallpaper.toml"
try:
    wallpaper_cfg = tomllib.loads(text(wallpaper_path))
except Exception as exc:  # noqa: BLE001
    wallpaper_cfg = {}
    check(False, "Essential-DE default wallpaper.toml is valid TOML",
          f"wallpaper.toml is invalid TOML: {exc}")
check(
    wallpaper_cfg.get("mode") == "fill"
    and wallpaper_cfg.get("image") == "/usr/share/backgrounds/mulios/wallpaper.png",
    "MuliOS defaults Essential-DE wallpaper settings",
    f"wallpaper.toml defaults are wrong: {wallpaper_cfg!r}",
)
widgets_path = ai / "etc/skel/.config/essential-de/widgets.toml"
try:
    widgets_cfg = tomllib.loads(text(widgets_path))
except Exception as exc:  # noqa: BLE001
    widgets_cfg = {}
    check(False, "Essential-DE default widgets.toml is valid TOML",
          f"widgets.toml is invalid TOML: {exc}")
widgets = widgets_cfg.get("widgets", [])
widget_kinds = {item.get("kind") for item in widgets if isinstance(item, dict)}
check(
    len(widgets) >= 2
    and "clock" in widget_kinds
    and "system_monitor" in widget_kinds,
    "MuliOS defaults Essential-DE widgets (clock and system monitor)",
    f"widgets.toml defaults are wrong: {widgets_cfg!r}",
)
logo = ai / "usr/share/essential-de/distros/mulios.png"
check(
    logo.is_file() and logo.stat().st_size > 0,
    "MuliOS distribution logo is installed for Essential Settings",
    "MuliOS distribution logo for Essential Settings is missing or empty",
)

# --- system helper scripts and desktop entries -----------------------------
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
    "global GTK CSS overrides are removed so blueman and other apps keep their UI",
    "global GTK CSS overrides still affect every GTK application",
)
pacman_init = text(ai / "etc/systemd/system/pacman-init.service")
check(
    re.search(r"(?m)^After=.*time-sync\.target", pacman_init) is None
    and re.search(r"(?m)^Before=.*greetd\.service", pacman_init) is not None,
    "pacman-init does not wait for time sync and finishes before the live session",
    "pacman-init can stall on time-sync.target or race the live session",
)
logout_script = text(ai / "usr/local/bin/mulios-logout")
check(
    "niri" in logout_script or "loginctl" in logout_script,
    "mulios-logout implements niri/logind session termination",
    "mulios-logout does not implement session termination",
)

lock_desktop = text(ai / "usr/share/applications/essential-lock.desktop")
logout_desktop = text(ai / "usr/share/applications/essential-logout.desktop")
wayland_desktop = text(ai / "usr/share/wayland-sessions/essential.desktop")
check(
    re.search(r"(?m)^Exec=essential-lock(?:\s|$)", lock_desktop) is not None,
    "essential-lock.desktop launches essential-lock",
    "essential-lock.desktop does not launch essential-lock",
)
check(
    re.search(r"(?m)^Exec=/usr/local/bin/mulios-logout(?:\s|$)", logout_desktop) is not None,
    "essential-logout.desktop launches mulios-logout",
    "essential-logout.desktop does not launch /usr/local/bin/mulios-logout",
)
check(
    re.search(r"(?m)^Name=Essential$", wayland_desktop) is not None
    and re.search(r"(?m)^Exec=/usr/local/bin/essential-session(?:\s|$)", wayland_desktop) is not None
    and not (ai / "usr/share/wayland-sessions/mulios-essential.desktop").exists(),
    "essential.desktop launches Essential without MuliOS branding",
    "essential.desktop is missing, misnamed or launches the old session",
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
    "profile/airootfs/etc/greetd/config.toml" in mupdate_text,
    "MUpdate protects the live greetd autologin configuration",
    "MUpdate does not protect profile/airootfs/etc/greetd/config.toml",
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
    re.search(r"Essential[- ]DE", desktop_py, re.IGNORECASE) is not None
    and not re.search(r"KWin|kwin|Better Blur|refresh_effects", desktop_py),
    "installer desktop page describes the fixed Essential-DE desktop with no KWin effects",
    "installer desktop page still references KWin effects or lacks Essential-DE",
)
check(
    "desktop_effect" not in summary_py and not re.search(r"KWin|kwin", summary_py),
    "installer summary has no KDE desktop effect field",
    "installer summary still contains desktop effect or KWin fields",
)
check(
    re.search(r"Essential[- ]DE", readme, re.IGNORECASE) is not None and "niri" in readme.lower(),
    "installer README describes the Essential-DE + niri installation",
    "installer README was not updated for Essential-DE + niri",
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
        and "kde" not in settings_repr.lower() and "plasma" not in settings_repr.lower(),
        "installer settings list Essential-DE as the only desktop environment",
        f"DESKTOP_ENVIRONMENTS is not fixed to Essential-DE: {settings_repr!r}",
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
        "installer worker implements Essential-DE configuration methods",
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
    greeter_strings = [
        node.value for node in ast.walk(worker_tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and ("essential-greeter" in node.value or "regreet" in node.value or "cage" in node.value)
    ]
    check(
        any("cage" in value and "essential-greeter" in value
            and "regreet" not in value and "tuigreet" not in value
            for value in greeter_strings),
        "installer worker writes a graphical cage + Essential Greeter command",
        "installer worker has no graphical cage + Essential Greeter command",
    )
    check(
        all("initial_session" not in value for value in greeter_strings),
        "installed greetd configuration has no live initial_session autologin",
        "installed greetd configuration still includes initial_session autologin",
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
check(
    not (ai / "usr/share/wayland-sessions/mulios-essential.desktop").exists()
    and "MuliOS Essential" not in text(ai / "usr/local/bin/essential-session"),
    "Essential naming is no longer tied to MuliOS",
    "old MuliOS Essential naming remains",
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
plymouth_script = text(ai / "usr/share/plymouth/themes/mulios/mulios.script")
check(
    "Window.SetBackgroundTopColor(0, 0, 0)" in plymouth_script
    and "Window.SetBackgroundBottomColor(0, 0, 0)" in plymouth_script
    and "Image(" not in plymouth_script,
    "Plymouth theme is a plain black screen with no command line or logo",
    "Plymouth theme is not a plain black screen",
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
    "installer create_user applies the installed Essential-DE configuration",
    "installer create_user does not call configure_installed_essential",
)
check(
    "etc/greetd/config.toml" in worker_py,
    "installer writes the installed greetd configuration",
    "installer worker does not reference etc/greetd/config.toml",
)
check(
    re.search(r"enable.{0,120}greetd", worker_py, re.DOTALL) is not None,
    "installer enables greetd as the display manager",
    "installer does not enable greetd",
)
for service_token in ("essential-de", "niri-mulios", "vitrine"):
    check(
        service_token in worker_py,
        f"installer verifies required desktop package: {service_token}",
        f"installer worker does not verify required desktop package: {service_token}",
    )
check(
    "update-desktop-database" in worker_py and "kbuildsycoca" not in worker_py and "ksycoca" not in worker_py,
    "installer finalize refreshes the desktop database without KDE caches",
    "installer finalize still uses KDE caches or lacks update-desktop-database",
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
# Flush scan, check result
# ---------------------------------------------------------------------------
if [[ "$fail" -ne 0 ]]; then
    echo "Static checks failed."
    exit 1
fi

echo "All static checks passed."
