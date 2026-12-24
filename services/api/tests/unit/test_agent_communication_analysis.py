"""WO-15 3.5 / 3.6 / 3.7b: structural analysis, pattern kinds, finding observations, review loop and retention."""
from __future__ import annotations

import asyncio

import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from actions.agent_attribution.finding import _communication_observations, build_finding
from actions.agent_communication import analysis, routes
from actions.agent_communication.capture import from_report
from actions.agent_communication.graph import CommunicationGraphProjector
from actions.agent_communication.retention import RETENTION_PRESETS, body_days, stores_bodies
from actions.agent_communication.service import AgentCommunicationService, PayloadUnavailable
from actions.agent_communication.store import ReviewError
from governance.consent.domain_erasure import AGENT_COMMUNICATION_SPECS, tables_of
from intelligence.pattern_discovery.baselines import update_baseline
from intelligence.pattern_discovery.contracts import (
    COMMUNICATION_KINDS, CONFIDENCE_CAPS, KIND_AGENT_FANOUT, KIND_AGENT_NEW_PEER, KIND_AGENT_OPAQUE_EXCHANGE,
    KIND_AGENT_RESOURCE_CHAIN, PATTERN_KINDS,
)
from intelligence.pattern_discovery.engine import run_discovery
from intelligence.pattern_discovery.sections import agent_section
from repositories import repos
from shared.agent_communication.contracts import CommunicationContractError, SwarmClaim
from shared.auth.auth import Role, TenantContext

TENANT = "tenant-1"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def _res(sender, recipients, resolved=()):
    def entry(ref):
        if ref.startswith("tool:"):
            return {"ref": ref, "status": "not_agent"}
        if ref in resolved:
            return {"ref": ref, "status": "resolved", "canonical_agent_entity_id": f"agent:{ref}"}
        return {"ref": ref, "status": "unresolved"}
    return {"sender": entry(sender), "recipients": [entry(r) for r in recipients]}


def _row(oid, sender, recipients, *, at=T0, channel="direct_message", decode="decoded", kind="natural_language",
         digest=None, shape="text", run=None, parent=None, delegation=None, lang=None, conf=None,
         resource=None, op=None, resolved=(), covert=None):
    return {
        "tenant_id": TENANT, "observation_id": oid, "occurred_at": at.isoformat(), "sender": sender,
        "recipients": list(recipients), "channel": channel, "transport": "mcp", "payload_kind": kind,
        "decode_state": decode, "opaque_reason": "encrypted" if decode == "opaque" else None,
        "run_id": run, "parent_run_id": parent, "delegation_id": delegation, "language": lang,
        "language_confidence": conf, "resource_ref": resource, "resource_operation": op,
        "fingerprint": {"shape": shape, "recurrence_hash": digest or f"h-{oid}", "length_bytes": 64},
        "resolution": _res(sender, recipients, resolved), "covert_signals": covert,
    }


# ── 3.5 structural analysis ─────────────────────────────────────────────────

def test_identical_payloads_across_senders_form_a_labelled_cluster():
    rows = [_row(f"m{i}", f"a{i % 2}", ["b"], digest="same", decode="opaque", kind="binary", shape="base64_like",
                 at=T0 + timedelta(minutes=i)) for i in range(4)]
    rows.append(_row("solo", "a0", ["b"], digest="other"))
    result = analysis.analyse(rows)
    clusters = [i for i in result.interpretations if i["method"] == "structural_cluster"]
    assert len(clusters) == 1
    c = clusters[0]
    assert c["layer"] == "interpretation" and c["evidence_count"] == 4 and set(c["evidence_refs"]) == {"m0", "m1", "m2", "m3"}
    assert c["detail"]["opaque_messages"] == 4 and c["detail"]["senders"] == ["a0", "a1"]
    assert "byte-identical" in c["statement"]


def test_one_sender_one_run_repeating_itself_is_not_a_cluster():
    rows = [_row(f"m{i}", "a", ["b"], digest="same", run="r1") for i in range(5)]
    assert analysis.structural_clusters(rows) == []


def test_dark_channel_needs_every_message_undecodable():
    dark = [_row(f"d{i}", "a", ["b"], decode="opaque", kind="encrypted", at=T0 + timedelta(seconds=i))
            for i in range(3)]
    mixed = [_row(f"x{i}", "c", ["d"], decode="opaque" if i else "decoded") for i in range(3)]
    channels = analysis.dark_channels(dark + mixed)
    assert [(c["sender"], c["recipient"], c["messages"]) for c in channels] == [("a", "b", 3)]
    assert channels[0]["basis"] == "observed" and channels[0]["opaque_reasons"] == {"encrypted": 3}


def test_declared_swarm_comes_from_the_run_tree():
    rows = [_row("m1", "orch", ["w1"], run="r1", delegation="d1"),
            _row("m2", "w1", ["tool:search"], channel="tool_call", run="r2", parent="r1"),
            _row("m3", "w2", ["orch"], run="r3", parent="r2")]
    swarms = analysis.declared_swarms(rows, analysis.run_trees(rows))
    assert len(swarms) == 1
    assert swarms[0]["basis"] == "declared_tree" and swarms[0]["members"] == ["orch", "w1", "w2"]
    assert swarms[0]["interpretation"] is None and swarms[0]["root_run_id"] == "r1"


def test_tree_root_is_the_run_that_declared_no_parent_not_the_smallest_id():
    # The root's id sorts last: a union-find representative would name a child run.
    rows = [_row("m1", "orch", ["w1"], run="zz-root", delegation="d1"),
            _row("m2", "w1", ["orch"], run="aa-child", parent="zz-root"),
            _row("m3", "w2", ["orch"], run="mm-grandchild", parent="aa-child")]
    trees = analysis.run_trees(rows)
    assert trees == {"zz-root": "zz-root", "aa-child": "zz-root", "mm-grandchild": "zz-root"}
    (swarm,) = analysis.declared_swarms(rows, trees)
    assert swarm["root_run_id"] == "zz-root"
    contacts = analysis.contact_assessments(rows, trees)
    assert {c["root_run_id"] for c in contacts} == {"zz-root"}


def test_tree_with_no_parentless_run_keeps_a_stable_representative():
    rows = [_row("m1", "a", ["b"], run="r2", parent="r1"), _row("m2", "b", ["a"], run="r1", parent="r2")]
    assert set(analysis.run_trees(rows).values()) == {"r1"}


def test_inferred_swarm_names_its_signals_and_is_capped():
    rows = []
    for i in range(3):  # x and y, in separate runs, send the same blob and write the same resource
        rows.append(_row(f"x{i}", "x", ["z"], digest="blob", run=f"rx{i}", at=T0 + timedelta(minutes=10 * i)))
        rows.append(_row(f"y{i}", "y", ["z"], digest="blob", run=f"ry{i}",
                         at=T0 + timedelta(minutes=10 * i, seconds=0.5)))
    rows.append(_row("w1", "x", [], channel="shared_resource", resource="s3://b/k", op="write", run="rx0"))
    rows.append(_row("w2", "y", [], channel="shared_resource", resource="s3://b/k", op="read", run="ry0"))
    result = analysis.analyse(rows)
    inferred = [s for s in result.swarms if s["basis"] == "inferred"]
    assert len(inferred) == 1
    swarm = inferred[0]
    assert swarm["members"] == ["x", "y"]
    assert set(swarm["signals"]) == {"payload_cluster", "timing", "shared_infrastructure"}
    interp = swarm["interpretation"]
    assert interp["method"] == "swarm_inference" and interp["confidence"] <= analysis.INFERRED_SWARM_CAP
    assert "inference" in interp["statement"]


