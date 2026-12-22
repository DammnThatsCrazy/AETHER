"""Paid commerce orders become canonical purchase conversions only on exact joins."""

from __future__ import annotations

import pytest

from value.economic import commerce_conversion_producer as producer

TENANT = "tenant-a"
ENTITY = "entity-1"
REF = "order-ref-1"


def _order(amount="42.50", currency="USD", revision="rev-1", at="2026-11-01T10:00:00+00:00"):
    return {"kind": "order", "commerceOrderRef": REF, "amount": amount, "currency": currency,
            "provider": "shopify", "providerOrderId": "shop-1", "revisionId": revision,
            "evidenceRecordId": revision, "sourceRevisionAt": at, "occurredAt": at,
            "reconciliationState": "matched"}


def _payment(status="completed", pid="pi_1", at="2026-11-01T10:01:00+00:00"):
    return {"kind": "payment", "commerceOrderRef": REF, "amount": "42.50", "currency": "USD",
            "provider": "stripe", "sourceRecordId": pid, "evidenceRecordId": pid,
            "lifecycleState": status, "occurredAt": at, "reconciliationState": "matched"}


def _refund(amount="10.00", rid="re_1", currency="USD", at="2026-11-02T10:00:00+00:00"):
    return {"kind": "refund", "commerceOrderRef": REF, "amount": amount, "currency": currency,
            "provider": "stripe", "sourceRecordId": rid, "evidenceRecordId": rid,
            "occurredAt": at, "reconciliationState": "matched"}


def _row(facts, activities=("act-1",)):
    return producer.purchase_conversion_row(TENANT, ENTITY, REF, facts, list(activities))


def test_paid_order_is_a_confirmed_purchase_keyed_like_the_webhook() -> None:
    row = _row([_order(), _payment()])
    assert row is not None
    assert row["conversion_type"] == "purchase"
    assert row["profile_id"] == ENTITY
    assert row["order_id"] == REF
    assert row["payment_id"] == "pi_1"
    assert (row["gross_value"], row["refund_value"], row["net_value"]) == ("42.50", "0", "42.50")
    assert row["currency"] == "USD"
    assert row["conversion_status"] == "confirmed"
    assert row["authority_rank"] == producer.COMMERCE_CONVERSION_AUTHORITY_RANK
    assert row["deduplication_key"] == producer.conversion_dedup_key(TENANT, REF)
    assert row["evidence_ids"] == ["act-1", "pi_1", "rev-1"]
    # Deterministic identity: a replay converges on the same conversion.
    assert row["conversion_id"] == _row([_order(), _payment()])["conversion_id"]


def test_refunds_adjust_once_per_id_and_a_full_refund_reverses() -> None:
    adjusted = _row([_order(), _payment(), _refund(), _refund()])
    assert adjusted["conversion_status"] == "adjusted"
    assert (adjusted["refund_value"], adjusted["net_value"]) == ("10.00", "32.50")
    assert adjusted["adjusted_at"] == "2026-11-02T10:00:00+00:00"

    reversed_row = _row([_order(), _payment(), _refund("42.50")])
    assert reversed_row["conversion_status"] == "reversed"
    assert reversed_row["net_value"] == "0.00"
    assert reversed_row["reversed_at"] == "2026-11-02T10:00:00+00:00"


def test_refunds_from_two_providers_sharing_an_id_both_count() -> None:
    row = _row([_order(), _payment(), _refund("10.00"), {**_refund("10.00"), "provider": "shopify"}])
    assert (row["refund_value"], row["net_value"]) == ("20.00", "22.50")
    assert row["provenance"]["refund_ids"] == ["shopify:re_1", "stripe:re_1"]


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param([_order()], id="no-payment"),
        pytest.param([_order(), _payment("pending")], id="payment-not-completed"),
        pytest.param([_payment()], id="no-order"),
        pytest.param([_order(), {**_payment(), "conflictReason": "amount_mismatch"}], id="ledger-conflict"),
        # The ledger marks a completed payment whose amount/currency differs from
        # the order as amount_conflict without a conflictReason.
        pytest.param(
            [{**_order(), "reconciliationState": "amount_conflict"},
             {**_payment(), "amount": "1.00", "reconciliationState": "amount_conflict"}],
            id="amount-conflict",
        ),
        pytest.param([_order(), _payment(), _refund("5.00"), _refund("6.00")], id="divergent-refund"),
        pytest.param([_order(), _payment(), _refund(currency="EUR")], id="refund-currency-mismatch"),
        pytest.param([_order(), _payment(), _refund("50.00")], id="refunds-exceed-order"),
        pytest.param([_order(), _payment(), {**_refund(), "kind": "adjustment"}], id="unsupported-adjustment"),
        pytest.param(
            [_order("42.50", revision="r1", at="2026-11-01T10:00:00+00:00"),
             _order("40.00", revision="r2", at="2026-11-01T10:00:00+00:00"), _payment()],
            id="undetermined-revision",
        ),
    ],
)
def test_undeterminable_orders_write_nothing(facts) -> None:
    assert _row(facts) is None


