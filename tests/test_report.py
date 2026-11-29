"""Tests for the report formatters."""

from __future__ import annotations

import json

from validator.models import CheckResult
from validator.report import format_human, format_json, format_terraform_external, write_json
from validator.rules import Requirements, evaluate


def sample_report():
    checks = {
        "ram": CheckResult(
            key="ram",
            name="RAM",
            passed=False,
            value=7.63,
            required=">= 8.0 GB",
            message="[ERRO] RAM: 7.63 GB (mínimo: 8.0 GB)",
            severity="critical",
            recommendation="Aumentar RAM.",
        ),
        "uefi": CheckResult(
            key="uefi",
            name="Firmware",
            passed=True,
            value="UEFI",
            required="recomendado",
            message="[INFO] Firmware: UEFI detectado",
            severity="info",
            advisory=True,
        ),
    }
    return evaluate(
        checks,
        requirements=Requirements(),
        mode="baremetal",
        version="2.0.0",
        metadata={"hardware": {"ram_gb": 7.63, "cpu_cores": 2, "disk_gb": 476.95}},
    )


def test_human_without_color():
    output = format_human(sample_report(), color=False)

    assert "\033[" not in output
    assert "Válido: NÃO" in output
    assert "Aumentar RAM." in output
    assert "Status:" in output


def test_json_roundtrip():
    report = sample_report()
    data = json.loads(format_json(report))

    assert data["valid"] is False
    assert data["status"] == "error"
    assert data["checks"]["ram"]["value"] == 7.63


def test_terraform_external_is_flat_strings():
    data = json.loads(format_terraform_external(sample_report()))

    assert data["valid"] == "false"
    assert data["ram_gb"] == "7.63"
    assert data["disk_gb"] == "476.95"
    assert all(isinstance(value, str) for value in data.values())


def test_write_json(tmp_path):
    destination = tmp_path / "nested/report.json"
    write_json(sample_report(), destination)

    data = json.loads(destination.read_text(encoding="utf-8"))
    assert data["schema_version"] == "2.0"
    assert data["valid"] is False
