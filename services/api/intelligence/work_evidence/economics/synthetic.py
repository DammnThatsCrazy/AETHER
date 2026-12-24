"""The seven synthetic scenarios (``economy_demo``) as economic records.

Atlas works for two organizations, hires Iris, and Iris hires Lee, a person.
No live agent, wallet, customer or price is involved. The demo seed, the lab
page and the tests all read these records.
"""
from __future__ import annotations

from typing import Any

from ..economy_demo import CASES, START, day, scenario
from .contracts import body, parse_record, record_digest

GROUP = "group/portfolio"
TITLES: dict[str, str] = {
    "baseline": "Customers pay",
    "sponsor": "A sponsor replaces the largest customer",
    "missing": "A hosting bill is missing",
    "recycle": "The agents hire each other",
    "shock": "The largest customer leaves in the last period",
    "refund": "A $100 refund in the last period",
    "uncertain": "The largest customer may be related",
}
LATE = 12
NOW = day(90 + LATE + 2)
_CASH = {"sale": 1, "seed": 1, "debt": 1, "subsidy": 1, "refund": -1, "cost": -1}  # credits are spent as model costs
_STAGE = {"sale": "collected", "refund": "collected", "cost": "incurred"}


def records(case: str = "baseline") -> list[dict[str, Any]]:
    s = scenario(case)

    def row(kind: str, record_id: str, **fields: Any) -> dict[str, Any]:
        return {"kind": kind, "record_id": record_id, "source_system": "synthetic", "source_ref": f"{kind}:{record_id}",
                "verification": "verified", "basis": "synthetic",
                **{k: v for k, v in fields.items() if v is not None}}

    def usd(units: int) -> dict[str, Any]:
        return {"amount": str(units), "asset": "USD", "decimals": 2}

    out = [row("group", "portfolio", organizations=sorted({r.organization for r in s.roles.values()}),
               authorized_by="user:demo-admin", valid_from=START)]
    for key, role in s.roles.items():
        out.append(row("mandate", key, actor_ref=role.actor, actor_kind=role.kind, organization=role.organization,
                       valid_from=START, cap=usd(sum(p.cap for p in role.plans))))
        for i, plan in enumerate(role.plans):
            out.append(row("coverage", f"{key}-{i}", mandate=key, period_start=day(30 * i),
                           period_end=day(30 * (i + 1)), bills_complete=plan.bills_complete,
                           receipts_complete=plan.receipts_complete))
            if plan.outstanding:
                out.append(row("commitment", f"{key}-{i}", mandate=key, money=usd(plan.outstanding),
                               made_at=day(30 * i + 1), closed_at=day(30 * (i + 1))))
    accounts = {key: f"{b.network}:{b.account}" for key, b in s.bindings.items()}
    for key, b in s.bindings.items():
        out.append(row("account_link", key, account_ref=accounts[key], network=b.network, role="authorized_spender",
                       actor_ref=s.roles[b.role].actor, mandate=b.role, valid_from=b.start, valid_to=b.end,
                       proof="provider_record"))
    for op in s.operations:
        order = f"order-{op.operation}" if op.kind in ("sale", "hire") else None
        out.append(row("line", op.operation, source_ref=op.evidence, operation=op.operation, line_kind=op.kind,
                       stage=_STAGE.get(op.kind, "settled"), mandate=op.role, at=op.at, money=usd(op.amount),
                       account_ref=accounts.get(op.binding or ""), order=order, task_ref=op.task, supplier=op.supplier,
                       payer=op.payer, relation=op.relation, original=op.original, category=op.category,
                       credit_pool="model-credits" if op.kind == "prepay" or op.category == "model" else None))
        if order:
            job = op.operation.rpartition("-")[2]
            parent = {"job": f"order-client-{job}", "reviewer": f"order-job-{job}"}.get(op.operation.rpartition("-")[0])
            out.append(row("engagement", order, buyer=op.payer or op.role, supplier=op.supplier or op.role,
                           ordered_at=op.at, task_ref=op.task, parent_order=parent, delivered_at=op.at,
                           acceptance="accepted", accepted_at=op.at))
    held = sum(op.amount * _CASH.get(op.kind, 0) for op in s.operations)
    out.append(row("balance", "treasury", account_ref=accounts["base"], at=day(90), total=usd(held)))
    return out


def stored(case: str = "baseline") -> list[dict[str, Any]]:
    """The scenario as the store would hold it, for the lab page. Nothing is written.

    Each record was learned when it happened, except the last bill, which came
    ``LATE`` days late, after the operator had said the bills were complete.
    """
    parsed = [parse_record(r) for r in records(case)]
    bills = [r for r in parsed if r.kind == "line" and r.line_kind == "cost"]
    late = max(bills, key=lambda r: (r.at, r.record_id)).record_id if bills else None
    rows = []
    for record in parsed:
        held = body(record)
        learned = next(held[f] for f in ("at", "made_at", "period_end", "ordered_at", "valid_from") if held.get(f))
        rows.append({"id": f"{record.kind}|{record.record_id}|1", "key": f"{record.kind}|{record.record_id}",
                     "kind": record.kind, "natural_id": record.record_id, "revision": 1, "state": "active",
                     "digest": record_digest(record), "body": held, "correction_reason": None,
                     "recorded_at": day(90 + LATE) if record.record_id == late else learned})
    return rows


__all__ = ["CASES", "LATE", "NOW", "GROUP", "START", "TITLES", "day", "records", "stored"]
