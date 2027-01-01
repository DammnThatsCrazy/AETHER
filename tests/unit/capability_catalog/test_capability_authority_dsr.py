"""Erasing a person removes every authorization they gave or were given.

A capability authorization is a ``delegations`` row, and the person may be on
either side of it. Runs the same erasure a data subject request runs.
"""

from __future__ import annotations

import pytest

from repositories.repos import DelegationRepository, reset_in_memory_stores
from shared.common.common import NotFoundError
from governance.consent.erasure_planes import ErasureSubject, erase_agent_lineage_plane

from actions.agent_access_intelligence.authority import CapabilityAuthorityService
from actions.agent_access_intelligence.catalog_service import CapabilityCatalogService


@pytest.fixture(autouse=True)
def _clean_stores():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def svc():
    return CapabilityAuthorityService()


async def _seed_capability(tenant_id: str = "t1") -> str:
    result = await CapabilityCatalogService().record_from_fact({
        "tenant_id": tenant_id,
        "source_event_id": "e1",
        "event_name": "agent_tool_invocation_observed",
        "occurred_at": "2026-07-24T00:00:00Z",
        "agent_id": "agentA",
        "tool_name": "search",
        "server_name": "srvX",
        "provider": "acme",
    })
    return result["capability_id"]


async def _erase(subject: str) -> None:
    await erase_agent_lineage_plane(ErasureSubject(tenant_id="t1", user_id=subject))


async def test_erasure_removes_authorizations_granted_to_the_subject(svc):
    """The subject is the grantee (the agent)."""
    cap_id = await _seed_capability()
    mine = await svc.grant(
        tenant_id="t1", granted_by_entity_id="ownerU", agent_id="agentA", capability_id=cap_id
    )
    other = await svc.grant(
        tenant_id="t1", granted_by_entity_id="ownerU", agent_id="agentB", capability_id=cap_id
    )
    assert len(await svc.list(tenant_id="t1")) == 2

    await _erase("agentA")

    remaining = await svc.list(tenant_id="t1")
    assert [r["authorization_id"] for r in remaining] == [other["authorization_id"]]
    with pytest.raises(NotFoundError):
        await svc.get(tenant_id="t1", authorization_id=mine["authorization_id"])


async def test_erasure_removes_authorizations_granted_by_the_subject(svc):
    """The subject is the grantor (the human who authorized the agent)."""
    cap_id = await _seed_capability()
    by_subject = await svc.grant(
        tenant_id="t1", granted_by_entity_id="ownerU", agent_id="agentA", capability_id=cap_id
    )
    by_other = await svc.grant(
        tenant_id="t1", granted_by_entity_id="ownerV", agent_id="agentA", capability_id=cap_id
    )

    await _erase("ownerU")

    remaining = await svc.list(tenant_id="t1")
    assert [r["authorization_id"] for r in remaining] == [by_other["authorization_id"]]
    assert by_subject["authorization_id"] not in {r["authorization_id"] for r in remaining}


async def test_erasure_reaches_ordinary_delegations_too(svc):
    """The new steps are a deliberate behavioural change for pre-existing rows."""
    delegations = DelegationRepository()
    await delegations.grant(
        delegation_id="ordinary-grantee",
        tenant_id="t1",
        grantor_entity_id="ownerU",
        grantee_entity_id="subject",
        scope={"actions": ["transfer"], "resources": ["wallet:w1"]},
    )
    await delegations.grant(
        delegation_id="ordinary-grantor",
        tenant_id="t1",
        grantor_entity_id="subject",
        grantee_entity_id="agentZ",
        scope={"actions": ["transfer"], "resources": ["wallet:w2"]},
    )
    await delegations.grant(
        delegation_id="unrelated",
        tenant_id="t1",
        grantor_entity_id="ownerU",
        grantee_entity_id="agentZ",
        scope={"actions": ["transfer"], "resources": ["wallet:w3"]},
    )

    await _erase("subject")

    assert await delegations.find_by_id("ordinary-grantee") is None
    assert await delegations.find_by_id("ordinary-grantor") is None
    assert await delegations.find_by_id("unrelated") is not None
