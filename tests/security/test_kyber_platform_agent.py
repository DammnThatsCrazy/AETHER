"""The platform agent, through the real app: it sees everything, changes nothing alone.

Every request here goes through the whole middleware with route policy
enforced, because each defect these tests pin lived between two layers that
were each correct on their own.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

BACKEND = Path(__file__).resolve().parents[2] / "services" / "api"
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("AETHER_ENV", "local")

# Imported here, not in the fixture: the suite evicts modules a test imports,
# which would leave the app and the test holding different copies.
import main as aether_app  # noqa: E402
import governance.kyber.agent.service  # noqa: E402, F401
import governance.kyber.ops.commands  # noqa: E402, F401
import governance.kyber.ops.verification  # noqa: E402, F401
import workers.jobs.service  # noqa: E402, F401
from governance.kyber.agent.gate import PREAUTH_ROUTES, PREPARING_ROUTES  # noqa: E402
from middleware.middleware import _is_public_path  # noqa: E402

ORIGIN = "http://localhost:3000"
TENANT = "ten_agent_test"


class World:
    """The app, an owner, an observer and a connected agent."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.tokens: dict[str, str] = {}
        self.sessions: dict[str, Any] = {}
        self.agent_key = ""
        self.key_id = ""
        self.n = 0

    async def call(self, who: str, method: str, path: str, *, headers: dict | None = None, **kw: Any) -> httpx.Response:
        head = dict(headers or {})
        if who == "agent":
            head["X-Kyber-Agent-Key"] = self.agent_key
        elif who:
            head |= {"Cookie": f"{self.cookie}={self.tokens[who]}; {self.csrf_cookie}=c",
                     "X-Kyber-CSRF": "c", "Origin": ORIGIN}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN) as c:
            return await c.request(method, path, headers=head, **kw)

    async def step_up(self, who: str) -> None:
        from governance.kyber.sessions.step_up import step_up_service

        session = self.sessions[who]
        _, token = await step_up_service.grant_reauthenticated(
            session_id=session.session_id, operator_id=session.operator_id, google_subject=f"sub-{who}")
        self.tokens[who] = token

    async def ask(self, method: str, path: str, *, body: Any = None, tenant: str | None = None) -> httpx.Response:
        self.n += 1
        return await self.call("agent", "POST", "/v1/kyber/agent/actions", json={
            "title": "A change", "reason": "because the test needs it", "idempotency_key": f"idem-{self.n:04d}",
            "request": {"method": method, "path": path, "tenant_id": tenant, "body": body}})

    async def decide(self, action: dict, verdict: str = "approve", who: str = "owner") -> httpx.Response:
        return await self.call(who, "POST", f"/v1/kyber/agent/actions/{action['action_id']}/{verdict}",
                               json={"digest": action["digest"]})


