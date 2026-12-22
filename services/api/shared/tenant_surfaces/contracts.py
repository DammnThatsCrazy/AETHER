"""WO-15 tenant surface contract (``packages/shared/contracts/tenant-surface-registry.json``).

A tenant surface says *where* an observation happened (a storefront, an app,
an MCP server, an import). It never decides *who*: seeing two surfaces together
never permits joining them. The field is always ``tenant_surface_id``.

Everything here is pure: registry validation, assignment by identifier
precedence, and the cross-surface policy check. Storage, ingestion wiring and
projections build on these and are gated by ``FEATURE_TENANT_SURFACES``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Mapping, Optional

CONTRACT_VERSION = "1.0.0"
FEATURE_FLAG = "FEATURE_TENANT_SURFACES"
ID_FIELD = "tenant_surface_id"
ID_PATTERN = re.compile(r"^ts_[a-z0-9][a-z0-9_]{1,62}$")

KINDS = ("web_storefront", "mobile_app", "api_mcp_server", "offline_import")
ENVIRONMENTS = ("live", "test")
REGISTRATION_STATES = ("proposed", "confirmed", "merged", "retired")
IDENTIFIER_TYPES = ("provider_source_account", "app_id", "sdk_key", "page_host")
ASSIGNMENT_STATUSES = ("resolved", "proposed", "unresolved", "conflicting", "unknown")
RULE_PRECEDENCE = ("provider_source_account", "app_id", "sdk_key", "page_host")
IDENTITY_OUTCOMES = ("linked", "candidate", "deferred", "restricted")
POLICY_OPERATIONS = ("identity_link", "journey", "aggregate_metric", "export", "model_use")
POLICY_RESULTS = ("allowed", "blocked")
DECISION_LEDGER_FIELDS = (
    "tenant_surface_ids", "policy_result", "policy_version", "supersedes_decision_id", "restricted_reason",
)


class TenantSurfaceError(ValueError):
    """A registry entry, assignment or policy input that breaks the contract."""


def normalize_identifier(identifier_type: str, value: str) -> str:
    """Canonical form used for matching: trimmed; hosts and shop domains lower-cased
    without scheme, port, path or a trailing dot."""
    if identifier_type not in IDENTIFIER_TYPES:
        raise TenantSurfaceError(f"identifier type must be one of {list(IDENTIFIER_TYPES)}")
    text = (value or "").strip()
    if identifier_type in ("page_host", "provider_source_account"):
        text = text.lower()
        text = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text)
        text = text.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        if identifier_type == "page_host":
            text = text.rsplit("@", 1)[-1].split(":", 1)[0]
        text = text.rstrip(".")
    if not text:
        raise TenantSurfaceError(f"{identifier_type} value is empty")
    return text


@dataclass(frozen=True)
class SurfaceIdentifier:
    identifier_type: str
    value: str
    effective_from: datetime
    effective_to: Optional[datetime] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", normalize_identifier(self.identifier_type, self.value))
        for name in ("effective_from", "effective_to"):
            moment = getattr(self, name)
            if moment is not None and (not isinstance(moment, datetime) or moment.tzinfo is None):
                raise TenantSurfaceError(f"{name} must be a timezone-aware datetime")
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise TenantSurfaceError("effective_to must be after effective_from")

    def active_at(self, at: datetime) -> bool:
        return self.effective_from <= at and (self.effective_to is None or at < self.effective_to)

    def overlaps(self, other: "SurfaceIdentifier") -> bool:
        if (self.identifier_type, self.value) != (other.identifier_type, other.value):
            return False
        end_a = self.effective_to
        end_b = other.effective_to
        return (end_b is None or self.effective_from < end_b) and (end_a is None or other.effective_from < end_a)


@dataclass(frozen=True)
class TenantSurface:
    tenant_id: str
    tenant_surface_id: str
    display_name: str
    kind: str
    environment: str
    state: str = "proposed"
    identifiers: tuple[SurfaceIdentifier, ...] = field(default_factory=tuple)
    merged_into: Optional[str] = None

    def __post_init__(self) -> None:
        if not (self.tenant_id or "").strip():
            raise TenantSurfaceError("tenant_id is required")
        if not ID_PATTERN.match(self.tenant_surface_id or ""):
            raise TenantSurfaceError(f"tenant_surface_id must match {ID_PATTERN.pattern}")
        if not (self.display_name or "").strip():
            raise TenantSurfaceError("display_name is required")
        if self.kind not in KINDS:
            raise TenantSurfaceError(f"kind must be one of {list(KINDS)}")
        if self.environment not in ENVIRONMENTS:
            raise TenantSurfaceError(f"environment must be one of {list(ENVIRONMENTS)}")
        if self.state not in REGISTRATION_STATES:
            raise TenantSurfaceError(f"state must be one of {list(REGISTRATION_STATES)}")
        if (self.state == "merged") != bool(self.merged_into):
            raise TenantSurfaceError("merged_into is set exactly when state is merged")
        object.__setattr__(self, "identifiers", tuple(self.identifiers))

    @property
    def assignable(self) -> bool:
        return self.state in ("proposed", "confirmed")


def validate_registry(
    tenant_id: str,
    surfaces: Iterable[TenantSurface],
    *,
    foreign_claims: Iterable[tuple[str, str]] = (),
) -> list[str]:
    """Contract errors for one tenant's registry (empty when valid).

    ``foreign_claims`` are ``(identifier_type, normalized value)`` pairs other
    tenants already claim; claiming one is rejected without naming the tenant.
    """
    errors: list[str] = []
    entries = list(surfaces)
    seen_ids: set[str] = set()
    foreign = {(t, v) for t, v in foreign_claims}
    claimed: list[tuple[str, SurfaceIdentifier]] = []
    for surface in entries:
        if surface.tenant_id != tenant_id:
            errors.append(f"{surface.tenant_surface_id}: belongs to another tenant")
            continue
        if surface.tenant_surface_id in seen_ids:
            errors.append(f"{surface.tenant_surface_id}: duplicate tenant_surface_id")
        seen_ids.add(surface.tenant_surface_id)
        if not surface.assignable:
            continue
        for identifier in surface.identifiers:
            if (identifier.identifier_type, identifier.value) in foreign:
                errors.append(f"{surface.tenant_surface_id}: {identifier.identifier_type} "
                              f"{identifier.value} is claimed by another tenant")
            for other_id, other in claimed:
                if other_id != surface.tenant_surface_id and identifier.overlaps(other):
                    errors.append(f"{surface.tenant_surface_id}: {identifier.identifier_type} "
                                  f"{identifier.value} is also claimed by {other_id}")
            claimed.append((surface.tenant_surface_id, identifier))
    for surface in entries:
        if surface.state == "merged" and surface.merged_into not in seen_ids:
            errors.append(f"{surface.tenant_surface_id}: merged_into names no surface in the registry")
    return errors


@dataclass(frozen=True)
class TenantSurfaceAssignment:
    """``context.tenant_surface`` on an observation."""

    status: str
    mapping_version: str
    id: Optional[str] = None
    rule: Optional[str] = None
    candidates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in ASSIGNMENT_STATUSES:
            raise TenantSurfaceError(f"status must be one of {list(ASSIGNMENT_STATUSES)}")
        if not (self.mapping_version or "").strip():
            raise TenantSurfaceError("mapping_version is required")
        has_id = self.status in ("resolved", "proposed")
        if has_id != bool(self.id) or has_id != bool(self.rule):
            raise TenantSurfaceError("resolved and proposed carry id and rule; other statuses carry neither")
        if self.rule is not None and self.rule not in RULE_PRECEDENCE:
            raise TenantSurfaceError(f"rule must be one of {list(RULE_PRECEDENCE)}")

    def as_context(self) -> dict[str, Optional[str]]:
        return {"id": self.id, "status": self.status, "rule": self.rule, "mapping_version": self.mapping_version}


def assign_tenant_surface(
    surfaces: Iterable[TenantSurface],
    observed: Mapping[str, Optional[str]],
    *,
    at: datetime,
    mapping_version: str,
    environment: Optional[str] = None,
) -> TenantSurfaceAssignment:
    """Assign one observation by identifier precedence.

    ``observed`` maps identifier types to the raw values the observation carries
    (a request origin is never an input). The first identifier type, in
    precedence order, that matches any active surface decides: one surface gives
    ``resolved`` (or ``proposed`` for an unconfirmed one), several give
    ``conflicting``. A surface in another environment never matches. Nothing
    observed gives ``unknown``; observed identifiers that match nothing give
    ``unresolved``.
    """
    if at.tzinfo is None:
        raise TenantSurfaceError("at must be timezone-aware")
    pool = [s for s in surfaces if s.assignable and (environment is None or s.environment == environment)]
    saw_identifier = False
    for rule in RULE_PRECEDENCE:
        raw = observed.get(rule)
        if raw is None or not str(raw).strip():
            continue
        try:
            value = normalize_identifier(rule, str(raw))
        except TenantSurfaceError:
            continue
        saw_identifier = True
        matches = sorted({
            s.tenant_surface_id: s for s in pool
            if any(i.identifier_type == rule and i.value == value and i.active_at(at) for i in s.identifiers)
        }.items())
        if len(matches) > 1:
            return TenantSurfaceAssignment(status="conflicting", mapping_version=mapping_version,
                                           candidates=tuple(sid for sid, _ in matches))
        if matches:
            sid, surface = matches[0]
            return TenantSurfaceAssignment(
                status="resolved" if surface.state == "confirmed" else "proposed",
                mapping_version=mapping_version, id=sid, rule=rule)
    return TenantSurfaceAssignment(status="unresolved" if saw_identifier else "unknown",
                                   mapping_version=mapping_version)


def _pair(s1: str, s2: str) -> tuple[str, str]:
    return (s1, s2) if s1 <= s2 else (s2, s1)


@dataclass(frozen=True)
class CrossSurfacePolicy:
    """A tenant's explicit allowances: ``{(s1, s2) unordered: {operations}}``."""

    tenant_id: str
    policy_version: str
    allowed: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        normalized: dict[tuple[str, str], frozenset[str]] = {}
        for (a, b), operations in dict(self.allowed).items():
            ops = frozenset(operations)
            unknown = ops - set(POLICY_OPERATIONS)
            if unknown:
                raise TenantSurfaceError(f"unknown policy operations {sorted(unknown)}")
            key = _pair(a, b)
            normalized[key] = normalized.get(key, frozenset()) | ops
        object.__setattr__(self, "allowed", normalized)


