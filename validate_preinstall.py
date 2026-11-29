#!/usr/bin/env python3
"""Entry point for the standalone bare-metal executable.

The PyInstaller build uses this script.  It defaults to bare-metal mode because
the binary is meant to run from a rescue environment/USB before an OS exists.
"""

from __future__ import annotations

from validator.cli import main

if __name__ == "__main__":
    raise SystemExit(main(default_mode="baremetal"))
