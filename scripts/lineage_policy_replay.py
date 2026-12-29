"""Compare saved behavioral alerts with Risk360 on the same pseudonymous snapshots."""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from intelligence.risk360.fanout import DETECTOR_VERSION, assess_principal, validated_hour_totals  # noqa: E402
from intelligence.risk360.fanout_calibration import MIN_LABELS  # noqa: E402
from shared.measurement.uncertainty import wilson_interval  # noqa: E402
from shared.temporal.instant import parse_instant_strict  # noqa: E402


def _rates(counts: Counter) -> dict:
    result = {key: counts[key] for key in ("tp", "tn", "fp", "fn")}
    for name, error, correct in (("fpr", "fp", "tn"), ("fnr", "fn", "tp")):
        n = counts[error] + counts[correct]
        result[name] = dict(denominator=n, rate=counts[error] / n if n else None,
                            wilson95=wilson_interval(counts[error], n) if n else None)
    return result


def _usable(snapshot: dict) -> bool:
    activity = snapshot["activity"]
    disclosure = snapshot["disclosure"]
    if disclosure.get("completeness") != "complete" or disclosure.get("truncated") is not False:
        return False
    try:
        parse_instant_strict(disclosure.get("as_of"))
    except (ValueError, TypeError, OverflowError):
        return False
    keys = ("agent_count", "out_of_scope_agents", "revoked_agent_activity", "event_count", "denied_event_count")
    if any(type(activity.get(k)) is not int or activity[k] < 0 for k in keys):
        return False
    agents, events, denied = activity["agent_count"], activity["event_count"], activity["denied_event_count"]
    if (not agents or activity["out_of_scope_agents"] > agents or activity["revoked_agent_activity"] > agents
            or not events or denied > events):
        return False
    hours = activity.get("decision_hours")
    return hours is None or validated_hour_totals(hours, disclosure, events, denied) is not None


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("invalid identifier")
    return value


def _adjudication(row, outcomes, previous=None):
    """Check supplied outcome metadata before any row can be excluded."""
    ref = _identifier(row.get("outcomeId"))
    decision = parse_instant_strict(row["summary"]["disclosure"]["as_of"])
    outcome = parse_instant_strict(row.get("adjudicatedAt"))
    if (row.get("labelOrigin") != "independent_review" or ref in outcomes or outcome <= decision
            or (previous is not None and decision <= previous)):
        raise ValueError("invalid adjudication or future leakage")
    outcomes.add(ref)
    return outcome


def _error_bucket(snapshot: dict, triggers: list[str], basis: str) -> str:
    """One observable reason per mismatch. No assumptions about intent or misconfiguration."""
    from intelligence.risk360.fanout import MIN_ONSET_DENIALS, MIN_POPULATION

    activity = snapshot["activity"]
    denied = activity["denied_event_count"]
    if triggers:
        if "revoked_agent_activity" in triggers:
            return "revocation"
        if "out_of_scope_execution_rate" in triggers:
            if "authority_failure_rate" in triggers:
                return "scope_and_denial_alerts"
            return "scope_with_denials" if denied else "scope_without_denials"
        return "denial_alert"
    if not denied and not activity["out_of_scope_agents"]:
        return "no_adverse_counts"
    if activity["agent_count"] < MIN_POPULATION:
        return "below_population"
    if not denied:
        return "scope_below_threshold"
    hours = activity.get("decision_hours")
    if not hours:
        return "no_timed_history"
    if basis != "cumulative":
        return "pooled_below_threshold"
    recent = sum(h["denied"] for h in hours[-2:])
    if not recent:
        return "historical_denials_only"
    if recent < MIN_ONSET_DENIALS:
        return "below_recent_denial_minimum"
    return "insufficient_burst_or_onset_support"


