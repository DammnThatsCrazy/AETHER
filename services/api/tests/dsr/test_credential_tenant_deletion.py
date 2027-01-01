"""Deleting a workspace removes its provider credential versions, and nobody else's."""
from __future__ import annotations

import pytest
from connectors.providers.credentials.authority import CredentialAuthority
from connectors.providers.credentials.repository import CredentialVersionRepo
from repositories.repos import reset_in_memory_stores
from tenancy.account_lifecycle.tenant_rows import erase_tenant_rows

SLOT = ("coinbase", "sandbox", "webhook_signing_secret")


@pytest.mark.parametrize("erase", [
    lambda _authority, tenant: erase_tenant_rows(tenant),
    lambda authority, tenant: authority.purge_tenant(tenant),
], ids=["workspace deletion", "purge"])
async def test_only_the_deleted_workspace_loses_its_credentials(erase):
    reset_in_memory_stores()
    authority = CredentialAuthority()
    for tenant in ("tenantA", "tenantB"):
        await authority.create_pending(tenant, *SLOT, "wh", created_by="admin")
        await authority.activate(tenant, *SLOT, credential_version=1, actor="admin")

    assert await erase(authority, "tenantA")

    repo = CredentialVersionRepo()
    assert await repo.versions_for_slot("tenantA", *SLOT) == []
    assert await repo.versions_for_slot("tenantB", *SLOT)
