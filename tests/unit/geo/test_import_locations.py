"""C3: CSV import address columns become declared-address location facts.

Only country / region / city are mapped; a row is recorded only when the
tenant enabled ``declared_address`` and the subject consented to ``location``.
"""

from __future__ import annotations

import uuid

import pytest

from repositories.graph_mutation_ledger import reset_graph_ledger_memory
from repositories.repos import reset_in_memory_stores

from test_location_authority import _consent, _policy  # noqa: E402
import test_location_authority as base

TENANT = base.TENANT


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    import config.settings as settings_module
    import shared.graph.graph as graph_module
    from shared.graph.graph import GraphClient

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    client = GraphClient()
    monkeypatch.setattr(graph_module, "get_graph_client", lambda: client)
    reset_in_memory_stores()
    reset_graph_ledger_memory()
    yield client
    reset_in_memory_stores()
    reset_graph_ledger_memory()


async def _approved_import(rows: list[tuple[str, str, str, str]]) -> str:
    import ingestion.imports.service as import_service
    from connectors.integrations.data_rights.models import DataRightsGrantCreate
    from connectors.integrations.data_rights.service import data_rights_service

    actor = f"tenant-admin:{TENANT}"
    source_id = f"geo-import:{uuid.uuid4().hex}"
    await data_rights_service.create_grant(DataRightsGrantCreate(
        tenant_id=TENANT, source_id=source_id, connector_id="csv_import",
        connector_class="tenant_import", data_category="customer",
        data_sensitivity="sensitive_pii", raw_data_owner="tenant",
        source_relationship="organization_system", tenant_lake_allowed=True,
        tenant_graph_allowed=True, tenant_insights_allowed=True, legal_basis="contract",
    ), granted_by_user_id=actor)
    session = await import_service.create_import(TENANT, created_by=actor, source_id=source_id)
    import_id = session["id"]
    content = "customer,country,state,city\n" + "".join(",".join(r) + "\n" for r in rows)
    await import_service.store_file(TENANT, import_id, filename="addresses.csv",
                                    content=content.encode(), content_type="text/csv")
    await import_service.analyze_import(TENANT, import_id)
    await import_service.set_mapping(TENANT, import_id, [
        {"source_column": "customer", "primitive": "entity", "target_field": "external_id", "required": True},
        {"source_column": "customer", "primitive": "location", "target_field": "entity_ref", "required": True},
        {"source_column": "country", "primitive": "location", "target_field": "country", "required": True},
        {"source_column": "state", "primitive": "location", "target_field": "region"},
        {"source_column": "city", "primitive": "location", "target_field": "city"},
    ])
    validation = await import_service.validate_import(TENANT, import_id)
    assert validation["status"] in {"validated", "review_required"}, validation
    await import_service.approve_import(TENANT, import_id, approver=actor)
    return import_id


@pytest.mark.asyncio
async def test_imported_addresses_are_recorded_only_with_policy_and_consent():
    from graph.geo.location_facts import location_fact_repo
    from ingestion.imports.commit import commit_import

    await _policy(["declared_address"])
    await _consent(f"entity:{TENANT}:c-1")  # consent under the imported entity's subject id
    import_id = await _approved_import([("c-1", "US", "CA", "Oakland"), ("c-2", "US", "NY", "Albany")])
    result = await commit_import(TENANT, import_id)
    counts = result.get("counts") or (result.get("commit") or {}).get("counts") or {}
    assert counts["locations_recorded"] == 1 and counts["locations_skipped"] == 1

    rows = await location_fact_repo.active_facts_for_subject(TENANT, "entity", f"entity:{TENANT}:c-1")
    assert [(r["role"], r["region"]["region_id"]) for r in rows] == [
        ("declared_address", "geo:city:US-CA:oakland")]
    assert await location_fact_repo.active_facts_for_subject(
        TENANT, "entity", f"entity:{TENANT}:c-2") == []


@pytest.mark.asyncio
async def test_rollback_and_replay_retract_the_location_facts_the_commit_created(_env):
    # Codex review on #909: imported location facts and edges were not tracked
    # for rollback, so they outlived the import.
    from graph.geo.location_facts import location_fact_repo
    from ingestion.imports.commit import commit_import, replay_import, rollback_import

    client = _env
    subject = f"entity:{TENANT}:c-1"
    await _policy(["declared_address"])
    await _consent(subject)
    import_id = await _approved_import([("c-1", "US", "CA", "Oakland")])
    await commit_import(TENANT, import_id)
    assert len(await location_fact_repo.active_facts_for_subject(TENANT, "entity", subject)) == 1

    replayed = await replay_import(TENANT, import_id)
    replay_record = replayed.get("commit") or replayed
    assert len(replay_record.get("created_location_ids") or []) == 1  # the replay owns it now
    assert len(await location_fact_repo.active_facts_for_subject(TENANT, "entity", subject)) == 1

    out = await rollback_import(TENANT, import_id)
    assert out["location_facts_retracted"] == 1
    assert await location_fact_repo.active_facts_for_subject(TENANT, "entity", subject) == []
    assert [e for e in await client.get_edges(subject, direction="out")
            if e.edge_type == "LOCATED_AT"] == []
