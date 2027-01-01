"""Pydantic mirrors of the canonical AI execution contracts.

Source of truth: ``packages/shared/ai-execution.ts`` (schema version
``ai.execution.v1``). Records carry identity, usage, model, provider, cost,
latency, quality, and outcome correlation — NEVER raw prompt or completion
content. Payloads carrying prompt/completion-shaped fields are rejected at
validation time.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from shared.temporal.instant import parse_instant_strict

AI_EXECUTION_SCHEMA_VERSION = "ai.execution.v1"

CostBasis = Literal["billed", "provider_reported", "calculated", "estimated", "unknown"]
COST_BASES: tuple[str, ...] = ("billed", "provider_reported", "calculated", "estimated", "unknown")

AIInvocationStatus = Literal["succeeded", "failed", "cancelled", "timeout"]
AI_INVOCATION_STATUSES: tuple[str, ...] = ("succeeded", "failed", "cancelled", "timeout")
# Where a model call actually ran. Unknown stays unknown: never defaulted.
ComputeSite = Literal["device", "edge", "cloud", "unknown"]
COMPUTE_SITES: tuple[str, ...] = ("device", "edge", "cloud", "unknown")

AIDataQualityStatus = Literal["complete", "partial", "estimated", "suspect"]
AI_DATA_QUALITY_STATUSES: tuple[str, ...] = ("complete", "partial", "estimated", "suspect")

# Field names that indicate raw prompt/completion content. Any payload that
# carries one of these keys — at any nesting depth — is rejected outright.
BANNED_CONTENT_KEYS: frozenset[str] = frozenset({
    "prompt_text",
    "completion_text",
    "prompt",
    "completion",
    "messages",
    "chain_of_thought",
})

# The ten priced usage dimensions of an invocation.
USAGE_DIMENSIONS: tuple[str, ...] = (
    "input_tokens",
    "output_tokens",
    "cached_input_tokens",
    "reasoning_tokens",
    "embedding_tokens",
    "image_units",
    "audio_seconds",
    "video_seconds",
    "tool_call_count",
    "retrieval_count",
)

_MAX_FREE_TEXT = 256
FileDigest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


def _serialize_money(value: Optional[Decimal]) -> Optional[float]:
    """Serialize Decimal money as float on the wire (backward compat).

    In-memory values stay ``Decimal`` for exact arithmetic; JSON output keeps
    the historical number shape that callers/stores already depend on. A
    genuinely unknown cost stays ``None`` — never coerced to 0.
    """
    return None if value is None else float(value)


def _scan_banned_keys(value: Any, path: str = "") -> None:
    """Recursively reject prompt/completion-content field names anywhere in a payload."""
    if isinstance(value, dict):
        for key, nested in value.items():
            key_str = str(key)
            if key_str.lower() in BANNED_CONTENT_KEYS:
                raise ValueError(
                    f"payload contains forbidden prompt/completion content field "
                    f"{key_str!r} at {path or '<root>'}"
                )
            _scan_banned_keys(nested, f"{path}.{key_str}" if path else key_str)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _scan_banned_keys(item, f"{path}[{index}]")


class AIInvocationProvenance(BaseModel):
    """Emitting source + replay identity of an observed invocation."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    provider_request_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    raw_event_hash: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    schema_version: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)


