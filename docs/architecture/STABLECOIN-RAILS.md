---
title: Stablecoin Rails
slug: concepts/stablecoin-rails
section: concepts
visibility: P
audience: [dev-senior, architect]
status: stable
since_version: "0.1.0"
source_files:
  - packages/shared/economic.ts
canonical_owner: commerce@aether
estimated_read_minutes: 2
toc_depth: 3
source_hashes:
  "packages/shared/economic.ts": "sha256:4a9d7c9fee48e59846a2bcf285a5437d16a408a16a98889f67ce5e11d8b8ea31"
---
# Stablecoin Rails — Day-1 GA

## Supported assets

USDC that Circle issues, with 6 decimals. The list lives in
`services/api/value/x402/usdc_chains.py`, and the verifier, RPC credentials, rail
matrix and asset registry are built from it. Bridged copies such as USDC.e are not
accepted: they are other tokens. Arc is left out, because USDC is also its fee
currency and a plain send there need not leave the token record the check reads.

| Network | CAIP-2 | Contract / mint | Final after | RPC credential |
|---|---|---|---|---|
| Base | `eip155:8453` | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` | 2 blocks | `rpc_evm_base` |
| Solana | `solana:mainnet` | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | finalized | `rpc_svm_mainnet` |
| Ethereum | `eip155:1` | `0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48` | 12 blocks | `rpc_evm_ethereum` |
| Arbitrum One | `eip155:42161` | `0xaf88d065e77c8cC2239327C5EDb3A432268e5831` | 2 blocks | `rpc_evm_arbitrum` |
| OP Mainnet | `eip155:10` | `0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85` | 2 blocks | `rpc_evm_optimism` |
| Polygon PoS | `eip155:137` | `0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359` | 32 blocks | `rpc_evm_polygon` |
| Avalanche C-Chain | `eip155:43114` | `0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E` | 2 blocks | `rpc_evm_avalanche` |
| Celo | `eip155:42220` | `0xcebA9300f2b948710d2653dD7B07f33A8B32118C` | 2 blocks | `rpc_evm_celo` |
| Codex | `eip155:81224` | `0xd996633a415985DBd7D6D12f4A4343E31f5037cf` | 2 blocks | `rpc_evm_codex` |
| Cronos | `eip155:25` | `0x3D7F2C478aAfdB65542BCB44bCeeC05849999d2D` | 2 blocks | `rpc_evm_cronos` |
| EDGE | `eip155:3343` | `0x98d2919b9A214E6Fa5384AC81E6864bA686Ad74c` | 2 blocks | `rpc_evm_edge` |
| HyperEVM | `eip155:999` | `0xb88339CB7199b77E23DB6E890353E22632Ba630f` | 2 blocks | `rpc_evm_hyperevm` |
| Injective | `eip155:1776` | `0xa00C59fF5a080D2b954d0c75e46E22a0c371235a` | 2 blocks | `rpc_evm_injective` |
| Ink | `eip155:57073` | `0x2D270e6886d130D724215A266106e6832161EAEd` | 2 blocks | `rpc_evm_ink` |
| Linea | `eip155:59144` | `0x176211869cA2b568f2A7D4EE941E073a821EE1ff` | 2 blocks | `rpc_evm_linea` |
| Monad | `eip155:143` | `0x754704Bc059F8C67012fEd69BC8A327a5aafb603` | 2 blocks | `rpc_evm_monad` |
| Morph | `eip155:2818` | `0xCfb1186F4e93D60E60a8bDd997427D1F33bc372B` | 2 blocks | `rpc_evm_morph` |
| Pharos | `eip155:1672` | `0xC879C018dB60520F4355C26eD1a6D572cdAC1815` | 2 blocks | `rpc_evm_pharos` |
| Plasma | `eip155:9745` | `0x2d661C89D812261039AF9764eceaAee884f5F67F` | 2 blocks | `rpc_evm_plasma` |
| Plume | `eip155:98866` | `0x222365EF19F7947e5484218551B56bb3965Aa7aF` | 2 blocks | `rpc_evm_plume` |
| Sei | `eip155:1329` | `0xe15fC38F6D8c56aF07bbCBe3BAf5708A2Bf42392` | 2 blocks | `rpc_evm_sei` |
| Sonic | `eip155:146` | `0x29219dd400f2Bf60E5a23d13Be72B486D4038894` | 2 blocks | `rpc_evm_sonic` |
| Unichain | `eip155:130` | `0x078D782b760474a361dDA0AF3839290b0EF57AD6` | 2 blocks | `rpc_evm_unichain` |
| World Chain | `eip155:480` | `0x79A02482A880bCE3F13e09Da970dC34db4CD24d1` | 2 blocks | `rpc_evm_worldchain` |
| X Layer | `eip155:196` | `0xB6CEceAB302E2E4948951eE7843FC24E92933061` | 2 blocks | `rpc_evm_xlayer` |
| XDC | `eip155:50` | `0xfA2958CB79b0491CC627c1557F441eF849Ca8eb1` | 2 blocks | `rpc_evm_xdc` |
| ZKsync Era | `eip155:324` | `0x1d17CBcF0D6D143135aE902365D2E5e2A16538D4` | 2 blocks | `rpc_evm_zksync` |
| Base Sepolia (test) | `eip155:84532` | `0x036CbD53842c5426634e7929541eC2318f3dCF7e` | 2 blocks | `rpc_evm_base_sepolia` |
| Solana Devnet (test) | `solana:devnet` | `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU` | finalized | `rpc_svm_devnet` |
| Ethereum Sepolia (test) | `eip155:11155111` | `0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238` | 12 blocks | `rpc_evm_ethereum_sepolia` |
| Arbitrum Sepolia (test) | `eip155:421614` | `0x75faf114eafb1BDbe2F0316DF893fd58CE46AA4d` | 2 blocks | `rpc_evm_arbitrum_sepolia` |
| OP Sepolia (test) | `eip155:11155420` | `0x5fd84259d66Cd46123540766Be93DFE6D43130D7` | 2 blocks | `rpc_evm_optimism_sepolia` |
| Polygon Amoy (test) | `eip155:80002` | `0x41E94Eb019C0762f9Bfcf9Fb1E58725BfB0e7582` | 32 blocks | `rpc_evm_polygon_amoy` |
| Avalanche Fuji (test) | `eip155:43113` | `0x5425890298aed601595a70AB815c96711a31Bc65` | 2 blocks | `rpc_evm_avalanche_fuji` |

A tenant needs its own RPC credential for each network it reports. Without one, a
payment stays `pending`. Base and Solana mainnet are `supported_production` in the
rail matrix. The other mainnets are `supported_beta` until real payments have been
checked on them.

On Solana, x402 names the seller's wallet, and the money lands in a token account that
wallet owns. The check reads the owner and the token from the transaction's own token
balances.

## Facilitators

| ID | Mode | Supported | Health default |
|---|---|---|---|
| `fac_local_aether` | local | USDC on every mainnet above | healthy |
| `fac_circle_v2` | facilitator | USDC on Base + Solana | healthy |

## Selection logic

`FacilitatorRegistry.select_for(tenant, asset, chain)` selects the healthy
facilitator with highest `success_rate` and lowest `avg_latency_ms`.

## Seeding

On tenant provisioning:
```python
from value.x402.facilitators import seed_facilitators_and_assets
await seed_facilitators_and_assets(tenant_id)
```

Or via Kyber admin action: `POST /v1/x402/resources/seed` (requires `resources:admin`).

## Verification flow

1. `VerificationEngine.verify()` validates tx_hash format (regex per-chain).
2. Delegates to facilitator if `prefer_facilitator=True` and facilitator healthy.
3. Falls back to local RPC verification if facilitator unavailable.
4. On success emits `aether.commerce.verification.succeeded` + creates `PaymentReceipt`.
5. On failure emits `aether.commerce.verification.failed`.

## Extensibility

- Register new asset: `AssetRegistry.register(tenant_id, StablecoinAsset(...))` or `POST /v1/x402/assets`.
- Register new facilitator: `FacilitatorRegistry.register(tenant_id, Facilitator(...))` or `POST /v1/x402/facilitators`.
- Per-tenant asset allow/deny: `ProtectedResource.accepted_assets` and `.accepted_chains`.
