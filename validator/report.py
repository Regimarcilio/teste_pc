"""Report formatters: human, JSON and Terraform external data source."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .models import ValidationReport

_RESET = "\033[0m"
_BOLD = "\033[1m"
_RED = "\033[31m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_CYAN = "\033[36m"


def _color(text: str, code: str, enabled: bool) -> str:
    return f"{code}{text}{_RESET}" if enabled else text


def _check_line(check: Any, color: bool) -> str:
    if check.passed:
        label = _color("[OK]", _GREEN, color)
    elif check.severity == "critical":
        label = _color("[ERRO]", _RED, color)
    elif check.severity == "warning":
        label = _color("[ATENÇÃO]", _YELLOW, color)
    else:
        label = _color("[INFO]", _CYAN, color)
    # Messages already carry a textual prefix; strip it to avoid duplication.
    message = check.message
    for prefix in ("[OK] ", "[ERRO] ", "[ATENÇÃO] ", "[INFO] "):
        if message.startswith(prefix):
            message = message[len(prefix) :]
            break
    return f"  {label} {check.name:<20} {message}"


def format_human(report: ValidationReport, *, color: bool = True, verbose: bool = False) -> str:
    lines: list[str] = []
    lines.append(_color(f"🔍 Validador de Pré-Instalação v{report.version}", _BOLD, color))
    lines.append(f"Modo: {report.mode} | Schema: {report.schema_version}")
    requirements = report.metadata.get("requirements", {})
    if requirements:
        lines.append(
            "Requisitos: "
            f"RAM >= {requirements.get('min_ram_gb')} GB, "
            f"Disco >= {requirements.get('min_disk_gb')} GB, "
            f"CPU >= {requirements.get('min_cpu_cores')} núcleos, "
            f"Python >= {requirements.get('min_python')}"
        )
    lines.append("-" * 72)
    for check in report.checks.values():
        lines.append(_check_line(check, color))
        if verbose:
            lines.append(f"       valor: {check.value} | exigido: {check.required}")
    lines.append("-" * 72)

    if report.status == "success":
        status = _color("SUCESSO", _GREEN, color)
    elif report.status == "warning":
        status = _color("ATENÇÃO", _YELLOW, color)
    else:
        status = _color("ERRO", _RED, color)
    valid = "SIM" if report.valid else "NÃO"
    lines.append(f"Status: {status} | Score: {report.score}/100 | Válido: {valid}")

    if report.recommendations:
        lines.append("")
        lines.append("Recomendações:")
        for index, recommendation in enumerate(report.recommendations, 1):
            lines.append(f"  {index}. {recommendation}")
    return "\n".join(lines)


def format_json(report: ValidationReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def format_terraform_external(report: ValidationReport) -> str:
    """Return a flat JSON object of strings for Terraform ``external``.

    The ``external`` data source requires every value to be a string, so this
    formatter deliberately stringifies everything.
    """

    hardware: dict[str, Any] = report.metadata.get("hardware", {})
    ram_check = report.checks.get("ram")
    ram_default = ram_check.value if ram_check else ""
    ram = hardware.get("ram_gb", ram_default)
    cpu = hardware.get("cpu_cores", "")
    disk = hardware.get("disk_gb", "")
    arch = hardware.get("architecture", "")
    uefi = hardware.get("uefi", "")
    failed = ",".join(report.failed_checks)
    data = {
        "schema_version": report.schema_version,
        "version": report.version,
        "mode": report.mode,
        "valid": "true" if report.valid else "false",
        "status": report.status,
        "score": str(report.score),
        "timestamp": report.timestamp,
        "ram_gb": str(ram),
        "cpu_cores": str(cpu),
        "disk_gb": str(disk),
        "architecture": str(arch),
        "uefi": "true" if uefi is True else "false",
        "failed_checks": failed,
        "recommendations": " | ".join(report.recommendations),
        "error": "",
    }
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def write_json(report: ValidationReport, path: Path) -> None:
    """Write the JSON report atomically (no partial file on failure)."""

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(format_json(report) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
