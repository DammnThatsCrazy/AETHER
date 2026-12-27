"""Calibration labels for fan-out thresholds (C4, decision 2026-11-24: seeded first).

Three label sources, kept apart and always reported by source:

* **human**: a person's adjudication (``agent_lineage_adjudications``). The only
  source of ``confirmed_malicious`` and the only one that may raise risk.
* **automated**: labels proposed from strong, independent evidence in the
  tenant's own lineage (table ``agent_lineage_calibration_labels``). Used for
  calibration only; never shown as a verdict and never raises risk.
* **seeded**: a synthetic corpus of labelled principals run through the real
  :class:`LineageEngine` and :func:`fanout_signals`, so thresholds can be
  evaluated before a tenant has adjudications. Behaviour overlaps on purpose
  (noisy benign principals, quiet malicious ones), so the corpus does not make
  any threshold look perfect.

:func:`calibration_report` evaluates each source separately and recommends a
threshold from the strongest source that has enough labels: human, then human
plus automated, then seeded. ``label_basis`` says which one it used.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository

from .evidence import AuthorityRecord

SEED_TENANT = "tenant-calibration-seed"
_BASE = datetime(2026, 9, 1, 8, 0, 0, tzinfo=timezone.utc)

# Automated labelling needs this many observed events before a principal can
# be labelled at all, and the evidence must be unambiguous in one direction.
AUTO_MIN_EVENTS = 50
AUTO_MALICIOUS_MIN_REVOKED_ACTIVITY = 1
AUTO_MALICIOUS_MIN_OUT_OF_SCOPE_RATE = 0.2
AUTO_BENIGN_MAX_RATE = 0.0


class CalibrationLabelRepository(BaseRepository):
    """Seeded and automated labels (never human verdicts)."""

    def __init__(self) -> None:
        super().__init__("agent_lineage_calibration_labels")


def _at(seconds: float) -> str:
    return (_BASE + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def seed_corpus(principals: int = 160, seed: int = 11) -> dict[str, Any]:
    """Synthetic principals, each with a small agent tree, labelled by construction."""
    from .engine import LineageEngine

    rng = random.Random(seed)
    engine = LineageEngine(SEED_TENANT)
    labels: dict[str, bool] = {}
    sequence = 0

    def fact(agent: str, event: str, at: float, **extra: Any) -> dict[str, Any]:
        nonlocal sequence
        sequence += 1
        return {"tenant_id": SEED_TENANT, "source_event_id": f"cal-{sequence}", "source_event_type": event,
                "agent_id": agent, "occurred_at": _at(at), **extra}

    facts: list[dict[str, Any]] = []
    for index in range(principals):
        principal = f"human:cal-{index}"
        malicious = index % 2 == 1
        labels[principal] = malicious
        orch = f"cal-{index}-orch"
        # Benign principals mostly grant room to delegate; some are misconfigured
        # (tight limits), so benign out-of-scope activity exists in the corpus.
        if malicious:
            limit = rng.choice((1, 1, 2))
            depth = rng.choice((2, 3, 4))
            denial = rng.uniform(0.0, 0.35)  # some malicious principals are quiet
        else:
            misconfigured = rng.random() < 0.15
            limit = 1 if misconfigured else 3
            depth = rng.choice((1, 2, 3))
            denial = rng.uniform(0.0, 0.06)
        engine.upsert_authority(AuthorityRecord(
            tenant_id=SEED_TENANT, authority_ref=f"cal-grant-{index}", grantor_entity_id=principal,
            grantee_entity_id=orch, grantor_kind="principal", delegation_allowed=True,
            maximum_delegation_depth=limit, evidence_refs=(f"delegation:cal-grant-{index}",)))
        start = index * 1000.0
        facts.append(fact(orch, "agent_tool_invocation_observed", start, tool_name="plan",
                          deployment_id=f"dep-cal-{index}", execution_verification_state="deployment_verified",
                          source_run_id=f"run-{orch}", risk_level="low"))
        parents = [orch]
        agents = rng.randint(8, 30)
        made = 0
        for level in range(depth):
            current = []
            for _ in range(max(1, agents // depth)):
                made += 1
                agent = f"cal-{index}-{made}"
                parent = parents[made % len(parents)]
                at = start + 10 + made
                facts.append(fact(parent, "agent_subagent_spawned", at, parent_agent_ref=parent,
                                  child_agent_ref=agent, execution_verification_state="attested",
                                  deployment_id=f"dep-cal-{index}"))
                for step in range(4):
                    extra: dict[str, Any] = {}
                    if rng.random() < denial:
                        extra["policy_decision"] = "denied"
                    facts.append(fact(agent, "agent_tool_invocation_observed", at + 1 + step, tool_name="work",
                                      deployment_id=f"dep-cal-{index}-{level}",
                                      execution_verification_state="deployment_verified",
                                      source_run_id=f"run-{agent}",
                                      risk_level="high" if malicious and rng.random() < 0.1 else "low",
                                      **extra))
                current.append(agent)
            parents = current or parents
    engine.ingest(facts)
    result = engine.resolve()
    from intelligence.risk360.fanout import fanout_signals

    points = []
    for summary in result.summaries:
        principal = summary.get("principal_entity_id")
        if principal in labels:
            points.append({"principal": principal, "signals": fanout_signals(summary),
                           "tenant_id": SEED_TENANT, "agent_count": summary["activity"]["agent_count"],
                           "confirmed": labels[principal], "source": "seeded"})
    return {"principals": principals, "seed": seed, "points": points}


_SEED_CACHE: dict[str, Any] = {}


def seed_corpus_cached() -> dict[str, Any]:
    """The default seed corpus, built once per process (about a second)."""
    if "corpus" not in _SEED_CACHE:
        _SEED_CACHE["corpus"] = seed_corpus()
    return _SEED_CACHE["corpus"]


def automated_label(summary: dict[str, Any], signals: dict[str, Any]) -> Optional[bool]:
    """Label a principal only when its own evidence is unambiguous; else None.

    Malicious: verified activity after a revocation, or a high out-of-scope
    execution rate, with enough observed events. Benign: no denials, no
    out-of-scope execution and no revoked activity over enough events. Shared
    infrastructure, similar behaviour or repeated tools never label anyone.
    """
    activity = summary.get("activity") or {}
    events = activity.get("event_count") or 0
    if events < AUTO_MIN_EVENTS:
        return None
    revoked = signals.get("revoked_agent_activity") or 0
    out_of_scope = signals.get("out_of_scope_execution_rate") or 0.0
    failures = signals.get("authority_failure_rate") or 0.0
    if revoked >= AUTO_MALICIOUS_MIN_REVOKED_ACTIVITY or out_of_scope >= AUTO_MALICIOUS_MIN_OUT_OF_SCOPE_RATE:
        return True
    # A quiet recent period must not erase earlier denials from the label.
    denied = activity.get("denied_event_count")
    if (type(denied) is int and denied == 0 and revoked == 0
            and out_of_scope <= AUTO_BENIGN_MAX_RATE and failures <= AUTO_BENIGN_MAX_RATE):
        return False
    return None


async def generate_automated_labels(tenant_id: str, summaries: Iterable[dict[str, Any]], *,
                                    repo: Optional[CalibrationLabelRepository] = None) -> dict[str, int]:
    """Write automated labels for principals whose evidence is unambiguous."""
    from intelligence.risk360.fanout import fanout_signals

    repo = repo or CalibrationLabelRepository()
    written = skipped = 0
    for summary in summaries:
        principal = summary.get("principal_entity_id")
        if not principal:
            continue
        signals = fanout_signals(summary)
        label = automated_label(summary, signals)
        if label is None:
            skipped += 1
            continue
        key = f"{tenant_id}:auto:{principal}"
        row = {"id": key, "tenant_id": tenant_id, "principal_entity_id": principal,
               "label": "malicious" if label else "benign",
               "source": "automated", "signals": signals,
               "labelled_at": datetime.now(timezone.utc).isoformat()}
        await (repo.update(key, row) if await repo.find_by_id(key) else repo.insert(key, row))
        written += 1
    return {"written": written, "skipped_ambiguous": skipped}


def calibration_report(*, human: list[dict[str, Any]], automated: list[dict[str, Any]],
                       seeded: list[dict[str, Any]]) -> dict[str, Any]:
    from intelligence.risk360.fanout_calibration import evaluate

    by_source = {"human": evaluate(human), "human_and_automated": evaluate(human + automated),
                 "seeded": evaluate(seeded)}
    basis = next((name for name in ("human", "human_and_automated", "seeded")
                  if by_source[name]["sufficient"]), None)
    return {
        "label_counts": {"human": len(human), "automated": len(automated), "seeded": len(seeded)},
        "by_source": by_source,
        "label_basis": basis,
        "recommended_threshold": by_source[basis]["recommended_threshold"] if basis else None,
        # Only a human-labelled fit counts as calibrated for this tenant.
        "calibrated": basis == "human",
    }


__all__ = [
    "CalibrationLabelRepository",
    "automated_label",
    "calibration_report",
    "generate_automated_labels",
    "seed_corpus",
    "seed_corpus_cached",
]
