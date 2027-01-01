"""The canonical semantic fact (Semantic Spine 1 / U4).

Every fact Aether records, whatever its source, has one shape: an **actor**
performed an **action** on an **object**, optionally with a **value**, at a
**time** (valid time ``occurred_at`` and knowledge time ``observed_at``), in a
**context**, with **provenance** back to the exact source record.

Vocabularies (entity kinds, actor kinds, actions, source types, fields) are
generated from ``packages/shared/contracts/semantic-core-registry.json``; the
TypeScript twin is ``packages/shared/semantic-core.ts``.

Facts describe meaning only. They do not grant rights, resolve identity or
write the graph: those stay with the Rights Authority, the identity resolver
and ``GraphMutationGateway``.

Also here:

* :class:`SemanticEntityRef` — the converged entity reference. The three legacy
  ``EntityRef`` models (operational intelligence, stablecoin, targeting) all
  carry ``kind``/``id``/``label``; :func:`entity_ref_from` converts any of them
  through :data:`LEGACY_ENTITY_KIND_MAP`.
* :class:`ProjectionStamp` — what a derived projection was computed from
  (projector, version, registry version, input facts and watermark), so two
  projections can be compared and a stale one detected.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from shared.semantic.generated_registry import (
    SEMANTIC_ACTIONS,
    SEMANTIC_ACTOR_KINDS,
    SEMANTIC_CORE_CONTRACT_VERSION,
    SEMANTIC_ENTITY_KINDS,
    SEMANTIC_SOURCE_TYPES,
)

_ID_MAX = 512


class _SemanticModel(BaseModel):
    """camelCase on the wire (matches the TS twin), snake_case in Python."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, alias_generator=to_camel, populate_by_name=True
    )

    def wire(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


def _clean_id(value: str, name: str) -> str:
    text = value.strip()
    if not text or len(text) > _ID_MAX or any(ord(char) < 32 for char in text):
        raise ValueError(f"{name} must be non-empty text without control characters")
    return text


def _utc(value: Any, name: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware timestamp")
    return value.astimezone(timezone.utc)


class SemanticEntityRef(_SemanticModel):
    kind: str
    id: str
    label: Optional[str] = Field(default=None, max_length=256)

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        if value not in SEMANTIC_ENTITY_KINDS:
            raise ValueError(f"unknown entity kind {value!r}")
        return value

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _clean_id(value, "id")


class SemanticActor(_SemanticModel):
    kind: str
    ref: Optional[SemanticEntityRef] = None
    on_behalf_of: Optional[SemanticEntityRef] = None

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        if value not in SEMANTIC_ACTOR_KINDS:
            raise ValueError(f"unknown actor kind {value!r}")
        return value


class SemanticValue(_SemanticModel):
    amount: str
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value: Any) -> str:
        if isinstance(value, bool):
            raise ValueError("amount must be a number")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("amount must be a number") from exc
        if not number.is_finite():
            raise ValueError("amount must be finite")
        return format(number.normalize(), "f")

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str) -> str:
        if not value.isalpha():
            raise ValueError("currency must be an ISO-4217 code")
        return value.upper()


class SemanticTime(_SemanticModel):
    occurred_at: datetime
    observed_at: datetime

    @field_validator("occurred_at", "observed_at", mode="before")
    @classmethod
    def _instant(cls, value: Any, info: Any) -> datetime:
        return _utc(value, info.field_name)


class SemanticProvenance(_SemanticModel):
    source_type: str
    source_record_id: str
    source_event_type: str
    provider: Optional[str] = None
    account_id: Optional[str] = None
    #: The way back: connection or collector, Bronze event, source revision and the
    #: rights source that governed admission. Facts stored before these existed omit them.
    connection_id: Optional[str] = None
    event_id: Optional[str] = None
    revision: Optional[str] = None
    rights_source: Optional[str] = None

    @field_validator("source_type")
    @classmethod
    def _source(cls, value: str) -> str:
        if value not in SEMANTIC_SOURCE_TYPES:
            raise ValueError(f"unknown source type {value!r}")
        return value

    @field_validator("source_record_id", "source_event_type")
    @classmethod
    def _ids(cls, value: str, info: Any) -> str:
        return _clean_id(value, info.field_name)


