---
title: Data Boundaries — Fences Around Observed Data
slug: blueprints/universal-governance-assurance/data-boundaries
section: blueprints
visibility: I
audience: [architect, dev-senior, ops, security, compliance, buyer]
status: experimental
since_version: 0.1.0
---

# Data boundaries: fences around observed data

Part of the
[Universal Governance, Trust & Continuous Assurance Blueprint](README.md).
The machine-readable model is `data_boundaries` in
`config/governance_domains.yaml`. `scripts/validate_governance_domains.py`
enforces it in every PR lane.

## Where Aether stands

Aether is not a wallet, a bank, or a payment processor. It does not hold funds
or card numbers (ADR-012, observation-only; the card-linked payments path
rejects card numbers and CVVs). What it does is **observe** a subset of
information about people, accounts, wallets, agents, and businesses on behalf
of its tenants. Observing data still creates privacy obligations. The question
is never "do we hold their money?" but "what may anyone see, and what may anyone
do with what they see?"

Our honest posture, from `compliance_posture` in the registry:

| Framework | State | What that means |
| --- | --- | --- |
| SOC 2 | **Pre-positioning** | Not compliant and not ready for an audit. Controls are being built so that a later audit is evidence collection, not re-architecture. |
| ISO 27001, NIST AI RMF | Pre-positioning | Same as above. |
| GDPR, UK GDPR, CCPA/CPRA | **Mechanisms in place, not assessed** | The processor role, purpose-bound consent, data subject requests, erasure, and retention exist in the product. There has been no legal review or external assessment. |
| HIPAA, PCI DSS, FedRAMP, CMMC | Not pursued | Explicit boundaries. Accepting health data, for example, would need new controls first. |

"Compliant" and "certified" are not allowed states. The validator rejects them
until an external artifact exists. The goal is to be **ready to accept**
demanding customers' data and to answer their questionnaires quickly. We do not
claim certifications we do not hold.

## The fence model

Every bubble of data sits behind a fence. A bubble is one tenant's data, from
one surface, in one data category. The fence answers two separate questions:

- **See:** can a viewer see it, and how much of it?
- **Touch:** can a viewer link it to a person, join it into the graph, export
  it, or train a model on it?

Most privacy failures come from mixing the two up. Seeing on-chain activity is
usually harmless. Tying a wallet to a named person is the dangerous step.

| Fence | Like a… | See | Touch | Decision |
| --- | --- | --- | --- | --- |
| **Vault** | Solid wall | Hidden from product views | Nothing | `suppressed` |
| **Electric** | Electric fence | Visible to the tenant | Nothing: no linking, no graph join, no model inference, no feature generation, no training | View only |
| **Wrought iron** | Wrought-iron fence | Visible to the tenant | Narrow, governed gaps: some linking, graph use, model inference or feature generation (a derived result, not the raw data), each with a receipt. **Never** model training. | Allowed with receipt |
| **Picket** | Picket fence | Visible to the tenant | Normal use inside the tenant's own yard, including tenant-scoped learning under its rights profile | Allowed |

The order is Vault → Electric → Wrought iron → Picket, from most to least
protective. **A fence can be raised, never lowered below its floor.**

### Where today's data sits

These are not aspirations. The validator derives each fence from the flags in
`packages/shared/contracts/signal-use-matrix.json`, the file the consent policy
engine already enforces:

| Fence | Data categories (signal-use matrix) |
| --- | --- |
| Vault | `security` (fraud and security telemetry, used for protection, never shown in profiles) |
| Electric | `precise_location`, `fingerprint` |
| Wrought iron | `wallet`, `onchain`, `stablecoin`, `interop`, `trading`, `credit` |
| Picket | hashed email and phone, device and session IDs, user and external IDs, accounts, payments IDs, commerce, campaigns, journeys, agents, organizations |

