"""Compare review candidates on disjoint snapshots. Outputs aggregates only. Never publishes a model."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lineage_policy_replay import _identifier, _rates, _usable, sparse_sample  # noqa: E402
from lineage_review_samples import HOLDOUTS, PARTITIONS, TENANT, cohort  # noqa: E402
from intelligence.risk360.fanout import ELEVATED_RATE, MIN_POPULATION, assess_principal  # noqa: E402
from intelligence.risk360.fanout_calibration import MIN_LABELS  # noqa: E402
from shared.temporal.instant import parse_instant_strict  # noqa: E402

# No identities, scenario names, grant limits, caller risk flags, labels or verdicts.
BASE = ("denial_rate", "scope_rate", "revoked")
TIMED = ("recent_rate", "log_recent_denied", "both_hours")
EXTRA = ("baseline_rate", "positive_change",
         "affected_share", "repeated_share", "sibling_share", "scope_overlap")
INTERACTIONS = ("isolated_log_denials", "distributed_log_denials", "persistent_excess")


@dataclass
class Data:
    x: np.ndarray
    y: np.ndarray
    policy: np.ndarray
    protected: np.ndarray
    review: np.ndarray
    isolated: np.ndarray
    adverse: np.ndarray
    coverage: dict
    excluded: int


def _features(snapshot, assessment):
    signals = assessment["signals"]
    review = assessment["behavior_review"]
    base = [signals["authority_failure_rate"], signals["out_of_scope_execution_rate"],
            float(signals["revoked_agent_activity"] > 0)]
    hours = snapshot["activity"].get("decision_hours")
    recent = (hours or [])[-2:]
    n = sum(h["events"] for h in recent)
    d = sum(h["denied"] for h in recent)
    base += ([d / n, np.log1p(d), float(all(h["denied"] for h in recent))]
             if n else [np.nan] * len(TIMED))
    if review["coverage"] != "complete":
        return base + [np.nan] * (len(EXTRA) + len(INTERACTIONS))
    recent, prior = review["recent"]["rate"], review["baseline"]["rate"]
    ctx = snapshot["activity"]["recent_denial_context"]
    active = ctx["active_agents"]
    return base + [prior, max(0, recent - prior),
                   ctx["denied_agents"] / active, ctx["repeat_agents"] / active,
                   ctx["largest_denied_sibling_group"] / active, ctx["out_of_scope_denied_agents"] / active,
                   np.log1p(d) if ctx["denied_agents"] == 1 else 0,
                   np.log1p(d) if ctx["denied_agents"] >= 2 else 0,
                   max(0, prior / ELEVATED_RATE - 1)]


def _partition(rows, tenant, source, seen, outcomes, previous):
    """Validate the split before excluding missing evidence. Never split one subject."""
    x, y, alerts, protected, review, adverse = [], [], [], [], [], []
    isolated = []
    coverage = Counter()
    latest = None
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty partition")
    for row in rows:
        key = _identifier(row["principal"])
        snapshot = row["summary"]
        if (key in seen or row["tenant"] != tenant or row["source"] != source
                or snapshot["principal_entity_id"] != key or snapshot["tenant_id"] != tenant):
            raise ValueError("duplicate subject or mixed scope")
        seen.add(key)
        if source == "adjudicated":
            ref = _identifier(row["outcomeId"])
            decision = parse_instant_strict(snapshot["disclosure"]["as_of"])
            outcome = parse_instant_strict(row["adjudicatedAt"])
            if (row["labelOrigin"] != "independent_review" or ref in outcomes or outcome <= decision
                    or (previous is not None and decision <= previous)):
                raise ValueError("invalid adjudication or future leakage")
            outcomes.add(ref)
            latest = max(outcome, latest or outcome)
        if type(row.get("confirmed")) is not bool or not _usable(snapshot):
            continue
        assessment = assess_principal(snapshot)
        context = assessment["behavior_review"]
        triggers = set(assessment["triggered_signals"])
        a = snapshot["activity"]
        coverage[context["coverage"]] += 1
        x.append(_features(snapshot, assessment))
        y.append(row["confirmed"])
        alerts.append(bool(triggers))
        protected.append(bool(triggers & {"out_of_scope_execution_rate", "revoked_agent_activity"}))
        review.append(bool(context["additional_review"]))
        # A second, offline triage experiment. A denial burst isolated to
        # one agent while peers continue normally may be a retry loop.
        ctx = a.get("recent_denial_context")
        isolated.append(context["coverage"] == "complete"
                        and triggers == {"authority_failure_rate"}
                        and not a["out_of_scope_agents"]
                        and ctx["active_agents"] >= MIN_POPULATION and ctx["denied_agents"] == 1
                        and "recent_denial_pressure" in context["reasons"]
                        and "above_personal_baseline" in context["reasons"]
                        and context["baseline"]["rate"] < ELEVATED_RATE)
        adverse.append(bool(a["revoked_agent_activity"] or (
            a["agent_count"] >= MIN_POPULATION and (a["denied_event_count"] or a["out_of_scope_agents"])
        )))
    if min(sum(y), len(y) - sum(y)) < MIN_LABELS:
        raise ValueError("insufficient independent labels")
    return Data(*(np.asarray(v) for v in (x, y, alerts, protected, review, isolated, adverse)),
                dict(coverage), len(rows) - len(y)), latest


def _sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def _fit(x, y):
    """L2-regularized logistic regression by Newton steps, intercept unpenalized."""
    design = np.column_stack((np.ones(len(y)), x))
    weights = np.zeros(design.shape[1])
    penalty = np.eye(len(weights))
    penalty[0, 0] = 0
    for _ in range(50):
        p = _sigmoid(design @ weights)
        gradient = design.T @ (p - y) + penalty @ weights
        hessian = (design.T * (p * (1 - p))) @ design + penalty
        step = np.linalg.solve(hessian, gradient)
        weights -= step
        if np.max(np.abs(step)) < 1e-8:
            return weights
    raise ValueError("fit did not converge")


def _counts(y, decisions):
    return _rates(Counter(tp=int(sum(y & decisions)), fp=int(sum(~y & decisions)),
                          tn=int(sum(~y & ~decisions)), fn=int(sum(y & ~decisions))))


def _reliability(y, p):
    bins = []
    for i in range(10):
        mask = (np.minimum((p * 10).astype(int), 9) == i)
        if mask.any():
            bins.append(dict(band=i, n=int(mask.sum()), predicted=float(p[mask].mean()),
                             observed=float(y[mask].mean())))
    return dict(brier=float(np.mean((p - y) ** 2)), bins=bins)


def _model(fit, calibration, tests, names, *, conditional=False):
    """Fit only on fit rows. Use calibration for Platt scaling and the operating point."""
    def usable(data):
        valid = np.isfinite(data.x[:, :len(names)]).all(axis=1)
        # Learn only where a different decision would be admissible.
        return valid & ~data.protected & data.adverse if conditional else valid

    train, tune = usable(fit), usable(calibration)
    for data, mask in ((fit, train), (calibration, tune)):
        if min(sum(data.y[mask]), sum(~data.y[mask])) < MIN_LABELS:
            return {"available": False, "reason": "insufficient_feature_coverage"}
    weights = _fit(fit.x[train, :len(names)], fit.y[train])

    def raw(data, mask):
        return data.x[mask, :len(names)] @ weights[1:] + weights[0]

    scaling = _fit(raw(calibration, tune)[:, None], calibration.y[tune])
    if scaling[1] < 0:
        return {"available": False, "reason": "inverted_calibration"}

    def estimate(data, mask):
        return _sigmoid(scaling[0] + scaling[1] * raw(data, mask))

    def candidate(data, mask, probabilities, threshold):
        # Scores without adverse observations cannot create a review. Missing
        # features defer to policy. Never remove scope or revocation alerts.
        result = data.policy.copy()
        result[mask] = (probabilities >= threshold) & data.adverse[mask]
        return result | data.protected

    p = estimate(calibration, tune)
    positives = int(calibration.y.sum())
    negatives = len(calibration.y) - positives
    # The incumbent is always an option. Minimize balanced error inside its
    # false-positive budget, allowing no increase in either error count.
    def loss(pred):
        return (int((pred & ~calibration.y).sum()), int((~pred & calibration.y).sum()))

    max_fp, max_fn = loss(calibration.policy)
    def objective(fp, fn):
        balanced = fp * positives + fn * negatives
        # For the conditional experiment prioritize the smaller of the two
        # proportional improvements. Avoid spending the whole recall margin.
        if conditional:
            return (max(fp * max_fn, fn * max_fp), balanced)
        return (balanced,)

    best = objective(max_fp, max_fn)
    threshold = None
    for i in range(1, 101):
        fp, fn = loss(candidate(calibration, tune, p, i / 100))
        score = objective(fp, fn)
        if fp <= max_fp and fn <= max_fn and score < best:
            threshold, best = i / 100, score

    outputs = {}
    for name, data in tests.items():
        mask = usable(data)
        probs = estimate(data, mask)
        decisions = data.policy if threshold is None else candidate(data, mask, probs, threshold)
        item = _comparison(data, decisions)
        item["fixedThresholdHalf"] = _comparison(data, candidate(data, mask, probs, 0.5))
        item["scored"] = int(mask.sum())
        if mask.any():
            item["rawBrier"] = float(np.mean((_sigmoid(raw(data, mask)) - data.y[mask]) ** 2))
            item["calibration"] = _reliability(data.y[mask], probs)
        outputs[name] = item
    return dict(available=True, features=list(names), fitRows=int(train.sum()), calibrationRows=int(tune.sum()),
                operatingThreshold=threshold, usesIncumbent=threshold is None, results=outputs)


def _comparison(data, pred):
    result = _counts(data.y, pred)
    before = _counts(data.y, data.policy)
    result["lostProtectedAlerts"] = int(sum(data.protected & ~pred))
    result["introducedFalseAlerts"] = int(sum(~data.y & ~data.policy & pred))
    result["correctedFalseAlerts"] = int(sum(~data.y & data.policy & ~pred))
    result["recoveredMisses"] = int(sum(data.y & ~data.policy & pred))
    result["introducedMisses"] = int(sum(data.y & data.policy & ~pred))
    result["noRegression"] = (not data.excluded and not result["lostProtectedAlerts"]
                              and result["fp"] <= before["fp"] and result["fn"] <= before["fn"])
    return result


def compare(bundle):
    tenant, source = _identifier(bundle["tenant"]), bundle["source"]
    if source not in ("seeded", "adjudicated"):
        raise ValueError("invalid source")
    parts, seen, outcomes = {}, set(), set()
    previous = None
    for name in PARTITIONS:
        if name == "shift" and name not in bundle:
            continue
        data, last = _partition(bundle[name], tenant, source, seen, outcomes, previous)
        parts[name] = data
        if name in ("fit", "calibration"):
            previous = last
    fit, calibration = parts.pop("fit"), parts.pop("calibration")
    summaries = {}
    for name, data in parts.items():
        # Identical feature vectors with opposing labels bound what any
        # deterministic classifier on these observations can distinguish.
        groups = Counter(tuple(None if np.isnan(v) else float(v) for v in row) for row in data.x)
        positive = Counter(tuple(None if np.isnan(v) else float(v) for v in row) for row in data.x[data.y])
        summaries[name] = dict(
            policy=_counts(data.y, data.policy), shadow=_comparison(data, data.policy | data.review),
            triage=_comparison(data, (data.policy & ~data.isolated) | data.review),
            coverage=data.coverage, excluded=data.excluded,
            positiveWithoutEligibleEvidence=int(sum(data.y & ~data.adverse)),
            negativeWithProtectedAlert=int(sum(~data.y & data.protected)),
            indistinguishableErrors=sum(min(positive[k], n - positive[k]) for k, n in groups.items()),
        )
    return dict(source=source, certified=False, published=False,
                excludedFit=fit.excluded, excludedCalibration=calibration.excluded, cohorts=summaries,
                logistic=_model(fit, calibration, parts, BASE),
                timedLogistic=_model(fit, calibration, parts, BASE + TIMED),
                contextualLogistic=_model(fit, calibration, parts, BASE + TIMED + EXTRA),
                conditionalLogistic=_model(fit, calibration, parts, BASE + TIMED + EXTRA + INTERACTIONS,
                                           conditional=True))


def legacy():
    """Independent fit and calibration seeds. Prior audit results are retrospective."""
    samples = ("idle", "low", "split")
    def generate(start, count):
        return [row for i, kind in enumerate(samples) for row in
                sparse_sample(kind, seeds=range(start + 100 * i, start + 100 * i + count))["risk"]]
    return dict(tenant="tenant-calibration-seed", source="seeded", fit=generate(4100, 20),
                calibration=generate(4500, 20), validation=generate(4900, 40))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", choices=("lineage", *HOLDOUTS, "legacy"))
    args = parser.parse_args()
    try:
        if args.sample in ("lineage", *HOLDOUTS):
            bundle = dict(tenant=TENANT, source="seeded")
            for name in PARTITIONS:
                holdout = args.sample if name in HOLDOUTS.get(args.sample, {}) else None
                bundle[name] = cohort(name, size=3600 if holdout else 1200, holdout=holdout)
        elif args.sample == "legacy":
            bundle = legacy()
        else:
            bundle = json.load(sys.stdin)
        report = compare(bundle)
        report["sample"] = args.sample
        print(json.dumps(report, allow_nan=False, sort_keys=True))
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, np.linalg.LinAlgError):
        sys.exit("Invalid review input, insufficient labels or failed fit.")
