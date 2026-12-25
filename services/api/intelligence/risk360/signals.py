"""Risk360 producer→RiskSignal convergence adapters (Phase 5).

The shipped risk/fraud subsystems emit detector artifacts — fraud signals,
fraud-network evidence, device risk states, IP/geo lookups, behavioral scans,
and trust vectors. None of them speaks the canonical
:class:`~intelligence.risk360.contracts.RiskSignal` vocabulary, so this module is
the **convergence seam**: each :func:`signal_from_*` adapter maps one producer
artifact into typed ``RiskSignal``(s) with a REGISTERED risk dimension
(``RISK_DIMENSION_KEYS``), an honest ``claim_state`` (heuristic/detector output
is ``derived``/``inferred`` — never ``verified``/``confirmed``), a reused
:class:`EvidenceRef`, and a detector version ONLY when the producer actually
exposes one (never fabricated).

Scoring honesty (mirrors the Risk360/Fraud360 SoT §4 discipline):

* a 0–100 detector score scales to 0–1 (``score / 100``) and a 0–1 score
  passes through, but ONLY when the producer flags the numeric as calibrated;
* an absent OR uncalibrated numeric yields ``score=None`` — never an invented
  probability. ``RiskSignal.value`` stays ``None`` unless the producer gives a
  genuine raw magnitude;
* a producer with no numeric at all (device risk state, network evidence)
  yields ``score=None`` with an honest derived/inferred claim;
* every emitted ``risk_dimension`` is a member of ``RISK_DIMENSION_KEYS`` (the
  contract validator enforces it; these adapters assert it too).

Producer dependencies are imported LAZILY inside functions so importing this
module never requires a subsystem backend. ``signals_from_evidence_bundle`` runs
the dispatcher over a caller-supplied, ``extra="forbid"``
:class:`RiskEvidenceBundle` so the Phase-5 pipeline can be exercised without
live subsystem state.

Signal ids are derived from CONTENT ONLY (no uuid/clock), so identical evidence
⇒ identical ``signal_id`` ⇒ reproducible runs.
"""

from __future__ import annotations

import math

import hashlib
import json
from datetime import datetime, timezone
from shared.temporal.instant import assume_utc
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from shared.contracts_models.epistemic import EpistemicStatus
from graph.operational_intelligence.models import EvidenceRef

from .contracts import RiskContract, RiskSignal
from .dimensions import RISK_DIMENSION_KEYS

#: Producer keys the dispatcher understands.
KNOWN_PRODUCERS: frozenset[str] = frozenset(
    {"fraud", "fraud_network", "device_risk", "geo", "behavioral", "trust", "agent_behavior",
     "agent_lineage_fanout", "pattern_discovery"}
)

# ═══════════════════════════════════════════════════════════════════════════
# Producer → registered risk dimension convergence maps
#
# These are the convergence-time decisions of Phase 5: each producer artifact is
# mapped to the canonical Risk360 dimension it feeds. Every target is a member
# of RISK_DIMENSION_KEYS (asserted below for the constant maps).
# ═══════════════════════════════════════════════════════════════════════════

#: Real-time fraud signal names (services/api/intelligence/fraud/signals.py) → risk dimension.
_FRAUD_SIGNAL_DIMENSIONS: Mapping[str, str] = {
    "bot_detection": "fraud",
    "sybil_detection": "relationship",
    "velocity": "behavioral",
    "wallet_age": "identity",
    "geographic": "geographic",
    "behavioral": "behavioral",
    "device_fingerprint": "infrastructure",
    "transaction_pattern": "transaction",
}

#: Fallback dimension for a fraud signal name we do not have a row for. All
#: fraud signals are deception/abuse indicators about the subject → ``fraud``.
_FRAUD_SIGNAL_DEFAULT_DIMENSION = "fraud"

#: Fraud-network detector signal names (services/api/intelligence/fraud_networks/detectors.py) →
#: risk dimension. The graph-link detectors converge onto the relationship
#: dimension; agentic-delegation abuse and commerce abuse name their own dims.
_FRAUD_NETWORK_DIMENSIONS: Mapping[str, str] = {
    "shared_device": "relationship",
    "shared_ip": "relationship",
    "shared_wallet": "relationship",
    "circular_transfer": "relationship",
    "split_merge": "relationship",
    "reward_farming": "relationship",
    "agentic_delegation_abuse": "agentic",
    "commerce_abuse": "fraud",
}

#: Device risk is not a risk dimension (24-dimension set has no "device");
#: the Risk360 ``infrastructure`` dimension explicitly owns
#: "Device/infrastructure/network fingerprints, hygiene, and proxy/automation
#: indicators", so device risk converges there.
DEVICE_RISK_DIMENSION = "infrastructure"

#: Geo enrichment converges onto the ``geographic`` dimension (location/IP/geo).
GEO_DIMENSION = "geographic"

#: Behavioral-scan family keys (services/api/intelligence/behavioral/engines.py scan dict) →
#: risk dimension. Approximate convergence mapping (documented as such).
_BEHAVIORAL_FAMILY_DIMENSIONS: Mapping[str, str] = {
    "intent_residue": "behavioral",
    "wallet_friction": "payment",
    "identity_delta": "identity",
    "pre_post_continuity": "temporal",
    "sequence_scars": "behavioral",
    "source_shadow": "data_quality",
    "reward_near_miss": "campaign",
    "social_chain_lag": "relationship",
    "cex_dex_transition": "transaction",
    "behavioral_twin": "population",
}

#: Trust-vector dimension (shared/scoring/trust_vector.py) → risk dimension.
#: ``automation_likelihood`` is naturally inverted for TRUST (high automation =
#: less trustworthy) but risk-positive here (high automation = higher risk), so
#: it is also excluded from the trust→risk inversion list.
_TRUST_DIMENSION_MAP: Mapping[str, str] = {
    "identity_assurance": "identity",
    "transaction_integrity": "transaction",
    "behavioral_reliability": "behavioral",
    "automation_likelihood": "agentic",
    "source_coverage": "data_quality",
    "evidence_recency": "temporal",
}

#: Trust dimensions for which a HIGH value is a LOW risk posture. Automation
#: likelihood is excluded (high automation is itself the risk).
_TRUST_RISK_INVERTED: frozenset[str] = frozenset(
    {
        "identity_assurance",
        "transaction_integrity",
        "behavioral_reliability",
        "source_coverage",
        "evidence_recency",
    }
)

for _dim_map in (
    _FRAUD_SIGNAL_DIMENSIONS,
    _FRAUD_NETWORK_DIMENSIONS,
    _BEHAVIORAL_FAMILY_DIMENSIONS,
    _TRUST_DIMENSION_MAP,
):
    for _mapped in _dim_map.values():
        if _mapped not in RISK_DIMENSION_KEYS:
            raise AssertionError(
                f"convergence map references unregistered risk dimension {_mapped!r}"
            )
if DEVICE_RISK_DIMENSION not in RISK_DIMENSION_KEYS or GEO_DIMENSION not in RISK_DIMENSION_KEYS:
    raise AssertionError("device/geo convergence dimensions must be registered")

del _dim_map, _mapped  # do not leak loop vars


# ═══════════════════════════════════════════════════════════════════════════
# Deterministic content ids (no uuid/clock) — reproducible-run substrate.
# ═══════════════════════════════════════════════════════════════════════════

def _content_hex(payload: Mapping[str, Any]) -> str:
    """sha256 over sorted-json of ``payload`` (mirrors context_hash style)."""
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()


def _signal_id(*, producer: str, **content: Any) -> str:
    return f"rsk_{_content_hex({'producer': producer, **content})[:24]}"


def _evidence_id(prefix: str, **content: Any) -> str:
    return f"ev_{_content_hex({prefix: True, **content})[:20]}"


# ═══════════════════════════════════════════════════════════════════════════
# Artifact helpers (dict OR typed-object tolerant)
# ═══════════════════════════════════════════════════════════════════════════

