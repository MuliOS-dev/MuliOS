"""Tests for dual-boot planning, driver detection and the graphical greeter."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from backend import disk_plan  # noqa: E402
from backend import native_installer_worker as nw  # noqa: E402
from pages.disk_page import DiskPage  # noqa: E402

APP = QApplication.instance() or QApplication([])
GIB = 1024 ** 3


def sample_layout(free_size=40 * GIB, include_esp=True):
    partitions = [
        {
            "path": "/dev/sda2",
            "name": "sda2",
            "number": 2,
            "size": 100 * GIB,
            "fstype": "ext4",
            "parttype": "0fc63daf-8483-4772-8e79-3d69d8477de4",
            "parttypename": "Linux filesystem",
            "label": "OtherLinux",
            "mountpoints": [],
            "is_esp": False,
        }
    ]
    if include_esp:
        partitions.insert(
            0,
            {
                "path": "/dev/sda1",
                "name": "sda1",
                "number": 1,
                "size": 1 * GIB,
                "fstype": "vfat",
                "parttype": disk_plan.ESP_TYPE_GUID,
                "parttypename": "EFI System",
                "label": "EFI",
                "mountpoints": [],
                "is_esp": True,
            },
        )
    start = 200 * GIB + 1024 * 1024
    return {
        "disk": "/dev/sda",
        "size": 300 * GIB,
        "partitions": partitions,
        "free_regions": [
            {"start": start, "end": start + free_size, "size": free_size}
        ],
    }


class DiskPlanTests(unittest.TestCase):
    def test_parse_parted_free_keeps_unallocated_regions(self):
        output = (
            "BYT;\\n"
            "/dev/sda:500107862016B:scsi:512:512:gpt:ATA:;\\n"
            "1:1048576B:1074790399B:1073741824B:fat32:EFI:;\n"
            "2:1074790400B:2148524031B:1073733632B:ext4::;\n"
            "3:2148524032B:53687091199B:32238567168B:free;\n"
        )
        regions = disk_plan.parse_parted_free(output)
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0]["start"], 2148524032)
        self.assertEqual(regions[0]["end"], 53687091199)

    def test_plan_reuses_existing_esp_and_picks_largest_free_region(self):
        layout = sample_layout(free_size=40 * GIB)
        layout["free_regions"].append(
            {
                "start": 250 * GIB,
                "end": 280 * GIB,
                "size": 30 * GIB,
            }
        )
        plan = disk_plan.plan_alongside_install(layout)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["esp"]["path"], "/dev/sda1")
        self.assertEqual(plan["root_size"], 40 * GIB)
        self.assertEqual(plan["root_start"] % disk_plan.ALIGN_BYTES, 0)

    def test_plan_rejects_missing_esp_or_space(self):
        no_esp = disk_plan.plan_alongside_install(sample_layout(include_esp=False))
        self.assertFalse(no_esp["ok"])
        self.assertIn("EFI System Partition", no_esp["error"])

        small = disk_plan.plan_alongside_install(sample_layout(free_size=10 * GIB))
        self.assertFalse(small["ok"])
        self.assertIn("Not enough unallocated space", small["error"])

    def test_partition_number_handles_nvme_and_sata(self):
        self.assertEqual(disk_plan.partition_number("/dev/nvme0n1p2", "/dev/nvme0n1"), 2)
        self.assertEqual(disk_plan.partition_number("/dev/sda1", "/dev/sda"), 1)

    def test_layout_from_lsblk_marks_esp(self):
        lsblk = """{
          "blockdevices": [{
            "name": "sda", "path": "/dev/sda", "size": 200000000000,
            "type": "disk", "children": [
              {"name": "sda1", "path": "/dev/sda1", "size": 1073741824,
               "type": "part", "fstype": "vfat",
               "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
               "parttypename": "EFI System", "label": "EFI", "mountpoints": []},
              {"name": "sda2", "path": "/dev/sda2", "size": 100000000000,
               "type": "part", "fstype": "ext4",
               "parttype": "0fc63daf-8483-4772-8e79-3d69d8477de4",
               "parttypename": "Linux filesystem", "label": "", "mountpoints": ["/"]}
            ]
          }]
        }"""
        layout = disk_plan.layout_from_commands("/dev/sda", lsblk, "")
        self.assertEqual(len(layout["partitions"]), 2)
        self.assertTrue(layout["partitions"][0]["is_esp"])
        self.assertFalse(layout["partitions"][1]["is_esp"])


class DriverDetectionTests(unittest.TestCase):
    def test_intel_amd_nvidia_broadcom_audio_mapping(self):
        intel = (
            '00:02.0 VGA compatible controller [0300]: Intel Corporation '
            'Raptor Lake-P [Iris Xe Graphics] [8086:a7a0] (rev 04)\\n'
            '00:1f.3 Audio device [0403]: Intel Corporation Raptor Lake cAVS [8086:51ca]\\n'
        )
        packages = nw.driver_packages_for_lspci(intel)
        self.assertIn("vulkan-intel", packages)
        self.assertIn("intel-media-driver", packages)
        self.assertIn("libva-intel-driver", packages)
        self.assertIn("alsa-ucm-conf", packages)
        self.assertIn("sof-firmware", packages)

        amd = (
            '03:00.0 VGA compatible controller [0300]: Advanced Micro Devices, Inc. '
            '[Radeon RX 7600] [1002:7480]\\n'
        )
        self.assertIn("vulkan-radeon", nw.driver_packages_for_lspci(amd))

        nvidia = (
            '01:00.0 3D controller [0302]: NVIDIA Corporation AD107M '
            '[GeForce RTX 4050 Max-Q] [10de:28e1]\\n'
        )
        nv = nw.driver_packages_for_lspci(nvidia)
        self.assertIn("nvidia-open-dkms", nv)
        self.assertIn("nvidia-utils", nv)

        wifi = (
            '02:00.0 Network controller [0280]: Broadcom Inc. and subsidiaries '
            'BCM4360 802.11ac [14e4:43a0]\\n'
        )
        self.assertIn("broadcom-wl-dkms", nw.driver_packages_for_lspci(wifi))

    def test_empty_or_unknown_lspci_has_no_packages(self):
        self.assertEqual(nw.driver_packages_for_lspci(""), [])
        self.assertEqual(
            nw.driver_packages_for_lspci("00:00.0 Host bridge: Unknown [ffff:0000]"),
            [],
        )


class GraphicalGreeterContractTests(unittest.TestCase):
    def test_worker_writes_graphical_cosmic_greeter_without_autologin(self):
        self.assertIn("cosmic-greeter-start", nw.GREETER_CONFIG_TOML)
        self.assertIn("service = \"login\"", nw.GREETER_CONFIG_TOML)
        self.assertIn("user = \"cosmic-greeter\"", nw.GREETER_CONFIG_TOML)
        self.assertNotIn("regreet", nw.GREETER_CONFIG_TOML)
        self.assertNotIn("initial_session", nw.GREETER_CONFIG_TOML)
        worker = nw.InstallWorker({"install_mode": "erase"})
        self.assertEqual(worker.install_mode(), "erase")


class UefiBootOrderTests(unittest.TestCase):
    def test_parse_and_plan_puts_mulios_first_and_keeps_other_entries(self):
        output = """BootCurrent: 0003
