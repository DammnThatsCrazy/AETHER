"""Risk360 fan-out: scale is context; acceptance scenarios A, B and C."""
from __future__ import annotations

import pytest

from actions.agent_lineage import synthetic as S
from actions.agent_lineage._common import UNATTRIBUTED
from actions.agent_lineage.engine import LineageEngine
from intelligence.risk360.fanout import (
    assess_principal, fanout_signals, signals_from_assessment, temporal_profile,
)
from shared.agent_lineage import vocabulary as V


@pytest.fixture(scope="module", params=[1000, 10000])
def resolved(request):
    fixture = S.build_fixture(request.param)
    engine = LineageEngine(S.TENANT)
    S.load(engine, fixture)
    result = engine.resolve()
    return {s["principal_entity_id"]: s for s in result.summaries}, result.clusters


def _assess(resolved, principal):
    summaries, clusters = resolved
    return assess_principal(summaries[principal], clusters=clusters.get(principal, []))


def test_scenario_a_a_large_fast_deep_fleet_is_not_classified_as_fraud(resolved):
    assessment = _assess(resolved, S.LEGIT_HUMAN)
    assert assessment["assessment_level"] == "no_behavioral_indicators"
    assert assessment["triggered_signals"] == []
    assert assessment["segments"]["elevated_risk"] == 0
    # The scale is still visible, as context.
    assert assessment["signals"]["agent_spawn_velocity"] > 0
    assert assessment["signals"]["delegation_depth"] >= 3
    assert signals_from_assessment(resolved[0][S.LEGIT_HUMAN], assessment) == []


def test_scenario_b_a_malicious_swarm_is_elevated_on_behaviour_with_links_separated(resolved):
    summary = resolved[0][S.MALICIOUS_HUMAN]
    assessment = _assess(resolved, S.MALICIOUS_HUMAN)
    assert assessment["assessment_level"] == "elevated"
    assert "out_of_scope_execution_rate" in assessment["triggered_signals"]
    attribution = assessment["attribution"]
    assert attribution["verified_links"] > 0 and attribution["inferred_links"] > 0
    assert assessment["verified_external_effects"] > 0
    # Nothing is confirmed until an adjudication says so.
    assert assessment["segments"]["confirmed_abusive"] is None
    assert assessment["attribution_kinds"]["confirmed_malicious"] is None
    signals = signals_from_assessment(summary, assessment)
    assert signals and all(s.subject_id == S.MALICIOUS_HUMAN and s.score is None for s in signals)


def test_confirmed_activity_only_comes_from_an_explicit_adjudication(resolved):
    summaries, clusters = resolved
    assessment = assess_principal(
        summaries[S.MALICIOUS_HUMAN], clusters=clusters[S.MALICIOUS_HUMAN], confirmed_malicious_agents=200,
    )
    assert assessment["assessment_level"] == "confirmed_activity"
    assert assessment["segments"]["confirmed_abusive"] == 200


def test_scenario_c_shared_infrastructure_reports_a_suspected_cluster_only(resolved):
    summaries, clusters = resolved
    unattributed = summaries[UNATTRIBUTED]
    assert unattributed["verified_links"] == 0 and unattributed["inferred_links"] == 0
    assessment = assess_principal(unattributed, clusters=clusters[UNATTRIBUTED])
    assert assessment["attribution"]["verified_links"] == 0
    shared = [c for c in clusters[UNATTRIBUTED] if c["bases"][0]["basis"] == "shared_infrastructure"]
    assert shared
    for cluster in shared:
        assert cluster["attribution_class"] == "suspected_cluster"
        assert cluster["implies_common_control"] is False


def test_unknown_signals_stay_unknown_and_vocabulary_is_complete():
    summary = {"tenant_id": "t", "principal_entity_id": "p", "disclosure": {}}
    signals = fanout_signals(summary)
    assert tuple(signals) == V.FANOUT_RISK_SIGNALS
    assert all(value is None for value in signals.values())
    assessment = assess_principal(summary)
    assert assessment["assessment_level"] == "unknown"
    assert assessment["segments"]["attributable_agents"] is None


def test_size_alone_with_no_behavioural_evidence_cannot_trigger():
    summary = {
        "tenant_id": "t", "principal_entity_id": "p", "disclosure": {},
        "max_delegation_depth": 30,
        "activity": {
            "out_of_scope_agents": 0, "revoked_agents": 0,
            "agent_count": 100_000, "event_count": 10_000_000, "denied_event_count": 0,
            "wallet_count": 50_000, "tool_count": 900, "provider_count": 90, "transaction_count": 5_000_000,
            "max_direct_fanout": 50_000, "revoked_agent_activity": 0,
            "spawn_timeline": [[0, 100], [60, 100], [120, 20_000]], "bucket_seconds": 60.0,
        },
    }
    assessment = assess_principal(summary)
    assert assessment["triggered_signals"] == []
    assert assessment["assessment_level"] == "no_behavioral_indicators"
    assert assessment["temporal"]["acceleration"] == 200.0


def test_temporal_profile_compares_a_principal_to_its_own_history():
    profile = temporal_profile({"spawn_timeline": [[0, 10], [60, 10], [120, 10], [180, 500]], "bucket_seconds": 60.0})
    assert profile["baseline_agent_count"] == 10
    assert profile["current_agent_count"] == 500
    assert profile["historical_percentile"] == 1.0


def test_propagation_kinds_are_recorded_separately(resolved):
    kinds = {p["kind"] for p in _assess(resolved, S.MALICIOUS_HUMAN)["propagation"]}
    assert kinds == set(V.RISK_PROPAGATION_KINDS)


def test_the_producer_adapter_is_scoped_to_the_principal_and_stays_silent_on_clean_fleets(resolved):
    from intelligence.risk360.signals import KNOWN_PRODUCERS, adapt_producer_signal

    assert "agent_lineage_fanout" in KNOWN_PRODUCERS
    summaries, clusters = resolved

    def adapt(principal, kind="entity", subject=None):
        return adapt_producer_signal(
            "agent_lineage_fanout", {"summary": summaries[principal], "clusters": clusters[principal]},
            subject_kind=kind, subject_id=subject or principal, tenant_id=S.TENANT,
        )

    assert adapt(S.LEGIT_HUMAN) == []
    assert adapt(S.MALICIOUS_HUMAN)
    with pytest.raises(ValueError):
        adapt(S.MALICIOUS_HUMAN, kind="agent")
    with pytest.raises(ValueError):
        adapt(S.MALICIOUS_HUMAN, subject="human:someone-else")


