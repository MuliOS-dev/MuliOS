#!/usr/bin/env python3
"""Tests for the MuliOS 27 System Policy Engine."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "profile" / "airootfs" / "usr" / "lib"
import sys

sys.path.insert(0, str(LIB))

from mulios_policy import cli, core, domains, engine  # noqa: E402

DEFAULT_PACMAN = """#!/bin/sh
case "$1" in
  -Q)
    if [ "$#" -eq 1 ]; then
      cat "${PACMAN_STATE}" 2>/dev/null || true
    else
      grep -m1 "^$2 " "${PACMAN_STATE}" 2>/dev/null
    fi
    ;;
  -Si) exit 1 ;;
  -S|-Rns|-U) exit 0 ;;
  *) exit 1 ;;
esac
"""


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
        self.pacman_state = Path(self.tmp.name) / "pacman.state"
        self.pacman_state.write_text("", encoding="utf-8")
        os.environ["PACMAN_STATE"] = str(self.pacman_state)
        self.pacman_log = Path(self.tmp.name) / "pacman.log"
        os.environ["PACMAN_LOG"] = str(self.pacman_log)
        self.write_file("/proc/cpuinfo", "vendor_id : GenuineIntel\nflags : fpu vme\n")
        self.write_file("/proc/filesystems", "nodev\tsysfs\n\text4\n\tbtrfs\n")
        self.write_script("pacman", DEFAULT_PACMAN)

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

    def setup_scheduler(self, active: str | None = None) -> None:
        if active is None:
            self.write_file("/sys/kernel/sched_ext/state", "disabled\n")
            return
        self.write_file("/sys/kernel/sched_ext/state", "enabled\n")
        self.write_file("/sys/kernel/sched_ext/root/ops", active + "\n")

    def setup_pacman(
        self,
        installed: dict[str, str] | None = None,
        available: set[str] | None = None,
        install_plan: list[tuple[str, str]] | None = None,
        remove_fail: set[str] | None = None,
        upgrade_existing: dict[str, str] | None = None,
    ) -> None:
        if installed is None:
            installed = {}
        self.pacman_state.write_text(
            "".join(f"{name} {version}\n" for name, version in installed.items()),
            encoding="utf-8",
        )
        available = available or set()
        install_plan = install_plan or []
        remove_fail = remove_fail or set()
        upgrade_existing = upgrade_existing or {}
        state = str(self.pacman_state)
        script = f"""#!/usr/bin/env python3
import os, shutil, sys
from pathlib import Path
state = Path({state!r})
log = Path(os.environ['PACMAN_LOG'])
args = sys.argv[1:]
log.open('a').write(' '.join(args) + '\\n')

def read():
    result = {{}}
    if state.exists():
        for line in state.read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2:
                result[parts[0]] = parts[1]
    return result

def write(data):
    state.write_text(''.join(f'{{name}} {{version}}\\n' for name, version in sorted(data.items())))

if args and args[0] == '-Q':
    data = read()
    if len(args) == 1:
        for name, version in sorted(data.items()):
            print(name, version)
        raise SystemExit(0)
    name = args[1]
    if name in data:
        print(name, data[name])
        raise SystemExit(0)
    raise SystemExit(1)
if args and args[0] == '-Si':
    raise SystemExit(0 if args[1] in {sorted(available)!r} else 1)
if args and args[0] == '-S':
    for name, version in {install_plan!r}:
        if name not in {sorted(available)!r}:
            raise SystemExit(1)
    for name in args:
        if name.startswith('-'):
            continue
        planned = [(n, v) for n, v in {install_plan!r} if n == name]
        if not planned:
            continue
        version = planned[0][1]
        if version == 'FAIL':
            raise SystemExit(1)
        data = read()
        data[name] = version
        for upgrade, upgrade_version in {upgrade_existing!r}.items():
            data[upgrade] = upgrade_version
        write(data)
    raise SystemExit(0)
if args and args[0] == '-Rns':
    name = args[-1]
    if name in {sorted(remove_fail)!r}:
        raise SystemExit(1)
    data = read()
    data.pop(name, None)
    write(data)
    raise SystemExit(0)
if args and args[0] == '-U':
    package = Path(args[-1]).name
    if package.endswith('.pkg.tar.zst'):
        package = package[:-len('.pkg.tar.zst')]
    elif package.endswith('.pkg.tar.xz'):
        package = package[:-len('.pkg.tar.xz')]
    data = read()
    for name in data:
        if package.startswith(name + '-'):
            version = package[len(name) + 1:].rsplit('-', 1)[0]
            data[name] = version
            break
    write(data)
    raise SystemExit(0)
