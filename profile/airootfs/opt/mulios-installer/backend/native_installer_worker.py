from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import traceback
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Signal

try:
    from backend import disk_plan
except ImportError:  # pragma: no cover
    import disk_plan  # type: ignore


LOG_PATH = Path("/var/log/mulios/install.log")
TARGET = Path("/mnt")
SWAP_SIZE = "4G"

GREETER_CONFIG_TOML = (
    "[terminal]\n"
    "vt = \"1\"\n"
    "\n"
    "[general]\n"
    "service = \"login\"\n"
    "\n"
    "[default_session]\n"
    "command = \"cosmic-greeter-start\"\n"
    "user = \"cosmic-greeter\"\n"
)
DEFAULT_KERNEL_CMDLINE = (
    "quiet splash loglevel=3 systemd.show_status=false "
    "rd.udev.log_level=3 vt.global_cursor_default=0"
)
PLYMOUTH_CONFIG = (
    "[Daemon]\n"
    "Theme=mulios\n"
    "ShowDelay=0\n"
    "DeviceTimeout=8\n"
)
PLYMOUTH_THEME_FILE = (
    "[Plymouth Theme]\n"
    "Name=MuliOS\n"
    "Description=MuliOS Bootsplash\n"
    "ModuleName=script\n"
    "\n"
    "[script]\n"
    "ImageDir=/usr/share/plymouth/themes/mulios\n"
    "ScriptFile=/usr/share/plymouth/themes/mulios/mulios.script\n"
)
PLYMOUTH_SCRIPT = (
    "Window.SetBackgroundTopColor(0, 0, 0);\n"
    "Window.SetBackgroundBottomColor(0, 0, 0);\n"
    "\n"
    "logo.image = Image(\"logo.png\");\n"
    "logo.sprite = Sprite(logo.image);\n"
    "\n"
    "for (i = 1; i <= 36; i++) {\n"
    "    if (i < 10) {\n"
    "        name = \"throbber-000\" + i + \".png\";\n"
    "    } else {\n"
    "        name = \"throbber-00\" + i + \".png\";\n"
    "    }\n"
    "    spinner_images[i - 1] = Image(name);\n"
    "}\n"
    "spinner.sprite = Sprite();\n"
    "spinner_index = 0;\n"
    "refresh_count = 0;\n"
    "\n"
    "fun refresh_callback () {\n"
    "    logo.sprite.SetX(Window.GetWidth() / 2 - logo.image.GetWidth() / 2);\n"
    "    logo.sprite.SetY(Window.GetHeight() / 2 - logo.image.GetHeight() / 2);\n"
    "    logo.sprite.SetOpacity(1);\n"
    "\n"
    "    spinner.sprite.SetImage(spinner_images[spinner_index]);\n"
    "    spinner.sprite.SetX(Window.GetWidth() / 2 - spinner_images[spinner_index].GetWidth() / 2);\n"
    "    spinner.sprite.SetY(Window.GetHeight() / 2 + logo.image.GetHeight() / 2 + 32);\n"
    "    spinner.sprite.SetOpacity(1);\n"
    "\n"
    "    refresh_count = refresh_count + 1;\n"
    "    if (refresh_count >= 2) {\n"
    "        refresh_count = 0;\n"
    "        spinner_index = spinner_index + 1;\n"
    "        if (spinner_index >= 36) {\n"
    "            spinner_index = 0;\n"
    "        }\n"
    "    }\n"
    "}\n"
    "\n"
    "Plymouth.SetRefreshFunction(refresh_callback);\n"
    "refresh_callback();\n"
)
BOOT_ENTRY_RE = re.compile(r"^Boot([0-9A-Fa-f]{4})\*?\s*(.*)$")


def parse_efibootmgr_output(
    output: str,
) -> tuple[list[dict[str, str]], list[str]]:
    """Parse `efibootmgr -v` entries and the current BootOrder.

    Pure helper so the boot-order logic can be unit-tested without firmware.
    """
    entries: list[dict[str, str]] = []
    boot_order: list[str] = []
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        order_match = re.match(r"^BootOrder:\s*(.*)$", line)
        if order_match:
            boot_order = [
                value.upper()
                for value in re.split(r"[,\s]+", order_match.group(1))
                if re.fullmatch(r"[0-9A-Fa-f]{4}", value)
            ]
            continue
        entry_match = BOOT_ENTRY_RE.match(line)
        if entry_match:
            number = entry_match.group(1).upper()
            rest = entry_match.group(2)
            # `efibootmgr -v` separates the label from the device path with a
            # tab. Non-verbose output has no device path.
            label = rest.split("\t", 1)[0].strip()
            entries.append({"number": number, "label": label, "line": line})
    return entries, boot_order


def plan_mulios_boot_order(
    efibootmgr_output: str,
    preferred: str | None = None,
) -> tuple[str | None, list[str]]:
    """Return the MuliOS boot number and a BootOrder with it first.

    Existing non-MuliOS entries keep their relative order. `preferred` lets a
    caller pin the number that was just created when several stale MuliOS
    entries exist.
    """
    entries, current_order = parse_efibootmgr_output(efibootmgr_output)
    numbers = [entry["number"] for entry in entries]
    muli_entries = [entry for entry in entries if entry["label"].strip() == "MuliOS"]
    if not muli_entries:
        muli_entries = [
            entry for entry in entries if entry["label"].strip().startswith("MuliOS")
        ]
    target: str | None = None
    if preferred and preferred.upper() in numbers:
        target = preferred.upper()
    elif muli_entries:
        target = next(
            (
                entry["number"]
                for entry in muli_entries
                if entry["number"] in current_order
            ),
            muli_entries[0]["number"],
        )
    order: list[str] = []
    if target:
        order.append(target)
    for number in current_order:
        if number in numbers and number not in order:
            order.append(number)
    for number in numbers:
        if number not in order:
            order.append(number)
    return target, order


