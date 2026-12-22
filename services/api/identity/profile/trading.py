"""Read model for reported trading activity (Trading & DeFi, Agent 360).

The reader looks up recent observations for an entity in each role it can hold:
reported actor, reported owner and principal. It scans at most 51 rows per role,
shows at most 50 combined, newest first, and says when it truncated. Every row is
rechecked at read time: a row whose human actor or principal no longer has the
needed consent is suppressed, and counted, never shown. The result states are
kept apart, so a gap is never mistaken for no activity:

* ``unavailable``: the feature is off or the store could not be read;
* ``suppressed``: activity exists but none of it may be shown;
* ``empty``: nothing reported for this entity;
* ``available``: rows are shown (``truncated`` and ``suppressed`` say what is not).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

ROLE_SCAN_LIMIT = 51
DISPLAY_LIMIT = 50
Role = Literal["actor", "owner", "principal"]
_ROLE_FIELDS: dict[str, str] = {"actor": "actor_id", "owner": "owner_id", "principal": "principal_id"}
_DECISION_KINDS = ("review", "intent", "rejection", "strategy", "follow_up", "control", "seat")


async def _visible(tenant_id: str, row: dict[str, Any]) -> bool:
    from governance.consent.authority import evaluate_consent

    from connectors.external_account_observability.trading import stored_consent_purposes

    # The same purposes the intake checked (market family, or a chain named by
    # the route or the instrument), so a revoked web3 receipt hides every report
    # that needed it.
    purposes = stored_consent_purposes(row)
    for kind_key, id_key in (("actor_kind", "actor_id"), ("principal_kind", "principal_id")):
        if row.get(kind_key) == "human" and row.get(id_key):
            for purpose in purposes:
                allowed, _ = await evaluate_consent(tenant_id, row[id_key], None, purpose)
                if not allowed:
                    return False
    return True


def _view(row: dict[str, Any], roles: list[str], readable_sources: frozenset[str]) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import redact_route

    return {
        "observation_id": row["observation_id"],
        "kind": row["kind"],
        "observed_at": row["observed_at"],
        "provider": row["provider"],
        "market_family": row["market_family"],
        "mode": row["mode"],
        "operating_mode": row.get("operating_mode"),
        "roles": roles,
        "actor": {"kind": row["actor_kind"], "id": row["actor_id"]},
        "owner": {"kind": row["owner_kind"], "id": row["owner_id"]},
        "principal": ({"kind": row["principal_kind"], "id": row["principal_id"]}
                      if row.get("principal_id") else None),
        "delegation_id": row.get("delegation_id"),
        "portfolio_id": row["portfolio_id"],
        "desk": row.get("desk"),
        "route": redact_route(row.get("route") or [], readable_sources),
        "instrument": row.get("instrument"),
        "quote_asset": row.get("quote_asset"),
        "strategy_id": row.get("strategy_id"),
        "policy_id": row.get("policy_id"),
        "policy_version": row.get("policy_version"),
        "details": row.get("details") or {},
        "consistency": row.get("consistency") or {"status": "not_applicable"},
    }


async def recent_activity(
    tenant_id: str, entity_id: str, *, kinds: Optional[tuple[str, ...]] = None,
    after: Optional[datetime] = None, before: Optional[datetime] = None,
) -> dict[str, Any]:
    from config.settings import settings
    from connectors.external_account_observability.trading_service import repo

    if not settings.trading_observability.enabled:
        return {"state": "unavailable", "reason": "feature_off", "items": []}
    merged: dict[str, dict[str, Any]] = {}
    roles_by_id: dict[str, list[str]] = {}
    truncated = False
    try:
        for role, field in _ROLE_FIELDS.items():
            rows = await repo().newest_observed(tenant_id, field, entity_id, limit=ROLE_SCAN_LIMIT,
                                               after=after, before=before)
            if len(rows) >= ROLE_SCAN_LIMIT:
                truncated = True
            for row in rows[:ROLE_SCAN_LIMIT]:
                if row.get("tenant_id") != tenant_id:
                    continue
                if kinds and row.get("kind") not in kinds:
                    continue
                merged.setdefault(row["observation_id"], row)
                roles_by_id.setdefault(row["observation_id"], []).append(role)
    except Exception:  # noqa: BLE001 — a store failure is "unavailable", never "empty"
        return {"state": "unavailable", "reason": "store_unavailable", "items": []}
    from connectors.external_account_observability.trading import instant_sort_key

    # By the reported instant, not its text: reports carry their own offsets.
    ordered = sorted(merged.values(), key=instant_sort_key, reverse=True)
    try:
        from connectors.dune_feeder.platform_labels import readable_label_sources

        readable_sources = await readable_label_sources(tenant_id)
    except Exception:  # noqa: BLE001 — unknown grants show built-in labels only
        readable_sources = frozenset({"registry"})
    shown: list[dict[str, Any]] = []
    suppressed = 0
    for row in ordered:
        if not await _visible(tenant_id, row):
            suppressed += 1
            continue
        if len(shown) < DISPLAY_LIMIT:
            shown.append(_view(row, roles_by_id[row["observation_id"]], readable_sources))
        else:
            truncated = True
    if not ordered:
        state = "empty"
    elif not shown:
        state = "suppressed"
    else:
        state = "available"
    return {
        "state": state,
        "items": shown,
        "shown": len(shown),
        "suppressed": suppressed,
        "truncated": truncated,
        "limits": {"scanned_per_role": ROLE_SCAN_LIMIT, "displayed": DISPLAY_LIMIT},
        "note": "Reported activity. Amounts and results are as reported and are not independently verified.",
    }


def summarize_activity(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts by kind and by mode (never summed across modes), inconsistent
    reviews and orders, and how reported orders were protected, by mode."""
    by_kind: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    inconsistent_reviews = inconsistent_orders = 0
    protection: dict[str, dict[str, int]] = {}
    for item in items:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
        by_mode[item["mode"]] = by_mode.get(item["mode"], 0) + 1
        consistency = item["consistency"]
        if consistency.get("status") == "inconsistent":
            if item["kind"] == "order":
                inconsistent_orders += 1
            else:
                inconsistent_reviews += 1
        if item["kind"] == "order" and consistency.get("protection"):
            per_mode = protection.setdefault(item["mode"], {})
            per_mode[consistency["protection"]] = per_mode.get(consistency["protection"], 0) + 1
    return {"by_kind": by_kind, "by_mode": by_mode, "inconsistent_reviews": inconsistent_reviews,
            "inconsistent_orders": inconsistent_orders, "order_protection_by_mode": protection}


