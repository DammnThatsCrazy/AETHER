"""Agent keys and the owner-approval queue.

The agent holds one key. It never expires and is never renewed; the owner can
revoke it at any moment, and it stops working if the owner who created it stops
being an active owner. The key alone can read. To change anything the agent
files the exact change here, and only an owner's approval of that exact change
lets it through, once.

The owner may also give a standing yes to one type of change, after seeing how
that type has gone. Aether then approves such a change as it is filed, tells the
owner about each one, and withdraws the permission itself if one goes wrong.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import allows_all_rows
from shared.common.common import (
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    parse_iso,
)
from shared.logger.logger import get_logger, metrics
from shared.temporal.clock import SYSTEM_CLOCK, Clock

from .contracts import (
    AGENT_ROLE_TEMPLATE,
    OWNER_ROLE_TEMPLATE,
    PLATFORM_TENANT,
    AgentAction,
    AgentGrant,
    AgentKey,
)

logger = get_logger("aether.kyber.agent")

AGENT_KEY_PREFIX = "kagt_"
#: How long a request waits for the owner, and how long an approval stays usable.
PENDING_DAYS = 7
APPROVED_HOURS = 24
_TOUCH_SECONDS = 60
_KEY_PAGE = 200
#: How many of the newest changes the record of each type is counted from.
RECORD_WINDOW = 1000
#: A change still running after this long counts as one nobody has confirmed.
_OVERDUE = timedelta(hours=1)


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def request_digest(method: str, path: str, tenant_id: Optional[str], body: Any) -> str:
    """Bind an approval to one method, path and query, tenant and JSON body."""
    return _digest({"method": method.upper(), "path": path, "tenant_id": tenant_id or None, "body": body})


def external_digest(operation: str, target: str, params: dict[str, Any]) -> str:
    return _digest({"operation": operation, "target": target, "params": params})


def external_change_type(operation: str, target: str, params: dict[str, Any]) -> Optional[str]:
    """What a permission for this outside change would cover, or None if it cannot have one.

    It names everything that decides how far the change reaches: the repository
    and branch of a merge; the workflow, branch and every input of a deployment
    except the ones that only name the build.
    """
    if operation == "github.merge" and params.get("base"):
        return f"github.merge {re.sub(r'#[0-9]+$', '', target)} into {params['base']}"
    if operation == "github.deploy" and isinstance(params.get("inputs"), dict):
        inputs = {k: v for k, v in params["inputs"].items() if k not in ("source_run_id", "release_manifest_checksum")}
        return f"github.deploy {target} {json.dumps(inputs, sort_keys=True)}"
    return None


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _strip(row: dict, model: type) -> dict:
    return {k: v for k, v in row.items() if k in model.model_fields}


class AgentKeyRepository(BaseRepository):
    """JSONB store for ``kyber_agent_keys``."""

    def __init__(self) -> None:
        super().__init__("kyber_agent_keys")


class AgentActionRepository(BaseRepository):
    """JSONB store for ``kyber_agent_actions``."""

    def __init__(self) -> None:
        super().__init__("kyber_agent_actions")


class AgentGrantRepository(BaseRepository):
    """JSONB store for ``kyber_agent_grants``."""

    def __init__(self) -> None:
        super().__init__("kyber_agent_grants")


async def _tell_owner(severity: str, message: str, key: str) -> None:
    """Message the owner from Aether, not through the agent. The record stands if this fails."""
    try:
        from actions.agent.ops_alerts import record_alert
        from shared.auth.platform_operator import platform_operator_tenant_id

        await record_alert(await platform_operator_tenant_id() or PLATFORM_TENANT, severity,
                           "platform_agent", message, dedupe_key=key)
    except Exception as exc:
        logger.error(f"kyber: owner not messaged about {key}: {exc}")


async def _audit(actor_id: str, actor_type: str, event: str, resource: str, *, outcome: str = "allowed",
                 tenant_id: Optional[str] = None, metadata: Optional[dict[str, Any]] = None) -> None:
    from governance.security.audit_ledger import audit_ledger

    await audit_ledger.record(
        actor_id=actor_id,
        actor_type=actor_type,  # type: ignore[arg-type]
        event_type=f"kyber.agent.{event}",
        resource_type="kyber_agent",
        action=event,
        outcome=outcome,  # type: ignore[arg-type]
        tenant_id=tenant_id,
        resource_id=resource,
        metadata=metadata or {},
    )


class AgentService:
    """Create, check and revoke keys; file, decide and consume actions."""

    def __init__(self, *, clock: Clock = SYSTEM_CLOCK) -> None:
        self._keys = AgentKeyRepository()
        self._actions = AgentActionRepository()
        self._grants = AgentGrantRepository()
        self._clock = clock

    def set_clock(self, clock: Clock) -> None:
        self._clock = clock

    def _now(self) -> datetime:
        return self._clock.now()

    # ── Keys ────────────────────────────────────────────────────────────────

    async def create_key(self, *, name: str, created_by: str, environment: str) -> tuple[AgentKey, str]:
        """Create the agent's identity and key. The raw key is returned only here."""
        from ..identity.principals import principal_service

        if not await self._is_owner(created_by, environment):
            raise ForbiddenError("Only an owner may connect the agent")
        principal = await principal_service.create_agent_principal(
            name=name, created_by=created_by, environment=environment
        )
        raw = AGENT_KEY_PREFIX + secrets.token_urlsafe(32)
        key = AgentKey(
            name=name,
            token_hash=hash_key(raw),
            operator_id=principal.operator_id,
            created_by=created_by,
            environment=environment,
        )
        await self._keys.insert(key.key_id, key.model_dump())
        await _audit(created_by, "olympus_operator", "key_created", key.key_id, metadata={"name": name})
        return key, raw

    async def list_keys(self) -> list[AgentKey]:
        """Every live key, and the most recent of the rest.

        A key lasts until it is cut off, so a live one must never fall off the
        list that the owner cuts it off from.
        """
        rows = await self._keys.find_many({}, limit=_KEY_PAGE)
        live: list[dict[str, Any]] = []
        while True:
            page = await self._keys.find_many({"revoked_at": None}, limit=_KEY_PAGE, offset=len(live))
            live += page
            if len(page) < _KEY_PAGE:
                break
        keys = {row["key_id"]: AgentKey(**_strip(row, AgentKey)) for row in [*rows, *live]}
        return sorted(keys.values(), key=lambda k: k.created_at, reverse=True)

    async def revoke_key(self, key_id: str, *, revoked_by: str) -> AgentKey:
        row = await self._keys.find_by_id(key_id)
        if row is None:
            raise NotFoundError("Agent key")
        key = AgentKey(**_strip(row, AgentKey))
        if key.revoked_at is None:
            key.revoked_at, key.revoked_by = self._now().isoformat(), revoked_by
            await self._keys.update(key_id, key.model_dump())
            await _audit(revoked_by, "olympus_operator", "key_revoked", key_id)
        return key

    async def authenticate(self, raw: str) -> AgentKey:
        """Resolve a raw key. There is no expiry to check, only revocation."""
        rows = await self._keys.find_many({"token_hash": hash_key(raw)}, limit=1) if raw else []
        if not rows:
            metrics.increment("kyber_auth_failure_total", labels={"reason": "agent_key_unknown"})
            raise UnauthorizedError("This agent key is not known")
        key = AgentKey(**_strip(rows[0], AgentKey))
        if key.revoked_at:
            raise UnauthorizedError("This agent key was revoked")
        if not await self._is_owner(key.created_by, key.environment):
            raise UnauthorizedError("The owner who connected this agent is no longer an active owner")
        now = self._now()
        last = parse_iso(key.last_used_at) if key.last_used_at else None
        if last is None or (now - last).total_seconds() >= _TOUCH_SECONDS:
            # Conditional, so recording a use can never undo a revocation.
            await self._keys.replace_if_matches(
                key.key_id, {**key.model_dump(), "last_used_at": now.isoformat()},
                PLATFORM_TENANT, {"revoked_at": None},
            )
        return key

    @staticmethod
    async def _is_owner(operator_id: str, environment: str) -> bool:
        from ..access.dependencies import get_providers

        principals = get_providers().principals
        if principals is None:
            return False
        principal = await principals.get_by_operator_id(operator_id)
        if principal is None or not principal.is_active:
            return False
        return OWNER_ROLE_TEMPLATE in await principals.role_template_ids(operator_id, environment=environment)

    # ── Actions ─────────────────────────────────────────────────────────────

    async def submit(self, action_fields: dict[str, Any], *, key: AgentKey) -> AgentAction:
        """File one change for the owner. The same idempotency key returns the first."""
        idem = action_fields["idempotency_key"]
        for row in await self._actions.find_many({"idempotency_key": idem, "key_id": key.key_id}, limit=1):
            existing = await self._expire(AgentAction(**_strip(row, AgentAction)))
            if existing.digest != action_fields["digest"]:
                raise BadRequestError("This idempotency key was already used for a different change")
            return existing
        # The id is derived from the idempotency key, so two concurrent
        # submissions cannot both be stored.
        action = AgentAction(
            action_id="kaa_" + _digest([key.key_id, idem])[:32],
            key_id=key.key_id,
            agent_operator_id=key.operator_id,
            expires_at=(self._now() + timedelta(days=PENDING_DAYS)).isoformat(),
            **action_fields,
        )
        if not await self._actions.insert_if_absent(action.action_id, action.model_dump(), PLATFORM_TENANT):
            return await self.get(action.action_id)
        await _audit(key.operator_id, "agent", "action_requested", action.action_id,
                     tenant_id=(action.request or {}).get("tenant_id"),
                     metadata={"title": action.title, "digest": action.digest, "action_class": action.action_class})
        return await self._approve_if_granted(action)

    async def get(self, action_id: str) -> AgentAction:
        row = await self._actions.find_by_id(action_id)
        if row is None:
            raise NotFoundError("Agent action")
        return await self._expire(AgentAction(**_strip(row, AgentAction)))

    @allows_all_rows
    async def list(self, *, status: Optional[str] = None, key_id: Optional[str] = None,
                   limit: int = 100) -> list[AgentAction]:
        """Newest first, except that pending requests come oldest first.

        A full page then hides only the newest pending requests, and each
        decision brings the next into view, so none can be pushed out of reach.
        """
        filters = {k: v for k, v in (("status", status), ("key_id", key_id)) if v}
        order = "asc" if status == "pending" else "desc"
        while True:
            rows = await self._actions.find_many(filters, limit=limit, sort_by="created_at", sort_order=order)
            actions = [await self._expire(AgentAction(**_strip(r, AgentAction))) for r in rows]
            kept = [a for a in actions if not status or a.status == status]
            # Rows that just lapsed have left this status, so a full page of
            # them must not hide the live requests behind it.
            if len(rows) < limit or len(kept) == len(rows):
                return kept

    async def decide(self, action_id: str, *, owner_id: str, digest: str, approve: bool,
                     note: Optional[str] = None) -> AgentAction:
        """Record the owner's decision on exactly what they were shown."""
        action = await self.get(action_id)
        if owner_id == action.agent_operator_id:  # pragma: no cover - the gate refuses the agent first
            raise ForbiddenError("The agent cannot decide its own request")
        if action.status != "pending":
            raise BadRequestError(f"This request is already {action.status}")
        if not secrets.compare_digest(digest, action.digest):
            raise BadRequestError("This request is not the one you were shown; reload and look again")
        now = self._now()
        decided = await self._move(action, "approved" if approve else "rejected", {
            "decided_by": owner_id, "decided_at": now.isoformat(), "decision_note": note,
            "expires_at": (now + timedelta(hours=APPROVED_HOURS)).isoformat(),
        })
        await _audit(owner_id, "olympus_operator", "action_approved" if approve else "action_rejected",
                     action_id, tenant_id=(action.request or {}).get("tenant_id"),
                     metadata={"title": action.title, "digest": action.digest})
        return decided

    async def cancel(self, action_id: str, *, key: AgentKey) -> AgentAction:
        action = self._own(await self.get(action_id), key)
        if action.status not in ("pending", "approved"):
            raise BadRequestError(f"This request is already {action.status}")
        return await self._move(action, "cancelled", {"finished_at": self._now().isoformat()})

    async def match(self, action_id: str, *, key: AgentKey, digest: str) -> AgentAction:
        """The approved action a live request claims to be, or a refusal."""
        action = self._own(await self.get(action_id), key)
        if action.kind != "request" or action.status != "approved":
            raise approval_required(f"The owner has not approved this request (it is {action.status})")
        if not secrets.compare_digest(digest, action.digest):
            raise approval_required("This is not the change the owner approved")
        return action

    async def start(self, action: AgentAction) -> AgentAction:
        """Use the approval. Only one caller can win."""
        if action.grant_id and await self._usable_grant(action) is None:
            raise approval_required("The owner withdrew the permission for this type of change")
        started = await self._move(action, "running", {"started_at": self._now().isoformat()})
        if started.grant_id:
            await _tell_owner("P3", f"The agent is making a change you let it make without asking: {action.title} "
                                    f"({action.change_type})", action.action_id)
        return started

    async def claim_external(self, action_id: str, *, key: AgentKey) -> AgentAction:
        action = self._own(await self.get(action_id), key)
        if action.kind != "external" or action.status != "approved":
            raise approval_required(f"The owner has not approved this change (it is {action.status})")
        return await self.start(action)

    async def finish(self, action: AgentAction, status: str, outcome: dict[str, Any]) -> AgentAction:
        done = await self._move(action, status, {"finished_at": self._now().isoformat(), "outcome": outcome})
        await _audit(action.agent_operator_id, "agent", f"action_{status}", action.action_id,
                     outcome="allowed" if status == "succeeded" else "failed",
                     tenant_id=(action.request or {}).get("tenant_id"), metadata=outcome)
        # A command that fails its checks stays unverified, because it did run.
        if status in ("failed", "unknown") or outcome.get("failed_checks"):
            await self._lose_grant(done)
        return done

    async def recheck(self, action_id: str, command: dict[str, Any]) -> None:
        """Aether has checked the command behind an unverified action again."""
        action = await self.get(action_id)
        if action.status != "unverified":
            return
        if command["status"] == "verified":
            await self.finish(action, "succeeded", {**action.outcome, "command_status": "verified", "failed_checks": []})
        elif command["metadata"].get("failed_checks"):
            await self._lose_grant(action)

    async def _lose_grant(self, action: AgentAction) -> None:
        """A change went wrong. If it was made under a live permission, end that and say so."""
        grant = await self._grant(action.grant_id) if action.grant_id else None
        if grant is None or grant.revoked_at is not None:
            return
        await self._withdraw(grant, by="aether", reason=f"{action.title} went wrong")
        await _tell_owner("P1", "A change made under your permission went wrong, so the agent must ask again: "
                                f"{action.title} ({action.change_type})", grant.grant_id)

    async def finish_external(self, action_id: str, *, key: AgentKey, status: str, detail: str) -> AgentAction:
        action = self._own(await self.get(action_id), key)
        if action.kind != "external" or action.status != "running":
            raise BadRequestError(f"This change is not running (it is {action.status})")
        return await self.finish(action, status, {"detail": detail})

    async def _move(self, action: AgentAction, status: str, patch: dict[str, Any]) -> AgentAction:
        """Change status only if nobody else changed it first."""
        updated = action.model_copy(update={**patch, "status": status})
        if not await self._actions.replace_if_matches(
            action.action_id, updated.model_dump(), PLATFORM_TENANT, {"status": action.status}
        ):
            raise BadRequestError("This request changed a moment ago; reload it")
        return updated

    async def _expire(self, action: AgentAction) -> AgentAction:
        if action.status in ("pending", "approved") and self._now() >= parse_iso(action.expires_at):
            try:
                return await self._move(action, "expired", {})
            except BadRequestError:
                row = await self._actions.find_by_id(action.action_id)
                return AgentAction(**_strip(row or {}, AgentAction))
        if action.status == "approved" and action.grant_id and await self._usable_grant(action) is None:
            return await self._ask_again(action)
        return action

    # ── Standing permissions ────────────────────────────────────────────────

    async def record(self) -> dict[str, Any]:
        """How each type of change has gone, for the owner to judge. No score, no threshold."""
        rows = await self._actions.find_many({}, limit=RECORD_WINDOW, sort_by="created_at")
        grants = {(g.key_id, g.change_type): g for g in await self.list_grants() if g.revoked_at is None}
        types: dict[tuple[str, str], dict[str, Any]] = {}
        for action in (AgentAction(**_strip(r, AgentAction)) for r in rows):
            if action.change_type is None:
                continue
            key = (action.key_id, action.change_type)
            entry = types.setdefault(key, {
                "key_id": action.key_id, "change_type": action.change_type, "counts": {}, "last_at": action.created_at,
                # Who says a change worked: Aether's own checks, only its reply, or the agent's host.
                "confirmed_by": "agent_host" if action.kind == "external"
                                else "aether_checks" if "command" in action.evidence else "aether_reply",
            })
            entry["counts"][action.status] = entry["counts"].get(action.status, 0) + 1
        for key, grant in grants.items():
            types.setdefault(key, {"key_id": key[0], "change_type": key[1], "counts": {}, "last_at": None,
                                   "confirmed_by": grant.record.get("confirmed_by")})["grant"] = grant.model_dump(
                                       exclude={"tenant_id", "record"})
        return {"types": [{"grant": None, **entry} for entry in types.values()],
                "counted": len(rows), "complete": len(rows) < RECORD_WINDOW}

    async def list_grants(self) -> list[AgentGrant]:
        """Every live permission, and the most recent of the rest."""
        rows = await self._grants.find_many({}, limit=_KEY_PAGE)
        live = await self._grants.find_many({"revoked_at": None}, limit=RECORD_WINDOW)
        grants = {r["grant_id"]: AgentGrant(**_strip(r, AgentGrant)) for r in [*rows, *live]}
        return sorted(grants.values(), key=lambda g: g.created_at, reverse=True)

    async def give_grant(self, *, key_id: str, change_type: str, owner_id: str, note: str) -> AgentGrant:
        """Let this key make this type of change without asking. It must have done it well before."""
        row = await self._keys.find_by_id(key_id)
        if row is None or row.get("revoked_at"):
            raise NotFoundError("Agent key")
        entry = next((t for t in (await self.record())["types"]
                      if (t["key_id"], t["change_type"]) == (key_id, change_type)), None)
        if entry is None or not entry["counts"].get("succeeded"):
            raise BadRequestError("The agent has not yet made a change of this type that worked")
        if entry["grant"] is not None:
            return await self._grant(entry["grant"]["grant_id"])
        grant = AgentGrant(key_id=key_id, change_type=change_type, environment=row["environment"],
                           granted_by=owner_id, note=note, created_at=self._now().isoformat(),
                           record={k: entry[k] for k in ("counts", "confirmed_by")})
        await self._grants.insert(grant.grant_id, grant.model_dump())
        await _audit(owner_id, "olympus_operator", "permission_given", grant.grant_id,
                     metadata={"change_type": change_type, "key_id": key_id, "record": grant.record})
        return grant

    async def revoke_grant(self, grant_id: str, *, owner_id: str) -> AgentGrant:
        return await self._withdraw(await self._grant(grant_id), by=owner_id, reason="withdrawn by the owner")

    async def _grant(self, grant_id: str) -> AgentGrant:
        row = await self._grants.find_by_id(grant_id)
        if row is None:
            raise NotFoundError("Agent permission")
        return AgentGrant(**_strip(row, AgentGrant))

    async def _withdraw(self, grant: AgentGrant, *, by: str, reason: str) -> AgentGrant:
        """End every live permission for this key and type, so a second copy cannot outlive this one."""
        patch = {"revoked_at": self._now().isoformat(), "revoked_by": by, "revoke_reason": reason}
        same = {"key_id": grant.key_id, "change_type": grant.change_type, "revoked_at": None}
        for row in await self._grants.find_many(same, limit=_KEY_PAGE):
            live = AgentGrant(**_strip(row, AgentGrant))
            if await self._grants.replace_if_matches(
                live.grant_id, {**live.model_dump(), **patch}, PLATFORM_TENANT, {"revoked_at": None}
            ):
                await _audit(by, "system" if by == "aether" else "olympus_operator", "permission_withdrawn",
                             live.grant_id, metadata={"change_type": live.change_type, "reason": reason})
        return await self._grant(grant.grant_id)

    async def _usable_grant(self, action: AgentAction) -> Optional[AgentGrant]:
        """The live permission covering this change, or None if the owner must be asked.

        A permission rests while an earlier change under it is unconfirmed: the
        agent may not build on a result nobody has checked.
        """
        if action.change_type is None:
            return None
        rows = await self._grants.find_many(
            {"key_id": action.key_id, "change_type": action.change_type, "revoked_at": None}, limit=1)
        if not rows:
            return None
        grant = AgentGrant(**_strip(rows[0], AgentGrant))
        if not await self._is_owner(grant.granted_by, grant.environment):
            return None
        if await self._actions.find_many({"grant_id": grant.grant_id, "status": "unverified"}, limit=1):
            return None
        running = await self._actions.find_many(
            {"grant_id": grant.grant_id, "status": "running"}, limit=1, sort_by="created_at", sort_order="asc")
        if running and self._now() - parse_iso(running[0]["started_at"]) > _OVERDUE:
            return None
        return grant

    async def _approve_if_granted(self, action: AgentAction) -> AgentAction:
        grant = await self._usable_grant(action)
        if grant is None:
            return action
        now = self._now()
        approved = await self._move(action, "approved", {
            "grant_id": grant.grant_id, "decided_by": grant.granted_by, "decided_at": now.isoformat(),
            "decision_note": "Approved by standing permission",
            "expires_at": (now + timedelta(hours=APPROVED_HOURS)).isoformat(),
        })
        await _audit(grant.granted_by, "system", "action_approved_by_permission", action.action_id,
                     tenant_id=(action.request or {}).get("tenant_id"),
                     metadata={"grant_id": grant.grant_id, "change_type": action.change_type, "digest": action.digest})
        return approved

    async def _ask_again(self, action: AgentAction) -> AgentAction:
        """Its permission no longer stands and it has not run, so it goes back to the owner."""
        try:
            return await self._move(action, "pending", {
                "grant_id": None, "decided_by": None, "decided_at": None, "decision_note": None,
                "expires_at": (self._now() + timedelta(days=PENDING_DAYS)).isoformat(),
            })
        except BadRequestError:
            row = await self._actions.find_by_id(action.action_id)
            return AgentAction(**_strip(row or {}, AgentAction))

    @staticmethod
    def _own(action: AgentAction, key: AgentKey) -> AgentAction:
        if action.key_id != key.key_id:
            raise NotFoundError("Agent action")
        return action


def approval_required(detail: str) -> ForbiddenError:
    return ForbiddenError(detail, details={"denial_reason": "approval_required"})


agent_service = AgentService()
