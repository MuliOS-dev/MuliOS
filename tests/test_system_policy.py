#!/usr/bin/env python3
"""Tests for the MuliOS 27 System Policy Engine."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "profile" / "airootfs" / "usr" / "lib"
import sys

sys.path.insert(0, str(LIB))

from mulios_policy import cli, core, domains, engine  # noqa: E402


class PolicyTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "root"
        self.root.mkdir()
        self.old_env = dict(os.environ)
        os.environ["MULIOS_POLICY_SYSROOT"] = str(self.root)
        os.environ["MULIOS_POLICY_KERNEL_RELEASE"] = "7.3.10-MULIOS"
        os.environ["MULIOS_POLICY_ARCH"] = "x86_64"
        self.bin_dir = Path(self.tmp.name) / "bin"
        self.bin_dir.mkdir()
        os.environ["PATH"] = f"{self.bin_dir}:{self.old_env.get('PATH', '')}"
        self.write_file("/proc/cpuinfo", "vendor_id : GenuineIntel\nflags : fpu vme\n")
        self.write_file("/proc/filesystems", "nodev\tsysfs\n\text4\n\tbtrfs\n")

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self.old_env)
        self.tmp.cleanup()

    def write_file(self, path: str, content: str) -> Path:
        target = self.root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def write_script(self, name: str, content: str) -> Path:
        path = self.bin_dir / name
        path.write_text(content, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def setup_cpu(self) -> None:
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
            "performance powersave\n",
        )
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave\n"
        )


class HardwareKernelTests(PolicyTestBase):
    def test_plan_apply_verify_drift_migrate_rollback(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        engine.validate_plan(plan)
        self.assertEqual(
            [(a["kind"], a["target"], a["value"]) for a in plan["actions"]],
            [("sysctl", "vm.swappiness", "10"), ("cpu_governor", "cpufreq", "performance")],
        )
        result = engine.apply_plan(plan)
        self.assertEqual(result["verification"], "passed")
        engine.save_requested(plan)
        self.assertEqual(core.read_sysctl("vm.swappiness"), "10")
        self.assertEqual(core.active_governors(), {"cpu0": "performance"})
        self.assertEqual(engine.drift(), [])
        config = (self.root / "etc/sysctl.d/90-mulios-policy.conf").read_text()
        self.assertIn("vm.swappiness = 10", config)

        self.write_file("/proc/sys/vm/swappiness", "60\n")
        drift = engine.drift()
        self.assertEqual(len(drift), 1)
        migration = engine.migrate("27.01.01-stable")
        self.assertTrue(migration["verified"])
        self.assertEqual(core.read_sysctl("vm.swappiness"), "10")

        rollback = engine.rollback(result["journal_id"])
        self.assertEqual(rollback["status"], "rolled-back")
        self.assertEqual(core.read_sysctl("vm.swappiness"), "60")
        self.assertEqual(core.active_governors(), {"cpu0": "powersave"})
        journal = json.loads(
            (self.root / f"var/lib/mulios-policy/journal/{result['journal_id']}.json").read_text()
        )
        self.assertEqual(journal["status"], "rolled-back")

    def test_unavailable_governor_and_unknown_profile_are_not_applied(self) -> None:
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
            "powersave\n",
        )
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave\n"
        )
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        self.assertEqual([a["kind"] for a in plan["actions"]], ["sysctl"])
        self.assertTrue(any(item["kind"] == "cpu_governor" for item in plan["skipped"]))
        self.assertFalse(plan["blocked"])

        blocked = domains.build_plan("hardware_kernel", {"profile": "made-up"})
        self.assertTrue(blocked["blocked"])
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(blocked)

    def test_plan_avoids_redundant_settings_and_rejects_unknown_sysctl(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "10\n")
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "performance\n"
        )
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        self.assertEqual(plan["actions"], [])
        self.assertEqual(len(plan["skipped"]), 2)
        with self.assertRaises(core.PolicyError):
            core.validate_sysctl("kernel.random.fake", 1)

    def test_apply_failure_rolls_back_state(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        self.write_script(
            "pacman",
            "#!/bin/sh\n"
            "echo \"$*\" >> \"${PACMAN_LOG}\"\n"
            "case \"$1\" in\n"
            "  -Q) exit 1 ;;\n"
            "  -Si) exit 0 ;;\n"
            "  -S) exit 1 ;;\n"
            "esac\n",
        )
        os.environ["PACMAN_LOG"] = str(Path(self.tmp.name) / "pacman.log")
        plan = domains.build_plan("software_bundles", {"bundles": ["development"]})
        self.assertEqual([a["target"] for a in plan["actions"]], ["git", "base-devel"])
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)
        state = core.load_state()
        self.assertEqual(state.get("managed_packages"), None)
        journals = core.load_journals()
        self.assertEqual(journals[-1]["status"], "rolled-back")

    def test_validate_rejects_unmanaged_file_target(self) -> None:
        plan = {
            "schema_version": 1,
            "domain": "essential_desktop",
            "requested": {},
            "available": {},
            "actions": [
                {"kind": "file", "target": "/etc/passwd", "value": "x", "reason": "test"}
            ],
            "skipped": [],
            "warnings": [],
            "blocked": False,
        }
        with self.assertRaises(core.PolicyError):
            engine.validate_plan(plan)


class WorkloadAndBundleTests(PolicyTestBase):
    def test_workload_domain_uses_real_profile_command(self) -> None:
        log = Path(self.tmp.name) / "profile.log"
        state_file = Path(self.tmp.name) / "active"
        state_file.write_text("casual", encoding="utf-8")
        self.write_script(
            "mulios-profile",
            "#!/bin/sh\n"
            f"echo \"$*\" >> \"{log}\"\n"
            "case \"$1\" in\n"
            "  list) printf 'gaming\\ncasual\\n' ;;\n"
            "  status) printf '{\"active_profile\":\"%s\",\"pending\":false,\"kernel_release\":\"7.3.10-MULIOS\",\"scheduler\":{\"active\":null,\"profile\":\"EEVDF\",\"scxctl_available\":false}}\\n' \"$(cat " + str(state_file) + ")\" ;;\n"
            "  apply) printf '%s' \"$2\" > " + str(state_file) + " ; echo applied ;;\n"
            "  reset) printf 'none' > " + str(state_file) + " ;;\n"
            "esac\n",
        )
        plan = domains.build_plan("workload_profiles", {"workload": "gaming"})
        self.assertFalse(plan["blocked"])
        self.assertEqual(plan["actions"][0]["kind"], "profile-apply")
        result = engine.apply_plan(plan)
        self.assertEqual(result["verification"], "passed")
        self.assertEqual(state_file.read_text(), "gaming")
        self.assertEqual(engine.drift(), [])
        self.assertIn("apply gaming", log.read_text())

        rollback = engine.rollback(result["journal_id"])
        self.assertEqual(rollback["status"], "rolled-back")
        self.assertEqual(state_file.read_text(), "casual")

    def test_software_bundle_requires_available_packages(self) -> None:
        self.write_script(
            "pacman",
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  -Q) exit 1 ;;\n"
            "  -Si) [ \"$2\" = \"git\" ] ;;\n"
            "  -S) exit 0 ;;\n"
            "esac\n",
        )
        plan = domains.build_plan("software_bundles", {"bundles": ["development"]})
        self.assertTrue(plan["blocked"])
        self.assertEqual([a["target"] for a in plan["actions"]], ["git"])
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)

    def test_essential_integration_marker_rollback(self) -> None:
        plan = domains.build_plan("essential_desktop", {"integrate_essential": True})
        self.assertEqual(plan["actions"][0]["target"], "/etc/mulios/desktop")
        result = engine.apply_plan(plan)
        marker = self.root / "etc/mulios/desktop"
        self.assertEqual(marker.read_text().strip(), "essential")
        rollback = engine.rollback(result["journal_id"])
        self.assertEqual(rollback["status"], "rolled-back")
        self.assertFalse(marker.exists())

    def test_compat_requires_intervention_when_profile_missing(self) -> None:
        self.write_script(
            "mulios-profile",
            "#!/bin/sh\n"
            "if [ \"$1\" = list ]; then echo casual; fi\n"
            "if [ \"$1\" = status ]; then echo '{\"active_profile\":\"casual\",\"pending\":false}'; fi\n",
        )
        plan = domains.build_plan("workload_profiles", {"workload": "casual"})
        engine.save_requested(plan)
        os.environ["PATH"] = f"{self.bin_dir}:/usr/bin:/bin"
        # Rewrite requested profile to one that is no longer offered.
        core.write_json(core.config_dir() / "requested.json", {"workload_profiles": {"profile": "gaming"}})
        result = engine.compat("27.01.01-stable")
        self.assertFalse(result["compatible"])
        self.assertEqual(result["outcome"], "requires_intervention")

    def test_cli_status_json_shape(self) -> None:
        status_path = Path(self.tmp.name) / "status.json"
        code = cli.main(["status", "--json"])
        self.assertEqual(code, 0)
        output = cli.engine.status() if hasattr(cli, "engine") else engine.status()
        self.assertEqual(output["schema_version"], 1)
        self.assertIn("hardware", output)
        self.assertIn("domains", output)
        self.assertEqual(set(output["domains"]), {
            "hardware_kernel",
            "workload_profiles",
            "software_bundles",
            "essential_desktop",
        })
        status_path.write_text(json.dumps(output), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
