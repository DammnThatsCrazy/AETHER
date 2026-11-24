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