class SemanticFact(_SemanticModel):
    fact_id: str
    tenant_id: str
    action: str
    binding: Literal["registry", "derived", "fallback"]
    actor: SemanticActor
    object: SemanticEntityRef
    value: Optional[SemanticValue] = None
    time: SemanticTime
    context: dict[str, str] = Field(default_factory=dict)
    provenance: SemanticProvenance
    registry_version: str = SEMANTIC_CORE_CONTRACT_VERSION

    @field_validator("action")
    @classmethod
    def _action(cls, value: str) -> str:
        if value not in SEMANTIC_ACTIONS:
            raise ValueError(f"unknown action {value!r}")
        return value

    @field_validator("tenant_id", "fact_id")
    @classmethod
    def _ids(cls, value: str, info: Any) -> str:
        return _clean_id(value, info.field_name)


def fact_id_for(tenant_id: str, source_type: str, source_record_id: str, source_event_type: str) -> str:
    """Deterministic fact id: replaying the same source record yields the same id."""
    digest = hashlib.sha256(
        "\x1f".join((tenant_id, source_type, source_record_id, source_event_type)).encode()
    ).hexdigest()
    return f"fact_{digest[:32]}"


#: Legacy ``EntityRef.kind`` values → semantic entity kind. ``None`` means the
#: legacy kind has no semantic equivalent yet (an operational record, not a
#: fact subject); :func:`entity_ref_from` refuses those rather than guessing.
LEGACY_ENTITY_KIND_MAP: dict[str, Optional[str]] = {
    "tenant": "organization",
    "org": "organization",
    "organization": "organization",
    "user": "person",
    "person": "person",
    "customer": "person",
    "anonymous": "anonymous_visitor",
    "session": "session",
    "device": "device",
    "application": None,
    "resource": None,
    "approval": None,
    "entitlement": "entitlement",
    "payment": "payment",
    "payment_intent": "payment",
    "invoice": "invoice",
    "subscription": "subscription",
    "plan": None,
    "wallet": "wallet",
    "contract": None,
    "chain": None,
    "token": None,
    "protocol": None,
    "agent": "agent",
    "service": "service",
    "settlement_event": "transaction",
    "economic_resource": None,
    "facilitator": "service",
    "agent_economic_identity": "agent",
    "agent_profile360": "agent",
    "campaign": "campaign",
    "product": "product",
    "offer": "offer",
    "order": "order",
}


def entity_ref_from(ref: Any) -> SemanticEntityRef:
    """Converge a legacy ``EntityRef`` (any of the three models) or a dict."""
    if isinstance(ref, SemanticEntityRef):
        return ref
    if isinstance(ref, BaseModel):
        ref = ref.model_dump()
    if not isinstance(ref, dict):
        raise TypeError("entity ref must be a model or a mapping")
    kind = str(ref.get("kind") or "")
    if kind in SEMANTIC_ENTITY_KINDS:
        mapped: Optional[str] = kind
    else:
        mapped = LEGACY_ENTITY_KIND_MAP.get(kind)
    if mapped is None:
        raise ValueError(f"entity kind {kind!r} has no semantic equivalent")
    return SemanticEntityRef(kind=mapped, id=str(ref.get("id") or ""), label=ref.get("label"))


class ProjectionStamp(_SemanticModel):
    """What a derived projection was computed from."""

    projection_id: str
    projector_version: str
    registry_version: str = SEMANTIC_CORE_CONTRACT_VERSION
    computed_at: datetime
    input_fact_count: int = Field(ge=0)
    input_fact_digest: str
    input_watermark: Optional[datetime] = None

    @field_validator("computed_at", mode="before")
    @classmethod
    def _computed(cls, value: Any) -> datetime:
        return _utc(value, "computed_at")


def stamp_projection(
    projection_id: str,
    projector_version: str,
    facts: Iterable[SemanticFact],
    *,
    computed_at: datetime,
) -> ProjectionStamp:
    """Stamp a projection with its inputs; order of ``facts`` does not matter."""
    facts = list(facts)
    ids = sorted({fact.fact_id for fact in facts})
    digest = hashlib.sha256("\n".join(ids).encode()).hexdigest()
    watermark = max((fact.time.observed_at for fact in facts), default=None)
    return ProjectionStamp(
        projection_id=_clean_id(projection_id, "projection_id"),
        projector_version=_clean_id(projector_version, "projector_version"),
        computed_at=computed_at,
        input_fact_count=len(ids),
        input_fact_digest=f"sha256:{digest}",
        input_watermark=watermark,
    )


__all__ = [
    "LEGACY_ENTITY_KIND_MAP",
    "ProjectionStamp",
    "SemanticActor",
    "SemanticEntityRef",
    "SemanticFact",
    "SemanticProvenance",
    "SemanticTime",
    "SemanticValue",
    "entity_ref_from",
    "fact_id_for",
    "stamp_projection",
]
