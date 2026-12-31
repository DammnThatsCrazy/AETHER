"""The whole 360 catalog, read from every seeded journey's tenant (WO-08).

Run as a script. Each seeded journey runs in its own process exactly as its own
script (``catalog_probe.py``), and afterwards reads every product 360 surface for
every subject it touched. The results merge into one catalog: per surface and
required slot, the best state any journey's subject reached, which subject, and
the reasons of that read.

Prints ``SEEDED_CATALOG_RESULT <json>``. ``test_seeded_catalog_run.py`` checks it
against the slot acceptance ledger, so a slot the catalog shows available while
its registry entry still claims a partial reason (or awaits proof) is reported.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from catalog_probe import RANK  # noqa: E402

#: Journeys whose tenants the catalog reads.
JOURNEYS = (
    "seeded_profile_journey.py",
    "seeded_campaign_journey.py",
    "seeded_provider_journey.py",
    "seeded_cross_device_journey.py",
    "seeded_agentic_journey.py",
    "seeded_agent_identity_journey.py",
    "seeded_agentic_slots_journey.py",
    "seeded_people_slots_journey.py",
    "seeded_commerce_slots_journey.py",
    "seeded_comms_journey.py",
    "seeded_social_journey.py",
    "seeded_onboarding_journey.py",
    "seeded_choice_journey.py",
)
#: Several times longer than the rest and mostly waiting, so they start first
#: instead of running alone at the end.
LONGEST = ("seeded_provider_journey.py", "seeded_comms_journey.py")


def _probe(journey: str) -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "catalog_probe.py"), str(HERE / journey)],
        capture_output=True, text=True, timeout=900, check=False,
    )
    for line in completed.stdout.splitlines():
        if line.startswith("CATALOG_PROBE_RESULT "):
            return json.loads(line[len("CATALOG_PROBE_RESULT "):])
    return {"journey": journey, "status": f"no result (exit {completed.returncode}): "
            f"{completed.stderr[-400:]}", "subjects": [], "catalog": {}}


def run(workers: int = 6) -> dict:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        started = {j: pool.submit(_probe, j) for j in sorted(JOURNEYS, key=lambda j: j not in LONGEST)}
        # Merged in JOURNEYS order below: on a tie the earlier journey's read stands.
        probes = [started[j].result() for j in JOURNEYS]
    merged: dict[str, dict[str, dict]] = {}
    for probe in probes:
        for surface, slots in probe["catalog"].items():
            bucket = merged.setdefault(surface, {})
            for slot, read in slots.items():
                current = bucket.get(slot)
                if current is None or RANK.get(read["state"], 0) > RANK.get(current["state"], 0):
                    bucket[slot] = {**read, "journey": probe["journey"]}
    by_kind: dict[tuple, dict] = {}
    for probe in probes:
        for read in probe.get("byKind") or []:
            key = (read["surface"], read["slot"], read["kind"])
            current = by_kind.get(key)
            if current is None or RANK.get(read["state"], 0) > RANK.get(current["state"], 0):
                by_kind[key] = {**read, "journey": probe["journey"]}
    return {"journeys": {p["journey"]: p["status"] for p in probes},
            "subjects": sorted({s for p in probes for s in p["subjects"]}),
            "catalog": merged,
            **({"byKind": list(by_kind.values())} if by_kind else {})}


if __name__ == "__main__":
    print("SEEDED_CATALOG_RESULT " + json.dumps(run(), default=str))
