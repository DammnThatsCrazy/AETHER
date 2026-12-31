"""Exercise generated, warehouse and streaming connectors with local data only. Nothing is sent to Aether.

With --live, read every public source and stream once and report which of them changed.
"""
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from aether_agentic import MCPFeed, connector_status, load_document, openapi_plan, stream_plan, sync_windows
from aether_agentic.feed_workflows import instant
from aether_agentic.public_feeds import PUBLIC_SOURCES, pull_public
from aether_agentic.stream_reads import STREAMS, capture_stream

QUERY = "SELECT id, at, amount, status FROM ledger WHERE at >= :start AND at < :end ORDER BY at"


async def warehouse(root: Path) -> None:
    """Read SQL, correct a changed row and stop when a column changes type."""
    database = root / "ledger.db"
    os.environ["DEMO_DSN"] = f"sqlite://{database}"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE ledger (id TEXT, at TEXT, amount, status TEXT)")
        db.execute("INSERT INTO ledger VALUES ('t1', '2026-06-01T12:00:00+00:00', '25.10', 'paid')")
    plan = {"ledger": {
        "reader": "sql", "env": "DEMO", "query": QUERY, "subjects": {"me": {"kind": "agent", "id": "agent-17"}},
        "feed": {"provider": "demo_ledger", "integration_id": "demo-ledger-v1", "server_name": "sql",
                 "tool_name": "ledger", "category": "payment", "activity": "transfer", "rows": "",
                 "id_paths": ["/id"], "timestamp": "/at", "metrics": {"amount": "/amount"},
                 "metric_units": {"amount": "USD"}, "subject_alias": "me",
                 "stage_path": "/status", "stages": {"paid": "settled"}}}}
    sent = []

    async def collect(name, case, window, batch):
        sent.extend(batch)
        return True

    async def sync(**kwargs):
        status, = await sync_windows(root / "state.db", plan, collect, tenant="demo", destination=None, base=root,
                                     start=instant("2026-06-01T00:00:00Z"), stop=instant("2026-06-02T00:00:00Z"),
                                     hours=24, audit=True, **kwargs)
        return status["state"]

    assert await sync() == "current"
    with sqlite3.connect(database) as db:
        db.execute("UPDATE ledger SET amount = '24.10'")
    assert await sync(recheck=True) == "changed_record"
    assert await sync(recheck=True, corrections=True) == "current"
    assert sent[-1]["supersedes_record_id"] == sent[0]["record_id"] and sent[-1]["metrics"]["amount"] == "24.10"
    with sqlite3.connect(database) as db:
        db.execute("UPDATE ledger SET amount = 24")
    assert await sync(recheck=True) == "schema_drift"
    print("Warehouse: read, corrected, then stopped on a changed column type",
          json.dumps(connector_status(root / "state.db", plan)[0]["schema_breaks"]))


async def stream() -> None:
    """Read a sequenced trade stream from a local WebSocket server."""
    from websockets.asyncio.client import connect
    from websockets.asyncio.server import serve

    async def trades(socket):
        await socket.recv()
        for n in range(1, 4):
            await socket.send(json.dumps({"type": "match", "product_id": "BTC-USD", "trade_id": n, "size": "0.5",
                                          "price": "100", "time": f"2026-06-01T12:00:0{n}Z"}))
        await socket.wait_closed()

    async with serve(trades, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        case = {**stream_plan("coinbase", "BTC-USD")["coinbase_stream"], "max_records": 3, "seconds": 5}
        rows = await capture_stream(case, {"tenant_id": "demo"},
                                    connect=lambda *_: connect(f"ws://127.0.0.1:{port}", proxy=None))
    assert [row["metrics"]["quantity"] for row in rows] == ["0.5"] * 3
    print("Stream: 3 trades in sequence")


async def live() -> int:
    """Read each public source once. An unreachable source is a warning, and a changed one is a failure."""
    symbols = {"coinbase": "BTC-USD", "kraken": "BTC/USD", "hyperliquid": "BTC", "bybit_liquidations": "BTCUSDT"}
    results, slots = [], asyncio.Semaphore(4)

    async def check(name, read) -> None:
        try:
            async with slots:
                rows = await asyncio.wait_for(read(), 90)
            state, detail = ("ok" if rows else "empty"), len(rows)
        except Exception as error:  # Report the kind only. Provider text can hold request details.
            refused = isinstance(error, (OSError, asyncio.TimeoutError)) or type(error).__module__.split(".")[0] in {
                "httpx", "websockets"}
            status = getattr(error, "code", None) or getattr(getattr(error, "response", None), "status_code", None)
            # A missing or rejected address is a change. A region block, a quota or an outage is not.
            refused = refused and status not in {400, 404, 405, 410, 422}
            state, detail = ("unreachable" if refused else "changed"), f"{type(error).__name__} {status or ''}".strip()
        results.append(state)
        print(json.dumps({"source": name, "state": state, "detail": detail}), flush=True)

    checks = [check(name, lambda name=name: asyncio.to_thread(lambda: list(pull_public(name, tenant_id="check"))))
              for name in PUBLIC_SOURCES]
    for venue in STREAMS:
        case = {**stream_plan(venue, symbols[venue])[f"{venue}_stream"], "seconds": 10, "max_records": 5}
        checks.append(check(venue + "_stream", lambda case=case: capture_stream(case, {"tenant_id": "check"})))
    await asyncio.gather(*checks)
    print(json.dumps({state: results.count(state) for state in sorted(set(results))}))
    return int("changed" in results or set(results) == {"unreachable"})


async def main() -> None:
    document = load_document(Path(__file__).with_name("openapi.sample.json"))
    drafted = openapi_plan(document, "listTransfers", provider="demo_payments", env="PAYMENTS", category="payment")
    case = drafted["plan"]["list_transfers"]
    page = {"data": [{"id": "p1", "created_at": "2026-06-01T12:00:00Z", "status": "captured", "amount": "12.50"}],
            "next_cursor": None}
    row, = MCPFeed(**case["feed"]).map_page(page, tenant_id="demo", subjects={"me": {"kind": "agent", "id": "agent-17"}},
                                    channel="rest")
    assert row["stage"] == "captured" and row["metrics"] == {"amount": "12.50"}
    print("OpenAPI: drafted", case["feed"]["integration_id"], "and left to confirm", json.dumps(drafted["review"]["confirm"]))
    with TemporaryDirectory() as root:
        await warehouse(Path(root))
    await stream()


if __name__ == "__main__":
    sys.exit(asyncio.run(live()) if sys.argv[1:] == ["--live"] else asyncio.run(main()))