def cross_surface_allowed(
    policy: CrossSurfacePolicy,
    s1: TenantSurface,
    s2: TenantSurface,
    operation: str,
) -> str:
    """``allowed`` or ``blocked`` for one operation on one surface pair.

    Blocked by default. A surface with itself is allowed. Another tenant's
    surface or a different environment is always blocked. A pair is never
    implied through a third surface: only the explicit pair counts.
    """
    if operation not in POLICY_OPERATIONS:
        raise TenantSurfaceError(f"operation must be one of {list(POLICY_OPERATIONS)}")
    if not (s1.tenant_id == s2.tenant_id == policy.tenant_id):
        return "blocked"
    if s1.environment != s2.environment:
        return "blocked"
    if s1.tenant_surface_id == s2.tenant_surface_id:
        return "allowed"
    granted = policy.allowed.get(_pair(s1.tenant_surface_id, s2.tenant_surface_id), frozenset())
    return "allowed" if operation in granted else "blocked"


__all__ = [
    "ASSIGNMENT_STATUSES", "CONTRACT_VERSION", "CrossSurfacePolicy", "DECISION_LEDGER_FIELDS",
    "ENVIRONMENTS", "FEATURE_FLAG", "IDENTIFIER_TYPES", "IDENTITY_OUTCOMES", "ID_FIELD", "ID_PATTERN",
    "KINDS", "POLICY_OPERATIONS", "POLICY_RESULTS", "REGISTRATION_STATES", "RULE_PRECEDENCE",
    "SurfaceIdentifier", "TenantSurface", "TenantSurfaceAssignment", "TenantSurfaceError",
    "assign_tenant_surface", "cross_surface_allowed", "normalize_identifier", "validate_registry",
]
