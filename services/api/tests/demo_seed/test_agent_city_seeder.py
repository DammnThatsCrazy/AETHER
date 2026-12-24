"""Seeding the agent city: the product must show each storyline's written answer, and reset must take only the city."""
from __future__ import annotations

import dataclasses

import pytest
from starlette.responses import Response

from actions.agent.behavior_read_model import load_decision_detail
from config.settings import settings
from governance.consent.authority import ConsentReceiptRepository
from governance.demo_seed import agent_city_seeder as module
from governance.demo_seed.agent_city import COMPANIES, STORIES, city_events
from governance.demo_seed.agent_city_seeder import CONFIRMATION, AgentCitySeeder, email_for
from governance.demo_seed.errors import SeedPolicyError, SeedSafetyError
from identity.population.models import PopulationType, make_population_record
from identity.population.registry import membership_repo, population_repo
from ingestion.silver import writer as silver
from intelligence.agent_choice.decisions import tracked_decision
from intelligence.agent_choice.people import PeopleRuleRepository, people_rules
from repositories.repos import AdminRepository, DelegationRepository, UserRepository, _EventStore, reset_in_memory_stores
from shared.common.common import BadRequestError
from tenancy.auth.routes import LoginRequest, login

pytestmark = pytest.mark.asyncio
PASSWORD = "a-long-made-up-password"
PAYMENT_TENANT = "agent-city-harborlight"
PEOPLE_STORES = (population_repo, membership_repo, ConsentReceiptRepository(), _EventStore(), PeopleRuleRepository())
FACTS = "silver_agent_execution_facts"
EVENTS = {company.key: city_events(company.key) for company in COMPANIES}
TOTAL = sum(map(len, EVENTS.values()))


