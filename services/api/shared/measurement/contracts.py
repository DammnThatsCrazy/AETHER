"""Pydantic contracts for the Measurement Integrity Plane.

:class:`MeasurementResult` is the single wire/persistence shape every metric
produces. Its model validator hard-enforces the plane's core invariant, so an
invalid ``(value, value_state)`` pair can never be constructed — not from a
calculator, not from a repository row, not from an API payload.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from shared.measurement.registry import get_definition
from shared.measurement.validators import MeasurementValidationError, validate_value
from shared.measurement.value_states import ValueState, requires_value


def _utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string."""

    return datetime.now(timezone.utc).isoformat()


class Uncertainty(BaseModel):
    """A quantified uncertainty band attached to a measurement value."""

    method: str
    point: Optional[float] = None
    lower: Optional[float] = None
    upper: Optional[float] = None
    confidence_level: float = 0.95


class MeasurementResult(BaseModel):
    """A single measured metric, self-describing about its own trustworthiness."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    tenant_id: str
    metric_name: str
    metric_version: str
    context_hash: str
    value: Optional[float] = None
    value_state: ValueState
    unit: str = "count"
    lineage: dict = Field(default_factory=dict)
    sufficiency: dict = Field(default_factory=dict)
    uncertainty: Optional[Uncertainty] = None
    computed_at: str = Field(default_factory=_utc_now_iso)
    superseded_by: Optional[str] = None

    @field_validator("value", mode="before")
    @classmethod
    def _numeric_only(cls, value):
        if value is not None and type(value) not in (int, float):
            raise MeasurementValidationError("measurement must be a number")
        return value

    @model_validator(mode="after")
    def _enforce_value_invariant(self) -> "MeasurementResult":
        """Enforce the registered definition and reject contradictory evidence."""
        if not all(s.strip() for s in (self.tenant_id, self.context_hash, self.metric_name,
                                       self.metric_version, self.unit)):
            raise MeasurementValidationError("measurement identity and unit are required")
        definition = get_definition(self.metric_name)
        if definition and (definition.version != self.metric_version or definition.unit != self.unit):
            raise MeasurementValidationError("measurement version or unit differs from the registry")
        validate_value(self.value, self.value_state, unit=self.unit,
                       lower=definition.lower if definition else None,
                       upper=definition.upper if definition else None)
        if requires_value(self.value_state):
            if self.sufficiency.get("met") is False:
                raise MeasurementValidationError("measurement has insufficient evidence")
            size = self.sufficiency.get("sample_size")
            if size is not None and (type(size) is not int or size < (definition.min_sample if definition else 1)):
                raise MeasurementValidationError("sample does not meet the declared minimum")
        band = self.uncertainty
        if band is not None:
            if self.value is None or not band.method.strip() or not 0 < band.confidence_level < 1:
                raise MeasurementValidationError("invalid uncertainty basis")
            if band.point is not None and band.point != self.value:
                raise MeasurementValidationError("uncertainty point disagrees with measurement")
            for edge in (band.lower, band.upper):
                if edge is not None:
                    validate_value(edge, self.value_state,
                                   lower=definition.lower if definition else None,
                                   upper=definition.upper if definition else None)
            if ((band.lower is not None and band.lower > self.value)
                    or (band.upper is not None and band.upper < self.value)):
                raise MeasurementValidationError("interval excludes the measurement")
        return self
