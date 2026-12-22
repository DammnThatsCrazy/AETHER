"""DSR erasure split by store type: per-subject app state is deleted; the two
legal-retention audit stores keep their rows with the subject pseudonymized."""

from __future__ import annotations

import pytest

from governance.consent import domain_erasure as domain
from governance.consent import erasure_planes as planes
from repositories.repos import BaseRepository

T = "tenant-dsr-split"
SUBJECT = planes.ErasureSubject(tenant_id=T, user_id="user-7", entity_ids=frozenset({"ent-7"}))


async def _put(table: str, record_id: str, data: dict) -> None:
    await BaseRepository(table).insert(record_id, {"tenant_id": T, **data})


async def _ids(table: str, tenant: str = T) -> set[str]:
    rows = await BaseRepository(table).find_many(filters={"tenant_id": tenant}, limit=100)
    return {r["id"] for r in rows if r.get("tenant_id") == tenant}


def _turn(text: str) -> list[dict]:
    return [{"role": "user", "content": text}, {"role": "assistant", "content": "ok"}]


@pytest.mark.asyncio
async def test_app_state_rows_naming_the_subject_are_deleted_and_others_stay() -> None:
    await _put("noesis_conversations", "c-own", {"conversation_id": "c-own", "principal_id": "user-7",
                                                 "messages": _turn("hello")})
    await _put("noesis_conversations", "c-mention", {"conversation_id": "c-mention", "principal_id": "op-1",
                                                     "messages": _turn("what did ent-7 buy last week?")})
    await _put("noesis_conversations", "c-exact", {"conversation_id": "c-exact", "principal_id": "op-1",
                                                   "messages": [{"role": "assistant", "response": {"entity_id": "ent-7"}}]})
    # A longer id that merely starts with the subject's is someone else.
    await _put("noesis_conversations", "c-other", {"conversation_id": "c-other", "principal_id": "op-1",
                                                   "messages": _turn("compare user-77 and ent-70")})
    await _put("rewards", "r-1", {"reward_id": "r-1", "entity_id": "ent-7", "amount": "5"})
    await _put("rewards", "r-2", {"reward_id": "r-2", "entity_id": "ent-8", "amount": "5"})
    await _put("viewer_temporal_preferences", f"{T}:user-7", {"principal_id": "user-7", "preferences": {}})
    await _put("viewer_temporal_preferences", f"{T}:op-1", {"principal_id": "op-1", "preferences": {}})
    await BaseRepository("rewards").insert("r-x", {"tenant_id": "tenant-other", "reward_id": "r-x",
                                                   "entity_id": "ent-7"})

    receipts = await planes.erase_subject_app_state_plane(SUBJECT)

    receipt = receipts[planes.SUBJECT_APP_STATE_COMPONENT]
    assert receipt.status == "completed" and receipt.records_impacted == 5
    assert await _ids("noesis_conversations") == {"c-other"}
    assert await _ids("rewards") == {"r-2"}
    assert await _ids("viewer_temporal_preferences") == {f"{T}:op-1"}
    assert await _ids("rewards", "tenant-other") == {"r-x"}


