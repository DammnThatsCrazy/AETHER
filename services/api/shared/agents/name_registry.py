"""Resolve an agent's reported names to provider, product and surface.

The registry (``packages/shared/contracts/agent-name-registry.json``) is the
only source of known names. Matching is exact or by a contiguous run of
normalized tokens, so ``claude`` matches ``Claude-Desktop/1.2`` but not
``claudette``. A label the client reported is evidence of what it claims to
be (``reported``); only an OAuth client the server authenticated is
``confirmed``. A vendor-only label names the provider alone, a relay names
nothing, and signals that disagree stay ``conflicting``.

``client_name`` entries apply to both self-reported labels (the MCP
``clientInfo`` name and the User-Agent): both are the client's own claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from shared.agents.field_states import Evidence, OriginField, field_from_evidence
from shared.agents.generated_name_registry import AGENT_NAME_ENTRIES, AGENT_NAME_MAPPING_VERSION

CURRENT_MAPPING_VERSION: int = AGENT_NAME_MAPPING_VERSION

_SPLIT = re.compile(r"[^a-z0-9]+")
_LABEL_MAX = 128

SELF_REPORTED = "self_reported_label"
SERVER_AUTHENTICATED = "server_authenticated_oauth_client"


@dataclass(frozen=True)
class NameResolution:
    provider: OriginField
    product: OriginField
    surface: OriginField
    relay: bool
    reported_label: Optional[str]
    mapping_version: int
    matched_entry_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider.to_dict(),
            "product": self.product.to_dict(),
            "surface": self.surface.to_dict(),
            "relay": self.relay,
            "reported_label": self.reported_label,
            "mapping_version": self.mapping_version,
            "matched_entry_ids": list(self.matched_entry_ids),
        }


def _tokens(text: Optional[str]) -> tuple[str, ...]:
    return tuple(t for t in _SPLIT.split((text or "").lower()) if t)


def _contains_run(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    n = len(needle)
    return n > 0 and any(haystack[i:i + n] == needle for i in range(len(haystack) - n + 1))


def _entries(registry: Optional[Mapping[str, Any]]) -> tuple[list[dict], int]:
    if registry is None:
        return list(AGENT_NAME_ENTRIES), AGENT_NAME_MAPPING_VERSION
    flat = []
    for e in registry.get("entries") or []:
        match = e.get("match") or {}
        flat.append({
            "id": e["id"], "field": match.get("field"), "kind": match.get("kind"), "value": match.get("value"),
            "provider": e.get("provider"), "product": e.get("product"), "surface": e.get("surface"),
            "relay": bool(e.get("relay")), "since": e.get("since", 1), "retired": e.get("retired"),
        })
    return flat, int(registry.get("mappingVersion") or 1)


def _active(entry: dict, version: int) -> bool:
    retired = entry.get("retired")
    return entry["since"] <= version and (retired is None or version < retired)


def _matches(entries: list[dict], signal_field: str, value: str) -> tuple[list[dict], list[dict]]:
    """Every relay entry matching ``value``, and the non-relay entries tied for
    the longest token run (exact beats token).

    A relay anywhere in the label means the model behind it is unknown; tied
    entries that disagree are all kept, so the field becomes ``conflicting``
    instead of going to whichever entry is listed first.
    """
    tokens = _tokens(value)
    relays: list[dict] = []
    best_score = -1
    best: list[dict] = []
    for entry in entries:
        applies = entry["field"] == signal_field or (
            entry["field"] == "client_name" and signal_field == "user_agent"
        )
        if not applies:
            continue
        needle = _tokens(entry["value"])
        if entry["kind"] == "exact":
            hit = value.strip().lower() == entry["value"].strip().lower()
            score = 10_000 if hit else -1
        else:
            score = len(needle) if _contains_run(tokens, needle) else -1
        if score < 0:
            continue
        if entry["relay"]:
            relays.append(entry)
        elif score > best_score:
            best_score, best = score, [entry]
        elif score == best_score:
            best.append(entry)
    return relays, best


def resolve_agent_name(
    *,
    client_name: Optional[str] = None,
    user_agent: Optional[str] = None,
    oauth_client_id: Optional[str] = None,
    oauth_verified: bool = False,
    mapping_version: Optional[int] = None,
    registry: Optional[Mapping[str, Any]] = None,
) -> NameResolution:
    entries, current = _entries(registry)
    version = mapping_version if mapping_version is not None else current
    active = [e for e in entries if _active(e, version)]

    signals: list[tuple[str, str, str]] = []  # (signal_field, value, validation_method)
    if oauth_client_id:
        signals.append(("oauth_client_id", oauth_client_id,
                        SERVER_AUTHENTICATED if oauth_verified else SELF_REPORTED))
    if client_name:
        signals.append(("client_name", client_name, SELF_REPORTED))
    if user_agent:
        signals.append(("user_agent", user_agent, SELF_REPORTED))

    evidence: dict[str, list[Evidence]] = {"provider": [], "product": [], "surface": []}
    relay = False
    matched: list[str] = []
    for signal_field, value, method in signals:
        relays, entries_hit = _matches(active, signal_field, value)
        matched.extend(e["id"] for e in relays + entries_hit)
        if relays:
            relay = True
        strength = "confirmed" if method == SERVER_AUTHENTICATED else "reported"
        for entry in entries_hit:
            # Behind a relay the product and surface are the relay's guess,
            # never the client's; only the provider claim is kept.
            for key in (("provider",) if relays else tuple(evidence)):
                evidence[key].append(Evidence(
                    evidence_id=f"name:{entry['id']}:{signal_field}", value=entry.get(key),
                    reporter="client" if method == SELF_REPORTED else "server",
                    validation_method=method, strength=strength, scope="tenant", observed_at=None,
                ))

    label_source = client_name or user_agent
    reported_label = " ".join(_tokens(label_source))[:_LABEL_MAX] or None if label_source else None
    return NameResolution(
        provider=field_from_evidence(evidence["provider"], mapping_version=version),
        product=field_from_evidence(evidence["product"], mapping_version=version),
        surface=field_from_evidence(evidence["surface"], mapping_version=version),
        relay=relay,
        reported_label=reported_label,
        mapping_version=version,
        matched_entry_ids=tuple(matched),
    )


__all__ = ["CURRENT_MAPPING_VERSION", "NameResolution", "resolve_agent_name"]
