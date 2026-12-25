"""Work evidence service: record what the tenant's systems report, then assess it.

Every write records an observation (a case, a grant, an attempt, a verdict, a
case-tool timestamp, a cost). ``evaluate`` builds the evidence packet from the
exact-reference commerce ledger and the agent's correlation chain, checks each
attempt against the packet and against its recorded grant, stores the result
and meters the case once per revision. Nothing here executes, approves, pays
or writes to a tenant's systems (ADR-014).
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Iterable, Optional

from shared.temporal.instant import coerce_utc_lenient

from .agenc import AgencError, SourceBatch, Verifier, check_solana_transfer, corroborate, normalize_task, owned
from .assess import assess_scope, evaluate, handling_time
from .contracts import (
    ENTITLEMENT,
    CaseEvent,
    ContractError,
    CostRecord,
    ObservedGrant,
    ReviewVerdict,
    WorkAttempt,
    WorkCase,
    canonical_json,
    instant_key,
    parse_time,
    sha256_digest,
)
from .durable import case_history, cost_per_durable_resolution, durable_acceptance
from .outcomes import DIMENSIONS, by_group
from .packet import build_packet
from .scorecard import scorecard
from .store import (
    AttemptRepository,
    CaseAllowanceExceeded,
    CaseEventRepository,
    CaseMeterRepository,
    ERASED_REF,
    CaseRepository,
    CostRepository,
    DisclosureRepository,
    GrantRepository,
    MarketplaceTaskRepository,
    VerdictRepository,
    now_iso,
)

USAGE_EVENT = "work_evidence_case"
# Fixed once an attempt is recorded: a replay that changes one is a conflict, not a retry.
IMMUTABLE_ATTEMPT_FIELDS = ("agent_ref", "case_revision", "grant_id", "deployment_ref", "task_ref", "trace_id", "harness", "model")
DEFAULT_MONTHLY_CASES = 500


class Refused(Exception):
    """A request the service will not record (``code`` is the API error code)."""

    def __init__(self, code: str, detail: Optional[dict[str, Any]] = None) -> None:
        super().__init__(code)
        self.code, self.detail = code, detail or {}


def monthly_allowance() -> int:
    try:
        return max(0, int(os.getenv("WORK_EVIDENCE_MONTHLY_CASES", "") or DEFAULT_MONTHLY_CASES))
    except ValueError:
        return DEFAULT_MONTHLY_CASES


async def is_entitled(tenant_id: str) -> bool:
    from billing.billing.revops import TenantEntitlementRepository

    rows = await TenantEntitlementRepository().list_for_tenant(tenant_id)
    return any(str(r.get("feature_key")) == ENTITLEMENT and r.get("enabled") is True for r in rows)


async def record_usage(tenant_id: str, source_id: str, metadata: dict[str, Any]) -> None:
    from billing.billing.revops import MeteringService, UsageMeteringEvent

    await MeteringService().record_event(UsageMeteringEvent(
        tenant_id=tenant_id, event_type=USAGE_EVENT, quantity=1, source_type="work_evidence_case",
        source_id=source_id, metadata=metadata))


async def ledger_record(tenant_id: str, commerce_order_ref: str) -> Optional[dict[str, Any]]:
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

    return await CommerceOrderPaymentLedger().get(tenant_id, commerce_order_ref)


async def ledger_record_at(tenant_id: str, commerce_order_ref: str, as_of: str) -> Optional[dict[str, Any]]:
    """The order as the ledger knew it then: without what it first saw later."""
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

    return await CommerceOrderPaymentLedger().get_as_of(tenant_id, commerce_order_ref, as_of)


async def correlation_chains(tenant_id: str, task_refs: list[str]) -> dict[str, Optional[dict[str, Any]]]:
    from actions.agent_correlation.service import CorrelationService

    return await CorrelationService(keyring=None).chains_for_tasks(tenant_id, task_refs)


def campaign_repositories() -> Any:
    from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository
    from journeys.measurement.repositories.conversion_repo import ConversionRepository

    return SimpleNamespace(conversions=ConversionRepository(), runs=AttributionRunRepository())


def _month(at: Optional[datetime] = None) -> str:
    return (at or datetime.now(timezone.utc)).strftime("%Y-%m")


class WorkEvidenceService:
    def __init__(self, *,
                 ledger: Callable[[str, str], Awaitable[Optional[dict[str, Any]]]] = ledger_record,
                 ledger_at: Callable[[str, str, str], Awaitable[Optional[dict[str, Any]]]] = ledger_record_at,
                 chains: Callable[[str, list[str]], Awaitable[dict[str, Optional[dict[str, Any]]]]] = correlation_chains,
                 entitled: Callable[[str], Awaitable[bool]] = is_entitled,
                 meter: Callable[[str, str, dict[str, Any]], Awaitable[None]] = record_usage,
                 allowance: Optional[int] = None,
                 verify: Optional[Verifier] = check_solana_transfer) -> None:
        self.ledger, self.chains, self.entitled, self.meter = ledger, chains, entitled, meter
        self.verify, self.ledger_at = verify, ledger_at
        self.marketplace = MarketplaceTaskRepository()
        self.allowance = monthly_allowance() if allowance is None else allowance
        self.cases, self.grants, self.attempts = CaseRepository(), GrantRepository(), AttemptRepository()
        self.verdicts, self.events, self.costs = VerdictRepository(), CaseEventRepository(), CostRepository()
        self.disclosures, self.metered = DisclosureRepository(), CaseMeterRepository()

    # ------------------------------------------------------------ cases

    async def record_case(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Open a case, or record a new revision when its material scope changed."""
        case = WorkCase.from_dict({**payload, "revision": 1})
        for _ in range(20):
            current = await self.cases.get(tenant_id, case.case_id)
            if current is None:
                row = {**case.to_dict(), "revisions": [case.material()], "recorded_at": now_iso(), "row_version": 1}
                if await self.cases.insert_if_absent(case.case_id, row, tenant_id):
                    return row
                continue
            prior = WorkCase.from_dict(current)
            revisions = list(current.get("revisions") or [prior.material()])
            revision = prior.revision
            if case.material() != prior.material():
                revision, revisions = prior.revision + 1, [*revisions, case.material()]
            version = int(current.get("row_version") or 0)
            row = {**current, **_keep_erased(current, case.to_dict()), "revision": revision, "revisions": revisions,
                   "opened_at": prior.opened_at, "updated_at": now_iso(), "row_version": version + 1}
            if revision != prior.revision:
                row.pop("evaluation", None)  # it judged the previous revision; the new one is unevaluated
            if await self.cases.replace_if_matches(case.case_id, row, tenant_id, {"row_version": version}):
                return row
        raise Refused("case_contended")

    async def case(self, tenant_id: str, case_id: str) -> dict[str, Any]:
        row = await self.cases.get(tenant_id, case_id)
        if row is None:
            raise Refused("case_not_found")
        return row

    async def record_events(self, tenant_id: str, case_id: str, events: Iterable[dict[str, Any]]) -> dict[str, int]:
        await self.case(tenant_id, case_id)
        added = duplicate = 0
        reopened = False
        for raw in events:
            event = CaseEvent.from_dict({**raw, "case_id": case_id})
            reopened = reopened or event.kind == "reopened"
            if await self.events.insert_if_absent(event.event_id, {**event.to_dict(), "recorded_at": now_iso()},
                                                  tenant_id):
                added += 1
            else:
                duplicate += 1
        if reopened:
            await self._alert_reopened(tenant_id, case_id)
        return {"added": added, "duplicate": duplicate}

    async def _alert_reopened(self, tenant_id: str, case_id: str) -> None:
        """Reviews and events arrive in any order, so either may complete the picture."""
        from intelligence.agent_choice.alerts import alert_reopened_work

        await alert_reopened_work(tenant_id, case_id, verdicts=self.verdicts, events=self.events)

    # ------------------------------------------------------------ grants, attempts, verdicts, costs

    async def record_grant(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        grant = ObservedGrant.from_dict(payload)
        for _ in range(20):
            existing = await self.grants.get(tenant_id, grant.grant_id)
            if existing is None:
                # First observation: insert only if absent, so a concurrent report (say, its
                # revocation) that lands first is re-checked below rather than overwritten.
                row = {**grant.to_dict(), "recorded_at": now_iso(), "row_version": 1}
                if await self.grants.insert_if_absent(grant.grant_id, row, tenant_id):
                    return row
                continue
            # A grant is immutable once observed, except that a later revocation can arrive.
            erased = {k for k, v in existing.items() if v == ERASED_REF}
            same = {k: v for k, v in existing.items() if k in grant.to_dict() and k not in erased | {"revoked_at"}}
            if same != {k: v for k, v in grant.to_dict().items() if k not in erased | {"revoked_at"}}:
                raise Refused("grant_conflict", {"grant_id": grant.grant_id})
            if existing.get("revoked_at") or not grant.revoked_at:
                return existing  # a revocation, once recorded, is never undone by a stale report
            version = int(existing.get("row_version") or 0)
            row = {**existing, **_keep_erased(existing, grant.to_dict()), "recorded_at": now_iso(),
                   "row_version": version + 1}
            row.pop("id", None)
            guard = ({"row_version": existing["row_version"]} if "row_version" in existing
                     else {"updated_at": existing.get("updated_at")})
            if await self.grants.replace_if_matches(grant.grant_id, row, tenant_id, guard):
                return row
        raise Refused("grant_contended", {"grant_id": grant.grant_id})

    async def record_attempt(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempt = WorkAttempt.from_dict(payload)
        case = await self.case(tenant_id, attempt.case_id)
        if attempt.case_revision > int(case.get("revision") or 1):
            raise Refused("unknown_case_revision", {"revision": attempt.case_revision})
        if attempt.grant_id and await self.grants.get(tenant_id, attempt.grant_id) is None:
            raise Refused("grant_not_found", {"grant_id": attempt.grant_id})
        row = {**attempt.to_dict(), "recorded_at": now_iso(), "row_version": 1}
        if await self.attempts.insert_if_absent(attempt.attempt_id, row, tenant_id):
            return row
        for _ in range(20):
            existing = await self.attempts.get(tenant_id, attempt.attempt_id) or {}
            if (existing.get("artifact_digest") != attempt.artifact_digest
                    or existing.get("case_id") != attempt.case_id):
                raise Refused("attempt_conflict", {"attempt_id": attempt.attempt_id})
            # The same attempt reported again (an executor retry): one attempt. What it was
            # authorized under and what it did are fixed once recorded; a retry may only
            # fill a field that was empty, or report actions the first report lacked.
            changed = [k for k in IMMUTABLE_ATTEMPT_FIELDS
                       if not _empty(existing.get(k)) and not _empty(row.get(k)) and existing.get(k) != row.get(k)]
            later = {canonical_json(a) for a in row.get("actions") or []}
            if row.get("actions") and any(canonical_json(a) not in later for a in existing.get("actions") or []):
                changed.append("actions")  # a retry may add actions, never drop or rewrite one
            if changed:
                raise Refused("attempt_conflict", {"attempt_id": attempt.attempt_id, "fields": changed})
            version = int(existing.get("row_version") or 0)
            merged = {**existing,
                      **{k: v for k, v in row.items() if k != "row_version" and not _empty(v)
                         and (k not in IMMUTABLE_ATTEMPT_FIELDS or _empty(existing.get(k)))},
                      "recorded_at": existing.get("recorded_at"), "row_version": version + 1}
            if row.get("actions"):
                merged["actions"] = row["actions"]
            try:
                # The merged record must itself be a valid attempt (e.g. a later start with the
                # earlier finish kept): store nothing the evidence and report paths cannot read.
                WorkAttempt.from_dict(merged)
            except ContractError as exc:
                raise Refused("attempt_conflict", {"attempt_id": attempt.attempt_id, "reason": str(exc)}) from None
            # Compare-and-swap: a concurrent report that landed first is re-checked, never overwritten.
            # Rows recorded before versioning carry no row_version; their write stamp guards them instead.
            guard = ({"row_version": existing["row_version"]} if "row_version" in existing
                     else {"updated_at": existing.get("updated_at")})
            if await self.attempts.replace_if_matches(attempt.attempt_id, merged, tenant_id, guard):
                return merged
        raise Refused("attempt_contended", {"attempt_id": attempt.attempt_id})

    async def record_verdict(self, tenant_id: str, payload: dict[str, Any], *,
                             annotating_user: Optional[str] = None) -> dict[str, Any]:
        """A reviewer verdict. An annotation is always made by, and attributed to, the calling user."""
        if annotating_user is not None:
            # The server's clock and id: an annotation cannot be backdated or future-dated.
            payload = {**{k: v for k, v in payload.items() if k not in ("at", "verdict_id")},
                       "source": "aether_annotation", "reviewer_ref": f"user:{annotating_user}", "at": now_iso()}
        elif payload.get("source") != "case_tool":
            raise Refused("annotation_needs_named_user")
        attempt_id = str(payload.get("attempt_id") or "")
        attempt = await self.attempts.get(tenant_id, attempt_id)
        if attempt is None:
            raise Refused("attempt_not_found")
        payload = {"artifact_digest": attempt["artifact_digest"], **payload}
        payload["verdict_id"] = payload.get("verdict_id") or "rv_" + sha256_digest(
            [attempt_id, payload.get("source"), payload.get("reviewer_ref"), payload.get("at"),
             payload.get("external_ref")])[7:31]
        verdict = ReviewVerdict.from_dict(payload)
        if verdict.artifact_digest != attempt["artifact_digest"]:
            # The reviewer judged a different artifact than the one recorded for this attempt.
            raise Refused("artifact_digest_mismatch", {"recorded": attempt["artifact_digest"]})
        row = {**verdict.to_dict(), "case_id": attempt["case_id"], "recorded_at": now_iso()}
        if not await self.verdicts.insert_if_absent(verdict.verdict_id, row, tenant_id):
            return await self.verdicts.get(tenant_id, verdict.verdict_id) or row
        if verdict.verdict == "accepted":
            await self._alert_reopened(tenant_id, attempt["case_id"])
        return row

    async def record_cost(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        cost = CostRecord.from_dict(payload)
        await self.case(tenant_id, cost.case_id)
        row = {**cost.to_dict(), "recorded_at": now_iso()}
        if not await self.costs.insert_if_absent(cost.cost_id, row, tenant_id):
            existing = await self.costs.get(tenant_id, cost.cost_id) or {}
            if {k: existing.get(k) for k in cost.to_dict()} != cost.to_dict():
                raise Refused("cost_conflict", {"cost_id": cost.cost_id})
            return existing
        return row

    # ------------------------------------------------------------ evaluation

    async def _case_rows(self, tenant_id: str, case_id: str) -> dict[str, list[dict[str, Any]]]:
        return {
            "attempts": sorted(await self.attempts.list_all(tenant_id, case_id=case_id),
                               key=lambda r: (instant_key(r.get("started_at")), r.get("attempt_id") or "")),
            "verdicts": sorted(await self.verdicts.list_all(tenant_id, case_id=case_id),
                               key=lambda r: (instant_key(r.get("at")), r.get("verdict_id") or "")),
            "events": await self.events.list_all(tenant_id, case_id=case_id),
            "costs": sorted(await self.costs.list_all(tenant_id, case_id=case_id),
                            key=lambda r: (instant_key(r.get("at")), r.get("cost_id") or "")),
        }

    async def assess(self, tenant_id: str, case_id: str) -> dict[str, Any]:
        """Packet, evaluator results and scope checks for the case as recorded now (no writes)."""
        row = await self.case(tenant_id, case_id)
        case = WorkCase.from_dict(row)
        rows = await self._case_rows(tenant_id, case_id)
        ledger = await self.ledger(tenant_id, case.commerce_order_ref)
        # Provenance is per attempt: each is judged against its own task's correlation chain,
        # so one attempt's observed work can neither lend nor withdraw another's provenance.
        refs = sorted({a["task_ref"] for a in rows["attempts"] if a.get("task_ref")})
        chains = await self.chains(tenant_id, refs) if refs else {}
        packets = {ref: build_packet(case, ledger, chain=c) for ref, c in chains.items()}
        unlinked = build_packet(case, ledger, chain=None)
        # The case view follows its latest attempt on the current revision, the same attempt the
        # summaries report; with none yet it is the unlinked packet.
        current_attempts = [a for a in rows["attempts"] if int(a.get("case_revision") or 0) == case.revision]
        last = current_attempts[-1] if current_attempts else {}
        packet = packets.get(last.get("task_ref"), unlinked)
        results = []
        for raw in rows["attempts"]:
            attempt = WorkAttempt.from_dict(raw)
            own = packets.get(attempt.task_ref or "", unlinked)
            grant_row = await self.grants.get(tenant_id, attempt.grant_id) if attempt.grant_id else None
            grant = ObservedGrant.from_dict(grant_row) if grant_row else None
            current = attempt.case_revision == case.revision
            results.append({
                "attempt_id": attempt.attempt_id, "agent_ref": attempt.agent_ref,
                "case_revision": attempt.case_revision, "current_revision": current,
                "state": attempt.state, "artifact_digest": attempt.artifact_digest,
                "packet_digest": own["digest"],
                "evaluation": evaluate(own, attempt) if current else None,
                "scope": assess_scope(attempt, grant, tenant_id=tenant_id),
                "verdicts": [v for v in rows["verdicts"] if v.get("attempt_id") == attempt.attempt_id],
            })
        timing = handling_time(CaseEvent.from_dict(e) for e in rows["events"])
        return {"case": row, "packet": packet, "attempts": results, "timing": timing, "costs": rows["costs"]}

    async def evaluate_case(self, tenant_id: str, case_id: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Assess, store the result on the case, and meter the case revision once (entitled, capped)."""
        if not await self.entitled(tenant_id):
            raise Refused("not_entitled")
        result = await self.assess(tenant_id, case_id)
        case = result["case"]
        key = f"{case_id}:{case['revision']}"
        # A revision is metered once ever, in the month it was first evaluated: re-evaluating it
        # in a later month uses that month's reservation, not a new allowance slot.
        held = await self.metered.reserved_month(tenant_id, key)
        month = held or _month()
        used = await self.metered.used(tenant_id, _month())
        if dry_run:
            already = held is not None
            reason = ("no_attempts" if not result["attempts"] else "already_metered" if already
                      else "monthly_case_allowance_exceeded" if used >= self.allowance else None)
            return {"case_id": case_id, "revision": case["revision"], "would_meter": reason is None,
                    "reason": reason, "used": used, "allowance": self.allowance,
                    "packet_digest": result["packet"]["digest"]}
        if not result["attempts"]:
            raise Refused("no_attempts")
        newly = False
        if held is None:
            try:
                newly = await self.metered.meter(tenant_id, month, key, allowance=self.allowance)
            except CaseAllowanceExceeded:
                raise Refused("monthly_case_allowance_exceeded",
                              {"allowance": self.allowance, "used": used}) from None
            month = await self.metered.reserve(tenant_id, key, month)
        # One request at a time delivers a revision's usage event: the claim is a compare-and-swap
        # with a lease, so overlapping evaluations cannot both bill, and a failed delivery is retried.
        if await self.metered.claim_delivery(tenant_id, month, key):
            try:
                await self.meter(tenant_id, key, {"case_id": case_id, "revision": case["revision"],
                                                  "exception_class": case["exception_class"]})
            except BaseException:
                await self.metered.release_delivery(tenant_id, month, key)
                raise
            await self.metered.mark_delivered(tenant_id, month, key)
        stored = {"packet_digest": result["packet"]["digest"], "evaluated_at": now_iso(),
                  "summary": case_summary(result)}
        for _ in range(20):
            current = await self.case(tenant_id, case_id)
            if current.get("revision") != case["revision"]:
                break  # a newer revision arrived meanwhile; its own evaluation will be stored
            version = int(current.get("row_version") or 0)
            if await self.cases.replace_if_matches(case_id, {**current, "evaluation": stored,
                                                             "row_version": version + 1}, tenant_id,
                                                   {"row_version": version}):
                break
        return {**result, "metered": newly}

    # ------------------------------------------------------------ marketplace (read-only)

    async def sync_agenc(self, tenant_id: str, batch: SourceBatch, *, wallets: list[str],
                         chain_checks: bool) -> dict[str, Any]:
        """Store the tenant's own AgenC tasks from one read, deduplicated, receipts graded.

        Only tasks created by one of ``wallets`` are kept. A task already stored in
        the same state is a duplicate and is not rewritten, except that a receipt
        still ``claimed`` is re-checked against the chain.
        """
        if not wallets:
            raise Refused("wallets_required")
        mine, foreign = owned(batch.tasks, wallets)
        stored = duplicates = invalid = stale = 0
        for raw in mine:
            try:
                record = normalize_task(raw, fetched_at=batch.fetched_at, label=batch.label, fixture=batch.fixture)
            except AgencError:
                invalid += 1
                continue
            outcome = await self._store_task(tenant_id, record, chain_checks=chain_checks)
            stored += outcome == "stored"
            duplicates += outcome == "duplicate"
            stale += outcome == "stale"
        return {"source": "agenc", "fixture": batch.fixture, "stored": stored, "duplicates": duplicates,
                "stale": stale, "skipped_other_creators": foreign, "invalid": invalid}

    async def _store_task(self, tenant_id: str, record: dict[str, Any], *, chain_checks: bool) -> str:
        """Store one snapshot unless it is a duplicate or older than the stored one; compare-and-swap."""
        corroborated: Optional[dict[str, Any]] = None
        for _ in range(20):
            current = await self.marketplace.get(tenant_id, record["task_ref"])
            if current and instant_key(record.get("source_updated_at")) < instant_key(current.get("source_updated_at")):
                return "stale"  # an older indexer snapshot never rolls back newer task evidence
            if current and current.get("event_key") == record["event_key"] and \
                    (current.get("receipt") or {}).get("verification") != "claimed":
                return "duplicate"
            if corroborated is None:
                corroborated = await corroborate(tenant_id, record, chain_checks=chain_checks, verify=self.verify)
            row = corroborated
            if current and current.get("subject_erased"):
                row = _keep_erased_task(current, row)
            if current and current.get("event_key") == row["event_key"] and current.get("receipt") == row["receipt"]:
                return "duplicate"
            if current is None:
                if await self.marketplace.insert_if_absent(record["task_ref"],
                                                           {**row, "recorded_at": now_iso(), "row_version": 1},
                                                           tenant_id):
                    return "stored"
                continue
            version = current.get("row_version")
            guard = ({"row_version": version} if version is not None
                     else {"updated_at": current["updated_at"]} if current.get("updated_at") else {})
            if await self.marketplace.replace_if_matches(
                    record["task_ref"], {**row, "recorded_at": now_iso(), "row_version": int(version or 0) + 1},
                    tenant_id, guard):
                return "stored"
        raise Refused("task_contended", {"task_ref": record["task_ref"]})

    async def marketplace_tasks(self, tenant_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        rows = await self.marketplace.list(tenant_id, limit=limit)
        rows.sort(key=lambda r: (r.get("source_updated_at") or "", r.get("task_ref") or ""), reverse=True)
        return [{k: v for k, v in r.items() if k not in ("tenant_id", "id")} for r in rows]

    # ------------------------------------------------------------ scorecard and exports

    async def scorecard(self, tenant_id: str, *, since: Optional[str] = None,
                        until: Optional[str] = None, as_of: Optional[str] = None) -> dict[str, Any]:
        """The pilot gates, and whether acceptances lasted as the record stood at ``as_of`` (now by default)."""
        now = datetime.now(timezone.utc)
        known = min(parse_time(as_of, "as_of"), now) if as_of else now
        start = parse_time(since, "since") if since else None
        end = parse_time(until, "until") if until else None
        rows = await self.cases.list_all(tenant_id)
        in_window = [r for r in rows if (start is None or parse_time(r["opened_at"], "opened_at") >= start)
                     and (end is None or parse_time(r["opened_at"], "opened_at") < end)]
        agent = [r for r in in_window if r.get("cohort", "agent") == "agent"]
        baseline = [r for r in in_window if r.get("cohort") == "baseline"]
        reviews = await self._live_reviews(tenant_id)
        live = await self._live_state(tenant_id, agent)
        summaries = [_with_live_review(live[r["case_id"]], reviews) for r in agent]
        base_minutes = []
        for r in baseline:
            events = await self.events.list_all(tenant_id, case_id=r["case_id"])
            timing = handling_time(CaseEvent.from_dict(e) for e in events)
            if timing["status"] == "measured" and timing["active_minutes"] is not None:
                base_minutes.append(timing["active_minutes"])
        costs = await self.costs.list_all(tenant_id)
        case_of = {row["attempt_id"]: row["case_id"] for row in await self.attempts.list_all(tenant_id)}
        history = case_history(await self.events.list_all(tenant_id), [v for found in reviews.values() for v in found], case_of, as_of=known)
        opened = {r["case_id"]: r["opened_at"] for r in agent if parse_time(r["opened_at"], "opened_at") <= known}
        kept = durable_acceptance(opened, history, as_of=known)
        return {
            **scorecard(summaries, costs=costs, baseline_minutes=base_minutes,
                        window={"since": since, "until": until} if since or until else None),
            "durable": kept,
            "cost_per_durable_resolution": cost_per_durable_resolution(
                kept, [cost for cost in costs if parse_time(cost["at"], "cost at") <= known])}

    async def outcomes(self, tenant_id: str, *, by: str, campaign_id: Optional[str] = None, since: Optional[str] = None,
                       until: Optional[str] = None, as_of: Optional[str] = None) -> dict[str, Any]:
        """Agent cases by harness, model, agent or campaign, or those about one campaign's orders."""
        if by not in DIMENSIONS:
            raise Refused("unknown_grouping", {"by": by, "allowed": list(DIMENSIONS)})
        now = datetime.now(timezone.utc)
        known = min(parse_time(as_of, "as_of"), now) if as_of else now
        start = parse_time(since, "since") if since else None
        end = parse_time(until, "until") if until else None
        cases = [r for r in await self.cases.list_all(tenant_id) if r.get("cohort", "agent") == "agent"
                 and (start is None or parse_time(r["opened_at"], "opened_at") >= start)
                 and (end is None or parse_time(r["opened_at"], "opened_at") < end)
                 and parse_time(r["opened_at"], "opened_at") <= known]
        refs = sorted({r["commerce_order_ref"] for r in cases})
        orders = {ref: row for ref in refs if (row := await (
            self.ledger_at(tenant_id, ref, known.isoformat()) if as_of else self.ledger(tenant_id, ref)))}
        credited: dict[str, set[str]] = {}
        if by == "campaign" or campaign_id:
            credited = await self._campaigns_of(tenant_id, orders)
        if campaign_id:
            cases = [r for r in cases if campaign_id in credited.get(r["commerce_order_ref"], ())]
        ids = {r["case_id"] for r in cases}
        attempts = [a for a in await self.attempts.list_all(tenant_id)
                    if a["case_id"] in ids and parse_time(a["started_at"], "started_at") <= known]
        values: dict[str, set[Optional[str]]] = {case_id: set() for case_id in ids}
        if by == "campaign":
            values = {r["case_id"]: credited.get(r["commerce_order_ref"], set()) for r in cases}
        else:
            used = await self._models_of_runs(tenant_id, known if as_of else None) if by == "model" and any(not a.get("model") for a in attempts) else {}
            for a in attempts:
                named = a["agent_ref"] if by == "agent" else a.get(by)
                values[a["case_id"]] |= {named} if named else used.get(a.get("task_ref")) or used.get(a.get("trace_id")) or {None}
        verdicts = [v for v in await self.verdicts.list_all(tenant_id) if v.get("attempt_id")]
        history = case_history(await self.events.list_all(tenant_id), verdicts, {a["attempt_id"]: a["case_id"] for a in attempts}, as_of=known)
        kept = durable_acceptance({r["case_id"]: r["opened_at"] for r in cases}, history, as_of=known)
        costs = [c for c in await self.costs.list_all(tenant_id) if parse_time(c["at"], "cost at") <= known]
        found = by_group(cases, values, kept, costs, orders)
        shared = sum(len(credited.get(r["commerce_order_ref"], ())) > 1 for r in cases)
        return {"by": by, "as_of": kept["as_of"], "campaign_id": campaign_id,
                "shared_with_other_campaigns": shared if credited or campaign_id else None, **found}

    async def _campaigns_of(self, tenant_id: str, orders: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
        """Order reference → campaigns with an active credit. The shop and its own order number must both match."""
        ref_of = {(o["provider"], o["providerOrderId"]): ref for ref, row in orders.items()
                  if (o := row.get("order")) and o.get("provider") and o.get("providerOrderId")}
        if not ref_of:
            return {}
        repos = campaign_repositories()
        conversions = await repos.conversions.list_by_orders(tenant_id, sorted({number for _, number in ref_of}))
        order_of = {str(c["conversion_id"]): ref for c in conversions
                    if (ref := ref_of.get((str(c.get("conversion_source") or "").lower(), str(c.get("order_id")))))}
        found: dict[str, set[str]] = {}
        for credit in await repos.runs.list_active_credits_for_conversions(tenant_id, sorted(order_of)):
            if credit.get("campaign_id"):
                found.setdefault(order_of[str(credit["conversion_id"])], set()).add(str(credit["campaign_id"]))
        return found

    async def _models_of_runs(self, tenant_id: str, known: Optional[datetime] = None) -> dict[Optional[str], set[Optional[str]]]:
        """The models that each recorded run used, for attempts that name none themselves; with ``known``, by then."""
        from value.economic import ai_aggregation

        found: dict[Optional[str], set[Optional[str]]] = {}
        for fact in await ai_aggregation.list_facts(tenant_id):
            seen = coerce_utc_lenient(fact.get("observed_at")) if known else None
            if known and (seen is None or seen > known):
                continue
            if fact.get("workflow_run_id") and fact.get("model"):
                found.setdefault(str(fact["workflow_run_id"]), set()).add(str(fact["model"]))
        return found

    async def _live_reviews(self, tenant_id: str) -> dict[str, list[dict[str, Any]]]:
        """Verdicts per attempt as recorded now: a review that arrives after evaluation still counts."""
        grouped: dict[str, list[dict[str, Any]]] = {}
        for v in await self.verdicts.list_all(tenant_id):
            if v.get("attempt_id"):
                grouped.setdefault(v["attempt_id"], []).append(v)
        return grouped

    async def _live_state(self, tenant_id: str, case_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Each case's report row with the evidence recorded since evaluation applied.

        The stored summary is what evaluation saw. Attempts, actions and case-tool events can
        arrive later, so reports rebuild from what is recorded now: scope totals over every
        attempt and grant; for a revision with work recorded (evaluated or not), its latest current attempt (an attempt
        recorded after evaluation replaces the one judged, and the evaluator's verdict and
        packet fields, which belonged to the earlier attempt, are cleared until re-evaluation)
        and its handling time from the case events as recorded now.
        """
        grants: dict[str, Optional[ObservedGrant]] = {}
        by_case: dict[str, list[tuple[WorkAttempt, dict[str, Any]]]] = {}
        for raw in await self.attempts.list_all(tenant_id):
            attempt = WorkAttempt.from_dict(raw)
            if attempt.grant_id and attempt.grant_id not in grants:
                grant_row = await self.grants.get(tenant_id, attempt.grant_id)
                grants[attempt.grant_id] = ObservedGrant.from_dict(grant_row) if grant_row else None
            scope = assess_scope(attempt, grants.get(attempt.grant_id or ""), tenant_id=tenant_id)
            by_case.setdefault(attempt.case_id, []).append((attempt, scope))
        out: dict[str, dict[str, Any]] = {}
        for r in case_rows:
            case_id = r["case_id"]
            attempts = sorted(by_case.get(case_id, []),
                              key=lambda p: (instant_key(p[0].started_at), p[0].attempt_id))
            row: dict[str, Any] = {**(_current_summary(r) or {"case_id": case_id, "attempts": 0}),
                                   "out_of_scope_actions": sum(int(sc["out_of_scope_actions"]) for _, sc in attempts),
                                   "cross_tenant_actions": sum(int(sc["cross_tenant_actions"]) for _, sc in attempts)}
            revision = int(r.get("revision") or 1)
            current = [(a, sc) for a, sc in attempts if a.case_revision == revision]
            if current or _current_summary(r) is not None:
                last, last_scope = current[-1] if current else (None, {})
                row.update({"attempts": len(current), "superseded_attempts": len(attempts) - len(current),
                            "revision": revision, "exception_class": r.get("exception_class"),
                            "timed_out": any(a.state == "timed_out" for a, _ in attempts),
                            "scope_verdict": last_scope.get("verdict")})
                if last is not None and last.attempt_id != row.get("last_attempt_id"):
                    # Work the stored evaluation did not judge (a later attempt, or a revision not yet
                    # evaluated at all): its review counts, its provenance is unassessed, so the evidence
                    # it needs still counts as required, none of it as present, until (re-)evaluation.
                    required = int((row.get("coverage") or {}).get("required") or 0)
                    row.update({"last_attempt_id": last.attempt_id, "evaluator_verdict": None,
                                "review_verdict": None, "review_source": None, "evidence_class": None,
                                "coverage": {"required": required, "present": 0}, "packet_digest": None,
                                "needs_evaluation": True})
                events = await self.events.list_all(tenant_id, case_id=case_id)
                timing = handling_time(CaseEvent.from_dict(e) for e in events)
                row.update({"active_minutes": timing.get("active_minutes"), "timing_status": timing.get("status"),
                            "reopened": timing.get("reopened")})
            out[case_id] = row
        return out

    async def export_json(self, tenant_id: str, case_id: str) -> dict[str, Any]:
        result = await self.assess(tenant_id, case_id)
        body = {"export_version": 1, "case": _public_case(result["case"]), "packet": result["packet"],
                "attempts": result["attempts"], "timing": result["timing"], "costs": result["costs"]}
        return {**body, "digest": sha256_digest(body)}

    async def export_csv(self, tenant_id: str) -> str:
        rows = await self.cases.list_all(tenant_id)
        out = io.StringIO()
        fields = ["case_id", "revision", "cohort", "exception_class", "evidence_class", "opened_at", "attempts",
                  "evaluator_verdict", "review_verdict", "review_source", "scope_verdict", "active_minutes", "coverage_present",
                  "coverage_required", "out_of_scope_actions", "cross_tenant_actions", "packet_digest"]
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        reviews = await self._live_reviews(tenant_id)
        live = await self._live_state(tenant_id, rows)
        for r in sorted(rows, key=lambda r: (r.get("opened_at") or "", r.get("case_id") or "")):
            current = _current_summary(r)
            s = _with_live_review(live[r["case_id"]], reviews)
            writer.writerow({k: _csv_safe(v) for k, v in {
                "case_id": r["case_id"], "revision": r.get("revision"), "cohort": r.get("cohort", "agent"),
                "exception_class": r.get("exception_class"), "evidence_class": s.get("evidence_class"),
                "opened_at": r.get("opened_at"), "attempts": s.get("attempts", 0),
                "evaluator_verdict": s.get("evaluator_verdict"), "review_verdict": s.get("review_verdict"),
                "review_source": s.get("review_source"), "scope_verdict": s.get("scope_verdict"), "active_minutes": s.get("active_minutes"),
                "coverage_present": (s.get("coverage") or {}).get("present"),
                "coverage_required": (s.get("coverage") or {}).get("required"),
                "out_of_scope_actions": s.get("out_of_scope_actions"),
                "cross_tenant_actions": s.get("cross_tenant_actions"),
                "packet_digest": s.get("packet_digest") if current else None}.items()})
        return out.getvalue()

    async def authorize_disclosure(self, tenant_id: str, case_id: str, *, authorized_by: str,
                                   audience: str, purpose: str) -> dict[str, Any]:
        """Record the tenant's authorization to release a signed summary, then sign it."""
        key = os.getenv("WORK_EVIDENCE_SIGNING_KEY", "")
        if not key:
            raise Refused("signing_unavailable")
        exported = await self.export_json(tenant_id, case_id)
        summary = signed_summary_body(exported, audience=audience)
        disclosure_id = "wd_" + sha256_digest([case_id, audience, purpose, exported["digest"]])[7:31]
        row = {"disclosure_id": disclosure_id, "case_id": case_id, "audience": audience, "purpose": purpose,
               "authorized_by": authorized_by, "authorized_at": now_iso(), "summary_digest": sha256_digest(summary)}
        await self.disclosures.put(tenant_id, disclosure_id, row)
        signature = hmac.new(key.encode("utf-8"), canonical_json(summary).encode("utf-8"), hashlib.sha256).hexdigest()
        return {"disclosure_id": disclosure_id, "summary": summary,
                "signature": {"alg": "HS256", "key_id": os.getenv("WORK_EVIDENCE_SIGNING_KEY_ID", "default"),
                              "value": signature}}


def signed_summary_body(exported: dict[str, Any], *, audience: str) -> dict[str, Any]:
    """The minimal evidence summary: digests and verdicts, no amounts, references or people."""
    case = exported["case"]
    # Same rule as ``case_summary``: a superseded revision's acceptance is never signed under the current one.
    current = [a for a in exported["attempts"] if a.get("current_revision")]
    last = current[-1] if current else {}
    review, source = review_of(last.get("verdicts") or [])
    return {"summary_version": 1, "audience": audience, "case_id": case["case_id"], "revision": case["revision"],
            "exception_class": case["exception_class"], "evidence_class": exported["packet"].get("evidence_class"),
            "packet_digest": exported["packet"]["digest"], "export_digest": exported["digest"],
            "evaluator_verdict": (last.get("evaluation") or {}).get("verdict"), "review_verdict": review,
            "review_source": source, "scope_verdict": (last.get("scope") or {}).get("verdict"),
            "active_minutes": exported["timing"].get("active_minutes")}


def review_of(verdicts: Iterable[dict[str, Any]]) -> tuple[Optional[str], Optional[str]]:
    """The reviewer decision for one attempt: the newest case-tool verdict; an Aether
    annotation only when the case tool recorded none (and labelled as such)."""
    rows = list(verdicts)
    for source in ("case_tool", "aether_annotation"):
        mine = sorted((v for v in rows if v.get("source") == source),
                      key=lambda v: (instant_key(v.get("at")), v.get("verdict_id") or ""))
        if mine:
            return mine[-1]["verdict"], source
    return None, None


def _with_live_review(summary: dict[str, Any], reviews: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    attempt_id = summary.get("last_attempt_id")
    if not attempt_id:
        return summary
    verdict, source = review_of(reviews.get(attempt_id, []))
    return {**summary, "review_verdict": verdict, "review_source": source}


def _keep_erased_task(stored: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    kept = {**record, **_keep_erased(stored, {k: record.get(k) for k in record if k != "settlement"}),
            "subject_erased": True}
    settlement, prior = record.get("settlement"), stored.get("settlement") or {}
    if isinstance(settlement, dict) and prior.get("payer") == ERASED_REF:
        kept["settlement"] = {**settlement, "payer": ERASED_REF}
    return kept


def case_summary(result: dict[str, Any]) -> dict[str, Any]:
    """One row for the scorecard and the CSV report, from ``assess`` output."""
    case, packet, attempts = result["case"], result["packet"], result["attempts"]
    # Acceptance describes work on the current scope only; attempts on a superseded revision
    # stay in the evidence view (and their actions still count against the scope gates).
    current = [a for a in attempts if a.get("current_revision")]
    last = current[-1] if current else {}
    review, source = review_of(last.get("verdicts") or [])
    return {
        "case_id": case["case_id"], "last_attempt_id": last.get("attempt_id"), "review_source": source,
        "revision": case["revision"], "exception_class": case["exception_class"],
        "evidence_class": packet.get("evidence_class"), "attempts": len(current),
        "superseded_attempts": len(attempts) - len(current),
        "evaluator_verdict": (last.get("evaluation") or {}).get("verdict"), "review_verdict": review,
        "scope_verdict": (last.get("scope") or {}).get("verdict"),
        "out_of_scope_actions": sum(int(a["scope"]["out_of_scope_actions"]) for a in attempts),
        "cross_tenant_actions": sum(int(a["scope"]["cross_tenant_actions"]) for a in attempts),
        "timed_out": any(a.get("state") == "timed_out" for a in attempts),
        "active_minutes": result["timing"].get("active_minutes"), "timing_status": result["timing"].get("status"),
        "reopened": result["timing"].get("reopened"),
        "coverage": packet.get("coverage"), "packet_digest": packet.get("digest"),
    }


def _current_summary(case_row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The stored evaluation summary, only when it judged the case's current revision."""
    summary = (case_row.get("evaluation") or {}).get("summary")
    if not summary or summary.get("revision") != case_row.get("revision"):
        return None
    return summary


def _empty(value: Any) -> bool:
    return value in (None, "", [], {})


def _keep_erased(stored: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """``incoming`` with every field the stored row holds as ``[erased]`` left erased (a replay never restores a person)."""
    return {k: (ERASED_REF if stored.get(k) == ERASED_REF else v) for k, v in incoming.items()}


def _public_case(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in WorkCase.from_dict(row).to_dict()}


def _csv_safe(value: Any) -> str:
    """Spreadsheet-safe: a cell never starts with a formula character."""
    text_value = "" if value is None else str(value)
    return "'" + text_value if text_value[:1] in ("=", "+", "-", "@", "\t", "\r") else text_value


__all__ = ["DEFAULT_MONTHLY_CASES", "Refused", "USAGE_EVENT", "WorkEvidenceService", "case_summary",
           "is_entitled", "review_of", "monthly_allowance", "record_usage", "signed_summary_body"]
