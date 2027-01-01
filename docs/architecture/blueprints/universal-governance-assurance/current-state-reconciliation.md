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
against the repository as of 2026-12-22, on the `development` branch, and was
updated on 2026-12-23 with the status of every work package (section 6), and
on 2027-01-01 for PC-03, PC-07, PC-08 and PC-11. It covers
the registries and governance paths named below. It is not an exhaustive audit.
Each finding says whether it was **fixed in this change**, is **recorded for a
work package**, or is **a deliberate decision**.

## 1. Control inventories: three exist, one is canonical

| Inventory | Shape | Runtime-wired | Disposition |
| --- | --- | --- | --- |
| `config/control_catalog.yaml` | 26 controls, owner, evidence, validator, severity, SOC 2 / NIST CSF / SSDF / ASVS / MASVS references, an 8-value status enum, and an `assurance` block on the seven dimensions | Validated by `scripts/release/check_foundation.py` and `scripts/validate_governance_domains.py` | **Canonical control registry.** Every control declares `governance_domains` and its assurance per dimension. The level (A0 to A4) is derived by `scripts/compliance/assurance.py`, never stored. |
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
| INV-PURPOSE-LIMITATION | Consent registry, signal-use matrix; every exporter declares a purpose carried in its manifest (PC-07) | Unit tests | Purpose does not yet survive past projection into derived intelligence |
| INV-PROVENANCE | Truth levels, projection registry, evidence manifests | Partial | No rule that "authoritative needs evidence" across all 360s |
| INV-NON-RESURRECTION | Erasure fence, erasure planes, DSR propagation; replay checks the fence at the event's original time (PC-06) | Unit tests | Replay closed. Erasures and tenant deletions are journaled to object storage with a replay for restores (`erasure_journal.py`), and Terraform provisions the versioned bucket and sets `STORAGE_OBJECT_BUCKET` (`aws_s3_bucket.object_store`); the journal is kept in an environment once that is applied |
| INV-OBSERVATION-ONLY | ADR-012; commerce control plane retired | Authority tests | None recorded |
| INV-INTELLIGENCE-FIDELITY | Root architecture truth levels L0+ | Partial | Not checked on every projection |
| INV-REVOCATION | Session revocation (TRUST-SESSION-01); per-tenant revocation epoch advanced by fence raises and erasure (PC-05) | Unit tests | Exports and egress built before a revocation are refused. Fence raises, erasure, consent withdrawal and tenant deletion all advance the epoch |
| INV-AUDITABILITY | Audit event ledger, chain verifier; `sensitive_operations` in `config/governance_domains.yaml` (PC-13) | Unit tests; CI check that the list matches both engines' code sets | The write-once copy (PC-03) is built but not deployed: the object-locked bucket is in Terraform, not applied |
| INV-DATA-MINIMIZATION | Privacy manifests, SDK scope | Partial | No collection-time check against classification |
| INV-DEPLOYMENT-INTEGRITY | Deployment profiles, Terraform resource contracts, staging reconcile | CI and staging workflows | The posture compares the declared region with the process's effective data and email regions, and a test pins Terraform's region to the declared one (PC-10). Not compared against the live AWS account |
| INV-EVIDENCE-INTEGRITY | `check_foundation.py` (no `externally_assessed`); `validate_governance_domains.py` (assurance, freshness); `scripts/compliance/record_evidence.py` | CI lane check | Freshness is enforced (PC-13). 18 controls with validators have internal evidence recorded 2026-12-23; it expires after 30 days and must be recorded again |
| INV-POLICY-PRECEDENCE | `policy_precedence` in `config/governance_domains.yaml`: fence, consent, access, entitlement (PC-04) | `tests/unit/test_policy_precedence.py` | Proven for fences and fail-closed models. Fixed a path where `enforce=False` could relax a fail-closed model |
| INV-SURFACE-ISOLATION | Tenant surface registry, cross-surface policy (`FEATURE_TENANT_SURFACES`) | Unit tests | Joins across surfaces in derived intelligence (PC-07); per-viewer views cover only the six fenced Profile360 sections |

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
| GDPR article mapping on every control; records of processing and subprocessors (PC-14, PC-12, PC-09) | `config/control_catalog.yaml` (`gdpr_article_mapping`), `config/privacy_processing.yaml`, `scripts/validate_privacy_processing.py` |
| Policy precedence proven by test (PC-04) | `config/governance_domains.yaml` (`policy_precedence`), `tests/unit/test_policy_precedence.py` |
| Revocation reaches exports and egress (PC-05) | `services/api/governance/policy/revocation_epoch.py`, export and data-exchange download checks |
| Replay honors erasure; offboarding receipts (PC-06) | `ingestion/ingestion/replay.py`, `tenancy/account_lifecycle/service.py` (`receipt`) |
| Evidence freshness, recorder, sensitive operations (PC-13) | `config/governance_domains.yaml` (`evidence_freshness`, `sensitive_operations`), `scripts/compliance/record_evidence.py` |
| Tenant privacy posture and trust pack (PC-15) | `GET /v1/policy/posture`, `services/api/governance/policy/posture.py`, `scripts/compliance/trust_pack.py` |

