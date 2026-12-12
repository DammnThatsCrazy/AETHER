"""WO-15 agent communication contract (``packages/shared/contracts/agent-communication-vocabulary.json``).

Agent-to-agent fields on the existing communication observation, the three
rendering layers (source evidence, decoded content, interpretation — never
merged), the structural fingerprint of a payload, and the activity / authority /
coverage triple for every contact. Aether observes; it never blocks or
dispatches. ``opaque`` always carries a reason. Interpretations are labelled
with method, confidence and evidence.

Pure code only; capture, rendering and projections build on it behind
``FEATURE_AGENT_COMMUNICATIONS``.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

CONTRACT_VERSION = "1.0.0"
FEATURE_FLAG = "FEATURE_AGENT_COMMUNICATIONS"
PAYLOAD_PERMISSION = "agent_payload"
METADATA_PERMISSION = "agent_behavior"

RECIPIENT_SCOPES = ("direct", "group", "broadcast")
CHANNELS = ("direct_message", "tool_call", "shared_resource", "queue", "inbound_surface", "discovery")
TRANSPORTS = ("mcp", "a2a", "http", "provider", "otel_genai")
PAYLOAD_KINDS = ("natural_language", "structured", "code", "math", "token_sequence", "vector", "binary", "encrypted")
DECODE_STATES = ("decoded", "partially_decoded", "opaque", "not_captured")
OPAQUE_REASONS = (
    "payload_not_supplied", "transport_not_instrumented", "encrypted", "unknown_encoding",
    "vector_without_decoder", "decoder_failed", "conflicting_decodes", "outside_capture_coverage",
)
DECLARED_SOURCES = ("signed_runtime_metadata", "trusted_registry", "runtime_self_report")
OBSERVATION_FIELDS = (
    "tenant_id", "observation_id", "occurred_at", "sender", "recipients", "recipient_scope",
    "run_id", "parent_run_id", "delegation_id", "task_id", "channel", "transport",
    "payload_kind", "payload_ref", "payload_digest", "declared_runtime", "declared_model",
    "declared_source", "decode_state", "opaque_reason", "language", "language_confidence",
    "resource_ref", "resource_revision", "tenant_surface_id",
)

RENDERING_LAYERS = ("source_evidence", "decoded_content", "interpretation")
DECODERS = ("mcp_jsonrpc", "a2a_task", "otel_genai_span", "base64", "hex", "url", "gzip", "deflate", "jwt_unverified")
INTERPRETATION_METHODS = (
    "translation_model", "behavioural_correlation", "structural_cluster", "model_family_fingerprint",
    "swarm_inference", "covert_text_heuristic",
)
FINGERPRINT_FIELDS = ("shape", "length_bytes", "entropy_bits_per_byte", "recurrence_hash", "fingerprint_version")
FINGERPRINT_SHAPES = ("text", "json_object", "json_array", "numeric_array", "base64_like", "hex_like", "binary", "empty")
FINGERPRINT_VERSION = "fp-1"

CONTACT_ACTIVITY = ("contact_observed",)
CONTACT_AUTHORITY = ("confirmed", "denied", "unknown")
CONTACT_COVERAGE = ("covered", "recipient_outside_coverage", "sender_outside_coverage", "not_emitted_by_runtime")
SWARM_BASES = ("declared_tree", "inferred")
SWARM_INFERENCE_SIGNALS = ("shared_infrastructure", "timing", "payload_cluster")
REVIEW_VERDICTS = ("correct", "wrong", "partly")
SCALE_TIERS = (
    ("standard", 100, 10_000),
    ("growth", 1_000, 100_000),
    ("enterprise", 10_000, 1_000_000),
)

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class CommunicationContractError(ValueError):
    """An observation, rendering or fingerprint that breaks the contract."""


def _require(value: Optional[str], name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise CommunicationContractError(f"{name} is required")


def _member(value: Optional[str], allowed: tuple[str, ...], name: str) -> None:
    if value not in allowed:
        raise CommunicationContractError(f"{name} must be one of {list(allowed)}")


def _unit(value: float, name: str) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.0 <= float(value) <= 1.0:
        raise CommunicationContractError(f"{name} must be in [0, 1]")


@dataclass(frozen=True)
class CommunicationObservation:
    tenant_id: str
    observation_id: str
    occurred_at: datetime
    sender: str
    recipients: tuple[str, ...]
    channel: str
    transport: str
    payload_kind: str
    decode_state: str
    recipient_scope: str = "direct"
    opaque_reason: Optional[str] = None
    run_id: Optional[str] = None
    parent_run_id: Optional[str] = None
    delegation_id: Optional[str] = None
    task_id: Optional[str] = None
    payload_ref: Optional[str] = None
    payload_digest: Optional[str] = None
    declared_runtime: Optional[str] = None
    declared_model: Optional[str] = None
    declared_source: Optional[str] = None
    language: Optional[str] = None
    language_confidence: Optional[float] = None
    resource_ref: Optional[str] = None
    resource_revision: Optional[str] = None
    tenant_surface_id: Optional[str] = None

    def __post_init__(self) -> None:
        for name in ("tenant_id", "observation_id", "sender"):
            _require(getattr(self, name), name)
        if not isinstance(self.occurred_at, datetime) or self.occurred_at.tzinfo is None:
            raise CommunicationContractError("occurred_at must be a timezone-aware datetime")
        recipients = tuple(self.recipients)
        object.__setattr__(self, "recipients", recipients)
        _member(self.recipient_scope, RECIPIENT_SCOPES, "recipient_scope")
        if self.recipient_scope == "direct" and len(recipients) != 1:
            raise CommunicationContractError("a direct observation names exactly one recipient")
        if self.recipient_scope == "group" and len(recipients) < 2:
            raise CommunicationContractError("a group observation names at least two recipients")
        if any(not isinstance(r, str) or not r.strip() for r in recipients):
            raise CommunicationContractError("recipients must be non-empty agent refs")
        _member(self.channel, CHANNELS, "channel")
        _member(self.transport, TRANSPORTS, "transport")
        _member(self.payload_kind, PAYLOAD_KINDS, "payload_kind")
        _member(self.decode_state, DECODE_STATES, "decode_state")
        needs_reason = self.decode_state in ("opaque", "not_captured")
        if needs_reason:
            _member(self.opaque_reason, OPAQUE_REASONS, "opaque_reason")
        elif self.opaque_reason is not None:
            raise CommunicationContractError("decoded and partially_decoded observations carry no opaque_reason")
        if self.payload_digest is not None and not _DIGEST.match(self.payload_digest):
            raise CommunicationContractError("payload_digest must be a lowercase sha256 hex digest")
        if self.declared_source is not None:
            _member(self.declared_source, DECLARED_SOURCES, "declared_source")
        if (self.declared_runtime or self.declared_model) and self.declared_source is None:
            raise CommunicationContractError("a declared runtime or model names its declared_source")
        if self.channel == "shared_resource":
            _require(self.resource_ref, "resource_ref")
            _require(self.resource_revision, "resource_revision")
        visible_text = self.payload_kind == "natural_language" and self.decode_state in ("decoded", "partially_decoded")
        if self.language is not None or self.language_confidence is not None:
            if not visible_text:
                raise CommunicationContractError("language is set only for visible natural-language text")
            if self.language is None or not _LANGUAGE.match(self.language):
                raise CommunicationContractError("language must be a BCP-47 tag")
            if self.language_confidence is None:
                raise CommunicationContractError("language carries language_confidence")
            _unit(self.language_confidence, "language_confidence")

    @property
    def declaration_claim_state(self) -> Optional[str]:
        """``reported_unverified`` for a runtime self-report, ``observed`` for signed or registry metadata."""
        if self.declared_source is None:
            return None
        return "reported_unverified" if self.declared_source == "runtime_self_report" else "observed"


@dataclass(frozen=True)
class Interpretation:
    """The interpretation layer: derived, labelled, never merged into the source."""

    source_observation_id: str
    method: str
    method_version: str
    statement: str
    confidence: float
    evidence_refs: tuple[str, ...]
    evidence_count: int
    layer: str = "interpretation"

    def __post_init__(self) -> None:
        _require(self.source_observation_id, "source_observation_id")
        _member(self.method, INTERPRETATION_METHODS, "method")
        _require(self.method_version, "method_version")
        _require(self.statement, "statement")
        _unit(self.confidence, "confidence")
        refs = tuple(r for r in self.evidence_refs if isinstance(r, str) and r.strip())
        if not refs:
            raise CommunicationContractError("an interpretation cites at least one evidence ref")
        object.__setattr__(self, "evidence_refs", refs)
        if not isinstance(self.evidence_count, int) or self.evidence_count < len(refs):
            raise CommunicationContractError("evidence_count counts at least the cited refs")
        if self.layer != "interpretation":
            raise CommunicationContractError("an Interpretation is always the interpretation layer")


@dataclass(frozen=True)
class Translation:
    """Literal translation is decoded content; it inherits the source's access, retention and erasure."""

    source_observation_id: str
    source_digest: str
    target_language: str
    method: str
    model_version: str
    uncertain: bool = False
    layer: str = "decoded_content"

    def __post_init__(self) -> None:
        _require(self.source_observation_id, "source_observation_id")
        if not _DIGEST.match(self.source_digest or ""):
            raise CommunicationContractError("source_digest must be a sha256 hex digest")
        if not _LANGUAGE.match(self.target_language or ""):
            raise CommunicationContractError("target_language must be a BCP-47 tag")
        _require(self.method, "method")
        _require(self.model_version, "model_version")
        if self.layer != "decoded_content":
            raise CommunicationContractError("a Translation is always the decoded_content layer")

    @property
    def cache_key(self) -> tuple[str, str]:
        """One cached translation per (payload digest, target language) for every authorized viewer."""
        return (self.source_digest, self.target_language)


