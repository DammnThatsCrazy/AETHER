import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import Response

from actions.agent_correlation.keys import parse_keyring
from actions.agent_correlation.repository import CorrelationKeyIndexRepository
from actions.origin import receipts
from actions.origin.receipts import RECEIPT_HEADER, mint_receipt, record_receipt_use, verify_receipt

K1 = "k1:" + base64.urlsafe_b64encode(b"a" * 32).decode().rstrip("=")
K2 = "k2:" + base64.urlsafe_b64encode(b"b" * 32).decode().rstrip("=")
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
RING = parse_keyring([K1])


def _mint(**kw):
    args = {"tenant_id": "tenant-a", "audience": "aether-api", "request_id": "req-1", "now": NOW}
    args.update(kw)
    return mint_receipt(RING, **args)


def test_mint_verify_roundtrip():
    issued = _mint(task_ref="ctk_" + "x" * 20)
    check = verify_receipt(RING, issued.token, tenant_id="tenant-a", audience="aether-api", now=NOW)
    assert check.valid and check.reason is None
    assert check.receipt_id == issued.receipt_id and issued.receipt_id.startswith("orc_")
    assert check.request_id == "req-1" and check.task_ref == "ctk_" + "x" * 20
    assert issued.expires_at == NOW + timedelta(seconds=300)


def test_tampered_payload_rejected():
    prefix, payload, mac = _mint().token.split(".")
    forged = f"{prefix}.{payload[:-2]}AA.{mac}"
    assert verify_receipt(RING, forged, tenant_id="tenant-a", audience="aether-api", now=NOW).reason in {
        "signature", "malformed"}
    other = _mint(request_id="req-2").token.split(".")[2]
    assert verify_receipt(RING, f"{prefix}.{payload}.{other}", tenant_id="tenant-a", audience="aether-api",
                          now=NOW).reason == "signature"


def test_receipt_from_other_tenant_not_confirmed():
    check = verify_receipt(RING, _mint().token, tenant_id="tenant-b", audience="aether-api", now=NOW)
    assert not check.valid and check.reason == "tenant"


def test_wrong_audience_rejected():
    check = verify_receipt(RING, _mint().token, tenant_id="tenant-a", audience="shop-app", now=NOW)
    assert not check.valid and check.reason == "audience"


def test_expired_rejected():
    check = verify_receipt(RING, _mint().token, tenant_id="tenant-a", audience="aether-api",
                           now=NOW + timedelta(seconds=301))
    assert not check.valid and check.reason == "expired"


def test_ttl_is_bounded():
    import pytest

    with pytest.raises(ValueError):
        _mint(ttl=timedelta(seconds=901))


def test_malformed_and_oversized_rejected():
    for token in ("", "aor1.x", "nope.a.b", "aor1." + "a" * 2000 + ".b"):
        assert verify_receipt(RING, token, tenant_id="tenant-a", audience="aether-api", now=NOW).reason == "malformed"


def test_rotated_key_still_verifies():
    old = mint_receipt(parse_keyring([K2]), tenant_id="tenant-a", audience="aether-api", request_id="r", now=NOW)
    rotated = parse_keyring([K1, K2])
    assert verify_receipt(rotated, old.token, tenant_id="tenant-a", audience="aether-api", now=NOW).valid


async def test_replayed_receipt_detected():
    repo = CorrelationKeyIndexRepository()
    rid = _mint().receipt_id
    assert await record_receipt_use(repo, "tenant-a", rid, "obs-1", "req-1") is True
    assert await record_receipt_use(repo, "tenant-a", rid, "obs-1", "req-1") is True
    assert await record_receipt_use(repo, "tenant-a", rid, "obs-2", "req-9") is False


def _request():
    route = "/v1/entities"
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "https",
        "path": route, "raw_path": route.encode(), "query_string": b"",
        "headers": [(b"x-aether-access-surface", b"mcp_http"), (b"x-aether-task-ref", b"ctk_" + b"y" * 20)],
        "server": ("api.example.test", 443), "client": ("192.0.2.10", 1234),
    }
    request = Request(scope)
    from shared.auth.auth import Role

    request.state.tenant = SimpleNamespace(tenant_id="tenant-a", user_id="u", role=Role.EDITOR, permissions=[])
    request.state.request_id = "request-1"
    request.state.access_route_template = route
    return request


async def test_middleware_attaches_receipt_header(monkeypatch):
    import billing.billing.revops as revops
    import governance.security.audit_ledger as audit_ledger
    import journeys.notification_intelligence.delivery_outbox as delivery_outbox
    from middleware.middleware import _record_access_interaction

    audit = {}

    class Ledger:
        async def record(self, **kwargs):
            audit.update(kwargs)
            return SimpleNamespace(audit_event_id="audit-1")

    class Metering:
        async def record_event(self, event):
            return {}

    async def queue(tenant_id, event):
        return None

    monkeypatch.setattr(audit_ledger, "AuditLedger", Ledger)
    monkeypatch.setattr(revops, "MeteringService", Metering)
    monkeypatch.setattr(delivery_outbox, "queue_access_interaction_event", queue)
    monkeypatch.setattr(receipts, "receipt_keyring", lambda: RING)

    refs = await _record_access_interaction(_request(), Response(status_code=200))
    token = refs[RECEIPT_HEADER]
    check = verify_receipt(RING, token, tenant_id="tenant-a", audience="aether-api")
    assert check.valid and check.request_id == "request-1" and check.task_ref == "ctk_" + "y" * 20
    assert audit["metadata"]["origin_receipt_id"] == check.receipt_id


async def test_middleware_without_keys_mints_nothing(monkeypatch):
    import billing.billing.revops as revops
    import governance.security.audit_ledger as audit_ledger
    import journeys.notification_intelligence.delivery_outbox as delivery_outbox
    from middleware.middleware import _record_access_interaction

    class Ledger:
        async def record(self, **kwargs):
            return SimpleNamespace(audit_event_id="audit-1")

    class Metering:
        async def record_event(self, event):
            return {}

    async def queue(tenant_id, event):
        return None

    monkeypatch.setattr(audit_ledger, "AuditLedger", Ledger)
    monkeypatch.setattr(revops, "MeteringService", Metering)
    monkeypatch.setattr(delivery_outbox, "queue_access_interaction_event", queue)
    monkeypatch.setattr(receipts, "receipt_keyring", lambda: None)
    refs = await _record_access_interaction(_request(), Response(status_code=200))
    assert RECEIPT_HEADER not in refs
