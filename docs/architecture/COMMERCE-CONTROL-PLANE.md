---
title: Agentic Commerce — Control Plane (Retired)
slug: api/commerce-control-plane
section: reference
visibility: P
audience: [architect, dev-senior]
status: deprecated
since_version: 0.1.0
source_files:
  - services/api/value/x402/routes.py
  - services/api/value/x402/settlement_observer.py
  - services/api/value/x402/verification.py
  - services/api/value/x402/provenance.py
  - services/api/value/x402/commerce_store.py
  - services/api/value/x402/commerce_models.py
  - services/api/governance/diagnostics/routes.py
canonical_owner: commerce@aether
estimated_read_minutes: 2
toc_depth: 3
source_hashes:
  "services/api/governance/diagnostics/routes.py": "sha256:bb2f2366e46d79164868bb2df1315e1c41d704f48f0ed4d04f4ceb68039a02b9"
  "services/api/value/x402/commerce_models.py": "sha256:459bb0df43ec7aa8bf2593d5dd496a69c5cb5b46f19d3c58cfc0c36d6707275c"
  "services/api/value/x402/commerce_store.py": "sha256:f23c170455a806afdc035481546554bd49b6847980a1f836c633ad88b82bf6b2"
  "services/api/value/x402/provenance.py": "sha256:fe227df986d4c03f770d97d6236bc4c5c5ee4410db66415dd38b7a697779d556"
  "services/api/value/x402/routes.py": "sha256:ee22da56d5166f5da6e9abf66e7086eb868b6645ecc1d5cbb531ae1b70841db1"
  "services/api/value/x402/settlement_observer.py": "sha256:d75557f80d3f4bde0f7104a189133c999c8972ce6435e80979f3a71e4497b089"
  "services/api/value/x402/verification.py": "sha256:d840ca92780e9856964c4eecb35afcab817546cac838609f0b8e4ba76b7f80a4"
---

# Agentic Commerce — Control Plane (Retired)

**Status:** retired by [ADR-012](decisions/ADR-012-observation-only-everywhere.md).
Aether is observation-only: it no longer runs an x402 paywall.

## What was removed

The control plane orchestrated `request → challenge → policy → approval →
verify → settle → entitle → grant → fulfill` with Aether as the gate. All of it
is gone:

- the HTTP 402 challenge middleware and protected-resource registry;
- spend policies, pricing and the mandatory approval workflow
  (`/v1/approvals`), entitlements (`/v1/entitlements`) and access grants;
- the tenant signer authority and the settlement tracker, its reconciliation
  worker and the commerce sweepers;
- commerce metering of challenge, payment and access stages;
- the `COMMERCE_CONTROL_PLANE_ENABLED` flag and the Kyber approval queue.

## What remains

| Surface | Behaviour |
|---|---|
| `POST /v1/x402/capture` | Records an x402 exchange a tenant's server observed. When the report carries a payment proof, `settlement_observer.py` verifies it on-chain and returns `settled`, `failed`, `pending`, `not_observable` or `conflicting`. |
| Settlement observer | The only authoritative x402 producer. Emits `COMMERCE_SETTLEMENT_COMPLETED` / `FAILED` as `x402.settlement_observer`; the lifecycle consumer projects them into `PaymentIntent` / `SettlementEvent`. A `pending` verdict records nothing terminal; `recheck.py` looks again for three days, and so does reporting it again. |
| Verification engine | On-chain checks (receipt status, matching transfer from payer to recipient of at least the amount, finality), using the tenant's own RPC credential. Covers USDC on the networks in [Stablecoin rails](STABLECOIN-RAILS.md). |
| Historical store | `commerce_store.py` and `commerce_models.py` keep records the control plane wrote. Agent 360, Workflow 360, analytics and `/v1/diagnostics/commerce/*` read them; erasure still covers them. |

Agent references on observed payments stay as reported until an identity
binding resolves them. While a payment is pending, its receipt keeps the
reported agent and service references so that it can be checked again. The final
receipt is written without them.
