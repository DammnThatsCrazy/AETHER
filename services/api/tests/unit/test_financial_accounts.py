"""Accounts that Aether reads for a workspace. Provider answers are prepared; everything else is the real path."""

import json
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from actions.agentic_observability import financial_accounts as accounts
from actions.agentic_observability import financial_account_routes as routes
from actions.agentic_observability.mcp_feed import FeedSubject
from config.settings import settings
from repositories.repos import _IN_MEMORY_STORES
from shared.credentials.service import credential_service
from shared.graph.graph import Vertex, VertexType, _InMemoryGraphBackend, get_graph_client

NOW = datetime.now(timezone.utc).replace(microsecond=0)
AGENT = {"kind": "agent", "id": "bot"}
PERSON = {"kind": "human", "id": "person"}
SECRET = "very-private-value"


@pytest.fixture(autouse=True)
async def world(monkeypatch):
    monkeypatch.setattr(settings, "agentic_observability", replace(settings.agentic_observability, mcp_enabled=True))
    graph = get_graph_client()
    monkeypatch.setattr(graph, "_backend", _InMemoryGraphBackend())
    # A test that erases somebody must not leave them erased for the next one.
    _IN_MEMORY_STORES.pop("dsr_erasure_markers", None)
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

    async def accept(tenant, report, **options):
        result = await real(tenant, report, **options)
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


async def test_a_malformed_request_is_not_repeated(client, bridge):
    good = dict(provider="bridge", label="Payouts", subject=AGENT, values={"BRIDGE_API_KEY": SECRET})
    for bad in ({**good, "label": ""}, {k: v for k, v in good.items() if k != "label"}, {**good, "values": [SECRET]},
                {**good, "values": {"BRIDGE_API_KEY": [SECRET]}}, {**good, "history_days": 99}, {**good, "key": SECRET}):
        answer = await client.post(ROOT, json=bad)
        assert answer.status_code == 422 and SECRET not in answer.text and answer.json()["detail"][0]["loc"], bad
    broken = await client.post(ROOT, content='{"values": "' + SECRET, headers={"content-type": "application/json"})
    assert broken.status_code == 422 and SECRET not in broken.text


async def test_a_key_never_outlives_its_connection(bridge, monkeypatch):
    row = await connected()
    real = credential_service.rotate

    async def slow(tenant, ref, secret):
        assert await accounts.disconnect("t1", row["id"])
        return await real(tenant, ref, secret)

    monkeypatch.setattr(credential_service, "rotate", slow)
    with pytest.raises(accounts.HTTPException) as gone:
        await accounts.change("t1", row["id"], accounts.ChangeInput(values={"BRIDGE_API_KEY": "second"}), "admin")
    assert gone.value.status_code == 409
    assert await credential_service.reveal("t1", accounts.credential_ref(row["id"])) is None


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


async def test_history_beyond_the_reach_of_a_busy_wallet_is_a_gap_and_newer_activity_is_read(monkeypatch, reports):
    horizon, read = NOW - timedelta(hours=5), []

    async def busy(row, values, case, window):
        if window[0] < horizon:
            raise ValueError("Solana page limit")
        read.append(window)
        return []

    monkeypatch.setattr(accounts, "_read", busy)
    row = await connected(provider="solana", values={"ACCOUNT_WALLET": "1" * 32})
    done = (await accounts.sync("t1", row["id"], now=NOW))["sources"]["transfers"]
    lag = accounts.PROVIDERS["solana"].lag
    assert done["state"] == "gaps" and read[-1][1] == NOW - lag
    assert horizon <= read[0][0] < horizon + timedelta(hours=3)
    assert datetime.fromisoformat(done["gaps"][-1]["until"]) == read[0][0]
    await accounts.sync("t1", row["id"], now=NOW + timedelta(hours=1))
    assert read[-1][1] == NOW + timedelta(hours=1) - lag


