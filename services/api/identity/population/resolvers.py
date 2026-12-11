"""Predicate resolvers for population qualification (C6).

Each resolver answers one predicate kind for a bounded set of candidate
entities. A resolver states what it observed: ``semantic_fact`` counts facts in
the semantic fact store (fewer than ``min_count`` is *false*, with the observed
count in the reason); ``population`` reads active governed memberships. Kinds
with no resolver here (graph, metric, attribution) evaluate as *unknown* in the
evaluator and say so in each explanation; nothing is guessed.
"""

from __future__ import annotations

from typing import Any

from identity.population.qualification import PredicateOutcome, Resolver


def semantic_fact_resolver(store: Any = None) -> Resolver:
    async def resolve(tenant_id: str, predicate: Any, entity_ids: list[str]) -> dict[str, PredicateOutcome]:
        from shared.semantic.store import SemanticFactStore

        counts = await (store or SemanticFactStore()).count_by_actor(
            tenant_id, entity_ids, predicate.action, object_kind=predicate.object_kind,
            object_id=predicate.object_id, within_days=predicate.within_days)
        out = {}
        for entity in entity_ids:
            found = counts.get(entity) or {"count": 0, "fact_ids": []}
            matched = found["count"] >= predicate.min_count
            out[entity] = PredicateOutcome(
                matched, tuple(f"semantic_fact:{i}" for i in found["fact_ids"]),
                None if matched else f"observed {found['count']} of {predicate.min_count}")
        return out
    return resolve


MEMBERSHIP_PAGE = 10_000


def population_resolver(memberships: Any) -> Resolver:
    """Membership of each candidate, never inferred from a capped page.

    Repositories with ``active_members_among`` are asked about the candidates
    directly. Otherwise one page is read; when that page is full, a candidate
    missing from it is *unknown* (absence cannot be established), not false.
    """
    async def resolve(tenant_id: str, predicate: Any, entity_ids: list[str]) -> dict[str, PredicateOutcome]:
        ref = (f"population:{predicate.population_id}",)
        direct = getattr(memberships, "active_members_among", None)
        if callable(direct):
            active = await direct(predicate.population_id, entity_ids, tenant_id)
            return {e: PredicateOutcome(e in active, ref if e in active else ()) for e in entity_ids}
        rows = await memberships.get_members(predicate.population_id, limit=MEMBERSHIP_PAGE,
                                             include_inactive=True)
        complete = len(rows) < MEMBERSHIP_PAGE
        active = {r.get("entity_id") for r in rows
                  if r.get("tenant_id") in (None, tenant_id)
                  and (r.get("membership_state") or r.get("status") or "active") == "active"}
        return {
            e: (PredicateOutcome(True, ref) if e in active
                else PredicateOutcome(False) if complete
                else PredicateOutcome(None, (), "membership page truncated; absence not established"))
            for e in entity_ids
        }
    return resolve


def tenant_surface_resolver(registry_loader: Any = None, index: Any = None) -> Resolver:
    """WO-15: which tenant surfaces each candidate was active on.

    Reads the resolver's per-entity surface index, with merged surfaces followed
    to their target. ``all`` over more than one surface is a cross-surface
    aggregate: unless the tenant allows every pair for ``aggregate_metric``, the
    predicate is *unknown* for every candidate, never quietly true or false.
    With the feature off or the registry unreadable it is also unknown.
    """
    async def resolve(tenant_id: str, predicate: Any, entity_ids: list[str]) -> dict[str, PredicateOutcome]:
        from tenancy.surfaces.assignment import registry_for_ingestion
        from tenancy.surfaces.identity_gate import EntitySurfaceRepository, current_surface_id, pair_allowed

        registry = await (registry_loader or registry_for_ingestion)(tenant_id)
        if registry is None:
            return {e: PredicateOutcome(None, (), "tenant surfaces are off or unreadable") for e in entity_ids}
        wanted = []
        for sid in predicate.tenant_surface_ids:
            current = current_surface_id(registry, sid)
            if current is None:
                return {e: PredicateOutcome(None, (), f"unknown tenant surface {sid}") for e in entity_ids}
            if current not in wanted:
                wanted.append(current)
        if predicate.match == "all":
            for i, a in enumerate(wanted):
                for b in wanted[i + 1:]:
                    if not pair_allowed(registry, a, b, "aggregate_metric"):
                        reason = f"cross_surface_restricted: {a} and {b} are not allowed for aggregate_metric"
                        return {e: PredicateOutcome(None, (), reason) for e in entity_ids}
        seen = await (index or EntitySurfaceRepository()).surfaces_for(tenant_id, entity_ids)
        out = {}
        for entity in entity_ids:
            held = {current_surface_id(registry, s) for s in seen.get(entity, [])} - {None}
            hits = [s for s in wanted if s in held]
            matched = bool(hits) if predicate.match == "any" else len(hits) == len(wanted)
            out[entity] = PredicateOutcome(
                matched, tuple(f"tenant_surface:{s}" for s in hits),
                None if matched else f"active on {len(hits)} of {len(wanted)} surfaces")
        return out
    return resolve


def default_resolvers(memberships: Any, store: Any = None) -> dict[str, Resolver]:
    return {"semantic_fact": semantic_fact_resolver(store), "population": population_resolver(memberships),
            "tenant_surface": tenant_surface_resolver()}


__all__ = ["default_resolvers", "population_resolver", "semantic_fact_resolver", "tenant_surface_resolver"]
