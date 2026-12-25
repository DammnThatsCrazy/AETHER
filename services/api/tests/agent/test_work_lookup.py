"""One lookup from a payment, task, person, agent or model to the runs behind it. The way in never changes the facts."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from actions.agent.work_lookup import find_work
from ingestion.silver import writer as silver_writer
from repositories.repos import DelegationRepository, reset_in_memory_stores
from shared.auth.auth import Role, TenantContext

T, TABLE = "t-work", "silver_agent_execution_facts"


@pytest.fixture(autouse=True)
def stores():
    reset_in_memory_stores()
    silver_writer._local_tables.pop(TABLE, None)
    yield
    reset_in_memory_stores()
    silver_writer._local_tables.pop(TABLE, None)


def put(event, kind, minute, *, tenant=T, agent="bot", run="r-sam", deployment="d1", **extra):
    silver_writer._local_tables.setdefault(TABLE, {})[f"{tenant}:{event}"] = {
        "fact_id": event, "source_event_id": event, "source_event_type": kind, "tenant_id": tenant, "agent_id": agent,
        "run_id": run, "deployment_id": deployment, "occurred_at": f"2026-12-10T10:{minute:02d}:00+00:00", **extra}


async def grant(person, agent="bot", **extra):
    await DelegationRepository().grant(f"del-{person}", T, person, agent, {"actions": ["*"]},
                                       starts_at="2026-12-01T00:00:00+00:00", **extra)


async def shopping():
    """Sam's and Pat's work by one shared agent; each buys order-shaped things with the same local action id."""
    for n, person in enumerate(("sam", "pat")):
        await grant(person)
        who = {"run": f"r-{person}", "task_ref": f"task-{person}", "action_ref": "a-1"}
        cited = {"delegation_id": f"del-{person}", "principal_id": person}
        put(f"{person}-pick", "agent_action_selected", 10 * n + 1, model_id="m-1", **who, **cited)
        put(f"{person}-pay", "agent_transaction_settled", 10 * n + 2, amount="20.00", currency="USD", status="settled",
            object_type="order", object_id=f"order-{person}", payment_intent_ref=f"pi-{person}", **who, **cited)
        put(f"{person}-end", "agent_execution_succeeded", 10 * n + 3, **who)


WAYS = [("run", "r-sam"), ("task", "task-sam"), ("payment", "pi-sam"), ("object", "order-sam"), ("event", "sam-pay"), ("person", "sam")]


@pytest.mark.asyncio
async def test_every_way_in_gives_the_same_facts():
    await shopping()
    found = {by: await find_work(T, by, ref, show_people=True) for by, ref in WAYS}
    [first] = found["run"]["runs"]
    for by, answer in found.items():
        assert answer["state"] == "found", by
        [run] = answer["runs"]
        assert {k: v for k, v in run.items() if k != "matched"} == {k: v for k, v in first.items() if k != "matched"}, by
    assert first["person"] == {"ref": "sam", "state": "known"} and first["evidence"] == ["sam-pick", "sam-pay", "sam-end"]
    assert first["states"] == {"invocation": "succeeded", "authority": "applied", "settlement": "settled", "outcome": "not_recorded"}
    assert first["effects"] == [{"action_ref": "a-1", "object": "order:order-sam", "amount": "20.00", "currency": "USD",
                                 "status": "settled", "at": "2026-12-10T10:02:00+00:00", "evidence": "sam-pay"}]
    assert found["payment"]["runs"][0]["matched"] == ["sam-pay"]


@pytest.mark.asyncio
@pytest.mark.parametrize("by, ref", [("action", "a-1"), ("agent", "bot"), ("model", "m-1")])
async def test_a_shared_reference_lists_each_run_apart(by, ref):
    await shopping()
    answer = await find_work(T, by, ref, show_people=True)
    assert [(r["run_id"], r["person"]["ref"]) for r in answer["runs"]] == [("r-pat", "pat"), ("r-sam", "sam")]
    assert answer["state"] == ("ambiguous" if by == "action" else "found")


@pytest.mark.asyncio
async def test_somebody_elses_work_changes_nothing():
    await shopping()
    both = await find_work(T, "person", "sam", show_people=True)
    for key in [k for k in silver_writer._local_tables[TABLE] if "pat" in k]:
        del silver_writer._local_tables[TABLE][key]
    assert await find_work(T, "person", "sam", show_people=True) == both


@pytest.mark.asyncio
async def test_a_reader_without_the_right_cannot_tell_who_or_whether_anybody():
    await shopping()
    put("free", "agent_execution_succeeded", 30, run="r-free")
    answer = await find_work(T, "agent", "bot", show_people=False)
    assert {str(r["person"]) for r in answer["runs"]} == {"{'ref': None, 'state': 'withheld'}"}
    assert {str((r["on_behalf_of"], r["purpose"])) for r in answer["runs"]} == {"({'ref': None, 'state': 'withheld'}, None)"}
    assert {str(r["gaps"]) for r in answer["runs"]} == {"[]"}
    with pytest.raises(PermissionError):
        await find_work(T, "person", "sam", show_people=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{"ends_at": "2026-12-09T00:00:00+00:00"}, {"starts_at": "2026-12-20T00:00:00+00:00"}])
async def test_a_grant_that_did_not_apply_then_ties_nothing_to_its_giver(extra):
    await DelegationRepository().grant("del-sam", T, "sam", "bot", {}, **{"starts_at": "2026-12-01T00:00:00+00:00", **extra})
    put("e", "agent_execution_succeeded", 1, delegation_id="del-sam")
    assert (await find_work(T, "person", "sam", show_people=True))["runs"] == []
    [run] = (await find_work(T, "run", "r-sam", show_people=True))["runs"]
    assert run["states"]["authority"] == "not_in_force" and run["person"]["state"] == "unknown"
    assert "person_not_recorded" in run["gaps"]


@pytest.mark.asyncio
async def test_a_run_that_names_two_people_belongs_to_neither():
    await grant("sam")
    put("one", "agent_action_selected", 1, principal_id="sam")
    put("two", "agent_execution_succeeded", 2, principal_id="pat")
    assert (await find_work(T, "person", "sam", show_people=True))["runs"] == []
    [run] = (await find_work(T, "run", "r-sam", show_people=True))["runs"]
    assert run["person"] == {"ref": None, "state": "ambiguous"} and "several_people_named" in run["gaps"]


@pytest.mark.asyncio
async def test_parent_and_child_stay_apart_and_a_reused_run_id_is_two_runs():
    put("p", "agent_execution_succeeded", 1, run="r-p", task_ref="t")
    put("c", "agent_execution_failed", 2, run="r-c", agent="child", parent_run_id="r-p", task_ref="t")
    put("x", "agent_execution_succeeded", 3, run="r-p", deployment="d2")
    answer = await find_work(T, "task", "t", show_people=True)
    assert [(r["agent_ref"], r["parent_run_id"], r["states"]["invocation"]) for r in answer["runs"]] == [
        ("child", "r-p", "failed"), ("bot", None, "succeeded")]
    assert [r["evidence"] for r in answer["runs"]] == [["c"], ["p"]]
    again = await find_work(T, "run", "r-p", show_people=True)
    assert again["state"] == "ambiguous" and [r["deployment_id"] for r in again["runs"]] == ["d2", "d1"]


@pytest.mark.asyncio
async def test_missing_joins_and_other_tenants_are_said_not_hidden():
    put("loose", "agent_transaction_settled", 1, run=None, payment_intent_ref="pi")
    answer = await find_work(T, "payment", "pi", show_people=True)
    assert (answer["state"], answer["runs"], answer["gaps"]) == ("partial", [], [{"kind": "facts_without_a_run", "count": 1}])
    assert (await find_work("other", "payment", "pi", show_people=True))["state"] == "not_found"
    with pytest.raises(ValueError):
        await find_work(T, "name", "bot", show_people=True)


@pytest.mark.asyncio
async def test_a_long_list_goes_on_with_every_run_once():
    for n in range(45):
        put(f"e{n}", "agent_execution_succeeded", n // 3, run=f"r{n}")
    seen, before = [], None
    for _ in range(9):
        page = await find_work(T, "agent", "bot", show_people=True, before=before)
        seen += [r["run_id"] for r in page["runs"]]
        before = page["next_before"]
        if before is None:
            break
    assert len(seen) == len(set(seen)) == 45


@pytest.mark.asyncio
async def test_a_run_known_only_by_its_trace_says_so():
    put("a", "agent_execution_succeeded", 1, run="trace-1", run_correlation_source="trace_id")
    [run] = (await find_work(T, "agent", "bot", show_people=True))["runs"]
    assert "run_named_by_its_trace" in run["gaps"]


@pytest.mark.asyncio
async def test_a_model_can_be_narrowed_to_one_version():
    put("a", "agent_execution_succeeded", 1, run="r1", model_id="m", payload={"modelVersion": "1"})
    put("b", "agent_execution_succeeded", 2, run="r2", model_id="m", payload={"modelVersion": "2"})
    put("c", "agent_execution_succeeded", 3, run="r3", model_id="m")
    answer = await find_work(T, "model", "m", show_people=True, version="2")
    assert [r["run_id"] for r in answer["runs"]] == ["r2"]
    assert answer["gaps"] == [{"kind": "calls_without_a_version", "count": 1}]


@pytest.mark.asyncio
async def test_a_grant_made_to_the_canonical_agent_counts_for_its_bound_reference():
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    await grant("sam", agent="agent-canonical")
    put("e", "agent_execution_succeeded", 1, delegation_id="del-sam")
    async def person():
        [run] = (await find_work(T, "run", "r-sam", show_people=True))["runs"]
        return run["person"]["state"], run["states"]["authority"]
    assert await person() == ("unknown", "not_on_record")
    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace="ns", source_agent_ref="bot", canonical_agent_entity_id="agent-canonical",
        bound_by="admin", source_deployment_id="d1")
    assert await person() == ("known", "applied")
    assert [r["run_id"] for r in (await find_work(T, "agent", "agent-canonical", show_people=True))["runs"]] == ["r-sam"]
    assert [r["run_id"] for r in (await find_work(T, "person", "sam", show_people=True))["runs"]] == ["r-sam"]


@pytest.fixture
def client(monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from shared.common.common import AetherError

    from actions.agent import deployment_routes

    monkeypatch.setattr(deployment_routes, "_require_registry_enabled", lambda: None)
    app, who = FastAPI(), SimpleNamespace(permissions=["read", "agent:manage", "admin"], role=Role.ADMIN)

    @app.exception_handler(AetherError)
    async def refused(request: Request, error: AetherError):
        return JSONResponse(error.to_dict(), status_code=error.code.value)

    @app.middleware("http")
    async def signed_in(request: Request, call_next):
        request.state.tenant = TenantContext(tenant_id=T, user_id="u", role=who.role, permissions=who.permissions)
        return await call_next(request)

    app.include_router(deployment_routes.lineage_router)
    test = TestClient(app, raise_server_exceptions=False)
    test.who = who
    return test


@pytest.mark.asyncio
async def test_the_route_asks_for_the_right_and_hides_people_from_others(client, monkeypatch):
    from intelligence.agent_choice import routes as choice_routes

    await shopping()
    allowed = {"people": True}

    async def may(request, ref):
        return allowed["people"]

    monkeypatch.setattr(choice_routes, "may_read_people", may)
    url = "/v1/agent/agents/work"
    assert client.get(url, params={"by": "payment", "ref": "pi-sam"}).json()["data"]["runs"][0]["person"]["ref"] == "sam"
    put("alone", "agent_tool_called", 9, run="r-alone")
    assert client.get(url, params={"by": "run", "ref": "r-alone"}).json()["data"]["owners"]["person_not_recorded"]["owner"] == "agent_team"
    allowed["people"] = False
    hidden = client.get(url, params={"by": "payment", "ref": "pi-sam"}).json()["data"]
    assert hidden["runs"][0]["person"]["state"] == "withheld" and hidden["owners"]["withheld"]["owner"] == "caller"
    assert client.get(url, params={"by": "person", "ref": "sam"}).status_code == 403
    assert client.get(url, params={"by": "payment", "ref": "pi-none"}).json()["data"]["state"] == "not_found"
    assert client.get(url, params={"by": "nothing", "ref": "x"}).status_code == 422
    client.who.permissions, client.who.role = ["read"], Role.VIEWER
    assert client.get(url, params={"by": "payment", "ref": "pi-sam"}).status_code == 403


@pytest.mark.asyncio
async def test_twenty_runs_cost_as_many_reads_as_one(monkeypatch):
    from repositories.repos import AnalyticsRepository

    real, reads = AnalyticsRepository.query_silver_page, []

    async def counted(self, *args, **kwargs):
        reads.append(1)
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(AnalyticsRepository, "query_silver_page", counted)
    costs = []
    for size in (1, 10, 20):
        for n in range(size):
            put(f"e{n}", "agent_execution_succeeded", n, run=f"r{n}")
        reads.clear()
        assert len((await find_work(T, "agent", "bot", show_people=True))["runs"]) == size
        costs.append(len(reads))
    assert costs == [2, 2, 2]


@pytest.mark.asyncio
async def test_a_long_run_is_listed_once_where_its_newest_fact_stands():
    for n in range(50):
        put(f"long-{n}", "agent_tool_called", n, run="long")
        put(f"e{n}", "agent_execution_succeeded", n, run=f"r{n}")
    first = await find_work(T, "agent", "bot", show_people=True)
    second = await find_work(T, "agent", "bot", show_people=True, before=first["next_before"])
    third = await find_work(T, "agent", "bot", show_people=True, before=second["next_before"])
    listed = [r["run_id"] for page in (first, second, third) for r in page["runs"]]
    assert len(listed) == len(set(listed)) == 51 and third["next_before"] is None


@pytest.mark.asyncio
async def test_the_web_page_reads_what_the_lookup_says():
    """``apps/aether-web`` tests its page with this file."""
    await shopping()
    path = Path(__file__).resolve().parents[4] / "tests/fixtures/runtime/agent-work-v1.json"
    found = {by: await find_work(T, by, ref, show_people=True) for by, ref in [("payment", "pi-sam"), ("run", "r-sam"), ("action", "a-1")]}
    assert json.loads(path.read_text()) == found, "write the new answer to the file and check the page"


@pytest.mark.asyncio
async def test_an_older_version_is_reached_past_a_page_of_newer_ones(monkeypatch):
    monkeypatch.setattr("actions.agent.work_lookup.PAGE", 3)
    put("old", "agent_execution_succeeded", 1, run="r-old", model_id="m", payload={"modelVersion": "old"})
    for n in range(2, 9):
        put(f"new-{n}", "agent_execution_succeeded", n, run=f"r-{n}", model_id="m", payload={"modelVersion": "new"})
    answer, pages = await find_work(T, "model", "m", show_people=True, version="old"), 1
    assert (answer["state"], answer["runs"]) == ("partial", []) and answer["next_before"]
    while answer["next_before"] and pages < 10:
        assert not answer["runs"]
        answer = await find_work(T, "model", "m", show_people=True, version="old", before=answer["next_before"])
        pages += 1
    assert (answer["state"], [r["run_id"] for r in answer["runs"]]) == ("found", ["r-old"])
    answer = await find_work(T, "model", "m", show_people=True, version="never")
    while answer["next_before"]:
        answer = await find_work(T, "model", "m", show_people=True, version="never", before=answer["next_before"])
    assert answer["state"] == "not_found"


@pytest.mark.asyncio
async def test_no_run_is_lost_when_more_than_a_page_happened_at_one_moment(monkeypatch):
    monkeypatch.setattr("actions.agent.work_lookup.PAGE", 3)
    put("late", "agent_execution_succeeded", 9, run="r-late")
    for n in range(8):
        put(f"tie-{n}", "agent_execution_succeeded", 5, run=f"r-{n}")
    put("early", "agent_execution_succeeded", 1, run="r-early")
    seen, before = [], None
    for _ in range(10):
        answer = await find_work(T, "agent", "bot", show_people=True, before=before)
        seen += [run["run_id"] for run in answer["runs"]]
        before = answer["next_before"]
        if not before:
            break
    assert seen[0] == "r-late" and seen[-1] == "r-early" and sorted(seen[1:-1]) == [f"r-{n}" for n in range(8)]


@pytest.mark.asyncio
async def test_a_moment_too_full_to_read_is_said_to_be(monkeypatch):
    monkeypatch.setattr("actions.agent.work_lookup.PAGE", 2)
    monkeypatch.setattr("actions.agent.work_lookup.MAX_PAGES", 2)
    for n in range(6):
        put(f"tie-{n}", "agent_execution_succeeded", 5, run=f"r-{n}")
    answer = await find_work(T, "agent", "bot", show_people=True)
    assert answer["state"] == "partial" and {"kind": "moment_not_read_whole", "count": 1} in answer["gaps"]
