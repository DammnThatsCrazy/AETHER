"""Make the account readers of the Python SDK importable.

The API image holds the ``aether_agentic`` package beside the backend. A source checkout
keeps it under ``packages/sdk/python``, so its directory is added once, after every other path.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

if importlib.util.find_spec("aether_agentic") is None:
    sys.path.append(str(Path(__file__).resolve().parents[4] / "packages" / "sdk" / "python"))
