"""Kyber cross-tenant search scopes by tenant record id (Codex #907).

Registration and admin creation key a tenant record by its id and write no
``tenant_id`` property, so a scope built from ``tenant_id`` alone dropped them.
"""

import pytest


@pytest.mark.asyncio
async def test_registered_tenants_are_in_the_search_scope():
    from governance.kyber.graph.routes import search_scope_tenant_ids
    from repositories.repos import AdminRepository, reset_in_memory_stores

    reset_in_memory_stores()
    repo = AdminRepository()
    await repo.insert("tenant_registered", {"name": "Registered", "plan": "alpha"})
    await repo.insert("tenant_legacy", {"tenant_id": "tenant_legacy", "name": "Legacy"})
    rows = await repo.find_many(limit=1000)
    assert search_scope_tenant_ids(rows) == ["tenant_legacy", "tenant_registered"]
    assert search_scope_tenant_ids([{"id": ""}, {}]) == []
