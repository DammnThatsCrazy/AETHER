"""Deleting a workspace erases its capability catalogue and leaves other workspaces alone."""

from __future__ import annotations

import pytest

from repositories.repos import reset_in_memory_stores
from tenancy.account_lifecycle.tenant_rows import erase_tenant_rows, load_storage_policies

from actions.agent_access_intelligence.catalog_service import capability_catalog_service


@pytest.fixture(autouse=True)
def _clean_stores():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


def _fact(tenant_id: str, source_event_id: str):
    return {
        "tenant_id": tenant_id,
        "source_event_id": source_event_id,
        "event_name": "agent_tool_invocation_observed",
        "occurred_at": "2026-07-24T00:00:00Z",
        "agent_id": "agentA",
        "tool_name": "search",
        "server_name": "srvX",
        "provider": "acme",
    }


async def test_every_capability_table_is_erased_with_its_workspace():
    rules = load_storage_policies()
    tables = {name for name in rules if name.startswith("capability_")}
    assert {"capability_catalog", "capability_declarations", "capability_installations"} <= tables
    assert {rules[name].delete_behavior for name in tables} == {"hard_delete"}


async def test_tenant_erasure_removes_only_that_tenant():
    await capability_catalog_service.record_from_fact(_fact("t1", "a"))
    await capability_catalog_service.record_from_fact(_fact("t2", "b"))
    assert len(await capability_catalog_service.list_capabilities("t1")) == 1
    assert len(await capability_catalog_service.list_installations("t1")) == 1

    await erase_tenant_rows("t1")

    assert await capability_catalog_service.list_capabilities("t1") == []
    assert await capability_catalog_service.list_installations("t1") == []
    assert len(await capability_catalog_service.list_capabilities("t2")) == 1
