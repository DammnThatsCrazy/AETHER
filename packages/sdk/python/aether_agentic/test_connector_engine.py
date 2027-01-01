"""Schema-generated connectors, streams, warehouses, snapshots and payment phases."""
import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from aether_agentic import http_reads
from aether_agentic.account_reads import account_plan
from aether_agentic.assets import markets, resolve_asset, resolve_market, resolve_token
from aether_agentic.connector_engine import (
    graphql_operations, graphql_plan, load_document, openapi_operations, openapi_plan, schema_fields,
)
from aether_agentic.feed_workflows import check_graph_plan, graph_preview, read_source
from aether_agentic.graphql_reads import require_query
from aether_agentic.http_reads import RateLimited
from aether_agentic.payment_reads import major_units, payment_plan, stripe_event
from aether_agentic.position_reads import BALANCES, POSITIONS, position_plan
from aether_agentic.sql_reads import compile_query, origin, register_warehouse, window_value
from aether_agentic.stream_reads import STREAMS, StreamGap, capture_stream, follow_stream, stream_plan
from aether_agentic.venue_reads import VENUES

NOW = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
MS = int(NOW.timestamp() * 1000)
SCOPE = {"tenant_id": "t", "subjects": None, "prior_ids": None}


def collect(case, **kwargs):
    async def run():
        return [row async for row in read_source(case, tenant_id="t", **kwargs)]
    return asyncio.run(run())


def serve(monkeypatch, handler):
    """Answer httpx at the transport boundary. Every other line of the reader runs."""
    calls = []

    async def send(client, request, *, stream, **_):
        assert stream and not client.follow_redirects
        calls.append(request)
        answer = handler(request, len(calls))
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, request=request, json=answer)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return calls


OPENAPI = {
    "openapi": "3.1.0", "servers": [{"url": "https://api.example.test/v2"}],
    "components": {
        "securitySchemes": {"key": {"type": "apiKey", "in": "header", "name": "X-Venue-Key"}},
        "schemas": {
            "Money": {"type": "object", "properties": {"value": {"type": "string"}, "currency": {"type": "string"}}},
            "Payment": {"type": "object", "properties": {
                "id": {"type": "string"}, "createdAt": {"type": "string", "format": "date-time"},
                "amount": {"$ref": "#/components/schemas/Money"},
                "status": {"type": "string", "enum": ["authorized", "captured", "refunded"]},
                "parent": {"$ref": "#/components/schemas/Payment"}, "cardNumber": {"type": "string"}}},
        },
    },
    "security": [{"key": []}],
    "paths": {
        "/payments": {
            "get": {"operationId": "listPayments", "parameters": [
                {"name": "cursor", "in": "query", "schema": {"type": "string"}},
                {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 50}},
                {"name": "start_time", "in": "query", "schema": {"type": "string"}},
                {"name": "end_time", "in": "query", "schema": {"type": "string"}},
                {"name": "account", "in": "query", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"content": {"application/json": {"schema": {"type": "object", "properties": {
                    "data": {"type": "array", "items": {"$ref": "#/components/schemas/Payment"}},
                    "next_cursor": {"type": ["string", "null"]}}}}}}}},
            "post": {"operationId": "createPayment", "responses": {}},
        },
    },
}


def test_openapi_draft_reads_through_the_same_pipeline(monkeypatch):
    assert openapi_operations(OPENAPI) == [{"operation": "listPayments", "path": "/payments", "deprecated": False}]
    result = openapi_plan(OPENAPI, "listPayments", provider="acme", env="ACME", category="payment")
    (name, case), = result["plan"].items()
    feed = case["feed"]
    assert name == "list_payments" and feed["rows"] == "/data" and feed["metrics"] == {"amount": "/amount/value"}
    assert feed["stages"] == {"authorized": "authorized", "captured": "captured", "refunded": "refunded"}
    # Two phases of one payment share its ID and stay separate records.
    assert feed["id_paths"] == ["/id", "/status"]
    assert (feed["next_cursor"], feed["cursor_arg"]) == ("/next_cursor", "cursor")
    assert case["arguments"] == {"limit": 50} and case["window_args"] == ["start_time", "end_time"]
    assert case["api_key_header"] == "X-Venue-Key"
    review = result["review"]
    assert "required argument account" in review["confirm"]
    assert "unit of amount: check /amount/currency" in review["confirm"]
    assert review["set"] == {"ACME_URL": "https://api.example.test/v2/payments"}
    # A unit is never inferred from a schema.
    assert "metric_units" not in feed and "cardNumber" not in json.dumps(feed)
    with pytest.raises(ValueError):
        openapi_plan(OPENAPI, "createPayment", provider="acme", env="ACME")

    monkeypatch.setenv("ACME_URL", "https://api.example.test/v2/payments")
    monkeypatch.setenv("ACME_API_KEY", "local-test-secret")
    pages = [{"data": [{"id": "p", "createdAt": NOW.isoformat(), "status": s, "amount": {"value": "1.10"}}
                       for s in part], "next_cursor": token}
             for part, token in ((["authorized", "captured"], "next"), (["refunded"], None))]

    def answer(request, count):
        assert request.method == "GET" and request.headers["x-venue-key"] == "local-test-secret"
        assert request.url.params.get("cursor") == (None if count == 1 else "next")
        return pages[count - 1]

    calls = serve(monkeypatch, answer)
    rows = asyncio.run(graph_preview(name, case, base=None))
    assert [row["stage"] for row in rows] == ["authorized", "captured", "refunded"] and len(calls) == 2
    assert asyncio.run(check_graph_plan({"other": {**case, "reader": "rest"}}, base=None))["other"]["state"] == "failed"


