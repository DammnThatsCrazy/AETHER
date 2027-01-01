# Financial observability coverage and verification

Aether links source reports to the graph a user already has. A person,
agent, wallet or organization can be attached to a private report through
explicit identifiers. Market samples provide context. A quote alone says
nothing about a person's holdings, an agent's instructions or a trade.

## Coverage at a glance

| Surface | Included | What the number measures |
|---|---:|---|
| Public reads | 28 | Preconfigured calls exercised against public endpoints |
| Credentialed research reads | 2 | Dune saved results and CoinMarketCap quotes. Tested with sample responses only |
| Account history readers | 16 | Coinbase Advanced Trade, Kraken, Robinhood Crypto, Alpaca, Binance, OKX, Bybit, Hyperliquid, Gemini, Bitget, KuCoin, Gate, Deribit, dYdX, Lighter and GMX. Simulated account responses. GMX fills of public accounts were also read live. No live private account grants |
| Transfer history | 4 | Privy, Bridge, Circle and Fireblocks. Simulated responses |
| Account snapshots | 14 | Positions at eight venues and balances at six. Simulated account responses |
| Payment history | 1 | Stripe charge and dispute events. Simulated responses |
| Public streams | 4 | Coinbase, Kraken and Hyperliquid trades, captured live. Bybit liquidations, built from the documentation and not read live |
| Connector types | 5 | OpenAPI and GraphQL drafts, REST, SQL over SQLite, PostgreSQL and DuckDB, and WebSocket |
| Blockchain history readers | 7 | Public mainnet reads on Bitcoin, Solana, Ethereum, Base, Optimism, Arbitrum and Polygon. The five EVM mappings track native USDC |
| Account examples | 11 | Private mappings exercised with synthetic records |
| Mapping library | 314 | Runnable normalized samples for 233 distinct source names across 34 profiles |
| Networks | 32 | Registry suggestions. The feed accepts custom network dimensions |
| Investigation tools | 22 | Read operations over existing tenant evidence. Ten return an analysis |
| Graph perspectives | 12 | Temporary labels on visible financial series |

These counts overlap. A name can occur in several profiles. The public and blockchain rows describe external reads. The generic
HTTPS example reuses Coinbase, already counted as a public source.
The verification run used local Aether services throughout.

## What the expanded connector verifies

| Area | Evidence and boundary |
|---|---|
| Schema suggestions | Nested read-tool fields can suggest the row list, ID, time, metrics, cursor and history inputs. Multiple candidate lists require manual review. No automated actor or unit assignment. |
| Account readers | Sixteen specific read paths. The examples include private-account simulations. Robinhood scope remains crypto orders. The Alpaca reader covers selected equities. |
| Generic HTTPS | The included ticker plan returned one public Coinbase record with two explicit units. A simulated two-page endpoint verified that opaque cursors cannot redirect requests. |
| Drafted connectors | A plan drafted from the Snapshot governance schema read live votes. The bundled OpenAPI sample drafts a transfer plan. Units, actors and references are left for a person to confirm. |
| Databases | SQLite, DuckDB and a local PostgreSQL 16 server. The reader refused deletes, stacked statements and a function that tried to write. |
| Streams | Live samples of 50 public trades from each of three venues. Local servers exercised gaps, reconnects and changed records. |
| Source changes | A changed row became a linked correction. A column that changed type stopped the source before submission. |
| Rate limits | Reads wait for a short `Retry-After` and otherwise stop the window for a later run. The public readers do the same. Tested with simulated responses. |
| Wallet history | Public protocol and burn address samples yielded 25 Bitcoin, 3 Solana, 46 Ethereum, 7 Base, 2 Optimism, 7 Arbitrum and 3 Polygon records. These snapshots used different windows. They cannot rank chains or establish account ownership. |
| History integrity | Replayed all 93 observations against an isolated API. No second graph mutations were queued. Tests also exercised missing and changed reports, late arrivals and independent count controls. |
| Financial interpretation | The wallet investigation returned seven unit-separated flow groups for a simulated local wallet binding. Shared references require a common participant. Contradictory roles and incompatible units are surfaced. |
| Node and Python | Matched mapped reports on 28 shared fixtures, including account, wallet, payment, agent and research examples. Node can map MCP directly and use the installed Python driver for fixed history readers. |
| Connected accounts | Aether can hold a read-only key and read 26 kinds of account itself, with no local process. Tests cover key refusal, gaps, corrections, consent, erasure and tenant isolation. Public Hyperliquid, Lighter and GMX accounts were read live through this path. |
| Operator controls | An audited SQLite checkpoint supports lag, pause, resume, health and explicit rechecks. The optional user service is a local preview template. Connected accounts have their own hourly worker, off by default. |
| Graph investigation | Browser exercise covered a requester, agent and wallet, receipt focus controls, timeline, report shares, comparison and trace. A replay left the USD 0.20 commission counted once. |

