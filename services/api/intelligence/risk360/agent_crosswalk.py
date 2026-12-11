"""Runtime agent reference → canonical Agent crosswalk for Risk360 (WO-13).

Agent behavior facts, and the risk signals built from them, are keyed by the
runtime agent reference a deployment reports. Agent 360 and the agent-scoped
Risk 360 slots read the canonical Agent entity. This module joins the two only
through the tenant's explicit identity bindings (decision 1), never by name or
similarity:

* every active ``tenant_admin_explicit`` binding of the runtime reference must
  name one canonical Agent (a reference bound two ways stays a source ref), and
* that canonical Agent must map back to this runtime reference alone (Agent 360
  reads behavior under exactly one runtime reference; several are ambiguous).

A crosswalked signal is a copy of the runtime signal under the canonical
subject. It keeps the runtime signal's evidence, adds the binding as a
relationship evidence reference, and records the source signal in its
``source``. The runtime assessment is unchanged; the canonical subject gets its
own assessment from its own signals.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from graph.operational_intelligence.models import EvidenceRef

from .contracts import RiskSignal
from .signals import _signal_id

BINDING_SOURCE = "agent_deployment_identity_bindings"
CROSSWALK_PRODUCER = "agent_runtime_binding"
_SCAN = 5


@dataclass(frozen=True)
class RuntimeBinding:
    tenant_id: str
    runtime_agent_ref: str
    canonical_agent_entity_id: str
    binding_ids: tuple[str, ...]


def _active(rows: Any, tenant_id: str) -> list[dict[str, Any]]:
    return [
        row for row in rows or []
        if isinstance(row, dict)
        and row.get("tenant_id") == tenant_id
        and row.get("status") == "active"
        and row.get("binding_authority") == "tenant_admin_explicit"
        and isinstance(row.get("source_agent_ref"), str) and row["source_agent_ref"].strip()
        and isinstance(row.get("canonical_agent_entity_id"), str)
        and row["canonical_agent_entity_id"].strip()
    ]


async def canonical_agent_for_runtime_ref(
    tenant_id: str, agent_ref: str, *, repo: Any = None,
) -> Optional[RuntimeBinding]:
    """The canonical Agent exactly bound to this runtime reference, or ``None``.

    ``None`` covers no binding, a reference bound to several canonical Agents,
    a canonical Agent bound to several runtime references, and a binding scan
    that reached its cap (more rows than ``_SCAN``), which could hide either. Read errors
    propagate: the caller decides how to report them.
    """
    if not tenant_id or not agent_ref:
        return None
    if repo is None:
        from actions.agent_marketplace.identity_binding import (
            AgentDeploymentIdentityBindingRepository,
        )

        repo = AgentDeploymentIdentityBindingRepository()
    forward_rows = await repo.find_many(
        filters={"tenant_id": tenant_id, "source_agent_ref": agent_ref, "status": "active"},
        limit=_SCAN + 1,
    )
    if len(forward_rows or []) > _SCAN:
        # An incomplete scan could hide a binding to another canonical Agent.
        return None
    forward = [
        row for row in _active(forward_rows, tenant_id)
        if row["source_agent_ref"] == agent_ref
    ]
    canonicals = {row["canonical_agent_entity_id"] for row in forward}
    if len(canonicals) != 1:
        return None
    canonical = next(iter(canonicals))
    back_rows = await repo.find_many(
        filters={"tenant_id": tenant_id, "canonical_agent_entity_id": canonical,
                 "status": "active"},
        limit=_SCAN + 1,
    )
    if len(back_rows or []) > _SCAN:
        return None
    back = [
        row for row in _active(back_rows, tenant_id)
        if row["canonical_agent_entity_id"] == canonical
    ]
    if {row["source_agent_ref"] for row in back} != {agent_ref}:
        return None
    ids = tuple(sorted({str(row["id"]) for row in forward if row.get("id")}))
    if not ids:
        return None
    return RuntimeBinding(tenant_id, agent_ref, canonical, ids)


def crosswalk_signals(signals: Iterable[RiskSignal], binding: RuntimeBinding) -> list[RiskSignal]:
    """Copies of the runtime reference's signals under the canonical Agent."""
    binding_refs = [
        EvidenceRef(id=binding_id, type="relationship", source=BINDING_SOURCE)
        for binding_id in binding.binding_ids
    ]
    out: list[RiskSignal] = []
    for signal in signals:
        if (signal.tenant_id, signal.subject_kind, signal.subject_id) != (
            binding.tenant_id, "agent", binding.runtime_agent_ref,
        ):
            raise ValueError("a crosswalked signal must belong to the bound runtime reference")
        out.append(signal.model_copy(update={
            "signal_id": _signal_id(
                producer=CROSSWALK_PRODUCER, tenant=binding.tenant_id,
                canonical=binding.canonical_agent_entity_id, source_signal=signal.signal_id,
            ),
            "subject_id": binding.canonical_agent_entity_id,
            "evidence_refs": [*signal.evidence_refs, *binding_refs],
            "source": f"{signal.source}.via_runtime_binding:{signal.signal_id}",
        }))
    return out


__all__ = ["RuntimeBinding", "canonical_agent_for_runtime_ref", "crosswalk_signals"]
