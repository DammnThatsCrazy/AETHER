"""Orders two customers look at together: both must agree, each sees one side only, and either ends it at once."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import timedelta

import pytest

from config.settings import settings
from intelligence.work_evidence.economics import reviews, routes, shares
from intelligence.work_evidence.economics.service import AgentEconomicsService
from intelligence.work_evidence.economics.store import EconomicRecordRepository, erase_economic_refs, read_rows
from journeys.notification_intelligence import inbox

from .test_accounts import day, mandate, row
from .test_routes import P, World, load, world  # noqa: F401 (fixture)

pytestmark = pytest.mark.filterwarnings("ignore")
USD = {"asset": "USD", "decimals": 2}


def line(op: str, kind: str, job: str, order: str, amount: str, **fields):
    return row("line", op, operation=op, line_kind=kind, mandate=job, at=day(3), order=order,
               money={"amount": amount, **USD}, **fields)


BUYER = [mandate("buy-job", "secret-buyer-agent"),
         row("engagement", "po-1", buyer="buy-job", supplier="shop", ordered_at=day(1), delivered_at=day(2), acceptance="accepted"),
         row("engagement", "po-2", buyer="buy-job", supplier="shop", ordered_at=day(1)),
         line("b1", "hire", "buy-job", "po-1", "500", supplier="shop", stage="settled"),
         line("b2", "cost", "buy-job", "po-1", "77777", category="secret-model")]
SELLER = [mandate("sell-job", "secret-seller-agent"),
          row("engagement", "so-9", buyer="client", supplier="sell-job", ordered_at=day(1), delivered_at=day(4),
              acceptance="accepted"),
          line("s1", "sale", "sell-job", "so-9", "450", payer="client", relation="independent")]


@pytest.fixture
def two(world, monkeypatch):  # noqa: F811
    a, b = world.client("a"), world.client("b", user="u2")
    load(a, BUYER)
    load(b, SELLER)
    return a, b


def until(days: int = 30) -> str:
    return (routes.service().clock() + timedelta(days=days)).isoformat()


def offer(a, **change):
    return a.post(f"{P}/shares", json={"own_name": "North Labs", "purpose": "Check our invoices", "until": until(),
                                       "orders": {"INV-7": "po-1", "INV-8": "po-2"}, **change})


def answer(b, code, orders=None, name="The Shop"):
    return b.post(f"{P}/shares/answer", json={"code": code, "own_name": name, "orders": orders or {"INV-7": "so-9"}})


def opened(a, b) -> str:
    made = offer(a).json()
    assert answer(b, made["code"]).status_code == 200
    assert a.post(f"{P}/shares/confirm", json={"share_id": made["share_id"]}).json()["state"] == "open"
    return made["share_id"]


def state(client) -> str:
    return client.get(f"{P}/shares").json()["shares"][0]["state"]


def look(client, share):
    return client.get(f"{P}/shares/{share}")


def test_nothing_shows_until_both_have_agreed(two):
    a, b = two
    made = offer(a).json()
    share = made["share_id"]
    assert state(a) == "offered" and look(a, share).status_code == 409
    read = b.post(f"{P}/shares/read", json={"code": made["code"]}).json()
    assert (read["their_name"], read["references"]) == ("North Labs", ["INV-7", "INV-8"])
    assert b.get(f"{P}/shares").json()["shares"] == []  # reading an offer agrees to nothing
    assert answer(b, made["code"]).json()["state"] == "waiting"
    assert (state(a), state(b)) == ("confirm", "waiting")
    assert look(a, share).status_code == look(b, share).status_code == 409
    assert b.post(f"{P}/shares/confirm", json={"share_id": share}).status_code == 409  # only the one who offered confirms
    assert a.get(f"{P}/shares").json()["shares"][0]["their_name"] == "The Shop"
    a.post(f"{P}/shares/confirm", json={"share_id": share})
    assert (state(a), state(b)) == ("open", "open")
    assert look(a, share).status_code == look(b, share).status_code == 200


def test_each_sees_the_other_side_of_the_agreed_order_and_nothing_else(two):
    a, b = two
    share = opened(a, b)
    seen = look(a, share).json()
    [order] = seen["found"]  # INV-8 was never named by the other side, so neither side of it shows
    assert (order["reference"], seen["only_you"]) == ("INV-7", ["INV-8"])
    assert order["theirs"]["paid"] == [{**USD, "amount": "450"}] and order["yours"]["paid"] == [{**USD, "amount": "500"}]
    assert {c["what"]: c["state"] for c in order["checks"]} == {
        "paid": "different", "ordered": "same", "delivered": "different", "acceptance": "same"}
    mirrored = look(b, share).json()["found"][0]
    assert (mirrored["yours"], mirrored["theirs"]) == (order["theirs"], order["yours"])
    for client, private in ((a, ("so-9", "sell-job", "secret-seller", "client", "s1")),
                            (b, ("po-1", "po-2", "buy-job", "secret", "77777", "b1", "INV-8"))):
        text = look(client, share).text
        assert not [p for p in private if f'"{p}' in text]
    assert set(order["theirs"]) == {"role", "ordered_at", "due_at", "delivered_at", "acceptance", "accepted_at", "ordered_units",
                                    "delivered_units", "verification", "basis", "paid", "claimed", "billed"}


@pytest.mark.parametrize("who", [0, 1])
def test_either_side_ends_it_alone_and_at_once(two, who):
    share = opened(*two)
    assert two[who].post(f"{P}/shares/end", json={"share_id": share}).json()["state"] == "ended"
    assert (state(two[who]), state(two[1 - who])) == ("ended", "ended_by_them")
    assert [look(c, share).status_code for c in two] == [409, 409]
    assert two[who].post(f"{P}/shares/end", json={"share_id": share}).status_code == 200  # again changes nothing


def test_it_follows_the_records_and_stops_with_the_right_to_read_them(two):
    a, b = two
    share = opened(a, b)
    b.post(f"{P}/records/withdraw", json={"kind": "engagement", "record_id": "so-9", "reason": "wrong"})
    [order] = look(a, share).json()["found"]
    assert (order["theirs"], order["checks"]) == (None, [])
    load(b, [row("rights", "r", purpose="reconciliation", granted_by="legal", valid_from=day(1), withdrawn_at=day(2))])
    refused = look(a, share)
    assert (refused.status_code, refused.json()["detail"]) == (409, {"code": "share_not_open"})  # and not why


def test_a_side_that_loses_the_feature_closes_it(two, monkeypatch):
    a, b = two
    share = opened(a, b)
    monkeypatch.setattr(settings, "work_evidence", replace(settings.work_evidence, economics_tenants=("a",)))
    assert state(a) == "ended_by_them" and look(a, share).status_code == 409


def test_a_code_works_once_for_someone_else_and_only_for_a_week(two, world, monkeypatch):  # noqa: F811
    a, b = two
    monkeypatch.setattr(settings, "work_evidence", replace(settings.work_evidence, economics_tenants=("a", "b", "c")))
    c = world.client("c", user="u3")
    load(c, SELLER)
    code = offer(a).json()["code"]
    assert answer(a, code, {"INV-7": "po-1"}).status_code == 404  # not with yourself
    assert answer(b, code, {"INV-99": "so-9"}).status_code == 422
    assert answer(b, code).status_code == 200
    for wrong in (code, code[:-6] + "AAAAAA", "x", "W10", "bnVsbA"):
        for path in ("read", "answer"):
            body = {"code": wrong} if path == "read" else {"code": wrong, "own_name": "C", "orders": {"INV-7": "so-9"}}
            got = c.post(f"{P}/shares/{path}", json=body)
            assert (got.status_code, got.json()["detail"]["code"]) == (404, "code_not_usable")
    late = offer(a).json()["code"]
    service = routes.service()
    now = service.clock()
    monkeypatch.setattr(service, "clock", lambda: now + timedelta(days=8))
    assert answer(b, late).status_code == 404


def test_two_answers_at_once_leave_one_other_side(two, world, monkeypatch):  # noqa: F811
    a, _ = two
    monkeypatch.setattr(settings, "work_evidence", replace(settings.work_evidence, economics_tenants=("a", "b", "c")))
    load(world.client("c", user="u3"), SELLER)
    made, service = offer(a).json(), routes.service()
    read, both_read = service._offer, asyncio.Event()
    waiting = []

    async def read_together(tenant, code):  # both hold a good offer before either answers it
        found = await read(tenant, code)
        waiting.append(tenant)
        if len(waiting) == 2:
            both_read.set()
        await both_read.wait()
        return found

    monkeypatch.setattr(service, "_offer", read_together)

    async def both():
        return await asyncio.gather(*(service.answer_share(t, made["code"], own_name=t, orders={"INV-7": "so-9"}, by=t)
                                      for t in ("b", "c")), return_exceptions=True)

    got = asyncio.run(both())
    assert sorted(type(x).__name__ for x in got) == ["Refused", "dict"]
    won = "b" if isinstance(got[0], dict) else "c"
    assert a.get(f"{P}/shares").json()["shares"][0]["their_name"] == won
    assert state(world.client("c" if won == "b" else "b")) == "ended"


def test_two_people_of_one_workspace_answering_at_once_do_not_end_their_own_agreement(two, monkeypatch):
    a, b = two
    made = offer(a).json()
    service, offers = routes.service(), AgentEconomicsService._offer
    arrived = asyncio.Event()

    async def late(self, tenant_id, code):  # both have read the open offer before either goes on
        got = await offers(self, tenant_id, code)
        late.calls += 1
        if late.calls == 2:
            arrived.set()
        await arrived.wait()
        return got

    late.calls = 0
    monkeypatch.setattr(AgentEconomicsService, "_offer", late)

    async def both():
        return await asyncio.gather(*(service.answer_share("b", made["code"], own_name="The Shop", orders={"INV-7": "so-9"}, by=u)
                                      for u in ("u2", "u3")), return_exceptions=True)

    got = asyncio.run(both())
    assert {"share_id": made["share_id"], "state": "waiting"} in got
    assert (state(a), state(b)) == ("confirm", "waiting")


def test_a_colleague_who_lost_the_code_leaves_the_agreement_standing(two, monkeypatch):
    """The slower answer lands on top of the faster one before either has used the code."""
    a, b = two
    made = offer(a).json()
    append, seen = EconomicRecordRepository.append, []

    async def slow(self, tenant_id, record, **kw):
        if tenant_id == "a" and not seen:
            seen.append(1)
            seen.append(await routes.service().answer_share("b", made["code"], own_name="The Shop",
                                                            orders={"INV-7": "so-9"}, by="u3"))
        return await append(self, tenant_id, record, **kw)

    monkeypatch.setattr(EconomicRecordRepository, "append", slow)
    assert answer(b, made["code"]).json()["state"] == "waiting" and seen[1]["state"] == "waiting"
    assert (state(a), state(b)) == ("confirm", "waiting")


def test_a_half_that_names_someone_who_did_not_agree_opens_nothing(two):
    """A row in one tenant's own store is not consent from another."""
    a, b = two
    share = opened(a, b)
    repo = EconomicRecordRepository()

    async def forge():
        [half] = [r for r in await read_rows("a") if r["kind"] == "share" and r["body"]["state"] == "active"][-1:]
        await repo.put("c", half["record_id"], {**half, "body": {**half["body"], "peer": "b"}})

    asyncio.run(forge())
    with pytest.raises(Exception, match="share_not_open"):
        asyncio.run(routes.service().shared_orders("c", share))


