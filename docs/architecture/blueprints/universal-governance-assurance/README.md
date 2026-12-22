---
title: Aether Universal Governance, Trust & Continuous Assurance Blueprint
slug: blueprints/universal-governance-assurance
section: blueprints
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0
---

# Aether Universal Governance, Trust & Continuous Assurance Blueprint

## Mission, authority, and status

This blueprint makes governance and assurance a permanent property of the
architecture. It is not a compliance project. Compliance becomes one output of
an architecture that governs everything Aether collects, stores, processes,
infers, displays, distributes, and operates.

The scope covers Aether, Kyber, Olympus Labs' operating infrastructure, every
SDK, the Access Kit, connectors, intelligence surfaces, deployment
configuration, and future capabilities. The goal is that growing Aether does
not grow the work to assess it at the same rate. A new feature inherits its
controls, extends their applicability, and produces its own evidence.

**Authority.** This blueprint sits beside the
[Aether Root Architecture](../../AETHER_ROOT_ARCHITECTURE.md). It owns the
governance requirements and assurance criteria for every later blueprint and
work order. It does not own runtime behavior. Each runtime authority named in
the root architecture still makes its own decisions. This blueprint decides
which controls apply to those decisions and what evidence proves them.

**Status.** This is in accumulation. The 20 domains, 8 layers, 14 invariants,
assurance levels, baselines, and 16 work packages are proposed design
decisions. Nothing here claims that a control is enforced in any environment,
or that Aether is compliant with, certified under, or authorized by any
framework. The [current-state reconciliation](current-state-reconciliation.md)
records what exists today and is the PC-01 starting point. Readiness claims
still come only from `scripts/production_status.py` and the canonical gates.

**Machine-readable vocabulary.** `config/governance_domains.yaml` holds the
closed vocabulary: domains, layers, inventory sources, governance-context
attributes, invariants, assurance dimensions and levels, baselines, framework
categories, and work packages. `scripts/validate_governance_domains.py` checks
it, fails closed, and runs in the `fast` and `pr` verification lanes. Controls
stay in `config/control_catalog.yaml`. Every catalog control now declares
`governance_domains`.

## 1. Twenty permanent control domains

These are logical control families, not services. Every feature inherits the
controls of the domains it touches.

| ID | Control domain | Coverage |
| --- | --- | --- |
| GOV-01 | Governance and accountability | Policies, ownership, risk acceptance, separation of duties |
| GOV-02 | Identity and access | Authentication, authorization, sessions, credentials, workforce identity |
| GOV-03 | Tenant isolation | Databases, graph, caches, workers, APIs, cross-surface access |
| GOV-04 | Privacy and consent | Processing purposes, lawful basis, subject rights, consent lifecycle |
| GOV-05 | Data governance | Classification, minimization, provenance, quality, ownership |
| GOV-06 | Data lifecycle | Retention, deletion, correction, legal holds, archival, restoration |
| GOV-07 | Graph integrity | Mutation authority, lineage, historical reconstruction, non-resurrection |
| GOV-08 | AI and ML governance | Training rights, evaluation, inference, drift, explainability |
| GOV-09 | Agent governance | Delegation, lineage, grants, machine identities, privileged agents |
| GOV-10 | Intelligence integrity | Attribution, confidence, evidence, financial calculations, uncertainty |
| GOV-11 | Application security | Web, mobile, APIs, SDKs, MCP, CLI, public websites |
| GOV-12 | Infrastructure security | Networking, encryption, IAM, secrets, cloud boundaries |
| GOV-13 | Supply-chain security | Dependencies, build integrity, signatures, SBOMs, vulnerabilities |
| GOV-14 | Third-party governance | Connectors, subprocessors, model providers, licensing |
| GOV-15 | Egress and disclosure | Exports, external APIs, model calls, logs, notifications |
| GOV-16 | Operational resilience | Availability, recovery, incidents, disaster recovery, capacity |
| GOV-17 | Product responsibility | Accessibility, misuse prevention, transparency, contestability |
| GOV-18 | Commercial and corporate assurance | Contracts, billing, IP ownership, personnel, acquisition readiness |
| GOV-19 | Regulatory applicability | Jurisdictions, industries, contractual and deployment requirements |
| GOV-20 | Continuous control assurance | Evidence, assessments, exceptions, remediation, control drift |

