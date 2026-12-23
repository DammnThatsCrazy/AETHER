"""Assurance level and blocker derivation for control-catalog controls.

One rule shared by the readiness view (``scripts/compliance/readiness.py``) and
the governance validator (``scripts/validate_governance_domains.py``). Levels
come from the seven assurance dimensions in ``config/governance_domains.yaml``;
nothing stores a level by hand.

  A0  design missing
  A1  designed, but not implemented and wired
  A2  implemented and integrated
  A3  A2, enforced, and verified in CI or live (invalid evidence caps it at A2)
  A4  A3, design reviewed, evidence current, internally reviewed
  A5  formal external assessment: never derivable from inside the repository
"""
from __future__ import annotations

from typing import Any

DIMENSIONS = (
    "design", "implementation", "integration", "enforcement",
    "verification", "evidence", "assessment",
)


def assurance_level(control: dict[str, Any]) -> str:
    a = control.get("assurance") or {}
    if a.get("design", "missing") == "missing":
        return "A0"
    if a.get("implementation") != "implemented" or a.get("integration") != "integrated":
        return "A1"
    if a.get("enforcement") != "enforced" or a.get("verification") not in ("ci", "live"):
        return "A2"
    if a.get("evidence") == "invalid":
        # The verification ran and failed: the control is not verified.
        return "A2"
    if (
        a.get("design") == "reviewed"
        and a.get("evidence") == "current"
        and a.get("assessment") == "internally_reviewed"
    ):
        return "A4"
    return "A3"


def blocks_aggregate(control: dict[str, Any]) -> bool:
    """The aggregation rule: a P0 control with no current evidence blocks."""
    a = control.get("assurance") or {}
    return control.get("failure_severity") == "P0" and a.get("evidence") != "current"
