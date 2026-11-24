---
title: Kyber Revenue Intelligence
slug: ai/kyber-revenue-intelligence
section: architecture
visibility: I
audience: [architect, dev-senior, ops, buyer]
status: beta
since_version: 0.1.0
source_files: [services/api/governance/admin/kyber_strategic.py, services/api/governance/admin/routes.py, apps/kyber-web/src/components/recommendation-observability-panel.tsx]
flags: []
related: [ai/kyber-strategic-observability, ai/playbooks, ai/recommendation-families]
source_hashes:
  "apps/kyber-web/src/components/recommendation-observability-panel.tsx": "sha256:7aa4bfb78ced06b43c567563ca81a208a9e2f85e53bd184265e736758318bae1"
  "services/api/governance/admin/kyber_strategic.py": "sha256:814a81f744d044cf8dbd533d29d53373772a2e1c97eeb97db084c271bb9b583a"
  "services/api/governance/admin/routes.py": "sha256:7229a73876d927926fe1ac82741d0e058b215538a9e7c23a3c9a84509c0cbfe8"
---

# Kyber Revenue Intelligence

Kyber Revenue Intelligence turns aggregate OODA value signals into internal Olympus Labs expansion, packaging, customer success, and vertical solution recommendations.

It is internal-only and never exposes raw tenant-private graph intelligence across tenants.

## Opportunity logic

Revenue opportunities are generated from:

- tenants with measurable observed value and healthy outcome capture
- tenants with stale or incomplete loops that need services intervention
- recommendation families with strong adoption and success rates
- playbook templates with recurring runs and ROI
- vertical solution signals across fraud, agent governance, growth, and operational reliability

Opportunity types include:

- `usage_expansion`
- `module_expansion`
- `integration_expansion`
- `services_expansion`
- `enterprise_expansion`
- `government_solution`

Each opportunity includes a reason, supporting aggregate metrics, estimated value, confidence, and recommended Olympus action.

## Internal recommendation examples

- Tenant is ready for Decision Intelligence Pro upsell when expansion score is strong and value capture is visible.
- Tenant has stale loops and low outcome capture, so Kyber recommends an implementation review.
- Fraud-review usage and avoided-loss value suggest a Fraud & Risk module packaging opportunity.
- Agent Governance adoption across tenants suggests an enterprise module or government package.

## API example

```http
GET /v1/admin/kyber/revenue-opportunities?window=90d
```

The response returns an internal opportunity feed. Tenant-level account health is allowed for Olympus operators; cross-tenant opportunity rows use aggregate product signals and operational diagnostics rather than raw tenant evidence.

## Agentic operator endpoints

Kyber operators can inspect per-tenant agentic activity and economic health via:

| Endpoint | Description |
|---|---|
| `GET /operator/agentic/overview` | Cross-tenant aggregate: active agents, active delegations, total spend, subagent count, abandoned payment count, top protocols/providers/capabilities, recent failures |
| `GET /operator/agentic/agents/{agent_id}` | Single agent detail: config, the behavior profile of the config's tenant, intent and settlement counts, recent executions |
| `GET /operator/agentic/authorization-violations` | Delegations that exceeded their granted scope (revoked entries as proxy signal) |
| `GET /operator/agentic/spend-limits` | Agents whose total spend exceeds 3× the per-agent average — potential budget overruns |
| `GET /operator/agentic/trust` | Agent behavior profiles ranked by risk_score for trust triage |
| `GET /operator/agentic/x402/flows` | Recent x402 payment lifecycle flows across tenants |
| `GET /operator/agentic/x402/failures` | Recent payment failures for remediation |
| `GET /operator/agentic/x402/timeouts` | Payment timeout events |
| `GET /operator/agentic/settlements` | Recent settlement events |
| `GET /operator/agentic/delegations` | Active delegation grants |
| `GET /operator/agentic/subagents` | Registered subagent relationships |
| `GET /operator/agentic/anomalies` | Behavioral anomaly signals |

All endpoints require Kyber operator authentication and are cross-tenant read-only.

The overview, anomaly and spend-limit numbers are computed in the database (counts,
distinct counts and groupings over the full tables), never from a capped row read. The
list endpoints (`agents`, `x402/flows`, `x402/failures`, `x402/timeouts`, `settlements`,
`delegations`, `subagents`, `authorization-violations`, `trust`) take `limit` (default
100, at most 500) and `offset`, and return the true total as `count` with `has_more`.

## Identity health operator endpoints

Kyber operators can audit identity resolution quality across all tenants:

| Endpoint | Description |
|---|---|
| `GET /v1/admin/kyber/identity-health` | Per-tenant identity quality metrics (total entities, aliases, conflict rate) |
| `GET /v1/admin/kyber/resolution-queue` | Paginated global conflict queue across all tenants |
| `GET /v1/admin/kyber/merge-split-audit` | Cross-tenant merge/split ledger (date-range filtered) |
| `GET /v1/admin/kyber/resolution-health` | Per-tenant resolver throughput, error rate, queue depth |

All four require `kyber:identity:read` permission. Results are read-only — no identity writes go through Kyber endpoints.

## Governance

Kyber revenue recommendations do not execute tenant actions. They are internal operator guidance for account planning, product packaging, and solution strategy. Tenant-facing decisions, approvals, actions, and outcomes still flow through governed Aether OODA APIs.
