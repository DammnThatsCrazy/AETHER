import asyncio
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest

from aether_agentic import MCPFeed, pull_mcp


FEED = MCPFeed(
    provider="new-venue", integration_id="desk-1", server_name="research",
    tool_name="read_pool", category="defi", activity="pool", rows="/data/rows",
    timestamp="/at", id_paths=["/pool", "/at"], metrics={"price": "/pair~1usd/0"},
)
ROW = {"pool": "A", "at": 1700000000123, "pair/usd": ["0.123456789012345678"], "secret": "ignored"}


def page(**overrides):
    return {"data": {"rows": [dict(ROW, **overrides)]}}


class Session:
    def __init__(self, *pages, annotations=Obj(readOnlyHint=True)):
        self.calls = []
        self.pages = iter(pages)
        self.annotations = annotations

    async def list_tools(self, cursor):
        if cursor is None:
            return Obj(tools=[], nextCursor="next")
        assert cursor == "next"
        return Obj(tools=[Obj(name="read_pool", annotations=self.annotations)], nextCursor=None)

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        data = next(self.pages)
        if isinstance(data, str):
            return Obj(isError=False, content=[Obj(type="text", text=data)])
        return Obj(isError=data is None, structuredContent=data)


def pull(session, feed=FEED, **kwargs):
    async def collect():
        return [item async for item in pull_mcp(session, feed, tenant_id="t", arguments={}, **kwargs)]
    return asyncio.run(collect())


def test_nested_json_and_cursor_round_trip():
    one = json.dumps(dict(page(), cursor=1)).replace('"0.123456789012345678"', "0.123456789012345678")
    session = Session(one, dict(page(pool="B"), cursor=None))
    first, second = pull(session, replace(FEED, cursor_arg="after", next_cursor="/cursor"))
    assert session.calls == [("read_pool", {}), ("read_pool", {"after": 1})]
    assert first["metrics"] == {"price": "0.123456789012345678"}
    assert first["observed_at"] == "2023-11-14T22:13:20.123000+00:00"
    assert first["record_id"] != second["record_id"]
    assert first == FEED.map_page(page(), tenant_id="t")[0]
    assert "ignored" not in str(first)


@pytest.mark.parametrize("annotations", [None, Obj(readOnlyHint=False), Obj(readOnlyHint=True, destructiveHint=True)])
def test_deny_unsafe_tools_before_call(annotations):
    session = Session(page(), annotations=annotations)
    with pytest.raises(ValueError):
        pull(session, reviewed_unannotated=annotations is not None)
    assert not session.calls


def test_tool_missing_and_error():
    with pytest.raises(ValueError, match="not found"):
        pull(Session(page()), replace(FEED, tool_name="missing"))
    with pytest.raises(ValueError, match="error"):
        pull(Session(None))
    assert len(pull(Session(page(), annotations=None), reviewed_unannotated=True)) == 1


def test_cursor_limits():
    feed = replace(FEED, cursor_arg="after", next_cursor="/cursor")
    data = dict(page(), cursor="same")
    with pytest.raises(ValueError, match="repeated"):
        pull(Session(data, data), feed)
    with pytest.raises(ValueError, match="limit"):
        pull(Session(data), feed, max_pages=1)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "0x1", 0.123, False, None, {}, "1" * 97])
def test_metric_rejects_inexact_or_unbounded_values(value):
    with pytest.raises(ValueError):
        FEED.map_page(page(**{"pair/usd": [value]}), tenant_id="t")


def test_public_float_is_explicit_and_never_attached_to_a_subject():
    feed = replace(FEED, approximate=True, public_sample=True)
    item, = feed.map_page(page(**{"pair/usd": [1.2]}), tenant_id="t")
    assert item["approximate"] and item["metrics"] == {"price": "1.2"}
    with pytest.raises(ValueError):
        replace(feed, subject_path="/pool")


def test_no_pass_through_subjects_or_symbols():
    feed = replace(FEED, subject_path="/pool", instrument_path="/pool", instruments={"A": "ETH"})
    with pytest.raises(ValueError, match="unmapped subject"):
        pull(Session(page()), feed)
    with pytest.raises(ValueError, match="unmapped instrument"):
        pull(Session(page(pool="B")), feed)
    item, = pull(Session(page()), feed, subjects={"A": {"kind": "agent", "id": "verified"}})
    assert item["subject"]["id"] == "verified"
    assert item["dimensions"]["instrument"] == "ETH"


@pytest.mark.parametrize("data", [page(at="2026-01-01"), page(pool=""), {"data": {"rows": [ROW] * 1001}}, {}])
def test_invalid_records(data):
    with pytest.raises(ValueError):
        FEED.map_page(data, tenant_id="t")


def test_role_only_observations_minimize_aliases_and_require_local_maps():
    feed = replace(FEED, metrics={}, role_paths={"operator": "/pool"},
                   stage_path="/state", stages={"YES": "approved"}, prior_path="/previous")
    aliases = {"A": {"kind": "agent", "id": "known-agent"}}
    row = page(state="YES", previous="sensitive-external-id")
    with pytest.raises(ValueError, match="unmapped prior"):
        feed.map_page(row, tenant_id="t", subjects=aliases)
    item, = feed.map_page(row, tenant_id="t", subjects=aliases, channel="sdk",
                          prior_ids={"sensitive-external-id": "e" * 32})
    assert item["participants"]["operator"]["id"] == "known-agent"
    assert item["channel"] == "sdk" and item["stage"] == "approved"
    assert "sensitive-external-id" not in str(item)
    with pytest.raises(ValueError, match="unmapped stage"):
        feed.map_page(page(state="maybe"), tenant_id="t", subjects=aliases)
    with pytest.raises(ValueError, match="public"):
        replace(feed, public_sample=True)


