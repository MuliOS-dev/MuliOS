#!/usr/bin/env bash
# Build the MuliOS local packages (aluminium, essential-de, niri-mulios,
# vitrine) from source and put the archives in the MuliOS package repository
# directory.
#
# Environment variables:
#   MULIOS_ALUMINIUM_SRC     Aluminium checkout (default: $ROOT/../aluminium)
#   MULIOS_ESSENTIAL_DE_SRC  Essential-DE checkout (default: $ROOT/../essential-de)
#   MULIOS_NIRI_SRC          Patched niri v26.04 checkout
#                            (default: $ROOT/../aluminium/.work/niri)
#   MULIOS_VITRINE_SRC       Vitrine checkout (default: $ROOT/../Vitrine)
#   MULIOS_PACKAGES_OUT      Output directory (default: $ROOT/profile/packages)
#   MULIOS_BUILD_USER        Non-root user used for makepkg when run as root
#                            (default: muliosbuild)
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

ALUMINIUM_SRC="${MULIOS_ALUMINIUM_SRC:-$ROOT/../aluminium}"
ESSENTIAL_SRC="${MULIOS_ESSENTIAL_DE_SRC:-$ROOT/../essential-de}"
NIRI_SRC="${MULIOS_NIRI_SRC:-$ROOT/../aluminium/.work/niri}"
VITRINE_SRC="${MULIOS_VITRINE_SRC:-$ROOT/../Vitrine}"
OUT_DIR="${MULIOS_PACKAGES_OUT:-$ROOT/profile/packages}"
BUILD_USER="${MULIOS_BUILD_USER:-muliosbuild}"

die() {
    echo "[ERROR]: $*" >&2
    exit 1
}

for source_dir in "$ALUMINIUM_SRC" "$ESSENTIAL_SRC" "$NIRI_SRC" "$VITRINE_SRC"; do
    [[ -f "$source_dir/Cargo.toml" ]] ||
        die "missing Cargo source checkout: $source_dir"
done
[[ -f "$ROOT/packaging/aluminium/PKGBUILD" ]] ||
    die "missing packaging/aluminium/PKGBUILD"
[[ -f "$ROOT/packaging/essential-de/PKGBUILD" ]] ||
    die "missing packaging/essential-de/PKGBUILD"
[[ -f "$ROOT/packaging/niri-mulios/PKGBUILD" ]] ||
    die "missing packaging/niri-mulios/PKGBUILD"
[[ -f "$ROOT/packaging/vitrine/PKGBUILD" ]] ||
    die "missing packaging/vitrine/PKGBUILD"

mkdir -p "$OUT_DIR"

copy_source() {
    local source="$1" destination="$2" kind="$3"
    rm -rf "$destination"
    mkdir -p "$destination"
    case "$kind" in
        aluminium)
            tar -C "$source" --exclude=./target --exclude=./.git --exclude=./.work \
                --exclude=./docs/evidence -cf - . | tar -C "$destination" -xf -
            ;;
        essential-de)
            tar -C "$source" --exclude=./target --exclude=./.git -cf - . |
                tar -C "$destination" -xf -
            ;;
        niri)
            tar -C "$source" --exclude=./target --exclude=./.git --exclude=./.github \
                -cf - . | tar -C "$destination" -xf -
            ;;
        vitrine)
            tar -C "$source" --exclude=./target --exclude=./.git --exclude=./.work \
                -cf - . | tar -C "$destination" -xf -
            ;;
    esac
}