def replay(bundle: dict) -> dict:
    tenant = _identifier(bundle["tenant"])
    source = bundle["source"]
    rows = bundle["risk"]
    if source not in ("seeded", "adjudicated") or not isinstance(rows, list) or not rows:
        raise ValueError("expected one labeled cohort")
    if not isinstance(bundle["trainingIds"], list):
        raise ValueError("expected training identifiers")
    seen = {_identifier(key) for key in bundle["trainingIds"]}
    # Older exports without outcome metadata still support descriptive counts.
    # If any row supplies metadata, require it on every row in the cohort.
    outcomes = set()
    check_outcomes = source == "adjudicated" and any(
        key in row for row in rows for key in ("outcomeId", "labelOrigin", "adjudicatedAt")
    )
    previous, current, changes, bases, sole = (Counter() for _ in range(5))
    changes_by_basis = defaultdict(Counter)
    errors = {"fp": Counter(), "fn": Counter()}
    observations = defaultdict(Counter)
    excluded = no_adverse_counts = scope_or_revoked = 0
    for row in rows:
        principal = _identifier(row["principal"])
        snapshot = row["summary"]
        if (principal in seen or row["source"] != source or row["tenant"] != tenant
                or snapshot["principal_entity_id"] != principal or snapshot["tenant_id"] != tenant):
            raise ValueError("cohort mismatch, overlap or duplicate")
        seen.add(principal)
        if check_outcomes:
            _adjudication(row, outcomes)
        label, before = row.get("confirmed"), row.get("baselineTriggered")
        if type(label) is not bool or type(before) is not bool or not _usable(snapshot):
            excluded += 1
            continue
        # Compare the exact policy inputs, keeping identities, labels and
        # calendar dates out of the key. Track class collisions before scoring.
        activity = snapshot["activity"]
        history = tuple((h["events"], h["denied"]) for h in activity.get("decision_hours") or [])
        observation = (activity["agent_count"], activity["event_count"], activity["denied_event_count"],
                       activity["out_of_scope_agents"], activity["revoked_agent_activity"], history)
        observations[observation][label] += 1
        assessment = assess_principal(snapshot)
        triggers = assessment["triggered_signals"]
        after = bool(triggers)
        basis = assessment["policy"]["authority_failure_basis"]
        bases[basis] += 1
        if after != label:
            errors["fn" if label else "fp"][_error_bucket(snapshot, triggers, basis)] += 1
        if not label and after:
            if len(triggers) == 1:
                sole[triggers[0]] += 1
            # Count overlapping scope and revocation triggers only once.
            scope_or_revoked += bool({"out_of_scope_execution_rate", "revoked_agent_activity"}.intersection(triggers))
        if label and not after:
            activity = snapshot["activity"]
            no_adverse_counts += (activity["denied_event_count"] == activity["out_of_scope_agents"]
                                  == activity["revoked_agent_activity"] == 0)
        for counts, predicted in ((previous, before), (current, after)):
            counts[("t" if predicted == label else "f") + ("p" if predicted else "n")] += 1
        if before != after:
            change = ("corrected" if after == label else "introduced") + ("Fn" if label else "Fp")
            changes[change] += 1
            changes_by_basis[basis][change] += 1

    metrics = _rates(current)
    sufficient = all(metrics[k]["denominator"] >= MIN_LABELS for k in ("fpr", "fnr"))
    within = sufficient and metrics["fpr"]["wilson95"][1] < 0.10 and metrics["fnr"]["wilson95"][1] < 0.02
    comparable = sufficient and not excluded and (source == "seeded" or check_outcomes)
    no_regression = comparable and all(current[k] <= previous[k] for k in ("fp", "fn"))
    return dict(detector=DETECTOR_VERSION, source=source, total=len(rows), excluded=excluded,
                baseline=_rates(previous), current=metrics, byBasis=dict(bases), soleFalsePositiveTriggers=dict(sole),
                changes={k: changes[k] for k in ("correctedFn", "introducedFn", "correctedFp", "introducedFp")},
                identicalInputErrorFloor=sum(min(v[True], v[False]) for v in observations.values()),
                errorsByReason={key: dict(values) for key, values in errors.items()},
                changesByBasis={basis: dict(counts) for basis, counts in changes_by_basis.items()},
                falseNegativesWithoutAdverseCounts=no_adverse_counts,
                falsePositivesWithScopeOrRevocation=scope_or_revoked, noRegression=no_regression,
                sufficient=sufficient, withinBounds=within and not excluded and check_outcomes,
                certified=False)


SAMPLE_SEEDS = {
    "idle": 1300, "low": 1500, "idle-holdout": 1700, "low-holdout": 1900,
    "idle-validation": 2100, "low-validation": 2300,
    "split": 2900, "split-holdout": 3100, "split-validation": 3300,
}


def sparse_sample(mode: str, *, seeds: range | None = None) -> dict:
    """Synthetic restarts after 1,000 allows. Compare with the prior cumulative fallback."""
    from lineage_shadow_samples import TENANT, cohort

    if seeds is None:
        start = SAMPLE_SEEDS[mode]
        seeds = range(start, start + 100)
    rng = random.Random(7200 + seeds.start)
    rows = []
    for seed in seeds:
        for case in cohort(seed):
            latest = case["windows"][-1]
            n, d = latest["events"], latest["denied"]
            buckets = [(0, 0)] * 6
            if mode.startswith("split"):
                # Draw a single short run and place a UTC boundary inside it.
                draws = rng.randint(5, 35)
                cut = rng.randrange(1, draws)
                outcomes = [rng.random() < d / n for _ in range(draws)]
                buckets[4] = (cut, sum(outcomes[:cut]))
                buckets[5] = (draws - cut, sum(outcomes[cut:]))
            else:
                active = rng.choice((4, 5))
                if mode.startswith("low"):
                    # Resample a short run from the observed synthetic denial fraction.
                    draws = rng.randint(5, 35)
                    probability = d / n
                    d = sum(rng.random() < probability for _ in range(draws))
                    n = draws
                    buckets[:active] = [(2, 0)] * active
                buckets[active] = (n, d)
            d = sum(y for _, y in buckets)
            activity = dict(agent_count=latest["agents"], out_of_scope_agents=latest["outOfScope"],
                            revoked_agent_activity=0, event_count=1000 + sum(x for x, _ in buckets),
                            denied_event_count=d)
            summary = dict(tenant_id=TENANT, principal_entity_id=case["principal"], activity=activity,
                           disclosure=dict(as_of="1970-01-01T05:30:00Z", completeness="complete", truncated=False))
            baseline = bool(assess_principal(summary)["triggered_signals"])
            if d or all(x for x, _ in buckets[:-1]):
                activity["decision_hours"] = [
                    dict(start=i * 3600, events=x, denied=y) for i, (x, y) in enumerate(buckets)
                ]
            rows.append(dict(tenant=TENANT, source="seeded", principal=case["principal"], summary=summary,
                             confirmed=case["confirmed"], baselineTriggered=baseline))
    return dict(tenant=TENANT, source="seeded", trainingIds=[], risk=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", choices=tuple(SAMPLE_SEEDS))
    args = parser.parse_args()
    try:
        bundle = sparse_sample(args.sample) if args.sample else json.load(sys.stdin)
        print(json.dumps(replay(bundle), sort_keys=True, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        sys.exit("Invalid replay bundle. Check the cohort, identifiers and snapshot format.")
