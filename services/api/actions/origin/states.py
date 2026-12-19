"""Per-field evidence states for origin attribution.

Every origin field is graded from the evidence of its own hop, at read time.
Nothing about a state is stored, so a new receipt, alias, grant or registry
version changes the answer on the next read.

``confirmed``   a server-side validation method supports the value
``reported``    only the producer's own claim supports it
``candidate``   temporal or infrastructure evidence suggests it
``conflicting`` evidence at this hop disagrees; every value is kept
``unknown``     no evidence
``withheld``    evidence exists but the caller may not see it
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Literal, Optional, Sequence

FIELD_STATES: tuple[str, ...] = ("confirmed", "reported", "candidate", "conflicting", "unknown", "withheld")

# Weakest first: a chain summary is only as strong as its weakest hop.
_WEAKEST_ORDER: tuple[str, ...] = ("withheld", "conflicting", "unknown", "candidate", "reported", "confirmed")
_STRENGTH_RANK = {"candidate": 0, "reported": 1, "confirmed": 2}

Strength = Literal["confirmed", "reported", "candidate"]


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    value: Any
    reporter: str
    validation_method: str
    strength: Strength
    scope: str
    observed_at: Optional[datetime]
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None


@dataclass(frozen=True)
class OriginField:
    value: Any
    state: str
    evidence_ids: tuple[str, ...] = ()
    reporter: Optional[str] = None
    validation_method: Optional[str] = None
    scope: Optional[str] = None
    observed_at: Optional[datetime] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    mapping_version: Optional[int] = None
    conflicting_values: tuple[Any, ...] = field(default=())

    def to_dict(self) -> dict[str, Any]:
        def iso(value: Optional[datetime]) -> Optional[str]:
            return value.isoformat() if value is not None else None

        return {
            "value": self.value,
            "state": self.state,
            "evidence_ids": list(self.evidence_ids),
            "reporter": self.reporter,
            "validation_method": self.validation_method,
            "scope": self.scope,
            "observed_at": iso(self.observed_at),
            "valid_from": iso(self.valid_from),
            "valid_to": iso(self.valid_to),
            "mapping_version": self.mapping_version,
            "conflicting_values": list(self.conflicting_values),
        }


def _in_interval(item: Evidence, at: Optional[datetime]) -> bool:
    if at is None:
        return True
    if item.valid_from is not None and at < item.valid_from:
        return False
    if item.valid_to is not None and at >= item.valid_to:
        return False
    return True


def field_from_evidence(
    evidence: Sequence[Evidence],
    *,
    visible: bool = True,
    mapping_version: Optional[int] = None,
    at: Optional[datetime] = None,
) -> OriginField:
    """Grade one field from its own hop's evidence."""
    live = [e for e in evidence if e.value is not None and _in_interval(e, at)]
    if not live:
        return OriginField(value=None, state="unknown", mapping_version=mapping_version)
    if not visible:
        return OriginField(value=None, state="withheld", mapping_version=mapping_version)
    values: list[Any] = []
    for item in live:
        if item.value not in values:
            values.append(item.value)
    ids = tuple(dict.fromkeys(e.evidence_id for e in live))
    if len(values) > 1:
        return OriginField(value=None, state="conflicting", evidence_ids=ids,
                           mapping_version=mapping_version, conflicting_values=tuple(values))
    best = max(live, key=lambda e: _STRENGTH_RANK[e.strength])
    return OriginField(
        value=values[0], state=best.strength, evidence_ids=ids, reporter=best.reporter,
        validation_method=best.validation_method, scope=best.scope, observed_at=best.observed_at,
        valid_from=best.valid_from, valid_to=best.valid_to, mapping_version=mapping_version,
    )


def weakest(states: Iterable[str]) -> str:
    present = [s for s in states if s in _WEAKEST_ORDER]
    if not present:
        return "unknown"
    return min(present, key=_WEAKEST_ORDER.index)


__all__ = ["FIELD_STATES", "Evidence", "OriginField", "field_from_evidence", "weakest"]
