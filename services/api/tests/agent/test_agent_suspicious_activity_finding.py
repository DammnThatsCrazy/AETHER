"""WO-13 decision 7: a suspicious-activity finding shows evidence and hypotheses, never a verdict."""
from __future__ import annotations

import pytest

from actions.agent_attribution import finding as F
from actions.agent_attribution import timeline as T

TENANT = "t1"
PERSON = "person-1"
AGENT = "agent-claude"


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, key):
        return self.rows.get(key)

    async def insert(self, key, row):
        self.rows[key] = dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)

    async def delete(self, key):
        return self.rows.pop(key, None) is not None

    async def replace_if_matches(self, key, row, tenant_id, expected):
        current = self.rows.get(key)
        if current is None or current.get("tenant_id") != tenant_id:
            return False
        if any(current.get(k) != v for k, v in expected.items()):
            return False
        self.rows[key] = dict(row)
        return True

    async def find_many(self, filters=None, limit=100, offset=0, sort_by=None, sort_order="desc"):
        rows = [r for r in self.rows.values()
                if not filters or all(r.get(k) == v for k, v in filters.items())]
        if sort_by:
            rows.sort(key=lambda r: str(r.get(sort_by)), reverse=sort_order == "desc")
        return rows[offset:offset + limit]


class _Lineage:
    def __init__(self, read=None, fail=False):
        self.read, self.fail = read or {}, fail

    async def investigation(self, tenant_id, principal):
        if self.fail:
            raise TimeoutError("lineage down")
        return {"principal_entity_id": principal, **self.read}


class _Signals:
    def __init__(self, rows):
        self.rows = rows

    async def list_by_subject(self, tenant_id, kind, subject_id, limit=50):
        return [r for r in self.rows if r["subject_id"] == subject_id]


def _rows():
    return [
        {"row_id": "r1", "agent_entity_id": AGENT, "task_ref": "task-1", "kind": "task", "link": "proven",
         "occurred_at": "2026-12-01T00:00:00Z"},
        {"row_id": "r2", "agent_entity_id": AGENT, "task_ref": "task-1", "kind": "payment", "link": "proven",
         "observation_id": "obs-pay", "occurred_at": "2026-12-01T00:00:01Z"},
        {"row_id": "r3", "agent_entity_id": AGENT, "task_ref": "task-1", "kind": "nearby_record",
         "link": "near_in_time_not_linked", "observation_id": "obs-near", "related_observation_id": "obs-pay",
         "gap": "near in time"},
        {"row_id": "r4", "agent_entity_id": AGENT, "task_ref": "task-2", "kind": "order",
         "link": "reported_unverified", "observation_id": "obs-claim"},
    ]


def _patch_timeline(monkeypatch, rows, gaps=()):
    async def fake(tenant_id, reads, *, principal_entity_id=None, agent_entity_id=None, **_):
        return T.AgentTimeline(tenant_id, principal_entity_id, agent_entity_id, rows=list(rows), gaps=list(gaps),
                               unassigned_tasks=sum(g.get("count", 0) for g in gaps))

    monkeypatch.setattr(T, "build_agent_timeline", fake)


_SIGNAL = {"signal_id": "sig-1", "tenant_id": TENANT, "subject_kind": "agent", "subject_id": AGENT,
           "risk_dimension": "operational", "claim_state": "observed", "source": "agent_behavior.low_tool_success",
           "value": 0.3, "evidence_refs": [{"id": "evt-1", "type": "event", "source": "silver_agent_execution_facts"}]}


def _lineage_read():
    return {
        "summary": {"agent_count": 3}, "linkage": {"verified_links": 1},
        "clusters": {"items": [
            {"cluster_id": "cl-1", "kind": "shared_provider", "member_count": 2, "bases": ["provider"],
             "sample_agent_ids": [AGENT, "agent-other"], "implies_common_control": False},
            {"cluster_id": "cl-solo", "member_count": 1, "sample_agent_ids": [AGENT]},
        ]},
        "authority_boundary_crossings": {"items": [{"agent_entity_id": "agent-x", "authority_status": "out_of_scope"}]},
        "revoked_agents": {"items": [
            {"agent_entity_id": "agent-r1", "authority_status": "revoked", "active_state": "active"},
            {"agent_entity_id": "agent-r2", "authority_status": "revoked", "active_state": "inactive"},
        ]},
        "unresolved_agents": {"items": [{"agent_entity_id": "agent-u", "attribution_class": "unresolved"}]},
        "risk": {"assessment_level": "elevated", "triggered_signals": ["spawn_acceleration"],
                 "signals": {"spawn_acceleration": 4.0}},
        "common_tools": ["hyperliquid.cancel_order"], "common_providers": ["anthropic"], "wallets": [],
    }