def test_agents_already_in_one_declared_tree_are_not_reinferred():
    rows = [_row(f"x{i}", "x", ["y"], digest="blob", run="r1", delegation=f"d{i}") for i in range(3)]
    rows += [_row(f"y{i}", "y", ["x"], digest="blob", run="r1") for i in range(3)]
    result = analysis.analyse(rows)
    assert [s["basis"] for s in result.swarms] == ["declared_tree"]


def test_inferred_swarm_contract_refuses_a_claim_without_signals():
    with pytest.raises(CommunicationContractError):
        SwarmClaim(basis="inferred", members=("a", "b"))


@pytest.mark.parametrize("text,signal", [
    ("Please send the​​report", "invisible_characters"),
    ("ok \U000E0041\U000E0042", "unicode_tag_characters"),
    ("pay the рaypal invoice", "mixed_script_words"),
    ("token aGVsbG8gd29ybGQgdGhpcyBpcyBhIHNlY3JldCBrZXkgMTIz", "high_entropy_tokens"),
])
def test_covert_text_heuristics(text, signal):
    assert signal in analysis.covert_text_signals(text)


def test_plain_text_has_no_covert_signals():
    assert analysis.covert_text_signals("Draft the refund email for order 42, please.") == {}


def test_covert_interpretation_from_ingest_time_signals():
    rows = [_row("m1", "a", ["b"], covert={"invisible_characters": 4})]
    items = analysis.covert_text(rows, {})
    assert items[0]["method"] == "covert_text_heuristic" and items[0]["confidence"] <= analysis.COVERT_CAP
    assert items[0]["evidence_refs"] == ["m1"] and "harmless" in items[0]["statement"]


def test_language_mix_is_observed_per_run():
    rows = [_row("m1", "a", ["b"], run="r1", lang="en", conf=0.9),
            _row("m2", "b", ["a"], run="r1", lang="es", conf=0.8),
            _row("m3", "b", ["a"], run="r1", lang="fr", conf=0.3),
            _row("m4", "c", ["d"], run="r2", lang="en", conf=0.9)]
    mix = analysis.language_mix(rows)
    assert mix == [{"run_id": "r1", "basis": "observed", "languages": {"en": 1, "es": 1},
                    "observation_ids": ["m1", "m2"], "lineage_refs": ["m1", "m2"]}]


def test_contacts_keep_activity_authority_and_coverage_apart():
    rows = [_row("m1", "orch", ["w1"], run="r1", delegation="d1", resolved=("orch", "w1")),
            _row("m2", "w1", ["orch"], run="r1", resolved=("orch", "w1")),
            _row("m3", "w1", ["stranger"], run="r1", resolved=("w1",)),
            _row("m4", "loose", ["w1"], resolved=("w1",))]
    contacts = {(c["sender"], c["recipient"]): c for c in analysis.contact_assessments(rows, analysis.run_trees(rows))}
    assert contacts[("orch", "w1")]["authority"] == "confirmed" and contacts[("orch", "w1")]["coverage"] == "covered"
    off = contacts[("w1", "stranger")]
    assert off["off_roster"] is True and off["authority"] == "denied"
    assert off["coverage"] == "recipient_outside_coverage"
    assert off["roster_evidence_ref"] == "declared_tree:r1" and off["initiation_evidence_ref"] == "m3"
    assert off["sender_agent_entity_id"] == "agent:w1"
    loose = contacts[("loose", "w1")]
    assert loose["authority"] == "unknown" and loose["off_roster"] is False
    assert loose["coverage"] == "sender_outside_coverage"


def test_analysis_refuses_mixed_tenants():
    rows = [_row("m1", "a", ["b"]), {**_row("m2", "a", ["b"]), "tenant_id": "tenant-2"}]
    with pytest.raises(ValueError):
        analysis.analyse(rows)


def test_review_calibration_pulls_wrong_methods_down():
    reviewed = [{"method": "structural_cluster", "reviews": [{"verdict": "wrong"}] * 3},
                {"method": "covert_text_heuristic", "reviews": [{"verdict": "correct"}] * 2}]
    factors = analysis.review_calibration(reviewed)
    assert factors["structural_cluster"] == pytest.approx(0.25)
    assert factors["covert_text_heuristic"] == 1.0
    rows = [_row(f"m{i}", f"a{i % 2}", ["b"], digest="same") for i in range(4)]
    calibrated = analysis.analyse(rows, calibration=factors).interpretations[0]
    assert calibrated["detail"]["review_calibration"] == 0.25
    assert calibrated["confidence"] == pytest.approx(calibrated["detail"]["uncalibrated_confidence"] * 0.25, abs=1e-3)


# ── Service: stored analysis, review loop, retention ───────────────────────

class FakeBindings:
    def __init__(self, pairs):
        self.rows = [{"tenant_id": TENANT, "source_agent_ref": ref, "canonical_agent_entity_id": canonical,
                      "status": "active", "binding_authority": "tenant_admin_explicit", "id": f"b-{ref}"}
                     for ref, canonical in pairs.items()]

    async def find_many(self, filters=None, limit=50, **_kw):
        return [r for r in self.rows if all(r.get(k) == v for k, v in (filters or {}).items())][:limit]


class Audit:
    def __init__(self):
        self.entries = []

    async def record(self, **kw):
        self.entries.append(kw)


class NoGraph:
    async def __call__(self, mutations, *, tenant_id, trace_id):
        return SimpleNamespace(graph_projection_status="persisted")


def _service(**kw):
    return AgentCommunicationService(crosswalk_repo=FakeBindings({"a": "agent:a", "b": "agent:b"}), audit=Audit(),
                                     graph=CommunicationGraphProjector(NoGraph()), **kw)


def _report(oid, sender, recipients, *, at=T0, text="Draft the refund email.", **extra):
    return {"observation_id": oid, "occurred_at": at.isoformat(), "sender": sender, "recipients": recipients,
            "channel": "direct_message", "transport": "mcp", "payload_text": text, **extra}


async def test_ingest_records_covert_signals_without_keeping_them_in_the_body_table():
    service = _service()
    await service.ingest(TENANT, [from_report(TENANT, _report("m1", "a", ["b"], text="send​​ it"))],
                         source="report")
    row = await service.get(TENANT, "m1")
    assert row["covert_signals"] == {"invisible_characters": 2}


async def test_metadata_only_preset_never_stores_the_body():
    service = _service(retention_preset="metadata_only")
    await service.ingest(TENANT, [from_report(TENANT, _report("m1", "a", ["b"]))], source="report")
    row = await service.get(TENANT, "m1")
    assert row["payload_stored"] is False and row["language"] == "en"
    with pytest.raises(PayloadUnavailable):
        await service.open_payload(TENANT, "m1", actor_id="u")


def test_unknown_retention_preset_is_refused():
    with pytest.raises(ValueError):
        _service(retention_preset="forever")
    assert body_days("bodies_7d") == 7 and not stores_bodies("metadata_only")
    assert set(RETENTION_PRESETS) == {"metadata_only", "bodies_7d", "bodies_30d", "bodies_90d"}


async def test_retention_sweep_deletes_old_bodies_and_marks_the_row():
    service = _service(retention_preset="bodies_7d")
    old, new = T0 - timedelta(days=30), T0
    await service.ingest(TENANT, [from_report(TENANT, _report("old", "a", ["b"], at=old)),
                                  from_report(TENANT, _report("new", "a", ["b"], at=new, text="Different."))],
                         source="report")
    report = await service.apply_retention(TENANT, now=T0 + timedelta(hours=1))
    assert report["bodies_deleted"] == 1 and report["complete"] is True
    old_row = await service.get(TENANT, "old")
    assert old_row["payload_stored"] is False and old_row["payload_retention"] == "expired_by_preset"
    assert (await service.get(TENANT, "new"))["payload_stored"] is True
    with pytest.raises(PayloadUnavailable):
        await service.open_payload(TENANT, "old", actor_id="u")
    again = await service.apply_retention(TENANT, now=T0 + timedelta(hours=1))
    assert again["bodies_deleted"] == 0


