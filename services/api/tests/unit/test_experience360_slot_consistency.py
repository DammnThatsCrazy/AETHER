"""A slot's verdict does not depend on which other slots were requested.

For every product 360 surface and declared subject, each slot is read once in
the full frame and once on its own, through the registered providers; the two
states must agree. (An exhaustive check, not a best-case one: it covers every
subject a surface accepts, including ones a slot cannot serve.)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from shared.intelligence_projections.contracts import (  # noqa: E402
    Experience360FrameRequest,
    ProjectionSubject,
)
from shared.intelligence_projections.frame_runtime import build_experience360_frame  # noqa: E402
from shared.intelligence_projections.generated_registry import (  # noqa: E402
    PRODUCT_360_SURFACE_DEFINITIONS,
)
from tests.unit.test_experience360_surface_matrix import _AllowedPolicy  # noqa: E402

# Direct-provider surfaces need injected readers; the surface matrix covers them.
_DIRECT_SURFACES = {"account360", "identity360"}


async def _frame(runtime, surface_id, kind, slot_ids=None):
    request = Experience360FrameRequest(
        surfaceId=surface_id, tenantId="tenant-slot-consistency",
        subject=ProjectionSubject(kind=kind, id=f"{kind}-consistency"),
        includeEvidence=True, requestedSlotIds=slot_ids,
    )
    return await build_experience360_frame(
        request, policy_evaluator=_AllowedPolicy([]), projection_runtime=runtime,
        generated_at="2026-10-18T12:00:00Z",
    )


@pytest.mark.asyncio
async def test_slot_state_is_the_same_in_the_full_frame_and_alone():
    from dependencies.projection_plane import register_implemented_projection_providers

    from shared.intelligence_projections.registry import ProviderRegistry
    from shared.projection_engine.executor import ProjectionExecutor
    from shared.projection_engine.runtime import ProjectionRuntime

    # The app-boot registration, on a private registry (never the global one).
    registry = ProviderRegistry()
    register_implemented_projection_providers(registry)
    runtime = ProjectionRuntime(executor=ProjectionExecutor(registry=registry))
    checked, inconsistent = 0, []
    for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items():
        if surface_id in _DIRECT_SURFACES:
            continue
        for kind in surface["subjectKinds"]:
            full = {slot.id: slot.state for slot in (await _frame(runtime, surface_id, kind)).slots}
            for slot_id, state in full.items():
                alone = (await _frame(runtime, surface_id, kind, [slot_id])).slots[0].state
                checked += 1
                if alone != state:
                    inconsistent.append((surface_id, kind, slot_id, state, alone))
    assert checked > 500
    assert inconsistent == []
