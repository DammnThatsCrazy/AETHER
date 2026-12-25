"""The shopping run after everything that can change later, and read from every side that counts its money."""
from __future__ import annotations

import json

import pytest

from actions.agent.behavior_read_model import build_principal_agents, load_behavior_inputs, read_agent_behavior
from actions.agent.work_lookup import BY, find_work
from governance.consent.erasure_fence import record_erasure_markers
from governance.consent.erasure_planes import ErasureSubject, erase_silver_plane
from ingestion.ingestion import workers
from ingestion.silver import writer as silver_writer
from intelligence.risk360.agent_behavior_signals import evidence_events
from repositories.repos import DelegationRepository, reset_in_memory_stores
from shared.events.events import Event, Topic

from . import shopping_run as shop
from .test_one_shopping_run import one, paid

T = shop.T


@pytest.fixture(autouse=True)
def stores():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def answers():
    """Every read that a person or an agent page rests on."""
    found = {f"{by}:{ref}": await find_work(T, by, ref, show_people=True) for by, ref in (
        ("person", "sam"), ("person", "pat"), ("agent", "buyer"), ("model", "m-2"), ("task", "task-sam"))}
    return {**found, "behavior": (await read_agent_behavior(T, "buyer"))["sections"], "value": await paid()}


@pytest.mark.asyncio
async def test_a_replay_after_all_that_changed_later_gives_the_same_answers():
    """Handed over to Pat, the grant ended, a late payment report, a refund, and Sam erased: then all of it again."""
    await shop.grant("sam", ends_at="2026-12-10T10:30:00+00:00")
    await shop.grant("pat")
    first = shop.bought("sam", "40.00")
    handed_over = [shop.event("pat", "agent_execution_started", 40, run="run-sam-2", taskId="task-sam"),
                   shop.event("pat", "agent_transaction_settled", 41, run="run-sam-2", taskId="task-sam", actionId="buy-2",
                              objectType="order", objectId="order-late", amount="5.00", currency="USD")]
    late = shop.event("sam", "agent_transaction_settled", 45, actionId="buy-3", objectType="order", objectId="order-x",
                      amount="1.00", currency="USD")                                           # after the grant had ended
    history = [*first, *handed_over, late, shop.refund("sam", "10.00")]
    for one_event in history:
        await shop.deliver([one_event])
    before = await answers()
    by_run = {r["run_id"]: r for r in before["task:task-sam"]["runs"]}
    assert by_run["run-sam"]["person"]["ref"] == "sam" and by_run["run-sam-2"]["person"]["ref"] == "pat"    # each as it was then
    assert by_run["run-sam"]["states"]["authority"] == "not_in_force" and by_run["run-sam-2"]["states"]["authority"] == "applied"

    await shop.deliver(history[::-1] + history)
    assert await answers() == before

    await erase_silver_plane(ErasureSubject(T, "sam"))
    after = await answers()
    assert after["person:sam"]["runs"] == [] and [r["run_id"] for r in after["task:task-sam"]["runs"]] == ["run-sam-2"]
    assert after["person:pat"] == before["person:pat"] and [t["amount"] for t in after["value"]["totals"]] == ["5.00"]
    assert not any(f"\"{e['messageId']}\"" in json.dumps(after["behavior"], default=str) for e in history if e["context"]["beneficiaryActorId"] == "sam")


@pytest.mark.asyncio
async def test_what_is_delivered_again_after_the_erasure_stays_away():
    """Through the worker that production runs, for a person named only as the one the work was for."""
    await record_erasure_markers(T, user_id="sam", anonymous_id=None, submitted_at="2026-12-20T00:00:00Z")
    for who in ("sam", "pat"):
        await workers.silver_fact_projector(Event(topic=Topic.SDK_EVENTS_VALIDATED, tenant_id=T, source_service="ingestion.batch", payload={
            "event_id": f"late-{who}", "tenant_id": T, "event_type": "agent_task_completed", "session_id": "s", "user_id": None,
            "anonymous_id": "a", "properties": {"agentId": "buyer", "runId": f"run-{who}", "taskId": "t", "principalId": who},
            "timestamp": "2026-12-10T10:00:00Z", "received_at": "2026-12-10T10:00:01Z", "schema_version": "1.0.0", "source": "sdk"}))
    assert {row["run_id"] for row in silver_writer._local_tables["silver_agent_execution_facts"].values()} == {"run-pat"}


