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


def test_single_account_export_requires_an_explicit_private_mapping(tmp_path):
    case = json.loads((ROOT / "accounts.json").read_text())["kraken"]
    path = tmp_path / "account.json"
    path.write_text(json.dumps(case.pop("result")))
    case.update(reader="export", file=path.name)
    with pytest.raises(ValueError, match="private identity"):
        feed_workflows.require_submission_identity(read(case, base=tmp_path)[0])
    case["feed"]["subject_alias"] = "personal"
    with pytest.raises(ValueError, match="unmapped subject"):
        read(case, base=tmp_path)
    case["subjects"] = {"personal": {"id": "user-42", "kind": "human"}}
    row, = read(case, base=tmp_path)
    feed_workflows.require_submission_identity(row)
    assert row["subject"] == case["subjects"]["personal"] and "personal" not in str(row)
    for invalid in ({"subject_path": "/account"}, {"public_sample": True}):
        with pytest.raises(ValueError):
            MCPFeed(**{**case["feed"], **invalid})


def test_template_networks_cannot_collide_and_zoned_sql_time_is_accepted():
    streams = []
    for network in ("eip155:1", "eip155:8453"):
        case = template(LIBRARY, "chain", "alchemy", network)
        case["result"]["rows"][0]["at"] = "2026-06-01 12:00:00.000 UTC"
        row, = read(dict(case, reader="fixture"))
        assert row["observed_at"] == "2026-06-01T12:00:00+00:00"
        streams.append(row["integration_id"])
    assert len(set(streams)) == 2


def test_backfill_does_not_overwrite_a_pagination_argument():
    case = template(LIBRARY, "perp", "hyperliquid")
    case["feed"].update(cursor_arg="start", next_cursor="/next")
    window, = intervals("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", 24)
    for invalid in ("ab", ["start", "end"], ["", "end"]):
        with pytest.raises(ValueError, match="time arguments"):
            read(dict(case, reader="mcp", window_args=invalid), window=window)


def test_cli_export_refuses_unassigned_rows_before_http(tmp_path, monkeypatch, capsys):
    from examples.mcp import run

    case = json.loads((ROOT / "accounts.json").read_text())["robinhood"]
    path = tmp_path / "orders.json"
    path.write_text(json.dumps(case["result"]))
    monkeypatch.setenv("AETHER_TENANT", "tenant")
    sent = []

    async def post(url, json):
        sent.append(json)
        return Obj(raise_for_status=lambda: None, json=lambda: {"observation_id": "abc", "graph_mutations_queued": 1})

    args = Obj(send=True, public=False, feed="orders", input=path)
    assert asyncio.run(run.collect(args, {"orders": case}, api=Obj(post=post))) == 1
    assert not sent
    assert json.loads(capsys.readouterr().err)["status"] == "failed"
    case["feed"]["subject_alias"] = "account"
    case["subjects"] = {"account": {"id": "agent-17", "kind": "agent"}}
    assert asyncio.run(run.collect(args, {"orders": case}, api=Obj(post=post))) == 0
    assert sent[0]["subject"] == case["subjects"]["account"]
    assert json.loads(capsys.readouterr().err)["queued"] == 1


