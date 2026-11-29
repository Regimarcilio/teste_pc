"""Tests for the CLI contract (formats and exit codes)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from validator.cli import main

ROOT = Path(__file__).resolve().parents[1]


def test_version_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "2.0.0" in capsys.readouterr().out


def test_json_success_exit_zero(capsys):
    code = main(
        [
            "--json",
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    output = json.loads(capsys.readouterr().out)

    assert code == 0
    assert output["valid"] is True
    assert output["status"] == "success"
    assert output["mode"] == "host"


def test_critical_failure_exit_one(capsys):
    code = main(
        [
            "--json",
            "--min-ram",
            "9999",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    output = json.loads(capsys.readouterr().out)

    assert code == 1
    assert output["valid"] is False
    assert "ram" in output["checks"]


def test_warning_exit_two(capsys):
    code = main(
        [
            "--json",
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "9999",
            "--skip-optional",
        ]
    )
    output = json.loads(capsys.readouterr().out)

    assert code == 2
    assert output["valid"] is True
    assert output["status"] == "warning"


def test_terraform_external_all_values_are_strings(capsys):
    code = main(
        [
            "--format",
            "terraform-external",
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    output = json.loads(capsys.readouterr().out)

    assert code == 0
    assert output["valid"] == "true"
    assert all(isinstance(value, str) for value in output.values())


def test_save_report(tmp_path, capsys):
    destination = tmp_path / "report.json"
    code = main(
        [
            "--json",
            "--save",
            str(destination),
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    capsys.readouterr()

    assert code == 0
    data = json.loads(destination.read_text(encoding="utf-8"))
    assert data["schema_version"] == "2.0"
    assert data["valid"] is True


def test_human_output(capsys):
    code = main(
        [
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
            "--no-color",
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    assert "Validador de Pré-Instalação" in output
    assert "Válido: SIM" in output


def test_baremetal_mode(capsys):
    code = main(
        [
            "--mode",
            "baremetal",
            "--json",
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
        ]
    )
    output = json.loads(capsys.readouterr().out)

    assert code == 0
    assert output["mode"] == "baremetal"
    assert "os" not in output["checks"]
    assert "python" not in output["checks"]


def test_quiet_suppresses_human_output(capsys):
    code = main(
        [
            "--quiet",
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    assert code == 0
    assert capsys.readouterr().out == ""


def test_python_dash_m_validator():
    result = subprocess.run(
        [sys.executable, "-m", "validator", "--version"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "2.0.0" in result.stdout


def test_save_error_returns_one(tmp_path, capsys):
    # A directory used as a file path must fail cleanly.
    destination = tmp_path / "dir"
    destination.mkdir()
    code = main(
        [
            "--json",
            "--save",
            str(destination),
            "--min-ram",
            "0",
            "--min-disk",
            "0",
            "--min-cpu",
            "0",
            "--skip-optional",
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert "Erro ao salvar relatório" in captured.err
