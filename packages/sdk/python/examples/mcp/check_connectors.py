"""Exercise generated, warehouse and streaming connectors with local data only. Nothing is sent to Aether."""
import asyncio
import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from aether_agentic import MCPFeed, connector_status, load_document, openapi_plan, stream_plan, sync_windows
from aether_agentic.feed_workflows import instant
from aether_agentic.stream_reads import capture_stream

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
    asyncio.run(main())
