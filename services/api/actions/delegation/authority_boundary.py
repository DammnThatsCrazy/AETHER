"""Authority grants and boundaries for observed agent actions (WO-020).

The delegation engine answers "may this grantee do this now?" before an
action. This module answers the after-the-fact question for an *observed*
action: was it inside the boundary of an authority grant that existed when it
happened? The answer is ``inside``, ``outside`` or ``unknown`` with reasons and
evidence. It is an explanation, never an authorization decision and never
proof of intent.

Scope shape extends the engine's (``actions``, ``resources``, ``max_amount``)
with the economic constraints the work orders require. Every key is optional;
an absent constraint is "not constrained", not "violated". A constraint whose
value the action did not report is ``unknown`` with ``<field>_not_reported``,
and a limit or grant time that cannot be read is ``unknown``, never "no limit":

    {
      "actions": ["purchase", "invoke_tool"],
      "resources": ["merchant:*"],
      "max_amount": "100.00",             # per transaction
      "daily_limit": "250.00",
      "merchant_allowlist": ["shop-1"],
      "protocol_allowlist": ["uniswap"],
      "asset_allowlist": ["USDC"],
      "human_approval_threshold": "50.00"
    }

A limit counts what was spent under its own grant. Spends that cite another grant
never use it up, and one that cites none counts only when no other grant of the
agent could have covered it. ``budget_ref`` lets one person's grants to several
agents share a limit: each grant that names the same budget counts the spends of all.

A daily limit applies to each currency on its own: Aether never looks up a rate.
Only ``"limit_currency": "USD"`` with ``"exchange_rates": {"EUR": "1.10"}`` (what
one unit is worth in the limit's currency) converts. Without it, a limit states its
currency only when the asset allowlist holds exactly one asset; otherwise the
result notes that it does not.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from shared.temporal.instant import coerce_utc_lenient

AUTHORITY_SCOPES = (
    "read_email", "send_email", "purchase", "trade_asset", "transfer_asset",
    "post_social", "invoke_tool", "create_agent", "terminate_agent", "access_resource",
)
INSIDE = "inside"
OUTSIDE = "outside"
UNKNOWN = "unknown"


def _dec(value: Any) -> Optional[Decimal]:
    if value in (None, "", "*") or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _currency(value: Any) -> Optional[str]:
    """A currency code in one letter case. An address keeps its own, which can matter."""
    text = str(value or "").strip()
    return (text.upper() if text.isalpha() and len(text) <= 5 else text) or None


def _resource_matches(pattern: str, resource: str) -> bool:
    if pattern in ("*", resource):
        return True
    return pattern.endswith(":*") and resource.startswith(pattern[:-1])


def _ts(value: Any) -> Optional[datetime]:
    """The value as a UTC instant (naive input assumed UTC), or ``None``."""
    if value in (None, ""):
        return None
    moment = coerce_utc_lenient(value)
    return None if moment is None else moment.astimezone(timezone.utc)


def _spend_order(act: "ObservedAction") -> Optional[tuple[datetime, str]]:
    """Chronological key for a spend: parsed UTC instant, then event id.

    Timestamp text does not sort chronologically (``10:00:00Z`` sorts after
    ``10:00:00.200000Z``; offsets compare by digits), so daily-limit checks
    order and bucket spends by the normalized instant, as ``fact_order`` does
    for agent facts."""
    moment = _ts(act.occurred_at)
    return None if moment is None else (moment, act.event_id)


@dataclass(frozen=True)
class ObservedAction:
    """An action reported by an agent, with the context needed to check it."""

    event_id: str
    actor_ref: str
    action: str
    occurred_at: str
    resource: Optional[str] = None
    amount: Optional[str] = None
    merchant: Optional[str] = None
    protocol: Optional[str] = None
    asset: Optional[str] = None
    human_approval_ref: Optional[str] = None
    human_approval_unclear: bool = False  # approved and denied at once, or at a time nobody recorded
    grant_ref: Optional[str] = None  # the grant the action says it acted under
    unclear: bool = False  # an earlier spend that may repeat one already counted
    same_as: Any = None  # what every report of one action shares, where the reports are given one by one


@dataclass
class BoundaryResult:
    status: str
    grant_id: Optional[str]
    reasons: list[str] = field(default_factory=list)
    requires_human_approval: bool = False
    human_approval_observed: bool = False
    evidence: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "grant_id": self.grant_id,
            "reasons": self.reasons,
            "requires_human_approval": self.requires_human_approval,
            "human_approval_observed": self.human_approval_observed,
            "evidence": self.evidence,
            "notes": self.notes,
            "claim": "authority_boundary_check",
            "note": "Observed against recorded grants; not an authorization decision.",
        }


def grant_active_at(grant: dict[str, Any], at: str) -> Optional[bool]:
    """True/False when the grant window is known, None when it cannot be told."""
    moment = _ts(at)
    if moment is None:
        return None
    bounds = [grant.get(name) for name in ("starts_at", "ends_at", "revoked_at")]
    start, end, revoked = _ts(grant.get("starts_at")), _ts(grant.get("ends_at")), _ts(grant.get("revoked_at"))
    if start and moment < start:
        return False
    if end and moment >= end:
        return False
    if revoked and moment >= revoked:
        return False
    # A bound that is set but unreadable may still rule the grant out, and so may a start nobody recorded.
    return None if start is None or any(b not in (None, "") and _ts(b) is None for b in bounds) else True


AMOUNT_LIMITS = ("max_amount", "daily_limit", "human_approval_threshold")


def _unreadable_limits(scope: dict[str, Any]) -> list[str]:
    """Amount limits that are set but cannot be read, so may have been broken."""
    return [f"{k}_unreadable" for k in AMOUNT_LIMITS
            if scope.get(k) not in (None, "", "*") and _dec(scope[k]) is None]


def _scope_violations(scope: dict[str, Any], act: ObservedAction, amount: Optional[Decimal], spent_today: Decimal) -> list[str]:
    reasons: list[str] = []
    actions = scope.get("actions") or []
    if actions and act.action not in actions and "*" not in actions:
        reasons.append("action_not_in_scope")
    resources = scope.get("resources") or []
    if resources and act.resource and not any(_resource_matches(p, act.resource) for p in resources):
        reasons.append("resource_not_in_scope")
    per_tx = _dec(scope.get("max_amount"))
    if amount is not None and per_tx is not None and amount > per_tx:
        reasons.append("max_transaction_exceeded")
    daily = _dec(scope.get("daily_limit"))
    if amount is not None and daily is not None and spent_today + amount > daily:
        reasons.append("daily_limit_exceeded")
    for key, value in (("merchant_allowlist", act.merchant), ("protocol_allowlist", act.protocol),
                       ("asset_allowlist", _currency(act.asset))):
        allow = scope.get(key)
        if allow and key == "asset_allowlist":
            allow = [_currency(asset) for asset in allow]
        if allow and value and value not in allow:
            reasons.append(f"{key.replace('_allowlist', '')}_not_allowlisted")
    return reasons


def _missing_evidence(scope: dict[str, Any], act: ObservedAction) -> list[str]:
    """Limits the grant sets on something the action did not report."""
    amount_limited = any(_dec(scope.get(k)) is not None for k in AMOUNT_LIMITS)
    return [f"{name}_not_reported" for name, limited, value in (
        ("resource", scope.get("resources") and "*" not in scope["resources"], act.resource),
        ("amount", amount_limited, _dec(act.amount)),
        ("merchant", scope.get("merchant_allowlist"), act.merchant),
        ("protocol", scope.get("protocol_allowlist"), act.protocol),
        ("asset", scope.get("asset_allowlist"), act.asset),
    ) if limited and value in (None, "")]


def _in_limit_currency(scope: dict[str, Any], amount: Any, asset: Any) -> tuple[Optional[Decimal], Optional[str]]:
    """The amount as the grant's limits count it, or why it cannot be converted."""
    value, stated, theirs = _dec(amount), _currency(scope.get("limit_currency")), _currency(asset)
    if value is None or stated is None or theirs == stated:
        return value, None
    if theirs is None:
        return None, "spend_currency_unknown"
    rates = scope.get("exchange_rates")
    rates = {_currency(code): rate for code, rate in rates.items()} if isinstance(rates, dict) else {}
    if theirs not in rates:
        return None, "exchange_rate_not_stated"
    rate = _dec(rates[theirs])
    return (value * rate, None) if rate is not None and rate > 0 else (None, "exchange_rate_unreadable")


