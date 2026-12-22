"""Agent registration must leave an owner edge Agent360 can resolve.

Agent360's owner relationship read accepts an ``OWNS`` edge only when it carries
a stable ``idempotency_key`` (its evidence id). The mutation gateway stamps that
key in shadow/enforce mode but projects edges untouched in ``off`` mode, which
is the default and what staging runs. ``POST /v1/agents`` therefore stamps the
same key itself, so a registered agent resolves its owner in every gateway mode.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["off", "shadow"])
async def test_registered_agent_owner_edge_resolves_in_agent360(monkeypatch, mode):
    from config.settings import settings
    from actions.agent import user_agents
    from actions.agent.agent360_provider import RepositoryAgent360Source
    from dependencies.providers import get_graph
    from shared.graph.edge_properties import make_edge_idempotency_key

    import dataclasses

    monkeypatch.setattr(
        settings,
        "temporal_observatory",
        dataclasses.replace(settings.temporal_observatory, mutation_gateway_mode=mode),
    )
    tenant_id = f"tenant-owner-edge-{mode}"
    agent_id = f"agent-owner-edge-{mode}"
    tenant = SimpleNamespace(
        tenant_id=tenant_id, user_id="user-1", require_permission=lambda _p: None
    )
    await user_agents.register(
        user_agents.AgentRegister(
            agent_id=agent_id, owner_entity_id="owner-1", model="model-x"
        ),
        SimpleNamespace(state=SimpleNamespace(tenant=tenant)),
        graph=get_graph(),
    )

    batch = await RepositoryAgent360Source().owner_relationships(
        tenant_id, "owner-1", agent_id
    )

    assert batch.scope_mismatch is False
    assert len(batch.rows) == 1
    expected = make_edge_idempotency_key(tenant_id, "OWNS", "owner-1", agent_id, "")
    assert batch.rows[0]["evidence_ref"]["id"] == expected
