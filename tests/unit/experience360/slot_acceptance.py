"""Slot acceptance ledger (WO-08): which seeded scenario proves each required slot.

A required 360 slot is accepted only when a seeded, public-route scenario reads
it ``available`` with evidence. ``PROOFS`` maps each journey to the slots it
proves (frame key = surface, or ``surface:<subject>`` for journeys that read
several subjects); every journey test asserts its own entries through
:func:`assert_proofs`, so a proof that stops holding fails CI.

* A proven slot must not keep a ``partialImplementationReason``: closing a
  partial slot is removing its reason together with adding its proof.
* Every required slot with no partial reason must be proven here, or be listed
  in ``AWAITING_PROOF`` (unmarked in the registry but not yet shown available
  by any scenario). That list may only shrink.
"""
from __future__ import annotations

from typing import Any

#: journey -> surface -> slots the journey proves ``available``.
PROOFS: dict[str, dict[str, tuple[str, ...]]] = {
    "agentic": {
        "agent360": ("execution_history", "tool_usage"),
        "execution360": ("actor_attribution", "inputs_outputs", "plan_steps"),
    },
    "agentic_slots": {
        "execution360": ("failures",),
        "memory360": ("conflicts", "decay", "evidence_trace", "semantic_summary", "source_links", "topics"),
    },
    "campaign": {
        "campaign360": ("attribution", "campaign_identity", "evidence_trace"),
    },
    "cross_device": {
        "agent360": ("execution_history", "spawned_agents", "tool_usage"),
        "execution360": ("actor_attribution", "plan_steps"),
        "profile360": ("evidence_trace",),
    },
    "people_slots": {
        "identity360": ("conflicts",),
        "location360": ("evidence_trace", "geo_hierarchy", "place_summary"),
        "profile360": ("identity_spine", "known_unknown_resolution"),
    },
    "profile": {
        "identity360": ("aliases", "confidence", "evidence_trace", "identifier_inventory", "match_evidence"),
        "profile360": ("evidence_trace", "journey_participation"),
    },
    "provider": {
        "account360": ("evidence_trace",),
    },
}

#: Unmarked required slots no scenario proves yet (may only shrink).
AWAITING_PROOF: dict[str, tuple[str, ...]] = {
    "account360": ('account_summary', 'agents', 'relationships', 'value'),
    "agent360": ('authority_envelope', 'identity'),
    "campaign360": ('journeys', 'touchpoints'),
    "commerce360": ('campaign_links', 'evidence_trace', 'purchase', 'value'),
    "communications360": ('campaign_links', 'evidence_trace', 'message_inventory'),
    "episode360": ('episode_summary', 'evidence_trace', 'participants', 'sessions'),
    "identity360": ('devices_sessions', 'policy_redactions'),
    "journey360": ('evidence_trace', 'touchpoints'),
    "risk360": ('agent_amplification', 'evidence_trace', 'risk_summary', 'source_trust'),
    "signals360": ('evidence_trace', 'freshness', 'signal_summary'),
    "social360": ('communities', 'evidence_trace', 'relationship_map'),
    "value360": ('evidence_trace', 'value_summary'),
    "workflow360": ('evidence_trace', 'failures', 'runs'),
}


def proven_slots() -> set[tuple[str, str]]:
    return {(surface, slot) for surfaces in PROOFS.values()
            for surface, slots in surfaces.items() for slot in slots}


def assert_proofs(journey_name: str, frames: dict[str, list[dict[str, Any]]]) -> None:
    """Assert every slot this journey proves is ``available`` in its frames."""
    by_surface: dict[str, dict[str, str]] = {}
    for key, slots in frames.items():
        surface = key.split(":", 1)[0]
        bucket = by_surface.setdefault(surface, {})
        for slot in slots:
            if slot.get("state") == "available" or slot["id"] not in bucket:
                bucket[slot["id"]] = slot.get("state")
    failures = [
        f"{surface}.{slot}={by_surface.get(surface, {}).get(slot, 'not_read')}"
        for surface, slots in PROOFS[journey_name].items() for slot in slots
        if by_surface.get(surface, {}).get(slot) != "available"
    ]
    assert not failures, f"{journey_name} no longer proves: {failures}"