async def _open(monkeypatch, *, rows=None, lineage=None, signals=(), repo=None):
    _patch_timeline(monkeypatch, _rows() if rows is None else rows)
    return await F.open_finding(TENANT, PERSON, opened_by="user-1", timeline_reads=object(),
                                lineage_service=lineage or _Lineage(_lineage_read()),
                                signal_repo=_Signals(list(signals)), repo=repo or _Repo())


async def test_finding_labels_only_unusual_or_unexplained_and_carries_no_verdict(monkeypatch):
    repo = _Repo()
    finding = await _open(monkeypatch, signals=[_SIGNAL], repo=repo)
    assert finding["state"] == "open" and finding["verdict"] is None and finding["stored"] is True
    assert {o["label"] for o in finding["observations"]} <= set(F.LABELS)
    assert finding["label"] == "unusual"
    kinds = {o["kind"]: o["label"] for o in finding["observations"]}
    assert kinds == {
        "risk_signal": "unusual", "authority_boundary_crossing": "unusual", "shared_infrastructure": "unusual",
        "fanout_indicator": "unusual", "unresolved_agent": "unexplained", "reported_unverified": "unexplained",
        "near_in_time_not_linked": "unexplained",
    }
    for observation in finding["observations"]:
        assert observation["evidence_refs"], observation
    # A one-member cluster and a revocation that took effect are not unusual.
    agents = {a for o in finding["observations"] for a in o["agents"]}
    assert "agent-r2" not in agents and "agent-r1" in agents
    # Every hypothesis is open and cites an observation that exists.
    ids = {o["observation_id"] for o in finding["observations"]}
    assert finding["competing_hypotheses"]
    for hypothesis in finding["competing_hypotheses"]:
        assert hypothesis["state"] == "open" and set(hypothesis["supporting_observations"]) <= ids
    # Each observation kind has at least two competing explanations.
    per_kind = {}
    for hypothesis in finding["competing_hypotheses"]:
        per_kind.setdefault(hypothesis["observation_kind"], []).append(hypothesis)
    assert all(len(v) >= 2 for v in per_kind.values())
    assert [a["row_id"] for a in finding["actions"]] == ["r1", "r2"]
    assert repo.rows[finding["finding_id"]]["tenant_id"] == TENANT
    assert "malicious" not in str(finding["observations"]).lower()


async def test_only_unexplained_observations_label_the_finding_unexplained(monkeypatch):
    finding = await _open(monkeypatch, lineage=_Lineage({}))
    assert finding["label"] == "unexplained"
    assert {o["kind"] for o in finding["observations"]} == {"reported_unverified", "near_in_time_not_linked"}


async def test_nothing_observed_is_not_stored_and_is_not_a_clearance(monkeypatch):
    repo = _Repo()
    finding = await _open(monkeypatch, rows=[_rows()[0]], lineage=_Lineage({}), repo=repo)
    assert finding["state"] == "nothing_observed" and finding["stored"] is False
    assert finding["verdict"] is None and "not a clearance" in finding["note"]
    assert not repo.rows


async def test_a_finding_says_when_tasks_were_left_out(monkeypatch):
    left_out = {"kind": "tasks_not_tied_to_one_person", "agent_entity_id": AGENT, "count": 3}

    async def open_with(rows, gaps):
        _patch_timeline(monkeypatch, rows, gaps)
        return await F.open_finding(TENANT, PERSON, opened_by="u1", timeline_reads=object(),
                                    lineage_service=_Lineage(), signal_repo=_Signals([]), repo=_Repo())

    quiet = await open_with([], [left_out])
    assert quiet["state"] == "nothing_observed" and quiet["unassigned_tasks"] == 3
    assert quiet["source_completeness"]["timeline"] == "partial:unassigned_tasks"
    assert "3 tasks" in quiet["note"] and "not a clearance" in quiet["note"]
    opened = await open_with(_rows(), [left_out])
    assert opened["unassigned_tasks"] == 3 and opened["gaps"] == [left_out]
    assert opened["source_completeness"]["timeline"] == "partial:unassigned_tasks"
    # Nothing left out: no count to explain, and the read is complete.
    clear = await open_with([], [])
    assert clear["unassigned_tasks"] == 0 and "tasks" not in clear["note"]


