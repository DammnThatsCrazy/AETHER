---
title: Agent wallet evidence from development through production
slug: plans/agent-wallet-evidence
section: architecture
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent wallet evidence from development through production

## Decision

Extend [WO-13 agent correlation](UNIFIED_INTELLIGENCE_CONVERGENCE_V4.md), [WO-17 Work Evidence](WORK_EVIDENCE_PHASES.md) and [WO-18 trading observations](TRADING_OBSERVABILITY_PHASES.md). A tenant should be able to ask which deployment used a budget, what the merchant received and whether the requested work was accepted. Aether observes and assesses under [ADR-012](../decisions/ADR-012-observation-only-everywhere.md) and [ADR-014](../decisions/ADR-014-work-evidence.md). Wallet creation, custody, spending, grant issuance and revocation remain with external systems.

The [provenance registry](../../../services/api/value/x402/provenance.py) has two live settlement topics from one observer. Five retired commerce producers' topic mappings remain for historical interpretation. Never restore the retired control plane or build a second payment writer.

What each branch holds today is a command, not a table that goes stale:

```sh
python scripts/release/agent_economics_baseline.py
```

See the [measurement rules](AGENT_ECONOMICS.md) and the
[delivery program](AGENT_ECONOMICS_PROGRAM.md) for what was built on top.

## First increment

