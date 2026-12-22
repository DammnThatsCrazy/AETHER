"""DSR erasure of domain-module stores: exact subject refs, cascades, holds, isolation."""
from __future__ import annotations

import uuid

import pytest

from governance.consent import erasure_planes as planes
from repositories.repos import BaseRepository, _IN_MEMORY_STORES, reset_in_memory_stores


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


class W:
    def __init__(self):
        tag = uuid.uuid4().hex[:8]
        self.tenant, self.other_tenant = f"t-{tag}", f"t-other-{tag}"
        self.user, self.entity, self.agent = f"user-{tag}", f"ent-{tag}", f"agent-src-{tag}"
        self.other_entity = f"ent-other-{tag}"

    def subject(self):
        return planes.ErasureSubject(tenant_id=self.tenant, user_id=self.user,
                                     entity_ids=frozenset({self.entity}),
                                     source_refs=frozenset({self.agent}))


async def put(table, key, row):
    await BaseRepository(table).insert(key, row)


def rows(table, tenant=None):
    return [r for r in _IN_MEMORY_STORES.get(table, {}).values()
            if tenant is None or r.get("tenant_id") == tenant]


async def test_agentic_observability_erases_the_agent_subject_and_cascades():
    w = W()
    t = w.tenant
    await put("obs_agent_inboxes", "in1", {"tenant_id": t, "inbox_obs_id": "in1", "agent_id": w.agent})
    await put("obs_agent_inboxes", "in2", {"tenant_id": t, "inbox_obs_id": "in2", "agent_id": "someone-else"})
    await put("obs_agent_messages", "m1", {"tenant_id": t, "message_obs_id": "m1", "inbox_obs_id": "in1"})
    await put("obs_agent_messages", "m2", {"tenant_id": t, "message_obs_id": "m2", "inbox_obs_id": "in2",
                                           "to_addresses": ["a@x", w.user]})
    await put("obs_agent_messages", "m3", {"tenant_id": t, "message_obs_id": "m3", "inbox_obs_id": "in2"})
    await put("obs_agent_attachments", "a1", {"tenant_id": t, "attachment_obs_id": "a1", "message_obs_id": "m1"})
    await put("obs_extracted_entities", "e1", {"tenant_id": t, "entity_obs_id": "e1", "attachment_obs_id": "a1"})
    await put("obs_x402_interactions", "i1", {"tenant_id": t, "interaction_id": "i1", "agent_id": w.agent})
    await put("obs_x402_settlements_obs", "s1", {"tenant_id": t, "settlement_obs_id": "s1", "interaction_id": "i1"})
    await put("obs_x402_settlements_obs", "s2", {"tenant_id": t, "settlement_obs_id": "s2", "interaction_id": "i9"})
    await put("obs_external_brokerages", "b1", {"tenant_id": t, "brokerage_obs_id": "b1", "agent_id": w.agent})
    await put("obs_portfolio_snapshots", "p1", {"tenant_id": t, "portfolio_obs_id": "p1", "brokerage_obs_id": "b1"})
    # Same agent ref in another tenant is never touched.
    await put("obs_agent_inboxes", "in-other", {"tenant_id": w.other_tenant, "inbox_obs_id": "in-o",
                                                "agent_id": w.agent})

    receipt = (await planes.erase_agentic_observability_plane(w.subject()))[
        planes.AGENTIC_OBSERVABILITY_COMPONENT]
    assert receipt.status == "completed"
    assert {r["inbox_obs_id"] for r in rows("obs_agent_inboxes", t)} == {"in2"}
    # m1 by cascade from the inbox, m2 by an exact recipient in a list field.
    assert {r["message_obs_id"] for r in rows("obs_agent_messages", t)} == {"m3"}
    assert rows("obs_agent_attachments", t) == [] and rows("obs_extracted_entities", t) == []
    assert rows("obs_x402_interactions", t) == []
    assert {r["settlement_obs_id"] for r in rows("obs_x402_settlements_obs", t)} == {"s2"}
    assert rows("obs_external_brokerages", t) == [] and rows("obs_portfolio_snapshots", t) == []
    assert len(rows("obs_agent_inboxes", w.other_tenant)) == 1
    assert receipt.detail["obs_agent_messages"] == 2 and receipt.records_impacted == sum(receipt.detail.values())



