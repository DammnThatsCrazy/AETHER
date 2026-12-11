"""Imported follows between bound people become governed FOLLOWS edges."""

from __future__ import annotations

import pytest

from services.social360 import follows_promotion


def _follow(source: str, target: str, token: str = "follow") -> dict:
    return {"event_id": f"social:x:connection:{source}-{target}", "occurred_at": "2026-11-26T09:00:00Z",
            "fields": {"source_social_identity_ref": source, "target_social_identity_ref": target,
                       "connection_type": token, "observed_at": "2026-11-26T09:00:00Z"}}


@pytest.fixture
def projected(monkeypatch):
    calls = []

    async def project(assertion, **kwargs):
        calls.append(assertion)
        return "projected"

    async def no_silver_binding(tenant_id, ref):
        return None

    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", project)
    monkeypatch.setattr(follows_promotion, "_silver_binding", no_silver_binding)
    return calls


@pytest.mark.asyncio
async def test_a_follow_between_two_bound_people_is_promoted(projected) -> None:
    counts = await follows_promotion.promote_follows(
        "t-1", [_follow("x:a", "x:b")], {"x:a": "person-a", "x:b": "person-b"})
    assert counts["projected"] == 1
    [assertion] = projected
    assert (assertion.predicate, assertion.source_entity_id, assertion.target_entity_id) == (
        "FOLLOWS", "person-a", "person-b")
    assert assertion.tenant_id == "t-1"
    assert assertion.evidence_refs == ["social:x:connection:x:a-x:b"]
    # The source follow time rides on the edge so readers can order paths.
    assert assertion.observed_at == "2026-11-26T09:00:00+00:00"


@pytest.mark.asyncio
@pytest.mark.parametrize("record, bindings", [
    (_follow("x:a", "x:b"), {"x:a": "person-a"}),                     # target unbound
    (_follow("x:a", "x:a2"), {"x:a": "person-a", "x:a2": "person-a"}),  # same person
    (_follow("x:a", "x:b", "unfollow"), {"x:a": "person-a", "x:b": "person-b"}),
    (_follow("x:a", "x:b", "member_of"), {"x:a": "person-a", "x:b": "person-b"}),
])
async def test_unbound_self_or_non_follow_records_promote_nothing(projected, record, bindings) -> None:
    await follows_promotion.promote_follows("t-1", [record], bindings)
    assert projected == []


@pytest.mark.asyncio
async def test_bare_account_refs_are_normalized_to_the_platform_identity(projected) -> None:
    # The Silver projector stores bare ``a`` as ``x:a``; promotion must match it.
    counts = await follows_promotion.promote_follows(
        "t-1", [_follow("a", "b")], {"x:a": "person-a", "x:b": "person-b"}, "x")
    assert counts["projected"] == 1
    [assertion] = projected
    assert (assertion.source_entity_id, assertion.target_entity_id) == ("person-a", "person-b")


@pytest.mark.asyncio
async def test_bare_refs_look_up_silver_bindings_by_platform_identity(monkeypatch) -> None:
    looked_up = []

    async def silver_binding(tenant_id, ref):
        looked_up.append(ref)
        return {"x:a": "person-a", "x:b": "person-b"}.get(ref)

    async def project(assertion, **kwargs):
        return "projected"

    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", project)
    monkeypatch.setattr(follows_promotion, "_silver_binding", silver_binding)
    counts = await follows_promotion.promote_follows("t-1", [_follow("a", "b")], {}, "x")
    assert counts["projected"] == 1
    assert looked_up == ["x:a", "x:b"]


def test_the_edge_carries_the_latest_aware_observation_time() -> None:
    from types import SimpleNamespace

    from shared.relationship_spine.promotion import RelationshipAssertion, _latest_observed_at, edge_from_assertion

    observations = [SimpleNamespace(observed_at=v) for v in (
        "2026-11-26T09:00:00Z", "2026-11-27T08:00:00+02:00", "2026-11-28T00:00:00", "not-a-time")]
    assert _latest_observed_at(observations) == "2026-11-27T06:00:00+00:00"
    assert _latest_observed_at([SimpleNamespace(observed_at="2026-11-28T00:00:00")]) is None
    assertion = RelationshipAssertion(
        assertion_id="a", tenant_id="t", predicate="FOLLOWS", edge_type="FOLLOWS",
        source_entity_id="p-a", target_entity_id="p-b", confidence=0.6,
        valid_from="2026-12-01T00:00:00+00:00", claim_ceiling="observed", promotion_policy="p",
        observed_at="2026-11-27T06:00:00+00:00")
    assert edge_from_assertion(assertion).properties["observed_at"] == "2026-11-27T06:00:00+00:00"


