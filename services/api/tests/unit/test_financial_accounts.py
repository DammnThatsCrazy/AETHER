"""Accounts that Aether reads for a workspace. Provider answers are prepared; everything else is the real path."""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from actions.agentic_observability import financial_accounts as accounts
from actions.agentic_observability import financial_account_routes as routes
from actions.agentic_observability.mcp_feed import FeedSubject
from config.settings import settings
from shared.credentials.service import credential_service
from shared.graph.graph import Vertex, VertexType, get_graph_client

NOW = datetime.now(timezone.utc).replace(microsecond=0)
AGENT = {"kind": "agent", "id": "bot"}
PERSON = {"kind": "human", "id": "person"}
SECRET = "very-private-value"


@pytest.fixture(autouse=True)
async def world(monkeypatch):
    monkeypatch.setattr(settings, "agentic_observability", replace(settings.agentic_observability, mcp_enabled=True))
    graph = get_graph_client()
    monkeypatch.setattr(graph, "_vertices", {}, raising=False)
    for tenant in ("t1", "t2"):
        for row in await accounts.FinancialConnectionRepository().all(tenant):
            await accounts.disconnect(tenant, row["id"])
    consent = {"person"}

    async def evaluate(tenant, subject, _anonymous, purpose, **_):
        assert purpose == "financial_activity"
        return subject in consent, None

    monkeypatch.setattr("governance.consent.authority.evaluate_consent", evaluate)
    await graph.add_vertex(Vertex(vertex_type=VertexType.AGENT, vertex_id="bot", properties={"tenant_id": "t1"}))
    await graph.add_vertex(Vertex(vertex_type=VertexType.USER, vertex_id="person", properties={"tenant_id": "t1"}))
    return consent


class Providers:
    """Answers by host. A list answer is used once per request."""

    def __init__(self, monkeypatch):
        self.calls, self.answers = [], {}
        real = httpx.AsyncClient.send

        async def send(client, request, **options):
            if request.url.host == "test":
                return await real(client, request, **options)
            self.calls.append(request)
            answer = self.answers[request.url.path]
            status, data = answer(request) if callable(answer) else answer
            return httpx.Response(status, request=request, json=data)

        monkeypatch.setattr(httpx.AsyncClient, "send", send)


@pytest.fixture
def providers(monkeypatch):
    return Providers(monkeypatch)


def transfer(key="a", state="payment_processed", at=None, amount="100"):
    return dict(id=key, state=state, amount=amount, updated_at=(at or NOW - timedelta(hours=3)).isoformat(),
                source={"currency": "usdc"}, destination={"currency": "usd"}, receipt=None)


def within(items):
    """Bridge filters by the time of the last change."""
    def answer(request):
        low, high = (int(request.url.params[k]) for k in ("updated_after_ms", "updated_before_ms"))
        found = [i for i in items if low < datetime.fromisoformat(i["updated_at"]).timestamp() * 1000 < high]
        return 200, {"count": len(found), "data": found}
    return answer


@pytest.fixture
def bridge(providers):
    providers.answers["/v0/api_keys/whoami"] = (200, {"scopes": ["transfer:read"]})
    providers.answers["/v0/transfers"] = within([transfer()])
    return providers


@pytest.fixture
def reports(monkeypatch):
    sent = []
    from actions.agentic_observability import routes as intake
    real = intake.accept_observation

    async def accept(tenant, report):
        result = await real(tenant, report)
        sent.append(report)
        return result

    monkeypatch.setattr(intake, "accept_observation", accept)
    return sent


async def connected(subject=AGENT, provider="bridge", values=None, **extra):
    return await accounts.connect("t1", accounts.ConnectInput(
        provider=provider, label="Payouts", subject=subject, values=values or {"BRIDGE_API_KEY": SECRET},
        **{"history_days": 1, **extra}), "admin")


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(routes.router)
    held = SimpleNamespace(tenant="t1", permissions={"read", "admin"})

    @app.middleware("http")
    async def scoped(request, call_next):
        def require(permission):
            if permission not in held.permissions:
                raise PermissionError(permission)
        request.state.tenant = SimpleNamespace(tenant_id=held.tenant, user_id="admin", role=None, permissions=[],
                                               require_permission=require)
        return await call_next(request)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        api.held = held
        yield api


