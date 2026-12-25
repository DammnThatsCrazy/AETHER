"""What is on record about the exact transfers of a trace: disputes, risk findings and what could explain them.

A transfer is found by the ID its path keeps, so a second transfer between the same two never stands in for
it. A dispute is placed only on a transfer that names the same purchase event. One that lies on several paths
is counted once. An account beside a disputed one gets no finding of its own. A path says that money could
have moved on; it never says that the later payment used the earlier money.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Optional, Sequence

MAX_ONE_TO_MANY = 3         # payees of one account before it is named as a possible common source
FINDINGS_PER_ACCOUNT = 20
PATHS_BACK = 200


def edges_of(path: Mapping[str, Any]) -> list[tuple[str, str, Optional[str]]]:
    """Each step of a path: who paid, who was paid, and the transfer, or None on a path kept before IDs were."""
    nodes, ids = list(path.get("path_nodes") or []), list(path.get("path_edges") or [])
    if len(ids) != len(nodes) - 1:
        ids = [None] * max(len(nodes) - 1, 0)
    return list(zip(nodes, nodes[1:], ids))


async def transfers_on(tenant_id: str, steps: Sequence[tuple[str, str, Optional[str]]], *, repo: Any = None,
                       limit: int = 2) -> tuple[list[dict[str, Any]], Optional[str]]:
    """The transfer of each step in order, or why they cannot be named. Never a guess between two."""
    if repo is None:
        from repositories.repos import TransferRepository

        repo = TransferRepository()
    named = [ref for _, _, ref in steps if ref]
    by_id = {row.get("transfer_id") or row.get("id"): row for row in await repo.by_ids(tenant_id, named)} if named else {}
    found = []
    for src, dst, ref in steps:
        if ref:
            row = by_id.get(ref)
            if row is None:
                return [], "financial_transfer_edge_missing"
            if (row.get("from_entity_id"), row.get("to_entity_id")) != (src, dst):
                return [], "financial_transfer_edge_mismatch"
        else:
            rows = await repo.find_many(filters={"tenant_id": tenant_id, "from_entity_id": src, "to_entity_id": dst}, limit=limit)
            if len(rows) != 1:
                return [], "financial_transfer_edge_ambiguous" if rows else "financial_transfer_edge_missing"
            row = rows[0]
        found.append(row)
    return found, None


def _money(value: Any) -> Optional[Decimal]:
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return abs(amount) if amount.is_finite() else None


def _sum(rows: Iterable[tuple[str, Optional[Decimal]]]) -> dict[str, Optional[str]]:
    """Per currency or asset, None where one amount is unreadable. Different ones are never added."""
    totals: dict[str, Optional[Decimal]] = {}
    for unit, amount in rows:
        before = totals.get(unit, Decimal(0))
        totals[unit] = None if before is None or amount is None else before + amount
    return {unit: None if total is None else format(total, "f") for unit, total in sorted(totals.items())}


def place(paths: Sequence[Mapping[str, Any]], transfers: Mapping[str, Mapping[str, Any]], *, conversions: Sequence[Mapping[str, Any]] = (),
          disputes: Sequence[Mapping[str, Any]] = (), findings: Sequence[Mapping[str, Any]] = (),
          together: Optional[Mapping[str, Any]] = None, partial: bool = False) -> dict[str, Any]:
    """``findings``: risk signals about the accounts. ``together``: what the spread of trades says about them."""
    on_paths: dict[str, list[str]] = defaultdict(list)
    for path in paths:
        for _, _, ref in edges_of(path):
            if ref and path["id"] not in on_paths[ref]:
                on_paths[ref].append(path["id"])
    event_of = {str(c["conversion_id"]): str(c["source_event_id"]) for c in conversions}
    moved_for: dict[str, list[str]] = defaultdict(list)
    for ref, row in transfers.items():
        if row.get("attributed_event_id"):
            moved_for[str(row["attributed_event_id"])].append(ref)
    placed = []
    for dispute in {str(d["adjustment_id"]): d for d in disputes}.values():
        refs = sorted(moved_for.get(event_of.get(str(dispute.get("conversion_id")), ""), []))
        if refs:
            placed.append({
                "id": str(dispute["adjustment_id"]), "amount": format(_money(dispute.get("amount")) or Decimal(0), "f")
                if _money(dispute.get("amount")) is not None else None, "currency": dispute.get("currency"),
                "at": str(dispute.get("occurred_at") or ""), "transfers": refs,
                "paths": sorted({path for ref in refs for path in on_paths[ref]})})
    accounts = dict.fromkeys(node for path in paths for node in path.get("path_nodes") or [])
    own: dict[str, list[dict[str, Any]]] = {account: [] for account in accounts}
    for finding in findings:
        if finding.get("subject_kind") == "entity" and finding.get("subject_id") in own:
            refs = [ref.get("id") for ref in finding.get("evidence_refs") or [] if isinstance(ref, Mapping)]
            own[finding["subject_id"]].append({
                "id": finding.get("signal_id"), "about": finding.get("risk_dimension"), "claim": finding.get("claim_state"),
                "source": finding.get("source"), "transfers": sorted(ref for ref in refs if ref in transfers), "evidence": refs})
    return {
        "transfers": [{
            "id": ref, "from": row.get("from_entity_id"), "to": row.get("to_entity_id"), "asset": row.get("asset_id"), "amount": row.get("amount"),
            "at": row.get("occurred_at"), "on_chain": row.get("tx_hash"), "paths": on_paths[ref],
            "disputes": [d["id"] for d in placed if ref in d["transfers"]],
        } for ref, row in transfers.items()],
        "disputes": placed,
        "accounts": [{"id": account, "findings": found} for account, found in own.items()],
        # Different things, so they are never added to each other.
        "moved": _sum((str(row.get("asset_id")), _money(row.get("amount"))) for row in transfers.values()),
        "disputed": _sum((str(d["currency"]), _money(d["amount"]) if d["amount"] is not None else None) for d in placed),
        "loss": None, "loss_reason": "a_dispute_is_not_a_final_loss" if placed else "nothing_disputed_on_record",
        "same_money": "not_known",
        "explanations": _explanations(paths, transfers, on_paths, together, partial),
    }


def _explanations(paths: Sequence[Mapping[str, Any]], transfers: Mapping[str, Mapping[str, Any]], on_paths: Mapping[str, list[str]],
                  together: Optional[Mapping[str, Any]], partial: bool) -> list[dict[str, Any]]:
    """What could be behind the pattern. Several can hold at once, and none is chosen."""
    none = "not_known" if partial else "not_found"
    circles = [path["id"] for path in paths if path.get("contains_cycle")]
    payees: dict[str, set[str]] = defaultdict(set)
    for row in transfers.values():
        payees[str(row.get("from_entity_id"))].add(str(row.get("to_entity_id")))
    common = sorted(who for who, paid in payees.items() if len(paid) >= MAX_ONE_TO_MANY)
    answer = [{"kind": "circular_funding", "state": "found" if circles else none, "evidence": circles},
              {"kind": "one_common_source", "state": "found" if common else none, "evidence": common}]
    for kind in ("coordinated_activity", "same_market_move"):
        if together is None or together.get("state") != "read":
            answer.append({"kind": kind, "state": (together or {}).get("state", "not_checked"), "evidence": []})
        else:
            answer.append({"kind": kind, "state": "found" if together.get(kind) else "not_found", "evidence": list(together.get(kind) or [])})
    return answer


async def moved_together(tenant: Any, accounts: Iterable[str], *, store: Any = None, runs: int = 5) -> dict[str, Any]:
    """Whether the newest saved propagation runs show some of these accounts trading together, and how.

    Reads only what the caller may read there: without those permissions the answer is ``not_permitted``."""
    from config.settings import settings
    from shared.auth.auth import Permissions
    from shared.common.common import ForbiddenError

    if not settings.social360.propagation_lens_enabled:
        return {"state": "not_checked"}
    try:
        tenant.require_permission(Permissions.ANALYTICS)
        tenant.require_permission(Permissions.DERIVATIVES_READ)
    except ForbiddenError:
        return {"state": "not_permitted"}
    if store is None:
        from intelligence.propagation.runs import PropagationRunStore

        store = PropagationRunStore()
    accounts, found, read = set(accounts), {"coordinated_activity": [], "same_market_move": []}, 0
    for listed in (await store.list(tenant.tenant_id))[:runs]:
        run = await store.get(tenant.tenant_id, listed["run_id"])
        if run is None or run["withheld"]:
            continue
        read += 1
        for episode in run["run"].get("episodes") or []:
            if len(accounts & {a.get("subject_id") for a in episode.get("adopters") or []}) < 2:
                continue
            kind = {"coordinated": "coordinated_activity", "organic": "same_market_move"}.get(str(episode.get("classification")))
            if kind and episode["episode_id"] not in found[kind]:
                found[kind].append(episode["episode_id"])
    return {"state": "read" if read else "not_checked", **found}


async def paths_holding(tenant_id: str, ref: str) -> dict[str, Any]:
    """The paths that hold a record's transfers. ``ref``: a transfer, purchase event, dispute or risk finding."""
    from intelligence.risk360.store import RiskSignalRepository
    from journeys.measurement.repositories.adjustment_repo import AdjustmentRepository
    from journeys.measurement.repositories.conversion_repo import ConversionRepository
    from repositories.repos import FlowTracePathRepository, TransferRepository

    transfers = TransferRepository()
    kind, found = "transfer", await transfers.by_ids(tenant_id, [ref])
    if not found:
        kind, found = "purchase", await transfers.find_many(filters={"tenant_id": tenant_id, "attributed_event_id": ref}, limit=PATHS_BACK)
    if not found and (dispute := await AdjustmentRepository().get(tenant_id, ref)):
        kind, conversion = "dispute", await ConversionRepository().get(tenant_id, str(dispute["conversion_id"]))
        event = (conversion or {}).get("source_event_id")
        found = await transfers.find_many(filters={"tenant_id": tenant_id, "attributed_event_id": event}, limit=PATHS_BACK) if event else []
    elif not found and (finding := await RiskSignalRepository().find_many(filters={"tenant_id": tenant_id, "signal_id": ref}, limit=1)):
        kind = "finding"
        found = await transfers.by_ids(tenant_id, [str(e.get("id")) for e in finding[0].get("evidence_refs") or []])
    elif not found:
        kind = "not_found"
    ids = [row.get("transfer_id") or row["id"] for row in found]
    paths = await FlowTracePathRepository().list_by_transfers(tenant_id, ids, limit=PATHS_BACK) if ids else []
    return {"ref": ref, "kind": kind, "transfers": sorted(ids), "limit": PATHS_BACK, "partial": max(len(paths), len(ids)) >= PATHS_BACK,
            "paths": [{"id": p["id"], "trace_id": p["trace_id"], "nodes": p["path_nodes"], "transfers": p.get("path_edges") or []} for p in paths]}


