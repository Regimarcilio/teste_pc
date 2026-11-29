"""Validation orchestration."""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from .checks import BaremetalChecker, HostChecker
from .hardware import HardwareSpec, detect_hardware
from .models import Mode, ValidationReport
from .rules import Requirements, evaluate
from .version import __version__


def resolve_mode(requested: str = "auto") -> Mode:
    """Resolve ``auto`` to host or bare-metal mode.

    A PyInstaller build is a bare-metal tool by design.  Otherwise, a running
    Linux/Windows/macOS with an OS release file is treated as host mode.
    """

    if requested in ("host", "baremetal"):
        return requested  # type: ignore[return-value]
    if getattr(sys, "frozen", False):
        return "baremetal"
    if platform.system() in {"Windows", "Darwin"}:
        return "host"
    if Path("/etc/os-release").exists():
        return "host"
    return "baremetal"


def run_validation(
    *,
    mode: str = "auto",
    requirements: Requirements | None = None,
    path: Path = Path("/"),
    disk_device: str | None = None,
    skip_optional: bool = False,
    hardware: HardwareSpec | None = None,
) -> ValidationReport:
    """Run all checks and return a report.

    ``hardware`` is injectable for tests and simulations.  When omitted, the
    real machine is detected.
    """

    req = requirements or Requirements()
    resolved = resolve_mode(mode)
    spec = hardware or detect_hardware(disk_device=disk_device)

    if resolved == "baremetal":
        checks = BaremetalChecker(req, spec).collect()
    else:
        checks = HostChecker(
            req,
            path=path,
            skip_optional=skip_optional,
            hardware=spec,
        ).collect()

    metadata = {
        "hardware": spec.to_dict(),
        "detection_errors": spec.errors,
    }
    return evaluate(
        checks,
        requirements=req,
        mode=resolved,
        version=__version__,
        metadata=metadata,
    )