@pytest.fixture(autouse=True)
def memory(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AETHER_ALLOW_INMEMORY_SEED", "1")
    # Hashing is deliberately slow, and every company has its own visitor.
    monkeypatch.setattr(module, "city_events", EVENTS.__getitem__)
    reset_in_memory_stores()
    silver.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver.reset_local_tables()


def seeder(environment="local"):
    return AgentCitySeeder(environment=environment)


def stored():
    return silver._local_tables.get(FACTS, {})


async def explained(key):
    story = next(story for story in STORIES if story.key == key)
    tenant = next(company.tenant_id for company in COMPANIES if company.key == story.company)
    detail, truncated = await load_decision_detail(tenant, story.agent_ref, story.decision_id, run_id=story.run_id)
    assert detail is not None and not truncated
    return tracked_decision(detail, show_people=True)


async def test_the_product_shows_the_written_answer_to_each_open_storyline():
    await seeder().seed(PASSWORD)

    payment = await explained("payment")
    assert [(step["option"], step["state"]) for step in payment["path"]] == [("cardway", "failed"), ("bankrail", "succeeded")]
    assert payment["facts"]["replaced"]["options"] == ["cardway"]
    assert (payment["result"]["state"], payment["result"]["held"], payment["permission"]["status"]) == (
        "succeeded", "reopened", "inside")
    assert [(item["outcome"], item["at"][:10], item["amount"]) for item in payment["result"]["later"]] == [
        ("accepted", "2026-03-02", None), ("refunded", "2026-03-04", "20.00"), ("reopened", "2026-03-07", None)]

    liar = await explained("liar")
    assert liar["facts"]["available"] == {**liar["facts"]["available"], "state": "observed", "options": ["parcelpath"]}
    assert (liar["reason"]["category"], liar["reason"]["verdict"]) == ("cheapest", "contradicted")

    overreach = await explained("overreach")
    assert (overreach["permission"]["status"], overreach["permission"]["reasons"]) == (
        "outside", ["grant_not_active_at_action_time"])
    assert overreach["result"]["state"] == "succeeded"


async def test_seeding_again_adds_nothing_and_finishes_a_stopped_run(monkeypatch):
    first = await seeder().seed(PASSWORD)
    assert first["events_added"] == TOTAL == len(stored())
    assert (await seeder().seed(PASSWORD))["events_added"] == 0
    for key in list(stored())[10:4000]:
        del stored()[key]
    await UserRepository().delete(module.visitor_id("fathom"))
    assert not (await seeder().status())["complete"]
    assert (await seeder().seed(PASSWORD))["events_added"] == 3990
    status = await seeder().status()
    assert status["complete"] and [row["events"] for row in status["companies"]] == [len(EVENTS[c.key]) for c in COMPANIES]


async def test_a_write_that_did_not_arrive_is_reported(monkeypatch):
    async def lost(self, results):
        return sum(len(result.rows) for result in results)

    monkeypatch.setattr(silver.SilverFactWriter, "persist", lost)
    with pytest.raises(SeedSafetyError, match="were not stored"):
        await seeder().seed(PASSWORD)


@pytest.mark.parametrize("taken", ["tenant", "email", "facts"])
async def test_a_company_that_the_seed_did_not_make_is_refused_before_anything_is_written(taken):
    last = COMPANIES[-1]
    if taken == "tenant":
        await AdminRepository().insert(last.tenant_id, {"tenant_id": last.tenant_id, "name": "Someone's own"})
    elif taken == "email":
        await UserRepository().insert("u-1", {"user_id": "u-1", "tenant_id": "other", "email": email_for(last), "status": "active"})
    else:
        silver._local_tables[FACTS] = {"theirs": {"tenant_id": last.tenant_id, "source_event_id": "x", "payload": {}}}
    before = len(stored())
    with pytest.raises(SeedSafetyError):
        await seeder().seed(PASSWORD)
    assert len(stored()) == before and await AdminRepository().find_by_id(COMPANIES[0].tenant_id) is None
    if taken != "email":
        with pytest.raises(SeedSafetyError):
            await seeder().reset(CONFIRMATION)
        assert len(stored()) == before


async def test_reset_takes_the_city_and_nothing_else():
    await AdminRepository().insert("real", {"tenant_id": "real", "name": "Real"})
    await seeder().seed(PASSWORD)
    stored()["real:1"] = {"tenant_id": "real", "source_event_id": "1", "payload": {}}
    with pytest.raises(SeedSafetyError):
        await seeder().reset("yes")
    assert len(stored()) == TOTAL + 1
    assert (await seeder().reset(CONFIRMATION))["events_removed"] == TOTAL
    assert list(stored()) == ["real:1"] and await AdminRepository().find_by_id("real")
    for company in COMPANIES:
        assert await AdminRepository().find_by_id(company.tenant_id) is None
        assert await UserRepository().find_by_email(email_for(company)) is None
        assert not await DelegationRepository().find_many(filters={"tenant_id": company.tenant_id})
    assert (await seeder().reset(CONFIRMATION))["events_removed"] == 0


async def test_a_visitor_can_see_one_person_at_all_three_settings(monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from intelligence.agent_choice import routes
    from shared.auth.auth import Role, TenantContext

    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=True))
    await seeder().seed(PASSWORD)
    app = FastAPI()

    @app.middleware("http")
    async def _who(request: Request, call_next):
        request.state.tenant = TenantContext(PAYMENT_TENANT, user_id="v", role=Role.VIEWER, permissions=["read", "agent:manage"])
        return await call_next(request)

    app.include_router(routes.router)

    def read(people):
        answer = TestClient(app).get("/v1/choice360/decisions/d-payment", params={"agent": "harborlight-payments", "people": people})
        assert answer.status_code == 200, answer.text
        return answer

    groups, work, full = read("groups"), read("work_only"), read("full")
    assert groups.json()["group"] == {"state": "known", "name": "Merchant support"}
    assert "robin" not in groups.text and "Night desk" not in groups.text
    assert work.json()["decision"]["asked_by"][0]["ref"] == "harborlight-robin" and work.json()["journey"] is None
    journey = full.json()["journey"]
    assert (journey["state"], [event["kind"] for event in journey["events"]]) == ("shown", [
        "login_succeeded", "form_started", "form_submitted", "notification_presented", "logout_observed"])
    assert "form_abandoned" not in full.text        # four days later