async def test_an_unreadable_lineage_is_listed_not_treated_as_empty(monkeypatch):
    finding = await _open(monkeypatch, lineage=_Lineage(fail=True))
    assert finding["source_completeness"]["lineage"] == "unavailable:TimeoutError"
    assert finding["source_completeness"]["risk_signals"] == "available"


async def test_signals_for_another_subject_or_tenant_are_ignored(monkeypatch):
    foreign = {**_SIGNAL, "signal_id": "sig-x", "tenant_id": "t2"}
    finding = await _open(monkeypatch, lineage=_Lineage({}), signals=[foreign])
    assert all(o["kind"] != "risk_signal" for o in finding["observations"])


async def test_malicious_needs_evidence_and_never_edits_observations(monkeypatch):
    repo = _Repo()
    finding = await _open(monkeypatch, signals=[_SIGNAL], repo=repo)
    before = finding["observations"]
    with pytest.raises(F.FindingError):
        await F.review_finding(TENANT, finding["finding_id"], conclusion="malicious", reviewer="user-1", repo=repo)
    with pytest.raises(F.FindingError):
        await F.review_finding(TENANT, finding["finding_id"], conclusion="guilty", reviewer="user-1",
                               evidence_refs=["x"], repo=repo)
    with pytest.raises(F.FindingError):
        await F.review_finding(TENANT, finding["finding_id"], conclusion="dismissed", reviewer="", repo=repo)
    reviewed = await F.review_finding(TENANT, finding["finding_id"], conclusion="malicious", reviewer="user-1",
                                      evidence_refs=["case-note-7"], note="confirmed with the person", repo=repo)
    assert reviewed["review"]["claim_state"] == "reviewer_asserted"
    assert reviewed["review"]["observations_changed"] is False
    assert reviewed["observations"] == before and reviewed["verdict"] is None
    assert reviewed["state"] == "concluded"
    again = await F.review_finding(TENANT, finding["finding_id"], conclusion="needs_more_evidence",
                                   reviewer="user-2", repo=repo)
    assert again["state"] == "open" and len(again["reviews"]) == 2


async def test_concurrent_reviews_both_persist(monkeypatch):
    """A reviewer who read a stale finding retries instead of overwriting another's conclusion."""
    repo = _Repo()
    finding = await _open(monkeypatch, repo=repo)
    fid = finding["finding_id"]
    stale = dict(repo.rows[fid])
    real_get = F._stored_finding
    reads = {"n": 0}

    async def first_read_is_stale(tenant_id, finding_id, *, repo=None):
        reads["n"] += 1
        if reads["n"] == 1:
            # Another reviewer concludes between this read and the write.
            current = repo.rows[fid]
            repo.rows[fid] = {**current, "reviews": [{"reviewer": "user-2", "conclusion": "dismissed"}],
                              "review_revision": 1}
            return dict(stale)
        return await real_get(tenant_id, finding_id, repo=repo)

    monkeypatch.setattr(F, "_stored_finding", first_read_is_stale)
    saved = await F.review_finding(TENANT, fid, conclusion="needs_more_evidence", reviewer="user-1", repo=repo)
    reviewers = [r["reviewer"] for r in repo.rows[fid]["reviews"]]
    assert reviewers == ["user-2", "user-1"] and saved["review_revision"] == 2


async def test_erasure_reads_every_page(monkeypatch):
    repo = _Repo()
    monkeypatch.setattr(F, "_ERASE_PAGE", 2)
    for i in range(5):
        repo.rows[f"asaf_{i}"] = {"id": f"asaf_{i}", "tenant_id": TENANT,
                                  "principal_entity_id": PERSON if i % 2 == 0 else "other"}
    assert await F.erase_findings(TENANT, [PERSON], repo=repo) == 3
    assert sorted(repo.rows) == ["asaf_1", "asaf_3"]


