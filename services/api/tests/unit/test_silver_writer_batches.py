from unittest.mock import AsyncMock, MagicMock

import pytest

from ingestion.silver.writer import SilverFactWriter


@pytest.mark.asyncio
async def test_insert_batches_consecutive_shapes_in_conflict_order():
    pool, connection = MagicMock(), AsyncMock()
    pool.acquire.return_value.__aenter__.return_value = connection
    rows = [{"id": "1"}, {"id": "2"}, {"id": "1", "name": "later"}, {"id": "3"}]
    count = await SilverFactWriter()._insert(pool, "facts", (("id", "text"), ("name", "text")), rows)
    assert count == 4
    assert [call[0] for call in connection.method_calls] == ["executemany", "execute", "execute"]
    assert connection.executemany.await_args.args[1] == [["1"], ["2"]]
    assert connection.execute.await_args_list[0].args[1:] == ("1", "later")
