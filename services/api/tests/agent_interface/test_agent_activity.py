"""Agent Interface: ledger rows grouped by calling client, with the evidence."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from actions.agent_interface import service as S
from middleware.middleware import _access_client_label


def _rec(i, *, client="claude-code/2.1", protocol="mcp", outcome="allowed", cap="entities.list",
         at="2026-11-24T10:00:00+00:00", tenant="t1", event_type="access.interaction"):
    meta = {"surface": "mcp_http", "protocol": protocol, "capability_id": cap, "outcome": outcome,
            "operation": "read", "http_status": 200 if outcome == "allowed" else 403,
            "request_id": f"req-{i}", "credential_class": "api_key"}
    if client:
        meta["client_reported"] = client
    return {"audit_event_id": f"audit-{i}", "tenant_id": tenant, "event_type": event_type,
            "actor_id": "user-1", "actor_type": "tenant_user", "resource_id": cap, "action": "read",
            "outcome": outcome, "metadata": meta, "integrity_hash": "h", "created_at": at}


def test_rows_group_by_client_and_protocol_newest_first():
    out = S.summarize([
        _rec(1, at="2026-11-24T10:00:00+00:00"),
        _rec(2, at="2026-11-24T11:00:00+00:00", cap="profile360.get"),
        _rec(3, client="gemini-cli/0.9", at="2026-11-24T09:00:00+00:00", outcome="blocked"),
        _rec(4, client=None, protocol="cli", at="2026-11-24T08:00:00+00:00", outcome="failed"),
        _rec(5, event_type="access.other"),
    ])
    assert out["totals"] == {"interactions": 4, "allowed": 2, "blocked": 1, "failed": 1}
    assert out["scanned"] == 4 and out["truncated"] is False
    clients = {(c["client_reported"], c["protocol"]): c for c in out["clients"]}
    claude = clients[("claude-code/2.1", "mcp")]
    assert claude["interactions"] == 2 and claude["first_seen"] < claude["last_seen"]
    assert {c["capability_id"] for c in claude["capabilities"]} == {"entities.list", "profile360.get"}
    assert clients[("gemini-cli/0.9", "mcp")]["blocked"] == 1
    assert clients[(S.UNREPORTED, "cli")]["failed"] == 1
    assert [r["request_id"] for r in out["recent"]] == ["req-2", "req-1", "req-3", "req-4"]
    assert out["recent"][0]["audit_event_id"] == "audit-2" and out["recent"][0]["integrity_hash_present"]
    assert "not verified identity" in out["client_label_basis"]


def test_filters_and_since_narrow_the_rows():
    records = [_rec(1, at="2026-11-24T10:00:00+00:00"), _rec(2, at="2026-11-20T10:00:00+00:00", outcome="blocked")]
    assert S.summarize(records, filters={"outcome": "blocked"})["matched"] == 1
    assert S.summarize(records, since="2026-11-23T00:00:00Z")["matched"] == 1
    assert S.summarize(records, filters={"client_reported": "nope"})["clients"] == []


async def test_activity_reads_only_the_tenants_access_interactions():
    calls = []

    class _Repo:
        async def find_page_desc(self, filters, *, before, limit):
            calls.append(filters)
            return [] if before else [{**_rec(1), "id": "audit-1"}]

    out = await S.agent_activity("t1", repo=_Repo())
    assert calls[0] == {"tenant_id": "t1", "event_type": "access.interaction"}
    assert out["matched"] == 1


async def test_route_requires_admin(monkeypatch):
    from actions.agent_interface import routes
    from shared.common.common import ForbiddenError

    class _Tenant:
        tenant_id = "t1"

        def __init__(self, ok):
            self.ok = ok

        def require_permission(self, p):
            assert p == "admin"
            if not self.ok:
                raise ForbiddenError("Missing permission: admin")

    async def fake(tenant_id, **kw):
        return {"matched": 0, "tenant": tenant_id, **kw}
    monkeypatch.setattr(S, "agent_activity", fake)
    with pytest.raises(ForbiddenError):
        await routes.get_agent_activity(SimpleNamespace(state=SimpleNamespace(tenant=_Tenant(False))))
    body = await routes.get_agent_activity(SimpleNamespace(state=SimpleNamespace(tenant=_Tenant(True))),
                                           outcome="blocked", protocol=None, client=None, capability=None,
                                           since=None, limit=10, cursor=None)
    assert body["data"]["tenant"] == "t1" and body["data"]["filters"]["outcome"] == "blocked"


def test_client_label_is_printable_and_bounded():
    assert _access_client_label("claude-code/2.1  (linux)") == "claude-code/2.1 (linux)"
    assert _access_client_label("x\x01y") is None
    assert _access_client_label(None) is None
    assert len(_access_client_label("a" * 400)) == 128