async def test_closing_a_workspace_stops_the_checks_and_erases_accounts_and_keys(bridge, monkeypatch):
    from actions.agentic_observability import collector_health
    from connectors.integrations import source_operations
    from journeys.measurement.web3_policy import PolicyInput, Web3PolicyRepository
    from journeys.measurement.web3_receipts import Policy
    from repositories.repos import AdminRepository
    from tenancy.account_lifecycle.service import AccountLifecycleService

    monkeypatch.setattr(accounts, "MAX_CONNECTIONS", 3)
    rows = [await connected() for _ in range(3)]
    kept = accounts.credential_ref("other")
    await credential_service.rotate("t2", kept, accounts.ApiKeyCredential(api_key="{}"))
    route = {"kind": "swap", "chain": "1", "contract": "0x" + "1" * 40, "asset": {"asset_id": "eth", "decimals": 18}}
    await Web3PolicyRepository().save("t1", PolicyInput(policy=Policy(actions=[route])), "admin")
    await AdminRepository().insert("t1", {"status": "active", "name": "Acme"})
    assert await source_operations.capture("t1", now=NOW)
    for tenant in ("t1", "t2"):
        await collector_health.CollectorHealthRepository().insert(f"{tenant}:desk", {"tenant_id": tenant})
    service = AccountLifecycleService(now_factory=lambda: NOW)
    workflow = await service.request_deletion(tenant_id="t1", actor_id="user", idempotency_key=uuid4().hex, reauth_evidence={
        "verified": True, "method": "mfa", "evidence_id": "e", "verified_at": NOW.isoformat(), "assurance_level": "step_up",
        "provider": "test"})
    assert await accounts.sync_due() == 0 and not [c for c in bridge.calls if c.url.path == "/v0/transfers"]
    done = await service.process_retry(workflow["id"], tenant_id="t1", now=NOW + timedelta(days=31))
    domains = done["erasure_manifest"]["domains"]
    assert domains["financial_accounts"]["records_affected"] == 3 and domains["web3_campaign_policy"]["records_affected"] == 1
    assert domains["source_snapshots"]["records_affected"] == 1 and await source_operations.snapshot_days("t1") == []
    assert domains["collector_health"]["records_affected"] == 1 and domains["collector_health"]["status"] == "completed"
    assert await collector_health.CollectorHealthRepository().all("t1") == []
    assert len(await collector_health.CollectorHealthRepository().all("t2")) == 1
    assert await accounts.FinancialConnectionRepository().all("t1") == [] and await Web3PolicyRepository().read("t1") is None
    for row in rows:
        assert await credential_service.reveal("t1", accounts.credential_ref(row["id"])) is None
    assert await credential_service.reveal("t2", kept) is not None
    await credential_service.delete("t2", kept)


async def test_a_value_that_returns_after_a_correction_is_a_new_statement(bridge, reports):
    from actions.agentic_observability.financial_analytics import superseded

    row, at = await connected(), NOW - timedelta(minutes=5)
    for minute, amount in enumerate(("100", "99", "99", "100", "100", "99")):
        bridge.answers["/v0/transfers"] = within([transfer(at=at, amount=amount)])
        done = await accounts.sync("t1", row["id"], now=NOW + timedelta(minutes=minute))
        assert done["state"] == "current"
    stored = list({r.record_id: r for r in reports}.values())
    assert [r.metrics["amount"] for r in stored] == ["100", "99", "100", "99"]
    evidence = [(r.record_id, r, (NOW + timedelta(seconds=i)).isoformat()) for i, r in enumerate(stored)]
    for known, amount in ((1, "100"), (2, "99"), (3, "100"), (4, "99")):
        gone = superseded(evidence[:known])
        assert [r.metrics["amount"] for key, r, _ in evidence[:known] if key not in gone] == [amount]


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


async def test_every_scheduled_account_is_claimed_at_its_own_time(bridge, monkeypatch):
    await connected()
    await connected()
    clock, claims = [NOW], []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    async def slow(tenant, row, save, now, seconds):
        claims.append(datetime.fromisoformat(row["claimed_until"]) - clock[0])
        clock[0] += timedelta(minutes=12)
        return ["current"]

    monkeypatch.setattr(accounts, "datetime", Clock)
    monkeypatch.setattr(accounts, "_pass", slow)
    assert await accounts.sync_due() == 2
    assert claims == [accounts.CLAIM, accounts.CLAIM]


