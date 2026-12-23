---
title: Compliance Framework — GDPR & SOC 2
slug: compliance/overview
section: security
visibility: C
audience: [compliance, security, buyer]
status: stable
since_version: 0.1.0
source_files: [services/compliance/README.md, services/compliance/main.py, services/compliance/gdpr/, services/compliance/soc2/, services/compliance/policies/]
canonical_owner: compliance@aether
estimated_read_minutes: 12
toc_depth: 3
source_hashes:
  "services/compliance/README.md": "sha256:539ff325c63e7b7ca24fd7df279cb926e432caa643bb4b062d2986540a2d49ae"
  "services/compliance/gdpr/": "sha256:defe055e3f41644c22b4730345f1d4b37125a25ed16a25a9858a7da34f7d629e"
  "services/compliance/main.py": "sha256:2b8ddf37aca8aa4b645e40abb4a80be50828046b41afa9e97ddb1d29bf8ee2b8"
  "services/compliance/policies/": "sha256:68c0713cd6d1b4ab6f25cab6d2874d9fb25c00804335367ce9dc897c150aed8a"
  "services/compliance/soc2/": "sha256:51589309e9b249d5feef95879586b196f95c8e8e318314729721f19b0b507d33"
---

# Compliance Framework — GDPR & SOC 2

This page describes Aether's compliance posture, data-protection controls, and
the automated framework (`services/compliance/`) that operationalises
those obligations. It is intended for customers evaluating Aether and for
internal compliance and security teams.

> **Read this first.** Aether is **not** SOC 2 compliant, has no SOC 2 report,
> and makes no claim of GDPR compliance. It is preparing for those reviews.
> This page describes `services/compliance/`, a standalone package that is
> **not deployed** and is scheduled for removal
> (`repository-standalone-compliance-package` in
> `config/debt_retirement_ledger.yaml`). The live sources of control and
> privacy state are:
>
> - `config/control_catalog.yaml`, with assurance levels from
>   `npm run compliance:readiness`
> - `config/privacy_processing.yaml`
> - [GDPR Readiness](GDPR-READINESS.md)
>
> Figures below that come from the standalone package, including its readiness
> percentage, are the package's self-assessment. They are not an audit result
> and must not be quoted to customers.

## GDPR

### Privacy-by-design controls (Article 25)

Seven data-protection controls are applied at ingestion and storage:

| Control | Mechanism |
|---------|-----------|
| IP anonymisation | Last octet (IPv4) / last 80 bits (IPv6) zeroed before any persistence |
| Event vectorisation | High-cardinality identifiers replaced with opaque vectors for ML pipelines |
| Pseudonymisation | User IDs replaced with rotating pseudonyms in analytics exports |
| Data minimisation | Only fields listed in the active consent record are forwarded to sinks |
| Retention enforcement | Automated deletion jobs enforce per-purpose retention windows |
| Access logging | Every read of personal data generates an immutable audit record |
| Encryption at rest | All personal data encrypted with customer-managed KMS keys in production |

### Consent purposes

Aether's consent purposes are **registry-derived** and aligned with GDPR
Article 6. The canonical set lives in
`packages/shared/contracts/consent-registry.json`; the always-current enumeration
is the generated table `docs/_generated/consent-registry-table.md`. The base
(non-explicit-opt-in) purposes are:

| Purpose key | Description | Default |
|-------------|-------------|---------|
| `analytics` | Behavioural analytics and product telemetry | opt-in |
| `marketing` | Marketing communications and retargeting | opt-in |
| `personalization` | Recommendations + device fingerprinting (fingerprint-gated) | opt-in |
| `web3` | On-chain activity tracking and wallet analytics | opt-in |
| `agent` | AI agent interaction logging | opt-in |
| `commerce` | Transaction processing and payment telemetry | required for commerce features |

Explicit opt-in purposes (`financial_activity`, `credit`, `location`,
`economic_observability`, `cross_chain_observability`, `fraud_prevention`)
always require separate opt-in and are never granted by accept-all. See the
registry for the full set and per-purpose retention / DSR scope.

Consent state is stored per-user, per-purpose in DynamoDB with a full audit log
of changes. A consent withdrawal immediately suppresses the relevant event types
from all downstream sinks.

### Data subject rights (Articles 15–21)

| Right | Article | SLA |
|-------|---------|-----|
| Access | 15 | 30 days |
| Erasure ("right to be forgotten") | 17 | 30 days |
| Portability | 20 | 30 days |
| Restriction | 18 | Immediate |
| Objection | 21 | Immediate |
| Rectification | 16 | 30 days |

DSR requests are submitted through the customer portal. The compliance framework
automates discovery and deletion across all six data stores (Neptune, RDS,
ElastiCache, S3, OpenSearch, DynamoDB). Portability exports are generated as
NDJSON and made available for download within the SLA window.