async def test_agentic_observability_erases_trading_observations_naming_the_subject():
    w = W()
    t = w.tenant
    base = {"tenant_id": t, "actor_id": "desk-bot", "owner_id": "acct-owner", "principal_id": None}
    await put("trading_observations", "o1", {**base, "observation_id": "o1", "actor_id": w.agent})
    await put("trading_observations", "o2", {**base, "observation_id": "o2", "principal_id": w.user})
    await put("trading_observations", "o3", {**base, "observation_id": "o3", "owner_id": w.entity})
    await put("trading_observations", "o4", {**base, "observation_id": "o4"})
    await put("trading_observations", "o5", {**base, "tenant_id": w.other_tenant, "observation_id": "o5",
                                             "actor_id": w.agent})

    receipt = (await planes.erase_agentic_observability_plane(w.subject()))[
        planes.AGENTIC_OBSERVABILITY_COMPONENT]
    assert receipt.status == "completed"
    # Actor, principal and owner each match exactly; an unrelated row and another tenant stay.
    assert {r["observation_id"] for r in rows("trading_observations", t)} == {"o4"}
    assert len(rows("trading_observations", w.other_tenant)) == 1
    assert receipt.detail["trading_observations"] == 3


async def test_identity_plane_revokes_trading_edges_at_reported_party_vertices():
    from connectors.external_account_observability.trading_graph import (
        party_vertex_id, portfolio_vertex_id)
    from shared.graph.graph import Edge, get_graph_client

    w = W()
    graph = get_graph_client()
    person = party_vertex_id("human", w.user)
    agent = party_vertex_id("agent", w.agent)
    account = portfolio_vertex_id(w.tenant, "pf-1")
    other_account = portfolio_vertex_id(w.other_tenant, "pf-1")
    await graph.add_edge(Edge("OWNS_REPORTED_PORTFOLIO", person, account, {"tenant_id": w.tenant}))
    await graph.add_edge(Edge("ACTED_ON_PORTFOLIO", agent, account, {"tenant_id": w.tenant}))
    await graph.add_edge(Edge("DELEGATES_TRADING_TO", person, agent, {"tenant_id": w.tenant}))
    # The bare party id is shared: another tenant's edge at the same vertex stays.
    await graph.add_edge(Edge("OWNS_REPORTED_PORTFOLIO", person, other_account,
                              {"tenant_id": w.other_tenant}))
    await graph.add_edge(Edge("ACTED_ON_PORTFOLIO", "agent:someone-else", account,
                              {"tenant_id": w.tenant}))

    receipt = (await planes.erase_identity_plane(w.subject()))[planes.GRAPH_EDGES_COMPONENT]
    assert receipt.detail["graph_edges_revoked"] == 3
    assert [e.to_vertex_id for e in await graph.get_edges(person, direction="both")] == [other_account]
    assert await graph.get_edges(agent, direction="both") == []
    assert [e.from_vertex_id for e in await graph.get_edges(account, direction="both")] == [
        "agent:someone-else"]

async def test_financial_holdings_cascade_from_owned_accounts():
    w = W()
    t = w.tenant
    await put("cd_accounts", "acc1", {"tenant_id": t, "account_id": "acc1", "owner_entity_id": w.entity})
    await put("cd_accounts", "acc2", {"tenant_id": t, "account_id": "acc2", "owner_entity_id": w.other_entity})
    await put("cd_orders", "o1", {"tenant_id": t, "order_id": "o1", "account_id": "acc1"})
    await put("cd_executions", "x1", {"tenant_id": t, "order_id": "o1"})  # no stored execution_id
    await put("cd_balances", "acc1:2026", {"tenant_id": t, "account_id": "acc1", "as_of": "2026"})
    await put("cd_balances", "acc2:2026", {"tenant_id": t, "account_id": "acc2", "as_of": "2026"})
    await put("cd_business_events", "be1", {"tenant_id": t, "entity_id": w.user})
    await put("cd_identity_links", "l1", {"tenant_id": t, "source_entity_id": "x", "target_entity_id": w.entity})
    await put("rwa_holders", "h1", {"tenant_id": t, "entity_id": w.entity, "asset_id": "a"})
    await put("rwa_holders", "h2", {"tenant_id": t, "entity_id": w.other_entity, "asset_id": "a"})

    receipt = (await planes.erase_financial_holdings_plane(w.subject()))[planes.FINANCIAL_HOLDINGS_COMPONENT]
    assert [r["account_id"] for r in rows("cd_accounts", t)] == ["acc2"]
    assert rows("cd_orders", t) == [] and rows("cd_executions", t) == []
    assert [r["account_id"] for r in rows("cd_balances", t)] == ["acc2"]
    assert rows("cd_business_events", t) == [] and rows("cd_identity_links", t) == []
    assert [r["entity_id"] for r in rows("rwa_holders", t)] == [w.other_entity]
    assert receipt.requires_recompute is True


