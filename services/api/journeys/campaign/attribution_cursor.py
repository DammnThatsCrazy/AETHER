"""Opaque cursors for attribution reads, bound to who asked and what they saw.

A cursor carries its position plus digests of the tenant, the caller's rights,
the filters and the data snapshot. Nothing is signed: the server recomputes
every digest from the request it is serving and compares. A cursor whose
snapshot moved is stale (the data changed under the reader, so pages could
skip or repeat); one whose tenant, rights or filters differ is denied.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Iterable, Mapping

_FIELDS = ("t", "r", "f", "s")


class AttributionCursorError(ValueError):
    code = "ATTRIBUTION_CURSOR_DENIED"
    status = 403


class AttributionCursorDenied(AttributionCursorError):
    """Tenant, rights or filters differ from the cursor's, or it is malformed."""


class AttributionCursorStale(AttributionCursorError):
    """The snapshot moved since the cursor was issued."""

    code = "ATTRIBUTION_CURSOR_STALE"
    status = 409


def digest(*parts: Any) -> str:
    material = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]


def snapshot_digest(ids: Iterable[str]) -> str:
    """One digest for a set of record IDs (runs, credits, verdicts)."""
    return digest(sorted({str(i) for i in ids}))


def binding(*, tenant_id: str, rights: Iterable[str] = (), filters: Mapping[str, Any], snapshot: str) -> dict[str, str]:
    return {
        "t": digest(tenant_id),
        "r": digest(sorted(set(rights))),
        "f": digest(dict(filters)),
        "s": snapshot,
    }


def encode(position: Any, bound: Mapping[str, str]) -> str:
    payload = {"p": position, **{k: bound[k] for k in _FIELDS}}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(token: str, expected: Mapping[str, str]) -> Any:
    """The cursor's position, or an error when it does not belong to this read."""
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except Exception as exc:  # noqa: BLE001 - any malformed cursor is denied
        raise AttributionCursorDenied("cursor is malformed") from exc
    if not isinstance(payload, dict) or "p" not in payload or any(not isinstance(payload.get(k), str) for k in _FIELDS):
        raise AttributionCursorDenied("cursor is malformed")
    for field in ("t", "r", "f"):
        if payload[field] != expected[field]:
            raise AttributionCursorDenied("cursor was issued for a different tenant, rights or filters")
    if payload["s"] != expected["s"]:
        raise AttributionCursorStale("attribution data changed since this cursor was issued; start again")
    return payload["p"]


def decode_row(token: str, expected: Mapping[str, str]) -> tuple[str, str]:
    """A position in a list: the last row's time and ID."""
    position = decode(token, expected)
    if not (isinstance(position, list) and len(position) == 2 and all(isinstance(part, str) for part in position)):
        raise AttributionCursorDenied("cursor is malformed")
    return position[0], position[1]


def decode_offset(token: str, expected: Mapping[str, str]) -> int:
    """A position in a list: how many rows were already shown."""
    position = decode(token, expected)
    if type(position) is not int or position < 0:
        raise AttributionCursorDenied("cursor is malformed")
    return position
