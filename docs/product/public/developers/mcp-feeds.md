---
title: MCP integration guide for market data, wallets and payment rails
slug: tutorials/mcp-feeds
section: tutorials
visibility: P
audience: [dev-junior, dev-senior, ops]
status: experimental
since_version: "0.1.0"
canonical_owner: platform@aether
estimated_read_minutes: 20
toc_depth: 3
---

# Bring a financial feed into the graph

A research team tracks ETH prices, funding rates and fills. A public quote
belongs to the market. A fill may relate to a trading agent. A card
authorization may relate to a person. Use one Python connector for all
three and describe each source in a small mapping.

The example pack includes 28 public reads, 314 starter mappings across 233 source names,
16 experimental account history readers, seven blockchain readers, three live
trade streams and one liquidation stream not yet read live, account snapshots for ten venues, one payment history reader,
23 detailed fixture mappings
and a two-report relationship example. OpenAPI, GraphQL and SQL sources use
a plan you draft or write yourself. The MCP tool names and fixture
shapes are illustrative. Check the actual server's tool
schema, credentials and data license before using a live source.

Use the graph for interactive imports, an installed SDK for application events,
and the local reader for scheduled history. Keep the same account-specific
integration ID and source record keys across these paths. An unlisted platform
can supply a read-only MCP tool, authorized HTTPS resource or JSON export.
Each path still needs a reviewed schema and permission to use the data.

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
   checks for projected series. Expand **View receipt IDs** to copy the
   last batch, including duplicates. Use **Refresh graph** again if needed.
   A series can contain many observations. Select a series or link and
   choose **Inspect source report** for permission-checked details.
5. Close the panel and stop the bridge with Ctrl+C to end access. If
   localhost access is blocked, use the CLI below on an approved machine.

### Read a wallet on a supported network

Choose **Read blockchain history**. Use a different environment prefix
for each monitored wallet. Supply `WATCH_URL` and `WATCH_WALLET` to the
local process. Choose a trusted HTTPS mainnet node or Esplora API base.
The node sees the requested address. Aether receives opaque event references,
amounts, units, network, asset, stage, time and block height or slot. No signing
key is required. Verify the wallet and your authority before assigning a
subject. A public address alone establishes no ownership.

```bash
python examples/mcp/workflow.py --chain-plan ethereum WATCH > chain.plan.json
python examples/mcp/workflow.py --check-plan chain.plan.json
python examples/mcp/graph_server.py --origin http://localhost:5175 --plan chain.plan.json
```

| Network argument | Preview and history boundaries |
|---|---|
| `ethereum`, `base`, `arbitrum`, `optimism`, `polygon` | Signed native USDC Transfer logs only. The reader checks chain ID, token, finalized height and log block hash. It defaults to 50 blocks. Set integer `from_block` and `to_block` beside `reader` for up to 2,000 inclusive finalized blocks, or use a time window. Self-transfers contribute zero. |
| `bitcoin` | Esplora address history. Net satoshis from inputs and outputs with at least six confirmations. Preview the latest confirmed page of up to 25 transactions. A time-window scan must exhaust history within ten pages. |
| `solana` | Finalized signature and transaction reads. Net lamports include fees and other balance changes, including fees on failed transactions. Preview up to 100 signatures. A window scans at most ten pages of 1,000 signatures, counted back from now. SPL token transfers need a separate mapping. |

Choose small windows and a finality delay for active accounts. An upstream
history limit or missing archive data can restrict coverage. A balance delta
does not prove a counterparty, payment purpose or successful execution.

### Let Aether read an account for you

Open **Settings → Integrations → Connect a financial account**. An admin picks
a provider, says who the account belongs to and enters a read-only key. Aether
then reads new activity when you choose **Check now**, and every hour where the
server has scheduled checks switched on. No local process is needed.

| Kind | Providers |
|---|---|
| Exchanges and brokers | Coinbase, Kraken, Robinhood Crypto, Alpaca, Binance, Bybit, OKX, Gemini, Bitget, KuCoin, Gate and Deribit |
| Public trading accounts, no key | Hyperliquid, dYdX, Lighter and GMX on Arbitrum |
| Payments and custody | Stripe, Privy, Bridge, Circle and Fireblocks |
| Public wallets, no key | USDC on Ethereum, Base, Optimism and Polygon, and SOL on Solana |

**The key can only read.** Aether asks the provider what the key may do and
refuses one that can trade or move money. Robinhood, Alpaca, Bitget, Gate,
Stripe, Circle and Fireblocks do not say, so you confirm it yourself. A Stripe
key has to be a restricted key. The key goes into the credential store. No
page, response or log shows it again. Disconnecting deletes it. Replace a key only
with another key of the same account. Another wallet or account address is refused:
connect it as a new account.

