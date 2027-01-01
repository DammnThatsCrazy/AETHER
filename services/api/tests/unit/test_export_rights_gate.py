"""WO-01: every route that hands data out asks the export rights gate first."""
from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from tenancy.rights_authority import projection_shadow as S

ROOT = Path(__file__).resolve().parents[2]
_PATH = re.compile(r"export|download|\.csv|\.pdf|evidence-pack|disclosures|/shared/|/shares'|/shares/(answer|\{)")

#: Routes that match the pattern and hand out no tenant data of their own.
NO_DATA = {
    "list_export_types": "names the export types", "list_audit_export_types": "names the export types",
    "ingestion/export/routes.py:create_export": "enqueues the export job, which decides before it writes",
    "create_export_route": "enqueues the export job, which decides before it writes",
    "principal_export": "enqueues the export job, which decides before it writes",
    "export_status": "job status", "get_export_status": "job status", "graph_export_status": "job status",
    "graph_export_download": "answers with a message, never data",
    "governance/consent/audit_routes.py:list_exports": "export metadata",
    "list_artifacts": "export metadata", "get_artifact_meta": "export metadata",
    "get_export_artifact_route": "export metadata", "get_audit_export": "export metadata without its payload",
    "get_export": "export metadata without its rows",
    "kyber_audit_export_health": "fleet counts for an operator",
    "list_evidence_packs": "Aether's own control evidence", "generate_evidence_pack": "Aether's own control evidence",
    "list_shares": "the caller's own offers", "read_offer": "the offer's terms",
    "shared_orders": "decided for the other workspace in the service (may_release)",
    "read_shared_case_file": "decided for the owning workspace (may_release)",
}


def _export_routes():
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] in {"tests", ".venv"}:
            continue
        source = path.read_text()
        if "APIRouter" not in source and "router" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for deco in node.decorator_list:
                if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                        and deco.func.attr in {"get", "post", "put"} and deco.args
                        and _PATH.search(ast.unparse(deco.args[0]))):
                    yield str(rel), node.name, ast.unparse(node)


def test_every_export_route_asks_the_gate_or_says_why_not():
    found = list(_export_routes())
    assert len(found) > 30  # the scan itself still finds them
    missing = [(f, n) for f, n, body in found
               if "govern_export(" not in body and "may_release(" not in body
               and n not in NO_DATA and f"{f}:{n}" not in NO_DATA]
    assert missing == []


def _request(**tenant):
    return SimpleNamespace(state=SimpleNamespace(request_id="r1", tenant=SimpleNamespace(tenant_id="t1", **tenant)))


@pytest.fixture
def decided(monkeypatch):
    seen, outcome = [], {"decisions": [], "would_restrict": []}

    async def evaluate(use, **kwargs):
        seen.append((use.name, kwargs["tenant_id"], kwargs["scope_id"], kwargs["artifact_ref"], kwargs["actor"]))
        return outcome

    monkeypatch.setattr(S, "evaluate_shadow", evaluate)
    return seen, outcome


DENIED = [{"source_id": "src-b", "allowed": False, "reason_codes": ["grant_revoked"]}]


async def test_off_asks_nothing(monkeypatch, decided):
    monkeypatch.setenv(S.EXPORT.env_var, "off")
    await S.govern_export(_request(), "graph")
    assert await S.may_release("t1", "graph", "a") and decided[0] == []


async def test_shadow_records_off_the_request_and_never_refuses(monkeypatch, decided):
    monkeypatch.setenv(S.EXPORT.env_var, "shadow")
    decided[1]["decisions"] = DENIED
    await S.govern_export(_request(user_id="u1"), "graph")
    assert await S.may_release("t2", "case", "f1")
    await asyncio.gather(*list(S._pending))
    assert decided[0] == [("export", "t1", "export:graph", "export:request:r1", "u1"),
                          ("export", "t2", "export:case", "export:f1", "tenant_exporter")]


