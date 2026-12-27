"""A request-scoped pool handle for sequential campaign report queries."""

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from repositories.repos import get_pool


class ReportSnapshot:
    """Expose the pool's acquire interface without checking out another connection."""

    def __init__(self, connection: Any):
        self._connection = connection

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[Any]:
        # A failed spend or credit query is recoverable. Roll back its savepoint
        # before the reader handles the error so the snapshot stays usable.
        async with self._connection.transaction():
            yield self._connection


@asynccontextmanager
async def campaign_snapshot() -> AsyncIterator[ReportSnapshot | None]:
    pool = await get_pool()
    if pool is None:
        yield None
        return
    async with pool.acquire() as connection:
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            yield ReportSnapshot(connection)
