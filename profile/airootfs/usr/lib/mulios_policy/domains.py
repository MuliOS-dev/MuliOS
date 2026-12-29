"""Policy domain planners. Each domain returns a versioned plan."""

from __future__ import annotations

import json
from typing import Any

from . import core


def _base_plan(domain: str, requested: dict[str, Any], available: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "domain": domain,
        "requested": requested,
        "available": available,
        "actions": [],
        "skipped": [],
        "warnings": [],
        "blocked": False,
    }


def plan_hardware_kernel(profile: str | None) -> dict[str, Any]:
    profiles = core.load_available_profiles()
    hardware = core.detect_hardware()
    scheduler = core.detect_scheduler()
    requested = {"profile": profile}
    available = {
        "profiles": sorted(profiles),
        "profile": profile,
        "capabilities": hardware["capabilities"],
        "scheduler": {
            "requested": scheduler["requested"],
            "available": scheduler["available"],
            "active": scheduler["active"],
            "sched_ext_present": scheduler["sched_ext_present"],
        },
    }
    plan = _base_plan("hardware_kernel", requested, available)
    if not profile:
        return plan
    if profile not in profiles:
        plan["blocked"] = True
        plan["warnings"].append(f"unknown hardware kernel profile: {profile}")
        return plan

    definition = profiles[profile]
    if not isinstance(definition, dict):
        plan["blocked"] = True
        plan["warnings"].append(f"invalid profile definition: {profile}")
        return plan

    for key, value in sorted((definition.get("sysctl") or {}).items()):
        try:
            number = core.validate_sysctl(key, value)
        except core.PolicyError as error:
            plan["warnings"].append(str(error))
            continue
        if not core.sysctl_exists(key):
            plan["skipped"].append({"kind": "sysctl", "target": key, "reason": "kernel does not expose this sysctl"})
            continue
        current = core.read_sysctl(key)
        if current == str(number):
            plan["skipped"].append({"kind": "sysctl", "target": key, "reason": "requested value is already active"})
            continue
        plan["actions"].append(
            {
                "kind": "sysctl",
                "target": key,
                "value": str(number),
                "before": current,
                "reason": f"hardware kernel profile {profile}",
            }
        )

    governor = definition.get("cpu_governor")
    if governor:
        if governor not in core.ALLOWED_GOVERNORS:
            plan["warnings"].append(f"unsupported CPU governor: {governor}")
        elif not core.governor_supported(governor):
            plan["skipped"].append(
                {"kind": "cpu_governor", "target": "cpufreq", "reason": f"governor {governor} is not available"}
            )
        else:
            active = core.active_governors()
            if active and all(value == governor for value in active.values()):
                plan["skipped"].append(
                    {"kind": "cpu_governor", "target": "cpufreq", "reason": "requested governor is already active"}
                )
            else:
                plan["actions"].append(
                    {
                        "kind": "cpu_governor",
                        "target": "cpufreq",
                        "value": governor,
                        "before": active,
                        "reason": f"hardware kernel profile {profile}",
                    }
                )
    return plan


def plan_workload_profiles(profile: str | None) -> dict[str, Any]:
    available_profiles: list[str] = []
    active = None
    pending = False
    warnings: list[str] = []
    if core.command_exists("mulios-profile"):
        rc, out, err = core.run(["mulios-profile", "list"], timeout=30)
        if rc == 0:
            available_profiles = [line.strip() for line in out.splitlines() if line.strip()]
        else:
            warnings.append(f"mulios-profile list failed: {err.strip() or rc}")
        rc, out, _ = core.run(["mulios-profile", "status", "--json"], timeout=30)
        if rc == 0:
            try:
                status = json.loads(out)
                active = status.get("active_profile")
                pending = bool(status.get("pending"))
            except ValueError:
                warnings.append("mulios-profile status returned invalid JSON")
    else:
        warnings.append("mulios-profile is not installed")

    requested = {"profile": profile}
    plan = _base_plan(
        "workload_profiles",
        requested,
        {
            "profiles": available_profiles,
            "active": active,
            "pending": pending,
            "scheduler": core.scheduler_snapshot(),
        },
    )
    plan["warnings"].extend(warnings)
    if not profile:
        return plan
    if profile not in available_profiles:
        plan["blocked"] = True
        plan["warnings"].append(f"workload profile is not available: {profile}")
        return plan
    if active == profile and not pending:
        plan["skipped"].append(
            {"kind": "profile-apply", "target": profile, "reason": "profile is already active"}
        )
        return plan
    plan["actions"].append(
        {
            "kind": "profile-apply",
            "target": profile,
            "value": profile,
            "before": active,
            "reason": "MuliOS workload profile selected by policy",
        }
    )
    return plan


