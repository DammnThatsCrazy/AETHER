"""A store that cannot be read is an outage, never "no", "none" or "all good"."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

import middleware.middleware as mw
import shared.auth.auth as auth
from shared.common.common import ServiceUnavailableError, UnauthorizedError

DOWN = ConnectionError("store down")


def _bearer(token: str) -> Request:
    return Request({
        "type": "http", "method": "GET", "path": "/v1/me", "query_string": b"",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
    })


class _Keys:
    def __init__(self, failure):
        self.validate_async = AsyncMock(side_effect=failure)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["keys", "sessions"])
async def test_sign_in_outage_is_503_and_a_bad_token_is_still_401(monkeypatch, failing):
    invalid = UnauthorizedError("Invalid API key")
    monkeypatch.setattr(mw, "_resolve_trust_plane_context", AsyncMock(return_value=None))
    sessions = AsyncMock(return_value=None)
    monkeypatch.setattr(mw, "_resolve_session_token", sessions)

    with pytest.raises(UnauthorizedError):
        await mw._authenticate_async(_bearer("nope"), auth.JWTHandler(), _Keys(invalid))

    if failing == "sessions":
        sessions.side_effect = ServiceUnavailableError("Sign-in check")
    with pytest.raises(ServiceUnavailableError):
        await mw._authenticate_async(
            _bearer("nope"), auth.JWTHandler(), _Keys(DOWN if failing == "keys" else invalid)
        )


@pytest.mark.asyncio
async def test_session_store_outage_is_not_an_invalid_session(monkeypatch):
    import tenancy.auth.sessions as sessions
    from tenancy.auth.sessions.service import SessionValidationError

    validate = AsyncMock(side_effect=SessionValidationError("expired"))
    monkeypatch.setattr(sessions.session_service, "validate_session", validate)
    assert await mw._resolve_session_token("t") is None
    validate.side_effect = DOWN
    with pytest.raises(ServiceUnavailableError):
        await mw._resolve_session_token("t")


@pytest.mark.asyncio
async def test_unreadable_deny_list_denies():
    from governance.kyber.access.dependencies import _has_explicit_deny

    grants = AsyncMock(return_value=[])
    providers = SimpleNamespace(principals=SimpleNamespace(active_capability_grants=grants))
    assert await _has_explicit_deny(providers, "op", "cap", "production") is False
    grants.side_effect = DOWN
    assert await _has_explicit_deny(providers, "op", "cap", "production") is True


@pytest.mark.asyncio
async def test_erasure_stops_on_an_unreadable_export_and_purges_an_expired_one(monkeypatch):
    from governance.consent.erasure_planes import EXPORTS_COMPONENT, ErasureSubject, erase_export_plane
    from repositories.artifacts import get_artifact_repository

    repo = get_artifact_repository()
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    meta = await repo.put(
        "t-outage", export_type="profiles", filename="p.json", manifest={}, content=b'[{"user_id": "u-1"}]',
        content_type="application/json", expires_at=past,
    )
    subject = ErasureSubject(tenant_id="t-outage", user_id="u-1")

    with monkeypatch.context() as broken:
        broken.setattr(repo, "get_content", AsyncMock(side_effect=DOWN))
        with pytest.raises(ConnectionError):
            await erase_export_plane(subject)
    assert repo._store[meta["id"]]["content"] is not None

    receipts = await erase_export_plane(subject)
    assert receipts[EXPORTS_COMPONENT].artifacts_impacted == 1
    assert repo._store[meta["id"]]["content"] is None


@pytest.mark.asyncio
async def test_graph_health_scores_only_what_was_measured():
    from intelligence.cis.engines.health_engine import GraphHealthEngine

    client = SimpleNamespace(
        query=AsyncMock(side_effect=DOWN), execute=AsyncMock(side_effect=DOWN), insert=AsyncMock()
    )
    engine = GraphHealthEngine(client)
    health = (await engine.compute("t")).to_dict()
    assert health["composite_score"] is None
    assert len(health["unmeasured"]) == 6
    client.insert.assert_not_awaited()

    assert engine._compute_composite(0.5, None, None, None, None, None) == 50.0
    assert engine._compute_composite(1, 1, 1, 1, 0, 0) == 100.0


def test_missing_consent_matrix_does_not_mean_no_consent_needed(monkeypatch, tmp_path):
    from governance.policy import signal_use_matrix as matrix

    matrix._index.cache_clear()
    try:
        monkeypatch.setattr(matrix, "_MATRIX_PATH", tmp_path / "gone.json")
        with pytest.raises(FileNotFoundError):
            matrix.required_purposes("wallet_activity")
    finally:
        matrix._index.cache_clear()


def test_value_in_different_currencies_is_never_added_together():
    from billing.billing.revops import _value_by_currency

    assert _value_by_currency([
        {"value_amount": 0.1, "currency": "usd"}, {"value_amount": 0.2, "currency": "USD"},
        {"value_amount": 9000, "currency": "JPY"}, {"value_amount": 5}, {"value_amount": None},
    ]) == {"USD": 0.3, "JPY": 9000.0, "unspecified": 5.0}