class _FakeRepo:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def upsert(self, row):
        self.rows.append(row)
        return row

    async def get_by_dedup_key(self, tenant_id, key):
        return next((r for r in self.rows if r["deduplication_key"] == key), None)


async def _materialize(monkeypatch, *, evidence, owner, campaigns=frozenset()):
    from journeys.measurement.repositories import conversion_repo
    from value.economic import journey_operation_evidence

    repo = _FakeRepo()

    async def fake_evidence(tenant_id, entity_id, **_):
        return evidence

    async def fake_scope(tenant_id, ref):
        return owner, set(campaigns), {"sdk-user-1"}

    events: list[tuple] = []

    async def fake_rebuild(tenant_id, sdk_users):
        events.append(("rebuild", tenant_id, sorted(sdk_users)))
        return len(sdk_users)

    monkeypatch.setattr(journey_operation_evidence, "entity_commerce_operation_evidence", fake_evidence)
    monkeypatch.setattr(conversion_repo, "ConversionRepository", lambda: repo)
    monkeypatch.setattr(producer, "_order_scope", fake_scope)
    monkeypatch.setattr(producer, "_rebuild_buyer_journeys", fake_rebuild)
    from journeys.measurement import attribution_jobs

    queued: list[dict] = []

    async def fake_queue(row):
        queued.append(row)
        events.append(("queue", row["conversion_id"]))
        return True

    monkeypatch.setattr(attribution_jobs, "queue_conversion_attribution", fake_queue)
    written = await producer.materialize_entity_conversions(TENANT, ENTITY)
    assert queued == repo.rows  # every persisted conversion queues attribution
    # The buyer's SDK-user journey is rebuilt (recording the conversion) before
    # attribution runs, so the run links to that journey version.
    assert events == [
        step for row in repo.rows
        for step in (("rebuild", TENANT, ["sdk-user-1"]), ("queue", row["conversion_id"]))
    ]
    return written, repo.rows


_COMPLETE = {
    "payment_facts": [_order(), _payment()],
    "association_evidence": [{"commerceOrderRef": REF, "activityId": "act-1"}],
}


async def test_materializes_only_for_the_sole_canonical_owner(monkeypatch) -> None:
    written, rows = await _materialize(monkeypatch, evidence=_COMPLETE, owner=ENTITY)
    assert written == 1 and rows[0]["profile_id"] == ENTITY

    written, rows = await _materialize(monkeypatch, evidence=_COMPLETE, owner="entity-2")
    assert (written, rows) == (0, [])

    written, rows = await _materialize(monkeypatch, evidence=_COMPLETE, owner=None)
    assert (written, rows) == (0, [])


async def test_partial_evidence_writes_nothing(monkeypatch) -> None:
    for partial in ({**_COMPLETE, "evidence_truncated": True},
                    {**_COMPLETE, "unresolved_order_references": 1},
                    {**_COMPLETE, "reason": "profile_canonical_identity_unresolved"}):
        written, rows = await _materialize(monkeypatch, evidence=partial, owner=ENTITY)
        assert (written, rows) == (0, [])


def test_outcome_truth_for_buyer_and_only_the_exact_campaign() -> None:
    row = _row([_order(), _payment()])
    buyer, = producer.outcome_truth_records(row, None)
    assert buyer.subject.kind == "user" and buyer.subject.id == ENTITY
    assert buyer.definition_ref == "purchase_conversion"
    assert (buyer.value_amount, buyer.value_currency, buyer.value_state) == ("42.50", "USD", "present")
    assert buyer.state == "reversible" and buyer.claim_type == "observed"
    assert {ref.id for ref in buyer.evidence_refs} == {row["conversion_id"], "act-1", "pi_1", "rev-1"}

    _, campaign = producer.outcome_truth_records(row, "campaign-1")
    assert campaign.subject.kind == "campaign" and campaign.subject.id == "campaign-1"
    assert campaign.definition_ref == "campaign_conversion"
    assert campaign.outcome_id != buyer.outcome_id

    reversed_row = _row([_order(), _payment(), _refund("42.50")])
    assert producer.outcome_truth_records(reversed_row, None)[0].value_state == "zero"