async def test_a_pass_cut_short_inside_the_overlap_goes_on_from_there(bridge, monkeypatch):
    provider = accounts.PROVIDERS["bridge"]
    monkeypatch.setitem(accounts.PROVIDERS, "bridge", replace(
        provider, overlap=timedelta(hours=24), step=timedelta(hours=1)))
    row, asked = await connected(), []
    await accounts.sync("t1", row["id"], now=NOW)

    async def slow(row, values, case, window):
        # Two windows fit in one pass.
        if len(asked) and len(asked) % 2 == 0 and asked[-1] is not None:
            asked.append(None)
            raise TimeoutError
        asked[:] = [w for w in asked if w is not None] + [window[0]]
        return []

    monkeypatch.setattr(accounts, "_read", slow)
    for passes in range(1, 30):
        done = await accounts.sync("t1", row["id"], now=NOW + timedelta(minutes=passes))
        if done["state"] == "current":
            break
    read = [w for w in asked if w is not None]
    assert done["state"] == "current" and passes < 20 and read == sorted(set(read))
    assert "resume" not in done["sources"]["transfers"]


@pytest.mark.parametrize("stuck", ["", "b", "bc"])
async def test_a_slow_source_gets_its_turn_and_never_blocks_the_others(bridge, monkeypatch, stuck):
    row, spent, turns = await connected(), 0, []
    monkeypatch.setattr(accounts, "sources", lambda *_: {name: {"reader": "x", "name": name} for name in "abcd"})
    monkeypatch.setitem(accounts.PROVIDERS, "bridge", replace(accounts.PROVIDERS["bridge"], step=timedelta(days=30)))

    async def slow(row, values, case, window):
        # One pass has room for a single source and a half.
        nonlocal spent
        spent += 2
        if spent > 3 or case["name"] in stuck:
            spent = 3
            raise TimeoutError
        turns[-1].append(case["name"])
        return []

    monkeypatch.setattr(accounts, "_read", slow)
    for passes in range(16):
        spent = 0
        turns.append([])
        done = await accounts.sync("t1", row["id"], now=NOW + timedelta(minutes=passes))
    for part in (turns[:8], turns[8:]):  # Later on too, not only once.
        assert {name for turn in part for name in turn} == set("abcd") - set(stuck)
    assert {name for name, known in done["sources"].items() if known["through"] is None} == set(stuck)


async def test_a_new_key_is_checked_and_replaces_the_old_one(bridge):
    row = await connected()
    changed = await accounts.change("t1", row["id"], accounts.ChangeInput(values={"BRIDGE_API_KEY": "second"}), "admin")
    assert changed["state"] == "new" and changed["revision"] == 2
    assert json.loads(await credential_service.reveal("t1", accounts.credential_ref(row["id"]))) == {"BRIDGE_API_KEY": "second"}
    bridge.answers["/v0/api_keys/whoami"] = (200, {"scopes": ["bridge:api_unrestricted"]})
    with pytest.raises(accounts.HTTPException):
        await accounts.change("t1", row["id"], accounts.ChangeInput(values={"BRIDGE_API_KEY": "third"}), "admin")
    assert "second" in await credential_service.reveal("t1", accounts.credential_ref(row["id"]))


