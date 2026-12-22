"""Trading observation intake.

For each reported observation the service:

1. refuses a report an erasure covers, then checks the financial (and, for
   Web3 activity, ``web3``) consent receipts of every human actor or
   principal (the owner is one of them); an agent needs no receipt of its own;
2. resolves the route against the label sources this workspace may read;
3. stores the observation once per ``(tenant, provider, provider_event_id)``: a
   retry with the same body returns the stored receipt, a different body under
   the same ID is refused as a conflict;
4. writes Bronze + an outbox event through the canonical spine (the relay
   projects ``silver_agent_execution_facts``), and the scoped graph relationships.

A receipt confirms intake only. A projection that fails after the observation
is stored is finished by a retry of the same report (both are idempotent).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from connectors.external_account_observability.trading import (
    TradingObservation,
    consent_purposes,
    consent_subjects,
    instant_sort_key,
    observed_instant,
    review_consistency,
)
from repositories.repos import BaseRepository
from shared.logger.logger import get_logger

logger = get_logger("aether.trading.intake")

MAX_BATCH = 100


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_NEWEST_FIELDS = frozenset({"actor_id", "owner_id", "principal_id", "provider"})


class TradingObservationRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_observations")

    async def newest_observed(self, tenant_id: str, field: str, value: str, *, limit: int,
                              after: Optional[datetime] = None,
                              before: Optional[datetime] = None) -> list[dict[str, Any]]:
        """The tenant's newest-observed rows where ``field`` equals ``value``.

        Orders by the reported ``observed_at`` before the limit is applied.
        ``find_many`` cannot (on PostgreSQL it sorts only by created_at,
        updated_at or detected_at), so late-arriving historical reports would
        otherwise displace genuinely newer activity. ``field`` is one of a fixed
        set of top-level keys, never caller text. ``after``/``before`` bound the
        observed instant strictly, before the limit, for windowed reads.
        """
        import json

        if field not in _NEWEST_FIELDS:
            raise ValueError(f"unsupported field {field!r}")
        pool = await self._ensure_pool()
        if pool is None:
            rows = [r for r in self._store.values()
                    if r.get("tenant_id") == tenant_id and _field_matches(field, r.get(field), value)
                    and _in_window(r.get("observed_at"), after, before)]
            rows.sort(key=instant_sort_key, reverse=True)
            return [dict(r) for r in rows[:limit]]
        await self._ensure_table()
        # Providers are matched without case, as intake counts them; the
        # observation keeps the spelling the report used.
        match = (f"lower(data->>'{field}') = lower($2)" if field == "provider"
                 else f"data->>'{field}' = $2")
        params: list[Any] = [tenant_id, value, limit]
        bounds = ""
        if after is not None:
            params.append(after)
            bounds += f" AND (data->>'observed_at')::timestamptz > ${len(params)}"
        if before is not None:
            params.append(before)
            bounds += f" AND (data->>'observed_at')::timestamptz < ${len(params)}"
        async with pool.acquire() as conn:
            records = await conn.fetch(
                f"""SELECT data FROM {self.table_name}
                   WHERE tenant_id = $1 AND {match}{bounds}
                   ORDER BY (data->>'observed_at')::timestamptz DESC, id DESC
                   LIMIT $3""",
                *params,
            )
        out: list[dict[str, Any]] = []
        for record in records:
            data = record["data"]
            if isinstance(data, str):
                data = json.loads(data)
            if isinstance(data, dict) and data.get("tenant_id") == tenant_id:
                out.append(data)
        return out


def _in_window(observed_at: Any, after: Optional[datetime], before: Optional[datetime]) -> bool:
    if after is None and before is None:
        return True
    when = observed_instant(observed_at)
    if when is None:
        return False
    return (after is None or when > after) and (before is None or when < before)


def _field_matches(field: str, stored: Any, value: str) -> bool:
    if field == "provider":
        return isinstance(stored, str) and stored.lower() == value.lower()
    return stored == value


_repo: Optional[TradingObservationRepository] = None


def repo() -> TradingObservationRepository:
    global _repo
    if _repo is None:
        _repo = TradingObservationRepository()
    return _repo


def reset_repo_for_tests() -> None:
    global _repo
    _repo = None


@dataclass
class IntakeResult:
    status: str  # accepted | duplicate | conflict | consent_denied | invalid
    observation_id: Optional[str] = None
    reason: Optional[str] = None
    route: Optional[list[dict[str, Any]]] = None
    consistency: Optional[dict[str, Any]] = None
    outbox_written: int = 0
    graph_mutations: int = 0

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status}
        for key in ("observation_id", "reason", "route", "consistency"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.status == "accepted":
            out["outbox_written"] = self.outbox_written
            out["graph_mutations"] = self.graph_mutations
            out["projection"] = "asynchronous"
        return out


def observation_id_for(obs: TradingObservation, tenant_id: str) -> str:
    return hashlib.sha256(obs.identity_key(tenant_id).encode()).hexdigest()[:32]


async def _check_consent(tenant_id: str, obs: TradingObservation) -> tuple[bool, Optional[str], list[str]]:
    from governance.consent.authority import evaluate_consent_with_receipt

    receipts: list[str] = []
    for subject_id, purposes in consent_subjects(obs):
        for purpose in purposes:
            result = await evaluate_consent_with_receipt(tenant_id, subject_id, None, purpose)
            if not result.allowed:
                return False, f"{purpose}:{result.reason_code}", receipts
            if result.receipt_id:
                receipts.append(result.receipt_id)
    return True, None, receipts


async def _erased(tenant_id: str, obs: TradingObservation) -> bool:
    """True when an erasure covers this report for any human it names.

    The report's own ``observed_at`` is the activity time: an erasure
    submitted at or after it was meant to cover it, so a provider replaying an
    old report after the erasure does not store it again. Activity observed
    after the erasure is new data. A lookup failure raises (the caller
    retries) rather than storing.
    """
    from governance.consent.erasure_fence import erasure_fences_event

    for subject_id, _ in consent_subjects(obs):
        if await erasure_fences_event(tenant_id, user_id=subject_id, anonymous_id=None,
                                      received_at=obs.observed_at):
            return True
    return False


def _normalize_wallet(obs: TradingObservation) -> None:
    from graph.web3.trading_platforms import LabelError, normalize_address, normalize_chain

    wallet = obs.details.get("wallet_address")
    chain = obs.details.get("chain_id") or (obs.instrument.chain_id if obs.instrument else None)
    if wallet and chain:
        try:
            chain_id = normalize_chain(chain)
            obs.details["chain_id"] = chain_id
            obs.details["wallet_address"] = normalize_address(chain_id, wallet)
        except LabelError as exc:
            raise ValueError(f"details.wallet_address: {exc}") from exc


def _record(tenant_id: str, obs: TradingObservation, obs_id: str, route: list[dict[str, Any]],
            consistency: dict[str, Any], receipts: list[str]) -> dict[str, Any]:
    body = obs.model_dump(mode="json", exclude={"tenant_id"})
    return {
        **body,
        "observation_id": obs_id,
        "tenant_id": tenant_id,
        "received_at": _now(),
        "operating_mode": obs.operating_mode,
        "actor_kind": obs.actor.kind,
        "actor_id": obs.actor.id,
        "principal_kind": obs.principal.kind if obs.principal else None,
        "principal_id": obs.principal.id if obs.principal else None,
        "owner_kind": obs.owner.kind,
        "owner_id": obs.owner.id,
        "route": route,
        "consistency": consistency,
        "consent_receipts": receipts,
        "digest": obs.digest(),
        "event_name": obs.event_name,
        "consent_purposes": consent_purposes(obs),
    }


class TradingIntakeStatsRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("trading_intake_stats")


_stats: Optional[TradingIntakeStatsRepository] = None


def stats_repo() -> TradingIntakeStatsRepository:
    global _stats
    if _stats is None:
        _stats = TradingIntakeStatsRepository()
    return _stats


def _outcome_increments(result: IntakeResult) -> dict[str, int]:
    increments: dict[str, int] = {result.status: 1}
    if result.status == "invalid" and result.reason and result.reason.startswith(("actor", "principal", "delegation")):
        increments["missing_actor_evidence"] = 1
    if result.status == "accepted":
        for step in result.route or []:
            if step.get("status") in ("unknown", "ambiguous"):
                key = f"route_{step['status']}"
                increments[key] = increments.get(key, 0) + 1
        increments["route_steps"] = len(result.route or [])
    return increments


_STATS_CAS_ATTEMPTS = 16


async def _count_outcome(tenant_id: str, provider: str, result: IntakeResult) -> None:
    """Per-source intake counters for coverage. Best effort; never blocks intake.

    Concurrent intake for the same tenant, provider and day must not lose
    counts, so each write is a compare-and-swap on the row's ``revision``: the
    first writer creates the row with ``insert_if_absent``, later writers
    replace it only if the revision they read is still current, and a writer
    that loses re-reads and re-applies its increments.
    """
    try:
        day = _now()[:10]
        sid = hashlib.sha256(f"{tenant_id}|{provider}|{day}".encode()).hexdigest()[:32]
        increments = _outcome_increments(result)
        repo = stats_repo()
        for _ in range(_STATS_CAS_ATTEMPTS):
            current = await repo.find_by_id(sid)
            counts = dict((current or {}).get("counts") or {})
            for key, amount in increments.items():
                counts[key] = counts.get(key, 0) + amount
            if current is None:
                row = {"stats_id": sid, "tenant_id": tenant_id, "provider": provider, "day": day,
                       "counts": counts, "revision": 1, "updated_at": _now()}
                if await repo.insert_if_absent(sid, row, tenant_id):
                    return
                continue
            revision = int(current.get("revision") or 0)
            row = {**current, "counts": counts, "revision": revision + 1, "updated_at": _now()}
            expected = {"revision": revision} if current.get("revision") is not None else {"counts": current.get("counts") or {}}
            if await repo.replace_if_matches(sid, row, tenant_id, expected):
                return
        logger.warning("trading intake stats contended; outcome not counted", extra={"provider": provider})
    except Exception:  # noqa: BLE001
        logger.debug("trading intake stats not recorded")


async def ingest_one(tenant_id: str, payload: dict[str, Any], *, catalog=None) -> IntakeResult:
    provider = str((payload or {}).get("provider") or "unparsed").lower()[:128]
    result = await _ingest_one(tenant_id, payload, catalog=catalog)
    await _count_outcome(tenant_id, provider, result)
    return result


async def _ingest_one(tenant_id: str, payload: dict[str, Any], *, catalog=None) -> IntakeResult:
    from pydantic import ValidationError

    from connectors.dune_feeder.platform_labels import catalog_for
    from graph.web3.trading_platforms import LabelError

    try:
        obs = TradingObservation.model_validate(payload)
        if obs.tenant_id and obs.tenant_id != tenant_id:
            return IntakeResult(status="invalid", reason="tenant_mismatch")
        _normalize_wallet(obs)
    except (ValidationError, ValueError) as exc:
        return IntakeResult(status="invalid", reason=_short(exc))

    obs_id = observation_id_for(obs, tenant_id)
    existing = await repo().find_by_id(obs_id)
    if existing is not None:
        if existing.get("tenant_id") != tenant_id:
            return IntakeResult(status="conflict", reason="observation_conflict")
        if existing.get("digest") == obs.digest():
            projection = existing.get("projection") or {}
            if not (projection.get("spine") and projection.get("graph")):
                # A pending projection publishes the report, so the erasure
                # fence and consent must both still hold; either leaves it
                # stored but unpublished.
                if await _erased(tenant_id, obs):
                    return IntakeResult(status="consent_denied", observation_id=obs_id, reason="subject_erased")
                allowed, reason, _ = await _check_consent(tenant_id, obs)
                if not allowed:
                    return IntakeResult(status="consent_denied", observation_id=obs_id, reason=reason)
                await _finish_projection(tenant_id, obs, obs_id, existing)
            return IntakeResult(status="duplicate", observation_id=obs_id,
                                route=existing.get("route"), consistency=existing.get("consistency"))
        return IntakeResult(status="conflict", observation_id=obs_id, reason="observation_conflict")

    if await _erased(tenant_id, obs):
        return IntakeResult(status="consent_denied", reason="subject_erased")
    allowed, reason, receipts = await _check_consent(tenant_id, obs)
    if not allowed:
        return IntakeResult(status="consent_denied", reason=reason)

    if catalog is None:
        catalog, _ = await catalog_for(tenant_id)
    try:
        route = catalog.classify_route([s.model_dump(exclude_none=True) for s in obs.route]) if obs.route else []
    except LabelError as exc:
        return IntakeResult(status="invalid", reason=f"route:{exc}")
    consistency = review_consistency(obs)
    record = _record(tenant_id, obs, obs_id, route, consistency, receipts)
    inserted = await repo().insert_if_absent(obs_id, record, tenant_id)
    if not inserted:
        # A concurrent retry stored it first; compare against that copy.
        stored = await repo().find_by_id(obs_id) or {}
        status = "duplicate" if stored.get("digest") == record["digest"] else "conflict"
        return IntakeResult(status=status, observation_id=obs_id,
                            reason=None if status == "duplicate" else "observation_conflict")

    outbox, graph = await _finish_projection(tenant_id, obs, obs_id, record)
    return IntakeResult(status="accepted", observation_id=obs_id, route=route,
                        consistency=consistency, outbox_written=outbox, graph_mutations=graph)


async def _finish_projection(tenant_id: str, obs: TradingObservation, obs_id: str,
                             stored: dict[str, Any]) -> tuple[int, int]:
    """Run whichever projection has not succeeded for this stored observation.

    Both projections are idempotent (the spine dedups on the provider event id,
    graph edges are keyed per relationship), so a retry of the same report
    finishes a projection that failed after the observation was stored. Each
    success is recorded on the observation so later retries skip it.
    """
    done = dict(stored.get("projection") or {})
    if done.get("spine") and done.get("graph"):
        return 0, 0
    route = stored.get("route") or []
    outbox = graph = 0
    if not done.get("spine"):
        written = await _project_spine(tenant_id, obs, obs_id, route)
        if written is not None:
            done["spine"], outbox = True, written
    if not done.get("graph"):
        persisted = await _project_graph(tenant_id, obs, obs_id, route)
        if persisted is not None:
            done["graph"], graph = True, persisted
    try:
        await repo().update(obs_id, {"tenant_id": tenant_id, "projection": done})
    except Exception as exc:  # noqa: BLE001 — the next retry projects again (idempotent)
        logger.warning("trading projection state not recorded",
                       extra={"observation_id": obs_id, "error": type(exc).__name__})
    return outbox, graph


async def ingest_batch(tenant_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import catalog_for

    if not 1 <= len(items) <= MAX_BATCH:
        raise ValueError(f"a batch holds 1 to {MAX_BATCH} observations")
    catalog, _ = await catalog_for(tenant_id)
    results = []
    for index, item in enumerate(items):
        result = await ingest_one(tenant_id, item, catalog=catalog)
        results.append({"index": index, **result.to_dict()})
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"results": results, "counts": counts}


async def _project_spine(tenant_id: str, obs: TradingObservation, obs_id: str, route: list[dict[str, Any]]) -> Optional[int]:
    from actions.agentic_observability.pipeline import ingest_observation

    agent_id = obs.actor.id if obs.actor.kind == "agent" else None
    user_id = obs.owner.id if obs.owner.kind == "human" else None
    try:
        result = await ingest_observation(
            tenant_id=tenant_id,
            event_name=obs.event_name,
            provider_id=obs.provider.lower(),
            provider_event_id=f"trading:{obs.provider_event_id}",
            actor_id=obs.actor.id,
            agent_id=agent_id,
            user_id=user_id,
            observed_at=obs.observed_at,
            properties={
                "tradingObservationId": obs_id,
                "tradingKind": obs.kind,
                "provider": obs.provider.lower(),
                "objectType": "trading_observation",
                "objectId": obs_id,
                "marketFamily": obs.market_family,
                "mode": obs.mode,
                "operatingMode": obs.operating_mode,
                "actorKind": obs.actor.kind,
                # The Silver projector takes the agent from properties (or
                # validated deployment metadata), not from context.agentId.
                **({"agentId": agent_id} if agent_id else {}),
                "ownerKind": obs.owner.kind,
                "ownerId": obs.owner.id,
                "portfolioId": obs.portfolio_id,
                "routeRoles": [s["role"] for s in route],
                "executionByAether": False,
            },
        )
        return result.outbox_written
    except Exception as exc:  # noqa: BLE001 — stored observation stays; a retry finishes it
        logger.warning("trading spine projection failed", extra={"observation_id": obs_id, "error": type(exc).__name__})
        return None


async def _project_graph(tenant_id: str, obs: TradingObservation, obs_id: str, route: list[dict[str, Any]]) -> Optional[int]:
    from actions.agentic_observability.foundation import persist_mutations
    from connectors.external_account_observability.trading_graph import build_trading_mutations

    vertices, edges = build_trading_mutations(tenant_id, obs, obs_id, route)
    try:
        edges = await _edges_not_yet_written(edges)
        projection = await persist_mutations([*vertices, *edges], tenant_id=tenant_id, trace_id=obs_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("trading graph projection failed", extra={"observation_id": obs_id, "error": type(exc).__name__})
        return None
    # persist_mutations reports its own failures in the result instead of
    # raising: a failed or partial write stays pending so a retry finishes it.
    if projection.graph_projection_status not in {"persisted", "not_applicable"}:
        logger.warning(
            "trading graph projection incomplete",
            extra={"observation_id": obs_id, "status": projection.graph_projection_status},
        )
        return None
    return projection.graph_mutations_persisted


async def _edges_not_yet_written(edges: list[Any]) -> list[Any]:
    """Drop edges whose relationship key the graph already holds.

    Edge keys are per relationship (tenant, type, endpoints, relationship id),
    so a second report about the same portfolio, or a retry after a partial
    write, re-emits keys that are already stored. With the mutation gateway
    off or in shadow, the graph backends append rather than upsert, so the
    check happens here: one outgoing-edge read per (vertex, edge type).
    """
    from dependencies.providers import get_graph

    graph = get_graph()
    seen: dict[tuple[str, str], set[str]] = {}
    fresh = []
    for edge in edges:
        key = (edge.properties or {}).get("idempotency_key")
        if not key:
            fresh.append(edge)
            continue
        slot = (edge.from_vertex_id, str(edge.edge_type))
        if slot not in seen:
            stored = await graph.get_edges(edge.from_vertex_id, edge_type=edge.edge_type, direction="out")
            seen[slot] = {str((e.properties or {}).get("idempotency_key")) for e in stored}
        if str(key) not in seen[slot]:
            seen[slot].add(str(key))
            fresh.append(edge)
    return fresh


def _short(exc: Exception) -> str:
    text = str(exc)
    if hasattr(exc, "errors"):
        try:
            first = exc.errors()[0]  # type: ignore[attr-defined]
            loc = ".".join(str(p) for p in first.get("loc", ()))
            return f"{loc}: {first.get('msg', '')}".strip(": ")[:300]
        except Exception:  # noqa: BLE001
            pass
    return text[:300]
