"""Offline, single-tenant experiment for WO-17. No reads, writes or authority.

Replay a synthetic 90-day cut in one reporting unit. Explicit roles and hires
are scenario assumptions. Never infer principals from addresses or volume.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .contracts import CostRecord, iso, parse_time

Ref = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_.:/-]+$")]
Units = Annotated[int, Field(ge=0, le=10**30)]
WINDOW = timedelta(days=30)
PERIODS = range(3)


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Plan(_Row):
    cap: Units
    outstanding: Units  # Future cost commitments, excluding incurred expense.
    bills_complete: bool
    receipts_complete: bool


class Role(_Row):
    actor: Ref
    kind: Literal["human", "agent"]
    organization: Ref
    mandate: Ref
    plans: list[Plan] = Field(min_length=3, max_length=3)


class Binding(_Row):
    role: Ref
    network: Ref
    account: Ref
    start: str
    end: str  # Exclusive, clipped at withdrawal, revocation or expiry.


class Operation(_Row):
    operation: Ref  # Canonical economic line, shared by all transport legs.
    evidence: Ref  # Canonical source line, not a transaction hash alone.
    role: Ref
    at: str
    unit: Literal["USD"]
    amount: Annotated[Units, Field(gt=0)]
    kind: Literal["sale", "refund", "hire", "cost", "seed", "subsidy", "transfer", "prepay"]
    binding: Ref | None = None
    task: Ref | None = None
    supplier: Ref | None = None
    payer: Ref | None = None
    relation: Literal["independent", "related", "unknown"] | None = None
    original: Ref | None = None
    category: Ref | None = None


class Scenario(_Row):
    tenant: Ref
    start: str
    unit: Literal["USD"]
    roles: dict[Ref, Role] = Field(min_length=1, max_length=100)
    bindings: dict[Ref, Binding] = Field(max_length=1000)
    operations: list[Operation] = Field(max_length=10000)


def expense(record: CostRecord, *, role: str, operation: str) -> Operation:
    """Adapt one selected, reconciled expense. Do not count payment again."""
    if (
        record.stage not in {"incurred", "settled"}
        or record.verification != "verified"
        or not record.source_ref
        or record.kind == "settlement"
    ):
        raise ValueError("need a sourced, verified usage or fee record")
    decimals = 2  # USD cents only

    # No rounding, even above the default Decimal context precision.
    value = Decimal(record.amount)
    if not value.is_finite() or not 0 < value <= 10**30 or value.adjusted() < -decimals:
        raise ValueError("invalid expense")
    numerator, denominator = value.as_integer_ratio()
    atomic, remainder = divmod(numerator * 10**decimals, denominator)
    if remainder:
        raise ValueError("fractional reporting unit")
    return Operation(
        operation=operation,
        evidence=record.source_ref,
        role=role,
        kind="cost",
        unit=record.asset,
        amount=atomic,
        at=record.at,
        task=record.attempt_id,
        category=record.kind,
    )


def _lines(s: Scenario) -> list[tuple[int, Operation]]:
    start = parse_time(s.start, "start")
    bounds = {}
    for key, binding in s.bindings.items():
        lo, hi = parse_time(binding.start, "start"), parse_time(binding.end, "end")
        if binding.role not in s.roles or lo >= hi:
            raise ValueError("invalid role binding")
        bounds[key] = (lo, hi)

    seen: dict[str, Operation] = {}
    sources: set[str] = set()
    refunded: Counter[str] = Counter()
    result = []
    for row in sorted(
        s.operations, key=lambda x: (parse_time(x.at, "at"), x.kind == "refund", x.operation)
    ):
        if row.operation in seen:
            if row != seen[row.operation]:
                raise ValueError("conflicting operation")
            continue
        if row.evidence in sources:
            raise ValueError("reused evidence line")
        at = parse_time(row.at, "at")
        period = (at - start) // WINDOW
        if period not in PERIODS or row.unit != s.unit or row.role not in s.roles:
            raise ValueError("outside scenario")
        if row.binding:
            link = s.bindings.get(row.binding)
            if (
                not link
                or link.role != row.role
                or not bounds[row.binding][0] <= at < bounds[row.binding][1]
            ):
                raise ValueError("missing, expired or unrelated binding")
        fields = {
            k for k in ("supplier", "payer", "relation", "original", "category") if getattr(row, k)
        }
        required = {
            "sale": {"payer", "relation"},
            "hire": {"supplier"},
            "refund": {"original"},
            "cost": {"category"},
        }
        if fields != required.get(row.kind, set()) or (
            row.kind in {"sale", "hire"} and not row.task
        ):
            raise ValueError("invalid operation attribution")
        if row.kind == "hire" and (row.supplier not in s.roles or row.supplier == row.role):
            raise ValueError("invalid supplier")
        if row.kind == "refund":
            original = seen.get(row.original or "")
            if not original or original.role != row.role or original.kind != "sale":
                raise ValueError("missing original sale")
            refunded[original.operation] += row.amount
            if refunded[original.operation] > original.amount:
                raise ValueError("excess refund")
        sources.add(row.evidence)
        seen[row.operation] = row
        result.append((period, row))
    return result


def project(s: Scenario, *, tenant: str) -> dict[str, Any]:
    """Report observed scenario totals. Coverage is a hypothesis, never a verdict."""
    if s.tenant != tenant:
        raise ValueError("tenant mismatch")
    actors: dict[str, str] = {}
    scopes: dict[str, set[str]] = defaultdict(set)
    identities = set()
    parties = set(s.roles)
    for key, role in s.roles.items():
        identity = (role.actor, role.organization, role.mandate)
        if identity in identities or actors.setdefault(role.actor, role.kind) != role.kind:
            raise ValueError("ambiguous identity")
        identities.add(identity)
        parties.update((role.actor, role.organization))
        for name in ("role/" + key, "actor/" + role.actor, "org/" + role.organization, "portfolio"):
            scopes[name].add(key)

    lines = _lines(s)
    by_id = {row.operation: row for _, row in lines}
    relations: dict[str, str] = {}
    for _, row in lines:
        if row.payer and row.relation:
            if (
                row.payer in parties
                and row.relation == "independent"
                or relations.setdefault(row.payer, row.relation) != row.relation
            ):
                raise ValueError("conflicting payer relationship")

    def summarize(keys: set[str], period: int) -> dict[str, Any]:
        totals: Counter[str] = Counter()
        payers: Counter[str] = Counter()
        costs: Counter[str] = Counter()
        reasons = set()
        trace = []
        for key in keys:
            plan = s.roles[key].plans[period]
            if not plan.bills_complete:
                reasons.add("missing_costs")
            if not plan.receipts_complete:
                reasons.add("missing_receipts")
        for index, row in lines:
            if index != period:
                continue
            buyer = row.role in keys
            supplier = row.supplier in keys
            if not buyer and not supplier:
                continue
            trace.append(row.operation)
            if row.kind == "hire":
                if buyer and supplier:
                    totals["eliminated"] += row.amount
                elif buyer:
                    totals["outsourced"] += row.amount
                else:
                    totals["contract_income"] += row.amount
            elif row.kind in {"sale", "refund"}:
                sale = by_id[row.original] if row.original else row
                signed = -row.amount if row.original else row.amount
                if sale.relation == "unknown":
                    reasons.add("unknown_payer")
                if sale.relation == "independent":
                    payers[sale.payer or ""] += signed
                totals[str(sale.relation)] += signed
            elif row.kind == "cost":
                costs[str(row.category)] += row.amount
            else:
                totals[row.kind] += row.amount
        spend = sum(costs.values()) + totals["outsourced"]
        net = totals["independent"]
        if not spend:
            reasons.add("no_cost_basis")
        plan = s.roles[next(iter(keys))].plans[period] if len(keys) == 1 else None
        return {
            "operations": trace,
            "costs": dict(costs),
            "spend": spend,
            **{
                k: totals[k]
                for k in (
                    "independent",
                    "related",
                    "unknown",
                    "seed",
                    "subsidy",
                    "transfer",
                    "prepay",
                    "contract_income",
                    "outsourced",
                    "eliminated",
                )
            },
            "service_margin": net + totals["related"] + totals["contract_income"] - spend,
            "independent_margin": net - spend,
            "without_largest_payer": net - max([0, *payers.values()]) - spend,
            "budget_remaining": plan.cap - plan.outstanding - spend if plan else None,
            "coverage": "unknown" if reasons else ("covered" if net >= spend else "shortfall"),
            "gaps": sorted(reasons),
        }

    # A loop merits review. It is not proof of abuse or a source of external revenue.
    cycles = []
    for period in PERIODS:
        graph = TopologicalSorter()
        for index, line in lines:
            if index == period and line.supplier:
                graph.add(line.role, line.supplier)
        try:
            graph.prepare()
        except CycleError:
            cycles.append(period + 1)

    views = {}
    for name, keys in sorted(scopes.items()):
        periods = [summarize(keys, i) for i in PERIODS]
        states = {p["coverage"] for p in periods}
        views[name] = {
            "roles": sorted(keys),
            "periods": periods,
            "independent_coverage": (
                "unknown"
                if "unknown" in states
                else "shortfall"
                if "shortfall" in states
                else "covered_all_three"
            ),
        }
    start = parse_time(s.start, "start")
    return {
        "basis": "synthetic_only",
        "unit": s.unit,
        "decimals": 2,
        "views": views,
        "hire_cycle_periods": cycles,
        "boundaries": [iso(start + i * WINDOW) for i in range(4)],
    }
