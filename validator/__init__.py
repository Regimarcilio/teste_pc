"""Pre-install hardware/software validator."""

from .engine import run_validation
from .models import CheckResult, ValidationReport
from .version import __version__

__all__ = ["CheckResult", "ValidationReport", "__version__", "run_validation"]
