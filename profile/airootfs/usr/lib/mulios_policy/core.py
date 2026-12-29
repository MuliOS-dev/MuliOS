"""Shared system detection, state and command helpers for the policy engine."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
ALLOWED_SYSCTLS = {
    "vm.swappiness": {"type": "int", "min": 0, "max": 200},
    "vm.vfs_cache_pressure": {"type": "int", "min": 1, "max": 500},
    "kernel.split_lock_mitigate": {"type": "int", "min": 0, "max": 1},
}
ALLOWED_GOVERNORS = {"performance", "powersave", "schedutil", "ondemand", "conservative"}
MAX_FILE_BYTES = 4096
GOVERNOR_CONFIG_PATH = "/etc/mulios/policy/cpu-governor"
GOVERNOR_UNIT_NAME = "mulios-policy-governor.service"
GOVERNOR_UNIT_PATH = "/etc/systemd/system/" + GOVERNOR_UNIT_NAME
GOVERNOR_WANTS_PATH = "/etc/systemd/system/multi-user.target.wants/" + GOVERNOR_UNIT_NAME
GOVERNOR_RESTORE_BINARY = "/usr/local/bin/mulios-policy"


class PolicyError(RuntimeError):
    """Raised when a policy action is invalid or fails validation."""


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sysroot() -> Path:
    return Path(os.environ.get("MULIOS_POLICY_SYSROOT", "/"))


def is_test_root() -> bool:
    return str(sysroot()) not in ("/", "")


def host_path(path: str | Path) -> Path:
    path = Path(path)
    if not path.is_absolute():
        path = Path("/") / path
    if not is_test_root():
        return path
    return sysroot() / str(path).lstrip("/")


def data_dir() -> Path:
    override = os.environ.get("MULIOS_POLICY_DATA")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "share" / "mulios-policy"


def state_dir() -> Path:
    return host_path("/var/lib/mulios-policy")


def config_dir() -> Path:
    return host_path("/etc/mulios/policy")


def journal_dir() -> Path:
    return state_dir() / "journal"


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(path)


def run(command: list[str], timeout: int = 120) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return result.returncode, result.stdout, result.stderr
    except (FileNotFoundError, PermissionError, OSError):
        return 127, "", f"missing or unusable command: {command[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out: {shlex.join(command)}"


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def load_available_profiles() -> dict[str, dict[str, Any]]:
    data = read_json(data_dir() / "profiles.json", {})
    profiles = data.get("profiles", {}) if isinstance(data, dict) else {}
    return profiles if isinstance(profiles, dict) else {}


def load_available_bundles() -> dict[str, dict[str, Any]]:
    data = read_json(data_dir() / "bundles.json", {})
    bundles = data.get("bundles", {}) if isinstance(data, dict) else {}
    return bundles if isinstance(bundles, dict) else {}


def sysctl_path(key: str) -> Path:
    return host_path("/proc/sys/" + key.replace(".", "/"))


def sysctl_exists(key: str) -> bool:
    return sysctl_path(key).is_file()


def read_sysctl(key: str) -> str | None:
    try:
        return sysctl_path(key).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def write_sysctl(key: str, value: str) -> None:
    path = sysctl_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")


def cpu_paths() -> list[Path]:
    root = host_path("/sys/devices/system/cpu")
    if not root.is_dir():
        return []
    cpus = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("cpu") and entry.name[3:].isdigit():
            cpus.append(entry)
    return cpus


def available_governors() -> list[str]:
    cpus = cpu_paths()
    for cpu in cpus:
        path = cpu / "cpufreq" / "scaling_available_governors"
        if path.is_file():
            return path.read_text(encoding="utf-8").split()
    return []


def cpu_governor_capabilities() -> dict[str, list[str]]:
    capabilities: dict[str, list[str]] = {}
    for cpu in cpu_paths():
        path = cpu / "cpufreq" / "scaling_available_governors"
        if path.is_file():
            try:
                capabilities[cpu.name] = path.read_text(encoding="utf-8").split()
            except OSError:
                capabilities[cpu.name] = []
    return capabilities


def governor_supported(value: str) -> bool:
    capabilities = cpu_governor_capabilities()
    if not capabilities:
        return False
    return all(value in governors for governors in capabilities.values())


def active_governors() -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for cpu in cpu_paths():
        path = cpu / "cpufreq" / "scaling_governor"
        if path.is_file():
            result[cpu.name] = path.read_text(encoding="utf-8").strip()
    return result


def write_governor(value: str) -> dict[str, str | None]:
    before = active_governors()
    for cpu in cpu_paths():
        available = cpu / "cpufreq" / "scaling_available_governors"
        path = cpu / "cpufreq" / "scaling_governor"
        if not path.is_file():
            continue
        try:
            supported = (
                value in available.read_text(encoding="utf-8").split()
                if available.is_file()
                else False
            )
        except OSError:
            supported = False
        if supported:
            path.write_text(value + "\n", encoding="utf-8")
    return before


def governor_config_path() -> Path:
    return host_path(GOVERNOR_CONFIG_PATH)


def governor_unit_path() -> Path:
    return host_path(GOVERNOR_UNIT_PATH)


def governor_wants_path() -> Path:
    return host_path(GOVERNOR_WANTS_PATH)


def governor_persistence_snapshot() -> dict[str, str | None]:
    snapshot: dict[str, str | None] = {}
    for name, path in (
        ("config", governor_config_path()),
        ("unit", governor_unit_path()),
        ("wants", governor_wants_path()),
    ):
        try:
            if path.is_symlink():
                snapshot[name] = "symlink:" + os.readlink(path)
            elif path.is_file():
                snapshot[name] = path.read_text(encoding="utf-8")
            else:
                snapshot[name] = None
        except OSError:
            snapshot[name] = None
    return snapshot


def restore_governor_persistence_snapshot(snapshot: dict[str, Any]) -> None:
    for key, path in (
        ("config", governor_config_path()),
        ("unit", governor_unit_path()),
        ("wants", governor_wants_path()),
    ):
        value = snapshot.get(key)
        try:
            if path.is_symlink() or path.exists():
                path.unlink()
        except OSError:
            pass
        if value is None:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if key == "wants" and isinstance(value, str) and value.startswith("symlink:"):
            os.symlink(value[len("symlink:") :], path)
        elif isinstance(value, str):
            path.write_text(value, encoding="utf-8")


def governor_unit_text() -> str:
    return (
        "[Unit]\n"
        "Description=Apply managed MuliOS CPU governor\n"
        "After=systemd-modules-load.service\n"
        f"ConditionPathExists={GOVERNOR_CONFIG_PATH}\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={GOVERNOR_RESTORE_BINARY} restore-governor\n"
        "SuccessExitStatus=0\n"
        "RemainAfterExit=yes\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def write_governor_persistence(governor: str) -> None:
    config_path = governor_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(governor + "\n", encoding="utf-8")
    unit_path = governor_unit_path()
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    unit_path.write_text(governor_unit_text(), encoding="utf-8")
    wants_path = governor_wants_path()
    wants_path.parent.mkdir(parents=True, exist_ok=True)
    if wants_path.is_symlink() or wants_path.exists():
        wants_path.unlink()
    target = "/" + GOVERNOR_UNIT_PATH.lstrip("/")
    if is_test_root():
        target = "/" + GOVERNOR_UNIT_PATH.lstrip("/")
    os.symlink(target, wants_path)


def verify_governor_persistence(governor: str) -> list[str]:
    problems: list[str] = []
    config_path = governor_config_path()
    try:
        current = config_path.read_text(encoding="utf-8").strip()
    except OSError:
        current = None
    if current != governor:
        problems.append(f"governor config {current!r} does not match {governor!r}")
    unit_path = governor_unit_path()
    try:
        unit = unit_path.read_text(encoding="utf-8")
    except OSError:
        unit = ""
    if f"ExecStart={GOVERNOR_RESTORE_BINARY} restore-governor" not in unit:
        problems.append("governor systemd unit is missing or has wrong ExecStart")
    if "WantedBy=multi-user.target" not in unit:
        problems.append("governor systemd unit is missing WantedBy=multi-user.target")
    wants_path = governor_wants_path()
    if not wants_path.is_symlink():
        problems.append("governor systemd unit is not enabled")
    else:
        try:
            if Path(os.readlink(wants_path)).name != GOVERNOR_UNIT_NAME:
                problems.append("governor systemd enablement link points to the wrong unit")
        except OSError:
            problems.append("governor systemd enablement link cannot be read")
    return problems


def restore_governor_persistence() -> dict[str, Any]:
    """Apply the stored governor at boot. Skip unsupported hardware without failing boot."""
    config_path = governor_config_path()
    try:
        governor = config_path.read_text(encoding="utf-8").strip()
    except OSError:
        return {"status": "no-config", "governor": None, "applied": []}
    if governor not in ALLOWED_GOVERNORS:
        return {"status": "invalid-value", "governor": governor, "applied": []}
    supported = cpu_governor_capabilities()
    applied: list[str] = []
    skipped: list[str] = []
    for cpu in cpu_paths():
        if governor not in supported.get(cpu.name, []):
            skipped.append(cpu.name)
            continue
        path = cpu / "cpufreq" / "scaling_governor"
        try:
            path.write_text(governor + "\n", encoding="utf-8")
            applied.append(cpu.name)
        except OSError:
            skipped.append(cpu.name)
    if not applied:
        return {"status": "unsupported-hardware", "governor": governor, "applied": [], "skipped": skipped}
    return {"status": "applied", "governor": governor, "applied": applied, "skipped": skipped}


def detect_scheduler() -> dict[str, Any]:
    requested = None
    if command_exists("mulios-profile"):
        status_rc, status_out, _ = run(["mulios-profile", "status", "--json"], timeout=30)
        if status_rc == 0:
            try:
                payload = json.loads(status_out)
                scheduler = payload.get("scheduler") or {}
                requested = scheduler.get("profile")
            except ValueError:
                pass
    available: list[str] = []
    for tool in ("scxctl", "scx_loader", "scx_lavd", "scx_rusty", "scx_bpfland"):
        if command_exists(tool):
            available.append(tool)
    active = None
    state_file = host_path("/sys/kernel/sched_ext/state")
    ops_file = host_path("/sys/kernel/sched_ext/root/ops")
    if state_file.is_file():
        try:
            if state_file.read_text(encoding="utf-8").strip() == "enabled" and ops_file.is_file():
                active = ops_file.read_text(encoding="utf-8").strip() or None
        except OSError:
            active = None
    return {
        "requested": requested,
        "available": available,
        "active": active,
        "sched_ext_present": host_path("/sys/kernel/sched_ext").exists(),
    }


def scheduler_snapshot() -> dict[str, Any]:
    state = detect_scheduler()
    return {
        "requested": state["requested"],
        "available": state["available"],
        "active": state["active"],
        "sched_ext_present": state["sched_ext_present"],
    }


def detect_hardware() -> dict[str, Any]:
    proc_cpuinfo = host_path("/proc/cpuinfo")
    vendor = None
    features: list[str] = []
    if proc_cpuinfo.is_file():
        for line in proc_cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("vendor_id") and vendor is None:
                vendor = line.split(":", 1)[1].strip()
            elif line.startswith("flags") and not features:
                features = line.split(":", 1)[1].split()
    filesystems = []
    proc_filesystems = host_path("/proc/filesystems")
    if proc_filesystems.is_file():
        text = proc_filesystems.read_text(encoding="utf-8", errors="replace")
        for fs in ("btrfs", "ext4", "xfs"):
            if fs in text.split():
                filesystems.append(fs)
    kernel_release = os.environ.get("MULIOS_POLICY_KERNEL_RELEASE") or platform.release()
    scheduler = detect_scheduler()
    return {
        "arch": os.environ.get("MULIOS_POLICY_ARCH") or platform.machine(),
        "kernel_release": kernel_release,
        "cpu_vendor": vendor,
        "cpu_features": features,
        "capabilities": {
            "sysctls": {key: sysctl_exists(key) for key in ALLOWED_SYSCTLS},
            "cpu_governors": available_governors(),
            "cpu_governors_by_cpu": cpu_governor_capabilities(),
            "sched_ext": scheduler["sched_ext_present"],
        },
        "scheduler_requested": scheduler["requested"],
        "scheduler_available": scheduler["available"],
        "scheduler_active": scheduler["active"],
        "filesystems": filesystems,
    }


def load_requested() -> dict[str, Any]:
    requested = read_json(config_dir() / "requested.json", {})
    return requested if isinstance(requested, dict) else {}


def load_state() -> dict[str, Any]:
    state = read_json(state_dir() / "state.json", {})
    if not isinstance(state, dict):
        state = {}
    state.setdefault("schema_version", SCHEMA_VERSION)
    state.setdefault("managed_sysctl", {})
    state.setdefault("managed_governors", None)
    state.setdefault("managed_files", {})
    state.setdefault("managed_packages", [])
    state.setdefault("active_plan", None)
    return state


def load_journals() -> list[dict[str, Any]]:
    entries = []
    if journal_dir().is_dir():
        for path in sorted(journal_dir().glob("*.json")):
            data = read_json(path, None)
            if isinstance(data, dict):
                entries.append(data)
    return entries


def write_sysctl_config(state: dict[str, Any]) -> Path:
    path = host_path("/etc/sysctl.d/90-mulios-policy.conf")
    lines = ["# Managed by mulios-policy. Do not edit."]
    for key in sorted(state.get("managed_sysctl", {})):
        value = state["managed_sysctl"][key]
        # Only write keys that still exist on the running system.
        if sysctl_exists(key):
            lines.append(f"{key} = {value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def file_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def validate_sysctl(key: str, value: Any) -> int:
    if key not in ALLOWED_SYSCTLS:
        raise PolicyError(f"sysctl {key} is not allowed by the policy engine")
    rule = ALLOWED_SYSCTLS[key]
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise PolicyError(f"sysctl {key} must be an integer") from error
    if number < rule["min"] or number > rule["max"]:
        raise PolicyError(
            f"sysctl {key}={number} is outside [{rule['min']}, {rule['max']}]"
        )
    return number


def pacman_installed(package: str) -> str | None:
    if not command_exists("pacman"):
        return None
    rc, out, _ = run(["pacman", "-Q", package], timeout=30)
    if rc != 0:
        return None
    parts = out.strip().split()
    return parts[1] if len(parts) >= 2 else None


def pacman_available(package: str) -> bool:
    if not command_exists("pacman"):
        return False
    rc, _, _ = run(["pacman", "-Si", package], timeout=60)
    return rc == 0


def pacman_snapshot() -> dict[str, str]:
    if not command_exists("pacman"):
        return {}
    rc, out, _ = run(["pacman", "-Q"], timeout=60)
    if rc != 0:
        return {}
    snapshot: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            snapshot[parts[0]] = parts[1]
    return snapshot


def find_cached_package(package: str, version: str) -> Path | None:
    cache = host_path("/var/cache/pacman/pkg")
    if not cache.is_dir():
        return None
    patterns = (
        f"{package}-{version}-*.pkg.tar.zst",
        f"{package}-{version}-*.pkg.tar.xz",
    )
    for pattern in patterns:
        matches = sorted(cache.glob(pattern))
        if matches:
            return matches[0]
    return None