### Data breach response

Aether's breach response pipeline follows an 8-step process with a 72-hour
supervisory authority notification target (GDPR Article 33):

1. Detection (automated alert or manual report)
2. Initial triage and severity classification
3. Containment — isolate affected systems
4. Evidence preservation — snapshot logs, disable rotation
5. Impact assessment — identify affected data subjects and categories
6. Notification decision — assess whether Article 33/34 thresholds are met
7. Supervisory authority notification (if required, within 72 hours of detection)
8. Data subject notification (if required, without undue delay)

The runbook is maintained in `services/compliance/gdpr/breach_response.py`.

### Data Protection Impact Assessments

Two DPIAs are currently pending completion:

- **ML Predictions DPIA** — covers the profiling and automated decision-making
  involved in the ML inference pipeline
- **Identity Resolution DPIA** — covers the Neptune knowledge-graph process that
  links anonymous sessions to identified users

Neither ML inference nor identity resolution is blocked by these DPIAs; the
assessments are in progress and being tracked in the compliance backlog.

### Record of Processing Activities

Nine processing activities are documented in the ROPA:

| Activity | Legal basis | Retention |
|----------|-------------|-----------|
| Analytics event collection | Consent (Art. 6.1.a) | 13 months |
| Marketing communications | Consent (Art. 6.1.a) | Until withdrawal |
| Identity resolution | Legitimate interest (Art. 6.1.f) | 24 months |
| Commerce transactions | Contract (Art. 6.1.b) | 7 years |
| AI agent interactions | Consent (Art. 6.1.a) | 12 months |
| Web3 wallet activity | Consent (Art. 6.1.a) | 24 months |
| Security audit logs | Legal obligation (Art. 6.1.c) | 7 years |
| Support communications | Contract (Art. 6.1.b) | 3 years |
| Employee data | Contract / Legal obligation | Duration of employment + legal minimum |

### Generated policy documents

The compliance framework generates six policy documents from canonical source
data at `services/compliance/policies/`:

- Privacy Policy
- Cookie Policy
- Data Processing Agreement (DPA) template
- Sub-processor list
- Retention Schedule
- Data Subject Rights procedure

These documents are regenerated whenever the underlying consent configuration
or ROPA changes.

## SOC 2

### Readiness status

The standalone package's own self-assessment lists 32 of its 34 controls as
implemented. That is not an audit result, the package is not deployed, and it
is not a SOC 2 readiness figure. The current control state is in
`config/control_catalog.yaml`. The package listed two controls as partial:

| Control ID | Description | Status |
|------------|-------------|--------|
| CC-3.2 | Penetration testing — evidence of scheduled third-party pentest | Partial — pentest scheduled, report not yet received |
| A-3.2 | Business continuity tabletop exercise — documented results | Partial — exercise scheduled, documentation in progress |

A SOC 2 Type II report has not yet been issued. Customers requiring a Type II
report should contact `compliance@aether` for current status and timeline.

### Control categories

The 34 controls are distributed across the five Trust Service Criteria:

| Category | Controls | Implemented |
|----------|---------|-------------|
| Security (CC) | 18 | 17 |
| Availability (A) | 6 | 5 |
| Confidentiality (C) | 4 | 4 |
| Processing Integrity (PI) | 3 | 3 |
| Privacy (P) | 3 | 3 |

### Key security controls

- Logical access managed via SSO (Okta) with MFA required for all staff
- Production access requires a time-limited access request and generates an audit record
- Quarterly access reviews — unused accounts deprovisioned within 5 business days of review
- Security awareness training required annually for all staff
- Vulnerability management: critical CVEs remediated within 24 hours, high within 7 days
- Incident response retainer in place with a qualified IR firm

## Compliance automation

The compliance framework is implemented in Python at `services/compliance/`.

| Module | Purpose |
|--------|---------|
| `gdpr/consent_manager.py` | Consent record read/write with audit log |
| `gdpr/dsr_processor.py` | Automated DSR discovery and deletion across all stores |
| `gdpr/breach_pipeline.py` | Breach detection integration and 8-step workflow |
| `gdpr/ropa.py` | ROPA record management and export |
| `soc2/evidence_collector.py` | Automated evidence collection for SOC 2 controls |
| `soc2/control_tester.py` | Continuous control testing with pass/fail verdicts |
| `policies/generator.py` | Policy document generation from canonical config |
| `audit/audit_logger.py` | Immutable audit log writer (append-only DynamoDB table) |

Control test results are written to a DynamoDB table and surfaced in the customer
portal compliance dashboard. Failed controls generate PagerDuty alerts to the
`compliance@aether` team.