## 6. Work-package status (2026-12-23)

"Done" means the package's lean slice is built and tested. It does not mean
any framework is met: nothing here is audited. Evidence recorded here is
internal (validators run in this repository), not an external assessment.

| Package | State | What exists | What is still open |
| --- | --- | --- | --- |
| PC-00 CI, promotion, privileged agents | **Done (repo side)** | All 28 workflows declare `permissions:`; `.github/CODEOWNERS`; deploy workflows use GitHub environments; every third-party action pinned by commit SHA, kept so by `check_action_pins.py`; `.github/dependabot.yml` | Branch protection cannot be read from the repo |
| PC-01 Inventory | **First pass** | This page; `inventory_sources` in the registry | Owner, classification and lifecycle on every source; an organizational-asset source |
| PC-02 One control registry | **Done** | 26 controls with seven-dimension assurance; `readiness.py` is a view; 22 controls have validators, 18 of them with internal evidence | Validators for IR, PR, PT and TM; evidence for REL-EVIDENCE-01, AU-audit-archive, AC-agent-operations and VM-dependency-audit |
| PC-03 Audit integrity and isolation | **Partial** | Hash-chained audit ledger and chain verifier; `isolation_verifier.py`; write-once copy (2027-01-01): the `audit_archive` worker writes sealed, chained segments per tenant to an object-locked bucket (`aws_s3_bucket.audit_archive`, GOVERNANCE mode, 2555 days) with conditional writes and no delete, verifies them daily against the ledger (missing, altered or backdated rows, broken segment links) and raises a P1 on a mismatch; `audit_archive` in the tenant posture | The bucket is not applied and `STORAGE_AUDIT_ARCHIVE_BUCKET` is unset in every environment, so no copy is kept yet (AU-audit-archive: enforcement disabled); COMPLIANCE lock mode is an owner decision; no live isolation evidence per environment |
| PC-04 Policy precedence | **Done** | Ordered precedence, proven by test | The two engines stay separate by decision; both must allow |
| PC-05 Revocation | **Done** | Revocation epoch advanced by fence raises, erasure, consent withdrawal and tenant deletion | Long-running ML jobs are not checked |
| PC-06 Non-resurrection | **Done (code)** | Replay honors erasure; offboarding receipts; erasure journal in object storage with an idempotent replay | The bucket is in Terraform (`aws_s3_bucket.object_store`) but not yet applied to staging or production |
| PC-07 Derived data | **Partial** | Fences gate feature generation and inference; contamination escalation in `governance/data_quality`; export manifests carry purpose and data use; per-viewer views (2027-01-01): a tenant sets, per data category, the permission that sees a fenced Profile360 section in full and what others see (redacted, existence only or nothing) through `/v1/policy/viewer-rules` | Per-viewer views cover the six fenced Profile360 sections only, not aggregated or exported views |
| PC-08 Agent, AI, ML | **Partial** | Model registry with `fail_closed_required`, inference gate, fences on inference; control AC-agent-operations (2027-01-01): every MCP tool and Access Kit operation has an entry in `config/agent_operation_review.yaml` checked in the fast lane, and no write tool is offered to delegated OAuth callers; service credentials expire (90 days by default, 365 at most) | The review entries are a baseline, not yet reviewed by a person; the platform agent key stays permanent by owner decision (read-only, owner approval on every change, revocable) |
| PC-09 Processing records | **Drafted** | `config/privacy_processing.yaml` | Regions and transfer mechanisms unconfirmed; controller retention unset |
| PC-10 Deployment and sovereignty | **Partial** | Declared vs effective region in the tenant posture; Terraform region pinned to the profile by test | No check against the live AWS account |
| PC-11 Supply chain and resilience | **Partial** | `check_npm_audit.py` fails on uncovered critical advisories and, from 2027-01-01, on any high advisory not on the `known_high` ratchet or past its review date; it runs in the `dependency-supply-chain` CI check on every dependency change, nightly and in the release gate; a deterministic CycloneDX SBOM of both lockfiles is built and uploaded on those changes; Dependabot; the secret scan runs in every fast and PR plan | The 16 packages first on `known_high` are triaged: 14 updated, two accepted until 2027-07-01. The gate does not cover `pnpm-lock.yaml` or development tools; pip-audit is advisory and the Python SBOM is release-only |
| PC-12 Subprocessors | **Drafted** | Register with a CI check that SDK imports are declared | Owner and counsel confirmation |
| PC-13 Evidence | **Done** | Freshness rule, recorder, sensitive operations; evidence recorded for 18 controls | Re-record every 30 days (`operational_records`: `control-evidence-refresh`) |
| PC-14 Framework mapping | **Done (GDPR)** | `gdpr_article_mapping` on every control | SOC 2 criteria mapping; `services/compliance/` retirement by 2027-06-30 |
| PC-15 Posture and trust pack | **Done** | Tenant posture route and generated trust pack | Legal review of the DPA template before sharing externally |

