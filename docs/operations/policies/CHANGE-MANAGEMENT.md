---
title: Change Management Policy
slug: policies/change-management
section: operations
visibility: I
audience: [security, ops, compliance, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: security@aether
estimated_read_minutes: 4
toc_depth: 2
---

# Change Management Policy

> **DRAFT. Not adopted.** Written from the controls that exist in this
> repository so the owner can adopt, edit or reject it. It binds no one until
> `policies` in `config/governance_domains.yaml` records it as adopted,
> with who adopted it and when. Aether is not SOC 2 compliant; this policy is
> preparation, not a claim.

## Rules

- Every change reaches `main` through a pull request; the `ci / verdict`
  check is the single blocking authority (`AGENTS.md`).
- A change is reviewed by someone other than its author when a second
  person is available; until then the founder reviews and CI evidence is
  required.
- Infrastructure changes go through Terraform plans and the cost and profile
  gates (`scripts/release/`).
- Database changes are Alembic migrations checked by the migration safety
  gate.
- Third-party actions are pinned to commit SHAs
  (`scripts/security/check_action_pins.py`), and dependency updates arrive as
  pull requests (`.github/dependabot.yml`).
- Merging to `main` publishes the production websites; deploys to staging and
  production follow `docs/operations/` runbooks.
