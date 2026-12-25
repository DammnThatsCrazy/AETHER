"""Every authority the Support 360 provider cites is declared by its slot and projection.

A cited authority outside either declaration makes the composer reject the
section (``projection_section_authority_refs_invalid``): the provider and the
catalog must agree, so this test reads every authority tuple the provider can
emit and checks it against both declarations.
"""

from __future__ import annotations

import ast
from pathlib import Path

from shared.intelligence_projections.composition import (
    INTELLIGENCE_PROJECTION_DEFINITIONS,
    PRODUCT_360_SURFACE_DEFINITIONS,
)

PROVIDER = Path(__file__).resolve().parents[2] / "journeys" / "support360" / "provider.py"


def _cited_authority_sets() -> list[set[str]]:
    tree = ast.parse(PROVIDER.read_text())
    cited = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "canonical_authority_refs":
            value = node.value
            if isinstance(value, (ast.Tuple, ast.List)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts
            ):
                cited.append({e.value for e in value.elts})
    return cited


def test_support_communications_authorities_cover_what_the_provider_cites():
    slot = next(s for s in PRODUCT_360_SURFACE_DEFINITIONS["support360"]["domainSlots"]
                if s["id"] == "support_communications")
    slot_authorities = set(slot["canonicalAuthorityRefs"])
    projection_authorities = set(INTELLIGENCE_PROJECTION_DEFINITIONS["support360"]["canonicalAuthorities"])
    cited = _cited_authority_sets()
    assert cited, "no authority tuples found in the provider"
    for refs in cited:
        if "communication_facts" not in refs:
            continue  # reads for other slots
        assert refs <= projection_authorities, sorted(refs - projection_authorities)
        assert refs <= slot_authorities, sorted(refs - slot_authorities)
