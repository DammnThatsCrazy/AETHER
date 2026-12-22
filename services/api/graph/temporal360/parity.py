"""Graph history parity: is the mutation ledger the truth the projection serves? (C2)

``historical_reconstruction_ready`` (``scripts/production_status.py``) needs two
facts measured against a deployed graph, never asserted:

* **parity**: replaying the tenant's full ledger reproduces the digest of the
  live projected graph (``current_graph_digest``). Anything written around the
  gateway, or before shadow mode was switched on, breaks parity. That is the
  point: enforce is only safe once a fresh tenant's history matches.
* **digest**: reconstruction is reproducible. Replaying the same prefix twice,
  and through :class:`GraphHistoryReplay`, yields one integrity digest.

Each run records a ``graph_checkpoints`` row (scope ``history_parity``), so the
staging evidence file cites stored checkpoints. Read-only on the graph; the
only write is the checkpoint row.
"""

from __future__ import annotations

from typing import Any, Optional

from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
from shared.graph.mutation_gateway import current_graph_digest, replay_ledger

HISTORY_PARITY_JOB_TYPE = "graph.history_parity"
CHECKPOINT_SCOPE = "history_parity"
_LEDGER_LIMIT = 100_000


async def verify_history_parity(
    tenant_id: str,
    *,
    graph_client: Any = None,
    ledger: Optional[GraphMutationLedgerRepository] = None,
    record: bool = True,
) -> dict[str, Any]:
    """Measure ledger/projection parity and replay reproducibility for one tenant."""
    from graph.temporal360.history_replay import GraphHistoryReplay
    from shared.graph.graph import get_graph_client

    ledger = ledger or GraphMutationLedgerRepository()
    client = graph_client or get_graph_client()
    rows = await ledger.list_records(tenant_id, limit=_LEDGER_LIMIT)
    ledger_digest = replay_ledger(rows)
    replayed_again = replay_ledger(rows)
    authority = await GraphHistoryReplay(ledger).known_now(tenant_id)
    projection_digest = await current_graph_digest(client, tenant_id)

    truncated = len(rows) >= _LEDGER_LIMIT
    result = {
        "tenant_id": tenant_id,
        "ledger_rows": len(rows),
        "last_offset": rows[-1].get("ledger_offset") if rows else None,
        "ledger_digest": ledger_digest,
        "projection_digest": projection_digest,
        "parity_verified": bool(rows) and not truncated and ledger_digest == projection_digest,
        "digest_verified": bool(rows) and not truncated
        and ledger_digest == replayed_again == authority.integrity_digest,
        "truncated": truncated,
    }
    if record and rows:
        checkpoint = await ledger.record_checkpoint(
            tenant_id, CHECKPOINT_SCOPE, ledger_digest, mutation_offset=result["last_offset"]
        )
        result["checkpoint_id"] = checkpoint["checkpoint_id"]
    return result


def register_history_parity_handler() -> None:
    """Register the internal-only parity job (operators run it per tenant)."""
    from workers.jobs.handlers import HANDLER_REGISTRY, JobOutcome, register_handler

    if HISTORY_PARITY_JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(HISTORY_PARITY_JOB_TYPE, tenant_invocable=False)
    async def _handle(payload, ctx):
        result = await verify_history_parity(ctx.tenant_id)
        from graph.temporal360.enforcement import record_parity_result

        # A passing run promotes the tenant to enforce (when shadow is global).
        result["enforcement"] = await record_parity_result(result)
        # Every run, passing or failing, is the tenant's latest parity status.
        from graph.temporal360.history_health import record_parity_status

        await record_parity_status(result)
        ok = result["parity_verified"] and result["digest_verified"]
        return JobOutcome(
            status="succeeded" if ok else "failed",
            result=result,
            error=None if ok else "ledger replay does not match the projected graph",
        )


__all__ = [
    "CHECKPOINT_SCOPE",
    "HISTORY_PARITY_JOB_TYPE",
    "register_history_parity_handler",
    "verify_history_parity",
]
