"""Bare-metal hardware detection.

The detector is intentionally dependency-free: it only reads ``/proc`` and
``/sys`` and, when available and permitted, calls ``dmidecode``/``lscpu``.
Every method is injectable (``proc_root``, ``sysfs_root``, ``runner``) so the
logic can be tested without real hardware.

Important fixes compared to v1:

* RAM detection no longer returns early with ``0.0`` when sysfs is incomplete;
  it falls back to ``/proc/meminfo`` and then to ``dmidecode``.
* Disk detection covers NVMe, virtio, Xen and eMMC devices, not only ``sd*``.
* UEFI is detected from ``/sys/firmware/efi`` first, which is reliable even
  without root.
"""

from __future__ import annotations

import contextlib
import os
import platform
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Runner = Callable[[list[str]], "subprocess.CompletedProcess[str] | None"]

_BLOCK_DEVICE_RE = re.compile(r"^(?:sd[a-z]+|nvme\d+n\d+|vd[a-z]+|xvd[a-z]+|mmcblk\d+)$")
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(MB|GB|TB)", re.IGNORECASE)


@dataclass
class DiskInfo:
    device: str
    size_gb: float
    rotational: bool | None
    model: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "device": self.device,
            "size_gb": self.size_gb,
            "rotational": self.rotational,
            "model": self.model,
        }


@dataclass
class HardwareSpec:
    ram_gb: float
    ram_source: str
    cpu_cores: int
    cpu_logical: int
    cpu_model: str
    disk_gb: float
    disk_type: str
    disks: list[DiskInfo]
    architecture: str
    bios_vendor: str
    bios_version: str
    uefi: bool
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ram_gb": self.ram_gb,
            "ram_source": self.ram_source,
            "cpu_cores": self.cpu_cores,
            "cpu_logical": self.cpu_logical,
            "cpu_model": self.cpu_model,
            "disk_gb": self.disk_gb,
            "disk_type": self.disk_type,
            "disks": [disk.to_dict() for disk in self.disks],
            "architecture": self.architecture,
            "bios_vendor": self.bios_vendor,
            "bios_version": self.bios_version,
            "uefi": self.uefi,
            "errors": self.errors,
        }


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _detect_ram(
    proc_root: Path,
    sysfs_root: Path,
    runner: Runner,
) -> tuple[float, str, list[str]]:
    errors: list[str] = []

    # 1. /proc/meminfo: most reliable source when a kernel is running.
    meminfo = _read_text(proc_root / "meminfo")
    if meminfo:
        for line in meminfo.splitlines():
            if line.startswith("MemTotal:"):
                try:
                    kib = int(line.split()[1])
                except (IndexError, ValueError):
                    break
                if kib > 0:
                    return round(kib / 1024 / 1024, 2), "proc_meminfo", errors

    # 2. sysfs memory blocks.  Do not return 0.0 here: fall through to the
    #    next method when the block information is incomplete.
    memory_dir = sysfs_root / "devices/system/memory"
    block_size_text = _read_text(memory_dir / "block_size_bytes")
    if block_size_text:
        try:
            block_size = int(block_size_text, 16)
        except ValueError:
            block_size = 0
        if block_size > 0:
            total_bytes = 0
            for block in sorted(memory_dir.glob("memory[0-9]*")):
                online = _read_text(block / "online")
                if online == "0":
                    continue
                start_text = _read_text(block / "start_page")
                end_text = _read_text(block / "end_page")
                if not start_text or not end_text:
                    continue
                try:
                    start = int(start_text)
                    end = int(end_text)
                except ValueError:
                    continue
                if end >= start:
                    total_bytes += (end - start + 1) * block_size
            if total_bytes > 0:
                return round(total_bytes / 1024**3, 2), "sysfs", errors

    # 3. dmidecode (requires root on most systems).
    result = runner(["dmidecode", "-t", "memory"])
    if result is not None and result.returncode == 0:
        total_mb = 0.0
        for line in result.stdout.splitlines():
            if "Size:" not in line:
                continue
            if "No Module Installed" in line or "Unknown" in line:
                continue
            match = _SIZE_RE.search(line)
            if not match:
                continue
            amount = float(match.group(1))
            unit = match.group(2).upper()
            if unit == "GB":
                total_mb += amount * 1024
            elif unit == "TB":
                total_mb += amount * 1024 * 1024
            else:
                total_mb += amount
        if total_mb > 0:
            return round(total_mb / 1024, 2), "dmidecode", errors

    errors.append("Não foi possível detectar a RAM (/proc, /sys e dmidecode falharam).")
    return 0.0, "unknown", errors


def _parse_cpuinfo(text: str) -> tuple[int, int, str]:
    logical = 0
    model = "unknown"
    core_pairs: set[tuple[str, str]] = set()
    cores_per_socket: dict[str, int] = {}

    for block in re.split(r"\n\s*\n", text):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
        if "processor" not in fields:
            continue
        logical += 1
        model = fields.get("model name", model)
        physical_id = fields.get("physical id")
        core_id = fields.get("core id")
        if physical_id is not None and core_id is not None:
            core_pairs.add((physical_id, core_id))
        if physical_id is not None and "cpu cores" in fields:
            with contextlib.suppress(ValueError):
                cores_per_socket[physical_id] = max(
                    cores_per_socket.get(physical_id, 0),
                    int(fields["cpu cores"]),
                )

    if core_pairs:
        physical = len(core_pairs)
    elif cores_per_socket:
        physical = sum(cores_per_socket.values())
    else:
        physical = logical
    return physical, logical, model


