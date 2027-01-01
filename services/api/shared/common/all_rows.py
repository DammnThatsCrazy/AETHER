"""``limit=ALL_ROWS``: every matching row, or an error. Never a silent part of them.

Counting, summing, erasing or revoking over "the first 1,000" is wrong the day
there are 1,001. A read decorated with :func:`allows_all_rows` fetches one row
past the ceiling and raises when it exists. A read that can really grow past
the ceiling belongs in SQL (a filter, a count or a sum), not here.
"""
from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from shared.common.common import AetherError, ErrorCode

Read = TypeVar("Read", bound=Callable[..., Awaitable[list[Any]]])


class AllRows(int):
    """An int, so wrappers pass it on through any ``limit`` parameter."""


ALL_ROWS = AllRows(100_000)


class TooManyRowsError(AetherError):
    def __init__(self, source: str, ceiling: int) -> None:
        super().__init__(
            ErrorCode.SERVICE_UNAVAILABLE,
            f"{source} has more than {ceiling:,} matching rows, so a complete answer is unavailable from this read",
        )


def allows_all_rows(read: Read) -> Read:
    """Let an async read that returns a list take ``limit=ALL_ROWS``."""
    parameters = inspect.signature(read).parameters
    position = list(parameters).index("limit")
    default = parameters["limit"].default

    @functools.wraps(read)
    async def complete(*args: Any, **kwargs: Any) -> list[Any]:
        limit = kwargs.get("limit", args[position] if len(args) > position else default)
        if not isinstance(limit, AllRows):
            return await read(*args, **kwargs)
        if len(args) > position:
            args = (*args[:position], int(limit) + 1, *args[position + 1:])
        else:
            kwargs["limit"] = int(limit) + 1
        rows = await read(*args, **kwargs)
        if len(rows) > limit:
            raise TooManyRowsError(getattr(args[0], "table_name", "") or read.__qualname__, int(limit))
        return rows

    return complete  # type: ignore[return-value]