ROOT = "/v1/observability/financial-accounts"


async def test_the_whole_path_never_shows_the_key(client, bridge, reports, caplog):
    body = dict(provider="bridge", label=" Payouts ", subject=AGENT, values={"BRIDGE_API_KEY": SECRET}, history_days=1)
    made = await client.post(ROOT, json=body)
    assert made.status_code == 201 and made.json()["access"] == "read_only" and made.json()["label"] == "Payouts"
    path = f"{ROOT}/{made.json()['id']}"
    synced = await client.post(path + "/sync")
    assert synced.json()["state"] == "current" and synced.json()["sources"]["transfers"]["reports"] == 1
    report, = reports
    assert report.subject.id == "bot" and report.stage == "settled" and report.metrics == {"amount": "100"}
    listed = await client.get(ROOT)
    assert len(listed.json()["connections"]) == 1 and listed.json()["schedule_enabled"] is False
    row = await accounts.FinancialConnectionRepository().read("t1", made.json()["id"])
    for text in (made.text, synced.text, listed.text, json.dumps(row, default=str), caplog.text):
        assert SECRET not in text
    client.held.tenant = "t2"
    assert (await client.get(ROOT)).json()["connections"] == []
    for call in (client.post(path + "/sync"), client.delete(path), client.patch(path, json={"status": "paused"})):
        assert (await call).status_code == 404
    client.held.tenant = "t1"
    client.held.permissions = {"read"}
    for call in (client.post(ROOT, json=body), client.post(path + "/sync"), client.delete(path),
                 client.patch(path, json={"status": "paused"})):
        assert (await call).status_code == 403
    client.held.permissions = {"admin"}
    assert (await client.delete(path)).json() == {"disconnected": True}
    assert await credential_service.reveal("t1", accounts.credential_ref(row["id"])) is None
    assert (await client.delete(path)).status_code == 404


@pytest.mark.parametrize("answer,status,words", [
    ((200, {"scopes": ["bridge:api_unrestricted"]}), 422, "can trade or move money"),
    ((200, {"scopes": ["transfer:read", "transfer:write"]}), 422, "can trade or move money"),
    ((401, {}), 422, "refused this key"), ((500, {}), 502, "did not answer"), ((200, {}), 422, "could not be checked"),
])
async def test_a_key_that_can_act_or_cannot_be_checked_is_never_stored(providers, answer, status, words):
    providers.answers["/v0/api_keys/whoami"] = answer
    with pytest.raises(accounts.HTTPException) as refused:
        await connected()
    assert refused.value.status_code == status and words in refused.value.detail
    assert await accounts.FinancialConnectionRepository().all("t1") == []


async def test_an_unchecked_provider_needs_a_confirmation(providers):
    values = {"CIRCLE_API_KEY": SECRET}
    with pytest.raises(accounts.HTTPException) as asked:
        await connected(provider="circle", values=values)
    assert asked.value.status_code == 409 and not providers.calls
    assert (await connected(provider="circle", values=values, read_only_confirmed=True))["access"] == "unknown"


async def test_input_names_a_field_and_never_its_value(providers):
    for provider, values in (("bridge", {"OTHER": SECRET}), ("bridge", {"BRIDGE_API_KEY": "  "}), ("nope", {}),
                             ("privy", dict(PRIVY_APP_ID="a", PRIVY_APP_SECRET="b", PRIVY_WALLET_ID="c", WALLET_TYPE=SECRET))):
        with pytest.raises(accounts.HTTPException) as refused:
            await connected(provider=provider, values=values or {"A": "b"})
        assert refused.value.status_code == 422 and SECRET not in refused.value.detail
    with pytest.raises(accounts.HTTPException):
        await connected(subject={"kind": "agent", "id": "stranger"})


