"""A saved what-if keeps the question, not the answer, and nobody's ID."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from governance.consent import erasure_planes as planes
from intelligence.agent_choice import ghost_routes, world_recipes, world_routes

from ..agent.test_behavior_attribution import BOT
from .test_choice360_ghosts import chose, ran, saw
from .test_choice360_provider import _on, act_as, client, facts, hide_people, tracked  # noqa: F401 - fixtures
from .test_choice360_worlds import refused

RECIPES = "/v1/choice360/worlds/recipes"
ASK = {"change": "rule", "rule": "preferred"}
KEPT_OUT = [*saw("a", "b"), refused("no-b", "b"), chose("a"), ran("a")]
WRITER = ["read", "write", "agent:manage"]


def run(work):
    return asyncio.run(work)


@pytest.fixture
def app(client, monkeypatch):
    from actions.agent.behavior_read_model import TenantFacts

    client.app.include_router(world_routes.router)
    client.found = list(KEPT_OUT)
    client.asked = []

    async def load(tenant_id, start=None, end=None):
        client.asked.append((start, end))
        if tenant_id != "t-1" or not client.found:
            return TenantFacts([], start, end, False)
        return TenantFacts(client.found, start or "2026-12-01T00:00:00Z", end or "2026-12-31T00:00:00Z", False)

    monkeypatch.setattr(ghost_routes, "load_tenant_facts", load)
    act_as(client, tenant_id="t-1", permissions=WRITER)
    return client


def save(app, **changes):
    answer = app.post(RECIPES, json={**ASK, **changes})
    assert answer.status_code == 201, answer.text
    return answer.json()["recipe_ref"]


def code(response):
    return response.status_code, response.json()["detail"]["code"]


def test_it_keeps_the_question_and_works_the_answer_out_again(app):
    ref = save(app, agent=BOT)
    stored = json.dumps(run(world_recipes.WorldRecipeRepository().find_by_id(ref)))
    assert not any(word in stored for word in ("contestable", "opened", "decision_ref", "counts", "user"))
    seen = app.get(f"{RECIPES}/{ref}").json()
    assert (seen["evidence_changed"], seen["counts"]["contestable"], seen["opened"]) == (False, 1, [{"option": "b", "decisions": 1}])
    assert (seen["asked"]["rule"], seen["asked"]["agent"]) == ("preferred", BOT)
    assert app.asked[-1] == ("2026-12-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00")         # the period it was saved with


def test_it_says_when_the_evidence_is_not_the_same_any_more(app):
    ref = save(app)
    app.found.append(ran("a", minute=9))
    assert app.get(f"{RECIPES}/{ref}").json()["evidence_changed"] is True
    app.found.clear()
    gone = app.get(f"{RECIPES}/{ref}").json()
    assert (gone["evidence_changed"], gone["state"]) == (True, "not_observed")


def test_an_amount_is_kept_as_it_was_written(app):
    ref = save(app, change="limit", rule=None, amount="12.50", currency="USD")
    assert app.get(f"{RECIPES}/{ref}").json()["asked"]["amount"] == "12.50"


def test_the_newest_is_listed_first_and_can_be_deleted(app):
    first, second = save(app), save(app, version="1")
    listed = app.get(RECIPES).json()
    assert ([r["recipe_ref"] for r in listed["recipes"]], listed["room"]) == ([second, first], world_recipes.MAX_RECIPES - 2)
    assert (app.delete(f"{RECIPES}/{first}").json(), code(app.get(f"{RECIPES}/{first}"))) == ({"deleted": True}, (404, "not_found"))


def test_nothing_to_replay_a_half_question_and_a_full_shelf_are_refused(app, monkeypatch):
    assert code(app.post(RECIPES, json={"change": "rule"})) == (422, "change_incomplete")
    assert app.post(RECIPES, json={**ASK, "note": "for Sam"}).status_code == 422
    monkeypatch.setattr(world_recipes, "MAX_RECIPES", 1)
    save(app)
    assert code(app.post(RECIPES, json=ASK)) == (409, "too_many_recipes")
    app.found.clear()
    monkeypatch.setattr(world_recipes, "MAX_RECIPES", 9)
    assert code(app.post(RECIPES, json=ASK)) == (409, "nothing_to_replay")


def test_saving_and_deleting_need_write_and_another_workspace_sees_none(app):
    ref = save(app)
    act_as(app, tenant_id="t-1", permissions=["read", "agent:manage"])
    assert (app.post(RECIPES, json=ASK).status_code, app.delete(f"{RECIPES}/{ref}").status_code) == (403, 403)
    assert app.get(f"{RECIPES}/{ref}").status_code == 200
    act_as(app, tenant_id="t-2", permissions=WRITER)
    assert app.get(RECIPES).json()["recipes"] == []
    assert (code(app.get(f"{RECIPES}/{ref}")), code(app.delete(f"{RECIPES}/{ref}"))) == ((404, "not_found"), (404, "not_found"))


def erase(*refs, tenant="t-1"):
    subject = planes.ErasureSubject(tenant, refs[0], entity_ids=frozenset(refs[1:]))
    return run(planes.erase_agent_world_recipe_plane(subject))["agent_world_recipes"]


def hold(monkeypatch, *subjects):
    from shared.storage.lifecycle import StorageLifecycle

    async def active_hold(self, tenant_id, resource_type, subject_ref=None):
        return {"hold_id": "h-1", "reason": "case"} if resource_type == world_recipes.TABLE and subject_ref in subjects else None

    monkeypatch.setattr(StorageLifecycle, "active_hold", active_hold)


def test_an_erasure_deletes_what_names_the_person(app):
    app.found += [*saw("a", "b", run="r-2", agent="sam-bot"), chose("a", run="r-2", agent="sam-bot")]
    named, by_agent, other = save(app, change="option", rule=None, option="sam"), save(app, agent="sam-bot"), save(app)
    receipt = erase("sam", "sam-bot")
    assert (receipt.records_impacted, receipt.status) == (2, "completed")
    assert [r["recipe_ref"] for r in app.get(RECIPES).json()["recipes"]] == [other]
    assert erase("sam", tenant="t-2").records_impacted == 0 and named != by_agent


def test_a_legal_hold_keeps_it(app, monkeypatch):
    ref = save(app, change="option", rule=None, option="sam")
    hold(monkeypatch, "sam")
    assert erase("sam").status == "skipped_legal_hold"
    assert code(app.delete(f"{RECIPES}/{ref}")) == (409, "legal_hold")
    assert app.get(f"{RECIPES}/{ref}").status_code == 200


def test_an_erasure_does_not_delete_what_is_held_for_somebody_else(app, monkeypatch):
    app.found += [*saw("a", "b", run="r-2", agent="sam-bot"), chose("a", run="r-2", agent="sam-bot")]
    ref = save(app, change="option", rule=None, option="sam", agent="sam-bot")
    hold(monkeypatch, "sam")
    assert erase("sam-bot").status == "skipped_legal_hold"
    assert app.get(f"{RECIPES}/{ref}").status_code == 200


async def test_the_list_says_whether_this_account_may_change_it(app: TestClient) -> None:
    assert app.get(RECIPES).json()["can_change"] is True
    act_as(app, tenant_id="t-1", permissions=["read", "agent:manage"])
    assert app.get(RECIPES).json()["can_change"] is False
