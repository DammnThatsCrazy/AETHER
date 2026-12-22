"""Trading platform labels from Dune: two feeds with separate rights.

``tenant_dune``
    A workspace's own ``dune`` connector key and approved saved queries. Labels
    are readable only by that workspace, only while its ``tenant_byod_data`` grant
    is active with lake, graph and insights rights. The worker never borrows the
    operator key for a tenant query.

``olympus_dune``
    Olympus Labs operators' ``dune_api`` key (``DUNE_API_KEY``) and the allowlist
    ``AETHER_OLYMPUS_TRADING_PLATFORM_QUERY_IDS`` (empty by default). Labels are
    readable by an eligible workspace only, through its own ``olympus_provider``
    grant. A tenant feed never contributes to the Olympus baseline.

A refresh reads the latest *completed* Dune result. Only a complete, valid
result of 1-1,000 rows replaces the previous snapshot for that query; empty,
malformed, failed or partial pulls leave the last good snapshot in place. A
source with more than 10,000 active rows is withheld. Rollback restores the
prior snapshot and refuses while the query's schedule is still active, so the
next tick cannot republish the batch.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from graph.web3.trading_platforms import (
    LabelError,
    PlatformLabel,
    TradingPlatformCatalog,
    label_from_row,
)
from repositories.repos import BaseRepository
from shared.logger.logger import get_logger
from shared.temporal.instant import assume_utc

logger = get_logger("aether.dune_feeder.platform_labels")

DuneLabelSource = Literal["tenant_dune", "olympus_dune"]
OLYMPUS_SCOPE = "olympus"
MAX_TENANT_QUERIES = 10
MAX_ROWS_PER_SNAPSHOT = 1_000
MAX_ACTIVE_ROWS_PER_SOURCE = 10_000
MAX_TENANT_REGISTRY_ROWS = 10_000
TENANT_RIGHTS = frozenset({"lake", "graph", "insights"})
OLYMPUS_RIGHTS = frozenset({"baseline", "graph", "insights"})
GRANT_TYPE = {"tenant_dune": "tenant_byod_data", "olympus_dune": "olympus_provider"}
CAPABILITY = {"tenant_dune": "dune:trading_platforms", "olympus_dune": "dune_api:trading_platforms"}
# Label results describe platforms. Columns that carry people or trades are refused.
_FORBIDDEN_COLUMNS = frozenset({
    "wallet", "wallet_address", "trader", "user", "user_id", "email", "address_owner",
    "tx_hash", "transaction_hash", "amount", "amount_usd", "quantity", "price", "pnl",
    "balance", "taker", "maker", "sender", "recipient", "from", "to",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sid(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


class PublicationRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# One class per table so the storage-policy inventory sees each persistent store.
class _LabelSnapshotRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_platform_label_snapshots")


class _LabelGrantRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_platform_label_grants")


class _LabelFeedRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_platform_label_feeds")


class _TenantRegistryRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_platform_tenant_registry")


class LabelStores:
    """Snapshots, grants, schedules and tenant registry rows."""

    def __init__(self) -> None:
        self.snapshots = _LabelSnapshotRepository()
        self.grants = _LabelGrantRepository()
        self.feeds = _LabelFeedRepository()
        self.registry = _TenantRegistryRepository()


_stores: Optional[LabelStores] = None


def stores() -> LabelStores:
    global _stores
    if _stores is None:
        _stores = LabelStores()
    return _stores


def reset_stores_for_tests() -> None:
    global _stores
    _stores = None


# ── Feed configuration ─────────────────────────────────────────────────────

def _scope(source: DuneLabelSource, tenant_id: str) -> str:
    return OLYMPUS_SCOPE if source == "olympus_dune" else tenant_id


def parse_query_ref(ref: Any) -> str:
    """Accept a numeric query ID or a ``dune.com/queries/<id>`` link."""
    raw = str(ref or "").strip()
    if "/queries/" in raw:
        raw = raw.split("/queries/", 1)[1].split("/", 1)[0].split("?", 1)[0]
    if not raw.isdigit() or len(raw) > 12:
        raise LabelError("query_id_invalid")
    return raw


async def configure_tenant_feed(
    tenant_id: str, query_refs: list[Any], *, authorize_private_labels: bool,
    hourly: bool, other_query_count: int = 0, actor_id: str = "system",
) -> dict[str, Any]:
    """Save a workspace's approved label queries and, on approval, its grant."""
    query_ids = list(dict.fromkeys(parse_query_ref(r) for r in query_refs))
    if not query_ids:
        raise LabelError("query_ids_required")
    if len(query_ids) + other_query_count > MAX_TENANT_QUERIES:
        raise LabelError("too_many_queries")
    feed = {
        "feed_id": _sid("tenant_dune", tenant_id), "tenant_id": tenant_id, "source": "tenant_dune",
        "query_ids": query_ids, "schedule": "hourly" if hourly else "manual",
        "schedule_active": hourly, "updated_at": _now(), "updated_by": actor_id,
    }
    previous = await stores().feeds.find_by_id(feed["feed_id"])
    if previous and previous.get("last_run"):
        feed["last_run"] = previous["last_run"]  # keep refresh diagnostics
    await stores().feeds.insert(feed["feed_id"], feed)
    grant = await get_grant(tenant_id, "tenant_dune")
    if authorize_private_labels:
        if grant is None:
            grant = await set_grant(tenant_id, "tenant_dune", state="active",
                                    rights=sorted(TENANT_RIGHTS), actor_id=actor_id,
                                    owner=tenant_id)
        elif grant["state"] in ("restricted", "expired", "revoked", "ambiguous"):
            # Save and sync only creates an initial grant; anything else needs review.
            grant = {**grant, "review_required": True}
    return {"feed": feed, "grant": grant}


