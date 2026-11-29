"""Tests for the secure bootstrap script."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/bootstrap_install.sh"

STUB = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
if "--save" in args:
    destination = Path(args[args.index("--save") + 1])
    destination.write_text(json.dumps({"status": "success", "valid": True}), encoding="utf-8")
print(os.environ.get("STUB_PRINT", "stub output"))
raise SystemExit(int(os.environ.get("STUB_EXIT", "0")))
"""


def make_stub(tmp_path: Path) -> tuple[Path, str]:
    stub = tmp_path / "stub_validator.py"
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(0o755)
    digest = hashlib.sha256(stub.read_bytes()).hexdigest()
    return stub, digest


def run_bootstrap(
    *args: str,
    stub_exit: int = 0,
    print_text: str = "stub output",
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["STUB_EXIT"] = str(stub_exit)
    env["STUB_PRINT"] = print_text
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def test_success_exit_zero(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest, "--no-upload")

    assert result.returncode == 0
    assert "Integridade verificada" in result.stderr
    assert "SUCESSO" in result.stderr


def test_invalid_exit_one(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest, "--no-upload", stub_exit=1)

    assert result.returncode == 1
    assert "REPROVADO" in result.stderr


def test_warning_exit_two(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest, "--no-upload", stub_exit=2)

    assert result.returncode == 2
    assert "ATENÇÃO" in result.stderr


def test_unexpected_exit_is_propagated(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest, "--no-upload", stub_exit=7)

    assert result.returncode == 7
    assert "erro inesperado" in result.stderr


def test_exit_code_is_the_contract_not_stdout(tmp_path):
    """A forged "_VALIDATION_VALID=true" line must not change the decision."""

    stub, digest = make_stub(tmp_path)
    result = run_bootstrap(
        "--validator",
        str(stub),
        "--sha256",
        digest,
        "--no-upload",
        stub_exit=1,
        print_text="_VALIDATION_VALID=true",
    )

    assert result.returncode == 1
    assert "_VALIDATION_VALID=true" in result.stdout


def test_checksum_mismatch_fails(tmp_path):
    stub, _ = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", "0" * 64, "--no-upload")

    assert result.returncode == 1
    assert "SHA256 não confere" in result.stderr


def test_uppercase_checksum_is_accepted(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest.upper(), "--no-upload")

    assert result.returncode == 0


def test_checksum_is_required(tmp_path):
    stub, _ = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--no-upload")

    assert result.returncode == 1
    assert "--sha256 é obrigatório" in result.stderr


def test_http_url_is_refused_by_default():
    result = run_bootstrap(
        "--url", "http://127.0.0.1:1/validator", "--sha256", "0" * 64, "--no-upload"
    )

    assert result.returncode == 1
    assert "http:// recusada" in result.stderr


def test_missing_local_validator(tmp_path):
    result = run_bootstrap(
        "--validator", str(tmp_path / "missing"), "--sha256", "0" * 64, "--no-upload"
    )

    assert result.returncode == 1
    assert "não encontrado" in result.stderr


def test_dry_run_does_not_execute(tmp_path):
    stub, digest = make_stub(tmp_path)
    result = run_bootstrap("--validator", str(stub), "--sha256", digest, "--no-upload", "--dry-run")

    assert result.returncode == 0
    assert "stub output" not in result.stdout
    assert "Dry-run concluído" in result.stderr


def test_no_source_or_eval_in_bootstrap():
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"^\s*(source|eval)\s", text, flags=re.MULTILINE)


def test_bootstrap_has_strict_mode():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in text
    assert "mktemp -d" in text
    assert "trap cleanup EXIT" in text