**Wallets, worked through.** A wallet address and its on-chain activity are
public by nature. Anyone can look at a blockchain. So Aether puts `wallet` and
`onchain` behind wrought iron. The tenant can see the activity, and it can enter
the graph so the tenant gets intelligence from it. A wallet address on its own
is **not** linked to a person (`allow_identity_linking: false`). A wallet is
linked only after a verified signature (`wallet_signature_verified`), which is
the owner opening the gate themselves. Wallet and on-chain data never feed model
training. If someone flips that flag, CI fails with "wallet_address (wallet) is
behind a picket fence, looser than its wrought_iron floor".

## Who is looking over the fence

A fence is checked separately for each viewer. It never grants more than the
viewer's own authority.

| Viewer | Disclosure boundary | Gate they must pass |
| --- | --- | --- |
| Tenant's own user | `tenant_internal` | Role and permission (RBAC) |
| Another surface of the same tenant | `tenant_internal` | `cross_surface_allowed`, per operation, blocked by default, no joins through a third surface |
| Olympus or Kyber operator | `olympus_internal` | Operator scope or time-boxed break-glass, audited |
| Model or agent | `tenant_internal` | Training eligibility and agent grants |
| Another tenant | `generalized_cross_tenant` | Only generalized, non-identifiable output under the rights profile |
| External recipient (export, partner, API) | `external_identifiable` | Export governance, integrity-hashed and audited |

## Who decides, and what wins

The strictest rule wins, in this order:

1. **Mandatory restrictions:** law, contract, consent withdrawal, erasure,
   revocation.
2. **Data-category floor:** the fences above.
3. **Tenant rights profile:** `sovereign`, `private`, `standard`, or
   `collaborative` (from `rights-vocabulary.json`). It controls what Olympus may
   learn from a tenant.
4. **Tenant fence override:** a tenant may raise a fence for a category or a
   surface (`PUT /v1/policy/fences/{category}`). It may never lower one.
5. **Surface-pair policy:** passage between surfaces, blocked by default.

Feature flags and entitlements never appear in this list. They cannot open a
fence (INV-POLICY-PRECEDENCE).

## What already enforces this, and what does not yet