@pytest_asyncio.fixture
async def world(monkeypatch: pytest.MonkeyPatch):
    from config.settings import settings
    from dependencies.providers import get_registry
    from governance.kyber.identity.principals import principal_service
    from governance.kyber.sessions import cookies
    from governance.kyber.sessions.service import session_service
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    monkeypatch.setenv("KYBER_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("PLATFORM_OPERATOR_TENANT_IDS", "olympus")
    saved = []
    for section, name, value in (
        (settings.kyber_workforce, "workforce_identity_enabled", True),
        (settings.kyber_workforce, "backend_authz_enforced", True),
        (settings.kyber_workforce, "step_up_required", True),
        (settings.kyber_workforce, "legacy_operator_identity_allowed", False),
        (settings.route_registry, "route_registry_enforced", True),
    ):
        saved.append((section, name, getattr(section, name)))
        object.__setattr__(section, name, value)
    w = World(aether_app.create_app())
    w.cookie, w.csrf_cookie = cookies.SESSION_COOKIE_NAME, cookies.CSRF_COOKIE_NAME
    registry = get_registry()
    await registry.cache.connect()  # as startup does, so tenant API keys resolve
    monkeypatch.setattr(registry.api_key_validator, "_cache", registry.cache)
    await registry.api_key_validator.register_api_key(
        "tenant-key", "ten_customer", role="admin", permissions=["read", "write", "admin"])
    for who, role in (("owner", "founder_operator"), ("observer", "observer")):
        p = await principal_service.create_principal(
            email=f"{who}@olympuslabsml.com", google_subject=None, display_name=who, created_by="seed",
            role_template_ids=[role], allowed_environments=[])
        await principal_service.activate(p.operator_id, google_subject=f"sub-{who}")
        w.sessions[who], w.tokens[who] = await session_service.create_session(
            operator_id=p.operator_id, google_subject=f"sub-{who}", device_id=None,
            environment=settings.env.value if hasattr(settings.env, "value") else str(settings.env),
            authentication_methods=["google_oidc"])
    await w.step_up("owner")
    made = await w.call("owner", "POST", "/v1/kyber/agent/keys", json={})
    assert made.status_code == 200, made.text
    w.agent_key, w.key_id = made.json()["data"]["key"], made.json()["data"]["key_id"]
    yield w
    for section, name, value in saved:
        object.__setattr__(section, name, value)
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_a_person_can_sign_in_and_use_kyber_without_an_api_key(world: World):
    login = await world.call("", "GET", "/v1/kyber/auth/login")
    assert "API key" not in login.text and login.status_code != 401, login.text
    for who in ("owner", "observer"):
        assert (await world.call(who, "GET", "/v1/kyber/ops/commands/types")).status_code == 200
    assert (await world.call("", "GET", "/v1/kyber/ops/commands/types")).status_code == 401


@pytest.mark.asyncio
async def test_a_kyber_session_opens_no_tenant_route_and_an_observer_changes_nothing(world: World):
    assert (await world.call("owner", "GET", "/v1/me")).status_code == 401
    assert (await world.call("observer", "GET", "/v1/admin/tenants")).status_code == 403
    refused = await world.call("observer", "POST", "/v1/admin/kyber/onboarding/blockers", json={})
    assert refused.status_code == 403


@pytest.mark.asyncio
async def test_the_agent_reads_the_platform_and_kyber_with_its_key_alone(world: World):
    for path in ("/v1/kyber/ops/commands/types", "/v1/kyber/ops/exceptions", "/v1/kyber/ops/incidents"):
        got = await world.call("agent", "GET", path)
        assert got.status_code == 200, (path, got.text)


@pytest.mark.asyncio
async def test_the_key_never_expires_but_dies_on_revocation_and_with_its_owner(world: World):
    from datetime import datetime, timedelta, timezone

    from governance.kyber.agent.service import agent_service
    from governance.kyber.identity.principals import principal_service
    from shared.common.common import UnauthorizedError
    from shared.temporal.clock import SYSTEM_CLOCK

    class Later:
        def now(self) -> datetime:
            return datetime.now(timezone.utc) + timedelta(days=3650)

    agent_service.set_clock(Later())  # type: ignore[arg-type]
    try:
        assert (await agent_service.authenticate(world.agent_key)).key_id == world.key_id
    finally:
        agent_service.set_clock(SYSTEM_CLOCK)
    owner = world.sessions["owner"].operator_id
    await principal_service.suspend(owner, actor_id="seed", reason="left the company")
    with pytest.raises(Exception) as caught:
        await agent_service.authenticate(world.agent_key)
    assert type(caught.value).__name__ == UnauthorizedError.__name__


@pytest.mark.asyncio
async def test_the_owner_can_cut_the_agent_off_at_once(world: World):
    assert (await world.call("owner", "POST", f"/v1/kyber/agent/keys/{world.key_id}/revoke")).status_code == 200
    assert (await world.call("agent", "GET", "/v1/kyber/ops/commands/types")).status_code == 401


@pytest.mark.asyncio
async def test_a_live_key_stays_listed_however_many_came_after_it(world: World):
    from governance.kyber.agent.contracts import AgentKey
    from governance.kyber.agent.service import agent_service

    for n in range(201):
        key = AgentKey(name=f"old {n}", token_hash=f"h{n}", operator_id="op_x", created_by="op_y",
                       environment="local", created_at=f"2100-01-01T00:00:00.{n:06d}+00:00",
                       revoked_at="2100-01-02T00:00:00+00:00")
        await agent_service._keys.insert(key.key_id, key.model_dump())
    listed = (await world.call("owner", "GET", "/v1/kyber/agent/keys")).json()["data"]
    ids = [k["key_id"] for k in listed]
    assert world.key_id in ids and len(ids) == len(set(ids)) == 201


@pytest.mark.asyncio
async def test_nothing_changes_without_an_approval_on_any_route(world: World):
    """Every mutating route in the app, not a sample of them."""
    seen = set()
    for route in world.app.routes:
        contexts = getattr(route, "effective_route_contexts", None)
        for leaf in contexts() if callable(contexts) else [route]:
            for method in set(getattr(leaf, "methods", None) or ()) - {"GET", "HEAD", "OPTIONS"}:
                seen.add((method, leaf.path))
    checked = 0
    for method, template in sorted(seen - PREPARING_ROUTES):
        if _is_public_path(template) or (method, template) in PREAUTH_ROUTES:
            continue
        path = re.sub(r"\{[^}]+\}", "x", template)
        got = await world.call("agent", method, path, json={})
        assert got.status_code in (401, 403, 404), (method, template, got.status_code, got.text[:200])
        checked += 1
    assert checked > 300


@pytest.mark.asyncio
async def test_an_approval_covers_one_exact_change_once(world: World):
    body = {"name": "Acme", "contact_email": "ops@acme.test"}
    asked = (await world.ask("POST", "/v1/admin/tenants", body=body)).json()["data"]
    use = {"X-Kyber-Approval": asked["action_id"]}
    assert (await world.call("agent", "POST", "/v1/admin/tenants", json=body, headers=use)).status_code == 403
    assert (await world.decide(asked)).status_code == 200
    for method, path, sent in (("POST", "/v1/admin/tenants", {**body, "name": "Other"}),
                               ("POST", "/v1/admin/tenants?x=1", body), ("DELETE", "/v1/admin/tenants/x", body)):
        got = await world.call("agent", method, path, json=sent, headers=use)
        assert got.status_code == 403, got.text
    done = await world.call("agent", "POST", "/v1/admin/tenants", json=body, headers=use)
    assert done.status_code < 300, done.text
    again = await world.call("agent", "POST", "/v1/admin/tenants", json=body, headers=use)
    assert again.status_code == 403
    after = (await world.call("agent", "GET", f"/v1/kyber/agent/actions/{asked['action_id']}")).json()["data"]
    assert after["status"] == "succeeded" and after["outcome"]["http_status"] == done.status_code


@pytest.mark.asyncio
async def test_only_the_owner_decides_and_a_large_change_needs_a_fresh_sign_in(world: World):
    from governance.kyber.sessions.step_up import step_up_service

    asked = (await world.ask("DELETE", "/v1/admin/tenants/x")).json()["data"]
    assert asked["needs_confirmation"] is True
    assert (await world.decide(asked, who="agent")).status_code == 403
    assert (await world.decide(asked, who="observer")).status_code == 403
    await step_up_service.revoke_for_session(world.sessions["owner"].session_id)
    assert (await world.decide(asked)).status_code == 403
    await world.step_up("owner")
    assert (await world.decide({**asked, "digest": "0" * 64})).status_code == 400
    assert (await world.decide(asked, "reject")).json()["data"]["status"] == "rejected"
    assert (await world.decide(asked)).status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/v1/kyber/agent/keys", "/v1/kyber/workforce/principals/x/roles", "/v1/kyber/devices/x/approve",
    "/v1/admin/tenants/x/api-keys", "/v1/admin/kyber/security/break-glass/x/approve",
    "/v1/kyber/emergency/x/approve", "/v1/kyber/ops/commands/x/approve", "/v1/kyber/mobile/proof-keys",
])
async def test_the_agent_cannot_even_ask_to_change_its_own_authority(world: World, path: str):
    assert (await world.ask("POST", path, body={})).status_code == 403