async def configure_olympus_feed(query_ids: list[Any], *, hourly: bool, actor_id: str) -> dict[str, Any]:
    from config.settings import settings

    allow = set(settings.trading_observability.olympus_query_ids)
    ids = list(dict.fromkeys(parse_query_ref(q) for q in query_ids))
    if any(q not in allow for q in ids):
        raise LabelError("query_not_allowlisted")
    feed = {
        "feed_id": _sid("olympus_dune", OLYMPUS_SCOPE), "tenant_id": OLYMPUS_SCOPE,
        "source": "olympus_dune", "query_ids": ids, "schedule": "hourly" if hourly else "manual",
        "schedule_active": hourly, "updated_at": _now(), "updated_by": actor_id,
    }
    previous = await stores().feeds.find_by_id(feed["feed_id"])
    if previous and previous.get("last_run"):
        feed["last_run"] = previous["last_run"]  # keep refresh diagnostics
    await stores().feeds.insert(feed["feed_id"], feed)
    return {"feed": feed}


async def get_feed(source: DuneLabelSource, tenant_id: str) -> Optional[dict[str, Any]]:
    return await stores().feeds.find_by_id(_sid(source, _scope(source, tenant_id)))


async def set_schedule(source: DuneLabelSource, tenant_id: str, *, active: bool) -> dict[str, Any]:
    feed = await get_feed(source, tenant_id)
    if feed is None:
        raise LabelError("feed_not_configured")
    # Only the schedule fields: writing the whole row read above back would
    # undo a query change saved meanwhile. ``update`` re-reads and merges.
    return await stores().feeds.update(feed["feed_id"], {
        "tenant_id": feed["tenant_id"], "schedule_active": active, "updated_at": _now()})


# ── Grants ─────────────────────────────────────────────────────────────────

async def get_grant(tenant_id: str, source: DuneLabelSource) -> Optional[dict[str, Any]]:
    return await stores().grants.find_by_id(_sid("grant", source, tenant_id))


async def set_grant(
    tenant_id: str, source: DuneLabelSource, *, state: str, rights: list[str],
    actor_id: str, owner: Optional[str] = None, expires_at: Optional[str] = None,
) -> dict[str, Any]:
    if state not in ("active", "restricted", "expired", "revoked", "ambiguous"):
        raise LabelError("grant_state_invalid")
    if expires_at and _instant(expires_at) is None:
        raise LabelError("grant_expiry_invalid")
    gid = _sid("grant", source, tenant_id)
    grant = {
        "grant_id": gid, "tenant_id": tenant_id, "source": source,
        "grant_type": GRANT_TYPE[source], "capability": CAPABILITY[source],
        "owner": owner or (OLYMPUS_SCOPE if source == "olympus_dune" else tenant_id),
        "rights": sorted(set(rights)), "state": state, "expires_at": expires_at,
        "updated_at": _now(), "updated_by": actor_id,
    }
    if await stores().grants.find_by_id(gid) is None:
        await stores().grants.insert(gid, grant)
    else:
        await stores().grants.update(gid, grant)
    return grant