async def test_each_check_reads_only_what_is_new_and_repeats_nothing(bridge, reports):
    row = await connected()
    await accounts.sync("t1", row["id"], now=NOW)
    later = transfer("b", at=NOW + timedelta(minutes=30))
    bridge.answers["/v0/transfers"] = within([transfer(), later])
    done = await accounts.sync("t1", row["id"], now=NOW + timedelta(hours=2))
    assert done["sources"]["transfers"]["reports"] == 2
    first, second = (datetime.fromisoformat(r.observed_at.isoformat()) for r in reports)
    assert first < second and len({r.record_id for r in reports}) == 2
    # The overlap was read again and everything in it was already known.
    windows = [int(c.url.params["updated_after_ms"]) for c in bridge.calls if c.url.path == "/v0/transfers"]
    assert windows[-1] < int((NOW - timedelta(minutes=2)).timestamp() * 1000)


async def test_a_changed_record_becomes_a_correction(bridge, reports):
    row = await connected()
    at = NOW - timedelta(minutes=5)
    bridge.answers["/v0/transfers"] = within([transfer(at=at)])
    await accounts.sync("t1", row["id"], now=NOW)
    bridge.answers["/v0/transfers"] = within([transfer(at=at, amount="99")])
    done = await accounts.sync("t1", row["id"], now=NOW + timedelta(minutes=5))
    old, new = reports
    assert done["state"] == "current" and new.supersedes_record_id == old.record_id and new.metrics["amount"] == "99"
    assert done["sources"]["transfers"]["reports"] == 1


async def test_a_busy_window_is_halved_and_an_impossible_one_is_named(monkeypatch, bridge, reports):
    asked = []

    async def busy(row, values, case, window):
        asked.append(window[1] - window[0])
        crowded = NOW - timedelta(hours=12)
        if window[0] <= crowded < window[1]:
            raise ValueError("narrow the window")
        return []

    monkeypatch.setattr(accounts, "_read", busy)
    row = await connected()
    done = await accounts.sync("t1", row["id"], now=NOW)
    gap, = done["sources"]["transfers"]["gaps"]
    width = datetime.fromisoformat(gap["until"]) - datetime.fromisoformat(gap["from"])
    assert done["state"] == "gaps" and timedelta(0) < width < timedelta(minutes=2) and len(asked) < 60
    assert datetime.fromisoformat(gap["from"]) <= NOW - timedelta(hours=12) < datetime.fromisoformat(gap["until"])
    assert done["sources"]["transfers"]["through"] == (NOW - timedelta(minutes=2)).isoformat()


async def test_withdrawn_consent_stops_before_the_provider_is_asked(world, bridge, reports):
    row = await connected(subject=PERSON)
    world.clear()
    before = len(bridge.calls)
    assert (await accounts.sync("t1", row["id"], now=NOW))["state"] == "consent_missing"
    assert len(bridge.calls) == before and not reports


@pytest.mark.parametrize("status,state", [(401, "refused"), (403, "refused"), (500, "unavailable"), (418, "busy")])
async def test_a_failed_read_keeps_its_place(bridge, status, state):
    row = await connected()
    bridge.answers["/v0/transfers"] = (status, {})
    done = await accounts.sync("t1", row["id"], now=NOW)
    assert done["state"] == state and done["sources"]["transfers"]["through"] is None and done["claimed_until"] is None


async def test_one_pass_at_a_time_and_a_change_wins(bridge, monkeypatch, reports):
    row = await connected()
    real = accounts._read

    async def interrupted(connection, *rest):
        assert await accounts.sync("t1", row["id"], now=NOW) is None
        await accounts.change("t1", row["id"], accounts.ChangeInput(status="paused"), "other")
        return await real(connection, *rest)

    monkeypatch.setattr(accounts, "_read", interrupted)
    await accounts.sync("t1", row["id"], now=NOW)
    stored = await accounts.FinancialConnectionRepository().read("t1", row["id"])
    assert stored["status"] == "paused" and stored["updated_by"] == "other" and stored["sources"] == {}
    assert await accounts.sync("t1", row["id"], now=NOW) is None


async def test_a_long_history_continues_at_the_next_check(bridge, monkeypatch):
    row = await connected(history_days=3)
    done = await accounts.sync("t1", row["id"], now=NOW, seconds=0)
    assert done["state"] == "continues" and accounts._due(done, NOW)
    assert await accounts.sync_due(NOW) == 1
    stored = await accounts.FinancialConnectionRepository().read("t1", row["id"])
    assert stored["state"] == "current" and not accounts._due(stored, NOW + timedelta(minutes=59))
    assert await accounts.sync_due(NOW + timedelta(minutes=30)) == 0
    assert await accounts.sync_due(NOW + timedelta(hours=1)) == 1


