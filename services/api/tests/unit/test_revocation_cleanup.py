"""Every way to revoke a grant lists the derived data that still needs clean-up."""
from __future__ import annotations

from connectors.integrations.data_rights.models import DataRightsGrantCreate, DataRightsGrantRevoke
from connectors.integrations.data_rights.service import data_rights_service
from tenancy.rights_authority import impact
from tenancy.rights_authority.repositories import rights_impact_repository


async def _revoked():
    grant = await data_rights_service.create_grant(
        DataRightsGrantCreate(
            tenant_id="clean", source_id="collector", connector_id="csv_import", connector_class="tenant_import",
            data_category="customer", raw_data_owner="tenant", source_relationship="organization_system",
            tenant_lake_allowed=True, legal_basis="contract",
        ),
        granted_by_user_id="u",
    )
    await revoke(grant.data_rights_grant_id)
    return grant.data_rights_grant_id


async def revoke(grant_id):
    return await data_rights_service.revoke_grant(
        grant_id, DataRightsGrantRevoke(revocation_reason="asked", revoked_by_user_id="u"), tenant_id="clean",
    )


async def rows(grant_id):
    return {row["component_type"]: row for row in await rights_impact_repository.list_for_tenant("clean", limit=500)
            if row["grant_id"] == grant_id}


async def test_a_plain_revoke_queues_one_open_item_per_kind_of_derived_data():
    queued = await rows(await _revoked())
    assert set(queued) == set(impact.RIGHTS_IMPACT_DIMENSIONS)
    assert {row["remediation_state"] for row in queued.values()} == {"pending"}


async def test_revoking_again_neither_repeats_nor_reopens_the_work():
    grant_id = await _revoked()
    done = (await rows(grant_id))["raw_object"]["impact_id"]
    await rights_impact_repository.update_state(done, "complete")
    await revoke(grant_id)
    summary = await impact.revocation_pipeline("clean", grant_id, "asked", delivery_evidence=["receipt"])
    after = await rows(grant_id)
    assert len([i for i in summary.impact_ids if i.startswith("rimp_")]) == len(after) == len(impact.RIGHTS_IMPACT_DIMENSIONS)
    assert after["raw_object"]["remediation_state"] == "complete"
    assert after["exported_artifact"]["required_action"] == "tenant_retains"
    assert done not in summary.unresolved


async def test_a_failed_queue_does_not_undo_the_revocation_and_the_next_revoke_repairs_it(monkeypatch):
    async def down(_items):
        raise RuntimeError

    with monkeypatch.context() as broken:
        broken.setattr(impact, "persist_impact_items", down)
        grant_id = await _revoked()
    assert (await data_rights_service.get_grant(grant_id, tenant_id="clean")).status.value == "revoked"
    assert await rows(grant_id) == {}
    await revoke(grant_id)
    assert set(await rows(grant_id)) == set(impact.RIGHTS_IMPACT_DIMENSIONS)