def _hourly_summary(closed, current=(0, 0)):
    hours = [dict(start=i * 3600, events=n, denied=d) for i, (n, d) in enumerate([*closed, current])]
    return {
        "tenant_id": "tenant-calibration-seed", "principal_entity_id": "human:test",
        "disclosure": {"as_of": f"1970-01-01T{len(closed):02d}:30:00Z", "completeness": "complete", "truncated": False},
        "activity": {
            "agent_count": 5, "decision_hours": hours,
            "event_count": sum(row["events"] for row in hours),
            "denied_event_count": sum(row["denied"] for row in hours),
            "out_of_scope_agents": 0, "revoked_agent_activity": 0,
        },
    }


@pytest.mark.parametrize("prior,latest,current,basis,rate,flagged", [
    ((100, 0), (100, 6), (0, 0), "five_closed_hours", 0.012, False),
    ((100, 6), (100, 1), (500, 0), "five_closed_hours", 0.05, True),
    ((500, 0), (100, 9), (0, 0), "five_closed_hours", 0.004286, False),
    ((100, 1), (100, 12), (0, 0), "closed_onset", 0.12, True),
    ((100, 2), (100, 15), (0, 0), "closed_burst", 0.15, True),
    ((100, 0), (100, 0), (5, 5), "open_burst", 1.0, True),
    ((100, 0), (100, 0), (4, 4), "five_closed_hours", 0.0, False),
    ((100, 0), (100, 0), (50, 5), "open_onset", 0.1, True),
])
def test_denial_measurement(prior, latest, current, basis, rate, flagged):
    summary = _hourly_summary([prior] * 4 + [latest], current)
    assessment = assess_principal(summary)
    assert assessment["policy"]["authority_failure_basis"] == basis
    assert assessment["signals"]["authority_failure_rate"] == rate
    assert bool(assessment["triggered_signals"]) == flagged
    for signal in signals_from_assessment(summary, assessment):
        assert signal.detector_version == "agent_lineage_fanout/6"


@pytest.mark.parametrize("fault", ["legacy", "missing", "future", "partial", "invalid", "totals", "clock", "short"])
def test_unusable_windows_keep_cumulative_measurement(fault):
    summary = _hourly_summary([(5 if fault == "short" else 100, 0)] * 5)
    activity = summary["activity"]
    activity.update(event_count=1000, denied_event_count=80)
    hours = activity["decision_hours"]
    if fault == "legacy":
        del activity["decision_hours"]
    elif fault == "missing":
        hours[2]["events"] = 0
    elif fault == "future":
        hours[-1]["start"] += 3600
    elif fault == "partial":
        summary["disclosure"]["truncated"] = True
    elif fault == "invalid":
        hours[0]["denied"] = True
    elif fault == "totals":
        hours[0]["events"] = 1000
    elif fault == "clock":
        summary["disclosure"]["as_of"] = "invalid"
    assessment = assess_principal(summary)
    assert assessment["policy"]["authority_failure_basis"] == "cumulative"
    assert assessment["signals"]["authority_failure_rate"] == 0.08
    assert assessment["triggered_signals"] == ["authority_failure_rate"]


@pytest.mark.parametrize("seeds,expected", [
    (range(11, 15), (45, 9, 311, 275)),
    (range(200, 300), (1190, 153, 7847, 6810)),
    (range(500, 600), (1163, 138, 7862, 6837)),
])
def test_risk360_matches_closed_window_replay(seeds, expected):
    from collections import Counter
    from pathlib import Path
    from runpy import run_path

    generator = Path(__file__).resolve().parents[4] / "scripts" / "lineage_shadow_samples.py"
    cohort = run_path(str(generator))["cohort"]
    counts = Counter()
    for seed in seeds:
        for case in cohort(seed):
            windows = case["windows"]
            latest = windows[-1]
            summary = _hourly_summary([(row["events"], row["denied"]) for row in windows])
            summary["principal_entity_id"] = case["principal"]
            summary["activity"].update(agent_count=latest["agents"], out_of_scope_agents=latest["outOfScope"],
                                       revoked_agent_activity=latest["revoked"])
            result = assess_principal(summary)
            assert result["policy"]["authority_failure_basis"] in {"five_closed_hours", "closed_burst", "closed_onset"}
            counts[bool(result["triggered_signals"]), case["confirmed"]] += 1
    assert (counts[True, False], counts[False, True], counts[True, True], counts[False, False]) == expected


@pytest.mark.parametrize("older,recent,current,basis,flagged", [
    # Small fluctuations can be smoothed in either direction.
    (4, [6] * 5, (0, 0), "twenty_closed_hours", False),
    (6, [4] * 5, (0, 0), "twenty_closed_hours", True),
    (0, [6] * 5, (0, 0), "recent_shift", True),
    (0, [10, 0, 10, 0, 10], (0, 0), "recent_shift", True),
    (12, [0] * 5, (0, 0), "recent_shift", False),
    (0, [0, 0, 0, 0, 9], (0, 0), "closed_onset", True),
    (0, [0] * 5, (100, 9), "open_onset", True),
    (2, [0] * 5, (6, 5), "open_burst", True),
    (0, [0] * 5, (4, 4), "twenty_closed_hours", False),
])
def test_adaptive_history_changes_and_intermittent_activity(older, recent, current, basis, flagged):
    summary = _hourly_summary([(100, older)] * 15 + [(100, d) for d in recent], current)
    result = assess_principal(summary)
    assert result["policy"]["authority_failure_basis"] == basis
    assert bool(result["triggered_signals"]) == flagged


def test_sparse_history_and_direct_evidence_keep_their_guards():
    summary = _hourly_summary([(1, 0)] * 15 + [(100, 6)] * 5)
    assert assess_principal(summary)["policy"]["authority_failure_basis"] == "five_closed_hours"
    summary = _hourly_summary([(100, 0)] * 20)
    summary["activity"]["out_of_scope_agents"] = 1
    assert assess_principal(summary)["triggered_signals"] == ["out_of_scope_execution_rate"]
    summary["activity"].update(agent_count=2, revoked_agent_activity=1)
    assert assess_principal(summary)["triggered_signals"] == ["revoked_agent_activity"]
    summary["activity"]["decision_hours"][0]["start"] += 3600
    assert assess_principal(summary)["policy"]["authority_failure_basis"] == "cumulative"


