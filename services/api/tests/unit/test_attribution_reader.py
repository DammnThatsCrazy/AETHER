"""One conversion reader for Campaign 360, the graph, the API, MCP and the CLI.

Explain and list read the active attribution run and its credits; coverage
runs Campaign 360's own spend and ROAS rules, so every surface shows the same
numbers. A failed read is unavailable, never zero.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from actions.agent_correlation.mappers import PROVIDERS

from journeys.campaign import attribution_cursor as cursors
from journeys.campaign.attribution_cursor import AttributionCursorDenied, AttributionCursorStale
from journeys.campaign.attribution_reader import AttributionNotFound, AttributionReader
from journeys.campaign.campaign360_provider import AttributionRead, ConversionRecordRead
from tests.unit.test_campaign360_provider import CAMPAIGN_ID, _attestation, _coverage_source

TENANT = "tenant-a"
OTHER_CAMPAIGN = "c-other"
RUN_DONE = "2026-10-06T10:05:00Z"


def _credit(credit_id: str, conversion_id: str, campaign_id: str, weight: str, *,
            gross: str | None = None, net: str | None = None, run: str = "run-1",
            model: str = "linear", occurred: str = "2026-10-05T10:05:00Z") -> dict:
    return {
        "credit_id": credit_id, "tenant_id": TENANT, "attribution_run_id": run,
        "conversion_id": conversion_id, "campaign_id": campaign_id, "touchpoint_id": f"tp-{credit_id}",
        "channel": "email", "credit_weight": weight, "attributed_conversion_count": weight,
        "attributed_gross_revenue": gross, "attributed_net_revenue": net,
        "model_type": model, "model_version": "v1", "run_completed_at": RUN_DONE,
        "conversion_occurred_at": occurred,
    }


def _conversion(conversion_id: str = "conv-1", **extra) -> dict:
    row = {
        "tenant_id": TENANT, "conversion_id": conversion_id, "conversion_status": "confirmed",
        "occurred_at": "2026-10-05T10:05:00Z", "currency": "USD", "normalized_currency": "USD",
        "gross_value": "120.00", "refund_value": "20.00", "chargeback_value": "0.00", "net_value": "100.00",
        "payment_id": None, "order_id": None,
    }
    row.update(extra)
    return row


class FakeRuns:
    def __init__(self, credits: list[dict], *, fail: bool = False, status: str = "complete") -> None:
        self.credits = credits
        self.fail = fail
        self.status = status

    def _check(self) -> None:
        if self.fail:
            raise RuntimeError("attribution store down")

    async def get_active_run(self, tenant_id: str, conversion_id: str):
        self._check()
        for c in self.credits:
            if c["conversion_id"] == conversion_id:
                return {"attribution_run_id": c["attribution_run_id"], "conversion_id": conversion_id,
                        "model_type": c["model_type"], "model_version": "v1", "status": self.status,
                        "completed_at": RUN_DONE, "is_active": True}
        return None

    async def list_credits_for_conversion(self, tenant_id: str, conversion_id: str, *, active_only: bool = True):
        self._check()
        return [c for c in self.credits if c["conversion_id"] == conversion_id]

    async def campaign_credit_summary(self, tenant_id: str, campaign_id: str, *, model_type=None,
                                      start_date=None, end_date=None, **_):
        self._check()
        rows = [c for c in self.credits if c["campaign_id"] == campaign_id]
        if start_date is not None:
            rows = [c for c in rows if datetime.fromisoformat(c["conversion_occurred_at"].replace("Z", "+00:00")) >= start_date]
        if end_date is not None:
            rows = [c for c in rows if datetime.fromisoformat(c["conversion_occurred_at"].replace("Z", "+00:00")) < end_date]
        return {"credits": rows, "data_quality": "complete"}


class FakeConversions:
    def __init__(self, *rows: dict) -> None:
        self.rows = {r["conversion_id"]: r for r in rows}

    async def get(self, tenant_id: str, conversion_id: str):
        row = self.rows.get(conversion_id)
        return row if row and row["tenant_id"] == tenant_id else None


class FakeProof:
    async def for_conversion(self, tenant_id, conversion):
        return {"state": "not_proven", "reason": None, "references": [], "chain": None,
                "gaps": [{"code": "no_reference", "detail": "x"}]}


def _reader(credits, *conversions, fail=False, source=None, status="complete") -> AttributionReader:
    return AttributionReader(
        run_repo=FakeRuns(credits, fail=fail, status=status),
        conversion_repo=FakeConversions(*(conversions or (_conversion(),))),
        campaign360_source=source,
        proof=FakeProof(),
    )


SPLIT = [
    _credit("cr-a", "conv-1", CAMPAIGN_ID, "0.600000", gross="72.00", net="60.00"),
    _credit("cr-b", "conv-1", OTHER_CAMPAIGN, "0.300000", gross="36.00", net="30.00"),
]


@pytest.mark.asyncio
async def test_explain_lists_every_credit_and_marks_this_campaign() -> None:
    out = await _reader(SPLIT).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")

    assert out["state"] == "available"
    assert [(c["credit_id"], c["this_campaign"]) for c in out["credits"]] == [("cr-a", True), ("cr-b", False)]
    assert out["campaign_share"] == {"weight": "0.600000", "gross": "72.00", "net": "60.00", "currency": "USD"}
    assert out["conversion"]["money"] == {
        "gross": "120.00", "net": "100.00", "refund": "20.00", "chargeback": "0.00",
        "currency": "USD", "monetary_state": "normalized",
    }
    assert out["run"]["attribution_run_id"] == "run-1" and out["run"]["model_type"] == "linear"
    assert out["proof"]["state"] == "not_proven"
    assert out["snapshot"]


@pytest.mark.asyncio
async def test_weights_reconcile_to_one() -> None:
    out = await _reader(SPLIT).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")

    total = sum(Decimal(c["weight"]) for c in out["credits"]) + Decimal(out["unattributed_weight"])
    assert abs(total - 1) <= Decimal("0.001")
    assert out["unattributed_weight"] == "0.100000"


@pytest.mark.asyncio
async def test_model_mismatch_is_unavailable() -> None:
    out = await _reader(SPLIT).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1", model="last_touch")

    assert out["state"] == "unavailable" and out["reason"] == "no_run_for_model"
    assert out["credits"] == [] and out["conversion"]["money"] is None


@pytest.mark.asyncio
async def test_failed_credit_read_is_unavailable() -> None:
    out = await _reader(SPLIT, fail=True).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")

    assert out["state"] == "unavailable" and out["reason"] == "attribution_read_failed"
    assert out["credits"] == [] and out["campaign_share"] is None


@pytest.mark.asyncio
async def test_conversion_not_credited_to_this_campaign_is_not_found() -> None:
    reader = _reader([SPLIT[1]])
    with pytest.raises(AttributionNotFound):
        await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    with pytest.raises(AttributionNotFound):
        await reader.explain_conversion("tenant-b", OTHER_CAMPAIGN, "conv-1")


@pytest.mark.asyncio
async def test_incomplete_run_is_unavailable() -> None:
    out = await _reader(SPLIT, status="running").explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert out["state"] == "unavailable" and out["reason"] == "run_incomplete"


def _t27_source(attestations, *, spend_rows_tenant: str):
    source = _coverage_source(attestations)
    source.attribution_result = AttributionRead(credits=[{
        "credit_id": "cr-t27", "tenant_id": TENANT, "campaign_id": CAMPAIGN_ID,
        "attribution_run_id": "run-t27", "conversion_id": "conversion-1", "touchpoint_id": "tp-1",
        "credit_weight": "1.000000", "attributed_conversion_count": "1.000000",
        "attributed_gross_revenue": "120.00", "attributed_net_revenue": "100.00",
        "run_completed_at": RUN_DONE,
    }], available=True, data_quality="complete")
    source.conversion_result = ConversionRecordRead(_conversion("conversion-1"), available=True)

    async def campaign_spend(tenant_id, campaign_id, *, start, end, limit):
        from journeys.campaign.campaign360_provider import CampaignSpendRead
        from journeys.measurement.repositories.spend_repo import SpendRepository

        rows = await SpendRepository().list_by_campaign(spend_rows_tenant, campaign_id, limit=limit)
        return CampaignSpendRead(rows=[{**r, "tenant_id": TENANT} for r in rows], available=True,
                                 reason="campaign_spend_coverage_not_attested")

    source.campaign_spend = campaign_spend
    return source


async def _revised_spend(tenant: str) -> None:
    from journeys.measurement.repositories.spend_repo import SpendRepository

    repo = SpendRepository()
    for amount in ("30.00", "32.00"):  # the platform revised the day's spend
        await repo.upsert({
            "tenant_id": tenant, "campaign_id": CAMPAIGN_ID, "idempotency_key": f"{tenant}-day-1",
            "spend_record_id": "spend-day-1", "period_start": "2026-10-01T00:00:00Z",
            "period_end": "2026-10-02T00:00:00Z", "total_cost": amount, "normalized_cost": amount,
            "billing_currency": "USD", "normalized_currency": "USD",
        })


T27_CREDITS = [_credit("cr-t27", "conversion-1", CAMPAIGN_ID, "1.000000", gross="120.00", net="100.00")]


@pytest.mark.asyncio
async def test_t27_refund_and_spend_revision_ratios() -> None:
    spend_tenant = f"spend-{uuid.uuid4().hex[:8]}"
    await _revised_spend(spend_tenant)
    source = _t27_source([_attestation("2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z")], spend_rows_tenant=spend_tenant)

    out = await _reader(T27_CREDITS, _conversion("conversion-1"), source=source).coverage(TENANT, CAMPAIGN_ID)

    assert out["spend"]["spend"] == {"amount": "32.00", "currency": "USD"}
    assert out["spend"]["coverage"]["complete"] is True
    assert Decimal(out["roas"]["gross"]) == Decimal("3.75")
    assert Decimal(out["roas"]["net"]) == Decimal("3.125")
    assert out["roas"]["state"] == "available"
    assert out["conversions"] == {"state": "available", "attributed": 1, "credit_count": 1}


@pytest.mark.asyncio
async def test_t27_missing_spend_day_suppresses_ratios() -> None:
    spend_tenant = f"spend-{uuid.uuid4().hex[:8]}"
    await _revised_spend(spend_tenant)
    source = _t27_source([
        _attestation("2026-10-01T00:00:00Z", "2026-10-10T00:00:00Z"),
        _attestation("2026-10-11T00:00:00Z", "2026-11-01T00:00:00Z"),
    ], spend_rows_tenant=spend_tenant)

    out = await _reader(T27_CREDITS, _conversion("conversion-1"), source=source).coverage(TENANT, CAMPAIGN_ID)

    assert out["spend"]["coverage"]["complete"] is False
    assert out["roas"] == {"gross": None, "net": None, "state": "unavailable", "reason": "spend_coverage_incomplete"}


@pytest.mark.asyncio
async def test_coverage_withholds_ratios_when_runs_use_another_model() -> None:
    spend_tenant = f"spend-{uuid.uuid4().hex[:8]}"
    await _revised_spend(spend_tenant)
    source = _t27_source([_attestation("2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z")], spend_rows_tenant=spend_tenant)

    out = await _reader(T27_CREDITS, _conversion("conversion-1"), source=source).coverage(
        TENANT, CAMPAIGN_ID, model="last_touch")

    assert out["runs"]["state"] == "no_run_for_model"
    assert out["roas"]["state"] == "unavailable" and out["roas"]["reason"] == "no_run_for_model"
    assert out["conversions"]["attributed"] is None


@pytest.mark.asyncio
async def test_t31_failed_owner_vs_confirmed_zero() -> None:
    failed = await _reader([], fail=True).coverage(TENANT, CAMPAIGN_ID)
    zero = await _reader([]).coverage(TENANT, CAMPAIGN_ID)

    assert failed["conversions"] == {"state": "unavailable", "attributed": None, "credit_count": None}
    assert failed["runs"]["state"] == "unavailable"
    assert zero["conversions"] == {"state": "empty", "attributed": 0, "credit_count": 0}
    assert zero["runs"]["state"] == "empty"


@pytest.mark.asyncio
async def test_list_is_ordered_and_cursor_rejects_changed_snapshot() -> None:
    credits = [
        _credit("cr-3", "conv-3", CAMPAIGN_ID, "1.000000", occurred="2026-10-03T00:00:00Z", run="run-3"),
        _credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000", occurred="2026-10-01T00:00:00Z", run="run-1"),
        _credit("cr-2b", "conv-2b", CAMPAIGN_ID, "1.000000", occurred="2026-10-02T00:00:00Z", run="run-2b"),
        _credit("cr-2a", "conv-2a", CAMPAIGN_ID, "0.500000", occurred="2026-10-02T00:00:00Z", run="run-2a"),
        _credit("cr-x", "conv-x", OTHER_CAMPAIGN, "1.000000", occurred="2026-10-02T00:00:00Z", run="run-x"),
    ]
    reader = _reader(credits)

    first = await reader.list_conversions(TENANT, CAMPAIGN_ID, limit=2)
    second = await reader.list_conversions(TENANT, CAMPAIGN_ID, limit=2, cursor=first["next_cursor"])

    assert [c["conversion_id"] for c in first["conversions"]] == ["conv-1", "conv-2a"]
    assert [c["conversion_id"] for c in second["conversions"]] == ["conv-2b", "conv-3"]
    assert second["next_cursor"] is None
    assert first["conversions"][1]["campaign_weight"] == "0.500000"

    reader._runs.credits.append(_credit("cr-4", "conv-4", CAMPAIGN_ID, "1.000000", run="run-4"))
    with pytest.raises(AttributionCursorStale):
        await reader.list_conversions(TENANT, CAMPAIGN_ID, limit=2, cursor=first["next_cursor"])


@pytest.mark.asyncio
@pytest.mark.parametrize("position", [7, None, "x", [], [1, 2], ["2026-10-01", "conv-1", "x"], {"a": 1}])
async def test_a_forged_position_is_denied_not_an_error(position) -> None:
    reader = _reader([_credit(f"cr-{n}", f"conv-{n}", CAMPAIGN_ID, "1.000000") for n in range(3)])
    first = await reader.list_conversions(TENANT, CAMPAIGN_ID, limit=1)
    token = first["next_cursor"]
    payload = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    forged = base64.urlsafe_b64encode(json.dumps({**payload, "p": position}).encode()).decode().rstrip("=")
    with pytest.raises(AttributionCursorDenied):
        await reader.list_conversions(TENANT, CAMPAIGN_ID, limit=1, cursor=forged)


@pytest.mark.parametrize("position", [-1, True, None, "x", 1.5, [0]])
def test_a_forged_graph_offset_is_denied_not_an_error(position) -> None:
    bound = cursors.binding(tenant_id=TENANT, filters={}, snapshot="s")
    assert cursors.decode_offset(cursors.encode(3, bound), bound) == 3
    with pytest.raises(AttributionCursorDenied):
        cursors.decode_offset(cursors.encode(position, bound), bound)


@pytest.mark.asyncio
async def test_list_window_filters_and_failure_is_unavailable() -> None:
    credits = [
        _credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000", occurred="2026-10-01T00:00:00Z"),
        _credit("cr-2", "conv-2", CAMPAIGN_ID, "1.000000", occurred="2026-10-09T00:00:00Z", run="run-2"),
    ]
    window = (datetime(2026, 10, 5, tzinfo=timezone.utc), None)
    out = await _reader(credits).list_conversions(TENANT, CAMPAIGN_ID, window=window)
    assert [c["conversion_id"] for c in out["conversions"]] == ["conv-2"]

    failed = await _reader(credits, fail=True).list_conversions(TENANT, CAMPAIGN_ID)
    assert failed["state"] == "unavailable" and failed["conversions"] == []


@pytest.mark.asyncio
async def test_timestamps_are_one_utc_form_on_explain_and_list() -> None:
    """Stores hand back datetimes or strings; every surface prints UTC with Z."""
    credits = [{**_credit("cr-a", "conv-1", CAMPAIGN_ID, "1.000000"),
                "conversion_occurred_at": datetime(2026, 10, 5, 10, 5, tzinfo=timezone.utc),
                "touchpoint_occurred_at": "2026-10-04T09:00:00+00:00"}]
    reader = _reader(credits, _conversion(occurred_at=datetime(2026, 10, 5, 10, 5, tzinfo=timezone.utc)))

    explained = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    listed = await reader.list_conversions(TENANT, CAMPAIGN_ID)

    assert explained["conversion"]["occurred_at"] == "2026-10-05T10:05:00Z"
    assert explained["credits"][0]["touchpoint_at"] == "2026-10-04T09:00:00Z"
    assert explained["run"]["completed_at"] == "2026-10-06T10:05:00Z"
    assert listed["conversions"][0]["occurred_at"] == "2026-10-05T10:05:00Z"


@pytest.mark.asyncio
async def test_offset_timestamps_print_in_utc() -> None:
    reader = _reader(SPLIT, _conversion(occurred_at="2026-10-05T12:05:00+02:00"))
    explained = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert explained["conversion"]["occurred_at"] == "2026-10-05T10:05:00Z"


@pytest.mark.asyncio
async def test_list_money_follows_the_explain_currency_rule() -> None:
    """A conversion without a normalized currency shows no bare amounts in the list."""
    credits = [_credit("cr-a", "conv-1", CAMPAIGN_ID, "1.000000", gross="120.00", net="100.00"),
               _credit("cr-b", "conv-2", CAMPAIGN_ID, "1.000000", gross="50.00", net="50.00",
                       occurred="2026-10-06T10:05:00Z")]
    reader = _reader(credits, _conversion("conv-1", normalized_currency=None),
                     _conversion("conv-2"))
    rows = {r["conversion_id"]: r for r in (await reader.list_conversions(TENANT, CAMPAIGN_ID))["conversions"]}

    assert (rows["conv-1"]["attributed_gross"], rows["conv-1"]["currency"]) == (None, None)
    assert rows["conv-1"]["monetary_state"] == "unknown"
    assert (rows["conv-2"]["attributed_gross"], rows["conv-2"]["currency"]) == ("50.00", "USD")
    explained = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert explained["campaign_share"]["gross"] is None


@pytest.mark.asyncio
async def test_proof_counts_read_conversions_concurrently() -> None:
    import asyncio as _asyncio

    state = {"in_flight": 0, "peak": 0}

    class SlowProof:
        async def for_conversion(self, tenant_id, conversion):
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])
            await _asyncio.sleep(0.01)
            state["in_flight"] -= 1
            return {"state": "not_proven"}

    credits = [_credit(f"cr-{i}", f"conv-{i}", CAMPAIGN_ID, "1.000000") for i in range(20)]
    reader = _reader(credits, *(_conversion(f"conv-{i}") for i in range(20)))
    reader._proof = SlowProof()
    counts = await reader._proof_counts(TENANT, credits, usable=True)

    assert counts["not_proven"] == 20
    assert 1 < state["peak"] <= 16


@pytest.mark.asyncio
async def test_a_run_completed_by_the_real_repository_is_explained(monkeypatch) -> None:
    """The status word comes from the repository, not a fake: a finished run is explained."""
    from journeys.measurement.repositories import attribution_run_repo
    from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

    monkeypatch.setattr(attribution_run_repo, "_local_runs", {})
    monkeypatch.setattr(attribution_run_repo, "_local_credits", [])
    repo = AttributionRunRepository()

    async def no_pool():
        return None

    repo._pool = no_pool  # type: ignore[method-assign]
    run = await repo.create_run({"tenant_id": TENANT, "conversion_id": "conv-1", "model_type": "linear",
                                 "model_version": "v1"})
    await repo.complete_run_atomically(run["attribution_run_id"], TENANT, "conv-1", [
        {"campaign_id": CAMPAIGN_ID, "touchpoint_id": "tp-1", "channel": "email", "credit_weight": "1.000000",
         "attributed_conversion_count": "1", "attributed_gross_revenue": "120.00", "attributed_net_revenue": "100.00"},
    ], {"completed_at": RUN_DONE})

    reader = AttributionReader(run_repo=repo, conversion_repo=FakeConversions(_conversion()), proof=FakeProof())
    out = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")

    assert out["state"] == "available", out["reason"]
    assert out["campaign_share"]["gross"] == "120.00"


@pytest.mark.asyncio
async def test_foreign_conversion_money_is_shown_in_its_normalized_currency() -> None:
    """EUR 100 priced to USD at 1.2 is USD 120, matching a full-weight credit."""
    fx = _conversion(currency="EUR", normalized_currency="USD", exchange_rate="1.2",
                     gross_value="100.00", net_value="100.00", refund_value="0.00", chargeback_value="0.00",
                     provenance={"fx_conversion": {"priced": True, "exchange_rate": "1.2"}})
    credits = [_credit("cr-a", "conv-1", CAMPAIGN_ID, "1.000000", gross="120.00", net="120.00")]
    out = await _reader(credits, fx).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")

    money = out["conversion"]["money"]
    assert (money["gross"], money["net"], money["currency"]) == ("120.00", "120.00", "USD")
    assert out["campaign_share"]["gross"] == money["gross"]


@pytest.mark.asyncio
async def test_unpriced_conversion_money_is_withheld_not_mislabelled() -> None:
    raw = _conversion(currency="EUR", normalized_currency="USD", gross_value="100.00")
    out = await _reader(SPLIT, raw).explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    money = out["conversion"]["money"]
    assert (money["gross"], money["currency"], money["monetary_state"]) == (None, None, "unpriced")


class RacingRuns(FakeRuns):
    """A rerun (last_touch → linear) completes between the run read and the credit read."""

    def __init__(self) -> None:
        old = _credit("cr-old", "conv-1", CAMPAIGN_ID, "1.000000", model="last_touch", run="run-old")
        new = _credit("cr-new", "conv-1", CAMPAIGN_ID, "1.000000", model="linear", run="run-new")
        super().__init__([old])
        self.new = new
        self.run_reads = 0

    async def get_active_run(self, tenant_id, conversion_id):
        self.run_reads += 1
        run = await super().get_active_run(tenant_id, conversion_id)
        self.credits = [self.new]  # the rerun lands right after the run is read
        return run


@pytest.mark.asyncio
async def test_explain_never_labels_one_runs_credits_with_another_run() -> None:
    reader = AttributionReader(run_repo=RacingRuns(), conversion_repo=FakeConversions(_conversion()), proof=FakeProof())
    out = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1", model="last_touch")
    if out["state"] == "available":
        assert {c["credit_id"] for c in out["credits"]} == {"cr-old"}
    else:
        assert out["reason"] == "no_run_for_model"


class LedgerTouchpoints:
    async def get(self, tenant_id, touchpoint_id):
        if tenant_id == TENANT and touchpoint_id == "tp-cr-1":
            return {"tenant_id": TENANT, "touchpoint_id": touchpoint_id, "occurred_at": "2026-10-04T09:00:00+02:00"}
        return None


@pytest.mark.asyncio
async def test_credit_touchpoint_time_comes_from_the_touchpoint_ledger() -> None:
    reader = AttributionReader(run_repo=FakeRuns([_credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000")]),
                               conversion_repo=FakeConversions(_conversion()), proof=FakeProof(),
                               touchpoint_repo=LedgerTouchpoints())
    out = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert out["credits"][0]["touchpoint_at"] == "2026-10-04T07:00:00Z"

@pytest.mark.asyncio
@pytest.mark.parametrize("provider", sorted(set(PROVIDERS) - {"stripe", "shopify"}))
async def test_other_registered_families_do_not_inherit_commerce_proof(provider):
    from journeys.campaign.attribution_proof import AttributionProof

    row = _conversion(conversion_source=provider, payment_id="pi_1Abcdefghij", order_id="5550001")
    runs = FakeRuns([_credit("credit", "conv-1", CAMPAIGN_ID, "1", gross="120.00", net="100.00")])
    reader = AttributionReader(run_repo=runs, conversion_repo=FakeConversions(row), proof=AttributionProof(None))
    result = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert result["state"] == "available" and result["campaign_share"]["net"] == "100.00"
    assert result["proof"]["state"] == "not_proven"
    assert result["proof"]["references"] == []
    assert [gap["code"] for gap in result["proof"]["gaps"]] == ["unknown_reference_type"]