async def agent_trading(tenant_id: str, agent_id: str) -> dict[str, Any]:
    """Agent 360: reported decisions, strategies, roles and platform context."""
    activity = await recent_activity(tenant_id, agent_id)
    items = activity["items"]
    decisions = [i for i in items if i["kind"] in _DECISION_KINDS]
    roles = sorted({i["desk"]["role"] for i in items if i.get("desk") and i["desk"].get("role")})
    strategies = sorted({i["strategy_id"] for i in items if i.get("strategy_id")})
    platforms: dict[str, dict[str, Any]] = {}
    for item in items:
        for step in item["route"]:
            if step.get("status") == "known":
                pid = step["platform"]["platform_id"]
                entry = platforms.setdefault(pid, {"platform_id": pid,
                                                   "display_name": step["platform"]["display_name"],
                                                   "roles": set()})
                entry["roles"].add(step["role"])
    principals = sorted({(i["principal"]["kind"], i["principal"]["id"]) for i in items if i.get("principal")})
    return {
        "state": activity["state"],
        "reason": activity.get("reason"),
        "decisions": decisions,
        "strategies": strategies,
        "desk_roles": roles,
        "principals": [{"kind": k, "id": v} for k, v in principals],
        "platforms": [{**p, "roles": sorted(p["roles"])} for p in sorted(platforms.values(), key=lambda p: p["platform_id"])],
        "summary": summarize_activity(items),
        "shown": activity.get("shown", 0),
        "suppressed": activity.get("suppressed", 0),
        "truncated": activity.get("truncated", False),
    }


# ── Reconciliation over a history window ───────────────────────────────────

RECONCILE_SCAN_LIMIT = 2001  # per role; one more than shown so truncation is known
RECONCILE_ROW_LIMIT = 2000
RECONCILE_ORDER_LIMIT = 500
_OPEN_STATUSES = ("pending", "open", "partially_filled")


def _dec(value: Any) -> Optional[Any]:
    from decimal import Decimal, InvalidOperation

    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