def _field(artifact: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` off a dict or an object artifact."""
    if isinstance(artifact, Mapping):
        return artifact.get(name, default)
    return getattr(artifact, name, default)


def _signal_observed_at(observed_at: Optional[datetime], reported: Any) -> Optional[datetime]:
    """The signal's own time: the caller's, else the reported event time (never fabricated)."""
    if observed_at is not None:
        return observed_at
    if not reported:
        return None
    try:
        parsed = datetime.fromisoformat(str(reported).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else assume_utc(parsed)


def _as_observed_at(observed_at: Optional[datetime], fallback: Any = None) -> Optional[str]:
    """ISO string for EvidenceRef.observedAt, or None (never fabricated)."""
    if observed_at is not None:
        return observed_at.isoformat()
    if fallback is not None:
        return str(fallback)
    return None


def _scale_score(value: Any, *, scale: int) -> Optional[float]:
    """Scale ``value`` in ``scale`` units to 0–1 (or None when absent)."""
    if value is None:
        return None
    try:
        scaled = float(value) / float(scale)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, scaled))


#: A detector numeric is usable as a risk score only when the producer flags it
#: calibrated. Uncalibrated heuristics are real output but not a probability,
#: so they stay ``score=None`` (never a fabricated calibration). Works on a
#: ``SignalResult`` dataclass OR a plain dict artifact.
def _calibrated_score(artifact: Any, *, scale: int) -> Optional[float]:
    calibrated = _field(artifact, "calibrated")
    if calibrated is not True:
        return None
    return _scale_score(_field(artifact, "score"), scale=scale)


# ═══════════════════════════════════════════════════════════════════════════
# Evidence bundle (extra="forbid") — lets the pipeline run without live state
# ═══════════════════════════════════════════════════════════════════════════

def _refs_from_network_signal(signal_name: str) -> Optional[EvidenceRef]:
    """The EvidenceRef type the durable-decisions layer assigns this signal."""
    # Mirrors services/api/intelligence/fraud_networks/evidence.py SIGNAL_TO_EVIDENCE_TYPE.
    relationship_like = {
        "shared_device",
        "shared_ip",
        "shared_wallet",
        "agentic_delegation_abuse",
    }
    if signal_name in relationship_like:
        return EvidenceRef(id="", type="relationship", source="")
    return EvidenceRef(id="", type="transaction", source="")


class FraudNetworkSignalEvidence(BaseModel):
    """One fraud-network detector output row (EvidenceTuple as a dict).

    Mirror of ``services/api/intelligence/fraud_networks/detectors.EvidenceTuple``
    ``(signal_name, entity_ids, detail_dict)`` serialized for the bundle.
    """

    model_config = ConfigDict(extra="forbid")

    signal_name: str
    entity_ids: list[str] = Field(default_factory=list)
    detail: dict[str, Any] = Field(default_factory=dict)
    evidence_ref: Optional[EvidenceRef] = None


class RiskEvidenceBundle(RiskContract):
    """Caller-supplied evidence snapshot the pipeline converges.

    Each field is the raw producer artifact (dict snapshot of the typed output)
    for one producer seam. ``extra="forbid"`` keeps a misspelled producer field
    from silently passing. The pipeline runs :func:`adapt_producer_signal` over
    every present field without touching live subsystem state.
    """

    fraud_result: Optional[dict[str, Any]] = None
    fraud_network_signals: list[FraudNetworkSignalEvidence] = Field(default_factory=list)
    device_risk: Optional[dict[str, Any]] = None
    geo_lookup: Optional[dict[str, Any]] = None
    behavioral_scan: Optional[dict[str, Any]] = None
    trust_vector: Optional[dict[str, Any]] = None
    #: Agent behavior artifact (WO-093): ``{"model": AgentBehaviorModel,
    #: "authority_checks": [...], "adversarial": [...], "drift": {...}}``.
    agent_behavior: Optional[dict[str, Any]] = None
    agent_lineage_fanout: Optional[dict[str, Any]] = None


# ═══════════════════════════════════════════════════════════════════════════
# Adapters
# ═══════════════════════════════════════════════════════════════════════════

def signal_from_fraud_result(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a :class:`intelligence.fraud.engine.FraudResult` into RiskSignals.

    One RiskSignal per triggered detector signal. Only a *calibrated* signal
    score is scaled (0–100 → 0–1); uncalibrated heuristics stay ``score=None``
    with an honest ``derived`` claim. The fraud signals themselves are heuristic
    detector output, so the claim state is ``derived`` — never verified.
    """
    audit_id = _field(artifact, "audit_id")
    timestamp = _field(artifact, "timestamp")
    entries = _field(artifact, "signals", []) or []
    signals: list[RiskSignal] = []
    for index, entry in enumerate(entries):
        # A SignalResult dataclass or a dict (engine.to_dict() drops calibrated;
        # a dict with no 'calibrated' key is therefore treated uncalibrated).
        triggered = _field(entry, "triggered")
        if isinstance(entry, Mapping) and "triggered" not in entry:
            triggered = True
        if not triggered:
            continue
        name = _field(entry, "name")
        score = _calibrated_score(entry, scale=100)
        dimension = _FRAUD_SIGNAL_DIMENSIONS.get(
            str(name), _FRAUD_SIGNAL_DEFAULT_DIMENSION
        )
        evidence = EvidenceRef(
            id=_evidence_id(
                "fraud", audit_id=audit_id, name=name, index=index, tenant_id=tenant_id
            ),
            type="model_output",
            source="fraud.signals",
            observedAt=_as_observed_at(observed_at, timestamp),
        )
        signals.append(
            RiskSignal(
                signal_id=_signal_id(
                    producer="fraud",
                    tenant_id=tenant_id,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    dimension=dimension,
                    source="fraud.signals",
                    name=name,
                    score=score,
                    index=index,
                ),
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                risk_dimension=dimension,
                claim_state=EpistemicStatus.DERIVED,
                evidence_refs=[evidence],
                source="fraud.signals",
                observed_at=observed_at,
                score=score,
            )
        )
    return signals


def _normalize_network_evidence(
    evidence: Any,
) -> list[dict[str, Any]]:
    """Normalize raw EvidenceTuples / FraudNetworkSignalEvidence / dicts."""
    normalized: list[dict[str, Any]] = []
    for entry in evidence or []:
        if isinstance(entry, FraudNetworkSignalEvidence):
            row = {
                "signal_name": entry.signal_name,
                "entity_ids": list(entry.entity_ids),
                "detail": dict(entry.detail),
            }
            if entry.evidence_ref is not None:
                row["evidence_ref"] = entry.evidence_ref
            normalized.append(row)
            continue
        if isinstance(entry, tuple) and len(entry) == 3:
            normalized.append(
                {
                    "signal_name": entry[0],
                    "entity_ids": list(entry[1] or []),
                    "detail": dict(entry[2] or {}),
                }
            )
            continue
        if isinstance(entry, Mapping):
            row = {
                "signal_name": entry.get("signal_name"),
                "entity_ids": list(entry.get("entity_ids") or []),
                "detail": dict(entry.get("detail") or {}),
            }
            if "evidence_ref" in entry:
                row["evidence_ref"] = entry.get("evidence_ref")
            normalized.append(row)
            continue
        raise TypeError(
            f"unrecognized fraud-network evidence entry {type(entry).__name__!r}"
        )
    return normalized


def _network_signal_confidence(signal_name: str) -> Optional[float]:
    """The operational detector confidence (mirrors fraud_networks/evidence.py).

    Read lazily from the existing mapping so we never fabricate a number and
    never maintain a second copy. Returns ``None`` when unavailable.
    """
    try:
        from intelligence.fraud_networks import evidence as _fraud_net_evidence  # lazy
        return getattr(_fraud_net_evidence, "_SIGNAL_CONFIDENCE", {}).get(signal_name)
    except Exception:  # noqa: BLE001 - detector-confidence lookup is best-effort
        return None


def signals_from_fraud_network_evidence(
    evidence: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt fraud-network detector output into RiskSignals.

    Accepts a list of ``EvidenceTuple`` triples, :class:`FraudNetworkSignalEvidence`
    rows, or plain dicts. Network evidence carries NO score — each emitted
    signal reports an inferred link-structure anomaly (``score=None``), and the
    detector's own confidence is carried on the reused EvidenceRef.
    """
    rows = _normalize_network_evidence(evidence)
    signals: list[RiskSignal] = []
    for index, row in enumerate(rows):
        signal_name = str(row.get("signal_name") or "")
        if not signal_name:
            continue
        dimension = _FRAUD_NETWORK_DIMENSIONS.get(signal_name, "relationship")
        confidence = _network_signal_confidence(signal_name)
        evidence_type = _refs_from_network_signal(signal_name).type
        raw_ref = row.get("evidence_ref")
        if isinstance(raw_ref, EvidenceRef):
            ref = raw_ref
        elif isinstance(raw_ref, Mapping):
            try:
                ref = EvidenceRef.model_validate(raw_ref)
            except (TypeError, ValueError):
                # An explicitly supplied but invalid source reference cannot be
                # replaced with a synthetic reference without losing provenance.
                continue
        elif raw_ref is None:
            ref = EvidenceRef(
                id=_evidence_id(
                    "fraud_network",
                    signal_name=signal_name,
                    index=index,
                    tenant_id=tenant_id,
                ),
                type=evidence_type,  # type: ignore[arg-type]
                source="fraud_networks.detectors",
                observedAt=_as_observed_at(observed_at),
                confidence=confidence,
            )
        else:
            continue
        if not ref.id.strip() or not ref.source.strip():
            continue
        signal_source = ref.source
        signal_observed_at = observed_at
        if signal_observed_at is None and ref.observedAt:
            try:
                signal_observed_at = datetime.fromisoformat(
                    ref.observedAt.replace("Z", "+00:00")
                )
            except ValueError:
                signal_observed_at = None
        signals.append(
            RiskSignal(
                signal_id=_signal_id(
                    producer="fraud_network",
                    tenant_id=tenant_id,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    dimension=dimension,
                    source=signal_source,
                    signal_name=signal_name,
                    index=index,
                    evidence_id=ref.id,
                ),
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                risk_dimension=dimension,
                claim_state=EpistemicStatus.INFERRED,
                confidence=confidence,
                evidence_refs=[ref],
                source=signal_source,
                observed_at=signal_observed_at,
            )
        )
    return signals


def signal_from_device_risk(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a device-risk posture into a RiskSignal (or none, honestly).

    The device-risk producer exposes an ordinal state (``ok``/``suspect``/
    ``blocked``) and fired risk-signal name strings — never a numeric score.
    An ``ok`` device with no fired signals yields ``[]`` (nothing risk-worthy to
    claim). A ``suspect``/``blocked`` device (or one with fired signals) yields a
    ``derived`` signal on the ``infrastructure`` dimension with ``score=None``
    and an EvidenceRef naming the device and the fired signals.
    """
    if artifact is None:
        return []
    if isinstance(artifact, str):
        risk_state = artifact
        device_id = None
        fired = []
        evaluated_at = None
    elif isinstance(artifact, Mapping):
        risk_state = artifact.get("risk_state") or artifact.get("state")
        device_id = artifact.get("device_id")
        meta = artifact.get("metadata") or {}
        fired = list(artifact.get("risk_signals") or meta.get("risk_signals") or [])
        evaluated_at = artifact.get("risk_evaluated_at") or meta.get("risk_evaluated_at")
    else:
        risk_state = getattr(artifact, "risk_state", None)
        device_id = getattr(artifact, "device_id", None)
        meta = getattr(artifact, "metadata", None) or {}
        fired = list(meta.get("risk_signals") or [])
        evaluated_at = meta.get("risk_evaluated_at")

    if risk_state in (None, "ok") and not fired:
        return []
    observed_at = observed_at or None

    ref = EvidenceRef(
        id=_evidence_id(
            "device_risk",
            device_id=device_id or subject_id,
            risk_state=risk_state,
            tenant_id=tenant_id,
        ),
        type="entity",
        source="kyber.device_risk",
        observedAt=_as_observed_at(observed_at, evaluated_at),
    )
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="device_risk",
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                dimension=DEVICE_RISK_DIMENSION,
                source="kyber.device_risk",
                device_id=device_id or subject_id,
                risk_state=risk_state,
                fired=",".join(sorted(fired)),
            ),
            tenant_id=tenant_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            risk_dimension=DEVICE_RISK_DIMENSION,
            claim_state=EpistemicStatus.DERIVED,
            evidence_refs=[ref],
            source="kyber.device_risk",
            observed_at=observed_at,
        )
    ]


#: The registered dimension an execution's denied delegation feeds.
DELEGATION_DENIAL_DIMENSION = "agentic"
DELEGATION_DENIAL_SOURCE = "aether.delegation_engine"


def signal_from_delegation_denial(
    decision: Mapping[str, Any],
    *,
    execution_id: str,
    agent_id: str,
    tenant_id: str,
    action: str,
    resource: str,
    observed_at: Optional[datetime] = None,
    subject_kind: str = "execution",
) -> list[RiskSignal]:
    """An execution whose requested action AETHER's delegation engine denied.

    The run-linked execution writer evaluates the delegation engine once, when
    a bound agent's run starts with an exact requested action and resource, and
    records the decision on the execution. A deny is AETHER's own observed
    decision about that one execution (the agent requested an action no active
    grant covers), so it becomes an ``observed`` ``agentic`` signal on subject
    ``execution:<id>`` with ``score=None``: it says the request was outside the
    delegation, never that the agent acted maliciously or that the action ran.
    An allowed (or undecided) check yields ``[]``. With ``subject_kind="agent"``
    the same observation is recorded on the canonical Agent that made the
    request (subject ``agent:<agent_id>``), citing the same execution.
    """
    if subject_kind not in {"execution", "agent"}:
        raise ValueError("a delegation denial concerns an execution or its agent")
    subject_id = execution_id if subject_kind == "execution" else agent_id
    if not isinstance(decision, Mapping) or decision.get("allowed") is not False:
        return []
    if not (execution_id and agent_id and tenant_id and action and resource):
        return []
    reason = str(decision.get("reason") or "delegation_denied")
    ref = EvidenceRef(
        id=_evidence_id(
            "delegation_denial", tenant_id=tenant_id, execution_id=execution_id,
            action=action, resource=resource,
        ),
        type="entity",
        source=DELEGATION_DENIAL_SOURCE,
        uri=f"store://agent_executions/{execution_id}",
        observedAt=_as_observed_at(observed_at, decision.get("evaluated_at")),
    )
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="delegation_denial", tenant_id=tenant_id, subject_kind=subject_kind,
                subject_id=subject_id, execution_id=execution_id, agent_id=agent_id, action=action,
                resource=resource, reason=reason,
            ),
            tenant_id=tenant_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            risk_dimension=DELEGATION_DENIAL_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=[ref],
            source=DELEGATION_DENIAL_SOURCE,
            detector_version="delegation_engine/1",
            observed_at=observed_at,
        )
    ]


REPORTED_AGENT_RISK_SOURCE = "tenant.reported_agent_risk"
_REPORTED_AGENT_RISK_STORE = "obs_agent_risk_signals"


def signal_from_reported_agent_risk(
    record: Mapping[str, Any],
    *,
    tenant_id: str,
) -> list[RiskSignal]:
    """An agent risk signal the tenant's own monitoring reported for one agent.

    ``record`` is the persisted ``obs_agent_risk_signals`` row (``signal_id``,
    ``agent_id``, ``tenant_id``, ``risk_level``, ``reason_codes``,
    ``policy_flags``, ``detected_at``). It becomes one ``observed``
    ``agentic`` signal on ``agent:<agent_id>`` citing that row, with
    ``score=None``: it says the tenant reported the agent, never that AETHER
    evaluated a policy or that the agent misbehaved. The reported level is not
    turned into a score. A row for another tenant, or without an agent or
    signal id, yields ``[]``.
    """
    if not isinstance(record, Mapping) or not tenant_id or record.get("tenant_id") != tenant_id:
        return []
    agent_id = str(record.get("agent_id") or "")
    record_id = str(record.get("signal_id") or "")
    if not (agent_id and record_id):
        return []
    detected_at = record.get("detected_at")
    if isinstance(detected_at, datetime):
        detected_at = detected_at.isoformat()
    ref = EvidenceRef(
        id=record_id,
        type="event",
        source=_REPORTED_AGENT_RISK_STORE,
        uri=f"store://{_REPORTED_AGENT_RISK_STORE}/{record_id}",
        observedAt=_as_observed_at(None, detected_at),
    )
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="reported_agent_risk", tenant_id=tenant_id, subject_kind="agent",
                subject_id=agent_id, record_id=record_id,
            ),
            tenant_id=tenant_id,
            subject_kind="agent",
            subject_id=agent_id,
            risk_dimension=DELEGATION_DENIAL_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=[ref],
            source=REPORTED_AGENT_RISK_SOURCE,
            detector_version="reported_agent_risk/1",
            observed_at=_signal_observed_at(None, detected_at),
        )
    ]


REPORTED_CHARGEBACK_DIMENSION = "payment"
REPORTED_CHARGEBACK_SOURCE = "tenant.reported_chargeback"


def signal_from_reported_chargeback(
    adjustment: Mapping[str, Any],
    *,
    tenant_id: str,
    subject_id: str,
    purchase_amount: Any = None,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """A chargeback the tenant reported on one of the subject's exact purchases.

    The adjustment is the ``revenue_adjustments`` row recorded on the canonical
    purchase the chargeback named. A disputed payment is observed ``payment``
    risk on the person whose purchase it was (``entity:<id>``). Its score is the
    measured disputed share of that purchase (disputed amount / purchase gross
    value, capped at 1) when both amounts are positive numbers in the purchase's
    own currency, else ``None``. It says a payment was disputed, never that the
    person committed fraud. Anything but an exact chargeback row yields ``[]``.
    """
    if (
        not isinstance(adjustment, Mapping)
        or adjustment.get("adjustment_type") != "chargeback"
        or adjustment.get("tenant_id") != tenant_id
        or not (tenant_id and subject_id)
    ):
        return []
    adjustment_id = str(adjustment.get("adjustment_id") or "")
    conversion_id = str(adjustment.get("conversion_id") or "")
    if not (adjustment_id and conversion_id):
        return []
    score = _disputed_share(adjustment.get("amount"), purchase_amount)
    occurred_at = adjustment.get("occurred_at")
    if isinstance(occurred_at, datetime):
        # A persisted row carries a timestamp, not the reported ISO string.
        occurred_at = occurred_at.isoformat()
    ref = EvidenceRef(
        id=adjustment_id,
        type="transaction",
        source=REPORTED_CHARGEBACK_SOURCE,
        uri=f"store://revenue_adjustments/{adjustment_id}",
        observedAt=_as_observed_at(observed_at, occurred_at),
    )
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="reported_chargeback", tenant_id=tenant_id, subject_kind="entity",
                subject_id=subject_id, adjustment_id=adjustment_id, conversion_id=conversion_id,
            ),
            tenant_id=tenant_id,
            subject_kind="entity",
            subject_id=subject_id,
            risk_dimension=REPORTED_CHARGEBACK_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=[ref],
            source=REPORTED_CHARGEBACK_SOURCE,
            detector_version="reported_chargeback/1",
            score=score,
            observed_at=_signal_observed_at(observed_at, occurred_at),
        )
    ]


DISPUTED_PRODUCT_ORDER_SOURCE = "tenant.reported_chargeback.product"


def signal_from_disputed_product_order(
    adjustment: Mapping[str, Any],
    *,
    tenant_id: str,
    product_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """A chargeback on a purchase whose exact order named this catalog product.

    ``adjustment`` is the persisted ``revenue_adjustments`` chargeback row on
    the canonical purchase; the caller has already resolved ``product_id`` to a
    persisted tenant catalog product the purchase names. It becomes an
    ``observed`` ``payment`` signal on ``product:<id>`` with ``score=None``: it
    says a payment for an order containing the product was disputed, never
    that the product is defective, misdescribed or fraudulent, and never how
    much of the dispute concerned this product. Anything but an exact
    chargeback row yields ``[]``.
    """
    if (
        not isinstance(adjustment, Mapping)
        or adjustment.get("adjustment_type") != "chargeback"
        or adjustment.get("tenant_id") != tenant_id
        or not (tenant_id and product_id)
    ):
        return []
    adjustment_id = str(adjustment.get("adjustment_id") or "")
    conversion_id = str(adjustment.get("conversion_id") or "")
    if not (adjustment_id and conversion_id):
        return []
    occurred_at = adjustment.get("occurred_at")
    if isinstance(occurred_at, datetime):
        occurred_at = occurred_at.isoformat()
    refs = [
        EvidenceRef(
            id=adjustment_id,
            type="transaction",
            source=REPORTED_CHARGEBACK_SOURCE,
            uri=f"store://revenue_adjustments/{adjustment_id}",
            observedAt=_as_observed_at(observed_at, occurred_at),
        ),
        EvidenceRef(
            id=conversion_id,
            type="transaction",
            source="conversions",
            uri=f"store://conversions/{conversion_id}",
            observedAt=_as_observed_at(observed_at, occurred_at),
        ),
    ]
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="disputed_product_order", tenant_id=tenant_id, subject_kind="product",
                subject_id=product_id, adjustment_id=adjustment_id, conversion_id=conversion_id,
            ),
            tenant_id=tenant_id,
            subject_kind="product",
            subject_id=product_id,
            risk_dimension=REPORTED_CHARGEBACK_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=refs,
            source=DISPUTED_PRODUCT_ORDER_SOURCE,
            detector_version="reported_chargeback_product/1",
            observed_at=_signal_observed_at(observed_at, occurred_at),
        )
    ]


def _disputed_share(adjustment_amount: Any, purchase_amount: Any) -> Optional[float]:
    """Disputed amount over purchase gross value, in [0, 1], or None."""
    try:
        disputed = abs(float(adjustment_amount))
        purchase = float(purchase_amount)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(disputed) and math.isfinite(purchase)) or disputed <= 0 or purchase <= 0:
        return None
    return min(1.0, disputed / purchase)


SUPPORT_CASE_ESCALATION_DIMENSION = "operational"
SUPPORT_CASE_ESCALATION_SOURCE = "provider.support_case_lifecycle"
_SUPPORT_ESCALATION_EVENTS = frozenset({"support_case_escalated", "support_case_reopened"})


def signal_from_support_case_escalation(
    event: Mapping[str, Any],
    *,
    tenant_id: str,
    case_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """A support case the tenant's verified provider reported escalated or reopened.

    ``event`` is one ingested support lifecycle event (``source_event_id``,
    ``event_type``, ``source_occurred_at``, ``evidence_refs``) on the exact
    canonical case. An escalation or reopen is the provider's own observed
    statement that the case needed more handling than first resolution, so it
    becomes an ``observed`` ``operational`` signal on ``support_case:<id>``
    with ``score=None``: it says the case escalated or reopened, never why, how
    severe it is, or that anyone acted badly. Other lifecycle events, or an
    event without its provider evidence, yield ``[]``.
    """
    if not isinstance(event, Mapping) or not (tenant_id and case_id):
        return []
    event_type = str(event.get("event_type") or "")
    source_event_id = str(event.get("source_event_id") or "")
    if event_type not in _SUPPORT_ESCALATION_EVENTS or not source_event_id:
        return []
    refs: list[EvidenceRef] = []
    for raw in event.get("evidence_refs") or ():
        try:
            refs.append(raw if isinstance(raw, EvidenceRef) else EvidenceRef.model_validate(raw))
        except (TypeError, ValueError):
            return []
    if not any(ref.type == "event" and ref.id == source_event_id for ref in refs):
        return []
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="support_case_escalation", tenant_id=tenant_id,
                subject_kind="support_case", subject_id=case_id,
                source_event_id=source_event_id, event_type=event_type,
            ),
            tenant_id=tenant_id,
            subject_kind="support_case",
            subject_id=case_id,
            risk_dimension=SUPPORT_CASE_ESCALATION_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=refs,
            source=SUPPORT_CASE_ESCALATION_SOURCE,
            detector_version=f"{event_type}/1",
            observed_at=observed_at,
        )
    ]


RECIPIENT_HARD_BOUNCE_DIMENSION = "communication"
RECIPIENT_HARD_BOUNCE_SOURCE = "provider.email_hard_bounce"


def signal_from_recipient_hard_bounce(
    fact: Mapping[str, Any],
    *,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """A hard bounce the provider reported for a verified recipient binding.

    ``fact`` is one persisted ``silver_comms_facts`` row. Only an
    ``email_bounced`` fact with ``bounce_type == "hard"`` whose recipient the
    server-built connector ingress bound (``recipient_identity_binding_id``
    plus ``recipient_entity_id``) qualifies. It becomes an ``observed``,
    unscored ``communication`` signal on ``entity:<recipient>``: the provider
    could not deliver to that person's bound address. It never says why, that
    the address is fake, or that the person did anything. Anything else
    yields ``[]``.
    """
    if not isinstance(fact, Mapping) or fact.get("tenant_id") != tenant_id or not tenant_id:
        return []
    if fact.get("source_event_type") != "email_bounced" or fact.get("bounce_type") != "hard":
        return []
    fact_id = str(fact.get("fact_id") or "")
    recipient = str(fact.get("recipient_entity_id") or "")
    binding_id = str(fact.get("recipient_identity_binding_id") or "")
    if not (fact_id and recipient and binding_id):
        return []
    occurred_at = fact.get("occurred_at")
    if isinstance(occurred_at, datetime):
        occurred_at = occurred_at.isoformat()
    refs = [
        EvidenceRef(
            id=fact_id,
            type="event",
            source="services/api/journeys/comms/silver_comms_facts",
            uri=f"store://silver_comms_facts/{fact_id}",
            observedAt=_as_observed_at(observed_at, occurred_at),
        ),
        EvidenceRef(
            id=binding_id,
            type="entity",
            source="comms_provider_identities",
            uri=f"store://comms_provider_identities/{quote(binding_id, safe='')}",
        ),
    ]
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="recipient_hard_bounce", tenant_id=tenant_id, subject_kind="entity",
                subject_id=recipient, fact_id=fact_id,
            ),
            tenant_id=tenant_id,
            subject_kind="entity",
            subject_id=recipient,
            risk_dimension=RECIPIENT_HARD_BOUNCE_DIMENSION,
            claim_state=EpistemicStatus.OBSERVED,
            evidence_refs=refs,
            source=RECIPIENT_HARD_BOUNCE_SOURCE,
            detector_version="email_hard_bounce/1",
            observed_at=observed_at,
        )
    ]


def signal_from_geo_lookup(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
    source_event_id: Optional[str] = None,
) -> list[RiskSignal]:
    """Adapt a :class:`ingestion.ingestion.geo_provider.GeoLookup` into a signal.

    ``source_event_id`` is the SDK event whose request the lookup enriched; when
    given, the signal also cites that exact event (Location360 joins a person's
    place and its risk by that event).

    Only a ``ready`` lookup with a genuine datacenter likelihood (>0) yields a
    risk signal: the geographic dimension, ``inferred`` claim (geo enrichment is
    model/DB output, never a fact), score = ``datacenter_likelihood`` (0–1
    passthrough). A non-``ready`` lookup yields ``[]`` — no geo knowledge, and
    the raw IP is never persisted (only the coarse ASN is referenced).
    """
    if artifact is None:
        return []
    state = _field(artifact, "state")
    if state != "ready":
        return []
    likelihood = _field(artifact, "datacenter_likelihood", 0.0)
    try:
        likelihood = float(likelihood)
    except (TypeError, ValueError):
        likelihood = 0.0
    asn = _field(artifact, "asn")
    asn_class = _field(artifact, "asn_class")
    detector_version = _field(artifact, "provider_database_version")
    if likelihood <= 0.0:
        # Residential/unknown IP: no datacenter indicator — nothing risk-worthy
        # to claim (never emit a zero posing as risk).
        return []

    ref = EvidenceRef(
        id=_evidence_id(
            "geo", asn=asn, asn_class=asn_class, tenant_id=tenant_id
        ),
        type="event",
        source="geo.enrichment",
        observedAt=_as_observed_at(observed_at),
    )
    refs = [ref]
    event_identity: dict[str, str] = {}
    if isinstance(source_event_id, str) and source_event_id.strip():
        refs.append(EvidenceRef(
            id=source_event_id.strip(),
            type="event",
            source="ingestion.sdk_event",
            observedAt=_as_observed_at(observed_at),
        ))
        # Each enriched event is its own observation: signals are upserted by
        # id, so two places with the same ASN class must not collide.
        event_identity["source_event_id"] = source_event_id.strip()
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="geo",
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                dimension=GEO_DIMENSION,
                source="geo.enrichment",
                asn=asn,
                asn_class=asn_class,
                likelihood=likelihood,
                **event_identity,
            ),
            tenant_id=tenant_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            risk_dimension=GEO_DIMENSION,
            claim_state=EpistemicStatus.INFERRED,
            evidence_refs=refs,
            source="geo.enrichment",
            detector_version=detector_version,
            observed_at=observed_at,
            score=likelihood,
        )
    ]


#: Source of a signal that an agent ran outside its declared territory.
AGENT_EXECUTION_TERRITORY_SOURCE = "geo.agent_execution_territory"


AGENT_OPERATING_WINDOW_SOURCE = "agent.operating_window"
AGENT_OPERATING_WINDOW_DIMENSION = "agentic"


def signal_from_agent_operating_window(
    *,
    tenant_id: str,
    agent_id: str,
    deployment_id: str,
    window: Optional[dict],
    observed_at: Optional[datetime],
    source_event_id: Optional[str] = None,
) -> list[RiskSignal]:
    """An agent that acted outside its deployment's declared operating hours.

    No window declared, or no event time, yields ``[]``: nothing to judge.
    Inside the window yields ``[]``. Outside it, the agent (never its
    principal) gets one ``inferred`` agentic signal: a backlog or a manual
    run can explain it, so it marks a deviation to review, not misuse.
    """
    from actions.agent.operating_window import normalize_operating_window, within_operating_window

    if not (tenant_id and agent_id and deployment_id and observed_at is not None):
        return []
    try:
        declared = normalize_operating_window(window)
    except ValueError:
        return []
    if declared is None or within_operating_window(declared, observed_at):
        return []
    refs = [EvidenceRef(
        id=_evidence_id(
            "agent_operating_window", tenant_id=tenant_id, deployment_id=deployment_id,
            window=declared,
        ),
        type="entity",
        source=AGENT_OPERATING_WINDOW_SOURCE,
        uri=f"store://agent_deployments/{deployment_id}",
        observedAt=_as_observed_at(observed_at),
    )]
    event_identity: dict[str, str] = {}
    if isinstance(source_event_id, str) and source_event_id.strip():
        refs.append(EvidenceRef(
            id=source_event_id.strip(), type="event", source="ingestion.sdk_event",
            observedAt=_as_observed_at(observed_at),
        ))
        event_identity["source_event_id"] = source_event_id.strip()
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="agent_operating_window", tenant_id=tenant_id,
                subject_kind="agent", subject_id=agent_id, deployment_id=deployment_id,
                observed_at=_as_observed_at(observed_at) or "", **event_identity,
            ),
            tenant_id=tenant_id,
            subject_kind="agent",
            subject_id=agent_id,
            risk_dimension=AGENT_OPERATING_WINDOW_DIMENSION,
            claim_state=EpistemicStatus.INFERRED,
            evidence_refs=refs,
            source=AGENT_OPERATING_WINDOW_SOURCE,
            observed_at=observed_at,
            score=None,
        )
    ]


def signal_from_agent_execution_territory(
    *,
    tenant_id: str,
    agent_id: str,
    deployment_id: str,
    observed_country: Optional[str],
    authorized_countries: Sequence[str],
    observed_at: Optional[datetime] = None,
    source_event_id: Optional[str] = None,
) -> list[RiskSignal]:
    """An agent whose request came from outside its deployment's territory.

    The deployment declares the countries it may run from
    (``authorized_execution_countries``). A request's network place inside
    them is expected, even from a datacenter, and yields ``[]``. So does an
    undeclared territory (nothing to compare against) or an unknown country.
    Outside the territory, the agent (never its principal) gets one
    ``inferred`` geographic signal: the place is a network lookup, so it says
    a possible policy breach, not that the agent was compromised.
    """
    country = observed_country.strip().upper() if isinstance(observed_country, str) else ""
    declared = {c.strip().upper() for c in authorized_countries if isinstance(c, str)}
    if not (tenant_id and agent_id and deployment_id and country and declared):
        return []
    if country in declared:
        return []
    refs = [EvidenceRef(
        id=_evidence_id(
            "agent_execution_territory", tenant_id=tenant_id, deployment_id=deployment_id,
            country=country, territory=sorted(declared),
        ),
        type="entity",
        source=AGENT_EXECUTION_TERRITORY_SOURCE,
        uri=f"store://agent_deployments/{deployment_id}",
        observedAt=_as_observed_at(observed_at),
    )]
    event_identity: dict[str, str] = {}
    if isinstance(source_event_id, str) and source_event_id.strip():
        refs.append(EvidenceRef(
            id=source_event_id.strip(), type="event", source="ingestion.sdk_event",
            observedAt=_as_observed_at(observed_at),
        ))
        event_identity["source_event_id"] = source_event_id.strip()
    return [
        RiskSignal(
            signal_id=_signal_id(
                producer="agent_execution_territory", tenant_id=tenant_id,
                subject_kind="agent", subject_id=agent_id, deployment_id=deployment_id,
                country=country, **event_identity,
            ),
            tenant_id=tenant_id,
            subject_kind="agent",
            subject_id=agent_id,
            risk_dimension=GEO_DIMENSION,
            claim_state=EpistemicStatus.INFERRED,
            evidence_refs=refs,
            source=AGENT_EXECUTION_TERRITORY_SOURCE,
            observed_at=observed_at,
            score=None,
        )
    ]


def signal_from_behavioral_scan(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a :func:`intelligence.behavioral.engines.run_full_behavioral_scan` dict.

    Each computed behavioral family (non-``None`` scan row) becomes a ``derived``
    RiskSignal on its converged risk dimension. The engine marks its heuristic
    numerics ``calibrated: False``, so no uncalibrated score is promoted to a
    calibrated 0–1 risk score — ``score=None`` with the row's engine confidence
    when the engine supplied one.
    """
    if artifact is None:
        return []
    signals_dict = _field(artifact, "signals") or {}
    scanned_at = _field(artifact, "scanned_at")
    signals: list[RiskSignal] = []
    index = 0
    for family, row in signals_dict.items():
        if row is None:
            continue
        if not isinstance(row, Mapping):
            continue
        dimension = _BEHAVIORAL_FAMILY_DIMENSIONS.get(
            str(family), "behavioral"
        )
        confidence = row.get("confidence")
        confidence = (
            float(confidence)
            if isinstance(confidence, (int, float)) and 0.0 <= float(confidence) <= 1.0
            else None
        )
        ref = EvidenceRef(
            id=_evidence_id(
                "behavioral", family=family, index=index, tenant_id=tenant_id
            ),
            type="model_output",
            source="behavioral.engines",
            observedAt=_as_observed_at(observed_at, scanned_at),
            confidence=confidence,
        )
        signals.append(
            RiskSignal(
                signal_id=_signal_id(
                    producer="behavioral",
                    tenant_id=tenant_id,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    dimension=dimension,
                    source="behavioral.engines",
                    family=family,
                    index=index,
                ),
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                risk_dimension=dimension,
                claim_state=EpistemicStatus.DERIVED,
                confidence=confidence,
                evidence_refs=[ref],
                source="behavioral.engines",
                observed_at=observed_at,
            )
        )
        index += 1
    return signals


def signal_from_trust_vector(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a trust vector into risk signals per observed trust dimension.

    Accepts a :class:`shared.scoring.trust_vector.TrustVector` or its
    ``to_dict()`` snapshot. A TRUST value is not a RISK value: for the trust
    dimensions whose high value means high trust, the risk posture is
    ``1 - value``; ``automation_likelihood`` is already risk-positive (high
    automation = high risk) and passes through. Only ``observed`` dimensions
    with real coverage contribute — a prior-backed unobserved dimension never
    renders as a fabricated risk score.
    """
    if artifact is None:
        return []
    if isinstance(artifact, Mapping):
        dims = artifact.get("dimensions") or {}
        weights_version = artifact.get("weights_version")
    else:
        dims = getattr(artifact, "dimensions", None)
        dims = dims() if callable(dims) else (dims or {})
        weights_version = getattr(artifact, "weights_version", None)

    signals: list[RiskSignal] = []
    for trust_dim in sorted(dims):
        raw = dims[trust_dim]
        if isinstance(raw, Mapping):
            value = raw.get("value")
            observed = raw.get("observed", False)
            coverage = raw.get("coverage")
        else:
            value = getattr(raw, "value", None)
            observed = getattr(raw, "observed", False)
            coverage = getattr(raw, "coverage", None)
        if not observed or coverage in (None, "missing"):
            continue
        if not isinstance(value, (int, float)):
            continue
        value = float(value)
        value = max(0.0, min(1.0, value))
        # Trust is NOT risk: a high trust-positive dimension (e.g. strong
        # identity_assurance) is a LOW risk posture, so risk inverts it
        # (1 - value). ``automation_likelihood`` is already risk-positive (high
        # automation = high risk) and passes through unconverted.
        risk_value = (1.0 - value) if trust_dim in _TRUST_RISK_INVERTED else value
        risk_dim = _TRUST_DIMENSION_MAP.get(trust_dim, "reputation")
        risk_value = round(max(0.0, min(1.0, risk_value)), 4)
        ref = EvidenceRef(
            id=_evidence_id(
                "trust", trust_dim=trust_dim, tenant_id=tenant_id
            ),
            type="model_output",
            source="trust.vector",
            observedAt=_as_observed_at(observed_at),
        )
        signals.append(
            RiskSignal(
                signal_id=_signal_id(
                    producer="trust",
                    tenant_id=tenant_id,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    dimension=risk_dim,
                    source="trust.vector",
                    trust_dim=trust_dim,
                    trust_value=round(value, 4),
                ),
                tenant_id=tenant_id,
                subject_kind=subject_kind,
                subject_id=subject_id,
                risk_dimension=risk_dim,
                claim_state=EpistemicStatus.DERIVED,
                evidence_refs=[ref],
                source="trust.vector",
                detector_version=weights_version,
                observed_at=observed_at,
                score=risk_value,
            )
        )
    return signals


# ═══════════════════════════════════════════════════════════════════════════
# Dispatcher + bundle orchestration
# ═══════════════════════════════════════════════════════════════════════════

def signal_from_agent_behavior(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt an agent behavior artifact (see ``agent_behavior_signals``).

    Only agent subjects are accepted: behavior evidence about an agent never
    becomes a signal about a person.
    """
    if artifact is None:
        return []
    if subject_kind != "agent":
        raise ValueError("agent behavior evidence applies to agent subjects only")
    from .agent_behavior_signals import (
        signals_from_adversarial, signals_from_authority_checks,
        signals_from_behavior_model, signals_from_drift,
    )

    out: list[RiskSignal] = []
    model = _field(artifact, "model")
    if model:
        if model.get("agent_ref") != subject_id:
            raise ValueError("behavior model subject does not match the risk subject")
        out.extend(signals_from_behavior_model(tenant_id, model))
    out.extend(signals_from_authority_checks(tenant_id, subject_id, _field(artifact, "authority_checks") or []))
    out.extend(signals_from_adversarial(tenant_id, subject_id, _field(artifact, "adversarial") or []))
    drift = _field(artifact, "drift")
    if drift:
        out.extend(signals_from_drift(tenant_id, subject_id, drift))
    if observed_at is not None:
        out = [sig.model_copy(update={"observed_at": observed_at}) for sig in out]
    return out


def signals_from_agent_lineage_fanout(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a principal's lineage summary (see ``fanout``).

    The subject is the principal. Only behavioral triggers produce a signal, so a
    large clean fleet converges to none, and nothing is asserted about any
    individual agent or anyone downstream.
    """
    if artifact is None:
        return []
    if subject_kind == "agent":
        raise ValueError("fan-out evidence applies to principal subjects, not agents")
    summary = _field(artifact, "summary")
    if summary.get("principal_entity_id") != subject_id or summary.get("tenant_id") != tenant_id:
        raise ValueError("lineage summary does not match the risk subject")
    from .fanout import assess_principal, signals_from_assessment

    assessment = assess_principal(summary, clusters=_field(artifact, "clusters") or [])
    out = signals_from_assessment(summary, assessment, subject_kind=subject_kind)
    if observed_at is not None:
        out = [sig.model_copy(update={"observed_at": observed_at}) for sig in out]
    return out


def signals_from_discovered_pattern(
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Adapt a reviewer-confirmed discovered pattern (see ``pattern_discovery``).

    Unreviewed candidates converge to no signals; confirmed and promoted
    patterns yield ``attributed`` signals, never ``verified`` ones.
    """
    from intelligence.pattern_discovery.projections import signals_from_pattern

    return signals_from_pattern(
        artifact, subject_kind=subject_kind, subject_id=subject_id,
        tenant_id=tenant_id, observed_at=observed_at,
    )


_PRODUCER_ADAPTERS: Mapping[str, Any] = {
    "fraud": signal_from_fraud_result,
    "fraud_network": signals_from_fraud_network_evidence,
    "device_risk": signal_from_device_risk,
    "geo": signal_from_geo_lookup,
    "behavioral": signal_from_behavioral_scan,
    "trust": signal_from_trust_vector,
    "agent_behavior": signal_from_agent_behavior,
    "agent_lineage_fanout": signals_from_agent_lineage_fanout,
    "pattern_discovery": signals_from_discovered_pattern,
}


def adapt_producer_signal(
    producer: str,
    artifact: Any,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Run one producer artifact through its convergence adapter.

    Raises ``KeyError`` (listing the known producers) for an unknown producer —
    a misspelled producer can never silently converge to no signals.
    """
    try:
        adapter = _PRODUCER_ADAPTERS[producer]
    except KeyError:
        raise KeyError(
            f"Unknown producer {producer!r}. Known producers: {sorted(KNOWN_PRODUCERS)}"
        ) from None
    return adapter(
        artifact,
        subject_kind=subject_kind,
        subject_id=subject_id,
        tenant_id=tenant_id,
        observed_at=observed_at,
    )


def signals_from_evidence_bundle(
    bundle: RiskEvidenceBundle,
    *,
    subject_kind: str,
    subject_id: str,
    tenant_id: str,
    observed_at: Optional[datetime] = None,
) -> list[RiskSignal]:
    """Converge every producer artifact in ``bundle`` into RiskSignals.

    Runs the dispatcher over the present fields in a fixed order so identical
    evidence yields an identical, deterministically ordered signal list.
    """
    signals: list[RiskSignal] = []
    if bundle.fraud_result is not None:
        signals.extend(
            adapt_producer_signal(
                "fraud",
                bundle.fraud_result,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.fraud_network_signals:
        signals.extend(
            adapt_producer_signal(
                "fraud_network",
                bundle.fraud_network_signals,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.device_risk is not None:
        signals.extend(
            adapt_producer_signal(
                "device_risk",
                bundle.device_risk,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.geo_lookup is not None:
        signals.extend(
            adapt_producer_signal(
                "geo",
                bundle.geo_lookup,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.behavioral_scan is not None:
        signals.extend(
            adapt_producer_signal(
                "behavioral",
                bundle.behavioral_scan,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.agent_behavior is not None:
        signals.extend(
            adapt_producer_signal(
                "agent_behavior",
                bundle.agent_behavior,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.agent_lineage_fanout is not None:
        signals.extend(
            adapt_producer_signal(
                "agent_lineage_fanout",
                bundle.agent_lineage_fanout,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    if bundle.trust_vector is not None:
        signals.extend(
            adapt_producer_signal(
                "trust",
                bundle.trust_vector,
                subject_kind=subject_kind,
                subject_id=subject_id,
                tenant_id=tenant_id,
                observed_at=observed_at,
            )
        )
    return signals


__all__ = [
    "DELEGATION_DENIAL_DIMENSION",
    "REPORTED_AGENT_RISK_SOURCE",
    "signal_from_reported_agent_risk",
    "REPORTED_CHARGEBACK_DIMENSION",
    "REPORTED_CHARGEBACK_SOURCE",
    "signal_from_reported_chargeback",
    "RECIPIENT_HARD_BOUNCE_DIMENSION",
    "RECIPIENT_HARD_BOUNCE_SOURCE",
    "signal_from_recipient_hard_bounce",
    "DISPUTED_PRODUCT_ORDER_SOURCE",
    "signal_from_disputed_product_order",
    "SUPPORT_CASE_ESCALATION_DIMENSION",
    "SUPPORT_CASE_ESCALATION_SOURCE",
    "signal_from_support_case_escalation",
    "DEVICE_RISK_DIMENSION",
    "GEO_DIMENSION",
    "FraudNetworkSignalEvidence",
    "KNOWN_PRODUCERS",
    "RiskEvidenceBundle",
    "adapt_producer_signal",
    "signal_from_agent_behavior",
    "signal_from_behavioral_scan",
    "signal_from_delegation_denial",
    "signal_from_device_risk",
    "signal_from_fraud_result",
    "signal_from_geo_lookup",
    "AGENT_EXECUTION_TERRITORY_SOURCE",
    "signal_from_agent_execution_territory",
    "AGENT_OPERATING_WINDOW_SOURCE",
    "signal_from_agent_operating_window",
    "signal_from_trust_vector",
    "signals_from_evidence_bundle",
    "signals_from_fraud_network_evidence",
]


ROUND_TRIP_TRANSFER_DIMENSION = "transaction"
ROUND_TRIP_TRANSFER_SOURCE = "flow_trace.round_trip"


def signals_from_round_trip_transfers(
    path_nodes: list[str],
    transfers: list[Mapping[str, Any]],
    *,
    tenant_id: str,
    path_id: str,
) -> list[RiskSignal]:
    """Each entity on a closed transfer cycle (funds returned to their origin).

    ``path_nodes`` is a flow-trace cycle path (first node == last node) and
    ``transfers`` is the one exact canonical transfer for each consecutive
    pair, in order. Every distinct entity on the cycle, and the cycle path
    itself (``contagion_path:<path_id>``), gets one ``derived``
    ``transaction`` signal citing all the cycle's transfers. Its score is the
    measured return ratio: the amount that came back to the origin over the
    amount that left it (capped at 1), only when every transfer moves the same
    asset; otherwise ``None``. A round trip is a pattern, never proof of
    layering or wash activity. Anything but an exact, time-ordered cycle
    yields ``[]``.
    """
    if (
        not tenant_id
        or not path_id
        or len(path_nodes) < 3
        or path_nodes[0] != path_nodes[-1]
        or len(transfers) != len(path_nodes) - 1
    ):
        return []
    refs: list[EvidenceRef] = []
    times: list[datetime] = []
    amounts: list[float] = []
    assets: set[str] = set()
    for (src, dst), transfer in zip(zip(path_nodes, path_nodes[1:]), transfers):
        transfer_id = transfer.get("transfer_id")
        occurred = transfer.get("occurred_at")
        try:
            occurred_at = datetime.fromisoformat(str(occurred).replace("Z", "+00:00"))
            amount = float(transfer.get("amount"))
        except (TypeError, ValueError):
            return []
        if (
            transfer.get("tenant_id") != tenant_id
            or transfer.get("from_entity_id") != src
            or transfer.get("to_entity_id") != dst
            or not isinstance(transfer_id, str)
            or not transfer_id.strip()
            or occurred_at.tzinfo is None
            or not math.isfinite(amount)
            or amount <= 0
        ):
            return []
        assets.add(str(transfer.get("asset_id") or ""))
        times.append(occurred_at)
        amounts.append(amount)
        refs.append(EvidenceRef(
            id=transfer_id,
            type="transaction",
            source="transfers",
            observedAt=occurred_at.isoformat(),
            uri=f"store://transfers/{transfer_id}",
        ))
    if any(earlier > later for earlier, later in zip(times, times[1:])):
        return []
    score = min(1.0, amounts[-1] / amounts[0]) if len(assets) == 1 and "" not in assets else None
    observed_at = max(times).isoformat()
    signals: list[RiskSignal] = []
    for entity_id in dict.fromkeys(path_nodes):
        signals.append(RiskSignal(
            signal_id=_signal_id(
                producer="round_trip_transfers", tenant_id=tenant_id, subject_kind="entity",
                subject_id=entity_id, transfer_ids=[r.id for r in refs],
            ),
            tenant_id=tenant_id,
            subject_kind="entity",
            subject_id=entity_id,
            risk_dimension=ROUND_TRIP_TRANSFER_DIMENSION,
            claim_state=EpistemicStatus.DERIVED,
            evidence_refs=list(refs),
            source=ROUND_TRIP_TRANSFER_SOURCE,
            detector_version="round_trip_transfers/1",
            score=score,
            observed_at=observed_at,
        ))
    # The cycle itself is a contagion-path subject with the same evidence.
    signals.append(RiskSignal(
        signal_id=_signal_id(
            producer="round_trip_transfers", tenant_id=tenant_id, subject_kind="contagion_path",
            subject_id=path_id, transfer_ids=[r.id for r in refs],
        ),
        tenant_id=tenant_id,
        subject_kind="contagion_path",
        subject_id=path_id,
        risk_dimension=ROUND_TRIP_TRANSFER_DIMENSION,
        claim_state=EpistemicStatus.DERIVED,
        evidence_refs=list(refs),
        source=ROUND_TRIP_TRANSFER_SOURCE,
        detector_version="round_trip_transfers/1",
        score=score,
        observed_at=observed_at,
    ))
    return signals


DELEGATED_FANOUT_SOURCE = "aether.fraud.detector.delegation"
DELEGATED_FANOUT_DIMENSION = "agentic"
#: Distinct transfer recipients under one delegation at which an agent's
#: fan-out is flagged (the fraud-network detector's own threshold).
DELEGATED_FANOUT_MIN_TARGETS = 5


def _instant(value: Any) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


def signal_from_delegated_transfer_fanout(
    delegation: Mapping[str, Any],
    transfers: list[Mapping[str, Any]],
    *,
    tenant_id: str,
    agent_id: str,
) -> list[RiskSignal]:
    """An agent fanning transfers out to many recipients under one delegation.

    ``delegation`` is the recorded grant whose grantee is ``agent_id``;
    ``transfers`` are the persisted transfers attributed to that agent under
    that delegation. Only transfers that occurred while the grant was active
    count. When they reach :data:`DELEGATED_FANOUT_MIN_TARGETS` distinct
    recipients, the agent gets one ``derived`` ``agentic`` signal citing the
    delegation (a ``relationship`` ref) and every counted transfer, with
    ``score=None``: fan-out is a pattern worth review, never proof of abuse.
    Anything else yields ``[]``.
    """
    delegation_id = delegation.get("delegation_id")
    if (
        not tenant_id
        or not agent_id
        or not isinstance(delegation_id, str)
        or not delegation_id.strip()
        or delegation.get("tenant_id") != tenant_id
        or delegation.get("grantee_entity_id") != agent_id
    ):
        return []
    starts_at = _instant(delegation.get("starts_at"))
    if starts_at is None:
        return []
    ends_at = _instant(delegation.get("ends_at")) if delegation.get("ends_at") else None
    revoked_at = _instant(delegation.get("revoked_at")) if delegation.get("revoked_at") else None
    counted: dict[str, tuple[datetime, Mapping[str, Any]]] = {}
    for transfer in transfers:
        transfer_id = transfer.get("transfer_id")
        occurred_at = _instant(transfer.get("occurred_at"))
        if (
            transfer.get("tenant_id") != tenant_id
            or transfer.get("attributed_agent_id") != agent_id
            or transfer.get("delegation_id") != delegation_id
            or not isinstance(transfer_id, str)
            or not transfer_id.strip()
            or not isinstance(transfer.get("to_entity_id"), str)
            or not transfer["to_entity_id"].strip()
            or occurred_at is None
            or occurred_at < starts_at
            or (ends_at is not None and occurred_at >= ends_at)
            or (revoked_at is not None and occurred_at >= revoked_at)
        ):
            continue
        counted[transfer_id] = (occurred_at, transfer)
    recipients = {row["to_entity_id"] for _, row in counted.values()}
    if len(recipients) < DELEGATED_FANOUT_MIN_TARGETS:
        return []
    ordered = sorted(counted.items(), key=lambda item: (item[1][0], item[0]))
    refs = [EvidenceRef(
        id=delegation_id,
        type="relationship",
        source=DELEGATED_FANOUT_SOURCE,
        observedAt=starts_at.isoformat(),
        uri=f"store://delegations/{delegation_id}",
    )]
    refs.extend(
        EvidenceRef(
            id=transfer_id,
            type="transaction",
            source="transfers",
            observedAt=occurred_at.isoformat(),
            uri=f"store://transfers/{transfer_id}",
        )
        for transfer_id, (occurred_at, _row) in ordered
    )
    return [RiskSignal(
        signal_id=_signal_id(
            producer="delegated_transfer_fanout", tenant_id=tenant_id, subject_kind="agent",
            subject_id=agent_id, delegation_id=delegation_id,
            transfer_ids=[transfer_id for transfer_id, _ in ordered],
        ),
        tenant_id=tenant_id,
        subject_kind="agent",
        subject_id=agent_id,
        risk_dimension=DELEGATED_FANOUT_DIMENSION,
        claim_state=EpistemicStatus.DERIVED,
        evidence_refs=refs,
        source=DELEGATED_FANOUT_SOURCE,
        detector_version="delegated_transfer_fanout/1",
        observed_at=ordered[-1][1][0],
    )]