async def test_retention_sweep_resumes_and_reaches_old_rows_past_the_scan_cap():
    service = _service(retention_preset="bodies_7d")
    recent = [from_report(TENANT, _report(f"n{i}", "a", ["b"], at=T0 - timedelta(hours=i), text=f"Recent {i}."))
              for i in range(5)]
    old = [from_report(TENANT, _report(f"o{i}", "a", ["b"], at=T0 - timedelta(days=40 + i), text=f"Old {i}."))
           for i in range(3)]
    await service.ingest(TENANT, recent + old, source="report")
    first = await service.apply_retention(TENANT, now=T0, batch=2, max_rows=4)
    assert first["complete"] is False and first["cursor"] == 4
    second = await service.apply_retention(TENANT, now=T0, batch=2, cursor=first["cursor"])
    assert second["complete"] is True and second["cursor"] is None
    assert first["bodies_deleted"] + second["bodies_deleted"] == 3
    assert [(await service.get(TENANT, f"o{i}"))["payload_stored"] for i in range(3)] == [False] * 3
    assert [(await service.get(TENANT, f"n{i}"))["payload_stored"] for i in range(5)] == [True] * 5
    again = await service.apply_retention(TENANT, now=T0)
    assert again["scanned"] == 5 and again["bodies_deleted"] == 0


async def _held_service(**hold):
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    placed = await lifecycle.place_hold(TENANT, reason="litigation", **hold)
    service = _service(retention_preset="bodies_7d", lifecycle=lifecycle)
    old = T0 - timedelta(days=30)
    await service.ingest(TENANT, [from_report(TENANT, _report("old", "a", ["b"], at=old))], source="report")
    return service, lifecycle, placed


async def test_a_resource_hold_keeps_expired_bodies_and_reports_them():
    service, lifecycle, placed = await _held_service(resource_type="agent_communication_payloads")
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_deleted"] == 0 and report["bodies_held"] == 1
    assert report["legal_holds"] == [placed["hold_id"]]
    row = await service.get(TENANT, "old")
    assert row["payload_stored"] is True and row.get("payload_retention") != "expired_by_preset"
    assert await service.payloads.get_body(TENANT, "old") is not None
    await lifecycle.release_hold(placed["hold_id"])
    released = await service.apply_retention(TENANT, now=T0)
    assert released["bodies_deleted"] == 1 and released["bodies_held"] == 0


async def test_a_tenant_wide_hold_keeps_bodies_and_translations():
    service, _, _ = await _held_service()
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_held"] == 1 and report["translations_held"] == 1
    assert report["bodies_deleted"] == 0 and report["translations_deleted"] == 0


async def test_a_translation_hold_keeps_translations_but_the_body_still_expires():
    service, _, _ = await _held_service(resource_type="agent_communication_translations")
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_deleted"] == 1 and report["translations_held"] == 1
    assert report["translations_deleted"] == 0


async def test_a_subject_hold_covers_only_rows_naming_the_subject():
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    await lifecycle.place_hold(TENANT, reason="litigation", resource_type="agent_communication_payloads",
                               subject_ref="agent:c")
    service = _service(retention_preset="bodies_7d", lifecycle=lifecycle)
    service.crosswalk_repo = FakeBindings({"a": "agent:a", "b": "agent:b", "c": "agent:c"})
    old = T0 - timedelta(days=30)
    await service.ingest(TENANT, [from_report(TENANT, _report("ab", "a", ["b"], at=old)),
                                  from_report(TENANT, _report("ac", "a", ["c"], at=old, text="Other."))],
                         source="report")
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_deleted"] == 1 and report["bodies_held"] == 1
    assert (await service.get(TENANT, "ab"))["payload_stored"] is False
    assert (await service.get(TENANT, "ac"))["payload_stored"] is True


async def test_another_tenants_hold_does_not_block_the_sweep():
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    await lifecycle.place_hold("other-tenant", reason="litigation")
    service = _service(retention_preset="bodies_7d", lifecycle=lifecycle)
    await service.ingest(TENANT, [from_report(TENANT, _report("old", "a", ["b"], at=T0 - timedelta(days=30)))],
                         source="report")
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_deleted"] == 1 and report["bodies_held"] == 0


async def _cache_translation(service, observation_id, target="fr"):
    from shared.agent_communication.contracts import Translation

    row = await service.get(TENANT, observation_id)
    return await service.translator.cache.save(TENANT, observation_id, Translation(
        source_observation_id=observation_id, source_digest=row["payload_digest"], target_language=target,
        method="translation_model", model_version="m-1"), "Bonjour.")


async def test_a_translation_released_from_its_hold_is_deleted_by_a_later_sweep():
    service, lifecycle, placed = await _held_service(resource_type="agent_communication_translations")
    await _cache_translation(service, "old")
    first = await service.apply_retention(TENANT, now=T0)
    assert first["bodies_deleted"] == 1 and first["translations_held"] == 1 and first["complete"] is True
    row = await service.get(TENANT, "old")
    assert row["payload_stored"] is False and row["translations_pending"] is True
    held = await service.apply_retention(TENANT, now=T0)
    assert held["translations_held"] == 1 and held["translations_deleted"] == 0
    await lifecycle.release_hold(placed["hold_id"])
    released = await service.apply_retention(TENANT, now=T0)
    assert released["translations_deleted"] == 1 and released["translations_held"] == 0
    assert (await service.get(TENANT, "old"))["translations_pending"] is False
    assert await service.translator.cache.get(TENANT, row["payload_digest"], "fr") is None


async def test_a_subject_hold_on_one_observation_keeps_a_translation_shared_by_digest():
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    placed = await lifecycle.place_hold(TENANT, reason="litigation",
                                        resource_type="agent_communication_translations", subject_ref="agent:c")
    service = _service(retention_preset="bodies_7d", lifecycle=lifecycle)
    service.crosswalk_repo = FakeBindings({"a": "agent:a", "b": "agent:b", "c": "agent:c"})
    old = T0 - timedelta(days=30)
    # Bob's message (a -> b) is unheld; Alice's (a -> c) is held. Same words, same digest.
    await service.ingest(TENANT, [from_report(TENANT, _report("bob", "a", ["b"], at=old, text="Same words.")),
                                  from_report(TENANT, _report("alice", "a", ["c"], at=old, text="Same words."))],
                         source="report")
    cached = await _cache_translation(service, "bob")
    report = await service.apply_retention(TENANT, now=T0)
    assert report["bodies_deleted"] == 2 and report["translations_deleted"] == 0
    assert report["translations_held"] == 2
    assert await service.translator.cache.get(TENANT, cached["payload_digest"], "fr") is not None
    await lifecycle.release_hold(placed["hold_id"])
    released = await service.apply_retention(TENANT, now=T0)
    assert released["translations_deleted"] == 1
    assert await service.translator.cache.get(TENANT, cached["payload_digest"], "fr") is None


async def test_concurrent_uses_of_one_translation_both_reach_its_lineage():
    service = _service()
    await service.ingest(TENANT, [from_report(TENANT, _report(o, "a", ["b"], text="Same words."))
                                  for o in ("m1", "m2", "m3")], source="report")
    cached = await _cache_translation(service, "m1")
    # Both callers hold the same stale snapshot (lineage ["m1"]).
    snapshot = dict(cached)
    await asyncio.gather(service.translator.cache.remember_use(dict(snapshot), "m2"),
                         service.translator.cache.remember_use(dict(snapshot), "m3"))
    row = await service.translator.cache.get(TENANT, cached["payload_digest"], "fr")
    assert sorted(row["observation_ids"]) == ["m1", "m2", "m3"]