Each domain in the registry lists the repository paths that already own part of
it (`existing_authorities`). The validator fails if any of those paths moves, so
the map cannot quietly go stale.

## 2. Eight architectural layers

The layers govern the existing runtime spine. They do not replace it.

| Layer | Responsibility | Existing anchor |
| --- | --- | --- |
| L1 Inventory | Discover everything that exists | Route registry, storage policies, impact graph, service classification, contract registries |
| L2 Classification | Understand what it does and what information it handles | `rights-vocabulary.json`, `signal-use-matrix.json`, `consent-registry.json` |
| L3 Applicability | Decide which obligations apply | Gap: no applicability resolver yet (PC-04, PC-14) |
| L4 Policy | Decide what is permitted or prohibited | `services/api/governance/policy/`, `services/api/governance/security/policy_engine.py` |
| L5 Enforcement | Make sure the owning runtime applies the decision | Domain authorities (auth, consent, mutation gateway, export governance) |
| L6 Assurance | Test whether the control actually works | Control validators, test suites, `isolation_verifier.py` |
| L7 Evidence | Keep results that can be checked independently | `audit_ledger.py`, `evidence_packs.py`, `integrity/chain_verifier.py`, release evidence |
| L8 Readiness | Decide whether a capability or deployment can operate | `config/readiness_model.yaml`, `scripts/production_status.py`, deployment readiness |

```text
product and infrastructure inventory
  -> classification
  -> regulatory and contractual applicability
  -> effective governance requirements
  -> existing runtime authorities -> control enforcement
  -> continuous assurance -> evidence and findings
  -> readiness authority
       -> Aether tenant transparency
       -> Kyber operator assurance
       -> release disposition
       -> external assessment packages
       -> remediation (feeds back into requirements)
```

## 3. Federated inventory

The inventory comes from existing registries, contracts, runtime discovery, and
infrastructure definitions. **No hand-maintained inventory may be created.**
`inventory_sources` in the registry names each source, and the validator
requires each one to exist.

| Inventory | What must be discovered | Federated source today |
| --- | --- | --- |
| Product surfaces | Pages, privileged components, 360s, lenses, interactions | `kyber-feature-surface-manifest.json`, `lens-registry.json`, `frontend_reachability.yaml` |
| Execution surfaces | Routes, workers, scheduled jobs, webhooks, callbacks, commands | `config/route_registry.yaml`, `governance/security/route_registry.py` |
| Client surfaces | SDK methods, CLI commands, MCP tools, mobile capabilities | `sdk-certification-v1.json`, `agent-operation-catalog.json` |
| Data assets | Tables, fields, files, caches, queues, embeddings, backups, exports | `config/storage_policies.yaml` |
| Intelligence assets | Models, datasets, features, algorithms, scoring, findings | `model-registry.json`, `intelligence-projection-registry.json`, `computation_inventory.yaml` |
| Identity assets | Users, agents, service accounts, credentials, roles, grants | `config/credential_contracts.yaml` |
| Infrastructure assets | AWS resources, networks, environments, external services | `terraform_resource_contracts.yaml`, `deployment_profiles.yaml` |
| External dependencies | Providers, packages, subprocessors, licenses, third-party APIs | `dependency_profiles.yaml`, `integration-consent-registry.json` |
| Organizational assets | Policies, contracts, IP, operational roles, business dependencies | **Gap:** no machine-readable source (PC-12) |

Every registered asset must end up with an owner, a classification,
dependencies, a lifecycle, applicable controls, and evidence requirements.
Where a source lacks a field, PC-01 extends that source. It does not copy rows
into a new list.