async def test_the_people_are_added_once_finished_after_a_stop_and_removed_with_the_city():
    theirs = make_population_record("Theirs", PopulationType.SEGMENT, tenant_id="real")
    await population_repo.insert(theirs["id"], theirs)
    await seeder().seed(PASSWORD)
    await PeopleRuleRepository().update("cpr:" + PAYMENT_TENANT, {"ceiling": "groups"})
    await seeder().seed(PASSWORD)
    assert (await people_rules(PAYMENT_TENANT)).ceiling == "groups"     # what somebody set is theirs
    counts = [len(await repo.find_many(filters={"tenant_id": PAYMENT_TENANT}, limit=100)) for repo in PEOPLE_STORES]
    assert counts == [2, 11, 2, 6, 1]
    await membership_repo.delete((await membership_repo.find_many(filters={"tenant_id": PAYMENT_TENANT}))[0]["id"])
    assert not (await seeder().status())["complete"]
    assert (await seeder().seed(PASSWORD))["complete"]
    await seeder().reset(CONFIRMATION)
    for repo in PEOPLE_STORES:
        assert not await repo.find_many(filters={"tenant_id": PAYMENT_TENANT})
    assert await population_repo.find_by_id(theirs["id"])


async def test_a_city_from_before_it_had_people_can_be_removed(monkeypatch):
    """A PostgreSQL store has no table until something is first read from or written to it, and deleting there fails."""
    async def no_table(self, record_id):
        raise RuntimeError("relation does not exist")

    await seeder().seed(PASSWORD)
    for repo in PEOPLE_STORES:
        for row in await repo.find_many(filters={"tenant_id": PAYMENT_TENANT}, limit=100):
            await repo.delete(row["id"])
        monkeypatch.setattr(type(repo), "delete", no_table)
    await seeder().reset(CONFIRMATION)
    assert not await DelegationRepository().find_many(filters={"tenant_id": PAYMENT_TENANT})


async def test_each_visitor_signs_in_to_their_own_company_only():
    await seeder().seed(PASSWORD)
    for company in COMPANIES[:2]:
        answer = await login(LoginRequest(email=email_for(company), password=PASSWORD), Response(), None)
        assert answer["data"]["tenant_id"] == company.tenant_id
    visitor = await UserRepository().find_by_email(email_for(COMPANIES[0]))
    assert visitor["permissions"] == ["read", "agent:manage"] and PASSWORD not in str(visitor)
    with pytest.raises(BadRequestError):
        await login(LoginRequest(email=email_for(COMPANIES[0]), password="wrong-password"), Response(), None)


async def test_it_refuses_production_a_remote_database_and_a_weak_password(monkeypatch):
    with pytest.raises(SeedPolicyError):
        await seeder("production").seed(PASSWORD)
    with pytest.raises(SeedSafetyError, match="AGENT_CITY_PASSWORD"):
        await seeder().seed("short")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.com/x")
    for action in (seeder().seed(PASSWORD), seeder().reset(CONFIRMATION)):
        with pytest.raises(SeedPolicyError):
            await action


async def test_a_seed_that_would_vanish_with_the_command_is_refused(monkeypatch):
    monkeypatch.delenv("AETHER_ALLOW_INMEMORY_SEED")
    with pytest.raises(SeedSafetyError, match="DATABASE_URL"):
        await seeder().seed(PASSWORD)


async def test_reset_removes_what_visitors_made_and_no_row_of_another_workspace():
    from intelligence.agent_choice.case_files import CaseFileRepository
    from intelligence.agent_choice.world_recipes import WorldRecipeRepository
    from repositories.repos import APIKeyRepository

    await seeder().seed(PASSWORD)
    (taken, *_) = await population_repo.find_many(filters={"tenant_id": PAYMENT_TENANT})
    await population_repo.delete(taken["id"])
    await population_repo.insert(taken["id"], {**taken, "tenant_id": "real"})
    for repo in (APIKeyRepository(), CaseFileRepository(), WorldRecipeRepository()):
        for tenant in (PAYMENT_TENANT, "real"):
            await repo.insert(f"{repo.table_name}-{tenant}", {"tenant_id": tenant})
    await seeder().reset(CONFIRMATION)
    assert await population_repo.find_by_id(taken["id"])
    for repo in (APIKeyRepository(), CaseFileRepository(), WorldRecipeRepository()):
        assert [row["tenant_id"] for row in await repo.find_many(limit=10)] == ["real"]
