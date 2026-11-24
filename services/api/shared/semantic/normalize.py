"""Turn source events into :class:`SemanticFact` (Semantic Spine 1 / U4).

Two sources are covered here, through the same registry bindings:

* :func:`fact_from_sdk_event` — an SDK event envelope (``type``, ``id`` or
  ``messageId``, ``timestamp``, ``userId``/``anonymousId``, ``properties``,
  ``context``).
* :func:`fact_from_provider_event` — a canonical provider ``AetherEvent``
  payload (``event_type``, ``provider``, ``account_id``, ``data``,
  ``context``, ...).

A binding names the action, the object kind and the source paths for the
object id and value. An event type with no binding becomes an ``observed``
fact on an ``event`` object (binding ``fallback``), so unmapped coverage is
visible. When a binding matches but no object id path is present, the object
is the source record itself (kind ``event``) and the action is kept.

Provider object ids flagged ``qualifyObjectId`` (products, customers) use the
catalog identity ``{provider}:{account}:{native_id}``; provider customers as
actors are qualified the same way, so one native id from two providers never
names the same person.

These functions are pure: no I/O, no identity resolution, no rights checks.
They return ``None`` when the input lacks a tenant, a source record id or a
timestamp.
"""

from __future__ import annotations

from typing import Any, Optional

from shared.semantic.fact import (
    SemanticActor,
    SemanticEntityRef,
    SemanticFact,
    SemanticProvenance,
    SemanticTime,
    SemanticValue,
    fact_id_for,
)
from shared.semantic.generated_registry import SEMANTIC_BINDINGS, SEMANTIC_FALLBACK_ACTION

_AGENT_ACTOR_KINDS = frozenset({"agent", "ai_agent"})
_SERVICE_ACTOR_KINDS = frozenset({"service", "system", "integration"})


def _path(source: dict[str, Any], dotted: str) -> Any:
    value: Any = source
    for part in dotted.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _first_text(source: dict[str, Any], paths: Any) -> Optional[str]:
    for dotted in paths or ():
        value = _path(source, dotted)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            value = str(value)
        if isinstance(value, str) and value.strip() and len(value) <= 512:
            if not any(ord(char) < 32 for char in value):
                return value.strip()
    return None


def _first_present(source: dict[str, Any], paths: Any) -> Any:
    for dotted in paths or ():
        value = _path(source, dotted)
        if value is not None and value != "":
            return value
    return None


def qualified_provider_id(provider: str, account_id: str, native_id: str) -> str:
    """Same format as the catalog's ``qualified_catalog_id``."""
    return f"{provider}:{account_id or 'default'}:{native_id}"


def _value(source: dict[str, Any], binding: dict[str, Any]) -> Optional[SemanticValue]:
    amount = _first_present(source, binding.get("valueAmount"))
    currency = _first_text(source, binding.get("valueCurrency"))
    if amount is None or not currency:
        return None
    try:
        return SemanticValue(amount=amount, currency=currency)
    except ValueError:
        return None


def _object(
    source: dict[str, Any], binding: Optional[dict[str, Any]], record_id: str, qualify: Any = None
) -> tuple[SemanticEntityRef, bool]:
    """(object ref, whether the binding's object id was found)."""
    if binding is not None:
        native = _first_text(source, binding["objectId"])
        if native:
            if binding.get("qualifyObjectId") and qualify is not None:
                native = qualify(native)
            return SemanticEntityRef(kind=binding["objectKind"], id=native), True
    return SemanticEntityRef(kind="event", id=record_id), False


def _context(pairs: dict[str, Any]) -> dict[str, str]:
    return {
        key: value.strip()[:512]
        for key, value in pairs.items()
        if isinstance(value, str) and value.strip()
    }


def _build(
    *,
    tenant_id: str,
    source_type: str,
    source_record_id: str,
    event_type: str,
    binding: Optional[dict[str, Any]],
    actor: SemanticActor,
    obj: SemanticEntityRef,
    value: Optional[SemanticValue],
    occurred_at: Any,
    observed_at: Any,
    context: dict[str, str],
    provider: Optional[str] = None,
    account_id: Optional[str] = None,
) -> Optional[SemanticFact]:
    try:
        return SemanticFact(
            fact_id=fact_id_for(tenant_id, source_type, source_record_id, event_type),
            tenant_id=tenant_id,
            action=binding["action"] if binding else SEMANTIC_FALLBACK_ACTION,
            binding=("derived" if binding.get("derived") else "registry") if binding else "fallback",
            actor=actor,
            object=obj,
            value=value if binding else None,
            time=SemanticTime(occurred_at=occurred_at, observed_at=observed_at or occurred_at),
            context=context,
            provenance=SemanticProvenance(
                source_type=source_type,
                source_record_id=source_record_id,
                source_event_type=event_type,
                provider=provider or None,
                account_id=account_id or None,
            ),
        )
    except ValueError:
        return None