def _instant(value: Any) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def grant_allows(grant: Optional[dict[str, Any]], source: DuneLabelSource, tenant_id: str) -> tuple[bool, str]:
    if grant is None:
        return False, "no_grant"
    if grant.get("tenant_id") != tenant_id:
        return False, "no_grant"
    state = grant.get("state")
    if state != "active":
        return False, state or "no_grant"
    if grant.get("expires_at"):
        # Compare instants: operators may give any offset, and the text of
        # ``02:00+02:00`` sorts after ``01:00+00:00`` though it is earlier.
        # An expiry that is not a timezone-aware instant fails closed.
        expires = _instant(grant["expires_at"])
        if expires is None or expires <= datetime.now(timezone.utc):
            return False, "expired"
    needed = TENANT_RIGHTS if source == "tenant_dune" else OLYMPUS_RIGHTS
    owner_ok = grant.get("owner") == (tenant_id if source == "tenant_dune" else OLYMPUS_SCOPE)
    if not owner_ok or not needed.issubset(set(grant.get("rights") or [])):
        return False, "restricted"
    return True, "active"


# ── Snapshots ──────────────────────────────────────────────────────────────

def validate_result(result: dict[str, Any], source: DuneLabelSource) -> list[PlatformLabel]:
    """Turn one Dune result into labels, or refuse the whole result."""
    state = str(result.get("state") or "").upper()
    if state not in ("QUERY_STATE_COMPLETED", "COMPLETED"):
        raise PublicationRefused("result_not_completed")
    body = result.get("result") or {}
    rows = body.get("rows")
    if not isinstance(rows, list):
        raise PublicationRefused("result_malformed")
    meta = body.get("metadata") or {}
    total = meta.get("total_row_count")
    if result.get("is_execution_finished") is False or (isinstance(total, int) and total != len(rows)):
        raise PublicationRefused("result_partial")
    if not rows:
        raise PublicationRefused("result_empty")
    if len(rows) > MAX_ROWS_PER_SNAPSHOT:
        raise PublicationRefused("result_too_large")
    labels = []
    for row in rows:
        if not isinstance(row, dict):
            raise PublicationRefused("result_malformed")
        if _FORBIDDEN_COLUMNS & {str(k).lower() for k in row}:
            raise PublicationRefused("result_contains_personal_or_trade_data")
        try:
            labels.append(label_from_row(row, source))
        except LabelError as exc:
            raise PublicationRefused(f"row_invalid:{exc}") from exc
    return labels


_UNSET: Any = object()


