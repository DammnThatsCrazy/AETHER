---
title: GDPR Readiness
slug: compliance/gdpr-readiness
section: security
visibility: I
audience: [security, compliance, buyer]
status: beta
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 5
---

# GDPR Readiness

> **Not a statement of GDPR compliance and not legal advice.** This maps
> existing capabilities to GDPR principles for **readiness**; compliance
> requires legal review, a DPA program, and DPO/counsel sign-off.

## Principle → capability mapping

| GDPR area | Capability | Readiness |
| --- | --- | --- |
| Lawful basis / consent | Consent service + per-purpose gating (SDK `ConsentModule`) | implemented |
| Right of access / portability | Data requests (DSR) handling | implemented |
| Right to erasure | Retention + audit-preserving deletion (`services/api/governance/security/retention.py`) | implemented |
| Storage limitation | Retention policies per resource type | implemented |
| Integrity / confidentiality | Tenant isolation, secrets vault, audit ledger | implemented |
| Records of processing (Art. 30) | `config/privacy_processing.yaml`: controller activities and subprocessors; processor activities come from the consent registry's purposes | documented: regions, transfer mechanisms and controller retention are unconfirmed |
| Data minimization | Secret sanitization; no raw secrets in exports | implemented |
| Revocation reaches in-flight work (Art. 7(3), 17) | Per-tenant revocation epoch: an export or egress built before a fence raise, erasure, consent withdrawal or tenant deletion is refused (`services/api/governance/policy/revocation_epoch.py`) | implemented |
| Response deadlines (Art. 12(3)) | Per-jurisdiction deadline, one extension and an overdue view on every data subject request (`services/api/governance/consent/dsr_deadlines.py`) | implemented |
| Automated decisions (Art. 22) | `automated_decisions` in `config/privacy_processing.yaml`; fraud reviews record the signed-in reviewer | documented: Aether supplies signals, the tenant decides |
| Impact assessments (Art. 35) | `impact_assessments` in `config/privacy_processing.yaml`, one draft per explicit opt-in purpose | drafted: not signed off |
| Breach notification (Art. 33, 34) | [Breach notification runbook](runbooks/BREACH-NOTIFICATION.md) | documented: not yet exercised |
| Transparency to the tenant (Art. 13, 28(3)(h)) | `GET /v1/policy/posture` shows a tenant its boundaries, purposes, retention, subprocessors and framework states; `npm run compliance:trust-pack` renders the same for procurement | implemented: generated from the registries, never claims certification |

## External work required

Each control's GDPR articles are listed in `gdpr_article_mapping` in
`config/control_catalog.yaml`. These are readiness references, not
assessments. The subprocessor list is drafted in `config/privacy_processing.yaml`.
A CI check fails if the backend imports a vendor SDK the register doesn't
declare. Still to do outside the repository:

- confirm each subprocessor's region and transfer mechanism (SCCs or adequacy)
- have counsel review the DPA template
- exercise the breach-notification procedure
- complete a privacy review with counsel

See
[Privacy Review](PRIVACY-REVIEW.md), [Data Retention Review](DATA-RETENTION-REVIEW.md),
and [Security Readiness](SECURITY-READINESS.md).
