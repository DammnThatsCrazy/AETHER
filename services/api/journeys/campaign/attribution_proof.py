"""Exact agent proof for a conversion, through the tenant's account binding.

A conversion names a provider object (a Stripe payment, a Shopify order). With
the tenant's binding for that provider, the object becomes the same scoped key
the correlation engine indexes, so the lookup is an exact join, never a guess.
The proof starts at the system-of-record observation for that object and
follows only linked verdicts to the agent side. Candidates and conflicts are
shown, never counted. A principal the agent named is reported as declared.

Each reason the proof stops is a gap with a code, so a reader can tell "no
agent involvement was found" apart from "we could not look".
"""

from __future__ import annotations

import json
from typing import Any, Mapping, Optional

from actions.agent_correlation.engine import _object_key
from actions.agent_correlation.mappers._common import (
    _SHOPIFY_GID, _STRIPE_ID, _STRIPE_TYPES, binding_remedy, shopify_ref, stripe_ref,
)
from shared.agents.gap_owners import NEXT_STEP, owner_of

_AGENT_ROLES = frozenset({"agent_runtime", "tool_bridge"})
_TASK_PREFIX = "aether_mcp:task:"

GAP_DETAIL: Mapping[str, str] = {
    "no_reference": "the conversion names no payment or order",
    "unknown_reference_type": "the reference lacks a supported provider and matching object type",
    "no_account_binding": "no provider account is bound for this tenant, so the reference cannot be scoped",
    "test_realm_binding": "the bound provider account is a test account, so live conversions do not join it",
    "no_matching_observation": "no system-of-record observation names this object",
    "no_agent_link": "the payment was observed but nothing links it to an agent",
    "unproven_candidates_only": "only candidate or conflicting links reach the agent side; none is proof",
}


def _gap(code: str, family: Optional[str] = None) -> dict[str, str]:
    remedy = binding_remedy(family) if family else NEXT_STEP[owner_of(code) or "aether"]
    return {"code": code, "detail": GAP_DETAIL[code], "remedy": remedy}


def _result(state: str, *, references: Optional[list] = None, chain: Optional[dict] = None,
            gaps: tuple[str, ...] = (), reason: Optional[str] = None) -> dict[str, Any]:
    return {
        "state": state,
        "reason": reason,
        "references": references or [],
        "chain": chain,
        "gaps": [_gap(code) for code in gaps],
    }


def conversion_reference(conversion: Mapping[str, Any]) -> tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """``(kind, family, object_type, object_id)`` for a conversion, or a gap code in ``kind``'s place."""
    payment_id = str(conversion.get("payment_id") or "").strip()
    order_id = str(conversion.get("order_id") or "").strip()
    source = str(conversion.get("conversion_source") or "").strip().lower()
    if source == "commerce_order_payment_ledger":
        # The ledger's order_id is a cross-system join key. Only the external
        # order ID belongs in the provider's account-scoped object index.
        provenance = conversion.get("provenance")
        if isinstance(provenance, str):
            try:
                provenance = json.loads(provenance)
            except ValueError:
                provenance = None
        if not isinstance(provenance, Mapping):
            return "unknown_reference_type", None, None, None
        payment_provider = str(provenance.get("payment_provider") or "").strip().lower()
        order_provider = str(provenance.get("order_provider") or "").strip().lower()
        order_id = str(conversion.get("external_conversion_id") or "").strip()
    else:
        payment_provider = order_provider = source

    if payment_provider == "stripe" and (match := _STRIPE_ID.fullmatch(payment_id)):
        # Other Stripe objects (including refunds and disputes) can appear
        # in tool traces, but are not themselves payments for this conversion.
        object_type = _STRIPE_TYPES[match.group(1)]
        if object_type in {"payment_intent", "charge"}:
            return "payment_id", "stripe", object_type, payment_id
    if order_provider == "shopify" and order_id:
        gid = _SHOPIFY_GID.fullmatch(order_id)
        if gid and gid.group(1) == "Order":
            order_id = gid.group(2)
        if order_id.isascii() and order_id.isdecimal():
            return "order_id", "shopify", "order", order_id
    if order_id or payment_id:
        return "unknown_reference_type", None, None, None
    return "no_reference", None, None, None