def _snapshot_fence(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What a fenced publish expects to find still stored: the snapshot it began from.

    A rollback restores another digest and publication time, and any other
    publish writes new ones, so either makes the fenced write fail.
    """
    return {"digest": snapshot.get("digest"), "published_at": snapshot.get("published_at")}


async def publish(
    source: DuneLabelSource, tenant_id: str, query_id: str, result: dict[str, Any],
    *, basis: Any = _UNSET,
) -> dict[str, Any]:
    """Replace one query's snapshot with a complete valid result, else keep the old one.

    ``basis`` is the snapshot as read before a refresh began its (slow) pull,
    or None when there was none. When given, the write is a compare-and-swap
    against it: a rollback or another publication in the meantime wins, and
    this result is dropped as ``superseded`` rather than undoing it.
    """
    scope = _scope(source, tenant_id)
    sid = _sid("snap", source, scope, query_id)
    fenced = basis is not _UNSET
    previous = basis if fenced else await stores().snapshots.find_by_id(sid)
    try:
        labels = validate_result(result, source)
    except PublicationRefused as exc:
        logger.info("trading label publication refused", extra={"source": source, "query_id": query_id, "reason": exc.reason})
        return {"query_id": query_id, "status": "kept_previous" if previous else "refused",
                "reason": exc.reason, "published_at": previous.get("published_at") if previous else None}
    rows = [lbl.to_dict() for lbl in labels]
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    execution_id = str(result.get("execution_id") or "")
    if previous is not None and digest == previous.get("digest"):
        # Hourly polling often sees the same completed execution again. Identical
        # labels are not a new snapshot: replacing ``previous`` with a copy of the
        # current one would throw away the last distinct snapshot a rollback restores.
        return {"query_id": query_id, "status": "unchanged", "rows": previous.get("row_count", len(rows)),
                "published_at": previous.get("published_at")}
    record = {
        "snapshot_id": sid, "tenant_id": scope, "source": source, "query_id": query_id,
        "execution_id": execution_id, "rows": rows,
        "row_count": len(rows), "published_at": _now(),
        "previous": ({k: previous.get(k) for k in ("rows", "row_count", "published_at", "execution_id", "digest")}
                     if previous else None),
        "digest": digest,
    }
    if fenced:
        if previous is None:
            written = await stores().snapshots.insert_if_absent(sid, record, scope)
        else:
            written = await stores().snapshots.replace_if_matches(
                sid, {**record, "created_at": previous.get("created_at")}, scope, _snapshot_fence(previous))
        if not written:
            logger.info("trading label publication superseded", extra={"source": source, "query_id": query_id})
            return {"query_id": query_id, "status": "superseded", "reason": "snapshot_changed_during_refresh"}
    elif previous is None:
        await stores().snapshots.insert(sid, record)
    else:
        await stores().snapshots.update(sid, record)
    return {"query_id": query_id, "status": "published", "rows": len(rows), "published_at": record["published_at"]}


async def rollback(source: DuneLabelSource, tenant_id: str, query_id: str) -> dict[str, Any]:
    feed = await get_feed(source, tenant_id)
    if feed and feed.get("schedule_active"):
        raise LabelError("stop_schedule_before_rollback")
    scope = _scope(source, tenant_id)
    sid = _sid("snap", source, scope, query_id)
    snap = await stores().snapshots.find_by_id(sid)
    if snap is None or not snap.get("previous"):
        raise LabelError("no_previous_snapshot")
    prev = snap["previous"]
    restored = {**snap, **prev, "previous": None, "rolled_back_at": _now()}
    await stores().snapshots.update(sid, restored)
    return {"query_id": query_id, "status": "rolled_back", "rows": prev["row_count"]}


async def _source_labels(source: DuneLabelSource, scope: str) -> tuple[list[PlatformLabel], dict[str, Any]]:
    # Only the feed's currently configured queries are visible: a query removed
    # from the feed is no longer refreshed, so its last snapshot must neither
    # classify routes nor count toward the active-row cap. Snapshots are read by
    # their ids for those queries, not by a capped scan that removed queries'
    # older snapshots could fill.
    feed = await stores().feeds.find_by_id(_sid(source, scope))
    snaps = []
    for query_id in dict.fromkeys((feed or {}).get("query_ids") or ()):
        snap = await stores().snapshots.find_by_id(_sid("snap", source, scope, query_id))
        if snap is not None and snap.get("tenant_id") == scope and snap.get("source") == source:
            snaps.append(snap)
    total = sum(int(s.get("row_count") or 0) for s in snaps)
    state: dict[str, Any] = {"rows": total, "queries": len(snaps),
                             "published_at": max((s.get("published_at") or "" for s in snaps), default=None) or None}
    if not snaps:
        return [], {**state, "state": "empty"}
    if total > MAX_ACTIVE_ROWS_PER_SOURCE:
        return [], {**state, "state": "withheld"}
    labels = []
    for snap in snaps:
        for row in snap.get("rows") or []:
            labels.append(PlatformLabel(
                platform_id=row["platform_id"], display_name=row["display_name"],
                category=row["category"], source=source, aliases=tuple(row.get("aliases") or ()),
                hostnames=tuple(row.get("hostnames") or ()),
                contracts=tuple((c["chain_id"], c["contract_address"]) for c in row.get("contracts") or ()),
            ))
    return labels, {**state, "state": "available"}


async def visible_label_sources(tenant_id: str) -> tuple[dict[str, list[PlatformLabel]], dict[str, dict[str, Any]]]:
    """Labels this workspace may read now, by source, with each source's state."""
    out: dict[str, list[PlatformLabel]] = {"tenant_registry": [], "tenant_dune": [], "olympus_dune": []}
    states: dict[str, dict[str, Any]] = {"registry": {"state": "available"}}
    reg_rows = await stores().registry.find_many(filters={"tenant_id": tenant_id}, limit=MAX_TENANT_REGISTRY_ROWS)
    for row in reg_rows:
        try:
            out["tenant_registry"].append(label_from_row(row, "tenant_registry"))
        except LabelError:
            continue
    states["tenant_registry"] = {"state": "available" if reg_rows else "empty", "rows": len(reg_rows)}
    for source in ("tenant_dune", "olympus_dune"):
        allowed, why = grant_allows(await get_grant(tenant_id, source), source, tenant_id)
        if not allowed:
            states[source] = {"state": why}
            continue
        labels, state = await _source_labels(source, _scope(source, tenant_id))
        out[source] = labels
        states[source] = state
    return out, states


async def readable_label_sources(tenant_id: str) -> frozenset[str]:
    """Label sources this workspace may read now (grants are rechecked)."""
    readable = {"registry", "tenant_registry"}
    for source in ("tenant_dune", "olympus_dune"):
        if grant_allows(await get_grant(tenant_id, source), source, tenant_id)[0]:
            readable.add(source)
    return frozenset(readable)


def redact_route(route: list[dict[str, Any]], readable: frozenset[str]) -> list[dict[str, Any]]:
    """A stored route classification limited to label sources readable now.

    Classification is stored at intake, when the label grant held. A label
    from a source whose grant has since been revoked must not keep showing its
    private name, hostnames or contracts: such a step is reclassified from the
    labels still readable (another readable source, else ``unknown``), marked
    ``withheld`` so the read says why.
    """
    out = []
    for step in route or []:
        if not isinstance(step, dict):
            continue
        sources = [src for src in step.get("sources") or [] if src in readable]
        status = step.get("status")
        base = {k: v for k, v in step.items() if k not in {"platform", "candidates", "sources", "status"}}
        if status == "known":
            platform = step.get("platform") or {}
            if platform.get("source") in readable:
                out.append({**step, "sources": sources})
                continue
            out.append({**base, "status": "unknown", "sources": sources, "withheld": "label_grant_inactive"})
            continue
        if status == "ambiguous":
            kept = [c for c in step.get("candidates") or [] if c.get("source") in readable]
            if len(kept) == len(step.get("candidates") or []):
                out.append({**step, "sources": sources})
            elif not kept:
                out.append({**base, "status": "unknown", "sources": sources, "withheld": "label_grant_inactive"})
            elif len(kept) == 1:
                platform = {k: v for k, v in kept[0].items() if k != "sources"}
                out.append({**base, "status": "known", "platform": platform, "sources": sources,
                            "withheld": "label_grant_inactive"})
            else:
                out.append({**base, "status": "ambiguous", "candidates": kept, "sources": sources,
                            "withheld": "label_grant_inactive"})
            continue
        out.append({**step, "sources": sources})
    return out


async def catalog_for(tenant_id: str) -> tuple[TradingPlatformCatalog, dict[str, dict[str, Any]]]:
    labels, states = await visible_label_sources(tenant_id)
    return TradingPlatformCatalog.for_sources(**labels), states


async def upsert_registry_rows(tenant_id: str, rows: list[dict[str, Any]], actor_id: str) -> dict[str, Any]:
    parsed = []
    for row in rows:
        label = label_from_row(row, "tenant_registry")
        rid = _sid("reg", tenant_id, label.platform_id, *(f"{c}:{a}" for c, a in label.contracts))
        parsed.append((row, label, rid))
    # Only rows that add a label count toward the cap; correcting a stored one
    # (or repeating a row in the same request) does not.
    new_ids = {rid for _, _, rid in parsed}
    for rid in list(new_ids):
        if await stores().registry.find_by_id(rid) is not None:
            new_ids.discard(rid)
    existing = await stores().registry.count(filters={"tenant_id": tenant_id})
    if existing + len(new_ids) > MAX_TENANT_REGISTRY_ROWS:
        raise LabelError("tenant_registry_full")
    saved = 0
    for row, label, rid in parsed:
        record = {**row, "platform_id": label.platform_id, "tenant_id": tenant_id,
                  "label_id": rid, "updated_by": actor_id, "updated_at": _now()}
        if await stores().registry.find_by_id(rid) is None:
            await stores().registry.insert(rid, record)
        else:
            await stores().registry.update(rid, record)
        saved += 1
    return {"saved": saved}


# ── Dune fetch and refresh ─────────────────────────────────────────────────

async def fetch_latest_result(query_id: str, api_key: str) -> dict[str, Any]:
    """Read the latest completed result for a saved query. It does not run the query."""
    import httpx

    url = f"https://api.dune.com/api/v1/query/{query_id}/results"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers={"X-Dune-API-Key": api_key},
                                params={"limit": MAX_ROWS_PER_SNAPSHOT + 1})
        resp.raise_for_status()
        return resp.json()


