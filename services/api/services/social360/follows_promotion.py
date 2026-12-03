"""Promote observed social follows to governed graph FOLLOWS edges (WO-08).

Social360's path, propagation and contagion slots read registered
``FOLLOWS_SOCIAL`` graph edges, and the relationship promotion machinery
(``shared/relationship_spine/promotion.py``) that writes them through the graph
mutation gateway had no caller. Imported follows therefore lived only in
Silver, and every path read was empty.

For each ``follow`` connection record a tenant reports, this promotes one
directed ``FOLLOWS`` assertion when both endpoints are social identities bound
to canonical people: bound in the same request (a kept, trusted
``canonical_entity_ref``) or by an earlier Silver identity fact. Unbound,
self-referencing or unknown endpoints promote nothing. The verdict comes from
:func:`evaluate_promotion` against the predicate's registry floor (one
``provider_observed`` observation; the Silver projector maps
``imported_source`` to that proof level), and the edge is written by
:func:`project_assertion` (idempotent, gated by the relationship-promotion
rollout flag). Unfollows and other connection types are not promoted here.
Failures never fail ingestion.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.social360.follows_promotion")

_FOLLOW_TOKENS = frozenset({"follows", "following", "follow"})
_IDENTITY_TABLE = "silver_social_identity_facts"


async def _silver_binding(tenant_id: str, social_identity_id: str) -> Optional[str]:
    """The canonical person an earlier Silver identity fact binds, if exactly one."""
    try:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        rows = await AnalyticsRepository(get_cache()).query_silver(
            _IDENTITY_TABLE, {"tenant_id": tenant_id, "social_identity_id": social_identity_id}, limit=10,
        )
    except Exception:  # noqa: BLE001 - an unread binding promotes nothing
        return None
    bound = {
        str(row.get("canonical_entity_ref"))
        for row in rows or []
        if isinstance(row, dict) and row.get("tenant_id") == tenant_id
        and row.get("social_identity_id") == social_identity_id and row.get("canonical_entity_ref")
    }
    return next(iter(bound)) if len(bound) == 1 else None


async def promote_follows(
    tenant_id: str,
    connections: Iterable[dict[str, Any]],
    bindings: dict[str, str],
    platform: Optional[str] = None,
) -> dict[str, int]:
    """Evaluate and project FOLLOWS for follow records with two bound endpoints.

    Endpoint refs are normalized exactly as the Silver connection projector
    does (a bare account id becomes ``<platform>:<id>``), so they match the
    canonical ``social_identity_id`` that bindings and identity facts carry.
    """
    from ingestion.silver.projectors.social_connection_projector import _canonical_ref
    from shared.relationship_spine.evidence import EvidenceGroup, Observation
    from shared.relationship_spine.promotion import evaluate_promotion, project_assertion

    counts = {"projected": 0, "existing": 0, "unbound": 0, "not_promoted": 0, "disabled": 0}
    for record in connections:
        fields = record.get("fields") or {}
        token = str(fields.get("connection_type") or "").strip().lower()
        if token not in _FOLLOW_TOKENS:
            continue
        source_ref = _canonical_ref(platform, fields.get("source_social_identity_ref"))
        target_ref = _canonical_ref(platform, fields.get("target_social_identity_ref"))
        if not isinstance(source_ref, str) or not isinstance(target_ref, str):
            counts["unbound"] += 1
            continue
        source = bindings.get(source_ref) or await _silver_binding(tenant_id, source_ref)
        target = bindings.get(target_ref) or await _silver_binding(tenant_id, target_ref)
        if not source or not target or source == target:
            counts["unbound"] += 1
            continue
        observed_at = str(fields.get("observed_at") or record.get("occurred_at") or "")
        observation = Observation(
            observation_id=record["event_id"], predicate="FOLLOWS",
            source_entity_id=source, target_entity_id=target,
            source_key=record["event_id"], observed_at=observed_at,
            proof_level="provider_observed", evidence_basis="imported_source",
        )
        group = EvidenceGroup(predicate="FOLLOWS", source_entity_id=source, target_entity_id=target,
                              supporting=[observation])
        try:
            result = evaluate_promotion(group, tenant_id=tenant_id)
            if not result.promoted or result.assertion is None:
                counts["not_promoted"] += 1
                continue
            assertion = result.assertion
            if not assertion.evidence_refs:
                from dataclasses import replace

                assertion = replace(assertion, evidence_refs=[record["event_id"]])
            status = await project_assertion(assertion)
        except Exception as exc:  # noqa: BLE001 - promotion never fails ingestion
            metrics.increment("social_follows_promotion_failed")
            logger.warning("follows promotion failed: %s", type(exc).__name__)
            continue
        counts["projected" if status == "projected" else "existing" if status == "skipped_existing"
               else "disabled"] += 1
    metrics.increment("social_follows_promoted_total", counts["projected"])
    return counts


__all__ = ["promote_follows"]
