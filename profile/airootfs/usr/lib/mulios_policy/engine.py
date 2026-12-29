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


def _workload_status() -> dict[str, Any]:
    rc, out, err = core.run(["mulios-profile", "status", "--json"], timeout=30)
    if rc != 0:
        raise core.PolicyError(f"mulios-profile status failed: {err.strip() or rc}")
    try:
        return json.loads(out)
    except ValueError as error:
        raise core.PolicyError("mulios-profile status returned invalid JSON") from error


def revalidate_plan(plan: dict[str, Any]) -> None:
    """Check that hardware and scheduler state still match the plan before writing."""
    validate_plan(plan)
    available = plan.get("available") or {}
    if isinstance(available, dict) and "scheduler" in available:
        expected = available["scheduler"] or {}
        current = core.scheduler_snapshot()
        for key in ("requested", "available", "active", "sched_ext_present"):
            if key in expected and expected.get(key) != current.get(key):
                raise core.PolicyError(
                    f"scheduler state changed since planning: {key} was {expected.get(key)!r}, now {current.get(key)!r}"
                )
    for action in plan.get("actions") or []:
        kind = action["kind"]
        target = action["target"]
        if kind == "sysctl":
            core.validate_sysctl(target, action.get("value"))
            if not core.sysctl_exists(target):
                raise core.PolicyError(f"sysctl is no longer available: {target}")
            current = core.read_sysctl(target)
            if current != action.get("before"):
                raise core.PolicyError(
                    f"sysctl {target} changed since planning: was {action.get('before')!r}, now {current!r}"
                )
        elif kind == "cpu_governor":
            value = str(action.get("value"))
            if value not in core.ALLOWED_GOVERNORS:
                raise core.PolicyError(f"unsupported CPU governor: {value}")
            if not core.governor_supported(value):
                raise core.PolicyError(f"CPU governor {value} is no longer available on all CPUs")
            current = core.active_governors()
            if not current:
                raise core.PolicyError("CPU governor state disappeared since planning")
            if current != action.get("before"):
                raise core.PolicyError("active CPU governors changed since planning")
        elif kind == "file":
            if target not in ALLOWED_FILES:
                raise core.PolicyError(f"file target is not managed by the policy engine: {target}")
            current = _read_text(core.host_path(target))
            before = action.get("before")
            if before is None:
                if current is not None:
                    raise core.PolicyError(f"managed file {target} changed since planning")
            elif current is None or current.strip() != str(before).strip():
                raise core.PolicyError(f"managed file {target} changed since planning")
        elif kind == "pacman-install":
            if not core.command_exists("pacman"):
                raise core.PolicyError("pacman is not available")
            installed = core.pacman_installed(target)
            if installed != action.get("before"):
                raise core.PolicyError(
                    f"package {target} changed since planning: was {action.get('before')!r}, now {installed!r}"
                )
            if installed is None and not core.pacman_available(target):
                raise core.PolicyError(f"package is no longer available: {target}")
        elif kind == "profile-apply":
            if not core.command_exists("mulios-profile"):
                raise core.PolicyError("mulios-profile is not installed")
            rc, out, err = core.run(["mulios-profile", "list"], timeout=30)
            if rc != 0:
                raise core.PolicyError(f"mulios-profile list failed: {err.strip() or rc}")
            available_profiles = [line.strip() for line in out.splitlines() if line.strip()]
            if target not in available_profiles:
                raise core.PolicyError(f"workload profile is no longer available: {target}")
            status = _workload_status()
            current_active = status.get("active_profile")
            pending = bool(status.get("pending"))
            if current_active != action.get("before") or pending:
                raise core.PolicyError("workload profile state changed since planning")


def _journal_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + f"-{os.getpid()}"


def _read_text(path: Any) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _save_journal(journal: dict[str, Any]) -> None:
    core.write_json(core.journal_dir() / f"{journal['id']}.json", journal)