## 4. Governance across every data transformation

Restrictions travel with information through every stage:

```text
observation -> normalized fact -> resolved identity -> relationship
  -> graph state -> computed intelligence -> finding -> projection
  -> export -> external consumption
```

The canonical governance context has 14 attributes: tenant scope, surface scope,
subject scope, source authority, classification, permitted purpose, processing
authority, retention, residency, disclosure, training eligibility, linkage
eligibility, policy version, and revocation state. It is represented **by
reference**: a policy-decision identifier plus lineage, through existing
canonical contracts. It is never copied as a large metadata object onto every
graph edge. The existing truth levels (L0 raw evidence through inferred
relationships) in the root architecture stay the fidelity vocabulary.

**Data boundaries.** Each bubble of data (tenant, surface, data category) sits
behind a fence: vault, electric, wrought iron, or picket. The fence says what a
viewer may see and what a viewer may touch. Floors are enforced in CI from the
signal-use matrix, and the honest external posture is recorded with them. See
[Data boundaries](data-boundaries.md).

*Example.* A customer allows identity resolution across two tenant surfaces but
forbids combining that data for marketing. Aether may resolve the identity
where authorized (surface policy in `tenant-surface-registry.json`, purposes in
`consent-registry.json`). The combined information must still be refused for a
campaign, population, export, or training dataset with that purpose. The
`linkage_eligibility` and `permitted_purpose` attributes must survive every
downstream transformation. PC-05 and PC-07 must prove this with a test that
crosses the transformation chain.

## 5. Platform invariants

These are permanent architectural acceptance criteria. A new feature must show
that it preserves them before activation.

| Invariant | Required behavior | Domains |
| --- | --- | --- |
| INV-TENANT-ISOLATION | No unauthorized cross-tenant access | GOV-03 |
| INV-LEAST-PRIVILEGE | No implicit expansion of authority | GOV-02, GOV-09 |
| INV-PURPOSE-LIMITATION | No processing beyond effective permissions | GOV-04, GOV-05 |
| INV-PROVENANCE | No authoritative conclusion without supporting evidence | GOV-07, GOV-10 |
| INV-NON-RESURRECTION | Erased information cannot reappear through restoration or replay | GOV-06, GOV-07 |
| INV-OBSERVATION-ONLY | No unauthorized execution of customer activities (ADR-012) | GOV-09, GOV-17 |
| INV-INTELLIGENCE-FIDELITY | Unknown, inferred, and verified information stay distinguishable | GOV-10 |
| INV-REVOCATION | Revoked permissions stop authorizing affected operations | GOV-02, GOV-04 |
| INV-AUDITABILITY | Sensitive operations produce durable receipts | GOV-01, GOV-20 |
| INV-DATA-MINIMIZATION | Unnecessary sensitive information is not collected or retained | GOV-05 |
| INV-DEPLOYMENT-INTEGRITY | Runtime configuration matches the approved deployment | GOV-12, GOV-19 |
| INV-EVIDENCE-INTEGRITY | Missing or stale evidence cannot produce a passing verdict | GOV-20 |
| INV-POLICY-PRECEDENCE | Feature flags and entitlements never override mandatory restrictions | GOV-01, GOV-04 |
| INV-SURFACE-ISOLATION | Joining across surfaces requires applicable authority | GOV-03, GOV-05 |

INV-EVIDENCE-INTEGRITY is already enforced in one place. The legacy compliance
inventory reported 14 of 18 controls as "implemented" while 10 of their evidence
paths no longer existed after the `services/api/governance/` move. This change
fixes the paths, makes the inventory report
`implemented_without_evidence`, and makes the validator fail on any missing
legacy evidence path.

## 6. Continuous control assurance

A control has no single "implemented" status. It has independent dimensions:

| Dimension | States |
| --- | --- |
| Design | missing / defined / reviewed |
| Implementation | missing / partial / implemented |
| Integration | unwired / integrated |
| Enforcement (per environment) | disabled / shadow / enforced |
| Verification (per environment) | untested / local / ci / live |
| Evidence | missing / current / stale / invalid |
| Assessment | unassessed / internally_reviewed / externally_assessed |

```yaml
# Illustrative only — not a claim about any deployment.
control_id: TRUST-SESSION-01
governance_domains: [GOV-02]
implementation: implemented
integration: integrated
enforcement: {staging: enforced, production: enforced}
verification: {local: passed, ci: passed, staging: pending, production: unknown}
evidence: {status: incomplete}
disposition: not_fully_proven
```

**Migration rule.** The existing single `status` enum in
`config/control_catalog.yaml` stays valid while PC-02 runs.
`legacy_status_projection` in the registry records which single dimension each
legacy value speaks to. For example, `implemented` speaks only to
implementation. A legacy status must never be shown as a whole-control verdict.
The dimensions line up with the readiness model's split between implementation,
activation, and environment, so the two vocabularies do not compete:
readiness describes capabilities and assurance describes controls.

**OSCAL.** Evidence contracts should map to NIST OSCAL component definitions,
assessment plans, and assessment results where practical. OSCAL is an export
format only. The internal runtime does not depend on it.

## 7. Assurance levels and the aggregation rule

| Level | Definition |
| --- | --- |
| A0 Unassessed | Requirements and controls have not been set |
| A1 Architecturally positioned | Authorities, contracts, and control boundaries exist |
| A2 Technically positioned | Required technical controls are implemented |
| A3 Operationally positioned | Controls are enforced and validated in their intended environments |
| A4 Assessment-ready | Evidence, policies, and organizational responsibilities are prepared |
| A5 Formally assessed | An applicable external assessment or authorization is complete |

The target is A3 for supported capabilities and A4 for frameworks Aether chooses
to pursue. A5 is outside this blueprint. The registry marks it
`repo_settable: false`, matching the catalog rule that no control may claim
`externally_assessed` from inside the repository.

**No aggregate score may hide a failed critical control.** A P0 control that is
blocked, or whose evidence is missing, stale, or invalid, blocks its capability
or deployment whatever the other controls say. A deployment with excellent
documentation and broken tenant isolation stays blocked.

## 8. Deployment-aware assurance

The existing infrastructure profiles (`config/deployment_profiles.yaml`) stay as
they are. Governance baselines are separate and can be combined with them:

| Control area | Lean | Enterprise | Dedicated | Sovereign | Federal |
| --- | --- | --- | --- | --- | --- |
| Tenant isolation | Required | Enhanced | Infrastructure boundary | Restricted boundary | Assessed boundary |
| Audit integrity | Required | Enhanced | Dedicated evidence scope | Customer-specific | Framework-specific |
| Encryption | Required | Enhanced | Dedicated keys where required | Controlled key custody | Applicable validated cryptography |
| Identity security | Baseline | Enhanced SSO/MFA | Dedicated configuration | Restricted administration | Applicable federal requirements |
| Residency | Documented | Configurable | Contractual | Enforced | Boundary-specific |
| Recovery | Baseline | Contractual targets | Dedicated recovery | Regional controls | Assessment-specific |
| Evidence | Automated | Expanded | Boundary-specific | Customer-specific | Authorization preparation |

These are proposed targets, not verified capabilities. All five are
`status: proposed` in the registry. Acquisition readiness is a separate
assurance overlay (GOV-13, GOV-14, GOV-18). It covers transferability, IP,
licenses, reproducible builds, architecture documentation, dependencies,
operating costs, and organizational continuity. Keeping it separate stops
corporate due diligence from being confused with runtime infrastructure.

## 9. Regulatory and assurance perimeter

The framework categories are commercial assurance, privacy, AI governance,
software security, federal civilian, defense, financial, healthcare, children
and education, biometrics and location, and corporate acquisition. They are
listed in `framework_categories` in the registry.

