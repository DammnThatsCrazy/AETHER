"""Population qualification (C6): typed definitions, compiled plans, explained evaluation."""
from __future__ import annotations

from decimal import Decimal

import pytest

from identity.population.qualification import (
    PopulationDefinition,
    PredicateOutcome,
    QualificationError,
    apply_qualification,
    compile_definition,
    evaluate,
)

DEF = {
    "expression": {"op": "all", "args": [
        {"kind": "population", "population_id": "pop-vip"},
        {"kind": "semantic_fact", "action": "purchased", "min_count": 2, "within_days": 30},
        {"op": "not", "args": [{"kind": "graph", "edge_type": "FLAGGED_AS", "target_id": "fraud"}]},
        {"op": "any", "args": [
            {"kind": "metric", "metric": "value.ltv", "op": "gte", "value": "500"},
            {"kind": "attribution", "campaign_id": "cmp-1", "min_credit": "0.5"},
        ]},
    ]},
}


def test_compile_orders_predicates_cheapest_first_and_lists_references():
    plan = compile_definition(DEF)
    assert [p.predicate.kind for p in plan.predicates] == [
        "semantic_fact", "metric", "attribution", "graph", "population"]
    assert plan.population_refs == {"pop-vip"}
    assert plan.definition.adapted_from_legacy is False


@pytest.mark.parametrize("bad", [
    {"expression": {"op": "not", "args": [{"kind": "graph", "edge_type": "A"}, {"kind": "graph", "edge_type": "B"}]}},
    {"expression": {"kind": "semantic_fact", "action": "not_a_real_action"}},
    {"expression": {"kind": "metric", "metric": "x", "op": "between", "value": 1}},
    {"expression": {"op": "all", "args": []}},
    {"filters": []},
])
def test_invalid_definitions_do_not_compile(bad):
    with pytest.raises((QualificationError, ValueError)):
        compile_definition(bad)


def test_depth_and_size_are_bounded():
    node = {"kind": "graph", "edge_type": "E"}
    for _ in range(9):
        node = {"op": "not", "args": [node]}
    with pytest.raises(QualificationError):
        compile_definition({"expression": node})
    wide = {"op": "any", "args": [{"kind": "graph", "edge_type": f"E{i}"} for i in range(65)]}
    with pytest.raises(QualificationError):
        compile_definition({"expression": wide})


def test_legacy_filters_adapt_to_attribute_metrics():
    plan = compile_definition({"filters": [{"field": "lifetime_value", "op": "gt", "value": 1000}]})
    assert plan.definition.adapted_from_legacy is True
    (only,) = plan.predicates
    assert (only.predicate.kind, only.predicate.metric, only.predicate.source, only.predicate.value) == (
        "metric", "lifetime_value", "profile_attribute", Decimal("1000"))


def _resolvers(table):
    def make(kind):
        async def resolve(tenant, predicate, entities):
            return {e: PredicateOutcome(table[kind][e], (f"ev:{kind}:{e}",) if table[kind][e] else ())
                    for e in entities if e in table[kind]}
        return resolve
    return {kind: make(kind) for kind in table}


async def test_three_valued_evaluation_with_explanations():
    plan = compile_definition(DEF)
    table = {
        "population": {"u1": True, "u2": True, "u3": True, "u4": True},
        "semantic_fact": {"u1": True, "u2": True, "u3": True, "u4": False},
        "graph": {"u1": False, "u2": True, "u3": False, "u4": False},  # FLAGGED_AS fraud
        "metric": {"u1": True, "u2": True, "u3": False, "u4": True},
        "attribution": {"u1": False, "u2": False, "u4": True},  # u3: no evidence -> unknown
    }
    results = {q.entity_id: q for q in await evaluate(plan, "t", ["u1", "u2", "u3", "u4"], _resolvers(table))}
    assert results["u1"].qualified is True
    assert results["u2"].qualified is False  # NOT(flagged) fails
    assert results["u3"].qualified is None   # metric false, attribution unknown -> ANY unknown
    assert results["u4"].qualified is False  # min_count purchases failed
    explanation = results["u3"].explanation()
    assert explanation["verdict"] == "unknown"
    assert any(item.startswith("attribution(") and "no_evidence" in item for item in explanation["unknown"])
    assert "ev:population:u1" in results["u1"].evidence_refs


