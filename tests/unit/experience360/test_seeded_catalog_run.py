"""The whole 360 catalog against the slot acceptance ledger (WO-08).

``seeded_catalog_run.py`` reads every product 360 surface for every subject the
seeded journeys touch. This keeps the ledger and the registry honest in both
directions:

* every slot the ledger claims proven reads ``available`` in the catalog;
* no slot reads ``available`` while its registry entry still carries a
  ``partialImplementationReason`` (a stale reason must be removed);
* no required slot reads ``available`` without being in the ledger (a new proof
  must be recorded, so it cannot silently regress).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "services" / "api"))

from seeded_catalog_run import run  # noqa: E402
from slot_acceptance import PROOFS, assert_proofs, proven_slots  # noqa: E402


@pytest.fixture(scope="module")
def catalog() -> dict:
    return run()


def _required(surface_def: dict) -> list[dict]:
    return [s for s in (surface_def.get("slots") or surface_def.get("domainSlots") or [])
            if s.get("requirement") == "required"]


def test_every_journey_ran(catalog):
    failed = {j: s for j, s in catalog["journeys"].items() if s != "ok"}
    assert not failed, failed


def test_the_catalog_agrees_with_the_ledger_and_the_registry(catalog):
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS

    proven = proven_slots()
    regressed, stale_reason, unrecorded = [], [], []
    for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items():
        for slot in _required(surface):
            read = (catalog["catalog"].get(surface_id) or {}).get(slot["id"]) or {}
            available = read.get("state") == "available"
            key = (surface_id, slot["id"])
            if key in proven and not available:
                regressed.append(f"{surface_id}.{slot['id']}={read.get('state', 'not_read')}")
            if available and slot.get("partialImplementationReason"):
                stale_reason.append(f"{surface_id}.{slot['id']}")
            if available and key not in proven:
                unrecorded.append(f"{surface_id}.{slot['id']} via {read.get('journey')}")
    assert not regressed, f"ledger proofs that no longer hold: {regressed}"
    assert not stale_reason, f"available slots still marked partial: {stale_reason}"
    assert not unrecorded, f"available slots missing from the ledger: {unrecorded}"


def test_catalog_proofs_hold_with_evidence(catalog):
    frames = {surface: [{"id": slot, **read} for slot, read in slots.items()]
              for surface, slots in catalog["catalog"].items()}
    assert_proofs("catalog", frames)
    no_evidence = [f"{surface}.{slot}" for surface, slots in PROOFS["catalog"].items() for slot in slots
                   if not catalog["catalog"][surface][slot].get("evidenceCount")]
    assert not no_evidence, f"catalog proofs without evidence: {no_evidence}"