async def test_campaign_outcome_needs_one_canonical_campaign(monkeypatch) -> None:
    from value.economic import economic360_provider

    class Reader:
        async def is_canonical_campaign(self, tenant_id, campaign_id):
            return campaign_id == "campaign-1"

    monkeypatch.setattr(economic360_provider, "RepositoryCampaignIdentityReader", Reader)
    assert await producer._canonical_campaign(TENANT, {"campaign-1"}) == "campaign-1"
    assert await producer._canonical_campaign(TENANT, {"campaign-x"}) is None
    assert await producer._canonical_campaign(TENANT, {"campaign-1", "campaign-2"}) is None
    assert await producer._canonical_campaign(TENANT, set()) is None


@pytest.mark.parametrize("ledger_first", [True, False])
async def test_sdk_report_and_ledger_conversion_converge_on_one_row(monkeypatch, ledger_first) -> None:
    """The client order report and the paid-ledger conversion are one purchase."""
    from ingestion.silver.projectors.conversion_projector import ConversionProjector
    from journeys.measurement.repositories import conversion_repo

    monkeypatch.setattr(conversion_repo, "_local_store", {})
    sdk_row = ConversionProjector().project({
        "type": "order_completed", "messageId": "evt-sdk-1", "userId": "sdk-user-1",
        "timestamp": "2026-11-01T10:02:00+00:00", "context": {"tenantId": TENANT},
        "properties": {"order_id": "shop-1", "commerceOrderRef": REF, "revenue": "40.00"},
    }).rows[0]
    ledger_row = _row([_order(), _payment()])
    assert sdk_row["deduplication_key"] == ledger_row["deduplication_key"]

    repo = conversion_repo.ConversionRepository()
    for row in ([ledger_row, sdk_row] if ledger_first else [sdk_row, ledger_row]):
        await repo.upsert(dict(row))
    rows = [r for r in conversion_repo._local_store.values() if r["tenant_id"] == TENANT]
    assert len(rows) == 1
    stored = rows[0]
    assert stored["profile_id"] == ENTITY and stored["net_value"] == "42.50"
    assert stored["conversion_source"] == producer.COMMERCE_CONVERSION_SOURCE
    assert {"evt-sdk-1", "pi_1", "rev-1"} <= set(stored["evidence_ids"])


async def test_a_pass_overtaken_by_a_newer_pass_recomputes(monkeypatch) -> None:
    """A pass that read pre-refund evidence and wrote last is followed by a fresh pass."""
    from shared.store import get_store
    from value.economic.commerce_value_producer import _claim_ticket, _ticket_key

    store = get_store(producer._RECOMPUTE_TICKETS_STORE)
    key = _ticket_key(TENANT, "entity_conversions", "entity-overtaken")
    passes: list[int] = []
    overtake = [True]

    async def fake_once(tenant_id, entity_id):
        passes.append(len(passes))
        if overtake[0]:
            overtake[0] = False
            await _claim_ticket(store, key)  # a newer pass starts while this one writes
        return 1

    monkeypatch.setattr(producer, "_materialize_entity_conversions_once", fake_once)
    assert await producer.materialize_entity_conversions(TENANT, "entity-overtaken") == 1
    assert passes == [0, 1]

    passes.clear()
    await producer.materialize_entity_conversions(TENANT, "entity-overtaken")
    assert passes == [0]  # uncontended: one pass


async def test_a_conversion_the_ledger_no_longer_confirms_is_withdrawn(monkeypatch) -> None:
    """A paid order later revised into amount_conflict withdraws its purchase and outcomes."""
    from journeys.measurement.outcome import truth_recorder
    from journeys.measurement.repositories import conversion_repo
    from shared.backend_interpretation.stores import OutcomeTruthStore

    monkeypatch.setattr(conversion_repo, "_local_store", {})
    monkeypatch.setattr(truth_recorder, "outcome_truth_store_enabled", lambda: True)
    repo = conversion_repo.ConversionRepository()
    row = _row([_order(), _payment()])
    await repo.upsert(dict(row))
    store = OutcomeTruthStore()
    for record in producer.outcome_truth_records(row, "campaign-1"):
        await store.upsert(record)

    from journeys.measurement.repositories import attribution_run_repo

    monkeypatch.setattr(attribution_run_repo, "_local_runs", {
        "run-1": {"attribution_run_id": "run-1", "tenant_id": TENANT,
                  "conversion_id": row["conversion_id"], "is_active": True, "status": "complete"},
    })
    assert await producer._withdraw_ledger_conversion(repo, TENANT, REF, {"campaign-1"}) is True
    # Campaign credit summaries read only active runs, so the withdrawn
    # purchase's credits stop counting.
    assert attribution_run_repo._local_runs["run-1"]["is_active"] is False
    stored = await repo.get_by_dedup_key(TENANT, row["deduplication_key"])
    assert stored["conversion_status"] == "unconfirmed"
    assert stored["attribution_eligible"] is False
    for outcome_id in (f"conversion:{row['conversion_id']}",
                       f"conversion:{row['conversion_id']}:campaign:campaign-1"):
        assert (await store.get(TENANT, outcome_id)).state == "superseded"
    # Idempotent: a second conflicted pass changes nothing more.
    assert await producer._withdraw_ledger_conversion(repo, TENANT, REF, {"campaign-1"}) is False

    # A later confirming pass restores the purchase.
    await repo.upsert(dict(row))
    restored = await repo.get_by_dedup_key(TENANT, row["deduplication_key"])
    assert restored["conversion_status"] == "confirmed"
    assert restored["attribution_eligible"] is True


