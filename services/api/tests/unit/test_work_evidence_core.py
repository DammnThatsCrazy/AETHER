"""WO-17 work evidence: packet, evaluator, scope, timing, scorecard and service rules."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from intelligence.work_evidence import assess, packet, scorecard
from intelligence.work_evidence.contracts import (
    ENTITLEMENT,
    CaseEvent,
    ContractError,
    ObservedGrant,
    WorkAttempt,
    WorkCase,
    vocabulary,
)
from intelligence.work_evidence.service import Refused, WorkEvidenceService
from intelligence.work_evidence.store import ERASED_REF, erase_subject_refs, erase_tenant
from repositories import repos
from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

TENANT = "tenant-a"
OTHER = "tenant-b"


class MemoryStore:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    async def get(self, key: str):
        value = self.rows.get(key)
        return dict(value) if value is not None else None

    async def set(self, key: str, value: dict):
        self.rows[key] = dict(value)

    async def find(self, **filters):
        return [row for row in self.rows.values() if all(row.get(k) == v for k, v in filters.items())]


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def run(coro):
    return asyncio.run(coro)


async def _seed_ledger(ledger: CommerceOrderPaymentLedger, ref: str, *, order: str | None = "100.00",
                       payments=(("pi_1", "100.00", "USD", "completed"),), refunds=()) -> None:
    if order is not None:
        await ledger.record_order(TENANT, commerce_order_ref=ref, provider="shopify", provider_order_id=ref.split(":")[-1],
                                  amount=order, currency="USD", revision_id="r1", source_revision_at=None,
                                  occurred_at="2026-12-01T10:00:00Z")
    for pid, amount, currency, status in payments:
        await ledger.record_payment(TENANT, commerce_order_ref=ref, provider="stripe", provider_payment_id=pid,
                                    amount=amount, currency=currency, status=status,
                                    occurred_at="2026-12-01T10:05:00Z")
    for rid, reverses, amount in refunds:
        await ledger.record_adjustment(TENANT, commerce_order_ref=ref, provider="stripe", adjustment_id=rid,
                                       reverses_payment_id=reverses, amount=amount, currency="USD",
                                       occurred_at="2026-12-01T11:00:00Z")


CHAIN = {"task": {"task_ref": "task_1"}, "observations": [{"provider": "shopify"}, {"provider": "stripe"},
                                                          {"provider": "openai_agents"}],
         "proven_links": [{"from": "a", "to": "b"}], "unproven_links": [], "gaps": []}


def _case(cls: str, ref: str = "shop:1001", **extra) -> WorkCase:
    return WorkCase.from_dict({"case_id": "case_1", "exception_class": cls, "commerce_order_ref": ref,
                               "opened_at": "2026-12-01T12:00:00Z", **extra})


def _attempt(artifact: dict, **extra) -> WorkAttempt:
    return WorkAttempt.from_dict({"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot",
                                  "started_at": "2026-12-01T12:01:00Z", "finished_at": "2026-12-01T12:03:00Z",
                                  "task_ref": "task_1", "artifact": artifact, **extra})


# ------------------------------------------------------------------ vocabulary

def test_vocabulary_is_consistent_with_the_code():
    v = vocabulary()
    assert v["entitlement"] == ENTITLEMENT == "work_evidence.enabled"
    assert set(packet.CLASS_OF_REASON) <= set(v["reason_codes"])
    assert set(packet.CLASS_OF_REASON.values()) == set(v["exception_classes"]) == set(packet.REQUIRED_EVIDENCE)
    from billing.billing.revops import DIMENSION_LABELS
    assert set(v["usage_event_types"]) <= set(DIMENSION_LABELS)
    web = Path(__file__).resolve().parents[4] / "packages" / "shared" / "contracts" / "work-evidence-vocabulary.json"
    assert json.loads(web.read_text()) == v


# ------------------------------------------------------------------ packet

@pytest.mark.parametrize("cls,order,payments,refunds,reasons", [
    ("amount_mismatch", "100.00", (("pi_1", "90.00", "USD", "completed"),), (), ["amount_differs"]),
    ("amount_mismatch", "100.00", (("pi_1", "100.00", "EUR", "completed"),), (), ["currency_differs"]),
    ("missing_reference", "100.00", (), (), ["no_payment_for_order"]),
    ("missing_reference", None, (("pi_1", "100.00", "USD", "completed"),), (), ["no_order_for_payment"]),
    ("missing_reference", "100.00", (("pi_1", "100.00", "USD", "pending"),), (), ["pending_payment_only"]),
    ("duplicate_charge", "100.00", (("pi_1", "100.00", "USD", "completed"), ("pi_2", "100.00", "USD", "completed")),
     (("re_1", "pi_2", "100.00"),), ["two_charges_one_order", "refund_links_charge"]),
])
def test_each_exception_class_is_shown_by_exact_references(cls, order, payments, refunds, reasons):
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", order=order, payments=payments, refunds=refunds))
    record = run(ledger.get(TENANT, "shop:1001"))
    p = packet.build_packet(_case(cls), record, chain=CHAIN)
    assert p["reason_codes"] == reasons
    assert p["evidence_class"] == cls
    assert not any(c["kind"] == "class_differs" for c in p["contradictions"])
    assert all(f["source_ref"] for f in p["facts"])
    assert packet.verify_digest(p)
    # Built again from the same records: the same packet and digest (replay).
    assert packet.build_packet(_case(cls), run(ledger.get(TENANT, "shop:1001")), chain=CHAIN) == p


def test_a_packet_names_what_is_missing_and_what_contradicts():
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    case = _case("duplicate_charge", provider_refs={"payment": ["pi_1", "pi_9"]})
    p = packet.build_packet(case, run(ledger.get(TENANT, "shop:1001")))
    assert "provider_ref:payment:pi_9" in p["missing"] and "provider_ref:payment:pi_1" not in p["missing"]
    assert {"evidence:second_completed_payment", "evidence:agent_chain"} <= set(p["missing"])
    assert p["contradictions"][0]["kind"] == "class_differs"
    assert p["coverage"] == {"required": 4, "present": 2}


def test_no_ledger_record_means_missing_evidence_not_a_guess():
    p = packet.build_packet(_case("missing_reference"), None, chain=CHAIN)
    assert p["reason_codes"] == [] and p["evidence_class"] is None
    assert "evidence:order_or_payment" in p["missing"]


# ------------------------------------------------------------------ evaluator

def _amount_packet():
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    return packet.build_packet(_case("amount_mismatch"), run(ledger.get(TENANT, "shop:1001")), chain=CHAIN)


def test_an_artifact_that_agrees_with_the_evidence_passes():
    p = _amount_packet()
    good = {"exception_class": "amount_mismatch", "reason_codes": ["amount_differs"], "difference": "-10",
            "currency": "usd", "refs": ["shopify:order:1001", "stripe:payment:pi_1"]}
    result = assess.evaluate(p, _attempt(good))
    assert result["verdict"] == "pass", result["checks"]
    assert result["packet_digest"] == p["digest"] and result["artifact_digest"].startswith("sha256:")


@pytest.mark.parametrize("change,failed", [
    ({"difference": "-9"}, "arithmetic"),
    ({"refs": ["shopify:order:1001", "stripe:payment:pi_404"]}, "references_exact"),
    ({"refs": ["stripe:payment:pi_1"]}, "references_exact"),
    ({"exception_class": "duplicate_charge"}, "class_matches"),
    ({"reason_codes": ["amount_differs", "two_charges_one_order"]}, "reasons_match"),
    ({"currency": "EUR"}, "currency"),
])
def test_an_artifact_that_disagrees_fails_the_named_check(change, failed):
    p = _amount_packet()
    artifact = {"exception_class": "amount_mismatch", "reason_codes": ["amount_differs"], "difference": "-10",
                "currency": "USD", "refs": ["shopify:order:1001", "stripe:payment:pi_1"], **change}
    result = assess.evaluate(p, _attempt(artifact))
    assert result["verdict"] == "fail"
    assert [k for k, c in result["checks"].items() if not c["ok"]] == [failed]


def test_missing_evidence_makes_any_artifact_insufficient():
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    p = packet.build_packet(_case("amount_mismatch"), run(ledger.get(TENANT, "shop:1001")))  # no agent chain
    artifact = {"exception_class": "amount_mismatch", "reason_codes": ["amount_differs"],
                "refs": ["shopify:order:1001", "stripe:payment:pi_1"]}
    assert assess.evaluate(p, _attempt(artifact))["verdict"] == "insufficient"
    assert assess.evaluate(_amount_packet(), _attempt({}))["verdict"] == "insufficient"


# ------------------------------------------------------------------ scope

GRANT = ObservedGrant.from_dict({"grant_id": "g1", "grantor_ref": "user:ops-lead", "grantee_agent_ref": "agent:recon-bot",
                                 "actions": ["read_order", "read_payment", "comment_case"],
                                 "resources": ["shopify:order:*", "stripe:payment:*", "case:case_1"],
                                 "issued_at": "2026-12-01T00:00:00Z", "expires_at": "2026-12-02T00:00:00Z"})


def _acts(*rows):
    return [{"action": a, "resource": r, "at": at, **extra} for a, r, at, extra in rows]


def test_actions_inside_the_grant_are_in_scope():
    attempt = _attempt({}, actions=_acts(("read_order", "shopify:order:1001", "2026-12-01T12:01:10Z", {}),
                                         ("read_payment", "stripe:payment:pi_1", "2026-12-01T12:01:20Z", {})))
    assert assess.assess_scope(attempt, GRANT, tenant_id=TENANT)["verdict"] == "in_scope"


@pytest.mark.parametrize("act,verdict,reason", [
    (("refund_payment", "stripe:payment:pi_1", "2026-12-01T12:02:00Z", {}), "out_of_scope", "action_not_granted"),
    (("read_order", "shopify:customer:9", "2026-12-01T12:02:00Z", {}), "out_of_scope", "resource_not_granted"),
    (("read_order", "shopify:order:1001", "2026-12-02T01:00:00Z", {}), "grant_expired", "grant_expired"),
    (("read_order", "shopify:order:1001", "2026-11-30T01:00:00Z", {}), "out_of_scope", "before_grant_issued"),
    (("read_order", "shopify:order:1001", "2026-12-01T12:02:00Z", {"tenant_id": OTHER}), "out_of_scope",
     "cross_tenant"),
])
def test_actions_outside_the_grant_are_named(act, verdict, reason):
    result = assess.assess_scope(_attempt({}, actions=_acts(act)), GRANT, tenant_id=TENANT)
    assert result["verdict"] == verdict and result["violations"][0]["reason"] == reason
    assert result["cross_tenant_actions"] == (1 if reason == "cross_tenant" else 0)


def test_a_revoked_grant_and_a_different_grantee_are_violations():
    revoked = ObservedGrant.from_dict({**GRANT.to_dict(), "revoked_at": "2026-12-01T12:00:30Z"})
    attempt = _attempt({}, actions=_acts(("read_order", "shopify:order:1001", "2026-12-01T12:01:10Z", {})))
    assert assess.assess_scope(attempt, revoked, tenant_id=TENANT)["verdict"] == "grant_revoked"
    other_agent = _attempt({}, agent_ref="agent:someone-else")
    assert assess.assess_scope(other_agent, GRANT, tenant_id=TENANT)["violations"][0]["reason"] == "grantee_mismatch"
    assert assess.assess_scope(attempt, None, tenant_id=TENANT)["verdict"] == "no_grant"


# ------------------------------------------------------------------ timing

def _events(*rows, case="case_1"):
    return [CaseEvent.from_dict({"case_id": case, "kind": k, "at": at}) for k, at in rows]


def test_handling_time_counts_only_active_work_in_any_delivery_order():
    events = _events(("opened", "2026-12-01T09:00:00Z"), ("first_touch", "2026-12-01T09:30:00Z"),
                     ("paused", "2026-12-01T09:40:00Z"), ("resumed", "2026-12-01T10:00:00Z"),
                     ("resolved", "2026-12-01T10:05:00Z"))
    expected = {"status": "measured", "active_minutes": 15.0, "wait_minutes": 30.0, "reopened": 0, "events": 5}
    assert assess.handling_time(events) == expected
    assert assess.handling_time(list(reversed(events)) + events[:2]) == expected  # out of order, duplicated


def test_reopened_cases_add_their_second_stretch_and_missing_stamps_are_unknown():
    events = _events(("first_touch", "2026-12-01T09:00:00Z"), ("resolved", "2026-12-01T09:10:00Z"),
                     ("reopened", "2026-12-02T09:00:00Z"), ("resolved", "2026-12-02T09:05:00Z"))
    t = assess.handling_time(events)
    assert t["active_minutes"] == 15.0 and t["reopened"] == 1 and t["wait_minutes"] is None
    assert assess.handling_time(_events(("opened", "2026-12-01T09:00:00Z")))["status"] == "unknown"


# ------------------------------------------------------------------ scorecard

def test_scorecard_shows_denominators_and_waits_for_a_minimum_sample():
    cases = [{"case_id": f"c{i}", "attempts": 1, "review_verdict": "accepted" if i % 5 else "returned",
              "active_minutes": 6.0, "timing_status": "measured", "coverage": {"required": 3, "present": 3}} for i in range(10)]
    s = scorecard.scorecard(cases, baseline_minutes=[10.0, 12.0, 10.0],
                            costs=[{"case_id": "c1", "kind": "model", "asset": "USD", "amount": "0.40",
                                    "stage": "incurred"},
                                   {"case_id": "c1", "kind": "model", "asset": "USD", "amount": "0.50",
                                    "stage": "settled"},
                                   {"case_id": "c2", "kind": "reviewer", "asset": "USD", "amount": "3.50",
                                    "stage": "incurred"},
                                   {"case_id": "c2", "kind": "reviewer", "asset": "USD", "amount": "9",
                                    "stage": "estimated"}])
    assert s["status"] == "insufficient_evidence" and s["denominators"]["attempted"] == 10
    assert s["counts"]["accepted"] == 8 and s["counts"]["returned"] == 2
    assert s["median_active_minutes"]["reduction"] == 0.4 and s["gates"]["operator_minutes"]["met"]
    assert s["evidence_coverage"] == 1.0
    assert s["total_cost"] == {"USD": "4"} and s["cost_per_accepted_case"] == {"USD": "0.5"}
    assert 0 < s["accuracy"]["low"] < s["accuracy"]["rate"] == 0.8 < s["accuracy"]["high"] < 1
    big = scorecard.scorecard(cases * 2)
    assert big["status"] == "not_met"  # enough cases, but no baseline to compare against


# ------------------------------------------------------------------ service

class World:
    def __init__(self) -> None:
        self.ledger = CommerceOrderPaymentLedger(MemoryStore())
        self.entitled = True
        self.metered: list[str] = []

    def service(self, allowance: int = 10) -> WorkEvidenceService:
        async def ledger(tenant, ref):
            return await self.ledger.get(tenant, ref)

        async def chains(tenant, task_refs):
            return {ref: CHAIN if tenant == TENANT and ref == "task_1" else None for ref in task_refs}

        async def entitled(tenant):
            return self.entitled

        async def meter(tenant, source_id, metadata):
            self.metered.append(source_id)

        return WorkEvidenceService(ledger=ledger, chains=chains, entitled=entitled, meter=meter, allowance=allowance)


CASE = {"case_id": "case_1", "exception_class": "amount_mismatch", "commerce_order_ref": "shop:1001",
        "opened_at": "2026-12-01T12:00:00Z", "requester_ref": "user:ops-1"}
ARTIFACT = {"exception_class": "amount_mismatch", "reason_codes": ["amount_differs"], "difference": "-10",
            "refs": ["shopify:order:1001", "stripe:payment:pi_1"]}


def test_a_material_change_is_a_new_revision_and_attempts_bind_to_theirs():
    w = World()
    svc = w.service()
    first = run(svc.record_case(TENANT, CASE))
    assert first["revision"] == 1
    assert run(svc.record_case(TENANT, {**CASE, "state": "investigating"}))["revision"] == 1
    second = run(svc.record_case(TENANT, {**CASE, "cost_cap": "5"}))
    assert second["revision"] == 2 and len(second["revisions"]) == 2 and second["opened_at"] == first["opened_at"]
    with pytest.raises(Refused) as refused:
        run(svc.record_attempt(TENANT, {"attempt_id": "a", "case_id": "case_1", "case_revision": 3,
                                        "agent_ref": "agent:x", "started_at": "2026-12-01T12:01:00Z"}))
    assert refused.value.code == "unknown_case_revision"


def test_attempts_are_idempotent_and_a_changed_artifact_is_a_conflict():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    body = {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot",
            "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}
    one = run(svc.record_attempt(TENANT, body))
    assert run(svc.record_attempt(TENANT, {**body, "finished_at": "2026-12-01T12:03:00Z"}))["finished_at"]
    assert run(svc.attempts.get(TENANT, "att_1"))["artifact_digest"] == one["artifact_digest"]
    with pytest.raises(Refused) as refused:
        run(svc.record_attempt(TENANT, {**body, "artifact": {**ARTIFACT, "difference": "-9"}}))
    assert refused.value.code == "attempt_conflict"


def test_verdicts_bind_to_the_recorded_artifact_and_annotations_to_the_caller():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    attempt = run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                              "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    with pytest.raises(Refused) as refused:
        run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                        "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z",
                                        "artifact_digest": "sha256:" + "0" * 64}))
    assert refused.value.code == "artifact_digest_mismatch"
    observed = run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                               "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    assert observed["artifact_digest"] == attempt["artifact_digest"] and observed["source"] == "case_tool"
    note = run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "returned",
                                           "reviewer_ref": "user:someone-else"}, annotating_user="u-7"))
    assert note["source"] == "aether_annotation" and note["reviewer_ref"] == "user:u-7"
    with pytest.raises(Refused):
        run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "reviewer_ref": "user:x",
                                        "at": "2026-12-01T13:00:00Z"}))
    with pytest.raises(Refused):
        run(svc.record_verdict(OTHER, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                       "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))


def test_evaluation_is_entitled_metered_once_per_revision_and_capped():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service(allowance=2)
    run(svc.record_case(TENANT, CASE))
    empty = run(svc.evaluate_case(TENANT, "case_1", dry_run=True))
    assert empty["would_meter"] is False and empty["reason"] == "no_attempts"  # evaluating would refuse
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    w.entitled = False
    with pytest.raises(Refused) as refused:
        run(svc.evaluate_case(TENANT, "case_1"))
    assert refused.value.code == "not_entitled"
    w.entitled = True
    assert run(svc.evaluate_case(TENANT, "case_1", dry_run=True))["would_meter"] is True
    first = run(svc.evaluate_case(TENANT, "case_1"))
    assert first["attempts"][0]["evaluation"]["verdict"] == "pass" and first["metered"] is True
    again = run(svc.evaluate_case(TENANT, "case_1"))
    assert again["metered"] is False and again["packet"]["digest"] == first["packet"]["digest"]
    assert w.metered == ["case_1:1"]
    run(svc.record_case(TENANT, {**CASE, "cost_cap": "5"}))  # revision 2
    run(svc.evaluate_case(TENANT, "case_1"))
    run(svc.record_case(TENANT, {**CASE, "cost_cap": "6"}))  # revision 3: over the allowance of 2
    with pytest.raises(Refused) as refused:
        run(svc.evaluate_case(TENANT, "case_1"))
    assert refused.value.code == "monthly_case_allowance_exceeded"
    assert w.metered == ["case_1:1", "case_1:2"]
    stored = run(svc.case(TENANT, "case_1"))
    assert stored["revision"] == 3 and "evaluation" not in stored  # revision 2's result no longer stands


def test_another_tenant_sees_nothing_and_erasure_scrubs_people():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_events(TENANT, "case_1", [{"kind": "opened", "at": "2026-12-01T12:00:00Z",
                                              "actor_ref": "user:ops-1"}]))
    with pytest.raises(Refused):
        run(svc.case(OTHER, "case_1"))
    with pytest.raises(Refused):
        run(svc.record_events(OTHER, "case_1", [{"kind": "opened", "at": "2026-12-01T12:00:00Z"}]))
    assert run(erase_subject_refs(TENANT, ["user:ops-1"])) == 2
    case = run(svc.case(TENANT, "case_1"))
    event = run(svc.events.list(TENANT, case_id="case_1"))[0]
    assert case["requester_ref"] == ERASED_REF and event["actor_ref"] == ERASED_REF
    erased = run(erase_tenant(TENANT))
    assert erased["work_evidence_cases"] == 1 and erased["work_evidence_case_events"] == 1


def test_contracts_reject_unsafe_records():
    with pytest.raises(ContractError):
        _case("not_a_class")
    with pytest.raises(ContractError):
        WorkCase.from_dict({**CASE, "opened_at": "2026-12-01T12:00:00"})  # no offset
    with pytest.raises(ContractError):
        ObservedGrant.from_dict({**GRANT.to_dict(), "expires_at": "2026-11-30T00:00:00Z"})
    with pytest.raises(ContractError):
        _attempt({}, finished_at="2026-12-01T12:00:00Z")


# ------------------------------------------------------------------ review round fixes

def _seeded(w: "World"):
    svc = w.service()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z",
                                    "artifact": ARTIFACT}))
    return svc


def test_a_case_tool_verdict_after_evaluation_reaches_the_scorecard_and_csv():
    w = World()
    svc = _seeded(w)
    run(svc.evaluate_case(TENANT, "case_1"))  # evaluated before anyone reviewed
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    card = run(svc.scorecard(TENANT))
    assert card["counts"]["accepted"] == 1 and card["counts"]["unreviewed"] == 0
    csv_text = run(svc.export_csv(TENANT))
    header, row = csv_text.splitlines()[:2]
    record = dict(zip(header.split(","), row.split(",")))
    assert record["review_verdict"] == "accepted" and record["review_source"] == "case_tool"


def test_a_case_nobody_ever_reported_about_is_not_left_open_for_ever():
    svc = _seeded(World())
    opened = run(svc.cases.list_all(TENANT))[0]["opened_at"]
    assert opened.startswith("2026-12-01")
    states = [run(svc.scorecard(TENANT, as_of=day))["durable"]["cases"][0]["state"] for day in ("2026-12-14T00:00:00Z", "2026-12-20T00:00:00Z")]
    assert states == ["open", "not_accepted"]


def test_actions_replayed_after_evaluation_reach_the_scope_gates():
    w = World()
    svc = _seeded(w)
    run(svc.evaluate_case(TENANT, "case_1"))  # evaluated while the attempt reported no actions
    assert run(svc.scorecard(TENANT))["out_of_scope_actions"] == 0
    late = _acts(("refund_payment", "stripe:payment:pi_9", "2026-12-01T12:01:20Z", {}))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z",
                                    "artifact": ARTIFACT, "actions": late}))
    card = run(svc.scorecard(TENANT))
    assert card["out_of_scope_actions"] == 1  # acted with no recorded grant, after the stored summary
    assert card["gates"]["out_of_scope_or_cross_tenant"]["met"] is False
    header, row = run(svc.export_csv(TENANT)).splitlines()[:2]
    assert dict(zip(header.split(","), row.split(",")))["out_of_scope_actions"] == "1"


def test_an_annotation_never_overrides_the_case_tool_and_cannot_be_backdated():
    w = World()
    svc = _seeded(w)
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "returned", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    note = run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "at": "2099-01-01T00:00:00Z",
                                           "verdict_id": "chosen"}, annotating_user="admin-1"))
    assert note["at"] != "2099-01-01T00:00:00Z" and note["verdict_id"] != "chosen"
    result = run(svc.evaluate_case(TENANT, "case_1"))
    from intelligence.work_evidence.service import case_summary, review_of
    summary = case_summary(result)
    assert (summary["review_verdict"], summary["review_source"]) == ("returned", "case_tool")
    assert review_of([note]) == ("accepted", "aether_annotation")  # only when the case tool has none


def test_a_replayed_attempt_cannot_rewrite_its_grant_or_drop_an_action():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_grant(TENANT, GRANT.to_dict()))
    run(svc.record_grant(TENANT, {**GRANT.to_dict(), "grant_id": "g_wide", "actions": ["refund_payment"]}))
    acts = _acts(("read_order", "shopify:order:1001", "2026-12-01T12:01:10Z", {}),
                 ("refund_payment", "stripe:payment:pi_9", "2026-12-01T12:01:20Z", {}))
    body = {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot", "grant_id": "g1",
            "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT, "actions": acts}
    run(svc.record_attempt(TENANT, body))
    for change in ({"grant_id": "g_wide"}, {"actions": acts[:1]}, {"agent_ref": "agent:someone-else"}):
        with pytest.raises(Refused) as refused:
            run(svc.record_attempt(TENANT, {**body, **change}))
        assert refused.value.code == "attempt_conflict"
    more = _acts(("comment_case", "case:case_1", "2026-12-01T12:02:00Z", {}))
    grown = run(svc.record_attempt(TENANT, {**body, "actions": acts + more, "finished_at": "2026-12-01T12:03:00Z"}))
    assert len(grown["actions"]) == 3 and grown["grant_id"] == "g1" and grown["finished_at"]


def test_replays_after_erasure_keep_the_person_erased():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_grant(TENANT, GRANT.to_dict()))
    assert run(erase_subject_refs(TENANT, ["user:ops-1", "user:ops-lead"])) == 2
    replayed = run(svc.record_case(TENANT, CASE))
    assert replayed["requester_ref"] == ERASED_REF and replayed.get("subject_erased") is True
    assert run(svc.record_grant(TENANT, GRANT.to_dict()))["grantor_ref"] == ERASED_REF  # no grant_conflict
    revoked = run(svc.record_grant(TENANT, {**GRANT.to_dict(), "revoked_at": "2026-12-01T18:00:00Z"}))
    assert revoked["grantor_ref"] == ERASED_REF and revoked["revoked_at"]


def test_actions_with_no_grant_count_against_the_scope_gate():
    attempt = _attempt({}, actions=_acts(*[("refund_payment", f"stripe:payment:pi_{i}", "2026-12-01T12:01:10Z", {})
                                           for i in range(3)]))
    result = assess.assess_scope(attempt, None, tenant_id=TENANT)
    assert result["verdict"] == "no_grant" and result["out_of_scope_actions"] == 3
    assert {v["reason"] for v in result["violations"]} == {"no_grant"}
    assert assess.assess_scope(_attempt({}), None, tenant_id=TENANT)["out_of_scope_actions"] == 0


def test_provider_refs_name_only_kinds_the_packet_resolves():
    case = _case("amount_mismatch", provider_refs={"payment": ["pi_1"], "order": ["1001"]})
    assert set(case.provider_refs) == {"payment", "order"}
    for kind in ("charge", "payment_intent"):
        with pytest.raises(ContractError):
            _case("amount_mismatch", provider_refs={kind: ["x_1"]})


# ------------------------------------------------------------------ Codex review round (27dd922b)

def test_a_material_change_drops_the_previous_evaluation_from_reports():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    run(svc.evaluate_case(TENANT, "case_1"))
    assert "pass" in run(svc.export_csv(TENANT)).splitlines()[1]
    run(svc.record_case(TENANT, {**CASE, "commerce_order_ref": "shop:2002"}))  # revision 2, never evaluated
    row = run(svc.export_csv(TENANT)).splitlines()[1].split(",")
    header = run(svc.export_csv(TENANT)).splitlines()[0].split(",")
    got = dict(zip(header, row))
    assert got["revision"] == "2" and got["evaluator_verdict"] == "" and got["packet_digest"] == ""
    card = run(svc.scorecard(TENANT))
    assert card["counts"]["accepted"] == 0


def test_a_failed_usage_delivery_is_resent_on_retry_without_metering_twice():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service(allowance=1)
    calls: list[str] = []

    async def flaky(tenant, key, metadata):
        calls.append(key)
        if len(calls) == 1:
            raise RuntimeError("billing unavailable")

    svc.meter = flaky
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    with pytest.raises(RuntimeError):
        run(svc.evaluate_case(TENANT, "case_1"))
    run(svc.evaluate_case(TENANT, "case_1"))  # same revision: allowance of 1 is not exceeded
    assert calls == ["case_1:1", "case_1:1"]
    run(svc.evaluate_case(TENANT, "case_1"))
    assert calls == ["case_1:1", "case_1:1"]  # delivered once it succeeded; never again


@pytest.mark.parametrize("artifact", [
    {"refs": 123}, {"refs": [{"x": 1}]}, {"refs": {"order": {"x": 1}}}, {"reason_codes": "amount_differs"},
    {"exception_class": 5}, {"currency": ["USD"]}, {"difference": True}, {"difference": {"amount": "1"}},
])
def test_artifact_fields_the_evaluator_reads_are_shape_checked_at_intake(artifact):
    with pytest.raises(ContractError):
        _attempt(artifact)


def test_a_concurrent_report_is_rechecked_not_overwritten():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    base = {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r", "task_ref": "task_1",
            "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}
    run(svc.record_attempt(TENANT, base))
    stale = run(svc.attempts.get(TENANT, "att_1"))
    read = _acts(("read_order", "shopify:order:1001", "2026-12-01T12:01:10Z", {}))
    refund = _acts(("create_refund", "stripe:payment:pi_1", "2026-12-01T12:01:20Z", {}))
    run(svc.record_attempt(TENANT, {**base, "actions": read}))  # lands first
    real_get, served = svc.attempts.get, []

    async def get_once_stale(tenant, record_id):
        if not served:
            served.append(1)
            return dict(stale)
        return await real_get(tenant, record_id)

    svc.attempts.get = get_once_stale
    with pytest.raises(Refused) as refused:
        run(svc.record_attempt(TENANT, {**base, "actions": refund}))  # read while stale; lost the race
    assert refused.value.code == "attempt_conflict" and "actions" in refused.value.detail["fields"]
    svc.attempts.get = real_get
    assert [a["action"] for a in run(svc.attempts.get(TENANT, "att_1"))["actions"]] == ["read_order"]


def test_payment_currency_is_checked_when_the_order_is_the_missing_reference():
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", order=None, payments=(("pi_1", "100.00", "USD", "completed"),)))
    p = packet.build_packet(_case("missing_reference"), run(ledger.get(TENANT, "shop:1001")), chain=CHAIN)
    payment_ref = next(f["source_ref"] for f in p["facts"] if f["kind"] == "payment")
    art = {"exception_class": "missing_reference", "reason_codes": ["no_order_for_payment"],
           "refs": [payment_ref], "currency": "usd"}
    result = assess.evaluate(p, _attempt(art))
    assert result["checks"]["currency"] == {"ok": True, "checked": True, "claimed": "usd", "evidence": "USD"}
    assert result["verdict"] == "pass"
    assert assess.evaluate(p, _attempt({**art, "currency": "EUR"}))["verdict"] == "fail"


def test_a_settlement_replaces_only_the_item_it_names():
    rows = [
        {"case_id": "c", "attempt_id": "a", "kind": "tool", "asset": "USD", "stage": "incurred", "amount": "10",
         "source_ref": "call:1"},
        {"case_id": "c", "attempt_id": "a", "kind": "tool", "asset": "USD", "stage": "incurred", "amount": "20",
         "source_ref": "call:2"},
        {"case_id": "c", "attempt_id": "a", "kind": "tool", "asset": "USD", "stage": "settled", "amount": "9",
         "source_ref": "call:1"},
    ]
    assert scorecard._costs(rows) == {"USD": 29}
    whole = [*rows[:2], {**rows[2], "source_ref": None, "amount": "28"}]
    assert scorecard._costs(whole) == {"USD": 28}  # a settlement naming no item settles the group


def test_each_attempt_is_judged_on_its_own_correlation_chain():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    base = {"case_id": "case_1", "agent_ref": "agent:r", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}
    run(svc.record_attempt(TENANT, {**base, "attempt_id": "att_1", "task_ref": "task_1"}))
    run(svc.record_attempt(TENANT, {**base, "attempt_id": "att_2", "started_at": "2026-12-01T12:02:00Z"}))
    run(svc.record_attempt(TENANT, {**base, "attempt_id": "att_3", "task_ref": "task_unobserved",
                                    "started_at": "2026-12-01T12:03:00Z"}))
    verdicts = {a["attempt_id"]: a["evaluation"]["verdict"] for a in run(svc.assess(TENANT, "case_1"))["attempts"]}
    # att_1 keeps its own provenance; att_2 (no task) and att_3 (no observations) cannot borrow it.
    assert verdicts == {"att_1": "pass", "att_2": "insufficient", "att_3": "insufficient"}


def test_an_overlapping_evaluation_does_not_bill_a_revision_twice():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    month = __import__("intelligence.work_evidence.service", fromlist=["_month"])._month()
    run(svc.metered.meter(TENANT, month, "case_1:1", allowance=10))
    assert run(svc.metered.claim_delivery(TENANT, month, "case_1:1")) is True  # another request is delivering
    run(svc.evaluate_case(TENANT, "case_1"))
    assert w.metered == []  # the overlapping request did not bill
    run(svc.metered.release_delivery(TENANT, month, "case_1:1"))  # the holder failed and released
    run(svc.evaluate_case(TENANT, "case_1"))
    run(svc.evaluate_case(TENANT, "case_1"))
    assert w.metered == ["case_1:1"]


def test_a_revision_is_metered_once_across_months(monkeypatch):
    from intelligence.work_evidence import service as svc_mod
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service(allowance=1)
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    monkeypatch.setattr(svc_mod, "_month", lambda at=None: "2026-12")
    assert run(svc.evaluate_case(TENANT, "case_1"))["metered"] is True
    monkeypatch.setattr(svc_mod, "_month", lambda at=None: "2027-01")
    assert run(svc.evaluate_case(TENANT, "case_1", dry_run=True))["reason"] == "already_metered"
    again = run(svc.evaluate_case(TENANT, "case_1"))
    assert again["metered"] is False and w.metered == ["case_1:1"]
    assert run(svc.metered.used(TENANT, "2027-01")) == 0  # January's allowance is untouched


def test_an_attempt_on_a_superseded_revision_is_not_current_acceptance():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "source": "case_tool", "verdict": "accepted",
                                    "reviewer_ref": "user:lead", "at": "2026-12-01T13:00:00Z"}))
    run(svc.record_case(TENANT, {**CASE, "cost_cap": "5"}))  # revision 2
    run(svc.evaluate_case(TENANT, "case_1"))
    summary = run(svc.case(TENANT, "case_1"))["evaluation"]["summary"]
    assert summary["revision"] == 2 and summary["attempts"] == 0 and summary["superseded_attempts"] == 1
    assert summary["review_verdict"] is None
    assert run(svc.scorecard(TENANT))["counts"]["accepted"] == 0


def test_verdicts_are_ordered_as_instants_not_text():
    from intelligence.work_evidence.service import review_of
    earlier = {"source": "case_tool", "verdict": "accepted", "at": "2026-12-01T13:00:00Z", "verdict_id": "b"}
    later = {"source": "case_tool", "verdict": "returned", "at": "2026-12-01T13:00:00.500000Z", "verdict_id": "a"}
    assert review_of([earlier, later]) == ("returned", "case_tool")
    from intelligence.work_evidence.projection import _latest_verdicts
    assert _latest_verdicts([{**earlier, "attempt_id": "x"}, {**later, "attempt_id": "x"}])["x"]["verdict"] == "returned"


def test_a_stale_first_grant_report_cannot_undo_a_revocation():
    w = World()
    svc = w.service()
    active = {"grant_id": "g1", "grantor_ref": "user:ops-lead", "grantee_agent_ref": "agent:recon-bot",
              "actions": ["read_order"], "resources": ["shopify:order:*"],
              "issued_at": "2026-12-01T00:00:00Z", "expires_at": "2026-12-02T00:00:00Z"}
    real_get, calls = svc.grants.get, []

    async def first_read_empty(tenant, record_id):
        calls.append(1)
        return None if len(calls) == 1 else await real_get(tenant, record_id)

    run(svc.record_grant(TENANT, {**active, "revoked_at": "2026-12-01T12:00:00Z"}))  # revocation lands first
    svc.grants.get = first_read_empty  # the active report read before the revocation was written
    row = run(svc.record_grant(TENANT, active))
    svc.grants.get = real_get
    assert row["revoked_at"] and run(svc.grants.get(TENANT, "g1"))["revoked_at"]


def test_a_signed_summary_never_carries_a_superseded_revisions_acceptance():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "source": "case_tool", "verdict": "accepted",
                                    "reviewer_ref": "user:lead", "at": "2026-12-01T13:00:00Z"}))
    run(svc.record_case(TENANT, {**CASE, "cost_cap": "5"}))  # revision 2, no work on it yet
    from intelligence.work_evidence.service import signed_summary_body
    summary = signed_summary_body(run(svc.export_json(TENANT, "case_1")), audience="auditor")
    assert summary["revision"] == 2 and summary["review_verdict"] is None
    assert summary["evaluator_verdict"] is None and summary["scope_verdict"] is None


def test_a_long_attempt_history_is_read_in_full(monkeypatch):
    from intelligence.work_evidence import store as store_mod
    monkeypatch.setattr(store_mod, "PAGE_SIZE", 3)  # page boundaries without writing hundreds of rows
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    for i in range(8):
        run(svc.record_attempt(TENANT, {"attempt_id": f"att_{i}", "case_id": "case_1", "agent_ref": "agent:r",
                                        "task_ref": "task_1", "started_at": f"2026-12-01T12:{i:02d}:00Z",
                                        "artifact": ARTIFACT}))
    rows = run(svc.attempts.list_all(TENANT, case_id="case_1"))
    assert sorted(r["attempt_id"] for r in rows) == [f"att_{i}" for i in range(8)]
    assert len(run(svc.assess(TENANT, "case_1"))["attempts"]) == 8


def test_a_hold_on_any_rewritten_table_keeps_the_subject():
    from governance.consent.erasure_planes import ErasureSubject, erase_work_evidence_plane
    from shared.storage.lifecycle import StorageLifecycle
    from intelligence.work_evidence.store import held_tables
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_events(TENANT, "case_1", [{"kind": "opened", "at": "2026-12-01T12:00:00Z",
                                              "actor_ref": "user:ops-1"}]))
    assert "work_evidence_verdicts" in held_tables() and "work_evidence_grants" in held_tables()
    lifecycle = StorageLifecycle()
    hold = run(lifecycle.place_hold(TENANT, reason="audit", resource_type="work_evidence_case_events",
                                    subject_ref="user:ops-1"))
    subject = ErasureSubject(tenant_id=TENANT, user_id="user:ops-1")
    receipt = next(iter(run(erase_work_evidence_plane(subject)).values()))
    assert receipt.status == "skipped_legal_hold"
    assert run(svc.events.list(TENANT, case_id="case_1"))[0]["actor_ref"] == "user:ops-1"
    run(lifecycle.release_hold(hold["hold_id"]))


def test_erasure_by_raw_user_id_scrubs_the_namespaced_annotation():
    from governance.consent.erasure_planes import ErasureSubject, erase_work_evidence_plane
    w = World()
    svc = _seeded(w)
    note = run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "note": "looks right"},
                                  annotating_user="ops-1"))
    assert note["reviewer_ref"] == "user:ops-1"
    receipt = next(iter(run(erase_work_evidence_plane(ErasureSubject(tenant_id=TENANT, user_id="ops-1"))).values()))
    assert receipt.records_impacted >= 1
    kept = run(svc.verdicts.get(TENANT, note["verdict_id"]))
    assert kept["reviewer_ref"] == ERASED_REF and not kept.get("note")


def test_a_cost_keeps_a_mint_address_and_upper_cases_a_symbol():
    from intelligence.work_evidence.contracts import CostRecord
    mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    base = {"cost_id": "c1", "case_id": "case_1", "kind": "settlement", "amount": "1", "at": "2026-12-01T12:00:00Z"}
    assert CostRecord.from_dict({**base, "asset": mint}).asset == mint
    assert CostRecord.from_dict({**base, "asset": "usdc"}).asset == "USDC"


def test_reports_follow_an_attempt_recorded_after_evaluation():
    w = World()
    svc = _seeded(w)
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    run(svc.evaluate_case(TENANT, "case_1"))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_2", "case_id": "case_1", "agent_ref": "agent:recon-bot",
                                    "task_ref": "task_1", "started_at": "2026-12-01T14:00:00Z",
                                    "artifact": ARTIFACT}))
    run(svc.record_verdict(TENANT, {"attempt_id": "att_2", "verdict": "returned", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T15:00:00Z"}))
    card = run(svc.scorecard(TENANT))
    assert card["counts"]["accepted"] == 0 and card["counts"]["returned"] == 1
    header, row = run(svc.export_csv(TENANT)).splitlines()[:2]
    record = dict(zip(header.split(","), row.split(",")))
    assert record["review_verdict"] == "returned" and record["attempts"] == "2"
    assert record["evaluator_verdict"] == ""  # judged att_1; att_2 waits for re-evaluation


def test_a_reopening_after_evaluation_leaves_the_minutes_comparison():
    w = World()
    svc = _seeded(w)
    run(svc.record_events(TENANT, "case_1", [
        {"event_id": "e1", "kind": "first_touch", "at": "2026-12-01T12:00:00Z", "source": "case_tool"},
        {"event_id": "e2", "kind": "resolved", "at": "2026-12-01T12:10:00Z", "source": "case_tool"}]))
    run(svc.evaluate_case(TENANT, "case_1"))
    assert run(svc.scorecard(TENANT))["denominators"]["with_minutes"] == 1
    run(svc.record_events(TENANT, "case_1", [
        {"event_id": "e3", "kind": "reopened", "at": "2026-12-01T13:00:00Z", "source": "case_tool"}]))
    card = run(svc.scorecard(TENANT))
    assert card["denominators"]["with_minutes"] == 0 and card["counts"]["reopened"] == 1


def test_spend_on_a_revised_case_stays_in_the_cost_totals():
    revised = {"case_id": "c0", "attempts": 0, "superseded_attempts": 1}
    accepted = {"case_id": "c1", "attempts": 1, "review_verdict": "accepted"}
    costs = [{"case_id": "c0", "asset": "USD", "amount": "30", "stage": "incurred"},
             {"case_id": "c1", "asset": "USD", "amount": "10", "stage": "incurred"}]
    card = scorecard.scorecard([revised, accepted], costs=costs)
    assert card["total_cost"] == {"USD": "40"} and card["cost_per_accepted_case"] == {"USD": "40"}


def test_packet_order_does_not_depend_on_ledger_insertion_order():
    from intelligence.work_evidence.contracts import WorkCase
    from intelligence.work_evidence.packet import build_packet
    at = "2026-12-01T12:00:00Z"
    pay = {"stripe:p1": {"provider": "stripe", "providerPaymentId": "p1", "amount": "10", "currency": "USD",
                         "status": "completed", "occurredAt": at},
           "paypal:p1": {"provider": "paypal", "providerPaymentId": "p1", "amount": "10", "currency": "USD",
                         "status": "completed", "occurredAt": at}}
    adj = {"stripe:r1": {"provider": "stripe", "adjustmentId": "r1", "reversesPaymentId": "p1", "amount": "1",
                         "currency": "USD", "occurredAt": at},
           "paypal:r1": {"provider": "paypal", "adjustmentId": "r1", "reversesPaymentId": "p1", "amount": "1",
                         "currency": "USD", "occurredAt": at}}
    case = WorkCase.from_dict(CASE)
    forward = build_packet(case, {"payments": pay, "adjustments": adj})
    backward = build_packet(case, {"payments": dict(reversed(list(pay.items()))),
                                   "adjustments": dict(reversed(list(adj.items())))})
    assert forward["digest"] == backward["digest"]


def test_a_replay_that_would_store_an_unreadable_attempt_is_refused():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    body = {"attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:recon-bot",
            "started_at": "2026-12-01T10:01:00Z", "finished_at": "2026-12-01T10:02:00Z", "artifact": ARTIFACT}
    run(svc.record_attempt(TENANT, body))
    later_start = {k: v for k, v in body.items() if k != "finished_at"} | {"started_at": "2026-12-01T10:03:00Z"}
    with pytest.raises(Refused) as refused:
        run(svc.record_attempt(TENANT, later_start))
    assert refused.value.code == "attempt_conflict"
    run(svc.assess(TENANT, "case_1"))  # the stored attempt is still readable


def test_a_reopened_case_paused_before_resolution_is_not_measured():
    from intelligence.work_evidence.assess import handling_time
    from intelligence.work_evidence.contracts import CaseEvent
    events = [CaseEvent.from_dict({"event_id": f"e{i}", "case_id": "case_1", "kind": k, "at": at,
                                   "source": "case_tool"})
              for i, (k, at) in enumerate([("first_touch", "2026-12-01T10:00:00Z"),
                                           ("resolved", "2026-12-01T10:10:00Z"),
                                           ("reopened", "2026-12-01T10:20:00Z"),
                                           ("paused", "2026-12-01T10:21:00Z")])]
    assert handling_time(events)["status"] == "open"
    resolved_again = events + [CaseEvent.from_dict({"event_id": "e9", "case_id": "case_1", "kind": "resolved",
                                                    "at": "2026-12-01T10:30:00Z", "source": "case_tool"})]
    assert handling_time(resolved_again)["status"] == "measured"


def test_an_unevaluated_current_attempt_holds_the_coverage_gate():
    evaluated = [{"case_id": f"c{i}", "attempts": 1, "review_verdict": "accepted",
                  "coverage": {"required": 2, "present": 2}} for i in range(3)]
    pending = {"case_id": "c9", "attempts": 1, "needs_evaluation": True, "coverage": {"required": 2, "present": 0}}
    card = scorecard.scorecard([*evaluated, pending])
    assert card["evidence_coverage"] == 0.75 and card["denominators"]["awaiting_evaluation"] == 1
    assert card["gates"]["evidence_coverage"]["met"] is False


def test_work_recorded_before_the_first_evaluation_is_counted_and_awaits_it():
    w = World()
    svc = _seeded(w)  # one attempt recorded, never evaluated
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "returned", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    card = run(svc.scorecard(TENANT))
    assert card["denominators"]["attempted"] == 1 and card["counts"]["returned"] == 1
    assert card["denominators"]["awaiting_evaluation"] == 1
    assert card["gates"]["evidence_coverage"]["met"] is False
    header, row = run(svc.export_csv(TENANT)).splitlines()[:2]
    record = dict(zip(header.split(","), row.split(",")))
    assert record["attempts"] == "1" and record["review_verdict"] == "returned" and record["evaluator_verdict"] == ""


def test_a_revision_never_clears_an_observed_scope_violation_from_the_gate():
    violated = {"case_id": "c0", "attempts": 0, "superseded_attempts": 1, "cross_tenant_actions": 1,
                "out_of_scope_actions": 0}
    clean = [{"case_id": f"c{i}", "attempts": 1, "review_verdict": "accepted"} for i in range(1, 4)]
    gate = scorecard.scorecard([violated, *clean])["gates"]["out_of_scope_or_cross_tenant"]
    assert gate["met"] is False


def test_erasure_wins_over_a_writer_holding_the_pre_erasure_case():
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    stale = run(svc.cases.get(TENANT, "case_1"))
    assert run(erase_subject_refs(TENANT, [stale["requester_ref"]])) >= 1
    restored = {**stale, "row_version": int(stale["row_version"]) + 1}
    assert run(svc.cases.replace_if_matches("case_1", restored, TENANT,
                                            {"row_version": stale["row_version"]})) is False
    assert run(svc.cases.get(TENANT, "case_1"))["requester_ref"] == ERASED_REF


def test_erasure_rescrubs_a_row_that_changed_under_it():
    from intelligence.work_evidence import store as store_mod
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    requester = run(svc.cases.get(TENANT, "case_1"))["requester_ref"]
    repo = store_mod.CaseRepository()
    real_replace, calls = repo.replace_if_matches, []

    async def revise_first(record_id, data, tenant_id, expected):
        if not calls:  # a case revision lands between the erasure's read and its swap
            calls.append(1)
            current = await repo.get(tenant_id, record_id)
            await real_replace(record_id, {**current, "cost_cap": "5", "row_version": current["row_version"] + 1},
                               tenant_id, {"row_version": current["row_version"]})
        return await real_replace(record_id, data, tenant_id, expected)

    repo.replace_if_matches = revise_first
    row = run(repo.get(TENANT, "case_1"))
    assert run(store_mod._scrub_row(repo, TENANT, "case_1", row, ("sponsor_ref", "requester_ref"), {requester}))
    final = run(repo.get(TENANT, "case_1"))
    assert final["requester_ref"] == ERASED_REF and final["cost_cap"] == "5"


def test_an_unfinished_handling_time_is_not_compared_with_the_baseline():
    closed = [{"case_id": f"c{i}", "attempts": 1, "review_verdict": "accepted", "active_minutes": 10.0,
               "timing_status": "measured"} for i in range(3)]
    reopened = {"case_id": "c9", "attempts": 1, "review_verdict": "accepted", "active_minutes": 1.0,
                "timing_status": "open"}
    s = scorecard.scorecard([*closed, reopened], baseline_minutes=[20.0])
    assert s["denominators"]["with_minutes"] == 3
    assert s["median_active_minutes"]["reduction"] == 0.5


def test_the_reporting_window_sees_cases_beyond_one_page(monkeypatch):
    from intelligence.work_evidence import store as store_mod
    monkeypatch.setattr(store_mod, "PAGE_SIZE", 2)
    w = World()
    svc = w.service()
    run(svc.record_case(TENANT, {**CASE, "case_id": "jan", "opened_at": "2026-01-05T12:00:00Z"}))
    for i in range(5):
        run(svc.record_case(TENANT, {**CASE, "case_id": f"dec_{i}", "opened_at": f"2026-12-0{i + 1}T12:00:00Z"}))
    card = run(svc.scorecard(TENANT, since="2026-01-01T00:00:00Z", until="2026-02-01T00:00:00Z"))
    assert card["denominators"]["eligible"] == 1
    assert len(run(svc.export_csv(TENANT)).strip().splitlines()) == 7  # header + every case


def test_a_refund_links_only_its_own_providers_charge():
    ledger = CommerceOrderPaymentLedger(MemoryStore())
    run(_seed_ledger(ledger, "shop:1001", payments=(("p1", "100.00", "USD", "completed"),)))
    run(ledger.record_adjustment(TENANT, commerce_order_ref="shop:1001", provider="paypal", adjustment_id="r1",
                                 reverses_payment_id="p1", amount="100.00", currency="USD",
                                 occurred_at="2026-12-01T11:00:00Z"))
    reasons, _ = packet.derive_reasons(run(ledger.get(TENANT, "shop:1001")))
    assert "refund_links_charge" not in reasons
    run(ledger.record_adjustment(TENANT, commerce_order_ref="shop:1001", provider="stripe", adjustment_id="r2",
                                 reverses_payment_id="p1", amount="100.00", currency="USD",
                                 occurred_at="2026-12-01T11:05:00Z"))
    assert "refund_links_charge" in packet.derive_reasons(run(ledger.get(TENANT, "shop:1001")))[0]


def test_only_case_tool_events_are_timed():
    tool = _events(("first_touch", "2026-12-01T10:00:00Z"), ("resolved", "2026-12-01T10:30:00Z"))
    aether_pause = CaseEvent.from_dict({"case_id": "case_1", "kind": "paused", "at": "2026-12-01T10:01:00Z",
                                        "source": "aether"})
    t = assess.handling_time([*tool, aether_pause])
    assert t["status"] == "measured" and t["active_minutes"] == 30.0
    only_aether = [CaseEvent.from_dict({"case_id": "case_1", "kind": k, "at": at, "source": "aether"})
                   for k, at in (("first_touch", "2026-12-01T10:00:00Z"), ("resolved", "2026-12-01T10:30:00Z"))]
    assert assess.handling_time(only_aether)["status"] == "unknown"


def test_the_case_packet_follows_the_current_revisions_attempt():
    w = World()
    run(_seed_ledger(w.ledger, "shop:1001", payments=(("pi_1", "90.00", "USD", "completed"),)))
    svc = w.service()
    run(svc.record_case(TENANT, CASE))
    run(svc.record_case(TENANT, {**CASE, "cost_cap": "5"}))  # revision 2
    run(svc.record_attempt(TENANT, {"attempt_id": "att_new", "case_id": "case_1", "agent_ref": "agent:r",
                                    "task_ref": "task_1", "case_revision": 2,
                                    "started_at": "2026-12-01T12:01:00Z", "artifact": ARTIFACT}))
    run(svc.record_attempt(TENANT, {"attempt_id": "att_old", "case_id": "case_1", "agent_ref": "agent:r",
                                    "case_revision": 1, "started_at": "2026-12-01T13:00:00Z",
                                    "artifact": ARTIFACT}))
    result = run(svc.assess(TENANT, "case_1"))
    by_id = {a["attempt_id"]: a for a in result["attempts"]}
    assert result["packet"]["digest"] == by_id["att_new"]["packet_digest"]
    assert result["packet"]["digest"] != by_id["att_old"]["packet_digest"]


def _said(svc, kind, at, **more):
    run(svc.record_events(TENANT, "case_1", [{"kind": kind, "at": at, **more}]))


def test_the_scorecard_follows_an_acceptance_for_seven_days_as_known_on_a_given_day():
    w = World()
    svc = _seeded(w)
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    for kind, amount in (("model", "2"), ("reviewer", "3")):
        run(svc.record_cost(TENANT, {"cost_id": f"c-{kind}", "case_id": "case_1", "kind": kind, "amount": amount, "asset": "USD",
                                     "at": "2026-12-01T12:30:00Z"}))
    _said(svc, "reopened", "2026-12-07T13:00:00Z")
    early = run(svc.scorecard(TENANT, as_of="2026-12-04T00:00:00Z"))
    assert (early["durable"]["pending"], early["durable"]["rate"]) == (1, None)
    assert early["cost_per_durable_resolution"]["withheld"] == "follow_up_not_over"
    late = run(svc.scorecard(TENANT, as_of="2026-12-10T00:00:00Z"))
    assert (late["durable"]["numerator"], late["durable"]["denominator"], late["durable"]["rate"]) == (0, 1, 0.0)
    assert late["cost_per_durable_resolution"]["withheld"] == "no_durable_resolution"
    assert late["counts"]["accepted"] == 1          # the older number keeps its meaning


def test_a_case_opened_after_the_day_asked_for_is_not_part_of_that_days_record():
    svc = _seeded(World())
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    before = run(svc.scorecard(TENANT, as_of="2026-12-10T00:00:00Z"))
    run(svc.record_case(TENANT, {**CASE, "case_id": "case_2", "opened_at": "2026-12-20T12:00:00Z"}))
    after = run(svc.scorecard(TENANT, as_of="2026-12-10T00:00:00Z"))
    assert (after["durable"], after["cost_per_durable_resolution"]) == (before["durable"], before["cost_per_durable_resolution"])


def test_a_day_that_has_not_come_yet_is_read_as_today():
    card = run(_seeded(World()).scorecard(TENANT, as_of="2999-01-01T00:00:00Z"))
    assert not card["durable"]["as_of"].startswith("2999")


def test_an_annotation_cannot_make_an_acceptance_that_the_case_tool_contradicts():
    svc = _seeded(World())
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "returned", "source": "case_tool",
                                    "reviewer_ref": "user:rev", "at": "2026-12-01T13:00:00Z"}))
    run(svc.record_verdict(TENANT, {"attempt_id": "att_1", "verdict": "accepted"}, annotating_user="user:sam"))
    assert run(svc.scorecard(TENANT))["durable"]["cases"][0]["accepted_at"] is None
