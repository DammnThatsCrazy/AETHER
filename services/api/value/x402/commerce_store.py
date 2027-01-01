"""
Aether Service — Commerce Store
Tenant-isolated persistence for commerce lifecycle objects.

In local/dev mode all collections are backed by in-memory dicts (TenantCollection).
In staging/production each collection delegates to a Postgres-backed BaseRepository
via _RepoCollection, which keeps the public API identical.

All write methods are async and thread-safe.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections import defaultdict
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional, TypeVar

from pydantic import BaseModel

from repositories.repos import tenant_record_id

from .commerce_models import (
    AccessGrant,
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    Entitlement,
    EntitlementStatus,
    Facilitator,
    Fulfillment,
    PaymentAuthorization,
    PaymentReceipt,
    PaymentRequirement,
    PolicyDecision,
    ProtectedResource,
    Settlement,
    SettlementState,
    StablecoinAsset,
    Treasury,
)
from shared.common.all_rows import ALL_ROWS, allows_all_rows

if TYPE_CHECKING:
    from .commerce_models import BudgetPolicy

T = TypeVar("T", bound=BaseModel)


def _coerce(v: Any) -> Any:
    """Coerce a filter value to match Postgres JSONB text-cast output."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Enum):
        return v.value
    return v


# ── In-memory collection ──────────────────────────────────────────────────────