def plan_software_bundles(bundles: list[str]) -> dict[str, Any]:
    definitions = core.load_available_bundles()
    requested = {"bundles": bundles}
    available = {
        "bundles": sorted(definitions),
        "scheduler": core.scheduler_snapshot(),
        "packages_before": core.pacman_snapshot(),
    }
    plan = _base_plan("software_bundles", requested, available)
    if not bundles:
        return plan
    if not core.command_exists("pacman"):
        plan["blocked"] = True
        plan["warnings"].append("pacman is required to apply software bundles")
        return plan
    seen: set[str] = set()
    for bundle in bundles:
        if bundle in seen:
            continue
        seen.add(bundle)
        definition = definitions.get(bundle)
        if not isinstance(definition, dict):
            plan["blocked"] = True
            plan["warnings"].append(f"unknown software bundle: {bundle}")
            continue
        for package in definition.get("packages", []):
            if core.pacman_installed(package):
                plan["skipped"].append(
                    {"kind": "pacman-install", "target": package, "reason": "package is already installed"}
                )
                continue
            if not core.pacman_available(package):
                plan["blocked"] = True
                plan["warnings"].append(f"package is not available in configured repositories: {package}")
                continue
            plan["actions"].append(
                {
                    "kind": "pacman-install",
                    "target": package,
                    "value": package,
                    "before": None,
                    "reason": f"software bundle {bundle}",
                }
            )
    return plan


def plan_essential_desktop(integrated: bool, desktop_marker: str | None = None) -> dict[str, Any]:
    marker = desktop_marker or "essential"
    installed = {
        "essential-de": core.pacman_installed("essential-de"),
        "essential-desktop": core.pacman_installed("essential-desktop"),
    }
    current_file = core.host_path("/etc/mulios/desktop")
    current = None
    if current_file.is_file():
        try:
            current = current_file.read_text(encoding="utf-8").strip()
        except OSError:
            current = None
    requested = {"integrated": integrated, "desktop": marker}
    available = {
        "packages": installed,
        "current_desktop": current,
        "scheduler": core.scheduler_snapshot(),
        "packages_before": core.pacman_snapshot(),
    }
    plan = _base_plan("essential_desktop", requested, available)
    if not integrated:
        return plan
    if not any(installed.values()):
        plan["warnings"].append("Essential desktop packages are not installed yet")
    if current == marker:
        plan["skipped"].append(
            {"kind": "file", "target": "/etc/mulios/desktop", "reason": "desktop marker already matches"}
        )
        return plan
    plan["actions"].append(
        {
            "kind": "file",
            "target": "/etc/mulios/desktop",
            "value": marker,
            "before": current,
            "reason": "Essential desktop integration",
        }
    )
    return plan


def build_plan(domain: str, options: dict[str, Any]) -> dict[str, Any]:
    if domain == "hardware_kernel":
        return plan_hardware_kernel(options.get("profile"))
    if domain == "workload_profiles":
        return plan_workload_profiles(options.get("workload"))
    if domain == "software_bundles":
        return plan_software_bundles(options.get("bundles") or [])
    if domain == "essential_desktop":
        return plan_essential_desktop(bool(options.get("integrate_essential")))
    raise core.PolicyError(f"unknown policy domain: {domain}")