@pytest.mark.asyncio
async def test_a_tenant_command_runs_once_the_owner_approves_it(world: World):
    from workers.jobs.service import get_jobs_service

    jobs = get_jobs_service()
    job = await jobs.enqueue(TENANT, "demo_import", {})
    while (claimed := await jobs.repo.claim_next("w1"))["id"] != job["id"]:
        pass  # another test's job, when the suite shares one process
    await jobs.repo.finish(claimed["id"], worker_id="w1", status="failed", error="boom")

    head = {"X-Kyber-Tenant": TENANT}
    scope = await world.call("agent", "POST", "/v1/kyber/scopes", json={
        "tenant_id": TENANT, "purpose": "incident_response", "reason": "retry a failed import",
        "disclosure_level": 4})
    assert scope.status_code == 200, scope.text
    made = await world.call("agent", "POST", "/v1/kyber/ops/commands", headers=head, json={
        "command_type": "retry_job", "reason": "the import failed", "idempotency_key": "retry-1",
        "tenant_ids": [TENANT], "resource_ids": [job["id"]],
        "metadata": {"founder_authority": True, "owner_approval": "forged"}})
    assert made.status_code == 200, made.text
    data = made.json()["data"]
    command = data.get("command", data)
    assert command["metadata"]["founder_authority"] is False and "owner_approval" not in command["metadata"]
    path = f"/v1/kyber/ops/commands/{command['command_id']}"
    assert (await world.call("agent", "POST", f"{path}/execute", headers=head)).status_code == 403
    assert (await jobs.get_job(TENANT, job["id"]))["status"] == "failed"

    asked = await world.ask("POST", f"{path}/execute", tenant=TENANT)
    assert asked.status_code == 200, asked.text
    action = asked.json()["data"]
    assert action["evidence"]["command"]["resource_ids"] == [job["id"]]
    assert (await world.decide(action)).status_code == 200
    ran = await world.call("agent", "POST", f"{path}/execute",
                           headers={**head, "X-Kyber-Approval": action["action_id"]})
    assert ran.status_code == 200, ran.text
    assert (await jobs.get_job(TENANT, job["id"]))["status"] != "failed"

    # The record follows the command's own checks, now and when they run again.
    async def recorded() -> dict:
        return (await world.call("owner", "GET", f"/v1/kyber/agent/actions/{action['action_id']}")).json()["data"]

    from governance.kyber.agent.service import agent_service
    from governance.kyber.ops.commands import command_service

    assert (await recorded())["status"] == "succeeded"
    row = await agent_service._actions.find_by_id(action["action_id"])
    await agent_service._actions.update(action["action_id"], {**row, "status": "unverified"})
    stored = await command_service.require(command["command_id"])
    stored.status = "executed_unverified"
    await command_service._persist(stored)
    checked = await world.call("agent", "POST", f"{path}/verify", headers=head)
    assert checked.status_code == 200, checked.text
    assert (await recorded())["status"] == "succeeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("command,recorded", [
    ("verified", "succeeded"), ("executed_unverified", "unverified"), ("failed", "failed"),
    ("executing", "unverified"),
])
async def test_an_action_ends_as_its_command_did(world: World, monkeypatch: pytest.MonkeyPatch, command, recorded):
    from types import SimpleNamespace

    from governance.kyber.agent import gate, service

    seen: list = []

    async def finish(action, status, outcome):
        seen.append((status, outcome))
        return action

    monkeypatch.setattr(service.agent_service, "finish", finish)
    caller = gate.AgentCaller(key=None, session=None, approval=SimpleNamespace(status="running", action_id="kaa_x"))
    request = SimpleNamespace(state=SimpleNamespace(kyber_agent=caller))
    gate.note_command(request, {"status": command, "metadata": {"failed_checks": ["x"]}})
    await gate.finish(request, 200)
    assert seen == [(recorded, {"http_status": 200, "command_status": command, "failed_checks": ["x"]})]