BootOrder: 0003,0001,0000
Boot0000* Windows Boot Manager\tHD(1,GPT,aaaa,0x800,0x100000)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)
Boot0001* MuliOS\tHD(1,GPT,bbbb,0x800,0x100000)/File(\\EFI\\MuliOS\\grubx64.efi)
Boot0003* UEFI: SanDisk USB\tPciRoot(0x0)/Pci(0x14,0x0)/USB(1,0)
"""
        entries, order = nw.parse_efibootmgr_output(output)
        self.assertEqual([entry["number"] for entry in entries], ["0000", "0001", "0003"])
        self.assertEqual(entries[1]["label"], "MuliOS")
        self.assertEqual(order, ["0003", "0001", "0000"])
        target, planned = nw.plan_mulios_boot_order(output)
        self.assertEqual(target, "0001")
        self.assertEqual(planned, ["0001", "0003", "0000"])

    def test_plan_prefers_new_entry_and_handles_missing_mulios(self):
        output = """BootOrder: 0002,0000
Boot0000* Windows Boot Manager
Boot0002* Linux
"""
        target, planned = nw.plan_mulios_boot_order(output)
        self.assertIsNone(target)
        self.assertEqual(planned, ["0002", "0000"])
        target, planned = nw.plan_mulios_boot_order(output, preferred="0004")
        self.assertIsNone(target)
        self.assertEqual(planned, ["0002", "0000"])

    def test_default_kernel_cmdline_is_quiet_and_black(self):
        self.assertIn("quiet", nw.DEFAULT_KERNEL_CMDLINE)
        self.assertIn("splash", nw.DEFAULT_KERNEL_CMDLINE)
        self.assertIn("systemd.show_status=false", nw.DEFAULT_KERNEL_CMDLINE)
        self.assertIn("vt.global_cursor_default=0", nw.DEFAULT_KERNEL_CMDLINE)


class DiskPageTests(unittest.TestCase):
    def test_mode_selection_and_validation(self):
        disk = {
            "path": "/dev/sda",
            "size": "300G",
            "model": "Test Disk",
            "removable": False,
            "transport": "sata",
            "mountpoints": [],
            "partitions": sample_layout()["partitions"],
            "free_bytes": 40 * GIB,
            "layout": sample_layout(),
        }
        with mock.patch("pages.disk_page.list_disks", return_value=[disk]):
            page = DiskPage()
            self.addCleanup(page.deleteLater)
        self.assertEqual(page.selected_mode(), "erase")
        self.assertIsNone(page.selected_disk())
        page.disk_list.setCurrentRow(0)
        self.assertEqual(page.selected_disk(), "/dev/sda")
        self.assertTrue(page.validate()[0])
        page.mode_combo.setCurrentIndex(1)
        self.assertEqual(page.selected_mode(), "alongside")
        self.assertTrue(page.validate()[0], page.validate()[1])
        self.assertIn("alongside", page.mode_summary().lower())

        disk["layout"] = sample_layout(free_size=8 * GIB)
        with mock.patch("pages.disk_page.list_disks", return_value=[disk]):
            page.refresh_disks()
        page.disk_list.setCurrentRow(0)
        page.mode_combo.setCurrentIndex(1)
        ok, message = page.validate()
        self.assertFalse(ok)
        self.assertIn("Not enough unallocated space", message)


if __name__ == "__main__":
    unittest.main()