These results use an isolated graph with simulated actors. Public market reports
remain unassigned. The blockchain exercise used an explicit test-only binding
to check accounting. It makes no claim about a real person's relationship
to any public address. Direct readers have bounded instruments, retention
and response sizes. Provider mappings can extend coverage only when the
operator has permission and a compatible read interface.

## Public measurement coverage

All 28 fixed public readers have profiles in `measurements.json`, also
included in the SDK catalog. The graph shows matching display hints as
**(reader guide)**. It marks Polymarket volume and liquidity units as
unconfirmed. These hints describe the mapping, separate from the units
explicitly present on each receipt. Provider aliases do not prove origin.

## What the analyses show

`story.plan.json` describes an invented agent, a customer and a vendor. With the
agent's owner already in the graph, importing it into an isolated tenant gives results you can check by hand.

| Analysis | Result on the sample |
|---|---|
| Portfolio | USD 14,400 gross exposure, 66 percent in ETH, and 3,200.5 USDC kept separate |
| Liquidation distance | A fall of 13.2 percent takes ETH to its reported liquidation price |
| Payment lifecycle | Order 1 settles at USD 120 with USD 20 refunded. Order 2 captured more than was authorized and is flagged |
| Profitability | USD 95 revenue less USD 5.10 inference cost gives USD 89.90. USD 12 of savings stays outside |
| Capital movement | The agent received USD 1,000 after the refund and paid USD 250 |
| Ownership and control | One recorded owner. The customer and vendor only appear in the same reports |
| Risk propagation | A 20 percent ETH fall costs the agent USD 1,900 and reaches the vendor, which depends on it for 62.5 percent of reported income |

These figures follow from the invented records. They say nothing about how
accurate a real venue's reports are. The propagation is a scenario. It has no
probability and is not a forecast.

## Custom source coverage

**Map another MCP tool or JSON export** in Explore builds a local plan
for a source outside the catalog. The synthetic fill plan included in
the ZIP exercises nested fields, exact quantities, a checked fee currency
and explicit status. It adds no live provider to the counts above.

Run `python examples/mcp/workflow.py --check-plan sample.plan.json` in
the extracted starter. For your own graph plan, replace the file name.
The check reads up to 100 mapped records per reader and flags empty
results, missing units, overlapping identities and failed reads.
A successful check covers that read only. Access rights, completeness,
the meaning of every mapped field and attribution require separate review.

## What a user can pull

| Path | Included coverage | What access is needed |
|---|---|---|
| Explore → Pull from MCP | Custom tool and export mapping, local tool discovery, bounded preview, identity selection, confirmed import, receipts, Economic overlay and source inspection | Run the starter bridge locally, use an authorized Aether session and enable agentic and MCP observability |
| Live public reads | CoinGecko, Coinbase, Kraken, Bitstamp, Binance public data, OKX, Bitget, KuCoin, Deribit, Hyperliquid, mempool.space, Gemini, Crypto.com, Gate, dYdX, DefiLlama chain and protocol series, Polymarket, Kalshi, Alternative.me, Frankfurter and GitHub | Public endpoint access subject to regional limits, licensing, rate limits and availability |
| Brokerage and exchange accounts | Robinhood Crypto orders, Kraken trades, Coinbase Advanced Trade fills, Alpaca, Interactive Brokers, Binance, OKX, Bybit, KuCoin, Gemini and Bitget | Fourteen experimental history readers, account snapshots, single-account exports or authorized upstream read tools. Examples use synthetic inputs |
| Additional mappings | CoinMarketCap-style quotes, Dune-style aggregates, perpetual funding and fills, liquidity pools, Privy balances, chain transfers, Rail payouts, x402 requirements, card authorizations, bridge volume and a custom chain | Local fixtures run offline. Connect your own provider or dataset for real values |
| Relationship example | A person requests an action, an agent operates and a wallet participates in a declined x402 attempt | Two synthetic reports with explicit roles and a prior receipt. Live use requires verified local IDs and the actual earlier receipt |
| Custom data | JSON Pointer mappings for another chain, venue, payment network or platform, including paginated MCP tools, decoded REST, RPC, webhook and export results | Access, authentication, upstream verification, mapping, units and permitted retention remain source-specific |

