"""Analytic recipes: units, corrections, attribution, scenarios and access boundaries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from actions.agentic_observability.financial_analytics import ANALYTICS, analyse, superseded
from actions.agentic_observability.mcp_feed import FeedSubject, MCPFeedObservation
from shared.graph.graph import Edge, EdgeType, Vertex, VertexType, get_graph_client
from tests.unit.test_agent_access_canonical_spine import (  # noqa: F401
    _FEED_PATH, _client, _feed_item, _run, setup_function, spine_off,
)

T0 = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)
BOT = {"kind": "agent", "id": "bot"}
OWNER = {"kind": "human", "id": "owner"}
SHOP = {"kind": "organization", "id": "shop"}
VENDOR = {"kind": "organization", "id": "vendor"}


class Book:
    def __init__(self):
        self.reports = []

    def add(self, minutes=0, received=None, **fields):
        n = len(self.reports) + 1
        at = T0 + timedelta(minutes=minutes)
        fields = {"record_id": f"{n:064x}", "subject": BOT, "metrics": {}, "observed_at": at.isoformat(),
                  "activity": "transfer", "category": "payment", **fields}
        feed = MCPFeedObservation.model_validate(_feed_item(**fields))
        self.reports.append((f"{n:032x}", feed, (received or at).isoformat()))
        return self.reports[-1][0]

    def pay(self, amount, minutes=0, ref=None, payer=BOT, payee=SHOP, unit="USD", stage="settled", **fields):
        ref = ref or f"{len(self.reports) + 1000:064x}"
        fields.setdefault("participants", {"payer": payer, "payee": payee})
        return self.add(minutes, subject=None, correlation_id=ref,
                        metrics={"amount": amount}, metric_units={"amount": unit}, stage=stage, **fields)

    def position(self, quantity, minutes=0, subject=BOT, instrument="ETH-PERP", unit="ETH", **metrics):
        values = {"quantity": quantity, **metrics}
        return self.add(minutes, subject=subject, activity="position", category="perpetuals",
                        dimensions={"instrument": instrument}, metrics=values,
                        metric_units={k: "ratio" if k == "leverage" else unit if k == "quantity" else "USD" for k in values})

    def run(self, recipe, subject=BOT, cutoff=None, hidden=(), **kwargs):
        async def allowed(actor):
            return actor.id not in hidden

        async def call():
            return await analyse(recipe, tenant="tenant-a", subject=subject and FeedSubject(**subject),
                                 reports=self.reports, cutoff=cutoff or T0 + timedelta(days=30), allowed=allowed, **kwargs)
        analysis, gaps = _run(call())
        return analysis["sections"], analysis, gaps


def reasons(analysis):
    return {x["receipt"]: x["reasons"] for x in analysis["excluded"]}


def test_portfolio_uses_the_latest_snapshot_and_never_adds_units():
    book = Book()
    closed = book.position("5", instrument="SOL-PERP", unit="SOL", notional="500")
    old = book.position("1", notional="100")
    book.add(0, activity="position", category="perpetuals", dimensions={"instrument": "ACCOUNT"},
             metrics={"open_positions": "2", "unlisted_positions": "0"})
    new = book.position("-2", 10, notional="300", unrealized_pnl="-5")
    book.add(10, activity="position", category="perpetuals", dimensions={"instrument": "ACCOUNT"},
             metrics={"open_positions": "1", "unlisted_positions": "3"})
    cash = book.add(10, activity="balance", category="wallet", dimensions={"instrument": "BTC"},
                    metrics={"balance": "0.000000000000000001"}, metric_units={"balance": "BTC"})
    book.add(10, activity="position", category="perpetuals", subject=SHOP, participants={"operator": BOT},
             dimensions={"instrument": "ETH-PERP"}, metrics={"notional": "999"}, metric_units={"notional": "USD"})
    sections, analysis, gaps = book.run("portfolio")
    assert {r["receipts"][0] for r in sections["holdings"]} == {new, cash}
    assert {(t["measure"], t["unit"]): t["amount"] for t in sections["totals"]} == {
        ("gross_exposure", "USD"): "300", ("balance", "BTC"): "1E-18", ("unrealized_pnl", "USD"): "-5"}
    assert reasons(analysis)[closed] == ["not_in_latest_snapshot"] and old not in reasons(analysis)
    assert ["different_or_unknown_actor"] in reasons(analysis).values()
    assert "unlisted_holdings" in gaps
    assert {c["share_percent"] for c in sections["concentration"]} == {"100"}


def test_liquidation_distance_scenarios_and_missing_prices():
    book = Book()
    long = book.position("2", mark_price="100", liquidation_price="80")
    short = book.position("-1", instrument="BTC-PERP", unit="BTC", notional="200", liquidation_price="230")
    unknown = book.position("3", instrument="SOL-PERP", unit="SOL", mark_price="10")
    contracts = book.position("4", instrument="XRP-PERP", unit="contracts", mark_price="2", liquidation_price="1")
    book.add(0, activity="protocol_position", category="defi", dimensions={"instrument": "ETH"},
             metrics={"health_factor": "1.25", "collateral": "10", "debt": "8"}, metric_units={"collateral": "ETH", "debt": "ETH"})
    sections, analysis, _ = book.run("liquidation")
    rows = {r["receipts"][0]: r for r in sections["positions"]}
    assert rows[long]["move_to_liquidation_percent"] == "-20" and rows[short]["move_to_liquidation_percent"] == "15"
    assert rows[short]["mark_basis"] == "derived_from_notional" and rows[unknown]["state"] == "unknown"
    assert reasons(analysis)[unknown] == ["missing_liquidation_price"]
    assert sections["lending"][0]["collateral_drop_to_liquidation_percent"] == "20"
    down, = book.run("liquidation", shock=Decimal("-20"))[0]["scenarios"]
    assert down["receipts"] == [long] and down["positions_without_value"] == 1
    # 2 × 100 − 1 × 200 + 3 × 10, each by −20%. The contract position has no known size.
    assert down["value_change"] == ["-6.0 USD"] or down["value_change"] == ["-6 USD"]
    up, = book.run("liquidation", shock=Decimal("20"))[0]["scenarios"]
    assert up["receipts"] == [short]
    assert book.run("liquidation", shock=Decimal("-50"))[0]["scenarios"][0]["receipts"] == [long, contracts]


def test_payment_lifecycle_adds_parts_but_not_second_witnesses():
    book, ref = Book(), "a" * 64
    for minute, stage, amount in ((0, "authorized", "10"), (1, "captured", "6"), (2, "captured", "3"),
                                  (3, "refunded", "2"), (4, "disputed", "7"), (5, "charged_back", "7")):
        book.pay(amount, minute, ref, stage=stage)
    book.pay("9", 6, ref, stage="captured", provider="bank")
    book.pay("5", 0, "b" * 64, stage="authorized")
    book.pay("5", 0, "c" * 64, stage="refunded")
    book.pay("1", 0, "d" * 64, stage="captured")
    book.pay("2", 0, "d" * 64, stage="captured", provider="bank")
    lost = book.add(0, stage="captured", metrics={"amount": "3"}, metric_units={"amount": "USD"})
    book.add(0, stage="settled", activity="task_outcome", metrics={"revenue": "1"}, correlation_id="7" * 64)
    sections, analysis, gaps = book.run("lifecycle")
    assert len(sections["payments"]) == 4
    main, opened, orphan, split = (next(r for r in sections["payments"] if r["receipts"][0] == f"{n:032x}")
                                   for n in (1, 8, 9, 10))
    assert (main["captured"], main["refunded"], main["net"], main["settlement"]) == ("9", "2", "0", "not_reported")
    assert main["issues"] == [] and opened["issues"] == ["authorization_still_open"]
    assert orphan["issues"] == ["returned_without_capture"]
    assert split["issues"] == ["sources_disagree"] and split["captured"] is None
    assert reasons(analysis)[lost] == ["missing_event_reference"] and "lifecycle_issues" in gaps


def test_profitability_keeps_savings_and_trading_profit_apart():
    book = Book()

    def result(metrics, minutes=0, unit="USD", **fields):
        return book.add(minutes, metrics=metrics, metric_units=dict.fromkeys(metrics, unit), stage="settled", **fields)

    result({"revenue": "10", "inference_cost": "2.5"}, activity="task")
    result({"savings": "100"}, activity="task")
    result({"revenue": "1"}, unit="EUR", activity="task")
    result({"realized_pnl": "7", "fee": "1"}, activity="fill", category="exchange", dimensions={"instrument": "ETH"})
    refunded = result({"revenue": "50"}, correlation_id="f" * 64, activity="sale")
    book.add(1, metrics={"amount": "50"}, stage="refunded", correlation_id="f" * 64, activity="sale")
    sections, analysis, _ = book.run("profitability")
    usd = next(r for r in sections["totals"] if r["unit"] == "USD")
    assert (usd["revenue"], usd["costs"], usd["net"]) == ("10", "3.5", "6.5")
    assert (usd["estimated_savings"], usd["realized_pnl"], usd["margin_percent"]) == ("100", "7", "65")
    assert next(r for r in sections["totals"] if r["unit"] == "EUR")["net"] == "1"
    assert reasons(analysis)[refunded] == ["reversed_or_removed"]
    assert [d["cost"] for d in sections["cost_drivers"]] == ["inference_cost", "trading_commission"]


def test_capital_needs_named_parties_and_one_claim():
    book = Book()
    book.pay("5", participants={"payer": BOT, "payee": SHOP, "principal": OWNER})
    book.pay("2", payer=SHOP, payee=BOT)
    book.pay("4", unit="EUR")
    twice = [book.pay("9", ref="e" * 64), book.pay("9", ref="e" * 64, provider="bank")]
    waiting = book.pay("9", stage="requested")
    fill = book.add(0, metrics={"amount": "3"}, metric_units={"amount": "USD"}, stage="filled", correlation_id="1" * 64)
    sections, analysis, _ = book.run("capital")
    assert {(r["unit"], r["net"]) for r in sections["subject_net"]} == {("USD", "-3"), ("EUR", "-4")}
    assert sections["attribution"][0]["actor"] == "human:owner" and sections["attribution"][0]["amount"] == "5"
    out = reasons(analysis)
    assert all(out[r] == ["repeated_claim"] for r in twice) and out[waiting] == ["unconfirmed_stage"]
    assert out[fill] == ["missing_payer_or_payee"]


def test_partial_refunds_reduce_a_transfer_and_unclear_ones_remove_it():
    book = Book()
    for ref, back in (("a", ["20", "5"]), ("b", ["100"]), ("c", [])):
        book.pay("100", ref=ref * 64)
        for i, amount in enumerate(back):
            book.pay(amount, i + 1, ref * 64, stage="refunded")
    unclear = book.pay("100", ref="d" * 64)
    book.pay("10", 1, "d" * 64, stage="refunded")
    book.pay("11", 1, "d" * 64, stage="refunded", provider="bank")
    void = book.pay("100", ref="e" * 64)
    book.pay("100", 1, "e" * 64, stage="reversed")
    sections, analysis, _ = book.run("capital")
    assert sections["movements"][0]["amount"] == "175" and sections["movements"][0]["transfers"] == 2
    assert reasons(analysis)[unclear] == reasons(analysis)[void] == ["reversed_or_removed"]


def test_confirmed_then_settled_is_one_movement():
    book, ref = Book(), "a" * 64
    book.pay("100", 0, ref, stage="confirmed")
    settled = book.pay("100", 1, ref)
    book.pay("40", 0, "b" * 64, stage="confirmed")
    book.pay("40", 1, "b" * 64, provider="bank")
    rows = {r["receipts"][0]: r for r in book.run("lifecycle")[0]["payments"]}
    assert [(r["settled"], r["net"], r["issues"]) for r in rows.values()] == [("100", "100", []), ("40", "40", [])]
    sections, analysis, _ = book.run("capital")
    movement, = sections["movements"]
    assert (movement["amount"], movement["receipts"]) == ("100", [settled])
    assert reasons(analysis)[f"{1:032x}"] == ["counted_when_settled"]
    # A second source's claim to the same payment stays unresolved.
    assert reasons(analysis)[f"{3:032x}"] == reasons(analysis)[f"{4:032x}"] == ["repeated_claim"]


def test_partial_refunds_reduce_revenue_and_cost():
    book = Book()

    def booked(ref, metrics, *refunds, unit="USD", activity="sale"):
        first = book.add(metrics=metrics, metric_units=dict.fromkeys(metrics, "USD"), stage="settled",
                         correlation_id=ref * 64, activity=activity)
        for i, amount in enumerate(refunds, 1):
            book.add(i, metrics={"amount": amount}, metric_units={"amount": unit}, stage="refunded",
                     correlation_id=ref * 64, activity=activity)
        return first

    booked("a", {"revenue": "100", "inference_cost": "2", "fee": "3"}, "1", "4")
    booked("b", {"tool_cost": "10"}, "4")
    whole = booked("c", {"revenue": "50"}, "50")
    unclear = [booked("d", {"revenue": "50"}, "5", unit="EUR"),
               booked("e", {"tool_cost": "5", "inference_cost": "5"}, "1")]
    sections, analysis, _ = book.run("profitability")
    total, = sections["totals"]
    assert (total["revenue"], total["costs"]) == ("95", "11")
    assert {d["cost"]: d["amount"] for d in sections["cost_drivers"]} == {
        "inference_cost": "2", "tool_cost": "6", "fee": "3"}  # a refund does not say that a fee came back
    assert all(reasons(analysis)[r] == ["reversed_or_removed"] for r in (whole, *unclear))


def test_two_accounts_at_one_venue_stay_apart():
    book = Book()
    for minute, wallet in enumerate(("a", "b")):
        roles = {"subject": {"kind": "wallet", "id": wallet}, "participants": {"principal": OWNER}}
        book.add(minute, activity="position", category="perpetuals", dimensions={"instrument": "ETH-PERP"},
                 metrics={"quantity": "1", "notional": "100"}, metric_units={"quantity": "ETH", "notional": "USD"}, **roles)
        book.add(minute, activity="position", category="perpetuals", dimensions={"instrument": "ACCOUNT"},
                 metrics={"open_positions": "1"}, **roles)
    sections, analysis, _ = book.run("portfolio", subject=OWNER)
    assert len(sections["holdings"]) == len(sections["accounts"]) == 2 and not analysis["excluded"]
    assert sections["totals"][0]["amount"] == "200"


def test_the_last_of_two_corrections_stands():
    book = Book()
    first = book.pay("5", ref="a" * 64)
    half_sent = book.pay("6", 1, "a" * 64, supersedes_record_id=f"{1:064x}")
    stranger = book.pay("9", 3, "b" * 64, payer=VENDOR, payee={"kind": "wallet", "id": "w"}, supersedes_record_id=f"{1:064x}")
    last = book.pay("7", 2, "a" * 64, supersedes_record_id=f"{1:064x}")
    assert superseded(book.reports) == {first, half_sent} and stranger != last


def test_a_correction_replaces_only_its_own_connectors_record():
    book = Book()
    first = book.pay("5", ref="a" * 64)
    fields = dict(ref="a" * 64, supersedes_record_id=f"{1:064x}")
    other = book.pay("500", integration_id="other", **fields)
    stranger = book.pay("500", payer=VENDOR, payee={"kind": "wallet", "id": "w"}, **fields)
    assert superseded(book.reports) == set()
    book.reports = [r for r in book.reports if r[0] not in {other, stranger}]
    fixed = book.pay("7", 2, **fields)
    sections, analysis, gaps = book.run("capital")
    assert sections["movements"][0]["amount"] == "7" and sections["movements"][0]["receipts"] == [fixed]
    assert reasons(analysis)[first] == ["corrected"] and "corrected_reports" in gaps
    with pytest.raises(ValueError):
        book.add(metrics={"amount": "1"}, record_id="1" * 64, supersedes_record_id="1" * 64)


def _link(kind, source, target, **props):
    return Edge(kind, source, target, {"tenant_id": "tenant-a", "tenantId": "tenant-a", **props})


async def _seed(*edges):
    from governance.consent.authority import ConsentReceiptRepository

    graph = get_graph_client()
    await graph.connect()
    for kind, name in ((VertexType.AGENT, "bot"), (VertexType.USER, "owner"), (VertexType.ORGANIZATION, "shop"),
                       (VertexType.ORGANIZATION, "vendor"), (VertexType.WALLET, "purse")):
        await graph.add_vertex(Vertex(kind, name, {"tenantId": "tenant-a", "tenant_id": "tenant-a"}))
    for edge in edges:
        await graph.add_edge(edge)
    for purpose in ("financial_activity", "agent"):
        await ConsentReceiptRepository().record(purpose, "tenant-a", purpose, "granted", subject_id="owner", mode="opt_in")


def test_control_separates_recorded_links_from_shared_reports():
    past = (T0 - timedelta(days=9)).isoformat()
    _run(_seed(_link(EdgeType.OWNS_AGENT, "owner", "bot", valid_from=past),
               _link(EdgeType.OWNS_WALLET, "bot", "purse"),
               _link(EdgeType.OWNS, "vendor", "bot", valid_to=past),
               _link(EdgeType.ENRICHED_BY, "bot", "shop")))
    book = Book()
    book.pay("1", participants={"payer": BOT, "payee": SHOP, "principal": OWNER})
    sections, _, _ = book.run("control")
    assert {(r["from"], r["relationship"], r["to"]) for r in sections["recorded"]} == {
        ("human:owner", "OWNS_AGENT", "agent:bot"), ("agent:bot", "OWNS_WALLET", "wallet:purse")}
    assert {r["actor"]: r["relationship"] for r in sections["reported_together"]} == {
        "organization:shop": "none_recorded", "human:owner": "recorded"}
    assert "human:owner" not in str(book.run("control", hidden={"owner"})[0]["recorded"])
    sections, _, _ = book.run("control", cutoff=T0 - timedelta(days=10))
    assert {r["from"] for r in sections["recorded"]} == {"organization:vendor", "agent:bot"}


def test_relationship_limits_are_disclosed(monkeypatch):
    from actions.agentic_observability import financial_analytics

    _run(_seed(_link(EdgeType.OWNS_AGENT, "owner", "bot"), _link(EdgeType.OWNS_WALLET, "bot", "purse")))

    async def allowed(_):
        return True

    def read():
        return _run(financial_analytics._relationships(
            "tenant-a", [FeedSubject(**BOT)], T0 + timedelta(days=30), allowed))

    links, cut = read()
    assert len(links) == 2 and not cut
    monkeypatch.setattr(financial_analytics, "LINK_LIMIT", 2)
    assert read()[1]
    monkeypatch.undo()
    monkeypatch.setattr(financial_analytics, "LOOKUP_LIMIT", 1)
    assert read()[1]


def test_replay_separates_what_happened_from_what_was_known():
    book = Book()
    for i in range(40):
        book.pay("1", i * 60, received=T0 + timedelta(days=9) if i == 0 else None,
                 dimensions={"network": f"n{i % 3}"})
    sections, analysis, _ = book.run("replay")
    frames = analysis["frames"]
    assert len(frames) == 24 == len(sections["changes"]) and sum(len(f["new"]) for f in frames) == 3
    last = sections["changes"][-1]
    assert (last["total_reports"], last["received_by_then"], last["net_transfers"]) == (40, 39, ["-40 USD"])
    assert sections["changes"][0]["received_by_then"] == 0
    assert Book().run("replay")[1]["frames"] == []


def test_anomaly_signals_need_history_and_name_their_evidence():
    book = Book()
    for i in range(10):
        book.pay(str(10 + i % 3), i * 60)
    quiet, _, _ = book.run("anomalies", cutoff=T0 + timedelta(hours=10))
    assert quiet["signals"] == []
    big = book.pay("500", 600, payee=VENDOR)
    again = book.pay("500", 605, payee=VENDOR)
    ref = "9" * 64
    book.pay("11", 660, ref)
    book.pay("11", 661, ref, stage="failed")
    sections, _, _ = book.run("anomalies", cutoff=T0 + timedelta(days=5))
    found = {}
    for row in sections["signals"]:
        found.setdefault(row["signal"], []).append(row)
    assert found.keys() == {"unusual_value", "new_counterparty", "possible_duplicate_transfer", "stage_regression",
                            "reporting_gap"}
    assert found["unusual_value"][-1]["receipts"] == [big] and found["unusual_value"][0]["typical"]
    assert found["possible_duplicate_transfer"][0]["receipts"] == [big, again]
    assert found["new_counterparty"][0]["value"] == "organization:vendor"


def test_propagation_follows_booked_dependence_up_to_three_steps():
    purse = {"kind": "wallet", "id": "purse"}
    _run(_seed(_link(EdgeType.OWNS_WALLET, "bot", "purse")))
    book = Book()
    book.position("2", subject=purse, notional="400", mark_price="200", liquidation_price="190")
    book.position("-2", subject=VENDOR, notional="400")
    book.pay("30", payer=BOT, payee=SHOP)
    book.pay("10", payer=VENDOR, payee=SHOP)
    sections, _, _ = book.run("propagation", subject=SHOP, instrument="ETH", shock=Decimal("-10"))
    summary, = sections["scenario"]
    assert summary["subject_reached"] and summary["steps_from_exposure"] == 2
    assert summary["dependence_percent"] == "75"
    assert [(p["hop"], p["from"], p["to"], p["through"]) for p in sections["paths"]] == [
        (1, "wallet:purse", "agent:bot", "owns"), (2, "agent:bot", "organization:shop", "paid_by")]
    direct = {d["actor"]: d for d in sections["direct_exposure"]}
    assert Decimal(direct["wallet:purse"]["value_change"]) == -40
    assert direct["wallet:purse"]["past_reported_liquidation"] is True
    # A short gains from the fall, so nothing spreads from it.
    assert Decimal(direct["organization:vendor"]["value_change"]) == 40
    baseline, = book.run("propagation", subject=SHOP, instrument="ETH", shock=Decimal(0))[0]["scenario"]
    assert baseline["price_change_percent"] == "0"
    _, _, gaps = book.run("propagation", subject=SHOP, instrument="DOGE")
    assert "no_reported_exposure" in gaps


def test_completeness_measures_each_source():
    book = Book()
    for i in (0, 10, 20, 90):
        book.add(i, metrics={"amount": "1"}, received=T0 + timedelta(minutes=i + 1), max_age_seconds=60)
    row, = book.run("completeness")[0]["sources"]
    assert (row["reports"], row["typical_interval_seconds"], row["longest_gap_seconds"]) == (4, 600, 4200)
    assert row["typical_receipt_delay_seconds"] == 60 and row["freshness"] == "stale"
    assert row["issues"] == ["without_units", "without_stage", "without_reference", "stale"]


def test_analytics_through_the_api_respect_consent_corrections_and_scope(spine_off):  # noqa: F811
    from governance.consent.authority import ConsentReceiptRepository

    _run(_seed())
    client = _client()
    path = "/v1/observability/mcp/intelligence"

    def post(n, **fields):
        item = _feed_item(record_id=f"{n:064x}", stage="settled", activity="transfer", category="payment",
                          correlation_id=f"{n:064x}", metric_units={"amount": "USD"}, **fields)
        response = client.post(_FEED_PATH, json=item)
        assert response.status_code == 201, response.text
        return response.json()["observation_id"]

    parties = {"participants": {"payer": BOT, "payee": SHOP}}
    first = post(1, metrics={"amount": "5"}, **parties)
    second = post(2, metrics={"amount": "6"}, supersedes_record_id=f"{1:064x}", **parties)
    hidden = post(3, metrics={"amount": "7"}, participants={"payer": BOT, "payee": OWNER})

    def read(recipe, **kwargs):
        response = client.post(path, json={"recipe": recipe, "subject": BOT, **kwargs})
        assert response.status_code == 200, response.text
        assert "tenant-a" not in response.text and response.json()["execution_by_aether"] is False
        return response.json()

    for recipe in ANALYTICS:
        data = read(recipe, **({"instrument": "ETH"} if recipe == "propagation" else {}))
        assert data["analysis"]["kind"] == recipe and data["analysis"]["method"]
        for rows in data["analysis"]["sections"].values():
            assert all(isinstance(row["receipts"], list) for row in rows)
    data = read("capital", limit=1)
    assert {m["amount"] for m in data["analysis"]["sections"]["movements"]} == {"6", "7"}
    rows = {r["id"]: r for r in read("footprint")["reports"]}
    assert rows[first]["corrected"] and rows[second]["is_correction"] and "corrected" not in rows[second]
    assert {(x["first"], x["second"], x["kind"]) for x in read("footprint")["lineage"]} == {(first, second, "correction")}
    assert read("reconcile")["matches"] == []
    _run(ConsentReceiptRepository().record(
        "no", "tenant-a", "financial_activity", "denied", subject_id="owner", mode="opt_in"))
    assert hidden not in str(read("capital")) and "owner" not in str(read("completeness"))
    assert client.post(path, json={"recipe": "completeness"}).json()["analysis"]["reports_considered"] == 0
    for bad in ({"recipe": "capital"}, {"recipe": "propagation", "subject": BOT},
                {"recipe": "capital", "subject": BOT, "shock": "-5"},
                {"recipe": "liquidation", "subject": BOT, "shock": "-101"},
                {"recipe": "liquidation", "subject": BOT, "shock": "NaN"}):
        assert client.post(path, json=bad).status_code == 422, bad


def test_control_finds_what_connects_agents():
    book = Book()
    peer = {"kind": "agent", "id": "peer"}
    wallet = {"kind": "wallet", "id": "vault"}
    first = book.pay("50", payer=OWNER, payee=BOT)
    second = book.pay("20", payer=OWNER, payee=peer)
    book.pay("5", payer=VENDOR, payee=peer)
    for agent in (BOT, peer):
        book.add(3, subject=agent, participants={"wallet": wallet}, metrics={"quantity": "1"}, activity="fill")
    book.add(4, subject=None, participants={"operator": peer, "requester": OWNER}, metrics={"requests": "1"})
    sections, _, _ = book.run("control")
    shared = {(r["through"], r["link"]): r for r in sections["shared"]}
    assert shared["human:owner", "booked funding"]["receipts"] == [first, second]
    assert shared["wallet:vault", "wallet in the same reports"]["agents"] == ["agent:bot", "agent:peer"]
    assert not any(through == "organization:vendor" for through, _ in shared)
    # Another agent's own report is not something the subject took part in.
    assert {r["actor"] for r in sections["reported_together"]} == {"human:owner", "wallet:vault"}
    # The same pair seen from the funder.
    assert book.run("control", subject=OWNER)[0]["shared"][0]["agent_count"] == 2


def test_crossings_need_a_shared_reference_and_comparable_amounts():
    book, ref = Book(), "c" * 64

    def leg(network, amount, minutes, stage="settled", ref=ref, unit="USDC", **roles):
        return book.add(minutes, activity="bridge_leg", category="blockchain", dimensions={"network": network}, stage=stage,
                        metrics={"amount": amount}, metric_units={"amount": unit}, correlation_id=ref, participants=roles)

    out, into = leg("base", "-100", 0, "confirmed"), leg("solana", "99.5", 4)
    leg("base", "-7", 1, ref="d" * 64)
    leg("base", "8", 1, ref=None)
    leg("base", "-9", 1, ref="e" * 64)
    leg("arbitrum", "0.003", 2, ref="e" * 64, unit="ETH")
    rows = {r["sent"]: r for r in book.run("capital")[0]["crossings"]}
    assert len(rows) == 3
    done = rows["100"]
    assert (done["from_network"], done["to_network"], done["difference"], done["seconds"], done["state"]) == (
        "base", "solana", "0.5", 240, "complete")
    assert done["receipts"] == [out, into]
    assert rows["7"]["state"] == "open" and rows["7"]["issues"] == ["other_side_not_reported"]
    assert rows["9"]["difference"] is None and rows["9"]["issues"] == ["amounts_not_comparable"]

    def crossing(first, second):
        book.reports.clear()
        leg("base", "100", 2, **first)
        leg("solana", "99.5", 0, **second)
        row, = book.run("capital")[0]["crossings"]
        return row

    # Each network keeps its own time, so the earlier leg is not the sending one.
    row = crossing({"payer": BOT, "payee": VENDOR}, {"payer": VENDOR, "payee": BOT})
    assert (row["from_network"], row["to_network"], row["seconds"], row["issues"]) == ("base", "solana", -120, [])
    purse = {"kind": "wallet", "id": "purse"}
    for sides in (({}, {}), ({"payer": BOT, "payee": purse}, {"payer": purse, "payee": BOT})):
        row = crossing(*sides)
        assert row["from_network"] is row["to_network"] is row["sent"] is None and row["state"] == "complete"
        assert row["issues"] == ["direction_not_reported"] and row["networks"] == ["base", "solana"]
        assert (row["amounts"], row["difference"], row["seconds"]) == (["100 USDC", "99.5 USDC"], "0.5", 120)


def test_provider_failure_separates_reliance_from_alternatives():
    book = Book()
    held = book.add(activity="position", category="perpetuals", provider="venue-a", metrics={"quantity": "2"},
                    metric_units={"quantity": "ETH"}, dimensions={"instrument": "ETH-PERP"})
    book.pay("75", provider="venue-a")
    book.pay("25", provider="venue-b")
    book.add(1, activity="quote", category="market", provider="venue-a", metrics={"price": "1"})
    sections, _, gaps = book.run("propagation", outage="venue-a")
    mine = {(r["reliance"], r["detail"]): r for r in sections["affected"] if r["actor"] == "agent:bot"}
    assert mine["holding", "2 ETH-PERP"]["receipts"] == [held]
    assert mine["payments paid", "75"]["share_percent"] == "75"
    assert mine["payments paid", "75"]["alternatives"] == ["venue-b"]
    assert mine["activity", "quote"]["share_percent"] == "100" and not mine["activity", "quote"]["alternatives"]
    assert sections["scenario"][0]["dependence_percent"] == "100"
    assert not gaps & {"no_reported_dependency"}
    assert {r["actor"] for r in sections["affected"]} == {"agent:bot", "organization:shop"}
    assert "no_reported_dependency" in book.run("propagation", outage="venue-z")[2]


def test_reported_actions_are_compared_with_recorded_limits():
    from actions.agentic_observability.financial_authority import AuthorityReview
    from governance.consent.authority import ConsentReceiptRepository
    from repositories.repos import DelegationRepository

    book = Book()
    small = book.pay("40")
    large = book.pay("150", 10)
    second = book.pay("70", 20)
    third = book.pay("10", 1441)
    paid_to = book.pay("5000", 30, payer=OWNER, payee=BOT)
    held = book.position("1", 40)
    denied = book.pay("900", 50, stage="denied")
    foreign = book.pay("1", 60, unit="EUR")

    async def check(receipt):
        return await AuthorityReview("tenant-a", book.reports).check(
            receipt, next(f for r, f, _ in book.reports if r == receipt))

    async def exercise():
        assert (await check(small))[0]["reasons"] == ["no_recorded_grant"]
        await DelegationRepository().grant(
            "g1", "tenant-a", "owner", "bot", starts_at=(T0 - timedelta(days=1)).isoformat(),
            scope={"actions": ["purchase"], "max_amount": "100", "daily_limit": "200", "limit_currency": "USD"})
        # A grant whose maker has not agreed to share it is never described.
        assert await check(large) == [
            {"agent": "bot", "status": "unknown", "grant": None, "reasons": ["grant_withheld"], "notes": []}]
        await ConsentReceiptRepository().record("yes", "tenant-a", "agent", "granted", subject_id="owner", mode="opt_in")
        return {name: await check(r) for name, r in dict(
            small=small, large=large, second=second, third=third, paid_to=paid_to, held=held, denied=denied,
            foreign=foreign).items()}

    found = _run(exercise())
    assert (found["small"][0]["status"], found["small"][0]["grant"]) == ("inside", "g1")
    assert found["large"][0]["reasons"] == ["max_transaction_exceeded"]
    assert found["second"][0]["status"] == "outside" and "daily_limit_exceeded" in found["second"][0]["reasons"]
    assert found["third"][0]["status"] == "inside"  # a new day
    assert found["foreign"][0]["reasons"] == ["exchange_rate_not_stated"]
    # Receiving money, holding a position and a denied request are not actions under a grant.
    assert found["paid_to"] == found["held"] == found["denied"] == []


def test_provider_failure_and_authority_through_the_route(spine_off):  # noqa: F811
    client, path = _client(), "/v1/observability/mcp/intelligence"

    async def seed():
        await get_graph_client().connect()
        await get_graph_client().add_vertex(Vertex(VertexType.AGENT, "bot", {"tenantId": "tenant-a"}))

    _run(seed())
    item = _feed_item(subject=BOT, activity="fill", metrics={"quantity": "2", "price": "50"}, stage="filled",
                      metric_units={"quantity": "ETH", "price": "USD"})
    assert client.post(_FEED_PATH, json=item).status_code == 201
    row, = client.post(path, json={"recipe": "delegation", "subject": BOT}).json()["reports"] or [None]
    assert row is None or row["authority"][0]["status"] == "unknown"
    data = client.post(path, json={"recipe": "propagation", "subject": BOT, "outage": "unlisted-venue"}).json()
    assert data["analysis"]["sections"]["affected"][0]["actor"] == "agent:bot"
    for bad in ({"recipe": "capital", "outage": "x"}, {"recipe": "propagation", "outage": "x", "shock": "1"},
                {"recipe": "propagation", "outage": "x", "instrument": "ETH"}):
        assert client.post(path, json={"subject": BOT, **bad}).status_code == 422


def test_a_drifting_market_is_judged_by_its_steps():
    def signals(category, values):
        book = Book()
        for i, value in enumerate(values):
            book.add(i, category=category, activity="quote", metrics={"price": str(value)}, metric_units={"price": "USD"})
        return [(s["value"], s["typical"]) for s in book.run("anomalies")[0]["signals"] if s["signal"] == "unusual_value"]

    trend = [100 + 3 * i + i * i % 7 for i in range(40)]
    level = [100, 101, 99, 100, 102, 98, 100, 101, 99]
    assert signals("payment", [*level, 160]) == [("160", "100")]
    assert signals("market", trend) == []
    (value, typical), = signals("market", [*trend, 400])
    assert value == "400" and abs(Decimal(typical) - trend[-1]) < 6
    assert signals("market", [100] * 12 + [250]) == []
    assert signals("market", [100] * 12 + [300]) == [("300", "100")]


def test_history_does_not_depend_on_arrival_order(spine_off):  # noqa: F811
    """A backtest: shuffled imports, retries and corrections give one answer at every point in time."""
    import random

    client, path = _client(), "/v1/observability/mcp/intelligence"

    async def seed():
        await get_graph_client().connect()
        for kind, item in ((VertexType.AGENT, BOT), (VertexType.ORGANIZATION, SHOP)):
            await get_graph_client().add_vertex(Vertex(kind, item["id"], {"tenantId": "tenant-a"}))

    _run(seed())
    rng, originals, corrections, truth = random.Random(7), [], [], []
    for i in range(120):
        amount, at = Decimal(rng.randrange(1, 10**9)) / 10**6, (T0 + timedelta(minutes=i)).isoformat()
        item = _feed_item(
            record_id=f"{i + 1:064x}", observed_at=at, activity="charge", category="payment", stage="settled",
            correlation_id=f"{i + 1:064x}", participants={"payer": BOT, "payee": SHOP},
            metrics={"amount": str(amount)}, metric_units={"amount": "USD"})
        truth.append((datetime.fromisoformat(at), amount))
        if i % 15 == 0:
            corrections.append({**item, "record_id": f"{i + 5001:064x}", "supersedes_record_id": item["record_id"]})
            item = {**item, "metrics": {"amount": "999999"}}
        originals.append(item)
    rng.shuffle(originals)
    for item in (*originals, *corrections, *originals[:20]):
        assert client.post(_FEED_PATH, json=item).status_code == 201

    def read(recipe, **query):
        return client.post(path, json={"recipe": recipe, "subject": BOT, **query}).json()["analysis"]

    for until in (truth[40][0], truth[90][0], truth[-1][0]):
        movement, = read("capital", until=until.isoformat())["sections"]["movements"]
        assert Decimal(movement["amount"]) == sum(amount for at, amount in truth if at <= until)
    replay = read("replay")
    for change in replay["sections"]["changes"]:
        spent = sum(amount for at, amount in truth if at <= datetime.fromisoformat(change["at"]))
        assert Decimal(change["net_transfers"][0].split()[0]) == -spent
    assert read("replay")["frames"] == replay["frames"]


def test_replay_keeps_a_payment_until_its_refund():
    book, ref = Book(), "a" * 64
    book.pay("100", 0, ref)
    book.position("1", 60)
    book.pay("100", 120, ref, stage="refunded")
    changes = book.run("replay")[0]["changes"]
    assert [c["net_transfers"] for c in changes] == [["-100 USD"], ["-100 USD"], []]


def test_a_past_window_does_not_end_reporting():
    book = Book()
    for i in range(12):
        book.add(i * 60, metrics={"requests": "1"}, activity="task")
    book.pay("5", 660, "b" * 64, stage="authorized")
    until = T0 + timedelta(hours=11)

    def found(**kwargs):
        signals = book.run("anomalies", **kwargs)[0]["signals"]
        payment, = book.run("lifecycle", **kwargs)[0]["payments"]
        return [s["signal"] for s in signals], payment["issues"]

    assert found() == (["reporting_gap"], ["authorization_still_open"])
    assert found(until=until) == found(continued=True) == ([], [])


def test_the_newest_payments_stay_in_the_lifecycle_table():
    book = Book()
    paid = [book.pay("1", i) for i in range(60)]
    open_ = book.pay("1", -1, stage="authorized")
    rows = book.run("lifecycle")[0]["payments"]
    assert [r["receipts"][0] for r in rows] == [open_, *paid[:-50:-1]]


def _api():
    async def seed():
        await get_graph_client().connect()
        for kind, item in ((VertexType.AGENT, BOT), (VertexType.AGENT, PEER), (VertexType.ORGANIZATION, SHOP),
                           (VertexType.USER, OWNER)):
            await get_graph_client().add_vertex(Vertex(kind, item["id"], {"tenantId": "tenant-a", "tenant_id": "tenant-a"}))

    _run(seed())
    client, count = _client(), iter(range(1, 1000))

    def post(minutes=0, amount=None, stage="settled", **fields):
        n = next(count)
        money = {"metrics": {"amount": amount}, "metric_units": {"amount": "USD"}, "stage": stage} if amount else {}
        item = _feed_item(**{"record_id": f"{n:064x}", "activity": "purchase", "category": "payment",
                             "correlation_id": f"{n:064x}" if amount else None,
                             "observed_at": (T0 + timedelta(minutes=minutes)).isoformat(), **money, **fields})
        response = client.post(_FEED_PATH, json=item)
        assert response.status_code == 201, response.text
        return response.json()["observation_id"], item["record_id"]

    def read(recipe, subject=BOT, **query):
        response = client.post("/v1/observability/mcp/intelligence", json={"recipe": recipe, "subject": subject, **query})
        assert response.status_code == 200, response.text
        return response.json()

    return post, read


PEER = {"kind": "agent", "id": "peer"}
PAID = {"payer": BOT, "payee": SHOP}


def _limit(agent="bot", **scope):
    from repositories.repos import DelegationRepository

    _run(DelegationRepository().grant(
        "g-" + agent, "tenant-a", "shop", agent, starts_at=(T0 - timedelta(days=1)).isoformat(),
        scope={"actions": ["purchase"], "limit_currency": "USD", **scope}))


def test_a_daily_limit_counts_spending_outside_the_filters(spine_off):  # noqa: F811
    post, read = _api()
    _limit(daily_limit="100")
    post(0, "90", subject=BOT)
    paid, _ = post(5, "50", participants=PAID)
    for query in ({}, {"since": (T0 + timedelta(minutes=2)).isoformat()}):
        row, = read("delegation", **query)["reports"]
        assert row["id"] == paid and row["authority"][0]["reasons"] == ["daily_limit_exceeded"]
    # The same agent, seen from the shop. Its other purchase does not name the shop.
    row, = read("delegation", SHOP)["reports"]
    assert row["authority"][0]["reasons"] == ["daily_limit_exceeded"]


def test_received_funds_are_not_spending(spine_off):  # noqa: F811
    post, read = _api()
    _limit(max_amount="100", daily_limit="100")
    for payer in ({"payer": SHOP}, {}):
        post(0, "5000", subject=BOT, participants={**payer, "payee": BOT, "approver": SHOP})
    post(5, "10", participants=PAID)
    data = read("delegation")
    assert [a["status"] for row in data["reports"] for a in row["authority"]] == ["inside"]


def test_a_corrected_report_is_not_checked_against_a_limit(spine_off):  # noqa: F811
    post, read = _api()
    _limit(max_amount="100", daily_limit="100")
    wrong, record = post(0, "1000", participants=PAID)
    post(1, "10", participants=PAID, supersedes_record_id=record)
    data = read("delegation")
    assert "outside_recorded_authority" not in data["gaps"]
    assert next(r for r in data["reports"] if r["id"] == wrong)["authority"] == []


def test_a_correction_that_names_another_payer_still_applies(spine_off, monkeypatch):  # noqa: F811
    from actions.agentic_observability import intelligence
    from governance.consent.authority import ConsentReceiptRepository

    post, read = _api()
    wrong, record = post(0, "500", participants=PAID)
    data = read("capital")
    assert data["analysis"]["sections"]["movements"][0]["amount"] == "500"
    fixed, _ = post(1, "500", participants={"payer": PEER, "payee": SHOP}, supersedes_record_id=record)
    data = read("capital")
    assert data["analysis"]["sections"]["movements"] == [] and "corrected_reports" in data["gaps"]
    assert reasons(data["analysis"]) == {wrong: ["corrected"]} and fixed not in str(data)
    # A person who does not share this data stays hidden. The answer says only that a correction exists.
    consent = ConsentReceiptRepository()
    _run(consent.record("yes", "tenant-a", "financial_activity", "granted", subject_id="owner", mode="opt_in"))
    _, record = post(2, "7", participants=PAID)
    post(3, "7", participants={"payer": OWNER, "payee": SHOP}, supersedes_record_id=record)
    _run(consent.record("no", "tenant-a", "financial_activity", "denied", subject_id="owner", mode="opt_in"))
    data = read("capital")
    assert "correction_withheld" in data["gaps"] and "owner" not in str(data)
    # A correction on a newer page still applies to an older one.
    monkeypatch.setattr(intelligence, "RECENT_LIMIT", 1)
    page, seen = read("footprint"), {}
    while True:
        seen |= {r["id"]: r.get("corrected") for r in page["reports"]}
        if "next_cursor" not in page:
            break
        page = read("footprint", cursor=page["next_cursor"])
    assert seen[wrong] is True


def test_an_instrument_filter_does_not_reopen_a_closed_position(spine_off):  # noqa: F811
    post, read = _api()
    held = dict(subject=BOT, activity="position", category="perpetuals")
    gone, _ = post(0, dimensions={"instrument": "ETH-PERP"}, metrics={"quantity": "1", "notional": "100"},
                   metric_units={"quantity": "ETH", "notional": "USD"}, **held)
    account, _ = post(10, dimensions={"instrument": "ACCOUNT"}, metrics={"open_positions": "0"}, **held)
    for recipe, section in (("portfolio", "holdings"), ("liquidation", "positions")):
        analysis = read(recipe, instrument="ETH-PERP")["analysis"]
        assert analysis["sections"][section] == [] and reasons(analysis) == {gone: ["not_in_latest_snapshot"]}
        assert account not in str(analysis)
    # The summary is still outside the chosen time.
    earlier = read("portfolio", instrument="ETH-PERP", until=T0.isoformat())["analysis"]
    assert len(earlier["sections"]["holdings"]) == 1


def test_a_link_counts_until_it_was_revoked_or_superseded():
    from actions.agentic_observability.financial_analytics import _active

    for key in ("revoked_at", "superseded_at"):
        props = {"valid_from": (T0 - timedelta(days=9)).isoformat(), key: T0.isoformat()}
        assert _active(props, T0 - timedelta(days=1)) and not _active(props, T0)
        assert not _active({key: "unreadable"}, T0)


def test_a_budget_shared_with_other_agents_is_not_called_inside(spine_off):  # noqa: F811
    post, read = _api()
    _limit(daily_limit="100", budget_ref="team")
    post(0, "30", participants=PAID)
    result, = read("delegation")["reports"][0]["authority"]
    assert (result["status"], result["reasons"]) == ("unknown", ["shared_budget_not_read_whole"])
    post(5, "90", participants=PAID)
    latest = read("delegation")["reports"][0]["authority"][0]
    assert latest["status"] == "outside" and "daily_limit_exceeded" in latest["reasons"]