def apply_plan(plan: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    validate_plan(plan)
    if dry_run:
        revalidate_plan(plan)
        return {
            "dry_run": True,
            "journal_id": None,
            "plan": plan,
            "verification": "not-applied",
            "revalidated": True,
        }
    if not core.is_test_root() and os.geteuid() != 0:
        raise core.PolicyError("applying policy plans requires root")

    revalidate_plan(plan)
    state_before = core.load_state()
    state = copy.deepcopy(state_before)
    journal_id = _journal_id()
    config_path = core.host_path("/etc/sysctl.d/90-mulios-policy.conf")
    has_packages = any(action.get("kind") == "pacman-install" for action in plan.get("actions") or [])
    packages_before = core.pacman_snapshot() if has_packages else {}
    journal: dict[str, Any] = {
        "schema_version": 1,
        "id": journal_id,
        "domain": plan["domain"],
        "started_at": core.utc_now(),
        "status": "in_progress",
        "before_state": state_before,
        "before_config": _read_text(config_path),
        "before_governor_persistence": core.governor_persistence_snapshot(),
        "packages_before": packages_before,
        "package_actions": [],
        "actions": [],
        "warnings": [],
        "recovery": None,
    }
    # Write the journal before the first change so an interrupted transaction is recoverable.
    _save_journal(journal)

    try:
        for action in plan.get("actions") or []:
            record = copy.deepcopy(action)
            kind = action["kind"]
            target = action["target"]
            value = action["value"]
            if kind == "sysctl":
                record["before_actual"] = core.read_sysctl(target)
                journal["actions"].append(record)
                _save_journal(journal)
                core.write_sysctl(target, str(value))
                state.setdefault("managed_sysctl", {})[target] = str(value)
            elif kind == "cpu_governor":
                record["before_actual"] = core.active_governors()
                journal["actions"].append(record)
                _save_journal(journal)
                core.write_governor(str(value))
                core.write_governor_persistence(str(value))
                state["managed_governors"] = str(value)
            elif kind == "file":
                path = core.host_path(target)
                record["before_actual"] = _read_text(path)
                journal["actions"].append(record)
                _save_journal(journal)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(str(value) + "\n", encoding="utf-8")
                state.setdefault("managed_files", {})[target] = str(value)
            elif kind == "pacman-install":
                record["before_actual"] = core.pacman_installed(target)
                journal["actions"].append(record)
                journal["package_actions"].append(
                    {"target": target, "before": record["before_actual"], "status": "pending"}
                )
                _save_journal(journal)
                rc, out, err = core.run(["pacman", "-S", "--needed", "--noconfirm", target])
                if rc != 0:
                    journal["package_actions"][-1]["status"] = "failed"
                    journal["package_actions"][-1]["error"] = err.strip() or out.strip()
                    _save_journal(journal)
                    raise core.PolicyError(
                        f"pacman failed for {target} (exit {rc}): {err.strip() or out.strip()}"
                    )
                journal["package_actions"][-1]["status"] = "complete"
                journal["package_actions"][-1]["after"] = core.pacman_installed(target)
                _save_journal(journal)
                managed = state.setdefault("managed_packages", [])
                if target not in managed:
                    managed.append(target)
            elif kind == "profile-apply":
                status = _workload_status()
                record["before_actual"] = status.get("active_profile")
                journal["actions"].append(record)
                _save_journal(journal)
                rc, out, err = core.run(["mulios-profile", "apply", target])
                if rc != 0:
                    raise core.PolicyError(
                        f"mulios-profile apply {target} failed (exit {rc}): {err.strip() or out.strip()}"
                    )
                state["active_workload_profile"] = target

            record["applied"] = True
            _save_journal(journal)

        core.write_sysctl_config(state)
        state["active_plan"] = plan
        state["last_applied_at"] = core.utc_now()
        state["schema_version"] = 1
        core.write_json(core.state_dir() / "state.json", state)
        mismatches = verify_plan(plan)
        if mismatches:
            raise core.PolicyError(
                "verification failed after apply: "
                + "; ".join(f"{item['kind']} {item['target']} ({item.get('detail', '')})" for item in mismatches)
            )
        journal["status"] = "complete"
        journal["finished_at"] = core.utc_now()
        _save_journal(journal)
        return {"dry_run": False, "journal_id": journal_id, "plan": plan, "verification": "passed"}
    except Exception as error:
        journal["status"] = "failed"
        journal["error"] = str(error)
        journal["finished_at"] = core.utc_now()
        _save_journal(journal)
        try:
            recovery = _restore_journal(journal, state_before)
            journal["recovery"] = recovery
            journal["status"] = "rolled-back" if recovery["complete"] else "recovery-incomplete"
        except Exception as rollback_error:  # noqa: BLE001
            journal["status"] = "recovery-incomplete"
            journal["warnings"].append(f"automatic rollback failed: {rollback_error}")
        _save_journal(journal)
        raise


def verify_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    available = plan.get("available") or {}
    if isinstance(available, dict) and "scheduler" in available:
        expected = available["scheduler"] or {}
        current = core.scheduler_snapshot()
        for key in ("requested", "available", "active", "sched_ext_present"):
            if key in expected and expected.get(key) != current.get(key):
                mismatches.append(
                    {
                        "kind": "scheduler",
                        "target": key,
                        "detail": f"observed={current.get(key)!r}",
                        "classification": "violation",
                    }
                )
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
            persistence = core.verify_governor_persistence(str(value))
            matched = bool(active) and all(item == str(value) for item in active.values()) and not persistence
            detail = f"active={active}; persistent={persistence or 'ok'}"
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


def _restore_journal(journal: dict[str, Any], state_before: dict[str, Any]) -> dict[str, Any]:
    warnings: list[str] = []
    failures = 0
    steps: list[str] = []

    for action in reversed(journal.get("actions") or []):
        kind = action["kind"]
        target = action["target"]
        before = action.get("before_actual")
        try:
            if kind == "sysctl":
                if before is not None:
                    core.write_sysctl(target, str(before))
                    steps.append(f"restored sysctl {target}")
                else:
                    warnings.append(f"sysctl {target} had no previous value to restore")
                    failures += 1
            elif kind == "cpu_governor":
                if isinstance(before, dict):
                    for cpu_name, governor in before.items():
                        path = core.host_path(f"/sys/devices/system/cpu/{cpu_name}/cpufreq/scaling_governor")
                        if path.is_file() and governor:
                            path.write_text(str(governor) + "\n", encoding="utf-8")
                    steps.append("restored CPU governor runtime state")
                else:
                    warnings.append("CPU governor had no previous runtime value to restore")
                    failures += 1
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
                steps.append(f"restored file {target}")
            elif kind == "profile-apply":
                previous = before if before is not None else action.get("before")
                if core.command_exists("mulios-profile"):
                    if previous:
                        rc, _, err = core.run(["mulios-profile", "apply", str(previous)], timeout=120)
                    else:
                        rc, _, err = core.run(["mulios-profile", "reset"], timeout=120)
                    if rc != 0:
                        warnings.append(
                            f"could not restore workload profile {previous!r}: {err.strip() or rc}"
                        )
                        failures += 1
                    else:
                        steps.append("restored workload profile")
                else:
                    warnings.append("mulios-profile is missing; workload profile was not restored")
                    failures += 1
        except Exception as error:  # noqa: BLE001
            warnings.append(f"failed to restore {kind} {target}: {error}")
            failures += 1

    # Package rollback uses the pre-transaction package snapshot.
    package_runs = journal.get("package_actions") or []
    if package_runs or journal.get("packages_before"):
        packages_before = journal.get("packages_before") or {}
        try:
            current = core.pacman_snapshot()
        except Exception as error:  # noqa: BLE001
            current = {}
            warnings.append(f"could not read current package state for rollback: {error}")
            failures += 1
        if core.command_exists("pacman"):
            for package in sorted(set(current) - set(packages_before)):
                rc, out, err = core.run(["pacman", "-Rns", "--noconfirm", package], timeout=300)
                if rc == 0:
                    steps.append(f"removed newly installed package {package}")
                else:
                    warnings.append(
                        f"newly installed package {package} remains; remove with: pacman -Rns {package} ({err.strip() or out.strip() or rc})"
                    )
                    failures += 1
            for package, old_version in sorted(packages_before.items()):
                if package not in current or current.get(package) == old_version:
                    continue
                cached = core.find_cached_package(package, old_version)
                if cached is not None:
                    rc, out, err = core.run(["pacman", "-U", "--noconfirm", str(cached)], timeout=300)
                    if rc != 0:
                        warnings.append(
                            f"package {package} remains at {current.get(package)}; restore {old_version} from cache manually"
                        )
                        failures += 1
                    else:
                        steps.append(f"restored package {package} to {old_version}")
                else:
                    warnings.append(
                        f"package {package} remains at {current.get(package)}; previous version {old_version} is not in the pacman cache"
                    )
                    failures += 1
        else:
            if set(current) - set(packages_before):
                warnings.append("pacman is missing; installed packages could not be rolled back")
                failures += 1

    # Restore governor persistence files after runtime state.
    if "before_governor_persistence" in journal:
        try:
            core.restore_governor_persistence_snapshot(journal.get("before_governor_persistence") or {})
            steps.append("restored CPU governor persistence files")
        except Exception as error:  # noqa: BLE001
            warnings.append(f"failed to restore governor persistence files: {error}")
            failures += 1

    try:
        core.write_json(core.state_dir() / "state.json", state_before)
        core.write_sysctl_config(state_before)
        steps.append("restored policy state and sysctl configuration")
    except Exception as error:  # noqa: BLE001
        warnings.append(f"failed to restore policy state: {error}")
        failures += 1

    journal["warnings"].extend(warnings)
    complete = failures == 0
    return {"complete": complete, "warnings": warnings, "steps": steps}


def drift() -> list[dict[str, Any]]:
    state = core.load_state()
    entries: list[dict[str, Any]] = []
    for key, desired in sorted(state.get("managed_sysctl", {}).items()):
        if not core.sysctl_exists(key):
            entries.append(
                {
                    "kind": "sysctl",
                    "target": key,
                    "desired": str(desired),
                    "actual": None,
                    "classification": "unavailable",
                    "reason": "kernel no longer exposes this sysctl",
                }
            )
            continue
        actual = core.read_sysctl(key)
        if actual != str(desired):
            entries.append(
                {
                    "kind": "sysctl",
                    "target": key,
                    "desired": str(desired),
                    "actual": actual,
                    "classification": "violation",
                    "reason": "active sysctl value differs from policy",
                }
            )
    desired_governor = state.get("managed_governors")
    if desired_governor:
        if not core.governor_supported(str(desired_governor)):
            entries.append(
                {
                    "kind": "cpu_governor",
                    "target": "cpufreq",
                    "desired": desired_governor,
                    "actual": core.active_governors(),
                    "classification": "unavailable",
                    "reason": "managed CPU governor is not supported by current hardware",
                }
            )
        else:
            active = core.active_governors()
            for cpu, actual in active.items():
                if actual != desired_governor:
                    entries.append(
                        {
                            "kind": "cpu_governor",
                            "target": cpu,
                            "desired": desired_governor,
                            "actual": actual,
                            "classification": "violation",
                            "reason": "active CPU governor differs from policy",
                        }
                    )
            persistence = core.verify_governor_persistence(str(desired_governor))
            if persistence:
                entries.append(
                    {
                        "kind": "governor_persistence",
                        "target": core.GOVERNOR_UNIT_PATH,
                        "desired": desired_governor,
                        "actual": persistence,
                        "classification": "changed",
                        "reason": "persistent CPU governor files differ from managed state",
                    }
                )
    for target, desired in sorted(state.get("managed_files", {}).items()):
        actual = _read_text(core.host_path(target))
        if (actual or "").strip() != str(desired).strip():
            entries.append(
                {
                    "kind": "file",
                    "target": target,
                    "desired": str(desired),
                    "actual": actual,
                    "classification": "changed",
                    "reason": "managed file content differs from policy",
                }
            )
    return entries


def drift_summary(entries: list[dict[str, Any]] | None = None) -> dict[str, int]:
    items = drift() if entries is None else entries
    summary = {"violation": 0, "changed": 0, "unavailable": 0}
    for item in items:
        classification = str(item.get("classification") or "violation")
        summary[classification] = summary.get(classification, 0) + 1
    return summary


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
        candidates = [item for item in entries if item.get("status") in {"complete", "failed", "in_progress", "recovery-incomplete"}]
        if not candidates:
            raise core.PolicyError("no policy journal entries can be rolled back")
        target = candidates[-1]
    if target.get("status") == "rolled-back":
        return {
            "journal_id": target["id"],
            "status": "already-rolled-back",
            "warnings": target.get("warnings") or [],
            "recovery_complete": True,
        }
    before_state = target.get("before_state") or {}
    result = _restore_journal(target, before_state)
    target["recovery"] = result
    target["status"] = "rolled-back" if result["complete"] else "recovery-incomplete"
    target["rolled_back_at"] = core.utc_now()
    _save_journal(target)
    return {
        "journal_id": target["id"],
        "status": target["status"],
        "warnings": target.get("warnings") or [],
        "recovery_complete": result["complete"],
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
        "drift_summary": drift_summary(mismatches),
    }


def reconcile_plan() -> dict[str, Any]:
    state = core.load_state()
    plan: dict[str, Any] = {
        "schema_version": 1,
        "domain": "hardware_kernel",
        "requested": {"reconcile": True},
        "available": {"scheduler": core.scheduler_snapshot()},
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
    if governor and governor in core.ALLOWED_GOVERNORS and core.governor_supported(governor):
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
        elif core.verify_governor_persistence(str(governor)):
            plan["actions"].append(
                {
                    "kind": "cpu_governor",
                    "target": "cpufreq",
                    "value": governor,
                    "before": active,
                    "reason": "reconcile persistent CPU governor policy",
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
    applied_journals: list[str] = []
    result: dict[str, Any] = {"target_version": target_version, "compatibility": compatibility}
    try:
        if plan["actions"]:
            reconcile = apply_plan(plan)
            result["reconcile"] = reconcile
            if reconcile.get("journal_id"):
                applied_journals.append(reconcile["journal_id"])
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
                    applied = apply_plan(domain_plan)
                    migrations.append(applied)
                    if applied.get("journal_id"):
                        applied_journals.append(applied["journal_id"])
        bundles = (requested.get("software_bundles") or {}).get("bundles") or []
        if bundles:
            bundle_plan = domains.build_plan("software_bundles", {"bundles": bundles})
            if bundle_plan["actions"]:
                applied = apply_plan(bundle_plan)
                migrations.append(applied)
                if applied.get("journal_id"):
                    applied_journals.append(applied["journal_id"])
        if (requested.get("essential_desktop") or {}).get("integrated"):
            essential_plan = domains.build_plan("essential_desktop", {"integrate_essential": True})
            if essential_plan["actions"]:
                applied = apply_plan(essential_plan)
                migrations.append(applied)
                if applied.get("journal_id"):
                    applied_journals.append(applied["journal_id"])
        result["profiles"] = migrations
        result["drift"] = drift()
        result["drift_summary"] = drift_summary(result["drift"])
        result["verified"] = not result["drift"]
        return result
    except Exception as error:
        rollback_warnings: list[str] = []
        rollback_complete = True
        for journal_id in reversed(applied_journals):
            try:
                rolled = rollback(journal_id)
                if not rolled.get("recovery_complete", False):
                    rollback_complete = False
                rollback_warnings.extend(rolled.get("warnings") or [])
            except Exception as rollback_error:  # noqa: BLE001
                rollback_complete = False
                rollback_warnings.append(f"{journal_id}: {rollback_error}")
        suffix = (
            "earlier policy plans were rolled back"
            if rollback_complete
            else "earlier policy plans could not be fully rolled back: " + "; ".join(rollback_warnings)
        )
        raise core.PolicyError(f"policy migration failed: {error}; {suffix}") from error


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
            "recovery_complete": (item.get("recovery") or {}).get("complete")
            if isinstance(item.get("recovery"), dict)
            else None,
        }
        for item in core.load_journals()[-20:]
    ]
    drift_entries = drift()
    return {
        "schema_version": 1,
        "generated_at": core.utc_now(),
        "hardware": hardware,
        "scheduler": core.scheduler_snapshot(),
        "domains": {
            "hardware_kernel": {
                "available_profiles": sorted(profiles),
                "requested_profile": (requested.get("hardware_kernel") or {}).get("profile"),
                "managed_sysctl": state.get("managed_sysctl", {}),
                "managed_governors": state.get("managed_governors"),
                "governor_persistence": core.verify_governor_persistence(
                    str(state.get("managed_governors"))
                )
                if state.get("managed_governors")
                else [],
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
        "drift": drift_entries,
        "drift_summary": drift_summary(drift_entries),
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