async def test_another_account_is_a_new_connection_and_not_a_new_key(monkeypatch):
    first, other = "0x" + "ab" * 20, "0x" + "cd" * 20
    row = await connected(provider="ethereum", values={"ACCOUNT_WALLET": first})
    with pytest.raises(accounts.HTTPException) as refused:
        await accounts.change("t1", row["id"], accounts.ChangeInput(values={"ACCOUNT_WALLET": other}), "admin")
    assert refused.value.status_code == 409 and other not in refused.value.detail
    assert json.loads(await credential_service.reveal("t1", accounts.credential_ref(row["id"]))) == {"ACCOUNT_WALLET": first}
    same = accounts.ChangeInput(values={"ACCOUNT_WALLET": "0x" + "AB" * 20})
    assert (await accounts.change("t1", row["id"], same, "admin"))["revision"] == 2

    async def checked(_):
        return "read_only"

    monkeypatch.setattr(accounts, "key_access", checked)
    privy = {"PRIVY_APP_ID": "app", "PRIVY_APP_SECRET": "one", "PRIVY_WALLET_ID": "w1", "WALLET_TYPE": "ethereum"}
    row = await connected(provider="privy", values=privy)
    await accounts.change("t1", row["id"], accounts.ChangeInput(values={**privy, "PRIVY_APP_SECRET": "two"}), "admin")
    for name, value in (("PRIVY_APP_ID", "b"), ("PRIVY_WALLET_ID", "w2"), ("WALLET_TYPE", "solana")):
        with pytest.raises(accounts.HTTPException):
            await accounts.change("t1", row["id"], accounts.ChangeInput(values={**privy, name: value}), "admin")


async def test_a_connection_that_fails_half_way_leaves_no_key(bridge, monkeypatch):
    refs, rotate, delete = [], credential_service.rotate, credential_service.delete

    async def stored(tenant, ref, secret):
        refs.append(ref)
        return await rotate(tenant, ref, secret)

    async def broken(*_):
        raise OSError("database")

    monkeypatch.setattr(credential_service, "rotate", stored)
    with monkeypatch.context() as patch:
        patch.setattr(accounts.FinancialConnectionRepository, "read", broken)
        with pytest.raises(OSError):
            await connected()
    assert await credential_service.reveal("t1", refs[0]) is None
    assert await accounts.FinancialConnectionRepository().all("t1") == []
    with monkeypatch.context() as patch:
        patch.setattr(accounts.FinancialConnectionRepository, "read", broken)
        patch.setattr(credential_service, "delete", broken)
        with pytest.raises(OSError):
            await connected()
    # The key could not be removed, so the connection is still there to remove it with.
    left, = await accounts.FinancialConnectionRepository().all("t1")
    assert credential_service.delete == delete and await accounts.disconnect("t1", left["id"])
    assert await credential_service.reveal("t1", refs[1]) is None


async def test_erasing_a_person_removes_the_connection_and_its_key(bridge):
    from governance.consent.erasure_planes import ErasureSubject, erase_financial_holdings_plane

    mine, other = await connected(subject=PERSON), await connected()
    subject = ErasureSubject(tenant_id="t1", user_id="person", anonymous_id=None)
    await erase_financial_holdings_plane(subject)
    assert [r["id"] for r in await accounts.FinancialConnectionRepository().all("t1")] == [other["id"]]
    assert await credential_service.reveal("t1", accounts.credential_ref(mine["id"])) is None
    assert await credential_service.reveal("t1", accounts.credential_ref(other["id"])) is not None