def test_adaptive_policy_regression_on_paired_cohorts():
    from pathlib import Path
    from runpy import run_path

    cohort = run_path(str(Path(__file__).resolve().parents[4] / "scripts/lineage_shadow_samples.py"))["cohort"]
    total_fp = total_fn = 0
    for start, expected in [(200, (978, 151)), (500, (952, 142)), (800, (982, 160))]:
        fp = fn = positives = negatives = 0
        for seed in range(start, start + 100):
            for case in cohort(seed, extended=True):
                windows = case["windows"]
                latest = windows[-1]
                summary = _hourly_summary([(row["events"], row["denied"]) for row in windows])
                summary["activity"].update(agent_count=latest["agents"], out_of_scope_agents=latest["outOfScope"],
                                           revoked_agent_activity=latest["revoked"])
                assessment = assess_principal(summary)
                assert assessment["policy"]["authority_failure_basis"] not in {"unavailable", "cumulative"}
                flagged = bool(assessment["triggered_signals"])
                if case["confirmed"]:
                    positives += 1
                    fn += not flagged
                else:
                    negatives += 1
                    fp += flagged
        assert positives == negatives == 8000
        assert (fp, fn) == expected
        total_fp += fp
        total_fn += fn
    # Synthetic no-regression limits. External targets are gated separately.
    assert total_fp < 3554 and total_fn <= 459
    assert total_fn / 24000 < 0.02


@pytest.mark.parametrize("earlier,latest,current,basis,flagged", [
    ((0, 0), (0, 0), (15, 5), "cumulative", False),
    ((0, 0), (40, 12), (500, 0), "cumulative", False),
    ((0, 0), (40, 14), (500, 0), "sparse_closed_burst", True),
    ((1, 0), (5, 5), (0, 0), "sparse_closed_burst", True),
    ((1, 0), (1, 0), (10, 5), "sparse_open_burst", True),
    ((0, 0), (4, 4), (0, 0), "cumulative", False),
    ((0, 0), (4, 4), (4, 4), "sparse_open_pair", True),
    ((0, 0), (16, 5), (16, 5), "cumulative", False),
])
def test_sparse_hours_require_supported_burst_evidence(earlier, latest, current, basis, flagged):
    summary = _hourly_summary([earlier] * 4 + [latest], current)
    summary["activity"]["event_count"] += 1000
    result = assess_principal(summary)
    assert result["policy"]["authority_failure_basis"] == basis
    assert bool(result["triggered_signals"]) == flagged
    summary["activity"]["agent_count"] = 4
    assert not assess_principal(summary)["triggered_signals"]


@pytest.mark.parametrize("fault", ["truncated", "partial", "misaligned", "inconsistent", "missing", "long_gap"])
def test_sparse_burst_never_overrides_incomplete_or_inconsistent_history(fault):
    summary = _hourly_summary([(0, 0)] * (20 if fault == "long_gap" else 5), (10, 5))
    activity = summary["activity"]
    activity["event_count"] += 1000
    if fault == "truncated":
        summary["disclosure"]["truncated"] = True
    elif fault == "partial":
        summary["disclosure"]["completeness"] = "partial"
    elif fault == "misaligned":
        activity["decision_hours"][1]["start"] += 1
    elif fault == "inconsistent":
        activity["denied_event_count"] = 4
    elif fault == "missing":
        activity["decision_hours"].pop(0)
    result = assess_principal(summary)
    assert result["policy"]["authority_failure_basis"] == "cumulative"
    assert not result["triggered_signals"]


@pytest.fixture
def replay_snapshots(monkeypatch):
    from pathlib import Path
    from runpy import run_path
    import sys

    monkeypatch.setattr(sys, "path", list(sys.path))
    return run_path(str(Path(__file__).resolve().parents[4] / "scripts" / "lineage_policy_replay.py"))["replay"]


def _bundle(labels, source="seeded"):
    tenant = "tenant-calibration-seed"
    bundle = dict(tenant=tenant, source=source, trainingIds=[], risk=[])
    for index, label in enumerate(labels):
        snapshot = _hourly_summary([(0, 0)] * 5, (10, 5 if label else 0))
        snapshot["activity"]["event_count"] += 1000
        principal = f"human:private-{index}"
        snapshot["principal_entity_id"] = principal
        bundle["risk"].append(dict(principal=principal, source=source, tenant=tenant, summary=snapshot,
                                   confirmed=label, baselineTriggered=False))
    return bundle


def test_replay_counts_changes_and_keeps_trigger_sources_separate(replay_snapshots):
    bundle = _bundle([True, True, False, False, False, None])
    rows = bundle["risk"]
    rows[1]["summary"]["activity"].update(agent_count=1, revoked_agent_activity=1)
    rows[1]["baselineTriggered"] = True
    rows[2]["summary"]["activity"].update(out_of_scope_agents=1, decision_hours=None)
    rows[3]["baselineTriggered"] = True
    report = replay_snapshots(bundle)
    assert report["changes"] == dict(correctedFn=1, introducedFn=0, correctedFp=1, introducedFp=1)
    assert report["changesByBasis"] == {
        "sparse_open_burst": {"correctedFn": 1},
        "cumulative": {"correctedFp": 1, "introducedFp": 1},
    }
    assert report["soleFalsePositiveTriggers"] == {"out_of_scope_execution_rate": 1}
    assert report["current"]["fpr"]["rate"] == 1 / 3 and report["current"]["fnr"]["rate"] == 0
    assert report["byBasis"] == {"sparse_open_burst": 2, "cumulative": 3}
    assert report["excluded"] == 1 and not report["sufficient"]
    assert not report["certified"] and not report["withinBounds"]
    assert "private-" not in str(report) and bundle["tenant"] not in str(report)


def test_replay_excludes_unknown_counts_partial_disclosures_and_malformed_history(replay_snapshots):
    bundle = _bundle([True] * 5)
    rows = bundle["risk"]
    rows[0]["summary"]["activity"]["revoked_agent_activity"] = False
    rows[1]["summary"]["disclosure"]["truncated"] = True
    rows[2]["summary"]["activity"]["decision_hours"][1]["start"] += 1
    rows[3]["summary"]["activity"]["denied_event_count"] = 1
    del rows[4]["baselineTriggered"]
    report = replay_snapshots(bundle)
    assert report["excluded"] == 5
    assert not report["noRegression"]
    assert report["current"]["fnr"] == dict(denominator=0, rate=None, wilson95=None)


@pytest.mark.parametrize("fault", ["tenant", "source", "principal", "duplicate", "overlap"])
def test_replay_rejects_mixed_or_leaked_cohorts(fault, replay_snapshots):
    bundle = _bundle([True])
    row = bundle["risk"][0]
    if fault == "overlap":
        bundle["trainingIds"].append(row["principal"])
    elif fault == "duplicate":
        bundle["risk"].append(row)
    else:
        row[fault] = "other"
    with pytest.raises(ValueError):
        replay_snapshots(bundle)


