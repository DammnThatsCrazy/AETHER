---
title: "ADR-015: Trading Observability"
slug: decisions/adr-015-trading-observability
section: reference
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
canonical_owner: platform@aether
---

# ADR-015: Trading Observability

**Status**: Accepted. Applies
[ADR-012](ADR-012-observation-only-everywhere.md) to trading; it adds no
carve-out. The plan is
[WO-18 Trading Observability](../plans/TRADING_OBSERVABILITY_PHASES.md) and the
contract is
[TRADING_OBSERVABILITY](../../reference/source-of-truth/TRADING_OBSERVABILITY.md).

## Context

People trade through wallets, aggregators, brokers and prediction markets, and
more and more of that trading is done by AI agents acting for them. A tenant
needs one record of it: who decided, which agent acted for whom under which
delegation, which platforms the order went through, which gates the desk ran,
and what came of it. Today that record is split across the trading tools
themselves, and nobody can show coverage: how much reported activity was
accepted, duplicated, refused for consent or left with an unknown route step.

That record is only trustworthy if Aether is not a party to the trade. If
Aether placed, protected or signed orders, its record would be self-attesting
and it would carry custody risk it is not built for.

## Decision

1. **Observation only.** Aether accepts reports of trading done elsewhere and
   never trades, signs, protects orders, holds keys or moves funds. Every
   observation carries `execution_by_aether: false`, and intake refuses
   execution and secret fields (`place_order`, `private_key`, and the like).
2. **Fifteen kinds onto existing events.** The kinds (`control`, `seat`,
   `review`, `follow_up`, `session`, `strategy`, `watch`, `intent`, `order`,
   `fill`, `rejection`, `position`, `liquidity`, `portfolio`, `performance`)
   map onto existing canonical agent events, so the Bronze → outbox →
   `silver_agent_execution_facts` spine carries them without a new event type
   or an SDK release.
3. **Attribution is explicit.** An observation names its actor. A principal
   must differ from the actor, only an agent acts for a principal, and a
   delegation id is required exactly when there is a principal.
4. **Consent is checked per human.** A human actor or principal needs a
   `financial_activity` receipt, plus `web3` for web3 activity. Revoking it
   refuses new reports and hides stored ones on read.
5. **Labels identify platforms and claim nothing else.** Route steps are
   classified against the built-in registry (94 references), the tenant
   registry, the tenant's own Dune label queries and an operator-granted
   Olympus Labs feed. A step is `known`, `unknown` or `ambiguous`; it is never
   guessed. Dune results with personal or trade columns are refused, a source
   above 10,000 rows is withheld, and a rollback needs the schedule stopped.
6. **Graph edges are context, not counted relationships.** The five new edge
   types (`ACTED_ON_PORTFOLIO`, `OWNS_REPORTED_PORTFOLIO`,
   `PORTFOLIO_ROUTED_VIA`, `PORTFOLIO_REFERENCES_INSTRUMENT`,
   `PORTFOLIO_USES_WALLET`) are excluded from the H2H/H2A/A2H/A2A layers. A
   reported portfolio reuses the `TRADING_ACCOUNT` vertex. Delegation reuses
   the existing `DELEGATES_TRADING_TO` (human principal) and `DELEGATED_TO`
   (agent principal) edges. Every edge is keyed once per relationship and
   carries no amounts or tickets.
7. **Coverage is measured.** Every rate is published with its numerator and
   denominator, per reporting source and window, with label feed states.
8. **Default off.** `FEATURE_TRADING_OBSERVABILITY` and
   `FEATURE_TRADING_PLATFORM_LABELS` default to off; staging turns them on and
   production stays off until the staging proof passes.

## Consequences

- The Access Kit offers trading as reads only. Submitting observations, the
  tenant registry and the Dune label feed are not named, so a CLI- or
  MCP-marked call to them is refused; tenants send observations to the REST
  intake with a write key.
- Amounts, results and fills are as reported and are not independently
  verified. Surfaces say so.
- Live captures (a Solana wallet route, Alpaca paper, Hyperliquid testnet) are
  proven at staging with approval; until then the journey tests use synthetic
  fixtures in each provider's shape.