@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a migrated test PostgreSQL")
async def test_claims_progress_and_erasure_hold_on_postgresql(bridge, reports, monkeypatch):
    import asyncpg

    from governance.consent.domain_erasure import FINANCIAL_HOLDINGS_SPECS, tables_of
    from governance.consent.erasure_planes import ErasureSubject, erase_financial_holdings_plane
    from repositories import repos

    schema = f"accounts_{uuid4().hex}"
    async with asyncpg.create_pool(os.environ["TEST_PG_DSN"], min_size=1, max_size=4,
                                   server_settings={"search_path": schema}) as pool:
        await pool.execute(f"CREATE SCHEMA {schema}")
        try:
            existing = {r["tablename"] for r in await pool.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
            intake = {name for name in existing if name.startswith("bronze_") or "outbox" in name}
            for table in {"storage_legal_holds", "financial_connections", "entity_wallets", *intake, *tables_of(FINANCIAL_HOLDINGS_SPECS)} & existing:
                await pool.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
            monkeypatch.setattr(repos, "_pool", pool)
            row = await connected(subject=PERSON)
            done = await accounts.sync("t1", row["id"], now=NOW)
            assert done["state"] == "current" and done["sources"]["transfers"]["reports"] == 1
            stored = await accounts.FinancialConnectionRepository().read("t1", row["id"])
            assert stored["claimed_until"] is None and stored["sources"] == done["sources"]
            assert await accounts.sync("t1", row["id"], now=NOW, only_due=True) is None
            at = NOW - timedelta(minutes=5)
            for minute, amount in enumerate(("100", "99", "100", "100"), 1):
                bridge.answers["/v0/transfers"] = within([transfer("b", at=at, amount=amount)])
                await accounts.sync("t1", row["id"], now=NOW + timedelta(minutes=minute))
            said = list({r.record_id: r.metrics["amount"] for r in reports if r.observed_at == at}.values())
            assert said == ["100", "99", "100"]
            wallets = repos.WalletRepository()
            await wallets.link_wallet("w", "person", "t1", "ethereum", "0xAB")
            for ignore_case in (False, True):
                rows = await wallets.find_many_in("t1", "address", ["0xab"], each=5, ignore_case=ignore_case)
                assert [r["wallet_id"] for r in rows] == ["w"] * ignore_case
            paused = await accounts.change("t1", row["id"], accounts.ChangeInput(status="paused"), "admin")
            assert paused["revision"] == 2 and await accounts.sync_due(NOW + timedelta(days=1)) == 0
            assert await accounts.FinancialConnectionRepository().read("t2", row["id"]) is None
            receipt = await erase_financial_holdings_plane(ErasureSubject(tenant_id="t1", user_id="person", anonymous_id=None))
            assert next(iter(receipt.values())).records_impacted == 1
            assert await pool.fetchval("SELECT count(*) FROM financial_connections") == 0
            assert await credential_service.reveal("t1", accounts.credential_ref(row["id"])) is None
        finally:
            monkeypatch.undo()
            await pool.execute(f"DROP SCHEMA {schema} CASCADE")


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


async def test_a_snapshot_is_taken_beside_the_history(providers, reports):
    providers.answers["/api/v1/trades"] = (200, dict(code=200, trades=[]))
    providers.answers["/api/v1/account"] = (200, dict(code=200, accounts=[dict(
        positions=[], total_asset_value="5", cross_maintenance_margin_requirement="0")]))
    row = await connected(provider="lighter", values={"LIGHTER_ACCOUNT": "7"})
    done = await accounts.sync("t1", row["id"], now=NOW)
    assert done["access"] == "no_key" and done["state"] == "current" and done["sources"]["positions"]["reports"] == 1
    assert reports[0].metrics["account_value"] == "5"


def _values(name):
    """Well-formed values with the names that the connection form asks for."""
    import base64

    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    def pem(key):
        return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()

    special = {
        "COINBASE_KEY_NAME": lambda: "organizations/o/apiKeys/k", "COINBASE_PRIVATE_KEY": lambda: pem(ec.generate_private_key(ec.SECP256R1())),
        "FIREBLOCKS_PRIVATE_KEY": lambda: pem(rsa.generate_private_key(65537, 2048)),
        "KRAKEN_API_SECRET": lambda: base64.b64encode(b"s" * 64).decode(),
        "ROBINHOOD_PRIVATE_KEY": lambda: base64.b64encode(b"s" * 32).decode(), "STRIPE_READ_KEY": lambda: "rk_test_x",
        "HYPERLIQUID_USER": lambda: "0x" + "1" * 40, "GMX_ACCOUNT": lambda: "0x" + "1" * 40, "LIGHTER_ACCOUNT": lambda: "7",
        "DYDX_ADDRESS": lambda: "dydx1" + "q" * 38,
    }
    return {v.name: v.choices[0] if v.choices else special.get(v.name, lambda: "value")() for v in accounts.PROVIDERS[name].values}


@pytest.mark.parametrize("name", [name for name, item in accounts.PROVIDERS.items() if not item.chain])
async def test_the_values_a_person_enters_are_all_a_reader_needs(monkeypatch, name):
    """Each source has to get as far as its provider. A missing or misnamed value would stop it before that."""
    asked = []

    async def refuse(client, request, **_):
        asked.append(request.url.host)
        return httpx.Response(401, request=request, json={})

    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    values = _values(name)
    row = {"tenant_id": "t1", "provider": name}
    for source, case in accounts.sources(row, values).items():
        asked.clear()
        window = None if case["reader"] == "position" else (NOW - timedelta(hours=1), NOW - timedelta(minutes=5))
        with pytest.raises(httpx.HTTPStatusError):
            await accounts._read(row, values, case, window)
        assert asked, source


async def test_the_subject_kind_is_part_of_the_check():
    assert await accounts._allowed("t1", FeedSubject(kind="wallet", id="bot")) == "subject_missing"


async def _grant(source, **changes):
    from connectors.integrations.data_rights.models import DataRightsGrantCreate
    from connectors.integrations.data_rights.service import data_rights_service

    return await data_rights_service.create_grant(DataRightsGrantCreate(**{**dict(
        tenant_id="t1", source_id=source, connector_id="bridge", connector_class="tenant_byod_data",
        data_category="financial", data_sensitivity="confidential", raw_data_owner="tenant",
        source_relationship="organization_system", tenant_lake_allowed=True), **changes}), "admin")


async def test_a_grant_governs_an_account_and_its_withdrawal_stops_reading_and_replay(bridge, reports):
    from actions.agentic_observability.mcp_feed import account_rights_source
    from connectors.integrations.data_rights.models import DataRightsGrantRevoke
    from connectors.integrations.data_rights.service import data_rights_service
    from ingestion.ingestion.readmission import SOURCE_RIGHTS, replay_refusal
    from repositories.lake import BronzeRepository
    from tenancy.rights_authority.retention_authority import event_scopes

    row = await connected()
    source = account_rights_source(row["id"])
    grant = await _grant(source)
    assert (await accounts.sync("t1", row["id"], now=NOW))["state"] == "current"
    stored, = [item for item in await BronzeRepository("sdk_events").find_many(filters={"tenant_id": "t1"}, limit=500)
               if (item["payload"]["properties"].get("sourceRights") or {}).get("source_id") == source]
    assert stored["payload"]["properties"]["sourceRights"] == {
        "source_id": source, "source_relationship": "organization_system", "rights_outcome": "granted",
        "source_grant_refs": [grant.data_rights_grant_id]}
    assert await replay_refusal("t1", stored["payload"]) is None

    await data_rights_service.revoke_grant(grant.data_rights_grant_id, DataRightsGrantRevoke(
        revoked_by_user_id="admin", revocation_reason="left"))
    asked = len(bridge.calls)
    refused = await accounts.sync("t1", row["id"], now=NOW + timedelta(hours=2))
    # The provider is not asked either, and another account is not affected.
    assert refused["state"] == "rights_missing" and len(bridge.calls) == asked and len(reports) == 1
    assert await replay_refusal("t1", stored["payload"]) == SOURCE_RIGHTS
    # A report from before the stamp is found through its account's feed name.
    before = {**stored["payload"], "properties": {**stored["payload"]["properties"], "sourceRights": None}}
    assert await replay_refusal("t1", before) == SOURCE_RIGHTS
    # Disconnecting removes the account but keeps its reports, so its withdrawn grant must still hold them back.
    assert await accounts.disconnect("t1", row["id"])
    assert await replay_refusal("t1", before) == SOURCE_RIGHTS
    (held_for, _), = await event_scopes("t1", [("e", before, timedelta())])
    assert held_for == source
    other = await connected()
    assert (await accounts.sync("t1", other["id"], now=NOW))["state"] == "current"


async def test_rights_withdrawn_during_a_pass_are_not_reported_as_missing_consent(bridge, monkeypatch):
    from actions.agentic_observability import routes as intake

    async def refuse(*_args, **_options):
        raise intake.SourceRightsRefused

    row = await connected()
    monkeypatch.setattr(intake, "accept_observation", refuse)
    assert (await accounts.sync("t1", row["id"], now=NOW))["state"] == "rights_missing"
