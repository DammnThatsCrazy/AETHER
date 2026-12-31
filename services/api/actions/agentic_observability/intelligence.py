"""Read-only intelligence over the agentic feed receipts accessible now.

Only explicit event references reconcile. A shared instrument is context only.
"""
from __future__ import annotations

import base64
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from itertools import combinations
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from actions.agentic_observability.mcp_feed import (
    FeedSubject, MCPFeedObservation, delegation_context, evidence_summary, payload_intact, read_report,
)
from config.settings import settings
from repositories.lake import BronzeRepository

RECENT_LIMIT = 500
TRACE_LIMIT = 12
COSTS = frozenset({
    "inference_cost", "tool_cost", "x402_cost", "infrastructure_cost", "gas_cost",
    "trading_commission", "funding_cost", "subscription_cost", "revenue", "savings",
})


class EvidenceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe: Literal["footprint", "relationships", "wallet", "trace", "compare", "delegation",
                    "market", "gaps", "outcome", "cost", "exposure", "reconcile"]
    subject: FeedSubject | None = None
    compare_to: FeedSubject | None = None
    receipt: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    instrument: str | None = Field(None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$")
    provider: str | None = Field(None, min_length=1, max_length=96)
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    as_of: AwareDatetime | None = None
    cursor: str | None = Field(None, min_length=1, max_length=1024)
    limit: int = Field(40, strict=True, ge=1, le=100)

    @model_validator(mode="after")
    def scope(self) -> EvidenceQuery:
        if self.cursor and self.recipe in ("trace", "outcome"):
            raise ValueError("receipt lineage does not accept history cursors")
        if self.since and self.until and self.since > self.until:
            raise ValueError("invalid window")
        if self.recipe in ("trace", "outcome") and not self.receipt:
            raise ValueError("choose a receipt")
        if self.receipt and self.recipe not in ("trace", "outcome", "market"):
            raise ValueError("this recipe does not support a receipt")
        if self.recipe == "compare":
            if not self.subject or not self.compare_to or self.subject.id == self.compare_to.id:
                raise ValueError("choose two distinct subjects")
        elif self.compare_to:
            raise ValueError("comparison requires compare recipe")
        if self.recipe == "wallet" and (not self.subject or self.subject.kind != "wallet"):
            raise ValueError("choose a wallet")
        if self.recipe not in ("market", "trace", "outcome") and not self.subject:
            raise ValueError("choose a subject")
        return self


class InvalidHistoryCursor(ValueError):
    pass


class HistoryPosition(BaseModel):
    # A receipt boundary holds the scan steady while event time orders its visible rows.
    before: tuple[str, str]
    known_by: AwareDatetime
    resume: tuple[AwareDatetime, str] | None = None

    @staticmethod
    def cipher(tenant: str, query: EvidenceQuery) -> Fernet:
        # The scan boundary may belong to an inaccessible actor. Never expose its row ID.
        scope = json.dumps([tenant, query.model_dump(mode="json", exclude={"cursor"})], sort_keys=True)
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"aether-financial-history-v1",
                   info=scope.encode()).derive(settings.auth.jwt_secret.encode())
        return Fernet(base64.urlsafe_b64encode(key))

    def token(self, tenant: str, query: EvidenceQuery) -> str:
        return self.cipher(tenant, query).encrypt(self.model_dump_json().encode()).decode()

    @classmethod
    def start(cls, tenant: str, query: EvidenceQuery, now: datetime):
        if not query.cursor:
            return cls(before=(now.isoformat(), ""), known_by=min(now, query.as_of or now))
        try:
            payload = cls.cipher(tenant, query).decrypt(query.cursor.encode(), ttl=3600)
            return cls.model_validate_json(payload)
        except (InvalidToken, ValidationError) as exc:
            raise InvalidHistoryCursor from exc


