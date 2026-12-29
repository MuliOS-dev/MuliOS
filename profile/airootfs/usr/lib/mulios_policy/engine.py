"""Execution, verification, journal, rollback and reconciliation."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from typing import Any

from . import core, domains

ALLOWED_FILES = {"/etc/mulios/desktop"}
PACKAGE_RE = re.compile(r"^[a-z0-9@_+][a-z0-9@._+-]*$")


def validate_plan(plan: dict[str, Any]) -> None:
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise core.PolicyError("unsupported policy plan schema")
    if plan.get("domain") not in {
        "hardware_kernel",
        "workload_profiles",
        "software_bundles",
        "essential_desktop",
    }:
        raise core.PolicyError(f"unknown plan domain: {plan.get('domain')}")
    if plan.get("blocked"):
        reasons = "; ".join(plan.get("warnings") or ["plan is blocked"])
        raise core.PolicyError(f"execution plan is blocked: {reasons}")
    seen: set[tuple[str, str]] = set()
    for action in plan.get("actions") or []:
        kind = action.get("kind")
        target = str(action.get("target", ""))
        key = (str(kind), target)
        if key in seen:
            raise core.PolicyError(f"duplicate plan action: {kind} {target}")
        seen.add(key)
        if kind == "sysctl":
            if str(action.get("value")) != str(core.validate_sysctl(target, action.get("value"))):
                raise core.PolicyError(f"invalid sysctl value for {target}")
        elif kind == "cpu_governor":
            if action.get("value") not in core.ALLOWED_GOVERNORS:
                raise core.PolicyError(f"unsupported CPU governor: {action.get('value')}")
        elif kind == "file":
            if target not in ALLOWED_FILES:
                raise core.PolicyError(f"file target is not managed by the policy engine: {target}")
            if len(str(action.get("value", ""))) > core.MAX_FILE_BYTES:
                raise core.PolicyError(f"file value is too large: {target}")
        elif kind == "pacman-install":
            if not PACKAGE_RE.fullmatch(target):
                raise core.PolicyError(f"invalid package name: {target}")
        elif kind == "profile-apply":
            if not re.fullmatch(r"[a-zA-Z0-9._-]+", target):
                raise core.PolicyError(f"invalid workload profile: {target}")
            if not core.command_exists("mulios-profile"):
                raise core.PolicyError("mulios-profile is not installed")
        else:
            raise core.PolicyError(f"unsupported plan action kind: {kind}")


def _journal_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + f"-{os.getpid()}"


def _read_text(path: Any) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def apply_plan(plan: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    validate_plan(plan)
    if dry_run:
        return {"dry_run": True, "journal_id": None, "plan": plan, "verification": "not-applied"}
    if not core.is_test_root() and os.geteuid() != 0:
        raise core.PolicyError("applying policy plans requires root")

    state_before = core.load_state()
    state = copy.deepcopy(state_before)
    journal_id = _journal_id()
    config_path = core.host_path("/etc/sysctl.d/90-mulios-policy.conf")
    journal: dict[str, Any] = {
        "schema_version": 1,
        "id": journal_id,
        "domain": plan["domain"],
        "started_at": core.utc_now(),
        "status": "in_progress",
        "before_state": state_before,
        "before_config": _read_text(config_path),
        "actions": [],
        "warnings": [],
    }

    try:
        for action in plan.get("actions") or []:
            record = copy.deepcopy(action)
            kind = action["kind"]
            target = action["target"]
            value = action["value"]
            if kind == "sysctl":
                record["before_actual"] = core.read_sysctl(target)
                core.write_sysctl(target, str(value))
                state.setdefault("managed_sysctl", {})[target] = str(value)
            elif kind == "cpu_governor":
                record["before_actual"] = core.write_governor(str(value))
                state["managed_governors"] = str(value)
            elif kind == "file":
                path = core.host_path(target)
                record["before_actual"] = _read_text(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(str(value) + "\n", encoding="utf-8")
                state.setdefault("managed_files", {})[target] = str(value)
            elif kind == "pacman-install":
                record["before_actual"] = core.pacman_installed(target)
                rc, out, err = core.run(["pacman", "-S", "--needed", "--noconfirm", target])
                if rc != 0:
                    raise core.PolicyError(
                        f"pacman failed for {target} (exit {rc}): {err.strip() or out.strip()}"
                    )
                state.setdefault("managed_packages", []).append(target)
            elif kind == "profile-apply":
                rc, out, err = core.run(["mulios-profile", "apply", target])
                if rc != 0:
                    raise core.PolicyError(
                        f"mulios-profile apply {target} failed (exit {rc}): {err.strip() or out.strip()}"
                    )
                state["active_workload_profile"] = target
            journal["actions"].append(record)

        core.write_sysctl_config(state)
        state["active_plan"] = plan
        state["last_applied_at"] = core.utc_now()
        state["schema_version"] = 1
        core.write_json(core.state_dir() / "state.json", state)
        mismatches = verify_plan(plan)
        if mismatches:
            raise core.PolicyError(
                "verification failed after apply: "
                + "; ".join(f"{item['kind']} {item['target']}" for item in mismatches)
            )
        journal["status"] = "complete"
        journal["finished_at"] = core.utc_now()
        core.write_json(core.journal_dir() / f"{journal_id}.json", journal)
        return {"dry_run": False, "journal_id": journal_id, "plan": plan, "verification": "passed"}
    except Exception:
        journal["status"] = "failed"
        journal["finished_at"] = core.utc_now()
        core.write_json(core.journal_dir() / f"{journal_id}.json", journal)
        try:
            _restore_journal(journal, state_before)
            journal["status"] = "rolled-back"
        except Exception as rollback_error:  # noqa: BLE001
            journal["warnings"].append(f"automatic rollback failed: {rollback_error}")
        core.write_json(core.journal_dir() / f"{journal_id}.json", journal)
        raise


def verify_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for action in plan.get("actions") or []:
        kind = action["kind"]
        target = action["target"]
        value = action["value"]
        matched = True
        detail = ""
        if kind == "sysctl":
            actual = core.read_sysctl(target)
            matched = actual == str(value)
            detail = f"active={actual}"
        elif kind == "cpu_governor":
            active = core.active_governors()
            matched = bool(active) and all(item == str(value) for item in active.values())
            detail = f"active={active}"
        elif kind == "file":
            actual = _read_text(core.host_path(target))
            matched = (actual or "").strip() == str(value).strip()
            detail = "file content differs" if not matched else ""
        elif kind == "pacman-install":
            matched = core.pacman_installed(target) is not None
            detail = "package is not installed"
        elif kind == "profile-apply":
            matched, detail = _workload_profile_active(target)
        if not matched:
            mismatches.append({"kind": kind, "target": target, "detail": detail})
    return mismatches


def _workload_profile_active(profile: str) -> tuple[bool, str]:
    if not core.command_exists("mulios-profile"):
        return False, "mulios-profile is missing"
    rc, out, err = core.run(["mulios-profile", "status", "--json"], timeout=30)
    if rc != 0:
        return False, err.strip() or f"exit {rc}"
    try:
        status = json.loads(out)
    except ValueError:
        return False, "invalid status JSON"
    active = status.get("active_profile")
    pending = bool(status.get("pending"))
    return active == profile and not pending, f"active={active} pending={pending}"


def _restore_journal(journal: dict[str, Any], state_before: dict[str, Any]) -> None:
    warnings: list[str] = []
    for action in reversed(journal.get("actions") or []):
        kind = action["kind"]
        target = action["target"]
        before = action.get("before_actual")
        if kind == "sysctl":
            if before is not None:
                core.write_sysctl(target, str(before))
        elif kind == "cpu_governor":
            if isinstance(before, dict):
                for cpu_name, governor in before.items():
                    path = core.host_path(f"/sys/devices/system/cpu/{cpu_name}/cpufreq/scaling_governor")
                    if path.is_file() and governor:
                        path.write_text(str(governor) + "\n", encoding="utf-8")
        elif kind == "file":
            path = core.host_path(target)
            if before is None:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(before, encoding="utf-8")
        elif kind == "pacman-install":
            warnings.append(
                f"package {target} remains installed; remove it explicitly with pacman if needed"
            )
        elif kind == "profile-apply":
            previous = before if before is not None else action.get("before")
            if core.command_exists("mulios-profile"):
                if previous:
                    core.run(["mulios-profile", "apply", str(previous)], timeout=120)
                else:
                    core.run(["mulios-profile", "reset"], timeout=120)
    core.write_json(core.state_dir() / "state.json", state_before)
    core.write_sysctl_config(state_before)
    journal["warnings"].extend(warnings)


def drift() -> list[dict[str, Any]]:
    state = core.load_state()
    entries: list[dict[str, Any]] = []
    for key, desired in sorted(state.get("managed_sysctl", {}).items()):
        actual = core.read_sysctl(key)
        if actual != str(desired):
            entries.append(
                {"kind": "sysctl", "target": key, "desired": str(desired), "actual": actual}
            )
    desired_governor = state.get("managed_governors")
    if desired_governor:
        active = core.active_governors()
        for cpu, actual in active.items():
            if actual != desired_governor:
                entries.append(
                    {
                        "kind": "cpu_governor",
                        "target": cpu,
                        "desired": desired_governor,
                        "actual": actual,
                    }
                )
    for target, desired in sorted(state.get("managed_files", {}).items()):
        actual = _read_text(core.host_path(target))
        if (actual or "").strip() != str(desired).strip():
            entries.append(
                {"kind": "file", "target": target, "desired": str(desired), "actual": actual}
            )
    return entries


def rollback(journal_id: str | None = None) -> dict[str, Any]:
    if not core.is_test_root() and os.geteuid() != 0:
        raise core.PolicyError("rollback requires root")
    entries = core.load_journals()
    if not entries:
        raise core.PolicyError("no policy journal entries exist")
    target = None
    if journal_id:
        target = next((item for item in entries if item.get("id") == journal_id), None)
        if target is None:
            raise core.PolicyError(f"unknown journal id: {journal_id}")
    else:
        candidates = [item for item in entries if item.get("status") == "complete"]
        if not candidates:
            raise core.PolicyError("no completed policy journal entries exist")
        target = candidates[-1]
    if target.get("status") == "rolled-back":
        return {"journal_id": target["id"], "status": "already-rolled-back", "warnings": []}
    before_state = target.get("before_state") or {}
    _restore_journal(target, before_state)
    target["status"] = "rolled-back"
    target["rolled_back_at"] = core.utc_now()
    core.write_json(core.journal_dir() / f"{target['id']}.json", target)
    return {
        "journal_id": target["id"],
        "status": "rolled-back",
        "warnings": target.get("warnings") or [],
    }


def compat(target_version: str | None) -> dict[str, Any]:
    state = core.load_state()
    reasons: list[str] = []
    actions: list[str] = []
    outcome = "safe"
    if state.get("schema_version") != 1:
        return {
            "compatible": False,
            "outcome": "cannot_safe",
            "target_version": target_version,
            "reasons": ["unsupported System Policy Engine state schema"],
            "actions": ["Repair or reset /var/lib/mulios-policy/state.json"],
            "requires_reconcile": False,
        }
    requested = core.load_requested()
    workload = (requested.get("workload_profiles") or {}).get("profile")
    if workload and core.command_exists("mulios-profile"):
        rc, out, _ = core.run(["mulios-profile", "list"], timeout=30)
        available = [line.strip() for line in out.splitlines() if line.strip()] if rc == 0 else []
        if workload not in available:
            outcome = "requires_intervention"
            reasons.append(f"workload profile {workload} is not available on the target system")
            actions.append("Select an available workload profile or keep the current profile")
    elif workload and not core.command_exists("mulios-profile"):
        outcome = "requires_intervention"
        reasons.append("a workload profile is requested but mulios-profile is not installed")
        actions.append("Install linux-mulios-profiles before migrating")
    mismatches = drift()
    if mismatches:
        actions.append("Run mulios-policy migrate to reconcile policy drift")
    return {
        "compatible": outcome == "safe",
        "outcome": outcome,
        "target_version": target_version,
        "reasons": reasons,
        "actions": actions,
        "requires_reconcile": bool(mismatches),
        "drift": mismatches,
    }


def reconcile_plan() -> dict[str, Any]:
    state = core.load_state()
    plan: dict[str, Any] = {
        "schema_version": 1,
        "domain": "hardware_kernel",
        "requested": {"reconcile": True},
        "available": {},
        "actions": [],
        "skipped": [],
        "warnings": [],
        "blocked": False,
    }
    for key, desired in sorted(state.get("managed_sysctl", {}).items()):
        if core.sysctl_exists(key) and core.read_sysctl(key) != str(desired):
            plan["actions"].append(
                {
                    "kind": "sysctl",
                    "target": key,
                    "value": str(desired),
                    "before": core.read_sysctl(key),
                    "reason": "reconcile managed policy state",
                }
            )
    governor = state.get("managed_governors")
    if governor and governor in core.available_governors():
        active = core.active_governors()
        if active and not all(value == governor for value in active.values()):
            plan["actions"].append(
                {
                    "kind": "cpu_governor",
                    "target": "cpufreq",
                    "value": governor,
                    "before": active,
                    "reason": "reconcile managed policy state",
                }
            )
    for target, desired in sorted(state.get("managed_files", {}).items()):
        if target in ALLOWED_FILES and (_read_text(core.host_path(target)) or "").strip() != str(desired).strip():
            plan["actions"].append(
                {
                    "kind": "file",
                    "target": target,
                    "value": str(desired),
                    "before": _read_text(core.host_path(target)),
                    "reason": "reconcile managed policy state",
                }
            )
    return plan


def migrate(target_version: str | None) -> dict[str, Any]:
    if not core.is_test_root() and os.geteuid() != 0:
        raise core.PolicyError("policy migration requires root")
    compatibility = compat(target_version)
    if not compatibility["compatible"]:
        raise core.PolicyError(
            "policy migration is not compatible: " + "; ".join(compatibility["reasons"])
        )
    plan = reconcile_plan()
    result: dict[str, Any] = {"target_version": target_version, "compatibility": compatibility}
    if plan["actions"]:
        result["reconcile"] = apply_plan(plan)
    else:
        result["reconcile"] = {"verification": "already-matched"}
    requested = core.load_requested()
    migrations = []
    for domain, profile_key, option_key in (
        ("hardware_kernel", "hardware_kernel", "profile"),
        ("workload_profiles", "workload_profiles", "workload"),
    ):
        selected = (requested.get(domain) or {}).get(option_key)
        if selected:
            domain_plan = domains.build_plan(domain, {option_key: selected})
            if domain_plan["actions"]:
                migrations.append(apply_plan(domain_plan))
    bundles = (requested.get("software_bundles") or {}).get("bundles") or []
    if bundles:
        bundle_plan = domains.build_plan("software_bundles", {"bundles": bundles})
        if bundle_plan["actions"]:
            migrations.append(apply_plan(bundle_plan))
    if (requested.get("essential_desktop") or {}).get("integrated"):
        essential_plan = domains.build_plan("essential_desktop", {"integrate_essential": True})
        if essential_plan["actions"]:
            migrations.append(apply_plan(essential_plan))
    result["profiles"] = migrations
    result["drift"] = drift()
    result["verified"] = not result["drift"]
    return result


def status() -> dict[str, Any]:
    hardware = core.detect_hardware()
    state = core.load_state()
    requested = core.load_requested()
    profiles = core.load_available_profiles()
    bundles = core.load_available_bundles()
    workload_available: list[str] = []
    workload_status: dict[str, Any] = {}
    if core.command_exists("mulios-profile"):
        rc, out, _ = core.run(["mulios-profile", "list"], timeout=30)
        if rc == 0:
            workload_available = [line.strip() for line in out.splitlines() if line.strip()]
        rc, out, _ = core.run(["mulios-profile", "status", "--json"], timeout=30)
        if rc == 0:
            try:
                workload_status = json.loads(out)
            except ValueError:
                workload_status = {}
    essential_packages = {
        "essential-de": core.pacman_installed("essential-de"),
        "essential-desktop": core.pacman_installed("essential-desktop"),
    }
    marker_path = core.host_path("/etc/mulios/desktop")
    marker = _read_text(marker_path)
    journals = [
        {
            "id": item.get("id"),
            "domain": item.get("domain"),
            "status": item.get("status"),
            "started_at": item.get("started_at"),
        }
        for item in core.load_journals()[-20:]
    ]
    return {
        "schema_version": 1,
        "generated_at": core.utc_now(),
        "hardware": hardware,
        "domains": {
            "hardware_kernel": {
                "available_profiles": sorted(profiles),
                "requested_profile": (requested.get("hardware_kernel") or {}).get("profile"),
                "managed_sysctl": state.get("managed_sysctl", {}),
                "managed_governors": state.get("managed_governors"),
            },
            "workload_profiles": {
                "available_profiles": workload_available,
                "requested_profile": (requested.get("workload_profiles") or {}).get("profile"),
                "status": workload_status,
            },
            "software_bundles": {
                "available_bundles": sorted(bundles),
                "requested_bundles": (requested.get("software_bundles") or {}).get("bundles") or [],
            },
            "essential_desktop": {
                "packages": essential_packages,
                "desktop_marker": (marker or "").strip() or None,
                "requested_integrated": bool(
                    (requested.get("essential_desktop") or {}).get("integrated")
                ),
            },
        },
        "active_plan": state.get("active_plan"),
        "drift": drift(),
        "journal": journals,
        "last_applied_at": state.get("last_applied_at"),
    }


def save_requested(plan: dict[str, Any]) -> None:
    requested = core.load_requested()
    domain = plan["domain"]
    options = plan.get("requested") or {}
    if domain == "hardware_kernel":
        requested[domain] = {"profile": options.get("profile")}
    elif domain == "workload_profiles":
        requested[domain] = {"profile": options.get("profile")}
    elif domain == "software_bundles":
        requested[domain] = {"bundles": options.get("bundles") or []}
    elif domain == "essential_desktop":
        requested[domain] = {"integrated": bool(options.get("integrated"))}
    core.write_json(core.config_dir() / "requested.json", requested)
