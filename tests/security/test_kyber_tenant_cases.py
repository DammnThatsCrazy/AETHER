"""Kyber's own way into one tenant's cases, fraud networks and fund traces.

Through the real app and its whole middleware. An operator reaches these records
only in a tenant they opened with a purpose and a reason, sees exactly what the
tenant's own routes answer, and is named as the author of what they change.
"""
from __future__ import annotations

import os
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
import governance.investigation.routes as tenant_cases  # noqa: E402

ORIGIN = "http://localhost:3000"
TENANT, OTHER = "ten_customer", "ten_other"
BASE = f"/v1/kyber/tenants/{TENANT}"
ROLES = {"ops": "operations_command", "auditor": "security_auditor", "observer": "observer",
         "owner": "founder_operator"}


class World:
    """The app with four signed-in operators, and the tenant's own API key."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.tokens: dict[str, str] = {}
        self.operators: dict[str, str] = {}

    async def call(self, who: str, method: str, path: str, **kw: Any) -> httpx.Response:
        if who == "tenant":
            head = {"X-API-Key": "tenant-key"}
        else:
            head = {"Cookie": f"{self.cookie}={self.tokens[who]}; {self.csrf_cookie}=c",
                    "X-Kyber-CSRF": "c", "Origin": ORIGIN}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN) as c:
            return await c.request(method, path, headers=head, **kw)

    async def enter(self, who: str, tenant: str = TENANT) -> None:
        opened = await self.call(who, "POST", "/v1/kyber/scopes", json={
            "tenant_id": tenant, "purpose": "security_investigation", "reason": "a customer reported a ring",
            "disclosure_level": 3})  # what the web app asks for
        assert opened.status_code == 200, opened.text


@pytest_asyncio.fixture
async def world(monkeypatch: pytest.MonkeyPatch):
    from config.settings import settings
    from dependencies.providers import get_registry
    from governance.kyber.identity.principals import principal_service
    from governance.kyber.sessions import cookies
    from governance.kyber.sessions.service import session_service
    from repositories.repos import TransferRepository, reset_in_memory_stores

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
        (settings.fraud_intelligence, "fraud_networks_enabled", True),
        (settings.fraud_intelligence, "flow_trace_enabled", True),
        (settings.pattern_discovery, "enabled", True),
        (settings.intelligence_graph, "enable_agent_layer", True),
        (settings.one_person_ops, "command_center_enabled", True),
        (settings.one_person_ops, "worker_bridge_enabled", True),
        (settings.cis, "enabled", True),
        (settings.suggestions, "enabled", True),
    ):
        saved.append((section, name, getattr(section, name)))
        object.__setattr__(section, name, value)
    w = World(aether_app.create_app())
    w.cookie, w.csrf_cookie = cookies.SESSION_COOKIE_NAME, cookies.CSRF_COOKIE_NAME
    registry = get_registry()
    await registry.cache.connect()  # as startup does, so tenant API keys resolve
    monkeypatch.setattr(registry.api_key_validator, "_cache", registry.cache)
    await registry.api_key_validator.register_api_key(
        "tenant-key", TENANT, role="admin", permissions=["read", "write", "admin", "fraud:read", "fraud:evaluate"])
    for who, role in ROLES.items():
        p = await principal_service.create_principal(
            email=f"{who}@olympuslabsml.com", google_subject=None, display_name=who, created_by="seed",
            role_template_ids=[role], allowed_environments=[])
        await principal_service.activate(p.operator_id, google_subject=f"sub-{who}")
        w.operators[who] = p.operator_id
        _, w.tokens[who] = await session_service.create_session(
            operator_id=p.operator_id, google_subject=f"sub-{who}", device_id=None,
            environment=settings.env.value if hasattr(settings.env, "value") else str(settings.env),
            authentication_methods=["google_oidc"])
    transfers = TransferRepository()
    for n, (a, b) in enumerate((("e1", "e2"), ("e2", "e3"), ("e3", "e1"))):
        row = {"id": f"tx{n}", "tenant_id": TENANT, "from_entity_id": a, "to_entity_id": b, "amount": "500",
               "amount_usd": 500.0, "asset_id": "USD", "transferred_at": f"2026-12-0{n + 1}T00:00:00+00:00"}
        await transfers.insert(row["id"], row)
    yield w
    for section, name, value in saved:
        object.__setattr__(section, name, value)
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_nothing_is_readable_until_the_tenant_is_opened(world: World):
    for path in ("/investigations", "/fraud-networks", "/flow-traces"):
        got = await world.call("ops", "GET", BASE + path)
        assert got.status_code == 403, (path, got.text)
    await world.enter("ops")
    for path in ("/investigations", "/fraud-networks", "/flow-traces"):
        got = await world.call("ops", "GET", BASE + path)
        assert got.status_code == 200, (path, got.text)
        assert got.json()["data"] == []


@pytest.mark.asyncio
async def test_opening_one_tenant_opens_no_other(world: World):
    await world.enter("ops", OTHER)
    assert (await world.call("ops", "GET", BASE + "/investigations")).status_code == 403
    assert (await world.call("ops", "POST", BASE + "/investigations", json={"title": "x"})).status_code == 403


@pytest.mark.asyncio
async def test_a_case_names_its_operator_and_is_the_tenants_own_case(world: World):
    await world.enter("ops")
    author = f"kyber:{world.operators['ops']}"
    made = await world.call("ops", "POST", BASE + "/investigations", json={"title": "Ring"})
    assert made.status_code == 200, made.text
    case = made.json()["data"]
    assert (case["tenantId"], case["createdBy"], case["status"]) == (TENANT, author, "open")
    one = f"{BASE}/investigations/{case['id']}"
    noted = await world.call("ops", "POST", one + "/annotations", json={"body": "Seen before"})
    assert noted.json()["data"]["annotations"][0]["authorId"] == author, noted.text
    moved = await world.call("ops", "PATCH", one + "/status", json={"status": "escalated"})
    assert moved.json()["data"]["status"] == "escalated", moved.text
    assert (await world.call("ops", "PATCH", one + "/status", json={"status": "open"})).status_code == 422
    seen = (await world.call("tenant", "GET", f"/v1/investigations/{case['id']}?tenantId={TENANT}")).json()
    assert seen == (await world.call("ops", "GET", one)).json()["data"]
    listed = (await world.call("ops", "GET", BASE + "/investigations?status=escalated")).json()["data"]
    assert [c["id"] for c in listed] == [case["id"]]


@pytest.mark.asyncio
async def test_the_client_cannot_name_the_author_or_the_tenant(world: World):
    await world.enter("ops")
    for extra in ({"createdBy": "someone"}, {"tenantId": OTHER}):
        got = await world.call("ops", "POST", BASE + "/investigations", json={"title": "Ring", **extra})
        assert got.status_code == 422, got.text


@pytest.mark.asyncio
async def test_a_tenant_is_not_charged_for_a_case_an_operator_opens(world: World, monkeypatch: pytest.MonkeyPatch):
    metered = []

    async def meter(*args: Any, **kw: Any) -> None:
        metered.append(args)

    monkeypatch.setattr(tenant_cases, "meter_family_usage", meter)
    await world.enter("ops")
    assert (await world.call("ops", "POST", BASE + "/investigations", json={"title": "Ring"})).status_code == 200
    assert metered == []
    own = await world.call("tenant", "POST", "/v1/investigations",
                           json={"tenantId": TENANT, "title": "Ours", "createdBy": "analyst"})
    assert own.status_code == 200 and metered == [("investigations", TENANT)]


@pytest.mark.asyncio
async def test_a_network_is_built_read_and_attached(world: World):
    await world.enter("ops")
    built = await world.call("ops", "POST", BASE + "/fraud-networks",
                             json={"anchor_entity_ids": ["e1"], "network_type": "mule_network", "label": "Ring"})
    assert built.status_code == 200, built.text
    network = built.json()["data"]
    one = f"{BASE}/fraud-networks/{network['id']}"
    assert (await world.call("ops", "GET", one)).json()["data"] == network
    assert [n["id"] for n in (await world.call("ops", "GET", BASE + "/fraud-networks")).json()["data"]] == [network["id"]]
    members = (await world.call("ops", "GET", one + "/members")).json()["data"]
    assert {m["entity_id"] for m in members} == {"e1", "e2", "e3"}
    graph = (await world.call("ops", "GET", one + "/graph")).json()["data"]
    assert {n["id"] for n in graph["nodes"]} == {"e1", "e2", "e3"}
    assert {(e["source"], e["target"], e["transfer_count"]) for e in graph["edges"]} == {
        ("e1", "e2", 1), ("e2", "e3", 1), ("e3", "e1", 1)}
    assert network["edge_count"] == graph["edge_count"] == 3
    evidence = (await world.call("ops", "GET", one + "/evidence")).json()["data"]
    assert evidence == network["evidence_refs"] != []
    opened = await world.call("ops", "POST", one + "/open-investigation", json={"title": "The ring"})
    case = (await world.call("ops", "GET", f"{BASE}/investigations/{opened.json()['data']['case_id']}")).json()["data"]
    assert (case["title"], case["createdBy"]) == ("The ring", f"kyber:{world.operators['ops']}")
    other = (await world.call("ops", "POST", BASE + "/investigations", json={"title": "Older"})).json()["data"]
    joined = await world.call("ops", "POST", f"{BASE}/investigations/{other['id']}/fraud-network",
                              json={"network_id": network["id"]})
    assert joined.json()["data"]["graphStateId"] == network["id"], joined.text


@pytest.mark.asyncio
async def test_a_fund_trace_is_run_and_read(world: World):
    await world.enter("ops")
    made = await world.call("ops", "POST", BASE + "/flow-traces", json={"anchor_entity_id": "e1", "max_hops": 5})
    assert made.status_code == 200, made.text
    trace = made.json()["data"]
    one = f"{BASE}/flow-traces/{trace['id']}"
    assert (await world.call("ops", "GET", one)).json()["data"] == trace
    paths = (await world.call("ops", "GET", one + "/paths")).json()["data"]
    assert paths and paths[0]["path_nodes"][0] == "e1"
    evidence = (await world.call("ops", "GET", one + "/evidence")).json()["data"]
    assert {t["id"] for t in evidence["transfers"]} == {ref for path in paths for ref in path["path_edges"]}
    assert (evidence["disputes"], evidence["loss"]) == ([], None)
    assert [t["id"] for t in (await world.call("ops", "GET", BASE + "/flow-traces")).json()["data"]] == [trace["id"]]


@pytest.mark.asyncio
async def test_another_tenants_records_are_not_found(world: World):
    await world.enter("ops")
    case = (await world.call("ops", "POST", BASE + "/investigations", json={"title": "Ring"})).json()["data"]
    trace = (await world.call("ops", "POST", BASE + "/flow-traces", json={"anchor_entity_id": "e1"})).json()["data"]
    net = (await world.call("ops", "POST", BASE + "/fraud-networks", json={"anchor_entity_ids": ["e1"]})).json()["data"]
    await world.enter("ops", OTHER)
    for path in (f"investigations/{case['id']}", f"flow-traces/{trace['id']}", f"flow-traces/{trace['id']}/evidence", f"fraud-networks/{net['id']}"):
        got = await world.call("ops", "GET", f"/v1/kyber/tenants/{OTHER}/{path}")
        assert got.status_code == 404, (path, got.text)


@pytest.mark.asyncio
async def test_an_auditor_reads_and_changes_nothing_and_an_observer_does_neither(world: World):
    await world.enter("auditor")
    assert (await world.call("auditor", "GET", BASE + "/investigations")).status_code == 200
    for path, body in (("/investigations", {"title": "x"}), ("/fraud-networks", {"anchor_entity_ids": ["e1"]}),
                       ("/flow-traces", {"anchor_entity_id": "e1"})):
        assert (await world.call("auditor", "POST", BASE + path, json=body)).status_code == 403
        assert (await world.call("observer", "GET", BASE + path)).status_code == 403


@pytest.mark.asyncio
async def test_the_tenants_own_key_opens_no_kyber_route(world: World):
    assert (await world.call("tenant", "GET", BASE + "/investigations")).status_code in (401, 403)
