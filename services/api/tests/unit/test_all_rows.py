"""``limit=ALL_ROWS`` returns every row or raises; it never returns part of them."""
import pytest

from repositories.repos import BaseRepository
from shared.common import all_rows
from shared.common.all_rows import ALL_ROWS, AllRows, TooManyRowsError, allows_all_rows


class _Store:
    table_name = "things"

    def __init__(self, count):
        self.rows = [{"id": n} for n in range(count)]

    @allows_all_rows
    async def read(self, tenant, limit=AllRows(3)):
        return self.rows[:limit]

    async def wrapped(self, *, limit):
        return await self.read("t", limit=limit)


@pytest.mark.parametrize("call", [
    lambda s: s.read("t"), lambda s: s.read("t", AllRows(3)),
    lambda s: s.read("t", limit=AllRows(3)), lambda s: s.wrapped(limit=AllRows(3)),
])
async def test_every_way_of_asking_is_complete_or_an_error(call):
    assert len(await call(_Store(3))) == 3
    with pytest.raises(TooManyRowsError, match="things has more than 3"):
        await call(_Store(4))


async def test_a_plain_limit_is_still_a_plain_limit():
    assert len(await _Store(4).read("t", limit=2)) == 2


async def test_repository_reads_past_the_old_caps():
    repo = BaseRepository("all_rows_probe")
    for n in range(1_205):
        await repo.insert(f"row-{n}", {"tenant_id": "t-all", "n": n})
    assert len(await repo.find_many({"tenant_id": "t-all"}, limit=ALL_ROWS)) == 1_205


def test_ceiling_is_reported_as_unavailable_not_as_a_client_error():
    assert all_rows.TooManyRowsError("x", 1).code == all_rows.ErrorCode.SERVICE_UNAVAILABLE
