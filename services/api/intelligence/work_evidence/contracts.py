"""WO-17 work evidence contracts (ADR-014).

The closed vocabularies live in ``packages/shared/contracts/work-evidence-vocabulary.json``
so the API and the web app read one list. This module loads them once and
defines the records every other module passes around.

Roles (ADR-012, ADR-014): the tenant's systems and the marketplaces execute,
approve and pay for agent work. Aether records what they report, verifies what
independent evidence allows, and assesses each attempt against the grant that
was recorded elsewhere. Nothing here executes, approves, pays or writes to a
tenant's systems; a reviewer verdict recorded in Aether is a tenant annotation.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional
from shared.temporal.instant import MIN_INSTANT

CONTRACT_VERSION = "2026-12-17"
RUBRIC_VERSION = "payment-exception-v1"

_CONTRACT = Path(__file__).resolve().parents[4] / "packages" / "shared" / "contracts" / "work-evidence-vocabulary.json"


@lru_cache(maxsize=1)
def vocabulary() -> dict[str, Any]:
    return json.loads(_CONTRACT.read_text(encoding="utf-8"))


def _ids(key: str) -> frozenset[str]:
    value = vocabulary()[key]
    return frozenset(value if isinstance(value, list) else value.keys())


ENTITLEMENT: str = vocabulary()["entitlement"]
EXCEPTION_CLASSES = _ids("exception_classes")
REASON_CODES = _ids("reason_codes")
CASE_STATES = _ids("case_states")
CASE_EVENT_KINDS = _ids("case_event_kinds")
CASE_EVENT_SOURCES = _ids("case_event_sources")
GRANT_STATES = _ids("grant_states")
SCOPE_VERDICTS = _ids("scope_verdicts")
ATTEMPT_STATES = _ids("attempt_states")
EVALUATOR_VERDICTS = _ids("evaluator_verdicts")
EVALUATOR_CHECKS = tuple(vocabulary()["evaluator_checks"])
REVIEW_VERDICTS = _ids("review_verdicts")
VERDICT_SOURCES = _ids("verdict_sources")
COST_KINDS = _ids("cost_kinds")
COST_VERIFICATION = _ids("cost_verification")
EVIDENCE_GRADES = tuple(vocabulary()["evidence_grades"])
EXPORT_FORMATS = _ids("export_formats")
MARKETPLACE_ROLES = _ids("marketplace_roles")
COHORTS = frozenset({"agent", "baseline"})
SCORECARD_MIN_SAMPLE: int = int(vocabulary()["scorecard_min_sample"])

MAX_REF_CHARS = 256
MAX_REFS = 50
MAX_TEXT_CHARS = 2000


class ContractError(ValueError):
    """A record does not satisfy the WO-17 contract."""


# ------------------------------------------------------------------ helpers

def canonical_json(value: Any) -> str:
    """One byte-stable JSON form: sorted keys, no spaces, UTF-8 kept."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def digest(*parts: Any) -> str:
    return hashlib.sha256("\x1f".join("" if p is None else str(p) for p in parts).encode("utf-8")).hexdigest()[:24]


def parse_time(value: Any, name: str) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value or "").strip()
        if not text:
            raise ContractError(f"{name} is required")
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ContractError(f"{name} must be an ISO-8601 time") from exc
    if dt.tzinfo is None:
        raise ContractError(f"{name} must carry a UTC offset")
    return dt.astimezone(timezone.utc)


def instant_key(value: Any) -> datetime:
    """A sort key that orders timestamps as instants (text order breaks on fractional seconds)."""
    try:
        return parse_time(value, "time")
    except ContractError:
        return MIN_INSTANT


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def optional_time(value: Any, name: str) -> Optional[str]:
    return None if value in (None, "") else iso(parse_time(value, name))


def ref(value: Any, name: str, *, required: bool = True) -> Optional[str]:
    text = "" if value is None else str(value).strip()
    if not text:
        if required:
            raise ContractError(f"{name} is required")
        return None
    if len(text) > MAX_REF_CHARS:
        raise ContractError(f"{name} is longer than {MAX_REF_CHARS} characters")
    return text


