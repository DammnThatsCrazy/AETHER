"""
Profile 360 Aggregator — frontend-ready drill-down layer.

This module sits on top of the existing Profile 360 subsystems (entities,
delegations, flows/wallets/transfers, agents, behavior, journey chains,
analytics, payment intents/settlements, graph) and produces normalized,
pagination-aware payloads that a UI can consume without performing any
cross-service joins of its own.

Design rules:
    1. **Additive only.** No existing repository, route, or composer behavior
       is changed. The aggregator only reads.
    2. **Tenant-scoped.** Every method requires a tenant_id and filters every
       repository hit on it before returning.
    3. **Normalized shape.** Every drill endpoint returns:

           {
             "entity_id": "...",
             "tenant_id": "...",
             "kind": "<dimension>",         # e.g. "wallets"
             "items": [ ...normalized items... ],
             "summary": { ...rollups... },
             "pagination": {"limit": N, "count": M, "has_more": bool},
             "computed_at": "<iso8601>",
             "provenance": {"sources": [...repositories actually touched...]},
           }

       Items expose `id`, `type`, `displayLabel`, `timestamps`, `metadata`,
       and `links` (drill refs other items can navigate to). Frontends should
       not need to know which underlying table a field originated from.
    4. **Typed degradation.** Repository failures are represented as
       DimensionReadResult.unavailable and surfaced separately from legitimate
       empty values; the rest of the profile can still render.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

from decimal import Decimal

from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.common.common import utc_now
from shared.logger.logger import get_logger, metrics
from journeys.traffic.generated_registry import canonical_source_class
from value.value import safe_rollup, value_of
from identity.profile.read_result import DimensionReadResult

logger = get_logger("aether.profile.aggregator")


# ───────────────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────────────


def _tenant_filter(rows: list[dict], tenant_id: str) -> list[dict]:
    """Keep only rows belonging to this tenant.

    Legacy unscoped rows (no tenant_id set at all) are permitted so existing
    production data is not dropped, but the alignment audit on the parent
    response flags them. This matches ProfileComposer._compose_graph.
    """
    out: list[dict] = []
    for r in rows:
        t = r.get("tenant_id")
        if t in (None, "", tenant_id):
            out.append(r)
    return out


def _scoped(tenant_id: str, **filters) -> dict:
    """Return a find_many filter dict that includes tenant_id.

    Direct callers should prefer `Profile360Aggregator._scoped_find_many`,
    which also preserves legacy unscoped rows. This helper exists for
    call sites that only need the current-tenant slice (e.g. a single
    query whose result is not paginated).
    """
    return {**filters, "tenant_id": tenant_id}


def _merge_sort_dedupe(*lists: list[dict], limit: int) -> list[dict]:
    """Merge, dedupe-by-id, sort newest-first, truncate to limit.

    Picks the freshest timestamp available on each row across the common
    Profile 360 timestamp fields. Rows with no id are kept (no dedupe).
    """
    seen: set[str] = set()
    merged: list[dict] = []
    for source in lists:
        if not isinstance(source, list):
            continue
        for r in source:
            rid = r.get("id")
            if rid is not None:
                if rid in seen:
                    continue
                seen.add(rid)
            merged.append(r)

    def _key(r: dict) -> str:
        return (
            r.get("occurred_at")
            or r.get("created_at")
            or r.get("starts_at")
            or ""
        )

    merged.sort(key=_key, reverse=True)
    return merged[:limit]


def _ts(row: dict, *keys: str) -> Optional[str]:
    for k in keys:
        v = row.get(k)
        if v:
            return str(v)
    return None


def _paginate(items: list[dict], limit: int) -> dict:
    return {
        "limit": limit,
        "count": len(items),
        "has_more": len(items) >= limit,
    }


def _envelope(
    entity_id: str,
    tenant_id: str,
    kind: str,
    items: list[dict],
    summary: dict,
    limit: int,
    sources: list[str],
) -> dict:
    return {
        "entity_id": entity_id,
        "tenant_id": tenant_id,
        "kind": kind,
        "items": items,
        "summary": summary,
        "pagination": _paginate(items, limit),
        "computed_at": utc_now().isoformat(),
        "provenance": {"sources": sources},
    }


async def _async_none():
    return None


async def _safe(label: str, coro) -> DimensionReadResult[Any]:
    """Return typed dependency availability without collapsing it into empty."""
    try:
        return DimensionReadResult.success(label, await coro)
    except Exception as exc:  # noqa: BLE001 — aggregator must never raise
        logger.warning(
            "profile360_aggregator_dimension_failed",
            extra={"dimension": label, "error_code": type(exc).__name__},
        )
        return DimensionReadResult.unavailable(label, type(exc).__name__)


def _unified_journey_unavailable(entity_id: str, tenant_id: str, reason: str) -> dict:
    summary = {
        "journey_id": None,
        "journey_version_id": None,
        "step_count": 0,
        "compiler_version": None,
        "quality_status": reason,
        "data_quality": {"status": reason, "message": None},
    }
    return {
        "entity_id": entity_id,
        "tenant_id": tenant_id,
        "kind": "unified_journey",
        "items": [],
        "steps": [],
        "summary": summary,
        "meta": summary,
        "pagination": {"limit": 0, "count": 0, "has_more": False},
        "computed_at": "",
        "provenance": {"sources": []},
        "degraded_dimensions": [],
    }


def _step_display_label(step: dict) -> str:
    family = step.get("activity_family", "")
    activity_type = step.get("activity_type", "")
    labels = {
        "campaign": "Campaign touchpoint",
        "web2": "Web activity",
        "web3": "Blockchain activity",
        "commerce": "Commerce event",
        "agent": "Agent action",
        "x402": "x402 payment",
        "outcome": "Outcome",
    }
    family_label = labels.get(family, family)
    return f"{family_label}: {activity_type.replace('_', ' ')}"


class JourneyCursorError(ValueError):
    """A journey page cursor that cannot be used (malformed, or for another version)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def encode_journey_cursor(journey_version_id: str, step_position: int) -> str:
    """An opaque page cursor bound to one journey version."""
    import base64

    raw = json.dumps({"jvid": journey_version_id, "pos": int(step_position)})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_journey_cursor(cursor: str) -> tuple[str, int]:
    """(journey_version_id, step_position) from a cursor, or ``JourneyCursorError``."""
    import base64

    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        return str(data["jvid"]), int(data["pos"])
    except Exception as exc:  # noqa: BLE001 - any unreadable cursor is the caller's error
        raise JourneyCursorError("cursor_invalid", "the page cursor cannot be read") from exc


async def _journey_bounds(step_repo: Any, tenant_id: str, journey_version_id: str, step_count: Any) -> dict:
    """The journey's first and last steps, read by position, not from a page."""
    out: dict[str, Any] = {"basis": "journey_wide", "first_step_id": None, "first_occurred_at": None,
                           "last_step_id": None, "last_occurred_at": None, "available": False}
    try:
        count = int(step_count or 0)
    except (TypeError, ValueError):
        return out
    if count <= 0:
        return out
    first = (await _safe("unified_journey.first_step", step_repo.list_by_version(
        tenant_id, journey_version_id, limit=1))).value_or([])
    last = (await _safe("unified_journey.last_step", step_repo.list_by_version(
        tenant_id, journey_version_id, limit=1,
        cursor=str(count - 2) if count >= 2 else None))).value_or([])
    if first and last:
        out.update({
            "first_step_id": str(first[0].get("step_id")),
            "first_occurred_at": str(first[0].get("occurred_at") or "") or None,
            "last_step_id": str(last[-1].get("step_id")),
            "last_occurred_at": str(last[-1].get("occurred_at") or "") or None,
            "available": True,
        })
    return out


def _parse_optional_ts(value: Optional[str]) -> Optional[datetime]:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


# A dimension whose newest record is older than this is reported stale.
_FRESHNESS_SLA_HOURS = 24.0


# How long each dimension's newest record stays current. ``None``: the age of
# the record says nothing about staleness (a wallet link or a past transfer is
# a fact, not a measurement that decays), so freshness is not_applicable.
_DIMENSION_FRESHNESS_SLA_HOURS: dict[str, Optional[float]] = {
    "behavior": _FRESHNESS_SLA_HOURS,
    "entity": _FRESHNESS_SLA_HOURS,
    "wallets": None,
    "transfers": None,
}


def _freshness_state(ts_iso: Optional[str], sla_hours: Optional[float]) -> str:
    """``fresh``, ``aging`` (past half the SLA), ``stale``, ``unknown`` or ``not_applicable``.

    (``unavailable``, for a dimension whose read failed, is set by the caller.)

    A missing, unparseable or future timestamp is ``unknown``: freshness that
    cannot be established is never reported as fresh.
    """
    if sla_hours is None:
        return "not_applicable"
    parsed = _parse_optional_ts(ts_iso)
    if parsed is None:
        return "unknown"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    age_hours = (datetime.now(timezone.utc) - parsed).total_seconds() / 3600.0
    if age_hours < 0:
        return "unknown"
    if age_hours > sla_hours:
        return "stale"
    return "aging" if age_hours > sla_hours / 2 else "fresh"


def _is_stale(ts_iso: Optional[str], sla_hours: float = _FRESHNESS_SLA_HOURS) -> bool:
    """True when a dimension's last-updated timestamp exceeds the freshness SLA.

    A missing/unparseable timestamp is treated as NOT stale (freshness is
    unknown, not necessarily stale). The point of this helper is that a
    dimension carrying a real, old timestamp is correctly flagged instead of
    the previous hardcoded ``stale = False`` on every dimension.
    """
    parsed = _parse_optional_ts(ts_iso)
    if parsed is None:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    age_hours = (datetime.now(timezone.utc) - parsed).total_seconds() / 3600.0
    return age_hours > sla_hours


def _profile_rollup(
    records: list[dict],
    *,
    reporting_asset_id: Optional[str] = None,
    amount_in_reporting_asset: Any = None,
) -> dict:
    """Canonical currency-safe rollup over profile value records.

    Wraps ``value.value.safe_rollup`` so a caller that already knows the
    tenant's reporting asset (from a tenant value policy /
    ``ValuationService.reporting_asset_id_for``) can request the additive
    ``reporting_totals`` envelope keyed by that asset. Default (no reporting
    context) is byte-identical to the USD-first rollup — mixed native
    currencies are never summed into one scalar and unknown/unpriced values
    are never coerced to 0. Conversion to a non-USD reporting asset is never
    guessed: pass ``amount_in_reporting_asset`` (backed by the valuation
    engine) or the reporting block honestly reports unpriced-for-reporting.
    """
    kwargs: dict[str, Any] = {}
    if reporting_asset_id is not None:
        kwargs["reporting_asset_id"] = reporting_asset_id
    if amount_in_reporting_asset is not None:
        kwargs["amount_in_reporting_asset"] = amount_in_reporting_asset
    return safe_rollup(records, **kwargs)


# ───────────────────────────────────────────────────────────────────────
# Aggregator
# ───────────────────────────────────────────────────────────────────────


