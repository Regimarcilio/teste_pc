"""Tests for bare-metal detection with fake /proc and /sys trees."""

from __future__ import annotations

import subprocess
from pathlib import Path

from validator.hardware import _detect_cpu, _detect_disk, _detect_ram, detect_hardware


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def fake_runner(mapping: dict[tuple[str, ...], str], returncode: int = 0):
    def runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        key = tuple(cmd)
        output = mapping.get(key, "")
        return subprocess.CompletedProcess(cmd, returncode, output, "")

    return runner


def test_ram_from_proc_meminfo(tmp_path):
    proc = tmp_path / "proc"
    write(proc / "meminfo", "MemTotal:       8388608 kB\n")
    ram, source, errors = _detect_ram(proc, tmp_path / "sys", fake_runner({}))

    assert ram == 8.0
    assert source == "proc_meminfo"
    assert errors == []


def test_ram_falls_back_to_sysfs(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    memory = tmp_path / "sys/devices/system/memory"
    write(memory / "block_size_bytes", "40000000")  # 1 GiB per block
    write(memory / "memory0/start_page", "0")
    write(memory / "memory0/end_page", "1")
    write(memory / "memory0/online", "1")

    ram, source, errors = _detect_ram(proc, tmp_path / "sys", fake_runner({}))

    assert ram == 2.0
    assert source == "sysfs"
    assert errors == []


def test_ram_does_not_return_zero_when_sysfs_is_incomplete(tmp_path):
    """Regression: v1 returned 0.0 and never tried /proc or dmidecode."""

    proc = tmp_path / "proc"
    proc.mkdir()
    memory = tmp_path / "sys/devices/system/memory"
    memory.mkdir(parents=True)
    (memory / "memory0").mkdir()

    runner = fake_runner({("dmidecode", "-t", "memory"): "Size: 8192 MB\n"})
    ram, source, errors = _detect_ram(proc, tmp_path / "sys", runner)

    assert ram == 8.0
    assert source == "dmidecode"
    assert errors == []


def test_ram_unknown_reports_error(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    ram, source, errors = _detect_ram(proc, tmp_path / "sys", fake_runner({}))

    assert ram == 0.0
    assert source == "unknown"
    assert errors


def test_ram_dmidecode_ignores_empty_slots(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    output = """
Memory Device
    Size: 4 GB
Memory Device
    Size: No Module Installed
Memory Device
    Size: 4 GB
"""
    runner = fake_runner({("dmidecode", "-t", "memory"): output})
    ram, source, _ = _detect_ram(proc, tmp_path / "sys", runner)

    assert ram == 8.0
    assert source == "dmidecode"


def test_cpu_physical_cores_from_cpuinfo(tmp_path):
    blocks = []
    for socket in (0, 1):
        for core in (0, 1):
            blocks.append(
                "\n".join(
                    [
                        f"processor\t: {socket * 2 + core}",
                        "model name\t: Test CPU",
                        f"physical id\t: {socket}",
                        f"core id\t\t: {core}",
                        "cpu cores\t: 2",
                    ]
                )
            )
    write(tmp_path / "cpuinfo", "\n\n".join(blocks) + "\n")

    physical, logical, model, errors = _detect_cpu(tmp_path, fake_runner({}))

    assert physical == 4
    assert logical == 4
    assert model == "Test CPU"
    assert errors == []


def test_cpu_lscpu_fallback(tmp_path):
    output = "0,0\n1,0\n0,1\n1,1\n"
    runner = fake_runner({("lscpu", "-p=Core,Socket"): output})
    physical, _, _, _ = _detect_cpu(tmp_path, runner)

    assert physical == 4


def make_disk(sysfs: Path, name: str, sectors: int, rotational: str) -> None:
    write(sysfs / "block" / name / "size", str(sectors))
    write(sysfs / "block" / name / "queue/rotational", rotational)
    write(sysfs / "block" / name / "device/model", f"Model {name}")


def test_disk_detects_sata_and_nvme(tmp_path):
    sysfs = tmp_path / "sys"
    make_disk(sysfs, "sda", 2_097_152, "0")  # 1 GiB
    make_disk(sysfs, "nvme0n1", 4_194_304, "0")  # 2 GiB

    total, disk_type, disks, errors = _detect_disk(sysfs, None)

    assert total == 3.0
    assert disk_type == "SSD"
    assert {disk.device for disk in disks} == {"sda", "nvme0n1"}
    assert errors == []


def test_disk_device_filter(tmp_path):
    sysfs = tmp_path / "sys"
    make_disk(sysfs, "sda", 2_097_152, "1")
    make_disk(sysfs, "nvme0n1", 4_194_304, "0")

    total, disk_type, disks, errors = _detect_disk(sysfs, "/dev/nvme0n1")

    assert total == 2.0
    assert disk_type == "SSD"
    assert [disk.device for disk in disks] == ["nvme0n1"]
    assert errors == []


def test_disk_ignores_partitions_and_loop(tmp_path):
    sysfs = tmp_path / "sys"
    make_disk(sysfs, "sda", 2_097_152, "1")
    write(sysfs / "block/sda1/size", "100")
    write(sysfs / "block/loop0/size", "100")

    total, _, disks, _ = _detect_disk(sysfs, None)

    assert total == 1.0
    assert [disk.device for disk in disks] == ["sda"]


def test_disk_no_devices_reports_error(tmp_path):
    total, disk_type, disks, errors = _detect_disk(tmp_path / "sys", None)

    assert total == 0.0
    assert disk_type == "unknown"
    assert disks == []
    assert errors


def test_uefi_and_bios_detection(tmp_path):
    sysfs = tmp_path / "sys"
    (sysfs / "firmware/efi").mkdir(parents=True)
    make_disk(sysfs, "sda", 2_097_152, "0")
    write(tmp_path / "proc/meminfo", "MemTotal: 16777216 kB\n")

    runner = fake_runner(
        {
            ("dmidecode", "-t", "bios"): "Vendor: ACME\nVersion: 1.2.3\n",
        }
    )
    spec = detect_hardware(
        proc_root=tmp_path / "proc",
        sysfs_root=sysfs,
        runner=runner,
    )

    assert spec.uefi is True
    assert spec.bios_vendor == "ACME"
    assert spec.bios_version == "1.2.3"
    assert spec.ram_gb == 16.0
    assert spec.disk_gb == 1.0
    assert spec.architecture