def _instant(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def _within(q: EvidenceQuery, feed: MCPFeedObservation, received: str, cutoff: datetime) -> bool:
    return bool(
        _instant(received) <= cutoff and feed.observed_at <= cutoff
        and (not q.since or feed.observed_at >= q.since)
        and (not q.until or feed.observed_at <= q.until)
        and (not q.provider or feed.provider == q.provider)
        and (not q.instrument or feed.dimensions.get("instrument") == q.instrument)
    )


def _base_state(cut: bool, rows: list) -> dict:
    return {"state": "partial" if cut else ("available" if rows else "unknown"),
            "truncated": cut, "execution_by_aether": False, "reports": rows}


def _item(event_id: str, report: MCPFeedObservation, at: str, cutoff: datetime) -> dict:
    from ingestion.silver.projectors.silver_graph_projector import feed_series_id
    return {
        **evidence_summary(report, at), "id": event_id, "category": report.category,
        "public_sample": report.public_sample, "freshness": report.freshness(cutoff),
        "series_id": feed_series_id(report.tenant_id, report),
        "source": {"server": report.server_name, "tool": report.tool_name,
                   "integration": report.integration_id},
    }


def _canonical(report: MCPFeedObservation, key: str) -> str:
    # A rail, bridge or card fee is not a trading commission.
    if (key in {"fee", "commission"} and report.activity == "fill"
            and report.category in {"exchange", "perpetuals"}):
        return "trading_commission"
    return key


def _cost_fields(report: MCPFeedObservation) -> dict[str, str]:
    return {key: _canonical(report, key) for key in report.metrics
            if key in COSTS or key in {"fee", "commission", "fee_atomic"}}


def _comparable(report: MCPFeedObservation) -> dict[str, tuple[str, Decimal]]:
    names = Counter(_canonical(report, k) for k in report.metrics)
    return {_canonical(report, key): (unit, Decimal(report.metrics[key]))
            for key, unit in report.metric_units.items() if names[_canonical(report, key)] == 1}


def _reconcile(reports: list[tuple[str, MCPFeedObservation]]) -> tuple[list, set]:
    """Conflicts require the same stable event, actor, phase, dimensions and units."""
    groups = defaultdict(list)
    conflicts, results = set(), []
    for event_id, report in reports:
        if report.correlation_id:
            groups[(report.correlation_id, report.activity, report.stage,
                    tuple(sorted(report.dimensions.items())))].append((event_id, report))
    for group in groups.values():
        for (first, a), (second, b) in combinations(group, 2):
            if not (a.subjects().keys() & b.subjects().keys()):
                continue
            left, right = _comparable(a), _comparable(b)
            comparable = [m for m in left.keys() & right.keys() if left[m][0] == right[m][0]]
            different = sorted(m for m in comparable if left[m][1] != right[m][1])
            roles = sorted(role for role in a.roles().keys() & b.roles().keys() if a.roles()[role] != b.roles()[role])
            units = sorted(m for m in left.keys() & right.keys() if left[m][0] != right[m][0])
            if different or roles:
                conflicts.update((first, second))
            status = "conflicting" if different or roles else (
                "corroborated" if comparable and not units and a.provider != b.provider
                and a.basis == b.basis == "source_reported" else "unresolved"
            )
            results.append({"first": first, "second": second, "state": status, "differences": different,
                            "compared": sorted(comparable), "unit_mismatches": units, "role_mismatches": roles})
    return results, conflicts


_BOOKED = {"settled", "confirmed", "filled"}


def _beneficiary(report: MCPFeedObservation, metric: str) -> FeedSubject | None:
    # A co-reported operator, requester or approver need not be the account holder.
    if metric == "savings":
        return report.subject
    role = "payee" if metric == "revenue" else "payer"
    return report.participants.get(role, report.subject)


def _costs(subject: FeedSubject, reports: list[tuple[str, MCPFeedObservation]],
           accessible: list[MCPFeedObservation]) -> dict:
    """Aggregate only unambiguous claims, checking the whole accessible window before display limits."""
    def reference(report):
        return report.correlation_id, report.activity, tuple(sorted(report.dimensions.items()))

    claims, reversed_events = Counter(), set()
    for report in accessible:
        if not report.correlation_id or report.basis != "source_reported" or subject not in report.roles().values():
            continue
        ref = reference(report)
        if report.stage in ("removed", "reversed"):
            reversed_events.add(ref)
        elif report.stage in _BOOKED:
            for metric in _cost_fields(report).values():
                if _beneficiary(report, metric) == subject:
                    claims[ref, metric] += 1

    amounts = defaultdict(Decimal)
    exclusions = []
    with localcontext() as ctx:
        ctx.prec = 2200  # preserve the full accepted decimal exponent range
        for event_id, report in reports:
            ref = reference(report)
            fields = _cost_fields(report)
            counts = Counter(fields.values())
            for key, metric in fields.items():
                unit = report.metric_units.get(key)
                reasons = []
                if not unit:
                    reasons.append("missing_unit")
                if report.basis != "source_reported":
                    reasons.append("unverified_basis")
                if report.stage not in _BOOKED:
                    reasons.append("unconfirmed_stage")
                if _beneficiary(report, metric) != subject:
                    reasons.append("different_or_unknown_actor")
                if counts[metric] > 1:
                    reasons.append("ambiguous_alias")
                elif claims[ref, metric] > 1:
                    reasons.append("repeated_claim")
                if ref in reversed_events:
                    reasons.append("reversed_or_removed")
                if reasons:
                    exclusions.append({"receipt": event_id, "metric": key, "reasons": reasons})
                    continue
                amounts[(unit, metric)] += Decimal(report.metrics[key])
    return {"components": [{"unit": u, "metric": m, "amount": str(n)}
                           for (u, m), n in sorted(amounts.items())],
            "omitted": sorted({x["receipt"] for x in exclusions}), "exclusions": exclusions}



def _lineage(selected: list[tuple[str, MCPFeedObservation]]) -> list[dict]:
    """Connect only visible reports. Neither co-occurrence nor a matching amount is a transfer."""
    links = []
    for (first, a), (second, b) in combinations(selected, 2):
        if not any(actor in b.roles().values() for actor in a.roles().values()):
            continue
        if b.prior_observation_id == first:
            parent, child, kind = first, second, "prior_receipt"
        elif a.prior_observation_id == second:
            parent, child, kind = second, first, "prior_receipt"
        elif a.correlation_id and a.correlation_id == b.correlation_id:
            parent, child = (first, second) if a.observed_at <= b.observed_at else (second, first)
            kind = "shared_reference"
        else:
            continue
        links.append({"first": parent, "second": child, "kind": kind,
                      "across_sources": a.provider != b.provider,
                      "reversal": a.stage in {"removed", "reversed"} or b.stage in {"removed", "reversed"},
                      "basis": "source_reported" if a.basis == b.basis == "source_reported" else "review"})
    return sorted(links, key=lambda link: link["kind"] != "prior_receipt")


def _flows(subject, group, accessible):
    """Single-subject net movements only. Never interpret a fill, fee or balance as a transfer."""
    references = Counter(feed.correlation_id for feed in accessible if feed.correlation_id
                         and subject == feed.subject and "net_flow" in feed.metrics)
    reversed_refs = {feed.correlation_id for feed in accessible if feed.correlation_id
                     and feed.stage in {"reversed", "removed"} and subject in feed.roles().values()}
    totals, excluded = defaultdict(Decimal), []
    with localcontext() as ctx:
        ctx.prec = 2200
        for receipt, feed in group:
            if "net_flow" not in feed.metrics:
                continue
            unit = feed.metric_units.get("net_flow")
            if (subject != feed.subject or feed.stage not in _BOOKED or feed.basis != "source_reported"
                    or not unit or not feed.correlation_id or references[feed.correlation_id] != 1
                    or feed.correlation_id in reversed_refs):
                excluded.append(receipt)
                continue
            key = (feed.provider, feed.dimensions.get("network"), feed.dimensions.get("instrument"), unit)
            totals[key] += Decimal(feed.metrics["net_flow"])
    return {"net": [{"provider": k[0], "network": k[1], "instrument": k[2], "unit": k[3], "amount": str(v)}
                    for k, v in totals.items()], "excluded": excluded}


async def _trace(tenant: str, query: EvidenceQuery, cutoff: datetime) -> dict:
    rows, seen, last = [], set(), None
    selected = []
    receipt = query.receipt
    while receipt and receipt not in seen and len(rows) < min(query.limit, TRACE_LIMIT):
        pair = await read_report(tenant, receipt)
        if not pair:
            break
        feed, received = pair
        if not _within(query, feed, received, cutoff):
            break
        if last is None and query.subject and query.subject not in feed.roles().values():
            break
        if last and not (last.subjects().keys() & feed.subjects().keys()):
            break
        selected.append((receipt, feed))
        rows.append(_item(receipt, feed, received, cutoff))
        seen.add(receipt)
        last, receipt = feed, feed.prior_observation_id
    result = _base_state(bool(rows and receipt), rows)
    result["lineage"] = _lineage(selected)
    result["gaps"] = ["incomplete_lineage"] if receipt else []
    if query.recipe == "outcome":
        result["outcome"] = {"reported_stage": rows[0]["stage"] if rows else None,
                             "causality": "unknown", "settlement_verified": False}
    return result


async def investigate(tenant: str, query: EvidenceQuery) -> dict:
    now = datetime.now(timezone.utc)
    position = HistoryPosition.start(tenant, query, now)
    cutoff = position.known_by
    authorized = {}

    async def allowed(actor: FeedSubject) -> bool:
        key = (actor.kind, actor.id)
        if key not in authorized:
            authorized[key] = await actor.exists_in(tenant) and await actor.permits_link(tenant)
        return authorized[key]

    subjects = [s for s in (query.subject, query.compare_to) if s]
    for subject in subjects:
        if not await allowed(subject):
            return {**_base_state(False, []), "state": "withheld"}
    if query.recipe in ("trace", "outcome"):
        return {**await _trace(tenant, query, cutoff), "as_of": cutoff.isoformat()}

    # A market-at-execution request must not use information learned after execution.
    market_scope = {}
    instrument = query.instrument
    if query.recipe == "market" and query.receipt:
        pair = await read_report(tenant, query.receipt)
        if not pair or _instant(pair[1]) > cutoff or pair[0].observed_at > cutoff or (
                query.subject and query.subject not in pair[0].roles().values()):
            return {**_base_state(False, []), "state": "withheld"}
        cutoff = pair[0].observed_at
        instrument = pair[0].dimensions.get("instrument")
        market_scope = {k: v for k, v in pair[0].dimensions.items() if k in ("currency", "network")}
        if not instrument or (query.instrument and instrument != query.instrument):
            return {**_base_state(False, []), "gaps": ["missing_or_different_instrument"]}

    records = await BronzeRepository("sdk_events").find_page_desc(
        before=position.before,
        filters={"tenant_id": tenant, "source": "agentic_observability", "source_tag": "mcp"},
        limit=RECENT_LIMIT + 1,
    )
    gaps, candidates = set(), []
    if query.cursor:
        gaps.add("continued_history")
    if len(records) > RECENT_LIMIT:
        gaps.add("recent_scan_limit")
    for row in records[:RECENT_LIMIT]:
        if row.get("tenant_id") != tenant or row.get("source") != "agentic_observability" or row.get("source_tag") != "mcp":
            continue
        if not payload_intact(row):
            gaps.add("invalid_record")
            continue
        raw = row["payload"]["properties"].get("mcpFeed")
        if not raw:
            continue
        try:
            feed = MCPFeedObservation.model_validate(raw)
        except ValidationError:
            gaps.add("invalid_record")
            continue
        if feed.tenant_id != tenant:
            continue
        parties = list(feed.roles().values())
        if query.recipe == "market":
            if not feed.public_sample or (instrument and feed.dimensions.get("instrument") != instrument):
                continue
            if any(feed.dimensions.get(k) != v for k, v in market_scope.items()):
                continue
        elif not any(s in parties for s in subjects):
            continue
        if not _within(query, feed, row["received_at"], cutoff):
            continue
        if query.recipe in ("relationships", "delegation") and len(feed.subjects()) < 2:
            continue
        candidates.append((feed.observed_at, row["event_id"], feed, row["received_at"]))
    selected, rows, accessible = [], [], []
    for _, event_id, feed, received in sorted(candidates, reverse=True):
        # Never let a hidden co-participant's record affect counts or truncation.
        if not all([await allowed(p) for p in feed.subjects().values()]):
            continue
        accessible.append(feed)
        if query.recipe == "cost" and not _cost_fields(feed):
            continue
        if position.resume and (feed.observed_at, event_id) >= position.resume:
            continue
        if len(rows) >= query.limit:
            gaps.add("result_limit")
            continue
        item = _item(event_id, feed, received, cutoff)
        if item["freshness"] != "within_window":
            gaps.add(item["freshness"] + "_freshness")
        if feed.basis != "source_reported":
            gaps.add("declared_or_inferred")
        if query.recipe == "delegation":
            item["delegation"] = await delegation_context(feed)
            if not item["delegation"] or any(d["status"] != "recorded" for d in item["delegation"]):
                gaps.add("delegation_unconfirmed")
        if not feed.correlation_id and (query.recipe == "reconcile" or (not feed.public_sample and _cost_fields(feed))):
            gaps.add("missing_event_reference")
        rows.append(item)
        selected.append((event_id, feed))
    matches, conflicts = _reconcile(selected)
    lineage = _lineage(selected)
    if len(lineage) > 100:
        gaps.add("lineage_limit")
    if any(match["unit_mismatches"] for match in matches):
        gaps.add("incompatible_units")
    if any(match["role_mismatches"] for match in matches):
        gaps.add("conflicting_attribution")
    if conflicts:
        gaps.add("conflicting_reports")
    if len(matches) > 100:
        gaps.add("match_limit")
    if query.recipe == "reconcile" and not matches:
        gaps.add("no_comparable_reports")
    if not rows:
        gaps.add("no_matches_in_scan" if query.cursor or "recent_scan_limit" in gaps else "no_accessible_reports")
    for row in rows:
        if row["id"] in conflicts:
            row["conflicting"] = True
    groups = []
    for subject in subjects if query.recipe != "market" else []:
        group = [(key, feed) for key, feed in selected if subject in feed.roles().values()]
        groups.append({
            "subject": subject.model_dump(), "count": len(group),
            "providers": sorted({feed.provider for _, feed in group}),
            "instruments": sorted({feed.dimensions["instrument"] for _, feed in group if "instrument" in feed.dimensions}),
            "dependencies": sorted({(feed.server_name, feed.tool_name) for _, feed in group}),
            "costs": _costs(subject, group, accessible),
            "flows": _flows(subject, group, accessible),
        })
    if any(group["flows"]["excluded"] for group in groups):
        gaps.add("excluded_movements")
    if any(group["costs"]["omitted"] for group in groups):
        gaps.add("excluded_cost_components")
    if query.recipe == "compare" and any(not group["count"] for group in groups):
        gaps.add("incomplete_comparison")
    # A result page can end before the scan does. Finish this scan before
    # advancing, including when all 500 rows were filtered out.
    next_cursor = None
    if "result_limit" in gaps:
        last_id, last_feed = selected[-1]
        next_cursor = HistoryPosition(before=position.before, known_by=position.known_by,
                                      resume=(last_feed.observed_at, last_id)).token(tenant, query)
    elif "recent_scan_limit" in gaps:
        last = records[RECENT_LIMIT - 1]
        next_cursor = HistoryPosition(before=(last["created_at"], last["id"]),
                                      known_by=position.known_by).token(tenant, query)
    partial = bool(gaps & {"continued_history", "recent_scan_limit", "result_limit", "invalid_record", "match_limit", "lineage_limit"})
    result = {**_base_state(partial, rows), "groups": groups, "matches": matches[:100], "lineage": lineage[:100],
              "gaps": sorted(gaps), "as_of": cutoff.isoformat(), "scan_limit": RECENT_LIMIT}
    if next_cursor or query.cursor:
        result["page_cursor"] = position.token(tenant, query)
    if next_cursor:
        result["next_cursor"] = next_cursor
    if len(groups) == 2:
        result["shared"] = {key: sorted(set(groups[0][key]) & set(groups[1][key]))
                            for key in ("providers", "instruments")}
    return result
