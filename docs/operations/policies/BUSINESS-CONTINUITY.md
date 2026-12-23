---
title: Business Continuity Policy
slug: policies/business-continuity
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Business Continuity Policy

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

## Rules

- Durable stores are backed up as `docs/operations/BACKUP-RESTORE.md`
  describes, and a restore drill is run and recorded every 180 days
  (`operational_records`: `restore-drill`).
- Erasures are journaled outside the primary database so a restore cannot
  bring erased data back (`services/api/governance/consent/erasure_journal.py`).
- Incidents follow `docs/operations/incident-response.md`; personal-data
  breaches follow `docs/operations/runbooks/BREACH-NOTIFICATION.md`, rehearsed
  once a year (`operational_records`: `breach-tabletop`).
- Recovery objectives (how long Aether may be down and how much data it may
  lose) are not yet set; the owner sets them before production.
