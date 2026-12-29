---
title: MCP integration guide for market data, wallets and payment rails
slug: tutorials/mcp-feeds
section: tutorials
visibility: P
audience: [dev-junior, dev-senior, ops]
status: experimental
since_version: "0.1.0"
canonical_owner: platform@aether
estimated_read_minutes: 12
toc_depth: 3
---

# Bring a financial feed into the graph

A research team tracks ETH prices, funding rates and fills. A public quote
belongs to the market. A fill may relate to a trading agent. A card
authorization may relate to a person. Use one Python connector for all
three and describe each source in a small mapping.

The example pack includes 13 public reads, 23 illustrative mappings
and a two-report relationship example. The MCP tool names and fixture
shapes are illustrative. Check the actual server's tool
schema, credentials and data license before using a live source.

## Pull from your graph

Open **Explore → Pull from MCP**. The same action is available on the
advanced Entity Graph. Use **SDK and examples** to download the starter
and **Coverage report** to check which sources have live readers.

1. Extract the ZIP on the computer running your browser. In its root,
   create an isolated Python 3.11+ environment. Replace the example origin
   below with the exact origin shown in the panel, including the port if
   present. Omit any path or trailing slash.

   ```bash
   python -m venv .venv-mcp
   . .venv-mcp/bin/activate
   python -m pip install ".[mcp]"
   python examples/mcp/graph_server.py --origin http://localhost:5175
   ```

2. Paste the temporary `bridge-` token printed in that terminal into
   **Bridge token**. Choose **Connect bridge** and allow local network
   access if prompted. The browser calls only the local MCP endpoint at
   `http://127.0.0.1:8765/mcp`. Keep provider credentials in your connector.
3. Choose **kraken · last_trade** or another source and **Preview records**.
   Check provider, time, instrument and units. This step only reads data.
   Public context cannot be assigned to an actor.
4. Select **Confirm import** to submit to your active tenant. Aether uses
   your signed-in write permission. The graph switches to Economic and
   checks for projected series. Use **Refresh graph** again if necessary.
   A series can contain many observations. Select a series or link and
   choose **Inspect source report** for permission-checked details.
5. Close the panel and stop the bridge with Ctrl+C to end access. If
   localhost access is blocked, use the CLI below on an approved machine.

### Bring a private brokerage or exchange account

`examples/mcp/accounts.json` contains 11 illustrative account mappings.
Preview the synthetic fixtures before connecting real data.

```bash
PYTHONPATH=. python examples/mcp/run.py --config examples/mcp/accounts.json
PYTHONPATH=. python examples/mcp/run.py robinhood --config examples/mcp/accounts.json
```

| Mapping | Expected input |
|---|---|
| `robinhood` | Robinhood Crypto order results with a filled or partially filled state, symbol, update time, filled quantity and average price |
| `kraken` | Trades keyed under `result.trades` with trade ID, pair, time, price, size and fee |
| `coinbase` | Advanced Trade fill rows under `fills`, including product, price and size |
| `alpaca`, `ibkr` | Alpaca trade activity and a normalized Interactive Brokers fill export |
| `binance`, `okx`, `bybit`, `kucoin`, `gemini`, `bitget` | Sample spot fill responses or normalized exports for each venue |

Use an authorized single-account export. Compare the actual fields, units
and allowed instruments with the example before connecting. Copy the
config and set a distinct opaque `integration_id` per account. Never use
an account number as a label. Start the bridge with your own origin and
one reviewed source. The following commands are alternatives.

```bash
cp examples/mcp/accounts.json my-accounts.json
# Edit my-accounts.json before use
python examples/mcp/graph_server.py --origin http://localhost:5175 --feed robinhood --config my-accounts.json --input orders.json
# With MCP_URL and optional MCP_TOKEN set locally, after reviewing the read tool and arguments
python examples/mcp/graph_server.py --origin http://localhost:5175 --feed coinbase --config my-accounts.json --upstream
```

Select the configured export or upstream tool in the panel. Choose one
existing human, agent, wallet or organization for the entire preview.
Add a second participant and reported role only if supported by the
source. For example, select the execution agent as subject and the
requesting human as requester. Human links require current
`financial_activity` consent. The import stops on the first failed
receipt. Unchanged rows can be retried.

The bridge caps each preview at 100 rows. Use the SDK for multiple
accounts, larger windows, multiple roles, or prior receipts. The account
fixtures have no preassigned identities. For a **CLI** import add the
explicit private lookup described below before using `--send`.
An export retains its import channel. The built-in public bridge tools
report their MCP path. Use one intake path per stream to avoid counting
parallel reports of the same underlying event.

## Run the examples