def _detect_cpu(
    proc_root: Path,
    runner: Runner,
) -> tuple[int, int, str, list[str]]:
    errors: list[str] = []
    cpuinfo = _read_text(proc_root / "cpuinfo")
    if cpuinfo:
        physical, logical, model = _parse_cpuinfo(cpuinfo)
        if physical > 0:
            return physical, logical or physical, model, errors

    # lscpu -p=Core,Socket prints one "core,socket" pair per logical CPU.
    result = runner(["lscpu", "-p=Core,Socket"])
    if result is not None and result.returncode == 0:
        pairs = {
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip() and not line.startswith("#")
        }
        if pairs:
            logical = os.cpu_count() or len(pairs)
            return len(pairs), logical, "unknown", errors

    logical = os.cpu_count() or 0
    if logical:
        errors.append("Detecção de núcleos físicos indisponível; usando núcleos lógicos.")
        return logical, logical, "unknown", errors

    errors.append("Não foi possível detectar a CPU.")
    return 0, 0, "unknown", errors


def _iter_disks(sysfs_root: Path) -> list[DiskInfo]:
    disks: list[DiskInfo] = []
    block_dir = sysfs_root / "block"
    if not block_dir.is_dir():
        return disks

    for entry in sorted(block_dir.iterdir()):
        if not _BLOCK_DEVICE_RE.match(entry.name):
            continue
        size_text = _read_text(entry / "size")
        if not size_text:
            continue
        try:
            sectors = int(size_text)
        except ValueError:
            continue
        if sectors <= 0:
            continue
        rotational_text = _read_text(entry / "queue/rotational")
        rotational: bool | None
        if rotational_text == "0":
            rotational = False
        elif rotational_text == "1":
            rotational = True
        else:
            rotational = None
        disks.append(
            DiskInfo(
                device=entry.name,
                size_gb=round(sectors * 512 / 1024**3, 2),
                rotational=rotational,
                model=_read_text(entry / "device/model") or "unknown",
            )
        )
    return disks


def _detect_disk(
    sysfs_root: Path,
    disk_device: str | None,
) -> tuple[float, str, list[DiskInfo], list[str]]:
    errors: list[str] = []
    disks = _iter_disks(sysfs_root)

    if disk_device:
        wanted = Path(disk_device).name
        disks = [disk for disk in disks if disk.device == wanted]
        if not disks:
            errors.append(f"Disco '{disk_device}' não encontrado em {sysfs_root / 'block'}.")

    if not disks:
        if not errors:
            errors.append("Nenhum disco detectado em /sys/block.")
        return 0.0, "unknown", [], errors

    disks.sort(key=lambda disk: disk.size_gb, reverse=True)
    total_gb = round(sum(disk.size_gb for disk in disks), 2)
    if any(disk.rotational is False for disk in disks):
        disk_type = "SSD"
    elif any(disk.rotational is True for disk in disks):
        disk_type = "HDD"
    else:
        disk_type = "unknown"
    return total_gb, disk_type, disks, errors


def _detect_uefi(sysfs_root: Path, runner: Runner) -> bool:
    if (sysfs_root / "firmware/efi").is_dir():
        return True
    if sysfs_root == Path("/sys") and Path("/sys/firmware/efi").is_dir():
        return True
    result = runner(["dmidecode", "-t", "0"])
    if result is not None and result.returncode == 0:
        return "UEFI" in result.stdout.upper()
    return False


def _detect_bios(runner: Runner) -> tuple[str, str, list[str]]:
    errors: list[str] = []
    result = runner(["dmidecode", "-t", "bios"])
    if result is None or result.returncode != 0:
        errors.append("dmidecode indisponível ou sem permissão; BIOS/UEFI não detalhados.")
        return "unknown", "unknown", errors

    vendor = "unknown"
    version = "unknown"
    for line in result.stdout.splitlines():
        if line.strip().startswith("Vendor:"):
            vendor = line.split(":", 1)[1].strip()
        elif line.strip().startswith("Version:"):
            version = line.split(":", 1)[1].strip()
    return vendor, version, errors


def detect_hardware(
    *,
    proc_root: Path = Path("/proc"),
    sysfs_root: Path = Path("/sys"),
    disk_device: str | None = None,
    runner: Runner = _default_runner,
) -> HardwareSpec:
    """Detect hardware using the real system by default.

    All paths and the command runner can be replaced in tests.
    """

    errors: list[str] = []
    ram_gb, ram_source, ram_errors = _detect_ram(proc_root, sysfs_root, runner)
    errors.extend(ram_errors)

    cpu_cores, cpu_logical, cpu_model, cpu_errors = _detect_cpu(proc_root, runner)
    errors.extend(cpu_errors)

    disk_gb, disk_type, disks, disk_errors = _detect_disk(sysfs_root, disk_device)
    errors.extend(disk_errors)

    uefi = _detect_uefi(sysfs_root, runner)
    bios_vendor, bios_version, bios_errors = _detect_bios(runner)
    errors.extend(bios_errors)

    return HardwareSpec(
        ram_gb=ram_gb,
        ram_source=ram_source,
        cpu_cores=cpu_cores,
        cpu_logical=cpu_logical,
        cpu_model=cpu_model,
        disk_gb=disk_gb,
        disk_type=disk_type,
        disks=disks,
        architecture=platform.machine(),
        bios_vendor=bios_vendor,
        bios_version=bios_version,
        uefi=uefi,
        errors=errors,
    )
