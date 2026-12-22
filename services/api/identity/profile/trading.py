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