class AttributionProof:
    """Reads the correlation store for one conversion. Never writes."""

    def __init__(self, correlation_service: Any) -> None:
        self._service = correlation_service

    async def for_conversion(self, tenant_id: str, conversion: Mapping[str, Any]) -> dict[str, Any]:
        kind, family, object_type, object_id = conversion_reference(conversion)
        if family is None:
            return _result("not_proven", gaps=(kind,))
        try:
            return await self._prove(tenant_id, kind, family, object_type, object_id)
        except Exception:  # noqa: BLE001 - a failed read is unavailable, never "no agent"
            return _result("unavailable", reason="correlation_read_failed")

    async def _prove(self, tenant_id: str, kind: str, family: str, object_type: str, object_id: str) -> dict[str, Any]:
        resolved = await self._service.resolver.resolve(tenant_id)
        binding = resolved.defaults.get(family)
        if binding is None:
            return {**_result("not_proven"), "gaps": [_gap("no_account_binding", family)]}
        if binding.source_account_realm != "live":
            return _result("not_proven", gaps=("test_realm_binding",))
        make_ref = stripe_ref if family == "stripe" else shopify_ref
        key = _object_key(make_ref(binding, object_type, object_id))
        references = [{"kind": kind, "provider_family": family, "object_type": object_type, "ref_digest": key}]

        matched = await self._service.keys.observations_for(tenant_id, "object", key)
        records: list[str] = []
        for observation_id in sorted(set(matched)):
            row = await self._service.observations.get(tenant_id, observation_id)
            if row and row.get("tenant_id", tenant_id) == tenant_id and row.get("source_role") == "system_of_record":
                records.append(observation_id)
        if not records:
            return _result("not_proven", references=references, gaps=("no_matching_observation",))

        chain = await self._merged_chain(tenant_id, records)
        if any(o["source_role"] in _AGENT_ROLES for o in chain["observations"]):
            return _result("proven", references=references, chain=chain)
        gap = "unproven_candidates_only" if chain["unproven_links"] else "no_agent_link"
        return _result("not_proven", references=references, chain=chain, gaps=(gap,))

    async def _merged_chain(self, tenant_id: str, seeds: list[str]) -> dict[str, Any]:
        observations: dict[str, dict] = {}
        proven: dict[str, dict] = {}
        unproven: dict[str, dict] = {}
        role_gaps: Optional[set[str]] = None
        truncated = False
        for seed in seeds:
            chain = await self._service.chain_for_observation(tenant_id, seed)
            if chain is None:
                continue
            observations.update({o["observation_id"]: o for o in chain["observations"]})
            proven.update({l["verdict_id"]: l for l in chain["proven_links"]})
            unproven.update({l["verdict_id"]: l for l in chain["unproven_links"]})
            role_gaps = set(chain["gaps"]) if role_gaps is None else role_gaps & set(chain["gaps"])
            truncated = truncated or bool(chain.get("truncated"))
        ordered = sorted(observations.values(), key=lambda o: (o["occurred_at"], o["observation_id"]))
        return {
            "observations": ordered,
            "proven_links": sorted(proven.values(), key=lambda l: l["verdict_id"]),
            "unproven_links": sorted(unproven.values(), key=lambda l: l["verdict_id"]),
            "task": await self._task(tenant_id, ordered),
            "gaps": sorted(role_gaps or ()),
            "truncated": truncated,
        }

    async def _task(self, tenant_id: str, observations: list[dict]) -> Optional[dict[str, Any]]:
        for obs in observations:
            if not obs["observation_id"].startswith(_TASK_PREFIX):
                continue
            task_ref = obs["observation_id"][len(_TASK_PREFIX):]
            task = await self._service.tasks.get(tenant_id, task_ref)
            if task is None:
                continue
            principal = task.get("declared_principal_ref")
            return {
                "task_ref": task_ref,
                "agent_platform": task.get("agent_platform"),
                # Named by the agent: a declaration, never proof of who asked.
                "declared_principal": {"ref": principal, "basis": "declared"} if principal else None,
            }
        return None
