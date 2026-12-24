"""Per-tenant revocation epoch (PC-05): work made before a revocation is re-checked.

A decision taken when work was queued can go stale before the work is delivered.
Two events must reach data that has already been gathered:

- a tenant **raises a fence** (a category may no longer leave as it did), and
- a subject's **erasure is requested** (their rows must not be handed out again).

Each advances the tenant's epoch. Work records the epoch it was built under, and
is refused at delivery when the epoch has moved since. A refused export must be
regenerated, which runs under the current fences and after the erasure.

Withdrawing consent does not advance the epoch. It stops processing from that
point on, which the consent engine already enforces on every new decision. It
does not void data that was exported lawfully before.

Fail closed: if the epoch cannot be read, ``current`` raises and callers refuse.
"""
from __future__ import annotations

import time
from typing import Optional

from governance.security.contracts import now_iso
from governance.security.repositories import _ScopedRepo

REASONS = frozenset({
    "fence_raised", "erasure_requested", "erasure_completed", "consent_withdrawn", "tenant_offboarded",
})


class RevocationEpochError(RuntimeError):
    """The revocation epoch could not be read; the caller must refuse."""


class StaleAfterRevocation(Exception):
    """Work was built before a fence raise or erasure request and must be redone."""

    def __init__(self, built_under: int, current: int, reason: Optional[str]) -> None:
        self.built_under = built_under
        self.current = current
        self.reason = reason
        super().__init__(
            f"built under revocation epoch {built_under}, now {current}"
            f" ({reason or 'revocation'}): regenerate it"
        )


def epoch_at(timestamp: object) -> int:
    """The epoch value of a moment, for work that recorded only when it was built.

    Epochs are nanosecond clock values, so work stamped with a creation time is
    stale exactly when an advance came after that time. An unreadable time
    counts as epoch 0, which any revocation makes stale.
    """
    from shared.temporal.instant import coerce_utc_lenient

    try:
        moment = coerce_utc_lenient(timestamp)
    except Exception:  # noqa: BLE001
        return 0
    return int(moment.timestamp() * 1_000_000_000) if moment else 0


class RevocationEpochRepository(_ScopedRepo):
    """One row per tenant (table: governance_revocation_epochs)."""

    def __init__(self) -> None:
        super().__init__("governance_revocation_epochs")


_MAX_ADVANCE_ATTEMPTS = 8


def _row_id(tenant_id: str) -> str:
    return f"rev:{tenant_id}"


class RevocationEpochs:
    def __init__(self, repo: Optional[RevocationEpochRepository] = None) -> None:
        self._repo = repo or RevocationEpochRepository()

    async def _row(self, tenant_id: str) -> Optional[dict]:
        try:
            rows = await self._repo.list_for_tenant(tenant_id, limit=1)
        except Exception as exc:  # noqa: BLE001 - any store failure fails closed
            raise RevocationEpochError(f"revocation epoch unreadable for {tenant_id}") from exc
        return rows[0] if rows else None

    async def current(self, tenant_id: str) -> int:
        row = await self._row(tenant_id)
        return int(row.get("epoch", 0)) if row else 0

    async def advance(self, tenant_id: str, *, reason: str, actor_id: Optional[str] = None) -> int:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        if reason not in REASONS:
            raise ValueError(f"unknown revocation reason {reason!r}; expected one of {sorted(REASONS)}")
        # A clock value, never lower than the stored one, written by
        # compare-and-swap: a writer whose read went stale re-reads and writes a
        # later value, so a delayed advance can never roll the epoch back.
        for _ in range(_MAX_ADVANCE_ATTEMPTS):
            row = await self._row(tenant_id)
            stored = int(row.get("epoch", 0)) if row else 0
            epoch = max(stored + 1, time.time_ns())
            record = {
                "tenant_id": tenant_id,
                "epoch": epoch,
                "last_reason": reason,
                "last_actor_id": actor_id,
                "advanced_at": now_iso(),
            }
            try:
                if row is None:
                    won = await self._repo.insert_if_absent(_row_id(tenant_id), record, tenant_id)
                else:
                    record["created_at"] = row.get("created_at")
                    won = await self._repo.replace_if_matches(
                        _row_id(tenant_id), record, tenant_id, {"epoch": stored},
                    )
            except Exception as exc:  # noqa: BLE001 - a failed write is not an advance
                raise RevocationEpochError(f"revocation epoch not advanced for {tenant_id}") from exc
            if won:
                return epoch
        raise RevocationEpochError(
            f"revocation epoch for {tenant_id} kept changing; not advanced after "
            f"{_MAX_ADVANCE_ATTEMPTS} attempts"
        )

    async def assert_fresh(self, tenant_id: str, built_under: Optional[int]) -> None:
        """Refuse work built under an older epoch. Unrecorded work counts as epoch 0."""
        row = await self._row(tenant_id)
        current = int(row.get("epoch", 0)) if row else 0
        built = int(built_under or 0)
        if built < current:
            raise StaleAfterRevocation(built, current, row.get("last_reason") if row else None)


revocation_epochs = RevocationEpochs()
