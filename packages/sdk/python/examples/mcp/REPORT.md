# Financial observability coverage and verification

Aether links source reports to the graph a user already has. A person,
agent, wallet or organization can be attached to a private report through
explicit identifiers. Market samples provide context. A quote alone says
nothing about a person's holdings, an agent's instructions or a trade.

## What a user can pull

| Path | Included coverage | What access is needed |
|---|---|---|
| Explore → Pull from MCP | Local tool discovery, bounded preview, identity selection, confirmed import, receipts, Economic overlay and source inspection | Run the starter bridge locally, use an authorized Aether session and enable agentic and MCP observability |
| Live public reads | CoinGecko, Coinbase, Kraken, Bitstamp, Binance public data, OKX, Bitget, KuCoin, Deribit, Hyperliquid, mempool.space and two DefiLlama series | Public endpoint access subject to regional limits, licensing, rate limits and availability |
| Brokerage and exchange accounts | Robinhood Crypto orders, Kraken trades, Coinbase Advanced Trade fills, Alpaca, Interactive Brokers, Binance, OKX, Bybit, KuCoin, Gemini and Bitget | Reviewed single-account exports or a configured authorized upstream read tool. Examples use synthetic inputs |
| Additional mappings | CoinMarketCap-style quotes, Dune-style aggregates, perpetual funding and fills, liquidity pools, Privy balances, chain transfers, Rail payouts, x402 requirements, card authorizations, bridge volume and a custom chain | Local fixtures run offline. Connect your own provider or dataset for real values |
| Relationship example | A person requests an action, an agent operates and a wallet participates in a declined x402 attempt | Two synthetic reports with explicit roles and a prior receipt. Live use requires verified local IDs and the actual earlier receipt |
| Custom data | JSON Pointer mappings for another chain, venue, payment network or platform, including paginated MCP tools, decoded REST, RPC, webhook and export results | Access, authentication, upstream verification, mapping, units and permitted retention remain source-specific |

A named SDK provider selects a label and category. It does not supply an
account login. The kit has no trading, execution or custody capability.
For providers without a compatible MCP tool, supply authorized JSON or
wrap their read API. The graph panel accepts one reviewed additional
mapping per bridge process. Private account linking is explicit per batch.
No background polling of providers starts after an import.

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

## Verification run

| Check | Evidence |
|---|---|
| Public collection | All 13 readers returned 58 observations in one bounded run. Two CoinGecko assets, seven exchange samples, one Deribit snapshot, 24 funding samples, ten Bitcoin blocks and 14 daily DefiLlama samples |
| Local pipeline | 58 initial receipts, 58 duplicate replays, 14 latest series and 14 source links. Newest-first backfill and the permission-checked report for each series agreed on the latest values |
| Private simulation | All 11 account mappings and 12 base mappings submitted through a local tenant API with replay checks. Existing actor links were exercised with synthetic identities and consent |
| MCP transports | Local stdio quote round trip. Chromium called all 13 public tools and a synthetic Robinhood export through the Streamable HTTP bridge. Wrong-origin and wrong-token requests were rejected |
| Browser flow | Component tests cover preview before submission, public isolation, human requester and agent subject, explicit confirmation, receipts and rejection of upstream identity injection |
| Boundaries | Local in-memory projection and test clients. No customer records, private brokerage credentials, live trading or production tenant writes. A running upstream service and compatible deployed Aether API are required for a hosted private import |

## Repeat the checks

From the starter root, use a Python 3.11+ virtual environment. The first
five runs after installation are offline. The final run contacts public
sources. Capture the separate source summaries when comparing runs.

```bash
python -m pip install ".[mcp]"
python examples/mcp/run.py
python examples/mcp/run.py --config examples/mcp/accounts.json
python examples/mcp/run.py --config examples/mcp/relationship.json
python examples/mcp/run.py --stdio
python examples/mcp/check_bridge.py
python examples/mcp/run.py --public > reports.jsonl 2> coverage.jsonl
```

For a graph test, follow the integration guide. Confirm a public preview
in a test tenant, then inspect Economic → All. Replay the same export and
verify the duplicate count. Use a separate private mapping for a consenting
test person and agent. Confirm the exact roles on the report, then check
that the same metrics remain absent from the public graph sample.
