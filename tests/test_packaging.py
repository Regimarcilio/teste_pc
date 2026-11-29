"""Packaging assets: spec, recipe and build scripts."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"


def test_pyinstaller_spec_references_entrypoint():
    text = (PACKAGING / "validate_preinstall.spec").read_text(encoding="utf-8")

    assert "validate_preinstall.py" in text
    assert 'name="validate-preinstall"' in text
    assert "console=True" in text


def test_sysrescue_recipe_files_exist():
    recipe = PACKAGING / "sysrescue" / "recipe"
    autorun = recipe / "iso_add" / "autorun" / "autorun0"
    yaml_file = recipe / "iso_add" / "sysrescue.d" / "500-validator.yaml"

    assert autorun.is_file()
    assert os.access(autorun, os.X_OK)
    assert yaml_file.is_file()
    assert "ar_nowait" in yaml_file.read_text(encoding="utf-8")


def test_autorun_verifies_checksum_before_running():
    text = (PACKAGING / "sysrescue" / "recipe" / "iso_add" / "autorun" / "autorun0").read_text(
        encoding="utf-8"
    )

    assert "sha256sum -c" in text
    assert "--mode baremetal" in text
    assert "poweroff -f" in text


def test_autorun_has_no_bashisms():
    script = PACKAGING / "sysrescue" / "recipe" / "iso_add" / "autorun" / "autorun0"
    result = subprocess.run(
        ["sh", "-n", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_build_iso_pins_official_checksums():
    text = (ROOT / "scripts" / "build_iso.sh").read_text(encoding="utf-8")
    hashes = re.findall(r"\b[0-9a-f]{64}\b", text)

    assert len(hashes) >= 2
    assert "systemrescue" in text
    assert "sha256sum" in text


def test_docker_image_has_iso_tools():
    text = (PACKAGING / "iso" / "Dockerfile").read_text(encoding="utf-8")

    assert "xorriso" in text
    assert "squashfs-tools" in text


@pytest.mark.parametrize("script", ["build_release.sh", "build_iso.sh"])
def test_build_scripts_help(script):
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / script), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "Uso:" in result.stdout


def test_build_iso_refuses_without_tools(tmp_path):
    """Without xorriso the script must fail early with a clear message."""

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("dirname", "sha256sum", "curl"):
        target = shutil.which(tool)
        if target:
            (bin_dir / tool).symlink_to(target)

    env = os.environ.copy()
    env["PATH"] = str(bin_dir)
    result = subprocess.run(
        ["/bin/bash", str(ROOT / "scripts" / "build_iso.sh"), "--skip-build"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 1
    assert "xorriso não encontrado" in result.stderr
