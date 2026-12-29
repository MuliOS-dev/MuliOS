#!/usr/bin/env bash
# Tests for MUpdate discovery, assessment, EoS, self-update and rollback paths.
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

MUPDATE_VERSION="$(sed -n '5s/^# Version: //p' "$MUPDATE")"
assert_eq "a1.1.0" "$MUPDATE_VERSION" "canonical line 5 version"

FIX="$WORK/fixtures"
BIN="$WORK/bin"
mkdir -p "$FIX" "$BIN"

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
[[ -n "$out" ]] || exit 2
mode="${FIX_MODE:-ok}"
src=""
case "$url" in
    *EoS_Policy) src="$FIX/EoS_Policy" ;;
    *api.github.com/repos/MuliOS-dev/update/releases*) src="$FIX/update-releases.json" ;;
    *api.github.com/repos/MuliOS-dev/Essential/releases*) src="$FIX/essential-releases.json" ;;
    *api.github.com/repos/MuliOS-dev/MuliOS/releases*) src="$FIX/mulios-releases.json" ;;
    *essential-release.json) src="$FIX/essential-manifest.json" ;;
    *SHA256SUMS-a1.1.0) src="$FIX/SHA256SUMS" ;;
    *mupdate-a1.1.0) src="$FIX/mupdate-release" ;;
    *essential-de-0.1.0-7-any.pkg.tar.zst) src="$FIX/essential-de.pkg.tar.zst" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/main/profile/airootfs/usr/local/bin/mupdate) src="$FIX/canonical-mupdate" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/*/profile/release.json) src="$FIX/profile-release.json" ;;
    *raw.githubusercontent.com/MuliOS-dev/MuliOS/*/profile/version) src="$FIX/profile-version" ;;
    *) exit 22 ;;
esac
if [[ -n "$src" && -f "$src" ]]; then
    cp -- "$src" "$out"
    exit 0
fi
exit 22
CURL
chmod +x "$BIN/curl"

cat > "$BIN/findmnt" <<'SH'
#!/usr/bin/env bash
echo ext4
SH
cat > "$BIN/mkinitcpio" <<'SH'
#!/usr/bin/env bash
exit 0
SH
chmod +x "$BIN/findmnt" "$BIN/mkinitcpio"

cat > "$BIN/pacman" <<'PACMAN'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "$PACMAN_LOG"
cmd="$1"
case "$cmd" in
    -Qq) cat "$FIX/pacman-Qq" ;;
    -Q)
        if grep -qx "$2" "$FIX/pacman-Qs" 2>/dev/null; then
            printf '%s 1.0-1\n' "$2"
            exit 0
        fi
        exit 1
        ;;
    -Qm) cat "$FIX/pacman-Qm" 2>/dev/null || true ;;
    -Qu) cat "$FIX/pacman-Qu" 2>/dev/null || true ;;
    -Si) grep -qx "$2" "$FIX/pacman-Si" 2>/dev/null ;;
    -S|-U) exit "${PACMAN_ACTION_RC:-0}" ;;
esac
PACMAN
chmod +x "$BIN/pacman"

cp -- "$MUPDATE" "$FIX/canonical-mupdate"
cp -- "$MUPDATE" "$FIX/mupdate-release"
sha256sum "$FIX/mupdate-release" | awk '{print $1 "  mupdate"}' > "$FIX/SHA256SUMS"

uname_release="$(uname -r)"
cat > "$FIX/profile-release.json" <<JSON
{
  "schema_version": 1,
  "version": "27.01.01-stable",
  "channel": "stable",
  "min_mupdate": "a1.1.0",
  "desktop": {"id": "essential", "min_essential_version": "0.1.0"},
  "kernel": {"package": "linux-mulios", "release": "$uname_release", "profiles_package": "linux-mulios-profiles", "allow_profile_to_universal": true},
  "supported_arch": ["x86_64"],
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
cat > "$FIX/update-releases.json" <<'JSON'
[
  {"tag_name":"a1.1.0","name":"MUpdate a1.1.0","draft":false,"prerelease":false,"published_at":"2027-01-01T00:00:00Z",
   "assets":[
     {"name":"mupdate","browser_download_url":"https://example.invalid/mupdate-a1.1.0","digest":"sha256:PLACEHOLDER"},
     {"name":"SHA256SUMS","browser_download_url":"https://example.invalid/SHA256SUMS-a1.1.0"}
   ]}
]
JSON
sha="$(sha256sum "$FIX/mupdate-release" | awk '{print $1}')"
sed -i "s/PLACEHOLDER/$sha/" "$FIX/update-releases.json"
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
  {"draft":false,"tag_name":"v0.1.0","name":"Essential 0.1.0","assets":[
    {"name":"essential-release.json","browser_download_url":"https://example.invalid/essential-release.json"},
    {"name":"essential-de-0.1.0-7-any.pkg.tar.zst","browser_download_url":"https://example.invalid/essential-de-0.1.0-7-any.pkg.tar.zst"}
  ]}
]
JSON
echo "27.01.01-stable" > "$FIX/profile-version"

