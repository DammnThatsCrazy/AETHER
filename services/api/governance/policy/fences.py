"""Data-boundary fences: what a viewer may see and touch, per tenant.

Every signal in ``packages/shared/contracts/signal-use-matrix.json`` sits behind a
fence derived from its existing flags (the *floor*):

  vault         hidden from product views; nothing may touch it
  electric      visible to the tenant; no linking, graph join, or training
  wrought_iron  visible; narrow governed linking / graph use; never training
  picket        visible and usable inside the tenant, including training

A tenant may **raise** the fence of a data category, for all its surfaces or for
one ``tenant_surface_id``. It may never lower one below the floor: an override
looser than the floor is rejected when set, and is ignored if ever read. The
effective fence is the strictest of floor, category override, and surface
override. A use is permitted only when BOTH the signal's own matrix flag and the
effective fence allow it, so raising a fence can only take permissions away.

Override lookups fail closed: if the store cannot be read, the use is denied
with ``fence_unavailable``. Model and contract:
``config/governance_domains.yaml`` (``data_boundaries``) and
``docs/architecture/blueprints/universal-governance-assurance/data-boundaries.md``.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Iterable, Optional

from governance.policy import signal_use_matrix as matrix
from governance.security.repositories import _ScopedRepo
from governance.security.contracts import now_iso
from shared.common.all_rows import ALL_ROWS

FENCE_RANK: dict[str, int] = {"picket": 10, "wrought_iron": 20, "electric": 30, "vault": 40}

USES = (
    "view", "identity_link", "graph_projection", "model_training",
    "model_inference", "feature_generation",
)

# Uses each fence can ever allow. Where the matrix has a flag for the use, it
# must allow the use too. ``model_inference`` (a model computing a prediction
# from the category's data) and ``feature_generation`` (deriving features,
# memories, context cards or embeddings from it) are "touching" the data: an
# electric fence, which lets the tenant see but not touch, forbids them;
# wrought iron lets them through because the result is derived, not the raw
# data.
FENCE_PERMITS: dict[str, frozenset[str]] = {
    "vault": frozenset(),
    "electric": frozenset({"view"}),
    "wrought_iron": frozenset({
        "view", "identity_link", "graph_projection", "model_inference", "feature_generation",
    }),
    "picket": frozenset(USES),
}

_USE_FLAG = {
    "view": "allow_profile360",
    "identity_link": "allow_identity_linking",
    "graph_projection": "allow_graph_projection",
    "model_training": "allow_model_training",
}

def _flag_allows(row: dict, use: str) -> bool:
    """The matrix flag for ``use``; a use the matrix has no flag for is left to the fence."""
    flag = _USE_FLAG.get(use)
    return True if flag is None else bool(row.get(flag, False))


# Policy actions that are themselves a fenced use.
ACTION_USES: dict[str, str] = {
    "render_profile360": "view",
    "link_identity": "identity_link",
    "project_graph": "graph_projection",
    "train_model": "model_training",
}


# Identity signal types the resolver emits that the matrix names differently.
SIGNAL_TYPE_ALIASES: dict[str, str] = {
    "email_ownership_verified": "email_hash",
    "commerce_customer_id": "commerce",
}

#: Seconds a tenant's raises are cached in-process. Writes through this resolver
#: invalidate at once; another process sees a raise within this window.
OVERRIDE_CACHE_TTL_SECONDS = 5.0


class FenceError(ValueError):
    """An override request that would lower or misname a fence."""


def floor_fence(signal: dict) -> str:
    """The fence a signal-use row's own flags put it behind."""
    if not signal.get("allow_profile360", False):
        return "vault"
    if signal.get("allow_model_training", False):
        return "picket"
    if signal.get("allow_identity_linking", False) or signal.get("allow_graph_projection", False):
        return "wrought_iron"
    return "electric"


def stricter(*fences: Optional[str]) -> str:
    known = [f for f in fences if f in FENCE_RANK]
    return max(known, key=FENCE_RANK.__getitem__) if known else "vault"


def signal_row(signal_type: str) -> Optional[dict]:
    return matrix._index().get(SIGNAL_TYPE_ALIASES.get(signal_type, signal_type))


def signal_category(signal_type: str) -> Optional[str]:
    return (signal_row(signal_type) or {}).get("data_category")


def category_signals(data_category: str) -> list[dict]:
    return [s for s in matrix._index().values() if s.get("data_category") == data_category]