Use Python 3.10 or newer. In the repository, start in
`packages/sdk/python`. In the example ZIP, start in the extracted folder
that contains `aether_agentic` and `examples`.

```bash
export PYTHONPATH=.
python examples/mcp/run.py quotes
python examples/mcp/run.py dune
python examples/mcp/run.py
```

The first command prints BTC and ETH observations. The second maps an
aggregate query result. The third prints the whole pack as JSON Lines.
These commands use local fixtures and need no credentials.

For a real MCP round trip with synthetic data, install the optional client
in a virtual environment. The command starts a local MCP server, discovers
the quote tool, calls it over stdio and prints two observations.

```bash
python -m venv .venv-mcp
. .venv-mcp/bin/activate
python -m pip install "mcp>=1.27,<2"
PYTHONPATH=. python examples/mcp/run.py --stdio
```

## Pull public data now

Run from the same directory. These read-only requests need no API key
and make no writes to Aether. The CLI sends JSON Lines to stdout and
coverage summaries to stderr. Choose one named source or run all 13.

```bash
PYTHONPATH=. python examples/mcp/run.py funding --public
PYTHONPATH=. python examples/mcp/run.py --public > reports.jsonl 2> coverage.jsonl
```

| Source | Scope per run | Evidence |
|---|---|---|
| `markets` | CoinGecko BTC and ETH | Rank, supply, market cap, volume and 24-hour range |
| `spot` | Coinbase ETH-USD ticker | Bid, ask, last trade price, size and volume |
| `kraken` | Kraken ETH-USD recent trade | Execution price and size |
| `bitstamp` | Bitstamp ETH-USD | Price, bid, ask, volume and VWAP |
| `binance` | Binance ETH-USDT public data | Last price, bid, ask and 24-hour trade count |
| `okx`, `bitget`, `kucoin` | ETH-USDT on each venue | Price, bid, ask and ETH volume |
| `perpetual` | Deribit ETH perpetual | Mark, index, open interest, funding, volume and range |
| `funding` | Hyperliquid ETH funding history requested for the last 24 hours | Rates and premiums |
| `blocks` | Bitcoin blocks returned by mempool.space | Height, transaction count, bytes and weight |
| `liquidity` | Last seven Ethereum TVL entries from DefiLlama | Total value locked in USD |
| `stablecoins` | Last seven DefiLlama supply entries | Circulating USD-pegged supply |

The windows above are bounded. Endpoint limits, clock differences, outages
and missing samples can leave gaps. A preview is a read, and a submitted
run reports the number queued or duplicated. An empty result carries no
evidence of zero activity. A failed or partial feed sets a nonzero exit
code while the remaining feeds continue. Inspect each source's newest
observation time before comparing markets or using a report in a decision.

To write these snapshots to an authorized tenant, install `httpx` in the
virtual environment, configure the Aether variables below and run
`PYTHONPATH=. python examples/mcp/run.py --public --send`. Schedule only
the sources you need and respect each provider's access terms. No job is
scheduled automatically.

## Choose a starting mapping

Open `examples/mcp/feeds.json`. Each entry has a feed definition, tool
arguments, a synthetic result and, where needed, a local subject map.

| Run with | Example shape | What reaches the graph |
|---|---|---|
| `quotes` | CoinMarketCap-style asset dictionary | BTC and ETH price, market cap, volume and rank |
| `dune` | Dune-style query result rows | Daily active addresses and net flow for Base |
| `funding` | Perpetual futures venue | Funding rate, open interest and mark price |
| `fills` | Hyperliquid-style fills | Agent linked to the ETH perpetual fill series |
| `pool` | DEX indexer | Pool liquidity and yield |
| `wallet` | Privy-style wallet report | Consenting human linked to USDC balance reports |
| `transfers` | Chain indexer | Wallet linked to token transfers |
| `payments` | Rail-style payouts | Organization linked to the SEPA payout series |
| `x402` | Facilitator requirements | Agent linked to quoted payment requirements |
| `cards` | Card issuer | Human linked to authorization reports |
| `bridge` | Cross-chain watcher | Aggregate volume and transfer count |
| `custom` | Unlisted network | Missed blocks and staked value |

## Add an unlisted source

Suppose a venue offers a read tool that returns the following result.

```json
{"markets":[{"symbol":"XYZ-PERP","time":1780315200000,"funding":"-0.00032","oi":"88001.125"}]}
```

Save this complete mapping as `my-feeds.json`. Identifiers such as
`venue-research` are local, stable labels. Replace the tool name and
arguments with the exact ones you reviewed on your server.

