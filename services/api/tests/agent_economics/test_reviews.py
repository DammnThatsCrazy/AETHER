"""From a signal to a review and an alert: who may open one, what it opens, and what it never says."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest

from intelligence.work_evidence.contracts import iso, parse_time
from intelligence.work_evidence.economics import reviews, routes, service as service_module, synthetic
from intelligence.work_evidence.economics.service import AgentEconomicsService
from intelligence.work_evidence.economics.signals import signals
from intelligence.work_evidence.economics.store import erase_economic_refs
from intelligence.work_evidence.store import CaseRepository
from journeys.notification_intelligence import inbox

from .conftest import cut_of
from .test_accounts import day, mandate, row
from .test_routes import P, World, load, world  # noqa: F401 (fixture)

pytestmark = pytest.mark.filterwarnings("ignore")
NOW = parse_time(day(12), "now")


def hire(op: str, at: str, **fields):
    return row("line", op, operation=op, line_kind="hire", stage="settled", mandate="buyer-job", supplier="shop", at=at,
               order="o1", money={"amount": "500", "asset": "USD", "decimals": 2}, **fields)


TWICE = [mandate("buyer-job", "atlas"), row("engagement", "o1", buyer="buyer-job", supplier="shop", ordered_at=day(1)),
         hire("h1", day(2)), hire("h2", day(10))]


def found(client, kind="possible_duplicate_charge"):
    return next(s for s in client.get(f"{P}/signals").json()["signals"] if s["kind"] == kind)


def test_a_signal_keeps_its_id_and_no_id_is_used_twice():
    for rows in (TWICE, *(synthetic.records(c) for c in synthetic.CASES)):
        one, two = (signals(cut_of(rows), now=NOW) for _ in range(2))
        assert [s["signal_id"] for s in one] == [s["signal_id"] for s in two]
        assert len({s["signal_id"] for s in one}) == len(one)


def test_a_review_opens_once_opens_a_case_and_closes_with_an_outcome(world):  # noqa: F811
    client = world.client()
    load(client, TWICE)
    signal = found(client)
    assert signal["case"] is None
    opened = client.post(f"{P}/reviews", json={"signal_id": signal["signal_id"]})
    assert opened.status_code == 200, opened.text
    case = opened.json()["case_id"]
    held = asyncio.run(CaseRepository().get("a", case))
    assert (held["exception_class"], held["commerce_order_ref"]) == ("duplicate_charge", "o1")
    assert client.post(f"{P}/reviews", json={"signal_id": signal["signal_id"]}).json() == opened.json()
    assert (found(client)["case"]["state"], found(client)["case"]["opened_by"]) == ("open", "user:u1")

    body = {"signal_id": signal["signal_id"], "outcome": "loss_confirmed"}
    assert client.post(f"{P}/reviews/close", json=body).json()["state"] == "closed"
    assert client.post(f"{P}/reviews/close", json=body).status_code == 200  # sent twice, closed once
    assert client.post(f"{P}/reviews/close", json={**body, "outcome": "explained"}).status_code == 409
    assert found(client)["case"]["outcome"] == "loss_confirmed"


def test_a_review_stays_on_the_page_when_its_records_are_put_right(world):  # noqa: F811
    client = world.client()
    load(client, TWICE)
    client.post(f"{P}/reviews", json={"signal_id": found(client)["signal_id"]})
    client.post(f"{P}/records/withdraw", json={"kind": "line", "record_id": "h2", "reason": "sent twice"})
    shown = client.get(f"{P}/signals").json()
    assert all(s["kind"] != "possible_duplicate_charge" for s in shown["signals"])
    assert [(s["order"], s["case"]["state"]) for s in shown["settled"]] == [("o1", "open")]


def test_only_a_named_writer_reviews_and_nobody_sends_a_review_as_a_record(world):  # noqa: F811
    client = world.client()
    load(client, TWICE)
    signal = found(client)
    body = {"signal_id": signal["signal_id"]}
    assert world.client(permissions=["analytics"]).post(f"{P}/reviews", json=body).status_code == 403
    assert world.client("b").post(f"{P}/reviews", json=body).status_code == 404
    assert client.post(f"{P}/reviews/close", json={**body, "outcome": "explained"}).status_code == 404
    sent = reviews.opened(signal, by="user:x", at=day(1))
    assert client.post(f"{P}/records", json={"records": [sent]}).status_code == 422
    client.post(f"{P}/reviews", json=body)
    assert "review" not in {r["record"]["kind"] for r in client.get(f"{P}/records").json()["records"]}


def test_a_review_changes_no_figure_and_its_names_can_be_erased(world):  # noqa: F811
    client = world.client()
    load(client, TWICE)
    before = client.get(f"{P}/overview").json()
    client.post(f"{P}/reviews", json={"signal_id": found(client)["signal_id"]})
    after = client.get(f"{P}/overview").json()
    assert after["inputs_digest"] == before["inputs_digest"] and after["projection"] == before["projection"]
    assert "review" not in client.get(f"{P}/diagnostics").json()["records"]
    asyncio.run(erase_economic_refs("a", {"user:u1"}))
    assert "user:u1" not in client.get(f"{P}/signals").text


# ------------------------------------------------------------------ alerts

def alert(service, tenant="a"):
    return asyncio.run(service.alert(tenant))


def held(tenant="a"):
    return asyncio.run(inbox.alerts_of(tenant, category=reviews.CATEGORY))


def test_an_alert_comes_once_names_what_matters_and_names_no_person_or_account(world):  # noqa: F811
    client = world.client()
    load(client, [*TWICE[:3], hire("h2", day(10), account_ref="eip155:8453:0xSecret")])
    assert alert(routes.service()) == 1 and alert(routes.service()) == 0
    [told] = held()
    assert "Payment: h2" in told["body"] and "Order: o1" in told["body"] and "Next:" in told["body"]
    assert told["unknown"] and set(told["evidence"]) == {"line/h1", "line/h2"} and "signal=sig_" in told["link"]
    assert "0xSecret" not in json.dumps(told) and "atlas" not in json.dumps(told)
    assert held("b") == []


def test_a_reviewed_signal_an_old_one_and_a_withdrawn_one_leave_no_alert(world):  # noqa: F811
    client = world.client()
    load(client, TWICE)
    later = AgentEconomicsService(clock=lambda: parse_time(iso(routes.service().clock() + timedelta(days=30)), "now"))
    assert asyncio.run(later.alert("a")) == 0  # it was there long before anyone asked
    client.post(f"{P}/reviews", json={"signal_id": found(client)["signal_id"]})
    assert alert(routes.service()) == 0
    load(client, [hire("h3", day(11))])
    assert alert(routes.service()) == 1
    client.post(f"{P}/records/withdraw", json={"kind": "line", "record_id": "h3", "reason": "wrong"})
    assert held() == []


def test_many_findings_end_in_one_line_about_the_rest():
    many = signals(cut_of([*TWICE[:2], *(hire(f"h{i}", day(2)) for i in range(reviews.MOST + 5))]), now=NOW)
    told = reviews.alerts(many, recorded={}, reviewed=(), quiet=timedelta(days=35), now=parse_time(day(3), "now"))
    assert len(told) == reviews.MOST + 1 and told[-1]["body"] == "4 more findings have no alert of their own."


def test_the_daily_run_alerts_allowed_tenants_and_survives_a_failure(world, monkeypatch):  # noqa: F811
    for tenant in ("a", "b"):
        load(world.client(tenant), TWICE)
    service = routes.service()
    whole = service.alert

    async def fails_for_a(tenant):
        if tenant == "a":
            raise RuntimeError("x")
        return await whole(tenant)

    monkeypatch.setattr(service, "alert", fails_for_a)
    assert asyncio.run(service_module.alert_all(service)) == 1 and len(held("b")) == 1


# ------------------------------------------------------------------ out of date

def test_a_result_from_a_quiet_source_is_marked_and_neither_kept_nor_signed(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WORK_EVIDENCE_SIGNING_KEY", "k")
    client = world.client()
    load(client)
    assert client.get(f"{P}/overview").json()["freshness"]["state"] == "current"
    # The source last reported in the middle of the last period, and has been silent since.
    seen = synthetic.day(75)
    whole = service_module.read_rows

    async def earlier(tenant):
        return [{**r, "recorded_at": seen} for r in await whole(tenant)]

    monkeypatch.setattr(service_module, "read_rows", earlier)
    shown = client.get(f"{P}/overview").json()["freshness"]
    assert (shown["state"], shown["since"], shown["periods"]) == ("out_of_date", seen, [2])
    assert synthetic.GROUP in shown["scopes"]
    kept = client.post(f"{P}/snapshots", json={})
    assert (kept.status_code, kept.json()["detail"]["code"]) == (409, "out_of_date")
    signed = client.post(f"{P}/export/signed", json={"scope": synthetic.GROUP, "audience": "a", "purpose": "b"})
    assert signed.status_code == 409
    text = client.get(f"{P}/export.csv").text.splitlines()
    assert text[0].endswith("out_of_date_since") and sum(seen in x for x in text) == sum(
        x.split(",")[1].startswith("2026-03") for x in text[1:])
    checkpoint = client.get(f"{P}/overview", params={"known_at": seen}).json()["freshness"]
    assert checkpoint["state"] == "current"
