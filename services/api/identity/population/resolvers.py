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


def population_resolver(memberships: Any) -> Resolver:
    async def resolve(tenant_id: str, predicate: Any, entity_ids: list[str]) -> dict[str, PredicateOutcome]:
        rows = await memberships.get_members(predicate.population_id, limit=10_000)
        active = {r.get("entity_id") for r in rows if r.get("tenant_id") in (None, tenant_id)}
        return {e: PredicateOutcome(e in active, (f"population:{predicate.population_id}",) if e in active else ())
                for e in entity_ids}
    return resolve


def default_resolvers(memberships: Any, store: Any = None) -> dict[str, Resolver]:
    return {"semantic_fact": semantic_fact_resolver(store), "population": population_resolver(memberships)}


__all__ = ["default_resolvers", "population_resolver", "semantic_fact_resolver"]
