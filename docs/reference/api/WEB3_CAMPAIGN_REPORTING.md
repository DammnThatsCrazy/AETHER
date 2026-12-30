---
title: Web3 campaign reporting
slug: api/web3-campaign-reporting
section: reference
visibility: I
audience: [architect, dev-senior, ops]
status: experimental
since_version: "0.1.0"
canonical_owner: growth@aether
source_files:
  - services/api/journeys/measurement/web3_campaign.py
  - services/api/journeys/measurement/web3_receipts.py
  - services/api/journeys/measurement/refresh_web3.py
  - scripts/campaign/refresh_web3.py
  - services/api/ingestion/silver/dispatcher.py
  - services/api/ingestion/silver/projectors/web3_transaction_projector.py
  - services/api/value/valuation/repositories.py
  - services/api/tests/campaign/test_web3_campaign_snapshot.py
  - services/api/intelligence/analytics_automation/routes.py
  - packages/shared/campaign-exploration-contract.ts
  - apps/aether-web/src/pages/campaigns/web3-report.tsx
source_hashes:
  "apps/aether-web/src/pages/campaigns/web3-report.tsx": "sha256:0350f050f3e7eacb6451b759f8271d4406981149cd6c1da873427b0c4152635b"
  "packages/shared/campaign-exploration-contract.ts": "sha256:5322bb5712eba5348e16c7329eba01102c346f72bf59a3336e4c741e17b79302"
  "scripts/campaign/refresh_web3.py": "sha256:abe9a431753ca3a033f1941f74ef5df2299e0a1e022846abed04626fbbcef554"
  "services/api/ingestion/silver/dispatcher.py": "sha256:5199e9b530f90db3ddaee5ddcd3c56a63a0f76ddf3a8ebae2a18adf4b818e7e9"
  "services/api/ingestion/silver/projectors/web3_transaction_projector.py": "sha256:9287844517eb3188416dd7c926f35425d000d975241c47c7d3c0206222658ba0"
  "services/api/intelligence/analytics_automation/routes.py": "sha256:34c1df9875d972f67e098fa207f90408f63d7fc17a4f9e820cec5d6d2d48b945"
  "services/api/journeys/measurement/refresh_web3.py": "sha256:e036d3f11614c96a1a8c2ccf51b412dd13541ac8c04f96b778b1b5356f3d966d"
  "services/api/journeys/measurement/web3_campaign.py": "sha256:071ae26a2a389566a011974646f43410943b7540a24e2dee611b9add3aa83937"
  "services/api/journeys/measurement/web3_receipts.py": "sha256:5e46d9b81dbda11b7640e10fd546027179f3b6dca1a16ab4ec0c3a1bd72c0d89"
  "services/api/tests/campaign/test_web3_campaign_snapshot.py": "sha256:25cb6d0075fe91fb31e8461b21a87fcd55ef4b5952b6b6752aefc50b74eabe47"
  "services/api/value/valuation/repositories.py": "sha256:cf480e983492a1134e8890af372e98bb7c76107c8bde89c2d328c70ed73e35bc"
---

# Web3 campaign reporting

The development pilot measures ERC-20 transfers for a configured asset and
one direction of a deBridge Gate route between two EVM networks. It also
supports direct transfers to approved recipients on the source network.
The integration has local fixture coverage. It has no live provider sign-off.

## Data and attribution

Campaign 360 reads canonical Web3 activity within the selected half-open
interval and the tenant's eligible clicks in those sessions. The Web SDK
supplies wallet connections, network switches, disconnects and submitted transaction
hashes. The projector preserves session, wallet, app and dApp context. It uses
`messageId` or the browser event's `id` for replay protection. The async
worker awaits the canonical activity write and marks a failed projection for
retry. Explicit dApp and app IDs take precedence over the HTTP(S) hostname.
The fallback label omits credentials, port, path, query and fragment.
An event needs a network ID and a session shared with a resolved click.
The click and action must agree on profile ID, or on anonymous ID when
one side has no profile. Historical observations missing this context may
need replay from retained source events, subject to consent.

For the unpinned last-touch view, the last eligible click earns the whole
action. The latest active last-touch configuration sets the click lookback
(default 720 hours). Both the event and the source block must be inside the report interval.
The same campaign must qualify at the source block time. A later replay
outside that interval cannot earn the same principal again.

A connection and a transfer can belong to different campaigns. If a wallet
connects after a click on A and submits a transaction after a later click on B,
A keeps the connection and B receives the qualifying transfer. A hash-only
submission still requires a matching active connection for that actor,
session, network and app at submission time. A `switch_chain` observation
moves an active wallet to the new network without adding a connection. It
cannot establish or restore a connection by itself. Events are ordered by
event time. A disconnect or conflicting networks at the same timestamp
leave no active network until another connection is observed.

For hash-only submissions, the report also reads earlier wallet events for
the affected sessions within the same tenant. Connections, network switches
and disconnects before the window establish the starting state. These
earlier events add no sessions or connected wallets to the window. A report
with more than 10,000 matching earlier events returns `window_too_large`
because partial history could miss a disconnect.

Ties between campaigns remain unresolved. A conflicting campaign assignment
on the same transaction excludes the action. Wallet attribution describes
observed activity and makes no claim of causal influence or ownership.

