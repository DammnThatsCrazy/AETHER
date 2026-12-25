"""One reader for attributed conversions: Campaign 360, the graph, the API, MCP and the CLI.

Every surface that explains a conversion or totals a campaign reads through
here, so they cannot disagree.

* ``explain_conversion``: the conversion's active run, every credit on it (this
  campaign's and the others'), its money, and the agent proof.
* ``list_conversions``: conversions with an active credit for the campaign,
  ordered by ``(occurred_at, conversion_id)``, with a cursor bound to the
  filters and the data snapshot.
* ``coverage``: spend coverage and ROAS computed by Campaign 360's own rules
  (one projection run), plus counts of conversions, credits and proof states.

Reading never starts an attribution run. A failed read is ``unavailable``,
never zero; a model with no active run is ``no_run_for_model``. Money is a
decimal string with its currency.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional

from journeys.campaign import attribution_cursor as cursors
from journeys.campaign.campaign360_provider import (
    Campaign360Provider,
    _conversion_monetary_state,
    _currency_code,
    _finite_decimal,
    _parse_temporal_value,
)
from shared.temporal.instant import assume_utc

Window = Optional[tuple[Optional[datetime], Optional[datetime]]]

MAX_LIST_LIMIT = 200
PROOF_CONCURRENCY = 16
MAX_PROOF_SAMPLE = 200
_WEIGHT = Decimal("0.000001")
_TOLERANCE = Decimal("0.001")


class AttributionNotFound(LookupError):
    """The conversion has no active credit for this campaign in this tenant."""

    code = "not_attributed_to_campaign"


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return assume_utc(value).isoformat()
    return str(value)


def attribution_boundary(value: Optional[str], *, exclusive_end: bool) -> Optional[datetime]:
    """Parse a window edge the same way on every surface.

    A calendar date as the end includes that whole day (the boundary becomes
    the next midnight, exclusive); a timestamp without an offset is UTC.
    Raises ``ValueError`` for anything unparseable.
    """
    if not value:
        return None
    text = str(value)
    parsed = assume_utc(datetime.fromisoformat(text.replace("Z", "+00:00"))).astimezone(timezone.utc)
    if exclusive_end and len(text) == 10:
        parsed += timedelta(days=1)
    return parsed


def _normalized(conversion: Mapping[str, Any], field: str, currency: Optional[str]) -> Optional[str]:
    if currency is None:
        return None
    from journeys.measurement.repositories.conversion_repo import normalized_money

    amount = normalized_money(dict(conversion), field)
    native = _finite_decimal(conversion.get(field))
    if amount is None or native is None:
        return None
    # Keep the stored amount's precision (100.00 * 1.2 is 120.00, not 120.000).
    exponent = native.as_tuple().exponent
    return _money(amount.quantize(Decimal(1).scaleb(exponent)) if isinstance(exponent, int) else amount)


def _instant(value: Any) -> Optional[str]:
    """One printed form for every timestamp a surface shows: UTC with ``Z``."""
    when = _parse_temporal_value(value)
    return when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if when else None


def _money(value: Any) -> Optional[str]:
    amount = _finite_decimal(value)
    return None if amount is None else format(amount, "f")


def _weight(value: Any) -> Decimal:
    return _finite_decimal(value) or Decimal("0")


def _fmt_weight(value: Decimal) -> str:
    return format(value.quantize(_WEIGHT), "f")


def _window_filters(window: Window) -> tuple[Optional[datetime], Optional[datetime]]:
    if not window:
        return None, None
    start, end = window
    return (assume_utc(start) if start else None, assume_utc(end) if end else None)


def _occurred(row: Mapping[str, Any]) -> str:
    when = _parse_temporal_value(row.get("conversion_occurred_at") or row.get("occurred_at"))
    return when.isoformat() if when else ""


class AttributionReader:
    def __init__(
        self,
        *,
        run_repo: Any = None,
        conversion_repo: Any = None,
        campaign360_source: Any = None,
        proof: Any = None,
        graph_client: Any = None,
        touchpoint_repo: Any = None,
        clock: Any = None,
    ) -> None:
        if run_repo is None:
            from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

            run_repo = AttributionRunRepository()
        if conversion_repo is None:
            from journeys.measurement.repositories.conversion_repo import ConversionRepository

            conversion_repo = ConversionRepository()
        self._runs = run_repo
        self._conversions = conversion_repo
        self._source = campaign360_source
        self._proof = proof
        self._graph = graph_client
        self._touchpoints = touchpoint_repo
        if clock is None:
            from shared.temporal.clock import SystemClock

            clock = SystemClock()
        self._clock = clock

    # ── graph ────────────────────────────────────────────────────────────

    async def campaign_graph(
        self, tenant_id: str, campaign_id: str, request: Mapping[str, Any], *, rights: Iterable[str]
    ) -> dict[str, Any]:
        from journeys.campaign.attribution_graph import build_graph

        return await build_graph(self, self._graph, tenant_id, campaign_id, request,
                                 rights=tuple(rights), now=self._clock.now())

    # ── explain ──────────────────────────────────────────────────────────

    async def _run_and_credits(self, tenant_id: str, conversion_id: str) -> tuple[Any, list[dict[str, Any]]]:
        """The active run and its credits, read as one consistent pair.

        A rerun can become active between the two reads; credits from another
        run are never shown under this run's model, so the pair is re-read.
        """
        for _ in range(3):
            run = await self._runs.get_active_run(tenant_id, conversion_id)
            credits = await self._runs.list_credits_for_conversion(tenant_id, conversion_id, active_only=True)
            if run is None:
                return None, credits or []
            run_id = str(run.get("attribution_run_id"))
            if all(str(c.get("attribution_run_id", run_id)) == run_id for c in credits or []):
                return run, credits or []
        raise RuntimeError("the active attribution run kept changing")

    async def _touchpoint_times(self, tenant_id: str, credits: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        """``occurred_at`` per credited touchpoint, from the touchpoint ledger."""
        if self._touchpoints is None:
            return {}
        wanted = sorted({str(c["touchpoint_id"]) for c in credits
                         if c.get("touchpoint_id") and not c.get("touchpoint_occurred_at")})
        rows = await asyncio.gather(*(self._touchpoints.get(tenant_id, tp) for tp in wanted))
        return {tp: row.get("occurred_at") for tp, row in zip(wanted, rows)
                if row and str(row.get("tenant_id", tenant_id)) == tenant_id}

    async def explain_conversion(
        self, tenant_id: str, campaign_id: str, conversion_id: str, *, model: Optional[str] = None
    ) -> dict[str, Any]:
        try:
            run, credits = await self._run_and_credits(tenant_id, conversion_id)
            conversion = await self._conversions.get(tenant_id, conversion_id)
            touch_times = await self._touchpoint_times(tenant_id, credits)
        except Exception:  # noqa: BLE001 - a failed read is unavailable, never empty
            return self._withheld(conversion_id, "attribution_read_failed")
        credits = [c for c in credits or [] if str(c.get("tenant_id", tenant_id)) == tenant_id]
        if (
            run is None
            or (conversion is not None and str(conversion.get("tenant_id", tenant_id)) != tenant_id)
            or not any(str(c.get("campaign_id")) == str(campaign_id) for c in credits)
        ):
            raise AttributionNotFound(conversion_id)
        if conversion is None:
            # Its credits are still counted, so it existed: a missing row, not an unknown conversion.
            return self._withheld(conversion_id, "conversion_row_missing", run=run)
        if model and run.get("model_type") != model:
            return self._withheld(conversion_id, "no_run_for_model", run=run)
        if run.get("status") not in (None, "complete"):
            return self._withheld(conversion_id, "run_incomplete", run=run)

        monetary_state = _conversion_monetary_state(conversion)
        currency = _currency_code(conversion.get("normalized_currency")) if monetary_state == "normalized" else None
        rows = sorted(credits, key=lambda c: (-_weight(c.get("credit_weight")), str(c.get("credit_id"))))
        items = [{
            "credit_id": str(c.get("credit_id")),
            "campaign_id": _text(c.get("campaign_id")),
            "channel": c.get("channel"),
            "touchpoint_id": _text(c.get("touchpoint_id")),
            "touchpoint_at": _instant(c.get("touchpoint_occurred_at") or touch_times.get(str(c.get("touchpoint_id")))),
            "weight": _fmt_weight(_weight(c.get("credit_weight"))),
            "gross": _money(c.get("attributed_gross_revenue")) if currency else None,
            "net": _money(c.get("attributed_net_revenue")) if currency else None,
            "currency": currency,
            "this_campaign": str(c.get("campaign_id")) == str(campaign_id),
        } for c in rows]

        total = sum((_weight(c.get("credit_weight")) for c in rows), Decimal("0"))
        gaps: list[dict[str, str]] = []
        if total > 1 + _TOLERANCE:
            gaps.append({"code": "weights_exceed_one", "detail": "credit weights on this run sum above one"})
        adjusted = _parse_temporal_value(conversion.get("adjusted_at"))
        completed = _parse_temporal_value(run.get("completed_at"))
        if adjusted is not None and completed is not None and adjusted > completed:
            gaps.append({"code": "run_stale_to_conversion",
                         "detail": "the conversion changed after its attribution run completed"})

        mine = [i for i in items if i["this_campaign"]]
        share_weight = sum((Decimal(i["weight"]) for i in mine), Decimal("0"))

        def share(field: str) -> Optional[str]:
            values = [i[field] for i in mine]
            if not values or any(v is None for v in values):
                return None
            return format(sum((Decimal(v) for v in values), Decimal("0")), "f")

        proof = await self._proof_for(tenant_id, conversion)
        return {
            "state": "available",
            "reason": None,
            "conversion": {
                "conversion_id": str(conversion_id),
                "occurred_at": _instant(conversion.get("occurred_at")),
                "state": conversion.get("conversion_status"),
                # Amounts in the currency they are labelled with: converted at
                # the stored, evidenced rate, or withheld when not normalized.
                "money": {
                    "gross": _normalized(conversion, "gross_value", currency),
                    "net": _normalized(conversion, "net_value", currency),
                    "refund": _normalized(conversion, "refund_value", currency),
                    "chargeback": _normalized(conversion, "chargeback_value", currency),
                    "currency": currency,
                    "monetary_state": monetary_state,
                },
            },
            "run": self._run(run),
            "credits": items,
            "campaign_share": {"weight": _fmt_weight(share_weight), "gross": share("gross"),
                               "net": share("net"), "currency": currency},
            "unattributed_weight": _fmt_weight(max(Decimal("1") - total, Decimal("0"))),
            "proof": proof,
            "gaps": gaps,
            "snapshot": cursors.snapshot_digest([str(run.get("attribution_run_id"))] + [i["credit_id"] for i in items]),
        }

    @staticmethod
    def _run(run: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
        if run is None:
            return None
        return {
            "attribution_run_id": _text(run.get("attribution_run_id")),
            "model_type": run.get("model_type"),
            "model_version": run.get("model_version"),
            "completed_at": _instant(run.get("completed_at")),
        }

    def _withheld(self, conversion_id: str, reason: str, *, run: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
        return {
            "state": "unavailable",
            "reason": reason,
            "conversion": {"conversion_id": str(conversion_id), "occurred_at": None, "state": None, "money": None},
            "run": self._run(run),
            "credits": [],
            "campaign_share": None,
            "unattributed_weight": None,
            "proof": None,
            "gaps": [],
            "snapshot": None,
        }

    async def _proof_for(self, tenant_id: str, conversion: Mapping[str, Any]) -> dict[str, Any]:
        if self._proof is None:
            return {"state": "unavailable", "reason": "correlation_not_configured", "references": [],
                    "chain": None, "gaps": []}
        return await self._proof.for_conversion(tenant_id, conversion)

    # ── list ─────────────────────────────────────────────────────────────

    async def _campaign_credits(
        self, tenant_id: str, campaign_id: str, model: Optional[str], window: Window
    ) -> list[dict[str, Any]]:
        start, end = _window_filters(window)
        summary = await self._runs.campaign_credit_summary(tenant_id, campaign_id, start_date=start, end_date=end)
        if not isinstance(summary, dict) or not isinstance(summary.get("credits"), list):
            raise RuntimeError("attribution summary unavailable")
        return [
            c for c in summary["credits"]
            if isinstance(c, dict)
            and str(c.get("tenant_id", tenant_id)) == tenant_id
            and str(c.get("campaign_id")) == str(campaign_id)
        ]

    async def list_conversions(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        model: Optional[str] = None,
        window: Window = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        limit = min(max(int(limit), 1), MAX_LIST_LIMIT)
        try:
            credits = await self._campaign_credits(tenant_id, campaign_id, model, window)
        except Exception:  # noqa: BLE001 - a failed read is unavailable, never empty
            return {"state": "unavailable", "reason": "attribution_read_failed", "conversions": [],
                    "next_cursor": None, "snapshot": None}
        models = {c.get("model_type") for c in credits}
        if model:
            credits = [c for c in credits if c.get("model_type") == model]

        grouped: dict[str, dict[str, Any]] = {}
        for c in credits:
            entry = grouped.setdefault(str(c.get("conversion_id")), {
                "conversion_id": str(c.get("conversion_id")),
                "occurred_at": _occurred(c),
                "attribution_run_id": _text(c.get("attribution_run_id")),
                "model_type": c.get("model_type"),
                "_weight": Decimal("0"),
                "_gross": [],
                "_net": [],
            })
            entry["_weight"] += _weight(c.get("credit_weight"))
            entry["_gross"].append(_money(c.get("attributed_gross_revenue")))
            entry["_net"].append(_money(c.get("attributed_net_revenue")))
        missing = [cid for cid, e in grouped.items() if not e["occurred_at"]]
        for cid in missing:
            try:
                row = await self._conversions.get(tenant_id, cid)
            except Exception:  # noqa: BLE001
                row = None
            grouped[cid]["occurred_at"] = _occurred(row or {})

        snapshot = cursors.snapshot_digest(
            f"{c.get('attribution_run_id')}:{c.get('credit_id')}" for c in credits
        )
        start, end = _window_filters(window)
        bound = cursors.binding(
            tenant_id=tenant_id,
            filters={"campaign": str(campaign_id), "model": model, "start": _text(start), "end": _text(end)},
            snapshot=snapshot,
        )
        ordered = sorted(grouped.values(), key=lambda e: (e["occurred_at"], e["conversion_id"]))
        if cursor:
            after = tuple(cursors.decode(cursor, bound))
            ordered = [e for e in ordered if (e["occurred_at"], e["conversion_id"]) > after]
        page, rest = ordered[:limit], ordered[limit:]

        # Amounts follow explain's rule: shown only with a normalized currency.
        async def money_of(cid: str) -> tuple[str, Optional[str]]:
            try:
                row = await self._conversions.get(tenant_id, cid)
            except Exception:  # noqa: BLE001 - an unread currency is unavailable, never assumed
                return "unavailable", None
            if not row:
                return "unavailable", None
            state = _conversion_monetary_state(row)
            return state, (_currency_code(row.get("normalized_currency")) if state == "normalized" else None)

        money = dict(zip((e["conversion_id"] for e in page),
                         await asyncio.gather(*(money_of(e["conversion_id"]) for e in page))))

        def total(values: list[Optional[str]]) -> Optional[str]:
            if not values or any(v is None for v in values):
                return None
            return format(sum((Decimal(v) for v in values), Decimal("0")), "f")

        state = "available" if grouped else ("no_run_for_model" if model and models else "empty")
        return {
            "state": state,
            "reason": None if state == "available" else state,
            "conversions": [{
                "conversion_id": e["conversion_id"],
                "occurred_at": _instant(e["occurred_at"] or None),
                "attribution_run_id": e["attribution_run_id"],
                "model_type": e["model_type"],
                "campaign_weight": _fmt_weight(e["_weight"]),
                "attributed_gross": total(e["_gross"]) if money[e["conversion_id"]][1] else None,
                "attributed_net": total(e["_net"]) if money[e["conversion_id"]][1] else None,
                "currency": money[e["conversion_id"]][1],
                "monetary_state": money[e["conversion_id"]][0],
            } for e in page],
            "next_cursor": cursors.encode([page[-1]["occurred_at"], page[-1]["conversion_id"]], bound)
            if rest and page else None,
            "snapshot": snapshot,
        }

    # ── coverage ─────────────────────────────────────────────────────────

    async def coverage(
        self, tenant_id: str, campaign_id: str, *, model: Optional[str] = None, window: Window = None
    ) -> dict[str, Any]:
        try:
            credits = await self._campaign_credits(tenant_id, campaign_id, model, window)
        except Exception:  # noqa: BLE001
            credits = None
        models = sorted({str(c.get("model_type")) for c in credits or [] if c.get("model_type")})
        if credits is None:
            runs = {"state": "unavailable", "reason": "attribution_read_failed", "models": []}
            conversions = {"state": "unavailable", "attributed": None, "credit_count": None}
        elif not credits:
            runs = {"state": "empty", "reason": None, "models": []}
            conversions = {"state": "empty", "attributed": 0, "credit_count": 0}
        elif model and models != [model]:
            reason = "no_run_for_model" if model not in models else "active_runs_use_other_models"
            runs = {"state": reason, "reason": reason, "models": models}
            conversions = {"state": "unavailable", "attributed": None, "credit_count": None}
        else:
            runs = {"state": "available", "reason": None, "models": models}
            conversions = {"state": "available",
                           "attributed": len({str(c.get("conversion_id")) for c in credits}),
                           "credit_count": len(credits)}

        performance = await self._performance(tenant_id, campaign_id, window)
        spend = self._spend(performance)
        roas = self._roas(performance, spend, runs)
        proof = await self._proof_counts(tenant_id, credits or [], usable=runs["state"] == "available")
        return {"spend": spend, "roas": roas, "conversions": conversions, "proof": proof, "runs": runs}

    async def _performance(self, tenant_id: str, campaign_id: str, window: Window) -> Optional[dict[str, Any]]:
        from shared.intelligence_projections.contracts import (
            ProjectionContext,
            ProjectionRequest,
            ProjectionSubject,
        )

        source = self._source
        if source is None:
            from journeys.campaign.campaign360_provider import RepositoryCampaign360Source

            source = RepositoryCampaign360Source()
        start, end = _window_filters(window)
        time_range = None
        if start or end:
            time_range = {k: v.isoformat() for k, v in (("from", start), ("to", end)) if v is not None}
        try:
            result = await Campaign360Provider(source).project(
                ProjectionRequest(
                    projectionId="campaign360", tenantId=tenant_id,
                    subject=ProjectionSubject(kind="campaign", id=str(campaign_id)),
                    temporalMode="window", timeRange=time_range,
                ),
                ProjectionContext(projectionId="campaign360", tenantId=tenant_id,
                                  registryState="in_flight", dependencyState=[], warnings=[]),
            )
            state = next(s for s in result.sections if s.id == "state")
            performance = state.content["domainContexts"]["performance"]
        except Exception:  # noqa: BLE001 - the coverage block is unavailable, not zero
            return None
        return performance if isinstance(performance, dict) else None

    @staticmethod
    def _spend(performance: Optional[Mapping[str, Any]]) -> dict[str, Any]:
        if performance is None:
            return {"state": "unavailable", "spend": None,
                    "coverage": {"complete": False, "state": "unknown", "reason": "campaign_spend_read_failed",
                                 "required_window": None}}
        observed = performance.get("spendObservations") or {}
        attestation = observed.get("coverageAttestation") or {}
        totals = observed.get("totalsByCurrency") or {}
        amount = None
        if len(totals) == 1:
            ((currency, value),) = totals.items()
            amount = {"amount": value, "currency": currency}
        return {
            "state": observed.get("state", "unknown"),
            "spend": amount,
            "coverage": {
                "complete": observed.get("complete") is True,
                "state": attestation.get("state", "unknown"),
                "reason": observed.get("reason"),
                "required_window": attestation.get("requiredWindow"),
            },
        }

    @staticmethod
    def _roas(performance: Optional[Mapping[str, Any]], spend: Mapping[str, Any],
              runs: Mapping[str, Any]) -> dict[str, Any]:
        def withheld(reason: str) -> dict[str, Any]:
            return {"gross": None, "net": None, "state": "unavailable", "reason": reason}

        if runs["state"] != "available":
            return withheld(runs["reason"] or runs["state"])
        if performance is None:
            return withheld("campaign_spend_read_failed")
        if not spend["coverage"]["complete"]:
            return withheld("spend_coverage_incomplete")
        if spend["spend"] is None:
            return withheld("spend_currencies_differ")
        currency = spend["spend"]["currency"]
        spend_amount = _finite_decimal(spend["spend"]["amount"])
        if spend_amount is None or spend_amount <= 0:
            return withheld("spend_not_positive")
        outcome = performance.get("attributedOutcome") or {}

        def ratio(metric: str) -> Optional[str]:
            block = outcome.get(metric) or {}
            by_currency = block.get("byCurrency") or {}
            if block.get("state") != "available" or set(by_currency) != {currency}:
                return None
            revenue = _finite_decimal(by_currency[currency])
            return None if revenue is None else format((revenue / spend_amount).quantize(Decimal("0.0001")), "f")

        gross, net = ratio("grossRevenue"), ratio("netRevenue")
        if gross is None and net is None:
            return withheld(outcome.get("reason") or "attributed_revenue_unavailable")
        return {"gross": gross, "net": net, "state": "available", "reason": None, "currency": currency}

    async def _proof_counts(self, tenant_id: str, credits: list[dict[str, Any]], *, usable: bool) -> dict[str, Any]:
        counts = {"proven": 0, "not_proven": 0, "unavailable": 0}
        if self._proof is None or not usable:
            return {**counts, "state": "unavailable", "complete": False}
        ids = sorted({str(c.get("conversion_id")) for c in credits})
        gate = asyncio.Semaphore(PROOF_CONCURRENCY)

        async def one(conversion_id: str) -> str:
            async with gate:
                try:
                    row = await self._conversions.get(tenant_id, conversion_id)
                    result = await self._proof.for_conversion(tenant_id, row or {})
                    return result.get("state")
                except Exception:  # noqa: BLE001
                    return "unavailable"

        for state in await asyncio.gather(*(one(cid) for cid in ids[:MAX_PROOF_SAMPLE])):
            counts[state if state in counts else "unavailable"] += 1
        return {**counts, "state": "available" if ids else "empty", "complete": len(ids) <= MAX_PROOF_SAMPLE}
