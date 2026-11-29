# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the standalone validator binary.

Build from the repository root:

    python -m PyInstaller packaging/validate_preinstall.spec \
        --distpath dist --workpath build/pyinstaller --noconfirm

The resulting binary is a single executable that runs in bare-metal mode by
default (see ``validate_preinstall.py``).
"""

import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "validate_preinstall.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "pytest",
        "pydoc",
        "doctest",
        "pdb",
        "setuptools",
        "pip",
        "wheel",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="validate-preinstall",
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
