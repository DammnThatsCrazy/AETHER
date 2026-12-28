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
        assert signal.detector_version == "agent_lineage_fanout/3"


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