def refs(values: Any, name: str) -> tuple[str, ...]:
    items = list(values or ())
    if len(items) > MAX_REFS:
        raise ContractError(f"{name} holds more than {MAX_REFS} references")
    return tuple(dict.fromkeys(ref(v, name) for v in items))  # type: ignore[misc]


def amount(value: Any, name: str) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ContractError(f"{name} must be a decimal amount") from exc
    if not number.is_finite():
        raise ContractError(f"{name} must be finite")
    return format(number.normalize(), "f") if number != 0 else "0"


def text(value: Any, name: str) -> Optional[str]:
    if value in (None, ""):
        return None
    out = str(value).strip()
    if len(out) > MAX_TEXT_CHARS:
        raise ContractError(f"{name} is longer than {MAX_TEXT_CHARS} characters")
    return out


def _one_of(value: Any, allowed: frozenset[str], name: str) -> str:
    if value not in allowed:
        raise ContractError(f"unknown {name} {value!r}")
    return str(value)


# ------------------------------------------------------------------ records

# Provider reference kinds a case may name: the ledger fact kinds the packet resolves them against.
PROVIDER_REF_KINDS = ("order", "payment", "refund")

@dataclass(frozen=True)
class WorkCase:
    """One payment exception, bound to exact provider references.

    A materially changed scope (class, order reference, provider references,
    rubric, cost cap or reviewer policy) is a new ``revision``; attempts bind to
    the revision they worked on.
    """

    case_id: str
    exception_class: str
    commerce_order_ref: str
    opened_at: str
    revision: int = 1
    provider_refs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    sponsor_ref: Optional[str] = None
    requester_ref: Optional[str] = None
    external_case_ref: Optional[str] = None
    due_at: Optional[str] = None
    rubric_version: str = RUBRIC_VERSION
    cost_cap: Optional[str] = None
    currency: Optional[str] = None
    reviewer_policy: Optional[str] = None
    state: str = "open"
    # ``baseline``: a historical case handled by hand, imported for the scorecard's comparison cohort.
    cohort: str = "agent"

    MATERIAL = ("exception_class", "commerce_order_ref", "provider_refs", "rubric_version", "cost_cap",
                "currency", "reviewer_policy")

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "WorkCase":
        provider_refs = {str(k): refs(v, f"provider_refs.{k}") for k, v in (d.get("provider_refs") or {}).items()}
        unknown = sorted(set(provider_refs) - set(PROVIDER_REF_KINDS))
        if unknown:
            # Only kinds the evidence packet can resolve; another kind would be reported missing forever.
            raise ContractError(f"provider_refs kinds must be one of {', '.join(PROVIDER_REF_KINDS)} "
                                f"(got {', '.join(unknown)}); a charge or payment intent id is a payment")
        currency = d.get("currency")
        return WorkCase(
            case_id=ref(d.get("case_id"), "case_id"),  # type: ignore[arg-type]
            exception_class=_one_of(d.get("exception_class"), EXCEPTION_CLASSES, "exception_class"),
            commerce_order_ref=ref(d.get("commerce_order_ref"), "commerce_order_ref"),  # type: ignore[arg-type]
            opened_at=iso(parse_time(d.get("opened_at"), "opened_at")),
            revision=int(d.get("revision") or 1),
            provider_refs=provider_refs,
            sponsor_ref=ref(d.get("sponsor_ref"), "sponsor_ref", required=False),
            requester_ref=ref(d.get("requester_ref"), "requester_ref", required=False),
            external_case_ref=ref(d.get("external_case_ref"), "external_case_ref", required=False),
            due_at=optional_time(d.get("due_at"), "due_at"),
            rubric_version=ref(d.get("rubric_version") or RUBRIC_VERSION, "rubric_version"),  # type: ignore[arg-type]
            cost_cap=amount(d["cost_cap"], "cost_cap") if d.get("cost_cap") not in (None, "") else None,
            currency=str(currency).upper()[:12] if currency else None,
            reviewer_policy=ref(d.get("reviewer_policy"), "reviewer_policy", required=False),
            state=_one_of(d.get("state") or "open", CASE_STATES, "case state"),
            cohort=_one_of(d.get("cohort") or "agent", COHORTS, "cohort"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"case_id": self.case_id, "exception_class": self.exception_class,
                "commerce_order_ref": self.commerce_order_ref, "opened_at": self.opened_at,
                "revision": self.revision, "provider_refs": {k: list(v) for k, v in self.provider_refs.items()},
                "sponsor_ref": self.sponsor_ref, "requester_ref": self.requester_ref,
                "external_case_ref": self.external_case_ref, "due_at": self.due_at,
                "rubric_version": self.rubric_version, "cost_cap": self.cost_cap, "currency": self.currency,
                "reviewer_policy": self.reviewer_policy, "state": self.state, "cohort": self.cohort}

    def material(self) -> dict[str, Any]:
        d = self.to_dict()
        return {k: d[k] for k in self.MATERIAL}


@dataclass(frozen=True)
class ObservedGrant:
    """Authority granted elsewhere (the tenant's identity and access systems), as observed.

    Aether never issues, widens or enforces a grant; it records the grant and
    assesses attempts against it after the fact.
    """

    grant_id: str
    grantor_ref: str
    grantee_agent_ref: str
    actions: tuple[str, ...]
    resources: tuple[str, ...]
    issued_at: str
    expires_at: Optional[str] = None
    revoked_at: Optional[str] = None
    audience: Optional[str] = None
    parent_grant_id: Optional[str] = None
    policy_version: Optional[str] = None
    decision_id: Optional[str] = None
    source_ref: Optional[str] = None

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "ObservedGrant":
        actions = refs(d.get("actions"), "actions")
        if not actions:
            raise ContractError("a grant names at least one action")
        resources = refs(d.get("resources"), "resources")
        if not resources:
            raise ContractError("a grant names at least one resource")
        grant = ObservedGrant(
            grant_id=ref(d.get("grant_id"), "grant_id"),  # type: ignore[arg-type]
            grantor_ref=ref(d.get("grantor_ref"), "grantor_ref"),  # type: ignore[arg-type]
            grantee_agent_ref=ref(d.get("grantee_agent_ref"), "grantee_agent_ref"),  # type: ignore[arg-type]
            actions=actions, resources=resources,
            issued_at=iso(parse_time(d.get("issued_at"), "issued_at")),
            expires_at=optional_time(d.get("expires_at"), "expires_at"),
            revoked_at=optional_time(d.get("revoked_at"), "revoked_at"),
            audience=ref(d.get("audience"), "audience", required=False),
            parent_grant_id=ref(d.get("parent_grant_id"), "parent_grant_id", required=False),
            policy_version=ref(d.get("policy_version"), "policy_version", required=False),
            decision_id=ref(d.get("decision_id"), "decision_id", required=False),
            source_ref=ref(d.get("source_ref"), "source_ref", required=False),
        )
        if grant.expires_at and parse_time(grant.expires_at, "expires_at") <= parse_time(grant.issued_at, "issued_at"):
            raise ContractError("expires_at must be after issued_at")
        return grant

    def to_dict(self) -> dict[str, Any]:
        return {"grant_id": self.grant_id, "grantor_ref": self.grantor_ref,
                "grantee_agent_ref": self.grantee_agent_ref, "actions": list(self.actions),
                "resources": list(self.resources), "issued_at": self.issued_at, "expires_at": self.expires_at,
                "revoked_at": self.revoked_at, "audience": self.audience, "parent_grant_id": self.parent_grant_id,
                "policy_version": self.policy_version, "decision_id": self.decision_id,
                "source_ref": self.source_ref}

    def state_at(self, at: datetime) -> str:
        if self.revoked_at and parse_time(self.revoked_at, "revoked_at") <= at:
            return "revoked"
        if self.expires_at and parse_time(self.expires_at, "expires_at") <= at:
            return "expired"
        if parse_time(self.issued_at, "issued_at") > at:
            return "unknown"
        return "active"


@dataclass(frozen=True)
class ObservedAction:
    """One action the agent was observed taking (from the executor, a provider or a trace)."""

    action: str
    resource: str
    at: str
    tenant_id: Optional[str] = None  # the tenant the provider says owns the resource, when it says
    source_ref: Optional[str] = None

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "ObservedAction":
        return ObservedAction(action=ref(d.get("action"), "action"),  # type: ignore[arg-type]
                              resource=ref(d.get("resource"), "resource"),  # type: ignore[arg-type]
                              at=iso(parse_time(d.get("at"), "action at")),
                              tenant_id=ref(d.get("tenant_id"), "action tenant_id", required=False),
                              source_ref=ref(d.get("source_ref"), "source_ref", required=False))

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action, "resource": self.resource, "at": self.at, "tenant_id": self.tenant_id,
                "source_ref": self.source_ref}