async def test_a_finding_saved_before_ownership_checks_hides_its_task_records(monkeypatch):
    """Its rows may be another person's work on a shared agent, so no read returns them."""
    repo = _Repo()
    opened = await _open(monkeypatch, signals=[_SIGNAL], repo=repo)
    key = opened["finding_id"]
    await F.review_finding(TENANT, key, conclusion="benign", reviewer="u1",
                           evidence_refs=["obs-near", "sig-1"], repo=repo)
    # New findings are built from checked timelines and stay whole.
    current = await F.get_finding(TENANT, key, repo=repo)
    assert current["actions"] and "obs-near" in str(current) and "task_records_withheld" not in current

    del repo.rows[key]["task_ownership_checked"]
    repo.rows[key]["gaps"] = [{"kind": "chain_role_missing", "task_ref": "task-9"}]
    stored = dict(repo.rows[key])
    [listed] = await F.list_findings(TENANT, principal_entity_id=PERSON, repo=repo)
    reviewed = await F.review_finding(TENANT, key, conclusion="needs_more_evidence", reviewer="u2", repo=repo)
    for shown in (await F.get_finding(TENANT, key, repo=repo), listed, reviewed):
        text = str(shown)
        assert not [ref for ref in ("task-1", "task-2", "task-9", "obs-pay", "obs-near", "obs-claim") if ref in text]
        assert shown["task_records_withheld"] is True and shown["actions"] == shown["gaps"] == []
        assert shown["source_completeness"]["timeline"] == "withheld:saved_before_ownership_check"
        # What did not come from tasks, and the reviewer's conclusion, stay.
        ids = {o["observation_id"] for o in shown["observations"]}
        assert {"risk_signal", "shared_infrastructure"} <= {o["kind"] for o in shown["observations"]}
        assert all(set(h["supporting_observations"]) <= ids for h in shown["competing_hypotheses"])
        assert shown["reviews"][0]["conclusion"] == "benign"
        assert shown["reviews"][0]["evidence_refs"] == ["sig-1"]
    # Hiding never edits the record, and neither does a later review.
    kept = repo.rows[key]
    assert [kept[k] for k in ("actions", "observations", "gaps")] == [
        stored[k] for k in ("actions", "observations", "gaps")]
    assert kept["reviews"][0]["evidence_refs"] == ["obs-near", "sig-1"]


async def test_findings_are_tenant_scoped(monkeypatch):
    repo = _Repo()
    finding = await _open(monkeypatch, repo=repo)
    assert await F.get_finding("t2", finding["finding_id"], repo=repo) is None
    with pytest.raises(LookupError):
        await F.review_finding("t2", finding["finding_id"], conclusion="dismissed", reviewer="u", repo=repo)
    assert await F.list_findings("t2", repo=repo) == []
    assert [f["finding_id"] for f in await F.list_findings(TENANT, principal_entity_id=PERSON, repo=repo)] == [
        finding["finding_id"]]


async def test_erasure_removes_findings_naming_the_subject(monkeypatch):
    repo = _Repo()
    await _open(monkeypatch, repo=repo)
    assert await F.erase_findings(TENANT, ["someone-else"], repo=repo) == 0
    assert await F.erase_findings("t2", [AGENT], repo=repo) == 0
    assert await F.erase_findings(TENANT, ["agent-u"], repo=repo) == 1 and not repo.rows
    await _open(monkeypatch, repo=repo)
    assert await F.erase_findings(TENANT, [PERSON], repo=repo) == 1 and not repo.rows


async def test_lineage_erase_subject_also_erases_findings(monkeypatch):
    from actions.agent_lineage import fleet
    from actions.agent_lineage.service import AgentLineageService

    calls = []

    async def fake_findings(tenant_id, refs, **_):
        calls.append((tenant_id, list(refs)))
        return 2

    async def fake_investigations(tenant_id, refs, **_):
        return 0

    class _LineageRepo:
        async def erase_subject(self, tenant_id, refs):
            return {"rows": 0}

    monkeypatch.setattr(F, "erase_findings", fake_findings)
    monkeypatch.setattr(fleet, "erase_investigations", fake_investigations)
    service = AgentLineageService.__new__(AgentLineageService)
    service._locks, service._engines, service._since_checkpoint, service._checkpoints = {}, {}, {}, None
    service.repo = _LineageRepo()
    counts = await service.erase_subject(TENANT, [PERSON])
    assert counts["suspicious_activity_findings"] == 2 and calls == [(TENANT, [PERSON])]


class _RouteTenant:
    def __init__(self, user_id=None, perms=("read", "write", "admin")):
        self.tenant_id, self.user_id, self.perms = TENANT, user_id, set(perms)

    def has_permission(self, perm):
        return perm in self.perms