class Profile360Aggregator:
    """Reusable drill-down assembler over the existing Profile 360 repos.

    The aggregator does NOT own state. It instantiates (or accepts) the
    existing repository classes and reads through them so the same data the
    individual /v1/entities, /v1/delegations, /v1/flows, /v1/behavior,
    /v1/agents endpoints serve is what the frontend sees here, just shaped
    for a single profile view.
    """

    def __init__(
        self,
        *,
        entity_repo=None,
        cluster_repo=None,
        delegation_repo=None,
        wallet_repo=None,
        asset_repo=None,
        transfer_repo=None,
        agent_config_repo=None,
        agent_exec_repo=None,
        behavior_repo=None,
        journey_chain_repo=None,
        payment_intent_repo=None,
        settlement_repo=None,
        analytics_repo=None,
        identity_repo=None,
        graph=None,
    ) -> None:
        # Lazy import here so we don't widen the module import graph for
        # callers that pass their own collaborators (e.g. tests).
        if entity_repo is None:
            from repositories.repos import EntityRepository
            entity_repo = EntityRepository()
        if cluster_repo is None:
            from repositories.repos import IdentityClusterRepository
            cluster_repo = IdentityClusterRepository()
        if delegation_repo is None:
            from repositories.repos import DelegationRepository
            delegation_repo = DelegationRepository()
        if wallet_repo is None:
            from repositories.repos import WalletRepository
            wallet_repo = WalletRepository()
        if asset_repo is None:
            from repositories.repos import AssetRepository
            asset_repo = AssetRepository()
        if transfer_repo is None:
            from repositories.repos import TransferRepository
            transfer_repo = TransferRepository()
        if agent_config_repo is None:
            from repositories.repos import AgentConfigRepository
            agent_config_repo = AgentConfigRepository()
        if agent_exec_repo is None:
            from repositories.repos import AgentExecutionRepository
            agent_exec_repo = AgentExecutionRepository()
        if behavior_repo is None:
            from repositories.repos import BehaviorProfileRepository
            behavior_repo = BehaviorProfileRepository()
        if journey_chain_repo is None:
            from repositories.repos import JourneyChainRepository
            journey_chain_repo = JourneyChainRepository()
        if payment_intent_repo is None:
            from repositories.repos import PaymentIntentRepository
            payment_intent_repo = PaymentIntentRepository()
        if settlement_repo is None:
            from repositories.repos import SettlementEventRepository
            settlement_repo = SettlementEventRepository()
        if identity_repo is None:
            from identity.identity.repository import IdentityResolutionRepository
            identity_repo = IdentityResolutionRepository()

        self._entities = entity_repo
        self._clusters = cluster_repo
        self._delegations = delegation_repo
        self._wallets = wallet_repo
        self._assets = asset_repo
        self._transfers = transfer_repo
        self._agent_configs = agent_config_repo
        self._agent_execs = agent_exec_repo
        self._behavior = behavior_repo
        self._journeys = journey_chain_repo
        self._intents = payment_intent_repo
        self._settlements = settlement_repo
        self._analytics = analytics_repo
        self._identity = identity_repo
        self._graph = graph

    # ── Tenant-scoped query helpers ───────────────────────────────────

    @allows_all_rows
    async def _scoped_find_many(
        self,
        repo,
        *,
        tenant_id: str,
        filters: dict,
        limit: int,
    ) -> list[dict]:
        """Tenant-scoped find_many that preserves legacy unscoped rows.

        Issues two parallel queries:
          * primary: `{**filters, "tenant_id": tenant_id}`
          * legacy:  `{**filters, "tenant_id": None}` — matches rows where
            the tenant_id column is NULL or empty string (pre-multi-tenant
            production data). BaseRepository.find_many special-cases
            `tenant_id=None` to emit `(tenant_id IS NULL OR tenant_id = '')`
            on the SQL side; the in-memory dict path matches missing /
            None tenant_id naturally.

        Merges results, dedupes by id, sorts newest-first, truncates to
        `limit`. Without the legacy query, rows inserted before the
        multi-tenant rollout (or upserted via ON CONFLICT, which doesn't
        update the tenant column) would silently disappear from Profile
        360 endpoints — `_tenant_filter` explicitly admits those rows on
        the post-filter side, and the SQL find_many would never return
        them when filtered by `tenant_id = <requested>`.
        """
        primary_filter = {**filters, "tenant_id": tenant_id}
        legacy_filter = {**filters, "tenant_id": None}
        primary_read, legacy_read = await asyncio.gather(
            _safe("scoped.primary", repo.find_many(filters=primary_filter, limit=limit)),
            _safe("scoped.legacy", repo.find_many(filters=legacy_filter, limit=limit)),
            return_exceptions=False,
        )
        return _merge_sort_dedupe(
            primary_read.value_or([]),
            legacy_read.value_or([]),
            limit=limit,
        )

    # ── Dimensions ────────────────────────────────────────────────────

    async def wallets(self, entity_id: str, tenant_id: str, limit: int = 100, *, include_campaigns: bool = False) -> dict:
        rows = await self._scoped_find_many(
            self._wallets, tenant_id=tenant_id,
            filters={"owner_entity_id": entity_id}, limit=limit,
        )
        rows = _tenant_filter(rows, tenant_id)
        items = [
            {
                "id": r.get("wallet_id") or r.get("id"),
                "type": "wallet",
                "displayLabel": r.get("address") or r.get("wallet_id"),
                "chain": r.get("chain"),
                "address": r.get("address"),
                "timestamps": {"linkedAt": _ts(r, "linked_at", "created_at")},
                "metadata": r,
                "links": {"transfers": f"/v1/profile/{entity_id}/flows"},
            }
            for r in rows
        ]
        from journeys.measurement.web3_campaign import ownership, wallet_history
        await _safe("wallets.ownership", ownership(tenant_id, entity_id, items))
        history = await _safe("wallets.history", wallet_history(tenant_id, entity_id, items, include_campaigns))
        summary = {
            "activity_state": history.status,
            "wallet_count": len(items),
            "chains": sorted({i["chain"] for i in items if i.get("chain")}),
        }
        return _envelope(entity_id, tenant_id, "wallets", items, summary, limit, ["entity_wallets", "canonical_activity", "web3_observations", "identity_verification_evidence"])

    async def sessions(self, entity_id: str, tenant_id: str, limit: int = 100) -> dict:
        """The profile's most recently active sessions, ``limit`` sessions deep.

        Read from the analytics session rollups of every SDK user id that
        resolves to the profile, so ``limit`` counts sessions, not events. If
        no rollup can be read, falls back to grouping a sample of events, and
        says so in ``summary.basis``.
        """
        from identity.profile.session_activity import read_entity_sessions

        read = await read_entity_sessions(self._analytics, tenant_id, entity_id)
        if read.available and read.rows:
            items = []
            for row in read.rows[:limit]:
                sid = str(row.get("session_id") or row.get("id"))
                platform = row.get("platform")
                device = row.get("device_id")
                items.append({
                    "id": sid,
                    "session_id": sid,
                    "type": "session",
                    "displayLabel": sid,
                    "eventCount": int(row.get("event_count") or 0),
                    "pageViews": int(row.get("page_views") or 0),
                    "durationSeconds": row.get("duration"),
                    "platform": platform,
                    "platforms": [platform] if platform else [],
                    "devices": [device] if device else [],
                    "userAgents": [],
                    "deviceTimezone": row.get("device_timezone"),
                    "started_at": row.get("first_seen_at"),
                    "ended_at": row.get("last_seen_at"),
                    "timestamps": {
                        "firstSeen": row.get("first_seen_at"),
                        "lastSeen": row.get("last_seen_at"),
                    },
                    "metadata": {},
                    "links": {"timeline": f"/v1/profile/{entity_id}/timeline?session_id={sid}"},
                })
            summary = {
                "session_count": len(read.rows),
                "returned": len(items),
                "total_events": sum(int(r.get("event_count") or 0) for r in read.rows),
                "basis": "session_rollups",
                "complete": not read.truncated,
            }
            return _envelope(entity_id, tenant_id, "sessions", items, summary, limit, ["analytics_sessions"])

        # Fallback: group a bounded sample of the profile's events.
        events: list[dict] = []
        if self._analytics is not None:
            events = (await _safe("sessions.analytics", self._analytics.query_events(
                tenant_id, {"canonical_entity_id": entity_id}, limit=limit,
            ))).value_or([])

        session_props: dict[str, dict] = {}
        for e in events:
            sid = (e.get("properties") or {}).get("session_id") or e.get("session_id")
            if not sid:
                continue
            slot = session_props.setdefault(sid, {
                "id": sid,
                "type": "session",
                "displayLabel": sid,
                "event_count": 0,
                "first_seen": None,
                "last_seen": None,
                "platforms": set(),
                "devices": set(),
                "user_agents": set(),
            })
            slot["event_count"] += 1
            created = e.get("created_at") or e.get("timestamp")
            if created:
                if not slot["first_seen"] or created < slot["first_seen"]:
                    slot["first_seen"] = created
                if not slot["last_seen"] or created > slot["last_seen"]:
                    slot["last_seen"] = created
            props = e.get("properties") or {}
            for src, key in (
                ("platforms", "platform"), ("devices", "device_id"),
                ("user_agents", "user_agent"),
            ):
                # Canonical SDK events keep these at the top level; fall back
                # so the session rollup is correct for both payload shapes.
                v = props.get(key) or e.get(key)
                if v:
                    slot[src].add(v)

        items = []
        for slot in session_props.values():
            items.append({
                "id": slot["id"],
                "type": "session",
                "displayLabel": slot["displayLabel"],
                "eventCount": slot["event_count"],
                "platforms": sorted(slot["platforms"]),
                "devices": sorted(slot["devices"]),
                "userAgents": sorted(slot["user_agents"]),
                "timestamps": {
                    "firstSeen": slot["first_seen"],
                    "lastSeen": slot["last_seen"],
                },
                "metadata": {},
                "links": {"timeline": f"/v1/profile/{entity_id}/timeline?session_id={slot['id']}"},
            })
        items.sort(key=lambda r: r.get("timestamps", {}).get("lastSeen") or "", reverse=True)
        items = items[:limit]
        summary = {
            "session_count": len(items),
            "total_events": sum(i["eventCount"] for i in items),
            # Grouped from at most ``limit`` events: sessions and their
            # durations can be cut off, so this is never reported complete.
            "basis": "event_sample",
            "complete": len(events) < limit,
            "sessions_unavailable_reason": read.reason,
        }
        return _envelope(entity_id, tenant_id, "sessions", items, summary, limit, ["analytics_events"])

    async def devices(self, entity_id: str, tenant_id: str, limit: int = 100) -> dict:
        # Devices come from two sources: identity clusters (deterministic links)
        # and analytics events (observed device_id attributions). We merge.
        # Inline find_many (instead of cluster_repo.list_for_entity) so the
        # query is tenant-scoped before `limit` truncates.
        clusters = await self._scoped_find_many(
            self._clusters, tenant_id=tenant_id,
            filters={"entity_id": entity_id}, limit=ALL_ROWS,
        )
        clusters = [c for c in clusters if not c.get("unlinked_at")]
        clusters = _tenant_filter(clusters, tenant_id)

        cluster_items: dict[str, dict] = {}
        for c in clusters:
            if c.get("identifier_type") != "device":
                continue
            did = c.get("identifier_value")
            if not did:
                continue
            cluster_items[did] = {
                "id": did,
                "type": "device",
                "displayLabel": did,
                "source": "identity_cluster",
                "confidence": c.get("confidence"),  # unscored is unknown, not certain
                "timestamps": {"linkedAt": _ts(c, "linked_at")},
                "metadata": c,
                "links": {"sessions": f"/v1/profile/{entity_id}/sessions"},
            }

        observed_counts: dict[str, int] = defaultdict(int)
        if self._analytics is not None:
            events = (await _safe("devices.analytics", self._analytics.query_events(
                tenant_id, {"canonical_entity_id": entity_id}, limit=limit * 5,
            ))).value_or([])
            for e in events:
                # Canonical SDK events normalized by services/api/ingestion/ingestion store
                # device_id at the top level, not inside properties. Read both
                # so custom properties-based payloads still work.
                did = (e.get("properties") or {}).get("device_id") or e.get("device_id")
                if did:
                    observed_counts[did] += 1

        for did, count in observed_counts.items():
            if did not in cluster_items:
                cluster_items[did] = {
                    "id": did,
                    "type": "device",
                    "displayLabel": did,
                    "source": "observed",
                    "confidence": min(1.0, count / 20),
                    "timestamps": {},
                    "metadata": {"observed_event_count": count},
                    "links": {"sessions": f"/v1/profile/{entity_id}/sessions"},
                }
            else:
                cluster_items[did]["metadata"]["observed_event_count"] = count

        items = sorted(
            cluster_items.values(),
            key=lambda r: r.get("metadata", {}).get("observed_event_count", 0),
            reverse=True,
        )[:limit]
        summary = {
            "device_count": len(items),
            "deterministic": sum(1 for i in items if i["source"] == "identity_cluster"),
            "observed_only": sum(1 for i in items if i["source"] == "observed"),
        }
        return _envelope(entity_id, tenant_id, "devices", items, summary, limit, ["identity_clusters", "analytics_events"])

    async def platforms(self, entity_id: str, tenant_id: str, limit: int = 50) -> dict:
        return await self._attribution_breakdown(
            entity_id, tenant_id, prop_key="platform", kind="platforms", limit=limit,
        )

    async def campaigns(self, entity_id: str, tenant_id: str, limit: int = 50) -> dict:
        """Campaign attribution derived from the analytics event stream."""
        return await self._attribution_breakdown(
            entity_id, tenant_id, prop_key="campaign_id", kind="campaigns", limit=limit,
        )

    async def protocols(self, entity_id: str, tenant_id: str, limit: int = 50) -> dict:
        # Protocol attribution can arrive on either the event payload itself
        # or on payment intents (x402/economic graph).
        events_break = await self._attribution_breakdown(
            entity_id, tenant_id, prop_key="protocol", kind="protocols", limit=limit,
        )

        intents = await self._scoped_find_many(
            self._intents, tenant_id=tenant_id,
            filters={"agent_id": entity_id}, limit=200,
        )
        intents = _tenant_filter(intents, tenant_id)
        counter: Counter[str] = Counter()
        for r in intents:
            p = r.get("protocol")
            if p:
                counter[p] += 1
        for proto, count in counter.items():
            found = next((i for i in events_break["items"] if i["id"] == proto), None)
            if found is None:
                events_break["items"].append({
                    "id": proto,
                    "type": "protocol",
                    "displayLabel": proto,
                    "interactionCount": count,
                    "timestamps": {},
                    "metadata": {"source": "payment_intents"},
                    "links": {"timeline": f"/v1/profile/{entity_id}/timeline"},
                })
            else:
                found["interactionCount"] = (found.get("interactionCount") or 0) + count
        events_break["items"] = sorted(
            events_break["items"], key=lambda r: r.get("interactionCount", 0), reverse=True,
        )[:limit]
        # Recompute rollups after the intent merge so summary stays consistent
        # with the items list — _attribution_breakdown computed these from the
        # event stream only, and we've now added / incremented intent-derived
        # entries that must be reflected in both protocols count and total.
        events_break["summary"]["protocols"] = len(events_break["items"])
        events_break["summary"]["protocol_count"] = len(events_break["items"])
        events_break["summary"]["total_interactions"] = sum(
            i.get("interactionCount", 0) for i in events_break["items"]
        )
        events_break["pagination"] = _paginate(events_break["items"], limit)
        events_break["provenance"]["sources"].append("payment_intents")
        return events_break

    async def _attribution_breakdown(
        self, entity_id: str, tenant_id: str, *, prop_key: str, kind: str, limit: int,
    ) -> dict:
        events: list[dict] = []
        if self._analytics is not None:
            events = (await _safe(
                f"{kind}.analytics",
                self._analytics.query_events(
                    tenant_id, {"canonical_entity_id": entity_id}, limit=ALL_ROWS,
                ),
            )).value_or([])
        counter: Counter[str] = Counter()
        last_seen: dict[str, str] = {}
        for e in events:
            v = (e.get("properties") or {}).get(prop_key) or e.get(prop_key)
            if not v:
                continue
            counter[v] += 1
            ts = e.get("created_at") or e.get("timestamp")
            if ts and (v not in last_seen or ts > last_seen[v]):
                last_seen[v] = ts
        items = [
            {
                "id": v,
                "type": kind.rstrip("s"),
                "displayLabel": v,
                "interactionCount": count,
                "timestamps": {"lastSeen": last_seen.get(v)},
                "metadata": {},
                "links": {"timeline": f"/v1/profile/{entity_id}/timeline?{prop_key}={v}"},
            }
            for v, count in counter.most_common(limit)
        ]
        summary = {
            f"{kind.rstrip('s')}_count": len(items),
            "total_interactions": sum(i["interactionCount"] for i in items),
        }
        return _envelope(entity_id, tenant_id, kind, items, summary, limit, ["analytics_events"])

    async def journeys(self, entity_id: str, tenant_id: str, limit: int = 50) -> dict:
        rows = await self._scoped_find_many(
            self._journeys, tenant_id=tenant_id,
            filters={"entity_id": entity_id}, limit=limit,
        )
        rows = _tenant_filter(rows, tenant_id)
        items = [
            {
                "id": r.get("chain_id") or r.get("id"),
                "type": "journey_chain",
                "displayLabel": f"chain:{r.get('chain_id', '')[:8]}",
                "journeyCount": r.get("journey_count", 0),
                "firstJourneyId": r.get("first_journey_id"),
                "lastJourneyId": r.get("last_journey_id"),
                "timestamps": {
                    "spansStartedAt": r.get("spans_started_at"),
                    "spansLastSeenAt": r.get("spans_last_seen_at"),
                },
                "metadata": r,
                "links": {
                    "lastJourney": f"/v1/profile/{entity_id}/drill/journey/{r.get('last_journey_id')}"
                    if r.get("last_journey_id") else None,
                },
            }
            for r in rows
        ]
        summary = {
            "chain_count": len(items),
            "total_journeys": sum(i["journeyCount"] for i in items),
        }
        return _envelope(entity_id, tenant_id, "journeys", items, summary, limit, ["journey_chains"])

    async def unified_journey(
        self,
        entity_id: str,
        tenant_id: str,
        *,
        steps_limit: int = 50,
        family: Optional[str] = None,
        after: Optional[Any] = None,
        before: Optional[Any] = None,
        cursor: Optional[str] = None,
        zone_id: Optional[str] = None,
    ) -> dict:
        """Return the canonical unified journey for a profile (Web2+Web3 interleaved).

        Sources from journey_versions + journey_steps produced by JourneyCompiler v2.0.
        Falls back to a not_provisioned state when no journey version exists yet.

        Pages are keyset pages over ``step_position``, bound to the journey
        version: ``cursor`` is the ``next_cursor`` of the previous page, and a
        cursor from another version raises ``JourneyCursorError`` (the journey
        was rebuilt; start again). ``after``/``before`` are instants, or calendar
        dates read in ``zone_id``; an unreadable bound raises ``TemporalError``
        rather than widening the read to every step.
        """
        from shared.temporal.windows import resolve_filter_bound

        after_dt = after if isinstance(after, datetime) else resolve_filter_bound(after, zone_id=zone_id)
        before_dt = before if isinstance(before, datetime) else resolve_filter_bound(before, zone_id=zone_id, end=True)
        cursor_pos: Optional[int] = None
        cursor_version: Optional[str] = None
        if cursor:
            cursor_version, cursor_pos = decode_journey_cursor(cursor)
        try:
            from journeys.measurement.repositories.journey_repo import JourneyRepository
            from journeys.measurement.repositories.journey_step_repo import JourneyStepRepository
            journey_repo = JourneyRepository()
            step_repo = JourneyStepRepository()
        except Exception as exc:
            logger.warning("unified_journey_dependency_unavailable", extra={"error": str(exc)})
            return _unified_journey_unavailable(entity_id, tenant_id, "dependency_unavailable")

        # Load current journey version
        versions_read = await _safe(
            "unified_journey.version_lookup",
            journey_repo.find_current_for_profile(tenant_id, entity_id),
        )
        if not versions_read.available:
            return _unified_journey_unavailable(entity_id, tenant_id, "version_unavailable")
        versions = versions_read.value_or([])
        if not versions:
            return _unified_journey_unavailable(entity_id, tenant_id, "not_provisioned")

        journey = versions[0]
        journey_id = str(journey.get("journey_id"))
        journey_version_id = str(journey.get("journey_version_id"))
        if cursor_version is not None and cursor_version != journey_version_id:
            raise JourneyCursorError(
                "journey_version_changed",
                "the journey was rebuilt since this page was read; start from the first page",
            )

        # Determine quality status
        compiler_version = journey.get("compiler_version", "1.0")
        quality_status = "complete" if compiler_version >= "2.0" else "partial"
        quality_message = (
            None if quality_status == "complete"
            else "Journey was compiled before cross-rail activity was available. A rebuild will include Web3, agent, and x402 steps."
        )

        families = [family] if family else None

        # One row past the page says whether another page exists.
        steps_read = await _safe(
            "unified_journey.steps",
            step_repo.list_by_version(
                tenant_id,
                journey_version_id,
                limit=steps_limit + 1,
                cursor=str(cursor_pos) if cursor_pos is not None else None,
                families=families,
                after=after_dt,
                before=before_dt,
            ),
        )
        if not steps_read.available:
            return _unified_journey_unavailable(entity_id, tenant_id, "steps_unavailable")
        steps = steps_read.value_or([])
        has_more = len(steps) > steps_limit
        steps = steps[:steps_limit]
        next_cursor = (
            encode_journey_cursor(journey_version_id, int(steps[-1].get("step_position") or 0))
            if has_more and steps else None
        )

        # Journey-wide first and last steps, independent of this page and its
        # filters: steps are numbered 0..step_count-1 in time order.
        bounds = await _journey_bounds(step_repo, tenant_id, journey_version_id, journey.get("step_count"))

        # Economic values are authoritative attribution-credit outputs, not
        # journey-step columns. Enrich the read model from active immutable
        # credits using the Silver touchpoint id captured in evidence_summary.
        # A failed credit read must not silently zero attribution revenue on
        # every step — that reads as "this journey earned nothing", a claim
        # nobody verified — so the dimension is reported as degraded instead.
        degraded_dimensions: list[str] = []
        conversion_ids = journey.get("conversion_ids") or []
        if isinstance(conversion_ids, str):
            try:
                conversion_ids = json.loads(conversion_ids)
            except (TypeError, ValueError):
                conversion_ids = []
        try:
            from journeys.measurement.repositories.attribution_run_repo import (
                AttributionRunRepository,
            )

            credits_read = await _safe(
                "unified_journey.attribution_credits",
                AttributionRunRepository().list_active_credits_for_conversions(
                    tenant_id, [str(item) for item in conversion_ids]
                ),
            )
            credits = credits_read.value_or([])
            if not credits_read.available:
                degraded_dimensions.append("attribution_credits")
        except Exception as exc:
            logger.warning(
                "profile360_aggregator_dimension_failed",
                extra={
                    "dimension": "unified_journey.attribution_credits",
                    "error_code": type(exc).__name__,
                },
            )
            credits = []
            degraded_dimensions.append("attribution_credits")
        revenue_by_touchpoint: defaultdict[str, Decimal] = defaultdict(
            lambda: Decimal("0")
        )
        unpriced = set()
        for credit in credits:
            touchpoint_id = credit.get("touchpoint_id")
            if touchpoint_id and credit.get("attributed_net_revenue") is None:
                unpriced.add(str(touchpoint_id))
                continue
            if touchpoint_id:
                revenue_by_touchpoint[str(touchpoint_id)] += Decimal(
                    str(credit.get("attributed_net_revenue") or "0")
                )
        if unpriced:
            degraded_dimensions.append("unpriced_revenue")
        for step in steps:
            evidence_summary = step.get("evidence_summary") or {}
            if isinstance(evidence_summary, str):
                try:
                    evidence_summary = json.loads(evidence_summary)
                except (TypeError, ValueError):
                    evidence_summary = {}
            touchpoint_id = evidence_summary.get("touchpoint_id") if isinstance(evidence_summary, dict) else None
            step["touchpoint_id"] = str(touchpoint_id) if touchpoint_id else None
            step["attributed_net_revenue"] = (
                float(revenue_by_touchpoint[str(touchpoint_id)])
                if touchpoint_id and str(touchpoint_id) not in unpriced and str(touchpoint_id) in revenue_by_touchpoint
                else None
            )

        # Shape steps for frontend consumption
        items = [
            {
                "id": str(s.get("step_id")),
                "type": "journey_step",
                "step_position": s.get("step_position"),
                "displayLabel": _step_display_label(s),
                "activityFamily": s.get("activity_family"),
                "activityType": s.get("activity_type"),
                "actorType": s.get("actor_type"),
                "transitionType": s.get("transition_type"),
                "activityStatus": s.get("activity_status", "observed"),
                "identityConfidence": s.get("identity_confidence"),
                "timestamps": {"occurredAt": str(s.get("occurred_at") or "")},
                "metadata": {
                    "channel": s.get("channel"),
                    "source": s.get("source"),
                    # Read-path normalization only; storage keeps historical
                    # values until an explicit reclassification repair.
                    "source_class": _canonical_source_class_or_none(s.get("source_class")),
                    "economic_class": s.get("economic_class"),
                    "channel_family": s.get("channel_family"),
                    "entry_method": s.get("entry_method"),
                    "proof_level": s.get("proof_level"),
                    "referral_mediation_type": s.get("referral_mediation_type"),
                    "ai_provider": s.get("ai_provider"),
                    "ai_product": s.get("ai_product"),
                    "journey_role": s.get("journey_role"),
                    "verification_level": s.get("verification_level"),
                    "evidence_confidence": s.get("evidence_confidence"),
                    "source_classifier_version": s.get("source_classifier_version"),
                    "attribution_eligible": s.get("attribution_eligible"),
                    "touchpoint_id": s.get("touchpoint_id"),
                    "medium": s.get("medium"),
                    "classification_conflicts": s.get("classification_conflicts"),
                    "domain": s.get("domain"),
                    "chain_id": s.get("chain_id"),
                    "wallet_id": s.get("wallet_id"),
                    "agent_id": s.get("agent_id"),
                    "campaign_id": s.get("campaign_id"),
                    "session_id": s.get("session_id"),
                },
                "links": {
                    "step": f"/v1/journeys/{journey_id}/steps/{s.get('step_id')}",
                    "journey": f"/v1/journeys/{journey_id}",
                },
            }
            for s in steps
        ]

        summary = {
            "journey_id": journey_id,
            "journey_version_id": journey_version_id,
            "journey_state": journey.get("journey_state"),
            "step_count": journey.get("step_count", 0),
            "compiler_version": compiler_version,
            "has_web3": bool(journey.get("web3_activity_ids")),
            "has_agent": bool(journey.get("agent_activity_ids")),
            "has_x402": bool(journey.get("x402_activity_ids")),
            "started_at": str(journey.get("started_at") or ""),
            "ended_at": str(journey.get("ended_at") or ""),
            "converted_at": str(journey.get("converted_at") or "") or None,
            "excluded_source_noise_count": journey.get("excluded_source_noise_count", 0),
            "journey_bounds": bounds,
            "data_quality": {
                "status": quality_status,
                "message": quality_message,
            },
        }

        envelope = _envelope(
            entity_id, tenant_id, "unified_journey", items, summary, steps_limit,
            ["journey_versions", "journey_steps"],
        )
        envelope["pagination"]["step_count"] = journey.get("step_count", 0)
        envelope["pagination"]["next_cursor"] = next_cursor
        envelope["pagination"]["has_more"] = has_more
        envelope["pagination"]["complete"] = steps_read.available
        envelope["filters"] = {
            "after": after_dt.isoformat() if after_dt else None,
            "before": before_dt.isoformat() if before_dt else None,
            "time_zone": zone_id,
            "time_basis": "step_occurred_at",
        }
        # Stable, flat contract for the existing unified-journey hook. Keep the
        # richer generic Profile360 items above for backward compatibility.
        envelope["steps"] = [
            {
                "step_id": str(s.get("step_id")),
                "step_position": s.get("step_position"),
                "activity_family": s.get("activity_family"),
                "activity_type": s.get("activity_type"),
                "activity_status": s.get("activity_status", "observed"),
                "actor_type": s.get("actor_type"),
                "source_class": _canonical_source_class_or_none(s.get("source_class")),
                "economic_class": s.get("economic_class"),
                "channel_family": s.get("channel_family"),
                "entry_method": s.get("entry_method"),
                "proof_level": s.get("proof_level"),
                "referral_mediation_type": s.get("referral_mediation_type"),
                "ai_provider": s.get("ai_provider"),
                "ai_product": s.get("ai_product"),
                "journey_role": s.get("journey_role"),
                "verification_level": s.get("verification_level"),
                "evidence_confidence": s.get("evidence_confidence"),
                "source_classifier_version": s.get("source_classifier_version"),
                "attribution_eligible": s.get("attribution_eligible"),
                "touchpoint_id": s.get("touchpoint_id"),
                "medium": s.get("medium"),
                "classification_conflicts": s.get("classification_conflicts"),
                "attributed_net_revenue": s.get("attributed_net_revenue"),
                "transition_type": s.get("transition_type"),
                "channel": s.get("channel"),
                "source": s.get("source"),
                "domain": s.get("normalized_referrer_domain") or s.get("domain"),
                "dapp_id": s.get("dapp_id"),
                "chain_id": s.get("chain_id"),
                "wallet_id": s.get("wallet_id"),
                "agent_id": s.get("agent_id"),
                "campaign_id": s.get("campaign_id"),
                "session_id": s.get("session_id"),
                "identity_confidence": s.get("identity_confidence"),
                "identity_method": s.get("identity_method"),
                "occurred_at": str(s.get("occurred_at") or ""),
                "displayLabel": _step_display_label(s),
                "risk_score": s.get("risk_score"),
                "risk_tier": s.get("risk_tier"),
                "fraud_status": s.get("fraud_status"),
                "fraud_disposition": s.get("fraud_disposition"),
            }
            for s in steps
        ]
        envelope["meta"] = {
            "journey_id": journey_id,
            "journey_version_id": journey_version_id,
            "step_count": journey.get("step_count", 0),
            "compiler_version": compiler_version,
            "quality_status": quality_status,
            "excluded_source_noise_count": journey.get("excluded_source_noise_count", 0),
            "journey_bounds": bounds,
        }
        # Served verbatim by GET /v1/profile/{id}/unified-journey — a consumer
        # can tell "attribution revenue is unknown" apart from "zero revenue".
        envelope["degraded_dimensions"] = degraded_dimensions
        return envelope

    async def rewards(self, entity_id: str, tenant_id: str, limit: int = 100) -> dict:
        # Rewards live in the analytics event stream under the reward event
        # family (rewards.evaluated, rewards.granted). Aggregate from there
        # without coupling to the RewardsService internals.
        events: list[dict] = []
        if self._analytics is not None:
            events = (await _safe("rewards.analytics", self._analytics.query_events(
                tenant_id, {"canonical_entity_id": entity_id}, limit=limit * 3,
            ))).value_or([])
        # Each reward event is one lifecycle step. Steps are summed apart, per
        # unit (currency or points), never together: evaluating, granting and
        # claiming the same 100 points is 100 points earned, not 300.
        items = []
        by_stage: dict[str, dict[str, Decimal]] = {}
        unclassified = 0
        for e in events:
            et = (e.get("event_type") or "").lower()
            if not et.startswith("reward") and "reward" not in et:
                continue
            props = e.get("properties") or {}
            value = props.get("value") if props.get("value") is not None else props.get("amount")
            stage = _reward_stage(et, props)
            unit = str(props.get("currency") or props.get("unit") or "points")
            if stage is None:
                unclassified += 1
            elif value is not None:
                try:
                    amount = Decimal(str(value))
                except Exception:  # noqa: BLE001 - an unreadable amount is not counted
                    amount = None
                if amount is not None:
                    by_stage.setdefault(stage, {})
                    by_stage[stage][unit] = by_stage[stage].get(unit, Decimal("0")) + amount
            items.append({
                "id": e.get("id") or e.get("event_id"),
                "type": "reward",
                "stage": stage or "unclassified",
                "displayLabel": props.get("reason") or et,
                "value": value,
                "currency": props.get("currency"),
                "unit": unit,
                "timestamps": {"occurredAt": e.get("occurred_at") or e.get("timestamp") or e.get("created_at")},
                "metadata": props,
                "links": {"event": f"/v1/profile/{entity_id}/timeline"},
            })
        items = items[:limit]

        def _totals(stage: str) -> dict[str, str]:
            return {u: format(v, "f") for u, v in sorted(by_stage.get(stage, {}).items())}

        granted = by_stage.get("granted", {})
        units = set(granted) | set(by_stage.get("claimed", {})) | set(by_stage.get("expired", {})) | set(by_stage.get("revoked", {}))
        balance = {
            u: format(
                granted.get(u, Decimal("0"))
                - by_stage.get("claimed", {}).get(u, Decimal("0"))
                - by_stage.get("expired", {}).get(u, Decimal("0"))
                - by_stage.get("revoked", {}).get(u, Decimal("0")),
                "f",
            )
            for u in sorted(units)
        }
        complete = len(events) < limit * 3
        summary = {
            "reward_count": len(items),
            # Granted value when every grant is in one unit; never a sum of
            # lifecycle steps or of different units.
            "total_value": float(next(iter(granted.values()))) if len(granted) == 1 else None,
            "total_value_basis": "granted",
            "evaluated": _totals("evaluated"),
            "eligible": _totals("eligible"),
            "granted": _totals("granted"),
            "claimed": _totals("claimed"),
            "expired": _totals("expired"),
            "revoked": _totals("revoked"),
            # Granted less claimed, expired and revoked, per unit. Only from a
            # complete read: a grant outside the events read with its claim
            # inside would show a negative balance, so a truncated read reports
            # none and says why.
            "available_balance": balance if complete else None,
            "available_balance_state": "computed" if complete else "not_established_history_truncated",
            "unclassified_count": unclassified,
            "complete": complete,
        }
        return _envelope(entity_id, tenant_id, "rewards", items, summary, limit, ["analytics_events"])

    @allows_all_rows
    async def _transfers_for_entity(
        self, entity_id: str, tenant_id: str, limit: int,
    ) -> list[dict]:
        """Tenant-scoped transfer list (both directions, deduped, newest first).

        Replaces TransferRepository.list_for_entity for aggregator use because
        list_for_entity does not pass a tenant filter into find_many — without
        the filter, an unrelated tenant with many transfers for the same id
        could fill the page and crowd out the requested tenant's rows.
        """
        as_from = await self._scoped_find_many(
            self._transfers, tenant_id=tenant_id,
            filters={"from_entity_id": entity_id}, limit=limit,
        )
        as_to = await self._scoped_find_many(
            self._transfers, tenant_id=tenant_id,
            filters={"to_entity_id": entity_id}, limit=limit,
        )
        # _scoped_find_many already dedupes within each direction; we still
        # need to dedupe across directions (e.g. self-transfers) and re-sort.
        seen: set[str] = set()
        merged: list[dict] = []
        for r in (*as_from, *as_to):
            tid = r.get("transfer_id") or r.get("id")
            if tid and tid not in seen:
                seen.add(tid)
                merged.append(r)
        from repositories.repos import instant_sort_key

        merged.sort(key=lambda r: instant_sort_key(r.get("occurred_at")), reverse=True)
        return merged[:limit]

    async def financials(
        self,
        entity_id: str,
        tenant_id: str,
        limit: int = 200,
        *,
        reporting_asset_id: Optional[str] = None,
        amount_in_reporting_asset: Any = None,
    ) -> dict:
        transfers = await self._transfers_for_entity(entity_id, tenant_id, limit=limit)
        transfers = _tenant_filter(transfers, tenant_id)

        # Resolve owned agent ids so agentic spend/settlements roll up to the owner profile.
        owned_configs = await self._scoped_find_many(
            self._agent_configs, tenant_id=tenant_id,
            filters={"owner_entity_id": entity_id}, limit=200,
        )
        owned_configs = _tenant_filter(owned_configs, tenant_id)
        agent_ids = list({c.get("agent_id") or c.get("id") for c in owned_configs if c.get("agent_id") or c.get("id")})
        agent_ids_to_query = list({entity_id} | set(agent_ids))

        intents: list[dict] = []
        settlements: list[dict] = []
        for aid in agent_ids_to_query:
            batch = await self._scoped_find_many(
                self._intents, tenant_id=tenant_id,
                filters={"agent_id": aid}, limit=limit,
            )
            intents.extend(_tenant_filter(batch, tenant_id))
            batch = await self._scoped_find_many(
                self._settlements, tenant_id=tenant_id,
                filters={"agent_id": aid}, limit=limit,
            )
            settlements.extend(_tenant_filter(batch, tenant_id))
        intents = intents[:limit]
        settlements = settlements[:limit]
        # Who did what: the profile itself, and each agent it owns. The
        # owner-level totals below include owned agents, so each actor's share
        # is reported beside them.
        by_actor: dict[str, dict] = {}
        for aid in agent_ids_to_query:
            mine = _resolve_settlement_lifecycle([r for r in settlements if r.get("agent_id") == aid])
            by_actor[aid] = {
                "role": "self" if aid == entity_id else "owned_agent",
                "payment_intent_count": sum(1 for r in intents if r.get("agent_id") == aid),
                "settlement_attempts": sum(1 for r in settlements if r.get("agent_id") == aid),
                "settled_operations": len(mine["settled"]),
                "settled_usd": _profile_rollup(
                    mine["settled"],
                    reporting_asset_id=reporting_asset_id,
                    amount_in_reporting_asset=amount_in_reporting_asset,
                )["total_usd"],
            }

        # Canonical, currency-safe rollups. Mixed native currencies are NEVER
        # summed into one scalar; unknown/unpriced values are never coerced to 0.
        # A reporting context (tenant policy) is threaded when the caller
        # already knows it; default stays fiat:USD (byte-identical envelope).
        inflow_rollup = _profile_rollup(
            [t for t in transfers if t.get("to_entity_id") == entity_id],
            reporting_asset_id=reporting_asset_id,
            amount_in_reporting_asset=amount_in_reporting_asset,
        )
        outflow_rollup = _profile_rollup(
            [t for t in transfers if t.get("from_entity_id") == entity_id],
            reporting_asset_id=reporting_asset_id,
            amount_in_reporting_asset=amount_in_reporting_asset,
        )
        # One economic operation per payment intent: its attempts (submitted,
        # failed, retried) resolve to the furthest state reached, and only
        # intents that ended settled, and not reversed, count as settled value.
        lifecycle = _resolve_settlement_lifecycle(settlements)
        settled_rollup = _profile_rollup(
            lifecycle["settled"],
            reporting_asset_id=reporting_asset_id,
            amount_in_reporting_asset=amount_in_reporting_asset,
        )
        reversed_rollup = _profile_rollup(
            lifecycle["reversed"],
            reporting_asset_id=reporting_asset_id,
            amount_in_reporting_asset=amount_in_reporting_asset,
        )

        recent_items = [
            {
                "id": t.get("transfer_id") or t.get("id"),
                "type": "transfer",
                "displayLabel": f"{t.get('from_entity_id', '')[:8]} → {t.get('to_entity_id', '')[:8]}",
                "amount": t.get("amount"),
                "assetId": t.get("asset_id"),
                "direction": "in" if t.get("to_entity_id") == entity_id else "out",
                # Canonical value envelope (native + USD valuation + rollup status).
                "value": value_of(t),
                "timestamps": {"occurredAt": t.get("occurred_at")},
                "metadata": t,
                "links": {"asset": f"/v1/flows/assets/{t.get('asset_id')}" if t.get("asset_id") else None},
            }
            for t in transfers[:limit]
        ]
        summary = _financials_summary(
            inflow_rollup, outflow_rollup, settled_rollup,
            transfer_count=len(transfers),
            payment_intent_count=len(intents),
            settlement_count=len(settlements),
        )
        summary["by_actor"] = by_actor
        summary["includes_owned_agents"] = len(agent_ids) > 0
        summary["settlement_lifecycle"] = {
            "basis": "payment_intent",
            "operations": lifecycle["operations"],
            "attempts": len(settlements),
            "by_status": {k: len(v) for k, v in lifecycle.items() if k != "operations"},
            "reversed_usd": reversed_rollup["total_usd"],
        }
        return _envelope(
            entity_id, tenant_id, "financials", recent_items, summary, limit,
            ["transfers", "payment_intents", "settlement_events"],
        )

    async def relationships(self, entity_id: str, tenant_id: str, limit: int = 200) -> dict:
        """Typed normalized relationship list across delegation, ownership, flows."""
        rels: list[dict] = []
        # Single now-anchor so the predicate is identical for in/out and stays
        # in lock-step with /summary's count math.
        from repositories.repos import delegation_in_force

        now = utc_now()

        def _delegation_active(d: dict) -> bool:
            return delegation_in_force(d, now)

        # Ownership: agents owned by this entity
        owned = await self._scoped_find_many(
            self._agent_configs, tenant_id=tenant_id,
            filters={"owner_entity_id": entity_id}, limit=limit,
        )
        owned = _tenant_filter(owned, tenant_id)
        for r in owned:
            rels.append({
                "id": f"owns:{r.get('agent_id')}",
                "type": "ownership",
                "subType": "owns_agent",
                "direction": "out",
                "from": entity_id,
                "to": r.get("agent_id"),
                "displayLabel": f"owns agent {r.get('agent_id')}",
                "strength": 1.0,
                "confidence": 1.0,
                "timestamps": {"createdAt": _ts(r, "created_at")},
                "metadata": r,
                "links": {"target": f"/v1/profile/{r.get('agent_id')}"},
            })

        # Ownership: wallets
        wallets = await self._scoped_find_many(
            self._wallets, tenant_id=tenant_id,
            filters={"owner_entity_id": entity_id}, limit=limit,
        )
        wallets = _tenant_filter(wallets, tenant_id)
        for w in wallets:
            rels.append({
                "id": f"owns:{w.get('wallet_id')}",
                "type": "ownership",
                "subType": "owns_wallet",
                "direction": "out",
                "from": entity_id,
                "to": w.get("wallet_id"),
                "displayLabel": f"owns wallet {w.get('chain')}:{(w.get('address') or '')[:10]}",
                "strength": 1.0,
                "confidence": 1.0,
                "timestamps": {"createdAt": _ts(w, "linked_at", "created_at")},
                "metadata": w,
                "links": {"target": f"/v1/profile/{entity_id}/wallets"},
            })

        # Delegation (granted out)
        granted = await self._scoped_find_many(
            self._delegations, tenant_id=tenant_id,
            filters={"grantor_entity_id": entity_id}, limit=limit,
        )
        granted = _tenant_filter(granted, tenant_id)
        for d in granted:
            rels.append({
                "id": f"delegates:{d.get('delegation_id')}",
                "type": "delegation",
                "subType": "grants",
                "direction": "out",
                "from": entity_id,
                "to": d.get("grantee_entity_id"),
                "displayLabel": f"delegates to {d.get('grantee_entity_id')}",
                "strength": 1.0,
                "confidence": 1.0,
                "active": _delegation_active(d),
                "scope": d.get("scope"),
                "timestamps": {
                    "startsAt": d.get("starts_at"),
                    "endsAt": d.get("ends_at"),
                    "revokedAt": d.get("revoked_at"),
                },
                "metadata": d,
                "links": {"target": f"/v1/profile/{d.get('grantee_entity_id')}"},
            })

        # Delegation (received in)
        received = await self._scoped_find_many(
            self._delegations, tenant_id=tenant_id,
            filters={"grantee_entity_id": entity_id}, limit=limit,
        )
        received = _tenant_filter(received, tenant_id)
        for d in received:
            rels.append({
                "id": f"delegated_from:{d.get('delegation_id')}",
                "type": "delegation",
                "subType": "receives",
                "direction": "in",
                "from": d.get("grantor_entity_id"),
                "to": entity_id,
                "displayLabel": f"acts on behalf of {d.get('grantor_entity_id')}",
                "strength": 1.0,
                "confidence": 1.0,
                "active": _delegation_active(d),
                "scope": d.get("scope"),
                "timestamps": {
                    "startsAt": d.get("starts_at"),
                    "endsAt": d.get("ends_at"),
                    "revokedAt": d.get("revoked_at"),
                },
                "metadata": d,
                "links": {"target": f"/v1/profile/{d.get('grantor_entity_id')}"},
            })

        # Transfer counterparties — surface other entities financially linked
        transfers = await self._transfers_for_entity(entity_id, tenant_id, limit=limit)
        transfers = _tenant_filter(transfers, tenant_id)
        counterparties: Counter[str] = Counter()
        for t in transfers:
            other = t.get("to_entity_id") if t.get("from_entity_id") == entity_id else t.get("from_entity_id")
            if other and other != entity_id:
                counterparties[other] += 1
        for other, count in counterparties.most_common(50):
            rels.append({
                "id": f"flow_with:{other}",
                "type": "financial_flow",
                "subType": "transfer_counterparty",
                "direction": "bidirectional",
                "from": entity_id,
                "to": other,
                "displayLabel": f"transfers with {other}",
                "strength": min(1.0, count / 10),
                "confidence": 1.0,
                "interactionCount": count,
                "timestamps": {},
                "metadata": {},
                "links": {"target": f"/v1/profile/{other}"},
            })

        rels = rels[:limit]
        summary = {
            "relationship_count": len(rels),
            "by_type": dict(Counter(r["type"] for r in rels)),
        }
        return _envelope(
            entity_id, tenant_id, "relationships", rels, summary, limit,
            ["agent_configs", "entity_wallets", "delegations", "transfers"],
        )

    async def summary(self, entity_id: str, tenant_id: str) -> dict:
        """Dashboard-ready concise snapshot.

        Pre-computed counts across the most common Profile 360 dimensions so
        a UI tile bank only needs one call. Each sub-count is a `safe()` so
        partial failures don't hide the rest of the snapshot.
        """
        results = await asyncio.gather(
            _safe("summary.entity", self._entities.find_by_id(entity_id)),
            self._scoped_find_many(self._agent_configs, tenant_id=tenant_id,
                                   filters={"owner_entity_id": entity_id}, limit=200),
            self._scoped_find_many(self._wallets, tenant_id=tenant_id,
                                   filters={"owner_entity_id": entity_id}, limit=200),
            self._transfers_for_entity(entity_id, tenant_id, limit=ALL_ROWS),
            self._scoped_find_many(self._delegations, tenant_id=tenant_id,
                                   filters={"grantor_entity_id": entity_id}, limit=200),
            self._scoped_find_many(self._delegations, tenant_id=tenant_id,
                                   filters={"grantee_entity_id": entity_id}, limit=200),
            _safe("summary.behavior", self._behavior.find_for_entity(tenant_id, entity_id)),
            self._scoped_find_many(self._journeys, tenant_id=tenant_id,
                                   filters={"entity_id": entity_id}, limit=50),
            self._scoped_find_many(self._agent_execs, tenant_id=tenant_id,
                                   filters={"agent_id": entity_id}, limit=100),
            _safe("summary.identity", (
                self._identity.get_subject_by_canonical_entity_id(tenant_id, entity_id)
                if self._identity is not None and hasattr(self._identity, "get_subject_by_canonical_entity_id")
                else _async_none()
            )),
        )
        (
            entity_read,
            agents,
            wallets,
            transfers,
            deleg_out,
            deleg_in,
            behavior_read,
            chains,
            execs,
            identity_read,
        ) = results
        entity = entity_read.value_or(None)
        behavior = behavior_read.value_or(None)
        identity_subject = identity_read.value_or(None)
        # Tenant guard on the entity row too — find_by_id is not tenant-scoped,
        # so a foreign-tenant entity with this id would otherwise leak its
        # display_name / metadata into the summary response.
        if isinstance(entity, dict) and entity.get("tenant_id") not in (None, "", tenant_id):
            entity = None
        entity = entity if isinstance(entity, dict) else None
        agents = _tenant_filter(agents or [], tenant_id)
        wallets = _tenant_filter(wallets or [], tenant_id)
        transfers = _tenant_filter(transfers or [], tenant_id)
        deleg_out = _tenant_filter(deleg_out or [], tenant_id)
        deleg_in = _tenant_filter(deleg_in or [], tenant_id)
        chains = _tenant_filter(chains or [], tenant_id)
        execs = _tenant_filter(execs or [], tenant_id)

        # Currency-safe rollups — never sum mixed native currencies into one scalar.
        summary_inflow_rollup = safe_rollup([t for t in transfers if t.get("to_entity_id") == entity_id])
        summary_outflow_rollup = safe_rollup([t for t in transfers if t.get("from_entity_id") == entity_id])
        # Match DelegationRepository.active_for: a delegation is active iff it
        # is not revoked AND starts_at has passed AND ends_at is unset or in
        # the future. Without the time-window predicate, /summary inflated
        # active_delegations_* by including expired or not-yet-started grants.
        from repositories.repos import delegation_in_force

        now = utc_now()

        def _is_active(d: dict) -> bool:
            return delegation_in_force(d, now)

        active_deleg_in = [d for d in deleg_in if _is_active(d)]
        active_deleg_out = [d for d in deleg_out if _is_active(d)]

        bx = behavior if isinstance(behavior, dict) and behavior.get("tenant_id") in (None, "", tenant_id) else None
        id_subject = identity_subject if isinstance(identity_subject, dict) else None
        canonical_entity_id = (id_subject or {}).get("canonical_entity_id") or entity_id
        from identity.profile.session_activity import activity_totals, read_entity_sessions

        activity = activity_totals(await read_entity_sessions(self._analytics, tenant_id, entity_id))
        snapshot = {
            "entity": _normalize_entity(entity, entity_id, tenant_id),
            "canonical_entity_id": canonical_entity_id,
            "counts": {
                "agents": len(agents),
                "wallets": len(wallets),
                "transfers": len(transfers),
                "delegations_granted": len(deleg_out),
                "delegations_received": len(deleg_in),
                "active_delegations_granted": len(active_deleg_out),
                "active_delegations_received": len(active_deleg_in),
                "journey_chains": len(chains),
                "agent_executions": len(execs),
            },
            "financials": _summary_financials(summary_inflow_rollup, summary_outflow_rollup),
            "activity": activity,
            "behavior": {
                "automation_ratio": (bx or {}).get("automation_ratio"),
                "decision_latency_ms": (bx or {}).get("decision_latency_ms"),
                "risk_score": (bx or {}).get("risk_score"),
                "anomaly_flags": (bx or {}).get("anomaly_flags") or [],
                "computed_at": (bx or {}).get("computed_at"),
                "computed": bx is not None,
            },
            "links": {
                "graph": f"/v1/profile/{entity_id}/graph",
                "timeline": f"/v1/profile/{entity_id}/timeline",
                "relationships": f"/v1/profile/{entity_id}/relationships",
                "financials": f"/v1/profile/{entity_id}/financials",
                "agents": f"/v1/profile/{entity_id}/agents",
                "wallets": f"/v1/profile/{entity_id}/wallets",
                "journeys": f"/v1/profile/{entity_id}/journeys",
                "sessions": f"/v1/profile/{entity_id}/sessions",
                "devices": f"/v1/profile/{entity_id}/devices",
                "platforms": f"/v1/profile/{entity_id}/platforms",
                "protocols": f"/v1/profile/{entity_id}/protocols",
                "rewards": f"/v1/profile/{entity_id}/rewards",
                "delegations": f"/v1/profile/{entity_id}/delegations",
                "realtime": f"/v1/realtime/sse?entity_id={entity_id}",
            },
        }
        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "summary",
            "snapshot": snapshot,
            "dependency_status": {
                read.label: {
                    "status": read.status,
                    "error_code": read.error_code,
                }
                for read in (entity_read, behavior_read, identity_read)
            },
            "computed_at": utc_now().isoformat(),
            "provenance": {
                "sources": [
                    "entities", "agent_configs", "entity_wallets", "transfers",
                    "delegations", "behavior_profiles", "journey_chains",
                    "agent_executions", "identity_subjects",
                ],
            },
        }

    # ── Drill ────────────────────────────────────────────────────────

    async def drill(
        self,
        entity_id: str,
        tenant_id: str,
        object_type: str,
        object_id: str,
    ) -> dict:
        """Generic deep-drill into any related Profile 360 object.

        Returns the object itself plus normalized references to every
        directly related dimension. Designed so the UI can render a
        navigation breadcrumb without prior knowledge of which table the
        object lives in.
        """
        ot = object_type.lower()
        record: Optional[dict] = None
        related: dict[str, list[dict]] = {}

        if ot in ("agent", "agent_config"):
            record = (await _safe("drill.agent", self._agent_configs.find_by_id(object_id))).value_or(None)
            if record and record.get("tenant_id") == tenant_id:
                execs = await self._scoped_find_many(
                    self._agent_execs, tenant_id=tenant_id,
                    filters={"agent_id": object_id}, limit=20,
                )
                related["executions"] = [_drill_ref(e, "agent_execution", "execution_id") for e in _tenant_filter(execs, tenant_id)]
                intents = await self._scoped_find_many(
                    self._intents, tenant_id=tenant_id,
                    filters={"agent_id": object_id}, limit=20,
                )
                related["payment_intents"] = [_drill_ref(i, "payment_intent", "intent_id") for i in _tenant_filter(intents, tenant_id)]

        elif ot in ("wallet",):
            record = (await _safe("drill.wallet", self._wallets.find_by_id(object_id))).value_or(None)
            if record and record.get("tenant_id") == tenant_id:
                transfers = await self._transfers_for_entity(
                    record.get("owner_entity_id") or "", tenant_id, limit=20,
                )
                related["transfers"] = [_drill_ref(t, "transfer", "transfer_id") for t in _tenant_filter(transfers, tenant_id)]

        elif ot in ("delegation",):
            record = (await _safe("drill.delegation", self._delegations.find_by_id(object_id))).value_or(None)

        elif ot in ("transfer", "flow"):
            record = (await _safe("drill.transfer", self._transfers.find_by_id(object_id))).value_or(None)

        elif ot in ("asset",):
            record = (await _safe("drill.asset", self._assets.find_by_id(object_id))).value_or(None)

        elif ot in ("entity", "human", "organization", "org"):
            record = (await _safe("drill.entity", self._entities.find_by_id(object_id))).value_or(None)

        elif ot in ("journey", "journey_chain", "chain"):
            chain = (await _safe(
                "drill.journey", self._journeys.find_for_entity(tenant_id, entity_id),
            )).value_or(None)
            record = chain if chain and object_id in (chain.get("chain_id"), chain.get("id")) else None

        elif ot in ("payment_intent", "intent"):
            record = (await _safe("drill.intent", self._intents.find_by_id(object_id))).value_or(None)

        elif ot in ("settlement",):
            record = (await _safe("drill.settlement", self._settlements.find_by_id(object_id))).value_or(None)

        elif ot in ("agent_execution", "execution"):
            record = (await _safe("drill.execution", self._agent_execs.find_by_id(object_id))).value_or(None)

        else:
            record = None

        # A row with no tenant belongs to no one: it never enters a tenant's drill.
        if not record or record.get("tenant_id") != tenant_id:
            return _drill_not_found(entity_id, tenant_id, object_type, object_id)

        # This route is profile-scoped: the drilled object must be related to
        # the requesting entity_id, otherwise tenant-mates could enumerate each
        # other's wallets / delegations / transfers by id. Apply per-type
        # association checks.
        if not _drill_belongs_to_profile(ot, record, entity_id):
            return _drill_not_found(entity_id, tenant_id, object_type, object_id)

        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "drill",
            "object_type": object_type,
            "object_id": object_id,
            "found": True,
            "object": record,
            "related": related,
            "computed_at": utc_now().isoformat(),
        }


    # ── Identity Cluster Methods ──────────────────────────────────────

    async def cluster(self, entity_id: str, tenant_id: str) -> dict:
        """Primary identity cluster this entity belongs to."""
        rows = await self._scoped_find_many(
            self._clusters, tenant_id=tenant_id,
            filters={"entity_id": entity_id}, limit=50,
        )
        rows = _tenant_filter(rows, tenant_id)
        rows = [r for r in rows if not r.get("unlinked_at")]
        primary = rows[0] if rows else None
        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "cluster",
            "cluster": primary,
            "found": primary is not None,
            "computed_at": utc_now().isoformat(),
            "provenance": {"sources": ["identity_clusters"]},
        }

    async def clusters(self, entity_id: str, tenant_id: str, limit: int = 50) -> dict:
        """All identity clusters this entity is a member of."""
        rows = await self._scoped_find_many(
            self._clusters, tenant_id=tenant_id,
            filters={"entity_id": entity_id}, limit=limit,
        )
        rows = _tenant_filter(rows, tenant_id)
        items = [
            {
                "id": r.get("cluster_id") or r.get("id"),
                "type": "identity_cluster",
                "displayLabel": r.get("cluster_id") or r.get("id"),
                "identifier_type": r.get("identifier_type"),
                "identifier_value": r.get("identifier_value"),
                "confidence": r.get("confidence"),  # unscored is unknown, not certain
                "linked_at": r.get("linked_at"),
                "unlinked_at": r.get("unlinked_at"),
                "timestamps": {"linkedAt": _ts(r, "linked_at", "created_at")},
                "metadata": r,
            }
            for r in rows
        ]
        summary = {
            "cluster_count": len(items),
            "active": sum(1 for i in items if not i.get("unlinked_at")),
        }
        return _envelope(entity_id, tenant_id, "clusters", items, summary, limit, ["identity_clusters"])

    async def identity_confidence(self, entity_id: str, tenant_id: str) -> dict:
        """Identity confidence score breakdown for this entity."""
        rows = await self._scoped_find_many(
            self._clusters, tenant_id=tenant_id,
            filters={"entity_id": entity_id}, limit=200,
        )
        rows = _tenant_filter(rows, tenant_id)
        active = [r for r in rows if not r.get("unlinked_at")]
        scores = [float(r["confidence"]) for r in active if r.get("confidence") is not None]
        # No scores is no evidence: null with a state, never a measured 0.
        avg_confidence = sum(scores) / len(scores) if scores else None
        breakdown = {}
        for r in active:
            itype = r.get("identifier_type") or "unknown"
            breakdown.setdefault(itype, {"count": 0, "scored_count": 0, "avg_confidence": None, "scores": []})
            if r.get("confidence") is not None:
                breakdown[itype]["scores"].append(float(r["confidence"]))
            breakdown[itype]["count"] += 1
        for itype, v in breakdown.items():
            s = v.pop("scores")
            v["scored_count"] = len(s)
            v["avg_confidence"] = sum(s) / len(s) if s else None
        if not active:
            evidence_state = "no_identity_clusters"
        elif not scores:
            evidence_state = "unscored"
        elif len(scores) < len(active):
            evidence_state = "partially_scored"
        else:
            evidence_state = "scored"
        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "identity_confidence",
            "overall_confidence": avg_confidence,
            "evidence_state": evidence_state,
            "scored_cluster_count": len(scores),
            "active_cluster_count": len(active),
            "breakdown_by_type": breakdown,
            "computed_at": utc_now().isoformat(),
            "provenance": {"sources": ["identity_clusters"]},
        }

    # ── Attribution Method ────────────────────────────────────────────

    async def attribution(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Campaign touchpoints in ``window``: first and last touch by when they happened.

        First touch is the campaign of the earliest event, last touch the
        campaign of the latest, both on the event's occurrence time; the most
        frequent campaign is reported on its own. A read that reaches its bound
        is ``complete: false``: the earliest touch may lie beyond it.
        """
        from datetime import timedelta as _td

        days = {"24h": 1, "7d": 7, "30d": 30, "90d": 90, "1y": 365}.get(window)
        start = (utc_now() - _td(days=days)).isoformat() if days else None
        read_limit = 1000
        events: list[dict] = []
        available = self._analytics is not None
        if available:
            params: dict[str, Any] = {"canonical_entity_id": entity_id}
            if start:
                params["start_date"] = start
            read = await _safe("attribution.analytics", self._analytics.query_events(tenant_id, params, limit=read_limit))
            available = read.available
            events = read.value_or([])

        touches: dict[str, dict] = {}
        for e in events:
            campaign = (e.get("properties") or {}).get("campaign_id") or e.get("campaign_id")
            at = e.get("occurred_at") or e.get("timestamp") or e.get("created_at")
            if not campaign or not at:
                continue
            if start and _instant_key(at) < _instant_key(start):
                continue
            t = touches.setdefault(campaign, {"count": 0, "first": at, "last": at})
            t["count"] += 1
            t["first"] = min(t["first"], at, key=_instant_key)
            t["last"] = max(t["last"], at, key=_instant_key)

        def _item(campaign: str) -> dict:
            t = touches[campaign]
            return {
                "id": campaign,
                "type": "campaign",
                "displayLabel": campaign,
                "interactionCount": t["count"],
                "timestamps": {"firstSeen": t["first"], "lastSeen": t["last"]},
                "metadata": {},
                "links": {"timeline": f"/v1/profile/{entity_id}/timeline?campaign_id={campaign}"},
            }

        # Chronological order of first contact; ties broken by campaign id.
        ordered = sorted(touches, key=lambda c: (_instant_key(touches[c]["first"]), c))
        items = [_item(c) for c in ordered]
        first_touch = _item(ordered[0]) if ordered else None
        last_touch = _item(max(touches, key=lambda c: (_instant_key(touches[c]["last"]), c))) if touches else None
        most_frequent = (
            _item(max(touches, key=lambda c: (touches[c]["count"], -_instant_key(touches[c]["first"]).timestamp())))
            if touches else None
        )
        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "attribution",
            "window": window,
            "window_start": start,
            "window_basis": "event_occurred_at",
            "first_touch": first_touch,
            "last_touch": last_touch,
            "most_frequent": most_frequent,
            "touchpoints": items,
            "touchpoint_count": len(items),
            "available": available,
            "complete": available and len(events) < read_limit,
            "computed_at": utc_now().isoformat(),
            "provenance": {"sources": ["analytics_events"]},
        }

    # ── Quality & Freshness Methods ───────────────────────────────────

    async def quality(self, entity_id: str, tenant_id: str) -> dict:
        """Profile quality scorecard: completeness, freshness, confidence, readiness."""
        results = await asyncio.gather(
            _safe("quality.entity", self._entities.find_by_id(entity_id)),
            _safe("quality.behavior", self._behavior.find_for_entity(tenant_id, entity_id)),
            self._scoped_find_many(self._wallets, tenant_id=tenant_id,
                                   filters={"owner_entity_id": entity_id}, limit=10),
            self._transfers_for_entity(entity_id, tenant_id, limit=10),
        )
        entity_read, behavior_read, wallets, transfers = results
        entity = entity_read.value_or(None)
        behavior = behavior_read.value_or(None)
        entity = entity if isinstance(entity, dict) and entity.get("tenant_id") in (None, "", tenant_id) else None
        behavior = behavior if isinstance(behavior, dict) and behavior.get("tenant_id") in (None, "", tenant_id) else None
        wallets = _tenant_filter(wallets or [], tenant_id)
        transfers = _tenant_filter(transfers or [], tenant_id)

        dimensions = {
            "entity": entity is not None,
            "behavior": behavior is not None,
            "wallets": len(wallets) > 0,
            "transfers": len(transfers) > 0,
        }
        present = [k for k, v in dimensions.items() if v]
        missing = [k for k, v in dimensions.items() if not v]
        completeness = len(present) / len(dimensions) if dimensions else 0.0

        risk_score = (behavior or {}).get("risk_score")
        anomaly_flags = (behavior or {}).get("anomaly_flags") or []

        # Freshness per dimension, against that dimension's own expectation. A
        # present dimension whose time cannot be read is unknown, not fresh.
        freshness = {
            name: _freshness_state(ts, _DIMENSION_FRESHNESS_SLA_HOURS[name])
            for name, ts, present_dim in (
                ("entity", _ts(entity, "updated_at", "created_at") if entity else None, bool(entity)),
                ("behavior", _ts(behavior, "computed_at", "updated_at", "created_at") if behavior else None, bool(behavior)),
                ("wallets", _ts(wallets[0], "linked_at", "created_at") if wallets else None, bool(wallets)),
                ("transfers", _ts(transfers[0], "occurred_at", "created_at") if transfers else None, bool(transfers)),
            )
            if present_dim
        }
        # A dimension whose read failed has no freshness to report.
        for name, read in (("entity", entity_read), ("behavior", behavior_read)):
            if not read.available:
                freshness[name] = "unavailable"
        stale_dimensions = [k for k, v in freshness.items() if v == "stale"]
        unknown_freshness = [k for k, v in freshness.items() if v in ("unknown", "unavailable")]

        # Behavior anomaly flags describe the subject (spending ten times more
        # than usual), not disagreeing sources, so they are counted as
        # anomalies. No source-contradiction check runs on this path, so the
        # contradiction count is unknown (None) rather than a claimed 0.
        anomaly_count = len(anomaly_flags)
        contradiction_count: Optional[int] = None

        # Staleness, or freshness that cannot be established, degrades
        # readiness even when all dimensions are present.
        if completeness < 0.75:
            readiness_status = "incomplete"
        elif stale_dimensions:
            readiness_status = "stale"
        elif unknown_freshness:
            readiness_status = "freshness_unknown"
        else:
            readiness_status = "ready"

        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "quality",
            "completeness": completeness,
            "present_dimensions": present,
            "missing_dimensions": missing,
            "stale_dimensions": stale_dimensions,
            "unknown_freshness_dimensions": unknown_freshness,
            "freshness_by_dimension": freshness,
            "contradiction_count": contradiction_count,
            "anomaly_count": anomaly_count,
            "risk_score": risk_score,
            "anomaly_flags": anomaly_flags,
            "readiness_status": readiness_status,
            "dependency_status": {
                read.label: {
                    "status": read.status,
                    "error_code": read.error_code,
                }
                for read in (entity_read, behavior_read)
            },
            "freshness_sla_hours": _FRESHNESS_SLA_HOURS,
            "computed_at": utc_now().isoformat(),
            "provenance": {"sources": ["entities", "behavior_profiles", "entity_wallets", "transfers"]},
        }

    async def data_freshness(self, entity_id: str, tenant_id: str) -> dict:
        """Per-dimension data freshness: sources, last update, stale status, warnings."""
        results = await asyncio.gather(
            _safe("freshness.entity", self._entities.find_by_id(entity_id)),
            _safe("freshness.behavior", self._behavior.find_for_entity(tenant_id, entity_id)),
            self._scoped_find_many(self._wallets, tenant_id=tenant_id,
                                   filters={"owner_entity_id": entity_id}, limit=10),
            self._transfers_for_entity(entity_id, tenant_id, limit=10),
        )
        entity_read, behavior_read, wallets, transfers = results
        entity = entity_read.value_or(None)
        behavior = behavior_read.value_or(None)
        entity = entity if isinstance(entity, dict) and entity.get("tenant_id") in (None, "", tenant_id) else None
        behavior = behavior if isinstance(behavior, dict) and behavior.get("tenant_id") in (None, "", tenant_id) else None
        wallets = _tenant_filter(wallets or [], tenant_id)
        transfers = _tenant_filter(transfers or [], tenant_id)

        dims = []
        if entity:
            _u = _ts(entity, "updated_at", "created_at")
            dims.append({
                "dimension": "entity",
                "last_updated": _u,
                "freshness_state": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["entity"]),
                "freshness_sla_hours": _DIMENSION_FRESHNESS_SLA_HOURS["entity"],
                "stale": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["entity"]) == "stale",
                "source": "entities",
            })
        if behavior:
            _u = _ts(behavior, "computed_at", "updated_at", "created_at")
            dims.append({
                "dimension": "behavior",
                "last_updated": _u,
                "freshness_state": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["behavior"]),
                "freshness_sla_hours": _DIMENSION_FRESHNESS_SLA_HOURS["behavior"],
                "stale": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["behavior"]) == "stale",
                "source": "behavior_profiles",
            })
        if wallets:
            _u = _ts(wallets[0], "linked_at", "created_at")
            dims.append({
                "dimension": "wallets",
                "last_updated": _u,
                "freshness_state": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["wallets"]),
                "freshness_sla_hours": _DIMENSION_FRESHNESS_SLA_HOURS["wallets"],
                "stale": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["wallets"]) == "stale",
                "source": "entity_wallets",
            })
        if transfers:
            _u = _ts(transfers[0], "occurred_at", "created_at")
            dims.append({
                "dimension": "transfers",
                "last_updated": _u,
                "freshness_state": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["transfers"]),
                "freshness_sla_hours": _DIMENSION_FRESHNESS_SLA_HOURS["transfers"],
                "stale": _freshness_state(_u, _DIMENSION_FRESHNESS_SLA_HOURS["transfers"]) == "stale",
                "source": "transfers",
            })

        return {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "kind": "data_freshness",
            "dimensions": dims,
            "dimension_count": len(dims),
            "stale_count": sum(1 for d in dims if d.get("stale")),
            "unknown_freshness_count": sum(1 for d in dims if d.get("freshness_state") == "unknown"),
            "dependency_status": {
                read.label: {
                    "status": read.status,
                    "error_code": read.error_code,
                }
                for read in (entity_read, behavior_read)
            },
            "freshness_sla_hours": _FRESHNESS_SLA_HOURS,
            "computed_at": utc_now().isoformat(),
            "provenance": {"sources": ["entities", "behavior_profiles", "entity_wallets", "transfers"]},
        }

    # ── Delegation & Agent Methods ────────────────────────────────────

    async def delegations(self, entity_id: str, tenant_id: str, limit: int = 100) -> dict:
        """Delegations granted by and received by this entity."""
        granted = await self._scoped_find_many(
            self._delegations, tenant_id=tenant_id,
            filters={"grantor_entity_id": entity_id}, limit=limit,
        )
        received = await self._scoped_find_many(
            self._delegations, tenant_id=tenant_id,
            filters={"grantee_entity_id": entity_id}, limit=limit,
        )
        granted = _tenant_filter(granted, tenant_id)
        received = _tenant_filter(received, tenant_id)
        items = [
            {
                "id": r.get("delegation_id") or r.get("id"),
                "type": "delegation",
                "direction": "out" if r.get("grantor_entity_id") == entity_id else "in",
                "displayLabel": f"delegation:{(r.get('delegation_id') or r.get('id') or '')[:8]}",
                "scope": r.get("scope"),
                "revoked_at": r.get("revoked_at"),
                "timestamps": {
                    "startsAt": r.get("starts_at"),
                    "endsAt": r.get("ends_at"),
                    "revokedAt": r.get("revoked_at"),
                    "createdAt": _ts(r, "created_at"),
                },
                "metadata": r,
                "links": {
                    "counterparty": f"/v1/profile/{r.get('grantee_entity_id') if r.get('grantor_entity_id') == entity_id else r.get('grantor_entity_id')}",
                },
            }
            for r in [*granted, *received]
        ]
        summary = {
            "granted_count": len(granted),
            "received_count": len(received),
            "total": len(items),
        }
        return _envelope(entity_id, tenant_id, "delegations", items, summary, limit, ["delegations"])

    async def agents(self, entity_id: str, tenant_id: str, limit: int = 100) -> dict:
        """Agent configurations and executions owned by this entity."""
        configs = await self._scoped_find_many(
            self._agent_configs, tenant_id=tenant_id,
            filters={"owner_entity_id": entity_id}, limit=limit,
        )
        configs = _tenant_filter(configs, tenant_id)
        owned_agent_ids = list({c.get("agent_id") or c.get("id") for c in configs if c.get("agent_id") or c.get("id")})
        all_agent_ids = list({entity_id} | set(owned_agent_ids))
        execs: list[dict] = []
        for aid in all_agent_ids:
            batch = await self._scoped_find_many(
                self._agent_execs, tenant_id=tenant_id,
                filters={"agent_id": aid}, limit=limit,
            )
            execs.extend(_tenant_filter(batch, tenant_id))
        execs = execs[:limit]
        items = [
            {
                "id": r.get("agent_id") or r.get("id"),
                "type": "agent_config",
                "displayLabel": r.get("display_name") or r.get("agent_id") or r.get("id"),
                "status": r.get("status"),
                "timestamps": {"createdAt": _ts(r, "created_at")},
                "metadata": r,
                "links": {"executions": f"/v1/profile/{entity_id}/agent-executions"},
            }
            for r in configs
        ]
        summary = {
            "agent_count": len(configs),
            "execution_count": len(execs),
        }
        return _envelope(entity_id, tenant_id, "agents", items, summary, limit, ["agent_configs", "agent_executions"])


def _drill_not_found(entity_id: str, tenant_id: str, object_type: str, object_id: str) -> dict:
    return {
        "entity_id": entity_id,
        "tenant_id": tenant_id,
        "kind": "drill",
        "object_type": object_type,
        "object_id": object_id,
        "found": False,
        "object": None,
        "related": {},
        "computed_at": utc_now().isoformat(),
    }


def _drill_belongs_to_profile(ot: str, record: dict, entity_id: str) -> bool:
    """Profile-scoped association guard for the drill endpoint.

    The drill route lives under /v1/profile/{entity_id}/drill/..., so the
    drilled object must be related to entity_id. Otherwise a caller with
    tenant-scoped read access could enumerate other entities' private
    objects (wallets, delegations, transfers, executions, ...) just by
    guessing ids. Each branch encodes the canonical relationship for that
    object type — owner_entity_id for assets, grantor/grantee for
    delegations, agent_id for agent-owned objects, from/to for transfers,
    etc.
    """
    if not record:
        return False

    if ot in ("agent", "agent_config"):
        return record.get("owner_entity_id") == entity_id or record.get("agent_id") == entity_id
    if ot == "wallet":
        return record.get("owner_entity_id") == entity_id
    if ot == "delegation":
        return entity_id in (record.get("grantor_entity_id"), record.get("grantee_entity_id"))
    if ot in ("transfer", "flow"):
        return entity_id in (record.get("from_entity_id"), record.get("to_entity_id"))
    if ot in ("entity", "human", "organization", "org"):
        return record.get("entity_id") == entity_id or record.get("id") == entity_id
    if ot in ("journey", "journey_chain", "chain"):
        return record.get("entity_id") == entity_id
    if ot in ("payment_intent", "intent"):
        return record.get("agent_id") == entity_id
    if ot == "settlement":
        return record.get("agent_id") == entity_id
    if ot in ("agent_execution", "execution"):
        return record.get("agent_id") == entity_id
    # Asset is a catalog entry (token/NFT/fiat) shared across entities; gating
    # by entity ownership would always fail. Permit it only when something in
    # the row carries the requesting entity (custom catalogs may store owner).
    if ot == "asset":
        return record.get("owner_entity_id") in (None, entity_id)
    return False


def _safe_float(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _canonical_source_class_or_none(value: Any) -> Optional[str]:
    """Normalize legacy stored source_class values at the API boundary."""
    if value in (None, ""):
        return value
    return canonical_source_class(str(value))


def _combine_rollup_status(*rollups: dict) -> str:
    """Worst-wins across NON-EMPTY section rollups (unavailable is worst).

    An empty section (no value records at all) carries no signal and is skipped,
    so e.g. an inflow-only profile is 'partial'/'complete' rather than being
    dragged to 'unavailable' by an empty outflow section.
    """
    statuses = [
        r["rollup_status"]
        for r in rollups
        if sum(b["count"] for b in r["by_native_currency"].values()) > 0
        or r["excluded_count"] > 0
    ]
    if not statuses:
        return "unavailable"
    for s in ("unavailable", "conflicted", "stale", "partial"):
        if s in statuses:
            return s
    return "complete"


def _summary_financials(inflow_rollup: dict, outflow_rollup: dict) -> dict:
    """Currency-safe financials block for /summary (transfers only)."""
    def _num(s: Optional[str]) -> Optional[float]:
        return float(s) if s is not None else None

    inflow_total = _num(inflow_rollup["native_total"])
    outflow_total = _num(outflow_rollup["native_total"])
    same_currency = (
        inflow_rollup["native_currency"] is not None
        and inflow_rollup["native_currency"] == outflow_rollup["native_currency"]
    )
    net = (
        inflow_total - outflow_total
        if same_currency and inflow_total is not None and outflow_total is not None
        else None
    )
    inflow_usd = inflow_rollup["total_usd"]
    outflow_usd = outflow_rollup["total_usd"]
    net_usd = (
        format(Decimal(inflow_usd) - Decimal(outflow_usd), "f")
        if inflow_usd is not None and outflow_usd is not None
        else None
    )
    return {
        # Deprecated single-currency raw sums (None when currencies are mixed).
        "inflow_total": inflow_total,
        "outflow_total": outflow_total,
        "net": net,
        # Canonical USD-first values (decimal strings or None; unknown != 0).
        "inflow_usd": inflow_usd,
        "outflow_usd": outflow_usd,
        "net_usd": net_usd,
        "rollup_status": _combine_rollup_status(inflow_rollup, outflow_rollup),
    }


def _instant_key(value: Any) -> datetime:
    """An event time as an aware UTC instant for ordering (equal instants in
    different offsets compare equal; unparseable values sort first)."""
    from shared.temporal.instant import ensure_aware_utc

    try:
        return ensure_aware_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)


_REWARD_STAGES = (
    ("revoked", ("revoked", "reversed", "clawback", "clawed_back", "cancelled", "canceled")),
    ("expired", ("expired",)),
    ("claimed", ("claimed", "redeemed")),
    ("granted", ("granted", "awarded", "earned", "issued", "credited")),
    ("eligible", ("eligible", "qualified")),
    ("evaluated", ("evaluated", "evaluation", "assessed")),
)


def _reward_stage(event_type: str, props: dict) -> Optional[str]:
    """The lifecycle step a reward event records, or None when it says none."""
    stated = str(props.get("lifecycle_stage") or props.get("status") or "").lower()
    for stage, words in _REWARD_STAGES:
        if stated in words or stated == stage:
            return stage
    for stage, words in _REWARD_STAGES:
        if any(w in event_type for w in words):
            return stage
    return None


_SETTLEMENT_ORDER = {"pending": 10, "submitted": 20, "failed": 30, "timeout": 30, "settled": 40, "reversed": 50}


def _resolve_settlement_lifecycle(events: list[dict]) -> dict:
    """Group settlement events by payment intent and keep each intent's furthest state.

    Retries of one payment are one operation: submitted, failed then settled
    is one settled payment, not three. Returns the representative event per
    intent, by resolved status (``settled``, ``reversed``, ``failed``,
    ``pending``), and the number of operations. An event with no intent id is
    its own operation.
    """
    best: dict[str, dict] = {}
    for i, event in enumerate(events):
        key = str(event.get("intent_id") or f"_event:{event.get('settlement_event_id') or event.get('id') or i}")
        rank = _SETTLEMENT_ORDER.get(str(event.get("status") or "").lower(), -1)
        current = best.get(key)
        current_rank = _SETTLEMENT_ORDER.get(str((current or {}).get("status") or "").lower(), -1)
        if current is None or rank > current_rank or (
            rank == current_rank and str(event.get("occurred_at") or "") > str(current.get("occurred_at") or "")
        ):
            best[key] = event
    out: dict = {"settled": [], "reversed": [], "failed": [], "pending": [], "operations": len(best)}
    for event in best.values():
        status = str(event.get("status") or "").lower()
        if status == "settled":
            out["settled"].append(event)
        elif status == "reversed":
            out["reversed"].append(event)
        elif status in ("failed", "timeout"):
            out["failed"].append(event)
        else:
            out["pending"].append(event)
    return out


def _financials_summary(
    inflow_rollup: dict,
    outflow_rollup: dict,
    settled_rollup: dict,
    *,
    transfer_count: int,
    payment_intent_count: int,
    settlement_count: int,
) -> dict:
    """Build the financials summary from currency-safe rollups.

    Legacy scalar fields (inflow_total/outflow_total/net/settled_total) are kept
    for backward compatibility but are populated ONLY when the values share a
    single native currency (unambiguous); they are None when currencies are
    mixed — a mixed-currency scalar is never produced. Canonical USD-first values
    live in the *_usd fields (decimal strings or None; unknown is never 0).
    """
    def _num(s: Optional[str]) -> Optional[float]:
        return float(s) if s is not None else None

    inflow_total = _num(inflow_rollup["native_total"])
    outflow_total = _num(outflow_rollup["native_total"])
    same_currency = (
        inflow_rollup["native_currency"] is not None
        and inflow_rollup["native_currency"] == outflow_rollup["native_currency"]
    )
    net = (
        inflow_total - outflow_total
        if same_currency and inflow_total is not None and outflow_total is not None
        else None
    )
    settled_total = _num(settled_rollup["native_total"])

    inflow_usd = inflow_rollup["total_usd"]
    outflow_usd = outflow_rollup["total_usd"]
    net_usd = (
        format(Decimal(inflow_usd) - Decimal(outflow_usd), "f")
        if inflow_usd is not None and outflow_usd is not None
        else None
    )

    merged: dict[str, dict] = {}
    for cur in set(inflow_rollup["by_native_currency"]) | set(outflow_rollup["by_native_currency"]):
        merged[cur] = {
            "inflow": inflow_rollup["by_native_currency"].get(cur, {}).get("amount"),
            "outflow": outflow_rollup["by_native_currency"].get(cur, {}).get("amount"),
        }

    return {
        # Deprecated single-currency raw sums (None when currencies are mixed).
        "inflow_total": inflow_total,
        "outflow_total": outflow_total,
        "net": net,
        "settled_total": settled_total,
        # Canonical USD-first values (decimal strings or None; unknown != 0).
        "inflow_usd": inflow_usd,
        "outflow_usd": outflow_usd,
        "net_usd": net_usd,
        "settled_usd": settled_rollup["total_usd"],
        "rollup_status": _combine_rollup_status(inflow_rollup, outflow_rollup),
        "by_native_currency": merged,
        "unpriced_count": (
            inflow_rollup["unpriced_count"]
            + outflow_rollup["unpriced_count"]
            + settled_rollup["unpriced_count"]
        ),
        "stale_count": 0,
        "excluded_count": (
            inflow_rollup["excluded_count"]
            + outflow_rollup["excluded_count"]
            + settled_rollup["excluded_count"]
        ),
        "transfer_count": transfer_count,
        "payment_intent_count": payment_intent_count,
        "settlement_count": settlement_count,
        "valuation": {
            "inflow": inflow_rollup,
            "outflow": outflow_rollup,
            "settled": settled_rollup,
        },
    }


def _drill_ref(row: dict, type_label: str, id_key: str) -> dict:
    return {
        "id": row.get(id_key) or row.get("id"),
        "type": type_label,
        "displayLabel": row.get("display_name") or row.get(id_key) or row.get("id"),
        "timestamps": {"createdAt": _ts(row, "created_at", "occurred_at", "started_at")},
    }


def _normalize_entity(record: Optional[dict], entity_id: str, tenant_id: str) -> dict:
    if not record:
        return {
            "id": entity_id,
            "type": "unknown",
            "displayLabel": entity_id,
            "tenant_id": tenant_id,
            "known": False,
        }
    return {
        "id": record.get("entity_id") or entity_id,
        "type": record.get("entity_type") or "unknown",
        "displayLabel": record.get("display_name") or record.get("entity_id") or entity_id,
        "tenant_id": record.get("tenant_id") or tenant_id,
        "parentEntityId": record.get("parent_entity_id"),
        "metadata": record.get("metadata") or {},
        "timestamps": {
            "createdAt": record.get("created_at"),
            "updatedAt": record.get("updated_at"),
        },
        "known": True,
    }
