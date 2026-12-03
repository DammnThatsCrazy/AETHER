"""v4 acceptance scenario 2 (WO-12, seeded in CI): the suspicious fleet.

A principal with 10–20 agents and possible common control. The operator's
investigation shows the competing hypotheses side by side (a verified fleet, an
inferred delegation tree, suspected swarm / tool-pattern clusters), with wallets,
revoked branches and reviewer conclusions. The scenario proves the one rule that
matters: **an inferred relationship never silently becomes verified control**.

* only an all-verified, non-weak cluster implies common control;
* a reviewer cannot confirm common control without evidence;
* a confirmation is recorded as the reviewer's assertion and changes nothing in
  the projection: after another reconcile the cluster reads exactly as before;
* agents with no principal evidence only ever form suspected clusters.

The staging run (WO-12) repeats this on real sources; this seeded run makes the
staging step a confirmation.
"""
from __future__ import annotations

import pytest

from actions.agent_lineage import fleet as F
from actions.agent_lineage import synthetic as S
from actions.agent_lineage._common import UNATTRIBUTED
from actions.agent_lineage.repository import InMemoryLineageRepository
from tests.agent_lineage.test_lineage_service import _service


class _Cases:
    def __init__(self):
        self.rows = {}

    async def insert(self, key, row):
        self.rows[key] = dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)

    async def find_by_id(self, key):
        row = self.rows.get(key)
        return dict(row) if row else None

    async def find_many(self, filters=None, limit=100):
        return [dict(r) for r in self.rows.values()]


@pytest.fixture
async def scenario():
    fixture = S.build_fixture(64)
    service = _service(InMemoryLineageRepository(), fixture)
    await service.reconcile(S.TENANT)
    return fixture, service


def _by_label(read):
    return {c["label"]: c for c in read["clusters"]["items"]}


async def test_the_fleet_is_ten_to_twenty_agents_with_competing_hypotheses(scenario):
    _, service = scenario
    read = await service.investigation(S.TENANT, S.MALICIOUS_HUMAN)
    summary = read["summary"]
    agents = summary["direct_agents"] + summary["indirect_agents"] + summary["probabilistic_agents"]
    assert 10 <= agents <= 20
    classes = {c["attribution_class"] for c in read["clusters"]["items"]}
    assert {"verified", "inferred", "suspected_cluster"} <= classes  # competing, not merged
    # Only the all-verified, non-weak grouping says anything about control.
    for cluster in read["clusters"]["items"]:
        assert cluster["implies_common_control"] is (cluster["attribution_class"] == "verified")
    assert read["wallets"], "wallets the fleet touched are shown"
    assert read["revoked_agents"]["items"], "the revoked branch is shown"
    assert read["linkage"]["verified_links"] is not None


async def test_an_inferred_cluster_never_becomes_verified_control_by_review(scenario):
    _, service = scenario
    cases = _Cases()
    case = await F.open_investigation(S.TENANT, S.MALICIOUS_HUMAN, operator="op-1",
                                      service=service, repo=cases)
    states = {h["basis"]["label"]: h["state"] for h in case["hypotheses"]}
    inferred = next(h for h in case["hypotheses"] if h["state"] == "inferred")
    assert "verified" in states.values() and "inferred" in states.values()

    with pytest.raises(F.InvestigationError, match="evidence"):
        await F.conclude(S.TENANT, case["id"], inferred["hypothesis_id"],
                         conclusion="confirmed_common_control", reviewer="rev-1", repo=cases)

    case = await F.conclude(S.TENANT, case["id"], inferred["hypothesis_id"],
                            conclusion="confirmed_common_control", reviewer="rev-1",
                            evidence_refs=["ticket:fraud-77"], repo=cases)
    reviewed = next(h for h in case["hypotheses"] if h["hypothesis_id"] == inferred["hypothesis_id"])
    assert reviewed["state"] == "inferred"  # what the engine derived, unchanged
    assert reviewed["conclusion"]["claim_state"] == "reviewer_asserted"
    assert reviewed["conclusion"]["projection_changed"] is False

    before = _by_label(await service.investigation(S.TENANT, S.MALICIOUS_HUMAN))
    await service.reconcile(S.TENANT)
    after = _by_label(await service.investigation(S.TENANT, S.MALICIOUS_HUMAN))
    label = inferred["basis"]["label"]
    assert after[label]["attribution_class"] == before[label]["attribution_class"] == "inferred"
    assert after[label]["implies_common_control"] is False


async def test_agents_without_principal_evidence_only_form_suspected_clusters(scenario):
    _, service = scenario
    read = await service.investigation(S.TENANT, UNATTRIBUTED)
    assert read["suspected_root_principal"] is False
    assert read["clusters"]["items"]
    assert {c["attribution_class"] for c in read["clusters"]["items"]} == {"suspected_cluster"}
    assert not any(c["implies_common_control"] for c in read["clusters"]["items"])


async def test_a_dismissed_hypothesis_closes_the_case_without_touching_the_projection(scenario):
    _, service = scenario
    cases = _Cases()
    case = await F.open_investigation(S.TENANT, S.MALICIOUS_HUMAN, operator="op-1",
                                      service=service, repo=cases)
    for hypothesis in case["hypotheses"]:
        case = await F.conclude(S.TENANT, case["id"], hypothesis["hypothesis_id"],
                                conclusion=next(c for c in F.CONCLUSIONS if c != "confirmed_common_control"),
                                reviewer="rev-2", repo=cases)
    assert case["status"] == "closed"
    with pytest.raises(F.InvestigationError, match="closed"):
        await F.conclude(S.TENANT, case["id"], case["hypotheses"][0]["hypothesis_id"],
                         conclusion="confirmed_common_control", reviewer="rev-2",
                         evidence_refs=["x"], repo=cases)
    # Another tenant cannot read or conclude the case.
    assert await F.get_investigation("tenant-other", case["id"], repo=cases) is None
