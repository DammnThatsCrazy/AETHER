---
title: Universal Governance & Assurance — Current-State Reconciliation (PC-01, first pass)
slug: blueprints/universal-governance-assurance/current-state-reconciliation
section: blueprints
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0
---

# Current-state reconciliation (PC-01, first pass)

This page reconciles the
[Universal Governance, Trust & Continuous Assurance Blueprint](README.md)
against the repository as of 2026-12-22, on the `development` branch. It covers
the registries and governance paths named below. It is not an exhaustive audit.
Each finding says whether it was **fixed in this change**, is **recorded for a
work package**, or is **a deliberate decision**.

## 1. Control inventories: three exist, one is canonical

| Inventory | Shape | Runtime-wired | Disposition |
| --- | --- | --- | --- |
| `config/control_catalog.yaml` | 24 controls, owner, evidence, validator, severity, SOC 2 / NIST CSF / SSDF / ASVS / MASVS references, an 8-value status enum, and an `assurance` block on the seven dimensions | Validated by `scripts/release/check_foundation.py` and `scripts/validate_governance_domains.py` | **Canonical control registry.** Every control declares `governance_domains` and its assurance per dimension. The level (A0 to A4) is derived by `scripts/compliance/assurance.py`, never stored. |
| `scripts/compliance/readiness.py` | A view over the catalog: status, derived assurance level, evidence presence and the P0 controls that block any aggregate | Read by `npm run compliance:*` and cited by `scripts/production_status.py` | **Folded (PC-02).** Its 18 controls moved into the catalog with the same IDs and `legacy_source` set. The validator fails if a folded control leaves the catalog, changes its domains, or the script holds its own list again. |
| `services/compliance/` | A standalone package split by framework (`gdpr/`, `soc2/`), with its own consent, DSR, breach, RoPA, trust criteria, gap analysis, and continuous monitor | Not imported by `services/api`. Not a classified runtime service. | **Recorded for PC-02 / PC-14.** This is the "separate system per framework" pattern the blueprint avoids. Its GDPR consent and DSR logic overlaps `services/api/governance/consent/` and `dsr_propagation/`. Its SOC 2 control modules overlap the catalog. Keep any useful mappings as framework mappings on catalog controls, then retire the parallel engine through the debt retirement ledger. No code was removed in this change. |

### Defect fixed: implemented claims without evidence

`scripts/compliance/readiness.py` reported 14 of 18 controls as `implemented`,
but **10 of their evidence paths did not exist**. They still pointed at
`services/api/services/{security,consent,reliability,data_quality}`, which moved
to `services/api/governance/`. The summary still read "14 implemented". That
breaks INV-EVIDENCE-INTEGRITY. This change:

- corrects the 10 paths, so evidence is now present for all 18;
- adds `implemented_without_evidence` to the report summary, so such a claim
  shows up instead of hiding inside the implemented count;
- makes `scripts/validate_governance_domains.py` fail on any missing legacy
  evidence path, in the `fast` and `pr` lanes, with tests in
  `tests/unit/test_governance_domains.py`.

The "security / compliance" area in `scripts/production_status.py` keeps its
score. Its "14/18 implemented" figure is now backed by evidence paths that
exist. That still means only that the paths exist. It does not mean the
controls are enforced or verified in any environment.

## 2. Layer reconciliation

| Layer | Exists today | Gap | Work package |
| --- | --- | --- | --- |
| L1 Inventory | Route registry, storage policies, impact graph, service classification, readiness features, about 40 contract registries | No organizational-asset source. Owner, classification, and lifecycle are not uniform across sources. | PC-01, PC-12 |
| L2 Classification | Rights vocabulary, signal-use matrix, consent registry, tenant surface registry | Classification is not attached uniformly to storage, routes, and models | PC-04 |
| L3 Applicability | Framework references on catalog controls; deployment profiles | No resolver from (boundary, industry, jurisdiction, data class, purpose, contract) to obligations | PC-04, PC-14 |
| L4 Policy | `governance/policy/engine.py`, `governance/security/policy_engine.py`, signal-use matrix | Two policy engines; precedence over flags and entitlements is not proven | PC-04 |
| L5 Enforcement | Auth and sessions, consent authority, erasure fence, mutation gateway, export governance, Kyber operator gate | Enforcement state per environment is not recorded per control | PC-02, PC-13 |
| L6 Assurance | Catalog validators, `isolation_verifier.py`, test suites, verification router | Controls are not linked to suites through `governance_domains` routing | PC-13 |
| L7 Evidence | Audit ledger, chain verifier, evidence packs, release evidence, readiness artifacts | Catalog `evidence_refs` and `last_evidence_at` are empty. No staleness rule. No OSCAL export. | PC-13, PC-14 |
| L8 Readiness | Readiness model, production status, deployment readiness, founding-tenant posture | No assurance level per control or per deployment; no aggregation guard | PC-02, PC-13 |

## 3. Invariant reconciliation (first pass)

