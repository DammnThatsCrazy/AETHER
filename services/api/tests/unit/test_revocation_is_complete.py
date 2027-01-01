"""Ending a tenant's access revokes everything, or says it did not."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from repositories.repos import APIKeyRepository
from shared.cache.cache import CacheKey
from tenancy.account_lifecycle.service import AccountLifecycleService
from tenancy.auth.sessions import service as sessions


class _Rows:
    """A repository over plain rows, in which chosen rows refuse to change."""

    def __init__(self, count: int, refuse: int = 0):
        self.rows = {str(i): {"id": str(i), "tenant_id": "t", "status": "active"} for i in range(count)}
        self.refuse = {str(i) for i in range(refuse)}

    async def find_many(self, filters=None, limit=50, offset=0, **_):
        return [dict(r) for r in self.rows.values() if all(r.get(k) == v for k, v in filters.items())][offset:offset + limit]

    async def update(self, record_id, data):
        if record_id in self.refuse:
            raise RuntimeError("store unavailable")
        self.rows[record_id].update(data)
        return self.rows[record_id]


def _active(repo: _Rows) -> int:
    return sum(r["status"] == "active" for r in repo.rows.values())


@pytest.mark.parametrize("refuse", [0, 3])
async def test_service_access_ends_for_every_credential_and_account(refuse):
    service = type(sessions.service_credential_service).__new__(type(sessions.service_credential_service))
    service._creds, service._accounts = _Rows(1203, refuse), _Rows(1100, refuse)
    if refuse:
        with pytest.raises(RuntimeError, match="6 service credentials or accounts"):
            await service.revoke_all_for_tenant("t")
    else:
        assert await service.revoke_all_for_tenant("t") == 1203
    assert (_active(service._creds), _active(service._accounts)) == (refuse, refuse)


async def test_a_session_that_stays_active_is_reported():
    service = type(sessions.session_service).__new__(type(sessions.session_service))
    service._repo = _Rows(620, 2)
    with pytest.raises(RuntimeError, match="2 sessions"):
        await service.revoke_all_for_tenant("t")
    assert _active(service._repo) == 2


async def test_public_identifiers_are_revoked_past_the_first_page():
    service = type(sessions.public_ingest_service).__new__(type(sessions.public_ingest_service))
    service._repo = _Rows(1203)
    assert await service.revoke_all_for_tenant("t") == 1203 and _active(service._repo) == 0


async def test_a_revoked_key_leaves_the_cache_even_on_a_second_attempt(monkeypatch):
    tenant, repo, dropped = f"t-{uuid4()}", APIKeyRepository(), []

    class _Cache:
        working = False

        async def delete(self, key):
            if not self.working:
                raise RuntimeError("cache unavailable")
            dropped.append(key)

    from dependencies import providers
    cache = _Cache()
    monkeypatch.setattr(providers, "get_registry", lambda: SimpleNamespace(cache=cache))
    key = str(uuid4())
    await repo.insert(key, {"tenant_id": tenant, "key_hash": f"h-{key}", "status": "active"})
    service = AccountLifecycleService()
    with pytest.raises(RuntimeError, match="cache unavailable"):
        await service._revoke_api_keys(tenant)
    cache.working = True
    assert await service._revoke_api_keys(tenant) == 0        # its row was already revoked
    assert dropped == [CacheKey.api_key(f"h-{key}")]
