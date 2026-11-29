"""Data models shared by the pre-install validator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Severity = Literal["critical", "warning", "info"]
Status = Literal["success", "warning", "error"]
Mode = Literal["host", "baremetal"]

SCHEMA_VERSION = "2.0"


@dataclass(frozen=True)
class CheckResult:
    """Result of a single validation check.

    ``severity`` defines whether a failure blocks the installation:

    * ``critical``: blocks (the report is invalid);
    * ``warning``: does not block, but changes the status to ``warning``;
    * ``info``: purely informational.

    ``advisory`` checks are displayed but never affect status or score.
    """

    key: str
    name: str
    passed: bool
    value: Any
    required: str
    message: str
    severity: Severity
    advisory: bool = False
    recommendation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "value": self.value,
            "required": self.required,
            "message": self.message,
            "severity": self.severity,
            "advisory": self.advisory,
        }


@dataclass(frozen=True)
class ValidationReport:
    """Complete, machine-readable validation report."""

    schema_version: str
    version: str
    mode: Mode
    status: Status
    valid: bool
    score: float
    timestamp: str
    checks: dict[str, CheckResult]
    recommendations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        """0 = valid, 1 = critical failure, 2 = valid with warnings."""
        if self.status == "success":
            return 0
        if self.status == "warning":
            return 2
        return 1

    @property
    def failed_checks(self) -> list[str]:
        """Checks that affect the outcome (critical/warning, non-advisory)."""

        return [
            key
            for key, check in self.checks.items()
            if not check.passed and not check.advisory and check.severity in {"critical", "warning"}
        ]

    @property
    def failed_checks_all(self) -> list[str]:
        return [key for key, check in self.checks.items() if not check.passed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "version": self.version,
            "mode": self.mode,
            "status": self.status,
            "valid": self.valid,
            "score": self.score,
            "timestamp": self.timestamp,
            "checks": {key: check.to_dict() for key, check in self.checks.items()},
            "recommendations": self.recommendations,
            "metadata": self.metadata,
        }
