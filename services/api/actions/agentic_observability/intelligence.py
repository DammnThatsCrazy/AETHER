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

from actions.agentic_observability.financial_analytics import (
    ACCOUNT, ANALYTICS, BOOKED, REVERSED, analyse, booked_claims, canonical_metric, cost_fields, superseded,
)
from actions.agentic_observability.financial_authority import AuthorityReview, acting
from actions.agentic_observability.mcp_feed import (
    FeedSubject, MCPFeedObservation, delegation_context, evidence_summary, payload_intact, read_report,
)
from config.settings import settings
from repositories.lake import BronzeRepository

RECENT_LIMIT = 500
TRACE_LIMIT = 12
# These follow links between actors, so they need reports that do not name the subject.
TENANT_WIDE = frozenset({"propagation", "control"})


class EvidenceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe: Literal["footprint", "relationships", "wallet", "trace", "compare", "delegation",
                    "market", "gaps", "outcome", "cost", "exposure", "reconcile",
                    "portfolio", "liquidation", "lifecycle", "profitability", "capital", "control",
                    "replay", "anomalies", "propagation", "completeness"]
    subject: FeedSubject | None = None
    compare_to: FeedSubject | None = None
    receipt: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    instrument: str | None = Field(None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$")
    provider: str | None = Field(None, min_length=1, max_length=96)
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    as_of: AwareDatetime | None = None
    # A what-if price change in percent, for the liquidation and propagation scenarios.
    shock: Decimal | None = Field(None, ge=-100, le=1000, max_digits=8, decimal_places=4)
    # A what-if provider failure, for the propagation scenario in place of a price change.
    outage: str | None = Field(None, pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$")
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
        if self.shock is not None and self.recipe not in ("liquidation", "propagation"):
            raise ValueError("this recipe does not model a price change")
        if self.outage and (self.recipe != "propagation" or self.instrument or self.shock is not None or self.provider):
            raise ValueError("model a provider failure on its own")
        if self.recipe == "propagation" and not self.instrument and not self.outage:
            raise ValueError("choose an instrument or a provider failure")
        if self.recipe not in ("market", "trace", "outcome", "completeness") and not self.subject:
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


def _known(feed: MCPFeedObservation, received: str, cutoff: datetime) -> bool:
    return _instant(received) <= cutoff and feed.observed_at <= cutoff


def _within(q: EvidenceQuery, feed: MCPFeedObservation, received: str, cutoff: datetime) -> bool:
    return bool(
        _known(feed, received, cutoff)
        and (not q.since or feed.observed_at >= q.since)
        and (not q.until or feed.observed_at <= q.until)
        and (not q.provider or feed.provider == q.provider)
        # A propagation scenario starts from this instrument but follows every kind of link.
        and (not q.instrument or q.recipe == "propagation" or feed.dimensions.get("instrument") == q.instrument)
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


def _comparable(report: MCPFeedObservation) -> dict[str, tuple[str, Decimal]]:
    names = Counter(canonical_metric(report, k) for k in report.metrics)
    return {canonical_metric(report, key): (unit, Decimal(report.metrics[key]))
            for key, unit in report.metric_units.items() if names[canonical_metric(report, key)] == 1}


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


def _costs(subject: FeedSubject, reports: list[tuple[str, MCPFeedObservation]],
           accessible: list[MCPFeedObservation]) -> dict:
    """Aggregate only unambiguous claims, checking the whole accessible window before display limits."""
    accepted, exclusions = booked_claims(subject, reports, accessible)
    amounts = defaultdict(Decimal)
    with localcontext() as ctx:
        ctx.prec = 2200  # preserve the full accepted decimal exponent range
        for _, _, metric, unit, amount in accepted:
            amounts[(unit, metric)] += amount
    return {"components": [{"unit": u, "metric": m, "amount": str(n)}
                           for (u, m), n in sorted(amounts.items())],
            "omitted": sorted({x["receipt"] for x in exclusions}), "exclusions": exclusions}


def _same_source(a: MCPFeedObservation, b: MCPFeedObservation) -> bool:
    return all(getattr(a, name) == getattr(b, name)
               for name in ("provider", "integration_id", "server_name", "tool_name", "activity"))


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
        elif a.supersedes_record_id == b.record_id and _same_source(a, b):
            parent, child, kind = second, first, "correction"
        elif b.supersedes_record_id == a.record_id and _same_source(a, b):
            parent, child, kind = first, second, "correction"
        elif a.correlation_id and a.correlation_id == b.correlation_id:
            parent, child = (first, second) if a.observed_at <= b.observed_at else (second, first)
            kind = "shared_reference"
        else:
            continue
        links.append({"first": parent, "second": child, "kind": kind,
                      "across_sources": a.provider != b.provider,
                      "reversal": a.stage in REVERSED or b.stage in REVERSED,
                      "basis": "source_reported" if a.basis == b.basis == "source_reported" else "review"})
    return sorted(links, key=lambda link: link["kind"] != "prior_receipt")


def _flows(subject, group, accessible):
    """Single-subject net movements only. Never interpret a fill, fee or balance as a transfer."""
    references = Counter(feed.correlation_id for feed in accessible if feed.correlation_id
                         and subject == feed.subject and "net_flow" in feed.metrics)
    reversed_refs = {feed.correlation_id for feed in accessible if feed.correlation_id
                     and feed.stage in REVERSED and subject in feed.roles().values()}
    totals, excluded = defaultdict(Decimal), []
    with localcontext() as ctx:
        ctx.prec = 2200
        for receipt, feed in group:
            if "net_flow" not in feed.metrics:
                continue
            unit = feed.metric_units.get("net_flow")
            if (subject != feed.subject or feed.stage not in BOOKED or feed.basis != "source_reported"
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

    records = await BronzeRepository("sdk_events").find_feed_page(
        tenant, before=position.before, limit=RECENT_LIMIT + 1,
        # Other actors' reports must not use up the scan for this one.
        parties=[s.id for s in subjects] if query.recipe not in TENANT_WIDE | {"market"} else None,
    )
    gaps, candidates = set(), []
    if query.cursor:
        gaps.add("continued_history")
    if len(records) > RECENT_LIMIT:
        gaps.add("recent_scan_limit")
    scanned, beyond = records[:RECENT_LIMIT], set()
    if len(records) > RECENT_LIMIT and query.recipe in TENANT_WIDE:
        # Other actors filled this scan. Analyse the subject's older reports too, and list them on their own page.
        held = {row["id"] for row in scanned}
        own = await BronzeRepository("sdk_events").find_feed_page(
            tenant, before=position.before, limit=RECENT_LIMIT, parties=[s.id for s in subjects])
        older = [row for row in own if row["id"] not in held]
        beyond = {row["event_id"] for row in older}
        scanned += older

    def read(row: dict) -> MCPFeedObservation | None:
        if row.get("tenant_id") != tenant or row.get("source") != "agentic_observability" or row.get("source_tag") != "mcp":
            return None
        if not payload_intact(row):
            gaps.add("invalid_record")
            return None
        raw = row["payload"]["properties"].get("mcpFeed")
        if not raw:
            return None
        try:
            feed = MCPFeedObservation.model_validate(raw)
        except ValidationError:
            gaps.add("invalid_record")
            return None
        return feed if feed.tenant_id == tenant and _known(feed, row["received_at"], cutoff) else None

    # Reports outside the filters that still decide how the ones inside them read.
    unfiltered = query.model_copy(update={"instrument": None})
    aside = []
    for row in scanned:
        feed = read(row)
        if feed is None:
            continue
        parties = list(feed.roles().values())
        if query.recipe == "market" or not subjects:
            if not feed.public_sample or (instrument and feed.dimensions.get("instrument") != instrument):
                continue
            if any(feed.dimensions.get(k) != v for k, v in market_scope.items()):
                continue
        elif query.recipe not in TENANT_WIDE and not any(s in parties for s in subjects):
            continue
        if not _within(query, feed, row["received_at"], cutoff) or (
                query.recipe in ("relationships", "delegation") and len(feed.subjects()) < 2):
            if query.recipe == "delegation" or (
                    query.recipe in ("portfolio", "liquidation") and feed.dimensions.get("instrument") == ACCOUNT
                    and _within(unfiltered, feed, row["received_at"], cutoff)):
                aside.append((row["event_id"], feed, row["received_at"]))
            continue
        candidates.append((feed.observed_at, row["event_id"], feed, row["received_at"]))
    selected, rows = [], []

    async def accessible_to_caller(feed: MCPFeedObservation) -> bool:
        return all([await allowed(p) for p in feed.subjects().values()])

    # Never let a hidden co-participant's record affect counts or truncation.
    evidence = [(event_id, feed, received)
                for _, event_id, feed, received in sorted(candidates, key=lambda c: c[:2], reverse=True)
                if await accessible_to_caller(feed)]
    if query.recipe == "delegation":
        # A daily limit counts everything the agent spent, also in reports that do not name the subject.
        agents = set().union(*(acting(feed) for _, feed, _ in evidence)) - {s.id for s in subjects}
        held = {row["id"] for row in scanned}
        others = await BronzeRepository("sdk_events").find_feed_page(
            tenant, before=position.before, limit=RECENT_LIMIT, parties=sorted(agents)) if agents else []
        aside += [(row["event_id"], feed, row["received_at"]) for row in others
                  if row["id"] not in held and (feed := read(row))]
    context = [item for item in aside if await accessible_to_caller(item[1])]
    replaced = superseded([*evidence, *context])
    if evidence:
        # A correction can name other actors, fall outside the filters or sit on a newer page.
        held = {event_id for event_id, *_ in (*evidence, *context)}
        corrections, withheld = [], []
        for row in await BronzeRepository("sdk_events").find_feed_page(
                tenant, limit=1000, corrects=sorted({feed.record_id for _, feed, _ in (*evidence, *context)})):
            if row["event_id"] not in held and (feed := read(row)):
                (corrections if await accessible_to_caller(feed) else withheld).append(
                    (row["event_id"], feed, row["received_at"]))
        replaced = superseded([*evidence, *context, *corrections])
        if (superseded([*evidence, *withheld]) - replaced) & {event_id for event_id, *_ in evidence}:
            gaps.add("correction_withheld")
    accessible = [feed for event_id, feed, _ in evidence if event_id not in replaced]
    analysis = None
    if query.recipe in ANALYTICS:
        analysis, found = await analyse(
            query.recipe, tenant=tenant, subject=query.subject, reports=evidence, cutoff=cutoff, allowed=allowed,
            instrument=query.instrument, shock=query.shock, outage=query.outage,
            until=query.until, continued=bool(position.before[1]), replaced=replaced, context=context,
        )
        gaps |= found
    authority = AuthorityReview(tenant, [r for r in (*evidence, *context) if r[0] not in replaced])
    for event_id, feed, received in evidence:
        if query.recipe in TENANT_WIDE and query.subject not in feed.roles().values():
            continue
        if event_id in beyond:
            continue
        if query.recipe == "cost" and not cost_fields(feed):
            continue
        if position.resume and (feed.observed_at, event_id) >= position.resume:
            continue
        if len(rows) >= query.limit:
            gaps.add("result_limit")
            continue
        item = _item(event_id, feed, received, cutoff)
        if event_id in replaced:
            item["corrected"] = True
            gaps.add("corrected_reports")
        if item["freshness"] != "within_window":
            gaps.add(item["freshness"] + "_freshness")
        if feed.basis != "source_reported":
            gaps.add("declared_or_inferred")
        if query.recipe == "delegation":
            item["delegation"] = await delegation_context(feed)
            if not item["delegation"] or any(d["status"] != "recorded" for d in item["delegation"]):
                gaps.add("delegation_unconfirmed")
            # The source withdrew a replaced report, so it is not an action to check.
            item["authority"] = [] if event_id in replaced else await authority.check(event_id, feed)
            for state, gap in (("outside", "outside_recorded_authority"), ("unknown", "authority_unknown")):
                if any(a["status"] == state for a in item["authority"]):
                    gaps.add(gap)
        if not feed.correlation_id and (query.recipe == "reconcile" or (not feed.public_sample and cost_fields(feed))):
            gaps.add("missing_event_reference")
        rows.append(item)
        selected.append((event_id, feed))
    matches, conflicts = _reconcile([pair for pair in selected if pair[0] not in replaced])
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
    corroborated = {m[end] for m in matches if m["state"] == "corroborated" for end in ("first", "second")}
    for row in rows:
        if row["id"] in conflicts:
            row["conflicting"] = True
        elif row["id"] in corroborated:
            row["corroborated"] = True
    groups = []
    for subject in subjects if query.recipe != "market" else []:
        group = [(key, feed) for key, feed in selected if subject in feed.roles().values()]
        standing = [pair for pair in group if pair[0] not in replaced]
        groups.append({
            "subject": subject.model_dump(), "count": len(group),
            "providers": sorted({feed.provider for _, feed in group}),
            "instruments": sorted({feed.dimensions["instrument"] for _, feed in group if "instrument" in feed.dimensions}),
            "dependencies": sorted({(feed.server_name, feed.tool_name) for _, feed in group}),
            "costs": _costs(subject, standing, accessible),
            "flows": _flows(subject, standing, accessible),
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
    partial = bool(gaps & {"continued_history", "recent_scan_limit", "result_limit", "invalid_record", "match_limit", "lineage_limit",
                           "analysis_limit", "relationship_limit"})
    result = {**_base_state(partial, rows), "groups": groups, "matches": matches[:100], "lineage": lineage[:100],
              "gaps": sorted(gaps), "as_of": cutoff.isoformat(), "scan_limit": RECENT_LIMIT}
    if analysis:
        result["analysis"] = analysis
    if next_cursor or query.cursor:
        result["page_cursor"] = position.token(tenant, query)
    if next_cursor:
        result["next_cursor"] = next_cursor
    if len(groups) == 2:
        result["shared"] = {key: sorted(set(groups[0][key]) & set(groups[1][key]))
                            for key in ("providers", "instruments")}
    return result
