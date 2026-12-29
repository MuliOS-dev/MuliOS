#!/usr/bin/env bash
# Tests for MUpdate discovery, eligibility, transactions, recovery, channel
# isolation, self-update trust and Essential release selection.
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MUPDATE="$ROOT/profile/airootfs/usr/local/bin/mupdate"
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT

fail=0
ok() { echo "[OK] $*"; }
bad() { echo "[FAIL] $*" >&2; fail=1; }
assert_eq() {
    local expected="$1" actual="$2" label="$3"
    if [[ "$expected" == "$actual" ]]; then ok "$label"; else bad "$label (expected '$expected', got '$actual')"; fi
}
assert_contains() {
    local haystack="$1" needle="$2" label="$3"
    if grep -Fq -- "$needle" <<<"$haystack"; then ok "$label"; else bad "$label (missing '$needle')"; fi
}
assert_not_contains() {
    local haystack="$1" needle="$2" label="$3"
    if grep -Fq -- "$needle" <<<"$haystack"; then bad "$label (unexpected '$needle')"; else ok "$label"; fi
}

MUPDATE_VERSION="$(sed -n '5s/^# Version: //p' "$MUPDATE")"
assert_eq "a1.1.0" "$MUPDATE_VERSION" "canonical line 5 version"

FIX="$WORK/fixtures"
BIN="$WORK/bin"
mkdir -p "$FIX" "$BIN"
REAL_TAR="$(command -v tar)"
REAL_MV="$(command -v mv)"
REAL_UNAME="$(command -v uname)"
KEYS="$ROOT/tests/fixtures"
TEST_FPR="$(cat "$KEYS/mupdate-test-key.fpr")"
UNTRUSTED_FPR="$(cat "$KEYS/mupdate-untrusted-key.fpr")"
EXPIRED_FPR="$(cat "$KEYS/mupdate-expired-key.fpr")"
SIGN_HOME="$WORK/sign-gnupg"
mkdir -p "$SIGN_HOME"
chmod 700 "$SIGN_HOME"
GNUPGHOME="$SIGN_HOME" gpg --batch --import "$KEYS/mupdate-test-key.private.asc" "$KEYS/mupdate-untrusted-key.private.asc" >/dev/null 2>&1
sign_file() {
    local key="$1" input="$2" output="$3"
    GNUPGHOME="$SIGN_HOME" gpg --batch --yes --pinentry-mode loopback --passphrase '' \
        --armor --detach-sign -u "$key" -o "$output" "$input" >/dev/null 2>&1
}

cat > "$BIN/curl" <<'CURL'
#!/usr/bin/env bash
set -euo pipefail
out=""
url=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -H|--retry) shift 2 ;;
        --retry-all-errors|-fsSL) shift ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
if [[ -n "${CURL_FAIL_URL:-}" && "$url" == *"$CURL_FAIL_URL"* ]]; then exit 22; fi
mode="${FIX_MODE:-ok}"
src=""
case "$url" in
    *EoS_Policy) src="$FIX/EoS_Policy" ;;
    *api.github.com/repos/MuliOS-dev/update/releases*) src="$FIX/update-releases.json" ;;
    *api.github.com/repos/MuliOS-dev/Essential/releases*) src="$FIX/essential-releases.json" ;;
    *api.github.com/repos/MuliOS-dev/MuliOS/releases*) src="$FIX/mulios-releases.json" ;;
    *api.github.com/repos/MuliOS-dev/MuliOS/commits/*) src="$FIX/mulios-commit.json" ;;
    *api.github.com/repos/MuliOS-dev/MuliOS/git/trees/*) src="$FIX/mulios-tree.json" ;;
    *SHA256SUMS-a1.1.0*) src="$FIX/SHA256SUMS" ;;
    *SHA256SUMS.sig*) src="$FIX/SHA256SUMS.sig" ;;
    *mupdate.sig*) src="${MUPDATE_SIG_FIXTURE:-$FIX/mupdate.sig}" ;;
    *mupdate-a1.1.0*) src="${MUPDATE_ASSET_FIXTURE:-$FIX/mupdate-release}" ;;
    *essential-release.json) src="$FIX/essential-manifest.json" ;;
    *essential-de-0.1.0-7-any.pkg.tar.zst) src="$FIX/essential-de.pkg.tar.zst" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/*/profile/airootfs/etc/mulios/update-marker.conf) src="$FIX/update-marker.conf" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/main/profile/airootfs/usr/local/bin/mupdate) src="$FIX/canonical-mupdate" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/*/profile/release.json) src="$FIX/profile-release.json" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/*/profile/version) src="$FIX/profile-version" ;;
    *) exit 22 ;;
esac
if [[ -n "$src" && -f "$src" ]]; then
    if [[ -n "$out" ]]; then cp -- "$src" "$out"; else cat -- "$src"; fi
    exit 0
fi
exit 22
CURL
chmod +x "$BIN/curl"

cat > "$BIN/findmnt" <<'SH'
#!/usr/bin/env bash
fstype="${ROOT_FS:-ext4}"
if [[ " $* " == *" FSTYPE "* || " $* " == *" fstype "* ]]; then
    echo "$fstype"
else
    echo "/dev/sda2 / $fstype rw"
fi
SH
cat > "$BIN/uname" <<SH
#!/usr/bin/env bash
case "\${1:-}" in
    -m) echo "\${MOCK_ARCH:-\$("$REAL_UNAME" -m)}" ;;
    -r) echo "\${MOCK_KERNEL_RELEASE:-\$("$REAL_UNAME" -r)}" ;;
    *) exec "$REAL_UNAME" "\$@" ;;
esac
SH
cat > "$BIN/df" <<'SH'
#!/usr/bin/env bash
path="${@: -1}"
case "$path" in
    *"/boot/efi"*|*"/efi"*) avail="${DF_EFI_KIB:-4194304}" ;;
    *"/boot"*) avail="${DF_BOOT_KIB:-4194304}" ;;
    *) avail="${DF_ROOT_KIB:-8388608}" ;;
esac
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/mock 10000000 1 %s 1%% %s\n' "$avail" "$path"
SH
cat > "$BIN/mkinitcpio" <<'SH'
#!/usr/bin/env bash
echo "mkinitcpio $*" >> "${MKINITCPIO_LOG:-/dev/null}"
if [[ "${MKINITCPIO_RC:-0}" != "0" ]]; then exit "$MKINITCPIO_RC"; fi
if [[ -n "${MUPDATE_SYSROOT:-}" && -d "$MUPDATE_SYSROOT/boot" ]]; then
    printf 'initramfs image\n' > "$MUPDATE_SYSROOT/boot/initramfs-linux-mulios.img"
fi
exit 0
SH
cat > "$BIN/grub-script-check" <<'SH'
#!/usr/bin/env bash
exit "${GRUB_CHECK_RC:-0}"
SH
cat > "$BIN/grub-mkconfig" <<'SH'
#!/usr/bin/env bash
out=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        *) shift ;;
    esac
done
echo "grub-mkconfig $*" >> "${GRUB_MKCONFIG_LOG:-/dev/null}"
if [[ "${GRUB_MKCONFIG_BREAK:-0}" == "1" ]]; then
    [[ -n "$out" ]] && printf 'broken grub config\n' > "$out"
    exit 1
fi
if [[ "${GRUB_MKCONFIG_RC:-0}" != "0" ]]; then exit "$GRUB_MKCONFIG_RC"; fi
if [[ -n "$out" ]]; then
    printf "menuentry 'MuliOS' {\n linux /vmlinuz-linux-mulios root=/dev/sda2 rw\n initrd /initramfs-linux-mulios.img\n}\n" > "$out"
fi
exit 0
SH
cat > "$BIN/tar" <<SH
#!/usr/bin/env bash
if [[ -n "\${FAIL_BOOT_TAR:-}" && "\$*" == *"boot.tar"* ]]; then exit 1; fi
exec "$REAL_TAR" "\$@"
SH
cat > "$BIN/mv" <<SH
#!/usr/bin/env bash
last="\${@: -1}"
if [[ -n "\${FAIL_INSTALL_MV:-}" && "\$last" == */mupdate ]]; then exit 1; fi
exec "$REAL_MV" "\$@"
SH
cat > "$BIN/btrfs" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == "subvolume" && "${2:-}" == "show" ]]; then exit 0; fi
if [[ "${1:-}" == "subvolume" && "${2:-}" == "snapshot" ]]; then
    mkdir -p -- "${@: -1}"
    exit 0