mkdir -p "$WORK/root/etc" "$WORK/root/boot/grub" "$WORK/root/home" "$WORK/root/etc/mulios"
touch "$WORK/root/boot/grub/grub.cfg"
cat > "$FIX/pacman-Qq" <<'PKGS'
essential-de
cosmic-session
linux-mulios
mulios-profiles
vitrine
PKGS
cat > "$FIX/pacman-Qs" <<'PKGS'
linux-mulios
essential-de
cosmic-session
mulios-profiles
vitrine
PKGS
cat > "$FIX/pacman-Si" <<'PKGS'
linux-mulios
essential-de
essential-desktop
git
base-devel
PKGS
: > "$FIX/pacman-Qm"
: > "$FIX/pacman-Qu"

make_os_release() {
    local version="$1" channel="$2" path="$3"
    cat > "$path" <<OSR
ID=mulios
ID_LIKE=arch
VERSION_ID="$version"
MULIOS_RELEASE_BRANCH="$channel"
OSR
}

make_env() {
    local label="$1" version="$2" channel="$3"
    local dir="$WORK/$label"
    mkdir -p "$dir/state"
    make_os_release "$version" "$channel" "$dir/os-release"
    cp -- "$MUPDATE" "$dir/mupdate"
    chmod +x "$dir/mupdate"
    printf '%s' "$dir"
}

run_mupdate() {
    local dir="$1"; shift
    env \
        PATH="$BIN:$PATH" \
        FIX="$FIX" \
        PACMAN_LOG="$dir/pacman.log" \
        MUPDATE_STATE_DIR="$dir/state" \
        MUPDATE_LOG_FILE="$dir/mupdate.log" \
        MUPDATE_OS_RELEASE="$dir/os-release" \
        MUPDATE_INSTALL_PATH="$dir/mupdate" \
        MUPDATE_SYSROOT="$WORK/root" \
        bash "$dir/mupdate" "$@"
}

echo "== MUpdate status and assessment =="
STABLE_DIR="$(make_env stable 26.12.06-stable stable)"
status="$(run_mupdate "$STABLE_DIR" status --json --online 2>"$STABLE_DIR/err")"
assert_eq "2" "$(jq -r '.schema' <<<"$status")" "status schema is 2"
assert_eq "ok" "$(jq -r '.mupdate_consistency' <<<"$status")" "self-update release and canonical version agree"
assert_eq "27.01.01-stable" "$(jq -r '.latest_applicable_release' <<<"$status")" "stable channel selects stable release"
assert_eq "safe" "$(jq -r '.system_update.status' <<<"$status")" "safe release migration is classified safe"
assert_eq "true" "$(jq -r '.system_update.available' <<<"$status")" "release update is available"
assert_eq "true" "$(jq -r '.system_update.backup_required' <<<"$status")" "major update requires backup confirmation"
assert_eq "0.1.0" "$(jq -r '.essential_desktop.available_version' <<<"$status")" "Essential release discovered"
assert_eq "true" "$(jq -r '.updates_permitted' <<<"$status")" "supported host permits updates"

cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["x86_64"],"supported_filesystems":["ext4"],"supported_desktop_migrations":[],"required_packages":[]}
JSON
cat > "$FIX/pacman-Qq" <<'PKGS'
plasma-desktop
kwin
linux-mulios
PKGS
unsafe="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "cannot_safe" "$(jq -r '.system_update.status' <<<"$unsafe")" "unsupported desktop migration is blocked"
assert_eq "desktop-migration" "$(jq -r '.system_update.migration_type' <<<"$unsafe")" "desktop migration is detected"
assert_eq "false" "$(jq -r '.system_update.status == "safe"' <<<"$unsafe")" "unsafe migration is not offered as a safe update"

cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["x86_64"],"supported_filesystems":["ext4"],"supported_desktop_migrations":["kde-plasma->essential"],"required_packages":["missing-package"]}
JSON
cat > "$FIX/pacman-Qq" <<'PKGS'
essential-de
cosmic-session
linux-mulios
PKGS
cat > "$FIX/pacman-Si" <<'PKGS'
linux-mulios
essential-de
PKGS
intervention="$(run_mupdate "$STABLE_DIR" status --json --online 2>/dev/null)"
assert_eq "requires_intervention" "$(jq -r '.system_update.status' <<<"$intervention")" "missing repository package requires intervention"

# Restore safe fixtures.
cat > "$FIX/profile-release.json" <<JSON
{"schema_version":1,"version":"27.01.01-stable","channel":"stable","min_mupdate":"a1.1.0","desktop":{"id":"essential","min_essential_version":"0.1.0"},"kernel":{"package":"linux-mulios","release":"$uname_release"},"supported_arch":["x86_64"],"supported_filesystems":["ext4"],"supported_desktop_migrations":["kde-plasma->essential"],"required_packages":[]}
JSON
printf 'essential-de\ncosmic-session\nlinux-mulios\nmulios-profiles\nvitrine\n' > "$FIX/pacman-Qq"
printf 'linux-mulios\nessential-de\nessential-desktop\ngit\nbase-devel\n' > "$FIX/pacman-Si"

