#!/usr/bin/env python3
"""Thin launcher so the skill can run `python3 <skill_dir>/scripts/sd.py <command>`
from any working directory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stockdaily.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
