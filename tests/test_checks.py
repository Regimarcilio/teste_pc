"""Tests for host and bare-metal checks."""

from __future__ import annotations

import pytest

from validator.checks import BaremetalChecker, HostChecker
from validator.hardware import DiskInfo, HardwareSpec
from validator.rules import Requirements, evaluate


def make_spec(
    *,
    ram_gb: float = 16.0,
    cpu_cores: int = 8,
    disk_gb: float = 512.0,
    disk_type: str = "SSD",
    architecture: str = "x86_64",
    uefi: bool = True,
) -> HardwareSpec:
    return HardwareSpec(
        ram_gb=ram_gb,
        ram_source="test",
        cpu_cores=cpu_cores,
        cpu_logical=cpu_cores * 2,
        cpu_model="Test CPU",
        disk_gb=disk_gb,
        disk_type=disk_type,
        disks=[DiskInfo("sda", disk_gb, False, "Test Disk")],
        architecture=architecture,
        bios_vendor="ACME",
        bios_version="1.0",
        uefi=uefi,
    )


def baremetal_report(spec: HardwareSpec):
    checks = BaremetalChecker(Requirements(), spec).collect()
    return evaluate(checks, requirements=Requirements(), mode="baremetal", version="2.0.0")


def test_baremetal_valid_spec_is_success():
    report = baremetal_report(make_spec())

    assert report.valid is True
    assert report.status == "success"
    assert report.exit_code == 0
    assert report.score == 100.0


def test_baremetal_zero_ram_is_critical_failure():
    report = baremetal_report(make_spec(ram_gb=0.0))

    assert report.valid is False
    assert report.status == "error"
    assert report.exit_code == 1
    assert "ram" in report.failed_checks


def test_baremetal_zero_disk_is_critical_failure():
    report = baremetal_report(make_spec(disk_gb=0.0))

    assert report.valid is False
    assert report.status == "error"
    assert "disk" in report.failed_checks


def test_baremetal_uefi_is_advisory():
    report = baremetal_report(make_spec(uefi=False))

    assert report.valid is True
    assert report.status == "success"
    assert report.score == 100.0
    assert report.checks["uefi"].advisory is True


def test_baremetal_low_cpu_is_warning():
    report = baremetal_report(make_spec(cpu_cores=1))

    assert report.valid is True
    assert report.status == "warning"
    assert report.exit_code == 2
    assert report.failed_checks == ["cpu"]


def test_baremetal_32bit_is_warning():
    report = baremetal_report(make_spec(architecture="i686"))

    assert report.valid is True
    assert report.status == "warning"
    assert "architecture" in report.failed_checks


def test_host_check_disk_uses_path(tmp_path):
    checker = HostChecker(Requirements(min_disk_gb=0.0), path=tmp_path)
    result = checker.check_disk()
    assert result.passed is True

    checker = HostChecker(Requirements(min_disk_gb=10**9), path=tmp_path)
    result = checker.check_disk()
    assert result.passed is False
    assert result.severity == "critical"


def test_host_check_disk_invalid_path(tmp_path):
    missing = tmp_path / "does-not-exist"
    checker = HostChecker(Requirements(), path=missing)
    result = checker.check_disk()

    assert result.passed is False
    assert "não foi possível" in result.message


def test_host_check_os_ubuntu_old_fails(tmp_path, monkeypatch):
    os_release = tmp_path / "os-release"
    os_release.write_text(
        'ID=ubuntu\nVERSION_ID="18.04"\nPRETTY_NAME="Ubuntu 18.04 LTS"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("validator.checks._OS_RELEASE", os_release)
    result = HostChecker(Requirements()).check_os()

    assert result.passed is False
    assert "Ubuntu 18.04" in result.message


def test_host_check_os_ubuntu_new_passes(tmp_path, monkeypatch):
    os_release = tmp_path / "os-release"
    os_release.write_text(
        'ID=ubuntu\nVERSION_ID="22.04"\nPRETTY_NAME="Ubuntu 22.04 LTS"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("validator.checks._OS_RELEASE", os_release)
    result = HostChecker(Requirements()).check_os()

    assert result.passed is True


def test_host_check_python():
    result = HostChecker(Requirements()).check_python()
    assert result.passed is True
    assert result.severity == "critical"


def test_host_checker_skips_optional(monkeypatch):
    monkeypatch.setattr("validator.checks._command_version", lambda candidates: (None, None))
    checker = HostChecker(Requirements(), skip_optional=True)
    checks = checker.collect()

    assert "mysql" not in checks
    assert "vscode" not in checks
    assert "browser" not in checks


def test_host_checker_optional_present(monkeypatch):
    monkeypatch.setattr(
        "validator.checks._command_version",
        lambda candidates: ("/usr/bin/tool", "tool 1.0"),
    )
    checks = HostChecker(Requirements(), skip_optional=False).collect()

    for key in ("mysql", "vscode", "browser"):
        assert checks[key].passed is True
        assert checks[key].severity == "info"


def test_host_checker_optional_absent(monkeypatch):
    monkeypatch.setattr("validator.checks._command_version", lambda candidates: (None, None))
    checks = HostChecker(Requirements(), skip_optional=False).collect()

    for key in ("mysql", "vscode", "browser"):
        assert checks[key].passed is False
        assert checks[key].severity == "info"


def test_host_check_ram_detects_real_memory():
    result = HostChecker(Requirements(min_ram_gb=0.0)).check_ram()
    assert result.passed is True
    assert result.value > 0


def test_host_check_cpu_and_arch():
    checker = HostChecker(Requirements(min_cpu_cores=0))
    assert checker.check_cpu().passed is True
    assert checker.check_architecture().passed is True


@pytest.mark.parametrize("distro", ["debian"])
def test_host_check_debian_old_fails(tmp_path, monkeypatch, distro):
    os_release = tmp_path / "os-release"
    os_release.write_text(
        f'ID={distro}\nVERSION_ID="10"\nPRETTY_NAME="Debian 10"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("validator.checks._OS_RELEASE", os_release)
    result = HostChecker(Requirements()).check_os()

    assert result.passed is False


def test_host_check_unknown_os_fails(monkeypatch):
    monkeypatch.setattr("validator.checks.platform.system", lambda: "Plan9")
    result = HostChecker(Requirements()).check_os()

    assert result.passed is False
    assert "não suportado" in result.message


def test_os_release_missing_file_returns_empty(tmp_path):
    from validator.checks import _read_os_release

    assert _read_os_release(tmp_path / "missing") == {}


def test_baremetal_disk_type_is_advisory():
    report = baremetal_report(make_spec(disk_type="unknown"))

    assert report.valid is True
    assert report.checks["disk_type"].advisory is True