async def _tenant_key(tenant_id: str) -> Optional[str]:
    """The workspace's own dune connector key. Never the operator key."""
    try:
        from connectors.integrations.connectors.service import connector_service
        return await connector_service.reveal_secret(tenant_id, "dune")
    except Exception:  # noqa: BLE001 — a missing key is a skipped refresh, not a crash
        return None


async def refresh(source: DuneLabelSource, tenant_id: str, *, fetch=None, api_key: Optional[str] = None) -> dict[str, Any]:
    """Pull each approved query and publish what is complete and valid."""
    import os

    feed = await get_feed(source, tenant_id)
    if feed is None:
        return {"source": source, "status": "not_configured", "queries": []}
    if source == "tenant_dune":
        # A workspace's private queries are pulled only while its grant holds:
        # after a revoke (or expiry) nothing more is fetched with its key.
        allowed, why = grant_allows(await get_grant(tenant_id, source), source, tenant_id)
        if not allowed:
            return {"source": source, "status": "grant_inactive", "reason": why, "queries": []}
    if source == "olympus_dune":
        key = api_key or os.getenv("DUNE_API_KEY")
    else:
        key = api_key or await _tenant_key(tenant_id)
    if not key:
        return {"source": source, "status": "credential_missing", "queries": []}
    fetch = fetch or fetch_latest_result
    results = []
    for query_id in feed["query_ids"]:
        # Read the snapshot before the pull: publishing is fenced on it, so a
        # rollback made while this pull is in flight is not undone.
        basis = copy.deepcopy(await stores().snapshots.find_by_id(_sid("snap", source, _scope(source, tenant_id), query_id)))
        try:
            body = await fetch(query_id, key)
        except Exception as exc:  # noqa: BLE001 — a failed pull keeps the previous snapshot
            results.append({"query_id": query_id, "status": "pull_failed",
                            "reason": type(exc).__name__})
            continue
        results.append(await publish(source, tenant_id, query_id, body, basis=basis))
    run = {"source": source, "status": "done", "queries": results, "refreshed_at": _now(),
           "run_id": uuid.uuid4().hex}
    # Record only the run. ``feed`` was read before the (slow) Dune pulls; writing
    # it back would undo a schedule stop or query change made meanwhile. The
    # update re-reads the row and merges just these fields.
    await stores().feeds.update(feed["feed_id"], {"tenant_id": feed["tenant_id"], "last_run": run})
    return run


