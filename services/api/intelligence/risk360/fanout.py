"""Principal fan-out analysis over the lineage projection (AO-9).

Risk owns classification; the lineage projection only supplies neutral counts.
Three rules shape everything here:

  * Scale is context. Agent count, spawn velocity, depth and tool volume are
    reported, and on their own they can never move a principal above ``benign``.
  * Attribution kinds never collapse. An agent in a risky cluster is not a risky
    agent, and resembling risky behaviour is not confirmed malice.
  * Propagation is recorded by kind (exposure, association, influence, verified
    action, inferred relationship) and never turns into a finding about someone
    downstream. Only a verified action is carried as an observed fact.

A signal the evidence cannot support is ``None``, never ``0``.
"""
from __future__ import annotations

from statistics import median
from typing import Any, Iterable, Optional

from graph.operational_intelligence.models import EvidenceRef
from shared.agent_lineage import vocabulary as V
from shared.contracts_models.epistemic import EpistemicStatus

from .contracts import RiskSignal
from .signals import _evidence_id, _signal_id

SOURCE = "agent_lineage_fanout"
DETECTOR_VERSION = "agent_lineage_fanout/6"

#: Reported on every assessment. Thresholds have never been fit to adjudicated
#: outcomes, so nothing here may be read as a calibrated probability.
SHORT_HOURS = 5
LONG_HOURS = 20
SHIFT_SIGMA = 3
MIN_EVENTS = 50
MIN_ONSET_DENIALS = 5
BURST_RATE = 0.15
ONSET_RATE = 0.10
QUIET_RATE = 0.01
POLICY = {
    "closed_hours": SHORT_HOURS, "extended_hours": LONG_HOURS, "shift_sigma": SHIFT_SIGMA,
    "min_events": MIN_EVENTS, "burst_rate": BURST_RATE,
    "sparse_burst_basis": "wilson_lower", "sparse_burst_z": SHIFT_SIGMA,
    "sparse_onset_basis": "wilson95_lower", "sparse_pair_hours": 2,
    "onset_rate": ONSET_RATE, "quiet_rate": QUIET_RATE, "min_onset_denials": MIN_ONSET_DENIALS,
    "version": DETECTOR_VERSION, "calibrated": False, "elevated_rate": 0.05, "min_population": 5,
}
#: Evidence of misbehaviour, as opposed to mere size. Only these drive a segment.
BEHAVIORAL_SIGNALS = frozenset({
    "authority_failure_rate", "revoked_agent_activity", "out_of_scope_execution_rate",
})
#: Rates at or above this are elevated. Deliberately uncalibrated and reported as
#: heuristic: the score is ``None`` and the claim state ``DERIVED``.
ELEVATED_RATE = POLICY["elevated_rate"]
MIN_POPULATION = POLICY["min_population"]


def _rate(numerator: Optional[int], denominator: Optional[int]) -> Optional[float]:
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator, 6)


def temporal_profile(activity: dict[str, Any]) -> dict[str, Any]:
    """Spawn acceleration against the principal's own history."""
    timeline = activity.get("spawn_timeline") or []
    if not timeline:
        return {
            "baseline_agent_count": None, "current_agent_count": None, "spawn_rate": None,
            "historical_percentile": None, "burst_at": None, "acceleration": None,
            "timeline_truncated": bool(activity.get("spawn_timeline_truncated")),
        }
    counts = [count for _, count in timeline]
    current_at, current = timeline[-1]
    peak_at, peak = max(timeline, key=lambda item: (item[1], -item[0]))
    earlier = counts[:-1]
    baseline = median(earlier) if earlier else None
    percentile = (
        round(sum(1 for value in earlier if value <= current) / len(earlier), 4) if earlier else None
    )
    bucket = activity.get("bucket_seconds") or 60.0
    return {
        "baseline_agent_count": baseline,
        "current_agent_count": current,
        "spawn_rate": round(peak / bucket, 4),
        "historical_percentile": percentile,
        "burst_at": peak_at,
        "acceleration": round(peak / baseline, 4) if baseline else None,
        "timeline_truncated": bool(activity.get("spawn_timeline_truncated")),
    }


