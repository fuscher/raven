"""RAVEN desktop reference prototype."""

import sys
from pathlib import Path

__version__ = "0.1.0b1"

if getattr(sys, "frozen", False):
    _ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "raven"
else:
    _ROOT = Path(__file__).parent

ASSETS_DIR = _ROOT / "assets"
DATA_DIR = _ROOT / "data"