@pytest.mark.asyncio
async def test_raw_customer_data_needs_an_approval_even_to_read(world: World):
    path, head = "/v1/kyber/imports/imp_missing", {"X-Kyber-Tenant": TENANT}
    # The agent can open the scope itself, so the scope alone must not be enough.
    scope = await world.call("agent", "POST", "/v1/kyber/scopes", json={
        "tenant_id": TENANT, "purpose": "incident_response", "reason": "looking into a failure",
        "disclosure_level": 5})
    assert scope.status_code == 200, scope.text
    refused = await world.call("agent", "GET", path, headers=head)
    assert refused.status_code == 403 and "approval_required" in refused.text, refused.text
    asked = await world.ask("GET", path, tenant=TENANT)
    assert asked.status_code == 200 and asked.json()["data"]["needs_confirmation"], asked.text
    assert (await world.decide(asked.json()["data"])).status_code == 200
    allowed = {**head, "X-Kyber-Approval": asked.json()["data"]["action_id"]}
    assert (await world.call("agent", "GET", path, headers=allowed)).status_code == 404
    assert (await world.call("agent", "GET", path, headers=allowed)).status_code == 403


@pytest.mark.asyncio
async def test_a_person_can_open_a_scope_that_reaches_a_tenant_command(world: World):
    got = await world.call("owner", "POST", "/v1/kyber/scopes", json={
        "tenant_id": TENANT, "purpose": "incident_response", "reason": "looking into a failure",
        "disclosure_level": 4})
    assert got.status_code == 200, got.text
    assert got.json()["data"]["disclosure_level"] in (4, "D4")