raise SystemExit(1)
"""
        self.write_script("pacman", script)


class HardwareKernelTests(PolicyTestBase):
    def test_plan_apply_verify_drift_migrate_rollback(self) -> None:
        self.setup_cpu()
        self.setup_scheduler()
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
        self.assertEqual(
            (self.root / "etc/mulios/policy/cpu-governor").read_text().strip(), "performance"
        )

        self.write_file("/proc/sys/vm/swappiness", "60\n")
        drift = engine.drift()
        self.assertEqual(len(drift), 1)
        self.assertEqual(drift[0]["classification"], "violation")
        migration = engine.migrate("27.01.01-stable")
        self.assertTrue(migration["verified"])
        self.assertEqual(core.read_sysctl("vm.swappiness"), "10")

        rollback = engine.rollback(result["journal_id"])
        self.assertEqual(rollback["status"], "rolled-back")
        self.assertTrue(rollback["recovery_complete"])
        self.assertEqual(core.read_sysctl("vm.swappiness"), "60")
        self.assertEqual(core.active_governors(), {"cpu0": "powersave"})
        self.assertFalse((self.root / "etc/mulios/policy/cpu-governor").exists())
        self.assertFalse((self.root / "etc/systemd/system/mulios-policy-governor.service").exists())
        journal = json.loads(
            (self.root / f"var/lib/mulios-policy/journal/{result['journal_id']}.json").read_text()
        )
        self.assertEqual(journal["status"], "rolled-back")
        self.assertTrue(journal["recovery"]["complete"])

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

    def test_revalidation_blocks_hardware_change_after_plan(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        self.write_file("/proc/sys/vm/swappiness", "50\n")
        with self.assertRaises(core.PolicyError) as caught:
            engine.apply_plan(plan)
        self.assertIn("changed since planning", str(caught.exception))
        self.assertEqual(core.read_sysctl("vm.swappiness"), "50")
        self.assertEqual(core.active_governors(), {"cpu0": "powersave"})

    def test_revalidation_blocks_removed_sysctl(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        (self.root / "proc/sys/vm/swappiness").unlink()
        with self.assertRaises(core.PolicyError) as caught:
            engine.apply_plan(plan)
        self.assertIn("no longer available", str(caught.exception))

    def test_revalidation_blocks_removed_governor(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
            "powersave\n",
        )
        with self.assertRaises(core.PolicyError) as caught:
            engine.apply_plan(plan)
        self.assertIn("no longer available", str(caught.exception))
        self.assertEqual(core.read_sysctl("vm.swappiness"), "60")

    def test_revalidation_blocks_scheduler_state_change(self) -> None:
        self.setup_cpu()
        self.setup_scheduler("lavd")
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        self.write_file("/sys/kernel/sched_ext/root/ops", "rusty\n")
        with self.assertRaises(core.PolicyError) as caught:
            engine.apply_plan(plan)
        self.assertIn("scheduler state changed", str(caught.exception))

    def test_persistent_governor_service_and_boot_restore(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        result = engine.apply_plan(plan)
        self.assertEqual(result["verification"], "passed")
        config = self.root / "etc/mulios/policy/cpu-governor"
        self.assertEqual(config.read_text().strip(), "performance")
        unit = self.root / "etc/systemd/system/mulios-policy-governor.service"
        unit_text = unit.read_text()
        self.assertIn("ExecStart=/usr/local/bin/mulios-policy restore-governor", unit_text)
        self.assertIn("WantedBy=multi-user.target", unit_text)
        wants = self.root / "etc/systemd/system/multi-user.target.wants/mulios-policy-governor.service"
        self.assertTrue(wants.is_symlink())
        self.assertEqual(core.verify_governor_persistence("performance"), [])

        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave\n"
        )
        restored = core.restore_governor_persistence()
        self.assertEqual(restored["status"], "applied")
        self.assertEqual(core.active_governors(), {"cpu0": "performance"})

        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
            "powersave\n",
        )
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave\n"
        )
        unsupported = core.restore_governor_persistence()
        self.assertEqual(unsupported["status"], "unsupported-hardware")
        self.assertEqual(core.active_governors(), {"cpu0": "powersave"})

    def test_failed_verification_rolls_back_runtime_and_persistence(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        with mock.patch.object(engine, "verify_plan", return_value=[{"kind": "test", "target": "forced"}]):
            with self.assertRaises(core.PolicyError):
                engine.apply_plan(plan)
        self.assertEqual(core.read_sysctl("vm.swappiness"), "60")
        self.assertEqual(core.active_governors(), {"cpu0": "powersave"})
        self.assertFalse((self.root / "etc/mulios/policy/cpu-governor").exists())
        self.assertFalse((self.root / "etc/systemd/system/mulios-policy-governor.service").exists())
        journals = core.load_journals()
        self.assertEqual(journals[-1]["status"], "rolled-back")
        self.assertTrue(journals[-1]["recovery"]["complete"])

    def test_apply_failure_rolls_back_state_and_packages(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        self.setup_pacman(
            installed={},
            available={"git", "base-devel"},
            install_plan=[("git", "2.0-1"), ("base-devel", "FAIL")],
        )
        plan = domains.build_plan("software_bundles", {"bundles": ["development"]})
        self.assertEqual([a["target"] for a in plan["actions"]], ["git", "base-devel"])
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)
        state = core.load_state()
        self.assertNotIn("git", core.pacman_snapshot())
        self.assertEqual(state.get("managed_packages"), [])
        journals = core.load_journals()
        self.assertEqual(journals[-1]["status"], "rolled-back")
        self.assertTrue(journals[-1]["recovery"]["complete"])
        self.assertIn("-Rns --noconfirm git", self.pacman_log.read_text())

    def test_package_upgrade_restored_from_cache(self) -> None:
        self.write_file(
            "/var/cache/pacman/pkg/git-1.0-1-x86_64.pkg.tar.zst", "old package\n"
        )
        self.setup_pacman(
            installed={"git": "1.0-1"},
            available={"git", "base-devel"},
            install_plan=[("git", "2.0-1"), ("base-devel", "FAIL")],
            upgrade_existing={"git": "2.0-1"},
        )
        plan = domains.build_plan("software_bundles", {"bundles": ["development"]})
        plan["actions"] = [
            {"kind": "pacman-install", "target": "git", "value": "git", "before": "1.0-1", "reason": "test"},
            {"kind": "pacman-install", "target": "base-devel", "value": "base-devel", "before": None, "reason": "test"},
        ]
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)
        journals = core.load_journals()
        self.assertEqual(journals[-1]["status"], "rolled-back")
        self.assertTrue(journals[-1]["recovery"]["complete"])
        self.assertEqual(core.pacman_snapshot(), {"git": "1.0-1"})
        self.assertIn("-U --noconfirm", self.pacman_log.read_text())

    def test_package_rollback_failure_is_reported_not_hidden(self) -> None:
        self.setup_pacman(
            installed={},
            available={"git", "base-devel"},
            install_plan=[("git", "2.0-1"), ("base-devel", "FAIL")],
            remove_fail={"git"},
        )
        plan = domains.build_plan("software_bundles", {"bundles": ["development"]})
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)
        journals = core.load_journals()
        self.assertEqual(journals[-1]["status"], "recovery-incomplete")
        self.assertFalse(journals[-1]["recovery"]["complete"])
        self.assertTrue(any("git" in warning for warning in journals[-1]["warnings"]))
        self.assertIn("git", core.pacman_snapshot())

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

    def test_workload_profile_revalidation_blocks_changed_state(self) -> None:
        state_file = Path(self.tmp.name) / "active"
        state_file.write_text("casual", encoding="utf-8")
        self.write_script(
            "mulios-profile",
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  list) printf 'gaming\\ncasual\\n' ;;\n"
            "  status) printf '{\"active_profile\":\"%s\",\"pending\":false,\"scheduler\":{\"active\":null,\"profile\":\"EEVDF\"}}\\n' \"$(cat " + str(state_file) + ")\" ;;\n"
            "  apply) printf '%s' \"$2\" > " + str(state_file) + " ;;\n"
            "esac\n",
        )
        plan = domains.build_plan("workload_profiles", {"workload": "gaming"})
        state_file.write_text("casual-other", encoding="utf-8")
        with self.assertRaises(core.PolicyError):
            engine.apply_plan(plan)

    def test_software_bundle_requires_available_packages(self) -> None:
        self.setup_pacman(installed={}, available={"git"})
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
        core.write_json(core.config_dir() / "requested.json", {"workload_profiles": {"profile": "gaming"}})
        result = engine.compat("27.01.01-stable")
        self.assertFalse(result["compatible"])
        self.assertEqual(result["outcome"], "requires_intervention")

    def test_drift_classification_distinguishes_violations_and_changes(self) -> None:
        self.setup_cpu()
        self.write_file("/proc/sys/vm/swappiness", "60\n")
        plan = domains.build_plan("hardware_kernel", {"profile": "interactive"})
        engine.apply_plan(plan)
        plan2 = domains.build_plan("essential_desktop", {"integrate_essential": True})
        engine.apply_plan(plan2)

        self.write_file("/proc/sys/vm/swappiness", "99\n")
        show = domains.build_plan("essential_desktop", {"integrate_essential": False})
        marker = self.root / "etc/mulios/desktop"
        marker.write_text("other\n", encoding="utf-8")
        self.write_file(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
            "powersave\n",
        )
        (self.root / "etc/systemd/system/mulios-policy-governor.service").unlink()

        entries = engine.drift()
        types = {(entry["kind"], entry.get("classification")) for entry in entries}
        self.assertIn(("sysctl", "violation"), types)
        self.assertIn(("file", "changed"), types)
        maybe_unavailable = [e for e in entries if e["kind"] == "cpu_governor"]
        self.assertTrue(maybe_unavailable)
        self.assertTrue(all(e["classification"] == "unavailable" for e in maybe_unavailable))
        summary = engine.drift_summary(entries)
        self.assertGreaterEqual(summary["violation"], 1)
        self.assertGreaterEqual(summary["changed"], 1)
        self.assertGreaterEqual(summary["unavailable"], 1)
        del show

    def test_interrupted_in_progress_journal_can_be_recovered(self) -> None:
        target = self.root / "etc/mulios/desktop"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("new\n", encoding="utf-8")
        state_before = {
            "schema_version": 1,
            "managed_sysctl": {},
            "managed_governors": None,
            "managed_files": {},
            "managed_packages": [],
            "active_plan": None,
        }
        journal = {
            "schema_version": 1,
            "id": "interrupted-1",
            "domain": "essential_desktop",
            "status": "in_progress",
            "started_at": "2026-12-29T00:00:00Z",
            "before_state": state_before,
            "before_config": None,
            "before_governor_persistence": {},
            "packages_before": {},
            "package_actions": [],
            "actions": [
                {
                    "kind": "file",
                    "target": "/etc/mulios/desktop",
                    "value": "essential",
                    "before_actual": "old",
                    "reason": "interrupted",
                }
            ],
            "warnings": [],
            "recovery": None,
        }
        core.write_json(core.journal_dir() / "interrupted-1.json", journal)
        result = engine.rollback("interrupted-1")
        self.assertEqual(result["status"], "rolled-back")
        self.assertTrue(result["recovery_complete"])
        self.assertEqual(target.read_text(), "old")

    def test_rollback_failure_reports_incomplete_recovery(self) -> None:
        target = self.root / "etc/mulios/desktop"
        target.mkdir(parents=True, exist_ok=True)
        state_before = {
            "schema_version": 1,
            "managed_sysctl": {},
            "managed_governors": None,
            "managed_files": {},
            "managed_packages": [],
            "active_plan": None,
        }
        journal = {
            "schema_version": 1,
            "id": "broken-1",
            "domain": "essential_desktop",
            "status": "failed",
            "started_at": "2026-12-29T00:00:00Z",
            "before_state": state_before,
            "before_config": None,
            "before_governor_persistence": {},
            "packages_before": {},
            "package_actions": [],
            "actions": [
                {
                    "kind": "file",
                    "target": "/etc/mulios/desktop",
                    "value": "essential",
                    "before_actual": "old",
                    "reason": "broken",
                }
            ],
            "warnings": [],
            "recovery": None,
        }
        core.write_json(core.journal_dir() / "broken-1.json", journal)
        result = engine.rollback("broken-1")
        self.assertEqual(result["status"], "recovery-incomplete")
        self.assertFalse(result["recovery_complete"])
        self.assertTrue(result["warnings"])

    def test_cli_status_json_shape(self) -> None:
        code = cli.main(["status", "--json"])
        self.assertEqual(code, 0)
        output = engine.status()
        self.assertEqual(output["schema_version"], 1)
        self.assertIn("hardware", output)
        self.assertIn("drift_summary", output)
        self.assertIn("scheduler", output)
        self.assertEqual(set(output["domains"]), {
            "hardware_kernel",
            "workload_profiles",
            "software_bundles",
            "essential_desktop",
        })


if __name__ == "__main__":
    unittest.main()