A named SDK provider selects a label and category. It does not supply an
account login. The kit has no trading, execution or custody capability.
For providers without a compatible MCP tool, supply authorized JSON or
map a trusted GET resource or wrap their read API. The bridge accepts a single account mapping or a plan of up to 50 reviewed readers. Private account linking is explicit per batch.
No background polling of providers starts after an import.

## Account coverage and limits

In **Pull from MCP → Connect private account history**, select an
instrument to generate a local plan. Read the integration guide before
using any account. Each direct reader targets one instrument, uses local
credentials and stops above 100 rows or ten pages. There is no hosted
account binding. REST, GraphQL, stream and MCP readers can renew an OAuth token
from local credentials. Polling runs only in an
operator-managed process.

| Data path | Verification and limitation |
|---|---|
| Kraken and Coinbase raw history | Simulated private responses preserve commissions. When the fee asset is unknown, cost totals exclude the amount and the graph shows the reason. |
| Robinhood Crypto raw history | Simulated filled order history including a cursor. No equities, options or fee inference. |
| Kraken, Coinbase, Binance, KuCoin, Gemini and Hyperliquid examples | Six synthetic fills include explicit fee assets. SDK mapping, API ingestion, duplicate replay, projection and cost reads are exercised together. |
| Alpaca, Binance and OKX | Simulated equity fills and spot trades. Side and exact quantity are preserved. OKX fees use the cost sign convention. |
| Gemini, Bitget, KuCoin, Gate, Deribit and dYdX | Simulated fills. Request signing follows each venue's documentation and has never been accepted by a live account. |
| Position and balance snapshots | Simulated responses at ten venues. Field names come from public documentation. Only an empty Hyperliquid account was read live. |
| Stripe events | Simulated events. Requires a restricted read key. |
| Bybit and Hyperliquid | Simulated linear and perpetual executions. Hyperliquid includes closed P&L and fee currency. Bybit commission units remain unresolved. |
| Other account examples | Example field mappings only. Do not assume fee, lifecycle or historical coverage. |
| Private attribution | A browser batch can assign requester, operator, approver, principal, wallet, payer and payee once each. A single private row can link to an accessible earlier receipt. Per-row changes require the SDK. |
| Cost investigation | A missing unit or unconfirmed stage excludes a fee. The investigation shows the receipt and exclusion reason. Multiple names for one charge are ambiguous. Only explicitly linked events can be reconciled across sources. |

## Searchable template inventory

Use `python examples/mcp/workflow.py --template wallet privy` with any
profile and source pair below. Generated rows demonstrate the fields an
adapter must supply. Each owner must verify schema, licensing, identity,
instrument, amount, scale and time before use. The catalog is open to
additional source slugs.