class TenantCollection:
    """Async tenant-isolated collection of model instances keyed by id_field."""

    def __init__(self, id_field: str):
        self._id_field = id_field
        self._data: dict[str, dict[str, Any]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def put(self, tenant_id: str, obj: Any) -> Any:
        async with self._lock:
            key = getattr(obj, self._id_field)
            self._data[tenant_id][key] = obj
            return obj

    async def put_immutable(self, tenant_id: str, obj: BaseModel) -> bool:
        async with self._lock:
            key = getattr(obj, self._id_field)
            if key in self._data[tenant_id]:
                return False
            self._data[tenant_id][key] = obj.model_copy(deep=True)
            return True

    async def get(self, tenant_id: str, obj_id: str) -> Optional[Any]:
        return self._data[tenant_id].get(obj_id)

    async def list(self, tenant_id: str, **filters: Any) -> list[Any]:
        items = list(self._data[tenant_id].values())
        for k, v in filters.items():
            if v is None:
                continue
            items = [x for x in items if getattr(x, k, None) == v]
        return items

    async def list_every(self, tenant_id: str, **filters: Any) -> list[Any]:
        return await self.list(tenant_id, **filters)

    async def replace_if(self, tenant_id: str, obj: Any, **expected: Any) -> bool:
        async with self._lock:
            key = getattr(obj, self._id_field)
            held = self._data[tenant_id].get(key)
            if held is None or any(getattr(held, k) != v for k, v in expected.items()):
                return False
            self._data[tenant_id][key] = obj
            return True

    async def delete(self, tenant_id: str, obj_id: str) -> bool:
        async with self._lock:
            if obj_id in self._data[tenant_id]:
                del self._data[tenant_id][obj_id]
                return True
            return False

    async def ids_referencing(
        self, tenant_id: str, refs: set[str], fields: tuple[str, ...]
    ) -> set[str]:
        """Find this tenant's object IDs with exact references in selected fields."""
        async with self._lock:
            return {
                str(key)
                for key, obj in self._data.get(tenant_id, {}).items()
                if any(str(getattr(obj, field, "") or "") in refs for field in fields)
            }

    async def erase_subject_refs(
        self,
        tenant_id: str,
        refs: set[str],
        *,
        additional_refs: dict[str, set[str]] | None = None,
    ) -> int:
        """Delete this tenant's records that directly name an erased subject."""
        refs_by_field = {
            field: set(refs)
            for field in ("requester_id", "subject_id", "holder_id")
        }
        for field, field_refs in (additional_refs or {}).items():
            refs_by_field.setdefault(field, set()).update(field_refs)
        async with self._lock:
            bucket = self._data.get(tenant_id, {})
            doomed = [
                key for key, obj in bucket.items()
                if any(
                    str(getattr(obj, field, "") or "") in field_refs
                    for field, field_refs in refs_by_field.items()
                )
            ]
            for key in doomed:
                del bucket[key]
            return len(doomed)

    def all_tenants(self) -> list[str]:
        return list(self._data.keys())

    async def tenants(self) -> list[str]:
        """Tenants holding at least one row (same async API as the durable collection)."""
        return sorted(t for t, bucket in self._data.items() if bucket)


# ── Postgres-backed collection ────────────────────────────────────────────────

class _RepoCollection:
    """Wraps a BaseRepository + id_field + model_class to match the TenantCollection API.

    Object ids (including the per-tenant seed ids such as ``fac_circle_v2``)
    are unique only within a tenant, so each row is keyed
    ``{tenant_id}:{object id}``; the model keeps its own id field.
    """

    def __init__(self, repo: Any, id_field: str, model_class: type[BaseModel]) -> None:
        self._repo = repo
        self._id_field = id_field
        self._model_class = model_class

    async def _find(self, tenant_id: str, obj_id: str) -> tuple[Optional[str], Optional[dict]]:
        """``(row id, row)`` of the tenant's object, or ``(None, None)``.

        A row keyed by the bare object id (written before rows were tenant
        keyed, or by the demo seeder's tenant-unique ids) still resolves when
        it belongs to ``tenant_id``.
        """
        for row_id in (tenant_record_id(tenant_id, obj_id), obj_id):
            raw = await self._repo.find_by_id(row_id)
            if raw is not None and raw.get("tenant_id") == tenant_id:
                return row_id, raw
        return None, None

    async def put(self, tenant_id: str, obj: Any) -> Any:
        data = obj.model_dump(mode="json")
        if not data.get("tenant_id"):
            data["tenant_id"] = tenant_id
        obj_id = getattr(obj, self._id_field)
        row_id, _ = await self._find(data["tenant_id"], obj_id)
        await self._repo.insert(row_id or tenant_record_id(data["tenant_id"], obj_id), data)
        return obj

    async def put_immutable(self, tenant_id: str, obj: BaseModel) -> bool:
        obj_id = getattr(obj, self._id_field)
        _, existing = await self._find(tenant_id, obj_id)
        if existing is not None:
            return False
        data = obj.model_dump(mode="json")
        if data.get("tenant_id") != tenant_id:
            raise ValueError("approval decision tenant mismatch")
        return await self._repo.insert_immutable(tenant_record_id(tenant_id, obj_id), data)

    async def get(self, tenant_id: str, obj_id: str) -> Optional[Any]:
        _, raw = await self._find(tenant_id, obj_id)
        if raw is None:
            return None
        return self._model_class.model_validate(raw)

    async def list(self, tenant_id: str, **filters: Any) -> list[Any]:
        f: dict[str, Any] = {"tenant_id": tenant_id}
        for k, v in filters.items():
            if v is None:
                continue
            f[k] = _coerce(v)
        raws = await self._repo.find_many(filters=f, limit=ALL_ROWS)
        return [self._model_class.model_validate(r) for r in raws]

    async def replace_if(self, tenant_id: str, obj: Any, **expected: Any) -> bool:
        """Replace a row in one step, only while it still holds ``expected``. A deleted row is never written back."""
        row_id, raw = await self._find(tenant_id, getattr(obj, self._id_field))
        if row_id is None:
            return False
        data = {**obj.model_dump(mode="json"), "created_at": raw.get("created_at")}
        return await self._repo.replace_if_matches(row_id, data, tenant_id, expected)

    async def list_every(self, tenant_id: str, **filters: Any) -> list[Any]:
        """Every row, page by page. ``list`` stops at 1000."""
        rows: dict[str, Any] = {}
        while True:
            page = await self._repo.find_many(filters={"tenant_id": tenant_id, **filters}, limit=1000, offset=len(rows),
                                              sort_by="id", sort_order="asc")
            before = len(rows)
            rows.update((str(r.get("id")), r) for r in page)
            if len(page) < 1000 or len(rows) == before:
                return [self._model_class.model_validate(r) for r in rows.values()]

    async def list_for_executions(
        self, tenant_id: str, execution_ids: list[str], limit: int
    ) -> list[Any]:
        reader = getattr(self._repo, "list_for_executions", None)
        if reader is None:
            return []
        raws = await reader(
            tenant_id=tenant_id,
            execution_ids=execution_ids,
            limit=limit,
        )
        return [self._model_class.model_validate(row) for row in raws]

    async def list_for_execution(
        self, tenant_id: str, execution_id: str, limit: int
    ) -> list[Any]:
        reader = getattr(self._repo, "list_for_execution", None)
        if reader is None:
            return await self.list(tenant_id, execution_id=execution_id)
        raws = await reader(tenant_id=tenant_id, execution_id=execution_id, limit=limit)
        return [self._model_class.model_validate(row) for row in raws]

    async def delete(self, tenant_id: str, obj_id: str) -> bool:
        row_id, _ = await self._find(tenant_id, obj_id)
        if row_id is None:
            return False
        await self._repo.delete(row_id)
        return True

    async def ids_referencing(
        self, tenant_id: str, refs: set[str], fields: tuple[str, ...]
    ) -> set[str]:
        """Page this tenant's rows and return IDs with exact selected references."""
        selected: set[str] = set()
        offset = 0
        while True:
            rows = await self._repo.find_many(
                filters={"tenant_id": tenant_id}, limit=500, offset=offset
            )
            selected.update(
                str(row[self._id_field])
                for row in rows
                if any(str(row.get(field) or "") in refs for field in fields)
                and row.get(self._id_field)
            )
            if len(rows) < 500:
                break
            offset += 500
        return selected

    async def erase_subject_refs(
        self,
        tenant_id: str,
        refs: set[str],
        *,
        additional_refs: dict[str, set[str]] | None = None,
    ) -> int:
        """Tenant-filter first, then remove only direct subject references."""
        refs_by_field = {
            field: set(refs)
            for field in ("requester_id", "subject_id", "holder_id")
        }
        for field, field_refs in (additional_refs or {}).items():
            refs_by_field.setdefault(field, set()).update(field_refs)
        removed = 0
        offset = 0
        while True:
            rows = await self._repo.find_many(
                filters={"tenant_id": tenant_id}, limit=500, offset=offset
            )
            if not rows:
                break
            removed_page = 0
            for row in rows:
                if any(
                    str(row.get(field) or "") in field_refs
                    for field, field_refs in refs_by_field.items()
                ):
                    count = int(await self.delete(tenant_id, str(row[self._id_field])))
                    removed += count
                    removed_page += count
            if len(rows) < 500:
                break
            # Rows are being removed, so keep the offset fixed to avoid skips.
            if not removed_page:
                offset += 500
        return removed

    async def tenants(self) -> list[str]:
        """Tenants holding at least one row, read from the durable table."""
        return await self._repo.distinct_tenant_ids()


# ── Factory helpers ───────────────────────────────────────────────────────────

def _is_local() -> bool:
    return os.getenv("AETHER_ENV", "local").lower() == "local"


def _make_collection(
    id_field: str,
    model_class: type[BaseModel],
    repo_factory: Any,
) -> TenantCollection | _RepoCollection:
    if _is_local():
        return TenantCollection(id_field)
    return _RepoCollection(repo_factory(), id_field, model_class)


# ── Commerce Store ────────────────────────────────────────────────────────────

class CommerceStore:
    """Unified commerce store. Backed by TenantCollection (local) or Postgres repos (production)."""

    def __init__(self) -> None:
        if _is_local():
            # Local mode: all collections are in-memory TenantCollections
            self.resources = TenantCollection("resource_id")
            self.assets = TenantCollection("asset_id")
            self.facilitators = TenantCollection("facilitator_id")
            self.requirements = TenantCollection("challenge_id")
            self.policy_decisions = TenantCollection("decision_id")
            self.approvals = TenantCollection("approval_id")
            self.approval_decisions = TenantCollection("decision_id")
            self.authorizations = TenantCollection("authorization_id")
            self.receipts = TenantCollection("receipt_id")
            self.settlements = TenantCollection("settlement_id")
            self.entitlements = TenantCollection("entitlement_id")
            self.grants = TenantCollection("grant_id")
            self.fulfillments = TenantCollection("fulfillment_id")
            self.treasuries = TenantCollection("tenant_id")
        else:
            # Production mode: each collection delegates to a Postgres-backed repo
            from repositories.commerce_repos import (
                AccessGrantsRepository,
                ApprovalDecisionsRepository,
                ApprovalsRepository,
                AssetsRepository,
                AuthorizationsRepository,
                ChallengesRepository,
                EntitlementsRepository,
                FacilitatorsRepository,
                FulfillmentsRepository,
                PoliciesRepository,
                ReceiptsRepository,
                ResourcesRepository,
                SettlementsRepository,
                TreasuriesRepository,
            )
            self.resources = _RepoCollection(ResourcesRepository(), "resource_id", ProtectedResource)
            self.assets = _RepoCollection(AssetsRepository(), "asset_id", StablecoinAsset)
            self.facilitators = _RepoCollection(FacilitatorsRepository(), "facilitator_id", Facilitator)
            self.requirements = _RepoCollection(ChallengesRepository(), "challenge_id", PaymentRequirement)
            self.policy_decisions = _RepoCollection(PoliciesRepository(), "decision_id", PolicyDecision)
            self.approvals = _RepoCollection(ApprovalsRepository(), "approval_id", ApprovalRequest)
            self.approval_decisions = _RepoCollection(
                ApprovalDecisionsRepository(), "decision_id", ApprovalDecision
            )
            self.authorizations = _RepoCollection(AuthorizationsRepository(), "authorization_id", PaymentAuthorization)
            self.receipts = _RepoCollection(ReceiptsRepository(), "receipt_id", PaymentReceipt)
            self.settlements = _RepoCollection(SettlementsRepository(), "settlement_id", Settlement)
            self.entitlements = _RepoCollection(EntitlementsRepository(), "entitlement_id", Entitlement)
            self.grants = _RepoCollection(AccessGrantsRepository(), "grant_id", AccessGrant)
            self.fulfillments = _RepoCollection(FulfillmentsRepository(), "fulfillment_id", Fulfillment)
            self.treasuries = _RepoCollection(TreasuriesRepository(), "tenant_id", Treasury)

        # budget_policies: durable Postgres outside local (a budget cap that
        # vanishes on restart is a real gap); in-memory only in local dev.
        if _is_local():
            self.budget_policies = TenantCollection("policy_id")
        else:
            from repositories.commerce_repos import BudgetPoliciesRepository

            from .commerce_models import BudgetPolicy as _BudgetPolicy

            self.budget_policies = _RepoCollection(
                BudgetPoliciesRepository(), "policy_id", _BudgetPolicy
            )

    async def erase_subject_refs(self, tenant_id: str, refs: set[str]) -> dict[str, int]:
        """Erase subject-linked x402 rows while preserving unrelated tenant state."""
        approval_ids = await self.approvals.ids_referencing(
            tenant_id,
            refs,
            ("requester_id", "subject_id", "holder_id"),
        )
        counts: dict[str, int] = {}
        for name in (
            "requirements", "policy_decisions", "approvals", "authorizations",
            "approval_decisions", "receipts", "settlements", "entitlements", "grants",
            "fulfillments", "budget_policies",
        ):
            collection = getattr(self, name, None)
            if collection is not None and hasattr(collection, "erase_subject_refs"):
                if name == "approval_decisions":
                    counts[name] = await collection.erase_subject_refs(
                        tenant_id,
                        refs,
                        additional_refs={
                            "decided_by": refs,
                            "approval_id": approval_ids,
                        },
                    )
                elif name == "receipts":
                    counts[name] = await collection.erase_subject_refs(tenant_id, refs, additional_refs={"agent_id": refs})
                else:
                    counts[name] = await collection.erase_subject_refs(tenant_id, refs)
        return counts

    # ── Resource registry ────────────────────────────────────────────

    async def put_resource(self, resource: ProtectedResource) -> ProtectedResource:
        return await self.resources.put(resource.tenant_id, resource)

    async def get_resource(self, tenant_id: str, resource_id: str) -> Optional[ProtectedResource]:
        return await self.resources.get(tenant_id, resource_id)

    async def list_resources(self, tenant_id: str, active: Optional[bool] = None) -> list[ProtectedResource]:
        return await self.resources.list(tenant_id, active=active)

    # ── Assets ───────────────────────────────────────────────────────

    async def put_asset(self, tenant_id: str, asset: StablecoinAsset) -> StablecoinAsset:
        return await self.assets.put(tenant_id, asset)

    async def list_assets(self, tenant_id: str, active: Optional[bool] = None) -> list[StablecoinAsset]:
        return await self.assets.list(tenant_id, active=active)

    # ── Facilitators ─────────────────────────────────────────────────

    async def put_facilitator(self, tenant_id: str, facilitator: Facilitator) -> Facilitator:
        return await self.facilitators.put(tenant_id, facilitator)

    async def get_facilitator(self, tenant_id: str, facilitator_id: str) -> Optional[Facilitator]:
        return await self.facilitators.get(tenant_id, facilitator_id)

    async def list_facilitators(self, tenant_id: str, active: Optional[bool] = None) -> list[Facilitator]:
        return await self.facilitators.list(tenant_id, active=active)

    # ── Requirements / Challenges ────────────────────────────────────

    async def put_requirement(self, req: PaymentRequirement) -> PaymentRequirement:
        return await self.requirements.put(req.tenant_id, req)

    async def get_requirement(self, tenant_id: str, challenge_id: str) -> Optional[PaymentRequirement]:
        return await self.requirements.get(tenant_id, challenge_id)

    async def list_requirements(self, tenant_id: str) -> list[PaymentRequirement]:
        return await self.requirements.list(tenant_id)

    # ── Policy decisions ─────────────────────────────────────────────

    async def put_policy_decision(self, d: PolicyDecision) -> PolicyDecision:
        return await self.policy_decisions.put(d.tenant_id, d)

    async def get_policy_decision(self, tenant_id: str, decision_id: str) -> Optional[PolicyDecision]:
        return await self.policy_decisions.get(tenant_id, decision_id)

    async def list_policy_decisions(self, tenant_id: str) -> list[PolicyDecision]:
        return await self.policy_decisions.list(tenant_id)

    # ── Approvals ────────────────────────────────────────────────────

    async def put_approval(self, a: ApprovalRequest) -> ApprovalRequest:
        return await self.approvals.put(a.tenant_id, a)

    async def get_approval(self, tenant_id: str, approval_id: str) -> Optional[ApprovalRequest]:
        return await self.approvals.get(tenant_id, approval_id)

    async def list_approvals(
        self,
        tenant_id: str,
        status: Optional[ApprovalStatus] = None,
        assigned_to: Optional[str] = None,
    ) -> list[ApprovalRequest]:
        return await self.approvals.list(tenant_id, status=status, assigned_to=assigned_to)

    async def list_approvals_for_execution(
        self, tenant_id: str, execution_id: str, limit: int = 100
    ) -> list[ApprovalRequest]:
        if hasattr(self.approvals, "list_for_execution"):
            return await self.approvals.list_for_execution(
                tenant_id, execution_id, max(0, min(int(limit), 500))
            )
        items = await self.approvals.list(tenant_id, execution_id=execution_id)
        return items[: max(0, min(int(limit), 500))]

    async def put_approval_decision(self, decision: ApprovalDecision) -> ApprovalDecision:
        if await self.approval_decisions.put_immutable(decision.tenant_id, decision):
            return decision.model_copy(deep=True)
        existing = await self.approval_decisions.get(decision.tenant_id, decision.decision_id)
        if existing is None or existing.model_dump(mode="json") != decision.model_dump(mode="json"):
            raise ValueError("Approval decision IDs are immutable")
        return existing.model_copy(deep=True)

    async def get_approval_decision(
        self, tenant_id: str, decision_id: str
    ) -> Optional[ApprovalDecision]:
        decision = await self.approval_decisions.get(tenant_id, decision_id)
        return decision.model_copy(deep=True) if decision is not None else None

    @allows_all_rows
    async def list_approval_decisions_for_executions(
        self, tenant_id: str, execution_ids: list[str], limit: int = ALL_ROWS
    ) -> list[ApprovalDecision]:
        bounded_limit = max(0, min(int(limit), 5000))
        selected_ids = list(dict.fromkeys(value for value in execution_ids if value))[:500]
        if not selected_ids or bounded_limit == 0:
            return []
        if hasattr(self.approval_decisions, "list_for_executions"):
            return await self.approval_decisions.list_for_executions(
                tenant_id, selected_ids, bounded_limit
            )
        rows = [
            decision
            for decision in await self.approval_decisions.list(tenant_id)
            if decision.execution_id in selected_ids
        ]
        rows.sort(key=lambda row: row.decided_at)
        return [row.model_copy(deep=True) for row in rows[:bounded_limit]]

    # ── Authorizations / Receipts / Settlements ──────────────────────

    async def put_authorization(self, a: PaymentAuthorization) -> PaymentAuthorization:
        return await self.authorizations.put(a.tenant_id, a)

    async def get_authorization(self, tenant_id: str, auth_id: str) -> Optional[PaymentAuthorization]:
        return await self.authorizations.get(tenant_id, auth_id)

    async def list_authorizations(self, tenant_id: str) -> list[PaymentAuthorization]:
        return await self.authorizations.list(tenant_id)

    async def get_authorization_by_payment_identifier(
        self, tenant_id: str, payment_identifier: str
    ) -> Optional[PaymentAuthorization]:
        """Return the tenant's existing authorization for a payment_identifier.

        payment_identifier is the flow's idempotency key and is unique-indexed
        per tenant, so this backs an idempotent authorize retry: a re-issued
        authorization request returns the original instead of colliding with
        the unique constraint.
        """
        for a in await self.authorizations.list(tenant_id):
            if a.payment_identifier == payment_identifier:
                return a
        return None

    async def put_receipt(self, r: PaymentReceipt) -> PaymentReceipt:
        return await self.receipts.put(r.tenant_id, r)

    async def replace_receipt(self, old: PaymentReceipt, new: PaymentReceipt) -> bool:
        """False when ``old`` was erased or checked by someone else since it was read."""
        return await self.receipts.replace_if(old.tenant_id, new, checked_at=old.checked_at)

    async def get_receipt(self, tenant_id: str, receipt_id: str) -> Optional[PaymentReceipt]:
        return await self.receipts.get(tenant_id, receipt_id)

    async def list_receipts(self, tenant_id: str) -> list[PaymentReceipt]:
        return await self.receipts.list(tenant_id)

    async def every_receipt(self, tenant_id: str) -> list[PaymentReceipt]:
        return await self.receipts.list_every(tenant_id)

    async def put_settlement(self, s: Settlement) -> Settlement:
        return await self.settlements.put(s.tenant_id, s)

    async def get_settlement(self, tenant_id: str, settlement_id: str) -> Optional[Settlement]:
        return await self.settlements.get(tenant_id, settlement_id)

    async def list_settlements(self, tenant_id: str, state: Optional[SettlementState] = None) -> list[Settlement]:
        return await self.settlements.list(tenant_id, state=state)

    async def known_tenant_ids(self) -> list[str]:
        """Every tenant with commerce state, across the collections the sweeps care about.

        The supervised commerce loops need this on both backends: the in-memory
        collections expose it directly and the Postgres-backed ones read the
        distinct tenant ids of their tables. (They used to call
        ``receipts.all_tenants``, which the durable collection does not have, so
        against Postgres they found no tenants and did nothing.)
        """
        tenants: set[str] = set()
        for collection in (self.approvals, self.entitlements, self.receipts, self.settlements):
            tenants.update(await collection.tenants())
        return sorted(tenants)

    async def tenants_with_pending_settlements(self) -> list[str]:
        """Distinct tenant ids holding at least one PENDING settlement.

        Cross-tenant scan used by the reconciliation worker to know which
        tenants to re-scope into. Local: iterate the in-memory collection;
        Postgres: a single JSONB filter query."""
        rows: list = []
        coll = self.settlements
        if hasattr(coll, "all_rows"):
            rows = await coll.all_rows(filters={"state": SettlementState.PENDING.value})
        elif hasattr(coll, "_repo"):
            rows = await coll._repo.find_many(
                filters={"state": SettlementState.PENDING.value}, limit=ALL_ROWS
            )
        elif hasattr(coll, "_data"):
            for tenant_bucket in coll._data.values():
                rows.extend(
                    r for r in tenant_bucket.values()
                    if (getattr(r, "state", None) == SettlementState.PENDING
                        or (isinstance(r, dict) and r.get("state") == SettlementState.PENDING.value))
                )
        seen: list[str] = []
        for r in rows:
            tid = r.get("tenant_id") if isinstance(r, dict) else getattr(r, "tenant_id", None)
            if tid and tid not in seen:
                seen.append(tid)
        return seen

    # ── Entitlements / Grants / Fulfillments ─────────────────────────

    async def put_entitlement(self, e: Entitlement) -> Entitlement:
        return await self.entitlements.put(e.tenant_id, e)

    async def get_entitlement(self, tenant_id: str, entitlement_id: str) -> Optional[Entitlement]:
        return await self.entitlements.get(tenant_id, entitlement_id)

    async def list_entitlements(
        self,
        tenant_id: str,
        holder_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        status: Optional[EntitlementStatus] = None,
    ) -> list[Entitlement]:
        return await self.entitlements.list(
            tenant_id, holder_id=holder_id, resource_id=resource_id, status=status
        )

    async def find_active_entitlement(
        self, tenant_id: str, holder_id: str, resource_id: str
    ) -> Optional[Entitlement]:
        for e in await self.list_entitlements(
            tenant_id, holder_id=holder_id, resource_id=resource_id, status=EntitlementStatus.ACTIVE
        ):
            return e
        return None

    async def put_grant(self, g: AccessGrant) -> AccessGrant:
        return await self.grants.put(g.tenant_id, g)

    async def list_grants(self, tenant_id: str) -> list[AccessGrant]:
        return await self.grants.list(tenant_id)

    async def put_fulfillment(self, f: Fulfillment) -> Fulfillment:
        return await self.fulfillments.put(f.tenant_id, f)

    async def list_fulfillments(self, tenant_id: str) -> list[Fulfillment]:
        return await self.fulfillments.list(tenant_id)

    # ── Treasury ─────────────────────────────────────────────────────

    async def get_treasury(self, tenant_id: str) -> Optional[Treasury]:
        return await self.treasuries.get(tenant_id, tenant_id)

    async def put_treasury(self, t: Treasury) -> Treasury:
        return await self.treasuries.put(t.tenant_id, t)

    # ── Budget policies ──────────────────────────────────────────────

    async def put_budget_policy(self, policy: "BudgetPolicy") -> "BudgetPolicy":
        return await self.budget_policies.put(policy.tenant_id, policy)

    async def get_budget_policy(self, tenant_id: str, subject_id: str) -> "Optional[BudgetPolicy]":
        all_policies = await self.budget_policies.list(tenant_id, active=True)
        return next((p for p in all_policies if p.subject_id == subject_id), None)

    async def list_budget_policies(self, tenant_id: str) -> "list[BudgetPolicy]":
        return await self.budget_policies.list(tenant_id, active=True)


# ── Module-level singleton ────────────────────────────────────────────────────

_commerce_store: Optional[CommerceStore] = None


def get_commerce_store() -> CommerceStore:
    global _commerce_store
    if _commerce_store is None:
        _commerce_store = CommerceStore()
    return _commerce_store


def reset_commerce_store() -> None:
    """Reset the store — for tests only."""
    global _commerce_store
    from repositories.repos import reset_in_memory_stores
    reset_in_memory_stores()
    _commerce_store = CommerceStore()
