"""Versioned origin records (schema "1").

Five record kinds describe one agent action end to end, each with its own
evidence: who started it (initiation), how it ran and delegated (run), which
model produced it (model_invocation), how it entered an application
(application_entry: each attempt is its own record) and what it changed
(effect). Records link by explicit ``parent_refs``; nothing is joined by IP,
timing or a shared bearer alone.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_serializer

ORIGIN_SCHEMA_VERSION = "1"
ORIGIN_KINDS: tuple[str, ...] = ("initiation", "run", "model_invocation", "application_entry", "effect")
PARENT_RELATIONS: tuple[str, ...] = ("initiated_by", "child_of", "invoked_in", "entered_from", "effect_of")

RecordId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=256)]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ParentRef(_Model):
    relation: Literal["initiated_by", "child_of", "invoked_in", "entered_from", "effect_of"]
    ref: RecordId


class _Record(_Model):
    origin_schema_version: Literal["1"] = ORIGIN_SCHEMA_VERSION
    record_id: RecordId
    occurred_at: datetime
    parent_refs: tuple[ParentRef, ...] = Field(default=(), max_length=16)
    task_token: Optional[Annotated[str, Field(max_length=256)]] = None

    @field_validator("occurred_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware")
        return value


class InitiationRecord(_Record):
    kind: Literal["initiation"]
    issuer: Text
    producer: Text
    trigger_kind: Literal["human", "schedule", "event", "agent"]
    application_id: Optional[Text] = None
    workspace: Optional[Text] = None
    surface: Optional[Text] = None
    session: Optional[Text] = None
    turn: Optional[Text] = None
    effective_at: Optional[datetime] = None
    account_mapping_ref: Optional[RecordId] = None
    #: The issuer's subject for the human (for example an OAuth ``sub``). An
    #: account mapping binds a person only when issuer and subject both match.
    external_subject: Optional[Text] = None
    claimed_user: Optional[Text] = None
    evidence_ref: Optional[Text] = None


class RunRecord(_Record):
    kind: Literal["run"]
    root_task: Text
    run_id: Text
    parent_task: Optional[Text] = None
    child_task: Optional[Text] = None
    child_ref: Optional[Annotated[str, Field(max_length=64)]] = None
    instance_id: Optional[Text] = None
    agent: Optional[Text] = None
    role: Optional[Text] = None
    grant_ref: Optional[Text] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    team_interval: Optional[Text] = None
    cancellation: Optional[Text] = None
    handoff: Optional[Text] = None


_LATER_FIELDS = frozenset({"provider", "wire_protocol", "endpoint", "provider_response_id", "finish_reason"})


class ModelInvocationRecord(_Record):
    kind: Literal["model_invocation"]
    action_id: Text
    invocation_id: Text
    requested_model: Optional[Text] = None
    served_model: Optional[Text] = None
    revision: Optional[Text] = None
    runtime: Optional[Text] = None
    failover: tuple[Text, ...] = Field(default=(), max_length=8)
    retries: int = Field(default=0, ge=0, le=100)
    #: Who runs the endpoint, the interface spoken to it, and what its own answer said.
    provider: Optional[Text] = None
    wire_protocol: Optional[Text] = None
    endpoint: Optional[Text] = None
    provider_response_id: Optional[Text] = None
    finish_reason: Optional[Text] = None

    @model_serializer(mode="wrap")
    def _as_sent(self, handler):
        """Leave the later fields out when they were not sent: a record from an older client then
        keeps its digest, so sending it again is still the same record."""
        body = handler(self)
        return {name: value for name, value in body.items() if value is not None or name not in _LATER_FIELDS}


class ApplicationEntryRecord(_Record):
    kind: Literal["application_entry"]
    destination: Text
    protocol: Annotated[str, Field(min_length=1, max_length=32)]
    request_id: Text
    status: Literal["accepted", "rejected", "timed_out", "retried"]
    authenticated_caller: Optional[Text] = None
    span_id: Optional[Text] = None
    task_ref: Optional[Text] = None
    capability: Optional[Text] = None
    receipt: Optional[Annotated[str, Field(max_length=1024)]] = None
    attempt: int = Field(default=1, ge=1, le=100)


class EffectRecord(_Record):
    kind: Literal["effect"]
    resource_namespace: Text
    object_id: Text
    result: Text
    revision: Optional[Text] = None
    operation_id: Optional[Text] = None
    independent_source: bool = False
    receipt_id: Optional[Annotated[str, Field(max_length=64)]] = None


OriginRecordIn = Annotated[
    Union[InitiationRecord, RunRecord, ModelInvocationRecord, ApplicationEntryRecord, EffectRecord],
    Field(discriminator="kind"),
]

_ADAPTER: TypeAdapter = TypeAdapter(OriginRecordIn)


def parse_origin_record(body: object):
    """Validate one origin record body; raises ``pydantic.ValidationError``."""
    return _ADAPTER.validate_python(body)


__all__ = [
    "ApplicationEntryRecord", "EffectRecord", "InitiationRecord", "ModelInvocationRecord", "ORIGIN_KINDS",
    "ORIGIN_SCHEMA_VERSION", "OriginRecordIn", "PARENT_RELATIONS", "ParentRef", "RunRecord", "parse_origin_record",
]