def _identity_churn(summary: dict[str, Any], agents: Optional[int]) -> Optional[float]:
    definitions = summary.get("unique_agent_definitions")
    if definitions is None or not agents:
        return None
    return round(max(0.0, 1 - definitions / agents), 6)


def _shifted(n: int, d: int, prior_n: int, prior_d: int) -> bool:
    """Compare non-overlapping periods using the pooled two-proportion standard error."""
    p = (d + prior_d) / (n + prior_n)
    variance = p * (1 - p) * (1 / n + 1 / prior_n)
    return (d / n - prior_d / prior_n) ** 2 > SHIFT_SIGMA ** 2 * variance


def validated_hour_totals(
    hours: Any, disclosure: Any, events: int, denied: int,
) -> tuple[int, int, int, int] | None:
    """Return recent and older closed event/denial counts for a consistent snapshot."""
    if (not isinstance(hours, list) or len(hours) not in (SHORT_HOURS + 1, LONG_HOURS + 1)
            or not isinstance(disclosure, dict) or disclosure.get("completeness") != "complete"
            or disclosure.get("truncated") is not False):
        return None

    from shared.temporal.instant import parse_instant_strict

    try:
        boundary = int(parse_instant_strict(disclosure["as_of"]).timestamp() // 3600) * 3600
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    closed = len(hours) - 1
    volume = failures = older_n = older_d = 0
    for index, row in enumerate(hours):
        if not isinstance(row, dict):
            return None
        start, n, d = row.get("start"), row.get("events"), row.get("denied")
        if (type(start) is not int or start != boundary + (index - closed) * 3600
                or type(n) is not int or type(d) is not int or not 0 <= d <= n
                or (closed == LONG_HOURS and index < closed and n == 0)):
            return None
        if index < closed - SHORT_HOURS:
            older_n += n
            older_d += d
        elif index < closed:
            volume += n
            failures += d
    current = hours[-1]
    if (older_d + failures + current["denied"] > denied
            or older_n - older_d + volume - failures + current["events"] - current["denied"] > events - denied):
        return None
    return volume, failures, older_n, older_d


def _denial_measurement(summary: dict[str, Any]) -> tuple[Optional[float], str]:
    """Select an evidenced rate, never a mean of rates or a sum of snapshots.

    The engine emits five or twenty closed hours plus the open hour. The open hour
    can escalate a decision but cannot dilute the last complete measurement.
    """
    activity = summary.get("activity") or {}
    events = activity.get("event_count")
    denied = activity.get("denied_event_count")
    if (type(events) is not int or events <= 0 or type(denied) is not int or not 0 <= denied <= events):
        return None, "unavailable"
    fallback = (_rate(denied, events), "cumulative")
    hours = activity.get("decision_hours") or []
    disclosure = summary.get("disclosure") or {}
    totals = validated_hour_totals(hours, disclosure, events, denied)
    if totals is None:
        return fallback
    volume, failures, older_n, older_d = totals
    current, latest = hours[-1], hours[-2]

    # Explicit idle hours and low volume rule out pooling. Walk backwards
    # so a closed hour is never compared with events that happened later.
    if volume < MIN_EVENTS or any(row["events"] == 0 for row in hours[:-1]):
        from shared.measurement.uncertainty import wilson_interval

        prior_n, prior_d = events, denied
        for row, phase in ((current, "open"), (latest, "closed")):
            n, d = row["events"], row["denied"]
            prior_n -= n
            prior_d -= d
            if d < MIN_ONSET_DENIALS:
                continue
            # Require stronger evidence for a standalone burst. A sustained
            # increase can also qualify against a populated, quiet history.
            if wilson_interval(d, n, z=SHIFT_SIGMA)[0] >= BURST_RATE:
                return _rate(d, n), f"sparse_{phase}_burst"
            if (n >= MIN_EVENTS and prior_n >= MIN_EVENTS and prior_d / prior_n <= QUIET_RATE
                    and wilson_interval(d, n)[0] >= ONSET_RATE):
                return _rate(d, n), f"sparse_{phase}_onset"

        # A UTC boundary can split one burst. Require activity above the
        # burst threshold on both sides, and the same combined support as
        # a standalone burst. Never borrow across an idle or quiet hour.
        for first, second, phase in ((latest, current, "open"), (hours[-3], latest, "closed")):
            if any(not hour["events"] or hour["denied"] / hour["events"] < BURST_RATE
                   for hour in (first, second)):
                continue
            n = first["events"] + second["events"]
            d = first["denied"] + second["denied"]
            if d >= MIN_ONSET_DENIALS and wilson_interval(d, n, z=SHIFT_SIGMA)[0] >= BURST_RATE:
                return _rate(d, n), f"sparse_{phase}_pair"
        return fallback

    # Keep a sudden increase after quiet history visible. For an hour still
    # in progress, wait for five actual denials before reacting to a burst.
    for row, prior_n, prior_d, phase in (
        (current, volume, failures, "open"),
        (latest, volume - latest["events"], failures - latest["denied"], "closed"),
    ):
        n, d = row["events"], row["denied"]
        if not n or (phase == "open" and d < MIN_ONSET_DENIALS):
            continue
        if d / n >= BURST_RATE:
            return _rate(d, n), f"{phase}_burst"
        if (n >= MIN_EVENTS and d >= MIN_ONSET_DENIALS and d / n >= ONSET_RATE
                and prior_n >= MIN_EVENTS and prior_d / prior_n <= QUIET_RATE):
            return _rate(d, n), f"{phase}_onset"
        # Detect moderate new activity against a longer, quiet history.
        if (older_n >= MIN_EVENTS and n >= MIN_EVENTS and d >= MIN_ONSET_DENIALS
                and d / n >= ELEVATED_RATE and (prior_d + older_d) / (prior_n + older_n) <= QUIET_RATE
                and _shifted(n, d, prior_n + older_n, prior_d + older_d)):
            return _rate(d, n), f"{phase}_onset"
    if older_n >= MIN_EVENTS:
        if _shifted(volume, failures, older_n, older_d):
            return _rate(failures, volume), "recent_shift"
        return _rate(failures + older_d, volume + older_n), "twenty_closed_hours"
    return _rate(failures, volume), "five_closed_hours"


def fanout_signals(summary: dict[str, Any]) -> dict[str, Optional[float]]:
    """The work order's fan-out vocabulary. Unsupported signals stay ``None``."""
    return _signals(summary, _denial_measurement(summary)[0])


def _signals(summary: dict[str, Any], denial_rate: Optional[float]) -> dict[str, Optional[float]]:
    activity = summary.get("activity") or {}
    agents = activity.get("agent_count")
    wallets = activity.get("wallet_count")
    providers = activity.get("provider_count")
    tools = activity.get("tool_count")
    transactions = activity.get("transaction_count")
    instance_total = activity.get("instance_total")
    temporal = temporal_profile(activity)
    signals: dict[str, Optional[float]] = {
        "agent_spawn_velocity": temporal["spawn_rate"],
        "delegation_fanout": activity.get("max_direct_fanout"),
        "delegation_depth": summary.get("max_delegation_depth"),
        "ephemeral_agent_ratio": _rate(activity.get("ephemeral_agents"), agents),
        "new_agent_rate": temporal["current_agent_count"],
        "cross_wallet_fanout": wallets or None,
        "tool_fanout": tools or None,
        "provider_fanout": providers or None,
        "transaction_fanout": transactions or None,
        "runtime_churn": _rate(instance_total, agents) if instance_total else None,
        # Agent ids beyond the logical identities they report. Context, never a trigger.
        "identity_churn": _identity_churn(summary, agents),
        "authority_failure_rate": denial_rate,
        "revoked_agent_activity": activity.get("revoked_agent_activity"),
        "out_of_scope_execution_rate": _rate(activity.get("out_of_scope_agents"), agents),
        "shared_infrastructure_density": _rate(activity.get("shared_infra_largest_share"), agents),
        # Largest same-window, same-tools group. An uncalibrated share, context only.
        "coordinated_execution_score": _rate(activity.get("largest_coordinated_group"), agents),
    }
    return {name: signals[name] for name in V.FANOUT_RISK_SIGNALS}


def assess_principal(
    summary: dict[str, Any],
    *,
    clusters: Iterable[dict[str, Any]] = (),
    confirmed_malicious_agents: Optional[int] = None,
) -> dict[str, Any]:
    """Segment one principal's population. Scale alone never elevates anything."""
    from .fanout_review import behavioral_review

    activity = summary.get("activity") or {}
    if confirmed_malicious_agents is None:
        confirmed_malicious_agents = activity.get("confirmed_malicious_agents")
    agents = activity.get("agent_count")
    denial_rate, basis = _denial_measurement(summary)
    signals = _signals(summary, denial_rate)
    triggered = triggered_signals(signals, agents)
    clusters = list(clusters)
    unresolved = summary.get("unresolved_agents")
    probabilistic = summary.get("probabilistic_agents")
    risk_flagged = summary.get("risk_flagged_agents")
    verified_effects = activity.get("verified_effect_count")
    # Elevated counts only what the evidence directly names, never the whole fleet.
    violators = (activity.get("out_of_scope_agents") or 0) + (activity.get("revoked_agents") or 0)
    elevated = None
    if agents is not None:
        elevated = min(agents, violators) if triggered else 0
    if agents is None:
        benign = None
    else:
        # ``agents`` counts linked agents only; unresolved ones are their own segment.
        benign = max(0, agents - (elevated or 0) - (confirmed_malicious_agents or 0))
    level = "unknown" if agents is None else ("elevated" if triggered else "no_behavioral_indicators")
    if confirmed_malicious_agents:
        level = "confirmed_activity"
    return {
        "tenant_id": summary.get("tenant_id"),
        "principal_entity_id": summary.get("principal_entity_id"),
        "assessment_level": level,
        "scale_is_context": True,
        "policy": {**POLICY, "authority_failure_basis": basis},
        "segments": {
            "attributable_agents": agents,
            "no_indicators": benign,
            "unresolved": _sum_known(unresolved, probabilistic),
            "elevated_risk": elevated,
            "confirmed_abusive": confirmed_malicious_agents,
        },
        "attribution_kinds": _attribution_kinds(summary, clusters, triggered, confirmed_malicious_agents),
        "signals": signals,
        "triggered_signals": sorted(triggered),
        "behavior_review": behavioral_review(summary, triggered),
        "context_signals": sorted(name for name, value in signals.items()
                                  if value is not None and name not in BEHAVIORAL_SIGNALS),
        "temporal": temporal_profile(activity),
        "propagation": _propagation(summary),
        "attribution": {
            "verified_links": summary.get("verified_links"),
            "inferred_links": summary.get("inferred_links"),
            "probabilistic_links": probabilistic,
            "unresolved_links": unresolved,
            "note": "Verified and inferred links are separate claims; a suspected cluster proves no common control.",
        },
        "verified_external_effects": verified_effects,
        "disclosure": summary.get("disclosure"),
    }


def _sum_known(*values: Optional[int]) -> Optional[int]:
    return None if any(value is None for value in values) else sum(values)  # type: ignore[arg-type]


def triggered_signals(signals: dict[str, Optional[float]], agents: Optional[int]) -> set[str]:
    # Verified activity after revocation is a direct observation. Only
    # the two rate rules require a minimum fleet size.
    revoked = signals.get("revoked_agent_activity")
    triggered = {"revoked_agent_activity"} if type(revoked) in (int, float) and revoked > 0 else set()
    if not agents or agents < MIN_POPULATION:
        return triggered
    for name in ("authority_failure_rate", "out_of_scope_execution_rate"):
        value = signals.get(name)
        if value is not None and value >= ELEVATED_RATE:
            triggered.add(name)
    return triggered


def _attribution_kinds(
    summary: dict[str, Any], clusters: list[dict[str, Any]], triggered: set[str],
    confirmed: Optional[int],
) -> dict[str, Optional[int]]:
    """Each kind of risk relationship counted on its own; none implies another."""
    activity = summary.get("activity") or {}
    flagged_cluster_members = sum(
        cluster.get("member_count") or 0 for cluster in clusters if cluster.get("risk_flagged_count")
    ) if clusters else None
    return {
        "agent_is_risky": summary.get("risk_flagged_agents"),
        "agent_in_risky_cluster": flagged_cluster_members,
        "delegated_by_risky_actor": activity.get("delegated_by_risky_actor"),
        "interacted_with_risky_resource": activity.get("interacted_with_risky_resource"),
        "resembles_risky_behavior": activity.get("resembles_risky_behavior"),
        "confirmed_malicious": confirmed,
    }


def _propagation(summary: dict[str, Any]) -> list[dict[str, Any]]:
    activity = summary.get("activity") or {}
    return [
        {"kind": "verified_action", "subject": "external_effect", "count": activity.get("verified_effect_count"),
         "statement": "Effects with attested or reconciled evidence."},
        {"kind": "exposure", "subject": "wallet", "count": activity.get("wallet_count"),
         "statement": "Wallets touched by this population; touching a wallet implicates no owner."},
        {"kind": "association", "subject": "tool", "count": activity.get("tool_count"),
         "statement": "Tools used by this population; shared tool use is not coordination."},
        {"kind": "influence", "subject": "child_agent", "count": summary.get("indirect_agents"),
         "statement": "Agents delegated below the direct links."},
        {"kind": "inferred_relationship", "subject": "agent", "count": summary.get("inferred_links"),
         "statement": "Links resting on non-proof evidence."},
    ]


def _refs(summary: dict[str, Any], kind: str) -> list[EvidenceRef]:
    principal = summary.get("principal_entity_id")
    return [EvidenceRef(
        id=_evidence_id("agent_lineage", principal=principal, signal=kind),
        type="annotation",
        source=f"principal_agent_lineage_summary:{principal}",
    )]


def signals_from_assessment(
    summary: dict[str, Any], assessment: dict[str, Any], *, subject_kind: str = "entity",
) -> list[RiskSignal]:
    """Canonical Risk360 signals. Only behavioural triggers produce one; size never does."""
    tenant = summary["tenant_id"]
    principal = summary["principal_entity_id"]
    out = []
    for name in assessment["triggered_signals"]:
        claim = (
            EpistemicStatus.OBSERVED if name == "revoked_agent_activity" else EpistemicStatus.DERIVED
        )
        value = assessment["signals"].get(name)
        out.append(RiskSignal(
            signal_id=_signal_id(producer=SOURCE, tenant=tenant, principal=principal, kind=name),
            tenant_id=tenant, subject_kind=subject_kind, subject_id=principal, risk_dimension="agentic",
            claim_state=claim, confidence=None, evidence_refs=_refs(summary, name),
            source=f"{SOURCE}.{name}", detector_version=DETECTOR_VERSION, score=None,
            value=float(value) if value is not None else None,
        ))
    confirmed = assessment["segments"].get("confirmed_abusive")
    if confirmed:
        name = "confirmed_malicious_agents"
        out.append(RiskSignal(
            signal_id=_signal_id(producer=SOURCE, tenant=tenant, principal=principal, kind=name),
            tenant_id=tenant, subject_kind=subject_kind, subject_id=principal, risk_dimension="agentic",
            claim_state=EpistemicStatus.VERIFIED, confidence=None, evidence_refs=_refs(summary, name),
            source=f"{SOURCE}.{name}", detector_version=DETECTOR_VERSION, score=None, value=float(confirmed),
        ))
    return out