def category_floor(data_category: str) -> Optional[str]:
    """Strictest floor among a category's signals, or None for an unknown category."""
    rows = category_signals(data_category)
    return stricter(*(floor_fence(r) for r in rows)) if rows else None


def purpose_category(purpose: Optional[str]) -> Optional[str]:
    """The single data category a purpose governs, or None when it spans several.

    Purpose-only decisions are fenced only when the purpose names exactly one
    category (credit -> credit, location -> precise_location, ...). A broad
    purpose such as ``analytics`` covers many categories, so it is never mapped:
    raising one of them must not take down every analytics decision.
    """
    if not purpose:
        return None
    cats = {s.get("data_category") for s in matrix._index().values()
            if purpose in (s.get("required_purposes") or [])}
    return cats.pop() if len(cats) == 1 else None


class TenantFenceOverrideRepository(_ScopedRepo):
    """Tenant-raised fences (table: governance_tenant_fence_overrides)."""

    def __init__(self) -> None:
        super().__init__("governance_tenant_fence_overrides")


@dataclass(frozen=True)
class FenceDecision:
    allowed: bool
    fence: str
    floor: str
    use: str
    reason: Optional[str] = None


def _override_id(tenant_id: str, data_category: str, tenant_surface_id: Optional[str]) -> str:
    return f"tfo:{tenant_id}:{data_category}:{tenant_surface_id or '*'}"