| Piece | Status |
| --- | --- |
| Per-signal consent purposes | **Enforced** by `governance/policy/engine.py`. Each decision is allow, deny, or redact, with an audit-ledger receipt. |
| Per-signal use flags (view, link, graph, train) and the effective fence | **Enforced in the engine** for every decision that names a fenced use: the actions `render_profile360`, `link_identity`, `project_graph`, `train_model`, or an explicit `use=`. Before this work the matrix's use flags had no runtime reader. |
| Tenant raises at the runtime choke points | **Enforced.** Identity resolution drops identifiers of a category raised against linking, just as it drops suppressed ones. In this model graph projection is allowed exactly when linking is, so those identifiers never reach the identity graph. Six Profile360 sections are withheld when their category is raised against viewing: location, on-chain assets, P&L and trading, device, and journey economics. The model-training data gate quarantines records of a raised category. ML inference (`POST /v1/ml/predict` and `/v1/ml/predict/batch`) is refused when the tenant raised a category the model reads to electric or vault. Each model declares those categories in the ML registry (`inference_data_categories`), and CI checks every declaration against the matrix. A fence denial blocks serving even when consent enforcement is evidence-only. Feature generation is fenced too. Semantic observation classification records a fenced event as a content-free abstention that names the fence; this covers the route, the event worker and replay. Semantic memory, context-card and embedding writes are refused when the subject's category is raised to electric or vault. That category comes from the subject type; cards inherit it from their memories, and embeddings from their cards' memories. `GET /v1/ml/features` is refused for the categories of the requested model, or of every model. Each check reads only the tenant's raises, because these paths already enforce the floors through consent. Each one fails closed. |
| Remaining gaps | Collection (`collect_event`, `observe`) is not a fence use. Semantic subjects of type product, creative, service, offer or feature map to no category. Raising a fence stops new interpretation but does not re-mark observations classified before it, unlike a consent revocation. The ML streaming feature pipeline is not deployed and keys features without a tenant, so it cannot be fenced as it stands. Each model's categories are declared from its feature contract, not derived from live feature lineage. The ML serving service is reached through the backend routes above; it does no fence check of its own. The training gate has no production caller yet, because training does not run in this service. Graph projections not keyed by a matrix category (web3 and commerce graphs) are not fenced. Profile360 reads apply tenant-wide raises only, since they carry no surface id. Training records collected under a broad purpose such as `analytics` are fenced only when they declare their `data_category` or `signal_type`. |
| Purpose-only decisions | Fenced when the purpose maps to exactly one data category (`credit`, `location`, `personalization`, …). Broad purposes such as `analytics` are never mapped, so raising one category cannot take down every analytics decision. |
| Category floors cannot be loosened by accident | **Enforced in CI**: `governance_domains` check |
| **Tenant fence override** | **Built.** `PUT/DELETE /v1/policy/fences/{category}` (`consent:manage`), per category or per `tenant_surface_id`. Raise-only, tenant-isolated, audited, and fails closed (`fence_unavailable`) if overrides cannot be read. Live today on the Profile360 credit surface: raising `credit` to vault withholds it even when consent is granted. |
| Cross-surface passage | **Enforced** behind `FEATURE_TENANT_SURFACES`: `tenancy/surfaces/identity_gate.py` |
| Tenant rights profiles | **Defined and resolver-tested**: `connectors/integrations/data_rights/models.py` |
| Operator access and exports | **Enforced**: break-glass, Kyber operator gate, export governance |
| Different visibility per viewer (redacted, aggregated, or existence-only views) | **Built for the six fenced Profile360 sections** (2027-01-01). `PUT/DELETE /v1/policy/viewer-rules/{category}` (`consent:manage`) names the permission that sees the category in full and what every other caller of the tenant (session, API key or service credential) sees: redacted values, existence only, or nothing. Admins always see it in full. Audited, and fails closed (`none`) if the rules cannot be read. A viewer rule only narrows what the fence allows. The on-chain rule also covers the trading profile's `activity` and the standalone `/trading-activity`, `/agent/trading` and `/trading-reconciliation` reads, which withhold unless the caller has the full view. **Aggregated views are not built**, and the rules do not yet apply to exports or to other read paths. |
| Purpose that survives into derived intelligence, exports, and training | **Partial.** Planned in PC-07. |
| Tenant-facing "your fences" page | **API built** (`GET /v1/policy/fences`). **No UI yet** (PC-15). |

## How this reduces onboarding and sales friction

- **One onboarding choice.** Tenants pick a rights profile and optionally raise
  fences. They do not negotiate data handling field by field.
- **Questionnaire answers come from the repo.** "Do you train on our data?",
  "Can staff see our data?", "Do you link wallets to people?", "Is location
  stored?": each answer points at a fence, a gate, and a validator. Answers do
  not depend on someone's memory.
- **Honest posture builds trust faster.** "Mechanisms in place, not assessed"
  and "pre-positioning" are answers a security reviewer can accept. A claim we
  cannot back up ends the deal later.
- **A new data category cannot be added without a fence.** The validator fails
  if a category in the signal-use matrix has no declared floor. Every new kind
  of observed data arrives already classified.

## Framework references (internal readiness only)

| Fence mechanism | GDPR principle (reference) | SOC 2 criterion (reference) |
| --- | --- | --- |
| Purpose-bound signals, no broad consent | Art. 5(1)(b) purpose limitation | CC6.1, P3 |
| Electric and vault floors, short retention | Art. 5(1)(c) minimization, Art. 25 by design | CC6.1, P4 |
| Data subject requests and erasure across planes | Arts. 15–17 | P5, P4.3 |
| Receipts on every sensitive decision | Art. 5(2) accountability, Art. 30 records | CC7.2, CC4.1 |
| Processor role, tenant as controller | Art. 28 | CC9.2 |

These are design references for readiness. They are not claims of compliance or
of external assessment.
