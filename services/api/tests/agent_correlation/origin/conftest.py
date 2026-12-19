from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient


class OriginTenant:
    def __init__(self, tenant_id: str, perms: tuple[str, ...] = ("read", "write", "admin")) -> None:
        self.tenant_id = tenant_id
        self._perms = perms

    def has_permission(self, perm: str) -> bool:
        return perm in self._perms


def make_client(service, keyring, tenant_id: str, monkeypatch, perms=("read", "write", "admin")) -> TestClient:
    from actions.origin import routes as origin_routes

    monkeypatch.setattr(origin_routes, "get_correlation_service", lambda: service)
    monkeypatch.setattr(origin_routes, "origin_keyring", lambda: keyring)
    app = FastAPI()

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = OriginTenant(tenant_id, perms)
        return await call_next(request)

    app.include_router(origin_routes.router)
    return TestClient(app)


@pytest.fixture
def origin_client(service, keyring, tenant_id, monkeypatch):
    return make_client(service, keyring, tenant_id, monkeypatch)