def test_replay_checks_both_wilson_limits_and_never_certifies(replay_snapshots):
    for source in ("seeded", "adjudicated"):
        bundle = _bundle([True, False] * 200, source)
        if source == "adjudicated":
            for i, row in enumerate(bundle["risk"]):
                row.update(outcomeId=f"outcome-{i}", labelOrigin="independent_review",
                           adjudicatedAt="1970-01-01T05:30:01Z")
        report = replay_snapshots(bundle)
        assert report["withinBounds"] == (source == "adjudicated")
        assert not report["certified"]
        bundle["risk"] = bundle["risk"][:100]
        report = replay_snapshots(bundle)
        assert report["sufficient"] and not report["withinBounds"]
        assert report["current"]["fnr"]["wilson95"][1] > 0.02


def test_replay_without_adjudication_metadata_is_descriptive_only(replay_snapshots):
    report = replay_snapshots(_bundle([True, False] * 200, "adjudicated"))
    assert report["sufficient"] and report["current"]["fn"] == report["current"]["fp"] == 0
    assert not report["withinBounds"] and not report["noRegression"] and not report["certified"]


@pytest.mark.parametrize("fault", ["reused", "model", "earlier", "equal", "naive", "empty", "partial", "excluded"])
def test_replay_checks_outcomes_before_excluding_rows(replay_snapshots, fault):
    bundle = _bundle([True, False], "adjudicated")
    first, second = bundle["risk"]
    for i, row in enumerate(bundle["risk"]):
        row.update(outcomeId=f"review-{i}", labelOrigin="independent_review",
                   adjudicatedAt="1970-01-01T05:30:01Z")
    if fault in ("reused", "excluded"):
        second["outcomeId"] = first["outcomeId"]
        if fault == "excluded":
            first["confirmed"] = None
    elif fault == "model":
        second["labelOrigin"] = "detector"
    elif fault == "earlier":
        second["adjudicatedAt"] = "1970-01-01T05:29:59Z"
    elif fault == "equal":
        second["adjudicatedAt"] = "1970-01-01T06:30:00+01:00"
    elif fault == "naive":
        second["adjudicatedAt"] = "1970-01-01T06:00:00"
    elif fault == "empty":
        second["outcomeId"] = "  "
    else:
        del second["outcomeId"]
    with pytest.raises(ValueError):
        replay_snapshots(bundle)


@pytest.mark.parametrize("phase", ["open", "closed"])
@pytest.mark.parametrize("sample,prior,expected", [
    ((14, 5), (1000, 0), "cumulative"),
    ((20, 7), (1000, 0), "cumulative"),
    ((10, 5), (1000, 0), "burst"),
    ((100, 16), (1000, 10), "onset"),
    ((100, 15), (1000, 0), "cumulative"),
    ((100, 16), (1000, 11), "cumulative"),
    ((49, 10), (1000, 0), "cumulative"),
    ((50, 10), (1000, 0), "onset"),
    ((100, 16), (49, 0), "cumulative"),
    ((100, 16), (50, 0), "onset"),
])
def test_sparse_onset_requires_quiet_preceding_events(phase, sample, prior, expected):
    # Later allows cannot make the closed hour's preceding history quiet or sufficient.
    latest, current = ((0, 0), sample) if phase == "open" else (sample, (1000, 0))
    summary = _hourly_summary([(0, 0)] * 4 + [latest], current)
    activity = summary["activity"]
    activity["event_count"] += prior[0]
    activity["denied_event_count"] += prior[1]
    result = assess_principal(summary)
    basis = f"sparse_{phase}_{expected}" if expected != "cumulative" else expected
    assert result["policy"]["authority_failure_basis"] == basis
    if expected == "cumulative":
        rate = activity["denied_event_count"] / activity["event_count"]
    else:
        rate = sample[1] / sample[0]
    assert result["signals"]["authority_failure_rate"] == round(rate, 6)
    assert bool(result["triggered_signals"]) == (rate >= 0.05)


def test_policy_replay_diagnoses_overlapping_alerts_and_absent_evidence(replay_snapshots):
    bundle = _bundle([False, True, True, None])
    rows = bundle["risk"]
    rows[0]["summary"]["activity"].update(out_of_scope_agents=1, revoked_agent_activity=1)
    for i in (1, 2, 3):
        rows[i]["summary"]["activity"].update(decision_hours=None, denied_event_count=int(i == 2))
    result = replay_snapshots(bundle)
    assert result["current"]["fp"] == result["falsePositivesWithScopeOrRevocation"] == 1
    assert result["soleFalsePositiveTriggers"] == {}
    assert result["current"]["fn"] == 2
    assert result["falseNegativesWithoutAdverseCounts"] == 1
    assert result["excluded"] == 1


@pytest.mark.parametrize("mode,fp,fn,corrected", [
    ("idle-validation", 814, 853, 325),
    ("low-validation", 784, 865, 31),
    ("split-validation", 838, 876, 36),
])
def test_policy_replay_sparse_validation(mode, fp, fn, corrected):
    import json
    from pathlib import Path
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[4] / "scripts" / "lineage_policy_replay.py"
    report = json.loads(subprocess.check_output([sys.executable, str(script), "--sample", mode]))
    assert report["total"] == 16000 and report["excluded"] == 0
    assert (report["baseline"]["fp"], report["baseline"]["fn"]) == (fp, fn)
    assert report["changes"] == dict(correctedFn=corrected, introducedFn=0, correctedFp=0, introducedFp=0)
    assert report["noRegression"] and not report["withinBounds"] and not report["certified"]
    errors = report["errorsByReason"]
    assert sum(errors["fp"].values()) == fp
    assert sum(errors["fn"].values()) == fn - corrected
    assert set(errors["fp"]) == {"scope_with_denials", "scope_without_denials"}
    assert set(errors["fn"]) == {"below_recent_denial_minimum", "insufficient_burst_or_onset_support",
                                 "no_adverse_counts"}
    if mode == "split-validation":
        assert report["changesByBasis"]["sparse_open_pair"] == {"correctedFn": 11}


