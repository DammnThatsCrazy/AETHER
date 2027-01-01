"""Turn source events into :class:`SemanticFact` (Semantic Spine 1 / U4).

Every source type has an interpreter, all through the same registry bindings:

* :func:`fact_from_sdk_event` — an SDK event envelope (``type``, ``id`` or
  ``messageId``, ``timestamp``, ``userId``/``anonymousId``, ``properties``,
  ``context``).
* :func:`fact_from_provider_event` — a canonical provider ``AetherEvent``
  payload (``event_type``, ``provider``, ``account_id``, ``data``,
  ``context``, ...). A delivery whose ``context.acquisition_mode`` is
  ``webhook`` is a ``webhook`` fact; it keeps the provider fact id, so one
  record seen by webhook and again by a poll is one fact.
* :func:`fact_from_import_record` — one committed import record. ``action``
  rows are behaviour: the action is derived from ``action_type`` with the same
  rules as SDK event names. ``entity``, ``resource`` and ``identifier`` rows are
  declarations. A declared type that names no known kind is not interpreted
  (``None``), never given an invented kind.
* :func:`fact_from_access_interaction` — one Access Kit call over MCP or the
  CLI: ``invoked`` (``failed`` when blocked or failed) on a ``tool`` object
  named by the capability. The actor is the authenticated principal; the
  client name is self-reported context, never identity.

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
from shared.semantic.generated_registry import (
    SEMANTIC_BINDINGS,
    SEMANTIC_DERIVATION,
    SEMANTIC_ENTITY_KINDS,
    SEMANTIC_FALLBACK_ACTION,
)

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
    id_source_type: Optional[str] = None,
    action: Optional[str] = None,
    derived: Optional[bool] = None,
    lineage: Optional[dict[str, Optional[str]]] = None,
) -> Optional[SemanticFact]:
    if derived is None:
        derived = bool(binding and binding.get("derived"))
    try:
        return SemanticFact(
            fact_id=fact_id_for(tenant_id, id_source_type or source_type, source_record_id, event_type),
            tenant_id=tenant_id,
            action=action or (binding["action"] if binding else SEMANTIC_FALLBACK_ACTION),
            binding=("derived" if derived else "registry") if binding else "fallback",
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
                **(lineage or {}),
            ),
        )
    except ValueError:
        return None


def _feed_lineage(envelope: dict[str, Any]) -> dict[str, Any]:
    """Provider, connection and rights source of a financial report.

    Only the server's own marker makes an event a financial report; properties
    with the same names on an ordinary SDK event name no source.
    """
    feed = _path(envelope, "properties.mcpFeed")
    if envelope.get("validated_mcp_feed") is not True or not isinstance(feed, dict):
        return {"lineage": {"event_id": _first_text(envelope, ("id", "messageId"))}}
    return {
        "provider": _first_text(feed, ("provider",)),
        "lineage": {
            "event_id": _first_text(envelope, ("id", "messageId")),
            "connection_id": _first_text(feed, ("integration_id",)),
            "revision": _first_text(feed, ("record_id",)),
            "rights_source": _first_text(envelope, ("properties.sourceRights.source_id",)),
        },
    }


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
        **_feed_lineage(envelope),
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
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    via_webhook = str(context.get("acquisition_mode") or "").lower() == "webhook"
    return _build(
        tenant_id=tenant,
        source_type="webhook" if via_webhook else "provider",
        id_source_type="provider",
        source_record_id=record_id,
        event_type=event_type,
        binding=binding,
        actor=actor,
        obj=obj,
        value=_value(payload, binding) if binding else None,
        occurred_at=occurred_at,
        observed_at=payload.get("observed_at"),
        context=_context({"surface": "provider",
                          "acquisition_mode": context.get("acquisition_mode")}),
        provider=provider,
        account_id=account_id,
        lineage={
            "connection_id": _first_text(context, ("connection_id",)),
            "event_id": _first_text(payload, ("event_id",)),
            "revision": _first_text(payload, ("source_revision_key",)),
            "rights_source": _first_text(payload, ("observation_envelope.rights.source_id",)),
        },
    )


# ── Derivation (shared with the generator's SDK derived bindings) ─────────────

def derive_action_and_kind(name: str, family: Optional[str] = None) -> tuple[str, str, bool]:
    """(action, object kind, whether a verb matched) for an unbound event name.

    The same rules the generator applies to SDK event types without a binding:
    the last verb token with an equivalent action, the first noun token's kind,
    else a secondary noun, else the family default, else ``event``.
    """
    verbs = SEMANTIC_DERIVATION.get("verbActions", {})
    nouns = SEMANTIC_DERIVATION.get("nounKinds", {})
    secondary = SEMANTIC_DERIVATION.get("secondaryNounKinds", {})
    families = SEMANTIC_DERIVATION.get("familyKinds", {})
    tokens = [t for t in str(name or "").strip().lower().replace("-", "_").replace(".", "_")
              .replace(" ", "_").split("_") if t]
    verb = next((verbs[t] for t in reversed(tokens) if t in verbs), None)
    noun = next((t for t in tokens if t in nouns), None)
    if noun is not None:
        kind = nouns[noun]
    else:
        second = next((t for t in tokens if t in secondary), None)
        kind = secondary[second] if second else families.get(family or "", "event")
    return verb or SEMANTIC_FALLBACK_ACTION, kind, verb is not None


# ── Imports ────────────────────────────────────────────────────────────────────

_KIND_SYNONYMS = {
    "customer": "person", "user": "person", "contact": "person", "member": "person",
    "lead": "person", "individual": "person", "people": "person",
    "company": "organization", "account": "organization", "business": "organization",
    "org": "organization", "organisation": "organization",
    "item": "product", "sku": "product", "variant": "product",
}


def _declared_kind(declared: Any, default: str) -> Optional[str]:
    """Kind for a declared entity / resource type; ``None`` for an unknown type."""
    text = str(declared or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not text or text in ("entity", "resource"):
        return default
    if text in SEMANTIC_ENTITY_KINDS and text != "event":
        return text
    return _KIND_SYNONYMS.get(text)


def fact_from_import_record(
    record: dict[str, Any],
    *,
    tenant_id: str,
    import_id: str,
    committed_at: Any,
) -> Optional[SemanticFact]:
    """Interpret one committed import record (``{primitive, row, fields, file_id}``)."""
    if not isinstance(record, dict) or not tenant_id or not import_id:
        return None
    primitive = str(record.get("primitive") or "")
    binding = SEMANTIC_BINDINGS.get(f"import:{primitive}")
    fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
    if binding is None or record.get("row") is None:
        return None
    record_id = f"{import_id}:{record.get('file_id') or 'inline'}:{record['row']}:{primitive}"
    native = _first_text(record, binding["objectId"])
    entity_ref = _first_text(fields, ("entity_ref",))
    action, derived, occurred_at = None, False, committed_at
    actor = SemanticActor(kind="service", ref=SemanticEntityRef(kind="service", id=f"import:{import_id}"))
    event_type = primitive
    if primitive == "action":
        action_type = _first_text(fields, ("action_type",))
        if not action_type:
            return None
        action, kind, derived = derive_action_and_kind(action_type)
        event_type = action_type
        occurred_at = fields.get("occurred_at") or committed_at
        resource_ref = _first_text(fields, ("resource_ref",))
        obj = (SemanticEntityRef(kind=kind, id=resource_ref) if resource_ref
               else SemanticEntityRef(kind="event", id=record_id))
        if entity_ref:
            actor = SemanticActor(kind="person", ref=SemanticEntityRef(kind="person", id=entity_ref))
    else:
        if not native:
            return None
        if primitive == "identifier":
            kind = binding["objectKind"]
        else:
            declared = fields.get("entity_type" if primitive == "entity" else "resource_type")
            kind = _declared_kind(declared, binding["objectKind"])
            if kind is None:
                return None
        obj = SemanticEntityRef(kind=kind, id=native)
    return _build(
        tenant_id=tenant_id,
        source_type="import",
        source_record_id=record_id,
        event_type=event_type,
        binding=binding,
        actor=actor,
        obj=obj,
        value=None,
        occurred_at=occurred_at,
        observed_at=committed_at,
        context=_context({"surface": "import", "import_id": import_id,
                          "identifier_type": fields.get("identifier_type") if primitive == "identifier" else None}),
        action=action,
        derived=derived,
    )


# ── MCP / CLI ──────────────────────────────────────────────────────────────────

_ACCESS_PROTOCOL_SOURCES = {"mcp": "mcp", "cli": "cli"}
_ACTOR_KIND_BY_TYPE = {"user": "person", "human": "person", "person": "person",
                       "agent": "agent", "service": "service", "api_key": "service",
                       "system": "service", "integration": "service"}


def fact_from_access_interaction(
    metadata: dict[str, Any],
    *,
    tenant_id: str,
    record_id: str,
    actor_id: Optional[str],
    actor_type: Optional[str],
    occurred_at: Any,
) -> Optional[SemanticFact]:
    """Interpret one audited Access Kit interaction (MCP or CLI only)."""
    if not isinstance(metadata, dict) or not tenant_id or not record_id:
        return None
    source_type = _ACCESS_PROTOCOL_SOURCES.get(str(metadata.get("protocol") or ""))
    if source_type is None:
        return None
    binding = SEMANTIC_BINDINGS.get(f"{source_type}:access.interaction")
    capability = _first_text(metadata, ("capability_id",))
    if binding is None or not capability:
        return None
    kind = _ACTOR_KIND_BY_TYPE.get(str(actor_type or "").lower())
    actor = (SemanticActor(kind=kind, ref=SemanticEntityRef(kind=kind, id=str(actor_id)))
             if kind and actor_id else SemanticActor(kind="unknown"))
    outcome = str(metadata.get("outcome") or "")
    return _build(
        tenant_id=tenant_id,
        source_type=source_type,
        source_record_id=record_id,
        event_type="access.interaction",
        binding=binding,
        actor=actor,
        obj=SemanticEntityRef(kind="tool", id=capability),
        value=None,
        occurred_at=occurred_at,
        observed_at=occurred_at,
        context=_context({"surface": source_type, "outcome": outcome or None,
                          "operation": metadata.get("operation"),
                          "interaction_class": metadata.get("interaction_class"),
                          "client_reported": metadata.get("client_reported")}),
        action="failed" if outcome in ("blocked", "failed") else None,
    )


__all__ = [
    "derive_action_and_kind",
    "fact_from_access_interaction",
    "fact_from_import_record",
    "fact_from_provider_event",
    "fact_from_sdk_event",
    "qualified_provider_id",
]