async def test_intelligence_findings_and_aggregates_naming_the_subject():
    w = W()
    t = w.tenant
    await put("risk_assessments", "ra1", {"tenant_id": t, "assessment_id": "ra1", "subject_id": w.entity})
    await put("risk_signals", "rs1", {"tenant_id": t, "signal_id": "rs1", "subject_id": w.entity,
                                      "source": "risk360.manual"})
    await put("recommendations", "r1", {"tenant_id": t, "recommendation_id": "r1", "entity_id": w.entity})
    await put("recommendations", "r2", {"tenant_id": t, "recommendation_id": "r2", "entity_id": w.other_entity})
    await put("recommendation_feedback", "f1", {"tenant_id": t, "recommendation_id": "r1"})
    await put("recommendation_feedback", "f2", {"tenant_id": t, "recommendation_id": "r2"})
    await put("outcome_observations", "oc1", {"tenant_id": t, "outcome_id": "oc1", "entity_id": w.entity})
    await put("recommendation_feedback", "f3", {"tenant_id": t, "recommendation_id": "r2", "outcome_id": "oc1"})
    await put("fraud_hypotheses", "fh1", {"tenant_id": t, "hypothesis_id": "fh1",
                                          "members": [{"entity_id": w.entity}]})
    await put("fleet_hypotheses", "fl1", {"tenant_id": t, "hypothesis_id": "fl1",
                                          "person_link": {"principal_entity_ids": ["someone"]}})
    await put("exploration_result_snapshots", "sn1", {"tenant_id": t, "snapshot_id": "sn1",
                                                      "rows": [{"entity": w.user}]})
    await put("external_outcome_events", "ev1", {"tenant_id": t, "id": "ev1",
                                                 "raw_payload": {"recipient": w.user}})

    await planes.erase_intelligence_findings_plane(w.subject())
    assert rows("risk_assessments", t) == [] and rows("risk_signals", t) == []
    assert [r["recommendation_id"] for r in rows("recommendations", t)] == ["r2"]
    # f1 via its recommendation, f3 via the subject's outcome; f2 is someone else's.
    assert [r["recommendation_id"] for r in rows("recommendation_feedback", t)] == ["r2"]
    assert len(rows("recommendation_feedback", t)) == 1
    assert rows("outcome_observations", t) == []
    assert rows("fraud_hypotheses", t) == []
    assert [r["hypothesis_id"] for r in rows("fleet_hypotheses", t)] == ["fl1"]
    assert rows("exploration_result_snapshots", t) == [] and rows("external_outcome_events", t) == []


async def test_agent_correlation_observations_and_their_keys():
    w = W()
    t = w.tenant
    await put("agent_correlation_observations", "aco1", {"tenant_id": t, "observation_id": "ob1",
                                                         "observation": {"actor_refs": [w.agent]}})
    await put("agent_correlation_observations", "aco2", {"tenant_id": t, "observation_id": "ob2",
                                                         "observation": {"actor_refs": ["x"]}})
    await put("agent_correlation_keys", "k1", {"tenant_id": t, "observation_id": "ob1", "key_value": "tok"})
    await put("agent_correlation_keys", "k2", {"tenant_id": t, "observation_id": "ob2", "key_value": "tok2"})
    await put("agent_correlation_verdicts", "v1", {"tenant_id": t, "left_observation_id": "ob1"})

    await planes.erase_agent_correlation_plane(w.subject())
    assert [r["observation_id"] for r in rows("agent_correlation_observations", t)] == ["ob2"]
    assert [r["observation_id"] for r in rows("agent_correlation_keys", t)] == ["ob2"]
    assert len(rows("agent_correlation_verdicts", t)) == 1  # legal retention stays


