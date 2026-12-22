"""Origin coverage: for a time window, how much of each request's origin is known.

Counts, per hop kind, the identity-field state of every request (an
application entry and the chain behind it), plus the gaps that matter most:
no initiation, unknown user, children with no model of their own, replayed
receipts, and registry labels that resolved to nothing (so they can be added).
Resolution is bounded: at most ``MAX_ENTRIES`` requests and ``MAX_READS_PER_CALL``
store reads per call, beyond either of which the result says ``sampled``.
A chain the resolver cut off (hop limit, read budget, truncated candidates)
counts under ``chains_truncated``: the hops it never reached are
``unresolved``, not ``missing``, and it adds nothing to ``no_initiation`` or
``user_unknown``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional

from actions.origin.resolver import HOP_ORDER, IDENTITY_FIELD, resolve_chain
from shared.agents.name_registry import resolve_agent_name
from shared.common.common import utc_now
from shared.temporal.instant import coerce_utc_lenient

MAX_ENTRIES = 5000
MAX_SCAN = 50_000
#: Store reads spent resolving chains in one call (each chain is itself capped
#: by the resolver's per-chain budget).
MAX_READS_PER_CALL = 250_000
PAGE = 500
MAX_WINDOW = timedelta(days=31)
DEFAULT_WINDOW = timedelta(days=7)
#: Resolver gaps that mean the chain was not fully walked.
TRUNCATION_GAPS = frozenset({"hop_limit", "read_budget", "candidates_truncated"})


def parse_window(start: Optional[str], end: Optional[str], *, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """Parse ``from``/``to``; raises ``ValueError`` on a bad or oversized window."""
    def parse(value: Optional[str]) -> Optional[datetime]:
        if value is None or value == "":
            return None
        parsed = coerce_utc_lenient(value)
        if parsed is None:
            raise ValueError(f"not an ISO-8601 instant: {value!r}")
        return parsed

    to = parse(end) or (now or utc_now())
    frm = parse(start) or (to - DEFAULT_WINDOW)
    if frm >= to:
        raise ValueError("from must be before to")
    if to - frm > MAX_WINDOW:
        raise ValueError("the window may be at most 31 days")
    return frm, to


async def origin_coverage(tenant_id: str, *, start: datetime, end: datetime, caller_is_admin: bool,
                          records_repo=None) -> dict[str, Any]:
    if records_repo is None:
        from actions.origin.repository import OriginRecordRepository

        records_repo = OriginRecordRepository()

    by_hop: dict[str, Counter] = defaultdict(Counter)
    labels: Counter = Counter()
    counts = Counter()
    considered = 0
    reads = 0
    sampled = False
    scanned = 0
    covered: set[str] = set()
    before: Optional[tuple[str, str]] = None

    while scanned < MAX_SCAN and not sampled:
        page = await records_repo.find_page_desc({"tenant_id": tenant_id, "kind": "application_entry"},
                                                 before=before, limit=PAGE)
        if not page:
            break
        scanned += len(page)
        before = (str(page[-1].get("created_at") or ""), str(page[-1].get("id") or ""))
        for row in page:
            occurred = coerce_utc_lenient(row.get("occurred_at"))
            if occurred is None or not (start <= occurred < end) or row["record_id"] in covered:
                continue
            if considered >= MAX_ENTRIES or reads >= MAX_READS_PER_CALL:
                sampled = True
                break
            considered += 1
            if (row.get("receipt_check") or {}).get("replayed"):
                counts["receipts_replayed"] += 1
            chain = await resolve_chain(tenant_id, row["record_id"], caller_is_admin=caller_is_admin,
                                        records_repo=records_repo)
            reads += chain.reads if chain else 1
            data = chain.to_dict() if chain else {"hops": [], "effects": [], "gaps": []}
            truncated = any(g["type"] in TRUNCATION_GAPS for g in data.get("gaps", []))
            if truncated:
                counts["chains_truncated"] += 1
            covered.update(h["record_id"] for h in data["hops"] if h["kind"] == "application_entry")
            kinds = {h["kind"] for h in data["hops"]}
            for kind in HOP_ORDER:
                if kind not in kinds:
                    by_hop[kind]["unresolved" if truncated else "missing"] += 1
            for hop in data["hops"]:
                by_hop[hop["kind"]][hop["fields"][IDENTITY_FIELD[hop["kind"]]]["state"]] += 1
                if hop["kind"] == "run" and hop["fields"]["child_task"]["value"] is not None \
                        and hop["fields"]["model"]["state"] == "unknown":
                    counts["child_model_unknown"] += 1
                if hop["kind"] == "initiation" and hop["fields"]["product"]["state"] == "unknown":
                    label = resolve_agent_name(client_name=hop["fields"]["producer"]["value"]).reported_label
                    if label:
                        labels[label] += 1
            for effect in data["effects"]:
                by_hop["effect"][effect["fields"]["result"]["state"]] += 1
            initiations = [h for h in data["hops"] if h["kind"] == "initiation"]
            if truncated and not initiations:
                continue  # the initiation may lie beyond the limit: unresolved, not absent
            if not initiations:
                counts["no_initiation"] += 1
            if not any(h["fields"]["user"]["state"] == "confirmed" for h in initiations):
                counts["user_unknown"] += 1
        if len(page) < PAGE:
            break

    return {
        "window": {"from": start.isoformat(), "to": end.isoformat(),
                   "days": round((end - start).total_seconds() / 86400, 3)},
        "entries_considered": considered,
        "sampled": sampled or scanned >= MAX_SCAN,
        "by_hop": {kind: dict(counter) for kind, counter in by_hop.items()},
        "no_initiation": counts["no_initiation"],
        "user_unknown": counts["user_unknown"],
        "child_model_unknown": counts["child_model_unknown"],
        "receipts_replayed": counts["receipts_replayed"],
        "chains_truncated": counts["chains_truncated"],
        "unknown_labels": [{"label": label, "count": n} for label, n in labels.most_common(20)],
    }


__all__ = ["MAX_ENTRIES", "origin_coverage", "parse_window"]