def test_an_erased_name_is_gone_on_the_other_side_too(two):
    a, b = two
    share = opened(a, b)
    assert look(b, share).json()["their_name"] == "North Labs"
    asyncio.run(erase_economic_refs("a", {"North Labs"}))
    assert look(b, share).status_code == 200
    assert "North Labs" not in look(b, share).text + b.get(f"{P}/shares").text
    assert "North Labs" not in json.dumps(asyncio.run(read_rows("b")))
    b.post(f"{P}/shares/end", json={"share_id": share})
    assert a.get(f"{P}/shares").json()["shares"][0]["their_name"] == "The Shop"


def test_who_may_do_what(two, world):  # noqa: F811
    a, b = two
    share = opened(a, b)
    reader = world.client("a", permissions=("analytics",))
    writer = world.client("a", permissions=("analytics", "write"))
    assert look(reader, share).status_code == 200
    assert offer(writer).status_code == 403 and reader.post(f"{P}/shares/end", json={"share_id": share}).status_code == 403
    assert offer(world.client("a", user=None)).status_code == 403
    assert a.post(f"{P}/records", json={"records": [{"kind": "share", "record_id": "x"}]}).status_code == 422
    assert offer(a, until=until(400)).status_code == 422 and offer(a, orders={"R": "nope"}).status_code == 422
    assert writer.post(f"{P}/shares/end", json={"share_id": share}).status_code == 200