def driver_packages_for_lspci(lspci_text: str) -> list[str]:
    """Map detected PCI hardware to Arch driver/firmware packages.

    Pure helper so the mapping can be tested without touching the host.
    """
    packages: list[str] = []

    def add(name: str) -> None:
        if name not in packages:
            packages.append(name)

    for raw_line in (lspci_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()
        is_display = any(
            token in lower
            for token in (
                "vga compatible controller",
                "3d controller",
                "display controller",
            )
        )
        is_wireless = any(
            token in lower
            for token in ("network controller", "wireless", "wi-fi", "802.11")
        )
        is_audio = "audio device" in lower or "multimedia audio controller" in lower

        if is_display and ("[8086:" in line or "intel" in lower):
            add("vulkan-intel")
            add("intel-media-driver")
            add("libva-intel-driver")
        if is_display and ("[1002:" in line or "advanced micro devices" in lower or "amd/ati" in lower):
            add("vulkan-radeon")
        if is_display and ("[10de:" in line or "nvidia" in lower):
            add("nvidia-open-dkms")
            add("nvidia-utils")
        if is_wireless and ("[14e4:" in line or "broadcom" in lower):
            add("broadcom-wl-dkms")
        if is_audio:
            add("alsa-ucm-conf")
            add("sof-firmware")
    return packages


class InstallError(RuntimeError):
    pass


class InstallWorker(QThread):
    progress = Signal(int)
    log_line = Signal(str)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(self, state: dict, parent=None):
        super().__init__(parent)

        self.state = dict(state)
        self.target = TARGET

        self.mapped_root = None
        self.mounts_active = False
        self.pacman_synced = False
        self.network_available = False
        self.selected_disk = None
        self.boot_partition = None
        self.root_partition = None
        self.root_device = None
        self.esp_shared = False
        self.kernel_package = "linux-mulios"
        self.kernel_release = None
        self.kernel_image_name = None
        self._profile_preview_cache = {}
        self.install_started_at = None
        self.install_finished_at = None

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def initialize_log(self):
        try:
            LOG_PATH.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            with LOG_PATH.open(
                "a",
                encoding="utf-8",
            ) as f:
                f.write("\n")
                f.write("=" * 80 + "\n")
                f.write("MuliOS Native Installer\n")
                f.write("=" * 80 + "\n")
                f.write(f"PID: {os.getpid()}\n")
                f.write(f"UID: {os.geteuid()}\n")
                f.write("=" * 80 + "\n")
                f.flush()

            return True

        except Exception as exc:
            message = (
                "CRITICAL: Could not initialize installer log: "
                f"{type(exc).__name__}: {exc}"
            )

            try:
                self.log_line.emit(message)
            except Exception:
                pass

            raise InstallError(message) from exc

    def log(self, message: str, *, visible=True):
        message = str(message)

        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(message + "\n")
                f.flush()

        except Exception as exc:
            try:
                self.log_line.emit(
                    f"LOGGING ERROR: {exc}"
                )
            except Exception:
                pass

        try:
            if visible:
                self.log_line.emit(message)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Command execution
    # ------------------------------------------------------------------

    def run_command(
        self,
        command,
        *,
        check=True,
        input_text=None,
        env=None,
        progress_range=None,
    ):
        command = [str(x) for x in command]

        display_command = " ".join(
            shlex.quote(x)
            for x in command
        )

        self.log(f"$ {display_command}", visible=False)

        try:
            process = subprocess.Popen(
                command,
                stdin=(
                    subprocess.PIPE
                    if input_text is not None
                    else None
                ),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
            )

        except Exception as exc:
            self.log(
                f"FAILED TO START COMMAND: {display_command}"
            )
            self.log(
                f"Exception: {type(exc).__name__}: {exc}"
            )
            if isinstance(exc, FileNotFoundError):
                raise InstallError(
                    f"Required program is not installed: {command[0]}"
                ) from exc
            if isinstance(exc, PermissionError):
                raise InstallError(
                    f"Required program is not executable: {command[0]}"
                ) from exc
            raise InstallError(
                f"Could not start command: {display_command}: {exc}"
            ) from exc

        if input_text is not None and process.stdin is not None:
            try:
                process.stdin.write(input_text)
                process.stdin.close()
            except Exception as exc:
                self.log(
                    f"WARNING: Could not write command input: {exc}"
                )
                try:
                    process.stdin.close()
                except Exception:
                    pass

        output = []

        try:
            if process.stdout is not None:
                for line in process.stdout:
                    line = line.rstrip("\n")
                    output.append(line)

                    # Keep command output in the full log, but never flood
                    # the active installer view with rsync/pacman byte
                    # counters, transfer rates, or per-file status.
                    self.log(line, visible=False)

                    if progress_range is not None:
                        matches = re.findall(
                            r"(?<!\d)([\d,]+)\s+(\d{1,3})%(?:\s|$)",
                            line,
                        )
                        if matches:
                            percent = min(
                                100,
                                int(matches[-1][1]),
                            )
                            start, end = progress_range
                            value = int(
                                start +
                                ((end - start) * percent / 100.0)
                            )
                            self.progress.emit(value)

        except Exception as exc:
            self.log(
                f"ERROR while reading command output: "
                f"{type(exc).__name__}: {exc}"
            )

        process.wait()

        self.log(
            f"[exit code: {process.returncode}]",
            visible=False,
        )

        result = "\n".join(output)

        if check and process.returncode != 0:
            self.log(
                f"COMMAND FAILED: {display_command}"
            )

            raise InstallError(
                "Command failed with exit code "
                f"{process.returncode}: "
                f"{display_command}"
            )

        return result

    def chroot(
        self,
        command,
        *,
        check=True,
        input_text=None,
    ):
        return self.run_command(
            [
                "arch-chroot",
                str(self.target),
                *command,
            ],
            check=check,
            input_text=input_text,
        )

    # ------------------------------------------------------------------
    # Basic validation
    # ------------------------------------------------------------------

    def require_root(self):
        if os.geteuid() != 0:
            raise InstallError(
                "The installer must run as root."
            )

    def is_uefi(self):
        return Path(
            "/sys/firmware/efi"
        ).exists()

    def disk(self) -> str:
        disk = str(
            self.state.get("disk", "")
        ).strip()

        if not disk.startswith("/dev/"):
            raise InstallError(
                f"Invalid installation disk: {disk}"
            )

        forbidden = {
            "/dev",
            "/dev/null",
            "/dev/zero",
            "/dev/random",
            "/dev/urandom",
        }

        if disk in forbidden:
            raise InstallError(
                f"Invalid installation disk: {disk}"
            )

        if not os.path.exists(disk):
            raise InstallError(
                f"Installation disk does not exist: {disk}"
            )

        result = subprocess.run(
            [
                "lsblk",
                "-dn",
                "-o",
                "TYPE",
                disk,
            ],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            raise InstallError(
                f"Could not inspect installation disk: {disk}"
            )

        if result.stdout.strip() != "disk":
            raise InstallError(
                f"Selected device is not a whole disk: {disk}"
            )

        self.selected_disk = disk

        self.check_live_media(disk)

        # Never allow a disk with active mountpoints to be erased.
        # This protects against accidentally selecting the live system,
        # WSL storage, or another disk currently in use.
        mounted_result = subprocess.run(
            [
                "lsblk",
                "-nrpo",
                "NAME,MOUNTPOINTS",
                disk,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        if mounted_result.returncode != 0:
            raise InstallError(
                f"Could not inspect mountpoints on installation disk: {disk}"
            )

        mounted_paths = []

        for line in mounted_result.stdout.splitlines():
            parts = line.split(None, 1)

            if len(parts) != 2:
                continue

            mountpoint = parts[1].strip()

            if mountpoint and mountpoint != "-":
                mounted_paths.append(
                    mountpoint
                )

        if mounted_paths and self.install_mode() != "alongside":
            raise InstallError(
                "The selected disk has mounted filesystems and "
                "cannot be erased: " +
                ", ".join(mounted_paths)
            )
        if mounted_paths:
            self.log(
                "Existing mounted partitions will be left untouched: "
                + ", ".join(mounted_paths)
            )

        # Require enough space for the 1 GiB EFI partition,
        # the MuliOS installation, swap, and normal system data.
        size_result = subprocess.run(
            [
                "blockdev",
                "--getsize64",
                disk,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        if size_result.returncode != 0:
            raise InstallError(
                f"Could not determine installation disk size: {disk}"
            )

        try:
            disk_size = int(
                size_result.stdout.strip()
            )
        except ValueError:
            raise InstallError(
                f"Could not parse installation disk size: {disk}"
            )

        minimum_size = 20 * 1024 * 1024 * 1024

        if disk_size < minimum_size:
            raise InstallError(
                "The selected disk is too small. "
                "MuliOS requires at least 20 GiB."
            )

        self.log(
            f"Installation disk size: "
            f"{disk_size / (1024 ** 3):.1f} GiB"
        )

        return disk

    def check_live_media(self, disk: str):
        disk_real = os.path.realpath(disk)

        if not disk_real.startswith("/dev/"):
            raise InstallError(
                f"Could not resolve installation disk: {disk}"
            )

        # Never allow the device containing the running live root
        # filesystem to be erased.
        live_mounts = [
            "/run/archiso/airootfs",
            "/run/live/airootfs",
        ]

        for mountpoint in live_mounts:
            try:
                result = subprocess.run(
                    [
                        "findmnt",
                        "-n",
                        "-o",
                        "SOURCE",
                        "--target",
                        mountpoint,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                continue

            source = result.stdout.strip()

            if not source:
                continue

            source_real = os.path.realpath(source)

            if source_real == disk_real:
                raise InstallError(
                    "The selected disk contains the running "
                    "MuliOS live media and cannot be erased."
                )

            parent_result = subprocess.run(
                [
                    "lsblk",
                    "-nrpo",
                    "PKNAME",
                    source_real,
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            parent = parent_result.stdout.strip()

            if parent:
                parent_real = os.path.realpath(
                    "/dev/" + parent
                )

                if parent_real == disk_real:
                    raise InstallError(
                        "The selected disk contains the running "
                        "MuliOS live media and cannot be erased."
                    )

        # Also inspect every child device of the selected disk.
        result = subprocess.run(
            [
                "lsblk",
                "-nrpo",
                "NAME,MOUNTPOINT",
                disk,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        if result.returncode != 0:
            raise InstallError(
                f"Could not inspect selected disk: {disk}"
            )

        for line in result.stdout.splitlines():
            parts = line.split(None, 1)

            if len(parts) != 2:
                continue

            mountpoint = parts[1].strip()

            if mountpoint.startswith("/run/archiso"):
                raise InstallError(
                    "The selected disk contains the running "
                    "MuliOS live media and cannot be erased."
                )

            if mountpoint.startswith("/run/live"):
                raise InstallError(
                    "The selected disk contains the running "
                    "live media and cannot be erased."
                )

    def partition_names(self, disk: str):
        if (
            "nvme" in disk
            or "mmcblk" in disk
            or "loop" in disk
        ):
            return (
                disk + "p1",
                disk + "p2",
            )

        return (
            disk + "1",
            disk + "2",
        )

    def install_mode(self) -> str:
        mode = str(self.state.get("install_mode", "erase")).strip().lower()
        if mode not in {"erase", "alongside"}:
            raise InstallError(f"Unsupported install mode: {mode}")
        return mode

    # ------------------------------------------------------------------
    # Disk preparation
    # ------------------------------------------------------------------

    def read_disk_layout(self, disk: str) -> dict:
        lsblk_result = subprocess.run(
            [
                "lsblk",
                "-J",
                "-b",
                "-o",
                "NAME,PATH,SIZE,TYPE,FSTYPE,PARTTYPE,PARTTYPENAME,PARTLABEL,LABEL,MOUNTPOINTS",
                disk,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        parted_result = subprocess.run(
            ["parted", "-s", "-m", disk, "unit", "B", "print", "free"],
            capture_output=True,
            text=True,
            check=False,
        )
        if lsblk_result.returncode != 0 or not lsblk_result.stdout.strip():
            raise InstallError(f"Could not read disk layout for {disk}.")
        return disk_plan.layout_from_commands(
            disk,
            lsblk_result.stdout,
            parted_result.stdout if parted_result.returncode == 0 else "",
        )

    def partition_disk_alongside(self):
        disk = self.disk()
        layout = self.read_disk_layout(disk)
        plan = disk_plan.plan_alongside_install(layout)
        if not plan.get("ok"):
            raise InstallError(plan.get("error", "Dual-boot layout is not possible."))

        esp = plan["esp"]["path"]
        existing_paths = [item["path"] for item in layout.get("partitions", [])]
        self.boot_partition = esp
        self.esp_shared = True

        self.log(
            f"Dual-boot mode: keeping {len(existing_paths)} existing partition(s) "
            f"and reusing EFI System Partition {esp}."
        )
        self.log(
            f"Creating MuliOS root partition in unallocated space: "
            f"{plan['root_start']}..{plan['root_end']} bytes "
            f"({plan['root_size'] / (1024 ** 3):.1f} GiB)."
        )
        self.progress.emit(4)

        start = str(plan["root_start"])
        end = str(plan["root_end"])
        try:
            self.run_command(
                [
                    "parted",
                    "-s",
                    "-a",
                    "none",
                    disk,
                    "unit",
                    "B",
                    "mkpart",
                    "MuliOS Root",
                    f"{start}B",
                    f"{end}B",
                ]
            )
        except InstallError:
            # Fallback for disks where parted's byte syntax is rejected.
            sector_size = 512
            size_result = subprocess.run(
                ["blockdev", "--getss", disk],
                capture_output=True,
                text=True,
                check=False,
            )
            if size_result.returncode == 0 and size_result.stdout.strip().isdigit():
                sector_size = int(size_result.stdout.strip())
            start_sector = (int(start) + sector_size - 1) // sector_size
            end_sector = int(end) // sector_size
            size_sectors = max(0, end_sector - start_sector)
            if size_sectors <= 0:
                raise
            script = (
                f"start={start_sector}, size={size_sectors}, "
                'type=linux, name="MuliOS Root"\n'
            )
            self.run_command(
                ["sfdisk", "--append", "--no-reread", disk],
                input_text=script,
            )

        self.run_command(["partprobe", disk], check=False)
        self.run_command(["udevadm", "settle"])

        new_layout = self.read_disk_layout(disk)
        new_partitions = [
            item
            for item in new_layout.get("partitions", [])
            if item["path"] not in existing_paths
        ]
        if not new_partitions:
            raise InstallError(
                "The new MuliOS root partition was not created in the free space."
            )
        root = new_partitions[-1]["path"]
        self.root_partition = root
        self.root_device = root
        self.log(f"Existing EFI System Partition: {esp}")
        self.log(f"New MuliOS root partition: {root}")
        self.progress.emit(8)
        return esp, root

    def partition_disk(self):
        if self.install_mode() == "alongside":
            return self.partition_disk_alongside()
        return self.partition_disk_erase()

    def unmount_disk_partitions(
        self,
        disk: str,
    ):
        result = subprocess.run(
            [
                "lsblk",
                "-nrpo",
                "NAME,TYPE",
                disk,
            ],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            return

        devices = []

        for line in result.stdout.splitlines():
            parts = line.split()

            if len(parts) < 2:
                continue

            name, device_type = parts[0], parts[1]

            if (
                device_type == "part"
                and name != disk
            ):
                devices.append(name)

        for device in reversed(devices):
            self.run_command(
                [
                    "umount",
                    "-R",
                    device,
                ],
                check=False,
            )

    def partition_disk_erase(self):
        disk = self.disk()

        boot, root = self.partition_names(
            disk
        )

        self.boot_partition = boot
        self.root_partition = root

        self.log(
            f"Preparing installation disk: {disk}"
        )

        self.progress.emit(4)

        self.run_command(
            ["swapoff", "-a"],
            check=False,
        )

        self.log(
            "Unmounting existing partitions..."
        )

        self.unmount_disk_partitions(
            disk
        )

        self.log(
            "Removing existing filesystem signatures..."
        )

        self.run_command(
            [
                "wipefs",
                "--all",
                "--force",
                disk,
            ]
        )

        self.log(
            "Creating GPT partition table..."
        )

        sfdisk_script = (
            "label: gpt\n"
            "size=1G, type=uefi, name=\"MuliOS EFI\"\n"
            "type=linux, name=\"MuliOS Root\"\n"
        )

        self.run_command(
            [
                "sfdisk",
                "--wipe",
                "always",
                disk,
            ],
            input_text=sfdisk_script,
        )

        self.run_command(
            [
                "partprobe",
                disk,
            ],
            check=False,
        )

        self.run_command(
            [
                "udevadm",
                "settle",
            ]
        )

        if not os.path.exists(boot):
            raise InstallError(
                f"EFI partition was not created: {boot}"
            )

        if not os.path.exists(root):
            raise InstallError(
                f"Root partition was not created: {root}"
            )

        self.log(
            f"EFI partition: {boot}"
        )

        self.log(
            f"Root partition: {root}"
        )

        self.progress.emit(8)

        return boot, root

    # ------------------------------------------------------------------
    # Encryption
    # ------------------------------------------------------------------

    def encryption_enabled(self) -> bool:
        return bool(
            self.state.get(
                "encrypt_disk",
                False,
            )
        )

    def prepare_encryption(
        self,
        root: str,
    ) -> str:
        if not self.encryption_enabled():
            self.root_device = root
            return root

        password = str(
            self.state.get(
                "encryption_password",
                "",
            )
        )

        if len(password) < 4:
            raise InstallError(
                "Disk encryption is enabled but "
                "the encryption password is invalid."
            )

        self.log(
            "Installing cryptsetup support..."
        )

        self.log(
            "Formatting root partition as LUKS2..."
        )

        self.run_command(
            [
                "cryptsetup",
                "luksFormat",
                "--type",
                "luks2",
                "--batch-mode",
                "--key-file=-",
                root,
            ],
            input_text=password + "\n",
        )

        self.log(
            "Opening encrypted root volume..."
        )

        self.run_command(
            [
                "cryptsetup",
                "open",
                "--key-file=-",
                root,
                "mulios-root",
            ],
            input_text=password + "\n",
        )

        mapped = Path(
            "/dev/mapper/mulios-root"
        )

        if not mapped.exists():
            raise InstallError(
                "Failed to open LUKS root volume."
            )

        self.mapped_root = str(mapped)
        self.root_device = str(mapped)

        self.log(
            "LUKS root volume opened."
        )

        return str(mapped)

    def close_encryption(self):
        if self.mapped_root is None:
            return

        self.run_command(
            [
                "cryptsetup",
                "close",
                "mulios-root",
            ],
            check=False,
        )

        self.mapped_root = None

    # ------------------------------------------------------------------
    # Filesystems
    # ------------------------------------------------------------------

    def format_filesystems(
        self,
        boot: str,
        root: str,
        mapped_root=None,
    ):
        filesystem = str(
            self.state.get(
                "filesystem",
                "ext4",
            )
        ).lower()

        filesystem_root = (
            mapped_root or root
        )

        if not os.path.exists(boot):
            raise InstallError(
                f"EFI partition does not exist: {boot}"
            )

        if not os.path.exists(root):
            raise InstallError(
                f"Root partition does not exist: {root}"
            )

        if filesystem_root != root and not os.path.exists(
            filesystem_root
        ):
            raise InstallError(
                "Encrypted root device does not exist: "
                f"{filesystem_root}"
            )

        if filesystem not in {
            "ext4",
            "btrfs",
            "xfs",
        }:
            raise InstallError(
                f"Unsupported filesystem: {filesystem}"
            )

        if self.install_mode() == "alongside":
            self.log(
                f"Keeping existing EFI System Partition {boot} (shared with other systems)."
            )
        else:
            self.log(
                "Formatting EFI system partition..."
            )

            self.run_command(
                [
                    "mkfs.fat",
                    "-F",
                    "32",
                    "-n",
                    "MULIOS_EFI",
                    boot,
                ]
            )

        self.log(
            f"Formatting root filesystem as {filesystem}..."
        )

        if filesystem == "ext4":
            self.run_command(
                [
                    "mkfs.ext4",
                    "-F",
                    "-L",
                    "MULIOS_ROOT",
                    filesystem_root,
                ]
            )

        elif filesystem == "btrfs":
            self.run_command(
                [
                    "mkfs.btrfs",
                    "-f",
                    "-L",
                    "MULIOS_ROOT",
                    filesystem_root,
                ]
            )

        elif filesystem == "xfs":
            self.run_command(
                [
                    "mkfs.xfs",
                    "-f",
                    "-L",
                    "MULIOS_ROOT",
                    filesystem_root,
                ]
            )

        self.progress.emit(14)

    # ------------------------------------------------------------------
    # Filesystem mounting
    # ------------------------------------------------------------------

    def mount_filesystems(
        self,
        boot: str,
        root: str,
        mapped_root=None,
    ):
        filesystem_root = (
            mapped_root or root
        )

        self.target.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.log(
            "Mounting root filesystem..."
        )

        self.run_command(
            [
                "mount",
                filesystem_root,
                str(self.target),
            ]
        )

        # Root is mounted even if the EFI mount fails afterwards.
        # Mark cleanup as active immediately so failures cannot leave
        # /mnt mounted.
        self.mounts_active = True

        boot_mount = (
            self.target / "boot"
        )

        boot_mount.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.log(
            "Mounting EFI system partition..."
        )

        self.run_command(
            [
                "mount",
                boot,
                str(boot_mount),
            ]
        )

        self.progress.emit(20)

    # ------------------------------------------------------------------
    # Live system copying
    # ------------------------------------------------------------------

    def find_live_source(self) -> Path:
        candidates = [
            Path(
                "/run/archiso/airootfs"
            ),
            Path(
                "/run/live/airootfs"
            ),
        ]

        for candidate in candidates:
            if candidate.is_dir():
                return candidate

        raise InstallError(
            "Could not locate the MuliOS live filesystem. "
            "Expected /run/archiso/airootfs."
        )

    def copy_system(self):
        source = self.find_live_source()

        self.log(
            f"Copying MuliOS live system from {source}..."
        )

        excluded = [
            "--exclude=/dev/*",
            "--exclude=/proc/*",
            "--exclude=/sys/*",
            "--exclude=/run/*",
            "--exclude=/tmp/*",
            "--exclude=/mnt/*",
            "--exclude=/media/*",
            "--exclude=/lost+found",
            "--exclude=/opt/mulios-changelog/*",
            "--exclude=/etc/xdg/autostart/mulios-welcome.desktop",
            "--exclude=/usr/share/applications/mulios-changelog.desktop",
            "--exclude=/usr/local/bin/mulios-live-session",
            "--exclude=/usr/local/bin/cosmic-launcher",
            "--exclude=/usr/local/bin/cosmic-app-library",
            "--exclude=/usr/local/bin/cosmic-comp",
        ]

        self.run_command(
            [
                "rsync",
                "-aHAX",
                "--numeric-ids",
                *excluded,
                "--info=progress2",
                "--human-readable",
                "--stats",
                f"{source}/",
                f"{self.target}/",
            ],
            progress_range=(20, 45),
        )

        for directory in (
            "dev",
            "proc",
            "sys",
            "run",
            "tmp",
        ):
            (
                self.target / directory
            ).mkdir(
                parents=True,
                exist_ok=True,
            )

        self.run_command(
            [
                "chmod",
                "1777",
                str(
                    self.target / "tmp"
                ),
            ]
        )

        self.remove_live_environment()

        self.progress.emit(45)

    def remove_live_environment(self):
        self.log(
            "Removing live-session configuration..."
        )

        self.chroot(
            [
                "userdel",
                "-r",
                "liveuser",
            ],
            check=False,
        )

        self.chroot(
            [
                "systemctl",
                "disable",
                "mulios-live-user.service",
            ],
            check=False,
        )

        service = (
            self.target /
            "etc/systemd/system/"
            "mulios-live-user.service"
        )

        if service.exists():
            service.unlink()

        # The live ISO ignores lid and suspend keys so the installer stays
        # reachable. Installed systems must keep normal logind power handling.
        live_logind = (
            self.target /
            "etc/systemd/logind.conf.d/" /
            "do-not-suspend.conf"
        )
        if live_logind.exists() or live_logind.is_symlink():
            live_logind.unlink()
            self.log("Removed the live-only logind do-not-suspend override.")

        for live_rel in (
            "opt/mulios-changelog",
            "etc/xdg/autostart/mulios-welcome.desktop",
            "usr/share/applications/mulios-changelog.desktop",
            "usr/local/bin/mulios-live-session",
            "usr/local/bin/cosmic-launcher",
            "usr/local/bin/cosmic-app-library",
            "usr/local/bin/cosmic-comp",
        ):
            live_path = self.target / live_rel
            if live_path.is_dir() and not live_path.is_symlink():
                shutil.rmtree(live_path, ignore_errors=True)
            elif live_path.exists() or live_path.is_symlink():
                live_path.unlink()

        for pattern in (
            "*/Desktop/mulios-welcome.desktop",
            "*/.config/autostart/mulios-welcome.desktop",
        ):
            for entry in (self.target / "home").glob(pattern):
                entry.unlink()
        for entry in (
            self.target / "root/Desktop/mulios-welcome.desktop",
            self.target / "root/.config/autostart/mulios-welcome.desktop",
        ):
            if entry.exists() or entry.is_symlink():
                entry.unlink()
        self.log(
            "Removed MuliOS Welcome and live-only session helpers from the "
            "installed system."
        )

        # Legacy login-manager configuration is replaced with the installed
        # greetd configuration in configure_desktop().

    # ------------------------------------------------------------------
    # File helpers
    # ------------------------------------------------------------------

    def write_file(
        self,
        path: Path,
        content: str,
        mode=0o644,
    ):
        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        path.write_text(
            content,
            encoding="utf-8",
        )

        os.chmod(
            path,
            mode,
        )

    # ------------------------------------------------------------------
    # Fstab / crypttab
    # ------------------------------------------------------------------

    def block_uuid(
        self,
        device: str,
    ) -> str:
        value = self.run_command(
            [
                "blkid",
                "-s",
                "UUID",
                "-o",
                "value",
                device,
            ]
        ).strip()

        if not value:
            raise InstallError(
                f"Could not determine UUID for {device}."
            )

        return value

    def configure_fstab(
        self,
        boot: str,
        root: str,
        mapped_root=None,
    ):
        filesystem = str(
            self.state.get(
                "filesystem",
                "ext4",
            )
        ).lower()

        filesystem_root = (
            mapped_root or root
        )

        root_uuid = self.block_uuid(
            filesystem_root
        )

        boot_uuid = self.block_uuid(
            boot
        )

        lines = [
            f"UUID={root_uuid} / "
            f"{filesystem} defaults,noatime 0 1",
            f"UUID={boot_uuid} /boot "
            "vfat umask=0077 0 2",
        ]

        self.write_file(
            self.target / "etc/fstab",
            "\n".join(lines) + "\n",
        )

        if self.encryption_enabled():
            luks_uuid = self.block_uuid(
                root
            )

            self.write_file(
                self.target /
                "etc/crypttab",
                "mulios-root "
                f"UUID={luks_uuid} "
                "none luks\n",
            )

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------

    def configure_identity(self):
        hostname = str(
            self.state.get(
                "hostname",
                "mulios",
            )
        ).strip()

        locale = str(
            self.state.get(
                "locale",
                "en_US.UTF-8",
            )
        ).strip()

        keyboard = str(
            self.state.get(
                "keyboard_layout",
                "us",
            )
        ).strip()

        timezone = str(
            self.state.get(
                "timezone",
                "UTC",
            )
        ).strip()

        # --------------------------------------------------------------
        # Validate hostname
        # --------------------------------------------------------------

        if not hostname:
            hostname = "mulios"

        if len(hostname) > 253:
            raise InstallError(
                "Hostname is too long."
            )

        if not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?",
            hostname,
        ):
            raise InstallError(
                f"Invalid hostname: {hostname}"
            )

        # --------------------------------------------------------------
        # Validate locale
        # --------------------------------------------------------------

        if not locale:
            raise InstallError(
                "No locale was selected."
            )

        if not re.fullmatch(
            r"[A-Za-z0-9_.@+-]+",
            locale,
        ):
            raise InstallError(
                f"Invalid locale: {locale}"
            )

        # --------------------------------------------------------------
        # Validate keyboard layout
        # --------------------------------------------------------------

        if not keyboard:
            keyboard = "us"

        if not re.fullmatch(
            r"[A-Za-z0-9_-]+",
            keyboard,
        ):
            raise InstallError(
                f"Invalid keyboard layout: {keyboard}"
            )

        # --------------------------------------------------------------
        # Validate timezone
        # --------------------------------------------------------------

        if not timezone:
            timezone = "UTC"

        if timezone.startswith("/") or ".." in Path(timezone).parts:
            raise InstallError(
                f"Invalid timezone: {timezone}"
            )

        zoneinfo_root = (
            self.target /
            "usr/share/zoneinfo"
        )

        zoneinfo = (
            zoneinfo_root /
            timezone
        )

        if not zoneinfo.is_file():
            raise InstallError(
                f"Timezone is not available in the target system: "
                f"{timezone}"
            )

        # --------------------------------------------------------------
        # Host identity
        # --------------------------------------------------------------

        self.write_file(
            self.target / "etc/hostname",
            hostname + "\n",
        )

        hosts = (
            "127.0.0.1 localhost\n"
            "::1 localhost\n"
            f"127.0.1.1 {hostname}\n"
        )

        self.write_file(
            self.target / "etc/hosts",
            hosts,
        )

        # --------------------------------------------------------------
        # Locale configuration
        # --------------------------------------------------------------

        locale_conf = (
            f"LANG={locale}\n"
        )

        self.write_file(
            self.target / "etc/locale.conf",
            locale_conf,
        )

        locale_gen = (
            self.target /
            "etc/locale.gen"
        )

        if not locale_gen.exists():
            raise InstallError(
                "Target system is missing /etc/locale.gen."
            )

        text = locale_gen.read_text(
            encoding="utf-8",
            errors="replace",
        )

        locale_found = False
        output = []

        locale_pattern = re.compile(
            rf"^\s*#?\s*{re.escape(locale)}(?:\s|$)"
        )

        for line in text.splitlines():
            if locale_pattern.match(line):
                output.append(locale)
                locale_found = True
            else:
                output.append(line.rstrip())

        if not locale_found:
            raise InstallError(
                f"Locale {locale} is not available "
                "in /etc/locale.gen."
            )

        locale_gen.write_text(
            "\n".join(output) + "\n",
            encoding="utf-8",
        )

        # --------------------------------------------------------------
        # Keyboard configuration
        # --------------------------------------------------------------

        self.write_file(
            self.target / "etc/vconsole.conf",
            f"KEYMAP={keyboard}\n",
        )

        # --------------------------------------------------------------
        # Timezone
        # --------------------------------------------------------------

        localtime = (
            self.target /
            "etc/localtime"
        )

        if localtime.exists() or localtime.is_symlink():
            localtime.unlink()

        localtime.symlink_to(
            Path(
                "/usr/share/zoneinfo"
            ) / timezone
        )

        # --------------------------------------------------------------
        # Generate locale and synchronize hardware clock
        # --------------------------------------------------------------

        self.log(
            f"Configuring locale: {locale}"
        )

        self.chroot(
            ["locale-gen"]
        )

        self.log(
            f"Configuring timezone: {timezone}"
        )

        self.chroot(
            [
                "hwclock",
                "--systohc",
            ],
            check=False,
        )

        self.progress.emit(50)

    # ------------------------------------------------------------------
    # Pacman / mirrors
    # ------------------------------------------------------------------

    def configure_mirrors(self):
        mirror_region = str(
            self.state.get(
                "mirror_region",
                "Worldwide",
            )
        ).strip()

        mirrorlist = (
            self.target /
            "etc/pacman.d/mirrorlist"
        )

        if not mirrorlist.parent.exists():
            mirrorlist.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

        # Do not inherit the ISO's huge generated mirrorlist. A long list
        # of mirrors makes installation fragile when DNS or individual
        # mirrors are unavailable. Use a small curated HTTPS set instead.
        #
        # These mirrors are currently listed as active by Arch Linux's
        # official mirror-status service. Keep multiple geographic options
        # so one unavailable host cannot stop installation.
        mirrors = [
            "https://fastly.mirror.pkgbuild.com/\\$repo/os/\\$arch",
            "https://mirror.cyberbits.eu/archlinux/\\$repo/os/\\$arch",
            "https://mirror.thekinrar.fr/archlinux/\\$repo/os/\\$arch",
            "https://berlin.mirror.pkgbuild.com/\\$repo/os/\\$arch",
        ]

        mirror_text = (
            "# MuliOS installer mirrorlist\n"
            "# Curated HTTPS mirrors; generated dynamically by the installer.\n"
            + "\n".join(
                f"Server = {mirror}"
                for mirror in mirrors
            )
            + "\n"
        )

        mirrorlist.write_text(
            mirror_text,
            encoding="utf-8",
        )

        self.log(
            "Configured curated Arch Linux HTTPS mirrors."
        )

        if mirror_region:
            self.log(
                f"Requested mirror region: {mirror_region}; "
                "using curated HTTPS fallback mirrors for reliability."
            )

    def ensure_active_mirror(
        self,
        mirrorlist: Path,
    ):
        text = mirrorlist.read_text(
            encoding="utf-8",
            errors="replace",
        )

        if re.search(
            r"(?m)^\s*Server\s*=",
            text,
        ):
            return

        raise InstallError(
            "No usable Arch Linux mirror was configured."
        )

    def configure_multilib(self):
        enabled = bool(
            self.state.get(
                "enable_multilib",
                True,
            )
        )

        pacman_conf = (
            self.target /
            "etc/pacman.conf"
        )

        if not pacman_conf.exists():
            raise InstallError(
                "Target /etc/pacman.conf is missing."
            )

        text = pacman_conf.read_text(
            encoding="utf-8",
            errors="replace",
        )

        lines = text.splitlines()

        output = []
        in_multilib = False

        for line in lines:
            stripped = line.strip()

            if stripped in (
                "[multilib]",
                "#[multilib]",
            ):
                in_multilib = True

                if enabled:
                    output.append(
                        "[multilib]"
                    )
                else:
                    output.append(
                        "#[multilib]"
                    )

                continue

            if (
                in_multilib
                and stripped.startswith(
                    "Include"
                )
            ):
                if enabled:
                    output.append(
                        re.sub(
                            r"^\s*#\s*",
                            "",
                            line,
                        )
                    )
                else:
                    if line.lstrip().startswith(
                        "#"
                    ):
                        output.append(line)
                    else:
                        output.append(
                            "#" + line
                        )

                in_multilib = False
                continue

            if (
                in_multilib
                and stripped.startswith(
                    "#Include"
                )
            ):
                if enabled:
                    output.append(
                        line.replace(
                            "#Include",
                            "Include",
                            1,
                        )
                    )
                else:
                    output.append(line)

                in_multilib = False
                continue

            output.append(line)

        text = (
            "\n".join(output) +
            "\n"
        )

        downloads = self.state.get(
            "parallel_downloads",
            5,
        )

        try:
            downloads = max(
                1,
                min(
                    20,
                    int(downloads),
                ),
            )
        except (
            TypeError,
            ValueError,
        ):
            downloads = 5

        text = re.sub(
            r"(?m)^#?\s*ParallelDownloads\s*=.*$",
            f"ParallelDownloads = {downloads}",
            text,
        )

        if not re.search(
            r"(?m)^ParallelDownloads\s*=",
            text,
        ):
            text += (
                "\n"
                "[options]\n"
                f"ParallelDownloads = {downloads}\n"
            )

        pacman_conf.write_text(
            text,
            encoding="utf-8",
        )

        self.configure_mirrors()

    def prepare_network(self):
        self.log(
            "Preparing target network configuration..."
        )

        pacman_conf = self.target / "etc/pacman.conf"

        # The ISO build uses a host-local [mulios] repository to install
        # custom packages. That repository must never survive into the
        # installed system.
        if pacman_conf.exists():
            backup_dir = (
                self.target /
                "var/lib/mulios-installer/pacman-backup"
            )
            backup_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            shutil.copy2(
                pacman_conf,
                backup_dir / "pacman.conf",
            )

            pacman_text = pacman_conf.read_text(
                encoding="utf-8",
                errors="replace",
            )

            pacman_text = re.sub(
                r"(?ms)^\[mulios\]\s*.*?(?=^\[|\Z)",
                "",
                pacman_text,
            )

            if re.search(
                r"(?mi)^\s*Server\s*=\s*file:///root/MuliOS-Arch/profile/packages\s*$",
                pacman_text,
            ) or re.search(
                r"(?mi)^\[mulios\]\s*$",
                pacman_text,
            ):
                raise InstallError(
                    "Build-only [mulios] repository remained in target "
                    "/etc/pacman.conf after cleanup."
                )

            pacman_conf.write_text(
                pacman_text,
                encoding="utf-8",
            )

            self.log(
                "Removed build-only [mulios] repository."
            )

        # Always leave a usable Arch mirrorlist behind, even when the
        # installation was performed while the live session was offline.
        # Otherwise the installed system can boot successfully but pacman
        # has no configured servers.
        self.configure_mirrors()

        resolv = self.target / "etc/resolv.conf"

        if resolv.exists() or resolv.is_symlink():
            resolv.unlink()

        nameservers = []

        for source in (
            Path("/run/systemd/resolve/resolv.conf"),
            Path("/etc/resolv.conf"),
        ):
            if not source.exists():
                continue

            try:
                source_text = source.read_text(
                    encoding="utf-8",
                    errors="replace",
                )
            except OSError:
                continue

            for line in source_text.splitlines():
                match = re.match(
                    r"^\s*nameserver\s+([^\s#]+)",
                    line,
                )

                if not match:
                    continue

                address = match.group(1).strip()

                if address in (
                    "127.0.0.1",
                    "127.0.0.53",
                    "::1",
                ):
                    continue

                if address not in nameservers:
                    nameservers.append(address)

            if nameservers:
                break

        for address in (
            "1.1.1.1",
            "8.8.8.8",
            "9.9.9.9",
        ):
            if address not in nameservers:
                nameservers.append(address)

        resolv.write_text(
            "# Generated by MuliOS Native Installer.\n"
            + "".join(
                f"nameserver {address}\n"
                for address in nameservers[:4]
            ),
            encoding="utf-8",
        )

        self.log(
            "Configured target DNS nameservers: "
            + ", ".join(nameservers[:4])
        )

        # Network is optional. Never abort an installation just because
        # the live environment has no Internet connection.
        dns_ok = self.chroot(
            ["getent", "hosts", "archlinux.org"],
            check=False,
        )

        self.network_available = bool(dns_ok.strip())

        if self.network_available:
            self.log("Internet access detected.")
            self.configure_multilib()
        else:
            self.log(
                "No Internet connection detected. "
                "Continuing in offline installation mode."
            )

    def pacman_install(
        self,
        packages,
    ):
        packages = [
            str(package).strip()
            for package in packages
            if str(package).strip()
        ]

        if not packages:
            return

        self.prepare_network()

        def offline_package_check():
            missing = []

            for package in packages:
                result = self.chroot(
                    ["pacman", "-Q", package],
                    check=False,
                )

                if result.strip():
                    self.log(
                        f"Offline mode: {package} is already installed."
                    )
                else:
                    missing.append(package)

            if missing:
                self.log(
                    "Offline mode: these optional packages are not "
                    "available locally and will be skipped: "
                    + " ".join(missing)
                )

            self.pacman_synced = True

        # Internet is optional. If the live session has no Internet,
        # continue using the packages already present in the ISO.
        if not self.network_available:
            offline_package_check()
            return

        if not self.pacman_synced:
            self.log("Preparing target pacman keyring...")

            self.chroot(["mkdir", "-p", "/etc/pacman.d/gnupg"])
            self.chroot(["chmod", "700", "/etc/pacman.d/gnupg"])
            self.chroot(["chown", "-R", "root:root", "/etc/pacman.d/gnupg"])

            self.log("Initializing target pacman keyring...")
            self.chroot(["pacman-key", "--init"])
            self.chroot(["pacman-key", "--populate", "archlinux"])

            self.log("Backing up pacman state before recovery...")
            self.chroot(
                [
                    "bash",
                    "-c",
                    "mkdir -p /var/lib/mulios-installer/pacman-backup && "
                    "cp -a /var/lib/pacman/sync "
                    "/var/lib/mulios-installer/pacman-backup/sync-backup "
                    "2>/dev/null || true",
                ],
                check=False,
            )

            # Diagnose local storage before network/database operations. A curl
            # "Failure writing output to destination" means data could not be
            # written locally; trying more mirrors cannot fix a full/read-only FS.
            storage_check = self.chroot(
                [
                    "bash",
                    "-c",
                    "set -eu; "
                    "for path in / /var/lib/pacman/sync /var/cache/pacman/pkg; do "
                    "  test -d \"$path\" || mkdir -p \"$path\"; "
                    "  probe=\"$path/.mulios-installer-write-test-$$\"; "
                    "  (umask 077; : > \"$probe\") || { echo \"NOT WRITABLE: $path\"; exit 23; }; "
                    "  rm -f \"$probe\"; "
                    "  df -Pk \"$path\"; df -Pi \"$path\"; "
                    "done; "
                    "test \"$(df -Pk / | awk 'END {print $4}')\" -ge 1048576 || "
                    "{ echo \"INSUFFICIENT SPACE: root filesystem has less than 1 GiB free\"; exit 24; }; "
                    "test \"$(df -Pi / | awk 'END {print $4}')\" -ge 256 || "
                    "{ echo \"INSUFFICIENT INODES: root filesystem has fewer than 256 free\"; exit 25; }",
                ],
                check=False,
            )
            if "INSUFFICIENT SPACE" in storage_check or "INSUFFICIENT INODES" in storage_check or "NOT WRITABLE" in storage_check:
                raise InstallError(
                    "Pacman cannot safely refresh package databases because the "
                    "installed target filesystem has insufficient free space/inodes "
                    "or is not writable. See /var/log/mulios/install.log for df output."
                )

            # The ISO may ship a stale or unavailable mirror list. Use official
            # Arch DevOps mirrors before refreshing the target database.
            self.log("Configuring official Arch Linux mirrors...")
            mirror_setup = self.chroot(
                [
                    "bash",
                    "-c",
                    "mkdir -p /etc/pacman.d && "
                    "printf '%s\\n' "
                    "'# MuliOS Arch Linux mirrorlist' "
                    "'# Official Arch DevOps mirrors with regional fallbacks.' "
                    "'Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch' "
                    "'Server = https://london.mirror.pkgbuild.com/$repo/os/$arch' "
                    "'Server = https://frankfurt.mirror.pkgbuild.com/$repo/os/$arch' "
                    "'Server = https://berlin.mirror.pkgbuild.com/$repo/os/$arch' "
                    "> /etc/pacman.d/mirrorlist && echo MIRRORLIST_CONFIGURED",
                ],
                check=False,
            )
            if "MIRRORLIST_CONFIGURED" not in mirror_setup:
                raise InstallError(
                    "Could not configure the target Arch Linux mirror list. "
                    "See /var/log/mulios/install.log."
                )

            self.log("Refreshing Arch Linux package databases...")

            refresh = self.chroot(
                ["pacman", "-Syy", "--noconfirm"],
                check=False,
            )

            refresh_failed = (
                not refresh.strip()
                or "error:" in refresh.lower()
                or "failed to retrieve" in refresh.lower()
                or "could not resolve" in refresh.lower()
                or "failed retrieving" in refresh.lower()
            )

            local_storage_failure = any(
                marker in refresh.lower()
                for marker in (
                    "failure writing output to destination",
                    "write failed",
                    "no space left on device",
                    "read-only file system",
                    "input/output error",
                )
            )
            if local_storage_failure:
                storage_report = self.chroot(
                    ["bash", "-c", "df -h /; df -i /; df -h /var/lib/pacman/sync; df -i /var/lib/pacman/sync"],
                    check=False,
                )
                self.log("Pacman reported a local filesystem write failure; storage report follows:\n" + storage_report)
                raise InstallError(
                    "Pacman could not write package database data. This is a local "
                    "storage/filesystem problem, not a mirror outage. Check free space, "
                    "free inodes and filesystem errors. See /var/log/mulios/install.log."
                )

            if refresh_failed:
                self.log(
                    "Pacman database refresh failed. "
                    "Cleaning the sync database and retrying once..."
                )

                self.chroot(
                    [
                        "bash",
                        "-c",
                        "find /var/lib/pacman/sync -mindepth 1 "
                        "-maxdepth 1 -type f -delete",
                    ],
                    check=False,
                )

                refresh = self.chroot(
                    ["pacman", "-Syy", "--noconfirm"],
                    check=False,
                )

                refresh_failed = (
                    not refresh.strip()
                    or "error:" in refresh.lower()
                    or "failed to retrieve" in refresh.lower()
                    or "could not resolve" in refresh.lower()
                    or "failed retrieving" in refresh.lower()
                )

            if refresh_failed:
                self.log(
                    "Pacman cannot reach the configured mirrors. "
                    "Falling back to offline installation. "
                    "Packages already present in the ISO will be kept."
                )
                self.network_available = False
                offline_package_check()
                return

            self.log("Installing/updating archlinux-keyring...")

            keyring = self.chroot(
                [
                    "pacman",
                    "-S",
                    "--needed",
                    "--noconfirm",
                    "archlinux-keyring",
                ],
                check=False,
            )

            if "error:" in keyring.lower():
                self.log(
                    "Keyring update failed. Reinitializing the target "
                    "keyring and retrying once..."
                )

                self.chroot(
                    [
                        "bash",
                        "-c",
                        "find /etc/pacman.d/gnupg -mindepth 1 "
                        "-maxdepth 1 -exec rm -rf {} +",
                    ],
                    check=False,
                )

                self.chroot(["pacman-key", "--init"])
                self.chroot(["pacman-key", "--populate", "archlinux"])

                keyring_retry = self.chroot(
                    [
                        "pacman",
                        "-S",
                        "--needed",
                        "--noconfirm",
                        "archlinux-keyring",
                    ],
                    check=False,
                )

                if "error:" in keyring_retry.lower():
                    self.log(
                        "Arch Linux keyring could not be updated. "
                        "Continuing with the keyring already present in "
                        "the live ISO."
                    )

            self.log(
                "Synchronizing target package databases and "
                "upgrading the target system..."
            )

            upgrade = self.chroot(
                ["pacman", "-Syu", "--noconfirm"],
                check=False,
            )

            if "error:" in upgrade.lower():
                self.log(
                    "Target package upgrade failed. "
                    "Continuing installation without the upgrade."
                )

            self.pacman_synced = True

        self.log(
            "Installing packages: " +
            " ".join(packages)
        )

        package_result = self.chroot(
            [
                "pacman",
                "-S",
                "--needed",
                "--noconfirm",
                *packages,
            ],
            check=False,
        )

        if "error:" in package_result.lower():
            self.log(
                "Some requested packages could not be installed. "
                "Continuing with the packages already available in "
                "the ISO."
            )

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------

    def create_user(self):
        username = str(
            self.state.get(
                "username",
                "",
            )
        ).strip()

        password = str(
            self.state.get(
                "user_password",
                "",
            )
        )

        if not username:
            raise InstallError(
                "Username cannot be empty."
            )

        if len(username) > 32:
            raise InstallError(
                "Username cannot be longer than 32 characters."
            )

        if not re.fullmatch(
            r"[a-z_][a-z0-9_-]*[$]?",
            username,
        ):
            raise InstallError(
                f"Invalid username: {username}. "
                "Use lowercase letters, numbers, underscores, "
                "and hyphens; the first character must be a letter "
                "or underscore."
            )

        if username in {
            "root",
            "daemon",
            "bin",
            "sys",
            "sync",
            "games",
            "man",
            "lp",
            "mail",
            "news",
            "uucp",
            "proxy",
            "www-data",
            "backup",
            "list",
            "irc",
            "nobody",
            "systemd-network",
            "systemd-resolve",
            "dbus",
        }:
            raise InstallError(
                f"Username is reserved: {username}"
            )

        if password:
            self.log(
                f"Creating user account: {username}"
            )
        else:
            self.log(
                f"Creating user account: {username} with no password (warning accepted)."
            )

        self.chroot(
            [
                "useradd",
                "-m",
                "-G",
                "wheel,audio,video,render,network",
                "-s",
                "/bin/bash",
                username,
            ]
        )

        if password:
            self.chroot(
                ["chpasswd"],
                input_text=(
                    f"{username}:{password}\n"
                ),
            )
        else:
            self.chroot(
                ["passwd", "-d", username],
            )

        sudoers = (
            self.target /
            "etc/sudoers.d/mulios-wheel"
        )

        if password:
            sudoers_text = "%wheel ALL=(ALL:ALL) ALL\n"
        else:
            # An account with no password cannot authenticate through sudo's
            # normal password prompt. Explicitly allow wheel sudo without a
            # password when the user chose no password.
            sudoers_text = "%wheel ALL=(ALL:ALL) NOPASSWD: ALL\n"

        self.write_file(
            sudoers,
            sudoers_text,
            mode=0o440,
        )

        self.configure_installed_fastfetch(username)
        self.configure_installed_essential(username)
        self.progress.emit(60)

    def configure_installed_fastfetch(self, username):
        """Install the canonical MuliOS Fastfetch configuration for the new user."""
        home = self.target / "home" / username
        fastfetch_dir = home / ".config" / "fastfetch"
        fastfetch_dir.mkdir(parents=True, exist_ok=True)

        source = self.target / "etc/skel/.config/fastfetch/config.jsonc"
        destination = fastfetch_dir / "config.jsonc"
        if source.is_file():
            shutil.copy2(source, destination)

        # Remove legacy per-user configs so they cannot override MuliOS JSONC.
        for legacy in (fastfetch_dir / "config.conf", fastfetch_dir / "config.json"):
            if legacy.exists() or legacy.is_symlink():
                legacy.unlink()

        self.chroot([
            "chown", "-R", f"{username}:{username}",
            f"/home/{username}/.config/fastfetch",
        ])

        self.log("Installed canonical MuliOS Fastfetch configuration." if source.is_file()
                 else "MuliOS Fastfetch configuration was unavailable in /etc/skel.")

    def configure_installed_essential(self, username):
        """Seed the installed user's COSMIC configuration."""
        home = self.target / "home" / username
        config = home / ".config"
        config.mkdir(parents=True, exist_ok=True)

        seeded = []
        for dirname in ("cosmic",):
            source = self.target / "etc/skel/.config" / dirname
            destination = config / dirname
            if source.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                shutil.copytree(source, destination, dirs_exist_ok=True)
                seeded.append(dirname)
            else:
                self.log(
                    "WARNING: /etc/skel/.config/"
                    f"{dirname} is missing from the target filesystem."
                )

        self.chroot([
            "chown",
            "-R",
            f"{username}:{username}",
            f"/home/{username}/.config",
        ])

        if seeded:
            self.log(
                "Applied COSMIC configuration to installed "
                f"user: {', '.join(seeded)}"
            )
        else:
            self.log(
                "WARNING: COSMIC skeleton configuration was unavailable "
                "in /etc/skel; installed-user defaults were not seeded."
            )

        # The installed system must not contain the live installer or
        # a stale desktop shortcut that points at the removed installer.
        installed_desktop_shortcut = home / "Desktop" / "mulios-installer.desktop"
        if installed_desktop_shortcut.exists() or installed_desktop_shortcut.is_symlink():
            try:
                installed_desktop_shortcut.unlink()
                self.log("Removed live installer shortcut from installed user's Desktop.")
            except FileNotFoundError:
                pass

        for installer_path in (
            self.target / "opt/mulios-installer",
            self.target / "usr/local/bin/mulios-installer",
            self.target / "usr/share/applications/mulios-installer.desktop",
            self.target / "etc/xdg/autostart/mulios-installer.desktop",
        ):
            if installer_path.is_dir() and not installer_path.is_symlink():
                shutil.rmtree(installer_path, ignore_errors=True)
            elif installer_path.exists() or installer_path.is_symlink():
                try:
                    installer_path.unlink()
                except FileNotFoundError:
                    pass

        for welcome_path in (
            home / "Desktop" / "mulios-welcome.desktop",
            home / ".config" / "autostart" / "mulios-welcome.desktop",
        ):
            if welcome_path.exists() or welcome_path.is_symlink():
                welcome_path.unlink()

        self.log(
            "Removed live installer files and MuliOS Welcome from installed "
            "system; the installed cosmic-greeter login configuration is "
            "written by configure_desktop."
        )

    def configure_root_account(self):
        password = str(
            self.state.get(
                "root_password",
                "",
            )
        )

        if password:
            self.log(
                "Configuring root password..."
            )

            self.chroot(
                ["chpasswd"],
                input_text=(
                    f"root:{password}\n"
                ),
            )
        else:
            self.log(
                "Disabling direct root login..."
            )

            self.chroot(
                [
                    "passwd",
                    "-l",
                    "root",
                ],
                check=False,
            )

    # ------------------------------------------------------------------
    # Kernel
    # ------------------------------------------------------------------

    def install_kernel_image(self):
        modules_dir = Path("/usr/lib/modules")
        running_release = ""
        try:
            running_release = subprocess.run(
                ["uname", "-r"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            pass

        running_kernel = modules_dir / running_release / "vmlinuz"
        module_images = []
        if modules_dir.is_dir():
            for module_dir in modules_dir.iterdir():
                image = module_dir / "vmlinuz"
                pkgbase_file = module_dir / "pkgbase"
                if not module_dir.is_dir() or not image.is_file() or not os.access(image, os.R_OK):
                    continue
                try:
                    package = pkgbase_file.read_text(encoding="utf-8").strip()
                except OSError:
                    continue
                if package.startswith("linux-mulios"):
                    module_images.append((module_dir.name, package, image))

        module_images.sort(key=lambda item: item[0] != running_release)
        selected = next(
            (item for item in module_images if item[2] == running_kernel),
            module_images[0] if module_images else None,
        )
        if selected is None:
            available = (
                sorted(path.name for path in modules_dir.iterdir() if path.is_dir())
                if modules_dir.is_dir()
                else []
            )
            self.log("Available module directories: " + (", ".join(available) or "(none)"))
            raise InstallError(
                "Could not locate a readable MuliOS kernel image and matching "
                "module package metadata under /usr/lib/modules/*/vmlinuz."
            )

        self.kernel_release, self.kernel_package, source = selected
        self.kernel_image_name = f"vmlinuz-{self.kernel_package}"
        kernel_destination = self.target / "boot" / self.kernel_image_name
        self.log(
            f"Detected MuliOS kernel package {self.kernel_package}, "
            f"release {self.kernel_release}, image {source}."
        )
        kernel_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, kernel_destination)
        os.chmod(kernel_destination, 0o644)
        if (
            not kernel_destination.is_file()
            or kernel_destination.stat().st_size == 0
            or not os.access(kernel_destination, os.R_OK)
        ):
            raise InstallError(
                f"The bundled MuliOS kernel could not be installed at "
                f"{kernel_destination}; refusing to copy the live airootfs."
            )
        self.log(
            f"Kernel image verified at {kernel_destination} "
            f"({kernel_destination.stat().st_size} bytes)."
        )

    def configure_kernel(self):
        # Run after copy_system(): the target now contains the full package
        # database and configuration, so these changes cannot be overwritten
        # by the live-root rsync step.
        self.configure_installed_mkinitcpio()

        # Keep firmware and encryption support from the live environment;
        # these are optional when offline and will be retained if already
        # present in the copied root filesystem.
        packages = ["linux-firmware"]
        if self.encryption_enabled():
            packages.append("cryptsetup")
        self.pacman_install(packages)

        profile = str(self.state.get("profile", "generic")).strip().lower()
        self.log(
            f"Universal MuliOS kernel ({self.kernel_package}, release "
            f"{self.kernel_release}) installed for the {profile} profile."
        )

    def kernel_paths(self):
        package = self.kernel_package or "linux-mulios"
        kernel_name = self.kernel_image_name or f"vmlinuz-{package}"
        return kernel_name, f"initramfs-{package}.img"

    def configure_installed_mkinitcpio(self):
        config_dir = self.target / "etc/mkinitcpio.conf.d"
        config_dir.mkdir(parents=True, exist_ok=True)

        archiso_config = config_dir / "archiso.conf"
        if archiso_config.exists() or archiso_config.is_symlink():
            archiso_config.unlink()

        # Ensure the installed system carries the black Plymouth theme and
        # configuration even if an older target lacked the live overlay files.
        theme_dir = self.target / "usr/share/plymouth/themes/mulios"
        self.write_file(self.target / "etc/plymouth/plymouthd.conf", PLYMOUTH_CONFIG)
        self.write_file(theme_dir / "mulios.plymouth", PLYMOUTH_THEME_FILE)
        self.write_file(theme_dir / "mulios.script", PLYMOUTH_SCRIPT)

        hooks = [
            "base",
            "udev",
            "autodetect",
            "microcode",
            "modconf",
            "kms",
            "plymouth",
            "keyboard",
            "keymap",
            "consolefont",
            "block",
            "filesystems",
            "fsck",
        ]
        if self.encryption_enabled():
            hooks.insert(-2, "encrypt")

        self.write_file(
            self.target / "etc/mkinitcpio.conf",
            "\n".join([
                "# MuliOS installed-system initramfs configuration",
                "",
                "MODULES=(virtio_pci virtio_blk virtio_scsi)",
                "BINARIES=()",
                "FILES=(",
                "  /etc/plymouth/plymouthd.conf",
                "  /usr/share/plymouth/themes/mulios/mulios.plymouth",
                "  /usr/share/plymouth/themes/mulios/mulios.script",
                "  /usr/share/plymouth/themes/mulios/logo.png",
                *[
                    f"  /usr/share/plymouth/themes/mulios/throbber-{index:04d}.png"
                    for index in range(1, 37)
                ],
                ")",
                "HOOKS=(" + " ".join(hooks) + ")",
                'COMPRESSION="zstd"',
                "",
            ]),
        )

        preset_dir = self.target / "etc/mkinitcpio.d"
        preset_dir.mkdir(parents=True, exist_ok=True)
        for stale_preset in preset_dir.glob("*.preset"):
            if stale_preset.is_file() or stale_preset.is_symlink():
                stale_preset.unlink()
                self.log(f"Removed inherited mkinitcpio preset: {stale_preset.name}")

        kernel_name, initramfs_name = self.kernel_paths()
        kernel_image = self.target / "boot" / kernel_name
        if not kernel_image.is_file() or kernel_image.stat().st_size == 0:
            raise InstallError(f"The detected kernel image is missing: {kernel_image}")

        preset = preset_dir / f"{self.kernel_package}.preset"
        self.write_file(
            preset,
            f"""# mkinitcpio preset generated for the detected MuliOS kernel

ALL_config="/etc/mkinitcpio.conf"
ALL_kver="/boot/{kernel_name}"

PRESETS=('default')

default_image="/boot/{initramfs_name}"
""",
        )

        self.log(
            f"Generated {preset.name} for kernel release {self.kernel_release}."
        )
        self.log(
            "Replaced live-ISO mkinitcpio configuration with the installed-system configuration."
        )
        self.log("Installed-system mkinitcpio hooks: " + " ".join(hooks))

    # Desktop
    # ------------------------------------------------------------------

    def configure_desktop(self):
        self.log("Configuring COSMIC desktop with MuliOS Essential defaults...")

        required_packages = (
            "essential-de",
            "cosmic-session",
            "cosmic-greeter",
            "cosmic-comp",
            "cosmic-panel",
            "cosmic-settings",
            "cosmic-settings-daemon",
            "cosmic-applets",
            "cosmic-app-library",
            "cosmic-launcher",
            "cosmic-workspaces",
            "cosmic-bg",
            "cosmic-idle",
            "cosmic-notifications",
            "cosmic-osd",
            "cosmic-randr",
            "cosmic-screenshot",
            "cosmic-files",
            "cosmic-terminal",
            "cosmic-store",
            "cosmic-text-editor",
            "cosmic-viewer",
            "cosmic-player",
            "cosmic-monitor",
            "xdg-desktop-portal-cosmic",
            "vitrine",
            "greetd",
            "plymouth",
            "xdg-desktop-portal",
            "xdg-desktop-portal-gtk",
        )
        missing_packages = []
        for package in required_packages:
            installed = self.chroot(
                ["pacman", "-Q", package],
                check=False,
            )
            if not installed.strip():
                missing_packages.append(package)
        if missing_packages:
            raise InstallError(
                "The COSMIC desktop stack is incomplete in the target "
                "system. Missing packages: " + ", ".join(missing_packages)
            )
        self.log(
            "Verified installed COSMIC desktop packages: "
            + " ".join(required_packages)
        )

        for required_path in (
            self.target / "usr/bin/cosmic-session",
            self.target / "usr/bin/start-cosmic",
            self.target / "usr/bin/cosmic-comp",
            self.target / "usr/bin/cosmic-panel",
            self.target / "usr/bin/cosmic-settings",
            self.target / "etc/skel/.config/cosmic/com.system76.CosmicPanel/v1/entries",
            self.target / "usr/share/icons/MuliOS/index.theme",
            self.target / "usr/share/backgrounds/mulios/leaf-day-3840x2160.png",
            self.target / "usr/bin/vitrine",
        ):
            if not required_path.is_file():
                raise InstallError(
                    "COSMIC desktop payload is incomplete in the target "
                    f"system: missing {required_path}"
                )

        # Legacy migration cleanup: remove old display-manager, ReGreet and
        # Legacy session files if a prepared target rootfs still carries them.
        for path in (
            self.target / "etc/greetd/regreet.toml",
            self.target / "etc/greetd/regreet.css",
            self.target / "etc/greetd/config.toml",
            self.target / "usr/share/wayland-sessions/mulios-essential.desktop",
            self.target / "usr/share/wayland-sessions/essential.desktop",
            self.target / "etc/skel/.config/niri/config.kdl",
            self.target / "etc/skel/.config/essential-de/layout.toml",
        ):
            if path.exists() or path.is_symlink():
                path.unlink()

        for manager in ("lightdm", "gdm"):
            self.chroot(["systemctl", "disable", manager], check=False)

        self.chroot(
            [
                "systemctl",
                "disable",
                "systemd-networkd.service",
                "systemd-networkd.socket",
                "systemd-networkd-wait-online.service",
            ],
            check=False,
        )
        for networkd_unit in (
            "systemd-networkd.service",
            "systemd-networkd.socket",
            "systemd-networkd-wait-online.service",
        ):
            mask = self.target / "etc/systemd/system" / networkd_unit
            if mask.exists() or mask.is_symlink():
                mask.unlink()
            mask.symlink_to("/dev/null")
        for stale in (
            self.target / "etc/xdg/autostart/geoclue-demo-agent.desktop",
            self.target / "etc/xdg/autostart/blueman.desktop",
            self.target / "etc/xdg/autostart/localsearch-3.desktop",
            self.target / "etc/xdg/autostart/gnome-keyring-secrets.desktop",
            self.target / "etc/xdg/autostart/gnome-keyring-pkcs11.desktop",
        ):
            if stale.exists() or stale.is_symlink():
                stale.unlink()

        # Installed systems use COSMIC Greeter without the live ISO's
        # [initial_session] liveuser autologin.
        greetd_config = self.target / "etc/greetd/cosmic-greeter.toml"
        self.write_file(greetd_config, GREETER_CONFIG_TOML, mode=0o644)
        for stale in (
            self.target / "etc/greetd/regreet.toml",
            self.target / "etc/greetd/regreet.css",
        ):
            if stale.exists() or stale.is_symlink():
                stale.unlink()
        self.log(
            "Configured COSMIC Greeter login without live autologin."
        )

        # Keep the display manager alias on cosmic-greeter.service.
        display_manager = self.target / "etc/systemd/system/display-manager.service"
        if display_manager.exists() or display_manager.is_symlink():
            display_manager.unlink()
        display_manager.parent.mkdir(parents=True, exist_ok=True)
        display_manager.symlink_to("/usr/lib/systemd/system/cosmic-greeter.service")
        self.chroot(["systemctl", "enable", "cosmic-greeter.service"], check=False)
        self.progress.emit(70)

    def install_hardware_drivers(self):
        """Install drivers for the hardware detected in the live environment."""
        lspci = self.run_command(["lspci", "-nn"], check=False)
        packages = driver_packages_for_lspci(lspci)
        if not packages:
            self.log("No additional hardware driver packages were detected.")
            return
        self.log("Hardware driver packages: " + " ".join(packages))
        try:
            self.pacman_install(packages)
        except InstallError as exc:
            self.log(
                "Batch driver install failed; trying packages individually: "
                f"{exc}"
            )
            for package in packages:
                try:
                    self.pacman_install([package])
                except InstallError as package_error:
                    self.log(
                        f"WARNING: Could not install driver package {package}: "
                        f"{package_error}"
                    )

    # ------------------------------------------------------------------
    # Extra packages
    # ------------------------------------------------------------------

    def install_extra_packages(self):
        packages = self.state.get(
            "extra_packages",
            [],
        )

        if isinstance(
            packages,
            str,
        ):
            packages = packages.split()

        self.pacman_install(
            packages
        )

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------

    def apply_live_profile(self):
        profile = str(self.state.get("profile", "casual")).strip().lower()
        allowed = {"gaming", "code", "ai", "study", "privacy", "casual"}
        if profile not in allowed:
            raise InstallError(f"Unknown MuliOS profile: {profile}")

        output = self.run_command(["mulios-profile", "list"])
        available = {
            name for name in allowed
            if re.search(rf"\b{re.escape(name)}\b", output, re.IGNORECASE)
        }
        if profile not in available:
            raise InstallError(
                f"The selected profile '{profile}' is not available according to "
                "mulios-profile list."
            )

        self.log(f"Applying selected MuliOS profile before copying: {profile}")
        self.run_command(
            [
                "sudo",
                "mulios-profile",
                "apply",
                profile,
                "--no-packages",
                "--no-services",
                "--no-scheduler",
            ]
        )
        self.log(f"Applied MuliOS profile: {profile}")

    def profile_preview(self, profile):
        profile = str(profile).strip().lower()
        allowed = {"gaming", "code", "ai", "study", "privacy", "casual"}
        if profile not in allowed:
            raise InstallError(f"Unknown MuliOS profile: {profile}")
        if profile in self._profile_preview_cache:
            return self._profile_preview_cache[profile]
        output = self.run_command(
            ["mulios-profile", "preview", profile, "--json"],
            check=False,
        )
        try:
            data = json.loads(output)
        except (TypeError, ValueError) as exc:
            self.log(
                f"WARNING: Could not parse mulios-profile preview for {profile}: {exc}"
            )
            data = None
        else:
            if not isinstance(data, dict):
                self.log(
                    f"WARNING: mulios-profile preview for {profile} was not a JSON object."
                )
                data = None
        self._profile_preview_cache[profile] = data
        return data

    def install_profile_packages(self):
        profile = str(self.state.get("profile", "casual")).strip().lower()
        if profile not in {"gaming", "code", "ai", "study", "privacy", "casual"}:
            return
        try:
            preview = self.profile_preview(profile)
        except Exception as exc:
            self.log(
                f"WARNING: Profile package preview unavailable: {exc}; "
                "profile packages were skipped."
            )
            return
        if preview is None:
            self.log(
                "WARNING: Profile package preview unavailable; profile packages were skipped."
            )
            return
        packages_block = preview.get("packages") or {}
        repo_packages = [
            str(package)
            for package in packages_block.get("repo", [])
            if str(package).strip()
        ]
        aur_packages = [
            str(package)
            for package in packages_block.get("aur", [])
            if str(package).strip()
        ]
        if aur_packages:
            self.log(
                "AUR packages are not installed automatically; install manually "
                "after first boot: " + " ".join(aur_packages)
            )
        if not repo_packages:
            self.log("Profile manifest has no repo packages to install.")
            return
        install_command = "pacman -S --needed " + " ".join(repo_packages)
        if not self.network_available:
            self.log(
                "Offline mode: profile packages are not installed now: "
                + " ".join(repo_packages)
                + ". Install after first boot with: "
                + install_command
            )
            return
        self.log("Installing profile packages: " + " ".join(repo_packages))
        try:
            self.pacman_install(repo_packages)
        except Exception as exc:
            self.log(
                f"WARNING: Profile packages could not be installed: {exc}; "
                "install after first boot with: "
                + install_command
            )
            return
        self.log("Profile package installation finished: " + " ".join(repo_packages))

    def enable_profile_services(self):
        profile = str(self.state.get("profile", "casual")).strip().lower()
        if profile not in {"gaming", "code", "ai", "study", "privacy", "casual"}:
            return
        try:
            preview = self.profile_preview(profile)
        except Exception as exc:
            self.log(
                f"WARNING: Profile service preview unavailable: {exc}; "
                "profile services were skipped."
            )
            return
        if preview is None:
            self.log(
                "WARNING: Profile service preview unavailable; profile services were skipped."
            )
            return
        services_block = preview.get("services") or {}
        services = [
            str(service)
            for service in services_block.get("enable", [])
            if str(service).strip()
        ]
        if not services:
            return
        self.log("Enabling profile services: " + " ".join(services))
        try:
            self.chroot(["systemctl", "enable", *services])
        except Exception as exc:
            self.log(
                f"WARNING: Could not enable profile services: {exc}; "
                "enable them after first boot: systemctl enable "
                + " ".join(services)
            )
            return
        self.log("Enabled profile services: " + " ".join(services))

    # ------------------------------------------------------------------
    # MUpdate
    # ------------------------------------------------------------------

    def configure_mupdate(self):
        if bool(
            self.state.get(
                "skip_mupdate",
                False,
            )
        ):
            self.log(
                "Installer requested MUpdate skip."
            )
            return

        # Always use the canonical MUpdate shipped in the live system.
        # Do not fall back to the installer's legacy private copy.
        source = Path("/usr/local/bin/mupdate")

        if not source.is_file():
            raise InstallError(
                "The canonical MUpdate executable is missing: "
                "/usr/local/bin/mupdate"
            )

        destination = (
            self.target /
            "usr/local/bin/mupdate"
        )

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(
            source,
            destination,
        )

        os.chmod(
            destination,
            0o755,
        )

        self.log(
            f"Installed MUpdate from {source}"
        )

    # ------------------------------------------------------------------
    # Swap
    # ------------------------------------------------------------------

    def swap_enabled(self):
        return bool(
            self.state.get(
                "enable_swap",
                False,
            )
        )

    def configure_swap(self):
        if not self.swap_enabled():
            self.log(
                "Swap disabled."
            )
            return

        swapfile = (
            self.target /
            "swapfile"
        )

        filesystem = str(
            self.state.get(
                "filesystem",
                "ext4",
            )
        ).lower()

        self.log(
            f"Creating {SWAP_SIZE} swapfile..."
        )

        if filesystem == "btrfs":
            self.run_command(
                [
                    "touch",
                    str(swapfile),
                ]
            )

            self.run_command(
                [
                    "chattr",
                    "+C",
                    str(swapfile),
                ]
            )

        self.run_command(
            [
                "fallocate",
                "-l",
                SWAP_SIZE,
                str(swapfile),
            ]
        )

        self.run_command(
            [
                "chmod",
                "600",
                str(swapfile),
            ]
        )

        self.run_command(
            [
                "mkswap",
                str(swapfile),
            ]
        )

        with (
            self.target /
            "etc/fstab"
        ).open(
            "a",
            encoding="utf-8",
        ) as f:
            f.write(
                "/swapfile none swap "
                "defaults 0 0\n"
            )

        self.log(
            "Swapfile configured."
        )

    # ------------------------------------------------------------------
    # Initramfs encryption
    # ------------------------------------------------------------------

    def configure_initramfs_encryption(self):
        if not self.encryption_enabled():
            return

        conf = (
            self.target /
            "etc/mkinitcpio.conf"
        )

        if not conf.exists():
            raise InstallError(
                "mkinitcpio.conf is missing."
            )

        text = conf.read_text(
            encoding="utf-8",
            errors="replace",
        )

        match = re.search(
            r"(?m)^HOOKS=\(([^)]*)\)",
            text,
        )

        if not match:
            raise InstallError(
                "Could not find HOOKS in mkinitcpio.conf."
            )

        existing_hooks = match.group(1).split()

        # Keep the existing hook configuration intact and only add
        # the hooks required for encrypted-root boot.
        if "systemd" in existing_hooks:
            required_hooks = [
                "systemd",
                "keyboard",
                "block",
                "sd-encrypt",
                "filesystems",
            ]
        else:
            required_hooks = [
                "udev",
                "keyboard",
                "keymap",
                "block",
                "encrypt",
                "filesystems",
            ]

        hooks = list(existing_hooks)

        for hook in required_hooks:
            if hook not in hooks:
                hooks.append(hook)

        # Remove the encryption hook that belongs to the other initramfs
        # framework. This prevents both encrypt and sd-encrypt from being
        # enabled simultaneously.
        if "systemd" in hooks:
            hooks = [
                hook
                for hook in hooks
                if hook != "encrypt"
            ]

            if "sd-encrypt" not in hooks:
                hooks.append("sd-encrypt")

        else:
            hooks = [
                hook
                for hook in hooks
                if hook != "sd-encrypt"
            ]

            if "encrypt" not in hooks:
                hooks.append("encrypt")

        replacement = (
            "HOOKS=(" +
            " ".join(hooks) +
            ")"
        )

        text = (
            text[:match.start()] +
            replacement +
            text[match.end():]
        )

        conf.write_text(
            text,
            encoding="utf-8",
        )

        self.log(
            "Configured encrypted-root mkinitcpio hooks."
        )
        self.log(
            "Final HOOKS=(" +
            " ".join(hooks) +
            ")"
        )

    # ------------------------------------------------------------------
    # Kernel command line
    # ------------------------------------------------------------------

    def kernel_cmdline(self):
        root_uuid = self.block_uuid(
            self.mapped_root or
            self.root_partition
        )

        # grub-mkconfig supplies the root=UUID argument itself. Adding the
        # root UUID here causes duplicate root= arguments in generated GRUB.
        # Keep the installed boot quiet: a black Plymouth screen hides the
        # kernel and systemd command output until the graphical greeter starts.
        args = [DEFAULT_KERNEL_CMDLINE]

        if self.encryption_enabled():
            luks_uuid = self.block_uuid(
                self.root_partition
            )

            conf = (
                self.target /
                "etc/mkinitcpio.conf"
            )

            text = conf.read_text(
                encoding="utf-8",
                errors="replace",
            )

            if "sd-encrypt" in text:
                args.insert(
                    0,
                    f"rd.luks.name="
                    f"{luks_uuid}=mulios-root",
                )
            else:
                args.insert(
                    0,
                    "cryptdevice="
                    f"UUID={luks_uuid}:"
                    "mulios-root",
                )

        return " ".join(arg for arg in args if arg)

    # ------------------------------------------------------------------
    # Bootloader
    # ------------------------------------------------------------------

    def configure_grub(self):
        self.log("Installing GRUB...")

        self.pacman_install([
            "grub",
            "efibootmgr",
            "os-prober",
        ])

        # UEFI NVRAM is a property of the running firmware session, not the
        # installed root filesystem. Expose the live system's /sys tree to the
        # target with a recursive bind mount so efivarfs and all of its
        # submounts are visible inside arch-chroot.
        #
        # A plain bind of /sys/firmware/efi/efivars is fragile: efivarfs is a
        # special virtual filesystem and some live environments/chroot
        # combinations do not report that bind mount as expected. A recursive
        # bind of /sys is the robust Arch-supported approach.
        live_sys = Path("/sys")
        target_sys = self.target / "sys"

        if not live_sys.is_dir():
            raise InstallError(
                "The live environment has no /sys filesystem. "
                "Cannot configure UEFI boot support."
            )

        live_efivars = live_sys / "firmware/efi/efivars"

        if not live_efivars.is_dir():
            raise InstallError(
                "UEFI efivarfs is unavailable in the live environment. "
                "Boot the MuliOS installer in UEFI mode."
            )

        live_efivars_fstype = self.run_command(
            [
                "findmnt",
                "-n",
                "-o",
                "FSTYPE",
                str(live_efivars),
            ],
            check=False,
        ).strip()

        if live_efivars_fstype != "efivarfs":
            self.log(
                "efivarfs is not mounted in the live environment; "
                "attempting to mount it."
            )
            self.run_command(
                [
                    "mount",
                    "-t",
                    "efivarfs",
                    "efivarfs",
                    str(live_efivars),
                ]
            )

            live_efivars_fstype = self.run_command(
                [
                    "findmnt",
                    "-n",
                    "-o",
                    "FSTYPE",
                    str(live_efivars),
                ],
                check=False,
            ).strip()

        if live_efivars_fstype != "efivarfs":
            raise InstallError(
                "UEFI efivarfs could not be mounted in the live "
                "environment. Cannot access UEFI NVRAM."
            )

        target_sys.mkdir(parents=True, exist_ok=True)

        target_sys_fstype = self.run_command(
            [
                "findmnt",
                "-n",
                "-o",
                "FSTYPE",
                str(target_sys),
            ],
            check=False,
        ).strip()

        if target_sys_fstype != "sysfs":
            self.run_command(
                [
                    "mount",
                    "--rbind",
                    str(live_sys),
                    str(target_sys),
                ]
            )

            self.run_command(
                [
                    "mount",
                    "--make-rslave",
                    str(target_sys),
                ],
                check=False,
            )

        target_efivars = target_sys / "firmware/efi/efivars"
        target_efivars_fstype = self.run_command(
            [
                "findmnt",
                "-n",
                "-o",
                "FSTYPE",
                str(target_efivars),
            ],
            check=False,
        ).strip()

        if target_efivars_fstype != "efivarfs":
            raise InstallError(
                "UEFI efivarfs is not visible inside the installed "
                "system. Cannot safely configure firmware boot support."
            )

        self.log(
            "UEFI efivarfs is available inside the installer target."
        )

        # Install the EFI files without asking grub-install to modify NVRAM.
        # This makes the installation resilient: even firmware with broken,
        # locked, full, or unavailable NVRAM still receives a bootable GRUB
        # installation and the standard fallback path below.
        self.chroot([
            "grub-install",
            "--target=x86_64-efi",
            "--efi-directory=/boot",
            "--bootloader-id=MuliOS",
            "--recheck",
            "--no-nvram",
        ])

        loader = self.target / "boot/EFI/MuliOS/grubx64.efi"
        if not loader.is_file():
            raise InstallError(
                "GRUB EFI loader was not installed at "
                "/boot/EFI/MuliOS/grubx64.efi."
            )

        esp_partition = str(
            disk_plan.partition_number(
                self.boot_partition or "",
                self.selected_disk or self.disk(),
            )
        )

        # Also install the standard removable-media fallback. In dual-boot
        # mode never overwrite an existing fallback loader owned by another OS.
        fallback = self.target / "boot/EFI/BOOT/BOOTX64.EFI"
        if self.install_mode() == "alongside" and fallback.exists():
            self.log(
                "Dual-boot mode: keeping existing fallback loader "
                "/boot/EFI/BOOT/BOOTX64.EFI."
            )
        else:
            fallback.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(loader, fallback)

            if not fallback.is_file() or fallback.stat().st_size == 0:
                raise InstallError(
                    "GRUB fallback EFI loader was not installed at "
                    "/boot/EFI/BOOT/BOOTX64.EFI."
                )

        # Create the firmware boot entry explicitly. NVRAM failures must not
        # abort an otherwise bootable installation: the fallback loader is
        # installed immediately below and is sufficient for firmware that does
        # not preserve or expose boot variables.
        efibootmgr_output = self.chroot(
            ["efibootmgr", "-v"],
            check=False,
        )
        entries, _ = parse_efibootmgr_output(efibootmgr_output)
        existing_muli = [
            entry for entry in entries if entry["label"].strip() == "MuliOS"
        ]

        if not existing_muli:
            created = False

            for extra_args in (
                [],
                ["-e", "3"],
            ):
                try:
                    self.chroot([
                        "efibootmgr",
                        "--create",
                        "--disk",
                        self.selected_disk,
                        "--part",
                        esp_partition,
                        "--label",
                        "MuliOS",
                        "--loader",
                        r"\EFI\MuliOS\grubx64.efi",
                        *extra_args,
                    ])
                    created = True
                    break
                except InstallError as exc:
                    self.log(
                        "UEFI NVRAM entry creation attempt failed: "
                        f"{exc}"
                    )

            if created:
                efibootmgr_output = self.chroot(
                    ["efibootmgr", "-v"],
                    check=False,
                )

        target_number, boot_order = plan_mulios_boot_order(efibootmgr_output)
        if target_number:
            self.log(
                "MuliOS UEFI firmware boot entry is available: "
                f"Boot{target_number}."
            )
            # Put MuliOS first so a cold boot starts the installed system,
            # not the live USB entry or another OS. Keep other entries after
            # it so dual-boot systems stay reachable.
            order_arg = ",".join(boot_order)
            order_result = self.chroot(
                ["efibootmgr", "--bootorder", order_arg],
                check=False,
            )
            verified_output = self.chroot(
                ["efibootmgr", "-v"],
                check=False,
            )
            _, verified_order = parse_efibootmgr_output(verified_output)
            if verified_order and verified_order[0] == target_number:
                self.log(
                    "Set UEFI BootOrder with MuliOS first: "
                    + ",".join(verified_order)
                )
            else:
                self.log(
                    "WARNING: UEFI BootOrder could not be verified after "
                    f"setting {order_arg!r} (result: {order_result.strip()!r}). "
                    "The fallback loader remains bootable."
                )

            # Some firmware caches the previous boot order until a power
            # cycle. BootNext makes an immediate restart enter MuliOS too.
            try:
                self.chroot(
                    ["efibootmgr", "--bootnext", target_number],
                    check=True,
                )
                self.log(
                    "Set one-time UEFI BootNext to MuliOS "
                    f"(Boot{target_number}) for the next restart."
                )
            except InstallError as exc:
                self.log(
                    "WARNING: could not set UEFI BootNext for MuliOS: "
                    f"{exc}"
                )
        else:
            self.log(
                "WARNING: UEFI NVRAM boot entry could not be created. "
                "The installed MuliOS system remains bootable through "
                "the standard EFI fallback path "
                "(\\EFI\\BOOT\\BOOTX64.EFI)."
            )

        # Enable GRUB's OS detection so installed Linux systems on other
        # partitions are discovered and added to the boot menu.
        grub_default = self.target / "etc/default/grub"

        if grub_default.exists():
            text = grub_default.read_text(
                encoding="utf-8",
                errors="replace",
            )
        else:
            text = ""


        cmdline = self.kernel_cmdline()

        if grub_default.exists():
            text = grub_default.read_text(
                encoding="utf-8",
                errors="replace",
            )

            text = re.sub(
                r'(?m)^#?\s*GRUB_DISTRIBUTOR=.*$',
                'GRUB_DISTRIBUTOR="MuliOS"',
                text,
            )

            if not re.search(r'(?m)^GRUB_DISTRIBUTOR=', text):
                text += '\nGRUB_DISTRIBUTOR="MuliOS"\n'

            # Always show the GRUB menu. Arch defaults may hide the menu,
            # which makes a successful GRUB installation look like it was
            # skipped entirely.
            grub_menu_settings = {
                "GRUB_DEFAULT": "0",
                "GRUB_TIMEOUT": "5",
                "GRUB_TIMEOUT_STYLE": "menu",
            }
            for key, value in grub_menu_settings.items():
                line_value = f"{key}={value}"
                text = re.sub(
                    rf"(?m)^#?\\s*{re.escape(key)}=.*$",
                    line_value,
                    text,
                )
                if not re.search(rf"(?m)^{re.escape(key)}=", text):
                    text += f"\n{line_value}\n"

            line = f'GRUB_CMDLINE_LINUX_DEFAULT="{cmdline}"'
            text = re.sub(
                r'(?m)^#?\s*GRUB_CMDLINE_LINUX_DEFAULT=.*$',
                line,
                text,
            )

            if not re.search(r'(?m)^GRUB_CMDLINE_LINUX_DEFAULT=', text):
                text += f'\n{line}\n'

            # Detect other installed operating systems for dual-boot menus.
            text = re.sub(
                r'(?m)^#?\s*GRUB_DISABLE_OS_PROBER=.*$',
                'GRUB_DISABLE_OS_PROBER=false',
                text,
            )
            if not re.search(r'(?m)^GRUB_DISABLE_OS_PROBER=', text):
                text += '\nGRUB_DISABLE_OS_PROBER=false\n'

            grub_default.write_text(text, encoding="utf-8")

        # Make os-prober executable so GRUB lists other installed systems.
        grub_scripts = self.target / "etc/grub.d"
        if grub_scripts.is_dir():
            for script in grub_scripts.glob("*os-prober*"):
                if script.is_file():
                    try:
                        script.chmod(script.stat().st_mode | 0o111)
                    except OSError:
                        pass

        # Generate GRUB configuration. A stale executable in /etc/grub.d can
        # return 127 and abort an otherwise valid installation; retry once
        # after disabling the offending os-prober script.
        self.chroot([
            "sh",
            "-c",
            "command -v grub-mkconfig >/dev/null && command -v grub-probe >/dev/null",
        ])

        grub_config_command = [
            "grub-mkconfig",
            "-o",
            "/boot/grub/grub.cfg",
        ]

        try:
            self.chroot(grub_config_command)
        except InstallError as exc:
            stale_os_prober = self.target / "etc/grub.d/30_os-prober"
            if stale_os_prober.exists() and os.access(stale_os_prober, os.X_OK):
                mode = stale_os_prober.stat().st_mode
                stale_os_prober.chmod(mode & ~0o111)
                self.log("Disabled stale /etc/grub.d/30_os-prober and retrying grub-mkconfig.")
                self.chroot(grub_config_command)
            else:
                raise exc

        grub_cfg = self.target / "boot/grub/grub.cfg"
        if not grub_cfg.is_file() or grub_cfg.stat().st_size == 0:
            raise InstallError("GRUB configuration was not generated.")

        self.log("GRUB fallback loader and configuration verified.")

    def verify_selected_kernel(self):
        kernel_name, initramfs_name = self.kernel_paths()
        kernel = self.target / "boot" / kernel_name
        initramfs = self.target / "boot" / initramfs_name
        modules = self.target / "usr/lib/modules" / str(self.kernel_release or "")

        for path, description in (
            (kernel, "kernel image"),
            (initramfs, "initramfs"),
            (modules / "vmlinuz", "matching kernel module image"),
            (modules / "pkgbase", "kernel package metadata"),
        ):
            if not path.is_file() or path.stat().st_size == 0:
                raise InstallError(
                    f"Installed MuliOS {description} is missing or empty: {path}"
                )

        package = (modules / "pkgbase").read_text(encoding="utf-8").strip()
        if package != self.kernel_package:
            raise InstallError(
                f"Kernel package mismatch: expected {self.kernel_package}, found {package}."
            )

        self.log(
            f"Verified kernel {self.kernel_release} ({self.kernel_package}), "
            f"{kernel}, and {initramfs}."
        )

    def configure_bootloader(self):
        self.log("Bootloader is fixed to GRUB.")
        self.verify_selected_kernel()
        self.configure_grub()
        self.progress.emit(90)

    # ------------------------------------------------------------------
    # Network
    # ------------------------------------------------------------------

    def enable_services(self):
        self.log(
            "Configuring NetworkManager..."
        )

        self.pacman_install(
            ["networkmanager"]
        )

        mode = str(
            self.state.get(
                "network_mode",
                "networkmanager",
            )
        ).strip().lower()

        if mode == "copy_iso":
            source_dir = (
                Path(
                    "/etc/NetworkManager/"
                    "system-connections"
                )
            )

            target_dir = (
                self.target /
                "etc/NetworkManager/"
                "system-connections"
            )

            if source_dir.exists():
                target_dir.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                for item in source_dir.iterdir():
                    if item.is_file():
                        shutil.copy2(
                            item,
                            target_dir /
                            item.name,
                        )

                        os.chmod(
                            target_dir /
                            item.name,
                            0o600,
                        )

                self.log(
                    "Copied live NetworkManager "
                    "system connections."
                )

        self.chroot(
            [
                "systemctl",
                "enable",
                "NetworkManager",
            ]
        )

        # COSMIC desktop system integration services. These units are shipped
        # in the target rootfs; log each enablement explicitly.
        for unit in (
            "bluetooth",
            "upower",
            "power-profiles-daemon",
            "udisks2",
            "NetworkManager-dispatcher",
            "cosmic-greeter",
        ):
            self.chroot(
                ["systemctl", "enable", unit],
                check=False,
            )
            self.log(f"Enabled system service: {unit}")

    # ------------------------------------------------------------------
    # Initramfs / finalization
    # ------------------------------------------------------------------

    def generate_initramfs(self):
        self.log(
            "Generating initramfs..."
        )

        self.chroot(
            [
                "mkinitcpio",
                "-P",
            ]
        )

        self.progress.emit(97)

    def finalize(self):
        self.log(
            "Finalizing installed MuliOS..."
        )

        machine_id = (
            self.target /
            "etc/machine-id"
        )

        if machine_id.exists():
            machine_id.unlink()

        self.chroot(
            [
                "systemd-machine-id-setup",
            ]
        )

        # Rebuild the freedesktop application database only after every
        # package and MuliOS desktop entry has been installed. COSMIC
        # reads application entries directly, and other launchers use this
        # cache for MIME and launch metadata.
        application_entries = self.target / "usr/share/applications"
        if application_entries.is_dir():
            for desktop_file in application_entries.glob("*.desktop"):
                try:
                    os.chmod(desktop_file, 0o644)
                except OSError:
                    pass

        self.chroot(
            [
                "update-desktop-database",
                "-q",
                "/usr/share/applications",
            ],
            check=False,
        )
        self.log(
            "Updated desktop application database after installing all "
            "MuliOS applications."
        )

        self.write_file(
            self.target /
            "etc/mulios-installer-release",
            "native-installer\n",
        )

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def cleanup_mounts(self):
        if not self.mounts_active:
            return

        self.log("Cleaning up mounted filesystems...")

        # Unmount nested virtual filesystems first.
        cleanup_targets = [
            self.target / "dev",
            self.target / "proc",
            self.target / "sys",
            self.target / "run",
        ]

        for mountpoint in cleanup_targets:
            try:
                self.run_command(
                    [
                        "umount",
                        "-R",
                        str(mountpoint),
                    ],
                    check=False,
                )
            except Exception as exc:
                self.log(
                    f"Cleanup warning for {mountpoint}: "
                    f"{type(exc).__name__}: {exc}"
                )

        # Then unmount EFI.
        try:
            self.run_command(
                [
                    "umount",
                    str(self.target / "boot"),
                ],
                check=False,
            )
        except Exception as exc:
            self.log(
                "Cleanup warning for EFI mount: "
                f"{type(exc).__name__}: {exc}"
            )

        # Finally unmount the root filesystem.
        try:
            self.run_command(
                [
                    "umount",
                    "-R",
                    str(self.target),
                ],
                check=False,
            )
        except Exception as exc:
            self.log(
                "Cleanup warning for root mount: "
                f"{type(exc).__name__}: {exc}"
            )

        self.mounts_active = False
        self.log("Filesystem cleanup finished.")

    # ------------------------------------------------------------------
    # Main installation sequence
    # ------------------------------------------------------------------

    def run(self):
        self.initialize_log()

        self.install_started_at = datetime.now(timezone.utc)

        try:
            self.log("=== MuliOS Native Installer ===")
            self.log("Starting installation.")
            self.log(
                "Start time (UTC): "
                f"{self.install_started_at.isoformat(timespec='seconds')}"
            )
            self.log(f"Installer PID: {os.getpid()}")
            self.log(f"Running as UID: {os.geteuid()}")
            self.log(f"Target mountpoint: {self.target}")
            safe_state = dict(self.state)

            for secret_key in (
                "password",
                "user_password",
                "root_password",
                "encryption_password",
                "encryption_passphrase",
                "passphrase",
            ):
                if secret_key in safe_state:
                    safe_state[secret_key] = "<redacted>"

            self.log(
                f"Installation state: {safe_state}"
            )

            self.require_root()

            self.log("Root privilege check passed.")

            if not self.is_uefi():
                raise InstallError(
                    "MuliOS currently requires "
                    "a UEFI boot environment."
                )

            self.log("UEFI check passed.")

            disk = self.disk()

            boot, root = (
                self.partition_disk()
            )

            mapped_root = (
                self.prepare_encryption(
                    root
                )
            )

            self.format_filesystems(
                boot,
                root,
                mapped_root,
            )

            self.mount_filesystems(
                boot,
                root,
                mapped_root,
            )

            # Apply the selected profile to the live system before it is copied.
            self.apply_live_profile()

            # Install the kernel image before copying the live airootfs.
            # The kernel lives outside /run/archiso/airootfs, so rsync cannot
            # provide it as part of the copied root filesystem.
            self.install_kernel_image()
            self.copy_system()
            self.configure_kernel()

            self.configure_fstab(
                boot,
                root,
                mapped_root,
            )
            self.progress.emit(48)

            self.configure_identity()
            self.progress.emit(51)

            self.configure_initramfs_encryption()
            self.progress.emit(53)

            self.prepare_network()
            self.progress.emit(56)

            self.progress.emit(61)

            self.create_user()
            self.progress.emit(65)

            self.configure_root_account()
            self.progress.emit(67)

            self.configure_desktop()
            self.progress.emit(73)

            self.install_extra_packages()
            self.install_profile_packages()
            self.install_hardware_drivers()
            self.progress.emit(77)

            self.progress.emit(81)

            self.configure_mupdate()
            self.progress.emit(84)

            self.configure_swap()
            self.progress.emit(86)

            self.enable_services()
            self.enable_profile_services()
            self.progress.emit(93)

            # Generate initramfs for the profile-installed kernel before
            # creating GRUB entries. GRUB must never be generated against a
            # stale or incomplete kernel installation.
            self.generate_initramfs()
            self.configure_bootloader()

            self.finalize()
            self.progress.emit(99)

            self.cleanup_mounts()

            self.close_encryption()

            self.progress.emit(100)

            self.log(
                "=== Installation completed successfully ==="
            )

            self.finished_ok.emit()

        except Exception as exc:
            error_type = type(exc).__name__
            error_message = str(exc)

            self.log("")
            self.log("=" * 80)
            self.log("=== INSTALLATION FAILED ===")
            self.log(
                f"{error_type}: {error_message}"
            )
            self.log("Full Python traceback:")
            self.log(traceback.format_exc())
            self.log("=" * 80)

            try:
                self.log("Starting failure cleanup...")
                self.cleanup_mounts()
                self.log("Mount cleanup completed.")
            except Exception as cleanup_exc:
                self.log(
                    "Cleanup error: "
                    f"{type(cleanup_exc).__name__}: "
                    f"{cleanup_exc}"
                )

            try:
                self.close_encryption()
                self.log("Encryption cleanup completed.")
            except Exception as encryption_exc:
                self.log(
                    "Encryption cleanup error: "
                    f"{type(encryption_exc).__name__}: "
                    f"{encryption_exc}"
                )

            self.log("=== Installer stopped after failure ===")

            self.failed.emit(
                f"{error_type}: {error_message}"
            )

        finally:
            self.install_finished_at = datetime.now(timezone.utc)
            started = self.install_started_at
            if started is not None:
                duration = self.install_finished_at - started
                status = "FAILED" if "error_type" in locals() else "SUCCESS"
                self.log("=== Installation end ===")
                self.log(
                    "End time (UTC): "
                    f"{self.install_finished_at.isoformat(timespec='seconds')}"
                )
                self.log(f"Final status: {status}")
                self.log(f"Duration: {duration.total_seconds():.1f} seconds")

