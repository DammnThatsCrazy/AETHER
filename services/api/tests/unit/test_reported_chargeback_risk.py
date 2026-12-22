"""A reported chargeback is observed payment risk on the buyer (Value360 financial_risk)."""

from __future__ import annotations

import pytest

from intelligence.risk360 import assessment_producer
from intelligence.risk360.signals import (
    REPORTED_CHARGEBACK_DIMENSION,
    REPORTED_CHARGEBACK_SOURCE,
    signal_from_reported_chargeback,
)
from shared.contracts_models.epistemic import EpistemicStatus

TENANT = "tenant-cb"


def _adjustment(**overrides):
    row = {
        "tenant_id": TENANT, "adjustment_id": "adj-1", "conversion_id": "conv-1",
        "adjustment_type": "chargeback", "amount": "-7.5", "currency": "USD",
        "occurred_at": "2026-11-24T09:31:00Z",
    }
    row.update(overrides)
    return row


def test_chargeback_is_observed_payment_risk_scored_by_disputed_share():
    [signal] = signal_from_reported_chargeback(
        _adjustment(), tenant_id=TENANT, subject_id="ent-1", purchase_amount=42.5,
    )
    assert signal.subject_kind == "entity" and signal.subject_id == "ent-1"
    assert signal.risk_dimension == REPORTED_CHARGEBACK_DIMENSION == "payment"
    assert signal.source == REPORTED_CHARGEBACK_SOURCE
    assert signal.claim_state == EpistemicStatus.OBSERVED
    assert signal.score == pytest.approx(7.5 / 42.5)
    [ref] = signal.evidence_refs
    assert ref.uri == "store://revenue_adjustments/adj-1"
    assert ref.observedAt == "2026-11-24T09:31:00Z"


@pytest.mark.parametrize("occurred_at, expected", [
    ("2026-11-24T09:31:00Z", "2026-11-24T09:31:00+00:00"),
    ("not-a-time", None),
    (None, None),
])
def test_the_signal_is_observed_when_the_chargeback_occurred(occurred_at, expected):
    [signal] = signal_from_reported_chargeback(
        _adjustment(occurred_at=occurred_at), tenant_id=TENANT, subject_id="ent-1", purchase_amount=42.5,
    )
    assert (signal.observed_at.isoformat() if signal.observed_at else None) == expected


def test_signal_id_is_deterministic():
    a = signal_from_reported_chargeback(_adjustment(), tenant_id=TENANT, subject_id="ent-1", purchase_amount=42.5)
    b = signal_from_reported_chargeback(_adjustment(), tenant_id=TENANT, subject_id="ent-1", purchase_amount=42.5)
    assert a[0].signal_id == b[0].signal_id


@pytest.mark.parametrize("disputed, purchase, expected", [
    ("-50", 42.5, 1.0),        # disputed more than the purchase: capped at 1
    ("-7.5", None, None),      # unknown purchase value: no invented score
    ("-7.5", 0, None),
    ("-7.5", "nan", None),
    ("0", 42.5, None),
    ("x", 42.5, None),
])
def test_score_is_none_or_capped(disputed, purchase, expected):
    [signal] = signal_from_reported_chargeback(
        _adjustment(amount=disputed), tenant_id=TENANT, subject_id="ent-1", purchase_amount=purchase,
    )
    assert signal.score == expected


@pytest.mark.parametrize("overrides, tenant, subject", [
    ({"adjustment_type": "refund"}, TENANT, "ent-1"),
    ({"tenant_id": "other"}, TENANT, "ent-1"),
    ({"adjustment_id": None}, TENANT, "ent-1"),
    ({"conversion_id": ""}, TENANT, "ent-1"),
    ({}, TENANT, ""),
])
def test_anything_but_an_exact_chargeback_row_yields_nothing(overrides, tenant, subject):
    assert signal_from_reported_chargeback(
        _adjustment(**overrides), tenant_id=tenant, subject_id=subject, purchase_amount=42.5,
    ) == []


@pytest.mark.asyncio
async def test_producer_assesses_the_buyers_single_canonical_entity(monkeypatch):
    calls = []

    async def owner(tenant_id, user_id):
        return "ent-1" if (tenant_id, user_id) == (TENANT, "buyer-1") else None

    async def assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a-1"}

    monkeypatch.setattr("identity.identity.profile_identity.canonical_entity_for_sdk_user", owner)
    monkeypatch.setattr(assessment_producer, "assess_subject_signals", assess)
    result = await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, user_id="buyer-1", adjustment=_adjustment(), purchase_amount=42.5,
    )
    assert result == {"assessment_id": "a-1"}
    [call] = calls
    assert (call["subject_kind"], call["subject_id"]) == ("entity", "ent-1")
    assert call["new_signals"][0].risk_dimension == "payment"


@pytest.mark.asyncio
@pytest.mark.parametrize("user_id", [None, "unknown-buyer"])
async def test_producer_skips_without_a_single_owner(monkeypatch, user_id):
    async def owner(tenant_id, user_id):
        return None

    async def assess(**kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("assessed without an owner")

    monkeypatch.setattr("identity.identity.profile_identity.canonical_entity_for_sdk_user", owner)
    monkeypatch.setattr(assessment_producer, "assess_subject_signals", assess)
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, user_id=user_id, adjustment=_adjustment(),
    ) is None


