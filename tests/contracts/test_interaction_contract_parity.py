"""TS <-> Python parity for the canonical interaction vocabulary.

`packages/shared/interaction-contract.ts` and
`shared/product/generated_vocabulary.py` are generated twins of
`packages/shared/contracts/interaction-vocabulary.json`. This test fails on
drift in any vocabulary, and if the TS module is not exported from the barrel.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "services" / "api"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from shared.product.generated_vocabulary import (  # noqa: E402
    INTERACTION_ACTOR_KINDS,
    INTERACTION_CUSTOM_NAMESPACES,
    INTERACTION_EVIDENCE_BASIS,
    INTERACTION_RESULT_STATES,
    INTERACTION_TYPES,
    INTERACTION_VOCABULARY_VERSION,
)

TS_PATH = REPO_ROOT / "packages" / "shared" / "interaction-contract.ts"
REGISTRY_PATH = REPO_ROOT / "packages" / "shared" / "contracts" / "interaction-vocabulary.json"


def _const_array(name: str) -> list[str]:
    text = TS_PATH.read_text(encoding="utf-8")
    m = re.search(rf"{name}[^\[]*\[(.*?)\]\s*as const", text, re.S)
    assert m, f"const array {name!r} not found in interaction-contract.ts"
    return re.findall(r"'([a-z_]+)'", m.group(1))


def _registry() -> dict:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def test_interaction_types_parity():
    assert set(_const_array("interactionTypes")) == set(INTERACTION_TYPES)


def test_custom_namespaces_parity():
    assert set(_const_array("interactionCustomNamespaces")) == set(INTERACTION_CUSTOM_NAMESPACES)


def test_result_states_parity():
    assert set(_const_array("interactionResultStates")) == set(INTERACTION_RESULT_STATES)


def test_evidence_basis_parity():
    assert set(_const_array("interactionEvidenceBasis")) == set(INTERACTION_EVIDENCE_BASIS)


def test_actor_kinds_parity():
    assert set(_const_array("interactionActorKinds")) == set(INTERACTION_ACTOR_KINDS)


def test_generated_vocabulary_matches_registry():
    """Generated Python vocabulary mirrors the JSON registry (regen if this fails)."""
    registry = _registry()
    assert INTERACTION_VOCABULARY_VERSION == registry["contractVersion"]
    assert list(INTERACTION_TYPES) == registry["interactionTypes"]
    assert list(INTERACTION_CUSTOM_NAMESPACES) == registry["customNamespaces"]
    assert list(INTERACTION_RESULT_STATES) == registry["resultStates"]
    assert list(INTERACTION_EVIDENCE_BASIS) == registry["evidenceBasis"]
    assert list(INTERACTION_ACTOR_KINDS) == registry["actorKinds"]


def test_barrel_exports_interaction_contract():
    index = (REPO_ROOT / "packages" / "shared" / "index.ts").read_text(encoding="utf-8")
    assert "export * from './interaction-contract';" in index