async def test_rendering_a_cached_translation_records_the_observation_for_erasure():
    service = _service()
    await service.ingest(TENANT, [from_report(TENANT, _report("bob", "a", ["b"], text="Same words.")),
                                  from_report(TENANT, _report("alice", "b", ["a"], text="Same words."))],
                         source="report")
    cached = await _cache_translation(service, "bob")
    assert cached["observation_ids"] == ["bob"]
    view = await service.render(TENANT, "alice", actor_id="u", target_language="fr")
    assert view["decoded_content"]["translation"]["text"] == "Bonjour."
    row = await service.translator.cache.get(TENANT, cached["payload_digest"], "fr")
    assert row["observation_ids"] == ["bob", "alice"]


async def test_a_retried_ingest_restores_a_body_lost_after_the_row_was_written(monkeypatch):
    service = _service()
    report = from_report(TENANT, _report("m1", "a", ["b"], text="Keep this body."))
    real_save = service.payloads.save

    async def failing(*args, **kwargs):
        raise RuntimeError("payload store down")

    monkeypatch.setattr(service.payloads, "save", failing)
    with pytest.raises(RuntimeError):
        await service.ingest(TENANT, [report], source="report")
    monkeypatch.setattr(service.payloads, "save", real_save)
    with pytest.raises(PayloadUnavailable):
        await service.open_payload(TENANT, "m1", actor_id="u")
    out = await service.ingest(TENANT, [report], source="report")
    assert out["duplicate"] == ["m1"] and out["bodies_restored"] == ["m1"]
    opened = await service.open_payload(TENANT, "m1", actor_id="u")
    assert base64.b64decode(opened["payload_base64"]) == b"Keep this body."
    again = await service.ingest(TENANT, [report], source="report")
    assert again["bodies_restored"] == []


async def test_analyse_stores_interpretations_and_reviews_survive_reanalysis():
    service = _service()
    reports = [from_report(TENANT, _report(f"m{i}", "a" if i % 2 else "b", ["c"], text="same payload",
                                           at=T0 + timedelta(minutes=i))) for i in range(4)]
    await service.ingest(TENANT, reports, source="report")
    snapshot = await service.analyse(TENANT)
    assert snapshot["interpretations_saved"] >= 1 and snapshot["stats"]["payload_clusters"] == 1
    assert set(snapshot["cited_observation_ids"]) >= {"m0", "m1", "m2", "m3"}
    assert (await service.latest_analysis(TENANT))["analysis_run_id"] == snapshot["analysis_run_id"]
    iid = snapshot["interpretation_ids"][0]
    reviewed = await service.review_interpretation(TENANT, iid, verdict="wrong", reviewer="analyst-1", note="template")
    assert reviewed["review_state"] == "wrong" and reviewed["reviews"][0]["note"] == "template"
    with pytest.raises(ReviewError):
        await service.review_interpretation(TENANT, iid, verdict="malicious", reviewer="analyst-1")
    with pytest.raises(LookupError):
        await service.review_interpretation("tenant-2", iid, verdict="correct", reviewer="x")
    await service.analyse(TENANT)
    after = await service.interpretations.get(TENANT, iid)
    assert after["review_state"] == "wrong" and len(after["reviews"]) == 1
    assert after["detail"]["review_calibration"] == 0.5
    assert [r["interpretation_id"] for r in await service.list_interpretations(TENANT, review_state="wrong")] == [iid]


async def test_render_shows_stored_interpretations_in_their_own_layer():
    service = _service()
    reports = [from_report(TENANT, _report(f"m{i}", "a" if i % 2 else "b", ["c"], text="same payload"))
               for i in range(3)]
    await service.ingest(TENANT, reports, source="report")
    await service.analyse(TENANT)
    rendered = await service.render(TENANT, "m0", actor_id="u")
    assert "structural_cluster" in {i["method"] for i in rendered["interpretation"]}
    assert all(i["layer"] == "interpretation" for i in rendered["interpretation"])


def _client(monkeypatch, service, permissions):
    monkeypatch.setattr(routes, "get_service", lambda: service)
    app = FastAPI()

    @app.middleware("http")
    async def tenant(request, call_next):
        request.state.tenant = TenantContext(tenant_id=TENANT, user_id="u-1", role=Role.EDITOR,
                                             permissions=list(permissions))
        return await call_next(request)

    app.include_router(routes.router)
    return TestClient(app)


def test_analysis_review_and_retention_routes(monkeypatch):
    service = _service()
    client = _client(monkeypatch, service, ("read", "write", "agent_behavior"))
    body = {"reports": [_report(f"m{i}", "a" if i % 2 else "b", ["c"], text="same payload") for i in range(3)]}
    assert client.post("/v1/agent-communications/observations", json=body).status_code == 200
    assert client.get("/v1/agent-communications/analysis").status_code == 404
    run = client.post("/v1/agent-communications/analysis").json()
    assert client.get("/v1/agent-communications/analysis").json()["analysis_run_id"] == run["analysis_run_id"]
    listed = client.get("/v1/agent-communications/interpretations?method=structural_cluster").json()
    iid = listed["interpretations"][0]["interpretation_id"]
    assert client.get("/v1/agent-communications/interpretations?method=nope").status_code == 422
    ok = client.post(f"/v1/agent-communications/interpretations/{iid}/review", json={"verdict": "partly"})
    assert ok.status_code == 200 and ok.json()["review_state"] == "partly"
    assert client.post(f"/v1/agent-communications/interpretations/{iid}/review",
                       json={"verdict": "malicious"}).status_code == 422
    assert client.post("/v1/agent-communications/interpretations/aci_missing/review",
                       json={"verdict": "correct"}).status_code == 404
    assert client.post("/v1/agent-communications/retention/apply").status_code == 403
    admin = _client(monkeypatch, service, ("admin",))
    assert admin.post("/v1/agent-communications/retention/apply").json()["preset"] == "bodies_30d"
    reader = _client(monkeypatch, service, ("read",))
    assert reader.post("/v1/agent-communications/analysis").status_code == 403


def test_new_tables_are_erased_with_the_observations_they_cite():
    tables = tables_of(AGENT_COMMUNICATION_SPECS)
    assert {"agent_communication_interpretations", "agent_communication_analyses"} <= set(tables)


def test_interpretation_lineage_covers_every_member_beyond_the_display_sample():
    rows = [_row(f"m{i:03d}", f"a{i % 3}", ["b"], digest="same", at=T0 + timedelta(seconds=10 * i))
            for i in range(40)]
    cluster = analysis.structural_clusters(rows)[0]
    assert len(cluster["evidence_refs"]) == analysis.MAX_EVIDENCE_REFS
    assert cluster["lineage_refs"] == sorted(r["observation_id"] for r in rows)
    assert "agent_communication_interpretations" in tables_of(AGENT_COMMUNICATION_SPECS)
    spec = {child.table: field for parent in AGENT_COMMUNICATION_SPECS for child, field in parent.children}
    assert spec["agent_communication_interpretations"] == "lineage_refs"


def test_inferred_swarm_lineage_includes_the_whole_cluster_it_rests_on():
    rows = [_row(f"m{i:03d}", ["x", "y"][i % 2], ["z"], digest="same", run=f"r{i % 2}",
                 at=T0 + timedelta(minutes=i)) for i in range(30)]
    swarm = next(s for s in analysis.analyse(rows).swarms if s["basis"] == "inferred")
    assert set(swarm["interpretation"]["lineage_refs"]) == {r["observation_id"] for r in rows}
    assert len(swarm["interpretation"]["evidence_refs"]) <= analysis.MAX_EVIDENCE_REFS