@pytest.mark.asyncio
async def test_producer_never_raises(monkeypatch):
    async def owner(tenant_id, user_id):
        raise RuntimeError("identity down")

    monkeypatch.setattr("identity.identity.profile_identity.canonical_entity_for_sdk_user", owner)
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, user_id="buyer-1", adjustment=_adjustment(),
    ) is None


@pytest.mark.asyncio
async def test_a_provider_confirmed_purchase_assesses_its_own_entity(monkeypatch):
    calls = []

    async def owner(tenant_id, user_id):
        return {"buyer-1": "ent-1", "other": "ent-2"}.get(user_id)

    async def assess(**kwargs):
        calls.append(kwargs["subject_id"])
        return {"assessment_id": "a-1"}

    monkeypatch.setattr("identity.identity.profile_identity.canonical_entity_for_sdk_user", owner)
    monkeypatch.setattr(assessment_producer, "assess_subject_signals", assess)
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, entity_id="ent-1", reporter_user_id="buyer-1", adjustment=_adjustment(),
    ) == {"assessment_id": "a-1"}
    # A report from a user who resolves to another person assesses no one.
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, entity_id="ent-1", reporter_user_id="other", adjustment=_adjustment(),
    ) is None
    assert calls == ["ent-1"]


@pytest.mark.asyncio
async def test_exactly_one_buyer_reference_is_required():
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, adjustment=_adjustment(),
    ) is None
    assert await assessment_producer.assess_reported_chargeback(
        tenant_id=TENANT, user_id="buyer-1", entity_id="ent-1", adjustment=_adjustment(),
    ) is None


# --- Commerce360 product risk: the same dispute on each named catalog product ---

from types import SimpleNamespace  # noqa: E402

from intelligence.risk360.signals import (  # noqa: E402
    DISPUTED_PRODUCT_ORDER_SOURCE,
    signal_from_disputed_product_order,
)


def _stored(**overrides):
    row = _adjustment(**overrides)
    return row


def test_disputed_product_is_unscored_observed_payment_risk_on_the_product():
    [signal] = signal_from_disputed_product_order(_stored(), tenant_id=TENANT, product_id="mug-1")
    assert (signal.subject_kind, signal.subject_id) == ("product", "mug-1")
    assert signal.risk_dimension == "payment"
    assert signal.source == DISPUTED_PRODUCT_ORDER_SOURCE
    assert signal.claim_state == EpistemicStatus.OBSERVED
    assert signal.score is None
    assert {ref.uri for ref in signal.evidence_refs} == {
        "store://revenue_adjustments/adj-1", "store://conversions/conv-1",
    }


@pytest.mark.parametrize("overrides", [
    {"adjustment_type": "refund"}, {"tenant_id": "other"}, {"adjustment_id": ""}, {"conversion_id": ""},
])
def test_only_an_exact_chargeback_row_names_a_product(overrides):
    assert signal_from_disputed_product_order(
        _stored(**overrides), tenant_id=TENANT, product_id="mug-1",
    ) == []


class _Catalog:
    def __init__(self, ids):
        self.ids = set(ids)
        self.reads = []

    async def get_product(self, tenant_id, product_id):
        self.reads.append(product_id)
        if product_id in self.ids:
            return SimpleNamespace(tenant_id=tenant_id, product_id=product_id)
        return None


@pytest.mark.asyncio
async def test_only_persisted_catalog_products_are_assessed(monkeypatch):
    calls = []

    async def fake_assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a"}

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", fake_assess)
    catalog = _Catalog({"mug-1"})
    assessed = await assessment_producer.assess_disputed_products(
        tenant_id=TENANT, adjustment=_stored(),
        product_ids='["mug-1", "ghost", "mug-1"]', catalog=catalog,
    )
    assert assessed == 1
    assert catalog.reads == ["mug-1", "ghost"]
    assert [(c["subject_kind"], c["subject_id"]) for c in calls] == [("product", "mug-1")]


@pytest.mark.asyncio
async def test_product_reads_are_bounded(monkeypatch):
    async def ok(**_):
        return {"assessment_id": "a"}

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", ok)
    many = [f"p{i}" for i in range(assessment_producer.MAX_DISPUTED_PRODUCTS + 5)]
    catalog = _Catalog(many)
    assessed = await assessment_producer.assess_disputed_products(
        tenant_id=TENANT, adjustment=_stored(), product_ids=many, catalog=catalog,
    )
    assert assessed == len(catalog.reads) == assessment_producer.MAX_DISPUTED_PRODUCTS


@pytest.mark.asyncio
async def test_a_risk_outage_never_raises(monkeypatch):
    async def broken(**_):
        raise RuntimeError("risk store down")

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", broken)
    assert await assessment_producer.assess_disputed_products(
        tenant_id=TENANT, adjustment=_stored(), product_ids=["p1"], catalog=_Catalog({"p1"}),
    ) == 0