@pytest.mark.parametrize("provider,symbol,method,path", [
    ("kraken", "XETHZUSD", "POST", "api.kraken.com/0/private/TradesHistory"),
    ("coinbase", "ETH-USD", "GET", "api.coinbase.com/api/v3/brokerage/orders/historical/fills"),
    ("robinhood", "ETH-USD", "GET", "trading.robinhood.com/api/v1/crypto/trading/orders/"),
])
def test_account_read_is_bounded_and_private(monkeypatch, provider, symbol, method, path):
    import base64
    import httpx
    from aether_agentic.account_reads import account_plan

    cases = json.loads((ROOT / "accounts.json").read_text())
    case = account_plan(cases, provider, symbol)[provider]
    window = next(intervals("2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z", 24))
    token = base64.b64encode(bytes(range(32))).decode()
    for var in ("COINBASE_VIEW_JWT", "KRAKEN_API_SECRET", "ROBINHOOD_PRIVATE_KEY"):
        monkeypatch.setenv(var, token)
    for var in ("KRAKEN_API_KEY", "ROBINHOOD_API_KEY"):
        monkeypatch.setenv(var, "synthetic")
    calls = []

    async def send(client, request, *, stream):
        assert stream and not client.follow_redirects
        assert request.method == method and request.url.host + request.url.path == path
        data = cases[provider]["result"]
        if provider == "kraken":
            assert request.headers["API-Sign"] and b"with_cursor=true" in request.content
            data["error"] = []
            del data["result"]["trades"]["example"]["fee_asset"]
        elif provider == "coinbase":
            assert request.headers["authorization"] == "Bearer " + token
            data["fills"][0]["trade_type"] = "FILL"
            del data["fills"][0]["fee_asset"]
        else:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            pub = Ed25519PrivateKey.from_private_bytes(bytes(range(32))).public_key()
            pub.verify(base64.b64decode(request.headers["x-signature"]),
                       b"synthetic" + request.headers["x-timestamp"].encode() + request.url.raw_path + b"GET")
            if not calls:
                data = {"results": [], "next": "https://example.invalid/?cursor=page2"}
            else:
                assert request.url.params["cursor"] == "page2"
        calls.append(request)
        return httpx.Response(200, json=data, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    row, = read(case, window=window)
    assert row["channel"] == "rest" and row["stage"] == "filled" and not row["public_sample"]
    assert "subject" not in row and token not in str(row)
    if provider != "robinhood":
        assert "trading_commission" in row["metrics"] and "metric_units" not in row
    expected = 2 if provider == "robinhood" else 1
    assert len(calls) == expected
    case["arguments"]["url"] = "https://example.invalid"
    with pytest.raises(ValueError):
        read(case, window=window)
    assert len(calls) == expected


def test_private_history_rejects_repeated_cursor_and_public_feed(monkeypatch):
    import httpx
    from aether_agentic.account_reads import account_plan
    accounts = json.loads((ROOT / "accounts.json").read_text())
    case = account_plan(accounts, "coinbase", "ETH-USD")["coinbase"]
    monkeypatch.setenv("COINBASE_VIEW_JWT", "synthetic")

    async def send(client, request, *, stream):
        return httpx.Response(200, json={"fills": [], "cursor": "same"}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(ValueError, match="cursor"):
        read(case)
    with pytest.raises(ValueError):
        account_plan(accounts, "coinbase", "anything")
    with pytest.raises(ValueError):
        account_plan(accounts, "other", "ETH-USD")
    case["feed"]["public_sample"] = True
    with pytest.raises(ValueError):
        read(case)


def test_fill_units_require_an_explicit_mapping():
    case = json.loads((ROOT / "accounts.json").read_text())["binance"]
    feed = MCPFeed(**case["feed"])
    with pytest.raises(ValueError, match="distinct unit"):
        replace(feed, metric_units={"trading_commission": "USD"})
    with pytest.raises(ValueError, match="fills_only"):
        replace(feed, stage_path="/state", stages={"done": "settled"})
    case["result"][0]["commissionAsset"] = "unexpected"
    with pytest.raises(ValueError, match="unmapped metric unit"):
        feed.map_page(case["result"], tenant_id="t")
    case["result"][0]["commissionAsset"] = "ETH"
    item, = feed.map_page(case["result"], tenant_id="t")
    assert item["metric_units"] == {"trading_commission": "ETH"}


def test_discovery_exposes_only_escaped_paths_and_no_schema_examples():
    async def pages(cursor):
        schema = {"properties": {"fills": {"type": "array", "items": {"properties": {
            "fee/asset": {"type": "string", "default": "private"},
            "trade~id": {"examples": ["private"]},
        }}}}}
        tool = Obj(name="fills", annotations=Obj(readOnlyHint=True), inputSchema={}, outputSchema=schema)
        return Obj(nextCursor=None, tools=[tool])

    async def run():
        return [x async for x in discover(Obj(list_tools=pages))]

    assert asyncio.run(run()) == [{"name": "fills", "fields": [], "required": [],
                                   "output_examples": ["/fills/0/fee~1asset", "/fills/0/trade~0id"]}]


def test_checkpoint_resumes_only_failed_source_and_does_not_store_identity(tmp_path):
    from aether_agentic import sync_windows

    cases = json.loads((ROOT / "fixture.plan.json").read_text())
    first, second = cases
    path = tmp_path / "feeds.db"
    window, = intervals("2026-06-01T00:00:00Z", "2026-06-01T03:00:00Z", 3)
    opts = dict(base=tmp_path, start=window[0], stop=window[1], hours=1, destination=None, tenant="demo")
    calls = []

    async def collect(name, case, window):
        calls.append((name, window[0].hour))
        return len(calls) != 2

    status = asyncio.run(sync_windows(path, cases, collect, **opts))
    assert [(s["state"], s["completed_windows"]) for s in status] == [("retry", 1), ("current", 3)]
    assert calls == [(first, 0), (first, 1), (second, 0), (second, 1), (second, 2)]
    status = asyncio.run(sync_windows(path, cases, collect, **opts))
    assert [s["completed_windows"] for s in status] == [2, 0]
    assert calls[5:] == [(first, 1), (first, 2)]
    assert b"agent-17" not in path.read_bytes() and first.encode() not in path.read_bytes()
    assert not path.stat().st_mode & 0o077
    for changed in ({"tenant": "other"}, {"destination": "https://example.test"}):
        with pytest.raises(ValueError):
            asyncio.run(sync_windows(path, cases, collect, **{**opts, **changed}))
    cases[first]["subjects"]["a"]["id"] = "other"
    with pytest.raises(ValueError, match="does not match"):
        asyncio.run(sync_windows(path, cases, collect, **opts))


def test_checkpoint_rollback_overlap_and_busy_writer(tmp_path):
    import sqlite3
    from datetime import timedelta
    from aether_agentic import sync_windows
    from aether_agentic.feed_workflows import instant

    path = tmp_path / "state"
    start = instant("2026-06-01T00:00:00Z")
    cases = {"feed": {"reader": "account"}}
    opts = dict(base=tmp_path, start=start, stop=start + timedelta(hours=1), hours=1,
                tenant="t", destination="https://api.example.test")
    calls = []

    async def collect(name, case, window):
        calls.append(window)
        if len(calls) == 1:
            with pytest.raises(sqlite3.OperationalError):
                await sync_windows(path, cases, collect, **opts)
            raise asyncio.CancelledError
        return True

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sync_windows(path, cases, collect, **opts))
    asyncio.run(sync_windows(path, cases, collect, **opts))
    assert calls[0] == calls[1] == (start, opts["stop"])
    with pytest.raises(ValueError, match="does not match"):
        asyncio.run(sync_windows(path, cases, collect, **{**opts, "destination": None}))
    frontier = opts["stop"]
    opts["stop"] += timedelta(minutes=1)
    asyncio.run(sync_windows(path, cases, collect, overlap_seconds=120, **opts))
    assert calls[-1] == (frontier - timedelta(seconds=120), opts["stop"])
    with pytest.raises(ValueError):
        asyncio.run(sync_windows(path, cases, collect, overlap_seconds=3600, **opts))
    opts["stop"] += timedelta(hours=101)
    summary, = asyncio.run(sync_windows(path, cases, collect, **opts))
    assert summary["state"] == "backlog" and summary["completed_windows"] == 100


def test_checkpoint_cli_replays_only_unacknowledged_window(tmp_path, monkeypatch, capsys):
    import httpx
    import sys
    monkeypatch.syspath_prepend(str(ROOT))
    import workflow

    case = json.loads((ROOT / "fixture.plan.json").read_text())["openai_agents_sdk"]
    data = case.pop("result")
    row = data["rows"][0]
    data["rows"].append({**row, "run": "new"})
    export = tmp_path / "data.json"
    export.write_text(json.dumps(data))
    case.update(reader="export", file=export.name)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"expenses": case}))
    for key, val in {"AETHER_TENANT": "t", "AETHER_API": "https://example.test", "AETHER_KEY": "demo"}.items():
        monkeypatch.setenv(key, val)
    sent = []

    async def post(self, path, *, json):
        sent.append(json["record_id"])
        return httpx.Response(201, request=httpx.Request("POST", "https://example.test"), json={
            "tenant_id": "wrong" if len(sent) == 2 else "t", "observation_id": "a" * 32,
            "graph_mutations_queued": int(len(sent) != 3),
        })

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(sys, "argv", ["workflow.py", "--plan", str(plan), "--checkpoint", str(tmp_path / "db"),
                                      "--backfill", "2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z", "--send"])
    assert workflow.main() == 1
    assert '"state": "retry"' in capsys.readouterr().err
    assert workflow.main() == 0
    assert '"duplicates": 1' in capsys.readouterr().err
    assert workflow.main() == 0
    assert '"completed_windows": 0' in capsys.readouterr().err
    assert len(sent) == 4 and sent[:2] == sent[2:]