def _sdk_actor(envelope: dict[str, Any], context: dict[str, Any]) -> SemanticActor:
    actor_kind = str(context.get("actorKind") or "").lower()
    actor_id = _first_text(context, ("actorId",))
    beneficiary = _first_text(context, ("beneficiaryActorId",))
    user_id = _first_text(envelope, ("userId",))
    anonymous_id = _first_text(envelope, ("anonymousId",))
    on_behalf_of = None
    if actor_kind in _AGENT_ACTOR_KINDS and actor_id:
        principal = beneficiary or user_id
        if principal:
            on_behalf_of = SemanticEntityRef(kind="person", id=principal)
        return SemanticActor(kind="agent", ref=SemanticEntityRef(kind="agent", id=actor_id),
                             on_behalf_of=on_behalf_of)
    if actor_kind in _SERVICE_ACTOR_KINDS and actor_id:
        return SemanticActor(kind="service", ref=SemanticEntityRef(kind="service", id=actor_id))
    if user_id:
        return SemanticActor(kind="person", ref=SemanticEntityRef(kind="person", id=user_id))
    if anonymous_id:
        return SemanticActor(kind="anonymous_visitor",
                             ref=SemanticEntityRef(kind="anonymous_visitor", id=anonymous_id))
    return SemanticActor(kind="unknown")


def fact_from_sdk_event(envelope: dict[str, Any], *, tenant_id: Optional[str] = None) -> Optional[SemanticFact]:
    """Interpret one SDK event envelope as a semantic fact."""
    if not isinstance(envelope, dict):
        return None
    context = envelope.get("context") if isinstance(envelope.get("context"), dict) else {}
    tenant = tenant_id or _first_text(context, ("tenantId",)) or _first_text(envelope, ("tenantId",))
    record_id = _first_text(envelope, ("id", "messageId"))
    event_type = _first_text(envelope, ("type",))
    occurred_at = envelope.get("timestamp")
    if not (tenant and record_id and event_type and occurred_at):
        return None
    binding = SEMANTIC_BINDINGS.get(f"sdk:{event_type}")
    obj, _found = _object(envelope, binding, record_id)
    campaign = context.get("campaign") if isinstance(context.get("campaign"), dict) else {}
    return _build(
        tenant_id=tenant,
        source_type="sdk",
        source_record_id=record_id,
        event_type=event_type,
        binding=binding,
        actor=_sdk_actor(envelope, context),
        obj=obj,
        value=_value(envelope, binding) if binding else None,
        occurred_at=occurred_at,
        observed_at=envelope.get("receivedAt") or envelope.get("received_at"),
        context=_context({
            "session_id": envelope.get("sessionId"),
            "device_id": _first_text(context, ("device.id", "deviceId")),
            "campaign_id": _first_text(campaign, ("id", "campaignId", "name")),
            "surface": context.get("surface"),
            "page_url": _first_text(context, ("page.url",)),
            "country": _first_text(context, ("location.country", "geo.country")),
        }),
    )


def fact_from_provider_event(payload: dict[str, Any]) -> Optional[SemanticFact]:
    """Interpret one canonical provider ``AetherEvent`` payload as a semantic fact."""
    if not isinstance(payload, dict):
        return None
    tenant = _first_text(payload, ("tenant_id",))
    record_id = _first_text(payload, ("source_record_id",))
    event_type = _first_text(payload, ("event_type",))
    provider = _first_text(payload, ("provider",)) or ""
    account_id = _first_text(payload, ("account_id",)) or ""
    occurred_at = payload.get("occurred_at") or payload.get("observed_at")
    if not (tenant and record_id and event_type and occurred_at and provider):
        return None

    def qualify(native: str) -> str:
        return qualified_provider_id(provider, account_id, native)

    binding = SEMANTIC_BINDINGS.get(f"provider:{event_type}")
    obj, _found = _object(payload, binding, record_id, qualify)
    customer = _first_text(payload, ("data.customer.customer_id", "actor_id"))
    if obj.kind == "person":
        actor = SemanticActor(kind="person", ref=obj)
    elif customer:
        actor = SemanticActor(kind="person", ref=SemanticEntityRef(kind="person", id=qualify(customer)))
    else:
        actor = SemanticActor(kind="unknown")
    return _build(
        tenant_id=tenant,
        source_type="provider",
        source_record_id=record_id,
        event_type=event_type,
        binding=binding,
        actor=actor,
        obj=obj,
        value=_value(payload, binding) if binding else None,
        occurred_at=occurred_at,
        observed_at=payload.get("observed_at"),
        context=_context({"surface": "provider"}),
        provider=provider,
        account_id=account_id,
    )


__all__ = ["fact_from_provider_event", "fact_from_sdk_event", "qualified_provider_id"]