@dataclass(frozen=True)
class StructuralFingerprint:
    shape: str
    length_bytes: int
    entropy_bits_per_byte: float
    recurrence_hash: str
    fingerprint_version: str = FINGERPRINT_VERSION

    def __post_init__(self) -> None:
        _member(self.shape, FINGERPRINT_SHAPES, "shape")
        if not isinstance(self.length_bytes, int) or self.length_bytes < 0:
            raise CommunicationContractError("length_bytes must be a non-negative integer")
        if not 0.0 <= float(self.entropy_bits_per_byte) <= 8.0:
            raise CommunicationContractError("entropy_bits_per_byte must be in [0, 8]")
        if not _DIGEST.match(self.recurrence_hash or ""):
            raise CommunicationContractError("recurrence_hash must be a sha256 hex digest")


_BASE64 = re.compile(r"^[A-Za-z0-9+/_-]+={0,2}$")
_HEX = re.compile(r"^(0x)?[0-9a-fA-F]+$")


def _shape(payload: bytes) -> str:
    if not payload:
        return "empty"
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
    except (ValueError, RecursionError):
        parsed = None
    if isinstance(parsed, dict):
        return "json_object"
    if isinstance(parsed, list):
        if parsed and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in parsed):
            return "numeric_array"
        return "json_array"
    if len(stripped) >= 16 and _HEX.match(stripped) and len(stripped.removeprefix("0x")) % 2 == 0:
        return "hex_like"
    if len(stripped) >= 16 and " " not in stripped and _BASE64.match(stripped):
        return "base64_like"
    if any(ord(c) < 9 for c in text):
        return "binary"
    return "text"


