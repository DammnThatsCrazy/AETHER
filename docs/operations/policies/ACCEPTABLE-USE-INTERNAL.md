---
title: Acceptable Use Policy (internal)
slug: policies/acceptable-use-internal
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Acceptable Use Policy (internal)

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

This policy covers people who work on Aether. The customer-facing acceptable
use terms are in `packages/ui/marketing/content/shared/acceptable-use.md`.

## Rules

- Use customer data only to run, support and secure the service, and only
  as the customer instructs.
- Do not copy customer data to personal devices, personal accounts or tools
  that are not approved subprocessors (`config/privacy_processing.yaml`).
- Do not commit secrets; the secret scan blocks them
  (`scripts/security/secret_scan.py`).
- Report a suspected incident or vulnerability at once
  (`SECURITY.md`, `docs/operations/runbooks/BREACH-NOTIFICATION.md`).
- Complete security and privacy training when you join and once a year
  (`operational_records`: `security-training`).
