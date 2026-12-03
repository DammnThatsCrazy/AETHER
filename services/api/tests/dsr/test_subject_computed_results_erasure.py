"""DSR erasure of computed results whose subject is the erased person."""

from __future__ import annotations

import pytest

from governance.consent import erasure_planes as planes
from intelligence.computation.repositories import get_computation_repository
from value.economic import commerce_value_producer as producer

TENANT = "tenant-dsr-computed"


def _order(amount: str, currency: str = "USD") -> dict:
    return {"kind": "order", "amount": amount, "currency": currency, "commerceOrderRef": "ref-1"}


async def _materialize(monkeypatch, tenant: str, entity: str, facts: list[dict]) -> None:
    async def evidence(tenant_id, kind, subject_id):
        return {"payment_facts": list(facts)}

    monkeypatch.setattr(producer, "_evidence", evidence)
    await producer.materialize_subject_commerce_value(tenant, "entity", entity)


async def _all(tenant: str, entity: str) -> list[dict]:
    return await get_computation_repository().list_for_subject(
        tenant, "entity", entity, include_superseded=True, limit=100)


@pytest.mark.asyncio
async def test_erasure_deletes_active_and_superseded_results_for_the_person_only(monkeypatch) -> None:
    await _materialize(monkeypatch, TENANT, "person-erased", [_order("100")])
    await _materialize(monkeypatch, TENANT, "person-erased", [_order("100"), _order("20"), {**_order("5"), "kind": "refund"}])  # restated
    await _materialize(monkeypatch, TENANT, "person-kept", [_order("50")])
    await _materialize(monkeypatch, "tenant-other", "person-erased", [_order("70")])
    assert len(await _all(TENANT, "person-erased")) == 6  # 3 active + 3 superseded

    receipts = await planes.erase_subject_computed_results_plane(
        planes.ErasureSubject(tenant_id=TENANT, user_id="sdk-user", entity_ids=frozenset({"person-erased"})))

    receipt = receipts[planes.SUBJECT_COMPUTED_RESULTS_COMPONENT]
    assert receipt.status == "completed"
    assert receipt.detail == {"computed_results": 6, "computation_restatements": 3}
    assert await _all(TENANT, "person-erased") == []
    assert len(await _all(TENANT, "person-kept")) == 3
    assert len(await _all("tenant-other", "person-erased")) == 3


@pytest.mark.asyncio
async def test_a_legal_hold_skips_the_plane(monkeypatch) -> None:
    from shared.storage import lifecycle

    await _materialize(monkeypatch, TENANT, "person-held", [_order("100")])

    async def held(self, tenant_id, resource_type, ref):
        return {"hold_id": "hold-1", "reason": "litigation"} if resource_type == "computed_results" else None

    monkeypatch.setattr(lifecycle.StorageLifecycle, "active_hold", held)
    receipts = await planes.erase_subject_computed_results_plane(
        planes.ErasureSubject(tenant_id=TENANT, user_id="person-held"))

    assert receipts[planes.SUBJECT_COMPUTED_RESULTS_COMPONENT].status == "skipped_legal_hold"
    assert len(await _all(TENANT, "person-held")) == 3
