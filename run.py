#!/usr/bin/env python3
"""Convenience launcher: `python3 run.py "SELECT ..."`.

Adds src/ to the import path so the project runs straight from a clone
with no install step. Without arguments it opens an interactive shell.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from tinysql.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
