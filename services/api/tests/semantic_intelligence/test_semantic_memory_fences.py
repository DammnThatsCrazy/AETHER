"""Tenant data-boundary fences on memory-plane writes (feature generation).

A memory, context card or embedding about a subject is derived from that
subject's data. When the tenant raised the subject's data category to a fence
that forbids ``feature_generation`` (``electric`` or ``vault``), the write is
refused before any consent decision is recorded. Cards inherit the subject type
of their source memories; embeddings that of their cards' memories.
"""
from __future__ import annotations

import asyncio

import pytest

from governance.policy import fences
from tests.semantic_intelligence.test_semantic_memory_write_routes import (  # noqa: F401
    SUBJECT,
    TENANT,
    _client,
    _consent,
    _decisions,
    _isolate,
    _memory,
    _observation,
)


def _raise(category: str, fence: str, tenant: str = TENANT) -> None:
    asyncio.run(fences.fence_resolver.set_override(
        tenant_id=tenant, data_category=category, fence=fence, actor_id="admin-1",
    ))


def _card(**extra) -> dict:
    return {
        "card_id": "card_fence_1", "subject_ref": SUBJECT, "card_kind": "summary",
        "title": "Reception", "summary": "Recommends the product.",
        "source_memory_ids": ["mem_memory_route_1"], "purpose": "personalization", **extra,
    }


def test_profile_memory_refused_when_its_category_is_fenced(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    observation = _observation(client)
    _raise("deterministic_identity", "electric")

    response = client.post("/v1/semantic/memory/records", json=_memory(observation))

    assert response.status_code == 403
    assert "fence_blocked:electric:feature_generation:deterministic_identity" in response.text
    assert _decisions() == []  # refused before a consent decision was recorded


def test_wrought_iron_raise_lets_feature_generation_through(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    observation = _observation(client)
    _raise("pseudonymous", "wrought_iron")

    assert client.post("/v1/semantic/memory/records", json=_memory(observation)).status_code == 200


def test_subject_type_without_a_person_level_category_is_not_fenced(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    observation = _observation(client)
    _raise("deterministic_identity", "vault")

    response = client.post(
        "/v1/semantic/memory/records", json=_memory(observation, subject_type="product"))

    assert response.status_code == 200, response.text


def test_fence_of_another_tenant_does_not_apply(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    observation = _observation(client)
    _raise("deterministic_identity", "vault", tenant="someone_else")

    assert client.post("/v1/semantic/memory/records", json=_memory(observation)).status_code == 200


def test_card_inherits_the_subject_type_of_its_source_memories(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    assert client.post(
        "/v1/semantic/memory/records", json=_memory(_observation(client))).status_code == 200
    _raise("pseudonymous", "vault")

    response = client.post("/v1/semantic/memory/cards", json=_card())

    assert response.status_code == 403
    assert "fence_blocked:vault:feature_generation:pseudonymous" in response.text


def test_card_citing_an_existing_decision_is_still_fenced(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    assert client.post(
        "/v1/semantic/memory/records", json=_memory(_observation(client))).status_code == 200
    _raise("deterministic_identity", "electric")

    body = {k: v for k, v in _card().items() if k != "purpose"}
    response = client.post(
        "/v1/semantic/memory/cards", json={**body, "policy_decision_ref": "cpd_existing"})

    assert response.status_code == 403
    assert "feature_generation:deterministic_identity" in response.text


def test_card_with_unresolved_sources_is_refused_only_when_the_tenant_raised_a_fence(
    monkeypatch,
) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    body = _card(source_memory_ids=["mem_does_not_exist"])
    assert client.post("/v1/semantic/memory/cards", json=body).status_code != 403

    _raise("wallet", "electric")
    response = client.post("/v1/semantic/memory/cards", json=body)
    assert response.status_code == 403
    assert "fence_categories_unknown" in response.text


def test_unreadable_fence_store_refuses_the_write(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    observation = _observation(client)

    async def _broken(*_a, **_k):
        raise RuntimeError("fence store down")

    monkeypatch.setattr(fences.fence_resolver, "list_overrides", _broken)
    fences.fence_resolver._cache.clear()  # the observation write cached a readable answer
    response = client.post("/v1/semantic/memory/records", json=_memory(observation))
    assert response.status_code == 503
    assert "fence_unavailable" in response.text


def test_embedding_inherits_the_subject_type_through_its_cards(monkeypatch) -> None:
    _consent(monkeypatch, (True, None))
    client = _client()
    assert client.post(
        "/v1/semantic/memory/records", json=_memory(_observation(client))).status_code == 200
    assert client.post("/v1/semantic/memory/cards", json=_card()).status_code == 200
    embedding = {
        "embedding_id": "emb_fence_1", "subject_ref": SUBJECT, "card_ids": ["card_fence_1"],
        "provider_id": "prov", "model_id": "embed-small", "model_version": "1",
        "dimensions": 8, "vector_store": "vs", "namespace": "ns", "vector_ref": "vec-1",
        "producer_receipt_id": "rcpt-1", "purpose": "personalization",
        "observed_at": "2026-12-22T00:00:00+00:00",
    }
    _raise("deterministic_identity", "vault")

    response = client.post("/v1/semantic/memory/embeddings/metadata", json=embedding)

    assert response.status_code == 403
    assert "feature_generation:deterministic_identity" in response.text


# --- semantic observations: classification is feature generation -----------

def _observe(client, **extra):
    response = client.post("/v1/semantic/observations", json={
        "source_event_id": "evt_fence_1", "actor_ref": "profile_fence",
        "primary_subject_ref": SUBJECT, "content": "I recommend this product, it is excellent",
        "purposes": ["analytics"], **extra,
    })
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_observation_of_a_fenced_actor_is_recorded_unread():
    client = _client()
    _raise("pseudonymous", "electric")

    data = _observe(client)

    obs = data["semantic_observation"]
    assert obs["status"] == "abstained"
    assert obs["abstention_reason"] == "fence_blocked:electric:feature_generation:pseudonymous"
    assert obs.get("content") in (None, "")
    assert data["sentiment_observations"] == []


def test_observation_is_classified_under_a_wrought_iron_fence():
    client = _client()
    _raise("deterministic_identity", "wrought_iron")

    obs = _observe(client)["semantic_observation"]
    assert obs["status"] != "abstained" or not obs["abstention_reason"].startswith("fence")


def test_fenced_person_target_blocks_classification():
    client = _client()
    _raise("agent", "vault")

    obs = _observe(client, actor_type="agent")["semantic_observation"]
    assert obs["abstention_reason"] == "fence_blocked:vault:feature_generation:agent"

    _raise("deterministic_identity", "vault")
    obs = _observe(client, actor_type="product", target_type="person",
                   source_event_id="evt_fence_2")["semantic_observation"]
    assert obs["abstention_reason"] == "fence_blocked:vault:feature_generation:deterministic_identity"


def test_observation_with_no_person_level_subject_is_not_fenced():
    client = _client()
    for category in ("deterministic_identity", "pseudonymous", "agent"):
        _raise(category, "vault")

    obs = _observe(client, actor_type="product")["semantic_observation"]
    assert not (obs.get("abstention_reason") or "").startswith("fence")


def test_unreadable_fence_store_records_the_observation_unread(monkeypatch):
    client = _client()

    async def _broken(*_a, **_k):
        raise RuntimeError("fence store down")

    monkeypatch.setattr(fences.fence_resolver, "list_overrides", _broken)
    fences.fence_resolver._cache.clear()
    obs = _observe(client)["semantic_observation"]
    assert (obs["status"], obs["abstention_reason"]) == ("abstained", "fence_unavailable")