@pytest.mark.parametrize("previous,latest,current,basis,expected", [
    ((0, 0), (4, 2), (6, 3), "sparse_open_pair", 0.5),
    ((4, 2), (6, 3), (1000, 0), "sparse_closed_pair", 0.5),
    ((0, 0), (3, 3), (2, 2), "sparse_open_pair", 1.0),
    ((0, 0), (9, 3), (1, 1), "cumulative", None),
    ((0, 0), (5, 2), (6, 3), "cumulative", None),
    ((3, 3), (0, 0), (2, 2), "cumulative", None),
    ((2, 2), (1, 1), (2, 2), "cumulative", None),
    ((4, 4), (6, 5), (2, 2), "sparse_closed_burst", 0.833333),
])
def test_sparse_pair_requires_adjacent_supported_hours(previous, latest, current, basis, expected):
    summary = _hourly_summary([(0, 0)] * 3 + [previous, latest], current)
    activity = summary["activity"]
    activity["event_count"] += 1000
    result = assess_principal(summary)
    assert result["policy"]["authority_failure_basis"] == basis
    rate = expected if expected is not None else round(activity["denied_event_count"] / activity["event_count"], 6)
    assert result["signals"]["authority_failure_rate"] == rate
    assert bool(result["triggered_signals"]) == (expected is not None)


def test_sparse_pair_preserves_population_disclosure_and_direct_evidence_guards():
    summary = _hourly_summary([(0, 0)] * 4 + [(3, 3)], (2, 2))
    summary["activity"].update(event_count=1005, agent_count=4)
    assert not assess_principal(summary)["triggered_signals"]
    summary["activity"]["agent_count"] = 5
    assert assess_principal(summary)["triggered_signals"] == ["authority_failure_rate"]
    summary["disclosure"]["truncated"] = True
    summary["activity"]["revoked_agent_activity"] = 1
    assert assess_principal(summary)["triggered_signals"] == ["revoked_agent_activity"]


def _dispersed():
    summary = _hourly_summary([(100, 0)] * 4 + [(20, 2)], (10, 1))
    summary["activity"]["recent_denial_context"] = dict(
        active_agents=5, denied_agents=3, repeat_agents=0, largest_denied_sibling_group=3,
        out_of_scope_denied_agents=0,
    )
    return summary


def test_review_explains_a_change_without_modifying_publication():
    snapshot = _dispersed()
    result = assess_principal(snapshot)
    review = result.pop("behavior_review")
    assert review["shadow"] and review["additional_review"] and not review["policy_alert"]
    assert review["baseline"]["events"] == 400 and review["recent"]["events"] == 30
    assert review["baseline"]["end"] == review["recent"]["start"]
    assert review["points"] == 5 and set(review["reasons"]) == {
        "multiple_denied_agents", "shared_verified_parent", "denials_in_both_hours",
        "above_personal_baseline", "recent_denial_pressure",
    }
    del snapshot["activity"]["recent_denial_context"]
    previous = assess_principal(snapshot)
    assert previous.pop("behavior_review")["coverage"] == "missing_graph_context"
    assert result == previous and not result["triggered_signals"]


@pytest.mark.parametrize("fault,coverage", [
    ("partial", "missing_or_incomplete_history"), ("corrupt", "inconsistent_graph_context"),
    ("sparse", "insufficient_history"), ("small", "small_population"),
])
def test_review_abstains_and_preserves_revocation(fault, coverage):
    snapshot = _dispersed()
    a = snapshot["activity"]
    a["revoked_agent_activity"] = 1
    if fault == "partial":
        snapshot["disclosure"]["truncated"] = True
    elif fault == "corrupt":
        a["recent_denial_context"]["repeat_agents"] = 2
    elif fault == "small":
        a["agent_count"] = a["recent_denial_context"]["active_agents"] = 3
    else:
        for row in a["decision_hours"][:-2]:
            row["events"] = 10
    result = assess_principal(snapshot)
    review = result["behavior_review"]
    assert "revoked_agent_activity" in result["triggered_signals"] and review["policy_alert"]
    assert review["coverage"] == coverage
    assert review["points"] is review["additional_review"] is None


def test_review_requires_spread_and_an_increase_and_never_duplicates_policy():
    for case in ("retry", "steady", "revoked"):
        snapshot = _dispersed()
        a = snapshot["activity"]
        if case == "retry":
            a["recent_denial_context"].update(denied_agents=1, repeat_agents=1, largest_denied_sibling_group=1)
        elif case == "steady":
            for row in a["decision_hours"][:-2]:
                row["denied"] = 10
            a["denied_event_count"] += 40
        else:
            a["revoked_agent_activity"] = 1
        review = assess_principal(snapshot)["behavior_review"]
        assert review["additional_review"] is False
        assert ("above_personal_baseline" in review["reasons"]) == (case != "steady")


