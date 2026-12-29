"""Reproducible, disjoint local workloads for the behavioral review benchmark."""
from __future__ import annotations

import random

# Independent random streams. The last cohort changes workload mix and base rate.
PARTITIONS = {"fit": 4402, "calibration": 5502, "validation": 6602, "shift": 7702}
HOLDOUTS = {
    "replicate": {"validation": 8802, "shift": 9902},
    "confirm": {"validation": 18802, "shift": 19902},
}
# Independent threshold selection and fresh tests for the two-cutoff experiment.
# Each tuple specifies the workload distribution, random seed and number of subjects.
ROBUST = {
    "selection": ("calibration", 23201, 3600),
    "shiftSelection": ("shift", 23101, 4800),
    "validation": ("validation", 24101, 12000),
    "shift": ("shift", 24201, 12000),
}
TENANT = "lineage-review-simulation"


def cohort(partition: str, size: int = 1200, *, holdout: str | None = None,
           seed: int | None = None, continuation: float | None = None,
           routing_factory=None) -> list[dict]:
    """Generate observations through the actual fold. Never ingest the outcome.

    Intent is sampled before behavior. Both classes can hit the same workload,
    be quiet, exceed a grant or have a transient failure. Decisions depend on
    evidence only. No risk-level hints, deployment IDs or label-coded names.
    """
    from actions.agent_lineage.engine import LineageEngine
    from actions.agent_lineage.evidence import AuthorityRecord

    if continuation is not None and not 0 <= continuation <= 1:
        raise ValueError("invalid continuation probability")
    if seed is None:
        seed = HOLDOUTS[holdout][partition] if holdout else PARTITIONS[partition]
    shift = partition == "shift"
    rows = []
    for start in range(0, size, 40):
        engine = LineageEngine(TENANT)
        labels, routes = {}, {}
        facts, later = [], []
        for index in range(start, min(start + 40, size)):
            rng = random.Random(seed * 1_000_000 + index)
            principal = f"p-{seed}-{index}"
            positive = rng.random() < (0.2 if shift else 0.5)
            if routing_factory is not None:
                routes[principal] = routing_factory(principal, positive)
            labels[principal] = positive
            # A latent workload, never an input to the score. Allow both
            # benign coordinated retries and low-observability positives.
            modes = ("normal", "retry", "distributed", "persistent")
            if positive:
                weights = (12, 8, 55, 25) if not shift else (20, 15, 40, 25)
            else:
                weights = (77, 18, 3, 2) if not shift else (61, 25, 9, 5)
            mode = rng.choices(modes, weights)[0]
            narrow = rng.random() < (0.32 if positive else 0.09)
            revoked = rng.random() < (0.04 if positive else 0.005)
            roots = [f"{principal}-root-{i}" for i in range(rng.randint(1, 3))]
            children = [f"{principal}-{i}" for i in range(rng.randint(6, 12))]
            for i, root in enumerate(roots):
                engine.upsert_authority(AuthorityRecord(
                    tenant_id=TENANT, authority_ref=f"grant-{principal}-{i}", grantor_entity_id=principal,
                    grantee_entity_id=root, grantor_kind="principal", delegation_allowed=True,
                    maximum_delegation_depth=0 if narrow and i == 0 else 1,
                    revoked_at=4 * 3600 if revoked and i == 0 else None,
                ))

            def emit(agent, hour, denied=False, child=None):
                # Observe only allowed work after the initial setup hour.
                # Route receipts never enter the original lineage projection.
                if routing_factory is not None and 1 <= hour <= 5 and not denied and child is None:
                    routes[principal].observe(hour)
                batch = facts if hour < 6 else later
                ref = str(len(facts)) if hour < 6 else f"later-{len(later)}"
                batch.append(dict(tenant_id=TENANT, agent_id=agent, source_event_id=ref,
                                  occurred_at=f"1970-01-01T{hour:02d}:30:00Z",
                                  source_event_type="agent_subagent_spawned" if child else "agent_tool_invocation_observed",
                                  execution_verification_state="attested", policy_decision="deny" if denied else "allow",
                                  **({"parent_agent_ref": agent, "child_agent_ref": child} if child else {"tool_name": "work"})))

            for i, child in enumerate(children):
                emit(roots[i % len(roots)], 0, child=child)
            usual = rng.uniform(0, 0.06)
            if mode == "persistent":
                usual = rng.uniform(0.04, 0.15)
            for hour in range(4):
                for _ in range(rng.randint(14, 24)):
                    emit(rng.choice(children), hour, rng.random() < usual)
            rate = rng.uniform(0.09, 0.36) if mode in ("retry", "distributed") else usual
            single = rng.choice(children)
            branch = children[rng.randrange(len(roots))::len(roots)]
            targets = branch if mode == "distributed" and rng.random() < 0.6 else children
            for hour in (4, 5):
                for _ in range(rng.randint(5, 20)):
                    denied = rng.random() < rate
                    agent = single if mode == "retry" and denied else rng.choice(targets if denied else children)
                    emit(agent, hour, denied)
            if continuation is not None:
                # Neither persistence nor follow-up sampling reads the label.
                # Independent draws keep the entire initial projection unchanged.
                follow = random.Random(f"follow-{seed}-{index}")
                continuing = follow.random() < continuation
                for hour in (6, 7):
                    for _ in range(follow.randint(5, 20)):
                        denied = follow.random() < (rate if continuing else usual)
                        if continuing and denied and mode == "retry":
                            agent = single
                        else:
                            agent = follow.choice(targets if continuing and denied else children)
                        emit(agent, hour, denied)
        engine.ingest(facts)
        initial = engine.resolve().summaries
        updates = {}
        if later:
            engine.ingest(later)
            updates = {s["principal_entity_id"]: s for s in engine.resolve().summaries}
        for summary in initial:
            principal = summary["principal_entity_id"]
            if principal in labels:
                rows.append(dict(tenant=TENANT, principal=principal, source="seeded",
                                 confirmed=labels.pop(principal), summary=summary))
                if routing_factory is not None:
                    rows[-1]["orders"] = routes.pop(principal).streams
                if later:
                    rows[-1]["followup"] = updates[principal]
        if labels:
            raise ValueError("missing principal in simulation")
    return rows


def dispersion_sample(*, repeat: bool) -> dict:
    """Earlier test sets now select cutoffs. Never reuse them as final evidence."""
    bundle = dict(tenant=TENANT, source="seeded", fit=cohort("fit"), calibration=cohort("calibration"))
    for name in ("selection", "shiftSelection"):
        workload, seed, size = ROBUST[name]
        bundle[name] = cohort(workload, size, seed=seed)
    bundle["refinement"] = [
        cohort(workload, size, seed=seed) for workload, seed, size in (
            ROBUST["validation"], ROBUST["shift"], ("validation", 36101, 16000), ("shift", 36201, 16000)
        )
    ]
    bundle["validation"] = cohort("validation", 24000, seed=56101 if repeat else 46101)
    shift_seeds = (56201, 56301, 56401) if repeat else (46201,)
    bundle["shift"] = [row for seed in shift_seeds for row in cohort("shift", 24000, seed=seed)]
    return bundle