def test_public_reader_keeps_decimal_and_limits_daily_window(monkeypatch):
    from io import BytesIO
    from aether_agentic import public_feeds

    daily = [{"date": str(1700000000 + i * 86400), "totalCirculating": {"peggedUSD": 10.125}}
             for i in range(9)]
    monkeypatch.setattr(public_feeds, "urlopen", lambda *a, **kw: BytesIO(json.dumps(daily).encode()))
    events = public_feeds.pull_public("stablecoins", tenant_id="x")
    assert len(events) == 7 and events[0]["channel"] == "rest"
    assert events[0]["metrics"]["usd_pegged_circulating"] == "10.125"


def test_watch_collection_reports_partial_and_continues_without_logging_secrets(monkeypatch, capsys):
    from examples.mcp import run

    async def source(args, name, case, tenant, session):
        if name != "empty":
            yield {"observed_at": "2026-01-01T00:00:00+00:00"}
        if name == "broken":
            raise ValueError("provider secret")

    monkeypatch.setattr(run, "records", source)
    status = asyncio.run(run.collect(Obj(send=False, feed=None), {"broken": {}, "ok": {}, "empty": {}}))
    assert status == 1
    output = capsys.readouterr()
    assert "provider secret" not in output.err
    assert [json.loads(line)["status"] for line in output.err.splitlines()] == ["partial", "preview", "empty"]


# tests/sdk/server/financial-feed-parity.test.ts checks the same file against the Node mapper.
PARITY = json.loads((Path(__file__).parents[4] / "tests/fixtures/sdk/financial-feed-parity.json").read_text())


@pytest.mark.parametrize("case", PARITY["cases"], ids=lambda case: case["name"])
def test_mapping_matches_the_node_sdk(case):
    base = PARITY["base"]

    def mapped():
        return MCPFeed(**base["feed"] | case["feed"]).map_page(
            {"rows": [base["row"] | case["row"]]}, tenant_id="test", subjects=base["subjects"], channel="sdk")

    if case["expected"]:
        assert mapped() == [case["expected"]]
    else:
        with pytest.raises(ValueError):
            mapped()


def _refusal(code, **headers):
    from email.message import Message
    from io import BytesIO
    from urllib.error import HTTPError

    message = Message()
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return HTTPError("https://x", code, "refused", message, BytesIO(b""))


@pytest.mark.parametrize(("answers", "waits", "reads"), [
    ([_refusal(429, Retry_After="2"), None], [2.0], 2),
    ([_refusal(503), _refusal(429), None], [1.0, 2.0], 3),
    ([_refusal(429, Retry_After="3600")], [], None),
    ([_refusal(403)], [], None),
    ([_refusal(429, Retry_After="1")] * 3, [1.0, 1.0], None),
])
def test_a_public_reader_waits_out_a_short_limit_and_reports_a_long_one(monkeypatch, answers, waits, reads):
    from io import BytesIO
    from urllib.error import HTTPError

    from aether_agentic import public_feeds

    left, slept = list(answers), []
    page = {"markets": [{"ticker": "KX-1", "updated_time": "2026-01-01T00:00:00Z", "volume_fp": "5.00",
                         "open_interest_fp": "2.00", "last_price_dollars": "0.5"}]}

    def answer(_request, timeout):
        error = left.pop(0)
        if error:
            raise error
        return BytesIO(json.dumps(page).encode())

    monkeypatch.setattr(public_feeds, "urlopen", answer)
    monkeypatch.setattr(public_feeds.time, "sleep", slept.append)
    if reads:
        event, = public_feeds.pull_public("kalshi", tenant_id="x")
        assert event["metrics"]["contracts"] == "5.00" and not left
    else:
        with pytest.raises(HTTPError):
            public_feeds.pull_public("kalshi", tenant_id="x")
    assert slept == waits


def test_only_the_advisory_reader_sends_its_own_token_and_never_after_a_redirect(monkeypatch):
    from io import BytesIO

    from aether_agentic import public_feeds
    from aether_agentic.settings import use_settings

    sent = []
    monkeypatch.setattr(public_feeds, "urlopen", lambda request, timeout: sent.append(request) or BytesIO(
        b'{"markets": []}' if "kalshi" in request.full_url else b"[]"))
    with use_settings({"GITHUB_ADVISORIES_TOKEN": "secret"}):
        public_feeds.pull_public("advisories", tenant_id="x")
        public_feeds.pull_public("kalshi", tenant_id="x")
    with use_settings({}):
        public_feeds.pull_public("advisories", tenant_id="x")
    assert [request.get_header("Authorization") for request in sent] == ["Bearer secret", None, None]
    assert "Authorization" not in sent[0].headers  # the part that a redirect carries on


def test_every_reader_is_in_the_catalog_once():
    from aether_agentic.catalog import reader_catalog
    from aether_agentic.feed_workflows import SNAPSHOT_READERS
    from aether_agentic.public_feeds import PUBLIC_SOURCES

    catalog = reader_catalog()
    names = [item["reader"] for item in catalog]
    assert len(names) == len(set(names)) and names == sorted(names)
    assert {name for name in names if name.startswith("public_snapshot:")} == {
        f"public_snapshot:{name}" for name in PUBLIC_SOURCES}
    access = {item["reader"]: item["access"] for item in catalog}
    assert access["account_history:kraken"] == "credential" and access["account_history:gmx"] == "address"
    assert access["public_stream:bybit_liquidations"] == "public" and SNAPSHOT_READERS