def budget_of(grant: dict[str, Any]) -> Optional[tuple[str, str]]:
    """The person and the budget that a grant shares with their other grants, if it names one."""
    grantor, ref = grant.get("grantor_entity_id"), (grant.get("scope") or {}).get("budget_ref")
    return (str(grantor), ref) if grantor and isinstance(ref, str) and ref else None


def spent_under(spend: ObservedAction, wanted: set[Any], known: Iterable[dict[str, Any]]) -> Optional[bool]:
    """Whether a spend was made under one of the ``wanted`` grants, out of all grants its agent is ``known`` to
    have. ``None`` when it cites none and more than one could have covered it."""
    if spend.grant_ref:
        return spend.grant_ref in wanted
    possible = {g.get("delegation_id") in wanted for g in known if grant_active_at(g, spend.occurred_at) is not False}
    return None if len(possible) > 1 else possible == {True}


@dataclass
class _Spent:
    sure: Decimal = Decimal(0)
    unsure: Decimal = Decimal(0)
    causes: set[str] = field(default_factory=set)  # why ``unsure`` spends were not added
    unreadable: bool = False  # an earlier spend of an unknown amount
    unknown_currency: bool = False
    converted: bool = False


def _spent_today(act: ObservedAction, grant: dict[str, Any], own: list[dict[str, Any]],
                 prior_actions: Iterable[ObservedAction]) -> _Spent:
    """What was spent under one grant, and under the budget it shares, earlier in the action's UTC day."""
    out, key = _Spent(), _spend_order(act)
    if key is None:
        return out
    scope, budget = grant.get("scope") or {}, budget_of(grant)
    wanted = {g.get("delegation_id") for g in own if g is grant or budget and budget_of(g) == budget}
    # ``budget_spends`` were made by other agents, and were matched to the budget when they were read.
    earlier = [(p, spent_under(p, wanted, own)) for p in prior_actions]
    earlier += grant.get("budget_spends") or []
    if grant.get("budget_unread"):
        out.unreadable = True
        out.causes.add("shared_budget_not_read_whole")
    today: dict[Any, tuple[Any, ObservedAction, Optional[bool]]] = {}
    for p, counted in earlier:
        prior_key = _spend_order(p)
        if counted is False or prior_key is None or prior_key[0].date() != key[0].date() or not prior_key < key:
            continue
        same = p.same_as or ("event", p.event_id)
        if same not in today or today[same][0] < prior_key:
            today[same] = (prior_key, p, counted)
    currency = _currency(act.asset)
    for _, p, counted in today.values():
        theirs = _currency(p.asset)
        if scope.get("limit_currency"):
            amount, unconverted = _in_limit_currency(scope, p.amount, p.asset)
            out.converted = out.converted or amount is not None and theirs != _currency(scope["limit_currency"])
            comparable = True
        else:
            if currency and theirs and theirs != currency:
                continue
            amount, unconverted, comparable = _dec(p.amount), None, bool(currency and theirs)
        if amount is None:
            out.unreadable = True
            out.causes.add(f"prior_{unconverted}" if unconverted else "prior_spend_amount_unreadable")
        elif p.unclear or counted is None:
            out.unsure += amount
            out.causes.add("prior_spend_action_unclear" if p.unclear else "prior_spend_grant_unknown")
        elif comparable:
            out.sure += amount
        else:
            out.unsure += amount
            out.unknown_currency = out.unknown_currency or theirs is None
            out.causes.add("prior_spend_currency_unknown" if currency else "spend_currency_unknown")
    return out