@pytest.mark.asyncio
async def test_audit_rows_are_kept_with_the_subject_pseudonymized() -> None:
    await _put("consent_audit_log", "a-1", {"action": "retarget_recommendation_executed", "entity_id": "ent-7",
                                            "executed_by": "op-1", "executed_at": "2026-12-01T00:00:00Z"})
    await _put("consent_audit_log", "a-2", {"action": "retarget_recommendation_executed", "entity_id": "ent-8",
                                            "executed_by": "op-1"})
    await _put("identity_decision_evidence", "d-1", {"decision_id": "d-1", "entity_id": "ent-7",
                                                     "subject_entity_id": "user-7", "operator_id": "op-1",
                                                     "decision_type": "merge"})

    receipts = await planes.pseudonymize_audit_subject_plane(SUBJECT)

    receipt = receipts[planes.AUDIT_SUBJECT_PSEUDONYMS_COMPONENT]
    assert receipt.status == "completed" and receipt.detail == {"consent_audit_log": 1, "identity_decision_evidence": 1}
    audit = await BaseRepository("consent_audit_log").find_by_id("a-1")
    pseudonym = domain.subject_pseudonym(T, "ent-7")
    assert audit["entity_id"] == pseudonym and pseudonym.startswith("erased:") and "ent-7" not in pseudonym
    assert (audit["action"], audit["executed_by"], audit["executed_at"]) == (
        "retarget_recommendation_executed", "op-1", "2026-12-01T00:00:00Z")
    assert audit["subject_pseudonymized_reason"] == "dsr_erasure"
    assert (await BaseRepository("consent_audit_log").find_by_id("a-2"))["entity_id"] == "ent-8"
    evidence = await BaseRepository("identity_decision_evidence").find_by_id("d-1")
    assert evidence["entity_id"] == pseudonym
    assert evidence["subject_entity_id"] == domain.subject_pseudonym(T, "user-7")
    assert (evidence["operator_id"], evidence["decision_type"]) == ("op-1", "merge")
    # Same subject, same pseudonym; another tenant gets a different one.
    assert domain.subject_pseudonym("tenant-other", "ent-7") != pseudonym
    again = await planes.pseudonymize_audit_subject_plane(SUBJECT)
    assert again[planes.AUDIT_SUBJECT_PSEUDONYMS_COMPONENT].records_impacted == 0


@pytest.mark.asyncio
async def test_a_legal_hold_keeps_audit_rows_as_recorded(monkeypatch) -> None:
    from shared.storage import lifecycle

    await _put("consent_audit_log", "a-held", {"action": "x", "entity_id": "ent-7"})

    async def held(self, tenant_id, resource_type, ref):
        return {"hold_id": "hold-9", "reason": "litigation"} if resource_type == "consent_audit_log" else None

    monkeypatch.setattr(lifecycle.StorageLifecycle, "active_hold", held)
    receipts = await planes.pseudonymize_audit_subject_plane(SUBJECT)
    assert receipts[planes.AUDIT_SUBJECT_PSEUDONYMS_COMPONENT].status == "skipped_legal_hold"
    assert (await BaseRepository("consent_audit_log").find_by_id("a-held"))["entity_id"] == "ent-7"


def test_both_components_are_seeded_and_job_owned() -> None:
    from governance.dsr_propagation.models import DSR_COMPONENTS

    planned = {c for _, comps, _ in planes.ENTITY_PLANES for c in comps}
    for component in (planes.SUBJECT_APP_STATE_COMPONENT, planes.AUDIT_SUBJECT_PSEUDONYMS_COMPONENT):
        assert component in DSR_COMPONENTS and component in planned


@pytest.mark.asyncio
async def test_a_new_noesis_conversation_records_who_started_it() -> None:
    from types import SimpleNamespace

    from intelligence.noesis.conversations import NoesisConversationStore

    store = NoesisConversationStore()
    request = SimpleNamespace(conversation_id=None, message="hi", surface="dashboard")
    response = SimpleNamespace(conversation_id=None, answer="hello",
                               model_dump=lambda **_: {"answer": "hello"})
    cid = await store.record_turn(request, response, T, principal_id="user-7")
    assert (await BaseRepository("noesis_conversations").find_by_id(cid))["principal_id"] == "user-7"


@pytest.mark.asyncio
async def test_a_mention_followed_by_punctuation_is_the_subject() -> None:
    for cid, text in [("c-dot", "Show user-7."), ("c-colon", "user-7: what happened?"),
                      ("c-comma", "user-7, then ent-7!")]:
        await _put("noesis_conversations", cid, {"conversation_id": cid, "principal_id": "op-1",
                                                 "messages": _turn(text)})
    for cid, text in [("c-longer", "user-7.5 and user-7:x"), ("c-prefixed", "tenant:user-7 or a/ent-7")]:
        await _put("noesis_conversations", cid, {"conversation_id": cid, "principal_id": "op-1",
                                                 "messages": _turn(text)})

    await planes.erase_subject_app_state_plane(SUBJECT)

    mine = {"c-dot", "c-colon", "c-comma", "c-longer", "c-prefixed"}
    assert await _ids("noesis_conversations") & mine == {"c-longer", "c-prefixed"}