| Profile | Scope | Source names |
|---|---|---|
| wallet | Private | privy, turnkey, dynamic, magic, safe, metamask, phantom, rabby, rainbow, coinbase_wallet, walletconnect, fireblocks, crossmint, zerodev, pimlico, coinbase_cdp, ledger, trezor, exodus, trust_wallet, backpack, argent, particle_network, unisat, keplr |
| wallet_policy | Private | privy, safe, turnkey, fireblocks, coinbase_cdp |
| payment_lifecycle | Private | stripe, adyen, braintree, checkout_com, square, paypal, worldpay, mollie, klarna |
| margin | Private | hyperliquid, binance, bybit, okx, deribit, dydx, alpaca |
| warehouse | Private | postgresql, duckdb, sqlite, snowflake, bigquery, redshift, databricks, clickhouse, trino |
| indexer | Private | the_graph, goldsky, subsquid, envio, ponder, bitquery, covalent |
| token_approval | Private | etherscan, metamask, safe, rabby, privy, turnkey |
| gas_sponsorship | Private | pimlico, alchemy, biconomy, zerodev, coinbase_cdp, gelato |
| staking | Private | lido, rocket_pool, eigenlayer, figment, kiln, jito |
| option | Private | deribit, robinhood, alpaca, interactive_brokers, tradier |
| corporate_action | Private | alpaca, robinhood, interactive_brokers, schwab, polygon |
| currency_conversion | Private | wise, airwallex, stripe, circle, kraken |
| settlement_batch | Private | stripe, adyen, checkout_com, marqeta, square |
| fiat_ramp | Private | moonpay, transak, ramp_network, coinbase, stripe |
| budget | Private | ramp, brex, openai, anthropic, aws, langfuse |
| rail | Private | rail, bridge, circle, moonpay, stripe_onramp, coinbase, transak, ramp_network, bvnk, zerohash, lightspark, coinbase_commerce, plaid, modern_treasury, wise, paypal, ach, sepa, wire, swift, fednow, rtp, lightning, pix, upi |
| card | Private | stripe, lithic, marqeta, ramp, adyen, brex, visa, mastercard, amex |
| perp | Private | hyperliquid, dydx, gmx, drift, jupiter_perps, aevo, lighter, paradex, vertex, aster, extended, binance, okx, bybit, deribit, kraken, coinbase_exchange, backpack, bitmex, apex, gains_network, synthetix, ethereal, variational, edge_x |
| broker | Private | alpaca, ibkr, schwab, fidelity, webull, etrade, etoro, robinhood, vanguard, tradier, tastytrade |
| venue | Private | robinhood, coinbase_exchange, coinbase, binance, okx, bybit, kraken, deribit, gemini, bitstamp, bitget, kucoin, gateio, crypto_com, uniswap, jupiter, cow_swap, one_inch, mexc, bitfinex, upbit, bithumb, bitmart, bitpanda, htx, bitmex |
| chain | Private | alchemy, helius, quicknode, infura, ankr, moralis, etherscan, blockscout, the_graph, dune, nansen, arkham, covalent, zerion, debank, bitquery, chainbase, tronscan, solscan |
| cross_chain | Private | wormhole, layerzero, across, stargate, debridge, cctp |
| x402 | Private | x402, coinbase_x402, payai, thirdweb |
| commerce | Private | ap2, acp, mpp, stripe, visa_agentic, mastercard_agent_pay |
| agent | Private | langgraph, crewai, openai_agents_sdk, mcp, anthropic, autogen, google_adk, langchain, langsmith, openrouter, bedrock, vertex_ai, llamaindex |
| outcome | Private | agent_app, mcp, crewai, openai_agents_sdk, langgraph |
| defi | Private | aave, morpho, uniswap, pendle, compound, maker, sky, curve, yearn, balancer, lido, eigenlayer, kamino, jito, raydium |
| prediction | Private | polymarket, kalshi |
| market | Public context | coinmarketcap, coingecko, tradingview, kaiko, defillama, dune, cryptocompare, pyth, chainlink, dex_screener, geckoterminal, messari, glassnode, santiment, alternative_me, frankfurter |
| network | Public context | dune, the_graph, etherscan, nansen, arkham, blockscout, mempool, alchemy, defillama |
| governance | Public context | snapshot, tally |
| news | Public context | newsapi, gdelt, cryptopanic |
| calendar | Public context | fred, ecb, trading_economics |
| security | Public context | github, nvd, forta, chainabuse |

## Named sources and networks

The Python API and TypeScript contract recognize the following financial
source labels for agent events. The generic MCP mapping also accepts new
provider names. These are classification counts, separate from live reader
coverage.

| Category | Labels | Sources |
|---|---:|---|
| blockchain | 12 | DefiLlama, mempool.space, Alchemy, Helius, QuickNode, Infura, Ankr, Moralis, Etherscan, Blockscout, The Graph, Dune |
| exchange | 26 | Robinhood, Alpaca, Interactive Brokers, Charles Schwab, Fidelity, Webull, E*TRADE, Gemini, Bitstamp, Bitget, KuCoin, Gate.io, Crypto.com, CoinGecko, CoinMarketCap, eToro, Binance, OKX, Bybit, Kraken, Deribit, Coinbase Exchange, Uniswap, Jupiter, CoW Swap, 1inch |
| payment | 12 | Rail, Bridge, Circle, MoonPay, Stripe Onramp, Coinbase, Transak, Ramp Network, BVNK, Zero Hash, Lightspark, Coinbase Commerce |
| perpetuals | 11 | Hyperliquid, dYdX, GMX, Drift, Jupiter Perps, Aevo, Lighter, Paradex, Vertex, Aster, Extended |
| wallet | 16 | Privy, Turnkey, Dynamic, Magic, Safe, MetaMask, Phantom, Rabby, Rainbow, Coinbase Wallet, WalletConnect, Fireblocks, Crossmint, ZeroDev, Pimlico, Coinbase CDP |
| x402 | 4 | x402, Coinbase x402, PayAI, thirdweb |

