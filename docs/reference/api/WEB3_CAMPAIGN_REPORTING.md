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
  - services/api/ingestion/silver/projectors/web3_transaction_projector.py
  - services/api/intelligence/analytics_automation/routes.py
  - packages/shared/campaign-exploration-contract.ts
  - apps/aether-web/src/pages/campaigns/web3-report.tsx
source_hashes:
  "apps/aether-web/src/pages/campaigns/web3-report.tsx": "sha256:0350f050f3e7eacb6451b759f8271d4406981149cd6c1da873427b0c4152635b"
  "packages/shared/campaign-exploration-contract.ts": "sha256:5322bb5712eba5348e16c7329eba01102c346f72bf59a3336e4c741e17b79302"
  "scripts/campaign/refresh_web3.py": "sha256:abe9a431753ca3a033f1941f74ef5df2299e0a1e022846abed04626fbbcef554"
  "services/api/ingestion/silver/projectors/web3_transaction_projector.py": "sha256:1afa08a53d6e7d7174c2894e35dba6de98edd686ad036e9fab332476a0c3675e"
  "services/api/intelligence/analytics_automation/routes.py": "sha256:34c1df9875d972f67e098fa207f90408f63d7fc17a4f9e820cec5d6d2d48b945"
  "services/api/journeys/measurement/refresh_web3.py": "sha256:e036d3f11614c96a1a8c2ccf51b412dd13541ac8c04f96b778b1b5356f3d966d"
  "services/api/journeys/measurement/web3_campaign.py": "sha256:012887740e5f0737a4f47c8301767ca30db6aa2289922a3c8d8e6df2c5899400"
  "services/api/journeys/measurement/web3_receipts.py": "sha256:1c6966c145a282641ce5bd113ece2bbe0703f7b9de1a69a81a1ac954c26456c7"
---

# Web3 campaign reporting

The development pilot measures ERC-20 transfers for a configured asset and
one direction of a deBridge Gate route between two EVM networks. It also
supports direct transfers to approved recipients on the source network.
The integration has local fixture coverage. It has no live provider sign-off.

## Data and attribution

Campaign 360 reads canonical Web3 activity within the selected half-open
interval and the tenant's eligible clicks in those sessions. The Web SDK
supplies wallet connect and disconnect events and submitted transaction
hashes. The projector preserves session, wallet, app and dApp context.
An event needs a network ID and a session shared with a resolved click.
The click and action must agree on profile ID, or on anonymous ID when
one side has no profile. Historical observations missing this context may
need replay from retained source events, subject to consent.

For the unpinned last-touch view, the last eligible click earns the whole
action. The latest active last-touch configuration sets the click lookback
(default 720 hours). The same campaign must qualify at the source block time.
Ties between campaigns remain unresolved. A conflicting campaign assignment
on the same transaction excludes the action. Wallet attribution describes
observed activity and makes no claim of causal influence or ownership.

| Measure | Rule |
|---|---|
| Connected wallets and sessions | Distinct normalized connecting addresses and distinct sessions with a connection |
| Active wallets | Unique initiating addresses with a qualifying finalized transfer, deduplicated across EVM networks |
| Converting wallets | Active addresses completing a configured recipient or bridge goal |
| Activation and conversion | Connected addresses that became active divided by connected addresses, and goal addresses divided by active addresses |
| Acquisition costs | Available campaign spend divided by distinct active or converting wallets. No cost is allocated to filtered segments |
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
tests. Do not run conflicting policies on the same source chain.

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

## Diagnosis and limits

- For missing wallet activity, check consent, session, identity, network,
  click eligibility and the requested window. Use a shorter window if the
  tenant exceeds 10,000 Web3 events, 10,000 clicks or 100,000 candidate pairs.
- For missing volume, inspect the exclusion counts. Retry unavailable
  evidence and confirm that the source event includes a matching sender or
  a wallet connection in the session. Check asset mapping, price freshness
  and tenant currency policy when the action is unpriced.
- For unmatched bridges, check the tenant's deBridge message and both
  network endpoints. A matching submission ID, correct peer networks,
  block hashes, confirmation thresholds, recipient and fee reconciliation
  are required. Off-chain validator signatures are outside this report.
- The command exits nonzero on malformed or unavailable receipt evidence.
  Review the reported pending, disputed and unpriced counts separately.
  No credentialed worker schedule or live scan is enabled by this change.
