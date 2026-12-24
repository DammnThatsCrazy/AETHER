---
title: Runbook — Personal-Data Breach Notification
slug: runbooks/breach-notification
section: operations
visibility: I
audience: [ops, security, compliance]
status: beta
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 6
toc_depth: 2
---

# Runbook — Personal-data breach notification

> **Not legal advice.** This runbook prepares the decisions GDPR Art. 33 and 34
> require. It has not been exercised in a tabletop yet, and counsel should
> review it before it is relied on. The deadlines and roles it uses come from
> `breach_notification` in `config/privacy_processing.yaml`.

A personal-data breach is any security incident that leads to personal data
being destroyed, lost, changed, disclosed or accessed without authorization.
A breach does not need an attacker: a wrong-tenant export or a misconfigured
bucket is one too.

## Who Aether is for each kind of data

| Data | Aether's role | Who Aether tells | Deadline |
|---|---|---|---|
| Tenant end-user data (events, profiles, observations) | Processor | Every affected tenant (the controller) | Without undue delay after Aether becomes aware (Art. 33(2)) |
| Aether's own customer accounts, billing and security logs | Controller | The lead supervisory authority, and the people affected when the risk to them is high | 72 hours after Aether becomes aware (Art. 33(1)); people without undue delay (Art. 34) |

"Aware" means Aether has a reasonable degree of certainty that a breach
happened, not a final investigation. The clock starts then.

## Steps

1. **Open a `sev1` incident in Kyber** (`docs/operations/incident-response.md`)
   and record the time Aether became aware. Mark it as a possible
   personal-data breach in the description.
2. **Contain.** Revoke exposed credentials (`CREDENTIAL-ROTATION.md`), and
   raise the affected data categories to `vault` for the affected tenants
   (`PUT /v1/policy/fences/{data_category}`). The raise advances each tenant's
   revocation epoch, so exports built before it are refused at download.
3. **Scope it from evidence, not memory.**
   - Which tenants and data categories: the audit ledger
     (`docs/reference/security/audit-logging.md`) and access logs.
   - Whether the audit trail itself is intact: verify the tenant's hash chain.
   - Which exports or transfers left the platform: the export manifests carry
     the revocation epoch they were built under.
4. **Assess the risk to people.** Consider the data categories (explicit opt-in
   purposes such as credit, location and financial activity are high risk by
   default), how many people, whether the data was encrypted, and whether it
   can identify someone.
5. **Notify.**
   - Processor data: tell each affected tenant through its account contact,
     with what is known so far. Do not wait for the full picture; send updates
     as you learn more (Art. 33(4)).
   - Controller data: decide within 72 hours whether the breach is unlikely to
     result in a risk to people. If not unlikely, notify the authority. If the
     risk is high, tell the people affected.
   - Each notice states: what happened, the data categories and approximate
     numbers, likely consequences, measures taken, and a contact
     (`security_contact` in `config/privacy_processing.yaml`).
6. **Record every breach, notified or not** (Art. 33(5)): the facts, effects,
   decision and reasoning. Keep the record in the incident and link it from the
   post-incident review.
7. **Review.** Hold the post-incident review, file follow-up work, and update
   this runbook with anything that slowed you down.

## Open items

- Exercise this runbook in a tabletop and record the result as evidence for
  the `IR-incident-response` control.
- Name the supervisory authority and the internal decision-maker. The privacy
  contact is the shared team address (`privacy_contact` in
  `config/privacy_processing.yaml`); no DPO is appointed.