The chain registry includes 32 networks. Ethereum, BNB Chain, Avalanche C-Chain, Fantom, Gnosis Chain, Celo, Moonbeam, Arbitrum One, OP Mainnet, Base, Polygon PoS, Polygon zkEVM, zkSync Era, Linea, Scroll, Mantle, Blast, Mode, Unichain, Sei, Aurora, Solana, Bitcoin, NEAR Protocol, TRON, Sui, Aptos, Cosmos Hub, Osmosis, dYdX Chain, Hyperliquid, Monad.
Custom network dimensions in a feed require no registry change.

## Evidence and interpretation

- **Provenance.** Keep provider, integration, server, tool, intake channel,
  stable record digest, source time, receipt time and optional freshness
  window. Use a separate integration for each account or query. A shared
  series is not an identity join.
- **Measurements.** Use up to 24 decimal-string metrics per row with units
  in their names and dimensions for instrument, currency, rail and network.
  Preserve fee assets and distinguish USD from USDT. Public approximate
  samples are marked explicitly. Quotes from different times are unsuitable
  for simultaneous execution comparisons.
- **Relationships.** Existing tenant vertices and current human financial
  activity consent are checked before linking. A reported operator and
  requester can be compared with recorded delegation at the reported time.
  This comparison does not prove authorization for the specific action.
  Account roles and private values require a separate evidence read.
- **Lifecycle.** Separate intent, quote, approval, fill, settlement, denial,
  reversal and correction. A declined payment stays declined. Amount and
  timestamp coincidences cannot establish a prior receipt.
- **Coverage.** The graph shows bounded series and source links. The latest
  projected sample can represent many rows. A link can point at an earlier
  receipt. Filtered or paginated views may omit a series. Retain receipts
  for individual lookups. Empty, partial, stale and missing reads must not
  be interpreted as zero activity.

## Questions this evidence can answer

- **Who was involved?** Start with a footprint, a wallet or co-reported
  participants. Compare people and agents in the same window. Look for
  reported roles and delegation at the event time. Shared providers and
  instruments alone carry no implication of ownership.
- **What changed?** Trace a receipt through up to 12 linked observations.
  Check the outcome and the public samples already known by the event.
  Preserve cancellation, reversal and a corrected observation separately.
- **What did it cost?** Keep inference, tool, x402, infrastructure, gas,
  commission, funding, subscription, revenue and savings components
  separate by unit. Check omitted claims before comparing two actors.
- **What is missing?** Reconcile explicit shared references. Different
  providers can repeat the same upstream data. Agreement alone cannot
  establish truth. Receipt integrity checks storage consistency. Review
  coverage, freshness, consent and unverified relationships separately.

Each scan covers up to 500 receipts that name the subject. Control and
propagation scan every actor's receipts. Continue through older
imports with `next_cursor` or the graph page controls. A page can be empty
and still have a continuation. Totals and matches apply to the page.
Duplicate and reversal detection does not span scans. Never sum pages.
Each query returns
up to 100 reports and up to 100 pair comparisons. A historical cutoff
checks event and receipt times with present-day access. Reported amounts
may be approximate. Portfolio and profit analyses use reported values in
their own units. No automatic currency conversion, independent valuation,
causal inference or authorization decision is made.

## Continuation and recovery

- The PostgreSQL history check returns 505 same-time reports across six
  result pages. The API tests include empty scans, scope changes, new imports
  after the first page and revoked consent. Twenty financial tools can continue
  a search. Trace and outcome keep their 12-receipt limit.
- Run `python examples/mcp/check_sync.py` for the offline recovery exercise.
  Use `--checkpoint` with `--backfill` for a durable per-source position.
  Send and preview use separate files. Accepted rows may replay after an
  interruption. Scheduled collection requires a local process or scheduler.
- Checkpoints do not supply missing provider history or renew credentials.
  Reads still require the source to support the requested interval.

## Verification run