def _export_plan():
    return json.loads((ROOT / "sample.plan.json").read_text())["custom"]


def test_graph_check_reports_coverage_and_overlapping_streams_without_payloads():
    case = _export_plan()
    other = _export_plan()
    other["feed"].update(integration_id="independent", correlation_namespace="shared", correlation_paths=["/execution"])
    results = asyncio.run(feed_workflows.check_graph_plan({"a": case, "b": case, "c": other}, base=ROOT))
    for name in ("a", "b"):
        assert results[name]["state"] == "review" and results[name]["overlapping_identity"]
    assert results["c"] == {"state": "ok", "with_stage": 1, "with_correlation": 1,
                            "records": 1, "public_context": False, "metrics_without_units": 0}
    assert "synthetic" not in str(results) and "0.2" not in str(results)
    case["feed"].pop("metric_units")
    result = asyncio.run(feed_workflows.check_graph_plan({"a": case}, base=ROOT))["a"]
    assert result["state"] == "review" and result["metrics_without_units"] == 1


@pytest.mark.parametrize("count,state", [(0, "empty"), (2, "failed"), (100, "ok"), (101, "failed")])
def test_graph_preview_rejects_duplicate_keys_and_oversized_batches(tmp_path, count, state):
    case = _export_plan()
    data = json.loads((ROOT / case["file"]).read_text())
    row, = data["result"]["fills"]
    data["result"]["fills"] = [dict(row, execution=i if count != 2 else 1) for i in range(count)]
    (tmp_path / case["file"]).write_text(json.dumps(data))
    result = asyncio.run(feed_workflows.check_graph_plan({"custom": case}, base=tmp_path))
    assert result["custom"]["state"] == state
    if state == "failed":
        assert result["custom"]["reason"] == ("record_limit" if count == 101 else "repeated_identity")
        with pytest.raises(ValueError):
            asyncio.run(feed_workflows.graph_preview("custom", case, base=tmp_path))