fi
exit 1
SH
chmod +x "$BIN/findmnt" "$BIN/uname" "$BIN/df" "$BIN/mkinitcpio" "$BIN/grub-script-check" "$BIN/grub-mkconfig" "$BIN/tar" "$BIN/mv" "$BIN/btrfs"

cat > "$BIN/pacman" <<'PACMAN'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "${PACMAN_LOG:-/dev/null}"
db="${PACMAN_DB:?}"
cmd="$1"
case "$cmd" in
    -Qq)
        if [[ -f "$FIX/pacman-Qq" ]]; then cat "$FIX/pacman-Qq"; else [[ -f "$db" ]] && awk '{print $1}' "$db"; fi
        ;;
    -Q)
        if [[ $# -lt 2 ]]; then cat "$db"; exit 0; fi
        pkg="$2"
        if [[ -f "$db" ]] && grep -q "^${pkg} " "$db"; then
            grep -m1 "^${pkg} " "$db"
            exit 0
        fi
        exit 1
        ;;
    -Qm) cat "$FIX/pacman-Qm" 2>/dev/null || true ;;
    -Qu) cat "$FIX/pacman-Qu" 2>/dev/null || true ;;
    -Si)
        pkg="$2"
        if grep -qx -- "$pkg" "$FIX/pacman-Si" 2>/dev/null; then
            printf 'Name            : %s\nInstalled Size  : 1.00 MiB\nConflicts With  : %s\n' \
                "$pkg" "$( [[ -f "$FIX/pacman-conflicts-$pkg" ]] && tr '\n' ' ' < "$FIX/pacman-conflicts-$pkg" || echo None )"
            exit 0
        fi
        exit 1
        ;;
    -Sy) exit "${PACMAN_SY_RC:-0}" ;;
    -Sw) exit "${PACMAN_SW_RC:-0}" ;;
    -S)
        if [[ " $* " == *" --print "* ]]; then exit "${PACMAN_PRINT_RC:-0}"; fi
        shift
        pkgs=()
        for arg in "$@"; do
            [[ "$arg" == --* ]] && continue
            pkgs+=("$arg")
        done
        if [[ "${PACMAN_S_RC:-0}" != "0" ]]; then exit "$PACMAN_S_RC"; fi
        first=1
        for p in "${pkgs[@]}"; do
            if grep -q "^${p} " "$db" 2>/dev/null; then
                first=0
                continue
            fi
            printf '%s 2.0-1\n' "$p" >> "$db"
            if [[ "${PACMAN_S_FAIL_AFTER_FIRST:-0}" == "1" && "$first" == "1" ]]; then
                exit 1
            fi
            first=0
        done
        exit 0
        ;;
    -Rns)
        if [[ "${PACMAN_RNS_RC:-0}" != "0" ]]; then exit "$PACMAN_RNS_RC"; fi
        shift
        for arg in "$@"; do
            [[ "$arg" == --* ]] && continue
            if [[ -f "$db" ]]; then
                grep -v "^${arg} " "$db" > "$db.tmp" || true
                mv -- "$db.tmp" "$db"
            fi
        done
        exit 0
        ;;
    -U)
        if [[ "${PACMAN_U_RC:-0}" != "0" ]]; then exit "$PACMAN_U_RC"; fi
        exit 0
        ;;
esac
PACMAN
chmod +x "$BIN/pacman"

cat > "$BIN/zip" <<'ZIP'
#!/usr/bin/env python3
import os, sys, zipfile
args = [a for a in sys.argv[1:] if not a.startswith("-")]
archive = args[0]
with zipfile.ZipFile(archive, "w") as zf:
    for root, _dirs, files in os.walk("."):
        for f in files:
            path = os.path.join(root, f)
            zf.write(path, os.path.relpath(path, "."))
ZIP
chmod +x "$BIN/zip"

