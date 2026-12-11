"""WO-15 3.5 / 3.6 / 3.7b: structural analysis, pattern kinds, finding observations, review loop and retention."""
from __future__ import annotations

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
                    "observation_ids": ["m1", "m2"]}]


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


def test_message_fanout_burst():
    comms = [_row(f"m{i}", "hub", [f"w{i}"], at=T0 + timedelta(seconds=3 * i), resolved=("hub",)) for i in range(9)]
    result = _discover(comms)
    pats = [r for r in result.records if r["kind"] == KIND_AGENT_FANOUT]
    assert len(pats) == 1 and pats[0]["occurrence_count"] == 9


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