@pytest.mark.asyncio
async def test_an_outside_change_is_claimed_once_and_reported(world: World):
    sent = {"title": "Merge a fix", "reason": "checks passed and reviewed", "idempotency_key": "merge-0001",
            "external": {"operation": "github.merge", "target": "o/r#1", "params": {"sha": "a" * 40}}}
    action = (await world.call("agent", "POST", "/v1/kyber/agent/actions", json=sent)).json()["data"]
    base = f"/v1/kyber/agent/actions/{action['action_id']}"
    assert (await world.call("agent", "POST", f"{base}/claim")).status_code == 403
    assert (await world.decide(action)).status_code == 200
    assert (await world.call("agent", "POST", f"{base}/claim")).status_code == 200
    assert (await world.call("agent", "POST", f"{base}/claim")).status_code == 403
    done = await world.call("agent", "POST", f"{base}/result", json={"status": "succeeded", "detail": "merged"})
    assert done.json()["data"]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_newer_requests_never_push_a_waiting_one_out_of_reach(world: World, monkeypatch: pytest.MonkeyPatch):
    from datetime import datetime, timedelta, timezone

    from governance.kyber.agent.service import PENDING_DAYS, agent_service

    now = datetime.now(timezone.utc)

    async def titles(who: str) -> list[str]:
        got = await world.call(who, "GET", "/v1/kyber/agent/actions", params={"status": "pending", "limit": 2})
        assert got.status_code == 200, got.text
        return [a["request"]["path"][-1] for a in got.json()["data"]]

    asked = []
    for n in range(5):
        made = await world.ask("DELETE", f"/v1/admin/tenants/ten_{n}")
        assert made.status_code == 200, made.text
        asked.append(made.json()["data"])
        row = await agent_service._actions.find_by_id(asked[n]["action_id"])
        # The first two lapse a day from now, the rest later.
        lapses = now + timedelta(days=1 if n < 2 else PENDING_DAYS + 5)
        await agent_service._actions.update(asked[n]["action_id"], {
            **row, "created_at": (now + timedelta(minutes=n)).isoformat(), "expires_at": lapses.isoformat()})
    assert await titles("owner") == await titles("agent") == ["0", "1"]
    monkeypatch.setattr(agent_service, "_now", lambda: now + timedelta(days=2))
    assert [a.request["path"][-1] for a in await agent_service.list(status="pending", limit=2)] == ["2", "3"]


