"""
Central constants for the native MuliOS installer.
"""

import os

APP_NAME = "MuliOS Installer"
DISTRO_NAME = "MuliOS"
VERSION_STRING = "1.0.2"

INSTALLER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRANDING_DIR = os.path.join(INSTALLER_ROOT, "branding")
LOGO_PATH = os.path.join(BRANDING_DIR, "logo.png")

LOG_DIR = "/var/log/mulios"
INSTALL_LOG = os.path.join(LOG_DIR, "install.log")
SETUP_LOG = os.path.join(LOG_DIR, "setup.log")

INSTALL_MOUNTPOINT = "/mnt"
RELEASE_NOTES_URL = "https://github.com/MuliOS-dev"

# Profile names, descriptions, packages, services, and scheduler settings come
# from `mulios-profile preview <profile> --json`; the installer only pins the
# supported order and excludes custom (configured after installation).
SUPPORTED_PROFILES = ("gaming", "code", "ai", "study", "privacy", "casual")

DEFAULT_PROFILE_SLUG = "casual"

# MuliOS installs COSMIC with Essential defaults as its primary desktop.
DESKTOP_ENVIRONMENTS = [
    ("essential", "COSMIC with Essential DE"),
]

# MuliOS installations use GRUB.
BOOTLOADERS = [
    "grub",
]

FILESYSTEMS = [
    "ext4",
    "btrfs",
    "xfs",
]
