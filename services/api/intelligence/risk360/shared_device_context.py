"""Shared-device risk context: SHARES_RISK_CONTEXT_WITH from independent sightings.

Identity lifecycle events (logins, device registrations) land in
``silver_identity_evidence_facts`` with the device id they were observed on.
When two different canonical people are seen on the same device, and the
pair's sightings come from at least two independent origin planes (the event
envelope's ``context.surface``: web, ios, android, ...), they share risk
context. This module infers that edge and its risk signals:

* each sighting is one ``provider_observed`` observation whose id is the
  sighting's own source event id, with its surface as the source key;
* the undirected pair is promoted through :func:`evaluate_promotion` against
  the predicate's registry floor (``aggregated_independent``; inference only,
  no direct fact), after this module's own floor of two distinct surfaces, and
  projected through :func:`project_assertion` (idempotent, rollout-gated);
* each person then gets one ``identity`` Risk360 signal citing exactly the
  edge's sighting ids, so Social360 ``risk_edges`` can join the signal to the
  edge's relationship facts.

A sighting whose SDK user does not resolve to exactly one canonical person, or
that carries no surface, is not evidence. Sharing a device is correlated
context only: never a fraud claim, trust, propagation or causation. Failures
never fail ingestion.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.risk360.shared_device_context")

TABLE = "silver_identity_evidence_facts"
PREDICATE = "SHARES_RISK_CONTEXT_WITH"
SIGNAL_SOURCE = "shared_device_context"
DETECTOR_VERSION = "shared-device-context.v1"
MIN_INDEPENDENT_SURFACES = 2
MAX_DEVICE_SIGHTINGS = 200
# Only a successful identity event places a person on the device; a failed
# login, a logout or a revocation is not a sighting.
SIGHTING_KINDS = frozenset({
    "login_succeeded", "signup_completed", "sso_observed", "identity_verified",
    "device_registered",
})
# The predicate's registry entry requires a recorded limitation. This detector
# records it here, versioned with DETECTOR_VERSION, and attests it on promotion.
LIMITATION = (
    "Shared device sightings show co-location on one device only: households, "
    "shared or resold hardware and kiosks share devices innocently. Correlated "
    "context, never a fraud claim, trust, propagation or causation."
)


def _text(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _event_id(value: Any) -> Optional[str]:
    """Source event ids come back as native UUIDs from PostgreSQL."""
    if isinstance(value, uuid.UUID):
        return str(value)
    return _text(value)


def _instant(value: Any) -> Optional[str]:
    """``occurred_at`` is TIMESTAMPTZ in PostgreSQL; only aware instants count."""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return None
        return value.astimezone(timezone.utc).isoformat()
    return _text(value)


async def _sightings(tenant_id: str, device_id: str) -> list[dict[str, Any]]:
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    rows = await AnalyticsRepository(get_cache()).query_silver(
        TABLE, {"tenant_id": tenant_id, "device_id": device_id}, limit=MAX_DEVICE_SIGHTINGS,
    )
    return [
        row for row in rows or []
        if isinstance(row, dict) and row.get("tenant_id") == tenant_id
        and row.get("device_id") == device_id and row.get("event_kind") in SIGHTING_KINDS
    ]


async def _person(tenant_id: str, user_id: Any, cache: dict[str, Optional[str]]) -> Optional[str]:
    user = _text(user_id)
    if user is None:
        return None
    if user not in cache:
        from identity.identity.profile_identity import canonical_entity_for_sdk_user

        cache[user] = await canonical_entity_for_sdk_user(tenant_id, user)
    return cache[user]


def _signal_id(tenant_id: str, subject_id: str, other_id: str, device_id: str) -> str:
    basis = "\x1f".join([tenant_id, subject_id, other_id, device_id, DETECTOR_VERSION])
    return "shared-device:" + hashlib.sha256(basis.encode()).hexdigest()[:24]


async def infer_shared_device_context(tenant_id: str, device_id: str) -> dict[str, int]:
    """Infer the edge and signals for every eligible pair seen on one device."""
    from intelligence.risk360.contracts import EpistemicStatus, EvidenceRef, RiskSignal
    from intelligence.risk360.store import RiskSignalRepository
    from shared.relationship_spine.evidence import EvidenceGroup, Observation
    from shared.relationship_spine.promotion import (
        evaluate_promotion,
        persisted_edge_evidence,
        project_assertion,
    )

    counts = {"pairs": 0, "promoted": 0, "below_floor": 0, "signals": 0}
    resolved: dict[str, Optional[str]] = {}
    by_person: dict[str, list[dict[str, Any]]] = {}
    for row in await _sightings(tenant_id, device_id):
        event_id = _event_id(row.get("source_event_id"))
        surface = _text(row.get("surface"))
        observed_at = _instant(row.get("occurred_at"))
        person = await _person(tenant_id, row.get("user_id"), resolved)
        if not (event_id and surface and observed_at and person):
            continue
        by_person.setdefault(person, []).append(
            {"event_id": event_id, "surface": surface.lower(), "observed_at": observed_at}
        )

    people = sorted(by_person)
    signals = RiskSignalRepository()
    for i, source in enumerate(people):
        for target in people[i + 1:]:
            counts["pairs"] += 1
            sightings = by_person[source] + by_person[target]
            if len({s["surface"] for s in sightings}) < MIN_INDEPENDENT_SURFACES:
                counts["below_floor"] += 1
                continue
            observations = [
                Observation(
                    observation_id=s["event_id"], predicate=PREDICATE,
                    source_entity_id=source, target_entity_id=target,
                    source_key=f"surface:{s['surface']}", observed_at=s["observed_at"],
                    proof_level="provider_observed", evidence_basis="first_party_sdk",
                )
                for s in sightings
            ]
            group = EvidenceGroup(predicate=PREDICATE, source_entity_id=source,
                                  target_entity_id=target, supporting=observations)
            result = evaluate_promotion(
                group, tenant_id=tenant_id,
                supplied_requirements={"limitationsRecorded": bool(LIMITATION)},
            )
            if not result.promoted or result.assertion is None:
                counts["below_floor"] += 1
                continue
            status = await project_assertion(result.assertion)
            if status not in {"projected", "skipped_existing"}:
                continue
            counts["promoted"] += 1
            evidence_ids = sorted({s["event_id"] for s in sightings})
            latest = max(
                datetime.fromisoformat(s["observed_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
                for s in sightings
            )
            if status == "skipped_existing":
                # The edge keeps the evidence it was first written with; the
                # signals must cite that evidence, or Risk/Social360 can no
                # longer bind them to the edge's relationship facts once the
                # bounded sighting read moves past it. ``observed_at`` is then
                # the edge's own time, not the newest sighting's. Edge or its
                # time unreadable: keep the signals already written.
                persisted = await persisted_edge_evidence(result.assertion)
                if persisted is None:
                    continue
                try:
                    edge_at = datetime.fromisoformat(str(persisted[1] or "").replace("Z", "+00:00"))
                except ValueError:
                    continue
                if edge_at.utcoffset() is None:
                    continue
                evidence_ids = sorted(set(persisted[0]))
                latest = edge_at.astimezone(timezone.utc)
            for subject, other in ((source, target), (target, source)):
                signal = RiskSignal(
                    signal_id=_signal_id(tenant_id, subject, other, device_id),
                    tenant_id=tenant_id,
                    subject_kind="entity",
                    subject_id=subject,
                    risk_dimension="identity",
                    claim_state=EpistemicStatus.INFERRED,
                    evidence_refs=[
                        EvidenceRef(id=evidence_id, type="event", source=TABLE)
                        for evidence_id in evidence_ids
                    ],
                    source=SIGNAL_SOURCE,
                    detector_version=DETECTOR_VERSION,
                    observed_at=latest,
                )
                await signals.upsert_scoped(
                    tenant_id, signal.signal_id, signal.model_dump(mode="json")
                )
                counts["signals"] += 1
    metrics.increment("shared_device_context_promoted_total", counts["promoted"])
    return counts


async def infer_for_rows(rows: list[dict[str, Any]]) -> None:
    """Silver writer hook: re-infer each device that just gained a sighting."""
    devices = {
        (row["tenant_id"], row["device_id"])
        for row in rows
        if isinstance(row, dict) and _text(row.get("tenant_id")) and _text(row.get("device_id"))
    }
    for tenant_id, device_id in sorted(devices):
        try:
            await infer_shared_device_context(tenant_id, device_id)
        except Exception as exc:  # noqa: BLE001 - inference never fails ingestion
            metrics.increment("shared_device_context_failed")
            logger.warning("shared device context inference failed: %s", type(exc).__name__)


__all__ = [
    "LIMITATION",
    "MIN_INDEPENDENT_SURFACES",
    "infer_for_rows",
    "infer_shared_device_context",
]