def _check_artifact(artifact: Mapping[str, Any]) -> None:
    """The fields the evaluator reads must have the shapes it reads; anything else is refused at intake."""
    scalar = (str, int, float)
    cited = artifact.get("refs")
    if cited is not None:
        if isinstance(cited, Mapping):
            for vs in cited.values():
                if not (isinstance(vs, scalar) or (isinstance(vs, list) and all(isinstance(v, scalar) for v in vs))):
                    raise ContractError("artifact refs map values must be strings or lists of strings")
        elif not (isinstance(cited, list) and all(isinstance(v, scalar) for v in cited)):
            raise ContractError("artifact refs must be a list of strings or a map of kind to refs")
    codes = artifact.get("reason_codes")
    if codes is not None and not (isinstance(codes, list) and all(isinstance(c, str) for c in codes)):
        raise ContractError("artifact reason_codes must be a list of strings")
    for key in ("exception_class", "currency"):
        if artifact.get(key) is not None and not isinstance(artifact[key], str):
            raise ContractError(f"artifact {key} must be a string")
    diff = artifact.get("difference")
    if diff is not None and (isinstance(diff, bool) or not isinstance(diff, scalar)):
        raise ContractError("artifact difference must be a number or a decimal string")


@dataclass(frozen=True)
class WorkAttempt:
    """One agent's attempt at one case revision, as reported by a trusted executor or connector."""

    attempt_id: str
    case_id: str
    case_revision: int
    agent_ref: str
    started_at: str
    state: str = "finished"
    finished_at: Optional[str] = None
    deployment_ref: Optional[str] = None
    agent_version: Optional[str] = None
    idempotency_key: Optional[str] = None
    grant_id: Optional[str] = None
    task_ref: Optional[str] = None
    trace_id: Optional[str] = None
    #: What ran the agent (``claude-code``, ``codex``, the tenant's own runner) and the model it reported.
    harness: Optional[str] = None
    model: Optional[str] = None
    artifact: Mapping[str, Any] = field(default_factory=dict)
    actions: tuple[ObservedAction, ...] = ()

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "WorkAttempt":
        actions = tuple(ObservedAction.from_dict(a) for a in (d.get("actions") or ()))
        if len(actions) > 500:
            raise ContractError("an attempt reports at most 500 actions")
        artifact = dict(d.get("artifact") or {})
        if len(canonical_json(artifact)) > 64_000:
            raise ContractError("the artifact is larger than 64 KB")
        _check_artifact(artifact)
        attempt = WorkAttempt(
            attempt_id=ref(d.get("attempt_id"), "attempt_id"),  # type: ignore[arg-type]
            case_id=ref(d.get("case_id"), "case_id"),  # type: ignore[arg-type]
            case_revision=int(d.get("case_revision") or 1),
            agent_ref=ref(d.get("agent_ref"), "agent_ref"),  # type: ignore[arg-type]
            started_at=iso(parse_time(d.get("started_at"), "started_at")),
            state=_one_of(d.get("state") or "finished", ATTEMPT_STATES, "attempt state"),
            finished_at=optional_time(d.get("finished_at"), "finished_at"),
            deployment_ref=ref(d.get("deployment_ref"), "deployment_ref", required=False),
            agent_version=ref(d.get("agent_version"), "agent_version", required=False),
            idempotency_key=ref(d.get("idempotency_key"), "idempotency_key", required=False),
            grant_id=ref(d.get("grant_id"), "grant_id", required=False),
            task_ref=ref(d.get("task_ref"), "task_ref", required=False),
            trace_id=ref(d.get("trace_id"), "trace_id", required=False),
            harness=ref(d.get("harness"), "harness", required=False), model=ref(d.get("model"), "model", required=False),
            artifact=artifact, actions=actions,
        )
        if attempt.finished_at and parse_time(attempt.finished_at, "finished_at") < parse_time(
                attempt.started_at, "started_at"):
            raise ContractError("finished_at is before started_at")
        return attempt

    @property
    def artifact_digest(self) -> str:
        return sha256_digest(dict(self.artifact))

    def to_dict(self) -> dict[str, Any]:
        return {"attempt_id": self.attempt_id, "case_id": self.case_id, "case_revision": self.case_revision,
                "agent_ref": self.agent_ref, "started_at": self.started_at, "state": self.state,
                "finished_at": self.finished_at, "deployment_ref": self.deployment_ref,
                "agent_version": self.agent_version, "idempotency_key": self.idempotency_key,
                "grant_id": self.grant_id, "task_ref": self.task_ref, "trace_id": self.trace_id,
                "harness": self.harness, "model": self.model,
                "artifact": dict(self.artifact), "artifact_digest": self.artifact_digest,
                "actions": [a.to_dict() for a in self.actions]}


