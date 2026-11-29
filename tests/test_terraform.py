"""Terraform template tests (integration; skipped without terraform)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TERRAFORM_DIR = ROOT / "terraform"

pytestmark = pytest.mark.integration


def terraform() -> str:
    binary = shutil.which("terraform")
    if not binary:
        pytest.skip("terraform não instalado")
    return binary


def test_terraform_files_exist():
    for name in ("versions.tf", "variables.tf", "main.tf", "outputs.tf"):
        assert (TERRAFORM_DIR / name).is_file()


def test_terraform_fmt():
    result = subprocess.run(
        [terraform(), "fmt", "-check", "-recursive"],
        cwd=TERRAFORM_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_terraform_validate():
    binary = terraform()
    init = subprocess.run(
        [binary, "init", "-backend=false", "-input=false", "-no-color"],
        cwd=TERRAFORM_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert init.returncode == 0, init.stdout + init.stderr

    validate = subprocess.run(
        [binary, "validate", "-no-color"],
        cwd=TERRAFORM_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert validate.returncode == 0, validate.stdout + validate.stderr
