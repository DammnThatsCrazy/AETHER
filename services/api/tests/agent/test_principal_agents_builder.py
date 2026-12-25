"""Shared principal-agents builder (route + Profile 360): grants scoped, no identity merge."""
from __future__ import annotations

import pytest

from actions.agent import behavior_read_model
from intelligence.agent_behavior.facts import AgentFact

pytestmark = pytest.mark.asyncio
T = "tenant-pa"


class Grants:
    def __init__(self, rows):
        self.rows = rows
        self.filters = None

    async def find_many(self, filters, limit):
        self.filters = filters
        return self.rows


def _fact(i, agent, principal=None):
    return AgentFact(event_id=f"e{i}", event_type="agent.tool.called", tenant_id=T, agent_ref=agent,
                     occurred_at=f"2026-11-14T10:0{i}:00Z", principal_id=principal)


async def test_only_this_tenants_active_grants_link_agents(monkeypatch):
    loads = []

    async def fake_load(tenant_id, ref):
        loads.append((tenant_id, ref))
        return [_fact(1, ref), _fact(1, ref)], ref == "agent-b"

    async def cut_short(tenant_id, entity_id, delegation_ids):
        return [], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", fake_load)
    monkeypatch.setattr(behavior_read_model, "load_person_work", cut_short)
    repo = Grants([
        {"tenant_id": T, "grantor_entity_id": "person-1", "grantee_entity_id": "agent-a"},
        {"tenant_id": T, "grantor_entity_id": "person-1", "grantee_entity_id": "agent-b"},
        {"tenant_id": T, "grantor_entity_id": "person-1", "grantee_entity_id": "agent-x",
         "revoked_at": "2026-11-01T00:00:00Z"},
        {"tenant_id": "other", "grantor_entity_id": "person-1", "grantee_entity_id": "agent-y"},
    ])
    data = await behavior_read_model.build_principal_agents(T, "person-1", grants_repo=repo)
    assert repo.filters == {"tenant_id": T, "grantor_entity_id": "person-1"}
    assert loads == [(T, "agent-a"), (T, "agent-b")]
    assert [a["agent_ref"] for a in data["agents"]] == ["agent-a", "agent-b"]
    assert all(a["link_basis"] == "recorded_grant" for a in data["agents"])
    assert data["identity_merge"] == "not_performed"
    assert data["source_truncated"] is True
    assert data["activity_capped_at"] == behavior_read_model.PRINCIPAL_AGENTS_CAP


class PagedGrants:
    def __init__(self, n, agents):
        self.rows = [{"delegation_id": f"g{i:03d}", "tenant_id": T, "grantor_entity_id": "person-1",
                      "grantee_entity_id": f"agent-{i % agents:03d}"} for i in range(n)]

    async def find_many(self, filters, limit, offset=0):
        return self.rows[offset:offset + limit]


async def _build(monkeypatch, n, agents):
    async def fake_load(tenant_id, ref):
        return [_fact(1, ref)], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", fake_load)
    return await behavior_read_model.build_principal_agents(T, "person-1", grants_repo=PagedGrants(n, agents))


async def test_the_26th_agent_is_counted_and_its_work_is_unknown_not_zero(monkeypatch):
    data = await _build(monkeypatch, 26, 26)
    assert data["agents_total"] == 26 and data["source_truncated"] is True
    last = data["agents"][-1]
    assert last["agent_ref"] == "agent-025" and last["activity_loaded"] is False and last["decisions"] is None
    assert data["agents"][0]["activity_loaded"] is True and data["agents"][0]["decisions"] is not None


async def test_exactly_25_agents_is_complete(monkeypatch):
    data = await _build(monkeypatch, 25, 25)
    assert data["agents_total"] == 25 and data["source_truncated"] is False


async def test_more_than_100_grants_are_read_for_a_person(monkeypatch):
    # The last agent is named only by the 120th grant.
    grants = PagedGrants(120, 1)
    grants.rows[-1]["grantee_entity_id"] = "agent-late"

    async def fake_load(tenant_id, ref):
        return [], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", fake_load)
    data = await behavior_read_model.build_principal_agents(T, "person-1", grants_repo=grants)
    assert [a["agent_ref"] for a in data["agents"]] == ["agent-000", "agent-late"]


async def test_the_list_is_bounded_and_says_so(monkeypatch):
    data = await _build(monkeypatch, 130, 130)
    assert len(data["agents"]) == data["agents_capped_at"] == 100
    assert data["agents_total"] == 130 and data["source_truncated"] is True
    assert data["activity_capped_at"] == 25 == sum(a["activity_loaded"] for a in data["agents"])


async def test_agents_whose_work_was_read_are_never_cut_from_the_list(monkeypatch):
    monkeypatch.setattr(behavior_read_model, "PRINCIPAL_AGENTS_LISTED", 3)

    async def fake_load(tenant_id, ref):
        # Four agents only named in the facts sort ahead of the one with a grant.
        return [_fact(1, ref), *[_fact(i, f"a-named-{i}", "person-1") for i in range(2, 6)]], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", fake_load)
    data = await behavior_read_model.build_principal_agents(T, "person-1", grants_repo=PagedGrants(1, 1))
    assert [a["agent_ref"] for a in data["agents"]] == ["a-named-2", "a-named-3", "agent-000"]
    assert data["agents_total"] == 5 and data["source_truncated"] is True