@dataclass(frozen=True)
class ReviewVerdict:
    """A tenant reviewer's verdict on one attempt's artifact (observed or annotated)."""

    verdict_id: str
    attempt_id: str
    artifact_digest: str
    reviewer_ref: str
    verdict: str
    source: str
    at: str
    rubric_version: str = RUBRIC_VERSION
    reasons: tuple[str, ...] = ()
    note: Optional[str] = None
    external_ref: Optional[str] = None

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "ReviewVerdict":
        digest_value = ref(d.get("artifact_digest"), "artifact_digest")
        if not str(digest_value).startswith("sha256:"):
            raise ContractError("artifact_digest must be a sha256 digest")
        return ReviewVerdict(
            verdict_id=ref(d.get("verdict_id"), "verdict_id"),  # type: ignore[arg-type]
            attempt_id=ref(d.get("attempt_id"), "attempt_id"),  # type: ignore[arg-type]
            artifact_digest=digest_value,  # type: ignore[arg-type]
            reviewer_ref=ref(d.get("reviewer_ref"), "reviewer_ref"),  # type: ignore[arg-type]
            verdict=_one_of(d.get("verdict"), REVIEW_VERDICTS, "review verdict"),
            source=_one_of(d.get("source"), VERDICT_SOURCES, "verdict source"),
            at=iso(parse_time(d.get("at"), "verdict at")),
            rubric_version=ref(d.get("rubric_version") or RUBRIC_VERSION, "rubric_version"),  # type: ignore[arg-type]
            reasons=refs(d.get("reasons"), "reasons"),
            note=text(d.get("note"), "note"),
            external_ref=ref(d.get("external_ref"), "external_ref", required=False),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"verdict_id": self.verdict_id, "attempt_id": self.attempt_id,
                "artifact_digest": self.artifact_digest, "reviewer_ref": self.reviewer_ref,
                "verdict": self.verdict, "source": self.source, "at": self.at,
                "rubric_version": self.rubric_version, "reasons": list(self.reasons), "note": self.note,
                "external_ref": self.external_ref}


