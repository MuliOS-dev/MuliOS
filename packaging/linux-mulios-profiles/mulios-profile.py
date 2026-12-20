#!/usr/bin/env python3
"""MuliOS workload profile engine.

Reads /usr/share/mulios-profile/profile-schema.json, applies validated sysctl
settings, manages optional profile packages/services/schedulers, and keeps
versioned state under /etc/mulios-profile. Supports the installer, MuliOS
Settings, and command-line contracts:
  list, show, describe, preview, status, diff, apply, custom, reset,
  doctor, export, import.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROFILE_DIR = Path(os.environ.get("MULIOS_PROFILE_DIR", "/etc/mulios-profile"))
ACTIVE_FILE = PROFILE_DIR / "active.json"
BASELINE_FILE = PROFILE_DIR / "baseline.json"
CUSTOM_FILE = PROFILE_DIR / "custom.json"
SCHEMA_FILE = Path(
    os.environ.get(
        "MULIOS_PROFILE_SCHEMA", "/usr/share/mulios-profile/profile-schema.json"
    )
)
SYSCTL_FILE = Path(
    os.environ.get(
        "MULIOS_PROFILE_SYSCTL_FILE", "/etc/sysctl.d/90-mulios-profile.conf"
    )
)
SYSCTL_DIR = Path(os.environ.get("MULIOS_PROFILE_SYSCTL_DIR", "/etc/sysctl.d"))
SYSCTL_ROOT = Path(os.environ.get("MULIOS_PROFILE_SYSCTL_ROOT", "/proc/sys"))
KERNEL_CONFIG_FILE = Path(
    os.environ.get(
        "MULIOS_PROFILE_KERNEL_CONFIG",
        "/usr/share/mulios-kernel-builder/config.x86_64",
    )
)
MSHIELD_POLICY_FILE = Path(
    os.environ.get(
        "MULIOS_PROFILE_MSHIELD_POLICY",
        "/usr/share/mulios-kernel-builder/vendor/mshield/policies/default.conf",
    )
)

PACKAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+:-]*$")
SERVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]*$")
REQUIRED_PROFILES = ("gaming", "code", "ai", "study", "privacy", "casual", "custom")


class ProfileError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Small file helpers
# ---------------------------------------------------------------------------


def read_json_file(path: Path, default: Any) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError as exc:
        raise ProfileError(f"cannot read {path}: {exc}") from exc
    try:
        return json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ProfileError(f"invalid JSON in {path}: {exc}") from exc


def write_atomic(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    os.chmod(temporary, mode)
    temporary.replace(path)


def write_json(path: Path, data: Any) -> None:
    write_atomic(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def kernel_release() -> str:
    return os.environ.get("MULIOS_PROFILE_KERNEL_RELEASE") or platform.release()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------


def _string_list(value: Any, field: str, pattern: re.Pattern[str] | None = None) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ProfileError(f"schema: {field} must be a list of non-empty strings")
    if pattern is not None:
        for item in value:
            if not pattern.fullmatch(item):
                raise ProfileError(f"schema: invalid name {item!r} in {field}")
    return list(value)


def parse_setting_value(key: str, value: Any, schema: dict[str, Any]) -> str:
    definitions = schema["settings"]
    if key not in definitions:
        raise ProfileError(f"unsupported setting: {key}")
    if isinstance(value, bool):
        raise ProfileError(f"setting {key} must be an integer")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ProfileError(f"setting {key} must be an integer") from exc
    definition = definitions[key]
    low, high = int(definition["min"]), int(definition["max"])
    if not low <= number <= high:
        raise ProfileError(f"{key}={number} is outside the allowed range {low}..{high}")
    return str(number)


def validate_settings(settings: Any, schema: dict[str, Any]) -> dict[str, str]:
    if not isinstance(settings, dict):
        raise ProfileError("settings must be an object")
    result: dict[str, str] = {}
    for key, value in settings.items():
        if not isinstance(key, str):
            raise ProfileError("settings keys must be strings")
        result[key] = parse_setting_value(key, value, schema)
    if "vm.dirty_background_ratio" in result and "vm.dirty_ratio" in result:
        if int(result["vm.dirty_background_ratio"]) > int(result["vm.dirty_ratio"]):
            raise ProfileError(
                "vm.dirty_background_ratio cannot exceed vm.dirty_ratio"
            )
    return result


def validate_schema(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ProfileError("schema: root must be an object")
    if data.get("schema_version") != 1:
        raise ProfileError("schema: unsupported schema_version")
    settings = data.get("settings")
    if not isinstance(settings, dict) or not settings:
        raise ProfileError("schema: settings must be a non-empty object")
    for key, definition in settings.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", key):
            raise ProfileError(f"schema: invalid setting key {key!r}")
        if not isinstance(definition, dict):
            raise ProfileError(f"schema: setting {key} must be an object")
        low, high = definition.get("min"), definition.get("max")
        if not isinstance(low, int) or not isinstance(high, int) or low > high:
            raise ProfileError(f"schema: setting {key} needs integer min <= max")
        if not isinstance(definition.get("description"), str) or not definition["description"].strip():
            raise ProfileError(f"schema: setting {key} needs a description")

    groups = data.get("groups")
    if not isinstance(groups, dict):
        raise ProfileError("schema: groups must be an object")
    for name, group in groups.items():
        if not isinstance(name, str) or not name:
            raise ProfileError("schema: invalid group name")
        if not isinstance(group, dict):
            raise ProfileError(f"schema: group {name} must be an object")
        _string_list(group.get("repo"), f"groups.{name}.repo", PACKAGE_RE)

    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        raise ProfileError("schema: profiles must be an object")
    for required in REQUIRED_PROFILES:
        if required not in profiles:
            raise ProfileError(f"schema: missing required profile {required}")
    for slug, profile in profiles.items():
        if not isinstance(slug, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", slug):
            raise ProfileError(f"schema: invalid profile name {slug!r}")
        if not isinstance(profile, dict):
            raise ProfileError(f"schema: profile {slug} must be an object")
        if not isinstance(profile.get("name"), str) or not profile["name"].strip():
            raise ProfileError(f"schema: profile {slug} needs a name")
        if not isinstance(profile.get("description"), str) or not profile["description"].strip():
            raise ProfileError(f"schema: profile {slug} needs a description")
        validate_settings(profile.get("settings", {}), data)
        packages = profile.get("packages")
        if not isinstance(packages, dict):
            raise ProfileError(f"schema: profile {slug} packages must be an object")
        _string_list(packages.get("repo"), f"profiles.{slug}.packages.repo", PACKAGE_RE)
        _string_list(packages.get("aur"), f"profiles.{slug}.packages.aur", PACKAGE_RE)
        profile_groups = _string_list(profile.get("groups", []), f"profiles.{slug}.groups")
        for group in profile_groups:
            if group not in groups:
                raise ProfileError(f"schema: profile {slug} references unknown group {group}")
        services = profile.get("services")
        if not isinstance(services, dict):
            raise ProfileError(f"schema: profile {slug} services must be an object")
        _string_list(services.get("enable", []), f"profiles.{slug}.services.enable", SERVICE_RE)
        _string_list(services.get("disable", []), f"profiles.{slug}.services.disable", SERVICE_RE)
        scheduler = profile.get("scheduler")
        if not isinstance(scheduler, dict):
            raise ProfileError(f"schema: profile {slug} scheduler must be an object")
        target = scheduler.get("profile")
        if target is not None and (not isinstance(target, str) or not target.strip()):
            raise ProfileError(f"schema: profile {slug} scheduler.profile is invalid")
        command = scheduler.get("command")
        if command is not None:
            _string_list(command, f"profiles.{slug}.scheduler.command")
            if command and command[0] != "scxctl":
                raise ProfileError(f"schema: profile {slug} scheduler must use scxctl")
            if target is None and command:
                raise ProfileError(f"schema: profile {slug} has scheduler command without profile")
        if target is not None and not command:
            raise ProfileError(f"schema: profile {slug} scheduler needs a command")
        _string_list(profile.get("warnings", []), f"profiles.{slug}.warnings")

    order = data.get("profile_order")
    if order is None:
        data["profile_order"] = list(profiles.keys())
    else:
        order = _string_list(order, "profile_order")
        for slug in order:
            if slug not in profiles:
                raise ProfileError(f"schema: profile_order references unknown profile {slug}")
        if len(set(order)) != len(order):
            raise ProfileError("schema: profile_order has duplicates")
        data["profile_order"] = order
    return data


def load_schema() -> dict[str, Any]:
    data = read_json_file(SCHEMA_FILE, None)
    if data is None:
        raise ProfileError(f"profile schema not found: {SCHEMA_FILE}")
    return validate_schema(data)


def profile_entry(schema: dict[str, Any], profile: str) -> dict[str, Any]:
    profiles = schema["profiles"]
    if profile not in profiles:
        raise ProfileError(f"unknown profile: {profile}")
    return profiles[profile]


def custom_settings(schema: dict[str, Any]) -> dict[str, str]:
    raw = read_json_file(CUSTOM_FILE, {})
    if isinstance(raw, dict) and isinstance(raw.get("settings"), dict):
        raw = raw["settings"]
    if raw in ({}, None):
        return {}
    if not isinstance(raw, dict):
        raise ProfileError(f"invalid custom profile state in {CUSTOM_FILE}")
    return validate_settings(raw, schema)


def profile_settings(schema: dict[str, Any], profile: str) -> dict[str, str]:
    if profile == "custom":
        return custom_settings(schema)
    entry = profile_entry(schema, profile)
    return validate_settings(entry.get("settings", {}), schema)


# ---------------------------------------------------------------------------
# Runtime sysctl helpers
# ---------------------------------------------------------------------------


def setting_path(key: str) -> Path:
    return SYSCTL_ROOT / key.replace(".", "/")


def setting_available(key: str) -> bool:
    return setting_path(key).is_file()


def read_runtime_setting(key: str) -> str | None:
    path = setting_path(key)
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def capture_runtime_settings(schema: dict[str, Any]) -> dict[str, str]:
    captured: dict[str, str] = {}
    for key in schema["settings"]:
        value = read_runtime_setting(key)
        if value is not None:
            captured[key] = value
    return captured


def sysctl_config_text(settings: dict[str, str]) -> str:
    config = "# Managed by mulios-profile; do not edit.\n"
    config += "".join(f"{key} = {value}\n" for key, value in sorted(settings.items()))
    return config


def apply_runtime_settings(settings: dict[str, str]) -> None:
    if not settings:
        return
    proc_root = Path("/proc/sys").resolve()
    if SYSCTL_ROOT.resolve() == proc_root:
        sysctl = shutil.which("sysctl") or (
            "/usr/bin/sysctl" if Path("/usr/bin/sysctl").is_file() else None
        )
        if sysctl:
            result = subprocess.run(
                [sysctl, "-p", str(SYSCTL_FILE)],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or f"exit {result.returncode}"
                raise ProfileError(f"cannot apply sysctl settings: {detail}")
            return
    # Alternate sysctl root (tests) or systems without sysctl: write directly.
    for key, value in settings.items():
        path = setting_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")


def restore_runtime_settings(settings: dict[str, str]) -> list[str]:
    failures: list[str] = []
    for key, value in sorted(settings.items()):
        path = setting_path(key)
        if not path.is_file():
            continue
        try:
            path.write_text(str(value) + "\n", encoding="utf-8")
        except OSError as exc:
            failures.append(f"{key}: {exc}")
    return failures


# ---------------------------------------------------------------------------
# State files and migration
# ---------------------------------------------------------------------------


def normalize_active(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {
            "state_version": 1,
            "profile": "none",
            "groups": [],
            "pending_actions": [],
            "active_source": None,
        }
    profile = str(raw.get("profile") or "none").strip().lower() or "none"
    if profile in {"not configured", "system baseline"}:
        profile = "none"
    groups_raw = raw.get("groups", [])
    groups = (
        [str(item) for item in groups_raw if isinstance(item, str)]
        if isinstance(groups_raw, list)
        else []
    )
    pending_raw = raw.get("pending_actions", [])
    pending = (
        [str(item) for item in pending_raw if isinstance(item, str)]
        if isinstance(pending_raw, list)
        else []
    )
    result = dict(raw)
    result.update(
        {
            "state_version": 1,
            "profile": profile,
            "groups": groups,
            "pending_actions": pending,
            "active_source": raw.get("active_source"),
        }
    )
    return result


def read_active() -> dict[str, Any]:
    return normalize_active(read_json_file(ACTIVE_FILE, {}))


def read_baseline(schema: dict[str, Any]) -> tuple[dict[str, Any], bool] | None:
    raw = read_json_file(BASELINE_FILE, None)
    if raw is None:
        return None
    changed = False
    if isinstance(raw, dict) and isinstance(raw.get("settings"), dict):
        settings = validate_settings(raw["settings"], schema)
        saved_release = raw.get("kernel_release")
        if raw.get("schema_version") != 1:
            changed = True
    elif isinstance(raw, dict):
        # Legacy flat baseline written by mulios-profile v0.
        settings = validate_settings(raw, schema)
        saved_release = None
        changed = True
    else:
        raise ProfileError(f"invalid baseline state in {BASELINE_FILE}")
    release = kernel_release()
    if saved_release != release:
        # Kernel-release rebaseline: keep the saved safe policy values for keys
        # already present, fill any new keys from the running kernel, and record
        # the current kernel release. This never weakens saved baseline values.
        for key in schema["settings"]:
            if key not in settings:
                value = read_runtime_setting(key)
                if value is not None:
                    settings[key] = value
        changed = True
    return (
        {
            "schema_version": 1,
            "kernel_release": release,
            "settings": settings,
        },
        changed,
    )


def ensure_baseline(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    existing = read_baseline(schema)
    if existing is not None:
        return existing
    release = kernel_release()
    baseline = {
        "schema_version": 1,
        "kernel_release": release,
        "settings": capture_runtime_settings(schema),
    }
    return baseline, True


def backup_legacy_state() -> None:
    """Create one-time *.v0.bak copies for legacy state files."""
    checks: list[tuple[Path, str]] = [
        (ACTIVE_FILE, "active"),
        (BASELINE_FILE, "baseline"),
        (CUSTOM_FILE, "custom"),
    ]
    for path, kind in checks:
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            continue
        if kind == "active":
            legacy = not isinstance(raw, dict) or raw.get("state_version") != 1
        elif kind == "baseline":
            legacy = not (
                isinstance(raw, dict)
                and raw.get("schema_version") == 1
                and isinstance(raw.get("settings"), dict)
            )
        else:
            legacy = not (
                isinstance(raw, dict)
                and raw.get("state_version") == 1
                and isinstance(raw.get("settings"), dict)
            )
        if legacy:
            backup = path.with_name(path.name + ".v0.bak")
            if not backup.exists():
                shutil.copy2(path, backup)
                os.chmod(backup, 0o644)


# ---------------------------------------------------------------------------
# Preview, status and diff payloads
# ---------------------------------------------------------------------------


def preview_payload(schema: dict[str, Any], profile: str) -> dict[str, Any]:
    entry = profile_entry(schema, profile)
    settings = profile_settings(schema, profile)
    packages = entry.get("packages", {})
    groups = entry.get("groups", [])
    optional_groups = {
        group: list(schema["groups"][group]["repo"]) for group in groups if group in schema["groups"]
    }
    services = entry.get("services", {})
    scheduler = entry.get("scheduler", {})
    return {
        "profile": profile,
        "name": entry["name"],
        "description": entry["description"],
        "settings": settings,
        "packages": {
            "repo": list(packages.get("repo", [])),
            "aur": list(packages.get("aur", [])),
            "optional_groups": optional_groups,
        },
        "groups": list(groups),
        "services": {
            "enable": list(services.get("enable", [])),
            "disable": list(services.get("disable", [])),
        },
        "scheduler": {
            "profile": scheduler.get("profile"),
            "command": list(scheduler.get("command") or []) or None,
        },
        "warnings": list(entry.get("warnings", [])),
    }


def detect_scheduler_active() -> str | None:
    for path in (
        Path("/sys/kernel/sched_ext/root/ops"),
        Path("/sys/kernel/sched_ext/ops"),
        Path("/sys/kernel/sched_ext/state"),
    ):
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text and text.lower() not in {"disabled", "0", "none"}:
            return text.splitlines()[0].strip()
    return None


def sysctl_conflicts(keys: set[str]) -> dict[str, list[str]]:
    conflicts: dict[str, list[str]] = {}
    if not SYSCTL_DIR.is_dir():
        return conflicts
    own_name = SYSCTL_FILE.name
    for path in sorted(SYSCTL_DIR.glob("*.conf")):
        if path.name == own_name:
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        matched: set[str] = set()
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            if "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in keys:
                    matched.add(key)
        if matched:
            conflicts[path.name] = sorted(matched)
    return conflicts


def status_payload(schema: dict[str, Any]) -> dict[str, Any]:
    active = read_active()
    profile = active.get("profile", "none")
    if profile not in schema["profiles"]:
        profile = "none"
    entry = schema["profiles"].get(profile)
    target_keys: set[str] = set()
    scheduler_profile: str | None = None
    if entry is not None:
        target_keys = set(profile_settings(schema, profile).keys())
        scheduler_profile = entry.get("scheduler", {}).get("profile")
    unavailable = sorted(key for key in target_keys if not setting_available(key))
    pending_actions = active.get("pending_actions", [])
    scxctl_available = shutil.which("scxctl") is not None
    scheduler = {
        "active": detect_scheduler_active(),
        "profile": scheduler_profile,
        "scxctl_available": scxctl_available,
    }
    return {
        "schema_version": 1,
        "generated_at": now_iso(),
        "active_profile": profile,
        "kernel_release": kernel_release(),
        "scheduler": scheduler,
        "pending": bool(pending_actions) or active.get("pending") is True,
        "pending_actions": pending_actions,
        "active_source": active.get("active_source"),
        "groups": active.get("groups", []),
        "unavailable_keys": unavailable,
        "conflicts": sysctl_conflicts(target_keys),
    }


def diff_payload(schema: dict[str, Any], profile: str) -> list[dict[str, str]]:
    target = profile_settings(schema, profile)
    active = read_active()
    active_profile = active.get("profile", "none")
    baseline_data = ensure_baseline(schema)[0]
    baseline = baseline_data.get("settings", {})
    if active_profile in schema["profiles"] and active_profile != "none":
        try:
            before_settings = profile_settings(schema, active_profile)
        except ProfileError:
            before_settings = {}
    else:
        before_settings = {}
    entries: list[dict[str, str]] = []
    for key in sorted(schema["settings"]):
        current = read_runtime_setting(key)
        before = (
            before_settings.get(key)
            if active_profile not in {"none", "custom"} and key in before_settings
            else None
        )
        if before is None:
            before = current if current is not None else baseline.get(key, "System baseline")
        after = (
            target[key]
            if key in target
            else baseline.get(key, current if current is not None else "System baseline")
        )
        if str(before) == str(after):
            continue
        entries.append(
            {
                "key": key,
                "before": str(before),
                "after": str(after),
                "description": schema["settings"][key]["description"],
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def print_preview(schema: dict[str, Any], profile: str, as_json: bool) -> None:
    payload = preview_payload(schema, profile)
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print(f"{payload['name']} ({profile})")
    print(payload["description"])
    repo = " ".join(payload["packages"]["repo"]) or "none"
    print(f"Packages: {repo}")
    if payload["packages"]["aur"]:
        print("AUR (manual): " + " ".join(payload["packages"]["aur"]))
    for group, items in payload["packages"]["optional_groups"].items():
        print(f"Optional group {group}: " + (" ".join(items) or "empty"))
    scheduler = payload["scheduler"]
    scheduler_text = scheduler.get("profile") or "kernel default (EEVDF)"
    if scheduler.get("command"):
        scheduler_text += " (" + " ".join(scheduler["command"]) + ")"
    print(f"Scheduler: {scheduler_text}")
    services = payload["services"]
    if services["enable"] or services["disable"]:
        print(
            "Services: enable "
            + (" ".join(services["enable"]) or "none")
            + "; disable "
            + (" ".join(services["disable"]) or "none")
        )
    for warning in payload["warnings"]:
        print(f"Warning: {warning}")


def print_status(schema: dict[str, Any], as_json: bool) -> None:
    payload = status_payload(schema)
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print(f"Active profile: {payload['active_profile']}")
    print(f"Kernel: {payload['kernel_release']}")
    scheduler = payload["scheduler"]
    active = scheduler.get("active") or "kernel default (EEVDF)"
    target = scheduler.get("profile") or "kernel default (EEVDF)"
    print(f"Scheduler: {active} (target: {target})")
    print(
        "scxctl: "
        + ("available" if scheduler.get("scxctl_available") else "not installed")
    )
    if payload["groups"]:
        print("Optional groups: " + ", ".join(payload["groups"]))
    if payload["unavailable_keys"]:
        print("Unavailable keys: " + ", ".join(payload["unavailable_keys"]))
    if payload["conflicts"]:
        for file, keys in payload["conflicts"].items():
            print(f"Conflicting sysctl file {file}: {', '.join(keys)}")
    if payload["pending_actions"]:
        print("Pending actions:")
        for action in payload["pending_actions"]:
            print(f"  - {action}")


def print_diff(schema: dict[str, Any], profile: str, as_json: bool) -> None:
    entries = diff_payload(schema, profile)
    if as_json:
        print(json.dumps(entries, indent=2, sort_keys=True))
        return
    if not entries:
        print("No runtime differences from the system baseline.")
        return
    for entry in entries:
        print(f"{entry['key']}: {entry['before']} -> {entry['after']}")
        print(f"  {entry['description']}")


def cmd_doctor(schema: dict[str, Any], as_json: bool) -> None:
    active = read_active()
    profile = active.get("profile", "none")
    if profile not in schema["profiles"]:
        profile = "none"
    baseline_data = ensure_baseline(schema)[0]
    target_keys = set(profile_settings(schema, profile).keys()) if profile != "none" else set()
    unavailable = sorted(key for key in target_keys if not setting_available(key))
    conflicts = sysctl_conflicts(target_keys)
    scheduler_target = (
        schema["profiles"][profile].get("scheduler", {}).get("profile")
        if profile in schema["profiles"]
        else None
    )
    compiled_floor = "unknown (kernel config not found)"
    try:
        for line in KERNEL_CONFIG_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("CONFIG_SECURITY_MSHIELD="):
                value = line.split("=", 1)[1].strip()
                compiled_floor = (
                    "CONFIG_SECURITY_MSHIELD=y (compiled into kernel)"
                    if value == "y"
                    else f"CONFIG_SECURITY_MSHIELD={value}"
                )
                break
    except OSError:
        pass
    cmdline = ""
    try:
        cmdline = Path("/proc/cmdline").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    mshield_params = [token for token in cmdline.split() if token.startswith("mshield")]
    floor_values = {"ptrace_scope": 1, "read_scope": 0}
    try:
        for line in MSHIELD_POLICY_FILE.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or "=" not in stripped:
                continue
            name, raw_value = stripped.split("=", 1)
            key = {"ptrace_scope": "ptrace_scope", "ptrace_read_scope": "read_scope"}.get(
                name.strip()
            )
            if key is not None:
                floor_values[key] = int(raw_value.strip())
    except (OSError, ValueError):
        pass
    mshield_requests: list[dict[str, object]] = []
    mshield_ignored: list[dict[str, object]] = []
    for token in mshield_params:
        match = re.fullmatch(r"mshield\.(ptrace_scope|read_scope)=(-?\d+)", token)
        if not match:
            continue
        name, raw_value = match.group(1), int(match.group(2))
        request: dict[str, object] = {
            "parameter": f"mshield.{name}",
            "value": raw_value,
            "compiled_floor": floor_values[name],
        }
        mshield_requests.append(request)
        if raw_value < floor_values[name]:
            mshield_ignored.append(request)
    lsm_state = "unknown"
    try:
        lsm_state = Path("/sys/kernel/security/lsm").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    payload = {
        "schema_version": 1,
        "schema_file": str(SCHEMA_FILE),
        "active_profile": profile,
        "active_source": active.get("active_source"),
        "kernel_release": kernel_release(),
        "baseline_present": BASELINE_FILE.is_file(),
        "baseline_kernel_release": baseline_data.get("kernel_release"),
        "groups": active.get("groups", []),
        "target_keys": sorted(target_keys),
        "unavailable_keys": unavailable,
        "conflicts": conflicts,
        "pending_actions": active.get("pending_actions", []),
        "scheduler": {
            "target_profile": scheduler_target,
            "active": detect_scheduler_active(),
            "scxctl_available": shutil.which("scxctl") is not None,
        },
        "mshield": {
            "compiled_floor": compiled_floor,
            "compiled_policy_floor": floor_values,
            "lsm_state": lsm_state,
            "boot_parameters": mshield_params,
            "boot_requests": mshield_requests,
            "ignored_below_floor_boot_requests": mshield_ignored,
            "precedence": "Compiled policy floor wins over lower early_param boot requests; accepted values must be 0..3 and at or above the compiled floor.",
        },
    }
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print("MuliOS profile doctor")
    print(f"  Schema: {SCHEMA_FILE} (version 1)")
    print(
        f"  Active profile: {profile}"
        + (f" (source: {active.get('active_source')})" if active.get("active_source") else "")
    )
    print(f"  Kernel release: {kernel_release()}")
    print(
        "  Baseline: "
        + (
            f"present (kernel {baseline_data.get('kernel_release')})"
            if BASELINE_FILE.is_file()
            else "missing (will be captured on apply)"
        )
    )
    if active.get("groups"):
        print("  Groups: " + ", ".join(active["groups"]))
    if unavailable:
        print("  Unavailable runtime keys: " + ", ".join(unavailable))
    else:
        print("  Runtime keys: all available")
    if conflicts:
        for file, keys in conflicts.items():
            print(f"  Conflicting sysctl file {file}: {', '.join(keys)}")
    else:
        print("  Conflicting sysctl files: none")
    print(
        "  Scheduler: target "
        + (scheduler_target or "kernel default (EEVDF)")
        + ", active "
        + (detect_scheduler_active() or "kernel default (EEVDF)")
        + ", scxctl "
        + ("available" if payload["scheduler"]["scxctl_available"] else "not installed")
    )
    for action in payload["pending_actions"]:
        print(f"  Pending: {action}")
    print("  MShield:")
    print(f"    Compiled floor: {compiled_floor}")
    print(
        "    Compiled policy floor: "
        + ", ".join(f"{key}={value}" for key, value in floor_values.items())
    )
    print(f"    Effective scope: LSM={lsm_state}; boot params={mshield_params or 'none'}")
    if mshield_ignored:
        print(
            "    Ignored below-floor boot requests: "
            + ", ".join(
                f"{item['parameter']}={item['value']} (floor {item['compiled_floor']})"
                for item in mshield_ignored
            )
        )
    else:
        print("    Ignored below-floor boot requests: none")
    print("    Precedence: " + payload["mshield"]["precedence"])


def systemctl_run(action: str, service: str) -> str | None:
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return f"systemctl not found; cannot {action} {service}"
    result = subprocess.run(
        [systemctl, action, service], capture_output=True, text=True
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        return f"systemctl {action} {service} failed: {detail}"
    return None


def network_available() -> bool:
    try:
        with socket.create_connection(("geo.mirror.pkgbuild.com", 443), timeout=2):
            return True
    except OSError:
        return False


def installed_packages() -> set[str] | None:
    pacman = shutil.which("pacman")
    if not pacman:
        return None
    result = subprocess.run([pacman, "-Qq"], capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def install_packages(packages: list[str]) -> tuple[list[str], list[str]]:
    """Install repo packages; returns (messages, pending_actions)."""
    messages: list[str] = []
    pending: list[str] = []
    if not packages:
        return messages, pending
    pacman = shutil.which("pacman")
    if not pacman:
        message = "Profile packages skipped: pacman is not installed"
        messages.append(message)
        pending.append(message)
        return messages, pending
    installed = installed_packages()
    missing = (
        list(packages)
        if installed is None
        else [package for package in packages if package not in installed]
    )
    if not missing:
        messages.append("Profile packages are already installed.")
        return messages, pending
    if not network_available():
        message = (
            "Offline: profile packages were not installed. Run: pacman -S --needed "
            "--noconfirm " + " ".join(missing)
        )
        messages.append(message)
        pending.append(message)
        return messages, pending
    result = subprocess.run(
        [pacman, "-S", "--needed", "--noconfirm", *missing],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        message = (
            f"Profile package installation failed; run: pacman -S --needed --noconfirm "
            + " ".join(missing)
            + f" ({detail})"
        )
        messages.append(message)
        pending.append(message)
        return messages, pending
    messages.append("Installed profile packages: " + " ".join(missing))
    return messages, pending


def run_scheduler_step(schema: dict[str, Any], profile: str) -> tuple[list[str], list[str], str | None]:
    """Switch the optional scheduler; returns (messages, pending, scheduler_active)."""
    messages: list[str] = []
    pending: list[str] = []
    entry = profile_entry(schema, profile)
    scheduler = entry.get("scheduler", {})
    target = scheduler.get("profile")
    command = scheduler.get("command")
    scxctl = shutil.which("scxctl")
    if target is None:
        messages.append("Scheduler: kernel default (EEVDF)")
        if scxctl:
            result = subprocess.run([scxctl, "stop"], capture_output=True, text=True)
            if result.returncode != 0:
                detail = result.stderr.strip() or f"exit {result.returncode}"
                messages.append(f"Warning: scxctl stop failed: {detail}")
        return messages, pending, None
    if not scxctl:
        message = (
            f"Scheduler switch to {target} skipped: scxctl is not installed "
            "(install the optional sched_ext group with scx-scheds and scx-tools)"
        )
        messages.append(message)
        pending.append(message)
        return messages, pending, None
    argv = [scxctl, *list(command)[1:]] if command else []
    if not argv:
        return messages, pending, None
    result = subprocess.run(argv, capture_output=True, text=True)
    if result.returncode == 0:
        messages.append(f"Scheduler: {target} (" + " ".join(command) + ")")
        return messages, pending, target
    detail = result.stderr.strip() or f"exit {result.returncode}"
    message = f"Scheduler switch to {target} failed; keeping EEVDF fallback ({detail})"
    messages.append(message)
    pending.append(message)
    subprocess.run([scxctl, "stop"], capture_output=True, text=True)
    return messages, pending, None


def cmd_apply(schema: dict[str, Any], args: argparse.Namespace) -> None:
    active = read_active()
    if args.boot:
        active_profile = active.get("profile", "none")
        profile = active_profile if active_profile in schema["profiles"] else "casual"
        if profile == "none":
            profile = args.profile or "casual"
    else:
        if not args.profile:
            raise ProfileError("a profile name is required unless --boot is used")
        profile = args.profile
    entry = profile_entry(schema, profile)
    boot = bool(args.boot)
    if boot:
        args.no_packages = True
        args.no_services = True
        args.no_scheduler = True

    selected_groups: list[str] = []
    if boot or active.get("profile") == profile:
        selected_groups = [
            group
            for group in active.get("groups", [])
            if isinstance(group, str) and group in schema["groups"]
        ]
    for group in args.group or []:
        if group not in schema["groups"]:
            raise ProfileError(f"unknown optional group: {group}")
        allowed = entry.get("groups", [])
        if profile != "custom" and group not in allowed:
            raise ProfileError(f"optional group {group} is not available for profile {profile}")
        if group not in selected_groups:
            selected_groups.append(group)

    settings = profile_settings(schema, profile)
    baseline, baseline_changed = ensure_baseline(schema)
    available = {key: value for key, value in settings.items() if setting_available(key)}
    missing = sorted(set(settings) - set(available))
    config_text = sysctl_config_text(available)

    package_def = entry.get("packages", {})
    repo_packages: list[str] = []
    for package in list(package_def.get("repo", [])):
        if package not in repo_packages:
            repo_packages.append(package)
    for group in selected_groups:
        for package in schema["groups"].get(group, {}).get("repo", []):
            if package not in repo_packages:
                repo_packages.append(package)
    aur_packages = list(package_def.get("aur", []))

    services_def = entry.get("services", {})
    enable_services = list(services_def.get("enable", []))
    extra_disable = list(services_def.get("disable", []))
    previous_profile = active.get("profile", "none")
    previous_services: set[str] = set()
    if previous_profile in schema["profiles"]:
        previous_services = set(
            schema["profiles"][previous_profile].get("services", {}).get("enable", [])
        )
    disable_services = sorted((previous_services - set(enable_services)) | set(extra_disable))

    scheduler_def = entry.get("scheduler", {})
    scheduler_target = scheduler_def.get("profile")
    scheduler_command = scheduler_def.get("command") or []

    if missing:
        print("Unavailable on this kernel: " + ", ".join(missing), file=sys.stderr)

    if args.dry_run:
        print(f"Profile: {profile}")
        print(config_text, end="")
        if selected_groups:
            print("Optional groups: " + ", ".join(selected_groups))
        if repo_packages:
            print("Repo packages: " + " ".join(repo_packages))
        if aur_packages:
            print("AUR (manual): " + " ".join(aur_packages))
        if enable_services:
            print("Enable services: " + " ".join(enable_services))
        if disable_services:
            print("Disable services: " + " ".join(disable_services))
        if scheduler_target:
            print("Scheduler: " + " ".join(scheduler_command))
        else:
            print("Scheduler: kernel default (EEVDF)")
        return
    if os.geteuid() != 0:
        raise ProfileError("applying a profile requires root")

    backup_legacy_state()
    if baseline_changed or not BASELINE_FILE.is_file():
        write_json(BASELINE_FILE, baseline)
    write_atomic(SYSCTL_FILE, config_text)
    apply_runtime_settings(available)

    pending: list[str] = []
    messages: list[str] = []
    scheduler_active = active.get("scheduler_active")
    services_enabled = active.get("services_enabled", [])
    pending_actions = active.get("pending_actions", [])
    if boot:
        print("Boot apply: package, service and scheduler steps skipped")
    else:
        if args.no_packages:
            print("Package installation skipped (--no-packages)")
        else:
            package_messages, package_pending = install_packages(repo_packages)
            messages.extend(package_messages)
            pending.extend(package_pending)
        if aur_packages:
            print("AUR packages (manual installation only): " + " ".join(aur_packages))

        if args.no_services:
            print("Service changes skipped (--no-services)")
        else:
            services_enabled = enable_services
            for service in enable_services:
                error = systemctl_run("enable", service)
                if error:
                    messages.append(error)
                    pending.append(error)
                else:
                    messages.append(f"Enabled service: {service}")
            for service in disable_services:
                error = systemctl_run("disable", service)
                if error:
                    messages.append(error)
                    pending.append(error)
                else:
                    messages.append(f"Disabled service: {service}")

        if args.no_scheduler:
            print("Scheduler step skipped (--no-scheduler)")
        else:
            scheduler_messages, scheduler_pending, scheduler_active = run_scheduler_step(
                schema, profile
            )
            messages.extend(scheduler_messages)
            pending.extend(scheduler_pending)
        pending_actions = pending
    for message in messages:
        print(message)
    for message in pending:
        print(f"Warning: {message}", file=sys.stderr)

    new_active = {
        "state_version": 1,
        "profile": profile,
        "groups": selected_groups,
        "kernel_release": kernel_release(),
        "applied_at": now_iso(),
        "active_source": "boot" if boot else "apply",
        "settings": available,
        "unavailable_keys": missing,
        "pending_actions": pending_actions,
        "scheduler_active": scheduler_active,
        "services_enabled": services_enabled,
    }
    write_json(ACTIVE_FILE, new_active)
    print(f"Applied MuliOS {profile} profile" + (" at boot" if boot else ""))


def cmd_custom(schema: dict[str, Any], args: argparse.Namespace) -> None:
    if not args.set and not args.unset:
        print(json.dumps(custom_settings(schema), indent=2, sort_keys=True))
        return
    if os.geteuid() != 0:
        raise ProfileError("editing custom settings requires root")
    backup_legacy_state()
    settings = custom_settings(schema)
    for item in args.set or []:
        if "=" not in item:
            raise ProfileError(f"expected KEY=VALUE, got {item}")
        key, value = item.split("=", 1)
        parsed = validate_settings({key: value}, schema)
        settings[key] = parsed[key]
    for key in args.unset or []:
        if key not in schema["settings"]:
            raise ProfileError(f"unsupported setting: {key}")
        settings.pop(key, None)
    validated = validate_settings(settings, schema)
    write_json(CUSTOM_FILE, {"state_version": 1, "settings": validated})
    print(f"Saved {len(validated)} custom settings")


def cmd_reset(schema: dict[str, Any], args: argparse.Namespace) -> None:
    active = read_active()
    previous_profile = active.get("profile", "none")
    baseline_entry = read_baseline(schema)
    baseline_settings = baseline_entry[0]["settings"] if baseline_entry else {}
    if args.dry_run:
        print("Reset MuliOS profile to the system baseline")
        if previous_profile != "none":
            print(f"Previous profile: {previous_profile}")
        if baseline_settings:
            print("Restore baseline settings: " + ", ".join(sorted(baseline_settings)))
        print(f"Remove managed sysctl file: {SYSCTL_FILE}")
        return
    if os.geteuid() != 0:
        raise ProfileError("resetting a profile requires root")
    backup_legacy_state()
    failures = restore_runtime_settings(baseline_settings)
    try:
        SYSCTL_FILE.unlink()
    except FileNotFoundError:
        pass
    if previous_profile in schema["profiles"]:
        for service in schema["profiles"][previous_profile].get("services", {}).get("enable", []):
            error = systemctl_run("disable", service)
            if error:
                print(f"Warning: {error}", file=sys.stderr)
    scxctl = shutil.which("scxctl")
    if scxctl:
        subprocess.run([scxctl, "stop"], capture_output=True, text=True)
    write_json(
        ACTIVE_FILE,
        {
            "state_version": 1,
            "profile": "none",
            "groups": [],
            "kernel_release": kernel_release(),
            "applied_at": now_iso(),
            "active_source": "reset",
            "settings": {},
            "unavailable_keys": [],
            "pending_actions": [],
            "scheduler_active": None,
            "services_enabled": [],
        },
    )
    for failure in failures:
        print(f"Warning: could not restore {failure}", file=sys.stderr)
    print("Reset MuliOS profile to the system baseline")


def cmd_export(schema: dict[str, Any], args: argparse.Namespace) -> None:
    baseline_entry = read_baseline(schema)
    payload = {
        "schema_version": 1,
        "exported_at": now_iso(),
        "active": read_active(),
        "custom": custom_settings(schema),
        "baseline": baseline_entry[0] if baseline_entry else None,
    }
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output:
        write_atomic(Path(args.output), text)
        print(f"Exported profile state to {args.output}")
    else:
        print(text, end="")


def cmd_import(schema: dict[str, Any], args: argparse.Namespace) -> None:
    if args.path == "-":
        try:
            payload = json.load(sys.stdin)
        except (TypeError, ValueError) as exc:
            raise ProfileError(f"invalid import JSON: {exc}") from exc
    else:
        payload = read_json_file(Path(args.path), None)
        if payload is None:
            raise ProfileError(f"import file not found: {args.path}")
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ProfileError("import: unsupported or missing schema_version")
    custom = validate_settings(payload.get("custom", {}), schema)
    baseline_raw = payload.get("baseline")
    baseline = None
    if isinstance(baseline_raw, dict):
        baseline_settings = validate_settings(
            baseline_raw.get("settings", baseline_raw), schema
        )
        baseline = {
            "schema_version": 1,
            "kernel_release": baseline_raw.get("kernel_release") or kernel_release(),
            "settings": baseline_settings,
        }
    active = normalize_active(payload.get("active", {}))
    profile = active["profile"]
    if profile != "none" and profile not in schema["profiles"]:
        raise ProfileError(f"import: unknown profile {profile}")
    for group in active["groups"]:
        if group not in schema["groups"]:
            raise ProfileError(f"import: unknown optional group {group}")
    if args.dry_run:
        print(f"Import profile state for {profile} ({len(custom)} custom settings)")
        return
    if os.geteuid() != 0:
        raise ProfileError("importing profile state requires root")
    backup_legacy_state()
    write_json(CUSTOM_FILE, {"state_version": 1, "settings": custom})
    if baseline is not None:
        write_json(BASELINE_FILE, baseline)
    settings = profile_settings(schema, profile) if profile != "none" else {}
    available = {key: value for key, value in settings.items() if setting_available(key)}
    if profile != "none":
        write_atomic(SYSCTL_FILE, sysctl_config_text(available))
        apply_runtime_settings(available)
        active["settings"] = available
        active["kernel_release"] = kernel_release()
        active["active_source"] = "import"
        active["pending_actions"] = []
        active["state_version"] = 1
        write_json(ACTIVE_FILE, active)
    else:
        write_json(
            ACTIVE_FILE,
            {
                "state_version": 1,
                "profile": "none",
                "groups": [],
                "kernel_release": kernel_release(),
                "applied_at": now_iso(),
                "active_source": "import",
                "settings": {},
                "unavailable_keys": [],
                "pending_actions": [],
                "scheduler_active": None,
                "services_enabled": [],
            },
        )
    print(f"Imported MuliOS profile state for {profile}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser(schema: dict[str, Any]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list available profiles")

    choices = list(schema["profile_order"])
    show = commands.add_parser("show", help="show the settings of a profile")
    show.add_argument("profile", choices=choices)
    describe = commands.add_parser("describe", help="describe a profile")
    describe.add_argument("profile", choices=choices)

    preview = commands.add_parser("preview", help="preview a profile")
    preview.add_argument("profile", choices=choices)
    preview.add_argument("--json", action="store_true", dest="json_output")

    status = commands.add_parser("status", help="show active profile status")
    status.add_argument("--json", action="store_true", dest="json_output")

    diff = commands.add_parser("diff", help="show runtime differences for a profile")
    diff.add_argument("profile", choices=choices)
    diff.add_argument("--json", action="store_true", dest="json_output")

    apply_cmd = commands.add_parser("apply", help="apply a profile")
    apply_cmd.add_argument("profile", nargs="?", choices=choices)
    apply_cmd.add_argument("--dry-run", action="store_true")
    apply_cmd.add_argument("--boot", action="store_true")
    apply_cmd.add_argument("--no-packages", action="store_true")
    apply_cmd.add_argument("--no-services", action="store_true")
    apply_cmd.add_argument("--no-scheduler", action="store_true")
    apply_cmd.add_argument("--group", action="append", default=[], metavar="GROUP")

    custom = commands.add_parser("custom", help="edit the custom profile settings")
    custom.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    custom.add_argument("--unset", action="append", default=[], metavar="KEY")

    reset = commands.add_parser("reset", help="reset runtime settings to baseline")
    reset.add_argument("--dry-run", action="store_true")

    doctor = commands.add_parser("doctor", help="diagnose profile state and conflicts")
    doctor.add_argument("--json", action="store_true", dest="json_output")

    export = commands.add_parser("export", help="export profile state as JSON")
    export.add_argument("--output", metavar="PATH")

    import_cmd = commands.add_parser("import", help="import profile state from JSON")
    import_cmd.add_argument("path", metavar="PATH|-")
    import_cmd.add_argument("--dry-run", action="store_true")

    return parser


def main() -> int:
    try:
        schema = load_schema()
    except (ProfileError, OSError) as exc:
        print(f"mulios-profile: {exc}", file=sys.stderr)
        return 2
    parser = build_parser(schema)
    args = parser.parse_args()
    try:
        if args.command == "list":
            print("\n".join(schema["profile_order"]))
        elif args.command == "show":
            print(json.dumps(profile_settings(schema, args.profile), indent=2, sort_keys=True))
        elif args.command == "describe":
            print(profile_entry(schema, args.profile)["description"])
        elif args.command == "preview":
            print_preview(schema, args.profile, args.json_output)
        elif args.command == "status":
            print_status(schema, args.json_output)
        elif args.command == "diff":
            print_diff(schema, args.profile, args.json_output)
        elif args.command == "apply":
            cmd_apply(schema, args)
        elif args.command == "custom":
            cmd_custom(schema, args)
        elif args.command == "reset":
            cmd_reset(schema, args)
        elif args.command == "doctor":
            cmd_doctor(schema, args.json_output)
        elif args.command == "export":
            cmd_export(schema, args)
        elif args.command == "import":
            cmd_import(schema, args)
        else:
            parser.error(f"unknown command: {args.command}")
    except (ProfileError, OSError, subprocess.CalledProcessError) as exc:
        print(f"mulios-profile: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