## 7. Pre-compliance additions (2026-12-23)

| Gap | What exists now | Path |
| --- | --- | --- |
| Data subject request deadlines | Legal deadline per jurisdiction, one extension, close, overdue view | `services/api/governance/consent/dsr_deadlines.py` |
| Subprocessor change notice | Dated change log replayed by the validator; generated page; proposed 30-day notice | `config/privacy_processing.yaml`, `scripts/compliance/subprocessor_page.py` |
| Vulnerability disclosure | Disclosure policy and RFC 9116 `security.txt`, checked against one contact | `SECURITY.md`, `packages/ui/brand/src/identity/marks/.well-known/security.txt` |
| Automated decisions (Art. 22) | A record per purpose whose data can feed a decision; fraud reviews attributed to the signed-in reviewer | `automated_decisions` in `config/privacy_processing.yaml` |
| Impact assessments (Art. 35) | A draft per explicit opt-in purpose | `impact_assessments` in `config/privacy_processing.yaml` |
| Breach notification (Art. 33/34) | Runbook, linked from IR-incident-response | `docs/operations/runbooks/BREACH-NOTIFICATION.md` |
| Policies | Six drafts, validated as drafts until adopted | `docs/operations/policies/`, `policies` in `config/governance_domains.yaml` |
| Operational records | Access review, training, policy and vendor review, restore drill, tabletop, evidence refresh | `operational_records` in `config/governance_domains.yaml` |
| Security questionnaire | Answers generated from the registries | `npm run compliance:questionnaire` |

## 8. Next steps (owner and infrastructure)

1. **PC-09 and PC-12.** Owner and counsel confirm subprocessor regions and
   transfer mechanisms, adopt the change notice in the DPA, and review the DPA.
2. **DPO.** Decide whether one is required. The privacy and security contacts
   are the shared team address for now; create dedicated aliases later.
3. **Policies and records.** Adopt (or edit) the six policies; perform and
   record the access review, training, restore drill and breach tabletop.
4. **PC-06.** Apply the Terraform that provisions the versioned object store
   (`aws_s3_bucket.object_store`) and sets `STORAGE_OBJECT_BUCKET`, so the
   erasure journal is kept outside the primary database. For **PC-03**, apply
   `aws_s3_bucket.audit_archive` (object-locked, separate from this bucket,
   which is not locked because erasure must delete from it) and set
   `STORAGE_AUDIT_ARCHIVE_BUCKET`; decide whether to move it from GOVERNANCE to
   COMPLIANCE lock mode, which cannot be undone.
5. **Impact assessments.** Review and sign off each draft.
6. **Evidence.** Re-record control evidence every 30 days.
7. **PC-08.** Review each entry in `config/agent_operation_review.yaml` and
   mark it `reviewed` with a name and date.
8. **PC-11.** Retire the two accepted advisories (`image-size`, `zod` 3.x) with
   the Expo upgrade, by 2027-07-01.
