"""GraphSnapshotRef canonical-primitive importability test (Phase 2, risk360/fraud360).

``services/api/graph/operational_intelligence/models.py`` is the canonical home for the
canonical primitives (``EntityRef``, ``EvidenceRef``, …). Phase 2 adds
``GraphSnapshotRef`` there so the risk360 / fraud360 projection contracts
(whose registry ``inputRefs`` already declare ``GraphSnapshotRef``) can import
one shared definition instead of re-declaring their own.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from graph.operational_intelligence.models import (  # noqa: E402
    GraphSnapshotRef,
)


def test_graph_snapshot_ref_accepts_as_of():
    ref = GraphSnapshotRef(
        graph_snapshot_id="snap-2",
        asOf="2026-01-01T00:00:00Z",
    )
    assert ref.asOf == "2026-01-01T00:00:00Z"


def test_graph_snapshot_ref_required_field_enforced():
    """graph_snapshot_id is required; a snapshot ref without it is a contract error."""
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        GraphSnapshotRef(asOf="2026-01-01T00:00:00Z")  # type: ignore[call-arg]
