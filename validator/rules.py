"""Approval rules.

The product requirement is explicit: a machine that fails a critical
requirement (RAM, disk, OS, Python) must never be approved, regardless of how
many optional checks pass.  The previous implementation used a 50% score
threshold, which allowed a machine with 0 GB of RAM to be considered valid.

Score is kept as an informational quality indicator (0-100), but validity is
governed exclusively by critical checks.
"""

from __future__ import annotations

import datetime as _dt
import platform
import sys
from dataclasses import dataclass, field
from typing import Any

from .models import CheckResult, Mode, Status, ValidationReport

CRITICAL_WEIGHT = 5
WARNING_WEIGHT = 2
INFO_WEIGHT = 0


@dataclass(frozen=True)
class Requirements:
    """Minimum requirements used by the checks."""

    min_ram_gb: float = 8.0
    min_disk_gb: float = 20.0
    min_cpu_cores: int = 2
    min_python: tuple[int, int] = (3, 10)

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_ram_gb": self.min_ram_gb,
            "min_disk_gb": self.min_disk_gb,
            "min_cpu_cores": self.min_cpu_cores,
            "min_python": f"{self.min_python[0]}.{self.min_python[1]}",
        }


@dataclass
class _Score:
    passed_weight: float = 0.0
    total_weight: float = 0.0
    critical_failures: list[str] = field(default_factory=list)
    warning_failures: list[str] = field(default_factory=list)

    def add(self, check: CheckResult) -> None:
        if check.advisory or check.severity == "info":
            return
        weight = CRITICAL_WEIGHT if check.severity == "critical" else WARNING_WEIGHT
        self.total_weight += weight
        if check.passed:
            self.passed_weight += weight
        elif check.severity == "critical":
            self.critical_failures.append(check.key)
        else:
            self.warning_failures.append(check.key)

    @property
    def value(self) -> float:
        if self.total_weight == 0:
            return 100.0
        return round(100.0 * self.passed_weight / self.total_weight, 1)


def evaluate(
    checks: dict[str, CheckResult],
    *,
    requirements: Requirements,
    mode: Mode,
    version: str,
    metadata: dict[str, Any] | None = None,
) -> ValidationReport:
    """Build a :class:`ValidationReport` from a set of checks.

    Validity is a pure function of critical checks; the score never overrides a
    critical failure.
    """

    score = _Score()
    recommendations: list[str] = []

    ordered = sorted(
        checks.values(),
        key=lambda check: (
            {"critical": 0, "warning": 1, "info": 2}.get(check.severity, 3),
            check.name,
        ),
    )
    for check in ordered:
        score.add(check)
        if not check.passed and check.recommendation:
            recommendations.append(check.recommendation)

    if score.critical_failures:
        status: Status = "error"
    elif score.warning_failures:
        status = "warning"
    else:
        status = "success"

    report_metadata: dict[str, Any] = {
        "hostname": platform.node(),
        "platform": platform.platform(),
        "python_version": sys.version.split()[0],
        "requirements": requirements.to_dict(),
    }
    if metadata:
        report_metadata.update(metadata)

    return ValidationReport(
        schema_version="2.0",
        version=version,
        mode=mode,
        status=status,
        valid=status != "error",
        score=score.value,
        timestamp=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        checks={check.key: check for check in ordered},
        recommendations=recommendations,
        metadata=report_metadata,
    )