@pytest.mark.asyncio
async def test_a_promoted_follow_is_measured_on_its_own_edge_evidence(monkeypatch):
    from services.social360 import follows_promotion

    calls = []

    class _Coordinator:
        async def run_for_relationship(self, **kwargs):
            calls.append(kwargs)

            class _Result:
                persisted = True

            return _Result()

    import identity.relationship_intelligence.coordinator as coordinator

    monkeypatch.setattr(coordinator, "RelationshipSpineCoordinator", _Coordinator)
    measured = await follows_promotion._measure_fidelity(
        "t-fid", "ent-a", "ent-b", ["evt-follow-1"], "2026-12-01T10:00:00+00:00", "x",
    )
    assert measured is True
    run = calls[0]
    assert run["relationship_ref"] == "ent-a::ent-b"
    assert (run["source_entity_id"], run["target_entity_id"]) == ("ent-a", "ent-b")
    assert [o.observation_id for o in run["observations"]] == ["evt-follow-1"]
    assert run["observations"][0].direction == "outgoing"
    assert run["window_seconds"] == follows_promotion.FIDELITY_WINDOW_DAYS * 86400.0


@pytest.mark.asyncio
async def test_a_measurement_failure_never_fails_promotion(monkeypatch):
    from services.social360 import follows_promotion
    import identity.relationship_intelligence.coordinator as coordinator

    class _Broken:
        async def run_for_relationship(self, **kwargs):
            raise RuntimeError("substrate down")

    monkeypatch.setattr(coordinator, "RelationshipSpineCoordinator", _Broken)
    assert await follows_promotion._measure_fidelity(
        "t-fid", "ent-a", "ent-b", ["evt-follow-1"], "2026-12-01T10:00:00+00:00", None,
    ) is False
    assert await follows_promotion._measure_fidelity(
        "t-fid", "ent-a", "ent-b", [], "2026-12-01T10:00:00+00:00", None,
    ) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("persisted, expected", [
    # the edge's own single evidence, at the edge's time, source not attributable
    ((["social:x:connection:first"], "2026-11-02T08:00:00+00:00"),
     [(["social:x:connection:first"], "2026-11-02T08:00:00+00:00", None)]),
    # the edge's single evidence is this very record: its own time and platform
    ((["social:x:connection:x:a-x:b"], "2026-11-26T09:00:00+00:00"),
     [(["social:x:connection:x:a-x:b"], "2026-11-26T09:00:00Z", "x")]),
    ((["first", "second"], "2026-11-02T08:00:00+00:00"), []),  # per-observation times unrecoverable
    ((["social:x:connection:first"], None), []),                # no stored observation time
    (None, []),                                                 # unreadable: nothing recorded
])
async def test_a_refreshed_follow_is_measured_on_the_evidence_the_edge_keeps(
    monkeypatch, persisted, expected,
):
    """A refresh of an existing edge never binds fidelity to its own evidence or its own time."""
    measured: list[tuple] = []

    async def project(assertion, **kwargs):
        return "skipped_existing"

    async def edge_evidence(assertion, **kwargs):
        return persisted

    async def measure(tenant_id, source, target, evidence_ids, observed_at, platform):
        measured.append((list(evidence_ids), observed_at, platform))
        return True

    async def no_silver_binding(tenant_id, ref):
        return None

    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", project)
    monkeypatch.setattr("shared.relationship_spine.promotion.persisted_edge_evidence", edge_evidence)
    monkeypatch.setattr(follows_promotion, "_measure_fidelity", measure)
    monkeypatch.setattr(follows_promotion, "_silver_binding", no_silver_binding)
    counts = await follows_promotion.promote_follows(
        "t-1", [_follow("x:a", "x:b")], {"x:a": "person-a", "x:b": "person-b"}, platform="x")
    assert counts["existing"] == 1
    assert measured == expected
    assert counts["measured"] == len(expected)


@pytest.mark.asyncio
async def test_persisted_evidence_refs_reads_the_one_live_keyed_edge():
    from types import SimpleNamespace

    from shared.relationship_spine import promotion
    from shared.relationship_spine.evidence import EvidenceGroup, Observation

    obs = Observation(observation_id="e1", predicate="FOLLOWS", source_entity_id="a", target_entity_id="b",
                      source_key="e1", observed_at="2026-11-26T09:00:00Z",
                      proof_level="provider_observed", evidence_basis="imported_source")
    result = promotion.evaluate_promotion(
        EvidenceGroup(predicate="FOLLOWS", source_entity_id="a", target_entity_id="b", supporting=[obs]),
        tenant_id="t-1")
    assertion = result.assertion
    key = promotion.edge_from_assertion(assertion).properties["idempotency_key"]

    class _Graph:
        def __init__(self, edges):
            self.edges = edges

        async def get_edges(self, source, edge_type=None):
            return self.edges

    def edge(refs, *, revoked=False, tenant="t-1"):
        return SimpleNamespace(to_vertex_id="b", properties={
            "tenant_id": tenant, "idempotency_key": key, "evidence_refs": refs, "revoked": revoked})

    graph = _Graph([edge(["first"]), edge(["revoked"], revoked=True), edge(["other"], tenant="t-2")])
    assert await promotion.persisted_evidence_refs(assertion, graph_client=graph) == ["first"]
    assert await promotion.persisted_evidence_refs(
        assertion, graph_client=_Graph([edge(["a"]), edge(["b"])])) is None
    assert await promotion.persisted_evidence_refs(assertion, graph_client=_Graph([])) is None
    timed = edge(["first"])
    timed.properties["observed_at"] = "2026-11-26T09:00:00+00:00"
    assert await promotion.persisted_edge_evidence(assertion, graph_client=_Graph([timed])) == (
        ["first"], "2026-11-26T09:00:00+00:00")