@pytest.mark.asyncio
async def test_measurement_pages_follow_the_open_scope_and_no_other_tenant(world: World):
    for who in ("owner", "agent"):
        await world.call(who, "POST", "/v1/kyber/scopes", json={
            "tenant_id": TENANT, "purpose": "incident_response", "reason": "looking into a failure"})
        path = "/v1/kyber/measurement/tenants/"
        seen = await world.call(who, "GET", path + TENANT, headers={"X-Kyber-Tenant": TENANT})
        assert seen.status_code == 200 and seen.json()["data"]["tenant_id"] == TENANT, seen.text
        other = await world.call(who, "GET", path + "ten_other", headers={"X-Kyber-Tenant": TENANT})
        assert other.status_code == 403


@pytest.mark.asyncio
async def test_the_console_is_told_the_real_session_state(world: World):
    await world.call("owner", "POST", "/v1/kyber/scopes", json={
        "tenant_id": TENANT, "purpose": "incident_response", "reason": "looking into a failure"})
    me = (await world.call("owner", "GET", "/v1/kyber/me")).json()["data"]
    assert me["session_status"] == "active"
    assert me["session_id"] == world.sessions["owner"].session_id
    assert me["step_up_expires_at"] and me["active_scope"]["tenant_id"] == TENANT


@pytest.mark.asyncio
async def test_the_owner_runs_tenants_from_the_console(world: World):
    from governance.kyber.sessions.step_up import step_up_service

    new = {"name": "Acme", "contact_email": "ops@acme.test"}
    made = await world.call("owner", "POST", "/v1/admin/tenants", json=new)
    assert made.status_code == 200, made.text
    for who in ("owner", "agent"):
        listed = (await world.call(who, "GET", "/v1/admin/tenants?limit=200")).json()["data"]
        assert listed["total"] == 1 and listed["tenants"][0]["name"] == "Acme"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=world.app), base_url=ORIGIN) as c:
        forged = await c.post("/v1/admin/tenants", json=new, headers={
            "Cookie": f"{world.cookie}={world.tokens['owner']}", "Origin": "https://evil.test"})
    assert forged.status_code == 403
    customer = await world.call("", "GET", "/v1/admin/tenants", headers={"X-API-Key": "tenant-key"})
    assert customer.status_code == 403

    await step_up_service.revoke_for_session(world.sessions["owner"].session_id)
    stale = await world.call("owner", "POST", "/v1/admin/tenants", json=new)
    assert stale.status_code == 403 and "step-up" in stale.text


# ── Standing permissions ────────────────────────────────────────────────────

NEW_TENANT = "POST /v1/admin/tenants"


async def _make(world: World, name: str, *, decide: bool = True) -> tuple[dict, httpx.Response]:
    """Ask to create a customer, have the owner approve it if they must, and send it."""
    body = {"name": name, "contact_email": "ops@acme.test"}
    asked = (await world.ask("POST", "/v1/admin/tenants", body=body)).json()["data"]
    if decide:
        assert (await world.decide(asked)).status_code == 200
    return asked, await world.call("agent", "POST", "/v1/admin/tenants", json=body,
                                   headers={"X-Kyber-Approval": asked["action_id"]})


async def _permit(world: World, change_type: str = NEW_TENANT, who: str = "owner") -> httpx.Response:
    return await world.call(who, "POST", "/v1/kyber/agent/permissions",
                            json={"key_id": world.key_id, "change_type": change_type})


async def _status(world: World, action: dict) -> dict:
    return (await world.call("owner", "GET", f"/v1/kyber/agent/actions/{action['action_id']}")).json()["data"]


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """What Aether messages the owner, whatever the agent says."""
    from actions.agent import ops_alerts

    sent: list[tuple[str, str]] = []

    async def record_alert(tenant_id, severity, kind, message, dedupe_key, request_id=""):
        sent.append((severity, message))
        return {}

    monkeypatch.setattr(ops_alerts, "record_alert", record_alert)
    return sent


