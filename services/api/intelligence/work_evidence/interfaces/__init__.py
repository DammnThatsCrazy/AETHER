"""Interface adapters for work evidence (WO-17, ADR-014): map only, never write.

Each adapter turns one external protocol's record into work-evidence shaped
records (attempt fields, actions, costs, identity references, signals) that a
tenant can post to ``/v1/work-evidence/*`` or keep in its own graph. Nothing
here calls a network, stores anything, or trusts a claim beyond its grade.

* ``otel_genai`` — OpenTelemetry GenAI agent spans (allowlisted attributes;
  content dropped unless the tenant opts in).
* ``x402_v2`` — x402 V2 ``PAYMENT-REQUIRED`` / ``PAYMENT-SIGNATURE`` /
  ``PAYMENT-RESPONSE`` headers and the legacy ``X-PAYMENT`` headers.
* ``a2a`` — A2A Agent Cards, tasks and artifacts as provider claims.
* ``erc8004`` — ERC-8004 registrations as external identity references and
  reputation as a source-qualified signal.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from . import a2a, erc8004, otel_genai, x402_v2


class InterfaceError(ValueError):
    """A record the adapter cannot read."""


MAPPERS: dict[str, Callable[..., dict[str, Any]]] = {
    "otel_genai": otel_genai.map_spans,
    "x402_v2": x402_v2.map_headers,
    "a2a_agent_card": a2a.map_record,
    "erc8004": erc8004.map_record,
}


def map_record(interface: str, payload: Mapping[str, Any], *, include_content: bool = False) -> dict[str, Any]:
    mapper = MAPPERS.get(interface)
    if mapper is None:
        raise InterfaceError(f"unknown interface {interface!r}")
    try:
        return {"interface": interface, **mapper(payload, include_content=include_content)}
    except (KeyError, TypeError, ValueError) as exc:
        raise InterfaceError(str(exc)) from exc


__all__ = ["InterfaceError", "MAPPERS", "map_record"]
