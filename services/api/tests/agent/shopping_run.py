"""One delegated shopping run, told through the real projector: a child that retries, a second model, an order, a
payment and its refund. The same shared agent buys for a second person and once for nobody. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from repositories.repos import DelegationRepository

T, DAY = "t-shop", datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
PEOPLE = {"sam": "40.00", "pat": "15.00"}


def event(who, kind, minute, *, agent=None, run=None, day=0, **said):
    cited = {"delegationId": f"del-{who}"} if who in PEOPLE else {}
    return {"messageId": f"{who}-{day}-{minute}", "type": kind, "tenantId": T,
            "timestamp": (DAY + timedelta(days=day, minutes=minute)).isoformat(),
            "validated_agent_deployment": {"deployment_id": "dep-1", "agent_id": "buyer"},
            "context": {"beneficiaryActorId": who} if who in PEOPLE else {},
            "properties": {"agentId": agent or "buyer", "runId": run or f"run-{who}", "taskId": f"task-{who}", **cited, **said}}


def bought(who, amount):
    """Everybody's agent calls its own purchase ``buy-1`` and its decision ``choose-1``."""
    order = {"actionId": "buy-1", "decisionId": "choose-1", "objectType": "order", "objectId": f"order-{who}", "amount": amount,
             "currency": "USD"}
    child = {"agent": "finder", "run": f"run-{who}-child", "parentRunId": f"run-{who}"}
    return [
        event(who, "agent_execution_started", 0),
        event(who, "agent_subagent_spawned", 1, parentAgentId="buyer", childAgentId="finder"),
        event(who, "agent_tool_invocation_observed", 2, toolName="search", actionId="look-1", status="failed", **child),
        event(who, "agent_tool_retried", 3, toolName="search", actionId="look-1", attempt=2, **child),
        event(who, "agent_execution_succeeded", 4, **child),
        event(who, "agent_candidate_considered", 5, decisionId="choose-1", candidateId="shop-a", modelId="m-1"),
        event(who, "agent_candidate_considered", 6, decisionId="choose-1", candidateId="shop-b", modelId="m-2"),
        event(who, "agent_action_selected", 7, decisionId="choose-1", candidateId="shop-b", modelId="m-2"),
        event(who, "agent_transaction_initiated", 8, **order),
        event(who, "agent_transaction_authorized", 9, **order),
        event(who, "agent_transaction_settled", 10, **order),
        event(who, "agent_execution_succeeded", 11),
        event(who, "agent_outcome_recorded", 12, outcome="accepted", decisionId="choose-1", objectType="order",
              objectId=f"order-{who}", paymentIntentId=f"pi-{who}"),
    ]


def refund(who, amount, day=3):
    return event(who, "agent_outcome_recorded", 0, day=day, outcome="refunded", decisionId="choose-1", objectType="order",
                 objectId=f"order-{who}", amount=amount, currency="USD")


async def deliver(events):
    projector = AgentExecutionProjector()
    await silver_writer.SilverFactWriter().persist([projector.project(one) for one in events])


async def grant(who, **window):
    await DelegationRepository().grant(f"del-{who}", T, who, "buyer", {"actions": ["*"]}, **{"starts_at": "2026-12-01T00:00:00+00:00", **window})


async def shop(*, others=True):
    for who, amount in PEOPLE.items():
        if who == "sam" or others:
            await grant(who)
            await deliver([*bought(who, amount), *([refund(who, "10.00")] if who == "sam" else [])])
    if others:
        await deliver([event("nobody", "agent_execution_started", 0), event("nobody", "agent_execution_succeeded", 1)])