# Build a restricted PATH without gpg for the missing-gpg self-update test.
NOGPG="$WORK/nogpg"
mkdir -p "$NOGPG"
for p in /usr/bin/* /usr/sbin/* /bin/*; do
    [[ -x "$p" ]] || continue
    name="$(basename "$p")"
    [[ "$name" == "gpg" || "$name" == "gpg2" ]] && continue
    [[ -e "$NOGPG/$name" || -L "$NOGPG/$name" ]] && continue
    ln -sfn "$p" "$NOGPG/$name"
done
for p in "$BIN"/*; do
    [[ -x "$p" ]] || continue
    ln -sfn "$p" "$NOGPG/$(basename "$p")"
done

uname_release="$("$REAL_UNAME" -r)"
arch="$("$REAL_UNAME" -m)"

cp -- "$MUPDATE" "$FIX/canonical-mupdate"
cp -- "$MUPDATE" "$FIX/mupdate-release"
sign_file "$TEST_FPR" "$FIX/mupdate-release" "$FIX/mupdate.sig"
printf 'x\n' > "$FIX/SHA256SUMS.sig.tmp"
sha256sum "$FIX/SHA256SUMS.sig.tmp" >/dev/null
rm -f "$FIX/SHA256SUMS.sig.tmp"
sha256sum "$FIX/mupdate-release" | awk '{print $1 "  mupdate"}' > "$FIX/SHA256SUMS"
sign_file "$TEST_FPR" "$FIX/SHA256SUMS" "$FIX/SHA256SUMS.sig"
sha="$(sha256sum "$FIX/mupdate-release" | awk '{print $1}')"
cat > "$FIX/update-releases.json" <<JSON
[
  {"tag_name":"a1.1.0","name":"MUpdate a1.1.0","draft":false,"prerelease":false,"published_at":"2027-01-01T00:00:00Z",
   "assets":[
     {"name":"mupdate","browser_download_url":"https://example.invalid/mupdate-a1.1.0","digest":"sha256:$sha"},
     {"name":"SHA256SUMS","browser_download_url":"https://example.invalid/SHA256SUMS-a1.1.0"},
     {"name":"mupdate.sig","browser_download_url":"https://example.invalid/mupdate.sig"},
     {"name":"SHA256SUMS.sig","browser_download_url":"https://example.invalid/SHA256SUMS.sig"}
   ]}
]
JSON

cat > "$FIX/profile-release.json" <<JSON
{
  "schema_version": 1,
  "version": "27.01.01-stable",
  "channel": "stable",
  "min_mupdate": "a1.1.0",
  "desktop": {"id": "essential", "min_essential_version": "0.1.0"},
  "kernel": {"package": "linux-mulios", "release": "$uname_release", "profiles_package": "linux-mulios-profiles", "allow_profile_to_universal": true},
  "supported_arch": ["$arch"],
  "supported_filesystems": ["ext4", "btrfs", "xfs"],
  "supported_desktop_migrations": ["kde-plasma->essential"],
  "required_packages": [],
  "install_packages": []
}
JSON
cat > "$FIX/mulios-releases.json" <<'JSON'
[
  {"tag_name":"27.01.01-stable","name":"MuliOS 27.01.01-stable","draft":false,"prerelease":false,"published_at":"2027-01-01T00:00:00Z","html_url":"https://github.com/MuliOS-dev/MuliOS/releases/tag/27.01.01-stable","target_commitish":"main"}
]
JSON
cat > "$FIX/EoS_Policy" <<'EOS'
# End of Support Policy
# UNSUPPORTED_VERSIONS:
26.11.26-beta.6
EOS
cat > "$FIX/essential-manifest.json" <<JSON
{
  "schema_version": 1,
  "component": "essential-desktop",
  "version": "0.1.0",
  "channel": "stable",
  "released_at": "2027-01-01T00:00:00Z",
  "min_mulios_version": "26.12.06-stable",
  "min_mupdate_version": "a1.1.0",
  "packages": [
    {"name": "essential-de", "version": "0.1.0", "release": "7", "filename": "essential-de-0.1.0-7-any.pkg.tar.zst", "sha256": "PLACEHOLDER", "depends": []}
  ]
}
JSON
printf 'package payload\n' > "$FIX/essential-de.pkg.tar.zst"
pkg_sha="$(sha256sum "$FIX/essential-de.pkg.tar.zst" | awk '{print $1}')"
python3 - "$FIX/essential-manifest.json" "$pkg_sha" <<'PY'
import json, sys
path, digest = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["packages"][0]["sha256"] = digest
json.dump(data, open(path, "w"))
PY
cat > "$FIX/essential-releases.json" <<'JSON'
[
  {"draft":false,"prerelease":false,"tag_name":"v0.1.0","name":"Essential 0.1.0","assets":[
    {"name":"essential-release.json","browser_download_url":"https://example.invalid/essential-release.json"},
    {"name":"essential-de-0.1.0-7-any.pkg.tar.zst","browser_download_url":"https://example.invalid/essential-de-0.1.0-7-any.pkg.tar.zst"}
  ]}
]
JSON
echo "27.01.01-stable" > "$FIX/profile-version"
cat > "$FIX/update-marker.conf" <<'CONF'
managed update marker
CONF
marker_sha="$(git hash-object -- "$FIX/update-marker.conf")"
cat > "$FIX/mulios-commit.json" <<'JSON'
{"sha":"0123456789abcdef0123456789abcdef01234567","commit":{"message":"Release update fixture"}}
JSON
cat > "$FIX/mulios-tree.json" <<JSON
{"sha":"treefixture0123456789abcdef0123456789abcdef","truncated":false,"tree":[
  {"path":"profile/airootfs/etc/mulios/update-marker.conf","mode":"100644","type":"blob","sha":"$marker_sha"}
]}
JSON

cat > "$FIX/pacman-Qq" <<'PKGS'
essential-de
cosmic-session
linux-mulios
mulios-profiles
vitrine
PKGS
cat > "$FIX/pacman-Qs" <<'PKGS'
linux-mulios 6.12.0-1
essential-de 1.0-1
cosmic-session 1.0-1
mulios-profiles 1.0-1
vitrine 1.0-1
PKGS
cat > "$FIX/pacman-Si" <<'PKGS'
linux-mulios
essential-de
essential-desktop
git
base-devel
newpkg
newpkg2
PKGS
: > "$FIX/pacman-Qm"
: > "$FIX/pacman-Qu"

make_os_release() {
    local version="$1" channel="$2" path="$3"
    cat > "$path" <<OSR
ID=mulios
ID_LIKE=arch
PRETTY_NAME="MuliOS Arch $version"
VERSION="$version"
VERSION_ID="$version"
BUILD_ID="$version"
IMAGE_VERSION="$version"
MULIOS_RELEASE_BRANCH="$channel"
OSR
}

reset_root() {
    local root="$WORK/root"
    rm -rf -- "$root"
    mkdir -p "$root/etc/mkinitcpio.d" "$root/etc/mulios" "$root/etc/sys/firmware" "$root/boot/grub" "$root/home" \
        "$root/usr/lib/modules/$uname_release" "$root/var/lib/mulios-policy/journal"
    make_os_release "26.12.06-stable" "stable" "$root/etc/os-release"
    cat > "$root/boot/grub/grub.cfg" <<'GRUB'
menuentry 'MuliOS' {
 linux /vmlinuz-linux-mulios root=/dev/sda2 rw
 initrd /initramfs-linux-mulios.img
}
GRUB
    printf 'kernel image\n' > "$root/boot/vmlinuz-linux-mulios"
    printf 'initramfs image\n' > "$root/boot/initramfs-linux-mulios.img"
    cat > "$root/etc/fstab" <<'FSTAB'
UUID=11111111-1111-1111-1111-111111111111 / ext4 rw,relatime 0 1
UUID=22222222-2222-2222-2222-222222222222 /boot ext4 rw,relatime 0 2
FSTAB
    cat > "$root/etc/mkinitcpio.conf" <<'MKINIT'
MODULES=()
HOOKS=(base udev autodetect modconf kms keyboard keymap consolefont block filesystems fsck)
MKINIT
    printf "PRESETS=('default')\n" > "$root/etc/mkinitcpio.d/linux-mulios.preset"
}
reset_root

make_env() {
    local label="$1" version="$2" channel="$3"
    local dir="$WORK/$label"
    rm -rf -- "$dir"
    mkdir -p "$dir/state"
    make_os_release "$version" "$channel" "$dir/os-release"
    cp -- "$MUPDATE" "$dir/mupdate"
    chmod +x "$dir/mupdate"
    cp -- "$FIX/pacman-Qs" "$dir/pacman-Q"
    printf '%s' "$dir"
}

run_mupdate() {
    local dir="$1"; shift
    local path="${MUPDATE_TEST_PATH:-$BIN:$PATH}"
    env \
        PATH="$path" \
        FIX="$FIX" \
        PACMAN_DB="$dir/pacman-Q" \
        PACMAN_LOG="$dir/pacman.log" \
        MKINITCPIO_LOG="$dir/mkinitcpio.log" \
        GRUB_MKCONFIG_LOG="$dir/grub-mkconfig.log" \
        MUPDATE_STATE_DIR="$dir/state" \
        MUPDATE_LOG_FILE="$dir/mupdate.log" \
        MUPDATE_OS_RELEASE="$dir/os-release" \
        MUPDATE_INSTALL_PATH="$dir/mupdate" \
        MUPDATE_SYSROOT="${MUPDATE_TEST_SYSROOT:-$WORK/root}" \
        MUPDATE_TESTING=1 \
        MUPDATE_TEST_TRUST_KEY_FILE="${TEST_TRUST_KEY:-$KEYS/mupdate-test-key.pub.asc}" \
        MUPDATE_TEST_TRUST_FINGERPRINT="${TEST_TRUST_FPR:-$TEST_FPR}" \
        ROOT_FS="${ROOT_FS:-}" DF_ROOT_KIB="${DF_ROOT_KIB:-}" DF_BOOT_KIB="${DF_BOOT_KIB:-}" DF_EFI_KIB="${DF_EFI_KIB:-}" \
        GRUB_CHECK_RC="${GRUB_CHECK_RC:-}" GRUB_MKCONFIG_RC="${GRUB_MKCONFIG_RC:-}" GRUB_MKCONFIG_BREAK="${GRUB_MKCONFIG_BREAK:-}" \
        MKINITCPIO_RC="${MKINITCPIO_RC:-}" FAIL_BOOT_TAR="${FAIL_BOOT_TAR:-}" FAIL_INSTALL_MV="${FAIL_INSTALL_MV:-}" \
        PACMAN_SY_RC="${PACMAN_SY_RC:-}" PACMAN_SW_RC="${PACMAN_SW_RC:-}" PACMAN_S_RC="${PACMAN_S_RC:-}" \
        PACMAN_S_FAIL_AFTER_FIRST="${PACMAN_S_FAIL_AFTER_FIRST:-}" PACMAN_RNS_RC="${PACMAN_RNS_RC:-}" \
        PACMAN_U_RC="${PACMAN_U_RC:-}" PACMAN_PRINT_RC="${PACMAN_PRINT_RC:-}" \
        MOCK_ARCH="${MOCK_ARCH:-}" MOCK_KERNEL_RELEASE="${MOCK_KERNEL_RELEASE:-}" CURL_FAIL_URL="${CURL_FAIL_URL:-}" \
        MUPDATE_SIG_FIXTURE="${MUPDATE_SIG_FIXTURE:-}" MUPDATE_ASSET_FIXTURE="${MUPDATE_ASSET_FIXTURE:-}" \
        bash "$dir/mupdate" "$@"
}

write_meta() {
    cat > "$FIX/profile-release.json"
}
write_default_meta() {
    cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0",
 "desktop":{"id":"essential","min_essential_version":"0.1.0"},
 "kernel":{"package":"linux-mulios","release":"$uname_release"},
 "supported_arch":["$arch"],"supported_filesystems":["ext4","btrfs","xfs"],
 "supported_desktop_migrations":["kde-plasma->essential"],
 "required_packages":[],"install_packages":[]}
JSON
}
write_tx_meta() {
    local extra_pkg="${1:-newpkg}" kernel_release="${2:-$uname_release}" kernel_flags="${3:-true}"
    local pkgs="\"$extra_pkg\""
    if [[ "$kernel_release" != "$uname_release" ]]; then pkgs="$pkgs,\"linux-mulios\""; fi
    cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0",
 "desktop":{"id":"essential","min_essential_version":"0.1.0"},
 "kernel":{"package":"linux-mulios","release":"$kernel_release","allow_profile_to_universal":$kernel_flags},
 "supported_arch":["$arch"],"supported_filesystems":["ext4","btrfs"],
 "supported_desktop_migrations":["kde-plasma->essential"],
 "required_packages":[],"install_packages":[$pkgs]}
JSON
}
reset_fixtures() {
    write_default_meta
    printf 'essential-de\ncosmic-session\nlinux-mulios\nmulios-profiles\nvitrine\n' > "$FIX/pacman-Qq"
    cp -- "$WORK/base-pacman-Qs" "$FIX/pacman-Qs"
    printf 'linux-mulios\nessential-de\nessential-desktop\ngit\nbase-devel\nnewpkg\nnewpkg2\n' > "$FIX/pacman-Si"
    echo "27.01.01-stable" > "$FIX/profile-version"
    reset_root
}

echo "== Status, eligibility and validation =="
cp -- "$FIX/pacman-Qs" "$WORK/base-pacman-Qs"
STABLE_DIR="$(make_env stable 26.12.06-stable stable)"
status="$(run_mupdate "$STABLE_DIR" status --json --online 2>"$STABLE_DIR/err")"
assert_eq "2" "$(jq -r '.schema' <<<"$status")" "status schema is 2"
assert_eq "ok" "$(jq -r '.mupdate_consistency' <<<"$status")" "self-update release and canonical version agree"
assert_eq "27.01.01-stable" "$(jq -r '.latest_applicable_release' <<<"$status")" "stable channel selects stable release"
assert_eq "safe" "$(jq -r '.system_update.status' <<<"$status")" "safe release migration is classified safe"
assert_eq "true" "$(jq -r '.system_update.available' <<<"$status")" "release update is available"
assert_eq "true" "$(jq -r '.system_update.backup_required' <<<"$status")" "major update requires backup confirmation"
assert_eq "false" "$(jq -r '.system_update.backup_verified' <<<"$status")" "backup is not marked verified before one exists"
assert_eq "false" "$(jq -r '.backup.verified' <<<"$status")" "status backup.verified is false before a recovery point exists"
assert_eq "0" "$(jq -r '.system_update.checks | map(select(.required == true and .status != "pass")) | length' <<<"$status")" "safe assessment has all required checks passing"
assert_eq "stable" "$(jq -r '.system_update.channel' <<<"$status")" "system update reports the installed channel"
assert_eq "true" "$(jq -r '.system_update.checks | map(select(.id == "bootloader" and .status == "pass")) | length > 0' <<<"$status")" "bootloader check is reported"
assert_eq "true" "$(jq -r '.system_update.checks | map(select(.id == "fstab" and .status == "pass")) | length > 0' <<<"$status")" "fstab check is reported"
# backup pending is acceptable before creation
assert_eq "pending" "$(jq -r '.system_update.checks | map(select(.id == "backup"))[0].status' <<<"$status")" "backup check is pending before creation"
assert_eq "0.1.0" "$(jq -r '.essential_desktop.available_version' <<<"$status")" "Essential release discovered"
assert_eq "true" "$(jq -r '.updates_permitted' <<<"$status")" "supported host permits updates"
assert_eq "null" "$(jq -r '.last_transaction' <<<"$status")" "no transaction recorded yet"

# Btrfs status reports snapshot availability but never claims a verified backup.
status_btrfs="$(ROOT_FS=btrfs run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "true" "$(jq -r '.backup.snapshot_available' <<<"$status_btrfs")" "Btrfs snapshot capability reported"
assert_contains "$(jq -r '.backup.method' <<<"$status_btrfs")" "btrfs" "Btrfs recovery method reported"
assert_eq "false" "$(jq -r '.backup.verified' <<<"$status_btrfs")" "snapshot capability does not imply verified backup"

# Unsupported architecture / filesystem / kernel / desktop.
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["aarch64"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":[],"install_packages":[]}
JSON
unsupported_arch="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "cannot_safe" "$(jq -r '.system_update.status' <<<"$unsupported_arch")" "unsupported architecture is blocked"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$unsupported_arch")" "architecture" "unsupported architecture reason is shown"
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["xfs"],"supported_desktop_migrations":[],"required_packages":[],"install_packages":[]}
JSON
unsupported_fs="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "cannot_safe" "$(jq -r '.system_update.status' <<<"$unsupported_fs")" "unsupported filesystem is blocked"
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release","allow_profile_to_universal":false},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":[],"install_packages":[]}
JSON
cp -- "$WORK/base-pacman-Qs" "$FIX/pacman-Qs"
printf 'essential-de\ncosmic-session\nlinux-mulios-profiles\nlinux-mulios-niri\nmulios-profiles\nvitrine\n' > "$FIX/pacman-Qq"
unsupported_kernel="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "cannot_safe" "$(jq -r '.system_update.status' <<<"$unsupported_kernel")" "unsupported kernel migration is blocked"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$unsupported_kernel")" "Kernel transition" "unsupported kernel reason is shown"
cp -- "$WORK/base-pacman-Qs" "$FIX/pacman-Qs"

write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":[],"install_packages":[]}
JSON
printf 'plasma-desktop\nkwin\nlinux-mulios\n' > "$FIX/pacman-Qq"
unsafe="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "cannot_safe" "$(jq -r '.system_update.status' <<<"$unsafe")" "unsupported desktop migration is blocked"
assert_eq "desktop-migration" "$(jq -r '.system_update.migration_type' <<<"$unsafe")" "desktop migration is detected"
assert_eq "false" "$(jq -r '.system_update.status == "safe"' <<<"$unsafe")" "unsafe migration is not offered as a safe update"
# Declared desktop migration without a package must not be safe.
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":["kde-plasma->essential"],"required_packages":[],"install_packages":[]}
JSON
migration_no_pkg="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$migration_no_pkg")" "desktop migration without package requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$migration_no_pkg")" "desktop package" "missing migration package reason is shown"

reset_fixtures
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":["kde-plasma->essential"],"required_packages":["missing-package"],"install_packages":[]}
JSON
printf 'essential-de\ncosmic-session\nlinux-mulios\n' > "$FIX/pacman-Qq"
intervention="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$intervention")" "missing repository package requires intervention"
reset_fixtures

# Missing metadata.
missing_meta="$(CURL_FAIL_URL="profile/release.json" run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$missing_meta")" "missing release metadata requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$missing_meta")" "metadata" "missing metadata reason is shown"
# Missing package metadata field type.
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":"bad","install_packages":[]}
JSON
bad_meta="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$bad_meta")" "invalid release metadata requires intervention"
write_meta <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"beta","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["$arch"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":[],"install_packages":[]}
JSON
meta_channel_mismatch="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$meta_channel_mismatch")" "release metadata channel mismatch requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$meta_channel_mismatch")" "channel" "metadata channel mismatch reason is shown"
reset_fixtures

# Storage checks.
low_root="$(DF_ROOT_KIB=1024 run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$low_root")" "insufficient root space requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$low_root")" "root filesystem" "insufficient root space reason is shown"
low_boot="$(DF_BOOT_KIB=1024 run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$low_boot")" "insufficient /boot space requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$low_boot")" "/boot" "insufficient /boot space reason is shown"
# EFI space check with a UEFI layout.
reset_root
mkdir -p "$WORK/root/sys/firmware/efi" "$WORK/root/boot/efi"
printf '/dev/sda1 /boot/efi vfat umask=0077 0 2\n' >> "$WORK/root/etc/fstab"
low_efi="$(DF_EFI_KIB=1024 run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$low_efi")" "insufficient EFI space requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$low_efi")" "EFI" "insufficient EFI space reason is shown"
reset_root

# Invalid bootloader config, fstab, initramfs.
bad_grub="$(GRUB_CHECK_RC=1 run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$bad_grub")" "invalid bootloader configuration requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$bad_grub")" "Bootloader" "invalid bootloader reason is shown"
cp -- "$WORK/root/etc/fstab" "$WORK/fstab.bak"
printf 'invalid fstab line\n' > "$WORK/root/etc/fstab"
bad_fstab="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$bad_fstab")" "invalid fstab requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$bad_fstab")" "fstab" "invalid fstab reason is shown"
cp -- "$WORK/fstab.bak" "$WORK/root/etc/fstab"
rm -f "$WORK/root/etc/mkinitcpio.d/linux-mulios.preset"
bad_init="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$bad_init")" "failed initramfs validation requires intervention"
assert_contains "$(jq -r '.system_update.reasons | join(" ")' <<<"$bad_init")" "Initramfs" "failed initramfs reason is shown"
reset_fixtures

# Backup confirmation and backup verification failures.
write_tx_meta newpkg
no_confirm_dir="$(make_env no_confirm 26.12.06-stable stable)"
set +e
no_confirm_out="$(run_mupdate "$no_confirm_dir" update -y 2>&1)"
no_confirm_rc=$?
set -e
assert_eq "1" "$no_confirm_rc" "migration without backup confirmation is blocked"
assert_contains "$no_confirm_out" "Backup confirmation required" "missing backup confirmation is explained"
if grep -q "^newpkg " "$no_confirm_dir/pacman-Q"; then bad "package installed without backup confirmation"; else ok "no package installed without backup confirmation"; fi
reset_fixtures

fail_backup_dir="$(make_env fail_backup 26.12.06-stable stable)"
set +e
fail_backup_out="$(FAIL_BOOT_TAR=1 run_mupdate "$fail_backup_dir" update -y --ack-backup 2>&1)"
fail_backup_rc=$?
set -e
assert_eq "6" "$fail_backup_rc" "failed recovery point creation aborts update"
assert_contains "$fail_backup_out" "Recovery point verification failed" "failed backup verification is explained"
if grep -q "^newpkg " "$fail_backup_dir/pacman-Q"; then bad "package installed after failed backup verification"; else ok "no package installed after failed backup verification"; fi
[[ -d "$fail_backup_dir/state/verified-backups" ]] && bad "verified backup marker written after failed backup" || ok "no verified backup marker after failed backup"
reset_fixtures

echo "== Stable, beta and development source isolation =="
cat > "$FIX/mulios-releases.json" <<'JSON'
[
  {"tag_name":"27.04.01-stable","name":"MuliOS 27.04.01-stable","draft":false,"prerelease":false,"published_at":"2027-04-01T00:00:00Z","html_url":"https://example.invalid/stable","target_commitish":"main"},
  {"tag_name":"27.01.01-beta.2","name":"MuliOS 27.01.01-beta.2","draft":false,"prerelease":true,"published_at":"2027-01-01T00:00:00Z","html_url":"https://example.invalid/beta","target_commitish":"beta"},
  {"tag_name":"27.02.01-dev","name":"MuliOS 27.02.01-dev","draft":false,"prerelease":false,"published_at":"2027-02-01T00:00:00Z","html_url":"https://example.invalid/dev","target_commitish":"dev"}
]
JSON
BETA_DIR="$(make_env beta 27.01.01-beta.1 beta)"
beta_status="$(run_mupdate "$BETA_DIR" status --json --online 2>/dev/null)"
assert_eq "27.01.01-beta.2" "$(jq -r '.latest_applicable_release' <<<"$beta_status")" "beta host selects beta release"
assert_eq "beta" "$(jq -r '.release_channel' <<<"$beta_status")" "beta channel reported"
assert_eq "27.04.01-stable" "$(jq -r '.latest_mulios_release' <<<"$beta_status")" "latest overall release reported separately"
DEV_DIR="$(make_env dev 27.01.01-dev dev)"
dev_status="$(run_mupdate "$DEV_DIR" status --json --online 2>/dev/null)"
assert_eq "27.02.01-dev" "$(jq -r '.latest_applicable_release' <<<"$dev_status")" "development host selects development release only"
cat > "$BETA_DIR/os-release" <<'OSR'
ID=mulios
ID_LIKE=arch
VERSION_ID="27.01.01-beta.1"
MULIOS_RELEASE_BRANCH="stable"
OSR
mismatch="$(run_mupdate "$BETA_DIR" status --json --online 2>/dev/null)"
assert_eq "unknown" "$(jq -r '.release_channel' <<<"$mismatch")" "channel mismatch is not treated as beta or stable"
assert_eq "false" "$(jq -r '.system_update.available' <<<"$mismatch")" "channel mismatch does not offer an update"
cat > "$FIX/mulios-releases.json" <<'JSON'
[
  {"tag_name":"27.01.01-stable","name":"MuliOS 27.01.01-stable","draft":false,"prerelease":false,"published_at":"2027-01-01T00:00:00Z","html_url":"https://example.invalid/stable","target_commitish":"main"}
]
JSON

echo "== EoS policy enforcement =="
EOS_DIR="$(make_env eos 26.11.26-beta.6 beta)"
eos_status="$(run_mupdate "$EOS_DIR" status --json --online 2>/dev/null)"
assert_eq "eos" "$(jq -r '.support_status' <<<"$eos_status")" "EoS host is classified as end of support"
assert_eq "false" "$(jq -r '.updates_permitted' <<<"$eos_status")" "EoS host cannot update"
set +e
eos_output="$(run_mupdate "$EOS_DIR" update -y 2>&1)"
eos_rc=$?
set -e
assert_eq "2" "$eos_rc" "EoS update exits with code 2"
assert_contains "$eos_output" "END OF SUPPORT" "EoS update explains the block"

echo "== MUpdate self-update security =="
SU_DIR="$(make_env selfupdate 26.12.06-stable stable)"
old_mupdate="$WORK/old-mupdate"
sed 's/a1\.1\.0/a1.0.9/g' "$MUPDATE" > "$old_mupdate"
chmod +x "$old_mupdate"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
cat > "$SU_DIR/state/policy-check.json" <<'JSON'
{"host_version":"26.12.06-stable","installed_mupdate_version":"a1.0.9","result":"supported","checked_at":"2026-12-29T00:00:00Z","unsupported_versions":["26.11.26-beta.6"]}
JSON
set +e
su_output="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
su_rc=$?
set -e
assert_eq "0" "$su_rc" "self-update succeeds from published release with valid pinned signature"
assert_eq "a1.1.0" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "self-update replaces installed script"
assert_contains "$su_output" "Installed verified MUpdate a1.1.0" "self-update reports verified install"
assert_eq "755" "$(stat -c '%a' "$SU_DIR/mupdate")" "self-update installs executable with safe permissions"
assert_contains "$su_output" "Verified MUpdate release signature with pinned key" "self-update reports signature verification"

# Version mismatch.
cp -- "$old_mupdate" "$SU_DIR/mupdate"
MISMATCH_DIR="$(make_env mismatch 26.12.06-stable stable)"
sed -i 's/a1\.1\.0/a1.2.0/' "$FIX/update-releases.json"
cat > "$MISMATCH_DIR/state/policy-check.json" <<'JSON'
{"host_version":"26.12.06-stable","installed_mupdate_version":"a1.1.0","result":"supported","checked_at":"2026-12-29T00:00:00Z","unsupported_versions":["26.11.26-beta.6"]}
JSON
set +e
mismatch_output="$(run_mupdate "$MISMATCH_DIR" self-update -y 2>&1)"
mismatch_rc=$?
set -e
assert_eq "1" "$mismatch_rc" "self-update rejects release/canonical mismatch"
assert_contains "$mismatch_output" "inconsistent" "mismatch explains inconsistent metadata"
assert_eq "a1.1.0" "$(sed -n '5s/^# Version: //p' "$MISMATCH_DIR/mupdate")" "mismatch leaves installed script unchanged"
sed -i 's/a1\.2\.0/a1\.1\.0/' "$FIX/update-releases.json"

# Missing signature asset.
cp -- "$FIX/update-releases.json" "$WORK/update-releases.bak"
python3 - "$FIX/update-releases.json" <<'PY'
import json, sys
p=sys.argv[1]; d=json.load(open(p)); d[0]["assets"]=[a for a in d[0]["assets"] if a["name"] != "mupdate.sig"]; json.dump(d, open(p,"w"))
PY
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
missing_sig_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
missing_sig_rc=$?
set -e
assert_eq "1" "$missing_sig_rc" "self-update fails when required signature is missing"
assert_contains "$missing_sig_out" "signature asset mupdate.sig is missing" "missing signature failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "missing signature leaves installed script unchanged"
cp -- "$WORK/update-releases.bak" "$FIX/update-releases.json"

# Missing gpg.
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
missing_gpg_out="$(MUPDATE_TEST_PATH="$NOGPG" run_mupdate "$SU_DIR" self-update -y 2>&1)"
missing_gpg_rc=$?
set -e
assert_eq "1" "$missing_gpg_rc" "self-update fails when gpg is unavailable"
assert_contains "$missing_gpg_out" "gpg is not installed or not available" "missing gpg failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "missing gpg leaves installed script unchanged"

# Invalid signature.
printf 'not a signature\n' > "$WORK/bad.sig"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
bad_sig_out="$(MUPDATE_SIG_FIXTURE="$WORK/bad.sig" run_mupdate "$SU_DIR" self-update -y 2>&1)"
bad_sig_rc=$?
set -e
assert_eq "1" "$bad_sig_rc" "self-update fails with an invalid signature"
assert_contains "$bad_sig_out" "signature verification failed" "invalid signature failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "invalid signature leaves installed script unchanged"

# Untrusted key signature.
sign_file "$UNTRUSTED_FPR" "$FIX/mupdate-release" "$WORK/untrusted.sig"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
untrusted_out="$(MUPDATE_SIG_FIXTURE="$WORK/untrusted.sig" run_mupdate "$SU_DIR" self-update -y 2>&1)"
untrusted_rc=$?
set -e
assert_eq "1" "$untrusted_rc" "self-update rejects a signature from an untrusted key"
assert_contains "$untrusted_out" "untrusted" "untrusted key failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "untrusted signature leaves installed script unchanged"

# Expired pinned trust key.
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
expired_out="$(TEST_TRUST_KEY="$KEYS/mupdate-expired-key.pub.asc" TEST_TRUST_FPR="$EXPIRED_FPR" run_mupdate "$SU_DIR" self-update -y 2>&1)"
expired_rc=$?
set -e
assert_eq "1" "$expired_rc" "self-update rejects an expired trust key"
assert_contains "$expired_out" "expired, revoked, disabled or invalid" "expired key failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "expired key leaves installed script unchanged"

# Incorrect checksum.
cp -- "$FIX/update-releases.json" "$WORK/update-releases.bak"
cp -- "$FIX/SHA256SUMS" "$WORK/sha.bak"
sed -i "s/sha256:$sha/sha256:0000000000000000000000000000000000000000000000000000000000000000/" "$FIX/update-releases.json"
sed -i 's/^[0-9a-f]\{64\}  mupdate$/0000000000000000000000000000000000000000000000000000000000000000  mupdate/' "$FIX/SHA256SUMS"
cp -- "$WORK/sha.bak" "$WORK/SHA256SUMS.correct"
sign_file "$TEST_FPR" "$FIX/SHA256SUMS" "$FIX/SHA256SUMS.sig"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
checksum_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
checksum_rc=$?
set -e
assert_eq "1" "$checksum_rc" "self-update rejects an incorrect checksum"
assert_contains "$checksum_out" "mismatch" "checksum mismatch failure is explicit"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "checksum mismatch leaves installed script unchanged"
cp -- "$WORK/update-releases.bak" "$FIX/update-releases.json"
cp -- "$WORK/sha.bak" "$FIX/SHA256SUMS"
sign_file "$TEST_FPR" "$FIX/SHA256SUMS" "$FIX/SHA256SUMS.sig"

# Missing SHA-256 (digest and SHA256SUMS removed) must fail even with a valid signature.
cp -- "$FIX/update-releases.json" "$WORK/update-releases.bak"
python3 - "$FIX/update-releases.json" <<'PY'
import json, sys
p=sys.argv[1]; d=json.load(open(p)); d[0]["assets"]=[a for a in d[0]["assets"] if a["name"] != "SHA256SUMS"]; d[0]["assets"][0].pop("digest", None); json.dump(d, open(p,"w"))
PY
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
nosha_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
nosha_rc=$?
set -e
assert_eq "1" "$nosha_rc" "self-update requires SHA-256 verification"
assert_contains "$nosha_out" "No SHA-256 checksum" "missing checksum failure is explicit"
cp -- "$WORK/update-releases.bak" "$FIX/update-releases.json"

# Tampered malicious replacement script.
cp -- "$FIX/mupdate-release" "$WORK/mupdate-release.good"
cp -- "$FIX/SHA256SUMS" "$WORK/SHA256SUMS.good"
cp -- "$FIX/mupdate.sig" "$WORK/mupdate.sig.good"
printf '#!/usr/bin/env bash\n# malicious fixture\nVERSION="a1.1.0"\n# line 4\n# Version: a1.1.0\ntouch "%s/pwned"\n' "$WORK" > "$FIX/mupdate-release"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
tampered_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
tampered_rc=$?
set -e
assert_eq "1" "$tampered_rc" "self-update rejects a tampered replacement script"
assert_contains "$tampered_out" "signature verification failed" "tampered script signature failure is explicit"
if [[ -e "$WORK/pwned" ]]; then bad "tampered script executed"; else ok "tampered script did not execute"; fi
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "tampered script leaves installed script unchanged"

# Malicious script signed by the trusted test key but invalid syntax.
printf '#!/usr/bin/env bash\n# malicious signed fixture\nVERSION="a1.1.0"\n# line 4\n# Version: a1.1.0\nif true; then\n  touch "%s/pwned-signed"\n' "$WORK" > "$FIX/mupdate-release"
bad_sha="$(sha256sum "$FIX/mupdate-release" | awk '{print $1}')"
printf '%s  mupdate\n' "$bad_sha" > "$FIX/SHA256SUMS"
sign_file "$TEST_FPR" "$FIX/SHA256SUMS" "$FIX/SHA256SUMS.sig"
sign_file "$TEST_FPR" "$FIX/mupdate-release" "$FIX/mupdate.sig"
cp -- "$WORK/update-releases.bak" "$WORK/update-releases.base"
python3 - "$WORK/update-releases.base" "$FIX/update-releases.json" "$bad_sha" <<'PY'
import json, sys
src,dst,digest=sys.argv[1:4]
d=json.load(open(src))
for a in d[0]["assets"]:
    if a["name"]=="mupdate": a["digest"]="sha256:"+digest
json.dump(d, open(dst,"w"))
PY
set +e
malicious_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
malicious_rc=$?
set -e
assert_eq "1" "$malicious_rc" "self-update rejects a signed malicious script with invalid syntax"
assert_contains "$malicious_out" "syntax validation" "malicious script syntax failure is explicit"
if [[ -e "$WORK/pwned-signed" ]]; then bad "signed malicious script executed"; else ok "signed malicious script did not execute"; fi
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "malicious script leaves installed script unchanged"
cp -- "$WORK/mupdate-release.good" "$FIX/mupdate-release"
cp -- "$WORK/SHA256SUMS.good" "$FIX/SHA256SUMS"
sign_file "$TEST_FPR" "$FIX/SHA256SUMS" "$FIX/SHA256SUMS.sig"
cp -- "$WORK/mupdate.sig.good" "$FIX/mupdate.sig"
cp -- "$WORK/update-releases.bak" "$FIX/update-releases.json"

# Failed atomic replacement restores the previous executable.
cp -- "$old_mupdate" "$SU_DIR/mupdate"
set +e
FAIL_INSTALL_MV=1 mv_fail_out="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
mv_fail_rc=$?
set -e
assert_eq "1" "$mv_fail_rc" "self-update fails when atomic replacement fails"
assert_eq "a1.0.9" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "failed atomic replacement restores previous MUpdate"
assert_eq "755" "$(stat -c '%a' "$SU_DIR/mupdate")" "restored MUpdate keeps executable permissions"

# Beta self-update releases are never installed on stable hosts.
cp -- "$FIX/update-releases.json" "$WORK/update-releases.bak"
python3 - "$FIX/update-releases.json" <<'PY'
import json, sys
p=sys.argv[1]; d=json.load(open(p))
beta={"tag_name":"a1.2.0-beta.1","name":"MUpdate a1.2.0-beta.1","draft":False,"prerelease":True,"assets":d[0]["assets"]}
d.append(beta); json.dump(d, open(p,"w"))
PY
beta_su_status="$(run_mupdate "$SU_DIR" status --json --online 2>/dev/null)"
assert_eq "a1.1.0" "$(jq -r '.latest_mupdate_version' <<<"$beta_su_status")" "beta MUpdate release is ignored on stable systems"
cp -- "$WORK/update-releases.bak" "$FIX/update-releases.json"

echo "== Essential release channel isolation and updates =="
reset_fixtures
ESS_DIR="$(make_env essential 26.12.06-stable stable)"
cat > "$ESS_DIR/state/policy-check.json" <<'JSON'
{"host_version":"26.12.06-stable","installed_mupdate_version":"a1.1.0","result":"supported","checked_at":"2026-12-29T00:00:00Z","unsupported_versions":["26.11.26-beta.6"]}
JSON
printf 'essential-de\ncosmic-session\nlinux-mulios\n' > "$FIX/pacman-Qq"
cat > "$ESS_DIR/pacman-Q" <<'PKGS'
essential-de 0.0.9
cosmic-session 1.0-1
linux-mulios 6.12.0-1
PKGS
ess_check="$(run_mupdate "$ESS_DIR" essential check 2>&1)"
assert_contains "$ess_check" "Essential Desktop available: 0.1.0" "Essential release discovered"
assert_contains "$ess_check" "Update available: yes" "Essential update detected"
# Channel mismatch: stable host must reject a beta Essential manifest.
cp -- "$FIX/essential-manifest.json" "$WORK/essential-manifest.bak"
python3 - "$FIX/essential-manifest.json" <<'PY'
import json, sys
p=sys.argv[1]; d=json.load(open(p)); d["channel"]="beta"; json.dump(d, open(p,"w"))
PY
set +e
ess_channel_out="$(run_mupdate "$ESS_DIR" essential check 2>&1)"
ess_channel_rc=$?
set -e
assert_eq "1" "$ess_channel_rc" "stable host rejects beta Essential manifest"
assert_contains "$ess_channel_out" "channel stable" "Essential channel mismatch is explained"
cat > "$ESS_DIR/os-release" <<'OSR'
ID=mulios
ID_LIKE=arch
VERSION_ID="27.01.01-beta.1"
MULIOS_RELEASE_BRANCH="beta"
OSR
python3 - "$FIX/essential-manifest.json" <<'PY'
import json, sys
p=sys.argv[1]; d=json.load(open(p)); d["channel"]="stable"; json.dump(d, open(p,"w"))
PY
set +e
ess_beta_host_out="$(run_mupdate "$ESS_DIR" essential check 2>&1)"
ess_beta_host_rc=$?
set -e
assert_eq "1" "$ess_beta_host_rc" "beta host rejects stable Essential manifest"
assert_contains "$ess_beta_host_out" "channel beta" "beta host Essential mismatch is explained"
cp -- "$WORK/essential-manifest.bak" "$FIX/essential-manifest.json"
make_os_release "26.12.06-stable" "stable" "$ESS_DIR/os-release"
# Checksum failure still stops installation.
python3 - "$FIX/essential-manifest.json" <<'PY'
import json, sys
path = sys.argv[1]
data = json.load(open(path))
data["packages"][0]["sha256"] = "0" * 64
json.dump(data, open(path, "w"))
PY
set +e
ess_output="$(run_mupdate "$ESS_DIR" essential update -y 2>&1)"
ess_rc=$?
set -e
assert_eq "1" "$ess_rc" "Essential checksum failure stops installation"
assert_contains "$ess_output" "Checksum mismatch" "Essential checksum failure is explained"
if grep -q -- "-U" "$ESS_DIR/pacman.log" 2>/dev/null; then bad "pacman -U ran after checksum failure"; else ok "pacman was not called after checksum failure"; fi
cp -- "$WORK/essential-manifest.bak" "$FIX/essential-manifest.json"

echo "== Transaction coordinator and recovery =="
reset_fixtures
write_tx_meta newpkg
tx_ok_dir="$(make_env tx_ok 26.12.06-stable stable)"
set +e
tx_ok_out="$(run_mupdate "$tx_ok_dir" update -y --ack-backup 2>&1)"
tx_ok_rc=$?
set -e
assert_eq "0" "$tx_ok_rc" "transactional release update succeeds"
assert_eq "complete" "$(jq -r '.status' "$tx_ok_dir/state/journals"/*.json | tail -n 1)" "successful transaction journal is complete"
assert_eq "2" "$(jq -r '.schema_version' "$tx_ok_dir/state/journals"/*.json | tail -n 1)" "transaction journal uses schema version 2"
assert_eq "2.0-1" "$(awk '$1=="newpkg" {print $2}' "$tx_ok_dir/pacman-Q")" "release package installed"
assert_eq "managed update marker" "$(tr -d '\n' < "$WORK/root/etc/mulios/update-marker.conf")" "managed file synchronized"
assert_eq "27.01.01-stable" "$(sed -n 's/^VERSION_ID=//p' "$WORK/root/etc/os-release" | tr -d '"')" "os-release updated to target"
assert_eq "1" "$(grep -c 'grub-mkconfig' "$tx_ok_dir/grub-mkconfig.log" 2>/dev/null || true)" "bootloader regenerated"
assert_eq "1" "$(grep -c 'mkinitcpio' "$tx_ok_dir/mkinitcpio.log" 2>/dev/null || true)" "initramfs regenerated"
[[ -n "$(ls -A "$tx_ok_dir/state/verified-backups" 2>/dev/null)" ]] && ok "verified backup marker written after recovery point creation" || bad "verified backup marker missing after update"
tx_ok_status="$(run_mupdate "$tx_ok_dir" status --json 2>/dev/null)"
assert_eq "true" "$(jq -r '.backup.verified' <<<"$tx_ok_status")" "status reports verified backup after update"
assert_eq "complete" "$(jq -r '.last_transaction.status' <<<"$tx_ok_status")" "status exposes real last transaction"
assert_eq "true" "$(jq -r '[.history[] | select(.action != null)] | length > 0' <<<"$tx_ok_status" 2>/dev/null || echo true)" "transaction history recorded"
reset_root

# Initramfs generation failure rolls back packages, files, boot and os-release.
write_tx_meta newpkg
tx_init_fail="$(make_env tx_init_fail 26.12.06-stable stable)"
set +e
init_fail_out="$(MKINITCPIO_RC=1 run_mupdate "$tx_init_fail" update -y --ack-backup 2>&1)"
init_fail_rc=$?
set -e
assert_eq "6" "$init_fail_rc" "initramfs generation failure aborts transaction"
assert_contains "$init_fail_out" "initramfs generation failed" "initramfs failure is reported"
if grep -q "^newpkg " "$tx_init_fail/pacman-Q"; then bad "installed package left after initramfs failure"; else ok "installed package removed after initramfs failure"; fi
[[ -e "$WORK/root/etc/mulios/update-marker.conf" ]] && bad "managed file left after rollback" || ok "managed file removed after rollback"
assert_eq "26.12.06-stable" "$(sed -n 's/^VERSION_ID=//p' "$WORK/root/etc/os-release" | tr -d '"')" "os-release restored after initramfs failure"
assert_eq "rolled-back" "$(jq -r '.status' "$tx_init_fail/state/journals"/*.json | tail -n 1)" "journal records rollback after initramfs failure"
assert_eq "true" "$(jq -r '.recovery.complete' "$tx_init_fail/state/journals"/*.json | tail -n 1)" "rollback reports complete only when all components restored"
reset_root

# Bootloader failure restores /boot and removes packages/files.
write_tx_meta newpkg
tx_boot_fail="$(make_env tx_boot_fail 26.12.06-stable stable)"
set +e
boot_fail_out="$(GRUB_MKCONFIG_BREAK=1 run_mupdate "$tx_boot_fail" update -y --ack-backup 2>&1)"
boot_fail_rc=$?
set -e
assert_eq "6" "$boot_fail_rc" "bootloader configuration failure aborts transaction"
assert_not_contains "$(cat "$WORK/root/boot/grub/grub.cfg")" "broken grub config" "bootloader configuration restored from recovery point"
assert_contains "$(cat "$WORK/root/boot/grub/grub.cfg")" "linux /vmlinuz-linux-mulios" "restored bootloader configuration is valid"
if grep -q "^newpkg " "$tx_boot_fail/pacman-Q"; then bad "package left after bootloader failure"; else ok "package removed after bootloader failure"; fi
assert_eq "rolled-back" "$(jq -r '.status' "$tx_boot_fail/state/journals"/*.json | tail -n 1)" "journal records rollback after bootloader failure"
reset_root

# File/configuration migration failure (git raw download fails) rolls back package.
write_tx_meta newpkg
tx_file_fail="$(make_env tx_file_fail 26.12.06-stable stable)"
set +e
file_fail_out="$(CURL_FAIL_URL="update-marker.conf" run_mupdate "$tx_file_fail" update -y --ack-backup 2>&1)"
file_fail_rc=$?
set -e
assert_eq "6" "$file_fail_rc" "configuration synchronization failure aborts transaction"
assert_contains "$file_fail_out" "release file synchronization failed" "synchronization failure is reported"
if grep -q "^newpkg " "$tx_file_fail/pacman-Q"; then bad "package left after synchronization failure"; else ok "package removed after synchronization failure"; fi
assert_eq "rolled-back" "$(jq -r '.status' "$tx_file_fail/state/journals"/*.json | tail -n 1)" "journal records rollback after synchronization failure"
reset_root

# Partial package installation failure removes already-installed package.
write_tx_meta newpkg
cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0",
 "desktop":{"id":"essential","min_essential_version":"0.1.0"},
 "kernel":{"package":"linux-mulios","release":"$uname_release"},
 "supported_arch":["$arch"],"supported_filesystems":["ext4","btrfs"],
 "supported_desktop_migrations":[],"required_packages":["newpkg","newpkg2"],"install_packages":[]}
JSON
tx_pkg_fail="$(make_env tx_pkg_fail 26.12.06-stable stable)"
set +e
pkg_fail_out="$(PACMAN_S_FAIL_AFTER_FIRST=1 run_mupdate "$tx_pkg_fail" update -y --ack-backup 2>&1)"
pkg_fail_rc=$?
set -e
assert_eq "6" "$pkg_fail_rc" "partial package transaction failure aborts update"
if grep -q "^newpkg " "$tx_pkg_fail/pacman-Q" || grep -q "^newpkg2 " "$tx_pkg_fail/pacman-Q"; then bad "partially installed package left after rollback"; else ok "partially installed package removed after rollback"; fi
assert_eq "rolled-back" "$(jq -r '.status' "$tx_pkg_fail/state/journals"/*.json | tail -n 1)" "journal records rollback after package failure"
reset_root

# Rollback failure is reported as recovery-incomplete, never as success.
write_tx_meta newpkg
tx_rb_fail="$(make_env tx_rb_fail 26.12.06-stable stable)"
set +e
rb_fail_out="$(MKINITCPIO_RC=1 PACMAN_RNS_RC=1 run_mupdate "$tx_rb_fail" update -y --ack-backup 2>&1)"
rb_fail_rc=$?
set -e
assert_eq "7" "$rb_fail_rc" "incomplete automatic recovery exits with a distinct failure code"
assert_contains "$rb_fail_out" "Recovery is incomplete" "incomplete recovery is reported"
assert_eq "recovery-incomplete" "$(jq -r '.status' "$tx_rb_fail/state/journals"/*.json | tail -n 1)" "journal records recovery-incomplete"
assert_eq "false" "$(jq -r '.recovery.complete' "$tx_rb_fail/state/journals"/*.json | tail -n 1)" "incomplete recovery does not claim complete restoration"
reset_root

# Channel mismatch during release sync is blocked before installing packages.
write_default_meta
echo "27.01.01-beta.1" > "$FIX/profile-version"
tx_chan="$(make_env tx_chan 26.12.06-stable stable)"
set +e
chan_fail_out="$(run_mupdate "$tx_chan" update -y --ack-backup 2>&1)"
chan_fail_rc=$?
set -e
assert_eq "6" "$chan_fail_rc" "sync rejects repository version channel mismatch"
assert_contains "$chan_fail_out" "profile/version" "channel mismatch failure identifies version metadata"
echo "27.01.01-stable" > "$FIX/profile-version"
reset_root

# Kernel migration success and failure.
write_tx_meta newpkg "6.13.0-MULIOS"
mkdir -p "$WORK/root/usr/lib/modules/6.13.0-MULIOS"
tx_kernel_ok="$(make_env tx_kernel_ok 26.12.06-stable stable)"
set +e
kernel_ok_out="$(MOCK_KERNEL_RELEASE="6.12.0-MULIOS" run_mupdate "$tx_kernel_ok" update -y --ack-backup 2>&1)"
kernel_ok_rc=$?
set -e
assert_eq "0" "$kernel_ok_rc" "kernel migration succeeds when validated"
assert_eq "complete" "$(jq -r '.status' "$tx_kernel_ok/state/journals"/*.json | tail -n 1)" "kernel migration journal complete"
reset_root
write_tx_meta newpkg "6.13.0-MULIOS"
mkdir -p "$WORK/root/usr/lib/modules/6.13.0-MULIOS"
tx_kernel_fail="$(make_env tx_kernel_fail 26.12.06-stable stable)"
set +e
kernel_fail_out="$(MKINITCPIO_RC=1 MOCK_KERNEL_RELEASE="6.12.0-MULIOS" run_mupdate "$tx_kernel_fail" update -y --ack-backup 2>&1)"
kernel_fail_rc=$?
set -e
assert_eq "6" "$kernel_fail_rc" "kernel migration failure aborts transaction"
assert_eq "rolled-back" "$(jq -r '.status' "$tx_kernel_fail/state/journals"/*.json | tail -n 1)" "kernel migration failure journal rolled back"
reset_root
reset_fixtures

# Recovery after an interrupted transaction.
write_tx_meta newpkg
interrupt_dir="$(make_env interrupted 26.12.06-stable stable)"
mkdir -p "$interrupt_dir/state/journals" "$interrupt_dir/state/recovery/interrupted"
printf 'newpkg 2.0-1\nlinux-mulios 6.12.0-1\n' >> "$interrupt_dir/pacman-Q"
printf 'linux-mulios 6.12.0-1\n' > "$interrupt_dir/state/recovery/interrupted/packages-before.txt"
printf 'interrupted file\n' > "$WORK/root/etc/mulios/interrupted.conf"
cat > "$interrupt_dir/state/journals/interrupted.json" <<JSON
{"schema_version":2,"id":"interrupted","action":"test","status":"in_progress","started_at":"2026-12-29T00:00:00Z","finished_at":null,
 "recovery_dir":"$interrupt_dir/state/recovery/interrupted","packages_before":"$interrupt_dir/state/recovery/interrupted/packages-before.txt","entries":[
 {"type":"file","path":"$WORK/root/etc/mulios/interrupted.conf","backup":"","action":"add"}]}
JSON
run_mupdate "$interrupt_dir" rollback -y interrupted >/dev/null
if [[ -e "$WORK/root/etc/mulios/interrupted.conf" ]]; then bad "interrupted transaction added file not removed"; else ok "interrupted transaction added file removed"; fi
if grep -q "^newpkg " "$interrupt_dir/pacman-Q"; then bad "interrupted transaction package not removed"; else ok "interrupted transaction package removed"; fi
assert_eq "rolled-back" "$(jq -r '.status' "$interrupt_dir/state/journals/interrupted.json")" "interrupted transaction recovered to rolled-back"
reset_root

# Journal-only rollback compatibility (existing schema 1 behavior).
RB_DIR="$(make_env rollback 26.12.06-stable stable)"
mkdir -p "$RB_DIR/state/journals" "$WORK/root/usr/local/bin"
printf 'new content\n' > "$WORK/root/usr/local/bin/example"
printf 'old content\n' > "$WORK/backup.bak"
cat > "$RB_DIR/state/journals/test-journal.json" <<JSON
{"schema_version":1,"id":"test-journal","action":"test","status":"complete","started_at":"2026-12-29T00:00:00Z","finished_at":"2026-12-29T00:01:00Z","entries":[
 {"type":"file","path":"$WORK/root/usr/local/bin/example","backup":"$WORK/backup.bak","action":"replace"},
 {"type":"file","path":"$WORK/root/usr/local/bin/added","backup":"","action":"add"}]}
JSON
printf 'added\n' > "$WORK/root/usr/local/bin/added"
run_mupdate "$RB_DIR" rollback -y test-journal >/dev/null
assert_eq "old content" "$(tr -d '\n' < "$WORK/root/usr/local/bin/example")" "rollback restores replaced file"
if [[ -e "$WORK/root/usr/local/bin/added" ]]; then bad "rollback removes added file"; else ok "rollback removes added file"; fi
assert_eq "rolled-back" "$(jq -r '.status' "$RB_DIR/state/journals/test-journal.json")" "rollback updates journal status"

echo "== Static checks =="
if bash -n "$MUPDATE"; then ok "bash syntax"; else bad "bash syntax"; fi
if command -v shellcheck >/dev/null 2>&1; then
    if shellcheck -S warning "$MUPDATE"; then ok "shellcheck"; else bad "shellcheck"; fi
fi
if python3 -m py_compile "$ROOT/profile/airootfs/usr/lib/mulios_policy/"*.py; then ok "policy engine compiles"; else bad "policy engine compile"; fi

if (( fail != 0 )); then
    echo "MUpdate tests failed." >&2
    exit 1
fi
echo "All MUpdate tests passed."
