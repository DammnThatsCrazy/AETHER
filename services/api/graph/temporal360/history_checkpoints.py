"""History checkpoints (C2): resume KNOWN_THEN replay instead of replaying the
whole ledger.

A checkpoint is the raw replay state after a ledger prefix: every row up to
``ledger_offset``, all recorded at or before ``recorded_through``. For a
KNOWN_THEN read at τ, the newest checkpoint with ``recorded_through <= τ`` is
a valid starting point: replay then continues with only the rows after its
offset that were recorded by τ, so even rows written out of order are
counted. The result is digest-identical to a full replay (tested).

* **Checksummed.** The state goes through ``StorageManager`` (resource
  ``graph_history_checkpoints``, zstd). On load its state digest is
  recomputed; any mismatch discards the checkpoint and replay runs in full.
* **Privacy.** A checkpoint holds raw payloads, exactly like the ledger rows
  it summarizes, and serving still applies structure-only erasure. A tenant
  erasure deletes every checkpoint for that tenant (the graph erasure plane
  calls :meth:`HistoryCheckpointStore.delete_tenant`), so no stored snapshot
  outlives an erasure.
* **Storage off.** When externalization is disabled, saving is a no-op and
  reads replay in full, as before.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.graph.graph import Edge, Vertex
from shared.graph.mutation_gateway import GraphReplayState, _digest_state
from shared.logger.logger import get_logger

logger = get_logger("aether.graph.history_checkpoints")

RESOURCE_TYPE = "graph_history_checkpoints"
CODEC_VERSION = 1
KEEP_PER_TENANT = 8
# Materialize when this many rows have accumulated since the last checkpoint.
DEFAULT_EVERY_ROWS = 50_000


class HistoryCheckpointIndex(BaseRepository):
    def __init__(self) -> None:
        super().__init__(RESOURCE_TYPE)  # descriptor rows; payloads are externalized


def encode_state(state: GraphReplayState) -> bytes:
    document = {
        "v": CODEC_VERSION,
        "digest": state.digest,
        "vertices": [{"t": v.vertex_type, "id": v.vertex_id, "p": v.properties}
                     for v in state.vertices.values()],
        "edges": [{"t": e.edge_type, "f": e.from_vertex_id, "to": e.to_vertex_id, "p": e.properties}
                  for e in state.edges],
    }
    return json.dumps(document, separators=(",", ":"), sort_keys=True, default=str).encode()


def decode_state(payload: bytes) -> GraphReplayState:
    document = json.loads(payload)
    if document.get("v") != CODEC_VERSION:
        raise ValueError("unknown checkpoint codec")
    vertices = {d["id"]: Vertex(vertex_type=d["t"], vertex_id=d["id"], properties=dict(d["p"]))
                for d in document["vertices"]}
    edges = [Edge(edge_type=d["t"], from_vertex_id=d["f"], to_vertex_id=d["to"], properties=dict(d["p"]))
             for d in document["edges"]]
    digest = _digest_state(vertices.values(), edges)
    if digest != document.get("digest"):
        raise ValueError("checkpoint digest mismatch")
    return GraphReplayState(vertices=vertices, edges=edges, digest=digest)


def _instant(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class HistoryCheckpointStore:
    def __init__(self, manager: Any = None, index: Optional[HistoryCheckpointIndex] = None) -> None:
        self._manager = manager
        self._index = index or HistoryCheckpointIndex()

    def _storage(self) -> Any:
        if self._manager is None:
            from shared.storage.manager import StorageManager

            self._manager = StorageManager()
        return self._manager

    async def _rows(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = await self._index.find_many(filters={"tenant_id": tenant_id}, limit=KEEP_PER_TENANT * 4)
        return sorted(rows, key=lambda r: int(r.get("ledger_offset") or 0), reverse=True)

    async def list_for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        """Checkpoint descriptors for a tenant, newest first (no payloads)."""
        return [{k: row.get(k) for k in ("ledger_offset", "recorded_through", "row_count",
                                          "digest", "codec_version", "saved_at")}
                for row in await self._rows(tenant_id)]

    async def save(self, tenant_id: str, state: GraphReplayState, *, ledger_offset: int,
                   recorded_through: str, row_count: int) -> Optional[dict[str, Any]]:
        from shared.storage.manager import StoragePolicyViolationError

        try:
            descriptor = await self._storage().externalize(
                RESOURCE_TYPE, tenant_id, payload=encode_state(state),
                lineage=(f"ledger_offset:{ledger_offset}",))
        except StoragePolicyViolationError:
            return None
        key = f"{tenant_id}:{ledger_offset}"
        row = {"tenant_id": tenant_id, "ledger_offset": int(ledger_offset),
               "recorded_through": recorded_through, "row_count": int(row_count),
               "digest": state.digest, "codec_version": CODEC_VERSION,
               "descriptor": descriptor.to_dict(),
               "saved_at": datetime.now(timezone.utc).isoformat()}
        if await self._index.find_by_id(key):
            await self._index.update(key, row)
        else:
            await self._index.insert(key, row)
        for stale in (await self._rows(tenant_id))[KEEP_PER_TENANT:]:
            await self._remove(stale)
        return row

    async def latest_before(self, tenant_id: str, as_of: Optional[str]
                            ) -> Optional[tuple[GraphReplayState, dict[str, Any]]]:
        """The newest usable checkpoint for KNOWN_THEN at ``as_of`` (None = now)."""
        from shared.storage.descriptor import StorageDescriptor

        cutoff = _instant(as_of) if as_of else None
        for row in await self._rows(tenant_id):
            through = _instant(row.get("recorded_through"))
            if cutoff is not None and (through is None or through > cutoff):
                continue
            if row.get("codec_version") != CODEC_VERSION:
                continue
            try:
                payload = await self._storage().hydrate(StorageDescriptor.from_dict(row["descriptor"]))
                return decode_state(payload), row
            except Exception as exc:  # a bad checkpoint means replay in full
                logger.warning("graph_history_checkpoint_unusable", extra={"error": type(exc).__name__})
                return None
        return None

    async def delete_tenant(self, tenant_id: str) -> int:
        rows = await self._rows(tenant_id)
        for row in rows:
            await self._remove(row)
        return len(rows)

    async def _remove(self, row: dict[str, Any]) -> None:
        locator = (row.get("descriptor") or {}).get("locator")
        if locator:
            try:
                self._storage().object_store.delete(locator)
            except Exception as exc:  # an orphan object is reported, not fatal
                logger.warning("graph_history_checkpoint_delete_failed", extra={"error": type(exc).__name__})
        await self._index.delete(f"{row['tenant_id']}:{row['ledger_offset']}")


async def materialize_checkpoint(tenant_id: str, *, ledger: Any = None,
                                 store: Optional[HistoryCheckpointStore] = None,
                                 every_rows: int = DEFAULT_EVERY_ROWS) -> dict[str, Any]:
    """Write a new checkpoint when ``every_rows`` rows accumulated since the last."""
    from graph.temporal360.history_replay import _KNOWN_NOW_LIMIT
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
    from shared.graph.mutation_gateway import replay_state

    ledger = ledger or GraphMutationLedgerRepository()
    store = store or HistoryCheckpointStore()
    now = datetime.now(timezone.utc).isoformat()
    base = await store.latest_before(tenant_id, None)
    after = int(base[1]["ledger_offset"]) if base else None
    rows = await ledger.list_records_known_as_of(tenant_id, now, limit=_KNOWN_NOW_LIMIT, after_offset=after)
    if len(rows) < every_rows:
        return {"tenant_id": tenant_id, "written": False, "new_rows": len(rows)}
    state = replay_state(rows, initial=base[0] if base else None)
    stamps = [_instant(r.get("recorded_at")) for r in rows]
    if base:
        stamps.append(_instant(base[1].get("recorded_through")))
    through = max((t for t in stamps if t is not None), default=_instant(now)).isoformat()
    row = await store.save(tenant_id, state, ledger_offset=int(rows[-1]["ledger_offset"]),
                           recorded_through=str(through),
                           row_count=(int(base[1]["row_count"]) if base else 0) + len(rows))
    return {"tenant_id": tenant_id, "written": row is not None, "new_rows": len(rows),
            "ledger_offset": rows[-1]["ledger_offset"]}


HISTORY_CHECKPOINT_JOB_TYPE = "graph.history_checkpoint"


def register_history_checkpoint_handler() -> None:
    """Internal job: materialize a checkpoint when enough rows accumulated."""
    from workers.jobs.handlers import HANDLER_REGISTRY, JobOutcome, register_handler

    if HISTORY_CHECKPOINT_JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(HISTORY_CHECKPOINT_JOB_TYPE, tenant_invocable=False)
    async def _handle(payload, ctx):
        every = int((payload or {}).get("every_rows") or DEFAULT_EVERY_ROWS)
        result = await materialize_checkpoint(ctx.tenant_id, every_rows=every)
        return JobOutcome(status="succeeded", result=result, error=None)


__all__ = [
    "HISTORY_CHECKPOINT_JOB_TYPE",
    "register_history_checkpoint_handler",
    "DEFAULT_EVERY_ROWS",
    "HistoryCheckpointStore",
    "decode_state",
    "encode_state",
    "materialize_checkpoint",
]
