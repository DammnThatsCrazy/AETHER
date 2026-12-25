"""Saved propagation runs: persistence, staleness and recompute.

A saved run is derived intelligence. It keeps the query, the computed run and
its inputs (the grants of the fills it used and a digest of the linked
population). Reading it back checks those inputs against the current state:

* ``source_grant_revoked`` — a grant behind one of its fills is no longer active;
* ``linked_population_changed`` — links were added, revoked or reassigned;
* ``algorithm_changed`` — an earlier version of the calculation made it.

A recompute works out again only the episodes whose own inputs changed: their
members, the exposures that touch one of them, and the linked population.

A stale run is still returned (it is a record of what was computed), marked
``stale`` with its reasons; ``recompute`` runs the same query again and saves
the new run with ``supersedes`` pointing at the old one. Run ids are
deterministic, so an unchanged recompute yields the same id: the saved record
is then left exactly as it was (no self-supersession, no rewritten timestamp)
and returned with fresh staleness. Nothing here writes graph truth.
"""

from __future__ import annotations

from typing import Any, Optional

from intelligence.propagation.contracts import (
    ALGORITHM_VERSION,
    DiffusionEpisode,
    ExposureChannel,
    PropagationQuery,
    PropagationRun,
    from_plain,
)
from intelligence.propagation.engine import EpisodeCache, episode_key
from shared.common.common import utc_now

SAVED_RUN_LIST_LIMIT = 100


def query_from_dict(data: dict[str, Any]) -> PropagationQuery:
    fields = dict(data)
    fields["instrument_keys"] = tuple(fields.get("instrument_keys") or ())
    fields["channels"] = tuple(ExposureChannel(c) for c in (fields.get("channels") or ()))
    return PropagationQuery(**fields)


def _subject_refs(run: dict[str, Any]) -> list[str]:
    """Every subject a run names (adopters, seeds, path ends, hops, signals)."""
    refs: set[str] = set()

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and value and (
            key.endswith("_subject")
            or key in ("subject_id", "subject_ids", "subjects", "subject_refs",
                       "lockstep_groups", "shared_funding_pairs")
        ):
            refs.add(value)

    walk(run.get("episodes") or [])
    return sorted(refs)


