"""Generate stable-behavior holdouts for the offline lineage shadow only.

The current window uses the same random draw order as seed_corpus. Four extra
windows keep the volume and denial propensity fixed. No production labels,
self-reported risk levels, deployment IDs or model scores enter the detector.
"""
from __future__ import annotations

import argparse
import json
import random
import sys

TENANT = "tenant-calibration-seed"


def cohort(seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for index in range(160):
        confirmed = index % 2 == 1
        if confirmed:
            limit = rng.choice((1, 1, 2))
            depth = rng.choice((2, 3, 4))
            probability = rng.uniform(0, 0.35)
        else:
            limit = 1 if rng.random() < 0.15 else 3
            depth = rng.choice((1, 2, 3))
            probability = rng.uniform(0, 0.06)
        per_level = rng.randint(8, 30) // depth
        children = depth * per_level
        denied = 0
        for _ in range(4 * children):
            denied += rng.random() < probability
            if confirmed:
                rng.random()  # seed_corpus draws a risk level here, unused by this replay
        current = dict(start=4, end=5, complete=True, events=1 + 5 * children, denied=denied,
                       agents=1 + children, outOfScope=max(0, depth - limit) * per_level, revoked=0)
        rows.append((probability, current, confirmed))

    cases = []
    for index, (probability, current, confirmed) in enumerate(rows):
        windows = []
        for start in range(4):
            denied = sum(rng.random() < probability for _ in range(4 * (current["agents"] - 1)))
            windows.append(dict(start=start, end=start + 1, complete=True, events=current["events"], denied=denied))
        cases.append(dict(tenant=TENANT, principal=f"case-{seed}-{index}", source="seeded",
                          asOf=5, windows=[*windows, current], confirmed=confirmed))
    return cases


def verify_against_engine(seed: int, cases: list[dict]) -> None:
    """Optional parity check from the repo root with PYTHONPATH=services/api."""
    from actions.agent_lineage.calibration import seed_corpus

    points = {p["principal"]: p for p in seed_corpus(seed=seed)["points"]}
    if len(points) != len(cases):
        raise ValueError("different population")
    for index, case in enumerate(cases):
        point = points[f"human:cal-{index}"]
        current = case["windows"][-1]
        signals = point["signals"]
        if (point["confirmed"] != case["confirmed"] or point["agent_count"] != current["agents"]
                or signals["authority_failure_rate"] != round(current["denied"] / current["events"], 6)
                or signals["out_of_scope_execution_rate"] != round(current["outOfScope"] / current["agents"], 6)
                or signals["revoked_agent_activity"] != 0):
            raise ValueError(f"seed {seed} differs from lineage engine at case {index}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reference", action="store_true", help="use original seeds 11-14 instead of 200-299")
    group.add_argument("--replicate", action="store_true", help="repeat with separate seeds 500-599")
    parser.add_argument("--verify-engine", action="store_true", help="compare each current row with LineageEngine")
    args = parser.parse_args()
    rows = []
    seeds = range(500, 600) if args.replicate else range(200, 300)
    for seed in (range(11, 15) if args.reference else seeds):
        cases = cohort(seed)
        if args.verify_engine:
            verify_against_engine(seed, cases)
        rows.extend(cases)
    json.dump(dict(tenant=TENANT, source="seeded", trainingIds=[], risk=rows), sys.stdout, separators=(",", ":"))
    print()


if __name__ == "__main__":
    main()
