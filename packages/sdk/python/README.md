# Aether Python ingestion

Install from this checkout with `python -m pip install ./packages/sdk/python`.
The SDK uses the Python 3.10+ standard library at runtime.

Use one client per device and session. Supply your intake base URL, the install
key and the site it belongs to. Keep server keys on the server.

```python
from aether_agentic import IngestionClient

with IngestionClient(endpoint, key, site_id=site, anonymous_id=device_id,
                     session_id=session_id) as client:
    # Call only in response to an explicit choice from this device.
    if visitor_accepted_analytics:
        client.grant(["analytics"])
    client.track("Opened catalog", {"section": "books"})
    health = client.flush()
    print(health.to_dict())
```

- `grant(purposes)` and `revoke(purposes)` update local consent and immediately
  submit anonymous device decisions. Use the constructor's `consent` mapping
  to restore existing choices without creating receipts. Defaults deny all purposes.
- `track(name, properties)` records a custom event. `observe(type, properties)`
  records a registry event. It also accepts an SDK-emittable `AgentEventEnvelope`.
  `enqueue(event)` accepts a `build_behavior_event` result with matching device
  and session IDs. Retain the original event ID and timestamp for retries.
- Events require every purpose. A blocked call returns `None`. A queued call
  returns the event ID. An unsupported context field or invalid context value
  raises `ValueError` before queuing. Put custom fields in `properties`. Revocation removes affected events from the buffer.
- The client flushes after 50 events, every five seconds while pending, and on
  context exit. `flush_interval=0` disables the timer. Size-triggered flushes,
  choices, explicit flushes and shutdown can block on HTTP.
- `flush()` returns accepted, duplicate, rejected, locally withheld and pending
  counts. Check `last_response` for the last batch's per-event reasons. A rejection
  is a final server decision. Missing confirmation raises `IngestionError` and
  leaves work in memory for retry. Timer errors are available in `last_error`.
  Use `flush()` to retry before exiting the process. A full queue raises `BufferError`.

## Financial observations and MCP

[Integration guide](../../../docs/product/public/developers/mcp-feeds.md) ·
[Coverage and verification](examples/mcp/REPORT.md)

Run from this directory. The first two commands use synthetic data. The
third reads public sources. None submits observations.

```bash
PYTHONPATH=. python examples/mcp/run.py
PYTHONPATH=. python examples/mcp/run.py --config examples/mcp/accounts.json
PYTHONPATH=. python examples/mcp/run.py --public
```

For Explore → Pull from MCP, install `python -m pip install ".[mcp]"` in a
Python 3.11+ virtual environment. Run `python examples/mcp/graph_server.py
--origin http://localhost:5175` with the exact origin shown in Explore.
Keep upstream credentials on the local machine. For custom ingestion use
`MCPFeed.map_page` or `pull_mcp` with an authorized reader and explicit
identity mappings. The base SDK has no MCP dependency.

Choose **Map another MCP tool or JSON export** in Explore to download a
graph plan. Test the included offline plan from this directory with
`PYTHONPATH=. python examples/mcp/workflow.py --check-plan examples/mcp/sample.plan.json`.
Use `await check_graph_plan(cases, base=plan.parent)` to check approved
graph readers in Python. This reads the sources and returns counts and
status codes without writing to Aether.

Use the local workflow runner for discovery, normalized templates,
foreground watches, time windows, subscriptions and private snapshot
files. These commands preview synthetic data. Read the integration guide
before connecting a private source or enabling submission. Use a reviewed
`subject_alias` for an entire single-account export or a `subject_path`
for per-row alias mapping. Both CLIs require private attribution on send.

```bash
python examples/mcp/workflow.py --template wallet privy > wallet.plan.json
python examples/mcp/workflow.py --plan wallet.plan.json
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --snapshot history.jsonl
python examples/mcp/workflow.py --replay history.jsonl
```

Generate a local history plan without connecting an account using
`python examples/mcp/workflow.py --account-plan coinbase ETH-USD`.
Kraken, Robinhood Crypto, Alpaca, Binance, OKX, Bybit, Hyperliquid,
Gemini, Bitget, KuCoin, Gate, Deribit and dYdX are also supported. The 14 history
readers are experimental and tested against simulated responses.
See the integration guide for read-only access, fee units, graph roles
and window limits. Check excluded costs before comparing actors.

Run `python examples/mcp/check_sync.py` for an offline restart exercise.
The SDK exposes `sync_windows` for bounded per-source progress. The CLI
uses `--checkpoint` with `--backfill START END` or `--backfill START now`.
Keep a separate private checkpoint for each destination and account.
See the guide for late arrivals, retries and local scheduling.

### APIs, databases, streams and snapshots

| Source | Start with |
|---|---|
| REST API with an OpenAPI document | `workflow.py --openapi FILE`, then add `--operation`, `--provider` and `--env` |
| GraphQL API | `workflow.py --graphql-schema PREFIX > schema.json`, then `--graphql schema.json` |
| SQLite, PostgreSQL or DuckDB | A `sql` plan and a `PREFIX_DSN` variable. Install `.[warehouse]` |
| Public trades | `workflow.py --stream-plan coinbase BTC-USD`, then `--subscribe` |
| Positions and balances | `workflow.py --position-plan hyperliquid positions` |
| Card payments | `workflow.py --payment-plan stripe` with a restricted read key |

Drafts leave units, actors and shared references for you to confirm.
`python examples/mcp/check_connectors.py` exercises these paths offline.
Checkpointed reads stop when a mapped field changes type. Use
`--corrections` to submit reviewed changes as linked reports. The snapshot,
payment and account readers were tested with simulated accounts only.

### Local wallet, HTTPS and history examples

Use `python examples/mcp/workflow.py --catalog` for supported account
instruments, chain arguments, public readers and template profiles.
`--chain-plan base WATCH` generates a USDC transfer plan using a local
`WATCH_URL` and `WATCH_WALLET`. Bitcoin and Solana plans report balance
changes in native units. For a public HTTPS example, set `TICKER_URL` to
`https://api.exchange.coinbase.com/products/ETH-USD/ticker` and run
`python examples/mcp/workflow.py --check-plan examples/mcp/rest.plan.json`.

For a checkpointed preview use the documented backfill command. Inspect
progress using `--plan PLAN --health STATE` and pause or resume a named
source with `--pause NAME` or `--resume NAME`. Add `--report-health` to tell
Aether the state, so that a stopped collector is noticed. See the
[integration guide](../../../docs/product/public/developers/mcp-feeds.md)
for overlap controls, late reports, finality, independent window counts,
the optional local user service and the Node 24 example.