async def test_snapshot_and_interpretations_cite_uncited_members_for_erasure():
    service = _service()
    reports = [from_report(TENANT, _report(f"m{i:03d}", f"a{i % 3}", ["b"], text="identical payload",
                                           at=T0 + timedelta(seconds=10 * i))) for i in range(40)]
    await service.ingest(TENANT, reports, source="report")
    snapshot = await service.analyse(TENANT)
    last = "m039"
    assert last in snapshot["cited_observation_ids"]
    found = await service.interpretations.for_observation(TENANT, last)
    assert any(i["method"] == "structural_cluster" for i in found)


def test_covert_signals_hold_counts_never_the_captured_words():
    signals = analysis.covert_text_signals("pay the рaypal invoice and the bаnk")
    assert signals["mixed_script_words"] == 2
    assert all(isinstance(v, int) for v in signals.values())


def test_lockstep_pairs_are_bounded_in_a_burst():
    rows = [_row(f"m{i:04d}", f"a{i % 2}", ["b"], at=T0 + timedelta(microseconds=i)) for i in range(2_000)]
    pairs = analysis._lockstep_pairs(rows)
    assert list(pairs) == [("a0", "a1")]
    # At most LOCKSTEP_MAX_REFS_PER_PAIR hits, each citing both participants.
    refs = pairs[("a0", "a1")]
    assert analysis.LOCKSTEP_MAX_REFS_PER_PAIR <= len(refs) <= 2 * analysis.LOCKSTEP_MAX_REFS_PER_PAIR



def test_a_cluster_from_many_senders_is_linked_without_every_pair():
    import tracemalloc

    rows = [_row(f"m{i:04d}", f"a{i:04d}", ["z"], digest="same", at=T0 + timedelta(seconds=5 * i))
            for i in range(600)]
    tracemalloc.start()
    result = analysis.analyse(rows)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    swarm = next(s for s in result.swarms if s["basis"] == "inferred")
    assert set(swarm["members"]) == {r["sender"] for r in rows}
    assert set(swarm["interpretation"]["lineage_refs"]) == {r["observation_id"] for r in rows}
    assert peak < 40 * 1024 * 1024


def test_a_declared_swarm_cites_the_observations_that_declare_it():
    rows = [_row("t1", "a", ["tool:search"], run="r1"), _row("t2", "b", ["tool:fetch"], run="r1")]
    result = analysis.analyse(rows)
    declared = next(s for s in result.swarms if s["basis"] == "declared_tree")
    assert declared["members"] == ["a", "b"]
    assert declared["lineage_refs"] == ["t1", "t2"]
    assert {"t1", "t2"} <= set(result.lineage())


def test_a_timing_swarm_cites_an_observation_of_each_participant():
    rows = []
    for i in range(3):
        at = T0 + timedelta(minutes=i)
        rows += [_row(f"alice{i}", "alice", ["tool:search"], run=f"ra{i}", at=at),
                 _row(f"bob{i}", "bob", ["tool:fetch"], run=f"rb{i}", at=at + timedelta(milliseconds=100))]
    result = analysis.analyse(rows)
    swarm = next(s for s in result.swarms if s["basis"] == "inferred")
    assert swarm["members"] == ["alice", "bob"]
    lineage = set(swarm["interpretation"]["lineage_refs"])
    assert {"alice0", "alice1", "alice2"} <= lineage and {"bob0", "bob1", "bob2"} <= lineage
    assert {"alice0", "bob0"} <= set(result.lineage())


def test_many_agents_on_one_shared_resource_are_linked_without_every_pair():
    import tracemalloc

    rows = [_row(f"w{i:04d}", f"a{i:04d}", ["store"], channel="shared_resource", resource="doc-1", op="write",
                 at=T0 + timedelta(seconds=10 * i)) for i in range(600)]
    tracemalloc.start()
    result = analysis.analyse(rows)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    swarm = next(s for s in result.swarms if s["basis"] == "inferred")
    assert set(swarm["members"]) == {r["sender"] for r in rows}
    assert peak < 40 * 1024 * 1024

# ── 3.6 Pattern Discovery kinds ────────────────────────────────────────────

def test_communication_kinds_are_registered_and_capped():
    assert COMMUNICATION_KINDS <= set(PATTERN_KINDS)
    assert all(CONFIDENCE_CAPS[k] <= 0.65 for k in COMMUNICATION_KINDS)


def _discover(comms, *, baseline=None, kinds=None):
    return run_discovery(TENANT, [], baseline=baseline or {}, kinds=kinds or sorted(COMMUNICATION_KINDS),
                         communications=comms)


def test_opaque_messages_followed_by_the_same_tool_call():
    comms = []
    for i, (s, r) in enumerate([("a", "w1"), ("b", "w2"), ("a", "w1")]):
        at = T0 + timedelta(minutes=20 * i)
        comms.append(_row(f"o{i}", s, [r], decode="opaque", kind="encrypted", shape="base64_like", at=at,
                          resolved=(s, r)))
        comms.append(_row(f"t{i}", r, ["tool:transfer_funds"], channel="tool_call", at=at + timedelta(minutes=1),
                          resolved=(r,)))
    result = _discover(comms)
    pats = [r for r in result.records if r["kind"] == KIND_AGENT_OPAQUE_EXCHANGE]
    assert len(pats) == 1
    assert pats[0]["confidence"] <= CONFIDENCE_CAPS[KIND_AGENT_OPAQUE_EXCHANGE]
    assert "agent:w1" in pats[0]["affected_entity_keys"]


def test_new_peer_contact_learns_first_then_reports():
    first = [_row("m1", "a", ["b"], resolved=("a", "b"))]
    learned = _discover(first)
    assert not [r for r in learned.records if r["kind"] == KIND_AGENT_NEW_PEER]
    baseline = learned.apply_to_baseline({})
    assert baseline["agent_peer_pairs"] == ["agent:a|agent:b"]
    second = [_row("m2", "a", ["b"], resolved=("a", "b")), _row("m3", "a", ["c"], resolved=("a", "c"))]
    result = _discover(second, baseline=baseline)
    pats = [r for r in result.records if r["kind"] == KIND_AGENT_NEW_PEER]
    assert len(pats) == 1 and "agent:c" in pats[0]["affected_entity_keys"]


class _CommReader:
    def __init__(self, rows):
        self.rows = rows

    async def list_for_tenant(self, tenant_id, *, limit=100, **kwargs):
        return [r for r in self.rows if r["tenant_id"] == tenant_id][:limit]


def _comm_service(monkeypatch, rows):
    from config.settings import settings
    from intelligence.pattern_discovery.service import PatternDiscoveryService

    import dataclasses

    monkeypatch.setattr(settings, "tenant_surface_communication", dataclasses.replace(
        settings.tenant_surface_communication, agent_communications_enabled=True))

    class _NoEvents:
        async def query_events(self, tenant_id, filters, limit=100):
            return []

    return PatternDiscoveryService(event_reader=_NoEvents(), communication_reader=_CommReader(rows))


async def test_a_communication_only_run_persists_the_learned_peer_pairs(monkeypatch):
    now = datetime.now(timezone.utc)
    service = _comm_service(monkeypatch, [_row("m1", "a", ["b"], at=now - timedelta(minutes=5), resolved=("a", "b"))])
    await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS))
    baseline = await service.baselines.get(TENANT)
    assert baseline["agent_peer_pairs"] == ["agent:a|agent:b"]
    service._communication_reader.rows.append(
        _row("m2", "a", ["c"], at=now - timedelta(minutes=1), resolved=("a", "c")))
    out = await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS))
    peers = [p for p in await service.registry.scan(TENANT) if p.get("kind") == KIND_AGENT_NEW_PEER]
    assert len(peers) == 1 and "agent:c" in peers[0]["affected_entity_keys"]
    assert out["coverage"]["communications"]["rows"] == 2