| Measure | Rule |
|---|---|
| Connected wallets and sessions | Distinct normalized connecting addresses and distinct sessions with a connection |
| Active wallets | Unique initiating addresses with a qualifying finalized transfer, deduplicated across EVM networks |
| Converting wallets | Active addresses completing a configured recipient or bridge goal |
| Activation and conversion | Connected addresses that became active divided by connected addresses, and goal addresses divided by active addresses |
| Acquisition costs | Fully priced campaign spend divided by distinct active or converting wallets. Missing spend and filtered segments have no cost estimate |
| Volume | Sum of priced source principal amounts using token units and historical USD quotes, rounded once to cents |
| Price coverage | Priced actions divided by qualifying actions. Unpriced amounts remain visible in native units |
| Cross-chain actions | One source principal per matched and reconciled message. Destination receipts and relayers contribute no additional volume |

Undefined ratios and unavailable USD totals are null. Transfer volume has
no effect on gross revenue, net revenue or return on ad spend. Network and
app subtotals can share wallets. Use the top-level distinct count.

## Refresh procedure

Run the command from the repository root with backend dependencies available.
A migrated database, tenant read-only RPC endpoints for both numeric chain
IDs, an active asset registry, historical USD observations and tenant-scoped
interop messages are required for complete bridge results. The job reads
chains and writes local evidence and valuation snapshots. It never sends a
blockchain transaction. Application reads do not call RPC providers.

For chain-specific RPC connections, enable the tenant endpoint lookup
(`AETHER_ONCHAIN_TENANT_BYOK_RPC_ENABLED`) and configure `onchain_rpc:<chain_id>`
for both numeric IDs. A single default endpoint connected to one network
cannot satisfy both chain ID checks.

Create one trusted operations JSON file per tenant and source chain. The
following addresses are examples for tests only. Replace them with vetted
contract addresses and confirm the same asset and decimals on both sides.

```json
{
  "source": {"chain": 1, "token": "0x1111111111111111111111111111111111111111", "gateway": "0x2222222222222222222222222222222222222222", "confirmations": 12},
  "destination": {"chain": 8453, "token": "0x3333333333333333333333333333333333333333", "gateway": "0x4444444444444444444444444444444444444444", "confirmations": 12},
  "asset_id": "stablecoin:USDC",
  "decimals": 6,
  "fee_units": 1000000,
  "recipients": {"0x5555555555555555555555555555555555555555": true},
  "bridge_goal": true
}
```

The recipient boolean selects whether that direct transfer counts as a
conversion. Use only approved production-network contracts, never testnet or
spam tokens. The route requires a fixed fee in raw units, one transfer from
the sender to the source gateway, and one from the destination gateway back
to the same address. Other transfer patterns require their own policy and
tests. The modeled Gate logs index the asset and peer network. The source
`Sent` payload has three ABI words (submission ID, amount and nonce). The
destination `Claimed` payload has two (submission ID and amount). A missing
or extra word makes the receipt disputed. Avoid conflicting policies on
the same source chain.

```sh
python scripts/campaign/refresh_web3.py --tenant "$TENANT_ID" --route "$ROUTE_FILE" --last-hours 24
```

For backfill, replace the rolling window with explicit ISO timestamps using
`--start` and `--end`. Schedule overlapping windows after interop ingestion
to pick up late confirmations and bridge deliveries. Recheck the affected
window after a fork or corrected price. Each run replaces current evidence
for the tenant, source chain and transaction. Only one principal transfer
per receipt is supported. The evidence retains log indexes, block hashes,
message ID, applicable valuation ID, units received and fee. A missing
receipt, provider failure or changed block invalidates the previous amount
on recheck. A historical result remains as of its last refresh until then.

## Local verification

Use `TEST_PG_DSN` pointing at a migrated disposable PostgreSQL database.
Run `python -m pytest -n 0 tests/campaign/test_web3_campaign*.py` from
`services/api`. The database test creates an isolated schema with the
migrated column types and indexes, then drops it. It submits validated
events through the Silver worker and reads the campaign over in-process
HTTP. The test supplies fixture RPC responses and a historical price.
It checks pending and completed transfers, cross-tenant isolation, replay,
valuation persistence and withdrawal of volume on a changed block. The
same test reads profile history with and without campaign-read permission
and verifies that a stored proof for the linked chain is visible.

## Diagnosis and limits

- For missing wallet activity, check consent, session, identity, network,
  click eligibility and the requested window. Use a shorter window if the
  tenant exceeds 10,000 Web3 events, 10,000 clicks or 100,000 candidate pairs.
- For missing volume, inspect the exclusion counts. Retry unavailable
  evidence and confirm that the source event includes a matching sender or
  an active connection to the receipt sender. For submissions without a
  sender address, the connection must precede or coincide with submission
  for the same actor, session, network and app. A disconnect at the same
  time takes precedence. Check asset mapping, price freshness
  and tenant currency policy when the action is unpriced.
- For unmatched bridges, check the tenant's deBridge message and both
  network endpoints. Matching submission and deBridge asset IDs, correct peer networks,
  block hashes, confirmation thresholds, recipient and fee reconciliation
  are required. Off-chain validator signatures are outside this report.
- The command exits nonzero on malformed or unavailable receipt evidence.
  Review the reported pending, disputed and unpriced counts separately.
  No credentialed worker schedule or live scan is enabled by this change.
