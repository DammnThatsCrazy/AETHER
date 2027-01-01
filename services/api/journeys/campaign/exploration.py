"""
Campaign Population Explorer — canonical service for Campaign 360 drill-down.

Powers all campaign exploration surfaces (tenant and Kyber operator).
Attribution is always delegated to the canonical measurement repos — this
service never calculates attribution independently.

The population counts subjects. Conversions count distinct credited events.
Credit conservation is evaluated per active run across all campaigns.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

from shared.common.common import BadRequestError
from shared.logger.logger import get_logger
from journeys.measurement.repositories.journey_repo import CAMPAIGN_ORDER
from journeys.measurement.repositories.report_snapshot import ReportSnapshot, campaign_snapshot
from journeys.measurement.row_values import next_page_cursor, page_cursor
from shared.measurement.context import MeasurementContext
from shared.graph.graph import VertexType

logger = get_logger("aether.campaign.exploration")

# Graph query safety limits (hard-enforced, never overridden per caller)
_MAX_DEPTH = 3
_MAX_NODES = 500
_MAX_EDGES = 1500
_GRAPH_TIMEOUT_S = 10.0

# Touchpoint types that are passive (impression-class) — excluded from 'engaged' count
_PASSIVE_TOUCHPOINT_TYPES = frozenset({
    "impression", "viewable_impression", "ad_exposure",
    "email_delivery", "push_presentation",
})


class CampaignPopulationExplorer:
    """Single canonical service for campaign 360 exploration.

    All repo references are injected — callers (routes.py) own instantiation.
    """

    def __init__(
        self,
        touchpoint_repo,
        conversion_repo,
        run_repo,
        journey_repo,
        spend_repo,
    ):
        self._tp = touchpoint_repo
        self._cv = conversion_repo
        self._ar = run_repo
        self._jn = journey_repo
        self._sp = spend_repo

    # ── Overview ─────────────────────────────────────────────────────────────

    async def get_overview(
        self,
        tenant_id: str,
        campaign_id: str,
        campaign: Optional[dict[str, Any]] = None,
        *,
        time_range: Optional[dict[str, str]] = None,
        attribution_model: str = "last_touch",
        attribution_run_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Reconciled campaign overview from spend + touchpoints + conversions + credits."""
        campaign = campaign or {}
        after, before = campaign_window(time_range)

        async with campaign_snapshot() as snapshot:
            spend_summary = await self._get_spend_summary(tenant_id, campaign_id, after, before, snapshot=snapshot)
            pop_summary = await self._tp.population_summary(
                tenant_id, campaign_id,
                snapshot=snapshot,
                after_occurred=after,
                before_occurred=before,
            )
            from journeys.measurement.repositories.conversion_repo import campaign_conversion_totals

            # The same reporting window as spend and touches: one filter governs
            # the whole page. A failed credit read is unavailable, never zero.
            try:
                credit_summary = await self._ar.campaign_credit_summary(
                    tenant_id, campaign_id,
                    snapshot=snapshot,
                    model_type=attribution_model,
                    attribution_run_id=attribution_run_id,
                    start_date=after,
                    end_date=before,
                )
                if attribution_run_id and not credit_summary["credits"]:
                    credit_state = "no_matching_run"
                    conv_summary = {}
                else:
                    conv_summary = campaign_conversion_totals(credit_summary)
                    credit_state = "available"
            except Exception as exc:  # noqa: BLE001 - source failure is a typed state
                logger.warning("Credit summary unavailable for campaign=%s: %s", campaign_id, exc)
                credit_summary = {}
                conv_summary = {}
                credit_state = "unavailable"

            try:
                from journeys.measurement.web3_campaign import campaign_wallets

                web3 = await campaign_wallets(
                    tenant_id, campaign_id, after, before, snapshot,
                    spend_summary.get("priced_subtotal_usd") if spend_summary.get("spend_state") == "available" else None,
                    attribution_model, attribution_run_id,
                )
            except Exception as exc:
                logger.warning("Campaign wallet report unavailable: %s", type(exc).__name__)
                web3 = {"state": "unavailable"}

        observed = pop_summary.get("observed", 0)
        resolved = pop_summary.get("resolved", 0)
        engaged = pop_summary.get("engaged", 0)
        converted = conv_summary.get("converted_count")
        attributed = conv_summary.get("attributed_count")
        reconciliation_inconsistent = resolved > observed or engaged > resolved
        resolved = min(resolved, observed)
        engaged = min(engaged, resolved)
        gross_rev = conv_summary.get("attributed_gross_revenue")
        net_rev = conv_summary.get("attributed_net_revenue")
        context = campaign_context(
            tenant_id, campaign_id, attribution_model, after, before,
            (time_range or {}).get("tz") or "UTC", attribution_run_id, credit_summary,
        )
        raw_spend = spend_summary.get("total_spend_usd")
        spend_usd = float(raw_spend) if raw_spend is not None else None
        roas = gross_rev / spend_usd if spend_usd and gross_rev is not None else None

        impressions = spend_summary.get("total_impressions")
        clicks = spend_summary.get("total_clicks")
        cpm = (spend_usd * 1000 / impressions) if impressions and spend_usd is not None else None
        cpc = (spend_usd / clicks) if clicks and spend_usd is not None else None
        ctr = (clicks / impressions) if impressions and clicks is not None else None

        resolution_rate = (resolved / observed) if observed > 0 else None
        credits_read = credit_state == "available"
        credit_count = credit_summary.get("credit_count") if credits_read else None
        frac_conversions = (
            float(credit_summary.get("total_attributed_conversions") or 0) if credits_read else None
        )

        # projection_lag_hours: now(UTC) minus the newest parseable occurred_at
        # across the campaign's touchpoints (the watermark fetched above).
        # Zero touchpoints or no parseable occurred_at -> null, never a
        # fabricated 0 — an absent watermark is not the same as a fresh one.
        # Clamped to >= 0 to absorb clock skew (a touchpoint whose occurred_at
        # lands fractionally after this request's "now").
        newest_occurred = pop_summary.get("latest_occurred_at")
        if newest_occurred is not None:
            lag_hours = (datetime.now(timezone.utc) - newest_occurred).total_seconds() / 3600.0
            projection_lag_hours = max(0.0, lag_hours)
        else:
            projection_lag_hours = None

        # completeness_pct: observed distinct entities (population_summary,
        # above) against the campaign's platform-reported reach —
        # SpendRecord.reach, the connector's own distinct-audience total and
        # the only tenant-scoped, source-reported "expected entities" figure
        # this service can read for a campaign. impressions/clicks are raw
        # event counts, not distinct-entity counts, so pairing either of them
        # with `observed` would compare unlike units — deliberately avoided
        # rather than fabricating a mismatched denominator. Both sides here
        # are distinct-entity counts, so the ratio is a genuine capture-
        # completeness signal. Clamped at 100 because our identity resolution
        # can legitimately surface more distinct ids than the platform's own
        # (differently deduped) reach estimate. No connector reported a
        # nonzero reach for this campaign/window -> null, never a fabricated
        # denominator.
        expected_reach = int(spend_summary.get("total_reach", 0) or 0)
        completeness_pct = (
            min(100.0, (observed / expected_reach) * 100.0)
            if expected_reach > 0
            else None
        )

        return {
            "campaign_id": campaign_id,
            "campaign_name": campaign.get("name", ""),
            "status": campaign.get("status", ""),
            "channel": campaign.get("channel", ""),
            "period": time_range or {},
            "web3": web3,
            "spend_usd": spend_usd,
            "spend_state": spend_summary.get("spend_state", "available"),
            "unconverted_spend_records": spend_summary.get("unconverted_spend_records"),
            "impressions": impressions,
            "clicks": clicks,
            "cpm": cpm,
            "cpc": cpc,
            "ctr": ctr,
            "observed_count": observed,
            "resolved_count": resolved,
            "engaged_count": engaged,
            "converted_count": converted,
            "attributed_count": attributed,
            "conversion_count": converted,
            "fractional_attributed_conversions": frac_conversions,
            "gross_attributed_revenue": gross_rev,
            "net_attributed_revenue": net_rev,
            "roas": roas,
            "identity_resolution_rate": resolution_rate,
            "attribution_model": attribution_model,
            "attribution_run_id": attribution_run_id,
            "credit_state": credit_state,
            "credit_count": credit_count,
            "weight_reconciliation": credit_summary.get("weight_reconciliation"),
            "measurement_context": {**context.model_dump(), "hash": context.context_hash()},
            "dimension_rollups": credit_summary.get("dimension_rollups"),
            "unconverted_credit_count": credit_summary.get("unconverted_credit_count"),
            "revenue_complete": gross_rev is not None and net_rev is not None,
            "total_credit_weight": frac_conversions,
            "touchpoint_count": pop_summary.get("touchpoint_count"),
            "data_quality": {
                "read_consistency": "repeatable_read" if snapshot is not None else "local",
                "connector_freshness": "unknown",
                "attribution_run_freshness": (
                    "unavailable" if not credits_read
                    else "fresh" if credit_summary.get("credits") else "missing"
                ),
                "projection_lag_hours": projection_lag_hours,
                # Honest state: "inconsistent" when the clamp above detected an
                # invariant breach, otherwise "unknown" — this overview does not
                # reconcile against provider truth, so it must never claim "ok".
                "reconciliation_status": "inconsistent" if reconciliation_inconsistent else "unknown",
                "completeness_pct": completeness_pct,
            },
        }

    # ── Population ────────────────────────────────────────────────────────────

    async def get_population(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        population: str = "observed",
        population_type: Optional[str] = None,
        attribution_model: Optional[str] = None,
        attribution_run_id: Optional[str] = None,
        time_range: Optional[dict[str, str]] = None,
        channel: Optional[str] = None,
        cluster_id: Optional[str] = None,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        """Paginated entity population for a campaign, filtered by funnel stage."""
        population = population_type or population
        after, before = campaign_window(time_range)

        if population in ("observed", "resolved", "engaged"):
            rows = await self._tp.list_by_campaign(
                tenant_id, campaign_id,
                after_occurred=after,
                before_occurred=before,
                channel=channel,
                limit=limit,
                cursor=cursor,
            )
            next_cursor = next_page_cursor(rows, limit, "occurred_at", "touchpoint_id")
            items = _touchpoints_to_population_rows(rows, population)
        elif population == "converted":
            rows = await self._cv.list_by_campaign(
                tenant_id, campaign_id,
                cluster_id=cluster_id,
                after_occurred=after,
                before_occurred=before,
                model_type=attribution_model, attribution_run_id=attribution_run_id, channel=channel,
                include_unattributed=not (attribution_model or attribution_run_id),
                limit=limit,
                cursor=cursor,
            )
            next_cursor = next_page_cursor(rows, limit, "occurred_at", "conversion_id")
            items = _conversions_to_population_rows(rows)
        else:
            # attributed / incremental — from attribution credits
            credit_summary = await self._ar.campaign_credit_summary(
                tenant_id, campaign_id,
                cluster_id=cluster_id,
                start_date=after, end_date=before,
                model_type=attribution_model, attribution_run_id=attribution_run_id, channel=channel,
            )
            credits = credit_summary.get("credits", [])
            start = _credit_offset(cursor)
            next_cursor = str(start + limit) if len(credits) > start + limit else None
            items = _credits_to_population_rows(credits[start:start + limit])

        return {
            "campaign_id": campaign_id,
            "population": population,
            "items": items,
            "pagination": {
                "limit": limit,
                "next_cursor": next_cursor,
                "has_more": next_cursor is not None,
                "total_count": None,
            },
        }

    # ── Entities ──────────────────────────────────────────────────────────────

    async def get_entities(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        entity_types: Optional[list[str]] = None,
        time_range: Optional[dict[str, str]] = None,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        after, before = campaign_window(time_range)

        rows = await self._tp.list_by_campaign(
            tenant_id, campaign_id,
            after_occurred=after,
            before_occurred=before,
            limit=limit * 5,  # over-fetch to de-dup by entity
            cursor=cursor,
        )

        # Deduplicate by canonical entity id
        seen: dict[str, dict[str, Any]] = {}
        next_cursor = next_page_cursor(rows, limit * 5, "occurred_at", "touchpoint_id")
        for position, row in enumerate(rows):
            eid = row.get("profile_id") or row.get("cluster_id") or row.get("anonymous_id")
            if not eid:
                continue
            etype = _infer_entity_type(row)
            if entity_types and etype not in entity_types:
                continue
            if eid not in seen and len(seen) == limit:
                # The page is full: the next one starts at this touchpoint.
                next_cursor = page_cursor(rows[position - 1], "occurred_at", "touchpoint_id")
                break
            if eid not in seen:
                seen[eid] = {
                    "canonical_id": eid,
                    "entity_type": etype,
                    "cluster_id": row.get("cluster_id"),
                    "display_name": None,
                    "touchpoint_count": 0,
                    "conversion_count": 0,
                    "attributed_revenue": 0.0,
                    "last_activity_at": row.get("occurred_at"),
                }
            seen[eid]["touchpoint_count"] += 1
            if row.get("is_conversion"):
                seen[eid]["conversion_count"] += 1
            seen[eid]["last_activity_at"] = max(
                seen[eid]["last_activity_at"] or "",
                row.get("occurred_at") or "",
            ) or None

        items = list(seen.values())
        return {
            "campaign_id": campaign_id,
            "items": items,
            "pagination": {"limit": limit, "next_cursor": next_cursor, "has_more": next_cursor is not None},
        }

    # ── Clusters ──────────────────────────────────────────────────────────────

    async def get_clusters(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        time_range: Optional[dict[str, str]] = None,
        attribution_run_id: Optional[str] = None,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        rollup = await self._ar.campaign_cluster_rollup(
            tenant_id, campaign_id,
            attribution_run_id=attribution_run_id,
        )

        # Apply cursor (cluster_id keyset)
        if cursor:
            rollup = [r for r in rollup if (r.get("cluster_id") or "") > cursor]

        items = rollup[:limit]
        items_out = []
        for r in items:
            items_out.append({
                "cluster_id": r.get("cluster_id"),
                "member_count": 0,
                "entity_type_counts": {},
                "touchpoint_count": 0,
                "conversion_count": int(r.get("conversion_count", 0)),
                "attributed_gross_revenue": float(r.get("attributed_gross_revenue", 0)),
                "attributed_net_revenue": float(r.get("attributed_net_revenue", 0)),
                "top_channels": [],
                "identity_confidence": None,
            })

        next_cursor = items[-1].get("cluster_id") if len(items) == limit else None
        return {
            "campaign_id": campaign_id,
            "items": items_out,
            "pagination": {"limit": limit, "next_cursor": next_cursor, "has_more": next_cursor is not None},
        }

    # ── Journeys ──────────────────────────────────────────────────────────────

    async def get_journeys(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        time_range: Optional[dict[str, str]] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        after, before = campaign_window(time_range)

        journeys = await self._jn.list_by_campaign(
            tenant_id, campaign_id,
            after_started=after,
            before_started=before,
            limit=limit,
            cursor=cursor,
        )

        items = []
        for j in journeys:
            items.append({
                "journey_id": j.get("journey_id"),
                "profile_id": j.get("profile_id"),
                "cluster_id": j.get("cluster_id"),
                "stage_count": len(j.get("touchpoint_ids") or []),
                "campaign_touchpoint_count": 0,
                "converted": j.get("journey_state") == "converted",
                "gross_revenue": 0.0,
                "started_at": j.get("started_at"),
                "completed_at": j.get("ended_at"),
            })

        next_cursor = next_page_cursor(journeys, limit, CAMPAIGN_ORDER, "journey_version_id")
        return {
            "campaign_id": campaign_id,
            "items": items,
            "pagination": {"limit": limit, "next_cursor": next_cursor, "has_more": next_cursor is not None},
        }

    # ── Graph ─────────────────────────────────────────────────────────────────

    async def get_graph_anchor(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Build a bounded campaign-centered graph query.

        Enforces hard limits: depth ≤ 3, nodes ≤ 500, edges ≤ 1500, timeout 10s.
        Uses VertexType.CAMPAIGN as the primary anchor node.
        Returns the graph plus truncation status and continuation_token.
        """
        depth = int(request.get("depth", 2))
        max_nodes = int(request.get("max_nodes", 200))
        max_edges = int(request.get("max_edges", 600))

        if depth > _MAX_DEPTH:
            raise ValueError(f"depth {depth} exceeds maximum allowed depth of {_MAX_DEPTH}")
        if max_nodes > _MAX_NODES:
            raise ValueError(f"max_nodes {max_nodes} exceeds limit of {_MAX_NODES}")
        if max_edges > _MAX_EDGES:
            raise ValueError(f"max_edges {max_edges} exceeds limit of {_MAX_EDGES}")

        population = request.get("population", "observed")
        filters = request.get("filters") or {}
        # Campaign-to-entity observation edges are structural: they carry no
        # H2H/H2A/A2A/A2H evidence. A request scoped to interaction layers
        # therefore receives none of them (the bounded multi-layer reader
        # replaces this view).
        layer_scoped = bool(request.get("relationship_layers") or filters.get("relationship_layers"))

        start_time = time.time()

        # Build the campaign anchor node
        anchor_node = {
            "id": campaign_id,
            "type": VertexType.CAMPAIGN,
            "label": f"Campaign:{campaign_id[:8]}",
            "properties": {"tenant_id": tenant_id, "population": population},
        }

        nodes = [anchor_node]
        edges: list[dict[str, Any]] = []
        truncated = False
        truncation_reason = None

        # Fetch connected entities from touchpoint data (depth=1 neighbors)
        try:
            tp_rows = await self._tp.list_by_campaign(
                tenant_id, campaign_id,
                limit=max_nodes - 1,
            )
            seen_ids: set[str] = set()
            for tp in tp_rows:
                if time.time() - start_time > _GRAPH_TIMEOUT_S:
                    truncated = True
                    truncation_reason = "timeout"
                    break
                if len(nodes) >= max_nodes:
                    truncated = True
                    truncation_reason = "max_nodes"
                    break

                eid = tp.get("profile_id") or tp.get("cluster_id") or tp.get("anonymous_id")
                if not eid or eid in seen_ids:
                    continue

                entity_types_filter = filters.get("entity_types")
                node_type = _infer_vertex_type(tp)
                if entity_types_filter and node_type not in entity_types_filter:
                    continue

                seen_ids.add(eid)
                nodes.append({
                    "id": eid,
                    "type": node_type,
                    "label": f"{node_type}:{eid[:8]}",
                    "properties": {
                        "channel": tp.get("channel"),
                        "touchpoint_type": tp.get("touchpoint_type"),
                    },
                })
                if layer_scoped:
                    continue
                if len(edges) < max_edges:
                    edges.append({
                        "id": f"{campaign_id}:{eid}",
                        "source": campaign_id,
                        "target": eid,
                        "type": "CAMPAIGN_OBSERVED_ENTITY",
                        "layer": None,
                        "structural": True,
                    })
                else:
                    truncated = True
                    truncation_reason = truncation_reason or "max_edges"
        except Exception as exc:
            logger.warning("Graph anchor query error: %s", exc)
            truncated = True
            truncation_reason = f"error: {exc}"

        elapsed_ms = (time.time() - start_time) * 1000

        return {
            "campaign_id": campaign_id,
            "nodes": nodes,
            "edges": edges,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "truncated": truncated,
            "truncation_reason": truncation_reason,
            "continuation_token": None,
            "depth_reached": 1 if len(nodes) > 1 else 0,
            "query_budget": {
                "max_nodes": max_nodes,
                "max_edges": max_edges,
                "max_depth": depth,
                "elapsed_ms": round(elapsed_ms, 1),
            },
        }

    # ── Internal helpers ──────────────────────────────────────────────────────

    async def _get_spend_summary(
        self,
        tenant_id: str,
        campaign_id: str,
        after: Optional[datetime],
        before: Optional[datetime],
        *,
        snapshot: ReportSnapshot | None = None,
    ) -> dict[str, Any]:
        try:
            records = await self._sp.list_by_campaign(
                tenant_id, campaign_id,
                snapshot=snapshot,
                period_start=after,
                period_end=before,
                limit=1001,
            )
            if len(records) > 1000:
                raise ValueError("spend_read_truncated")
            from journeys.measurement.repositories.spend_repo import normalized_spend_amount
            from shared.temporal.instant import coerce_utc_lenient

            # A daily total straddling a boundary cannot be safely prorated.
            # Withhold all affected KPIs instead of charging the entire day.
            if after or before:
                for row in records:
                    start = coerce_utc_lenient(row.get("period_start"))
                    end = coerce_utc_lenient(row.get("period_end"))
                    if (start is None or end is None or end < start
                            or (after and start < after) or (before and end > before)):
                        raise ValueError("spend_period_outside_window")

            # Normalized currency only: an unpriced foreign row is counted as
            # unconverted, never summed at a fabricated parity.
            normalized = [normalized_spend_amount(r) if r.get("normalized_currency") == "USD" else None
                          for r in records]
            total_spend = float(sum(a for a in normalized if a is not None))
            unconverted = sum(a is None for a in normalized)
            total_impressions = sum(int(r.get("impressions") or 0) for r in records)
            total_clicks = sum(int(r.get("clicks") or 0) for r in records)
            # Reach is the connector's own distinct-audience estimate for the
            # campaign (SpendRecord.reach) — used as the completeness_pct
            # denominator in get_overview(). Summed here alongside the other
            # spend-record aggregates rather than queried separately.
            total_reach = sum(int(r.get("reach") or 0) for r in records)
            converted = sum(1 for a in normalized if a is not None)
            # Every spend row unconverted: the normalized total is unknown, not 0.
            all_unconverted = bool(unconverted) and converted == 0
            return {
                "total_spend_usd": None if unconverted else total_spend,
                "priced_subtotal_usd": total_spend if converted else None,
                "unconverted_spend_records": unconverted,
                "spend_state": ("unavailable" if all_unconverted
                                else "partial" if unconverted else "available"),
                "total_impressions": total_impressions,
                "total_clicks": total_clicks,
                "total_reach": total_reach,
                "touchpoint_count": 0,
            }
        except Exception as exc:
            logger.warning("Spend summary unavailable for campaign=%s: %s", campaign_id, exc)
            return {
                # Unreadable spend is unknown, not zero.
                "total_spend_usd": None,
                "unconverted_spend_records": None,
                "spend_state": "unavailable",
                "total_impressions": None,
                "total_clicks": None,
                "total_reach": 0,
                "touchpoint_count": 0,
            }


# ── Module-level helpers ──────────────────────────────────────────────────────

def campaign_context(
    tenant_id: str, campaign_id: str, model: str,
    start: datetime | None, end: datetime | None, zone: str,
    requested_run: str | None, summary: dict[str, Any],
) -> MeasurementContext:
    """Keep requested filters separate from the runs that actually contributed."""
    ids = {str(c["attribution_run_id"]) for c in summary.get("credits", []) if c.get("attribution_run_id")}
    return MeasurementContext(
        tenant_id=tenant_id, campaign_id=campaign_id, attribution_model=model,
        window_start=start.isoformat() if start else "", window_end=end.isoformat() if end else "",
        timezone=zone, requested_run_id=requested_run, attribution_run_ids=tuple(sorted(ids)),
    )


def campaign_window(time_range: Optional[dict[str, str]]) -> tuple[Optional[datetime], Optional[datetime]]:
    """A single UTC interval for every reader. Reject invalid or reversed windows."""
    from journeys.campaign.attribution_reader import attribution_boundary
    from shared.common.common import BadRequestError
    from shared.temporal.windows import resolve_filter_bound
    from shared.temporal.zones import require_valid_zone

    scope = time_range or {}

    def edge(key: str, end: bool) -> Optional[datetime]:
        value = scope.get(key)
        if value and len(value) == 10:
            return resolve_filter_bound(value, zone_id=scope.get("tz") or "UTC", end=end)
        return attribution_boundary(value, exclusive_end=end)

    try:
        require_valid_zone(scope.get("tz") or "UTC")
        start, end = edge("start", False), edge("end", True)
        if start and end and start >= end:
            raise ValueError("end must follow start")
        return start, end
    except (TypeError, ValueError, OverflowError) as exc:
        raise BadRequestError("Invalid campaign reporting window") from exc


def _infer_entity_type(row: dict[str, Any]) -> str:
    if row.get("profile_id"):
        return "profile"
    if row.get("cluster_id"):
        return "cluster"
    if row.get("account_id"):
        return "account"
    if row.get("organization_id"):
        return "organization"
    return "anonymous"


def _infer_vertex_type(row: dict[str, Any]) -> str:
    if row.get("profile_id"):
        return VertexType.USER
    if row.get("cluster_id"):
        return VertexType.IDENTITY_CLUSTER
    if row.get("account_id"):
        return VertexType.ORGANIZATION
    return VertexType.USER


def _credit_offset(cursor: Optional[str]) -> int:
    """Credits come from one summary read, so their cursor is how many were shown."""
    if not cursor:
        return 0
    if not cursor.isdecimal():
        raise BadRequestError("the page cursor cannot be read")
    return int(cursor)


def _touchpoints_to_population_rows(
    rows: list[dict[str, Any]],
    population: str,
) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for row in rows:
        eid = row.get("profile_id") or row.get("cluster_id") or row.get("anonymous_id")
        if not eid:
            continue
        resolved = bool(row.get("profile_id") or row.get("cluster_id"))
        tp_type = row.get("touchpoint_type", "")
        engaged = resolved and tp_type not in _PASSIVE_TOUCHPOINT_TYPES

        if population == "resolved" and not resolved:
            continue
        if population == "engaged" and not engaged:
            continue

        if eid not in seen:
            seen[eid] = {
                "entity_id": eid,
                "entity_type": _infer_entity_type(row),
                "cluster_id": row.get("cluster_id"),
                "touchpoint_count": 0,
                "conversion_count": 0,
                "attributed_revenue": 0.0,
                "attribution_credit": 0.0,
                "identity_confidence": row.get("identity_confidence"),
                "last_activity_at": row.get("occurred_at"),
                "channels": [],
            }
        entry = seen[eid]
        entry["touchpoint_count"] += 1
        ch = row.get("channel")
        if ch and ch not in entry["channels"]:
            entry["channels"].append(ch)
        if row.get("occurred_at"):
            entry["last_activity_at"] = max(entry["last_activity_at"] or "", row["occurred_at"])

    return list(seen.values())


def _conversions_to_population_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        eid = row.get("profile_id") or row.get("cluster_id") or row.get("account_id")
        if not eid:
            continue
        out.append({
            "entity_id": eid,
            "entity_type": "profile" if row.get("profile_id") else "cluster",
            "cluster_id": row.get("cluster_id"),
            "touchpoint_count": 0,
            "conversion_count": 1,
            "attributed_revenue": None,
            "attribution_credit": None,
            "identity_confidence": None,
            "last_activity_at": row.get("occurred_at"),
            "channels": [],
        })
    return out


def _credits_to_population_rows(credits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for c in credits:
        eid = c.get("cluster_id") or c.get("touchpoint_id") or c.get("credit_id", "")
        if eid not in seen:
            seen[eid] = {
                "entity_id": eid,
                "entity_type": "cluster" if c.get("cluster_id") else "anonymous",
                "cluster_id": c.get("cluster_id"),
                "touchpoint_count": 1,
                "conversion_count": c.get("attributed_conversion_count"),
                "attributed_revenue": c.get("attributed_gross_revenue") if c.get("normalized_currency") == "USD" else None,
                "attribution_credit": c.get("credit_weight"),
                "identity_confidence": c.get("identity_confidence"),
                "last_activity_at": None,
                "channels": [c["channel"]] if c.get("channel") else [],
            }
    return list(seen.values())