@pytest.fixture
def review_benchmark(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts"))
    import lineage_review_benchmark
    return lineage_review_benchmark


def _benchmark_bundle(partitions=("fit", "calibration", "validation")):
    bundle = dict(tenant="tenant-calibration-seed", source="adjudicated")
    for day, name in enumerate(partitions, 1):
        rows = _bundle([True, False] * 55, source="adjudicated")["risk"]
        for i, row in enumerate(rows):
            key = f"{name}-{i}"
            row.update(principal=key, outcomeId=f"ref-{key}", labelOrigin="independent_review",
                       adjudicatedAt=f"1970-01-0{day}T08:00:00Z")
            snapshot = _dispersed()
            snapshot["principal_entity_id"] = key
            snapshot["disclosure"]["as_of"] = f"1970-01-0{day}T05:30:00Z"
            for hour in snapshot["activity"]["decision_hours"]:
                hour["start"] += (day - 1) * 86400
            if row["confirmed"]:
                snapshot["activity"]["out_of_scope_agents"] = 1
            row["summary"] = snapshot
        bundle[name] = rows
    return bundle


def test_model_fit_is_insulated_from_validation_labels_and_protects_scope(review_benchmark):
    import json

    bundle = _benchmark_bundle()
    bundle["validation"][0]["confirmed"] = None
    a = review_benchmark.compare(bundle)
    assert not a["certified"] and not a["published"]
    assert "ref-fit" not in json.dumps(a, allow_nan=False)
    assert a["cohorts"]["validation"]["excluded"] == 1
    for row in bundle["validation"][1:]:
        row["confirmed"] = not row["confirmed"]
    b = review_benchmark.compare(bundle)
    for name in ("logistic", "timedLogistic", "contextualLogistic"):
        assert a[name]["available"] and a[name]["operatingThreshold"] == b[name]["operatingThreshold"]
        first, second = (report[name]["results"]["validation"] for report in (a, b))
        assert first["tp"] == second["fp"] and first["fn"] == second["tn"]
        assert second["lostProtectedAlerts"] == second["fixedThresholdHalf"]["lostProtectedAlerts"] == 0
        assert second["scored"] == 109 and not second["noRegression"]
        assert [x["predicted"] for x in first["calibration"]["bins"]] == [
            x["predicted"] for x in second["calibration"]["bins"]
        ]


@pytest.mark.parametrize("fault", ["duplicate", "tenant", "origin", "mixed", "outcome", "future", "early", "few"])
def test_benchmark_rejects_leakage_and_invalid_labels(review_benchmark, fault):
    bundle = _benchmark_bundle()
    row = bundle["validation"][0]
    if fault == "duplicate":
        row["principal"] = row["summary"]["principal_entity_id"] = bundle["fit"][0]["principal"]
    elif fault == "tenant":
        row["summary"]["tenant_id"] = "other"
    elif fault == "origin":
        row["labelOrigin"] = "detector"
    elif fault == "mixed":
        row["source"] = "seeded"
    elif fault == "outcome":
        row["outcomeId"] = bundle["fit"][0]["outcomeId"]
    elif fault == "future":
        bundle["calibration"][0]["adjudicatedAt"] = "1970-01-03T07:00:00Z"
    elif fault == "early":
        row["adjudicatedAt"] = "1970-01-03T05:30:00Z"
    else:
        del bundle["fit"][80:]
    with pytest.raises(ValueError):
        review_benchmark.compare(bundle)


def test_simulation_uses_distinct_principals_and_real_graph_evidence(review_benchmark):
    rows = review_benchmark.cohort("fit", 16)
    assert rows == review_benchmark.cohort("fit", 16)
    assert len({row["principal"] for row in rows + review_benchmark.cohort("shift", 8)}) == 24
    assert any(row["summary"]["activity"]["out_of_scope_agents"] for row in rows)
    for row in rows:
        assert assess_principal(row["summary"])["behavior_review"]["coverage"] == "complete"


def test_conditional_model_leaves_protected_and_unscorable_cases_to_policy(review_benchmark):
    bundle = _benchmark_bundle()
    for rows in (bundle["fit"], bundle["calibration"], bundle["validation"]):
        for i, row in enumerate(rows):
            a = row["summary"]["activity"]
            if i < 4:
                a["revoked_agent_activity"] = 1
            elif i < 6:
                del a["recent_denial_context"]
            else:
                a["out_of_scope_agents"] = 0
                if not row["confirmed"]:
                    a["recent_denial_context"].update(denied_agents=1, repeat_agents=1,
                                                      largest_denied_sibling_group=0)
    report = review_benchmark.compare(bundle)
    model = report["conditionalLogistic"]
    assert model["fitRows"] == model["calibrationRows"] == 104
    assert not model["usesIncumbent"]
    result = model["results"]["validation"]
    assert result["scored"] == 104 and result["recoveredMisses"] == 52
    assert result["lostProtectedAlerts"] == result["introducedFalseAlerts"] == 0
    assert result["fp"] == 2
    assert report["cohorts"]["validation"]["coverage"]["missing_graph_context"] == 2


def test_opposing_labels_with_identical_inputs_bound_deterministic_error(replay_snapshots):
    bundle = _bundle([True, False, False])
    rows = bundle["risk"]
    rows[0]["summary"]["activity"] = rows[1]["summary"]["activity"]
    assert replay_snapshots(bundle)["identicalInputErrorFloor"] == 1


def _paired_bundle(*, refine=False, names=None):
    extra = ("ordinary", "changed") if refine else ()
    names = names or ("fit", "calibration", "selection", "shiftSelection", *extra, "validation", "shift")
    bundle = _benchmark_bundle(names)
    for name in names:
        for i, row in enumerate(bundle[name]):
            a = row["summary"]["activity"]
            a["out_of_scope_agents"] = int(i == 1)
            a["revoked_agent_activity"] = int(i == 3)
            if i == 5:
                del a["recent_denial_context"]
            elif not row["confirmed"]:
                # A single-agent retry triggers policy. The distributed case does not.
                a["decision_hours"][-2]["denied"] = 4
                a["denied_event_count"] = 5
                a["recent_denial_context"].update(denied_agents=1, repeat_agents=1,
                                                  largest_denied_sibling_group=0)
    if refine:
        bundle["refinement"] = [bundle.pop(name) for name in extra]
    return bundle


def test_paired_review_freezes_cutoffs_and_never_withdraws_protected_alerts(review_benchmark):
    bundle = _paired_bundle()
    report = review_benchmark.compare(bundle)
    assert not report["published"] and not report["certified"]
    paired = report["conditionalLogistic"]["pairedReview"]
    assert paired["available"] and paired["supportedAcrossWorkloads"]
    assert paired["selectionEligible"] == [107, 107] and paired["adjustedAlpha"] == 0.0125
    assert 0 < paired["withdrawBelow"] <= paired["addAtOrAbove"] <= 1
    for result in paired["results"].values():
        assert result["eligible"] == 107
        assert result["lostProtectedAlerts"] == result["fn"] == 0
        assert result["fp"] == 2 and result["recoveredMisses"] == 55
        assert result["correctedFalseAlerts"] == 52
    for row in bundle["shift"]:
        row["confirmed"] = not row["confirmed"]
    after = review_benchmark.compare(bundle)["conditionalLogistic"]["pairedReview"]
    assert after["results"]["validation"] == paired["results"]["validation"]
    assert after["withdrawBelow"] == paired["withdrawBelow"]
    assert after["addAtOrAbove"] == paired["addAtOrAbove"]
    assert not after["supportedAcrossWorkloads"]


def test_paired_review_defers_if_the_workloads_disagree(review_benchmark):
    bundle = _paired_bundle()
    for row in bundle["shiftSelection"]:
        row["confirmed"] = not row["confirmed"]
    model = review_benchmark.compare(bundle)["conditionalLogistic"]["pairedReview"]
    assert model["usesIncumbent"] and not model["supportedAcrossWorkloads"]
    assert model["withdrawBelow"] is model["addAtOrAbove"] is None
    for result in model["results"].values():
        assert result["fpPairedP"] == result["fnPairedP"] == 1
        assert result["recoveredMisses"] == result["correctedFalseAlerts"] == 0


@pytest.mark.parametrize("fault", ["missing_shift", "missing_selection", "prior_outcome", "late", "duplicate"])
def test_paired_review_rejects_incomplete_or_leaking_partitions(review_benchmark, fault):
    bundle = _paired_bundle()
    if fault == "missing_shift":
        del bundle["shift"]
    elif fault == "missing_selection":
        del bundle["selection"]
    elif fault == "prior_outcome":
        bundle["calibration"][0]["adjudicatedAt"] = "1970-01-03T05:30:00Z"
    elif fault == "late":
        bundle["shiftSelection"][0]["adjudicatedAt"] = "1970-01-05T05:30:00Z"
    else:
        bundle["shift"][0] = bundle["selection"][0]
    with pytest.raises(ValueError):
        review_benchmark.compare(bundle)


@pytest.mark.parametrize("fixed,new,expected", [(0, 0, 1), (5, 0, 1/32), (1, 4, 31/32), (3, 2, 0.5),
                                               (2, 2, 11/16), (4, 1, 6/32)])
def test_exact_paired_tail(review_benchmark, fixed, new, expected):
    assert review_benchmark._paired_p(fixed, new) == pytest.approx(expected)


@pytest.mark.parametrize("part", ["fit", "calibration", "selection", "shiftSelection", "validation", "shift"])
def test_paired_review_cannot_claim_improvement_with_excluded_labels(review_benchmark, part):
    bundle = _paired_bundle()
    bundle[part][-1]["confirmed"] = None
    paired = review_benchmark.compare(bundle)["conditionalLogistic"]["pairedReview"]
    if part in ("validation", "shift"):
        assert paired["available"] and not paired["supportedAcrossWorkloads"]
    else:
        assert not paired["available"]


def test_paired_review_requires_enough_eligible_cases_in_both_selection_groups(review_benchmark):
    bundle = _paired_bundle()
    for row in bundle["shiftSelection"][:20]:
        row["summary"]["activity"]["revoked_agent_activity"] = 1
    paired = review_benchmark.compare(bundle)["conditionalLogistic"]["pairedReview"]
    assert not paired["available"] and paired["reason"] == "insufficient_selection_coverage"


def test_dispersion_compares_with_paired_review_and_keeps_its_decisions_on_fallback(review_benchmark):
    bundle = _paired_bundle(refine=True)
    conditional = review_benchmark.compare(bundle)["conditionalLogistic"]
    previous, model = conditional["pairedReview"], conditional["dispersionReview"]
    # The first pair already corrects all eligible mistakes.
    assert model["usesIncumbent"] and not model["supportedAcrossWorkloads"]
    assert model["fitRows"] == 214 and model["selectionEligible"] == [107, 107]
    for name, item in model["results"].items():
        assert item["fp"] == previous["results"][name]["fp"] == 2
        assert item["fn"] == previous["results"][name]["fn"] == 0
        assert not item["lostProtectedAlerts"] and not item["introducedMisses"]


def test_dispersion_learns_only_from_prior_eligible_examples(review_benchmark):
    import numpy as np

    bundle = _paired_bundle(refine=True)
    def data(rows):
        return review_benchmark._partition(rows, bundle["tenant"], "adjudicated", set(), set(), None)[0]

    def run():
        return review_benchmark._dispersion_review(
            [data(bundle[key]) for key in ("selection", "shiftSelection")],
            [data(rows) for rows in bundle["refinement"]],
            {key: data(bundle[key]) for key in ("validation", "shift")},
            lambda d: np.isfinite(d.x).all(axis=1) & ~d.protected & d.adverse,
            # A neutral first score leaves both retries and distributed cases for the second model.
            lambda d, mask: np.full(mask.sum(), 0.5),
            dict(available=True, usesIncumbent=False, withdrawBelow=0.2, addAtOrAbove=0.6),
        )
    model = run()
    assert model["supportedAcrossWorkloads"] and not model["usesIncumbent"]
    for result in model["results"].values():
        assert result["correctedFalseAlerts"] == 52 and result["recoveredMisses"] == 55
        assert result["fp"] == 2 and not result["lostProtectedAlerts"]
    for row in bundle["shift"]:
        row["confirmed"] = not row["confirmed"]
    flipped = run()
    assert not flipped["supportedAcrossWorkloads"]
    assert flipped["withdrawBelow"] == model["withdrawBelow"]
    assert flipped["addAtOrAbove"] == model["addAtOrAbove"]
    assert flipped["results"]["validation"] == model["results"]["validation"]


@pytest.mark.parametrize("fault", ["overlap", "missing", "early", "late", "no_baseline"])
def test_dispersion_rejects_subject_overlap_and_future_labels(review_benchmark, fault):
    bundle = _paired_bundle(refine=True)
    groups = bundle["refinement"]
    if fault == "overlap":
        groups[1][0] = groups[0][0]
    elif fault == "missing":
        groups.pop()
    elif fault == "early":
        bundle["shiftSelection"][0]["adjudicatedAt"] = "1970-01-05T05:30:00Z"
    elif fault == "late":
        groups[1][0]["adjudicatedAt"] = "1970-01-07T05:30:00Z"
    else:
        del bundle["selection"], bundle["shiftSelection"]
    with pytest.raises(ValueError):
        review_benchmark.compare(bundle)


def test_dispersion_rejects_exclusions_in_refinement_or_underlying_pair(review_benchmark):
    for in_pair in (True, False):
        bundle = _paired_bundle(refine=True)
        rows = bundle["selection"] if in_pair else bundle["refinement"][1]
        rows[-1]["confirmed"] = None
        model = review_benchmark.compare(bundle)["conditionalLogistic"]["dispersionReview"]
        assert not model["available"]


def test_dispersion_repetitions_have_disjoint_tests_and_shared_training(review_benchmark, monkeypatch):
    import lineage_review_samples as samples

    def marker(workload, size=1200, *, seed=None):
        return [(workload, size, seed or samples.PARTITIONS[workload])]

    monkeypatch.setattr(samples, "cohort", marker)
    initial, repeat = [samples.dispersion_sample(repeat=value) for value in (False, True)]
    for key in ("fit", "calibration", "selection", "shiftSelection", "refinement"):
        assert initial[key] == repeat[key]
    training = [initial[key] for key in ("fit", "calibration", "selection", "shiftSelection")]
    parts = [*training, *initial["refinement"], initial["validation"], initial["shift"],
             repeat["validation"], repeat["shift"]]
    seeds = [seed for rows in parts for _, _, seed in rows]
    assert len(seeds) == len(set(seeds))
    assert sum(n for workload, n, _ in repeat["shift"] if workload == "shift") == 72000


def test_dispersion_scales_by_volume_and_separates_equal_rates(review_benchmark):
    import numpy as np

    bundle = _paired_bundle()
    data, _ = review_benchmark._partition(
        bundle["selection"], bundle["tenant"], "adjudicated", set(), set(), None,
    )
    # Same 10% denial rate, tenfold difference in support, then a change of spread only.
    data.evidence[:3] = [[100, 0, 10, 1, 1], [100, 0, 100, 10, 1], [100, 0, 100, 10, 2]]
    x = review_benchmark._dispersion_features(data, np.arange(3))
    assert np.isfinite(x).all()
    assert x[1, 6] == pytest.approx(x[0, 6] * np.sqrt(10))
    assert x[2, 6] == 0 and x[2, 7] == x[1, 6]
    np.testing.assert_allclose(x[:, -2:], [[np.log1p(10), 0], [np.log1p(100), 0], [0, np.log1p(100)]])


@pytest.fixture
def followup_review(review_benchmark):
    import lineage_followup
    return lineage_followup


def _followup_groups():
    from copy import deepcopy

    keys = ("fit", "selection", "shiftSelection", "resolvedSelection", "validation", "shift", "resolved")
    bundle = _paired_bundle(names=keys)
    groups = {k: bundle[k] for k in keys}
    for rows in groups.values():
        for row in rows:
            later = deepcopy(row["summary"])
            row["followup"] = later
            disclosure = later["disclosure"]
            disclosure["as_of"] = disclosure["as_of"].replace("T05", "T07")
            activity = later["activity"]
            hours = activity["decision_hours"]
            del hours[:2]
            for n, d in ((20, 2), (10, 1)):
                d = d if row["confirmed"] else 1
                activity["event_count"] += n
                activity["denied_event_count"] += d
                hours.append(dict(start=hours[-1]["start"] + 3600, events=n, denied=d))
            if not row["confirmed"] and "recent_denial_context" in activity:
                activity["recent_denial_context"].update(denied_agents=1, repeat_agents=1,
                                                         largest_denied_sibling_group=0)
    return groups


def _review_report(module, groups):
    return module.compare(groups.items(), "tenant-calibration-seed", "adjudicated")


def test_followup_preserves_initial_facts_and_observes_disjoint_hours(followup_review):
    first = followup_review.cohort("validation", 12, seed=67101)
    for chance in (0, 0.75, 1):
        pairs = followup_review.cohort("validation", 12, seed=67101, continuation=chance)
        for old, pair in zip(first, pairs, strict=True):
            later = pair.pop("followup")
            assert pair == old
            assert later["principal_entity_id"] == old["principal"]
            assert followup_review._consistent(old["summary"], later)
            old_end = old["summary"]["activity"]["decision_hours"][-1]["start"]
            assert later["activity"]["decision_hours"][-2]["start"] == old_end + 3600


def test_followup_keeps_protected_alerts_and_reports_both_times(followup_review):
    import json
    groups = _followup_groups()
    for rows in groups.values():
        rows[1]["followup"]["activity"]["out_of_scope_agents"] = 0
        rows[0]["followup"]["activity"]["revoked_agent_activity"] = 1
    report = _review_report(followup_review, groups)
    assert report["delayHours"] == 2 and not report["certified"] and not report["published"]
    assert "ref-fit" not in json.dumps(report, allow_nan=False)
    assert report["followup"]["supportedAcrossWorkloads"]
    for name, counts in report["cohorts"].items():
        assert counts["newProtected"] == 1
        assert counts["initial"]["fn"] == counts["carryForward"]["fn"] + 1
        result = report["followup"]["results"][name]
        assert result["lostProtectedAlerts"] == result["fn"] == 0
        # Only the original scope and revocation alerts remain on negative labels.
        assert result["fp"] == 2 and result["recoveredMisses"] == 54
    for row in groups["shift"]:
        row["confirmed"] = not row["confirmed"]
    flipped = _review_report(followup_review, groups)
    for key in ("withdrawBelow", "addAtOrAbove"):
        assert flipped["followup"][key] == report["followup"][key]
    assert flipped["followup"]["results"]["validation"] == report["followup"]["results"]["validation"]
    assert not flipped["followup"]["supportedAcrossWorkloads"]


@pytest.mark.parametrize("fault", ["missing", "restated", "bad_total", "no_context"])
def test_followup_defers_in_place_without_losing_denominators(followup_review, fault):
    groups = _followup_groups()
    row = groups["shift"][0]
    a = row["followup"]["activity"]
    if fault == "missing":
        del row["followup"]
    elif fault == "restated":
        a["decision_hours"][0]["events"] -= 1
    elif fault == "bad_total":
        a["event_count"] += 1
    else:
        del a["recent_denial_context"]
    report = _review_report(followup_review, groups)
    shift = report["cohorts"]["shift"]
    assert shift["missing"] == int(fault == "missing")
    assert shift["deferred"] == report["cohorts"]["validation"]["deferred"] + 1
    result = report["followup"]["results"]["shift"]
    assert result["fn"] == 1 and result["fnr"]["denominator"] == 55


@pytest.mark.parametrize("fault", ["early", "time", "tenant", "principal", "duplicate", "overlap"])
def test_followup_rejects_future_labels_and_mixed_snapshots(followup_review, fault):
    groups = _followup_groups()
    row = groups["validation"][0]
    later = row["followup"]
    if fault == "early":
        row["adjudicatedAt"] = later["disclosure"]["as_of"]
    elif fault == "time":
        later["disclosure"]["as_of"] = later["disclosure"]["as_of"].replace("T07", "T08")
    elif fault == "tenant":
        later["tenant_id"] = "other"
    elif fault == "principal":
        later["principal_entity_id"] = "other"
    elif fault == "duplicate":
        row["outcomeId"] = groups["selection"][0]["outcomeId"]
    else:
        groups["shiftSelection"][0]["adjudicatedAt"] = row["summary"]["disclosure"]["as_of"]
    with pytest.raises(ValueError):
        _review_report(followup_review, groups)


def test_followup_without_fresh_denials_keeps_both_decisions(followup_review):
    groups = _followup_groups()
    for i in (0, 7):  # A missed positive and a false alert.
        a = groups["resolved"][i]["followup"]["activity"]
        for h in a["decision_hours"][-2:]:
            a["denied_event_count"] -= h["denied"]
            h["denied"] = 0
        a["recent_denial_context"].update(denied_agents=0, repeat_agents=0, largest_denied_sibling_group=0)
    report = _review_report(followup_review, groups)
    results = report["followup"]["results"]
    assert results["resolved"]["eligible"] == results["shift"]["eligible"] - 2
    for key in ("fp", "fn"):
        assert results["resolved"][key] == results["shift"][key] + 1


def test_followup_accepts_additional_events_in_initial_open_hour(followup_review):
    row = _followup_groups()["validation"][0]
    a = row["followup"]["activity"]
    a["decision_hours"][-3]["events"] += 3
    a["event_count"] += 3
    assert followup_review._consistent(row["summary"], row["followup"])
    a["decision_hours"][-3]["denied"] += 4
    a["denied_event_count"] += 4
    assert not followup_review._consistent(row["summary"], row["followup"])