def check_action(
    act: ObservedAction,
    grants: Iterable[dict[str, Any]],
    prior_actions: Iterable[ObservedAction] = (),
) -> BoundaryResult:
    """Classify one observed action against the actor's recorded grants.

    An action that cites a grant is checked against that grant alone; another
    person's wider grant never excuses it. Without a citation the best result
    across the grants is reported: inside, then unknown, then outside.

    ``prior_actions`` are the actor's earlier observed spends, used only for
    the daily limit; spends Aether did not observe make the daily check a
    lower bound, which the result says. Only spends under the same grant or shared
    budget, in the action's own currency or at a stated rate, add up. One whose currency is not known, or that may repeat another report, is
    never added, but when it could have broken the limit the result is unknown.
    So it is when an earlier spend's amount cannot be read.
    """
    own = [g for g in grants if g.get("grantee_entity_id") in (act.actor_ref, None)]
    grants = [g for g in own if g.get("delegation_id") == act.grant_ref] if act.grant_ref else own
    if not grants:
        return BoundaryResult(UNKNOWN, None,
                              ["cited_grant_not_found" if act.grant_ref else "no_recorded_grant"], evidence=[act.event_id])
    prior_actions = [p for p in prior_actions if p.actor_ref == act.actor_ref and p.event_id != act.event_id]
    best: Optional[BoundaryResult] = None
    for grant in sorted(grants, key=lambda g: str(g.get("delegation_id") or "")):
        active = grant_active_at(grant, act.occurred_at)
        scope = grant.get("scope") or {}
        amount, unconverted = _in_limit_currency(scope, act.amount, act.asset)
        spent = _spent_today(act, grant, own, prior_actions)
        reasons = _scope_violations(scope, act, amount, spent.sure)
        if active is False:
            reasons.insert(0, "grant_not_active_at_action_time")
        threshold = _dec(scope.get("human_approval_threshold"))
        needs_human = bool(threshold is not None and amount is not None and amount >= threshold)
        if needs_human and not act.human_approval_ref and not act.human_approval_unclear:
            reasons.append("human_approval_required_not_observed")
        limited = any(_dec(scope.get(k)) is not None for k in AMOUNT_LIMITS)
        missing = _unreadable_limits(scope) + _missing_evidence(scope, act)
        if limited and unconverted:
            missing.append(unconverted)
        if needs_human and act.human_approval_unclear:
            missing.append("human_approval_unclear")
        daily = _dec(scope.get("daily_limit"))
        if (daily is not None and amount is not None and "daily_limit_exceeded" not in reasons
                and (spent.unreadable or spent.unsure and spent.sure + spent.unsure + amount > daily)):
            missing.extend(sorted(spent.causes))
        if active is None:
            missing.insert(0, "action_time_unknown" if _ts(act.occurred_at) is None else "grant_window_unreadable")
        status = OUTSIDE if reasons else UNKNOWN if missing else INSIDE
        result = BoundaryResult(
            status, grant.get("delegation_id"), reasons + missing,
            requires_human_approval=needs_human,
            human_approval_observed=bool(act.human_approval_ref),
            evidence=[act.event_id],
        )
        if limited and scope.get("limit_currency"):
            if _currency(act.asset) != _currency(scope["limit_currency"]) or spent.converted:
                result.notes.append("limit_converted_at_stated_rate")
        elif limited and len(scope.get("asset_allowlist") or ()) != 1:
            result.notes.append("limit_currency_not_stated")
        if daily is not None and spent.unknown_currency:
            result.notes.append("prior_spend_currency_unknown")
        if daily is not None and "daily_limit_exceeded" not in reasons:
            # Spend Aether did not observe could still breach the limit.
            result.notes.append("daily_limit_checked_against_observed_spend_only")
        if status == INSIDE:
            return result
        if best is None or (status == OUTSIDE, len(result.reasons)) < (best.status == OUTSIDE, len(best.reasons)):
            best = result
    assert best is not None
    return best