async def test_agent_correlation_erasure_takes_origin_records_and_account_mappings():
    w = W()
    t = w.tenant
    await put("agent_correlation_observations", "aco1", {"tenant_id": t, "observation_id": "aor_run_r1",
                                                         "observation": {"actor_refs": [w.agent]}})
    await put("agent_correlation_observations", "aco2", {"tenant_id": t, "observation_id": "aor_run_r2",
                                                         "observation": {"actor_refs": ["x"]}})
    await put("agent_origin_records", "or1", {"tenant_id": t, "record_id": "r1", "observation_id": "aor_run_r1",
                                              "record": {"kind": "run", "agent": "opaque"}})
    await put("agent_origin_records", "or2", {"tenant_id": t, "record_id": "r2", "observation_id": "aor_run_r2",
                                              "record": {"kind": "run", "agent": "x"}})
    # The record names the person directly even though its observation does not.
    await put("agent_origin_records", "or3", {"tenant_id": t, "record_id": "i3",
                                              "observation_id": "aor_initiation_i3",
                                              "record": {"kind": "initiation", "claimed_user": w.entity}})
    await put("agent_origin_account_mappings", "m1", {"tenant_id": t, "mapping_ref": "m1",
                                                      "principal_entity_id": w.entity, "issuer": "idp"})
    await put("agent_origin_account_mappings", "m2", {"tenant_id": t, "mapping_ref": "m2",
                                                      "principal_entity_id": w.other_entity, "issuer": "idp"})
    await put("agent_origin_records", "or-other", {"tenant_id": w.other_tenant, "record_id": "i9",
                                                   "observation_id": "aor_initiation_i9",
                                                   "record": {"kind": "initiation", "claimed_user": w.entity}})

    await planes.erase_agent_correlation_plane(w.subject())
    assert [r["record_id"] for r in rows("agent_origin_records", t)] == ["r2"]
    assert [r["mapping_ref"] for r in rows("agent_origin_account_mappings", t)] == ["m2"]
    assert len(rows("agent_origin_records", w.other_tenant)) == 1


async def test_agent_correlation_erasure_takes_initiations_bound_through_an_account_mapping():
    w = W()
    t = w.tenant
    await put("agent_origin_account_mappings", "m1", {"tenant_id": t, "mapping_ref": "m1",
                                                      "principal_entity_id": w.entity, "issuer": "idp",
                                                      "external_subject": "sub-1"})
    # Names the person only through the mapping: no claimed user, no entity ref.
    await put("agent_origin_records", "or1", {"tenant_id": t, "record_id": "i1",
                                              "observation_id": "aor_initiation_i1", "account_mapping_ref": "m1",
                                              "record": {"kind": "initiation", "trigger_kind": "human",
                                                         "account_mapping_ref": "m1", "issuer": "idp",
                                                         "external_subject": "sub-1"}})
    await put("agent_origin_records", "or2", {"tenant_id": t, "record_id": "i2",
                                              "observation_id": "aor_initiation_i2", "account_mapping_ref": "m9",
                                              "record": {"kind": "initiation", "account_mapping_ref": "m9"}})

    await planes.erase_agent_correlation_plane(w.subject())
    assert rows("agent_origin_account_mappings", t) == []
    assert [r["record_id"] for r in rows("agent_origin_records", t)] == ["i2"]


async def test_a_legal_hold_skips_the_whole_component():
    from shared.storage.lifecycle import StorageLifecycle

    w = W()
    await put("rwa_holders", "h1", {"tenant_id": w.tenant, "entity_id": w.entity})
    await put("cd_accounts", "acc1", {"tenant_id": w.tenant, "account_id": "acc1", "owner_entity_id": w.entity})
    hold = await StorageLifecycle().place_hold(w.tenant, reason="inquiry", subject_ref=w.entity)
    receipt = (await planes.erase_financial_holdings_plane(w.subject()))[planes.FINANCIAL_HOLDINGS_COMPONENT]
    assert receipt.status == "skipped_legal_hold"
    assert receipt.policy_decision_id == f"storage_legal_hold:{hold['hold_id']}"
    assert len(rows("rwa_holders", w.tenant)) == 1 and len(rows("cd_accounts", w.tenant)) == 1


