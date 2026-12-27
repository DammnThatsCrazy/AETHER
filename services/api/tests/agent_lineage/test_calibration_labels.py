"""Calibration labels (C4): seeded corpus, automated labels, human outranks both."""
from __future__ import annotations

import pytest

from actions.agent_lineage import calibration as C
from actions.agent_lineage.repository import InMemoryLineageRepository
from tests.agent_lineage.test_lineage_service import _service


def test_the_seed_corpus_is_balanced_and_never_perfect():
    corpus = C.seed_corpus(principals=120, seed=3)
    points = corpus["points"]
    assert len(points) == 120 and sum(p["confirmed"] for p in points) == 60
    report = C.calibration_report(human=[], automated=[], seeded=points)
    best = max(r["f1"] for r in report["by_source"]["seeded"]["results"] if r["f1"])
    assert 0.5 < best < 1.0  # overlapping behaviour: no threshold is perfect
    assert report["label_basis"] == "seeded" and report["calibrated"] is False
    # Deterministic for a seed.
    assert C.seed_corpus(principals=120, seed=3)["points"][5]["signals"] == points[5]["signals"]


def _summary(events, denied=0):
    return {"activity": {"event_count": events, "denied_event_count": denied}}


def test_automated_labels_need_volume_and_unambiguous_evidence():
    assert C.automated_label(_summary(10), {"revoked_agent_activity": 5}) is None  # too little evidence
    assert C.automated_label(_summary(80), {"revoked_agent_activity": 1}) is True
    assert C.automated_label(_summary(80), {"out_of_scope_execution_rate": 0.4}) is True
    assert C.automated_label(_summary(80), {"authority_failure_rate": 0.0, "out_of_scope_execution_rate": 0.0,
                                           "revoked_agent_activity": 0}) is False
    assert C.automated_label(_summary(80, denied=2), {"authority_failure_rate": 0.0}) is None
    # Some denials but no clear signal either way: no label.
    assert C.automated_label(_summary(80), {"authority_failure_rate": 0.05}) is None
    # Shared infrastructure, tool repetition and similar behaviour are not inputs.
    assert C.automated_label(_summary(80), {"tool_fanout": 500, "provider_fanout": 1,
                                           "authority_failure_rate": 0.02}) is None


def test_the_report_prefers_human_then_human_plus_automated_then_seeded():
    pos = [{"signals": {"authority_failure_rate": 0.3}, "confirmed": True}] * 60
    neg = [{"signals": {"authority_failure_rate": 0.01}, "confirmed": False}] * 60
    seeded = C.seed_corpus(principals=120, seed=3)["points"]
    assert C.calibration_report(human=pos + neg, automated=[], seeded=seeded)["label_basis"] == "human"
    mixed = C.calibration_report(human=pos[:20] + neg[:20], automated=pos[:40] + neg[:40], seeded=seeded)
    assert mixed["label_basis"] == "human_and_automated" and mixed["calibrated"] is False
    report = C.calibration_report(human=pos + neg, automated=[], seeded=seeded)
    assert report["calibrated"] is True and report["recommended_threshold"] is not None


async def test_automated_labels_are_written_from_lineage_and_never_become_verdicts():
    from actions.agent_lineage import synthetic as S

    fixture = S.build_fixture(300)
    service = _service(InMemoryLineageRepository(), fixture)
    await service.reconcile(S.TENANT)
    C.CalibrationLabelRepository()._store.clear()  # noqa: SLF001
    counts = await service.generate_automated_labels(S.TENANT)
    assert counts["written"] + counts["skipped_ambiguous"] >= 1
    rows = await C.CalibrationLabelRepository().find_many(filters={"tenant_id": S.TENANT}, limit=100)
    assert all(r["source"] == "automated" and r["label"] in ("malicious", "benign") for r in rows)
    # The engine's verdicts (the only source of confirmed malice) are untouched.
    assert await service._adjudication_loader(S.TENANT) == {}
    report = await service.calibration(S.TENANT)
    assert report["label_counts"]["automated"] == len(rows)


def test_replay_deployed_policy_preserves_population_gate_and_revocations():
    from intelligence.risk360.fanout_calibration import replay_policy

    def point(name, label, count, revoked):
        return dict(tenant_id="t", source="human", principal=name, confirmed=label, agent_count=count,
                    signals=dict(authority_failure_rate=0, out_of_scope_execution_rate=0,
                                 revoked_agent_activity=revoked))

    def replay(points):
        return replay_policy([("2026-02-01T00:00:00Z", points)], tenant_id="t", source="human")[0]

    assert replay([point("small", True, 4, 1)])["tp"] == 1
    small = point("b", True, 4, 0)
    small["signals"]["authority_failure_rate"] = 0.99
    cases = [point("a", True, 5, 1), small, point("c", False, 5, 1),
             point("d", False, 5, 0), point("e", None, 5, 0), point("f", True, 5, None)]
    row = replay(cases)
    assert all(row[k] == 1 for k in ("tp", "fp", "tn", "fn"))
    assert row["false_positive_rate"] == row["false_negative_rate"] == 0.5
    assert row["excluded"] == 2 and not row["sufficient"]
    assert replay([])["false_positive_rate"] is None
    for more in [cases[0], dict(cases[0], tenant_id="other"), dict(cases[0], source="seeded")]:
        with pytest.raises(ValueError):
            replay([*cases, more])
    with pytest.raises(ValueError, match="duplicate replay"):
        replay_policy([("2026-02-01T00:00:00Z", cases), ("2026-01-31T19:00:00-05:00", cases)],
                      tenant_id="t", source="human")


def test_four_seed_histories_exclude_current_period_from_variance():
    from intelligence.risk360.fanout_calibration import replay_policy

    cohorts = [(f"2026-0{i+1}-01T00:00:00Z", C.seed_corpus(principals=160, seed=11+i)["points"])
               for i in range(4)]
    rows = replay_policy(reversed(cohorts), tenant_id=C.SEED_TENANT, source="seeded")
    assert rows == replay_policy(cohorts, tenant_id=C.SEED_TENANT, source="seeded")
    assert all(row["sufficient"] and row["positives"] == row["negatives"] == 80 for row in rows)
    assert [(r["fp"], r["fn"]) for r in rows] == [(16, 2), (12, 3), (11, 4), (14, 2)]
    assert rows[1]["prior"]["false_negative_rate"]["variance"] is None
    assert rows[-1]["prior"]["false_positive_rate"]["variance"] == pytest.approx(0.0007291666666666668)
    assert rows[-1]["prior"]["false_negative_rate"]["variance"] == pytest.approx(0.00010416666666666667)