@dataclass(frozen=True)
class CaseEvent:
    """A case-tool timestamp (open, assign, first touch, pause, resume, resolve, reopen, close)."""

    event_id: str
    case_id: str
    kind: str
    at: str
    source: str = "case_tool"
    actor_ref: Optional[str] = None
    external_ref: Optional[str] = None

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "CaseEvent":
        case_id = ref(d.get("case_id"), "case_id")
        kind = _one_of(d.get("kind"), CASE_EVENT_KINDS, "case event kind")
        at = iso(parse_time(d.get("at"), "event at"))
        source = _one_of(d.get("source") or "case_tool", CASE_EVENT_SOURCES, "case event source")
        external = ref(d.get("external_ref"), "external_ref", required=False)
        # The same case-tool event delivered twice is one event.
        event_id = ref(d.get("event_id"), "event_id", required=False) or "ce_" + digest(
            case_id, kind, at, source, external)
        return CaseEvent(event_id=event_id, case_id=case_id, kind=kind, at=at, source=source,  # type: ignore[arg-type]
                         actor_ref=ref(d.get("actor_ref"), "actor_ref", required=False), external_ref=external)

    def to_dict(self) -> dict[str, Any]:
        return {"event_id": self.event_id, "case_id": self.case_id, "kind": self.kind, "at": self.at,
                "source": self.source, "actor_ref": self.actor_ref, "external_ref": self.external_ref}