async def test_an_sdk_reported_purchase_is_never_withdrawn_by_the_ledger(monkeypatch) -> None:
    from journeys.measurement.repositories import conversion_repo

    monkeypatch.setattr(conversion_repo, "_local_store", {})
    repo = conversion_repo.ConversionRepository()
    sdk_row = {**_row([_order(), _payment()]), "conversion_source": "sdk", "authority_rank": 90}
    await repo.upsert(dict(sdk_row))
    assert await producer._withdraw_ledger_conversion(repo, TENANT, REF, set()) is False
    stored = await repo.get_by_dedup_key(TENANT, sdk_row["deduplication_key"])
    assert stored["conversion_status"] == "confirmed"


async def test_a_conflicted_order_triggers_withdrawal(monkeypatch) -> None:
    withdrawn: list[str] = []

    async def fake_withdraw(repository, tenant_id, ref, campaigns):
        withdrawn.append(ref)
        return True

    monkeypatch.setattr(producer, "_withdraw_ledger_conversion", fake_withdraw)
    conflicted = {**_COMPLETE, "payment_facts": [
        {**_order(), "reconciliationState": "amount_conflict"},
        {**_payment(), "reconciliationState": "amount_conflict"},
    ]}
    written, rows = await _materialize(monkeypatch, evidence=conflicted, owner=ENTITY)
    assert (written, rows, withdrawn) == (0, [], [REF])


async def test_campaign_outcomes_are_superseded_when_the_order_scope_widens(monkeypatch) -> None:
    """An order first tied to one campaign, then to two, keeps no campaign row active."""
    from journeys.measurement.outcome import truth_recorder
    from shared.backend_interpretation.stores import OutcomeTruthStore

    monkeypatch.setattr(truth_recorder, "outcome_truth_store_enabled", lambda: True)
    row = _row([_order(), _payment()])
    store = OutcomeTruthStore()
    for record in producer.outcome_truth_records(row, "campaign-1"):
        await store.upsert(record)

    superseded: list[set] = []
    real = producer._supersede_campaign_outcomes

    async def spy(tenant_id, conversion_id, campaigns):
        superseded.append(set(campaigns))
        return await real(tenant_id, conversion_id, campaigns)

    async def ambiguous(tenant_id, campaigns):
        return None

    monkeypatch.setattr(producer, "_supersede_campaign_outcomes", spy)
    monkeypatch.setattr(producer, "_canonical_campaign", ambiguous)
    written, rows = await _materialize(monkeypatch, evidence=_COMPLETE, owner=ENTITY,
                                       campaigns={"campaign-1", "campaign-2"})
    assert written == 1
    assert superseded == [{"campaign-1", "campaign-2"}]
    assert rows[0]["conversion_id"] == row["conversion_id"]
    campaign_row = await store.get(TENANT, f"conversion:{row['conversion_id']}:campaign:campaign-1")
    assert campaign_row.state == "superseded"


async def test_superseding_campaign_outcomes_touches_only_named_campaign_rows(monkeypatch) -> None:
    from journeys.measurement.outcome import truth_recorder
    from shared.backend_interpretation.stores import OutcomeTruthStore

    monkeypatch.setattr(truth_recorder, "outcome_truth_store_enabled", lambda: True)
    row = {**_row([_order(), _payment()]), "conversion_id": "conv-scope-1"}
    store = OutcomeTruthStore()
    for record in producer.outcome_truth_records(row, "campaign-1"):
        await store.upsert(record)

    assert await producer._supersede_campaign_outcomes(TENANT, "conv-scope-1", {"campaign-1", "campaign-2"}) == 1
    assert (await store.get(TENANT, "conversion:conv-scope-1:campaign:campaign-1")).state == "superseded"
    # The buyer's purchase row is not a campaign row and stays as observed.
    assert (await store.get(TENANT, "conversion:conv-scope-1")).state == "reversible"
    # Idempotent.
    assert await producer._supersede_campaign_outcomes(TENANT, "conv-scope-1", {"campaign-1"}) == 0
