"""Run with python -m intelligence.work_evidence.economy_demo from services/api."""

from __future__ import annotations

import json
from datetime import timedelta

from .contracts import CostRecord, iso, parse_time
from .economy import Binding, Operation, Plan, Role, Scenario, expense, project

CASES = ("baseline", "sponsor", "missing", "recycle", "shock", "refund", "uncertain")
START = "2026-01-01T00:00:00Z"


def day(n: int) -> str:
    return iso(parse_time(START, "start") + timedelta(days=n))


def scenario(case: str) -> Scenario:
    if case not in CASES:
        raise ValueError("unknown scenario")
    roles = {}

    def role(key: str, actor: str, org: str, cap: int, kind: str = "agent") -> None:
        roles[key] = Role(
            actor=actor,
            kind=kind,
            organization=org,
            mandate=key,
            plans=[
                Plan(
                    cap=cap * 100,
                    outstanding=1000 if key == "desk" else 0,
                    bills_complete=not (case == "missing" and key == "audit" and i == 2),
                    receipts_complete=True,
                )
                for i in range(3)
            ],
        )

    role("desk", "atlas", "north", 100)
    role("research", "atlas", "south", 15)
    role("audit", "iris", "south", 40)
    role("review", "lee", "north", 10, "human")
    role("support", "lee", "south", 10, "human")
    bindings = {
        key: Binding(role=owner, network=network, account=account, start=START, end=day(90))
        for key, owner, network, account in [
            ("base", "desk", "eip155:8453", "treasury"),
            ("arb", "desk", "eip155:42161", "reserve"),
            ("shared", "research", "eip155:8453", "treasury"),
            ("iris", "audit", "eip155:8453", "worker"),
        ]
    }
    lines = []
    for i in range(3):

        def add(key: str, owner: str, kind: str, dollars: int, **kwargs: str) -> None:
            lines.append(
                Operation(
                    operation=f"{key}-{i}",
                    evidence=f"line-{key}-{i}",
                    role=owner,
                    at=day(30 * i + (19 if kind == "refund" else 5)),
                    task=f"job-{i}",
                    unit="USD",
                    kind=kind,
                    amount=dollars * 100,
                    **kwargs,
                )
            )

        if i == 0:
            add("capital", "desk", "seed", 200, binding="base")
        if case == "sponsor":
            add("grant", "desk", "subsidy", 120, binding="base")
        elif case == "recycle":
            add("return", "audit", "hire", 40, supplier="desk", binding="iris")
        elif case != "shock" or i != 2:
            add(
                "client",
                "desk",
                "sale",
                120,
                payer="client-a",
                binding="base",
                relation="unknown" if case == "uncertain" else "independent",
            )
        if case == "refund" and i == 2:
            add("reversal", "desk", "refund", 100, original="client-1")
        add(
            "other",
            "research",
            "sale",
            20,
            payer="client-b",
            relation="independent",
            binding="shared",
        )
        add("job", "desk", "hire", 40, supplier="audit", binding="arb")
        add("reviewer", "audit", "hire", 10, supplier="review", binding="iris")
        add("route", "desk", "transfer", 250, binding="base")
        add("credits", "desk", "prepay", 40)
        usage = CostRecord.from_dict(
            dict(
                cost_id=f"call-{i}",
                case_id=f"case-{i}",
                attempt_id=f"job-{i}",
                kind="model",
                amount="40",
                asset="USD",
                at=day(30 * i + 8),
                source_ref=f"bill-{i}",
                verification="verified",
            )
        )
        lines.append(expense(usage, role="desk", operation=f"compute-{i}"))
        if case != "missing" or i != 2:
            add("hosting", "audit", "cost", 20, category="hosting")
        add("tools", "research", "cost", 10, category="tools")
        add("review", "review", "cost", 5, category="labor")
        add("support", "support", "cost", 5, category="support")
    return Scenario(
        tenant="demo", start=START, roles=roles, bindings=bindings, unit="USD", operations=lines
    )


if __name__ == "__main__":
    print(json.dumps({case: project(scenario(case), tenant="demo") for case in CASES}, indent=2))
