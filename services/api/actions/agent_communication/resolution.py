"""Resolve sender and recipients through the deployment crosswalk (WO-15 3.2).

A runtime agent reference becomes a canonical Agent only through an exact,
tenant-admin-explicit, two-way binding (:func:`canonical_agent_for_runtime_ref`).
Anything else stays ``unresolved`` — never matched by name, never guessed.
Tool references (``tool:<name>``) and shared resources are not agents and are
labelled ``not_agent``. A crosswalk read failure is ``lookup_failed`` so a
transient outage is not mistaken for an unbound agent.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from shared.agent_communication.contracts import CommunicationObservation

logger = logging.getLogger("aether.agent_communication.resolution")

TOOL_PREFIX = "tool:"
RESOLUTION_STATES = ("resolved", "unresolved", "not_agent", "lookup_failed")


def is_agent_ref(ref: str) -> bool:
    return not ref.startswith(TOOL_PREFIX)


async def resolve_refs(tenant_id: str, refs: Iterable[str], *, repo: Any = None,
                       cache: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, dict[str, Any]]:
    from intelligence.risk360.agent_crosswalk import canonical_agent_for_runtime_ref

    cache = {} if cache is None else cache
    out: dict[str, dict[str, Any]] = {}
    for ref in refs:
        if ref in out:
            continue
        if ref in cache:
            out[ref] = cache[ref]
            continue
        if not is_agent_ref(ref):
            entry: dict[str, Any] = {"status": "not_agent"}
        else:
            try:
                binding = await canonical_agent_for_runtime_ref(tenant_id, ref, repo=repo)
            except Exception as exc:  # noqa: BLE001 — a read failure is reported, never a guess
                logger.warning("agent_communication_crosswalk_failed tenant=%s: %s", tenant_id, exc)
                entry = {"status": "lookup_failed"}
            else:
                entry = ({"status": "unresolved"} if binding is None else {
                    "status": "resolved",
                    "canonical_agent_entity_id": binding.canonical_agent_entity_id,
                    "binding_ids": list(binding.binding_ids),
                })
        cache[ref] = entry
        out[ref] = entry
    return out


async def resolve_observation(obs: CommunicationObservation, *, repo: Any = None,
                              cache: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, Any]:
    refs = [obs.sender, *obs.recipients]
    resolved = await resolve_refs(obs.tenant_id, refs, repo=repo, cache=cache)
    return {
        "sender": {"ref": obs.sender, **resolved[obs.sender]},
        "recipients": [{"ref": r, **resolved[r]} for r in obs.recipients],
    }


__all__ = ["RESOLUTION_STATES", "TOOL_PREFIX", "is_agent_ref", "resolve_observation", "resolve_refs"]