async def evidence_of(tenant: Any, paths: Sequence[Mapping[str, Any]], *, partial: bool = False) -> dict[str, Any]:
    """Everything on record about the transfers of these paths, for one tenant."""
    from intelligence.risk360.store import RiskSignalRepository
    from journeys.measurement.repositories.adjustment_repo import AdjustmentRepository
    from journeys.measurement.repositories.conversion_repo import ConversionRepository
    from repositories.repos import TransferRepository

    refs = list(dict.fromkeys(ref for path in paths for _, _, ref in edges_of(path) if ref))
    transfers = {row.get("transfer_id") or row["id"]: row for row in await TransferRepository().by_ids(tenant.tenant_id, refs)}
    events = {str(row["attributed_event_id"]) for row in transfers.values() if row.get("attributed_event_id")}
    conversions = await ConversionRepository().list_by_source_events(tenant.tenant_id, events) if events else []
    disputes = await AdjustmentRepository().disputes_of(tenant.tenant_id, [str(c["conversion_id"]) for c in conversions]) if conversions else []
    accounts = list(dict.fromkeys(node for path in paths for node in path.get("path_nodes") or []))
    findings = await RiskSignalRepository().find_many_in(tenant.tenant_id, "subject_id", accounts, each=FINDINGS_PER_ACCOUNT)
    steps = sum(ref is None for path in paths for _, _, ref in edges_of(path))
    return {
        **place(paths, transfers, conversions=conversions, disputes=disputes, findings=findings,
                together=await moved_together(tenant, accounts), partial=partial or len(transfers) < len(refs) or bool(steps)),
        "missing": sorted(set(refs) - set(transfers)), "steps_without_an_id": steps, "partial": partial,
    }


__all__ = ["edges_of", "evidence_of", "moved_together", "paths_holding", "place", "transfers_on"]