build_packages() {
    local source_root="$1" package_root="$2" cargo_home="$3" run_as="$4"
    local out_stage="$5"

    mkdir -p "$source_root" "$package_root" "$out_stage"
    copy_source "$ALUMINIUM_SRC" "$source_root/aluminium" aluminium
    copy_source "$ESSENTIAL_SRC" "$source_root/essential-de" essential-de
    copy_source "$NIRI_SRC" "$source_root/niri" niri
    copy_source "$VITRINE_SRC" "$source_root/Vitrine" vitrine

    for package in aluminium essential-de niri-mulios vitrine; do
        rm -rf "$package_root/$package"
        mkdir -p "$package_root/$package"
        install -m644 "$ROOT/packaging/$package/PKGBUILD" "$package_root/$package/PKGBUILD"
    done

    if [[ "$run_as" == root ]]; then
        chown -R "$BUILD_USER:$BUILD_USER" "$source_root" "$package_root" "$out_stage" "$cargo_home"
    fi

    local package directory
    for package in aluminium essential-de niri-mulios vitrine; do
        directory="$package_root/$package"
        echo "==> Building $package"
        rm -f "$directory"/*.pkg.tar.* "$directory"/*.pkg.tar.*.sig
        if [[ "$run_as" == root ]]; then
            runuser -u "$BUILD_USER" -- env \
                PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
                HOME="/home/$BUILD_USER" \
                CARGO_HOME="$cargo_home" \
                RUSTUP_HOME="/home/$BUILD_USER/.rustup" \
                MULIOS_ALUMINIUM_SRC="$source_root/aluminium" \
                MULIOS_ESSENTIAL_DE_SRC="$source_root/essential-de" \
                MULIOS_NIRI_SRC="$source_root/niri" \
                MULIOS_VITRINE_SRC="$source_root/Vitrine" \
                bash -c 'cd "$1" && shift && exec makepkg --force --nodeps --noconfirm' \
                _ "$directory"
        else
            (
                cd "$directory"
                env \
                    CARGO_HOME="$cargo_home" \
                    MULIOS_ALUMINIUM_SRC="$source_root/aluminium" \
                    MULIOS_ESSENTIAL_DE_SRC="$source_root/essential-de" \
                    MULIOS_NIRI_SRC="$source_root/niri" \
                    MULIOS_VITRINE_SRC="$source_root/Vitrine" \
                    makepkg --force --nodeps --noconfirm
            )
        fi
        local built=()
        while IFS= read -r -d '' archive; do
            built+=("$archive")
        done < <(find "$directory" -maxdepth 1 -type f -name '*.pkg.tar.*' ! -name '*.sig' ! -name '*-debug-*.pkg.tar.*' -print0)
        [[ "${#built[@]}" -gt 0 ]] || die "makepkg produced no package for $package"
        for archive in "${built[@]}"; do
            cp -f "$archive" "$out_stage/"
        done
    done
}

if [[ "$EUID" -eq 0 ]]; then
    id "$BUILD_USER" >/dev/null 2>&1 ||
        die "build user $BUILD_USER not found; create it or set MULIOS_BUILD_USER"
    work="/home/$BUILD_USER/phase7-package-build"
    cargo_home="/home/$BUILD_USER/.cargo"
    if [[ ! -d "$cargo_home/registry" && -d /root/.cargo/registry ]]; then
        mkdir -p "$cargo_home"
        cp -a /root/.cargo/. "$cargo_home/"
        chown -R "$BUILD_USER:$BUILD_USER" "$cargo_home"
    fi
    rustup_home="/home/$BUILD_USER/.rustup"
    if [[ ! -d "$rustup_home/toolchains" && -d /root/.rustup/toolchains ]]; then
        mkdir -p "$rustup_home"
        cp -a /root/.rustup/. "$rustup_home/"
        chown -R "$BUILD_USER:$BUILD_USER" "$rustup_home"
    fi
    rm -rf "$work"
    mkdir -p "$work"
    chown "$BUILD_USER:$BUILD_USER" "$work"
    build_packages "$work/src" "$work/pkgbuilds" "$cargo_home" root "$work/out"
    cp -f "$work"/out/*.pkg.tar.zst "$OUT_DIR/"
else
    work="$(mktemp -d "${TMPDIR:-/tmp}/mulios-package-build.XXXXXX")"
    trap 'rm -rf "$work"' EXIT
    build_packages "$work/src" "$work/pkgbuilds" "${CARGO_HOME:-$HOME/.cargo}" user "$work/out"
    cp -f "$work"/out/*.pkg.tar.zst "$OUT_DIR/"
fi

echo "==> Built packages in $OUT_DIR"
ls -lh "$OUT_DIR"/*.pkg.tar.zst

if [[ "$(cd -- "$OUT_DIR" && pwd)" == "$(cd -- "$ROOT/profile/packages" 2>/dev/null && pwd || echo "$ROOT/profile/packages")" ]]; then
    if [[ -x "$ROOT/scripts/refresh-local-repo.sh" ]]; then
        echo "==> Refreshing local package repository"
        ( cd "$ROOT" && bash ./scripts/refresh-local-repo.sh "$OUT_DIR" )
    else
        echo "[WARN]: refresh-local-repo.sh not executable; run it manually." >&2
    fi
fi