def test_the_code_is_never_kept_and_a_share_is_in_no_figure_list_or_export(two):
    a, b = two
    before = a.get(f"{P}/overview").json()["projection"]["digest"]
    code = offer(a).json()["code"]
    secret = shares.read_code(code)[2]
    held = json.dumps(asyncio.run(read_rows("a")))
    assert secret not in held and code not in held
    answer(b, code)
    assert a.get(f"{P}/overview").json()["projection"]["digest"] == before
    assert "share" not in {r["kind"] for r in a.get(f"{P}/records").json()["records"]}
    assert "share" not in a.get(f"{P}/diagnostics").json()["records"]


# ------------------------------------------------------------------ alerts

def told(tenant: str) -> list[str]:
    return sorted(a["title"] for a in asyncio.run(inbox.alerts_of(tenant, category=reviews.CATEGORY)))


def test_each_side_is_told_when_it_is_its_turn_and_when_it_ends(two):
    a, b = two
    made = offer(a).json()
    assert told("a") == told("b") == []
    answer(b, made["code"])
    assert told("a") == ["Someone answered your shared orders"] and told("b") == []
    a.post(f"{P}/shares/confirm", json={"share_id": made["share_id"]})
    assert told("b") == ["Shared orders are open"]
    for _ in range(2):
        b.post(f"{P}/shares/end", json={"share_id": made["share_id"]})
    assert told("a") == ["Shared orders were ended", "Someone answered your shared orders"]
    assert told("b") == ["Shared orders are open"]  # nobody is told of their own act
    alerts = json.dumps(asyncio.run(inbox.alerts_of("a", category=reviews.CATEGORY)))
    assert "The Shop" not in alerts and "INV-7" not in alerts and '"b"' not in alerts


def test_an_offer_nobody_answered_ends_quietly(two):
    a, _ = two
    share = offer(a).json()["share_id"]
    a.post(f"{P}/shares/end", json={"share_id": share})
    assert told("a") == told("b") == []


def test_both_are_told_once_before_the_date_passes(two):
    a, b = two
    opened(a, b)
    assert "Shared orders end within a week" not in told("a")
    now = routes.service().clock()
    later = AgentEconomicsService(clock=lambda: now + timedelta(days=24))
    for tenant in ("a", "b", "a"):
        asyncio.run(later.alert(tenant))
    assert told("a").count("Shared orders end within a week") == told("b").count("Shared orders end within a week") == 1


def test_an_alert_that_cannot_be_written_stops_nothing(two, monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("inbox down")

    monkeypatch.setattr(reviews, "write", broken)
    opened(*two)
    assert state(two[0]) == "open"
