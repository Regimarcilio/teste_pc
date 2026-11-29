"""Tests for the approval rules (critical gate + score)."""

from __future__ import annotations

import pytest

from validator.models import CheckResult
from validator.rules import Requirements, evaluate


def make_check(
    key: str,
    passed: bool,
    severity: str = "critical",
    *,
    advisory: bool = False,
    recommendation: str | None = None,
) -> CheckResult:
    return CheckResult(
        key=key,
        name=key.upper(),
        passed=passed,
        value="x",
        required="y",
        message=f"[{'OK' if passed else 'ERRO'}] {key}",
        severity=severity,  # type: ignore[arg-type]
        advisory=advisory,
        recommendation=recommendation,
    )


def report_for(checks: dict[str, CheckResult]):
    return evaluate(
        checks,
        requirements=Requirements(),
        mode="host",
        version="2.0.0",
    )


def test_critical_failure_blocks_even_with_high_score():
    checks = {
        "ram": make_check("ram", False, recommendation="Aumentar RAM."),
        "disk": make_check("disk", True),
        "os": make_check("os", True),
        "python": make_check("python", True),
        "cpu": make_check("cpu", True, "warning"),
        "architecture": make_check("architecture", True, "warning"),
        "mysql": make_check("mysql", False, "info"),
    }
    report = report_for(checks)

    assert report.valid is False
    assert report.status == "error"
    assert report.exit_code == 1
    assert report.score > 50  # score is high, but validity is still false
    assert report.failed_checks == ["ram"]


def test_critical_failure_with_zero_ram_is_not_approved():
    """Regression: v1 approved 0 GB of RAM because 4/6 checks passed."""

    checks = {
        "ram": make_check("ram", False),
        "disk": make_check("disk", True),
        "cpu": make_check("cpu", True, "warning"),
        "architecture": make_check("architecture", True, "warning"),
        "uefi": make_check("uefi", False, "info", advisory=True),
    }
    report = report_for(checks)

    assert report.valid is False
    assert report.status == "error"
    assert report.exit_code == 1


def test_warning_only_is_valid_with_exit_2():
    checks = {
        "ram": make_check("ram", True),
        "disk": make_check("disk", True),
        "cpu": make_check("cpu", False, "warning", recommendation="Mais núcleos."),
    }
    report = report_for(checks)

    assert report.valid is True
    assert report.status == "warning"
    assert report.exit_code == 2
    assert report.recommendations == ["Mais núcleos."]


def test_info_and_advisory_do_not_affect_status_or_score():
    checks = {
        "ram": make_check("ram", True),
        "disk": make_check("disk", True),
        "mysql": make_check("mysql", False, "info"),
        "uefi": make_check("uefi", False, "info", advisory=True),
    }
    report = report_for(checks)

    assert report.valid is True
    assert report.status == "success"
    assert report.exit_code == 0
    assert report.score == 100.0


def test_recommendations_are_ordered_by_severity():
    checks = {
        "ram": make_check("ram", False, recommendation="RAM crítica."),
        "cpu": make_check("cpu", False, "warning", recommendation="CPU aviso."),
        "mysql": make_check("mysql", False, "info", recommendation="MySQL info."),
    }
    report = report_for(checks)

    assert report.recommendations == ["RAM crítica.", "CPU aviso.", "MySQL info."]


def test_metadata_contains_requirements_and_version():
    report = report_for({"ram": make_check("ram", True)})

    assert report.version == "2.0.0"
    assert report.schema_version == "2.0"
    assert report.metadata["requirements"]["min_ram_gb"] == 8.0
    assert report.metadata["hostname"]


def test_all_critical_fail_score_is_zero():
    checks = {
        "ram": make_check("ram", False),
        "disk": make_check("disk", False),
        "os": make_check("os", False),
        "python": make_check("python", False),
    }
    report = report_for(checks)

    assert report.score == 0.0
    assert report.valid is False


def test_empty_checks_is_success():
    report = report_for({})

    assert report.valid is True
    assert report.status == "success"
    assert report.score == 100.0


@pytest.mark.parametrize(
    ("severity", "expected_status", "expected_exit"),
    [
        ("critical", "error", 1),
        ("warning", "warning", 2),
        ("info", "success", 0),
    ],
)
def test_severity_matrix(severity, expected_status, expected_exit):
    checks = {"ram": make_check("ram", severity != "critical", "critical")}
    if severity != "critical":
        checks["cpu"] = make_check("cpu", False, severity)  # type: ignore[arg-type]
    report = report_for(checks)

    assert report.status == expected_status
    assert report.exit_code == expected_exit