class AIInvocationObserved(BaseModel):
    """Canonical ``ai_invocation_observed`` event payload (ai.execution.v1)."""

    model_config = ConfigDict(extra="forbid")

    invocation_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    observed_at: str = Field(min_length=1)

    trace_id: Optional[str] = None
    workflow_run_id: Optional[str] = None
    task_id: Optional[str] = None
    action_id: Optional[str] = None
    recommendation_id: Optional[str] = None
    suggestion_id: Optional[str] = None
    outcome_id: Optional[str] = None
    entity_id: Optional[str] = None
    agent_id: Optional[str] = None
    campaign_id: Optional[str] = None

    task_type: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    use_case: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    business_unit: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    environment: Optional[Literal["development", "staging", "production"]] = None

    provider: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    model: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    model_version: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    deployment_id: Optional[str] = None
    region: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # Per-attempt context (Workstream E). ``model``/``model_version`` are what
    # served the call; ``requested_model`` is the alias that was asked for.
    requested_model: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    compute_site: Optional[ComputeSite] = None
    executing_installation_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    request_installation_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    retry_of_invocation_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    routing_reason: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # What the provider's own answer said. ``model_evidence`` is ``requested`` when the answer named
    # no model: ``model`` then only repeats the name that was asked for.
    model_evidence: Optional[Literal["provider_response", "requested"]] = None
    wire_protocol: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    endpoint: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    provider_response_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    finish_reason: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # The file a local engine loaded, by its digest. A name alone never proves which file ran.
    artifact_digest: Optional[FileDigest] = None
    artifact_format: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    quantization: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    adapter_digests: Optional[list[FileDigest]] = Field(default=None, max_length=8)
    artifact_loaded_at: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    prompt_id: Optional[str] = None
    prompt_version: Optional[str] = None
    prompt_hash: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    configuration_hash: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    input_tokens: Optional[float] = Field(default=None, ge=0)
    output_tokens: Optional[float] = Field(default=None, ge=0)
    cached_input_tokens: Optional[float] = Field(default=None, ge=0)
    reasoning_tokens: Optional[float] = Field(default=None, ge=0)
    embedding_tokens: Optional[float] = Field(default=None, ge=0)
    image_units: Optional[float] = Field(default=None, ge=0)
    audio_seconds: Optional[float] = Field(default=None, ge=0)
    video_seconds: Optional[float] = Field(default=None, ge=0)
    tool_call_count: Optional[float] = Field(default=None, ge=0)
    retrieval_count: Optional[float] = Field(default=None, ge=0)

    latency_ms: Optional[float] = Field(default=None, ge=0)
    time_to_first_token_ms: Optional[float] = Field(default=None, ge=0)
    retry_count: Optional[int] = Field(default=None, ge=0)

    status: AIInvocationStatus
    error_code: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # Money is Decimal (program sec19): float/str inputs still validate, but the
    # in-memory values are exact Decimals. JSON output keeps the historical
    # float shape via _serialize_money (when_used="json").
    estimated_cost: Optional[Decimal] = Field(default=None, ge=0)
    actual_cost: Optional[Decimal] = Field(default=None, ge=0)
    billed_cost: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = Field(min_length=1, max_length=16)
    pricing_version: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    customer_managed_key: Optional[bool] = None

    quality_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    evaluation_id: Optional[str] = None
    human_reviewed: Optional[bool] = None
    human_corrected: Optional[bool] = None

    contains_prompt_content: bool = False
    contains_completion_content: bool = False
    data_classification: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    provenance: AIInvocationProvenance

    @model_validator(mode="before")
    @classmethod
    def _reject_prompt_content_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            _scan_banned_keys(data)
        return data

    @field_validator("task_type", "provider", "model", "tenant_id", "invocation_id")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("must be a non-empty string")
        return value

    @field_serializer("estimated_cost", "actual_cost", "billed_cost", when_used="json")
    def _serialize_cost_fields(self, value: Optional[Decimal]) -> Optional[float]:
        return _serialize_money(value)

    def usage_present(self) -> bool:
        """True when at least one of the ten usage dimensions was reported."""
        return any(getattr(self, dim) is not None for dim in USAGE_DIMENSIONS)