async def test_connector_plane_erases_identity_review_records_with_source_identities():
    from identity.identity.repository import IdentityResolutionRepository

    w = W()
    t = w.tenant
    repo = IdentityResolutionRepository()
    await repo._source_identities.insert("si1", {"id": "si1", "tenant_id": t,  # noqa: SLF001
                                                 "canonical_entity_id": w.entity})
    await put("identity_pending_reviews", "pr1", {"id": "pr1", "tenant_id": t,
                                                  "identify_source_identity_id": "si-other",
                                                  "candidate_source_identity_ids": ["si1", "si2"]})
    await put("identity_pending_reviews", "pr2", {"id": "pr2", "tenant_id": t,
                                                  "identify_source_identity_id": "si-x",
                                                  "candidate_source_identity_ids": ["si-y"]})
    await put("provider_identity_evidence_anchors", "an1", {"id": "an1", "tenant_id": t,
                                                            "source_identity_id": "si1"})
    await put("stablecoin_identity_links", "sl1", {"link_id": "sl1", "tenant_id": t, "entity_id": w.entity})

    receipt = (await planes.erase_connector_plane(w.subject()))[planes.CONNECTOR_RECORDS_COMPONENT]
    assert [r["id"] for r in rows("identity_pending_reviews", t)] == ["pr2"]
    assert rows("provider_identity_evidence_anchors", t) == [] and rows("stablecoin_identity_links", t) == []
    assert receipt.detail["identity_pending_reviews"] == 1
    assert receipt.detail["source_identities"] == 1


async def test_identity_plane_clears_the_dsr_subject_index():
    from governance.dsr_propagation.indexes import SubjectIndex

    w = W()
    index = SubjectIndex()
    await index.record_subject_ref(w.tenant, w.user, "silver_facts", "row-1")
    await index.record_subject_ref(w.tenant, "someone-else", "silver_facts", "row-2")
    receipt = (await planes.erase_identity_plane(w.subject()))[planes.IDENTITY_SUBJECTS_COMPONENT]
    assert receipt.detail["dsr_subject_index"] == 1
    assert await index.find_impacted(w.tenant, w.user) == {}
    assert await index.find_impacted(w.tenant, "someone-else") == {"silver_facts": ["row-2"]}


async def test_agent_communication_observations_and_their_bodies():
    w = W()
    t = w.tenant
    await put("agent_communication_observations", "acm1", {
        "tenant_id": t, "observation_id": "m1", "sender": "runtime-a", "recipients": ["runtime-b"],
        "resolution": {"sender": {"ref": "runtime-a", "canonical_agent_entity_id": w.entity}}})
    await put("agent_communication_observations", "acm2", {
        "tenant_id": t, "observation_id": "m2", "sender": w.agent, "recipients": ["tool:search"]})
    await put("agent_communication_observations", "acm3", {
        "tenant_id": t, "observation_id": "m3", "sender": "runtime-c", "recipients": ["runtime-d"]})
    for key, oid in (("acp1", "m1"), ("acp2", "m2"), ("acp3", "m3")):
        await put("agent_communication_payloads", key, {"tenant_id": t, "observation_id": oid, "body": "aGk="})
    await put("agent_communication_translations", "tr1", {"tenant_id": t, "translation_id": "tr1",
                                                          "observation_ids": ["m3", "m1"], "text": "x"})
    await put("agent_communication_translations", "tr2", {"tenant_id": t, "translation_id": "tr2",
                                                          "observation_ids": ["m3"], "text": "y"})
    await put("agent_communication_observations", "acm-o", {
        "tenant_id": w.other_tenant, "observation_id": "m1", "sender": w.agent, "recipients": ["x"]})

    await planes.erase_agent_communication_plane(w.subject())
    assert [r["observation_id"] for r in rows("agent_communication_observations", t)] == ["m3"]
    assert [r["observation_id"] for r in rows("agent_communication_payloads", t)] == ["m3"]
    # A cached translation any erased observation used goes too.
    assert [r["translation_id"] for r in rows("agent_communication_translations", t)] == ["tr2"]
    assert len(rows("agent_communication_observations", w.other_tenant)) == 1


async def test_a_persons_imported_agent_sessions_are_erased():
    w = W()
    await put("agent_session_records", "s1", {"tenant_id": w.tenant, "person_id": w.user})
    await put("agent_session_records", "s2", {"tenant_id": w.tenant, "person_id": "someone-else"})
    await put("agent_session_records", "s3", {"tenant_id": w.other_tenant, "person_id": w.user})
    receipt = (await planes.erase_agent_session_plane(w.subject()))[planes.AGENT_SESSION_COMPONENT]
    assert receipt.records_impacted == 1
    assert [r["id"] for r in rows("agent_session_records", w.tenant)] == ["s2"]
    assert len(rows("agent_session_records", w.other_tenant)) == 1
    assert ("agent_sessions", (planes.AGENT_SESSION_COMPONENT,), planes.erase_agent_session_plane) in planes.ENTITY_PLANES