def test_openapi_ambiguity_is_reported_not_guessed():
    def document(schema, **extra):
        return {"openapi": "3.0.0", "paths": {"/x": {"get": {"responses": {"200": {"content": {
            "application/json": {"schema": schema}}}}, **extra}}}}

    row = {"type": "object", "properties": {k: {"type": "string"} for k in ("id", "created_at", "amount")}}
    twice = document({"type": "object", "properties": {k: {"type": "array", "items": row} for k in ("a", "b")}})
    result = openapi_plan(twice, "/x", provider="p", env="P")
    assert result["plan"] is None and result["review"]["candidates"] == ["/a", "/b"]
    result = openapi_plan(document({"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "amount": {"type": "string"}}}}), "/x", provider="p", env="P")
    assert result["plan"] is None and "timestamp: no single matching field" in result["review"]["confirm"]
    chosen = openapi_plan(twice, "/x", provider="p", env="P", choices={"rows": "/b", "metrics": {"paid": "/amount"}})
    assert chosen["plan"]["x"]["feed"]["rows"] == "/b" and chosen["plan"]["x"]["feed"]["metrics"]["paid"] == "/amount"
    for bad in ({"rows": "/c"}, {"rows": "/a", "id": "/other"}, {"unit": "USD"}):
        with pytest.raises(ValueError):
            openapi_plan(twice, "/x", provider="p", env="P", choices=bad)
    paged = openapi_plan(document({"type": "array", "items": row}, parameters=[
        {"name": "page", "in": "query"}, {"name": "per_page", "in": "query"}]), "/x", provider="p", env="P")
    assert paged["plan"]["x"]["page"] == {"arg": "page", "start": 1, "step": 1, "size": 100}
    with pytest.raises(ValueError, match="external"):
        openapi_plan(document({"$ref": "https://attacker.test/x.json"}), "/x", provider="p", env="P")
    with pytest.raises(ValueError):
        openapi_operations({"openapi": "2.9", "paths": {}})


def test_swagger_yaml_and_recursive_schemas(tmp_path):
    path = tmp_path / "api.yaml"
    path.write_text("""
swagger: "2.0"
host: api.example.test
basePath: /v1
definitions:
  Trade: {type: object, properties: {tradeId: {type: string}, time: {type: integer}, price: {type: string},
          quantity: {type: string}, child: {$ref: '#/definitions/Trade'}}}
paths:
  /trades:
    get:
      responses: {200: {schema: {type: array, items: {$ref: '#/definitions/Trade'}}}}
""")
    pytest.importorskip("yaml")
    document = load_document(path)
    result = openapi_plan(document, "/trades", provider="venue", env="VENUE")
    feed = result["plan"]["trades"]["feed"]
    assert feed["rows"] == "" and feed["id_paths"] == ["/tradeId"] and set(feed["metrics"]) == {"price", "quantity"}
    assert result["review"]["set"]["VENUE_URL"] == "https://api.example.test/v1/trades"
    assert len(schema_fields(document, {"$ref": "#/definitions/Trade"})) == 4


def _named(kind, name):
    return {"kind": kind, "name": name, "ofType": None}


def _wrap(kind, inner):
    return {"kind": kind, "name": None, "ofType": inner}


def _introspection():
    def field(name, kind, args=()):
        return {"name": name, "type": kind, "args": [{"name": a, "type": t} for a, t in args]}

    string, integer = _named("SCALAR", "String"), _named("SCALAR", "Int")
    return {"data": {"__schema": {"queryType": {"name": "Query"}, "types": [
        {"kind": "OBJECT", "name": "Query", "fields": [
            field("transfers", _named("OBJECT", "Transfers"), [("first", integer), ("after", string),
                                                              ("wallet", _wrap("NON_NULL", string))]),
            field("swaps", _wrap("LIST", _named("OBJECT", "Transfer")), [("first", integer), ("skip", integer)]),
            field("version", string)]},
        {"kind": "OBJECT", "name": "Transfers", "fields": [
            field("nodes", _wrap("LIST", _named("OBJECT", "Transfer"))),
            field("edges", _wrap("LIST", _named("OBJECT", "Edge"))), field("pageInfo", _named("OBJECT", "PageInfo"))]},
        {"kind": "OBJECT", "name": "Edge", "fields": [field("node", _named("OBJECT", "Transfer"))]},
        {"kind": "OBJECT", "name": "PageInfo", "fields": [
            field("hasNextPage", _named("SCALAR", "Boolean")), field("endCursor", string)]},
        {"kind": "OBJECT", "name": "Transfer", "fields": [
            field("id", _wrap("NON_NULL", _named("SCALAR", "ID"))), field("timestamp", integer), field("amount", string),
            field("apiKey", string), field("filtered", string, [("by", _wrap("NON_NULL", string))]),
            field("parent", _named("OBJECT", "Transfer"))]},
    ]}}}


def test_graphql_plan_generates_one_bounded_query(monkeypatch):
    schema = _introspection()
    assert [o["operation"] for o in graphql_operations(schema)] == ["transfers", "swaps", "version"]
    result = graphql_plan(schema, "transfers", provider="indexer", env="INDEXER", category="blockchain")
    case = result["plan"]["transfers"]
    assert case["query"] == ("query AetherRead($first: Int, $after: String, $wallet: String!) { transfers(first: $first, "
                             "after: $after, wallet: $wallet) { nodes { id timestamp amount } "
                             "pageInfo { hasNextPage endCursor } } }")
    assert "required argument wallet: String!" in result["review"]["confirm"]
    assert "apiKey" not in case["query"] and require_query(case["query"])
    swaps = graphql_plan(schema, "swaps", provider="indexer", env="INDEXER")["plan"]["swaps"]
    assert swaps["page"]["arg"] == "skip" and swaps["feed"]["rows"] == "/data/swaps"
    with pytest.raises(ValueError):
        graphql_plan(schema, "version", provider="indexer", env="INDEXER")

    monkeypatch.setenv("INDEXER_URL", "https://indexer.example.test/graphql")
    case["arguments"]["wallet"] = "w"

    def answer(request, count):
        body = json.loads(request.content)
        assert request.method == "POST" and body["variables"].get("after") == (None if count == 1 else "c1")
        return {"data": {"transfers": {"nodes": [{"id": str(count), "timestamp": MS // 1000, "amount": "5"}],
                                       "pageInfo": {"hasNextPage": count == 1, "endCursor": f"c{count}"}}}}

    calls = serve(monkeypatch, answer)
    assert len(collect(case)) == 2 and len(calls) == 2
    # Partial data with errors is an incomplete read.
    serve(monkeypatch, lambda *_: {"data": {"transfers": {"nodes": []}}, "errors": [{"message": "x"}]})
    with pytest.raises(ValueError, match="incomplete"):
        collect(case)


@pytest.mark.parametrize("text", [
    "mutation { pay }", "subscription { s }", "query A { a } mutation B { pay }", "{ a } { b }", "query A { a",
    "fragment F on T { a }", "query A { a } }", "#query\nmutation { pay }", 'query A { a(x: "}") } mutation { b }', "",
])
def test_graphql_rejects_everything_but_one_query(text):
    with pytest.raises(ValueError):
        require_query(text)


def test_graphql_accepts_strings_comments_and_fragments():
    assert require_query('query A($x: S = "}") { a(y: "mutation {") { ...F } } # }\nfragment F on T { b }')


def test_page_arguments_detect_an_ignored_page(monkeypatch):
    monkeypatch.setenv("P_URL", "https://api.example.test/x")
    feed = dict(provider="p", integration_id="p-v1", server_name="rest", tool_name="x", category="other", activity="a",
                rows="", id_paths=["/id"], timestamp="/at", metrics={"amount": "/amount"})
    case = {"reader": "rest", "env": "P", "arguments": {}, "feed": feed,
            "page": {"arg": "offset", "start": 0, "step": 2, "size": 2}}

    def page(*ids):
        return [{"id": i, "at": NOW.isoformat(), "amount": "1"} for i in ids]

    serve(monkeypatch, lambda request, n: page("a", "b") if request.url.params["offset"] == "0" else page("c"))
    assert len(collect(case)) == 3
    serve(monkeypatch, lambda *_: page("a", "b"))
    with pytest.raises(ValueError, match="repeated"):
        collect(case)
    for bad in ({"arg": "offset", "start": 0, "step": 7, "size": 2}, {"arg": "offset"}, []):
        with pytest.raises(ValueError):
            collect({**case, "page": bad})
    for header in ("Host", "Authorization", "bad header"):
        monkeypatch.setenv("P_API_KEY", "k")
        with pytest.raises(ValueError):
            collect({**case, "api_key_header": header})


def test_rate_limits_wait_once_and_stop_when_asked(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(http_reads.asyncio, "sleep", sleep)

    async def read(handler):
        calls = serve(monkeypatch, handler)
        async with httpx.AsyncClient(follow_redirects=False) as client:
            return await http_reads.read_json(client, lambda: httpx.Request("GET", "https://x.test")), len(calls)

    def limited(request, code=429, **headers):
        return httpx.Response(code, request=request, headers=headers)

    assert asyncio.run(read(lambda r, n: limited(r, **{"retry-after": "2"}) if n == 1 else {"ok": 1})) == ({"ok": 1}, 2)
    assert waits == [2.0]
    with pytest.raises(RateLimited) as error:
        asyncio.run(read(lambda r, n: limited(r, **{"retry-after": "600"})))
    assert error.value.retry_after == 600 and len(waits) == 1
    with pytest.raises(RateLimited):
        asyncio.run(read(lambda r, n: limited(r, 418)))
    assert len(waits) == 1
    with pytest.raises(RateLimited):
        asyncio.run(read(lambda r, n: limited(r, 503)))
    assert waits[1:] == [1.0, 2.0]
    with pytest.raises(httpx.HTTPStatusError, match="Redirect"):
        asyncio.run(read(lambda r, n: limited(r, 302, location="https://other.test")))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(read(lambda r, n: limited(r, 401)))


# --- Streams ---------------------------------------------------------------------------------

class Socket:
    def __init__(self, messages, error=None):
        self.messages, self.sent, self.error = list(messages), [], error

    async def send(self, text):
        self.sent.append(json.loads(text))

    async def recv(self):
        if self.messages:
            return json.dumps(self.messages.pop(0))
        if self.error:
            raise self.error
        await asyncio.sleep(3600)


def connector(*sockets):
    queue = list(sockets)

    @asynccontextmanager
    async def connect(url, headers):
        yield queue.pop(0)
    return connect


def trade(venue, n, price=1.5):
    return {
        "coinbase": {"type": "match", "product_id": "BTC-USD", "trade_id": n, "time": NOW.isoformat(), "size": "1",
                     "price": str(price)},
        "kraken": {"channel": "trade", "type": "update", "data": [
            {"symbol": "BTC/USD", "trade_id": n, "timestamp": NOW.isoformat(), "qty": 0.10, "price": price}]},
        "hyperliquid": {"channel": "trades", "data": [
            {"coin": "BTC", "tid": n, "time": MS, "sz": "1", "px": str(price), "users": ["0xmaker", "0xtaker"]}]},
        "bybit_liquidations": {"topic": "allLiquidation.BTCUSDT", "type": "snapshot", "ts": MS, "data": [
            {"T": MS + n, "s": "BTCUSDT", "S": "Buy", "v": "0.003", "p": str(price)}]},
    }[venue]


SYMBOLS = {"coinbase": "BTC-USD", "kraken": "BTC/USD", "hyperliquid": "BTC", "bybit_liquidations": "BTCUSDT"}


@pytest.mark.parametrize("venue", list(STREAMS))
def test_public_stream_capture(venue):
    case = {**stream_plan(venue, SYMBOLS[venue])[f"{venue}_stream"], "seconds": 1, "max_records": 2}
    socket = Socket([{"type": "subscriptions"}, trade(venue, 1), trade(venue, 1), trade(venue, 2), trade(venue, 3)])
    rows = asyncio.run(capture_stream(case, SCOPE, connect=connector(socket)))
    assert len(rows) == 2 and all(row["public_sample"] and row["channel"] == "sdk" for row in rows)
    price = "bankruptcy_price" if venue == "bybit_liquidations" else "price"
    assert rows[0]["metrics"][price] == "1.5" and "0xmaker" not in str(rows)
    assert len(socket.sent) == 1 and "subscribe" in json.dumps(socket.sent[0])
    with pytest.raises(ValueError):
        asyncio.run(capture_stream({**case, "feed": {**case["feed"], "provider": "other"}}, SCOPE))
    with pytest.raises(ValueError):
        stream_plan(venue, "UNKNOWN")


def test_stream_gaps_disconnects_and_conflicts_fail_a_sample():
    case = {**stream_plan("coinbase", "BTC-USD")["coinbase_stream"], "seconds": 1}

    def capture(*messages, error=None):
        return asyncio.run(capture_stream(case, SCOPE, connect=connector(Socket(messages, error))))

    with pytest.raises(StreamGap):
        capture(trade("coinbase", 1), trade("coinbase", 3))
    with pytest.raises(ConnectionResetError):
        capture(trade("coinbase", 1), error=ConnectionResetError())
    with pytest.raises(ValueError, match="changed"):
        capture(trade("coinbase", 1), trade("coinbase", 1, price=9))
    with pytest.raises(ValueError, match="failed"):
        capture({"type": "error", "message": "nope"})
    assert capture() == []


def test_stream_follower_reconnects_and_reports_gaps():
    case = {**stream_plan("coinbase", "BTC-USD")["coinbase_stream"], "max_records": 1}
    events, waits = [], []

    async def sleep(seconds):
        waits.append(seconds)

    async def run():
        first = Socket([trade("coinbase", 1), trade("coinbase", 2)], OSError())
        second = Socket([trade("coinbase", 2), trade("coinbase", 5)], OSError())
        batches = []
        async for batch in follow_stream(case, SCOPE, on_event=events.append, sleep=sleep, max_reconnects=1,
                                         connect=connector(first, second, *[Socket([], OSError()) for _ in range(3)])):
            batches += batch
        return batches

    with pytest.raises(ValueError, match="unavailable"):
        asyncio.run(run())
    assert {"event": "sequence_gap", "missing": 2} in events and waits
    assert [e["attempt"] for e in events if e["event"] == "disconnected"] == [1, 1, 2]


def test_private_stream_keeps_login_out_of_the_plan(monkeypatch):
    feed = dict(provider="p", integration_id="p-v1", server_name="stream", tool_name="fills", category="exchange",
                activity="fill", rows="/data", id_paths=["/id"], timestamp="/at", metrics={"quantity": "/q"})
    case = {"reader": "stream", "env": "P", "subscribe": {"op": "subscribe", "args": ["fills"]}, "seconds": 1,
            "match": {"/channel": ["fills"]}, "feed": feed, "max_records": 1}
    monkeypatch.setenv("P_URL", "wss://stream.example.test/ws")
    monkeypatch.setenv("P_LOGIN", json.dumps({"op": "login", "args": ["local-test-secret"]}))
    socket = Socket([{"channel": "fills", "data": [{"id": "1", "at": NOW.isoformat(), "q": "2"}]}])
    row, = asyncio.run(capture_stream(case, SCOPE, connect=connector(socket)))
    assert [m["op"] for m in socket.sent] == ["login", "subscribe"] and "local-test-secret" not in str(row)
    for subscribe in ({"op": "order.place"}, {"op": "subscribe", "api_key": "x"}, {"args": []}, [], {"op": 4},
                      {"op": "subscribe", "method": "trade"}):
        with pytest.raises(ValueError):
            asyncio.run(capture_stream({**case, "subscribe": subscribe}, SCOPE))
    monkeypatch.setenv("P_URL", "ws://stream.example.test/ws")
    with pytest.raises(ValueError):
        asyncio.run(capture_stream(case, SCOPE))


def test_stream_over_a_real_socket(monkeypatch):
    server = pytest.importorskip("websockets.asyncio.server")
    from websockets.asyncio.client import connect

    async def handler(socket):
        assert json.loads(await socket.recv())["channels"] == ["matches"]
        for n in (1, 2, 3):
            await socket.send(json.dumps(trade("coinbase", n)))
        await socket.wait_closed()

    async def run():
        async with server.serve(handler, "127.0.0.1", 0) as running:
            port = running.sockets[0].getsockname()[1]
            case = {**stream_plan("coinbase", "BTC-USD")["coinbase_stream"], "seconds": 5, "max_records": 3}
            return await capture_stream(case, SCOPE, connect=lambda *_: connect(f"ws://127.0.0.1:{port}", proxy=None))

    assert len(asyncio.run(run())) == 3


# --- SQL -------------------------------------------------------------------------------------

SQL_FEED = dict(provider="warehouse", integration_id="ledger-v1", server_name="sql", tool_name="ledger",
                category="payment", activity="transfer", rows="", id_paths=["/id"], timestamp="/at",
                metrics={"amount": "/amount"}, metric_units={"amount": "USD"})


def _ledger(path, *rows):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE ledger (id TEXT, at TEXT, amount)")
        db.executemany("INSERT INTO ledger VALUES (?,?,?)", rows)


def test_sqlite_warehouse_window_and_exact_amounts(tmp_path, monkeypatch):
    path = tmp_path / "ledger.db"
    _ledger(path, ("a", NOW.isoformat(), "0.100000000000000001"), ("b", (NOW - timedelta(days=9)).isoformat(), "2"))
    monkeypatch.setenv("LEDGER_DSN", f"sqlite://{path}")
    query = "SELECT id, at, amount FROM ledger WHERE at >= :start AND at < :end ORDER BY at"
    case = {"reader": "sql", "env": "LEDGER", "query": query, "feed": SQL_FEED}
    window = (NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    row, = collect(case, window=window)
    assert row["metrics"] == {"amount": "0.100000000000000001"} and row["channel"] == "import"
    # A window that the query ignores could truncate silently.
    with pytest.raises(ValueError, match="bind"):
        collect({**case, "query": "SELECT id, at, amount FROM ledger"}, window=window)
    with pytest.raises(sqlite3.DatabaseError):
        collect({**case, "query": "SELECT load_extension('x') AS id, at, amount FROM pragma_database_list, ledger"})
    _ledger(tmp_path / "float.db", ("a", NOW.isoformat(), 0.1))
    monkeypatch.setenv("LEDGER_DSN", f"sqlite://{tmp_path / 'float.db'}")
    with pytest.raises(ValueError, match="decimal"):
        collect({**case, "query": "SELECT * FROM ledger"})


@pytest.mark.parametrize("query", [
    "DELETE FROM x", "SELECT 1; DROP TABLE x", "WITH a AS (DELETE FROM x RETURNING *) SELECT * FROM a",
    "SELECT * INTO y FROM x", "SELECT $$;$$", r"SELECT E'\''; DROP TABLE x --'", "SELECT 'open", "SELECT :other",
    "/*! DELETE */ SELECT 1", "", "EXPLAIN SELECT 1", "SELECT * FROM x FOR UPDATE",
])
def test_sql_text_boundary(query):
    with pytest.raises(ValueError):
        compile_query(query, "pyformat", set())


def test_sql_parameters_compile_for_each_driver():
    query = "SELECT a::text, ':start' FROM t -- :start\nWHERE a LIKE 'x%' AND at >= :start;"
    assert "a::text, ':start'" in compile_query(query, "named", {"start"})
    assert "'x%%' AND at >= %(start)s" in compile_query(query, "pyformat", {"start"})
    assert compile_query(query, "dollar", {"start"}).endswith("at >= $start")


def test_registered_warehouse_and_origin_hide_credentials(monkeypatch):
    monkeypatch.setenv("PG_DSN", "postgresql://user:local-test-secret@db.example.test:5432/ledger")
    assert origin("PG") == "postgresql://db.example.test:5432/ledger"
    monkeypatch.setenv("BAD_DSN", "mysql://x")
    case = {"reader": "sql", "env": "BAD", "query": "SELECT 1 AS id", "feed": SQL_FEED}
    with pytest.raises(ValueError, match="register"):
        collect(case)

    def connect():
        db = sqlite3.connect(":memory:")
        db.execute(f"CREATE TABLE ledger AS SELECT 'z' AS id, '{NOW.isoformat()}' AS at, '3' AS amount")
        return db

    register_warehouse("SNOW", connect)
    assert collect({**case, "env": "SNOW", "query": "SELECT * FROM ledger"})[0]["metrics"] == {"amount": "3"}


def test_duckdb_is_read_only_without_external_files(tmp_path, monkeypatch):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "w.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute("CREATE TABLE ledger (id TEXT, ts TIMESTAMPTZ, amount DECIMAL(38,18))")
        db.execute("INSERT INTO ledger VALUES ('a', ?, '0.000000000000000001')", [NOW])
    monkeypatch.setenv("D_DSN", f"duckdb://{path}")
    case = {"reader": "sql", "env": "D", "query": "SELECT * FROM ledger WHERE ts >= :start AND ts < :end",
            "feed": {**SQL_FEED, "timestamp": "/ts"}}
    row, = collect(case, window=(NOW, NOW + timedelta(hours=1)))
    assert row["metrics"]["amount"] in {"0.000000000000000001", "1E-18"}
    with pytest.raises(duckdb.Error):
        collect({**case, "query": "SELECT * FROM read_text('/etc/hostname')"})


def test_duckdb_queries_stop_at_the_limit(tmp_path, monkeypatch):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "w.duckdb"
    duckdb.connect(str(path)).close()
    monkeypatch.setenv("D_DSN", f"duckdb://{path}")
    monkeypatch.setattr("aether_agentic.sql_reads.TIMEOUT_SECONDS", 0.3)
    with pytest.raises(duckdb.InterruptException):
        collect({"reader": "sql", "env": "D", "feed": SQL_FEED,
                 "query": "SELECT count(*) AS id FROM range(10000000) a, range(10000000) b WHERE a.range * b.range = 7"})


def test_window_ends_round_up_so_no_record_falls_between(monkeypatch):
    stop = NOW + timedelta(microseconds=700_100)
    whole = int(NOW.timestamp())
    assert (window_value(stop, "unix"), window_value(stop, "unix", end=True)) == (whole, whole + 1)
    assert (window_value(stop, "unix_ms"), window_value(stop, "unix_ms", end=True)) == (MS + 700, MS + 701)
    assert window_value(NOW, "unix", end=True) == whole and window_value(NOW, "unix_ms", end=True) == MS
    _accounts(monkeypatch)
    calls = serve(monkeypatch, lambda *_: [])
    collect(account_plan({}, "gateio", "BTC_USDT")["gateio"], window=(NOW - timedelta(minutes=1), stop))
    assert calls[0].url.params["to"] == str(whole + 1)
    monkeypatch.setenv("A_URL", "https://api.example.test/v1")
    feed = {**SQL_FEED, "timestamp": "/at"}
    row = {"id": "x", "at": (NOW + timedelta(microseconds=400_000)).isoformat(), "amount": "1", "status": "paid"}
    calls = serve(monkeypatch, lambda *_: [row, {**row, "id": "late", "at": (NOW + timedelta(seconds=0.9)).isoformat()}])
    case = {"reader": "rest", "env": "A", "feed": feed, "window_args": ["from", "to"], "window_format": "unix"}
    assert len(collect(case, window=(NOW - timedelta(minutes=1), stop))) == 1
    assert calls[0].url.params["to"] == str(whole + 1)


# --- Assets, snapshots, venues and payments ----------------------------------------------------

def test_asset_resolution_never_merges_forms():
    usdc = resolve_token(8453, "0x833589FCD6EDB6E08F4C7C32D4F71B54BDA02913")
    assert usdc["asset"] == "USDC" and usdc["caip19"].startswith("eip155:8453/erc20:0x8335")
    assert resolve_token(137, "0x2791bca1f2de4661ed88a30c99a7a9449aa84174")["asset"] == "USDC.e"
    assert resolve_token(1, "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2")["asset"] == "WETH"
    assert resolve_token(1, "0x" + "1" * 40) is None
    assert resolve_asset("kraken", "XXBT") == "BTC" and resolve_asset("kraken", "ETH.S") is None
    assert resolve_asset("binance", "XXBT") is None
    assert resolve_market("bybit", "SOLUSDT", "perp")["instrument"] == "SOL-USDT-PERP"
    assert resolve_market("bybit", "SOLUSDT")["instrument"] == "SOL-USDT"
    assert resolve_market("okx", "SCAM-USDT") is None and markets("unknown", "spot") == {}


def _accounts(monkeypatch):
    for venue in ("BINANCE", "BYBIT", "OKX", "ALPACA", "KRAKEN", "GEMINI", "BITGET", "KUCOIN", "GATEIO"):
        for suffix in ("API_KEY", "API_SECRET"):
            monkeypatch.setenv(f"{venue}_{suffix}", "bG9jYWwtdGVzdC1zZWNyZXQ=")
        monkeypatch.setenv(f"{venue}_PASSPHRASE", "local-test-phrase")
    monkeypatch.setenv("COINBASE_VIEW_JWT", "local-test-jwt")
    monkeypatch.setenv("DERIBIT_CLIENT_ID", "id")
    monkeypatch.setenv("DERIBIT_CLIENT_SECRET", "local-test-secret")
    monkeypatch.setenv("HYPERLIQUID_USER", "0x" + "1" * 40)
    monkeypatch.setenv("DYDX_ADDRESS", "dydx1" + "q" * 38)
    monkeypatch.setenv("LIGHTER_ACCOUNT", "11")


POSITION_PAGES = {
    "hyperliquid": ({"assetPositions": [{"position": {
        "coin": "ETH", "szi": "-2", "entryPx": "100", "liquidationPx": None, "positionValue": "220", "marginUsed": "22",
        "unrealizedPnl": "-20", "leverage": {"type": "cross", "value": 10}}}],
        "marginSummary": {"accountValue": "50", "totalMarginUsed": "22"}, "crossMaintenanceMarginUsed": "11",
        "time": MS}, "ETH-PERP", "ETH"),
    "binance": ([{"symbol": "ETHUSDT", "positionAmt": "-2", "entryPrice": "100", "markPrice": "110",
                  "liquidationPrice": "150", "notional": "-220", "initialMargin": "22", "maintMargin": "11",
                  "unRealizedProfit": "-20"}], "ETH-USDT-PERP", "ETH"),
    "bybit": ({"retCode": 0, "result": {"category": "linear", "nextPageCursor": "", "list": [
        {"symbol": "ETHUSDT", "side": "Sell", "size": "2", "avgPrice": "100", "markPrice": "110", "liqPrice": "150",
         "positionValue": "220", "positionIM": "22", "positionMM": "11", "unrealisedPnl": "-20", "leverage": "10"}]}},
        "ETH-USDT-PERP", "ETH"),
    "okx": ({"code": "0", "data": [
        {"instType": "SWAP", "instId": "ETH-USDT-SWAP", "posSide": "short", "pos": "2", "avgPx": "100", "markPx": "110",
         "liqPx": "", "lever": "10", "upl": "-20", "imr": "22", "mmr": "11"}]}, "ETH-USDT-PERP", "contracts"),
    "deribit": ({"result": [
        {"instrument_name": "ETH_USDC-PERPETUAL", "size": -221, "size_currency": -2, "direction": "sell", "average_price": 100, "mark_price": 110.5,
         "estimated_liquidation_price": None, "floating_profit_loss": -20, "initial_margin": 22,
         "maintenance_margin": 11, "leverage": 10}]}, "ETH-USDC-PERP", "ETH"),
    "dydx": ({"subaccounts": [{"subaccountNumber": 0, "equity": "50", "openPerpetualPositions": {"ETH-USD": {
        "market": "ETH-USD", "status": "OPEN", "size": "-2", "entryPrice": "100", "unrealizedPnl": "-20"}}}]},
        "ETH-PERP", "ETH"),
    "alpaca": ([{"symbol": "AAPL", "side": "short", "qty": "2", "avg_entry_price": "100", "current_price": "110",
                 "market_value": "-220", "unrealized_pl": "-20"}], "AAPL", "shares"),
    "lighter": ({"code": 200, "accounts": [{"positions": [
        {"symbol": "ETH", "sign": -1, "position": "2", "avg_entry_price": "100", "position_value": "220",
         "unrealized_pnl": "-20", "liquidation_price": "0"}], "total_asset_value": "50",
        "cross_maintenance_margin_requirement": "11"}]}, "ETH-PERP", "ETH"),
}


@pytest.mark.parametrize("provider", POSITIONS)
def test_position_snapshots(monkeypatch, provider):
    _accounts(monkeypatch)
    data, instrument, unit = POSITION_PAGES[provider]
    empty = {"retCode": 0, "result": {"category": "linear", "nextPageCursor": "", "list": []}}
    calls = serve(monkeypatch, lambda _, count: empty if provider == "bybit" and count > 1 else data)
    case = position_plan(provider, "positions")[f"{provider}_positions"]
    rows = asyncio.run(graph_preview("p", case, base=None))
    position, summary = rows
    assert position["dimensions"]["instrument"] == instrument and position["metrics"]["quantity"] == "-2"
    assert position["metric_units"]["quantity"] == unit and position["metrics"]["entry_price"] == "100"
    assert summary["metrics"]["open_positions"] == "1" and summary["metrics"]["unlisted_positions"] == "0"
    if provider in {"hyperliquid", "okx", "deribit", "dydx", "alpaca", "lighter"}:
        # No venue value means unknown. It must not become a liquidation price of zero.
        assert "liquidation_price" not in position["metrics"]
    assert "local-test" not in str(rows) and "1" * 40 not in str(rows)
    assert len(calls) == (3 if provider == "bybit" else 1)
    with pytest.raises(ValueError, match="backfilled"):
        collect(case, window=(NOW, NOW + timedelta(hours=1)))


def test_snapshots_cover_every_settlement_and_subaccount(monkeypatch):
    _accounts(monkeypatch)
    held = POSITION_PAGES["bybit"][0]["result"]["list"][0]
    symbols = {("linear", "USDT"): "ETHUSDT", ("linear", "USDC"): "ETHPERP", ("inverse", None): "ETHUSD"}

    def bybit(request, _):
        q = request.url.params
        symbol = symbols[q["category"], q.get("settleCoin")]
        page = {"category": q["category"], "nextPageCursor": "", "list": [{**held, "symbol": symbol}]}
        return {"retCode": 0, "result": page}

    def summary(provider):
        return collect(position_plan(provider, "positions")[f"{provider}_positions"])[-1]["metrics"]

    serve(monkeypatch, bybit)
    assert summary("bybit") == {"open_positions": "3", "unlisted_positions": "2"}
    deribit = POSITION_PAGES["deribit"][0]["result"]
    calls = serve(monkeypatch, lambda *_: {"result": [*deribit, {"instrument_name": "BTC-PERPETUAL", "size": 10}]})
    assert summary("deribit") == {"open_positions": "2", "unlisted_positions": "1"}
    assert dict(calls[0].url.params) == {"currency": "any"}
    main, = POSITION_PAGES["dydx"][0]["subaccounts"]
    btc = {"market": "BTC-USD", "status": "OPEN", "size": "1", "entryPrice": "9", "unrealizedPnl": "0"}
    serve(monkeypatch, lambda *_: {"subaccounts": [main, {"subaccountNumber": 1, "equity": "0.5",
                                                                  "openPerpetualPositions": {"BTC-USD": btc}}]})
    assert summary("dydx") == {"open_positions": "2", "unlisted_positions": "0", "account_value": "50.5"}
    serve(monkeypatch, lambda *_: {"subaccounts": [main, {**main, "subaccountNumber": 128, "equity": "7"}]})
    with pytest.raises(ValueError, match="DYDX_SUBACCOUNT"):
        summary("dydx")
    monkeypatch.setenv("DYDX_SUBACCOUNT", "128")
    assert summary("dydx") == {"open_positions": "1", "unlisted_positions": "0", "account_value": "7"}
    monkeypatch.setenv("DYDX_SUBACCOUNT", "9")
    with pytest.raises(ValueError, match="no such subaccount"):
        summary("dydx")


def test_deribit_position_needs_its_coin_quantity(monkeypatch):
    _accounts(monkeypatch)
    row = {k: v for k, v in POSITION_PAGES["deribit"][0]["result"][0].items() if k != "size_currency"}
    serve(monkeypatch, lambda *_: {"result": [row]})
    with pytest.raises(KeyError):
        collect(position_plan("deribit", "positions")["deribit_positions"])


def test_unlisted_and_closed_positions_are_counted(monkeypatch):
    _accounts(monkeypatch)
    row = POSITION_PAGES["binance"][0][0]
    serve(monkeypatch, lambda *_: [{**row, "symbol": "NEWCOINUSDT"}, {**row, "symbol": "BTCUSDT", "positionAmt": "0"}])
    summary, = collect(position_plan("binance", "positions")["binance_positions"])
    assert summary["metrics"] == {"open_positions": "1", "unlisted_positions": "1"}
    serve(monkeypatch, lambda *_: [row, row])
    with pytest.raises(ValueError, match="hedged"):
        collect(position_plan("binance", "positions")["binance_positions"])


BALANCE_PAGES = {
    "coinbase": {"accounts": [{"currency": "BTC", "available_balance": {"value": "1.5"}, "hold": {"value": "0.5"}}],
                 "has_next": False, "cursor": ""},
    "kraken": {"error": [], "result": {"XXBT": {"balance": "2", "hold_trade": "0.5"}, "ZUSD": {"balance": "0"}}},
    "binance": {"balances": [{"asset": "BTC", "free": "1.5", "locked": "0.5"}, {"asset": "DUST", "free": "1", "locked": "0"}]},
    "bybit": {"retCode": 0, "result": {"list": [{"coin": [{"coin": "BTC", "walletBalance": "2", "locked": ""}]}]}},
    "okx": {"code": "0", "data": [{"details": [{"ccy": "BTC", "cashBal": "2", "availBal": "1.5", "frozenBal": "0.5"}]}]},
    "alpaca": {"currency": "USD", "cash": "2"},
}


@pytest.mark.parametrize("provider", BALANCES)
def test_balance_snapshots(monkeypatch, provider):
    _accounts(monkeypatch)
    serve(monkeypatch, lambda *_: BALANCE_PAGES[provider])
    rows = collect(position_plan(provider, "balances")[f"{provider}_balances"])
    asset = "USD" if provider == "alpaca" else "BTC"
    held = rows[0]
    assert held["dimensions"]["instrument"] == asset and held["metric_units"]["balance"] == asset
    assert held["metrics"]["balance"] in {"2", "2.0"}
    assert rows[-1]["metrics"] == {"listed_assets": "1", "unlisted_assets": "1" if provider == "binance" else "0"}
    with pytest.raises(ValueError):
        position_plan("robinhood", "balances")


NEW_VENUES = {
    "gemini": ("BTCUSD", "api.gemini.com", [
        dict(tid=9, timestampms=MS, amount="1.1", price="42", type="Buy", fee_amount="0.5", fee_currency="USD")], "USD"),
    "bitget": ("BTCUSDT", "api.bitget.com", dict(code="00000", data=[
        dict(tradeId="9", symbol="BTCUSDT", cTime=str(MS), size="1.1", priceAvg="42", side="buy",
             feeDetail=dict(feeCoin="USDT", totalFee="-0.5"))]), "USDT"),
    "kucoin": ("BTC-USDT", "api.kucoin.com", dict(code="200000", data=dict(lastId=9, items=[
        dict(tradeId=9, symbol="BTC-USDT", createdAt=MS, size="1.1", price="42", side="buy", fee="0.5",
             feeCurrency="USDT")])), "USDT"),
    "gateio": ("BTC_USDT", "api.gateio.ws", [
        dict(id="9", currency_pair="BTC_USDT", create_time_ms=f"{MS}.123", amount="1.1", price="42", side="buy",
             fee="0.5", fee_currency="BTC")], "BTC"),
    "deribit": ("BTC_USDC-PERPETUAL", "www.deribit.com", dict(result=dict(has_more=False, trades=[
        dict(trade_id="9", instrument_name="BTC_USDC-PERPETUAL", timestamp=MS, amount=1.1, price=42, direction="buy",
             fee=0.5, fee_currency="USDC", state="filled")])), "USDC"),
    "dydx": ("BTC-USD", "indexer.dydx.trade", dict(fills=[
        dict(id="9", market="BTC-USD", marketType="PERPETUAL", createdAt=NOW.isoformat().replace("+00:00", "Z"),
             size="1.1", price="42", side="BUY", fee="0.5")]), "USDC"),
}


SUBACCOUNTS = {"subaccounts": [{"subaccountNumber": 0}]}


@pytest.mark.parametrize("venue", NEW_VENUES)
def test_additional_venue_fills(monkeypatch, venue):
    _accounts(monkeypatch)
    symbol, host, data, fee = NEW_VENUES[venue]
    calls = serve(monkeypatch, lambda request, _: SUBACCOUNTS if "/addresses/" in request.url.path else data)
    case = account_plan({}, venue, symbol)[venue]
    row, = asyncio.run(graph_preview(venue, case, base=None))
    assert calls[0].url.host == host and row["stage"] == "filled"
    assert row["metrics"] | {"side_sign": "1"} == {"quantity": "1.1", "price": "42", "side_sign": "1",
                                                   "trading_commission": "0.5"}
    assert row["metric_units"]["trading_commission"] == fee
    assert row["category"] == ("perpetuals" if venue in {"deribit", "dydx"} else "exchange")
    assert "local-test" not in str(row) and "qqqq" not in str(row)


def test_dydx_pages_until_it_crosses_the_window(monkeypatch):
    _accounts(monkeypatch)
    _, _, data, _ = NEW_VENUES["dydx"]

    def answer(request, count):
        if count == 1:
            return SUBACCOUNTS
        count -= 1
        assert request.url.params["page"] == str(count)
        return dict(fills=[{**data["fills"][0], "id": f"{count}-{i}",
                            "createdAt": (NOW - timedelta(seconds=count * 1800 + i)).isoformat()} for i in range(100)])

    calls = serve(monkeypatch, answer)
    case = account_plan({}, "dydx", "BTC-USD")["dydx"]
    rows = collect(case, window=(NOW - timedelta(minutes=45), NOW))
    assert len(calls) == 3 and len(rows) == 100


def test_dydx_history_reads_every_subaccount(monkeypatch):
    _accounts(monkeypatch)
    fill, = NEW_VENUES["dydx"][2]["fills"]

    def answer(request, _):
        if "/addresses/" in request.url.path:
            return {"subaccounts": [{"subaccountNumber": 0}, {"subaccountNumber": 128}]}
        return {"fills": [{**fill, "id": "f" + request.url.params["subaccountNumber"]}]}

    calls = serve(monkeypatch, answer)
    case, window = account_plan({}, "dydx", "BTC-USD")["dydx"], (NOW - timedelta(hours=1), NOW + timedelta(seconds=1))
    assert len(collect(case, window=window)) == 2 and len(calls) == 3
    monkeypatch.setenv("DYDX_SUBACCOUNT", "128")
    calls = serve(monkeypatch, answer)
    assert len(collect(case, window=window)) == 1 and calls[1].url.params["subaccountNumber"] == "128"


def test_deribit_history_reads_the_older_set(monkeypatch):
    _accounts(monkeypatch)
    trade, = NEW_VENUES["deribit"][2]["result"]["trades"]
    now = datetime.now(timezone.utc)

    def at(hours, key, **fields):
        return {**trade, "trade_id": key, "timestamp": int((now - timedelta(hours=hours)).timestamp() * 1000), **fields}

    sets = {"true": [at(40, "old", state="archive"), at(23.5, "both")], "false": [at(23.5, "both"), at(2, "new", state="open")]}
    calls = serve(monkeypatch, lambda r, _: {"result": {"has_more": False, "trades": sets[r.url.params["historical"]]}})
    case = account_plan({}, "deribit", "BTC_USDC-PERPETUAL")["deribit"]
    assert len(collect(case, window=(now - timedelta(days=2), now))) == 3 and len(calls) == 2
    calls = serve(monkeypatch, lambda *_: {"result": {"has_more": False, "trades": [at(2, "new")]}})
    assert len(collect(case, window=(now - timedelta(hours=3), now))) == 1
    assert [c.url.params["historical"] for c in calls] == ["false"]
    serve(monkeypatch, lambda *_: {"result": {"has_more": False, "trades": [at(2, "new", state="rejected")]}})
    with pytest.raises(ValueError, match="unexpected trade"):
        collect(case, window=(now - timedelta(hours=3), now))


def test_gemini_backfill_with_many_later_trades(monkeypatch):
    import base64

    _accounts(monkeypatch)
    trade, = NEW_VENUES["gemini"][2]
    history = [{**trade, "tid": i, "timestampms": MS + i * 60_000} for i in range(600)]

    def answer(request, newest_first=False):
        asked = json.loads(base64.b64decode(request.headers["x-gemini-payload"]))
        rows = [t for t in history if t["timestampms"] >= int(asked["timestamp"]) * 1000]
        size = asked["limit_trades"]
        return (rows[-size:] if newest_first else rows[:size])[::-1]

    case = account_plan({}, "gemini", "BTCUSD")["gemini"]
    window = (NOW, NOW + timedelta(minutes=30))
    calls = serve(monkeypatch, lambda r, _: answer(r))
    assert len(collect(case, window=window)) == 30 and len(calls) == 2
    # If a full page holds the newest trades instead, the window is missing. Never record it as empty.
    serve(monkeypatch, lambda r, _: answer(r, newest_first=True))
    with pytest.raises(ValueError, match="newer trades"):
        collect(case, window=window)
    history = [{**t, "timestampms": MS + i} for i, t in enumerate(history)]
    serve(monkeypatch, lambda r, _: answer(r))
    with pytest.raises(ValueError, match="narrow the window"):
        collect(case, window=window)


def test_every_account_plan_is_generated():
    for venue, symbols in VENUES.items():
        for symbol in symbols:
            case = account_plan({}, venue, symbol)[venue]
            assert case["feed"]["instruments"][symbol] and case["feed"]["fills_only"]


def _charge(kind, created=MS // 1000, previous=None, **fields):
    return {"id": "evt_" + kind + str(created), "type": kind, "created": created, "data": {
        "object": {"id": "ch_1", "amount": 1000, "currency": "usd", **fields},
        **({"previous_attributes": previous} if previous else {})}}


def test_payment_phases_keep_their_own_amounts(monkeypatch):
    events = [
        _charge("charge.succeeded", captured=False), _charge("charge.captured", captured=True, amount_captured=900),
        _charge("charge.refunded", amount_refunded=300, previous={"amount_refunded": 100}),
        {**_charge("charge.dispute.created", charge="ch_1"), "id": "evt_d"},
        {**_charge("charge.dispute.closed", charge="ch_1", status="lost"), "id": "evt_l"}]
    monkeypatch.setenv("STRIPE_READ_KEY", "rk_test_local")

    def answer(request, count):
        assert request.method == "GET" and request.url.path == "/v1/events"
        if count == 1:
            return {"object": "list", "data": events[:3], "has_more": True}
        assert request.url.params["starting_after"] == events[2]["id"]
        return {"object": "list", "data": events[3:], "has_more": False}

    serve(monkeypatch, answer)
    case = payment_plan("stripe")["stripe_payments"]
    rows = collect(case)
    assert [(r["stage"], r["metrics"]["amount"]) for r in rows] == [
        ("authorized", "10.00"), ("captured", "9.00"), ("refunded", "2.00"), ("disputed", "10.00"),
        ("charged_back", "10.00")]
    assert len({r["correlation_id"] for r in rows}) == 1 and "ch_1" not in str(rows)
    monkeypatch.setenv("STRIPE_READ_KEY", "sk_test_local")
    with pytest.raises(ValueError, match="restricted"):
        collect(case)
    with pytest.raises(ValueError, match="30 days"):
        collect(case, window=(NOW - timedelta(days=40), NOW))
    assert major_units(500, "jpy") == ("500", "JPY") and major_units(5, "usd") == ("0.05", "USD")
    for bad in (("kwd", 5), ("usd", -1)):
        with pytest.raises(ValueError):
            major_units(bad[1], bad[0])
    with pytest.raises(ValueError):
        stripe_event(_charge("charge.refunded", amount_refunded=300))


def oauth(monkeypatch, **values):
    from aether_agentic import http_reads

    monkeypatch.setattr(http_reads, "_ACCESS", {})
    values = {"URL": "https://api.example.test/ledger", "OAUTH_URL": "https://login.example.test/token",
              "CLIENT_ID": "reader", "CLIENT_SECRET": "local/secret", **values}
    for name, value in values.items():
        monkeypatch.setenv("BANK_" + name, value)
    feed = dict(provider="bank", integration_id="bank-v1", server_name="rest", tool_name="ledger", category="payment",
                activity="transfer", rows="", id_paths=["/id"], timestamp="/at", metrics={"amount": "/n"})
    return {"reader": "rest", "env": "BANK", "feed": feed}


def bank(request, _, **token):
    if request.url.host == "login.example.test":
        return {"access_token": "short-lived", "token_type": "Bearer", "expires_in": 3600, **token}
    assert request.headers["authorization"] == "Bearer short-lived"
    return [{"id": "1", "at": NOW.isoformat(), "n": "2"}]


def test_client_credentials_are_exchanged_once_and_never_reach_the_source(monkeypatch):
    import base64

    case = oauth(monkeypatch, OAUTH_SCOPE="ledger:read")
    calls = serve(monkeypatch, bank)
    assert len(collect(case)) == len(collect(case)) == 1
    assert [c.url.host for c in calls] == ["login.example.test", "api.example.test", "api.example.test"]
    assert calls[0].content == b"grant_type=client_credentials&scope=ledger%3Aread"
    assert base64.b64decode(calls[0].headers["authorization"][6:]) == b"reader:local%2Fsecret"
    assert "local" not in str(calls[1].headers) + str(calls[1].url)
    monkeypatch.setenv("BANK_TOKEN", "static")
    with pytest.raises(ValueError, match="one authorization method"):
        collect(case)
    monkeypatch.delenv("BANK_TOKEN")
    case = oauth(monkeypatch, OAUTH_URL="http://login.example.test/token")
    with pytest.raises(ValueError, match="https token endpoint"):
        collect(case)


def test_a_rotated_refresh_token_is_kept_before_the_access_token_is_used(monkeypatch, tmp_path):
    secret = tmp_path / "refresh"
    secret.write_text("first\n")
    case = oauth(monkeypatch, REFRESH_TOKEN_FILE=str(secret), OAUTH_CLIENT_AUTH="post")
    calls = serve(monkeypatch, lambda request, n: bank(request, n, refresh_token="second", expires_in=30))
    assert len(collect(case)) == 1
    assert b"refresh_token=first" in calls[0].content and b"client_secret=local%2Fsecret" in calls[0].content
    assert secret.read_text() == "second" and secret.stat().st_mode & 0o077 == 0
    assert [p.name for p in tmp_path.iterdir()] == ["refresh"]
    collect(case)  # a token that expires at once is not reused
    assert b"refresh_token=second" in calls[2].content
    serve(monkeypatch, lambda request, n: bank(request, n, access_token=None, refresh_token="third"))
    with pytest.raises(ValueError, match="bearer access token"):
        collect(case)
    assert secret.read_text() == "third"


def test_a_private_stream_exchanges_oauth_before_connecting(monkeypatch):
    case = oauth(monkeypatch, URL="wss://api.example.test/ws")
    case |= {"reader": "stream", "subscribe": {"op": "subscribe"}, "match": {"/channel": ["ledger"]}, "seconds": 1,
             "max_records": 1, "feed": {**case["feed"], "rows": "/data"}}
    serve(monkeypatch, bank)
    seen = []

    @asynccontextmanager
    async def connect(url, headers):
        seen.append(headers)
        yield Socket([{"channel": "ledger", "data": [{"id": "1", "at": NOW.isoformat(), "n": "2"}]}])

    assert len(asyncio.run(capture_stream(case, SCOPE, connect=connect))) == 1
    assert seen == [{"Authorization": "Bearer short-lived"}]


def test_two_collectors_never_spend_one_refresh_token(monkeypatch, tmp_path):
    secret = tmp_path / "refresh"
    secret.write_text("t0")
    oauth(monkeypatch, REFRESH_TOKEN_FILE=str(secret))
    spent = []

    async def exchange(client, build, **_):
        form = dict(httpx.QueryParams(build().content.decode()))
        spent.append(form["refresh_token"])
        await asyncio.sleep(0.05)
        return {"access_token": "a", "refresh_token": f"t{len(spent)}", "expires_in": 30}

    monkeypatch.setattr(http_reads, "read_json", exchange)

    async def run():
        async with httpx.AsyncClient() as client:
            await asyncio.gather(*(http_reads.authorize(client, "BANK", {}) for _ in range(4)))
            async with http_reads._sole_use(str(secret)):
                monkeypatch.setattr(http_reads, "LOCK_WAIT", 0)
                with pytest.raises(ValueError, match="another collector"):
                    await http_reads.authorize(client, "BANK", {})

    asyncio.run(run())
    assert spent == ["t0", "t1", "t2", "t3"] and secret.read_text() == "t4"


def _oauth_stream(monkeypatch):
    case = oauth(monkeypatch, URL="wss://api.example.test/ws")
    return case | {"reader": "stream", "subscribe": {"op": "subscribe"}, "match": {"/channel": ["ledger"]}, "seconds": 1,
                   "max_records": 1, "feed": {**case["feed"], "rows": "/data"}}


def test_a_followed_stream_survives_a_token_endpoint_outage(monkeypatch):
    case, events = _oauth_stream(monkeypatch), []
    request = httpx.Request("POST", "https://login.example.test/token")
    answers = [httpx.ConnectError("down"), RateLimited(5),
               httpx.HTTPStatusError("down", request=request, response=httpx.Response(502, request=request)), {},
               httpx.HTTPStatusError("no", request=request, response=httpx.Response(400, request=request))]

    async def authorize(*_):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr("aether_agentic.stream_reads.authorize", authorize)
    message = {"channel": "ledger", "data": [{"id": "1", "at": NOW.isoformat(), "n": "2"}]}

    async def run():
        async def sleep(_):
            pass
        return [batch async for batch in follow_stream(case, SCOPE, on_event=events.append, sleep=sleep,
                                                       connect=connector(Socket([message], OSError())))]

    # A refused credential is not an outage, so the last answer ends the stream.
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run())
    assert [e["attempt"] for e in events] == [1, 2, 3, 1] and not answers


def test_a_quiet_stream_does_not_run_out_of_reconnects():
    case = {**stream_plan("coinbase", "BTC-USD")["coinbase_stream"], "max_records": 1}
    events = []

    async def run(stable):
        async def sleep(_):
            pass
        sockets = [Socket([], OSError()) for _ in range(5)] + [Socket([trade("coinbase", 1)])]
        async for _ in follow_stream(case, SCOPE, on_event=events.append, sleep=sleep, max_reconnects=1, stable=stable,
                                     connect=connector(*sockets)):
            return True

    assert asyncio.run(run(0)) and [e["attempt"] for e in events] == [1] * 5
    with pytest.raises(ValueError, match="unavailable"):
        asyncio.run(run(60))


def test_an_mcp_session_renews_its_token_for_each_request(monkeypatch):
    pytest.importorskip("mcp")
    from aether_agentic import feed_workflows

    monkeypatch.setenv("SRC_URL", "https://mcp.example.test/mcp")
    tokens, seen = iter(["one", "two", "three"]), []

    async def authorize(*_):
        return {"Authorization": "Bearer " + next(tokens)}

    @asynccontextmanager
    async def transport(url, http_client):
        flow = http_client.auth.async_auth_flow
        for _ in range(2):
            async for request in flow(httpx.Request("POST", url)):
                seen.append(request.headers["authorization"])
        raise ConnectionAbortedError
        yield

    monkeypatch.setattr(http_reads, "authorize", authorize)
    monkeypatch.setattr("mcp.client.streamable_http.streamable_http_client", transport)

    async def run():
        async with feed_workflows.session_for("SRC"):
            pass

    with pytest.raises(ConnectionAbortedError):
        asyncio.run(run())
    assert seen == ["Bearer two", "Bearer three"]


def test_a_keyed_stream_page_keeps_its_sequence(monkeypatch):
    async def authorize(*_):
        return {}

    case = _oauth_stream(monkeypatch)
    monkeypatch.setattr("aether_agentic.stream_reads.authorize", authorize)
    case |= {"sequence_path": "/seq", "max_records": 2, "feed": {**case["feed"], "shape": "values"}}

    def capture(*sequence):
        rows = {str(n): {"id": str(n), "at": NOW.isoformat(), "n": "1", "seq": n} for n in sequence}
        return asyncio.run(capture_stream(case, SCOPE, connect=connector(Socket([{"channel": "ledger", "data": rows}]))))

    assert len(capture(1, 2)) == 2
    with pytest.raises(StreamGap):
        capture(1, 4)
