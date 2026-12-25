"""Signed hand-offs: how a task that moves to another client stays traceable.

The client that holds a task asks for a hand-off token and gives it to the client
that goes on. That client shows it when it registers its own task. Only then are
the two tasks linked: the same login, machine, provider or endpoint never links
them. The link says that the work was passed on. It carries over no person, no
grant and no identity.

A token names the client it was made for, works for an hour and only in its own
tenant, and :func:`receiving_task_ref` gives it one task reference, so it can be
used once. The key material is the correlation tokens' own, under another MAC
domain: neither kind of token can stand in for the other.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from shared.integration_contracts.correlation_token import (
    _TASK_REF_RE, _b64decode, _b64encode, _now, _require_tenant, _validate_key,
)

PREFIX = "aeh1"
TTL = timedelta(hours=1)
MAX_LENGTH = 1024
#: continue: the first client stops. fork: both go on. delegate: a part of the work is passed on.
KINDS = ("continue", "fork", "delegate")
_MAC_DOMAIN = b"aether-handoff-token:v1\x00"
_PLATFORM_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_REFUSED = "this hand-off token cannot be used here"


def _mac(secret: bytes, tenant: bytes, payload: str) -> str:
    return _b64encode(hmac.new(bytes(secret), _MAC_DOMAIN + tenant + b"\x00" + payload.encode("ascii"), hashlib.sha256).digest())


def issue_handoff_token(*, tenant_id: str, key_id: str, secret: bytes, task_ref: str, to_platform: str,
                        to_agent_ref: Optional[str], kind: str, now: Optional[datetime] = None) -> tuple[str, datetime]:
    """The token and when it stops working."""
    tenant = _require_tenant(tenant_id)
    _validate_key(key_id, secret)
    if kind not in KINDS:
        raise ValueError(f"a hand-off is one of: {', '.join(KINDS)}")
    if not isinstance(to_platform, str) or not _PLATFORM_RE.fullmatch(to_platform):
        raise ValueError("to_platform must be a lowercase identifier")
    if to_agent_ref is not None and not (isinstance(to_agent_ref, str) and 0 < len(to_agent_ref) <= 128):
        raise ValueError("to_agent_ref must be text of at most 128 characters")
    issued = _now(now).replace(microsecond=0)
    payload = _b64encode(json.dumps({
        "a": to_agent_ref, "e": int((issued + TTL).timestamp()), "i": int(issued.timestamp()), "k": key_id, "m": kind,
        "n": secrets.token_urlsafe(16), "p": to_platform, "t": task_ref,
    }, separators=(",", ":"), sort_keys=True).encode())
    return f"{PREFIX}.{payload}.{_mac(secret, tenant, payload)}", issued + TTL


def accept_handoff_token(token: Any, *, tenant_id: str, keys: Mapping[str, bytes], platform: str,
                         agent_ref: Optional[str], now: Optional[datetime] = None) -> dict[str, str]:
    """What the token says, once it is shown to be for this client. ``ValueError`` otherwise, with no detail."""
    tenant = _require_tenant(tenant_id)
    parts = token.split(".") if isinstance(token, str) and len(token) <= MAX_LENGTH else ()
    if len(parts) != 3 or parts[0] != PREFIX:
        raise ValueError(_REFUSED)
    try:
        said = json.loads(_b64decode(parts[1]))
        secret = keys[said["k"]]
        signed = hmac.compare_digest(_mac(secret, tenant, parts[1]).encode(), parts[2].encode())
    except (ValueError, KeyError, TypeError):
        raise ValueError(_REFUSED) from None
    # From here on the payload is one that Aether wrote.
    if not signed or not _TASK_REF_RE.fullmatch(said["t"]) or not said["i"] - 300 <= _now(now).timestamp() < said["e"]:
        raise ValueError(_REFUSED)
    if said["p"] != platform or said["a"] not in (None, agent_ref):
        raise ValueError(_REFUSED)
    return {"task_ref": said["t"], "kind": said["m"], "nonce": said["n"],
            "handed_off_at": datetime.fromtimestamp(said["i"], tz=timezone.utc).isoformat()}


def receiving_task_ref(nonce: str) -> str:
    """The one task reference that a token can create."""
    return "ctk_" + _b64encode(hashlib.sha256(b"aether-handoff-task:" + nonce.encode()).digest())