async def test_enforce_refuses_with_the_reason_or_silently_to_outsiders(monkeypatch, decided):
    monkeypatch.setenv(S.EXPORT.env_var, "enforce")
    await S.govern_export(_request(), "graph")
    decided[1]["decisions"] = DENIED
    with pytest.raises(HTTPException) as err:
        await S.govern_export(_request(), "graph", tenant_id="t1")
    assert err.value.status_code == 403
    assert err.value.detail == {"code": "rights_restricted", "use": "export", "restricted_sources": ["src-b"],
                                "reason_codes": ["grant_revoked"]}
    assert await S.may_release("t1", "case", "f1") is False


async def test_a_row_breakdown_is_never_mistaken_for_a_source(monkeypatch):
    """A tenant that never held a grant has nothing to restrict."""
    monkeypatch.setenv(S.EXPORT.env_var, "enforce")

    async def none(_tenant):
        return []

    monkeypatch.setattr(S, "_active_source_ids", none)
    await S.enforce_export(tenant_id="t-none", export_type="consent", job_id="j", actor=None)
    with pytest.raises(TypeError):
        await S.enforce_export(tenant_id="t-none", export_type="consent", job_id="j", actor=None,
                               per_source={"rows": 3})


async def test_a_grant_can_allow_export_of_the_tenants_own_data_and_only_when_asked(monkeypatch):
    """Without a way to record it, enforce would refuse every export of every tenant with a source."""
    from connectors.integrations.data_rights.models import DataRightsGrantCreate
    from connectors.integrations.data_rights.service import GrantClassificationError, data_rights_service

    monkeypatch.setenv(S.EXPORT.env_var, "enforce")
    own = {"source_id": "crm", "connector_id": "csv_import", "connector_class": "tenant_import",
           "data_category": "customer", "raw_data_owner": "tenant", "source_relationship": "organization_system",
           "legal_basis": "contract"}

    async def export(tenant, **rights):
        await data_rights_service.create_grant(
            DataRightsGrantCreate(tenant_id=tenant, **own, **rights), granted_by_user_id="u")
        await S.enforce_export(job_id="j", tenant_id=tenant, export_type="audit_log", actor="u")

    await export("exports-yes", tenant_export_allowed=True)
    with pytest.raises(S.RightsRestricted):
        await export("exports-no")
    with pytest.raises(GrantClassificationError, match="export_requires_tenant_owned_data"):
        await data_rights_service.create_grant(DataRightsGrantCreate(
            tenant_id="t", tenant_export_allowed=True, **{**own, "raw_data_owner": "partner",
            "source_relationship": "partner_feed", "connector_class": "partner_feed", "contract_id": "c"},
        ), granted_by_user_id="u")


async def test_connecting_a_tenant_system_allows_export_and_keeps_the_other_rights(monkeypatch):
    """Owner decision 2027-01-01: grants made by connecting carry export, for tenant-owned data only."""
    from connectors.integrations.data_rights.service import data_rights_service
    from connectors.provider_runtime.organization_grants import ensure_organization_system_grant
    from ingestion.imports.service import ensure_file_import_source
    from tenancy.rights_authority.contracts import RightsDecisionRequest
    from tenancy.rights_authority.resolver import effective_rights_resolver

    monkeypatch.setenv(S.EXPORT.env_var, "enforce")
    connection = SimpleNamespace(provider_identity="shopify.admin", connection_id="c1", tenant_id="t-conn")
    await ensure_organization_system_grant(connection, "a1", actor="u")
    await ensure_file_import_source("t-conn", actor="u")
    grants = await data_rights_service.list_grants(tenant_id="t-conn")
    assert len(grants) == 2
    await S.enforce_export(tenant_id="t-conn", export_type="audit_log", job_id="j", actor="u")
    for grant in grants:
        decision = await effective_rights_resolver.resolve_request(RightsDecisionRequest(
            tenant_id="t-conn", source_id=grant.source_id, actor="u",
            requested_use="derive", purpose="tenant_analytics", destination="tenant"))
        assert decision.allowed and "derive" in decision.permitted_derivations