def _route_client(monkeypatch, tenant):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from actions.agent_correlation import routes

    repo = _Repo()
    real_open = F.open_finding

    async def open_with_fakes(tenant_id, principal, *, opened_by, timeline_reads, **_):
        return await real_open(tenant_id, principal, opened_by=opened_by, timeline_reads=timeline_reads,
                               lineage_service=_Lineage(_lineage_read()), signal_repo=_Signals([_SIGNAL]), repo=repo)

    _patch_timeline(monkeypatch, _rows())
    monkeypatch.setattr(F, "open_finding", open_with_fakes)
    monkeypatch.setattr(F, "SuspiciousActivityFindingRepository", lambda: repo)
    monkeypatch.setattr(routes, "get_service", lambda: object())
    app = FastAPI()

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = tenant
        return await call_next(request)

    app.include_router(routes.router)
    return TestClient(app), routes.PREFIX


def test_routes_open_list_and_review_a_finding(monkeypatch):
    client, base = _route_client(monkeypatch, _RouteTenant(user_id="user-1"))
    opened = client.post(f"{base}/findings", json={"principal_entity_id": PERSON})
    assert opened.status_code == 200, opened.text
    finding = opened.json()
    assert finding["verdict"] is None and finding["opened_by"] == "user-1"
    fid = finding["finding_id"]
    assert client.get(f"{base}/findings/{fid}").json()["finding_id"] == fid
    assert [f["finding_id"] for f in client.get(f"{base}/findings", params={"principal_entity_id": PERSON})
            .json()["items"]] == [fid]
    assert client.get(f"{base}/findings/nope").status_code == 404
    no_evidence = client.post(f"{base}/findings/{fid}/review", json={"conclusion": "malicious"})
    assert no_evidence.status_code == 422
    assert client.post(f"{base}/findings/{fid}/review", json={"conclusion": "guilty"}).status_code == 422
    ok = client.post(f"{base}/findings/{fid}/review",
                     json={"conclusion": "malicious", "evidence_refs": ["case-note-7"]})
    assert ok.status_code == 200
    body = ok.json()
    assert body["review"]["claim_state"] == "reviewer_asserted" and body["observations"] == finding["observations"]


def test_review_needs_admin_and_a_named_person(monkeypatch):
    client, base = _route_client(monkeypatch, _RouteTenant(user_id=None))
    fid = client.post(f"{base}/findings", json={"principal_entity_id": PERSON}).json()["finding_id"]
    api_key = client.post(f"{base}/findings/{fid}/review", json={"conclusion": "dismissed"})
    assert api_key.status_code == 403
    client, base = _route_client(monkeypatch, _RouteTenant(user_id="user-1", perms=("read", "write")))
    fid = client.post(f"{base}/findings", json={"principal_entity_id": PERSON}).json()["finding_id"]
    assert client.post(f"{base}/findings/{fid}/review", json={"conclusion": "dismissed"}).status_code == 403
    client, base = _route_client(monkeypatch, _RouteTenant(user_id="user-1", perms=("read",)))
    assert client.post(f"{base}/findings", json={"principal_entity_id": PERSON}).status_code == 403


async def test_lineage_only_agents_have_their_risk_signals_read(monkeypatch):
    """An agent the lineage engine knows (an authority crossing) but that has no
    correlation task still contributes its Risk360 signals."""
    lineage_signal = {**_SIGNAL, "signal_id": "sig-x", "subject_id": "agent-x"}
    finding = await _open(monkeypatch, rows=[], signals=[lineage_signal])
    risk = [o for o in finding["observations"] if o["kind"] == "risk_signal"]
    assert risk and risk[0]["agents"] == ["agent-x"]
    assert finding["source_completeness"]["risk_signals"] == "available"


async def test_a_capped_signal_agent_set_is_disclosed(monkeypatch):
    many = {"active_agents": {"items": [{"agent_entity_id": f"agent-{i:03d}"}
                                        for i in range(F.MAX_AGENTS + 5)]}}
    monkeypatch.setattr(F, "MAX_ITEMS", F.MAX_AGENTS + 10)
    finding = await _open(monkeypatch, lineage=_Lineage(many), signals=[_SIGNAL])
    assert finding["source_completeness"]["risk_signals"] == "partial:agent_cap"


_COMM_SNAPSHOT = {
    "dark_channels": [{"sender": "a", "recipient": "b", "messages": 3, "opaque_reasons": {"encrypted": 3},
                       "sender_agent_entity_id": AGENT, "recipient_agent_entity_id": "agent-b",
                       "observation_ids": ["d1", "d2", "d3"]}],
    "contacts": [],
}