async def reconcile_orders(
    tenant_id: str, entity_id: str, *, portfolio_id: Optional[str] = None,
    after: Optional[datetime] = None, before: Optional[datetime] = None,
) -> dict[str, Any]:
    """Reconcile reported orders with their reported fills over a window.

    For each order (by provider, portfolio, order id and mode, newest report
    wins): the reported quantity against the sum of fills in the same mode
    naming it, fees by asset,
    the protective stop the broker holds (its order id) and the order's own
    status. Issues are named, never resolved: ``overfilled``, ``status_says_
    filled_but_fills_short``, ``fills_complete_but_status_open``,
    ``fills_in_another_mode`` (a fill naming the order in a mode with no
    order of its own; never counted toward it), ``protection_missing``.
    Fills naming an order no report described are ``orphan_fills``; on-chain fills with only a
    transaction hash are counted apart. Modes are never summed together.
    Every row is consent-rechecked like the activity read. Amounts are as
    reported and are not independently verified.
    """
    from datetime import timezone
    from decimal import Context, Decimal, Inexact

    from config.settings import settings
    from connectors.external_account_observability.trading import (
        instant_sort_key,
        observed_instant,
        within_amount_bounds,
    )
    from connectors.external_account_observability.trading_service import repo

    # Intake bounds amounts to 40 digits within 1E-40..1E+40, so a total over
    # the scanned rows needs fewer than 100 digits; Inexact traps if not. A row
    # stored before the bound makes its order's amounts indeterminate rather
    # than rounded or dropped to zero.
    exact = Context(prec=100, traps=[Inexact])
    epoch = datetime.min.replace(tzinfo=timezone.utc)

    window = {"from_exclusive": after.isoformat() if after else None,
              "to_exclusive": before.isoformat() if before else None,
              "portfolio_id": portfolio_id}
    if not settings.trading_observability.enabled:
        return {"state": "unavailable", "reason": "feature_off", "window": window, "orders": []}
    rows: dict[str, dict[str, Any]] = {}
    truncated = False
    try:
        for field in _ROLE_FIELDS.values():
            found = await repo().newest_observed(tenant_id, field, entity_id, limit=RECONCILE_SCAN_LIMIT,
                                                after=after, before=before)
            if len(found) >= RECONCILE_SCAN_LIMIT:
                truncated = True
            for row in found[:RECONCILE_ROW_LIMIT]:
                if row.get("tenant_id") != tenant_id or row.get("kind") not in ("order", "fill"):
                    continue
                if portfolio_id is not None and row.get("portfolio_id") != portfolio_id:
                    continue
                rows.setdefault(row["observation_id"], row)
    except Exception:  # noqa: BLE001 — a store failure is "unavailable", never "empty"
        return {"state": "unavailable", "reason": "store_unavailable", "window": window, "orders": []}

    suppressed = 0
    visible: list[dict[str, Any]] = []
    for row in sorted(rows.values(), key=instant_sort_key):
        if await _visible(tenant_id, row):
            visible.append(row)
        else:
            suppressed += 1

    def key(row: dict[str, Any], order_id: str) -> tuple[str, str, str]:
        return (str(row.get("provider") or "").lower(), str(row.get("portfolio_id") or ""), order_id)

    # Orders are kept per mode: a live and a paper order that share an ID are
    # two orders, and only fills in the order's own mode count toward it.
    orders: dict[tuple[tuple[str, str, str], str], dict[str, Any]] = {}
    fills: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    onchain: dict[str, int] = {}
    for row in visible:  # oldest first, so the newest order report wins
        details = row.get("details") or {}
        if row["kind"] == "order" and details.get("order_id"):
            orders[(key(row, str(details["order_id"])), row["mode"])] = row
        elif row["kind"] == "fill":
            if details.get("order_id"):
                fills.setdefault(key(row, str(details["order_id"])), []).append(row)
            else:
                onchain[row["mode"]] = onchain.get(row["mode"], 0) + 1

    out_orders: list[dict[str, Any]] = []
    issues: dict[str, int] = {}
    fees_by_mode: dict[str, dict[str, Any]] = {}
    matched: set[str] = set()
    fee_counted: set[str] = set()
    fees_incomplete: set[str] = set()
    for (k, mode), order in orders.items():
        details = order.get("details") or {}
        named = fills.get(k, [])
        own = [f for f in named if f["mode"] == mode]
        # A fill in another mode with no order of its own in that mode is a
        # cross-mode reference: reported as an issue, never counted here.
        elsewhere = [f for f in named if f["mode"] != mode and (k, f["mode"]) not in orders]
        matched.update(f["observation_id"] for f in own + elsewhere)
        quantity = _dec(details.get("quantity"))
        indeterminate = quantity is not None and not within_amount_bounds(quantity)
        filled: Optional[Decimal] = Decimal(0)
        for f in own:
            q = _dec((f.get("details") or {}).get("quantity"))
            if q is not None and not within_amount_bounds(q):
                indeterminate = True
            elif q is not None and filled is not None:
                filled = exact.add(filled, q)
        if indeterminate:
            filled = None
        status = details.get("status")
        stop = details.get("stop") or {}
        found_issues: list[str] = []
        if indeterminate:
            found_issues.append("amounts_indeterminate")
        if quantity is None or filled is None:
            pass  # nothing to compare, or an amount beyond the bound
        elif filled > quantity:
            found_issues.append("overfilled")
        if quantity is not None and filled is not None:
            if status == "filled" and filled < quantity:
                found_issues.append("status_says_filled_but_fills_short")
            if quantity > 0 and status in _OPEN_STATUSES and filled >= quantity:
                found_issues.append("fills_complete_but_status_open")
        if elsewhere:
            found_issues.append("fills_in_another_mode")
        if details.get("protection_required") is True and stop.get("kind") != "broker_held" \
                and status in ("open", "partially_filled", "filled"):
            found_issues.append("protection_missing")
        fees: dict[str, Any] = {}
        for f in own + elsewhere:
            fd = f.get("details") or {}
            fee = _dec(fd.get("fee"))
            if fee is None:
                continue
            asset = str(fd.get("fee_asset") or f.get("quote_asset") or "unknown")
            if not within_amount_bounds(fee):
                if "amounts_indeterminate" not in found_issues:
                    found_issues.append("amounts_indeterminate")
                fees_incomplete.add(f["mode"])
                continue
            if f["mode"] == mode:
                fees[asset] = exact.add(fees.get(asset, Decimal(0)), fee)
            if f["observation_id"] in fee_counted:
                continue  # a cross-mode fill can name orders in two modes; count its fee once
            fee_counted.add(f["observation_id"])
            per_mode = fees_by_mode.setdefault(f["mode"], {})
            per_mode[asset] = exact.add(per_mode.get(asset, Decimal(0)), fee)
        for issue in found_issues:
            issues[issue] = issues.get(issue, 0) + 1
        out_orders.append({
            "provider": k[0], "portfolio_id": k[1], "order_id": k[2], "mode": mode,
            "instrument": order.get("instrument"), "side": details.get("side"), "status": status,
            "quantity": str(quantity) if quantity is not None else None,
            "filled_quantity": str(filled) if filled is not None else None, "fills": len(own),
            "fees": {asset: str(v) for asset, v in sorted(fees.items())},
            "protection": {"kind": stop.get("kind") or "none",
                           "stop_order_id": str(stop["stop_order_id"]) if stop.get("stop_order_id") is not None
                           else None,
                           "required": details.get("protection_required") is True},
            "last_reported_at": order["observed_at"], "issues": found_issues,
        })
    orphan_fills = sum(1 for v in fills.values() for f in v if f["observation_id"] not in matched)
    if orphan_fills:
        issues["orphan_fills"] = orphan_fills
    out_orders.sort(key=lambda o: (bool(o["issues"]), observed_instant(o["last_reported_at"]) or epoch),
                    reverse=True)
    if len(out_orders) > RECONCILE_ORDER_LIMIT:
        out_orders, truncated = out_orders[:RECONCILE_ORDER_LIMIT], True
    if not rows:
        state = "empty"
    elif not visible:
        state = "suppressed"
    else:
        state = "degraded" if truncated else "available"
    return {
        "state": state,
        "window": window,
        "orders": out_orders,
        "issues": issues,
        "orphan_fills": orphan_fills,
        "fills_without_order_id_by_mode": onchain,
        "fees_by_mode": {m: {a: str(v) for a, v in sorted(f.items())} for m, f in sorted(fees_by_mode.items())},
        "fees_incomplete_modes": sorted(fees_incomplete),
        "suppressed": suppressed,
        "truncated": truncated,
        "limits": {"scanned_per_role": RECONCILE_SCAN_LIMIT, "orders": RECONCILE_ORDER_LIMIT},
        "note": "Reconciles what was reported. Amounts are as reported and are not independently verified; "
                "modes are never summed together.",
    }