The existing analytics-gated `POST /v1/work-evidence/interfaces/x402_v2/map` calls the [header mapper](../../../services/api/intelligence/work_evidence/interfaces/x402_v2.py). It recognizes the [x402 NEAR Intents exact route](https://github.com/x402-foundation/x402/pull/3370) in selected V2 terms or a single offer. Unselected mixed offers involving this route produce no inferred cost. Direct and legacy payment mapping retain their existing paths.

- A quote can allocate a single-use instrument. Its deposit address is separate from the destination recipient. Keep atomic values as strings in their respective assets and networks. Map the operation credential only by its presence. Never return the credential, raw signatures, deposit memo or refund address from route fields.
- Expose `payment.route.state` for offered, quoted, pending, delivery_reported, refund_reported, failed, held, duplicate, conflicting, unselected or unknown evidence. A destination transaction ID can be absent. An unverified reported delivery leaves `settled=false` and `cost=null`. This is a refusal to certify settlement from headers, not evidence of failure. There is no grant assessment, persistence, provider authentication or network call in this mapper.
- Example fixture: 1.005 USDC on Arbitrum → deposit → 1.000 USDC to the seller on Base. A pending retry remains one attempted purchase. Do not sum the two amounts, infer the difference is a fee, or infer that the agent controls either address. A linked unused-buffer return after success does not reverse the sale.
- This candidate needs route context. A response alone cannot reliably distinguish a routed payment. Collect the chosen requirement with the receipt at the tenant boundary. Keep raw headers out of storage and logs. Keep routed deposits out of the direct capture path until it can distinguish a deposit from seller payment. The direct [observer](../../../services/api/value/x402/settlement_observer.py) verifies one transfer. Its [asset table](../../../services/api/value/x402/verification.py) lacks Arbitrum USDC, so this example cannot demonstrate an end-to-end verified payment.

## Next increments and exit criteria

| Sequence and owner | Deliverable | Required proof before expanding |
|---|---|---|
| 1. Identity and agent correlation | Extend [bindings](../../../services/api/actions/agent_correlation/bindings.py) and existing deployment identity. Record issuer, account, chain, role, validity, received time, evidence reference and withdrawal. Separate creator, session signer, custodian, recovery administrator, sponsor, payer and recipient. | Two agents share one wallet, a worker rotates signers, a registration transfers and an unregistered worker receives funds. Resolve only the evidenced interval. No inferred human merge, key control or attribution by amount and time. |
| 2. Work Evidence and lineage | Bind an exact deployment, run, task, observed grant and provider session to one attempt. Reuse [scope assessment](../../../services/api/intelligence/work_evidence/assess.py) including ancestor and revocation evidence where supported. Preserve unknown lineage. | Distinguish an action after revocation from a late settlement. Recompute on a late correction. Deny cross-tenant joins and suppress withdrawn evidence on replay. |
| 3. Value and interoperability | Obtain authorized facilitator and merchant receipts. Join legs by tenant, provider connection and opaque instrument reference derived within the trusted boundary from origin network, deposit address and optional memo. Preserve replacement transactions and event position. Reuse [interop replay patterns](../../../services/api/graph/interop/correlation.py) and [economic links](../../../services/api/value/economic/operation_linkage.py). | A direct Base Sepolia control, routed fixture, unsupported network, reorg, duplicate, late delivery, refund, held deposit and failed service. Corroborate each supported leg independently before promotion. One operation, no double count. Only the established authority may emit terminal events. |
| 4. Intelligence and tenant UX | Put evidence and corrections on the existing Agent 360, Execution 360 and case surfaces. Use Kyber for lag, unknowns and replay diagnostics. Extend the relationship registry and GraphMutationGateway only after semantics are proven. | Every claim links to evidence, dates and missing facts. Operator reads respect tenant boundaries. Exercise erasure, retention, exports and disabled-feature behavior. |
| 5. Olympus research | Compare wallet-only, registry and instrumented evidence. Separate funding, prepaid service credits, consumed credits, earned proceeds, refunds and external bills. A credit purchase funds future work and must not also be counted as a second expense when usage is recorded. | Measure precision, abstention, disagreement, coverage, lag and cost per reconciled task by source. No self-funding label without external earnings and complete cost evidence. Cross-tenant research requires separate rights. |

## Promotion and rollback

1. **Development.** Refresh the three refs and compare the candidate to its actual base. Keep the first change map-only. Run the [mapper fixtures](../../../services/api/tests/unit/test_work_evidence_interfaces.py), [route tests](../../../services/api/tests/agent_correlation/test_work_evidence_journey.py), existing agent correlation, lineage and x402 suites. New persistent claims require a versioned registry, source authority, rights and erasure coverage, migrations, replay and SDK compatibility before a writer ships. Follow the repository's finalization workflow and hosted CI verdict before merging.
2. **Staging.** Use the existing reviewed development → staging promotion. Inspect what else the promotion enables. The newer [staging profile](../../../config/release/feature_flags/staging.yaml) includes Work Evidence, marketplace and chain checks. Do not infer that the old staging runtime supports them. Verify actual resolved flags, API and worker image digests, schema revision and a tenant entitled to the experiment. Run synthetic cases first, then a permitted test provider in shadow mode. Compare the existing direct case before and after. Require zero unauthorized joins, duplicate costs, unearned settlement claims and replay differences in the fixture set. Demonstrate rollback and cleanup.
3. **Production.** The [production profile](../../../config/release/feature_flags/production.yaml) defaults unlisted features off. The [founding-tenant release](../../../config/founding_tenant_release.yaml) excludes economic and payment domains. Verify production web and API independently. Use a separately approved staging → main promotion and [immutable delivery](../../../.github/workflows/deploy.yml) with the successful staging deployment run and approved release manifest checksum. Verify running digests and effective flags. Enable only a separately authorized tenant cohort after the allowlist and kill switch exist. A global Work Evidence flag alone does not isolate a tenant.
4. **Stop and recover.** Stop on a false settlement, cross-tenant link, leaked credential, duplicate value or broken withdrawal. For this map-only increment restore the previous mapper build. Avoid disabling unrelated cases. Before any persistence, require a route-specific switch, a last-good checkpoint, compatible readers and a proven projection rebuild. Revert to the prior approved manifest, retain source evidence under its rights and replay only affected records. Check direct payments and tenant isolation again.

Record release SHA, source run, deployment run, manifest checksum, live API and worker digests, schema revision, effective flags, tenant scope, fixture results, unknowns and rollback proof together. A successful source test or build cannot fill an empty runtime field.