async def test_a_missing_or_failing_resolver_is_unknown_never_false():
    plan = compile_definition({"expression": {"op": "not", "args": [{"kind": "graph", "edge_type": "BANNED"}]}})
    (q,) = await evaluate(plan, "t", ["u1"], {})
    assert q.qualified is None and "no_resolver" in q.unknown[0]

    async def broken(tenant, predicate, entities):
        raise RuntimeError("down")
    (q,) = await evaluate(plan, "t", ["u1"], {"graph": broken})
    assert q.qualified is None and "resolver_error:RuntimeError" in q.unknown[0]


async def test_apply_writes_through_the_governor_and_leaves_unknown_alone():
    class Governor:
        def __init__(self):
            self.added, self.removed = [], []

        async def add_membership(self, **kw):
            if kw["entity_id"] == "u-denied":
                raise PermissionError("consent")
            self.added.append((kw["entity_id"], kw["reason"], kw["evidence_refs"]))

        async def remove_membership(self, **kw):
            self.removed.append((kw["entity_id"], kw["reason"]))

    plan = compile_definition({"expression": {"kind": "semantic_fact", "action": "purchased"}})
    table = {"semantic_fact": {"u-new": True, "u-stays": True, "u-gone": False, "u-denied": True}}
    results = await evaluate(plan, "t", ["u-new", "u-stays", "u-gone", "u-unknown", "u-denied"],
                             _resolvers(table))
    governor = Governor()
    report = await apply_qualification(governor, {"id": "pop-1"}, "t", results,
                                       active_member_ids={"u-stays", "u-gone", "u-unknown"})
    assert report["joined"] == ["u-new"] and report["left"] == ["u-gone"]
    assert report["unchanged"] == ["u-stays"] and report["unknown"] == ["u-unknown"]
    assert report["denied"] == [{"entity_id": "u-denied", "reason": "PermissionError"}]
    assert governor.added[0][1].startswith("qualified: semantic_fact(")
    assert governor.added[0][2] == ["ev:semantic_fact:u-new"]
    assert governor.removed[0][1].startswith("no longer qualifies:")


def test_typed_definition_round_trips():
    definition = PopulationDefinition.model_validate(DEF)
    assert PopulationDefinition.model_validate(definition.model_dump(mode="json")) == definition


async def test_qualify_apply_reads_candidate_membership_directly(monkeypatch):
    # Codex review on #909: a capped page of the population hid members past the
    # cap, who were then re-joined. Membership is now looked up per candidate.
    from types import SimpleNamespace

    from identity.population import routes

    class _Members:
        def __init__(self):
            self.asked = []

        async def get_members(self, *_a, **_k):
            raise AssertionError("qualification must not read a capped page")

        async def active_members_among(self, population_id, entity_ids, tenant_id=None):
            self.asked.append((population_id, list(entity_ids), tenant_id))
            return {"u-deep-member"}  # would sit past any page cap

    class _Governor:
        added: list = []

        def __init__(self, **_):
            pass

        async def add_membership(self, **kw):
            _Governor.added.append(kw["entity_id"])

        async def remove_membership(self, **kw):
            raise AssertionError("nobody should leave")

    async def owned(_pid, _tenant):
        return {"id": "pop-1", "definition": {"expression": {"kind": "semantic_fact", "action": "purchased"}}}

    async def always(plan, tenant, candidates, resolvers):
        return await evaluate(plan, tenant, candidates,
                              _resolvers({"semantic_fact": {c: True for c in candidates}}))

    members = _Members()
    monkeypatch.setattr(routes, "membership_repo", members)
    monkeypatch.setattr(routes, "_require_owned_group", owned)
    monkeypatch.setattr(routes, "PopulationMembershipGovernor", _Governor)
    import identity.population.qualification as Q
    monkeypatch.setattr(Q, "evaluate", always)
    tenant = SimpleNamespace(tenant_id="t", require_permission=lambda _p: None)
    out = await routes.qualify_members(
        "pop-1", routes.QualifyRequest(entity_ids=["u-new", "u-deep-member"], dry_run=False),
        SimpleNamespace(state=SimpleNamespace(tenant=tenant)), graph=None)
    assert members.asked == [("pop-1", ["u-deep-member", "u-new"], "t")]
    assert _Governor.added == ["u-new"]
    assert out["data"]["unchanged"] == ["u-deep-member"]