FEED_PAGE_SIZE = 500
MAX_DUE_FEEDS_PER_TICK = 1000
REFRESH_INTERVAL_SECONDS = 3600


def _is_due(feed: dict[str, Any], now: datetime) -> bool:
    last = (feed.get("last_run") or {}).get("refreshed_at")
    if not last:
        return True
    try:
        when = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = assume_utc(when)
    return (now - when).total_seconds() >= REFRESH_INTERVAL_SECONDS


async def due_feeds(*, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Active feeds whose last refresh is an hour old or more.

    Pages through every active feed and applies the due check before the
    per-tick cap, so feeds refreshed recently cannot fill the cap and starve
    the rest: every scheduled feed is reached within a few ticks.
    """
    now = now or datetime.now(timezone.utc)
    due: list[dict[str, Any]] = []
    offset = 0
    while len(due) < MAX_DUE_FEEDS_PER_TICK:
        page = await stores().feeds.find_many(filters={"schedule_active": True}, limit=FEED_PAGE_SIZE,
                                              offset=offset, sort_by="created_at", sort_order="asc")
        due.extend(f for f in page if _is_due(f, now))
        if len(page) < FEED_PAGE_SIZE:
            break
        offset += FEED_PAGE_SIZE
    return due[:MAX_DUE_FEEDS_PER_TICK]