@pytest.mark.asyncio
async def test_behavior_value_risk_and_the_receipts_agree_on_every_payment():
    await shop.shop()
    await DelegationRepository().revoke("del-pat", T)                        # today, long after the purchase
    await shop.deliver([shop.event("sam", "agent_transaction_settled", 20, actionId="buy-9", objectType="order", objectId="order-9",
                                   amount="7.00", currency="EUR", delegationId="del-gone")])
    receipts = {f.event_id: (str(f.amount), f.currency) for f in (await load_behavior_inputs(T, "buyer")).facts
                if f.event_type == "agent_transaction_settled"}
    assert sorted(receipts.values()) == [("15.00", "USD"), ("40.00", "USD"), ("7.00", "EUR")]

    def payments(rows):
        return {row["event_id"]: (row["amount"], row["currency"]) for row in rows}

    sections = (await read_agent_behavior(T, "buyer"))["sections"]
    value = await paid()
    assert payments(value["actions"]) == payments(sections["value"]["data"]["actions"]) == receipts
    assert {(t["currency"], t["amount"]) for t in value["totals"]} == {("USD", "55.00"), ("EUR", "7.00")}
    checks = {c["event_id"]: c["status"] for c in sections["authority"]["data"]}
    assert set(receipts) <= set(checks) and [checks[e] for e, r in sorted(receipts.items()) if r[1] == "EUR"] == ["unknown"]
    outside = {event for event, status in checks.items() if status == "outside"}
    at_risk = {e for s in sections["risk"]["data"]["signals"] if "authority_boundary" in s["source"] for e in evidence_events(s)}
    assert at_risk == outside == set()
    effects = {e["evidence"]: (e["amount"], e["currency"]) for r in (await find_work(T, "agent", "buyer", show_people=True))["runs"]
               for e in r["effects"]}
    assert effects == receipts


@pytest.mark.asyncio
async def test_a_payment_outside_its_permission_is_one_finding_in_every_view():
    await DelegationRepository().grant("del-sam", T, "sam", "buyer", {"actions": ["*"], "max_amount": "30.00"},
                                       starts_at="2026-12-01T00:00:00+00:00")
    await shop.deliver(shop.bought("sam", "40.00"))
    sections = (await read_agent_behavior(T, "buyer"))["sections"]
    outside = {c["event_id"] for c in sections["authority"]["data"] if c["status"] == "outside"}
    at_risk = {e for s in sections["risk"]["data"]["signals"] if s["source"] == "agent_behavior.authority_boundary_exceeded"
               for e in evidence_events(s)}
    assert at_risk == outside and (await one("run", "run-sam"))["effects"][0]["evidence"] in outside


@pytest.mark.asyncio
async def test_a_reader_of_no_people_cannot_tell_a_hidden_person_from_none():
    """Whatever the question, only that people are withheld is said, in the same words for every run."""
    await shop.shop()
    refs = {"run": "run-sam", "task": "task-sam", "action": "buy-1", "event": "sam-0-10", "object": "order-sam",
            "payment": "pi-sam", "agent": "buyer", "model": "m-2"}
    assert set(refs) == set(BY) - {"person"}
    seen = []
    for by, ref in refs.items():
        hidden, shown = [await find_work(T, by, ref, show_people=people) for people in (False, True)]
        assert [r["evidence"] for r in hidden["runs"]] == [r["evidence"] for r in shown["runs"]], by
        seen += hidden["runs"]
    named = await one("run", "run-sam")
    [nobody] = (await find_work(T, "run", "run-nobody", show_people=False))["runs"]
    for run in [*seen, nobody]:
        assert run["person"] == run["on_behalf_of"] == {"ref": None, "state": "withheld"} and run["purpose"] is None
        assert not {"person_not_recorded", "several_people_named"} & set(run["gaps"])
    assert named["person"]["ref"] == "sam"
    with pytest.raises(PermissionError):
        await find_work(T, "person", "sam", show_people=False)


@pytest.mark.asyncio
async def test_the_same_caller_gets_the_same_evidence_from_the_lookup_and_the_page():
    await shop.shop()
    page = await build_principal_agents(T, "sam")
    lookup = await find_work(T, "person", "sam", show_people=True)
    assert {a["agent_ref"] for a in page["agents"]} == {r["agent_ref"] for r in lookup["runs"]}
    assert "pat" not in json.dumps([page["agents"], lookup], default=str)