echo "== Stable and beta source isolation =="
cat > "$FIX/mulios-releases.json" <<'JSON'
[
  {"tag_name":"27.04.01-stable","name":"MuliOS 27.04.01-stable","draft":false,"prerelease":false,"published_at":"2027-04-01T00:00:00Z","html_url":"https://example.invalid/stable","target_commitish":"main"},
  {"tag_name":"27.01.01-beta.2","name":"MuliOS 27.01.01-beta.2","draft":false,"prerelease":true,"published_at":"2027-01-01T00:00:00Z","html_url":"https://example.invalid/beta","target_commitish":"beta"}
]
JSON
BETA_DIR="$(make_env beta 27.01.01-beta.1 beta)"
beta_status="$(run_mupdate "$BETA_DIR" status --json --online 2>/dev/null)"
assert_eq "27.01.01-beta.2" "$(jq -r '.latest_applicable_release' <<<"$beta_status")" "beta host selects beta release"
assert_eq "beta" "$(jq -r '.release_channel' <<<"$beta_status")" "beta channel reported"
assert_eq "27.04.01-stable" "$(jq -r '.latest_mulios_release' <<<"$beta_status")" "latest overall release reported separately"
cat > "$BETA_DIR/os-release" <<'OSR'
ID=mulios
ID_LIKE=arch
VERSION_ID="27.01.01-beta.1"
MULIOS_RELEASE_BRANCH="stable"
OSR
mismatch="$(run_mupdate "$BETA_DIR" status --json --online 2>/dev/null)"
assert_eq "unknown" "$(jq -r '.release_channel' <<<"$mismatch")" "channel mismatch is not treated as beta or stable"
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

echo "== MUpdate self-update =="
SU_DIR="$(make_env selfupdate 26.12.06-stable stable)"
old_mupdate="$WORK/old-mupdate"
sed 's/a1\.1\.0/a1.0.9/g' "$MUPDATE" > "$old_mupdate"
chmod +x "$old_mupdate"
cp -- "$old_mupdate" "$SU_DIR/mupdate"
cat > "$SU_DIR/state/policy-check.json" <<JSON
{"host_version":"26.12.06-stable","installed_mupdate_version":"a1.0.9","result":"supported","checked_at":"2026-12-29T00:00:00Z","unsupported_versions":["26.11.26-beta.6"]}
JSON
set +e
su_output="$(run_mupdate "$SU_DIR" self-update -y 2>&1)"
su_rc=$?
set -e
assert_eq "0" "$su_rc" "self-update succeeds from published release"
assert_eq "a1.1.0" "$(sed -n '5s/^# Version: //p' "$SU_DIR/mupdate")" "self-update replaces installed script"
assert_contains "$su_output" "Installed verified MUpdate a1.1.0" "self-update reports verified install"

MISMATCH_DIR="$(make_env mismatch 26.12.06-stable stable)"
sed -i 's/a1\.1\.0/a1.2.0/' "$FIX/update-releases.json"
cat > "$MISMATCH_DIR/state/policy-check.json" <<JSON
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

echo "== Essential Desktop updates =="
ESS_DIR="$(make_env essential 26.12.06-stable stable)"
cat > "$ESS_DIR/state/policy-check.json" <<JSON
{"host_version":"26.12.06-stable","installed_mupdate_version":"a1.1.0","result":"supported","checked_at":"2026-12-29T00:00:00Z","unsupported_versions":["26.11.26-beta.6"]}
JSON
printf 'essential-de\ncosmic-session\nlinux-mulios\n' > "$FIX/pacman-Qq"
cat > "$FIX/pacman-Qs" <<'PKGS'
essential-de 0.0.9
cosmic-session
linux-mulios
PKGS
ess_check="$(run_mupdate "$ESS_DIR" essential check 2>&1)"
assert_contains "$ess_check" "Essential Desktop available: 0.1.0" "Essential release discovered"
assert_contains "$ess_check" "Update available: yes" "Essential update detected"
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

echo "== Rollback from journal =="
RB_DIR="$(make_env rollback 26.12.06-stable stable)"
mkdir -p "$RB_DIR/state/journals" "$WORK/root/usr/local/bin"
printf 'new content\n' > "$WORK/root/usr/local/bin/example"
printf 'old content\n' > "$WORK/backup.bak"
cat > "$RB_DIR/state/journals/test-journal.json" <<JSON
{
  "schema_version": 1,
  "id": "test-journal",
  "action": "test",
  "status": "complete",
  "started_at": "2026-12-29T00:00:00Z",
  "finished_at": "2026-12-29T00:01:00Z",
  "entries": [
    {"type": "file", "path": "$WORK/root/usr/local/bin/example", "backup": "$WORK/backup.bak", "action": "replace"},
    {"type": "file", "path": "$WORK/root/usr/local/bin/added", "backup": "", "action": "add"}
  ]
}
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
    echo "MUpdate tests failed" >&2
    exit 1
fi
echo "All MUpdate tests passed."
