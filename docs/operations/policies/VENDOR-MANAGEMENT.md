---
title: Vendor Management Policy
slug: policies/vendor-management
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Vendor Management Policy

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

## Rules

- Every third party that processes personal data for Aether is listed in
  `config/privacy_processing.yaml` before it is used, with what it does, what
  data it gets, its region and its transfer mechanism.
- The validator fails when the backend imports a vendor SDK that no
  subprocessor or tenant connector claims
  (`scripts/validate_privacy_processing.py`).
- Adding or removing a subprocessor is recorded in `subprocessor_changes`;
  customers are told before a new one is used (`change_notice`).
- Each subprocessor's security terms (DPA, certifications, region) are
  reviewed before use and once a year (`operational_records`:
  `vendor-review`).
