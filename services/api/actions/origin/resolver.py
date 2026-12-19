"""Build one request's origin chain and grade every field from its own hop.

Starting from an application entry (found by record ID, request ID or receipt
ID), the resolver walks explicit ``parent_refs`` up to initiation and the
parent index down to children and effects. Each hop's fields are graded from
that hop's evidence alone: one authenticated hop never promotes another, a
child never inherits its parent's model, and a person is bound only through a
permitted account mapping on a human-triggered initiation. A parent reference
that does not resolve in the caller's tenant is a ``dangling_ref`` gap, the
same whether it is missing or belongs to another tenant.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from actions.origin.ingest import observation_id_for
from shared.agents.field_states import Evidence, OriginField, field_from_evidence, weakest
from shared.agents.name_registry import resolve_agent_name
from shared.temporal.instant import coerce_utc_lenient

MAX_HOPS = 64
HOP_ORDER = ("initiation", "run", "model_invocation", "application_entry")
_KINDS = ("initiation", "run", "model_invocation", "application_entry", "effect")
IDENTITY_FIELD = {
    "initiation": "user",
    "run": "child_task",
    "model_invocation": "served_model",
    "application_entry": "authenticated_caller",
    "effect": "result",
}


@dataclass
class OriginChain:
    request_ref: str
    hops: list[dict[str, Any]] = field(default_factory=list)
    effects: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        present = sorted({h["kind"] for h in self.hops}, key=HOP_ORDER.index)
        identity = [h["fields"][IDENTITY_FIELD[h["kind"]]]["state"] for h in self.hops]
        identity += [e["fields"]["result"]["state"] for e in self.effects]
        return {
            "request_ref": self.request_ref,
            "hops": self.hops,
            "effects": self.effects,
            "summary": {
                "weakest_state": weakest(identity),
                "hop_kinds_present": present,
                "hop_kinds_missing": [k for k in HOP_ORDER if k not in present],
            },
            "gaps": self.gaps,
        }


def _record_id(observation_id: str) -> Optional[str]:
    for kind in _KINDS:
        prefix = f"aor_{kind}_"
        if observation_id.startswith(prefix):
            return observation_id[len(prefix):]
    return None


def _ev(record_id: str, value: Any, strength: str, method: str, *, reporter: str = "producer",
        observed_at=None) -> Evidence:
    return Evidence(evidence_id=f"origin:{record_id}", value=value, reporter=reporter, validation_method=method,
                    strength=strength, scope="tenant", observed_at=observed_at)


def _reported(record_id: str, value: Any, observed_at) -> OriginField:
    return field_from_evidence([_ev(record_id, value, "reported", "producer_reported", observed_at=observed_at)])


class _Resolver:
    def __init__(self, tenant_id: str, caller_is_admin: bool, records, mappings, verdicts, keys) -> None:
        self.tenant_id = tenant_id
        self.admin = caller_is_admin
        self.records = records
        self.mappings = mappings
        self.verdicts = verdicts
        self.keys = keys
        self.cache: dict[str, Optional[dict]] = {}

    async def get(self, record_id: str) -> Optional[dict]:
        if record_id not in self.cache:
            self.cache[record_id] = await self.records.get(self.tenant_id, record_id)
        return self.cache[record_id]

    async def entries_for(self, ref: str) -> list[dict]:
        direct = await self.get(ref)
        if direct is not None and direct["kind"] == "application_entry":
            return [direct]
        found: list[dict] = []
        for kind in ("origin_request", "origin_receipt_entry"):
            for obs_id in await self.keys.observations_for(self.tenant_id, kind, ref):
                record_id = _record_id(obs_id)
                row = await self.get(record_id) if record_id else None
                if row is not None and row["kind"] == "application_entry" and row not in found:
                    found.append(row)
        return found

    async def children(self, record_id: str) -> list[dict]:
        rows = []
        for obs_id in await self.keys.observations_for(self.tenant_id, "origin_parent", record_id):
            child_id = _record_id(obs_id)
            row = await self.get(child_id) if child_id else None
            if row is not None:
                rows.append(row)
        return rows

    # ── grading ──────────────────────────────────────────────────────────

    async def grade_initiation(self, row: dict) -> dict[str, OriginField]:
        rec, rid = row["record"], row["record_id"]
        at = coerce_utc_lenient(rec.get("occurred_at"))
        user = OriginField(value=None, state="unknown")
        mapping = None
        if rec.get("trigger_kind") == "human" and rec.get("account_mapping_ref"):
            mapping = await self.mappings.get(self.tenant_id, rec["account_mapping_ref"])
            if mapping is not None and mapping.get("issuer") != rec.get("issuer"):
                mapping = None
        if mapping is not None:
            user = field_from_evidence([_ev(rid, mapping["principal_entity_id"], "confirmed",
                                            "permitted_account_mapping", reporter="tenant_admin", observed_at=at)])
        elif rec.get("trigger_kind") == "human" and rec.get("claimed_user"):
            user = field_from_evidence([_ev(rid, rec["claimed_user"], "reported", "producer_claim",
                                            observed_at=at)], visible=self.admin)
        names = resolve_agent_name(client_name=rec.get("producer"))
        return {
            "user": user,
            "trigger_kind": _reported(rid, rec.get("trigger_kind"), at),
            "producer": _reported(rid, rec.get("producer"), at),
            "issuer": _reported(rid, rec.get("issuer"), at),
            "application_id": _reported(rid, rec.get("application_id"), at),
            "surface_reported": _reported(rid, rec.get("surface"), at),
            "provider": names.provider,
            "product": names.product,
            "surface": names.surface,
        }

    async def grade_run(self, row: dict) -> dict[str, OriginField]:
        rec, rid = row["record"], row["record_id"]
        at = coerce_utc_lenient(rec.get("occurred_at"))
        if rec.get("child_task") and row.get("child_ref_valid") is True:
            child = field_from_evidence([_ev(rid, rec["child_task"], "confirmed", "scoped_child_ref",
                                             reporter="aether", observed_at=at)])
        else:
            child = _reported(rid, rec.get("child_task"), at)
        # The model is this run's own invocations only; never the parent's.
        models = [c for c in await self.children(rid)
                  if c["kind"] == "model_invocation"
                  and any(p["relation"] == "invoked_in" and p["ref"] == rid for p in c["record"].get("parent_refs", []))]
        model = field_from_evidence([
            _ev(m["record_id"], m["record"].get("served_model"), "reported", "producer_reported",
                observed_at=coerce_utc_lenient(m["record"].get("occurred_at"))) for m in models
        ])
        return {
            "root_task": _reported(rid, rec.get("root_task"), at),
            "child_task": child,
            "agent": _reported(rid, rec.get("agent"), at),
            "role": _reported(rid, rec.get("role"), at),
            "model": model,
        }

    async def grade_invocation(self, row: dict) -> dict[str, OriginField]:
        rec, rid = row["record"], row["record_id"]
        at = coerce_utc_lenient(rec.get("occurred_at"))
        return {
            "served_model": _reported(rid, rec.get("served_model"), at),
            "requested_model": _reported(rid, rec.get("requested_model"), at),
            "runtime": _reported(rid, rec.get("runtime"), at),
        }

    async def grade_entry(self, row: dict) -> dict[str, OriginField]:
        rec, rid = row["record"], row["record_id"]
        at = coerce_utc_lenient(rec.get("occurred_at"))
        receipt = row.get("receipt_check") or {}
        caller_value = rec.get("authenticated_caller")
        if caller_value and receipt.get("replayed"):
            caller = OriginField(value=None, state="conflicting", evidence_ids=(f"origin:{rid}",),
                                 validation_method="origin_receipt_replayed", conflicting_values=(caller_value,))
        elif caller_value and receipt.get("valid"):
            caller = field_from_evidence([_ev(rid, caller_value, "confirmed", "origin_receipt",
                                              reporter="aether", observed_at=at)])
        else:
            caller = _reported(rid, caller_value, at)
        return {
            "authenticated_caller": caller,
            "destination": _reported(rid, rec.get("destination"), at),
            "status": _reported(rid, rec.get("status"), at),
            "attempt": _reported(rid, rec.get("attempt"), at),
            "receipt": _reported(rid, receipt.get("receipt_id") if receipt.get("valid") else None, at),
        }

    async def grade_effect(self, row: dict, entry_obs_ids: set[str]) -> tuple[dict[str, OriginField], dict]:
        rec, rid = row["record"], row["record_id"]
        at = coerce_utc_lenient(rec.get("occurred_at"))
        join = {"verdict_status": None, "evidence_class": None}
        rank = {"linked": 2, "candidate": 1}
        for verdict in await self.verdicts.for_observation(self.tenant_id, row["observation_id"]):
            other = (verdict["right_observation_id"] if verdict["left_observation_id"] == row["observation_id"]
                     else verdict["left_observation_id"])
            status = verdict.get("status")
            if other in entry_obs_ids and rank.get(status, 0) > rank.get(join["verdict_status"], 0):
                join = {"verdict_status": status, "evidence_class": verdict.get("evidence_class")}
        if join["verdict_status"] == "linked" and rec.get("independent_source"):
            strength, method = "confirmed", "independent_source_linked"
        elif join["verdict_status"] in ("linked", "candidate"):
            strength, method = "candidate", f"correlation_{join['verdict_status']}"
        else:
            strength, method = "reported", "producer_reported"
        fields = {
            "result": field_from_evidence([_ev(rid, rec.get("result"), strength, method, observed_at=at)]),
            "resource_namespace": _reported(rid, rec.get("resource_namespace"), at),
            "object_id": _reported(rid, rec.get("object_id"), at),
        }
        return fields, join


async def resolve_chain(
    tenant_id: str,
    request_ref: str,
    *,
    caller_is_admin: bool,
    records_repo=None,
    mappings_repo=None,
    verdicts_repo=None,
    keys_repo=None,
) -> Optional[OriginChain]:
    from actions.agent_correlation.repository import CorrelationKeyIndexRepository, CorrelationVerdictRepository
    from actions.origin.repository import OriginAccountMappingRepository, OriginRecordRepository

    r = _Resolver(
        tenant_id, caller_is_admin,
        records_repo or OriginRecordRepository(), mappings_repo or OriginAccountMappingRepository(),
        verdicts_repo or CorrelationVerdictRepository(), keys_repo or CorrelationKeyIndexRepository(),
    )
    entries = await r.entries_for(request_ref)
    if not entries:
        return None
    chain = OriginChain(request_ref=request_ref)
    visited: dict[str, dict] = {}
    gap_keys: set[tuple[str, str]] = set()

    def gap(kind: str, detail: str) -> None:
        if (kind, detail) not in gap_keys:
            gap_keys.add((kind, detail))
            chain.gaps.append({"type": kind, "detail": detail})

    async def walk_up(row: dict, path: tuple[str, ...]) -> None:
        for parent in row["record"].get("parent_refs", []):
            ref = parent["ref"]
            if ref in path:
                gap("cycle", ref)
                continue
            if ref in visited:
                continue
            if len(visited) >= MAX_HOPS:
                gap("hop_limit", str(MAX_HOPS))
                return
            parent_row = await r.get(ref)
            if parent_row is None:
                gap("dangling_ref", ref)
                continue
            visited[ref] = parent_row
            await walk_up(parent_row, path + (ref,))

    for entry in entries:
        visited.setdefault(entry["record_id"], entry)
    for entry in entries:
        await walk_up(entry, (entry["record_id"],))

    # Downward from every entry: later attempts and effects.
    queue = deque(e["record_id"] for e in entries)
    seen_down = set(queue)
    while queue:
        current = queue.popleft()
        for child in await r.children(current):
            cid = child["record_id"]
            if cid in seen_down:
                continue
            if child["kind"] not in ("application_entry", "effect"):
                continue
            if len(visited) >= MAX_HOPS:
                gap("hop_limit", str(MAX_HOPS))
                break
            seen_down.add(cid)
            visited.setdefault(cid, child)
            queue.append(cid)

    entry_obs = {observation_id_for("application_entry", rid) for rid, row in visited.items()
                 if row["kind"] == "application_entry"}
    for rid, row in visited.items():
        kind = row["kind"]
        parents = [dict(p) for p in row["record"].get("parent_refs", [])]
        if kind == "effect":
            fields, join = await r.grade_effect(row, entry_obs)
            chain.effects.append({"record_id": rid, "fields": {k: v.to_dict() for k, v in fields.items()},
                                  "join": join, "parents": parents})
            continue
        grader = {"initiation": r.grade_initiation, "run": r.grade_run,
                  "model_invocation": r.grade_invocation, "application_entry": r.grade_entry}[kind]
        fields = await grader(row)
        chain.hops.append({"kind": kind, "record_id": rid, "observation_id": row["observation_id"],
                           "fields": {k: v.to_dict() for k, v in fields.items()}, "parents": parents})
    chain.hops.sort(key=lambda h: (HOP_ORDER.index(h["kind"]), h["record_id"]))
    chain.effects.sort(key=lambda e: e["record_id"])
    return chain


__all__ = ["MAX_HOPS", "OriginChain", "resolve_chain"]
