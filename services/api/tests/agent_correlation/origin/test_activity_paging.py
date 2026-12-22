"""Agent activity pages through every access interaction with a keyset cursor."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from actions.agent_interface import service as S
from repositories.repos import BaseRepository


class _AuditRepo(BaseRepository):
    def __init__(self) -> None:
        super().__init__(f"test_audit_{uuid.uuid4().hex[:8]}")


async def _seed(repo, n, *, tenant="t1", client="claude-code/2.1", outcome="allowed", start=0):
    for i in range(start, start + n):
        await repo.insert(f"audit-{i:05d}", {
            "audit_event_id": f"audit-{i:05d}", "tenant_id": tenant, "event_type": "access.interaction",
            "actor_id": "u", "actor_type": "tenant_user", "resource_id": "entities.list", "action": "read",
            "outcome": outcome, "integrity_hash": "h",
            "metadata": {"protocol": "mcp", "client_reported": client, "outcome": outcome, "request_id": f"r{i}"},
        })


async def test_activity_pages_through_all_rows():
    repo = _AuditRepo()
    await _seed(repo, 1203)
    await _seed(repo, 5, tenant="t2", start=5000)
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        out = await S.agent_activity("t1", repo=repo, limit=500, cursor=cursor)
        pages += 1
        seen += [r["audit_event_id"] for r in out["recent"]]
        assert out["summary_scope"] == "page" and out["truncated"] is (out["next_cursor"] is not None)
        cursor = out["next_cursor"]
        if cursor is None:
            break
        assert pages < 10
    assert len(seen) == 1203 and len(set(seen)) == 1203


async def test_sparse_filter_still_advances(monkeypatch):
    monkeypatch.setattr(S, "MAX_SCAN", 100)
    monkeypatch.setattr(S, "BATCH", 50)
    repo = _AuditRepo()
    await _seed(repo, 300, outcome="allowed")
    out = await S.agent_activity("t1", repo=repo, filters={"outcome": "blocked"}, limit=10)
    assert out["recent"] == [] and out["next_cursor"] is not None and out["scanned"] == 100
    nxt = await S.agent_activity("t1", repo=repo, filters={"outcome": "blocked"}, limit=10, cursor=out["next_cursor"])
    assert nxt["scanned"] == 100 and nxt["next_cursor"] != out["next_cursor"]


def test_bad_cursor_rejected():
    with pytest.raises(ValueError):
        S.decode_cursor("not-a-cursor")
    assert S.decode_cursor(S.encode_cursor("2026-12-19T00:00:00+00:00", "a1")) == ("2026-12-19T00:00:00+00:00", "a1")


async def test_bad_cursor_is_422():
    from fastapi import HTTPException

    from actions.agent_interface import routes

    class _Tenant:
        tenant_id = "t1"

        def require_permission(self, p):
            return None

    with pytest.raises(HTTPException) as exc:
        await routes.get_agent_activity(SimpleNamespace(state=SimpleNamespace(tenant=_Tenant())),
                                        outcome=None, protocol=None, client=None, capability=None,
                                        since=None, limit=10, cursor="%%%")
    assert exc.value.status_code == 422


async def test_activity_still_admin_only():
    from actions.agent_interface import routes
    from shared.common.common import ForbiddenError

    class _Tenant:
        tenant_id = "t1"

        def require_permission(self, p):
            raise ForbiddenError(f"Missing permission: {p}")

    with pytest.raises(ForbiddenError):
        await routes.get_agent_activity(SimpleNamespace(state=SimpleNamespace(tenant=_Tenant())))


async def test_recent_rows_carry_registry_identity():
    repo = _AuditRepo()
    await _seed(repo, 1, client="Claude-Desktop/1.2")
    await _seed(repo, 1, client="zeta-agent/0.1", start=10)
    out = await S.agent_activity("t1", repo=repo)
    by_client = {r["client_reported"]: r for r in out["recent"]}
    claude = by_client["Claude-Desktop/1.2"]
    assert claude["identity"]["product"]["value"] == "claude" and claude["identity"]["product"]["state"] == "reported"
    assert claude["identity"]["surface"]["value"] == "desktop" and claude["mapping_version"] >= 1
    assert by_client["zeta-agent/0.1"]["identity"]["product"]["state"] == "unknown"


async def test_since_stops_the_scan():
    repo = _AuditRepo()
    await _seed(repo, 3)
    for rid in list(repo._store):  # noqa: SLF001 - test seam
        repo._store[rid]["created_at"] = "2026-01-01T00:00:00+00:00"
    out = await S.agent_activity("t1", repo=repo, since="2026-06-01T00:00:00Z")
    assert out["recent"] == [] and out["next_cursor"] is None
