#!/usr/bin/env bash
# shellcheck disable=SC2034

# MuliOS Version
version="$(cat version)"

iso_name="MuliOS"
iso_label="MULIOS_${version}"
iso_publisher="MuliOS Project"
iso_application="MuliOS Arch Linux"
iso_version="${version}"

install_dir="arch"

buildmodes=('iso')

bootmodes=(
  'bios.syslinux'
  'uefi.grub'
)

pacman_conf="pacman.conf"

airootfs_image_type="squashfs"

airootfs_image_tool_options=(
  '-comp' 'xz'
  '-Xbcj' 'x86'
  '-b' '1M'
  '-Xdict-size' '100%'
  '-processors' '12'
)

bootstrap_tarball_compression=(
  'zstd'
  '-c'
  '-T0'
  '--auto-threads=logical'
  '--long'
  '-19'
)

file_permissions=(
  ["/etc/shadow"]="0:0:0400"
  ["/etc/sudoers.d/mulios-installer"]="0:0:0440"

  ["/usr/local/bin/mupdate"]="0:0:0755"
  ["/usr/local/bin/livecd-sound"]="0:0:0755"
  ["/usr/local/bin/mulios-installer"]="0:0:0755"
  ["/usr/local/bin/mulios-taskmanager"]="0:0:0755"
  ["/usr/bin/mulios-taskmanager"]="0:0:0755"
  ["/usr/local/bin/mulios-credits"]="0:0:0755"
  ["/usr/local/bin/mulios-session"]="0:0:0755"
  ["/usr/local/bin/essential-session"]="0:0:0755"
  ["/etc/polkit-1/rules.d/50-mulios-power.rules"]="0:0:0644"
  ["/usr/local/bin/mulios-polkit-agent"]="0:0:0755"
  ["/usr/local/bin/mulios-logout"]="0:0:0755"
  ["/usr/local/bin/mulios-first-pacman-sync"]="0:0:0755"
  ["/etc/NetworkManager/dispatcher.d/90-mulios-first-sync"]="0:0:0755"
  ["/usr/share/backgrounds/mulios"]="0:0:0755"
)
