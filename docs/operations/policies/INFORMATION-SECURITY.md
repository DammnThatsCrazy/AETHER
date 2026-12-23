---
title: Information Security Policy
slug: policies/information-security
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Information Security Policy

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

## Purpose and scope

How Aether protects the confidentiality, integrity and availability of the
data it holds: its customers' data (as processor) and its own (as
controller). It covers the platform in `services/`, the web applications in
`apps/`, the SDKs in `packages/`, the infrastructure in `infra/`, and
everyone with access to them.

## Principles

- **Least privilege.** Access is granted per role and permission
  (`services/api/shared/auth/`), never shared.
- **Tenant isolation.** Every query is scoped to one tenant and checked
  (`docs/reference/security/tenant-isolation.md`).
- **Privacy by default.** Data categories start behind fences
  (`services/api/governance/policy/fences.py`) and consent is checked before
  data is used.
- **Evidence over assertion.** A control counts only with recorded evidence
  (`config/control_catalog.yaml`, `scripts/compliance/record_evidence.py`).

## Responsibilities

The owner (the founder until a security lead is named) owns this policy,
approves exceptions, and reviews it once a year (`operational_records`:
`policy-review`).

## Related policies

Access control, acceptable use, vendor management, change management, and
business continuity, all in this folder.
