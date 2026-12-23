---
title: Access Control Policy
slug: policies/access-control
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Access Control Policy

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

## Rules

- Each person has their own account; shared accounts and shared credentials
  are not allowed.
- Access follows role and permission checks in the API
  (`require_permission`), and platform operator routes need the platform
  operator role (`tests/security/test_admin_routes_require_platform_operator.py`).
- Production cloud access uses short-lived credentials (GitHub OIDC to AWS in
  `.github/workflows/`); long-lived keys are not issued to people.
- API keys are looked up by hash (`services/api/shared/auth/auth.py`) and
  revoked on tenant deletion; provider credentials are stored encrypted per
  tenant (`docs/reference/security/credential-handling.md`).
- Leavers lose access the day they leave (Kyber workforce offboarding,
  `docs/operations/runbooks/KYBER_WORKFORCE_OFFBOARDING.md`).

## Reviews

Access to production, the cloud account, GitHub and the identity provider is
reviewed every 90 days; each review is recorded (`operational_records`:
`access-review`).