| Invariant | Existing mechanism | Proven in | Gap |
| --- | --- | --- | --- |
| INV-TENANT-ISOLATION | Column and query tenant isolation, `isolation_verifier.py` | Unit and security tests | No live evidence recorded per environment |
| INV-LEAST-PRIVILEGE | RBAC, scoped service credentials (TRUST-CRED-02), Kyber operator gate | Unit tests | Agent grants not yet tied to a control |
| INV-PURPOSE-LIMITATION | Consent registry, signal-use matrix | Unit tests | Purpose does not yet survive past projection and export (PC-07) |
| INV-PROVENANCE | Truth levels, projection registry, evidence manifests | Partial | No rule that "authoritative needs evidence" across all 360s |
| INV-NON-RESURRECTION | Erasure fence, erasure planes, DSR propagation | Unit tests | Backup restore and replay reconciliation not proven (PC-06) |
| INV-OBSERVATION-ONLY | ADR-012; commerce control plane retired | Authority tests | None recorded |
| INV-INTELLIGENCE-FIDELITY | Root architecture truth levels L0+ | Partial | Not checked on every projection |
| INV-REVOCATION | Session revocation (TRUST-SESSION-01), consent withdrawal | Unit tests | Long-running jobs and pending exports are not reauthorized (PC-05) |
| INV-AUDITABILITY | Audit event ledger, chain verifier | Unit tests | Sensitive operations not enumerated |
| INV-DATA-MINIMIZATION | Privacy manifests, SDK scope | Partial | No collection-time check against classification |
| INV-DEPLOYMENT-INTEGRITY | Deployment profiles, Terraform resource contracts, staging reconcile | CI and staging workflows | No comparison of declared and effective policy (PC-10) |
| INV-EVIDENCE-INTEGRITY | `check_foundation.py` (no `externally_assessed`); `validate_governance_domains.py` (legacy evidence paths) | **CI lane check, added in this change** | Catalog evidence freshness not enforced (PC-13) |
| INV-POLICY-PRECEDENCE | Entitlements, capability overlays | Not proven | Need a test that a flag or entitlement cannot override a restriction (PC-04) |
| INV-SURFACE-ISOLATION | Tenant surface registry, cross-surface policy (`FEATURE_TENANT_SURFACES`) | Unit tests | Joins across surfaces in derived intelligence (PC-07) |

## 4. Vocabulary alignment decisions

- **Readiness and assurance are separate.** `config/readiness_model.yaml`
  describes *capabilities* (implementation, activation, environment).
  `config/governance_domains.yaml` describes *controls* (design through
  assessment). Neither replaces the other. L8 reads both.
- **The legacy catalog `status` stays valid** while PC-02 runs, through
  `legacy_status_projection`. No value in it may be shown as a verdict on the
  whole control.
- **Governance baselines are separate from infrastructure profiles.** The
  existing staging and production profiles in `config/deployment_profiles.yaml`
  are unchanged. Baselines (lean through federal) are `proposed`.
- **A5 and `externally_assessed` cannot be set from inside the repository.**
  Both validators enforce this.

## 5. First slice that landed

| Item | Path |
| --- | --- |
| Governance vocabulary registry | `config/governance_domains.yaml` |
| Fail-closed validator in the `fast` and `pr` lanes, with path routing | `scripts/validate_governance_domains.py`, `config/verification_router.yaml` |
| Validator tests in the `root-unit-security` suite | `tests/unit/test_governance_domains.py`, `config/test_suites.yaml` |
| Catalog controls tagged with domains | `config/control_catalog.yaml` |
| Legacy evidence paths corrected; `implemented_without_evidence` reported | `scripts/compliance/readiness.py` |
| Data-boundary fences: category floors checked against the signal-use matrix; compliance posture limited to honest states | `config/governance_domains.yaml` (`data_boundaries`, `compliance_posture`), [data-boundaries.md](data-boundaries.md) |
| Tenant fence override, enforced in the consent policy engine (which also gives the matrix's use flags their first runtime reader) | `services/api/governance/policy/fences.py`, `engine.py`, `routes.py` (`/v1/policy/fences`), `tests/unit/test_tenant_fence_overrides.py` |
| One control registry with derived assurance levels (PC-02) | `config/control_catalog.yaml` (`assurance`), `scripts/compliance/assurance.py`, `scripts/compliance/readiness.py` (view) |

## 6. Next reconciliation steps

1. **PC-02 (done):** the 18 legacy controls are in `config/control_catalog.yaml`
   with assurance on all seven dimensions, and `scripts/compliance/readiness.py`
   is a view over the catalog. Evidence is `missing` on every control until
   PC-13 records it, so every P0 control blocks any aggregate claim.
2. **PC-02 / PC-14:** decide what happens to `services/compliance/`. Keep its
   framework mappings as catalog references and record the retirement in
   `config/debt_retirement_ledger.yaml`.
3. **PC-01:** add owner, classification, and lifecycle fields to each
   `inventory_sources` entry that lacks them, and propose a machine-readable
   source for organizational assets.
4. **PC-04:** decide between the two policy engines, and add the
   policy-precedence test.