Applicability is decided per deployment boundary, customer industry,
jurisdiction, permitted data classes, processing purposes, and contractual
obligations. It is never assumed globally. **Regulated processing that is not
supported stays prohibited or restricted until its requirements are met.**
Mappings are versioned and reviewed when external requirements change. NIST AI
RMF and NIST SSDF are the foundation models for the AI and secure-development
domains. The catalog already carries `nist_ssdf_mapping`, `owasp_asvs_mapping`,
and `owasp_masvs_mapping` as internal references.

Obligations that already apply by law cannot be deferred. Formal
certifications, optional regulated deployment environments, and assessment
spending can be scheduled when there is a commercial case for them.

## 10. Blind spots this blueprint adds

| Blind spot | Required addition | Work package |
| --- | --- | --- |
| Data poisoning and contagion | Source quarantine, contamination tracing, derived-state invalidation | PC-07 |
| Privacy leakage through inference | Controls on sensitive graph traversal and aggregate disclosure | PC-07 |
| Resurrection from backups | Reconcile erasures before restored systems serve traffic | PC-06 |
| Policy changes during processing | Reauthorize long-running jobs and pending exports | PC-05 |
| Agent credential compromise | Expiring credentials, containment, revocation, bounded authority | PC-08 |
| Customer misuse | Purpose restrictions, abuse monitoring, suspension | PC-04 |
| Model supply chain | Model provenance, dependency integrity, vendor data-use restrictions | PC-08 |
| Software acquisition | Transferable IP, reproducible builds, dependency licensing | PC-12 |
| Founder dependency | Independent recovery authority and operational succession | PC-12 |
| Accessibility | Accessible graph alternatives, keyboard navigation, assistive technology | PC-15 |
| Evidence privacy | Redaction, restricted access, and retention of assessment artifacts | PC-13 |
| Tenant offboarding | Complete export, revocation, deletion, and termination receipts | PC-06 |
| Configuration drift | Compare declared policy against effective deployed state | PC-10 |
| Provider termination | Revoke access and reconcile retained data derived from the source | PC-09 |
| Regulatory change | Versioned obligation mappings and analysis of affected controls | PC-14 |
| Financial processing integrity | Exact arithmetic, reconciliation, attribution fidelity, dispute correction | PC-07 |

These matter most for Aether because its value comes more and more from
combining information across systems that were traditionally kept apart.

## 11. Self-maintaining governance

When anyone adds a feature, whether a developer or an agent, the repository
works out the governance consequences:

```text
change detected (impact graph)
  -> affected surfaces and dependencies
  -> data classifications and processing purposes
  -> applicable control requirements (governance domains)
  -> missing enforcement or evidence
  -> selected verification suites (verification router)
  -> control assurance results
  -> feature and deployment readiness
```

This builds on `config/impact_graph.json` and `config/verification_router.yaml`
(the Verification Spine). It does not run a full compliance scan on every PR.
The first trigger is now live. Changes to the governance registry, the control
catalog, or the compliance inventory route to the `governance_domains` check.

| Trigger | Automatic response | Status |
| --- | --- | --- |
| Governance registry / control catalog change | Validate domains, invariants, catalog tags, legacy evidence | **Live** (`governance_domains` check) |
| New API route | Validate authorization and disclosure policy | Partial (route registry, backend reachability) |
| New database table | Require storage, retention, and erasure disposition | Partial (storage policies) |
| New SDK method | Validate collection, consent, and credential scope | Planned (PC-05) |
| New 360 slot | Validate provenance, rights, and disclosure behavior | Planned (PC-07) |
| New model | Require model inventory and evaluation requirements | Partial (model registry) |
| New connector | Require source rights, credentials, and licensing metadata | Partial (integration consent registry) |
| New MCP operation | Verify permissions, output restrictions, and delegated access | Planned (PC-08) |
| New AWS resource | Validate boundary, encryption, IAM, and logging | Partial (Terraform resource contracts) |
| Changed policy | Identify affected data, capabilities, and evidence | Planned (PC-04) |
| Changed dependency | Assess vulnerability, provenance, and license implications | Partial (dependency audit, advisory) |