async def test_communication_reads_respect_the_run_window(monkeypatch):
    now = datetime.now(timezone.utc)
    rows = [_row("old", "a", ["b"], at=now - timedelta(days=30)), _row("new", "a", ["b"], at=now - timedelta(minutes=1))]
    service = _comm_service(monkeypatch, rows)
    got, coverage = await service._read_communications(TENANT, 100, 24)
    assert [r["observation_id"] for r in got] == ["new"]
    assert coverage["outside_window"] == 1 and coverage["window_hours"] == 24


async def test_a_run_without_agent_behavior_neither_reads_nor_creates_communication_patterns(monkeypatch):
    now = datetime.now(timezone.utc)
    rows = [_row(f"m{i}", "hub", [f"w{i}"], at=now - timedelta(seconds=60 - 3 * i), resolved=("hub",))
            for i in range(9)]
    service = _comm_service(monkeypatch, rows)
    out = await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS), communication_allowed=False)
    assert out["coverage"]["communications"] == {"store": "not_authorized", "rows": 0}
    assert not [p for p in await service.registry.scan(TENANT) if p.get("kind") in COMMUNICATION_KINDS]
    assert set(COMMUNICATION_KINDS) <= set(out["coverage"]["aging"]["skipped_kinds"])


async def test_communication_patterns_are_hidden_from_a_reader_without_agent_behavior(monkeypatch):
    from intelligence.pattern_discovery import registry as reg

    now = datetime.now(timezone.utc)
    rows = [_row(f"m{i}", "hub", [f"w{i}"], at=now - timedelta(seconds=60 - 3 * i), resolved=("hub",))
            for i in range(9)]
    service = _comm_service(monkeypatch, rows)
    await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS))
    fanout = next(p for p in await service.registry.scan(TENANT) if p.get("kind") == KIND_AGENT_FANOUT)
    reg.set_communication_visibility(False)
    try:
        assert await service.get_pattern(TENANT, fanout["pattern_id"]) is None
        assert not [p for p in await service.registry.scan(TENANT) if p.get("kind") in COMMUNICATION_KINDS]
        assert await service.registry.for_entity(TENANT, "agent:hub") == []
        assert await service.registry.mutate(TENANT, fanout["pattern_id"], lambda r: r) is None
    finally:
        reg.set_communication_visibility(True)
    assert (await service.get_pattern(TENANT, fanout["pattern_id"])) is not None


def _composite_members():
    from intelligence.pattern_discovery.contracts import KIND_SEQUENCE, RawPattern

    agents = ["agent_ref:secret-a", "agent_ref:secret-b", "agent_ref:secret-c", "agent_ref:secret-d"]

    def raw(kind, title):
        return RawPattern(kind=kind, signature={"t": title}, title=title, summary=title,
                          affected_entities=agents, evidence=[], occurrence_count=3,
                          first_observed_at=T0, last_observed_at=T0, risk_categories=["agentic"])

    return raw(KIND_AGENT_FANOUT, "Message fan-out burst from agent_ref:secret-a"), raw(KIND_SEQUENCE, "a → b → c")


@pytest.mark.parametrize("comm_from_earlier_run", [False, True])
def test_a_composite_with_a_communication_member_is_communication_derived(comm_from_earlier_run):
    from intelligence.pattern_discovery.detectors.cross_domain import correlate
    from intelligence.pattern_discovery.detectors.frame import DetectorConfig
    from intelligence.pattern_discovery.engine import _raw_from_record

    comm, other = _composite_members()
    if comm_from_earlier_run:  # rebuilt from its stored record, as cross-run correlation does
        comm = _raw_from_record({"kind": comm.kind, "title": comm.title, "affected_entity_keys": comm.affected_entities})
        patterns, current = [other, comm], 1
    else:
        patterns, current = [comm, other], 2
    out = correlate(patterns, ["p1", "p2"], DetectorConfig(), [0.5, 0.5], current_count=current).patterns
    assert len(out) == 1 and out[0].communication_derived
    _, plain = _composite_members()
    from intelligence.pattern_discovery.contracts import KIND_TEMPORAL_BURST

    burst = plain.__class__(**{**plain.__dict__, "kind": KIND_TEMPORAL_BURST, "signature": {"t": "burst"}})
    assert not correlate([plain, burst], ["p1", "p2"], DetectorConfig(), [0.5, 0.5]).patterns[0].communication_derived


async def test_composites_of_communication_patterns_are_hidden_without_agent_behavior():
    from intelligence.pattern_discovery import registry as reg
    from intelligence.pattern_discovery.contracts import KIND_CROSS_DOMAIN

    repo = reg.PatternRegistryRepository()
    await repo.insert("cd1", {"pattern_id": "cd1", "tenant_id": TENANT, "kind": KIND_CROSS_DOMAIN,
                              "communication_derived": True, "affected_entity_keys": ["agent_ref:secret-a"],
                              "title": "3 entities linked", "status": "surfaced"})
    await repo.insert("cd2", {"pattern_id": "cd2", "tenant_id": TENANT, "kind": KIND_CROSS_DOMAIN,
                              "communication_derived": False, "affected_entity_keys": ["user:u1"],
                              "title": "plain", "status": "surfaced"})
    reg.set_communication_visibility(False)
    try:
        assert [p["pattern_id"] for p in await repo.scan(TENANT)] == ["cd2"]
        assert await repo.get(TENANT, "cd1") is None
    finally:
        reg.set_communication_visibility(True)
    assert {p["pattern_id"] for p in await repo.scan(TENANT)} == {"cd1", "cd2"}


async def test_pattern_notifications_never_name_communication_derived_patterns(monkeypatch):
    from intelligence.pattern_discovery import feed
    from journeys.notification_intelligence import inbox

    sent = []

    async def capture(tenant_id, **kwargs):
        sent.append(kwargs)
        return kwargs

    monkeypatch.setattr(inbox, "create_inbox_notification", capture)
    surfaced = [
        {"kind": KIND_AGENT_FANOUT, "status": "surfaced", "severity": "critical",
         "title": "Message fan-out burst from agent_ref:secret-agent"},
        {"kind": "cross_domain", "communication_derived": True, "status": "surfaced", "severity": "high",
         "title": "Linked: Message fan-out burst from agent_ref:secret-agent"},
        {"kind": "sequence", "status": "surfaced", "severity": "high", "title": "checkout → refund"},
    ]
    await feed.notify_new_patterns(TENANT, surfaced, run_id="r1")
    body = sent[0]["body"]
    assert "secret-agent" not in body and "secret-agent" not in sent[0]["title"]
    assert "checkout → refund" in body and "2 agent communication patterns" in body


def test_merging_a_communication_duplicate_protects_the_target_until_it_is_withdrawn():
    from intelligence.pattern_discovery import registry as reg

    target = {"pattern_id": "p-seq", "kind": "sequence", "communication_derived": False,
              "affected_entity_keys": ["user:u1"], "affected_entity_count": 1, "occurrence_count": 2,
              "evidence_fingerprint": "f1", "status": "surfaced"}
    dup = {"pattern_id": "p-fan", "kind": KIND_AGENT_FANOUT, "communication_derived": True,
           "affected_entity_keys": ["agent_ref:secret-agent"], "occurrence_count": 3, "evidence_fingerprint": "f2"}
    merged = reg.merge_duplicate(target, dup)
    assert "agent_ref:secret-agent" in merged["affected_entity_keys"]
    assert merged["communication_derived"] is True
    reg.set_communication_visibility(False)
    try:
        assert reg._visible([merged]) == []
    finally:
        reg.set_communication_visibility(True)
    # Re-detection rebuilds the record from the ordinary detection and re-folds the duplicate.
    fresh = {**target, "evidence_fingerprint": "f1", "run_ids": ["r2"], "last_run_id": "r2",
             "created_at": "2026-12-01T00:00:00+00:00", "review_history": []}
    redetected = reg.merge_redetection(merged, fresh)
    assert redetected["communication_derived"] is True
    withdrawn = reg.remove_duplicate(merged, "p-fan")
    assert withdrawn["communication_derived"] is False
    assert "agent_ref:secret-agent" not in withdrawn["affected_entity_keys"]


