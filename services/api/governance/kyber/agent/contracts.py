"""Records and request-scoped types for the platform agent."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from ..access.contracts import WorkforceSession, now_iso

#: Tenant column value for the agent's own rows. They belong to the platform.
PLATFORM_TENANT = "olympus-platform"

AGENT_ROLE_TEMPLATE = "platform_agent"
OWNER_ROLE_TEMPLATE = "founder_operator"

ActionKind = Literal["request", "external"]
ActionStatus = Literal[
    "pending", "approved", "rejected", "cancelled", "expired", "running", "succeeded", "failed",
    "unverified",  # a command ran, and its own checks have not confirmed the result
    "unknown",
]


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class AgentKey(BaseModel):
    """A key that works until it is revoked. Only its digest is stored."""

    key_id: str = Field(default_factory=lambda: _id("kak"))
    tenant_id: str = PLATFORM_TENANT
    name: str
    token_hash: str
    operator_id: str
    created_by: str
    environment: str
    created_at: str = Field(default_factory=now_iso)
    last_used_at: Optional[str] = None
    revoked_at: Optional[str] = None
    revoked_by: Optional[str] = None


class AgentAction(BaseModel):
    """One exact change the agent asks for, and what the owner decided.

    ``title``, ``summary`` and ``reason`` are the agent's words. ``request``,
    ``external``, ``evidence`` and ``action_class`` are what will actually
    happen, and ``digest`` binds the approval to exactly that.
    """

    action_id: str = Field(default_factory=lambda: _id("kaa"))
    tenant_id: str = PLATFORM_TENANT
    key_id: str
    agent_operator_id: str
    kind: ActionKind
    title: str
    summary: str = ""
    reason: str
    request: Optional[dict[str, Any]] = None
    external: Optional[dict[str, Any]] = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    digest: str
    idempotency_key: str
    #: What kind of change this is, in Aether's words. None can never be granted.
    change_type: Optional[str] = None
    #: The standing permission that approved it, when the owner was not asked.
    grant_id: Optional[str] = None
    action_class: int = 0
    #: True when the owner must confirm with a fresh sign-in, not only a session.
    needs_confirmation: bool = False
    status: ActionStatus = "pending"
    created_at: str = Field(default_factory=now_iso)
    expires_at: str
    decided_by: Optional[str] = None
    decided_at: Optional[str] = None
    decision_note: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    outcome: dict[str, Any] = Field(default_factory=dict)


class AgentGrant(BaseModel):
    """The owner's standing yes to one type of change, for one key, until withdrawn."""

    grant_id: str = Field(default_factory=lambda: _id("kag"))
    tenant_id: str = PLATFORM_TENANT
    key_id: str
    change_type: str
    environment: str
    granted_by: str
    note: str = ""
    #: The record the owner saw when they decided.
    record: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=now_iso)
    revoked_at: Optional[str] = None
    #: An owner, or "aether" when a change made under it went wrong.
    revoked_by: Optional[str] = None
    revoke_reason: Optional[str] = None


@dataclass
class AgentCaller:
    """The authenticated agent on one request. Set only by the admission gate."""

    key: AgentKey
    session: WorkforceSession
    #: The owner-approved action this request matches, if any.
    approval: Optional[AgentAction] = None
    #: True on the few routes that only prepare or describe a change.
    preparing: bool = False
    #: Where the approved command ended, when the request ran one.
    command_status: Optional[str] = None
    failed_checks: list[str] = field(default_factory=list)
