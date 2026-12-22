"""WO-08: the slot acceptance ledger matches the projection registry.

* A proven slot carries no ``partialImplementationReason`` (its
  ``disclosedLimitations`` stay and are shown on every read).
* Every unmarked required slot is proven or explicitly awaiting proof, and the
  awaiting list names only unmarked required slots (it may only shrink).
* Every journey with proofs asserts them in its own test.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))

from slot_acceptance import AWAITING_PROOF, PROOFS, proven_slots  # noqa: E402

REGISTRY = json.loads((ROOT / "packages/shared/contracts/intelligence-projection-registry.json").read_text())
REQUIRED = {(s["id"], slot["id"]): slot for s in REGISTRY["productSurfaces"]
            for slot in s["domainSlots"] if slot.get("requirement") == "required"}
PARTIAL = {key for key, slot in REQUIRED.items() if slot.get("partialImplementationReason")}
UNMARKED = set(REQUIRED) - PARTIAL
AWAITING = {(surface, slot) for surface, slots in AWAITING_PROOF.items() for slot in slots}


def test_proofs_name_required_slots_only():
    assert proven_slots() <= set(REQUIRED), proven_slots() - set(REQUIRED)


def test_a_proven_slot_is_not_marked_partial():
    assert not (proven_slots() & PARTIAL), sorted(proven_slots() & PARTIAL)


def test_every_unmarked_required_slot_is_proven_or_awaiting_proof():
    missing = UNMARKED - proven_slots() - AWAITING
    assert not missing, f"unmarked required slots with no proof and not awaiting: {sorted(missing)}"
    assert AWAITING <= UNMARKED, f"awaiting entries that are not unmarked required slots: {sorted(AWAITING - UNMARKED)}"
    assert not (AWAITING & proven_slots()), f"proven slots still listed as awaiting: {sorted(AWAITING & proven_slots())}"


def test_the_accounting_adds_up():
    assert len(REQUIRED) == len(PARTIAL) + len(proven_slots() | AWAITING)


def test_every_journey_with_proofs_asserts_them():
    for journey in PROOFS:
        test_file = "test_seeded_catalog_run.py" if journey == "catalog" else f"test_seeded_{journey}_journey.py"
        source = (HERE / test_file).read_text()
        assert f'assert_proofs("{journey}"' in source, journey