class AIInvocationClientObserved(BaseModel):
    """A client app's own report of a model call (``ai.client.v1``).

    Sent by a phone or browser app with a public credential. It is a client
    declaration: the server resolves the tenant (from the envelope) and the
    installation (from the registry), and it never becomes a canonical
    ``ai_invocation_observed`` fact. No prompt or output content is accepted.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["ai.client.v1"]
    invocation_id: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    tenant_id: str = Field(min_length=1)
    installation_id: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    observed_at: str = Field(min_length=1)

    workflow_run_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    task_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    action_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    agent_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    retry_of_invocation_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    requested_model: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    provider: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    model: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    model_version: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    compute_site: Optional[ComputeSite] = None
    routing_reason: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # What the provider's own answer said. ``model_evidence`` is ``requested`` when the answer named
    # no model: ``model`` then only repeats the name that was asked for.
    model_evidence: Optional[Literal["provider_response", "requested"]] = None
    wire_protocol: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    endpoint: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    provider_response_id: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    finish_reason: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    # The file a local engine loaded, by its digest. A name alone never proves which file ran.
    artifact_digest: Optional[FileDigest] = None
    artifact_format: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    quantization: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    adapter_digests: Optional[list[FileDigest]] = Field(default=None, max_length=8)
    artifact_loaded_at: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    status: AIInvocationStatus
    error_code: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    latency_ms: Optional[float] = Field(default=None, ge=0)
    time_to_first_token_ms: Optional[float] = Field(default=None, ge=0)
    input_tokens: Optional[float] = Field(default=None, ge=0)
    output_tokens: Optional[float] = Field(default=None, ge=0)
    estimated_cost: Optional[Decimal] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, max_length=16)

    sdk_version: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    app_version: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)

    @model_validator(mode="before")
    @classmethod
    def _reject_prompt_content_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            _scan_banned_keys(data)
        return data

    @field_validator("observed_at")
    @classmethod
    def _exact_instant(cls, value: str) -> str:
        """A time without an offset, or that is not a time, would never match a window again."""
        parse_instant_strict(value)
        return value

    @field_serializer("estimated_cost", when_used="json")
    def _serialize_cost(self, value: Optional[Decimal]) -> Optional[float]:
        return _serialize_money(value)


class AIExecutionFact(AIInvocationObserved):
    """Silver projection ``ai_execution_facts`` — one row per (tenant, invocation).

    ``selected_cost`` is chosen by the hierarchy billed → provider_reported →
    calculated → estimated → unknown. Unknown cost stays ``None`` — it never
    silently becomes zero.
    """

    selected_cost: Optional[Decimal] = None
    cost_basis: CostBasis
    received_at: str
    computed_at: str
    data_quality_status: AIDataQualityStatus

    @field_serializer("selected_cost", when_used="json")
    def _serialize_selected_cost(self, value: Optional[Decimal]) -> Optional[float]:
        return _serialize_money(value)


class AIPriceCardRates(BaseModel):
    """Rates for the ten priced usage dimensions. All rates are non-negative."""

    model_config = ConfigDict(extra="forbid")

    input_tokens_per_1k: Optional[float] = Field(default=None, ge=0)
    output_tokens_per_1k: Optional[float] = Field(default=None, ge=0)
    cached_input_tokens_per_1k: Optional[float] = Field(default=None, ge=0)
    reasoning_tokens_per_1k: Optional[float] = Field(default=None, ge=0)
    embedding_tokens_per_1k: Optional[float] = Field(default=None, ge=0)
    image_unit: Optional[float] = Field(default=None, ge=0)
    audio_second: Optional[float] = Field(default=None, ge=0)
    video_second: Optional[float] = Field(default=None, ge=0)
    tool_call: Optional[float] = Field(default=None, ge=0)
    retrieval: Optional[float] = Field(default=None, ge=0)


class AIPriceCard(BaseModel):
    """Effective-dated price card for provider/model/region/service tier."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    provider: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    model: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    region: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    service_tier: Optional[str] = Field(default=None, max_length=_MAX_FREE_TEXT)
    currency: str = Field(min_length=1, max_length=16)
    pricing_version: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    rates: AIPriceCardRates
    effective_from: str = Field(min_length=1)
    effective_to: Optional[str] = None
    source: str = Field(min_length=1, max_length=_MAX_FREE_TEXT)
    created_at: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_effective_window(self) -> "AIPriceCard":
        if self.effective_to is not None and not (self.effective_from < self.effective_to):
            raise ValueError("effective_from must be strictly before effective_to")
        return self


class AIWorkflowEconomics(BaseModel):
    """Workflow-level economics aggregated by (tenant_id, workflow_run_id).

    Workflow IDs are never fabricated — invocations without a workflow_run_id
    are excluded from workflow aggregation.
    """

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(min_length=1)
    workflow_run_id: str = Field(min_length=1)

    total_invocations: int = Field(ge=0)
    successful_invocations: int = Field(ge=0)
    failed_invocations: int = Field(ge=0)
    total_retries: int = Field(ge=0)
    total_latency_ms: float = Field(ge=0)

    total_model_cost: Optional[Decimal] = None
    tool_cost: Optional[Decimal] = None
    retrieval_cost: Optional[Decimal] = None
    fully_loaded_cost: Optional[Decimal] = None
    currency: str
    cost_coverage: float = Field(ge=0.0, le=1.0)

    quality_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    human_reviewed: bool = False
    human_corrected: bool = False
    technical_success: bool = False

    qualified_outcome_count: int = Field(ge=0)
    attributed_value: Optional[Decimal] = None

    @field_serializer(
        "total_model_cost", "tool_cost", "retrieval_cost",
        "fully_loaded_cost", "attributed_value", when_used="json",
    )
    def _serialize_workflow_money(self, value: Optional[Decimal]) -> Optional[float]:
        return _serialize_money(value)

    first_observed_at: str
    last_observed_at: str
    computed_at: str


AI_EFFICIENCY_DETECTORS: tuple[str, ...] = (
    "retry_waste",
    "model_overqualification",
    "deterministic_replacement_candidate",
    "cache_opportunity",
    "failed_workflow_concentration",
)

AI_OUTCOME_EFFICIENCY_FAMILY = "ai_outcome_efficiency"
