"""Smoke tests for shell and simulation scripts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


@pytest.mark.parametrize("script", sorted(SCRIPTS.glob("*.sh")))
def test_bash_syntax(script):
    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("script", sorted(SCRIPTS.glob("*.sh")))
def test_shellcheck_if_available(script):
    shellcheck = shutil.which("shellcheck")
    if not shellcheck:
        pytest.skip("shellcheck não instalado")
    result = subprocess.run(
        [shellcheck, "--severity=warning", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def run_remote(payload: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPTS / "remote_validate.sh")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_remote_validate_missing_host_returns_json():
    result = run_remote({})
    data = json.loads(result.stdout)

    assert result.returncode == 0
    assert data["valid"] == "false"
    assert "host" in data["error"]


def test_remote_validate_rejects_shell_injection():
    result = run_remote(
        {
            "host": "127.0.0.1; touch /tmp/pwned",
            "user": "validator",
            "key": "/nonexistent",
            "validator": "/nonexistent",
            "min_ram": "8",
            "min_disk": "20",
            "min_cpu": "2",
        }
    )
    data = json.loads(result.stdout)

    assert result.returncode == 0
    assert data["valid"] == "false"
    assert "host inválido" in data["error"]


def test_remote_validate_rejects_invalid_port(tmp_path):
    key = tmp_path / "key"
    key.write_text("dummy", encoding="utf-8")
    validator = tmp_path / "validator"
    validator.write_text("dummy", encoding="utf-8")

    result = run_remote(
        {
            "host": "127.0.0.1",
            "user": "validator",
            "key": str(key),
            "validator": str(validator),
            "port": "22; rm -rf /",
            "min_ram": "8",
            "min_disk": "20",
            "min_cpu": "2",
        }
    )
    data = json.loads(result.stdout)

    assert result.returncode == 0
    assert data["valid"] == "false"
    assert "porta SSH inválida" in data["error"]


def test_remote_validate_requires_validator(tmp_path):
    result = run_remote(
        {
            "host": "127.0.0.1",
            "user": "validator",
            "key": str(tmp_path / "key"),
            "validator": str(tmp_path / "missing"),
            "min_ram": "8",
            "min_disk": "20",
            "min_cpu": "2",
        }
    )
    data = json.loads(result.stdout)

    assert result.returncode == 0
    assert data["valid"] == "false"
    assert "chave SSH" in data["error"] or "validador" in data["error"]


def test_simulation_is_deterministic():
    command = [
        sys.executable,
        str(SCRIPTS / "simulate_validation.py"),
        "--pcs",
        "10",
        "--seed",
        "7",
        "--format",
        "json",
    ]
    first = subprocess.run(command, capture_output=True, text=True, check=False)
    second = subprocess.run(command, capture_output=True, text=True, check=False)

    assert first.returncode == 0
    assert second.returncode == 0
    data_first = json.loads(first.stdout)
    data_second = json.loads(second.stdout)
    assert data_first["pcs"] == data_second["pcs"]
    assert data_first["total"] == 10


def test_simulation_output_file(tmp_path):
    output = tmp_path / "sim.json"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "simulate_validation.py"),
            "--pcs",
            "5",
            "--seed",
            "1",
            "--format",
            "json",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode in (0, 1)
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["total"] == 5
    assert len(data["pcs"]) == 5
