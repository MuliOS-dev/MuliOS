"""Pure helpers for disk layout detection and dual-boot planning.

These functions do not run destructive commands. They turn lsblk/parted output
into a small layout model, then choose an existing EFI System Partition and an
unallocated region for the new MuliOS root partition.
"""

from __future__ import annotations

GIB = 1024 ** 3
MIN_ROOT_BYTES = 20 * GIB
ALIGN_BYTES = 1024 * 1024  # 1 MiB alignment keeps parted/sfdisk happy.
ESP_TYPE_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"


def parse_size_bytes(text: str) -> int:
    """Parse a parted size such as ``1048576B`` or ``20GiB`` into bytes."""
    raw = str(text).strip().rstrip(";")
    if not raw:
        raise ValueError("empty size")
    units = {
        "B": 1,
        "kB": 1000,
        "MB": 1000 ** 2,
        "GB": 1000 ** 3,
        "TB": 1000 ** 4,
        "KiB": 1024,
        "MiB": 1024 ** 2,
        "GiB": 1024 ** 3,
        "TiB": 1024 ** 4,
        "s": 512,
    }
    for suffix in sorted(units, key=len, reverse=True):
        if raw.endswith(suffix):
            number = raw[: -len(suffix)]
            return int(float(number) * units[suffix])
    return int(float(raw))


def parse_parted_free(output: str) -> list[dict]:
    """Return unallocated regions from ``parted -s -m DEVICE unit B print free``."""
    regions = []
    for raw in output.splitlines():
        line = raw.strip().rstrip(";")
        if not line or line.startswith(("BYT", "WARN", "Error", "Model", "Disk")):
            continue
        fields = [field.strip() for field in line.split(":")]
        if len(fields) < 5:
            continue
        if not any(field == "free" for field in fields[4:]):
            continue
        try:
            start = parse_size_bytes(fields[1])
            end = parse_size_bytes(fields[2])
            size = parse_size_bytes(fields[3])
        except (TypeError, ValueError):
            continue
        if end > start and size > 0:
            regions.append({"start": start, "end": end, "size": size})
    regions.sort(key=lambda region: region["start"])
    return regions


def _walk_devices(nodes: list) -> list:
    devices = []
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        devices.append(node)
        devices.extend(_walk_devices(node.get("children") or []))
    return devices


def _is_esp(partition: dict) -> bool:
    parttype = str(partition.get("parttype", "") or "").lower()
    parttypename = str(partition.get("parttypename", "") or "").lower()
    return (
        parttype == ESP_TYPE_GUID
        or "efi system" in parttypename
        or "efi" in str(partition.get("label", "") or "").lower()
        and str(partition.get("fstype", "") or "").lower() == "vfat"
    )


def layout_from_lsblk(disk: str, lsblk_json: str) -> dict:
    """Build a layout dict from ``lsblk -J -b -o ...`` output."""
    import json

    data = json.loads(lsblk_json)
    nodes = data.get("blockdevices", []) if isinstance(data, dict) else []
    disk_node = None
    for node in _walk_devices(nodes):
        path = node.get("path") or ""
        name = node.get("name") or ""
        if path == disk or name == disk.rsplit("/", 1)[-1]:
            disk_node = node
            break
    if disk_node is None and nodes:
        disk_node = nodes[0]
    disk_node = disk_node or {}

    def number_from_name(name: str) -> int:
        digits = ""
        for char in reversed(str(name)):
            if char.isdigit():
                digits = char + digits
            else:
                break
        return int(digits) if digits else 0

    partitions = []
    for child in disk_node.get("children") or []:
        if not isinstance(child, dict):
            continue
        if child.get("type") not in (None, "part"):
            continue
        name = child.get("name") or ""
        path = child.get("path") or f"/dev/{name}"
        partition = {
            "path": path,
            "name": name,
            "number": number_from_name(name),
            "size": int(child.get("size") or 0),
            "fstype": child.get("fstype") or "",
            "parttype": child.get("parttype") or "",
            "parttypename": child.get("parttypename") or "",
            "label": child.get("label") or child.get("partlabel") or "",
            "mountpoints": [m for m in (child.get("mountpoints") or []) if m],
        }
        partition["is_esp"] = _is_esp(partition)
        partitions.append(partition)
    partitions.sort(key=lambda item: item["number"] or item["path"])
    return {
        "disk": disk,
        "size": int(disk_node.get("size") or 0),
        "partitions": partitions,
        "free_regions": [],
    }


