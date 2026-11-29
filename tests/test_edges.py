"""Edge-case tests to keep the production paths honest."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest

from validator import engine
from validator.checks import HostChecker, _command_version, _read_os_release
from validator.cli import main
from validator.hardware import (
    DiskInfo,
    HardwareSpec,
    _detect_bios,
    _detect_cpu,
    _detect_disk,
    _detect_ram,
    _detect_uefi,
    detect_hardware,
)
from validator.models import CheckResult
from validator.report import format_human, format_terraform_external
from validator.rules import Requirements, evaluate


def make_spec(**overrides) -> HardwareSpec:
    data = {
        "ram_gb": 16.0,
        "ram_source": "test",
        "cpu_cores": 8,
        "cpu_logical": 16,
        "cpu_model": "Test CPU",
        "disk_gb": 512.0,
        "disk_type": "SSD",
        "disks": [DiskInfo("sda", 512.0, False, "Test")],
        "architecture": "x86_64",
        "bios_vendor": "ACME",
        "bios_version": "1.0",
        "uefi": True,
    }
    data.update(overrides)
    return HardwareSpec(**data)


def test_read_os_release_skips_comments_and_invalid_lines(tmp_path):
    path = tmp_path / "os-release"
    path.write_text('# comment\nBROKEN\nID=ubuntu\nVERSION_ID="22.04"\n', encoding="utf-8")
    data = _read_os_release(path)

    assert data == {"ID": "ubuntu", "VERSION_ID": "22.04"}


def test_command_version_handles_errors(monkeypatch):
    monkeypatch.setattr("validator.checks.shutil.which", lambda name: f"/bin/{name}")

    def raise_error(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr("validator.checks.subprocess.run", raise_error)
    assert _command_version(["x"]) == (None, None)

    def non_zero(*args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "")

    monkeypatch.setattr("validator.checks.subprocess.run", non_zero)
    assert _command_version(["x"]) == (None, None)

    def empty_stdout(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("validator.checks.subprocess.run", empty_stdout)
    assert _command_version(["x"]) == ("/bin/x", "unknown")

    def stderr_only(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "", "version 1.0\n")

    monkeypatch.setattr("validator.checks.subprocess.run", stderr_only)
    assert _command_version(["x"]) == ("/bin/x", "version 1.0")


@pytest.mark.parametrize(
    ("system", "release", "version", "mac_ver", "expected"),
    [
        ("Windows", "10", "10.0.19045", ("", "", ""), True),
        ("Windows", "10", "10.0.10240", ("", "", ""), True),
        ("Windows", "8", "6.3.9600", ("", "", ""), False),
        ("Windows", "10", "bad", ("", "", ""), False),
        ("Darwin", "21.0", "", ("12.0", "", ""), True),
        ("Darwin", "19.0", "", ("10.15", "", ""), False),
        ("Linux", "4.19.0", "", ("", "", ""), False),
    ],
)
def test_host_os_matrix(monkeypatch, system, release, version, mac_ver, expected):
    monkeypatch.setattr("validator.checks.platform.system", lambda: system)
    monkeypatch.setattr("validator.checks.platform.release", lambda: release)
    monkeypatch.setattr("validator.checks.platform.version", lambda: version)
    monkeypatch.setattr("validator.checks.platform.mac_ver", lambda: mac_ver)
    if system == "Linux":
        monkeypatch.setattr("validator.checks._read_os_release", lambda path=None: {})
    result = HostChecker(Requirements()).check_os()

    assert result.passed is expected


def test_host_python_old_fails():
    result = HostChecker(Requirements(min_python=(99, 0))).check_python()

    assert result.passed is False
    assert result.severity == "critical"


def test_host_architecture_32bit_warns(monkeypatch):
    monkeypatch.setattr("validator.checks.platform.machine", lambda: "i686")
    result = HostChecker(Requirements()).check_architecture()

    assert result.passed is False
    assert result.severity == "warning"


def test_host_ram_fallback_to_proc(monkeypatch):
    # ``None`` in sys.modules makes ``import psutil`` raise ImportError.
    monkeypatch.setitem(sys.modules, "psutil", None)
    result = HostChecker(Requirements(min_ram_gb=0.0)).check_ram()

    assert result.passed is True
    assert result.value > 0


def test_engine_resolve_mode(monkeypatch):
    assert engine.resolve_mode("host") == "host"
    assert engine.resolve_mode("baremetal") == "baremetal"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert engine.resolve_mode("auto") == "baremetal"
    monkeypatch.delattr(sys, "frozen", raising=False)

    monkeypatch.setattr("validator.engine.platform.system", lambda: "Windows")
    assert engine.resolve_mode("auto") == "host"

    monkeypatch.setattr("validator.engine.platform.system", lambda: "Linux")
    monkeypatch.setattr("validator.engine.Path", lambda value: SimpleNamespace(exists=lambda: True))
    assert engine.resolve_mode("auto") == "host"


def test_engine_run_validation_with_injected_hardware():
    report = engine.run_validation(mode="baremetal", hardware=make_spec())

    assert report.valid is True
    assert report.mode == "baremetal"


def test_cli_handles_unexpected_exception(monkeypatch, capsys):
    def boom(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("validator.cli.run_validation", boom)
    code = main(["--json"])
    output = capsys.readouterr().out

    assert code == 1
    assert "boom" in output


def test_cli_handles_keyboard_interrupt(monkeypatch, capsys):
    def interrupt(**kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("validator.cli.run_validation", interrupt)
    code = main(["--json"])

    assert code == 130
    assert "interrompida" in capsys.readouterr().err


def test_models_failed_checks_all():
    checks = {
        "ram": CheckResult("ram", "RAM", False, 0, "8", "[ERRO]", "critical"),
        "uefi": CheckResult("uefi", "Firmware", False, "BIOS", "UEFI", "[INFO]", "info", True),
    }
    report = evaluate(checks, requirements=Requirements(), mode="host", version="2.0.0")

    assert report.failed_checks == ["ram"]
    assert set(report.failed_checks_all) == {"ram", "uefi"}


def test_report_warning_and_verbose():
    checks = {
        "ram": CheckResult("ram", "RAM", True, 16, "8", "[OK] RAM", "critical"),
        "cpu": CheckResult("cpu", "CPU", False, "1", "2", "[ATENÇÃO] CPU", "warning"),
        "mysql": CheckResult("mysql", "MySQL", False, "x", "y", "[INFO] MySQL", "info"),
    }
    report = evaluate(checks, requirements=Requirements(), mode="host", version="2.0.0")
    output = format_human(report, color=True, verbose=True)

    assert "ATENÇÃO" in output
    assert "\033[" in output
    assert "valor:" in output


def test_terraform_external_without_hardware_metadata():
    checks = {
        "ram": CheckResult("ram", "RAM", False, 4.0, "8", "[ERRO]", "critical"),
        "cpu": CheckResult("cpu", "CPU", True, "2", "2", "[OK]", "warning"),
    }
    report = evaluate(checks, requirements=Requirements(), mode="host", version="2.0.0")
    data = format_terraform_external(report)

    assert '"ram_gb":"4.0"' in data
    assert '"disk_gb":""' in data


def test_hardware_ram_invalid_meminfo(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal: not-a-number kB\n", encoding="utf-8")
    ram, source, _ = _detect_ram(proc, tmp_path / "sys", lambda cmd: None)

    assert ram == 0.0
    assert source == "unknown"


def test_hardware_ram_offline_sysfs_block(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    memory = tmp_path / "sys/devices/system/memory"
    memory.mkdir(parents=True)
    (memory / "block_size_bytes").write_text("40000000", encoding="utf-8")
    (memory / "memory0").mkdir()
    (memory / "memory0/start_page").write_text("0", encoding="utf-8")
    (memory / "memory0/end_page").write_text("1", encoding="utf-8")
    (memory / "memory0/online").write_text("0", encoding="utf-8")

    ram, source, _ = _detect_ram(proc, tmp_path / "sys", lambda cmd: None)

    assert ram == 0.0
    assert source == "unknown"


def test_hardware_ram_dmidecode_failure(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    result = subprocess.CompletedProcess(["dmidecode"], 1, "", "denied")
    ram, source, errors = _detect_ram(proc, tmp_path / "sys", lambda cmd: result)

    assert ram == 0.0
    assert source == "unknown"
    assert errors


def test_hardware_cpu_without_proc_or_lscpu(monkeypatch, tmp_path):
    monkeypatch.setattr("validator.hardware.os.cpu_count", lambda: 4)
    physical, logical, model, errors = _detect_cpu(tmp_path, lambda cmd: None)

    assert physical == 4
    assert logical == 4
    assert model == "unknown"
    assert errors


def test_hardware_cpu_no_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr("validator.hardware.os.cpu_count", lambda: None)
    physical, logical, _, errors = _detect_cpu(tmp_path, lambda cmd: None)

    assert physical == 0
    assert logical == 0
    assert errors


def test_hardware_disk_unknown_rotational(tmp_path):
    sysfs = tmp_path / "sys"
    disk = sysfs / "block/sda"
    (disk / "size").parent.mkdir(parents=True)
    (disk / "size").write_text("2097152", encoding="utf-8")

    total, disk_type, disks, errors = _detect_disk(sysfs, None)

    assert total == 1.0
    assert disk_type == "unknown"
    assert disks[0].rotational is None
    assert errors == []


def test_hardware_disk_invalid_entries(tmp_path):
    sysfs = tmp_path / "sys"
    (sysfs / "block/sda").mkdir(parents=True)
    (sysfs / "block/sda/size").write_text("not-a-number", encoding="utf-8")
    (sysfs / "block/sdb").mkdir(parents=True)
    (sysfs / "block/sdb/size").write_text("0", encoding="utf-8")

    total, _, disks, errors = _detect_disk(sysfs, None)

    assert total == 0.0
    assert disks == []
    assert errors


def test_hardware_disk_missing_device(tmp_path):
    sysfs = tmp_path / "sys"
    (sysfs / "block").mkdir(parents=True)
    total, _, _, errors = _detect_disk(sysfs, "/dev/nvme9n1")

    assert total == 0.0
    assert errors


def test_hardware_uefi_dmidecode_fallback(tmp_path):
    result = subprocess.CompletedProcess(["dmidecode"], 0, "UEFI is supported", "")
    assert _detect_uefi(tmp_path / "sys", lambda cmd: result) is True
    assert _detect_uefi(tmp_path / "sys", lambda cmd: None) is False


def test_hardware_bios_failure():
    result = subprocess.CompletedProcess(["dmidecode"], 1, "", "denied")
    vendor, version, errors = _detect_bios(lambda cmd: result)

    assert vendor == "unknown"
    assert version == "unknown"
    assert errors


def test_detect_hardware_with_missing_disk(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal: 16777216 kB\n", encoding="utf-8")
    spec = detect_hardware(
        proc_root=proc,
        sysfs_root=tmp_path / "sys",
        disk_device="/dev/nvme0n1",
        runner=lambda cmd: None,
    )

    assert spec.ram_gb == 16.0
    assert spec.disk_gb == 0.0
    assert spec.errors
