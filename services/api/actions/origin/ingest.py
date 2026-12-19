"""Ingest one origin record: validate, verify, store, index and correlate.

The record becomes a ``CorrelationObservation`` (so the existing join rules
decide links) and its full body is kept in ``OriginRecordRepository``. A
receipt is verified against the entry's own request; a receipt ID seen on a
different request is a replay. Grading happens only at read time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any, Optional

from actions.origin.receipts import principal_matches, record_receipt_use, verify_receipt
from shared.integration_contracts.correlation import CorrelationObservation, SignedRequestRef

PROVIDER_FAMILY = "aether_origin"
SOURCE_ROLES = {
    "initiation": "agent_runtime",
    "run": "agent_runtime",
    "model_invocation": "agent_runtime",
    "application_entry": "tool_bridge",
    "effect": "system_of_record",
}
_CHILD_DOMAIN = b"aether-origin-child:v1\x00"


class OriginConflict(ValueError):
    """The record ID exists for this tenant with a different body."""


def child_ref(keyring, tenant_id: str, root_task_ref: str, child_task: str) -> str:
    """A scoped reference for one child task: distinct per sibling and tenant."""
    message = _CHILD_DOMAIN + b"\x00".join(p.encode("utf-8") for p in (tenant_id, root_task_ref, child_task))
    mac = hmac.new(bytes(keyring.secret(keyring.signing_key_id)), message, hashlib.sha256).digest()
    return "och_" + base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")[:22]


def _child_ref_valid(keyring, tenant_id: str, record) -> Optional[bool]:
    if record.kind != "run" or not record.child_ref or not record.child_task:
        return None
    if keyring is None:
        return False
    for key_id in keyring.keys:
        message = _CHILD_DOMAIN + b"\x00".join(
            p.encode("utf-8") for p in (tenant_id, record.root_task, record.child_task))
        mac = hmac.new(bytes(keyring.secret(key_id)), message, hashlib.sha256).digest()
        expected = "och_" + base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")[:22]
        if hmac.compare_digest(expected, record.child_ref):
            return True
    return False


def observation_id_for(kind: str, record_id: str) -> str:
    return f"aor_{kind}_{record_id}"


async def _check_receipt(record, tenant_id: str, keyring, keys_repo, observation_id: str) -> Optional[dict]:
    if record.kind != "application_entry" or not record.receipt:
        return None
    check = verify_receipt(keyring, record.receipt, tenant_id=tenant_id, audience=record.destination)
    result = {"valid": check.valid, "reason": check.reason, "replayed": False, "receipt_id": check.receipt_id}
    if not check.valid:
        return result
    # A genuine receipt presented for another request is a replay: record the
    # use, so the request it was minted for also sees the reuse.
    fresh = await record_receipt_use(keys_repo, tenant_id, check.receipt_id, observation_id, record.request_id)
    if check.request_id != record.request_id:
        result.update(valid=False, reason="request_mismatch", replayed=True)
        return result
    result["replayed"] = not fresh
    # Whether the entry's caller is the principal the server authenticated.
    # Stored as a verdict only; the principal itself is never stored.
    result["caller_matches"] = principal_matches(keyring, check, tenant_id, record.authenticated_caller)
    result["principal_bound"] = check.principal_fp is not None
    return result


def _observation(tenant_id: str, record, observation_id: str, receipt: Optional[dict]) -> CorrelationObservation:
    signed = None
    if receipt and receipt.get("receipt_id"):
        signed = SignedRequestRef(request_id=f"receipt:{receipt['receipt_id']}",
                                  signature_verified=bool(receipt["valid"] and not receipt["replayed"]))
    actor_refs: tuple[str, ...] = ()
    if record.kind == "application_entry" and record.authenticated_caller:
        actor_refs = (f"oauth_client:{record.authenticated_caller}",)
    return CorrelationObservation(
        tenant_id=tenant_id, observation_id=observation_id, source_role=SOURCE_ROLES[record.kind],
        provider_family=PROVIDER_FAMILY, occurred_at=record.occurred_at,
        correlation_tokens=(record.task_token,) if record.task_token else (),
        signed_request=signed, actor_refs=actor_refs,
    )


def _index_keys(record, receipt: Optional[dict]) -> list[tuple[str, str]]:
    keys = [("origin_record", record.record_id)]
    keys += [("origin_parent", parent.ref) for parent in record.parent_refs]
    if record.kind == "application_entry":
        keys.append(("origin_request", record.request_id))
        if receipt and receipt.get("receipt_id"):
            keys.append(("origin_receipt_entry", receipt["receipt_id"]))
    if record.kind == "effect" and record.receipt_id:
        keys.append(("origin_receipt_effect", record.receipt_id))
    return keys


async def ingest_origin_record(tenant_id: str, record, *, service, records_repo, keyring) -> dict[str, Any]:
    body = record.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    observation_id = observation_id_for(record.kind, record.record_id)

    existing = await records_repo.get(tenant_id, record.record_id)
    if existing is not None:
        if existing.get("body_digest") != digest:
            raise OriginConflict(f"origin record {record.record_id!r} already exists with a different body")
        return await _resume(tenant_id, record, existing, service=service, records_repo=records_repo)

    receipt = await _check_receipt(record, tenant_id, keyring, service.keys, observation_id)
    row = {
        "record_id": record.record_id, "kind": record.kind, "observation_id": observation_id, "record": body,
        "body_digest": digest, "receipt_check": receipt,
        "child_ref_valid": _child_ref_valid(keyring, tenant_id, record),
        "occurred_at": record.occurred_at.isoformat(),
        # Top-level so subject erasure can cascade from an account mapping to
        # the initiations bound through it.
        "account_mapping_ref": getattr(record, "account_mapping_ref", None),
        # Set once the keys are indexed and the observation correlated, so a
        # redelivery after a failure part-way through finishes the work.
        "complete": False,
    }
    if not await records_repo.create(tenant_id, row):
        stored = await records_repo.get(tenant_id, record.record_id)
        if stored is None or stored.get("body_digest") != digest:
            raise OriginConflict(f"origin record {record.record_id!r} already exists with a different body")
        return await _resume(tenant_id, record, stored, service=service, records_repo=records_repo)

    links = await _index_and_correlate(tenant_id, record, row, service=service, records_repo=records_repo)
    return {"record_id": record.record_id, "observation_id": observation_id, "duplicate": False,
            "receipt": receipt, "links": links}


async def _index_and_correlate(tenant_id: str, record, row: dict, *, service, records_repo) -> list:
    """Index the record's keys and correlate its observation; both are idempotent."""
    receipt = row.get("receipt_check")
    observation_id = row["observation_id"]
    await service.keys.index(tenant_id, observation_id, _index_keys(record, receipt))
    result = await service.engine.ingest(_observation(tenant_id, record, observation_id, receipt),
                                         provider=PROVIDER_FAMILY, kind=record.kind)
    await records_repo.mark_complete(tenant_id, row)
    return result.summary()["links"]


async def _resume(tenant_id: str, record, stored: dict, *, service, records_repo) -> dict[str, Any]:
    links: list = []
    if stored.get("complete") is False:
        links = await _index_and_correlate(tenant_id, record, stored, service=service, records_repo=records_repo)
    return {"record_id": record.record_id, "observation_id": stored["observation_id"], "duplicate": True,
            "receipt": stored.get("receipt_check"), "links": links}


__all__ = ["OriginConflict", "PROVIDER_FAMILY", "SOURCE_ROLES", "child_ref", "ingest_origin_record",
           "observation_id_for"]