class _CommReader:
    def __init__(self):
        self.calls = 0

    async def latest(self, tenant_id):
        self.calls += 1
        return dict(_COMM_SNAPSHOT)


@pytest.mark.asyncio
async def test_communication_is_read_only_for_a_caller_holding_agent_behavior(monkeypatch):
    _patch_timeline(monkeypatch, _rows())
    kwargs = dict(opened_by="user-1", timeline_reads=object(), lineage_service=_Lineage(_lineage_read()),
                  signal_repo=_Signals([_SIGNAL]), repo=_Repo())
    allowed_reader, denied_reader = _CommReader(), _CommReader()
    allowed = await F.open_finding(TENANT, PERSON, communication_reader=allowed_reader, **kwargs)
    assert allowed_reader.calls == 1
    assert "unexplained_opaque_exchange" in {o["kind"] for o in allowed["observations"]}
    denied = await F.open_finding(TENANT, PERSON, communication_reader=denied_reader,
                                  communication_allowed=False, **kwargs)
    assert denied_reader.calls == 0
    assert denied["source_completeness"]["agent_communication"] == "not_authorized"
    assert not {o["kind"] for o in denied["observations"]} & F.COMMUNICATION_OBSERVATION_KINDS


def test_stored_communication_observations_are_hidden_from_a_caller_without_agent_behavior(monkeypatch):
    client, base = _route_client(monkeypatch, _RouteTenant(user_id="user-1"))
    finding = F.build_finding(tenant_id=TENANT, principal_entity_id=PERSON, timeline={"rows": []}, lineage=None,
                              signals_by_agent={AGENT: [_SIGNAL]},
                              completeness={"agent_communication": "available"}, communication=_COMM_SNAPSHOT)
    finding.update({"id": "asaf_comm", "finding_id": "asaf_comm", "opened_at": "2026-12-01T00:00:00Z"})
    F.SuspiciousActivityFindingRepository().rows["asaf_comm"] = finding

    seen = client.get(f"{base}/findings/asaf_comm").json()
    assert seen["source_completeness"]["agent_communication"] == "not_authorized"
    assert seen["communication_redacted"] is True
    kinds = {o["kind"] for o in seen["observations"]}
    assert kinds and not kinds & F.COMMUNICATION_OBSERVATION_KINDS
    hidden = {o["observation_id"] for o in finding["observations"]
              if o["kind"] in F.COMMUNICATION_OBSERVATION_KINDS}
    assert all(not set(h["supporting_observations"]) & hidden for h in seen["competing_hypotheses"])
    listed = client.get(f"{base}/findings").json()["items"]
    assert all(not {o["kind"] for o in f["observations"]} & F.COMMUNICATION_OBSERVATION_KINDS for f in listed)

    client, base = _route_client(monkeypatch, _RouteTenant(user_id="user-1",
                                                           perms=("read", "write", "admin", "agent_behavior")))
    F.SuspiciousActivityFindingRepository().rows["asaf_comm"] = finding
    full = client.get(f"{base}/findings/asaf_comm").json()
    assert "unexplained_opaque_exchange" in {o["kind"] for o in full["observations"]}


async def test_agent_communication_is_listed_as_disabled_when_its_feature_is_off(monkeypatch):
    from dataclasses import replace

    from config.settings import settings

    monkeypatch.setattr(settings, "tenant_surface_communication",
                        replace(settings.tenant_surface_communication, agent_communications_enabled=False))
    finding = await _open(monkeypatch)
    assert finding["source_completeness"]["agent_communication"] == "disabled"


async def test_agent_communication_is_listed_as_not_analysed_when_on_with_no_analysis(monkeypatch):
    from dataclasses import replace

    from config.settings import settings

    class _NoAnalysis:
        async def latest(self, tenant_id):
            return None

    monkeypatch.setattr(settings, "tenant_surface_communication",
                        replace(settings.tenant_surface_communication, agent_communications_enabled=True))
    _patch_timeline(monkeypatch, _rows())
    finding = await F.open_finding(TENANT, PERSON, opened_by="user-1", timeline_reads=object(),
                                   lineage_service=_Lineage(_lineage_read()), signal_repo=_Signals([]),
                                   repo=_Repo(), communication_reader=_NoAnalysis())
    assert finding["source_completeness"]["agent_communication"] == "not_analysed"
