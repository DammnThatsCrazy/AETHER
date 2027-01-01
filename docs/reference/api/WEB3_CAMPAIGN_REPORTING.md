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
  - services/api/journeys/measurement/web3_actions.py
  - services/api/journeys/measurement/web3_policy.py
  - services/api/journeys/measurement/refresh_web3.py
  - services/api/journeys/campaign/web3_finance.py
  - scripts/campaign/refresh_web3.py
  - services/api/ingestion/silver/dispatcher.py
  - services/api/ingestion/silver/projectors/web3_transaction_projector.py
  - services/api/value/valuation/repositories.py
  - services/api/tests/campaign/test_web3_campaign_snapshot.py
  - services/api/intelligence/analytics_automation/routes.py
  - packages/shared/campaign-exploration-contract.ts
  - apps/aether-web/src/pages/campaigns/web3-report.tsx
  - apps/aether-web/src/pages/campaigns/web3-policy.tsx
  - apps/aether-web/src/pages/campaigns/web3-finance.tsx
source_hashes:
  "apps/aether-web/src/pages/campaigns/web3-finance.tsx": "sha256:f2295ec820b4d9acfc9efb5fa549240d18fdea38784341f06d2114ca4601e6a3"
  "apps/aether-web/src/pages/campaigns/web3-policy.tsx": "sha256:99e1b720bc55438c005ed4a88e4c51ef85835d1ad970c15663f5d130797905e7"
  "apps/aether-web/src/pages/campaigns/web3-report.tsx": "sha256:531e5aaaf6e14a6b0606fd4a553060712a737cc66c626b8b1f9cc60fdd4bd473"
  "packages/shared/campaign-exploration-contract.ts": "sha256:ea1a10da8f88cab6044887dfa32c091bfe1b307970d59b0a55dd06708ce8f451"
  "scripts/campaign/refresh_web3.py": "sha256:e11369d0e96d11970403eb78e6100ef9db7050ca4e9a35d2d0178d2d37d27efc"
  "services/api/ingestion/silver/dispatcher.py": "sha256:5199e9b530f90db3ddaee5ddcd3c56a63a0f76ddf3a8ebae2a18adf4b818e7e9"
  "services/api/ingestion/silver/projectors/web3_transaction_projector.py": "sha256:9287844517eb3188416dd7c926f35425d000d975241c47c7d3c0206222658ba0"
  "services/api/intelligence/analytics_automation/routes.py": "sha256:34c1df9875d972f67e098fa207f90408f63d7fc17a4f9e820cec5d6d2d48b945"
  "services/api/journeys/campaign/web3_finance.py": "sha256:15f757f1ab335a85a5fe65854e3318c0106fde5234b6113460bef4fd154f5df7"
  "services/api/journeys/measurement/refresh_web3.py": "sha256:c6405818480aac1a59803c9295dbe341a54c151e177f33c7cd6d47a7b13ee612"
  "services/api/journeys/measurement/web3_actions.py": "sha256:5a102041a982147ff5e6c90efb182566227bd3cc1c0f6bcc072962716a083c79"
  "services/api/journeys/measurement/web3_campaign.py": "sha256:b8e66ff50b604f464eadc96de433c97bfd3e80312c0affb2f671cb8f85605a1c"
  "services/api/journeys/measurement/web3_policy.py": "sha256:19c7c682142c66ed934351336b823085b8cc7facc6ba3e255921310b2541f7f6"
  "services/api/journeys/measurement/web3_receipts.py": "sha256:6c5d5d82f9e7d8b6dc344b2a6986053a6cb3e7adf1f5760c60c94461768af558"
  "services/api/tests/campaign/test_web3_campaign_snapshot.py": "sha256:25cb6d0075fe91fb31e8461b21a87fcd55ef4b5952b6b6752aefc50b74eabe47"
  "services/api/value/valuation/repositories.py": "sha256:cf480e983492a1134e8890af372e98bb7c76107c8bde89c2d328c70ed73e35bc"
---

# Web3 campaign reporting

A workspace approves the on-chain actions that count for its campaigns.
Aether then checks each reported transaction on the chain itself and credits
the campaign whose click led to it.