class PropagationRunStore:
    def __init__(
        self, *, repo: Any = None, link_service: Any = None, grant_service: Any = None,
        service_factory: Any = None,
    ) -> None:
        self._repo = repo
        self._links = link_service
        self._grants = grant_service
        self._service_factory = service_factory

    def _repository(self) -> Any:
        if self._repo is None:
            from repositories.repos import PropagationRunRepository

            self._repo = PropagationRunRepository()
        return self._repo

    def _link_service(self) -> Any:
        if self._links is None:
            from value.derivatives.account_links import VenueAccountLinkService

            self._links = VenueAccountLinkService()
        return self._links

    def _grant_service(self) -> Any:
        if self._grants is None:
            from connectors.integrations.data_rights.service import data_rights_service

            self._grants = data_rights_service
        return self._grants

    def _service(self) -> Any:
        if self._service_factory is not None:
            return self._service_factory()
        from intelligence.propagation.service import PropagationService

        return PropagationService()

    async def save(
        self, run: PropagationRun, inputs: Any, *, include_live: bool, supersedes: Optional[str] = None,
    ) -> dict[str, Any]:
        body = run.to_dict()
        record = {
            "run_id": run.run_id,
            "tenant_id": run.tenant_id,
            "query": body["query"],
            "run": body,
            "include_live": include_live,
            "grant_refs": list(getattr(inputs, "grant_refs", ()) or ()),
            "population_digest": getattr(inputs, "population_digest", None),
            "episode_inputs": dict(getattr(inputs, "episode_inputs", None) or {}),
            "worked_out": {"again": getattr(inputs, "episodes_computed", 0), "unchanged": getattr(inputs, "episodes_reused", 0)},
            "subject_refs": _subject_refs(body),
            "supersedes": supersedes,
            "saved_at": utc_now().isoformat(),
        }
        existing = await self._repository().get_for_tenant(run.tenant_id, run.run_id)
        if existing is None:
            await self._repository().insert(run.run_id, record)
        else:
            await self._repository().update(run.run_id, {**existing, **record})
        return record

    async def list(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = await self._repository().list_for_tenant(tenant_id, limit=SAVED_RUN_LIST_LIMIT)
        return [
            {k: r.get(k) for k in ("run_id", "saved_at", "include_live", "supersedes", "query")}
            for r in sorted(rows, key=lambda r: str(r.get("saved_at") or ""), reverse=True)
        ]

    async def get(self, tenant_id: str, run_id: str) -> Optional[dict[str, Any]]:
        record = await self._repository().get_for_tenant(tenant_id, run_id)
        if record is None:
            return None
        reasons, withheld = await self._staleness(tenant_id, record)
        if withheld:
            # Its people and evidence may no longer be read. A recompute answers from what still may.
            record = {k: record.get(k) for k in ("run_id", "tenant_id", "query", "include_live", "supersedes", "saved_at")}
            record["run"] = {"run_id": run_id, "query": record["query"], "episodes": [], "limitations": []}
        return {**record, "stale": bool(reasons), "stale_reasons": reasons, "withheld": withheld}

    async def _staleness(self, tenant_id: str, record: dict[str, Any]) -> tuple[list[str], list[str]]:
        """Why the run is out of date, and which of those reasons also close its contents."""
        from intelligence.propagation.service import population_digest

        reasons: list[str] = []
        withheld: list[str] = []
        if (record.get("run") or {}).get("algorithm_version") != ALGORITHM_VERSION:
            reasons.append("algorithm_changed")
        for grant_id in record.get("grant_refs") or []:
            grant = await self._grant_service().get_grant(grant_id, tenant_id=tenant_id)
            status = getattr(getattr(grant, "status", None), "value", getattr(grant, "status", None))
            if grant is None or status != "active" or getattr(grant, "revoked_at", None) is not None:
                reasons.append("source_grant_revoked")
                withheld.append("source_grant_revoked")
                break
        try:
            current, partial = await self._link_service().subjects_by_account_bounded(tenant_id)
        except Exception:  # noqa: BLE001 - unknown is reported, never assumed fresh
            reasons.append("linked_population_unverifiable")
        else:
            if population_digest(current) != record.get("population_digest"):
                reasons.append("linked_population_changed")
            if not partial and set(record.get("subject_refs") or ()) - set(current.values()):
                withheld.append("member_no_longer_linked")
        return reasons, withheld

    async def recompute(self, tenant_id: str, run_id: str) -> Optional[dict[str, Any]]:
        record = await self._repository().get_for_tenant(tenant_id, run_id)
        if record is None:
            return None
        query = query_from_dict(record["query"])
        if query.tenant_id != tenant_id:
            return None
        service = self._service()
        saved = record.get("run") or {}
        cache = EpisodeCache()
        if saved.get("algorithm_version") == ALGORITHM_VERSION and record.get("episode_inputs"):
            cache = EpisodeCache(inputs=dict(record["episode_inputs"]), episodes={
                episode_key(e["instrument_key"], e["side"]): from_plain(DiffusionEpisode, e) for e in saved.get("episodes") or []})
        run = await service.run(query, include_live=bool(record.get("include_live")), cache=cache)
        if run.run_id == run_id:
            # Same result: nothing to supersede. The provenance it was judged
            # against can still move (another account linked to an existing
            # subject leaves the result unchanged but changes the population),
            # so refresh it in place instead of keeping a stale digest.
            inputs = service.last_inputs
            fresh = {
                "grant_refs": list(getattr(inputs, "grant_refs", ()) or ()),
                "population_digest": getattr(inputs, "population_digest", None),
                "episode_inputs": dict(getattr(inputs, "episode_inputs", None) or {}),
            }
            if inputs is not None and any(record.get(k) != v for k, v in fresh.items()):
                await self._repository().update(
                    run_id, {**record, **fresh, "provenance_refreshed_at": utc_now().isoformat()},
                )
            return await self.get(tenant_id, run_id)
        return await self.save(run, service.last_inputs, include_live=bool(record.get("include_live")),
                               supersedes=run_id)

    async def erase_subject(self, tenant_id: str, subject_id: str) -> int:
        return await self._repository().delete_naming_subject(tenant_id, subject_id)


__all__ = ["PropagationRunStore", "query_from_dict"]