The result is that compliance regressions are prevented, not just reported.

## 12. Kyber as the unified assurance workspace

Kyber becomes the operational interface to this architecture. It never becomes a
separate policy authority. It reads from the backend authorities and the control
registry. The planned workspaces are Governance Overview, Control Explorer,
Deployment Assurance, Data Governance, Privacy Operations, AI and Model
Assurance, Agent Assurance, Evidence Explorer, Risk and Remediation, Framework
Readiness, Acquisition Readiness, and Assessment Export. They register through
`kyber-feature-surface-manifest.json` like every other Kyber surface.

Aether's customer-facing interface shows a restricted subset limited to the
tenant's own data, permissions, access history, retention, integrations, and
privacy requests.

## 13. Work packages

| Package | Deliverable | Priority |
| --- | --- | --- |
| PC-00 | Harden existing CI, promotion, and privileged agents | P0 |
| PC-01 | Federated product and asset inventory | P0 |
| PC-02 | Canonical control registry and platform invariants | P0 |
| PC-03 | Durable audit integrity and isolation assurance | P0 |
| PC-04 | Classification, applicability, and policy precedence | P0 |
| PC-05 | Effective rights enforcement and revocation | P0 |
| PC-06 | Data lifecycle, retention, and non-resurrection | P0 |
| PC-07 | Governance of derived data and intelligence | P1 |
| PC-08 | Agent, AI, and ML assurance | P1 |
| PC-09 | External providers, licensing, and egress governance | P1 |
| PC-10 | Infrastructure, deployment, and sovereignty controls | P1 |
| PC-11 | Supply chain, vulnerability, and resilience assurance | P1 |
| PC-12 | Organizational, commercial, and acquisition readiness | P1 |
| PC-13 | Continuous evidence and Verification Spine integration | P1 |
| PC-14 | Framework mappings and assessment interoperability | P1 |
| PC-15 | Kyber, tenant transparency, and end-to-end assurance | P1 |

These are scopes, not necessarily separate PRs. PC-01 must reconcile what
already exists before the scope of the other packages is final. The
[reconciliation](current-state-reconciliation.md) records the first pass and the
first slice that has landed.

## 14. Keep it lean

| Avoid | Do instead |
| --- | --- |
| Separate compliance microservices | Existing domain authorities |
| A separate system for each framework | One control registry with mappings |
| Several duplicate inventories | An inventory generated from existing registries |
| Expensive permanent test environments | The existing staging wake/sleep lifecycle |
| Full compliance scans on every PR | Verification that follows the impact graph |
| Manual evidence spreadsheets | Structured evidence contracts |
| Dozens of Terraform profiles | Governance baselines that can be combined |
| Regulated infrastructure before it is needed | Explicit boundaries and prohibited capabilities |
| Dedicated compliance staff today | Automation and documented external dependencies |

## Before and after

| Today | After this blueprint |
| --- | --- |
| Security and governance features spread across the architecture | Uniform, measurable control coverage |
| Readiness tracked per feature | Readiness per feature, per control, and per deployment |
| A static compliance inventory | Live assurance backed by evidence |
| Separate privacy mechanisms | One coordinated privacy lifecycle |
| Policy enforced in individual domains | Consistent effective governance decisions |
| Selected compliance documentation | Versioned regulatory applicability |
| CI checks code changes | CI checks code changes and governance regressions |
| Kyber monitors platform operations | Kyber monitors operations and control effectiveness |
| Compliance preparation is a future project | Compliance preparation is a continuous property of the architecture |

## Scope limitation

This blueprint expands the architecture described in the 2026-12-22 repository
assessment. It is not a new exhaustive code audit. The reconciliation is a
first pass over the registries and governance paths named in it. Any further
service, registry, or contract must first be reconciled against the repository
under PC-01.
