"""Each dispatched job carries a pass that speaks for its own run and nothing else."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from starlette.requests import Request

import middleware.middleware as mw
from actions.agent import worker_bridge
from config.settings import settings
from shared.auth import agent_run_pass
from shared.auth.auth import APIKeyValidator, JWTHandler, signed_in_person
from shared.common.common import ForbiddenError, UnauthorizedError

STOP_CHECK = "/v1/agent/runs/{run_id}/stop-check"
STATUS = "/v1/agent/runs/{run_id}/status"


async def _authenticate(token, method="GET", template=STOP_CHECK, run_id="run_a"):
    path = template.replace("{run_id}", run_id)
    request = Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "https", "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
        "server": ("api.example.test", 443), "client": ("192.0.2.10", 1234),
    })
    request.state.access_route_template = template
    context = await mw._authenticate_async(request, JWTHandler(), APIKeyValidator())
    denial = mw._evaluate_route_policy(request, template, context)
    if denial is not None:
        raise denial
    return context


@pytest.fixture(autouse=True)
def _enforced(monkeypatch):
    rr = SimpleNamespace(policy_enforcement_enabled=True, route_registry_enforced=True)
    monkeypatch.setattr(settings, "route_registry", rr, raising=False)


@pytest.fixture()
def run_pass():
    return agent_run_pass.issue("tenant-a", "run_a")


def test_every_job_carries_the_pass_for_its_own_run():
    envelope = worker_bridge.build_dispatch_envelope({"tenant_id": "tenant-a", "run_id": "run_a"})
    assert agent_run_pass.verify(envelope["run_pass"]) == ("tenant-a", "run_a")


@pytest.mark.asyncio
@pytest.mark.parametrize("method,template", [("GET", STOP_CHECK), ("POST", STATUS)])
async def test_a_pass_speaks_for_its_tenant_and_run(run_pass, method, template):
    context = await _authenticate(run_pass, method, template)
    assert context.tenant_id == "tenant-a"
    assert context.permissions == ["agent:run_update"]
    assert signed_in_person(context) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("policy_on", [True, False])
@pytest.mark.parametrize("method,template,run_id", [
    ("GET", STOP_CHECK, "run_b"), ("POST", STATUS, "run_b"),
    ("GET", "/v1/agent/runs/{run_id}", "run_a"), ("POST", "/v1/agent/runs/{run_id}/replay", "run_a"),
    ("GET", "/v1/me/api-keys", "run_a"), ("POST", "/v1/agent/dispatch", "run_a"),
])
async def test_a_pass_opens_nothing_else(run_pass, method, template, run_id, policy_on):
    settings.route_registry.policy_enforcement_enabled = policy_on
    with pytest.raises(ForbiddenError):
        await _authenticate(run_pass, method, template, run_id)


@pytest.mark.asyncio
async def test_a_changed_or_expired_pass_is_refused(run_pass, monkeypatch):
    body, signature = run_pass.removeprefix("arp_").split(".")
    other_body = agent_run_pass.issue("tenant-b", "run_a").removeprefix("arp_").split(".")[0]
    for bad in (f"arp_{other_body}.{signature}", f"arp_{body}.{signature[:-2]}", f"arp_{body}", "arp_", "arp_é.é"):
        with pytest.raises(UnauthorizedError):
            agent_run_pass.verify(bad)
    later = time.time() + agent_run_pass.TTL_SECONDS + 1
    monkeypatch.setattr(agent_run_pass.time, "time", lambda: later)
    with pytest.raises(UnauthorizedError):
        await _authenticate(run_pass)


def test_a_pass_and_a_login_token_cannot_stand_in_for_each_other(run_pass):
    with pytest.raises(UnauthorizedError):
        JWTHandler().decode(run_pass)
    with pytest.raises(UnauthorizedError):
        JWTHandler().decode(run_pass.removeprefix("arp_"))
    login = JWTHandler(algorithm="HS256").encode({"tenant_id": "tenant-a", "run_id": "run_a"})
    with pytest.raises(UnauthorizedError):
        agent_run_pass.verify("arp_" + login)


def test_passes_survive_a_secret_rotation(run_pass, monkeypatch):
    old = settings.auth.jwt_secret
    monkeypatch.setattr(settings, "auth", SimpleNamespace(jwt_secret="new", jwt_secret_previous=old))
    assert agent_run_pass.verify(run_pass) == ("tenant-a", "run_a")
    monkeypatch.setattr(settings, "auth", SimpleNamespace(jwt_secret="new", jwt_secret_previous=""))
    with pytest.raises(UnauthorizedError):
        agent_run_pass.verify(run_pass)