def layout_from_commands(disk: str, lsblk_json: str, parted_free: str) -> dict:
    layout = layout_from_lsblk(disk, lsblk_json)
    layout["free_regions"] = parse_parted_free(parted_free)
    return layout


def choose_esp(partitions: list[dict]) -> dict | None:
    """Pick the EFI System Partition to reuse, preferring the first one."""
    esps = [partition for partition in partitions if partition.get("is_esp")]
    if not esps:
        return None
    esps.sort(key=lambda item: (item.get("number") or 0, item.get("path") or ""))
    return esps[0]


def partition_number(partition_path: str, disk: str) -> int:
    """Partition number of ``/dev/nvme0n1p2`` on ``/dev/nvme0n1``."""
    name = partition_path.rsplit("/", 1)[-1]
    disk_name = disk.rsplit("/", 1)[-1]
    if name.startswith(disk_name):
        suffix = name[len(disk_name):].lstrip("p")
        if suffix.isdigit():
            return int(suffix)
    digits = ""
    for char in reversed(name):
        if char.isdigit():
            digits = char + digits
        else:
            break
    return int(digits) if digits else 1


def plan_alongside_install(
    layout: dict,
    *,
    min_root_bytes: int = MIN_ROOT_BYTES,
    alignment: int = ALIGN_BYTES,
) -> dict:
    """Plan a dual-boot install that reuses the ESP and free disk space."""
    partitions = list(layout.get("partitions") or [])
    esp = choose_esp(partitions)
    if esp is None:
        return {
            "ok": False,
            "error": (
                "No EFI System Partition was found on this disk. "
                "Create or select a GPT disk with an EFI System Partition, "
                "or use the erase-disk mode."
            ),
            "esp": None,
            "free_regions": layout.get("free_regions") or [],
        }

    free_regions = list(layout.get("free_regions") or [])
    candidates = []
    for region in free_regions:
        start = int(region.get("start") or 0)
        end = int(region.get("end") or 0)
        aligned_start = ((start + alignment - 1) // alignment) * alignment
        aligned_end = (end // alignment) * alignment
        if aligned_end - aligned_start >= min_root_bytes:
            candidates.append(
                {
                    "start": aligned_start,
                    "end": aligned_end,
                    "size": aligned_end - aligned_start,
                }
            )
    if not candidates:
        largest = max((region.get("size", 0) for region in free_regions), default=0)
        return {
            "ok": False,
            "error": (
                "Not enough unallocated space for a dual-boot install. "
                f"MuliOS needs at least {min_root_bytes // GIB} GiB free; "
                f"largest free region is {largest / GIB:.1f} GiB. "
                "Shrink an existing partition or choose erase-disk mode."
            ),
            "esp": esp,
            "free_regions": free_regions,
        }
    chosen = max(candidates, key=lambda region: region["size"])
    return {
        "ok": True,
        "error": "",
        "esp": esp,
        "root_start": chosen["start"],
        "root_end": chosen["end"],
        "root_size": chosen["size"],
        "existing_partition_numbers": [
            int(item.get("number") or 0) for item in partitions if item.get("number")
        ],
        "free_regions": free_regions,
    }


def describe_layout(layout: dict) -> str:
    """Short human-readable disk layout for the installer UI."""
    partitions = layout.get("partitions") or []
    parts = []
    for item in partitions:
        size_gib = int(item.get("size") or 0) / GIB
        label = item.get("label") or ""
        fstype = item.get("fstype") or "unknown"
        kind = "ESP" if item.get("is_esp") else fstype
        text = f"{item.get('path', '?')} {size_gib:.1f} GiB {kind}"
        if label:
            text += f" ({label})"
        parts.append(text)
    free = sum(int(region.get("size") or 0) for region in layout.get("free_regions") or [])
    summary = "; ".join(parts) if parts else "no existing partitions"
    summary += f"; unallocated {free / GIB:.1f} GiB"
    return summary
