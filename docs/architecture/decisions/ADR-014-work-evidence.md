---
title: "ADR-014: Work Evidence for AI-Agent Work"
slug: decisions/adr-014-work-evidence
section: reference
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
canonical_owner: platform@aether
---

# ADR-014: Work Evidence for AI-Agent Work

**Status**: Accepted. Applies
[ADR-012](ADR-012-observation-only-everywhere.md) to work cases; it adds no
carve-out. The plan is
[WO-17 Work Evidence](../plans/WORK_EVIDENCE_PHASES.md).

## Context

Tenants pay AI agents to do work people used to do: investigate a payment
exception, reconcile an order, answer a ticket. Some of that work is hired
through outside marketplaces (AgenC first) and settled on chain. Buyers need
one record of each piece of work: who authorized it, which agent did it, what
it cost, how the result was checked, who accepted it, and what followed.

That record is only worth anything if Aether is not a party to the work. If
Aether ran the agent, approved the result or paid for it, its evidence would
be self-attesting.

## Decision

Work evidence has three roles, and Aether only ever holds the last one.

| Role | Who | Examples |
|---|---|---|
| Execute | The tenant's systems, the agent, the marketplace | The agent reads Shopify and Stripe; a marketplace assigns the task |
| Approve and pay | The tenant's people and tools; the marketplace's escrow | A reviewer resolves the case in the tenant's case tool; escrow settles |
| Observe, verify, assess | Aether | Record the grant, attempts, verdicts and costs; corroborate settlement; judge scope after the fact |

Concretely:

1. **Grants are recorded, never issued.** A grant is an observation of
   authority given elsewhere (`ObservedGrant`). Aether never creates, widens
   or revokes a grant in the source system. A revocation is recorded when it
   is observed. A recorded grant is immutable except for that revocation.
2. **Scope is assessed after the fact.** `assess_scope` compares each observed
   action with the grant that was in force when the action happened:
   cross-tenant, revoked, expired, before issue, action or resource not
   granted, wrong grantee, no grant. The result is an assessment on the case;
   Aether blocks nothing.
3. **Verdicts are the tenant's.** A verdict comes from the tenant's case tool
   (an observed event) or from a named tenant user in Aether (a tenant
   annotation). Each carries its source and binds to one attempt and the
   digest of that attempt's artifact. Aether's own evaluator checks are kept
   apart from verdicts and are never presented as acceptance.
4. **Costs are graded by evidence.** Estimated, incurred and settled costs are
   kept separately; a settled cost replaces the incurred cost for the same
   item. A chain receipt that has not been corroborated through the tenant's
   or operator's RPC stays `claimed`.
5. **Handling time is observed.** Operator minutes come from case-tool
   timestamps only. A case without those events reads `unknown`, never an
   estimate.
6. **Evidence is reproducible.** The evidence packet is canonical JSON with a
   SHA-256 digest. Rebuilding the packet from the same records gives the same
   digest. A signed summary leaves Aether only when the tenant authorizes that
   disclosure, and it carries the minimum fields needed to check it.
7. **Marketplaces are read-only sources.** The AgenC connector reads tasks,
   settlements and receipts. It never posts, bids, accepts or settles.
8. **Billing is the tenant's choice.** Evaluating a case is entitled
   (`work_evidence.enabled`) and metered (`work_evidence_case`) once per case
   revision, with a dry-run estimate and a monthly allowance.

## Consequences

- The scorecard can be shown to a buyer as independent evidence: Aether did
  not choose the outcome it measures.
- Some questions stay unanswered. If the tenant's case tool sends no events,
  handling time is `unknown`. If a receipt cannot be corroborated, the cost
  stays `claimed`. The pilot gates count these as missing evidence, not as
  passes.
- x402 stays observation-only (ADR-012). WO-17 reads x402 V2 wire fixtures and
  settlement observations. It does not pay.
- A future request to have Aether approve, route or pay for agent work needs a
  new ADR. It cannot be added under this one.
