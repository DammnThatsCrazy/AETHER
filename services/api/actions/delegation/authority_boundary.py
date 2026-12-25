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

A daily limit applies to each currency on its own: Aether never converts, because
a limit records no exchange rate. A limit states its currency only when the asset
allowlist holds exactly one asset; otherwise the result notes that it does not.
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


def _scope_violations(scope: dict[str, Any], act: ObservedAction, spent_today: Decimal) -> list[str]:
    reasons: list[str] = []
    actions = scope.get("actions") or []
    if actions and act.action not in actions and "*" not in actions:
        reasons.append("action_not_in_scope")
    resources = scope.get("resources") or []
    if resources and act.resource and not any(_resource_matches(p, act.resource) for p in resources):
        reasons.append("resource_not_in_scope")
    amount = _dec(act.amount)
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
    lower bound, which the result says. Only spends in the action's own currency
    add up. One whose currency is not known, or that may repeat another report, is
    never added, but when it could have broken the limit the result is unknown.
    So it is when an earlier spend's amount cannot be read.
    """
    grants = [g for g in grants if g.get("grantee_entity_id") in (act.actor_ref, None)]
    if act.grant_ref:
        grants = [g for g in grants if g.get("delegation_id") == act.grant_ref]
    if not grants:
        return BoundaryResult(UNKNOWN, None,
                              ["cited_grant_not_found" if act.grant_ref else "no_recorded_grant"], evidence=[act.event_id])
    spent, unsure = Decimal(0), Decimal(0)
    currency, unknown_currency = _currency(act.asset), False
    causes: set[str] = set()  # why ``unsure`` spends were not added
    unreadable = False  # an earlier spend of an unknown amount
    key = _spend_order(act)
    if key is not None:
        day = key[0].date()  # UTC calendar day of the normalized instant
        for p in prior_actions:
            if p.actor_ref != act.actor_ref or p.event_id == act.event_id:
                continue
            prior_key = _spend_order(p)
            if prior_key is not None and prior_key[0].date() == day and prior_key < key:
                amount, theirs = _dec(p.amount), _currency(p.asset)
                if currency and theirs and theirs != currency:
                    continue
                if amount is None:
                    unreadable = True
                    causes.add("prior_spend_amount_unreadable")
                elif p.unclear:
                    unsure += amount
                    causes.add("prior_spend_action_unclear")
                elif currency and theirs:
                    spent += amount
                else:
                    unsure += amount
                    unknown_currency = unknown_currency or theirs is None
                    causes.add("prior_spend_currency_unknown" if currency else "spend_currency_unknown")
    best: Optional[BoundaryResult] = None
    for grant in sorted(grants, key=lambda g: str(g.get("delegation_id") or "")):
        active = grant_active_at(grant, act.occurred_at)
        scope = grant.get("scope") or {}
        reasons = _scope_violations(scope, act, spent)
        if active is False:
            reasons.insert(0, "grant_not_active_at_action_time")
        threshold = _dec(scope.get("human_approval_threshold"))
        amount = _dec(act.amount)
        needs_human = bool(threshold is not None and amount is not None and amount >= threshold)
        if needs_human and not act.human_approval_ref and not act.human_approval_unclear:
            reasons.append("human_approval_required_not_observed")
        missing = _unreadable_limits(scope) + _missing_evidence(scope, act)
        if needs_human and act.human_approval_unclear:
            missing.append("human_approval_unclear")
        daily = _dec(scope.get("daily_limit"))
        if (daily is not None and amount is not None and "daily_limit_exceeded" not in reasons
                and (unreadable or unsure and spent + unsure + amount > daily)):
            missing.extend(sorted(causes))
        if active is None:
            missing.insert(0, "action_time_unknown" if _ts(act.occurred_at) is None else "grant_window_unreadable")
        status = OUTSIDE if reasons else UNKNOWN if missing else INSIDE
        result = BoundaryResult(
            status, grant.get("delegation_id"), reasons + missing,
            requires_human_approval=needs_human,
            human_approval_observed=bool(act.human_approval_ref),
            evidence=[act.event_id],
        )
        if any(_dec(scope.get(k)) is not None for k in AMOUNT_LIMITS) and len(scope.get("asset_allowlist") or ()) != 1:
            result.notes.append("limit_currency_not_stated")
        if daily is not None and unknown_currency:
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
