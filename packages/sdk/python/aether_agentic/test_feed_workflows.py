import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest

from aether_agentic import MCPFeed, discover, intervals, read_source, resource_pages, template
from aether_agentic import feed_workflows
from aether_agentic.public_feeds import PUBLIC_SOURCES

ROOT = Path(__file__).parents[1] / "examples/mcp"
LIBRARY = json.loads((ROOT / "library.json").read_text())


def read(case, **opts):
    async def go():
        return [r async for r in read_source(case, tenant_id="a", **opts)]
    return asyncio.run(go())


def test_all_profile_examples_map_and_allow_custom():
    names = set()
    for profile, spec in LIBRARY["profiles"].items():
        for provider in spec["providers"] + ["unlisted"]:
            names.add(provider)
            item, = read({"reader": "fixture", **template(LIBRARY, profile, provider, "eip155:8453")})
            assert item["provider"] == provider
            assert item["public_sample"] is spec["public_sample"]
            assert item["metric_units"].keys() == item["metrics"].keys()
            assert item["dimensions"] == {"network": "eip155:8453"}
    assert {"coinbase", "robinhood", "kraken", "modern_treasury", "ap2", "privy", "nansen"} <= names
    assert len(names) >= 204


def test_two_claims_shared_event_is_distinct_from_replay_and_contains_no_alias():
    a, b = json.loads((ROOT / "fixture.plan.json").read_text()).values()
    row, = read(a)
    other, = read(b)
    assert row["correlation_id"] == other["correlation_id"]
    assert "run-01" not in str(row)
    assert row["subject"]["id"] == "agent-17"
    assert row["participants"]["requester"]["id"] == "user-42"
    assert row["metrics"] != other["metrics"]
    feed = MCPFeed(**a["feed"])
    with pytest.raises(ValueError):
        replace(feed, correlation_namespace=None)
    with pytest.raises(ValueError):
        replace(feed, metric_units={"unmapped": "EUR"})
    with pytest.raises(ValueError):
        replace(feed, basis="verified")


def test_backfill_windows_are_half_open_and_bounded(tmp_path):
    case = json.loads((ROOT / "fixture.plan.json").read_text())["langgraph"]
    path = tmp_path / "data.json"
    path.write_text(json.dumps(case.pop("result")))
    case.update(reader="export", file=path.name)
    a, b = intervals("2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z", 12)
    assert read(case, window=a, base=tmp_path) == []
    assert len(read(case, window=b, base=tmp_path)) == 1
    assert len(read(case, window=b, base=tmp_path)) == 1
    with pytest.raises(ValueError):
        list(intervals("2026-06-01T00:00:00Z", "2027-06-02T00:00:00Z", 1))
    with pytest.raises(ValueError):
        list(intervals("2026-06-01", "2026-06-02", 1))


def test_discovery_never_invokes_a_tool():
    async def pages(cursor):
        tool = Obj(name="quotes", annotations=Obj(readOnlyHint=True), inputSchema={"properties": {"pair": {}}})
        other = Obj(name="write", annotations=Obj(readOnlyHint=True, destructiveHint=True))
        return Obj(nextCursor=None if cursor else "more", tools=[other] if not cursor else [tool])

    async def run():
        return [i async for i in discover(Obj(list_tools=pages))]

    assert asyncio.run(run()) == [{"name": "quotes", "fields": ["pair"], "required": []}]


def test_resource_updates_refresh_only_the_pinned_uri_and_unsubscribe():
    pytest.importorskip("pydantic")
    log = []
    state = {}

    @asynccontextmanager
    async def factory(env, handler):
        state["notify"] = handler

        async def subscribe(uri):
            log.append("subscribe")

        async def unsubscribe(uri):
            log.append("unsubscribe")

        async def read_page(uri):
            log.append("read")
            return Obj(contents=[Obj(uri=uri, text='{"amount":0.123456789123456789}')])

        yield Obj(subscribe_resource=subscribe, unsubscribe_resource=unsubscribe, read_resource=read_page)

    async def run():
        uri = "records://ledger/fills"
        records = resource_pages({"resource": uri}, session_factory=factory)
        assert (await anext(records))["amount"] == Decimal("0.123456789123456789")
        pending = asyncio.create_task(anext(records))
        await asyncio.sleep(0)
        for ref in ("records://other", uri):
            await state["notify"](Obj(root=Obj(method="notifications/resources/updated", params=Obj(uri=ref))))
            await asyncio.sleep(0)
            if ref != uri:
                assert not pending.done()
        await asyncio.wait_for(pending, 1)
        await records.aclose()

    asyncio.run(run())
    assert log == ["subscribe", "read", "read", "unsubscribe"]


def test_subscription_rejects_unmapped_alias():
    case, = json.loads((ROOT / "subscription.plan.json").read_text()).values()
    result = json.loads((ROOT / "fixture.plan.json").read_text())["langgraph"]["result"]
    row, = read(case, page=result)
    assert row["channel"] == "webhook"
    result["rows"][0]["by"] = "wrong"
    with pytest.raises(ValueError, match="unmapped"):
        read(case, page=result)


def test_market_profiles_reuse_real_result_shapes(monkeypatch):
    examples = json.loads((ROOT / "feeds.json").read_text())
    calls = []

    async def response(reader, case):
        calls.append(reader)
        return case["result"]

    monkeypatch.setattr(feed_workflows, "_api_page", response)
    assert len(read({"reader": "coinmarketcap", **examples["quotes"]})) == 2
    assert read({"reader": "dune", **examples["dune"]})[0]["channel"] == "rest"
    assert calls == ["coinmarketcap", "dune"]
    assert {"polymarket", "kalshi", "advisories", "fx", "morpho", "aave", "dydx"} <= PUBLIC_SOURCES.keys()
