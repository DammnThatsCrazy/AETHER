import uuid

import pytest

from repositories.repos import BaseRepository


class _Repo(BaseRepository):
    def __init__(self) -> None:
        super().__init__(f"test_page_desc_{uuid.uuid4().hex[:8]}")


async def test_find_page_desc_orders_and_excludes_cursor_row():
    repo = _Repo()
    for i in range(7):
        await repo.insert(f"r{i}", {"tenant_id": "t1", "kind": "x"})
    # Force identical timestamps on three rows: ordering falls back to id.
    for rid in ("r1", "r2", "r3"):
        repo._store[rid]["created_at"] = "2026-12-19T00:00:00+00:00"  # noqa: SLF001 - test seam
    await repo.insert("other", {"tenant_id": "t2", "kind": "x"})

    seen: list[str] = []
    before = None
    while True:
        page = await repo.find_page_desc({"tenant_id": "t1"}, before=before, limit=2)
        if not page:
            break
        seen += [r["id"] for r in page]
        before = (page[-1]["created_at"], page[-1]["id"])
    assert sorted(seen) == [f"r{i}" for i in range(7)] and len(seen) == len(set(seen))
    keys = [(repo._store[r]["created_at"], r) for r in seen]  # noqa: SLF001
    assert keys == sorted(keys, reverse=True)


async def test_find_page_desc_rejects_explicit_column_repos():
    class _Explicit(_Repo):
        _jsonb_mode = False

    with pytest.raises(NotImplementedError):
        await _Explicit().find_page_desc({}, before=None, limit=1)