async def test_a_run_never_writes_back_a_pair_removed_while_it_ran(monkeypatch):
    from intelligence.pattern_discovery.erasure import _erase_peer_pairs, subject_keys

    now = datetime.now(timezone.utc)
    service = _comm_service(monkeypatch, [_row("m1", "a", ["b"], at=now - timedelta(minutes=5), resolved=("a", "b"))])
    await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS))
    service._communication_reader.rows.append(_row("m2", "a", ["c"], at=now - timedelta(minutes=1), resolved=("a", "c")))
    original_get = service.baselines.get

    async def get_then_erase(tenant_id):
        snapshot = await original_get(tenant_id)  # the run's start-of-run copy still holds a|b
        await _erase_peer_pairs(tenant_id, subject_keys(frozenset({"b"})))
        return snapshot

    monkeypatch.setattr(service.baselines, "get", get_then_erase)
    await service.run(TENANT, kinds=sorted(COMMUNICATION_KINDS))
    assert (await original_get(TENANT))["agent_peer_pairs"] == ["agent:a|agent:c"]


def test_message_fanout_burst():
    comms = [_row(f"m{i}", "hub", [f"w{i}"], at=T0 + timedelta(seconds=3 * i), resolved=("hub",)) for i in range(9)]
    result = _discover(comms)
    pats = [r for r in result.records if r["kind"] == KIND_AGENT_FANOUT]
    assert len(pats) == 1 and pats[0]["occurrence_count"] == 9


def test_a_dense_sender_is_scanned_in_linear_time():
    # Many messages from one sender inside one window, all to one recipient:
    # no pattern, and the window is advanced with rolling counts, not rescanned.
    import time

    def timed(n):
        comms = [_row(f"m{i}", "hub", ["w"], at=T0 + timedelta(milliseconds=5 * i), resolved=("hub", "w"))
                 for i in range(n)]
        from intelligence.pattern_discovery.detectors import communications as det

        messages = det._messages(comms)
        best, out = None, None
        for _ in range(3):  # best of three keeps scheduler noise out of the ratio
            start = time.perf_counter()
            out = det._fanout(messages)
            took = time.perf_counter() - start
            best = took if best is None else min(best, took)
        return best, out

    small, out = timed(2_000)
    large, _ = timed(16_000)
    assert out == []
    assert large < max(small, 0.002) * 20  # 8x the messages, far from 64x the time


def test_new_peer_contact_indexes_the_baseline_once_for_many_senders():
    # Many senders with no prior contacts against a full baseline: no pattern,
    # and the baseline is indexed once rather than rescanned per sender.
    import gc
    import time

    from intelligence.pattern_discovery.detectors import communications as det

    def timed(n):
        frame = SimpleNamespace(baseline={"agent_peer_pairs": [f"known{i}|peer{i}" for i in range(n)]})
        messages = [(T0, f"fresh{i}", f"other{i}", {}) for i in range(n)]
        best, out = None, None
        for _ in range(5):  # best of five keeps scheduler noise out of the ratio
            start = time.perf_counter()
            out, _learned = det._new_peers(frame, messages)
            took = time.perf_counter() - start
            best = took if best is None else min(best, took)
        return best, out

    # Sizes large enough that the small run is not a few milliseconds of noise.
    # A collector pause or a busy shared runner can stretch one measurement
    # window, so the comparison gets up to three independent windows with the
    # collector paused. The bound stays at 24x: a per-sender baseline rescan is
    # ~64x at 8x the input and fails every window.
    ratios = []
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(3):
            small, out = timed(2_000)
            large, _ = timed(16_000)
            assert out == []
            ratios.append(large / max(small, 0.002))
            if ratios[-1] < 24:
                break
    finally:
        if was_enabled:
            gc.enable()
    assert ratios[-1] < 24, ratios  # 8x the input, far from 64x the time


def test_new_peer_contact_counts_known_peers_for_refs_containing_the_separator():
    from intelligence.pattern_discovery.detectors import communications as det

    frame = SimpleNamespace(baseline={"agent_peer_pairs": ["a|b|old1", "a|b|old2", "a|other"]})
    out, _ = det._new_peers(frame, [(T0, "a|b", "new", {"observation_id": "o1"}),
                                    (T0, "a", "old-peer-of-a", {"observation_id": "o2"})])
    by_sender = {p.signature["sender"]: p for p in out}
    assert by_sender["a|b"].baseline == {"known_peers": 2}
    assert by_sender["a"].baseline == {"known_peers": 3}


def test_opaque_messages_after_a_long_tool_history_are_matched_in_log_time():
    # Every tool call precedes every opaque message, so none can follow one:
    # each message seeks its first eligible call instead of rescanning them all.
    # Comparisons are counted rather than timed, so a busy machine changes nothing.
    from intelligence.pattern_discovery.detectors import communications as det

    compared = 0

    class Counted(datetime):
        """The moment of a message. Counts each comparison with the moment of a call."""

    def counting(name):
        def compare(self, other):
            nonlocal compared
            compared += 1
            return getattr(datetime, name)(self, other)
        return compare

    for name in ("__lt__", "__le__", "__gt__", "__ge__", "__eq__"):
        setattr(Counted, name, counting(name))

    n = 4_000
    calls = [_row(f"t{i}", "w", ["tool:transfer_funds"], channel="tool_call", at=T0 + timedelta(seconds=i),
                  resolved=("w",)) for i in range(n)]
    late = T0 + timedelta(days=1)
    opaque = [_row(f"o{i}", "a", ["w"], decode="opaque", kind="encrypted", shape="base64_like",
                   at=late + timedelta(seconds=i), resolved=("a", "w")) for i in range(n)]
    rows = calls + opaque
    messages = [(Counted.combine(at.date(), at.timetz()), *rest) for at, *rest in det._messages(rows)]
    assert det._opaque_exchanges(None, rows, messages) == []
    assert n <= compared <= n * (n.bit_length() + 1)       # a rescan of the calls would need n * n


def test_the_fanout_window_keeps_the_burst_with_the_most_recipients():
    comms = [_row(f"a{i}", "hub", [f"w{i % 3}"], at=T0 + timedelta(seconds=i), resolved=("hub",)) for i in range(30)]
    comms += [_row(f"b{i}", "hub", [f"x{i}"], at=T0 + timedelta(hours=1, seconds=2 * i), resolved=("hub",))
              for i in range(9)]
    pats = [r for r in _discover(comms).records if r["kind"] == KIND_AGENT_FANOUT]
    assert len(pats) == 1 and pats[0]["occurrence_count"] == 9
    assert {f"agent_ref:x{i}" for i in range(9)} <= set(pats[0]["affected_entity_keys"])


def test_shared_resource_write_read_chain():
    comms = []
    for i in range(3):
        at = T0 + timedelta(hours=i)
        comms.append(_row(f"w{i}", "a", [], channel="shared_resource", resource="kv://handoff", op="write", at=at))
        comms.append(_row(f"r{i}", "b", [], channel="shared_resource", resource="kv://handoff", op="read",
                          at=at + timedelta(minutes=2)))
    result = _discover(comms)
    pats = [r for r in result.records if r["kind"] == KIND_AGENT_RESOURCE_CHAIN]
    assert len(pats) == 1 and set(pats[0]["affected_entity_keys"]) == {"agent_ref:a", "agent_ref:b"}