```json
{
  "xyz": {
    "feed": {
      "provider": "new-venue",
      "integration_id": "xyz-hourly-v1",
      "server_name": "venue-research",
      "tool_name": "read_markets",
      "category": "perpetuals",
      "activity": "funding",
      "rows": "/markets",
      "id_paths": ["/symbol", "/time"],
      "timestamp": "/time",
      "instrument_path": "/symbol",
      "instruments": {"XYZ-PERP": "XYZ-PERP"},
      "dimensions": {"network": "chain-42", "rail": "perpetuals", "currency": "USD"},
      "metrics": {"funding_rate": "/funding", "open_interest": "/oi"},
      "public_sample": true
    },
    "arguments": {"symbol": "XYZ-PERP"},
    "result": {"markets":[{"symbol":"XYZ-PERP","time":1780315200000,"funding":"-0.00032","oi":"88001.125"}]}
  }
}
```

```bash
PYTHONPATH=. python examples/mcp/run.py xyz --config my-feeds.json
```

You can also map data you already receive from an API, webhook or query
export. The SDK accepts decoded JSON directly. Parse fractional JSON numbers
as decimals to preserve precision.

```python
import json
from decimal import Decimal
from pathlib import Path
from aether_agentic import MCPFeed

case = json.loads(Path("my-feeds.json").read_text(), parse_float=Decimal)["xyz"]
feed = MCPFeed(**case["feed"])
records = feed.map_page(case["result"], tenant_id="my-tenant")
print(records[0]["metrics"])
```

### Mapping rules

- Use JSON Pointers for field paths. An empty string selects the root.
  Set `shape` to `list` for rows, `values` for a dictionary keyed by asset
  ID or `object` for a single record. Each row must contain its own key.
- Choose stable `id_paths` such as transaction hash plus log index, venue
  plus fill ID, or asset ID plus snapshot time. Include account or chain
  when IDs overlap. Use a distinct integration ID for each feed or query.
  Include a revision key for corrected data. Changes to values alone do
  not replace a previously accepted record.
- Provide a timestamp with a time zone or integer Unix seconds or modern
  milliseconds. Use decimal strings or integers for 1–24 metrics. Encode
  units in the names, such as `volume_usd`, `fee_bps` or `amount_atomic`.
  A public feed can opt into `approximate` for structured floating-point
  values. The inspector labels these samples approximate.
- Use stable dimensions for network, rail, instrument and currency. For
  multiple symbols, use a local `instruments` map. Unmapped symbols stop the
  page. Use separate mappings for distinct networks or rails.
- Pick an overlay category from `market`, `exchange`, `perpetuals`, `defi`,
  `blockchain`, `wallet`, `payment`, `x402` and `other`. New provider names,
  activities, chains, rails and numeric measures need no provider release.
- For cursor pagination, set `next_cursor` to a result pointer such as
  `/next` and `cursor_arg` to the next request argument. End with null or
  an empty string. Default limits are 10 pages and 1,000 rows per page.
  A repeated cursor, missing field or exhausted page budget raises an error.
  Earlier pages may already have been sent. Replay with the same record IDs.

## Link a feed to an existing subject

Leave public market context unassigned. For private reports, turn off
`public_sample`, add `"subject_path": "/account"` inside the feed, and put
a local lookup beside the feed. The following fragment maps two external
account aliases to existing Aether graph IDs.

```json
{
  "subjects": {
    "desk-a": {"kind": "agent", "id": "agent-17"},
    "personal-b": {"kind": "human", "id": "user-42"}
  }
}
```

Use `agent`, `human`, `wallet` or `organization`. Keep this lookup private.
The SDK stops on unmapped aliases. Aether checks the tenant and vertex kind
at receipt and projection. Human links also require server-side
`financial_activity` consent. A reported connection establishes context
only. It grants no authority, ownership or permission to trade.

## Follow a request across a person, agent and wallet

The relationship example pairs a request with a declined x402 attempt.
The reported fee is zero. The requested amount is not a settled payment.

```bash
PYTHONPATH=. python examples/mcp/run.py --config examples/mcp/relationship.json
```

1. In `request`, `role_paths` selects the requester, operator and wallet.
   Each alias must resolve through the local `subjects` map. Other supported
   roles are principal, approver, payer and payee. A role describes what the
   source reported. It does not grant access or transfer ownership.
2. Map the provider's status through `stage_path` and `stages`. An event
   with a stage and participants can omit numerical measures by supplying
   an empty `metrics` object. Include the stage or revision in `id_paths`
   when a provider reuses the same ID across transitions.
3. In a real integration, store the request's returned `observation_id` in
   a local lookup. The example uses 32 zeroes as a placeholder. Replace it
   in `outcome.prior_ids` before ingestion. `prior_path` selects the local
   alias. The server accepts the link only when both reports are accessible
   in this tenant and share a mapped participant.
