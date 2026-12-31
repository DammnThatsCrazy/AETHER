"""Compare reported agent actions with the limits of recorded grants. Never an authorization decision."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, localcontext

from actions.agentic_observability.financial_analytics import BOOKED, REVERSED, Evidence
from actions.agentic_observability.mcp_feed import MCPFeedObservation
from actions.delegation.authority_boundary import (
    INSIDE, UNKNOWN, ObservedAction, _resource_matches, budget_of, check_action,
)

_RANK = {INSIDE: 0, UNKNOWN: 1}
_NOT_DONE = REVERSED | {"denied", "failed", "expired", "cancelled", "quoted"}
_SPENT = BOOKED | {"captured"}
_HELD = frozenset({"position", "balance", "holding", "protocol_position", "prediction_position"})
# A payee, principal or approver did not take the action.
_ACTING = ("requester", "operator", "payer")


def _actions(feed: MCPFeedObservation) -> tuple[str, ...]:
    """Grant actions this report could be. One label can fit several, and any that is allowed will do."""
    if feed.public_sample or feed.stage in _NOT_DONE or feed.activity in _HELD:
        return ()
    if feed.activity == "tool_run":
        return ("invoke_tool",)
    if feed.category in {"exchange", "perpetuals"}:
        return ("trade_asset",) if feed.activity == "fill" else ()
    if feed.category == "x402":
        return ("purchase", "invoke_tool")
    if feed.category == "payment":
        return ("purchase", "transfer_asset")
    if feed.category in {"blockchain", "wallet", "defi"} and feed.metrics.keys() & {"amount", "amount_atomic"}:
        return ("transfer_asset",)
    return ()


def acting(feed: MCPFeedObservation) -> set[str]:
    """Agents that took the reported action. The subject did only when nobody else paid and it was not paid."""
    parties = [feed.participants[role] for role in _ACTING if role in feed.participants]
    if feed.subject and "payer" not in feed.participants and feed.subject != feed.participants.get("payee"):
        parties.append(feed.subject)
    return {party.id for party in parties if party.kind == "agent"}


def _spend(feed: MCPFeedObservation) -> tuple[str | None, str | None]:
    for name in ("amount", "x402_cost", "notional"):
        if name in feed.metrics:
            return feed.metrics[name].lstrip("-"), feed.metric_units.get(name)
    if feed.activity == "fill" and {"quantity", "price"} <= feed.metrics.keys():
        with localcontext() as ctx:
            ctx.prec = 200
            return (str(abs(Decimal(feed.metrics["quantity"]) * Decimal(feed.metrics["price"]))),
                    feed.metric_units.get("price"))
    return None, None


class AuthorityReview:
    """One request's checks. Limits per day count only the spending in this scan."""

    def __init__(self, tenant: str, reports: list[Evidence]):
        self.tenant, self.reports = tenant, reports
        self.grants: dict[str, tuple[list, bool]] = {}
        self.spent: dict[str, list[ObservedAction]] = {}

    async def _recorded(self, agent: str) -> tuple[list, bool]:
        """Grants this caller may read, and whether any was withheld."""
        if agent not in self.grants:
            from governance.consent.authority import evaluate_consent
            from repositories.repos import DelegationRepository
            from shared.graph.graph import VertexType, get_graph_client

            shown, withheld = [], False
            for grant in await DelegationRepository().history_for(agent, self.tenant):
                grantor = grant["grantor_entity_id"]
                vertex = await get_graph_client().get_vertex_for_tenant(self.tenant, grantor)
                # An unknown grantor might be a person, so it needs the consent a person would.
                allowed = vertex is not None and vertex.vertex_type != VertexType.USER
                if not allowed:
                    allowed, _ = await evaluate_consent(self.tenant, grantor, None, "agent")
                if allowed:
                    # Other agents can spend from a shared budget, and this scan does not read them.
                    shown.append({**grant, "budget_unread": True} if budget_of(grant) else grant)
                else:
                    withheld = True
            self.grants[agent] = shown, withheld
        return self.grants[agent]

    def _observed(self, receipt: str, feed: MCPFeedObservation, agent: str, grants: list) -> ObservedAction:
        amount, unit = _spend(feed)
        payee, approver = feed.participants.get("payee"), feed.participants.get("approver")
        # Grants name resources freely. A name that matches is evidence, and one that differs proves nothing.
        names = [feed.provider, feed.dimensions.get("instrument"), *([f"merchant:{payee.id}"] if payee else [])]
        patterns = [p for g in grants for p in (g.get("scope") or {}).get("resources") or []]
        return ObservedAction(
            event_id=receipt, actor_ref=agent, action="", occurred_at=feed.observed_at.isoformat(),
            resource=next((n for n in names if n and any(_resource_matches(p, n) for p in patterns)), None),
            amount=amount, asset=unit, merchant=payee.id if payee and payee.kind == "organization" else None,
            protocol=feed.provider if feed.category == "defi" else None,
            human_approval_ref=approver.id if approver and approver.kind == "human" and feed.stage != "requested" else None,
            same_as=feed.correlation_id,
        )

    def _spending(self, agent: str, grants: list) -> list[ObservedAction]:
        if agent not in self.spent:
            self.spent[agent] = [
                self._observed(receipt, feed, agent, grants) for receipt, feed, _ in self.reports
                if feed.stage in _SPENT and feed.basis == "source_reported" and _actions(feed)
                and agent in acting(feed)
            ]
        return self.spent[agent]

    async def check(self, receipt: str, feed: MCPFeedObservation) -> list[dict]:
        possible = _actions(feed)
        results = []
        for agent in sorted(acting(feed)) if possible else []:
            grants, withheld = await self._recorded(agent)
            act = self._observed(receipt, feed, agent, grants)
            earlier = [prior for prior in self._spending(agent, grants)
                       if not feed.correlation_id or prior.same_as != feed.correlation_id]
            result = min((check_action(replace(act, action=action), grants, earlier) for action in possible),
                         key=lambda r: _RANK.get(r.status, 2))
            if withheld and result.status != INSIDE:
                # A grant this caller cannot read may have covered it.
                results.append({"agent": agent, "status": UNKNOWN, "grant": None, "reasons": ["grant_withheld"], "notes": []})
            else:
                results.append({"agent": agent, "status": result.status, "grant": result.grant_id,
                                "reasons": result.reasons, "notes": result.notes})
        return results