@pytest.mark.asyncio
async def test_a_type_of_change_is_earned_then_made_without_asking_and_the_owner_is_told(world: World, told):
    assert (await _permit(world)).status_code == 400, "nothing has been done well yet"
    await _make(world, "First")
    record = (await world.call("owner", "GET", "/v1/kyber/agent/record")).json()["data"]
    assert record["types"][0] | {"last_at": None} == {
        "key_id": world.key_id, "change_type": NEW_TENANT, "counts": {"succeeded": 1}, "last_at": None,
        "confirmed_by": "aether_reply", "grant": None}
    given = await _permit(world)
    assert given.status_code == 200, given.text
    assert told == []

    asked, ran = await _make(world, "Second", decide=False)
    assert asked["status"] == "approved" and ran.status_code < 300, ran.text
    after = await _status(world, asked)
    assert after["status"] == "succeeded" and after["grant_id"] == given.json()["data"]["grant_id"]
    assert [level for level, _ in told] == ["P3"] and NEW_TENANT in told[0][1]
    # Nothing else is loosened: another type still waits, and one approval is still one use.
    other = (await world.ask("DELETE", "/v1/admin/tenants/x")).json()["data"]
    assert other["status"] == "pending"
    again = await world.call("agent", "POST", "/v1/admin/tenants", json={"name": "Second"},
                             headers={"X-Kyber-Approval": asked["action_id"]})
    assert again.status_code == 403


@pytest.mark.asyncio
async def test_only_the_owner_gives_or_withdraws_and_giving_needs_a_fresh_sign_in(world: World):
    from governance.kyber.sessions.step_up import step_up_service

    await _make(world, "First")
    for who in ("agent", "observer"):
        assert (await _permit(world, who=who)).status_code == 403
        assert (await world.call(who, "GET", "/v1/kyber/agent/record")).status_code == 403
    assert (await world.ask("POST", "/v1/kyber/agent/permissions", body={})).status_code == 403
    await step_up_service.revoke_for_session(world.sessions["owner"].session_id)
    assert (await _permit(world)).status_code == 403
    await world.step_up("owner")
    grant = (await _permit(world)).json()["data"]
    assert (await _permit(world)).json()["data"]["grant_id"] == grant["grant_id"]
    await step_up_service.revoke_for_session(world.sessions["owner"].session_id)
    path = f"/v1/kyber/agent/permissions/{grant['grant_id']}/withdraw"
    for who in ("agent", "observer"):
        assert (await world.call(who, "POST", path)).status_code == 403
    assert (await world.call("owner", "POST", path)).status_code == 200


@pytest.mark.asyncio
async def test_withdrawing_stops_a_change_already_approved_under_it(world: World):
    await _make(world, "First")
    grant = (await _permit(world)).json()["data"]
    body = {"name": "Late", "contact_email": "ops@acme.test"}
    asked = (await world.ask("POST", "/v1/admin/tenants", body=body)).json()["data"]
    assert asked["status"] == "approved"
    await world.call("owner", "POST", f"/v1/kyber/agent/permissions/{grant['grant_id']}/withdraw")
    use = {"X-Kyber-Approval": asked["action_id"]}
    assert (await world.call("agent", "POST", "/v1/admin/tenants", json=body, headers=use)).status_code == 403
    waiting = await _status(world, asked)
    assert (waiting["status"], waiting["decided_by"], waiting["grant_id"]) == ("pending", None, None)
    assert (await world.decide(asked)).status_code == 200
    assert (await world.call("agent", "POST", "/v1/admin/tenants", json=body, headers=use)).status_code < 300


