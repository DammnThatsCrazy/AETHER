---
title: Test Evidence — Unified Canonical Journey
slug: productization/unified-canonical-journey/test-evidence
section: operations
visibility: I
audience: [architect, ops, buyer]
status: stable
since_version: 0.1.0
source_files: [tests/unit/test_canonical_activity.py, tests/unit/test_journey_compiler_v2.py, tests/unit/test_journey_step_repo.py, tests/unit/test_silver_adapters.py, tests/integration/test_unified_journey_e2e.py, tests/security/test_journey_tenant_isolation.py, services/api/tests/unit/test_commerce_reconciliation_as_of.py]
source_hashes:
  "services/api/tests/unit/test_commerce_reconciliation_as_of.py": "sha256:73eb713b0b5e6bdb91d0b6eedeaafc0ab4c991182010ec572d9758bff670c231"
  "tests/integration/test_unified_journey_e2e.py": "sha256:2484804f45d09a1a712f9dd1ba2ca87007157718a952de772e57180a610e2667"
  "tests/security/test_journey_tenant_isolation.py": "sha256:4edb385b9a27e2f9fce15091c1427b5661c18ea1042fc0467248f89380c85c46"
  "tests/unit/test_canonical_activity.py": "sha256:64b45d98e636980b34a0aacf71f534631881643d3227a72f8fac7c267c6a2f6e"
  "tests/unit/test_journey_compiler_v2.py": "sha256:69929982ada152991d6c90b521c13d8840902cecc0230f7af16096f15cec0fcf"
  "tests/unit/test_journey_step_repo.py": "sha256:898f0ea4a696cff851766b359e279a26669aefd560227e23ad78f50e63f7620e"
  "tests/unit/test_silver_adapters.py": "sha256:be537aeb2071937a5b6792c819e87313fd98b6126016d190b06a216dbc6fa63f"
---

# Test Evidence — Unified Canonical Journey

## Summary

| Test file | Tests | Coverage |
|---|---|---|
| `test_canonical_activity.py` | 8 | Upsert idempotency, status lifecycle, tenant isolation, tombstone exclusion |
| `test_journey_compiler_v2.py` | 13 | Cross-rail ordering, deterministic sort, transitions, typed-identity collisions, empty profile |
| `test_journey_step_repo.py` | 10 | Bulk insert, cursor pagination, family/wallet/session filters, adjacent steps, source-evidence persistence contract |
| `test_silver_adapters.py` | 15 | All 11 silver table adapters + idempotency stability + unknown table |
| `test_commerce_reconciliation_as_of.py` | 11 | Commerce knowledge-time reconstruction, tenant isolation, exact Stripe refund reversal, explicit settlement-link evidence, source-detail as-of/conflict behavior, and Stripe rail/onramp order-link validation |
| `test_unified_journey_e2e.py` | 5 | Scenarios A (campaign→web2→web3→conversion), B (anonymous), F (reorg), G (multi-tenant wallet), H (late event replay) |
| `test_journey_tenant_isolation.py` | 4 | Tenant A cannot read tenant B activity, steps, or profile journeys |
| **Total** | **66** | |

## Key Test Scenarios

### Scenario A — Campaign → Web2 → Web3 → Conversion
Verifies the core cross-rail interleaving: a profile receives a paid ad touchpoint, browses the site, connects a wallet and makes a Web3 transaction, then converts. The compiled journey must include all four steps in chronological order with correct family labels and transition types.

### Scenario F — Blockchain Reorg
A confirmed Web3 transaction is later replaced by a reorg. `rebuild_affected_by_web3_status_change()` must update the `canonical_activity` status to `reorged` and recompile the profile's journey, producing a new version with the corrected step status.

### Scenario G — Multi-tenant Wallet Collision
The same wallet address appears in two different tenants. Confirms no data leakage: each tenant's activity, steps, and journey are completely isolated at the `tenant_id` predicate level.

### Scenario H — Late Event Deterministic Replay
A late-arriving Web2 event with an earlier `occurred_at` is inserted after the journey was already compiled. Recompilation must place the step at the correct chronological position, producing the same deterministic ordering as if the event had arrived on time.

### Typed identity collision and atomic publication

Profile, cluster, and anonymous identities that share the same raw identifier
remain separate journey lineages. Repository tests also verify the schema-v2
source-classification step parameters, while compiler/repository behavior keeps
version activation and step insertion in one transaction so a failed step write
cannot expose a hollow current version.

## Running Tests

```bash
# Unit tests (no DB required)
python -m pytest tests/unit/test_canonical_activity.py \
                 tests/unit/test_journey_compiler_v2.py \
                 tests/unit/test_journey_step_repo.py \
                 tests/unit/test_silver_adapters.py \
                 --override-ini="addopts=" -v

# Integration + security
python -m pytest tests/integration/test_unified_journey_e2e.py \
                 tests/security/test_journey_tenant_isolation.py \
                 --override-ini="addopts=" -v

# Commerce evidence contract (backend test tree)
python -m pytest services/api/tests/unit/test_commerce_reconciliation_as_of.py -v
```
