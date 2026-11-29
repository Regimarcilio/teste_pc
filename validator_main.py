#!/usr/bin/env python3
"""Convenience entry point for source checkouts (host mode)."""

from __future__ import annotations

from validator.cli import main

if __name__ == "__main__":
    raise SystemExit(main(default_mode="host"))
