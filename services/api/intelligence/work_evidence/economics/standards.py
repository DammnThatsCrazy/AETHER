"""What each public protocol, standard or provider record can and cannot establish.

An engineering reference, read from ``packages/shared/contracts/agent-evidence-standards.json``
by the API and the web app. It describes what a record shows. It does not rate
a product, and a listing is no sign of support or adoption.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_CONTRACT = Path(__file__).resolve().parents[5] / "packages" / "shared" / "contracts" / "agent-evidence-standards.json"


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    """The whole catalog: layers, traps and entries."""
    return json.loads(_CONTRACT.read_text(encoding="utf-8"))


__all__ = ["catalog"]