4. A dated delegation in the existing graph is checked separately with
   agent consent. A match describes the relationship at event time. The
   requested operation's scope is unchecked. An unavailable or undated
   relationship cannot establish authorization.

### Choose the right intake path

| You have | How to use it |
|---|---|
| Application events and identity | Keep native SDK tracking and consent handling. Use an existing subject lookup for additional financial context. |
| A reviewed MCP tool | Use `pull_mcp` on your initialized session. |
| An existing provider sync, RPC response or authenticated webhook | Verify and authorize the source first, then call `map_page` with `channel="rest"`, `"rpc"` or `"webhook"` on its decoded result. |
| A JSON export | Run `PYTHONPATH=. python examples/mcp/run.py xyz --config my-feeds.json --input export.json` to preview. Add `--send` to submit. |
| A prior source report | Link the returned receipt explicitly through `prior_ids`. Avoid joins based only on price, amount, timestamp or a shared series. |

The channel records the reader's assertion. A webhook label alone provides
no signature verification. Authoritative provider syncs and SDK batches
keep their existing authentication and identity policies.

## Read a live MCP server

Use an approved HTTPS server and read-scoped credentials. Review the pinned
tool and arguments yourself. Tool annotations are hints. The CLI requires
`readOnlyHint=true` and rejects destructive tools. Keep secrets in your
environment or secret manager. Use separate credentials for MCP and Aether.

1. Set `MCP_URL` and, if required, `MCP_TOKEN`. Run a preview in a private
   terminal. It prints mapped data, including any configured subject IDs.
2. Set `AETHER_API` to your HTTPS API origin, `AETHER_TENANT` to your tenant
   and `AETHER_KEY` to a server-side key with write permission.
3. Add `--send` only when you are ready to ingest.

```bash
PYTHONPATH=. python examples/mcp/run.py xyz --config my-feeds.json --http
PYTHONPATH=. python examples/mcp/run.py xyz --config my-feeds.json --http --send
```

To read every approved mapping in one configuration, use
`PYTHONPATH=. python examples/mcp/run.py --config my-feeds.json --http --all`.
Use one reviewed server per configuration. As with a single feed, add
`--send` to ingest. Configure `max_age_seconds` per feed to describe the
freshness window that is meaningful to your users.

For another transport or authentication flow, supply an initialized MCP
`ClientSession` and an authenticated async HTTP client in your own worker.

```python
from aether_agentic import MCP_OBSERVATIONS_PATH, pull_mcp

async def collect(session, aether, feed, case, tenant_id):
    async for item in pull_mcp(session, feed, tenant_id=tenant_id,
                               arguments=case["arguments"], subjects=case.get("subjects"),
                               prior_ids=case.get("prior_ids")):
        response = await aether.post(MCP_OBSERVATIONS_PATH, json=item)
        response.raise_for_status()
```

Run the collector on your own schedule. For a server without a suitable
read tool, call `map_page` on a trusted export or wrap its read API in MCP.
Keep raw payloads, account aliases, card data, secrets and signatures out
of metrics, dimensions and display names.

## Find the result

The collector posts to `/v1/observability/mcp/observations` using bearer
authentication. Both agentic and MCP observability must be enabled.
A 201 response includes an observation ID. A queued count of one means
the outbox accepted a new event. A zero count on replay indicates a
duplicate. Graph projection runs asynchronously.

Open **Entity Graph**, choose **Economic**, and select **All** layers.
Look for `new-venue · funding · XYZ-PERP · chain-42 · perpetuals`.
Select it to see the source, tool, instrument and metric names. Public
samples include a timestamp and values. Sequential backfills preserve
the newer sample. The legend counts nodes.

Choose **Inspect source report** on the series for its projected sample,
or on an enrichment edge for the report that established the link. The
read endpoint is `GET /v1/observability/mcp/observations/{observation_id}`.
It requires read permission and rechecks participant access and financial
consent. Private metrics and roles are retrieved on demand. A linked report
is shown one step back when available. Compare observation time and receipt
time. A freshness label uses the source window at read time. A missing
window gives unknown freshness. A timestamp over a minute ahead of the
server clock is flagged for review.

A 409 indicates that the same stable ID was submitted with different
content. Inspect the discrepancy and use a distinct revision key for a
correction. Preserve the original report for comparison.

If a node is missing, check the relay, Silver worker, graph emission and
graph filters. A 403 can indicate missing write permission, tenant mismatch
or missing human consent. A 422 can indicate a bad field or an unknown
subject. Review the mapping before retrying. The connector never signs,
executes or settles a transaction.