def structural_fingerprint(payload: bytes) -> StructuralFingerprint:
    """Shape, length, entropy and a recurrence hash; content-free and clusterable across runs."""
    if not isinstance(payload, (bytes, bytearray)):
        raise CommunicationContractError("payload must be bytes")
    data = bytes(payload)
    entropy = 0.0
    if data:
        total = len(data)
        entropy = -sum((n / total) * math.log2(n / total) for n in Counter(data).values())
    return StructuralFingerprint(
        shape=_shape(data),
        length_bytes=len(data),
        entropy_bits_per_byte=round(min(max(entropy, 0.0), 8.0), 4),
        recurrence_hash=hashlib.sha256(data).hexdigest(),
    )


@dataclass(frozen=True)
class ContactAssessment:
    """Activity, authority and coverage, kept independent for every contact."""

    activity: str
    authority: str
    coverage: str
    off_roster: bool = False
    roster_evidence_ref: Optional[str] = None
    initiation_evidence_ref: Optional[str] = None

    def __post_init__(self) -> None:
        _member(self.activity, CONTACT_ACTIVITY, "activity")
        _member(self.authority, CONTACT_AUTHORITY, "authority")
        _member(self.coverage, CONTACT_COVERAGE, "coverage")
        if self.off_roster and not (self.roster_evidence_ref and self.initiation_evidence_ref):
            raise CommunicationContractError(
                "off-roster contact needs both the initiating contact and the roster in force as evidence")


@dataclass(frozen=True)
class SwarmClaim:
    basis: str
    members: tuple[str, ...]
    signals: tuple[str, ...] = field(default_factory=tuple)
    interpretation: Optional[Interpretation] = None

    def __post_init__(self) -> None:
        _member(self.basis, SWARM_BASES, "basis")
        if len(set(self.members)) < 2:
            raise CommunicationContractError("a swarm has at least two members")
        for signal in self.signals:
            _member(signal, SWARM_INFERENCE_SIGNALS, "signal")
        if self.basis == "inferred":
            if not self.signals or self.interpretation is None or self.interpretation.method != "swarm_inference":
                raise CommunicationContractError(
                    "an inferred swarm names its signals and is a labelled swarm_inference interpretation")
        elif self.interpretation is not None or self.signals:
            raise CommunicationContractError("a declared swarm comes from the run tree, not inference")


def scale_tier(name: str) -> tuple[int, int]:
    """``(max agents per run, max messages per run)`` for a plan tier."""
    for tier, agents, messages in SCALE_TIERS:
        if tier == name:
            return agents, messages
    raise CommunicationContractError(f"scale tier must be one of {[t[0] for t in SCALE_TIERS]}")


__all__ = [
    "CHANNELS", "CONTACT_ACTIVITY", "CONTACT_AUTHORITY", "CONTACT_COVERAGE", "CONTRACT_VERSION",
    "CommunicationContractError", "CommunicationObservation", "ContactAssessment", "DECLARED_SOURCES",
    "DECODERS", "DECODE_STATES", "FEATURE_FLAG", "FINGERPRINT_FIELDS", "FINGERPRINT_SHAPES",
    "FINGERPRINT_VERSION", "INTERPRETATION_METHODS", "Interpretation", "METADATA_PERMISSION",
    "OBSERVATION_FIELDS", "OPAQUE_REASONS", "PAYLOAD_KINDS", "PAYLOAD_PERMISSION", "RECIPIENT_SCOPES",
    "RENDERING_LAYERS", "REVIEW_VERDICTS", "SCALE_TIERS", "SWARM_BASES", "SWARM_INFERENCE_SIGNALS",
    "StructuralFingerprint", "SwarmClaim", "TRANSPORTS", "Translation", "scale_tier",
    "structural_fingerprint",
]