@pytest.mark.asyncio
@pytest.mark.parametrize("ended, outcome, later", [
    ("failed", {}, None), ("unknown", {}, None),
    ("unverified", {"failed_checks": ["job_not_failed"]}, None),
    ("unverified", {}, {"status": "executed_unverified", "metadata": {"failed_checks": ["job_not_failed"]}}),
])
async def test_one_bad_result_withdraws_the_permission_and_tells_the_owner(world: World, told, ended, outcome, later):
    from governance.kyber.agent.service import agent_service

    await _make(world, "First")
    await _permit(world)
    asked = (await world.ask("POST", "/v1/admin/tenants", body={"name": "Bad"})).json()["data"]
    action = await agent_service.start(await agent_service.get(asked["action_id"]))
    await agent_service.finish(action, ended, outcome)
    for _ in range(2 if later else 0):
        await agent_service.recheck(action.action_id, later)
    assert [level for level, _ in told] == ["P3", "P1"] and "went wrong" in told[1][1]
    record = (await world.call("owner", "GET", "/v1/kyber/agent/record")).json()["data"]["types"][0]
    assert record["grant"] is None and record["counts"] == {"succeeded": 1, ended: 1}
    assert (await world.ask("POST", "/v1/admin/tenants", body={"name": "Next"})).json()["data"]["status"] == "pending"


@pytest.mark.asyncio
async def test_a_permission_rests_while_a_result_is_unconfirmed(world: World):
    from datetime import datetime, timedelta, timezone

    from governance.kyber.agent.service import agent_service

    async def next_status(name: str) -> str:
        return (await world.ask("POST", "/v1/admin/tenants", body={"name": name})).json()["data"]["status"]

    await _make(world, "First")
    await _permit(world)
    asked = (await world.ask("POST", "/v1/admin/tenants", body={"name": "Slow"})).json()["data"]
    action = await agent_service.start(await agent_service.get(asked["action_id"]))
    assert await next_status("while it runs") == "approved"
    row = await agent_service._actions.find_by_id(action.action_id)
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    await agent_service._actions.update(action.action_id, {**row, "started_at": long_ago})
    assert await next_status("never heard back") == "pending"
    await agent_service.finish(action, "unverified", {})
    assert await next_status("unconfirmed") == "pending"
    await agent_service.recheck(action.action_id, {"status": "verified", "metadata": {}})
    assert await next_status("confirmed") == "approved"


@pytest.mark.asyncio
async def test_a_permission_ends_with_the_owner_who_gave_it(world: World, monkeypatch: pytest.MonkeyPatch):
    from governance.kyber.agent.service import agent_service

    await _make(world, "First")
    grant = (await _permit(world)).json()["data"]
    row = await agent_service._grants.find_by_id(grant["grant_id"])
    await agent_service._grants.update(grant["grant_id"], {**row, "granted_by": "op_who_left"})
    assert (await world.ask("POST", "/v1/admin/tenants", body={"name": "x"})).json()["data"]["status"] == "pending"


def test_a_permission_for_an_outside_change_names_everything_that_sets_its_reach():
    from governance.kyber.agent.service import external_change_type as kind

    def merge(number: int, base: str) -> str | None:
        return kind("github.merge", f"o/r#{number}", {"sha": "a" * 40, "base": base, "method": "squash"})

    def deploy(ref: str, **inputs: str) -> str | None:
        return kind("github.deploy", f"o/r:deploy.yml@{ref}", {"sha": "a", "inputs": inputs})

    assert merge(1, "development") == merge(2, "development") == "github.merge o/r into development"
    assert merge(1, "main") != merge(1, "development")
    assert deploy("development", environment="staging", source_run_id="1") == \
        deploy("development", environment="staging", source_run_id="2")
    assert len({deploy("development", environment="staging"), deploy("development", environment="production"),
                deploy("main", environment="staging"), deploy("development", environment="staging", force="true")}) == 4
    assert kind("github.merge", "o/r#1", {}) is None and kind("shell.run", "host", {"cmd": "x"}) is None


@pytest.mark.asyncio
async def test_raw_customer_reads_and_catch_all_routes_can_never_be_granted(world: World):
    from governance.kyber.agent.gate import describe_request

    @world.app.post("/v1/kyber/anything/{path:path}")
    async def anything(path: str) -> dict:
        return {}

    for method, path in (("GET", "/v1/admin/tenants"), ("POST", "/v1/kyber/anything/a/b")):
        described = await describe_request(world.app, method, path, None)
        assert described["change_type"] is None, described