def test_graph_check_rejects_identity_mapping_before_any_read(monkeypatch):
    case = _export_plan()
    case["feed"]["subject_alias"] = "untrusted"
    monkeypatch.setattr(feed_workflows, "read_export", lambda _: pytest.fail("unexpected read"))
    with pytest.raises(ValueError, match="preassigned"):
        asyncio.run(feed_workflows.check_graph_plan({"first": _export_plan(), "second": case}, base=ROOT))


def test_graph_check_mcp_session_accepts_pages_and_redacts_tool_errors(monkeypatch):
    case = _export_plan()
    case.update(reader="mcp", arguments={"pair": "ETH-USD"})
    case["feed"].update(next_cursor="/next", cursor_arg="after")
    calls = []

    async def listing(cursor):
        return Obj(tools=[Obj(name="read_export", annotations=Obj(readOnlyHint=True))])

    async def call_tool(name, arguments):
        calls.append(arguments)
        data = json.loads((ROOT / case["file"]).read_text())
        if len(calls) > 2:
            raise RuntimeError("private-account")
        data.update(next=None if "after" in arguments else "page2")
        data["result"]["fills"][0]["execution"] = len(calls)
        return Obj(isError=False, structuredContent=data)

    @asynccontextmanager
    async def session(env):
        yield Obj(list_tools=listing, call_tool=call_tool)

    monkeypatch.setattr(feed_workflows, "session_for", session)
    results = asyncio.run(feed_workflows.check_graph_plan({"a": case, "b": case}, base=ROOT))
    assert results["a"]["records"] == 2 and results["b"] == {"state": "failed", "reason": "read_or_mapping"}
    assert calls == [{"pair": "ETH-USD"}, {"pair": "ETH-USD", "after": "page2"}, {"pair": "ETH-USD"}]


def test_discovery_resolves_local_typed_rows_without_following_remote_or_recursive_refs():
    ref = {"$ref": "#/$defs/Fill"}
    schema = {
        "$defs": {"Fill": {"properties": {
            "price": {"anyOf": [{"type": "number"}, {"type": "string"}, {"type": "null"}]},
            "fee": {"$ref": "#/definitions/Fee"},
            "nested": ref, "remote": {"$ref": "https://untrusted.example/row"},
            "missing": {"$ref": "#/$defs/Missing"},
        }}},
        "definitions": {"Fee": {"properties": {"amount": {"type": "string", "default": "private"}}}},
        "properties": {"rows": {"items": ref}, "more": {"oneOf": [ref, {"type": "null"}]}},
    }
    assert feed_workflows._output_pointers(schema) == [
        "/rows/0/price", "/rows/0/fee/amount", "/more/price", "/more/fee/amount",
    ]


def test_measurement_guide_tracks_every_public_reader_and_only_known_metrics():
    guide = json.loads((ROOT / "measurements.json").read_text())
    assert guide["readers"].keys() == PUBLIC_SOURCES.keys()
    known = {}
    for name, (provider, activity, profile, dims) in guide["readers"].items():
        feed = PUBLIC_SOURCES[name].feed
        assert (provider, activity) == (feed.provider, feed.activity)
        assert feed.integration_id == f"{provider}-{activity}-v1"
        assert (feed.server_name, feed.tool_name) == (provider, activity)
        expected = dict(feed.dimensions)
        if feed.instrument_path:
            expected["instrument"] = list(feed.instruments.values())
            if len(expected["instrument"]) == 1:
                expected["instrument"] = expected["instrument"][0]
        if name in {"polymarket", "kalshi", "advisories"}:
            expected["instrument"] = "*"
        assert dims == expected
        known.setdefault(profile, set()).update(feed.metrics)
        for key in feed.metrics:
            unit = guide["profiles"][profile][key]
            if unit is None:
                assert name == "polymarket"
            elif unit.startswith("@"):
                assert dims[unit[1:]] != "*"
    assert known == {k: set(v) for k, v in guide["profiles"].items()}