| Action | What the rule names | What is measured |
|---|---|---|
| Transfer | Recipient address | Units of the asset that reached the recipient |
| Swap | Router or program address | Units of the asset the wallet paid in |
| Mint | Collection address. On Solana, the verified collection in the token's Metaplex metadata | What the wallet paid. A free mint counts with no volume |
| Stake | Staking contract. On Solana, a staking program or a validator's vote account | Units of the asset the wallet locked |
| Bridge | One direction of a deBridge Gate route between two EVM networks | Source principal, matched to the delivery |

Transfers, swaps, mints and stakes work on EVM networks and on Solana. The
integration has local fixture coverage. No customer campaign has run on it yet.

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

## Choose what counts

An admin adds actions under **Campaigns → Sources → On-chain actions that
count**, or sends the same policy to the API. Reading it needs `campaign:read`.
Changing it needs `admin`.

```json
{
  "policy": {
    "routes": [],
    "actions": [
      {"kind": "swap", "chain": "8453", "contract": "0x5555555555555555555555555555555555555555",
       "asset": {"asset_id": "stablecoin:USDC", "decimals": 6, "token": "0x1111111111111111111111111111111111111111"},
       "goal": true, "confirmations": 12}
    ]
  },
  "enabled": true, "window_hours": 24, "interval_minutes": 60
}
```

| Method | Path | Result |
|---|---|---|
| GET | `/v1/campaigns/web3-policy` | The stored policy, its last check and whether this server runs scheduled checks |
| PUT | `/v1/campaigns/web3-policy` | Replace the policy. A simultaneous save by somebody else returns 409 |
| DELETE | `/v1/campaigns/web3-policy` | Stop the checks. Stored results stay as of their last check |
| GET | `/v1/campaigns/{campaign_id}/web3` | Verified results of one campaign |
| GET | `/v1/campaigns/{campaign_id}/web3/finance` | What those wallets did afterwards. See below |

Leave `token` out for the network's own coin. Write EVM addresses in lowercase.
`goal` decides whether the action counts as a conversion. The access kit has the
same two campaign reads for the CLI and MCP.

The `web3_campaign_refresh` worker rechecks each enabled policy at its
interval. It runs only where `AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED` is set.
It is off by default. Without it, use the command below.
Each check also covers one interval before the window, and what was still pending
at the last check up to a week ago, so a late confirmation is not missed.
A transaction decided at least an hour after it was reported is not read again
until the rules change. An action still without a price is. Actions on a network
the policy no longer names stop counting when their time is checked again.

## Follow the money after the campaign

The finance read joins a campaign wallet to financial reports the workspace
already received, through a wallet or person recorded for that address. It
covers the campaign window and up to 180 days after it (`followup_days`,
default 30). It needs `read` as well as `campaign:read`, and the person's
consent to `financial_activity`. Wallets without consent are counted and
nothing else about them is shown. The result is a sequence in time. It never
says that the campaign caused the activity.

`different_amounts` counts bridges and transfers whose blockchain report gives
another amount. Swaps, mints and stakes are left out: their amount is net of
refunds, and the report is about one transfer.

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
spam tokens. To check a whole policy instead of one route, save the `policy`
object above to a file and pass `--policy` in place of `--route`. The route requires a fixed fee in raw units, one transfer from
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
- A transaction that does not clearly match a rule stays `unsupported`. Nothing
  is estimated from what the browser reported.
- One action is counted per transaction. A swap with several possible outputs
  stays `ambiguous_transfer`.
- Actions sent through an ERC-4337 smart account are not recognized, because the
  sender on the chain is a bundler.
- On Solana a transfer counts only when the transaction holds one transfer from
  the wallet to the recipient. The fee payer is taken as the wallet. A sponsored transaction is
  therefore not credited to the person who signed it. Metaplex Core assets,
  Token-2022 collections and compressed NFTs are not recognized as mints.
- A swap or stake on Solana leaves out transfers that the wallet makes beside the
  approved program, such as a tip.
- Rent paid to open a Solana token account counts as part of what the wallet
  spent. A refund that an EVM router sends in the network's coin is not visible
  in a receipt, so the amount paid can read high.