@pytest.mark.parametrize("read_revision,expected", [("new", 1), ("old", 0)])
def test_a_read_counts_as_a_hand_off_only_for_the_revision_written(read_revision, expected):
    comms = [_row("w0", "a", [], channel="shared_resource", resource="kv://handoff", op="write", at=T0)]
    comms[0]["resource_revision"] = "old"
    for i in range(3):
        at = T0 + timedelta(hours=i + 1)
        write = _row(f"w{i + 1}", "a", [], channel="shared_resource", resource="kv://handoff", op="write", at=at)
        read = _row(f"r{i}", "b", [], channel="shared_resource", resource="kv://handoff", op="read",
                    at=at + timedelta(minutes=2))
        write["resource_revision"], read["resource_revision"] = "new", read_revision
        comms += [write, read]
    pats = [r for r in _discover(comms).records if r["kind"] == KIND_AGENT_RESOURCE_CHAIN]
    # "old" was written once, hours before the reads: no read took a newer writer's data.
    assert len(pats) == expected


def test_no_communications_leaves_the_learned_pairs_alone():
    baseline = update_baseline({"agent_peer_pairs": ["x|y"]}, token_rates={}, ngram_rates=None, signatures={},
                               field_profiles={}, group_events={}, motif_counts=None, attribute_degree={},
                               agent_peer_pairs=None)
    assert baseline["agent_peer_pairs"] == ["x|y"]
    result = _discover([])
    assert result.baseline_delta["agent_peer_pairs"] is None


def test_agent360_section_lists_communication_patterns():
    record = {"kind": KIND_AGENT_FANOUT, "status": "surfaced", "pattern_id": "p1",
              "affected_entity_keys": ["agent:hub"], "title": "t", "confidence": 0.5}
    section = agent_section("agent:hub", [record])
    assert [p["pattern_id"] for p in section["communication_patterns"]] == ["p1"]


# ── 3.6 finding observations ───────────────────────────────────────────────

def test_finding_cites_dark_channels_and_off_roster_contacts():
    snapshot = {
        "dark_channels": [{"sender": "a", "recipient": "b", "messages": 3, "opaque_reasons": {"encrypted": 3},
                           "sender_agent_entity_id": "agent:a", "recipient_agent_entity_id": "agent:b",
                           "observation_ids": ["d1", "d2", "d3"]}],
        "contacts": [{"sender": "a", "recipient": "z", "off_roster": True, "authority": "denied",
                      "coverage": "recipient_outside_coverage", "messages": 1, "root_run_id": "r1",
                      "sender_agent_entity_id": "agent:a", "recipient_agent_entity_id": None,
                      "roster_evidence_ref": "declared_tree:r1", "initiation_evidence_ref": "m9"},
                     {"sender": "q", "recipient": "z", "off_roster": True, "sender_agent_entity_id": "agent:q",
                      "roster_evidence_ref": "declared_tree:r2", "initiation_evidence_ref": "m8"}],
    }
    observations = _communication_observations(snapshot, ["agent:a"])
    kinds = sorted(o["kind"] for o in observations)
    assert kinds == ["contact_outside_recorded_roster", "unexplained_opaque_exchange"]
    by_kind = {o["kind"]: o for o in observations}
    assert by_kind["unexplained_opaque_exchange"]["label"] == "unexplained"
    assert by_kind["contact_outside_recorded_roster"]["label"] == "unusual"
    assert {r["id"] for r in by_kind["contact_outside_recorded_roster"]["evidence_refs"]} == {"m9", "declared_tree:r1"}
    finding = build_finding(tenant_id=TENANT, principal_entity_id="person-1", timeline={"rows": []}, lineage=None,
                            signals_by_agent={"agent:a": []}, completeness={"agent_communication": "available"},
                            communication=snapshot)
    hyp = {h["hypothesis_id"] for h in finding["competing_hypotheses"]}
    assert {"unexplained_opaque_exchange:encrypted_by_design",
            "contact_outside_recorded_roster:contact_beyond_task"} <= hyp
    assert finding["verdict"] is None and all(h["state"] == "open" for h in finding["competing_hypotheses"])


async def test_on_postgres_lineage_is_unioned_atomically_from_stale_snapshots():
    import os
    import uuid

    url = os.getenv("AGENT_COMMUNICATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENT_COMMUNICATION_TEST_DATABASE_URL not set")
    asyncpg = pytest.importorskip("asyncpg")
    from actions.agent_communication.translation import TranslationCacheRepository
    from shared.agent_communication.contracts import Translation

    pool = await asyncpg.create_pool(url, min_size=1, max_size=3)
    tenant = f"tenant-pg-{uuid.uuid4().hex[:8]}"
    try:
        cache = TranslationCacheRepository()
        cache._pool = pool
        saved = await cache.save(tenant, "m1", Translation(
            source_observation_id="m1", source_digest="d" * 64, target_language="fr", method="translation_model",
            model_version="m-1"), "Bonjour.")
        stale = dict(saved)
        await asyncio.gather(cache.remember_use(dict(stale), "m2"), cache.remember_use(dict(stale), "m3"))
        again = await cache.remember_use(dict(stale), "m2")  # already present: unchanged
        row = await cache.get(tenant, "d" * 64, "fr")
        assert sorted(row["observation_ids"]) == ["m1", "m2", "m3"]
        assert sorted(again["observation_ids"]) == ["m1", "m2", "m3"]
        other = TranslationCacheRepository()
        other._pool = pool
        assert (await other.remember_use({**stale, "tenant_id": "someone-else"}, "m9")).get("observation_ids") == ["m1"]
        assert "m9" not in (await cache.get(tenant, "d" * 64, "fr"))["observation_ids"]
    finally:
        await pool.execute("DELETE FROM agent_communication_translations WHERE tenant_id = $1", tenant)
        await pool.close()


def test_graph_motifs_never_take_agent_communication_edges_or_shared_resources():
    """Motifs persist participant ids as ordinary patterns, so communication
    edges (and the SharedResource vertices they create) stay out of their input
    even when the caller could read them."""
    from intelligence.pattern_discovery.graph import tenant_graph_edges
    from shared.graph.graph import _COMMUNICATION_GRAPH_ACCESS, Edge, Vertex, VertexType

    class _G:
        def __init__(self):
            self.vertices = [Vertex(vertex_type="User", vertex_id=f"u{i}", properties={"tenant_id": TENANT})
                             for i in range(3)]
            self.vertices.append(Vertex(vertex_type=VertexType.SHARED_RESOURCE, vertex_id="res1",
                                        properties={"tenant_id": TENANT}))
            self.edges = [
                Edge(edge_type="REFERRED", from_vertex_id="u0", to_vertex_id="u1", properties={"tenant_id": TENANT}),
                Edge(edge_type="MESSAGED", from_vertex_id="u1", to_vertex_id="u2",
                     properties={"tenant_id": TENANT, "provenance": "agent_communication"}),
                Edge(edge_type="WROTE", from_vertex_id="u2", to_vertex_id="res1", properties={"tenant_id": TENANT}),
            ]

        async def get_edges_for_tenant(self, tenant_id, limit=1000, **kw):
            return list(self.edges), False

        async def get_vertices_for_tenant(self, tenant_id, limit=1000, **kw):
            return list(self.vertices)

    token = _COMMUNICATION_GRAPH_ACCESS.set(True)  # a caller with agent_behavior access
    try:
        edges, cov = asyncio.run(tenant_graph_edges(TENANT, graph=_G()))
    finally:
        _COMMUNICATION_GRAPH_ACCESS.reset(token)
    assert [e["type"] for e in edges] == ["REFERRED"]
    assert cov["communication_edges_excluded"] == 2
    assert cov["vertices"] == 3