class FenceResolver:
    def __init__(self, repo: Optional[TenantFenceOverrideRepository] = None) -> None:
        self._repo = repo or TenantFenceOverrideRepository()
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def clear_cache(self, tenant_id: Optional[str] = None) -> None:
        if tenant_id is None:
            self._cache.clear()
        else:
            self._cache.pop(tenant_id, None)

    # -- overrides ---------------------------------------------------------
    async def list_overrides(self, tenant_id: str) -> list[dict]:
        return await self._repo.list_for_tenant(tenant_id, limit=ALL_ROWS)

    async def _raises(self, tenant_id: str) -> list[dict]:
        """The tenant's raises, read once per TTL. Raises if unreadable."""
        hit = self._cache.get(tenant_id)
        now = time.monotonic()
        if hit and hit[0] > now:
            return hit[1]
        rows = await self.list_overrides(tenant_id)
        self._cache[tenant_id] = (now + OVERRIDE_CACHE_TTL_SECONDS, rows)
        return rows

    async def set_override(
        self,
        *,
        tenant_id: str,
        data_category: str,
        fence: str,
        actor_id: str,
        tenant_surface_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        if not tenant_id:
            raise FenceError("tenant_id is required")
        if fence not in FENCE_RANK:
            raise FenceError(f"unknown fence {fence!r}; expected one of {sorted(FENCE_RANK)}")
        floor = category_floor(data_category)
        if floor is None:
            raise FenceError(f"unknown data category {data_category!r}")
        if FENCE_RANK[fence] < FENCE_RANK[floor]:
            raise FenceError(
                f"{data_category} cannot be lowered to {fence}: its floor is {floor}"
            )
        record = {
            "tenant_id": tenant_id,
            "data_category": data_category,
            "tenant_surface_id": tenant_surface_id,
            "fence": fence,
            "floor": floor,
            "set_by": actor_id,
            "reason": reason,
            "set_at": now_iso(),
        }
        # Publish the raise, then advance the revocation epoch (PC-05). In that
        # order, work that reads the new epoch can only see the new fence:
        # export jobs re-read the fences after noting their epoch (see
        # ``ingestion.export.service``), and anything that noted the old epoch
        # is refused once the epoch moves. If the advance fails, the raise is
        # undone and the error raised, so nothing built before it slips through.
        from governance.policy.revocation_epoch import revocation_epochs

        override_id = _override_id(tenant_id, data_category, tenant_surface_id)
        previous = await self._repo.find_by_id(override_id)
        saved = await self._repo.insert(override_id, record)
        self.clear_cache(tenant_id)
        try:
            await revocation_epochs.advance(tenant_id, reason="fence_raised", actor_id=actor_id)
        except Exception:
            if previous is not None:
                await self._repo.insert(override_id, previous)
            else:
                await self._repo.delete_for_tenant_where(tenant_id, "id", [override_id])
            self.clear_cache(tenant_id)
            raise
        return saved

    async def clear_override(
        self, *, tenant_id: str, data_category: str, tenant_surface_id: Optional[str] = None,
    ) -> bool:
        """Remove a tenant raise. The category returns to its floor, never below."""
        if not tenant_id:
            raise FenceError("tenant_id is required")
        deleted = await self._repo.delete_for_tenant_where(
            tenant_id, "id", [_override_id(tenant_id, data_category, tenant_surface_id)]
        )
        self.clear_cache(tenant_id)
        return deleted > 0

    # -- resolution --------------------------------------------------------
    async def effective_fence(
        self, tenant_id: Optional[str], data_category: str,
        tenant_surface_id: Optional[str] = None,
    ) -> tuple[str, str]:
        """(effective fence, floor) for a category. Raises if overrides are unreadable."""
        floor = category_floor(data_category) or "vault"
        if not tenant_id:
            return floor, floor
        rows = await self._raises(tenant_id)
        raised = [
            r.get("fence") for r in rows
            if r.get("data_category") == data_category
            and r.get("tenant_surface_id") in (None, tenant_surface_id)
        ]
        return stricter(floor, *raised), floor

    async def check(
        self,
        *,
        tenant_id: Optional[str],
        use: str,
        signal_type: Optional[str] = None,
        data_category: Optional[str] = None,
        tenant_surface_id: Optional[str] = None,
    ) -> Optional[FenceDecision]:
        """Decide one use. None when nothing identifies a fenced category."""
        if use not in USES:
            raise FenceError(f"unknown use {use!r}; expected one of {USES}")
        row = signal_row(signal_type) if signal_type else None
        category = (row or {}).get("data_category") or data_category
        if not category or category_floor(category) is None:
            return None
        try:
            fence, floor = await self.effective_fence(tenant_id, category, tenant_surface_id)
        except Exception:  # noqa: BLE001 - an unreadable override store fails closed
            return FenceDecision(False, "vault", category_floor(category) or "vault", use,
                                 "fence_unavailable")
        flag_ok = True
        if row is not None:
            flag_ok = _flag_allows(row, use)
        else:
            # Category-level check: the use must be allowed for every signal in it.
            flag_ok = all(_flag_allows(r, use) for r in category_signals(category))
        if not flag_ok:
            return FenceDecision(False, fence, floor, use, f"signal_use_denied:{use}")
        if use not in FENCE_PERMITS[fence]:
            return FenceDecision(False, fence, floor, use, f"fence_blocked:{fence}:{use}")
        return FenceDecision(True, fence, floor, use)


    async def has_raises(self, tenant_id: Optional[str]) -> bool:
        """True when the tenant has raised any fence. Raises if unreadable."""
        if not tenant_id:
            return False
        return bool(await self._raises(tenant_id))

    async def raised_block(
        self,
        *,
        tenant_id: Optional[str],
        use: str,
        data_category: Optional[str],
        tenant_surface_id: Optional[str] = None,
    ) -> Optional[FenceDecision]:
        """A denial caused by a TENANT RAISE, or None.

        For runtime paths that keep their own floor rules (the identity
        resolver, the training gate, Profile360 reads): a category the tenant
        has not raised is left to that path. Once the tenant raises a category,
        the raised fence is enforced in full. Fails closed when the tenant's
        raises cannot be read.
        """
        if use not in USES:
            raise FenceError(f"unknown use {use!r}; expected one of {USES}")
        if not tenant_id or not data_category or category_floor(data_category) is None:
            return None
        try:
            fence, floor = await self.effective_fence(tenant_id, data_category, tenant_surface_id)
        except Exception:  # noqa: BLE001 - an unreadable override store fails closed
            floor = category_floor(data_category) or "vault"
            return FenceDecision(False, "vault", floor, use, "fence_unavailable")
        if FENCE_RANK[fence] > FENCE_RANK[floor] and use not in FENCE_PERMITS[fence]:
            return FenceDecision(False, fence, floor, use, f"fence_blocked:{fence}:{use}")
        return None

    async def raised_blocks(
        self,
        *,
        tenant_id: Optional[str],
        use: str,
        data_categories: Iterable[str],
        tenant_surface_id: Optional[str] = None,
    ) -> dict[str, FenceDecision]:
        """``raised_block`` for several categories; only the denied ones are returned."""
        out: dict[str, FenceDecision] = {}
        for cat in sorted({c for c in data_categories if c}):
            verdict = await self.raised_block(
                tenant_id=tenant_id, use=use, data_category=cat,
                tenant_surface_id=tenant_surface_id,
            )
            if verdict is not None:
                out[cat] = verdict
        return out


fence_resolver = FenceResolver()