@dataclass(frozen=True)
class CostRecord:
    """A cost reported for a case (model, tool, retry, reviewer, marketplace fee, settlement)."""

    cost_id: str
    case_id: str
    kind: str
    amount: str
    asset: str
    at: str
    attempt_id: Optional[str] = None
    stage: str = "incurred"  # estimated | incurred | settled
    network: Optional[str] = None
    tx_ref: Optional[str] = None
    verification: str = "claimed"
    source_ref: Optional[str] = None

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> "CostRecord":
        stage = str(d.get("stage") or "incurred")
        if stage not in ("estimated", "incurred", "settled"):
            raise ContractError(f"unknown cost stage {stage!r}")
        value = amount(d.get("amount"), "amount")
        if Decimal(value) < 0:
            raise ContractError("a cost is never negative")
        return CostRecord(
            cost_id=ref(d.get("cost_id"), "cost_id"),  # type: ignore[arg-type]
            case_id=ref(d.get("case_id"), "case_id"),  # type: ignore[arg-type]
            kind=_one_of(d.get("kind"), COST_KINDS, "cost kind"), amount=value,
            asset=_asset(ref(d.get("asset"), "asset")), at=iso(parse_time(d.get("at"), "cost at")),
            attempt_id=ref(d.get("attempt_id"), "attempt_id", required=False), stage=stage,
            network=ref(d.get("network"), "network", required=False),
            tx_ref=ref(d.get("tx_ref"), "tx_ref", required=False),
            verification=_one_of(d.get("verification") or "claimed", COST_VERIFICATION, "cost verification"),
            source_ref=ref(d.get("source_ref"), "source_ref", required=False))

    def to_dict(self) -> dict[str, Any]:
        return {"cost_id": self.cost_id, "case_id": self.case_id, "kind": self.kind, "amount": self.amount,
                "asset": self.asset, "at": self.at, "attempt_id": self.attempt_id, "stage": self.stage,
                "network": self.network, "tx_ref": self.tx_ref, "verification": self.verification,
                "source_ref": self.source_ref}


def _asset(value: Any) -> str:
    """A currency symbol is upper-cased (``usdc`` → ``USDC``); a mint or token address keeps its case.

    Base58 mints and other on-chain addresses are case-sensitive, so changing their case
    would name a different asset (or none).
    """
    text = str(value)
    return text.upper() if len(text) <= 12 and text.isalpha() else text


__all__ = [name for name in dir() if not name.startswith("_")]
