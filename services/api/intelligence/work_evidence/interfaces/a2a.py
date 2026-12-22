"""A2A Agent Cards, tasks and artifacts → provider claims for work evidence.

An Agent Card is the agent's own description, so it is ``declared`` unless the
caller says the card's signature was verified (``signed``). A task becomes
attempt fields: its state maps onto Aether's attempt states, and protocol
identifiers (task id, context id) are kept as transport references, never as
Aether identities. Artifacts are digested; their parts are dropped unless the
tenant opts in. Graph semantics use Aether's own A2A relationship class.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

from intelligence.work_evidence.contracts import sha256_digest

STATES = {"submitted": "started", "working": "started", "input-required": "started", "auth-required": "started",
          "completed": "finished", "failed": "failed", "canceled": "failed", "rejected": "failed",
          "unknown": "started"}


def _origin(url: Any) -> Optional[str]:
    if not isinstance(url, str) or not url:
        return None
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme in ("http", "https") and parts.netloc else None


def map_card(card: Mapping[str, Any], *, signed: bool = False) -> dict[str, Any]:
    name = str(card.get("name") or "").strip()
    origin = _origin(card.get("url"))
    if not name or not origin:
        raise ValueError("an Agent Card needs a name and an http(s) url")
    provider = card.get("provider") if isinstance(card.get("provider"), Mapping) else {}
    skills = [str(s.get("id")) for s in card.get("skills") or [] if isinstance(s, Mapping) and s.get("id")]
    return {"agent_ref": f"a2a:agent:{origin}/{name}", "name": name, "origin": origin,
            "provider_organization": provider.get("organization"), "protocol_version": card.get("protocolVersion"),
            "skills": sorted(skills), "grade": "observed" if signed else "declared",
            "relationship_class": "a2a"}


def map_task(task: Mapping[str, Any], *, agent_ref: Optional[str], include_content: bool) -> dict[str, Any]:
    task_id = str(task.get("id") or "").strip()
    if not task_id:
        raise ValueError("an A2A task needs an id")
    status = task.get("status") if isinstance(task.get("status"), Mapping) else {}
    state = str(status.get("state") or "unknown")
    artifacts = []
    for art in task.get("artifacts") or []:
        if not isinstance(art, Mapping):
            continue
        entry = {"artifact_id": art.get("artifactId"), "name": art.get("name"),
                 "digest": sha256_digest(art.get("parts") or [])}
        if include_content:
            entry["parts"] = art.get("parts")
        artifacts.append(entry)
    return {"agent_ref": agent_ref, "state": STATES.get(state, "started"), "protocol_state": state,
            "finished_at": status.get("timestamp") if STATES.get(state) in ("finished", "failed") else None,
            "transport_refs": [f"a2a:task:{task_id}"] + ([f"a2a:context:{task['contextId']}"]
                                                          if task.get("contextId") else []),
            "artifacts": artifacts,
            "artifact": {"a2a_artifacts": [a["digest"] for a in artifacts]} if artifacts else None,
            "grade": "provider_reported"}


def map_record(payload: Mapping[str, Any], *, include_content: bool = False) -> dict[str, Any]:
    card = payload.get("agentCard") or payload.get("card")
    task = payload.get("task")
    if not isinstance(card, Mapping) and not isinstance(task, Mapping):
        raise ValueError("expected agentCard and/or task")
    identity = map_card(card, signed=payload.get("cardSignatureVerified") is True) if isinstance(card, Mapping) else None
    attempt = (map_task(task, agent_ref=(identity or {}).get("agent_ref"), include_content=include_content)
               if isinstance(task, Mapping) else None)
    return {"identity": identity, "attempt": attempt}


__all__ = ["STATES", "map_card", "map_record", "map_task"]