async def test_a_new_key_is_checked_and_replaces_the_old_one(bridge):
    row = await connected()
    changed = await accounts.change("t1", row["id"], accounts.ChangeInput(values={"BRIDGE_API_KEY": "second"}), "admin")
    assert changed["state"] == "new" and changed["revision"] == 2
    assert json.loads(await credential_service.reveal("t1", accounts.credential_ref(row["id"]))) == {"BRIDGE_API_KEY": "second"}
    bridge.answers["/v0/api_keys/whoami"] = (200, {"scopes": ["bridge:api_unrestricted"]})
    with pytest.raises(accounts.HTTPException):
        await accounts.change("t1", row["id"], accounts.ChangeInput(values={"BRIDGE_API_KEY": "third"}), "admin")
    assert "second" in await credential_service.reveal("t1", accounts.credential_ref(row["id"]))


async def test_erasing_a_person_removes_the_connection_and_its_key(bridge):
    from governance.consent.erasure_planes import ErasureSubject, erase_financial_holdings_plane

    mine, other = await connected(subject=PERSON), await connected()
    subject = ErasureSubject(tenant_id="t1", user_id="person", anonymous_id=None)
    await erase_financial_holdings_plane(subject)
    assert [r["id"] for r in await accounts.FinancialConnectionRepository().all("t1")] == [other["id"]]
    assert await credential_service.reveal("t1", accounts.credential_ref(mine["id"])) is None
    assert await credential_service.reveal("t1", accounts.credential_ref(other["id"])) is not None


async def test_a_wallet_is_read_through_the_workspace_node(monkeypatch, reports):
    asked = []

    class Gateway:
        async def execute(self, chain, method, params, vm_type):
            asked.append((chain, method, vm_type))
            return {"result": "0x2105"}

        async def close(self):
            asked.append("closed")

    async def for_tenant(tenant, chain):
        assert (tenant, chain) == ("t1", "8453")
        return Gateway()

    async def evm(rpc, network, address, start, end, window):
        assert await rpc("eth_chainId", []) == "0x2105" and network == "base"
        return [dict(event="0x1:0", height=5, block="0x2", delta="4", stage="confirmed", time=int(window[0].timestamp()))]

    monkeypatch.setattr(accounts.RPCGateway, "for_tenant", for_tenant)
    monkeypatch.setattr(accounts.chain_reads, "_evm", evm)
    row = await connected(provider="base", values={"ACCOUNT_WALLET": "0x" + "1" * 40})
    window = NOW - timedelta(hours=1), NOW
    case = accounts.sources(row, {})["transfers"]
    found, = await accounts._read(row, {"ACCOUNT_WALLET": "0x" + "1" * 40}, case, window)
    assert found["channel"] == "rpc" and asked == [("8453", "eth_chainId", "evm"), "closed"]


def test_every_provider_has_a_readable_plan_and_a_storable_series():
    for name, provider in accounts.PROVIDERS.items():
        values = {value.name: (value.choices or ("x",))[0] for value in provider.values}
        found = accounts.sources({"provider": name}, values)
        assert found, name
        for source in found:
            series = accounts.MCPFeedObservation.model_validate(dict(
                tenant_id="t", provider=name, integration_id=f"account-{'0' * 16}-{source}", server_name="s", tool_name="t",
                record_id="0" * 64, observed_at=NOW, activity="fill", category="exchange", metrics={"a": "1"}))
            assert series.integration_id.endswith(source)
    from aether_agentic import account_reads, payment_reads, transfer_reads
    assert {*account_reads.SUPPORTED, *payment_reads.PAYMENTS, *transfer_reads.TRANSFERS} <= accounts.PROVIDERS.keys()


async def test_the_subject_kind_is_part_of_the_check():
    assert await accounts._allowed("t1", FeedSubject(kind="wallet", id="bot")) == "subject_missing"