**Trade history covers one BTC and one ETH market** per provider, and SOL on the
public trading accounts. Alpaca covers AAPL, MSFT and SPY.
[Bring other markets](#bring-a-private-brokerage-or-exchange-account) with your
own export or MCP reader.

Each source shows how far it was read. A busy period is read in smaller pieces.
A moment that still does not fit is listed as a gap and never filled in. The same
holds for Solana history with more than 10,000 later transactions. The
first check reads up to 30 days back. When a provider changes an old record,
Aether links the new version to the earlier one.

A person's account is read only while their consent to `financial_activity`
stands. Erasing the person removes the connection and its key.

| Method | Path | Permission |
|---|---|---|
| GET | `/v1/observability/financial-accounts` | `read`. Connections, supported providers and whether scheduled checks run |
| POST | `/v1/observability/financial-accounts` | `admin`. Connect an account |
| PATCH | `/v1/observability/financial-accounts/{id}` | `admin`. Pause, resume or replace the key |
| POST | `/v1/observability/financial-accounts/{id}/sync` | `admin`. Read what is new now |
| DELETE | `/v1/observability/financial-accounts/{id}` | `admin`. Delete the key and stop reading |

The key readers were tested with simulated accounts. Public accounts on
Hyperliquid, Lighter and GMX were read live. A connected wallet needs a node for
its network. Connect Bitcoin and Arbitrum wallets with a
[local plan](#read-a-wallet-on-a-supported-network) instead.

Turnkey, Rail, Jupiter, Drift, Schwab and Fidelity have no reader. Turnkey
wallets are ordinary addresses, so connect them as wallets.

### Read private account history locally

Open **Pull from MCP → Connect private account history**. Select a venue
and instrument to generate the two commands for your machine. The first
command writes a plan without contacting the provider. Choose a new file
name to avoid overwriting an existing plan. Use one plan per account.
The following are independent examples.

```bash
python examples/mcp/workflow.py --account-plan coinbase ETH-USD > coinbase.plan.json
python examples/mcp/workflow.py --account-plan kraken XETHZUSD > kraken.plan.json
python examples/mcp/workflow.py --account-plan robinhood BTC-USD > robinhood.plan.json
python examples/mcp/workflow.py --account-plan alpaca AAPL > alpaca.plan.json
python examples/mcp/workflow.py --account-plan binance ETHUSDT > binance.plan.json
python examples/mcp/workflow.py --account-plan okx ETH-USDT > okx.plan.json
python examples/mcp/workflow.py --account-plan bybit ETHUSDT > bybit.plan.json
python examples/mcp/workflow.py --account-plan hyperliquid ETH > hyperliquid.plan.json
```

These readers are experimental. Their HTTP tests use simulated responses.
Check access with a dedicated read-only grant. Keep credentials out of
plans, command history, browser fields and screenshots. Supply the variables
to the local process through your secret manager. Run one account per process.

| Reader | Supported symbol examples | Local configuration and upstream scope |
|---|---|---|
| Coinbase Advanced Trade | ETH-USD, BTC-USD | `COINBASE_KEY_NAME` and `COINBASE_PRIVATE_KEY` with view permission for [List Fills](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/orders/list-fills). The reader signs each request. You can supply a fresh `COINBASE_VIEW_JWT` instead, which it does not refresh. |
| Kraken Spot | XETHZUSD, XXBTZUSD | `KRAKEN_API_KEY` and base64 `KRAKEN_API_SECRET` with query closed orders and trades permission for [TradesHistory](https://docs.kraken.com/api/docs/rest-api/get-trade-history/). The provider defines this read as POST. Use a dedicated key with a millisecond nonce. |
| Robinhood Crypto | ETH-USD, BTC-USD | `ROBINHOOD_API_KEY` and `ROBINHOOD_PRIVATE_KEY` with the base64 32-byte Ed25519 seed for [v1 order history](https://docs.robinhood.com/crypto/trading/). Only filled crypto orders are requested. This excludes securities and pending orders. |
| Alpaca | AAPL, MSFT, SPY | `ALPACA_API_KEY` and `ALPACA_API_SECRET` for account FILL activity. The connector filters the account page to one symbol. |
| Binance Spot | ETHUSDT, BTCUSDT | `BINANCE_API_KEY` and `BINANCE_API_SECRET` for signed trade history. Keep each window within 24 hours. |
| OKX Spot | ETH-USDT, BTC-USDT | `OKX_API_KEY`, `OKX_API_SECRET` and `OKX_PASSPHRASE` for fills history. A fee charge becomes a positive cost, a rebate a negative cost. |
| Bybit linear | ETHUSDT, BTCUSDT | `BYBIT_API_KEY` and `BYBIT_API_SECRET` for trade executions. The mapping leaves the fee currency unknown. |
| Gemini | ETHUSD, BTCUSD | `GEMINI_API_KEY` and `GEMINI_API_SECRET` with an auditor role for past trades. A request cannot state an end, so a window with more than 500 trades fails. |
| Bitget Spot | ETHUSDT, BTCUSDT | `BITGET_API_KEY`, `BITGET_API_SECRET` and `BITGET_PASSPHRASE` for spot fills. |
| KuCoin Spot | ETH-USDT, BTC-USDT | `KUCOIN_API_KEY`, `KUCOIN_API_SECRET` and `KUCOIN_PASSPHRASE` for fills. |
| Gate Spot | ETH_USDT, BTC_USDT | `GATEIO_API_KEY` and `GATEIO_API_SECRET` for personal trades. |
| Deribit | ETH_USDC-PERPETUAL, BTC_USDC-PERPETUAL | `DERIBIT_CLIENT_ID` and `DERIBIT_CLIENT_SECRET` with trade read scope. Trades older than a day come from Deribit's historical set. |
| dYdX | ETH-USD, BTC-USD | `DYDX_ADDRESS` is the public account address. Reads every subaccount, or one when you set `DYDX_SUBACCOUNT`. The indexer blocks some regions. |
| Hyperliquid | ETH, BTC, SOL | `HYPERLIQUID_USER` is the public account address for user fills by time. Includes fees and closed P&L on these USDC-settled perpetuals. No signing key. |
| Lighter | BTC, ETH, SOL | `LIGHTER_ACCOUNT` is the public account index. Lighter does not state the fee here, so it is left out. |
| GMX on Arbitrum | BTC, ETH, SOL | `GMX_ACCOUNT` is the public account address. Reads four pools per asset. A fee is reported only when it was paid in native USDC. Profit appears when a position shrinks. |

Check a key before you use it. The answer is `read_only`, `can_act` or
`unknown`, and the key itself is never printed.

```bash
python examples/mcp/workflow.py --check-key coinbase
```

Review the plan before use. Change `integration_id` and, for fills,
`correlation_namespace` to opaque account-specific labels. Keep them
stable across reads. Reuse a namespace across readers only when they
use the same upstream event identifiers for the same account.

The history readers request one instrument for the last 24 hours and
reject windows over 100 records or ten pages. They never follow an
upstream redirect. Use a shorter window for active accounts. The CLI
can preview a bounded range before you connect the bridge. The following
two commands contact the selected provider when you run the preview
or choose the configured tool in Explore.

```bash
python examples/mcp/workflow.py --plan kraken.plan.json --backfill 2026-06-01T00:00:00Z 2026-06-02T00:00:00Z --hours 1
python examples/mcp/graph_server.py --origin http://localhost:5175 --plan kraken.plan.json
```

**Check fee coverage before comparing costs.** Raw Kraken and Coinbase
history can lack a verified commission asset. Those generated plans retain
the amount and show a missing unit. If the source guarantees a single fee
asset for every row, add `"metric_units": {"trading_commission": "USD"}`
inside `feed` using the verified unit. Never infer it from the pair.
If assets vary, use a reviewed export or MCP reader with per-row units.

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
| `kraken` | Trades keyed under `result.trades` with trade ID, pair, time, price, size, fee and a verified added `fee_asset` |
| `coinbase` | Advanced Trade fill rows under `fills`, including product, price, size, commission and a verified added `fee_asset` |
| `alpaca`, `ibkr` | Alpaca trade activity and a normalized Interactive Brokers fill export |
| `binance`, `okx`, `bybit`, `kucoin`, `gemini`, `bitget` | Sample spot fill responses or normalized exports for each venue |

The Kraken and Coinbase **export** examples expect a normalized
`fee_asset` field. Binance, KuCoin, Gemini and Hyperliquid use
`commissionAsset`, `feeCurrency`, `fee_currency` and `feeToken` respectively.
In each case `metric_unit_paths` selects the unit field and `unit_aliases`
maps approved source values. Unknown values stop the preview. Set
`fills_only` only when every row is a completed fill. For mixed lifecycle
data map explicit statuses with `stage_path` and `stages`.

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
Choose **Participant** and **Reported role**, then **Add role** for
each additional assignment supported by every record in the batch.
For example, select an execution agent as subject, a human requester,
and the same wallet as both wallet and payer. Each role can be assigned
once. Changing the subject clears the assignments. The wallet role requires
a wallet vertex. Human links require current `financial_activity` consent.
For a single private record you can paste a previous 32-character
receipt ID into **Prior receipt**. Aether checks present access and a
shared participant. Confirm the relationship from the source first.

The import stops on the first failed receipt. Unchanged rows can be
retried. Each preview accepts up to 100 rows. Use the SDK for multiple
accounts, larger windows, per-row roles or per-row links. The account
fixtures have no preassigned identities. For a **CLI** import add the
explicit private lookup described below before using `--send`.
An export retains its import channel. The built-in public bridge tools
report their MCP path. Use one intake path per stream to avoid counting
parallel reports of the same underlying event.

## Map a source that is missing from the library

In **Explore → Pull from MCP**, open **Map another MCP tool or JSON export**.
The form creates a local JSON plan. It works without a bridge token.
Enter field names and short aliases only. Keep upstream credentials, raw
records and account numbers on the connector machine.

### Run an offline check

Choose **Try synthetic fills**, review the two metrics and download the
plan as `custom.plan.json` beside `sample-fills.json` in the extracted
starter folder. The kit includes the same plan as `sample.plan.json`.
After installing the SDK, run either check from the starter folder.

```bash
python examples/mcp/workflow.py --check-plan sample.plan.json
python examples/mcp/workflow.py --check-plan custom.plan.json
```

Expect one private record, one mapped status, no missing units and no
shared reference. The example maps `complete` to `filled` and reads a
0.05 ETH quantity and a 0.20 USD commission. Changing the commission asset
to another code should fail the check. Use a test tenant for synthetic
imports. For a repository checkout, the included plan is at
`examples/mcp/sample.plan.json` relative to `packages/sdk/python`.

### Use a different tool or export

1. Clear the example. Choose **Local JSON export** for one approved file
   beside the downloaded plan. For **Read-only MCP tool**, set `MCP_URL`
   and optionally `MCP_TOKEN` in the local terminal, then run
   `python examples/mcp/workflow.py --discover MCP`. Review the tool
   permissions yourself. Paste one discovery output line to suggest field
   paths, or enter the read tool name manually. The server may omit its
   output schema. The form never calls the server.
2. Choose private for a single account or public for market context.
   Keep the same opaque stream alias for retries. Separate accounts and
   networks that reuse IDs. Choose an activity and category.
3. Set the rows pointer and choose `list` for an array, `object` for one
   record or `values` for the values of a keyed object. Each record must
   contain its own stable ID. For `/result/fills/0/commission/amount`,
   select list, rows `/result/fills` and metric path `/commission/amount`.
   Use a comma-separated composite ID for multiple fills or stages on
   one order. Include a unique event or revision key. Map the event
   time with a timezone or Unix seconds or milliseconds.
4. Map up to 24 metrics using decimal strings or integers. Use fixed
   units and dimensions only where every row supports them. A unit path
   verifies one allowed code across dynamic fields. One source status
   can map to one graph stage in the form. Split mixed streams or edit
   the SDK mappings locally for additional statuses and unit aliases.
   Only map shared references when both providers identify the same
   event. Market context cannot carry those references.
5. Add a response cursor and its input argument for paginated tools.
   Optional start and end arguments apply to SDK backfills. Review and
   save the plan in the starter folder. Add required read filters in
   `custom.arguments` locally. Keep credentials in the connector.
6. Run the check below and inspect its counts. Then start the bridge
   with the origin shown in Explore. Connect and choose the source
   ending in **(custom)**. Preview, verify every row and assign supported
   participants before confirming. Restart the bridge after plan edits.

```bash
python examples/mcp/workflow.py --check-plan custom.plan.json
python examples/mcp/graph_server.py --origin http://localhost:5175 --plan custom.plan.json
```

The check reads the configured sources and may consume provider quota.
A public reader waits up to 30 seconds when its source asks for a pause, tries
three times and then reports the limit. GitHub often refuses anonymous reads of
its security advisories from shared addresses: set `GITHUB_ADVISORIES_TOKEN` to
a token without any permission. Only that reader sends it, only to GitHub.
It sends nothing to Aether. It prints counts and fixed status codes.
Only `ok` for every source returns exit code zero. An `empty` source
returned no rows. For `review`, check missing units and overlapping
identities across streams. For `failed`, narrow the read for `record_limit`,
fix duplicate keys for `repeated_identity` or check access, arguments
and mappings for `read_or_mapping`. A graph plan supports 1–50 readers
and 100 records per reader. The bridge also rejects repeated identities
within one plan reader. A successful read cannot prove complete history,
correct attribution, consent, or API acceptance. The bridge reads again
when you preview. Use the SDK for larger batches and per-row identities.

### Draft a connector from an API schema

Save the provider's OpenAPI document on your machine. JSON works as is. For
YAML install `python -m pip install ".[openapi]"`. The first command lists GET
operations. The second drafts a plan. The included sample needs no account.

```bash
python examples/mcp/workflow.py --openapi examples/mcp/openapi.sample.json
python examples/mcp/workflow.py --openapi examples/mcp/openapi.sample.json --operation listTransfers --provider demo_payments --env PAYMENTS --category payment > payments.plan.json
```

The plan goes to the file. The questions you must answer stay in the terminal.
A schema gives the shape of a field and says nothing about its meaning. The
draft never guesses a unit, an actor or a shared reference. Add them to `feed`
after checking the provider's documentation. When several fields could match,
name one with `--rows`, `--id`, `--time` or `--metric NAME=POINTER`. Only fields
declared in the document are accepted. The address in the document is shown
for review and never contacted. Set it yourself as `PAYMENTS_URL`.

For GraphQL, fetch the schema from your own endpoint or save it as a file.

```bash
export INDEXER_URL=https://hub.snapshot.org/graphql
python examples/mcp/workflow.py --graphql-schema INDEXER > schema.json
python examples/mcp/workflow.py --graphql schema.json
python examples/mcp/workflow.py --graphql schema.json --operation votes --provider snapshot --env INDEXER --activity vote --metric voting_power=/vp > votes.plan.json
```

This query has no filter, so it pages through every vote and stops at the
100-record preview limit. In `votes.plan.json` remove `page`, set
`"arguments": {"first": 5, "skip": 0}` and run
`python examples/mcp/workflow.py --check-plan votes.plan.json`. For real use,
edit the query to filter by the proposal or account you follow.

The draft requests only mapped fields. The reader accepts exactly one query.
It rejects mutations, subscriptions and answers that contain errors.

Credentials for these readers come from the environment prefix. `_TOKEN` is a
bearer token, `_BASIC` is `user:password` and `_API_KEY` uses `X-API-Key` or the
header named in `api_key_header`. For a source with page numbers or offsets
instead of cursors, set `page` beside `reader`, for example
`{"arg": "page", "start": 1, "step": 1, "size": 100}`.

For OAuth, set `_OAUTH_URL` to the provider's HTTPS token address with
`_CLIENT_ID` and `_CLIENT_SECRET`. The reader requests a token when it needs one
and again before it expires. `_OAUTH_SCOPE` is optional. Set
`_OAUTH_CLIENT_AUTH=post` when the provider wants the client details in the
request body. For a user grant, set `_REFRESH_TOKEN_FILE` to a private file that
holds the refresh token. The reader saves a rotated token there, and collectors
on one computer that share the file take turns. On Windows, give each collector
its own token. You obtain the
first grant from the provider yourself. The same variables work for REST,
GraphQL, streams and MCP servers.

### Read a database or warehouse

One `SELECT` over SQLite, PostgreSQL or DuckDB can feed the graph. Install
`".[warehouse]"` for the last two. Save this as `ledger.plan.json` and adjust it.

```json
{
  "ledger": {
    "reader": "sql",
    "env": "LEDGER",
    "query": "SELECT id, at, amount, status FROM ledger WHERE at >= :start AND at < :end",
    "feed": {
      "provider": "my_ledger", "integration_id": "my-ledger-v1", "server_name": "sql",
      "tool_name": "ledger", "category": "payment", "activity": "transfer", "rows": "",
      "id_paths": ["/id"], "timestamp": "/at", "metrics": {"amount": "/amount"},
      "metric_units": {"amount": "USD"}, "stage_path": "/status", "stages": {"paid": "settled"}
    }
  }
}
```

```bash
export LEDGER_DSN=postgresql://reader@localhost/finance
python examples/mcp/workflow.py --plan ledger.plan.json --backfill 2026-06-01T00:00:00Z 2026-06-02T00:00:00Z
```

Bind the window with `:start` and `:end`. Leave both out for a query without
a window and run `--check-plan`. A file database uses an absolute path such as
`sqlite:///data/ledger.db`. Connections open read-only, stop after 30 seconds
and return at most 10,000 rows. Use a database login limited to reading as
well, because a text check cannot replace permissions. Store money as decimal
or text. Floating-point amounts are refused. For Snowflake, BigQuery or
another driver, call `register_warehouse("LEDGER", connect)` in Python and set
a statement timeout in that driver. Aether cannot stop its queries.

### Follow a live stream

```bash
python examples/mcp/workflow.py --stream-plan coinbase BTC-USD > stream.plan.json
python examples/mcp/workflow.py --check-plan stream.plan.json
python examples/mcp/workflow.py --plan stream.plan.json --subscribe
```

Coinbase, Kraken and Hyperliquid publish trades without a login. A preview
collects up to 50 trades in 20 seconds and fails if the source skips a
sequence number. `--subscribe` keeps running, reconnects with a growing delay
and reports a skipped sequence or disconnect. It stops after 20 failures in a
row. A minute of stable connection starts that count again. It never fills in the missing
trades. Use a history reader for that. Hyperliquid sends no sequence number,
so a gap there cannot be detected.

Use `bybit_liquidations BTCUSDT` for forced liquidations. Each row has a
quantity and a bankruptcy price. It leaves out the side, and has no ID from the
venue, so identical liquidations in one millisecond count once. The format
follows Bybit's documentation and has not been read live.

For your own stream set `env`, a reviewed `subscribe` message and `match`, the
fields that identify a record message. Put a login message in the environment
as `_LOGIN`. Set `AETHER_STREAM_TRUST_ENV=1` only for a trusted proxy.

### Take a snapshot of positions, margin and balances

```bash
python examples/mcp/workflow.py --position-plan hyperliquid positions > positions.plan.json
python examples/mcp/workflow.py --position-plan kraken balances > balances.plan.json
python examples/mcp/workflow.py --plan positions.plan.json --watch 300
```

| Snapshot | Venues |
|---|---|
| `positions` | Hyperliquid, Binance, Bybit, OKX, Deribit, dYdX, Lighter and Alpaca |
| `balances` | Coinbase, Kraken, Binance, Bybit, OKX and Alpaca |

These readers use the same credentials as account history and were tested
with simulated accounts. A venue gives only the current state, so a snapshot
cannot be backfilled. Repeat it to build history. An `ACCOUNT` row states how
many positions or assets the venue returned. A later report can then show
that a position closed. Unlisted instruments are counted and left out.

A positions snapshot covers one part of some venues: Binance USD-M futures,
OKX swaps, Bybit linear and inverse contracts, and Hyperliquid's main
perpetuals. Other products there are neither read nor counted. Deribit covers
every currency and dYdX every subaccount of the address. When two dYdX
subaccounts hold the same market, the snapshot stops, because one report cannot
describe both. Set `DYDX_SUBACCOUNT` to a number and read each one with its own
`subject_alias`.

### Follow a payment from authorization to refund

```bash
python examples/mcp/workflow.py --payment-plan stripe > payments.plan.json
```

Set `STRIPE_READ_KEY` to a restricted key (`rk_`) that can read events. A full
secret key is refused. Stripe keeps events for 30 days. Each authorization,
capture, refund, dispute and chargeback becomes its own report joined by the
charge. A capture stays a capture. Only a bank or payout record can show
settlement. This reader was tested with simulated events.

Run `python examples/mcp/check_connectors.py` to exercise a drafted plan, a
local database with a correction and a local stream without any account.

### Follow transfers through a wallet or payout provider

```bash
python examples/mcp/workflow.py --transfer-plan bridge > transfers.plan.json
```

| Provider | Local configuration |
|---|---|
| Privy | `PRIVY_APP_ID`, `PRIVY_APP_SECRET` and `PRIVY_WALLET_ID`. Name the network and asset after the provider, for example `--transfer-plan privy base usdc` |
| Bridge | `BRIDGE_API_KEY` with read scopes |
| Circle Wallets | `CIRCLE_API_KEY`, restricted to reading |
| Fireblocks | `FIREBLOCKS_API_KEY`, `FIREBLOCKS_PRIVATE_KEY` for a Viewer and `FIREBLOCKS_REGION` as `us`, `eu` or `eu2` |

Each state of a transfer becomes its own report, joined by the transfer. An
amount in an asset the reader does not know is counted and left out. Circle
assets are recognized by their contract, since anyone can reuse a symbol.
These readers were tested with simulated responses.

### Suggest fields or connect an HTTPS reader

In **Map another MCP tool or JSON export**, select the MCP reader and
load the discovery output. If **Suggest fields from schema** appears,
review the proposed row list, event ID, time, metrics and paging inputs.
Ambiguous keys stay blank. Supply units, roles and any required arguments
yourself. Keep an upstream transaction reference separate from the receipt
ID Aether returns. For a rail, map authorization, capture, settlement and
refund as distinct records. Only share a reference when the source guarantees
it describes the same event. Preserve prior receipts for lifecycle changes.

For an API without a suitable tool, select **HTTPS GET resource**.
Try the included public Coinbase ticker plan first.

```bash
export TICKER_URL=https://api.exchange.coinbase.com/products/ETH-USD/ticker
python examples/mcp/workflow.py --check-plan examples/mcp/rest.plan.json
python examples/mcp/graph_server.py --origin http://localhost:5175 --plan examples/mcp/rest.plan.json
```

Set a query-free HTTPS URL in the local prefix's `_URL` variable.
Optional `_TOKEN` and `_API_KEY` values supply a bearer token and
X-API-Key. Use a dedicated prefix and review the target before adding
credentials. Put non-secret filters in `arguments`. A cursor is passed
as a parameter to the same URL. Redirects, repeated cursors, more than
ten pages or a page over 8 MiB stop the read. Only enable
`AETHER_REST_TRUST_ENV=1` or `AETHER_CHAIN_TRUST_ENV=1` for a trusted local
proxy and certificate environment. Use a specific adapter or a reviewed
MCP server for custom authentication, streaming or other protocols.

## Investigate a person, agent or wallet

On the advanced graph select an existing actor and choose **Investigate
finances**. Start with **Financial footprint**. Choose **Enrich from MCP**
to bring a missing account into the same graph. Check the selected actor
against the account before confirming. A public sample stays independent
even if you started from a wallet.

For example, start with a human requester and an agent. Import their
authorized tool-cost records, then their exchange fills. Compare the two
actors to find co-reported instruments. Look at **Delegation audit** for
dated delegation evidence. Follow an exact receipt to check the source
and earlier reports. **Check market at event** requires a matching
instrument and public data already received by that time. A receipt
that specifies currency or network also requires those dimensions to match. A backfill saved
today cannot tell you what Aether knew yesterday.

Open **Explore activity across sources** after an investigation.
Select a receipt dot in **Timeline** to focus the graph. **Flow links**
shows explicit prior receipts or shared references among visible reports
with a common actor. **Exposure** counts reports per source. It cannot
estimate portfolio value. Compare discrepancies in roles, amounts and
units before relying on matching reports.

Net flow uses signed `net_flow` values for the primary subject. Totals
stay separate by provider, network, instrument and unit. Only booked
source reports with a unit and a unique reference qualify. Reversals
and repeated claims in the scanned evidence can exclude values. Check
the reported gaps and time range. Never add paginated totals together.

Choose a graph perspective to label matching series already on screen.
Capital flow, exposure, delegation, agent economics, liquidity, risk
indicators, provenance, evidence quality, time, networks and dependencies
each use the same receipts. Moving the time slider changes visible evidence.
Labels use the newest visible report in each series. A reversal can
replace a settled amount with its stage alone. When a metric is missing,
the graph leaves it blank. Isolate an earlier receipt to inspect its values.
Summaries still describe the current page. Set the known-by cutoff and rerun to
recompute them. Refresh after projection or expand graph filters if a
receipt is present but its series is missing.

In **Pull from MCP** you can also select a group of spot, perpetual,
liquidity, prediction or context readers. Refresh public previews every
minute while the panel is open. Pause and check the fixed preview before
confirming. Watching a preview never imports automatically.

### Analyse holdings, payments and capital

Ten analyses work on the same receipts. Choose one under **Investigation**.
Each table row links to the receipts behind it, and **Analysis result** labels
the matching graph objects. Try them with invented data first. The plan below
reads `story.json`, an invented day for one agent, its owner's customer and a
vendor. In `story.plan.json` replace the actor IDs under `subjects` with
existing ones from a **test** tenant. Preview it, then set the Aether variables
described below and add `--send`.

```bash
python examples/mcp/workflow.py --plan examples/mcp/story.plan.json
```

| Investigation | What it shows | What it cannot show |
|---|---|---|
| Portfolio | Latest reported holdings, account totals and concentration by unit | A value the source did not report. Units are never converted |
| Liquidation distance | Percent move to the liquidation price each venue reported, with scenarios from -30 to 30 percent | The effect of cross margin, funding or a changing liquidation price |
| Payment lifecycle | Authorized, captured, settled, refunded and disputed amounts per payment | Settlement of money that was only captured |
| Profitability | Booked revenue minus booked costs by source and cost | Savings and trading profit inside the net. Both are listed separately |
| Capital movement | Who paid whom, net of refunds, where later spending came from, and bridge legs on two networks that share a reference | Movements without a named payer and payee. Bridge legs without a shared reference are not matched. The direction of a bridge stays unknown unless the legs state it |
| Ownership and control | Relationships recorded in the graph, wallets, funders and payees that connect several agents, and actors that only appear together | Ownership from a shared report or wallet |
| Historical replay | The graph at up to 24 moments, and what Aether had received by each | Events no source reported |
| Unusual activity | Values, market moves larger than the usual step, gaps, bursts and new counterparties that differ from earlier reports | Fraud or intent |
| Risk propagation | A price change or the failure of one provider, followed through booked payments and recorded ownership for up to three steps | A forecast |
| Source completeness | Reports, gaps, missing units, corrections and freshness per source | Records a source never returned |

**Price change percent** applies to liquidation and propagation. Propagation
needs an instrument. To model a provider failure, leave the instrument empty and
name the provider. The result lists who relies on it and whether the reports
name an alternative. In a replay, drag **Replay the graph** to move
between moments. Expand the exclusions to see which receipts were left out
and why. Each result covers one scan of up to 500 receipts. Check for further
pages before treating a total as complete.

Bridge legs join by a shared reference. Aether shows a direction only when the
legs state it, because two networks do not share a clock. Report the sent amount
as negative and the received one as positive, or name the same person, agent or
wallet as payer on one leg and payee on the other. Otherwise the crossing lists
both networks with `direction_not_reported`.

## Build a source plan

In the extracted starter, after installing the MCP extra, try these offline.

```bash
python examples/mcp/workflow.py --catalog
python examples/mcp/workflow.py --template perp hyperliquid --network arbitrum-one > sample.plan.json
python examples/mcp/workflow.py --plan sample.plan.json
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --backfill 2026-06-01T00:00:00Z 2026-06-03T00:00:00Z --hours 24 --snapshot history.jsonl
python examples/mcp/workflow.py --replay history.jsonl
```

Use **Browse 222 source templates** to search by provider, activity or
metric. Each command generates a normalized example. Choose the actual
network for your data. The 32 network names are suggestions. A custom
network such as `eip155:8453` and a new lowercase provider slug also work.
Inspect `metric_units`, `stage_path`, `id_paths` and the timestamp. Keep
source precision. Confirm the units and field paths against actual data.
Generated templates include the chosen network in the integration ID
so that two chains can reuse the same source record number. Keep a distinct
integration ID for each account on that network. Preserve existing IDs on
previously imported streams to avoid creating new receipts on replay.
The generated fixture uses synthetic values and cannot be sent.

To turn the example into a real read, remove `result`, give each account
or query a unique integration ID and set the reader in its plan entry.

| Reader | How to connect |
|---|---|
| `rest` | Supply the approved HTTPS GET resource locally. For history, use two distinct ISO time argument names in `window_args`. |
| `graphql` | Draft a plan from a schema, or write one reviewed `query`. Set `env` and `next_cursor` with `cursor_arg` for paging. |
| `sql` | Set `env`, `query` and the matching `_DSN` variable. |
| `stream` | Generate a public trade plan, or supply `env`, `subscribe` and `match`. |
| `position` | Generate a positions or balances snapshot. It reads the current state only. |
| `payment` | Generate a payment event plan. |
| `chain` | Generate a network plan and supply a monitored address and node through the local environment. |
| `account` | Generate a private account plan using the commands above. The provider determines the fixed history endpoint. |
| `export` | Set `file` to a JSON file relative to the plan. Split files larger than 16 MiB. Use one account per graph tool. |
| `mcp` | Set `MCP_URL` to a trusted HTTPS server and optionally `MCP_TOKEN`. Run `python examples/mcp/workflow.py --discover MCP` to list advertised read-only tool names and fields. Review the tool yourself. Set `feed.tool_name`, `arguments` and optional `env` prefix for per-server credentials. Discovery never invokes tools. When the server publishes an output schema, `output_examples` shows up to 80 example JSON Pointers through six levels. Local `$defs` and `definitions` references and bounded schema alternatives can suggest nested fields. External references are ignored. Array index 0 illustrates a row. Inspect actual shapes before mapping. |
| `coinmarketcap` | Set `CMC_API_KEY` locally. The research plan asks for BTC and ETH in USD, including volume, rank and market cap. |
| `dune` | Set `DUNE_API_KEY` and replace the example query ID with your saved query in `arguments.query_id`. Return up to 100 Base rows with a timezone-aware `day`, `chain`, `users` and `flow_usd`. Match the network and units to your query. This reads saved results without running SQL. |
| `public` | Set `name` to a public source in the table below. These are already available in the graph bridge. |

Keep only the entries you have access to. Use a trusted local plan with
fixed arguments. Keep credentials out of configuration, prompts and logs.
The research example needs both keys if you keep both entries. Respect
upstream access rights, billing and retention limits.

```bash
python examples/mcp/workflow.py --plan examples/mcp/research.plan.json
python examples/mcp/graph_server.py --origin http://localhost:5175 --plan examples/mcp/research.plan.json
```

Stop the earlier bridge first. A bridge plan can expose 1–50 reviewed
readers of any kind in the table above, up to 100 records each.
Assign participants in the graph. Use the workflow CLI for per-row
identity aliases or prior receipts.

### Continue after an interruption

Run the offline example first. Two synthetic sources cover the same day.
One stops before acknowledging its second window. The next run retries only
that window. The third run has no work left. The example uses a temporary
directory and contacts no provider.

```bash
python examples/mcp/check_sync.py
```

To keep progress between your own runs, use the same checkpoint file and
start time. Try this command twice from the starter directory. The first
preview prints two reports. The second reports zero completed windows.
Status lines go to standard error. Keep state in a private local folder.

```bash
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --checkpoint demo.sqlite3 --backfill 2026-06-01T00:00:00Z 2026-06-02T00:00:00Z --hours 12
```

For a reviewed private history plan, set a fixed start time and use
`now` as the moving end. Adjust the example date and interval before
running. This preview contacts the account provider. Stop with Ctrl+C.

```bash
python examples/mcp/workflow.py --plan kraken.plan.json --checkpoint kraken-preview.sqlite3 --backfill 2026-06-01T00:00:00Z now --hours 1 --overlap-seconds 120 --watch 300
```

For unattended use, omit `--watch 300` and schedule the command with
your existing local scheduler. Use an absolute checkpoint path and a
single writer. To import into Aether, first map the subject and any
participants, set the Aether credentials as described below and add
`--send` with a **different checkpoint file**. A browser selection
does not grant permission to an unattended process. The SDK never
renews provider credentials. For Python applications use `sync_windows`
with a collector that returns `True` only after processing a whole window.

| Status | Meaning and next step |
|---|---|
| `current` | Completed through the target time, including successful empty reads. Upstream omissions and late data remain possible. |
| `retry` | The source failed or returned a partial window. Fix access or mapping errors and rerun. Other sources advance independently. |
| `backlog` | Reached 100 windows for this source in a cycle. Continue from the same file. A single run exits nonzero while sources have pending work. |

A checkpoint holds plan and destination fingerprints and completed times.
It contains no credentials or raw reports. Changing the plan, start time,
tenant, destination or configured MCP endpoint requires a separate file.
Keep the same account for each plan. Rotating an environment credential
does not identify an account change. Changing the window size is allowed.

Use a windowed MCP or HTTPS reader, chain or account history, or a reviewed export.
Fixture plans are preview-only. A checkpoint advances after all mapped
rows receive valid acknowledgements in send mode. A restart may resend
accepted rows from an unfinished window. Stable record IDs let Aether
acknowledge identical replays. For late arrivals, choose an overlap shorter
than a window. The first read in each advancing cycle rechecks that many
seconds. Data arriving later needs an explicit backfill. Choose a fresh
snapshot file for each run if also using `--snapshot`.

### Monitor progress and detect corrections

Checkpointed CLI reads audit each complete window before delivery.
Python callers can enable `audit=True` and receive the checked batch as
the fourth callback argument. The file also holds opaque record IDs,
times, fingerprints, pause state and health counters. Protect it as
sensitive metadata. Earlier checkpoints only gain coverage for windows
audited after the upgrade.

```bash
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --health demo.sqlite3 --stale-after 3600
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --health demo.sqlite3 --pause openai_agents_sdk
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --health demo.sqlite3 --resume openai_agents_sdk
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --checkpoint demo.sqlite3 --backfill 2026-06-01T00:00:00Z 2026-06-02T00:00:00Z --hours 12 --recheck
```

Aether cannot look at a collector that you run. Without more, a stopped one
looks like a source where nothing happened. Let it say how it is doing:

```bash
python examples/mcp/workflow.py --plan PLAN --health STATE --report-health --expect-every 7200
```

`--report-health` also works with a sending `--checkpoint` run. Aether keeps
the newest statement of each stream: state, times and counts, no rows and no
error texts. It shows in your source list, and turns `silent` when no new
statement arrives within `--expect-every` seconds (one day by default).
Remove a collector you took down with
`DELETE /v1/observability/mcp/collector-health/{integration_id}`.

Health reads the local file. A nonzero exit flags failed, stale or
behind-schedule active sources. Pause applies between windows. Read
`rows` for the last check and `late` and `empty_windows` for cumulative
counts. Use `--lag 1200` with a checkpoint ending at `now` for a 20-minute
delay. Adjust the lag for each chain. A completed fixed interval can
replay its trailing step with `--recheck`. Replayed records keep their IDs.

Use `require_nonempty: true` only for streams known to have activity.
For independent control totals, add an `expected_counts` object beside
`reader` with a count for every exact UTC window, for example
`{"2026-06-01T00:00:00+00:00/2026-06-02T00:00:00+00:00": 25}`.
Use fixed intervals without overlaps for this check. A mismatch, duplicate
identity, changed or missing previously observed record, failed read or
window above 10,000 records stops that source. Inspect the source and
resolve errors before retrying.

A source can restate a record. Without further options the window stops with
`changed_record` or `missing_record`. After reviewing the change, add
`--corrections` to a checkpointed run. Each changed record is submitted as a
new report that names the one it replaces. A missing record becomes a
`removed` report. Both receipts stay readable. Analyses use the latest and
list the earlier one as corrected. If sending stops half way, run the same
command again. When a record changed in between, the last correction Aether
received stands. A new record that keeps failing with HTTP 409 changed after
Aether accepted it. Add `--corrections` for it too.

```bash
python examples/mcp/workflow.py --plan ledger.plan.json --checkpoint ledger.sqlite3 --backfill 2026-06-01T00:00:00Z 2026-06-02T00:00:00Z --recheck --corrections
```

The first audited read also remembers the type of each mapped field. If a
mapped field disappears or changes type, the source stops with `schema_drift`
before anything is submitted. `--health` lists the fields. New unmapped
fields are reported and do not stop the source. Review the provider's change,
fix the plan if needed, then accept the new schema.

```bash
python examples/mcp/workflow.py --plan ledger.plan.json --health ledger.sqlite3 --accept-schema ledger
python examples/mcp/workflow.py --compare-plans old.plan.json ledger.plan.json
```

`--compare-plans` tells you whether an edited mapping changes record identity.
If it answers `needs_new_integration_id`, choose a new `integration_id` so old
and new records cannot collide. `rate_limited` means the provider asked for a
longer pause than one read allows. The window is retried on the next run.

A journal cannot detect omissions outside checked windows or prove
completeness without independent counts.

For an optional Linux user service, extract the starter to
`~/.local/share/aether-feeds`, install its `.venv-mcp` as above and
place your reviewed windowed plan there as `local.plan.json`. Create
a mode 0600 `~/.config/aether-feeds/reader.env` containing
`FEED_START=2026-06-01T00:00:00Z` adjusted to your range and the required
local variables. Review `examples/mcp/aether-feed.service` before copying it
into `~/.config/systemd/user/`. Run `systemctl --user daemon-reload` and
`systemctl --user enable --now aether-feed.service` in a running user
manager. The example previews only, discards report output and logs counts.
Use `systemctl --user disable --now aether-feed.service` to stop it.
Across reboots the service needs the user manager to start again.

### Watch, backfill, subscribe and replay

```bash
python examples/mcp/workflow.py --plan examples/mcp/markets.plan.json --watch 60 --cycles 2
printf '%s\n' '{"rows":[{"run":"run-01","at":"2026-06-01T12:00:00Z","cost":"0.00123","tokens":"120","status":"paid","bot":"a","by":"p"}]}' | python examples/mcp/workflow.py --plan examples/mcp/subscription.plan.json --subscribe
```

- Watch runs in the foreground. Choose at least 30 seconds between cycles.
  Omit `--cycles` to run until interrupted.
- Backfill slices a start-inclusive, end-exclusive UTC interval into at
  most 100 windows of 1–744 hours each. For an MCP history tool set
  `"window_args": ["start", "end"]` to two distinct, unbound ISO time argument names.
  Reserve the pagination cursor argument for pagination alone.
  File reads filter locally. Snapshot-only APIs cannot supply history.
- Subscribe takes one verified JSON page per line. Your receiver must
  authenticate webhook deliveries, check replay protection and decode RPC
  messages before piping data. Replace the sample aliases with authorized
  IDs. For an MCP subscription change the reader to `resource`, set
  `resource` to a reviewed URI and configure the HTTPS MCP server. This
  reads the initial JSON resource and refreshes on matching notifications.
  Reconnect after an hour of inactivity. Reconcile gaps against history.
- Snapshot creates a new private file. Replay reads it locally. Add
  `--as-of 2026-06-02T00:00:00Z` to include only observations captured and
  observed by that instant. A newer capture will correctly yield no rows.
  Protect stdout and files. Revoking server access cannot erase a local copy.
- CLI collection previews by default. With `AETHER_API` set to an HTTPS
  origin, `AETHER_KEY` and `AETHER_TENANT`, adding `--send` submits each
  mapped record, including future cycles. Check partial counts on stderr
  before retrying. Private submissions need an explicit identity mapping.

### Ask Aether through MCP

The Access Kit reads evidence already in the tenant. The local starter
bridge reads upstream providers. Use the Access Kit CLI with a configured
Aether identity or invoke its named MCP tools directly.

```bash
aether access invoke financial.footprint --input-json '{"subject":{"kind":"agent","id":"agent-17"}}' --json
```

The same read is available through an authenticated
`POST /v1/observability/mcp/intelligence` with the recipe name included.

```json
{"recipe":"compare","subject":{"kind":"agent","id":"agent-17"},"compare_to":{"kind":"human","id":"user-42"},"since":"2026-06-01T00:00:00Z","limit":40}
```

| Recipe | Access Kit MCP tool | Evidence |
|---|---|---|
| footprint | `get_agent_financial_footprint` | Subject activity, sources and measured costs |
| relationships | `get_human_agent_relationships` | Co-reported roles for a subject |
| wallet | `get_wallet_exposure` | A wallet's reported activity and balances |
| trace | `trace_payment_lineage` | Up to 12 explicit links starting at a receipt |
| compare | `compare_agent_performance` | Two subjects, overlapping instruments and costs by unit |
| delegation | `get_delegation_evidence` | Participants, dated delegations and whether a reported action fits the recorded grant |
| market | `get_market_context_at_time` | Public context, optionally anchored to a receipt |
| gaps | `get_observation_gaps` | Missing fields, stale samples and scan limits |
| outcome | `explain_financial_outcome` | Reported stage and predecessors. Causality remains unknown |
| cost | `get_agent_costs` | Attributed components, revenue and savings |
| exposure | `get_economic_dependencies` | Providers, instruments and tools |
| reconcile | `reconcile_financial_reports` | Agreement, conflicts and unresolved claims |
| portfolio | `get_portfolio_exposure` | Holdings, account totals and concentration |
| liquidation | `model_liquidation_risk` | Distance to reported liquidation prices and price scenarios |
| lifecycle | `get_payment_lifecycle` | Payment phases joined by reference |
| profitability | `attribute_profitability` | Booked revenue and costs by source |
| capital | `trace_capital_movement` | Booked movements between named parties and bridge crossings |
| control | `get_ownership_and_control` | Recorded relationships, shared wallets, funders and payees, and co-reported actors |
| replay | `replay_financial_history` | The graph at earlier moments |
| anomalies | `detect_financial_anomalies` | Differences from earlier reports |
| propagation | `model_risk_propagation` | A chosen price change or provider failure followed through recorded links |
| completeness | `check_source_completeness` | Coverage and quality per source |

The last ten return an `analysis` block with its method, sections and excluded
receipts. `shock` is a price change in percent from -100 to 1000 for
liquidation and propagation. Propagation needs `instrument`, or `outage` with
the name of the provider that fails. Completeness
without a subject checks public sources.

Use `subject` for private queries, `compare_to` for the second subject
and `receipt` for trace or outcome. Actor kinds are human, agent, wallet
and organization. Filter by provider, instrument, since, until and
`as_of` with zoned timestamps. Reads check current access and consent.
Each scan checks up to 500 receipts that name the subject, in import order.
Control and propagation scan every actor's receipts. Within that
scan, results use event time, newest first. Each page returns up to 40
reports by default and 100 maximum. **Next page** finishes the current
scan before advancing to earlier imports. Continue even through a page
with no matches when another page is available. **Previous page** reads
again with current permissions. Changing a filter starts a new search.

In MCP or the CLI, copy `next_cursor` into `cursor` and repeat the same
query, including the limit. Use `page_cursor` to reread a page. Stop
when `next_cursor` is absent. Cursors expire after one hour and bind to
the tenant and query. Restart after expiry. The known-by time stays
fixed but current consent is rechecked. Trace and outcome use explicit
receipt links and do not accept history cursors.

**Do not add page totals.** Comparisons and amounts describe the
returned page. Repeated charges and reversals are checked against the
accessible portion of the same scan. Related records in another scan
can change the interpretation. Corrections are the exception. Aether looks for
the correction of every report it shows, also when it names other actors or is on
another page. `correction_withheld` means that a correction names someone you
cannot see, so the shown value may be outdated. An older import can describe a newer
event. Review gaps, receipt IDs and source references. Unknown, partial
and withheld results cannot establish inactivity.

### Count an event once

Use a stable shared `correlation_namespace` and `correlation_paths` for
two systems that report the same event, as in `fixture.plan.json`.
Keep each original receipt. A matching reference, activity, stage,
dimensions and shared actor allow a comparison of metrics with matching
units. Corroboration means different providers reported equal comparable
values. They could still share a data source. Receipt integrity checks the
stored payload against its digest. Upstream authenticity remains a
separate responsibility.

Map `basis` to `source_reported`, `user_declared` or `inferred`. For cost
analysis supply `metric_units` for `inference_cost`, `tool_cost`, `x402_cost`,
`infrastructure_cost`, `gas_cost`, `trading_commission`, `funding_cost`,
`subscription_cost`, `revenue` or `savings`. Only source-reported settled,
confirmed or filled amounts with units count. An explicit payer receives
costs and a payee receives revenue. Without the corresponding role the
primary subject receives the amount. Savings belong to the primary subject.
A requester, operator or approver alone receives no amount.

Historical exchange and perpetual fill fields named `fee` and
`commission` count as `trading_commission` when eligible. Fees from
other activities stay separate. Two names for the same component on
one receipt are ambiguous and excluded. Expand **Why amounts were
excluded** to see the original field, receipt and reasons. Missing event
references limit duplicate detection. No receipt is rewritten. Resending a
changed mapping with the same record identity can return a conflict.
Do not duplicate historical receipts to repair a missing field.

Aether checks the accessible, filtered scan before applying the display
limit. With a shared event reference, activity and dimensions, a repeated
cost component across confirmation and settlement is excluded. A unique
component can still count. A matching reported reversal or removal excludes
that event. Check omitted receipts. Unlinked duplicates and reports outside
the scan or filters can still affect interpretation. Components stay
separate by unit and metric.

## Use the server SDK from Node

With Node 24 or newer, run `node examples/mcp/node-feed.mjs` from
the starter. It maps a synthetic agent request, reads an in-process MCP
tool and verifies a simulated receipt without contacting an account.

The shortest route from Node is to [let Aether read the
account](#let-aether-read-an-account-for-you). It needs no Python.

```ts
import { connectFinancialAccount, syncFinancialAccount } from '@olympuslabs/aether-server'

const request = async (method, path, body) => {
  const answer = await fetch(process.env.AETHER_URL + path, {
    method, body: body && JSON.stringify(body),
    headers: {'X-API-Key': process.env.AETHER_API_KEY, 'Content-Type': 'application/json'},
  })
  if (!answer.ok) throw new Error(`Aether answered ${answer.status}`)
  return answer.json()
}
const account = await connectFinancialAccount(request, {
  provider: 'bridge', label: 'Payouts', subject: {kind: 'agent', id: 'payout-agent'},
  values: {BRIDGE_API_KEY: process.env.BRIDGE_API_KEY},
})
console.log((await syncFinancialAccount(request, account.id)).state)
```

`listFinancialAccounts`, `changeFinancialAccount` and `disconnectFinancialAccount`
complete the set.

To map data yourself, the server SDK exports `mapFinancialPage`, `pullFinancialMcp`,
`submitFinancialReports` and `runFinancialWorkflow`. Use decimal strings
for private measurements. Supply your own authenticated session and
submission callback. For the fixed provider readers and checkpoint
operations, activate the installed Python environment and run this
from the extracted starter.

```bash
node --input-type=module <<'JS'
import {runFinancialWorkflow} from './examples/mcp/financial-feed.ts'
const result = await runFinancialWorkflow({
  starterRoot: process.cwd(), plan: 'sample.plan.json', mode: 'check'
})
console.log(result.results)
if (!result.ok) process.exitCode = 1
JS
```

Only pass trusted local paths. This helper starts an isolated Python
process and limits each output stream to 8 MiB. Use the streaming Python
CLI for larger batches. Sending requires an explicit `mode: 'send'`,
authorized subjects and the Aether credentials described below.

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

## Interpret public measurements

Explore labels a unit from the built-in public mapping with **(reader guide)**.
For example, in an ETH-USDT ticker, the price is in USDT and base volume is
in ETH. Funding ratios stay in their original scale. A ratio of `0.0001`
means 0.01 percent for the reported interval. Check the interval separately
for each venue before comparing. Bitcoin block weight uses weight units
(WU). An advisory rank is ordinal. Polymarket volume and liquidity display
**unit unconfirmed** because the mapping does not establish a denomination.

The guide applies when the declared reader, version, channel and dimensions
match a built-in public profile. Names alone cannot verify a provider.
Explicit metric units take precedence. Display labels never change stored
receipts, replay identity, costs or reconciliation. The SDK catalog includes
the same `measurement_guide` in `workflow.py --catalog`. Each reader lists
the provider, activity, profile and required dimensions. In the profiles,
`@currency` and `@instrument` refer to checked dimensions. A null unit means
unconfirmed. The guide describes public measurements only.

## Pull public data now

Run from the same directory. These read-only requests need no API key
and make no writes to Aether. The CLI sends JSON Lines to stdout and
coverage summaries to stderr. Choose one named source or run all 28.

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
| `gemini`, `cryptocom`, `gate` | Additional ETH spot snapshots | Bid, ask and venue measurements. Gate uses collection time |
| `dydx`, `okx_funding` | ETH perpetuals | Completed hourly candles on dYdX and OKX funding and interest rates |
| `solana` | Last seven Solana TVL samples | DefiLlama USD values |
| `aave`, `morpho`, `uniswap`, `pendle` | DefiLlama protocol TVL | USD snapshots at collection time |
| `polymarket`, `kalshi` | Up to three markets per venue | Instrument IDs, volume and liquidity or open interest |
| `sentiment`, `fx` | Alternative.me and Frankfurter | Seven Fear and Greed values and daily USD and GBP per EUR. The FX date maps to midnight UTC |
| `advisories` | Three GitHub advisories | Advisory ID and severity rank. Check applicability separately |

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

For a single-account CLI export without a field identifying the account,
set `"subject_alias": "desk-a"` inside the feed and use the same `subjects`
lookup. Only do this if every row belongs to that account. Choose either
`subject_alias` or `subject_path`. Both CLI runners refuse to submit private
records without a mapped participant or subject. The browser bridge
requires a feed with neither option so you can select the actor in Explore.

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
   delegation investigation also compares the reported action with what each
   grant allows: its period, amounts, daily limits and assets. Daily limits
   count the agent's other spending in the scan, also outside your filters.
   Money the agent received does not count. When agents share a budget, the
   answer is unknown unless this agent alone exceeded it. It answers
   inside, outside or unknown. An unavailable or undated relationship cannot
   establish authorization.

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