| Check | Evidence |
|---|---|
| Public collection | All 28 public readers returned 92 observations in one bounded run. Counts vary with upstream windows and availability |
| Local pipeline | 92 initial receipts, 92 duplicate replays, 35 latest series and 35 source links. Newest-first backfill and the permission-checked report for each series agreed on the latest values |
| Private simulation | All 11 account mappings and 12 base mappings submitted through a local tenant API with replay checks. Existing actor links were exercised with synthetic identities and consent |
| MCP transports | Local stdio quote round trip. Chromium called all 28 public tools and a synthetic Robinhood export through the Streamable HTTP bridge. Wrong-origin and wrong-token requests were rejected |
| Normalized templates | Generated all 314 synthetic examples, with and without a network. An earlier run ingested the first 233 in an isolated tenant. No upstream private accounts connected |
| Investigation | Local Chromium imported a synthetic Robinhood order, repeated the import, inspected the projected series, compared two identities and traced a receipt |
| Schedules and notifications | Local examples cover backfill, snapshot and replay. Tests use simulated upstream discovery, resource notifications and authenticated research responses |
| Browser flow | Component tests cover preview before submission, public isolation, human requester and agent subject, explicit confirmation, receipts and rejection of upstream identity injection |
| Backtest | 400 real Kraken ETH trades, used as simulated payments, were imported out of order with 40 retries and 16 corrections. Totals, fees and every replayed moment matched separate arithmetic. Liquidation scenarios agreed with later prices in all 1,224 simulated BTC, ETH and SOL positions, each held for a week. The first run flagged 7 to 9 percent of ordinary daily prices as unusual, so market values are now judged by their usual step. That left 1 to 2 percent |
| Boundaries | Local in-memory projection and test clients. No customer records, private brokerage credentials, live trading or production tenant writes. A running upstream service and compatible deployed Aether API are required for a hosted private import |

## QA follow-up

| Scenario | Expected result |
|---|---|
| One receipt names a requester, agent and paying wallet | Only the payer receives expenses. The payee receives revenue. A missing monetary role falls back to the primary subject. Co-reporting by itself gives no amount |
| Confirmation and settlement repeat a charge | A matched duplicate component is omitted even if the other record falls beyond the display limit. A distinct component can still count. Reversals and removals use the same event reference |
| Identical symbols on two networks | A market read anchored to a receipt checks its explicit currency and network as well as instrument and time. Generated plans separate integration IDs by network |
| Two fills within a millisecond | Labels preserve microsecond order. Quote currency is never automatically appended to volume or risk indicators |
| Private account export | Both CLI entry points require mapped actors before submission. The offline bridge test loads all 11 example accounts through a plan, plus a single Robinhood export |
| Graph user changes participant or workspace | A participant change requires a fresh role choice. Changing the advanced graph scope discards the open preview and receipt list |

The latest public run returned data from 27 of 28 readers. GitHub refused the
advisories request from the test network. That reader worked in the earlier
run described below. It now accepts a GitHub token, which the weekly check
uses. That has not run yet.

The earlier rerun used new responses from the 28 public readers. All 92 records
were accepted in an isolated tenant. Repeating them queued no new records.
The 35 series and 35 source edges agreed with the newest reports.

## Limits to know about

- Financial reports follow the tenant's event retention. There is no separate
  retention period per source.
- Withdrawing consent hides a person's reports from reads. An erasure request
  removes the reports that name them in any role.
- OKX liquidations arrive as nested lists that the stream reader cannot map.
- No private account has been read live, and nothing here is deployed.

## Repeat the checks

From the starter root, use a Python 3.11+ virtual environment. The first
runs after installation are offline, except `--live` and the final one, which
contact public sources. Capture the separate source summaries when comparing runs.

```bash
python -m pip install ".[mcp]"
python examples/mcp/run.py
python examples/mcp/run.py --config examples/mcp/accounts.json
python examples/mcp/run.py --config examples/mcp/relationship.json
python examples/mcp/run.py --stdio
python examples/mcp/check_bridge.py
python examples/mcp/check_connectors.py
python examples/mcp/check_connectors.py --live
python examples/mcp/workflow.py --catalog
python examples/mcp/workflow.py --plan examples/mcp/fixture.plan.json --snapshot evidence.jsonl
python examples/mcp/workflow.py --replay evidence.jsonl
python examples/mcp/run.py --public > reports.jsonl 2> coverage.jsonl
```

For a graph test, follow the integration guide. Confirm a public preview
in a test tenant, then inspect Economic → All. Replay the same export and
verify the duplicate count. Use a separate private mapping for a consenting
test person and agent. Confirm the exact roles on the report, then check
that the same metrics remain absent from the public graph sample.
