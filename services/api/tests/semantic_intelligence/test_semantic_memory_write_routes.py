"""Memory-plane write routes decide consent at write time.

A memory, card or embedding write that names a ``purpose`` asks the consent
authority whether the subject currently consents to it, records AETHER's
``generate_feature`` decision and cites that decision as its policy evidence.
A denied decision refuses the write; an unreachable authority fails closed.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from intelligence.semantic_intelligence import routes as semantic_routes
from intelligence.semantic_intelligence import service as service_mod
from intelligence.semantic_intelligence.engine import get_store, set_store
from intelligence.semantic_intelligence.service import SemanticIntelligenceService
from intelligence.semantic_intelligence.store import DurableSemanticSentimentStore
from governance.policy.repositories import ConsentPolicyDecisionRepository
from repositories.repos import reset_in_memory_stores
from shared.auth.auth import Permissions, Role, TenantContext
from shared.common.common import AetherError

TENANT = "tenant_memory_writes"
SUBJECT = "prod_memory"


@pytest.fixture(autouse=True)
def _isolate():
    reset_in_memory_stores()
    original = get_store()
    set_store(DurableSemanticSentimentStore())
    service_mod.set_semantic_service(SemanticIntelligenceService())
    yield
    set_store(original)
    service_mod.set_semantic_service(SemanticIntelligenceService())
    reset_in_memory_stores()


def _client() -> TestClient:
    app = FastAPI()

    @app.exception_handler(AetherError)
    async def _aether_error(request, exc):
        return JSONResponse(status_code=exc.code.value, content=exc.to_dict())

    tenant = TenantContext(
        tenant_id=TENANT, user_id="user-memory", role=Role.VIEWER,
        permissions=[Permissions.READ, Permissions.WRITE],
    )

    @app.middleware("http")
    async def _inject(request, call_next):
        request.state.tenant = tenant
        return await call_next(request)

    app.include_router(semantic_routes.router)
    return TestClient(app)


def _consent(monkeypatch, outcome):
    import governance.consent.authority as authority

    async def evaluate(tenant_id, subject_id, anonymous_id, purpose, **_):
        if isinstance(outcome, Exception):
            raise outcome
        assert (tenant_id, subject_id, purpose) == (TENANT, SUBJECT, "personalization")
        return outcome

    monkeypatch.setattr(authority, "evaluate_consent", evaluate)


def _observation(client: TestClient) -> str:
    response = client.post("/v1/semantic/observations", json={
        "source_event_id": "evt_memory_1", "actor_ref": "profile_memory",
        "primary_subject_ref": SUBJECT, "content": "I recommend this product, it is excellent",
        "purposes": ["analytics"],
    })
    assert response.status_code == 200, response.text
    return response.json()["data"]["semantic_observation"]["observation_id"]


def _memory(observation_id: str, **extra) -> dict:
    return {
        "memory_id": "mem_memory_route_1", "subject_ref": SUBJECT, "subject_type": "profile",
        "memory_kind": "preference", "summary": "Recommends the product.", "confidence": 0.8,
        "source_observation_ids": [observation_id], "purpose": "personalization", **extra,
    }


def _decisions() -> list[dict]:
    import asyncio

    return asyncio.run(ConsentPolicyDecisionRepository().list_for_tenant(TENANT, limit=50))


def test_memory_write_records_and_cites_a_write_time_consent_decision(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    response = client.post("/v1/semantic/memory/records", json=_memory(_observation(client)))

    assert response.status_code == 200, response.text
    memory = response.json()["data"]
    decision = next(row for row in _decisions() if row["policy_decision_id"] == memory["policy_decision_ref"])
    assert decision["resource_type"] == "semantic_memory"
    assert decision["resource_id"] == "mem_memory_route_1"
    assert decision["action"] == "generate_feature"
    assert decision["allowed"] is True
    assert memory["required_consent_purposes_at_write"] == ["personalization"]


def test_memory_write_without_current_consent_is_refused(monkeypatch) -> None:
    _consent(monkeypatch, (False, "consent_missing"))
    client = _client()
    response = client.post("/v1/semantic/memory/records", json=_memory(_observation(client)))

    assert response.status_code == 403
    assert [row["allowed"] for row in _decisions()] == [False]


def test_memory_write_fails_closed_when_the_consent_authority_is_unreachable(monkeypatch) -> None:
    _consent(monkeypatch, RuntimeError("down"))
    client = _client()
    response = client.post("/v1/semantic/memory/records", json=_memory(_observation(client)))

    assert response.status_code == 503
    assert _decisions() == []


def test_memory_write_rejects_a_caller_supplied_policy_decision(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    body = _memory(_observation(client), policy_decision_ref="cpd_forged")
    assert client.post("/v1/semantic/memory/records", json=body).status_code == 422


def test_card_names_either_a_purpose_or_an_existing_decision(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    assert client.post("/v1/semantic/memory/records", json=_memory(_observation(client))).status_code == 200
    card = {
        "card_id": "card_memory_route_1", "subject_ref": SUBJECT, "card_kind": "summary",
        "title": "Reception", "summary": "Recommends the product.",
        "source_memory_ids": ["mem_memory_route_1"],
    }
    assert client.post("/v1/semantic/memory/cards", json=card).status_code == 422
    both = {**card, "purpose": "personalization", "policy_decision_ref": "cpd_x"}
    assert client.post("/v1/semantic/memory/cards", json=both).status_code == 422

    response = client.post("/v1/semantic/memory/cards", json={**card, "purpose": "personalization"})
    assert response.status_code == 200, response.text
    decision_id = response.json()["data"]["policy_decision_ref"]
    decision = next(row for row in _decisions() if row["policy_decision_id"] == decision_id)
    assert (decision["resource_type"], decision["resource_id"]) == ("semantic_context_card", "card_memory_route_1")
