"""Per-viewer views of fenced data (PC-07).

A fence (``fences.py``) decides what the tenant as a whole may see and touch.
A viewer rule narrows that further, inside the tenant, per data category: only
viewers holding ``full_permission`` see the category in full, and everyone
else sees one of

  redacted   the same items with every value masked, so a viewer learns how
             many records there are and when they were computed, not what
             they say
  existence  only whether the category holds anything for this subject
  none       nothing; the section is withheld

Tenant admins always see the category in full (an admin holds every
permission). With no rule for a category, every viewer sees it in full, as
before. A rule can only take visibility away from a viewer; it never shows
anything a fence withholds, because the fence is checked first.

Rules apply to reads made for a viewer: an HTTP request with an authenticated
tenant. Background work (jobs, workers, exports) has no viewer and is governed
by fences, consent and export governance, not by these rules. If the rules
cannot be read, a viewer's read of a ruled section fails closed to ``none``.

Enforced today on the Profile360 sections that fences already gate
(``identity/profile/intelligence.py``). Managed with
``PUT/DELETE /v1/policy/viewer-rules/{data_category}`` (``consent:manage``).
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

from governance.policy.fences import category_floor
from governance.security.contracts import now_iso
from governance.security.repositories import _ScopedRepo
from shared.common.all_rows import ALL_ROWS

VIEWS = ("full", "redacted", "existence", "none")
RESTRICTED_VIEWS = VIEWS[1:]
_PERMISSION_SHAPE = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
# Values kept as they are in a redacted item: they say when and what kind,
# never what the record holds.
_KEEP = frozenset({"entity_id", "tenant_id", "kind", "window", "computed_at", "materialized_at"})
_MASK = "[redacted]"
RULE_CACHE_TTL_SECONDS = 30.0


class ViewerRuleError(ValueError):
    """An invalid viewer rule."""


class TenantViewerRuleRepository(_ScopedRepo):
    """Per-category viewer rules (table: governance_tenant_viewer_rules)."""

    def __init__(self) -> None:
        super().__init__("governance_tenant_viewer_rules")


def _rule_id(tenant_id: str, data_category: str) -> str:
    return f"tvr:{tenant_id}:{data_category}"


class ViewerRules:
    def __init__(self, repo: Optional[TenantViewerRuleRepository] = None) -> None:
        self._repo = repo or TenantViewerRuleRepository()
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def clear_cache(self, tenant_id: Optional[str] = None) -> None:
        if tenant_id is None:
            self._cache.clear()
        else:
            self._cache.pop(tenant_id, None)

    async def list_rules(self, tenant_id: str) -> list[dict]:
        return await self._repo.list_for_tenant(tenant_id, limit=ALL_ROWS)

    async def _rules(self, tenant_id: str) -> list[dict]:
        hit = self._cache.get(tenant_id)
        now = time.monotonic()
        if hit and hit[0] > now:
            return hit[1]
        rows = await self.list_rules(tenant_id)
        self._cache[tenant_id] = (now + RULE_CACHE_TTL_SECONDS, rows)
        return rows

    async def set_rule(self, *, tenant_id: str, data_category: str, full_permission: str,
                       others_see: str, actor_id: str, reason: Optional[str] = None) -> dict:
        if not tenant_id:
            raise ViewerRuleError("tenant_id is required")
        if category_floor(data_category) is None:
            raise ViewerRuleError(f"unknown data category {data_category!r}")
        if others_see not in RESTRICTED_VIEWS:
            raise ViewerRuleError(f"others_see must be one of {list(RESTRICTED_VIEWS)}")
        if not _PERMISSION_SHAPE.match(full_permission or ""):
            raise ViewerRuleError("full_permission must be a permission name such as 'finance:read'")
        record = {
            "tenant_id": tenant_id, "data_category": data_category,
            "full_permission": full_permission, "others_see": others_see,
            "set_by": actor_id, "reason": reason, "set_at": now_iso(),
        }
        saved = await self._repo.insert(_rule_id(tenant_id, data_category), record)
        self.clear_cache(tenant_id)
        return saved

    async def clear_rule(self, *, tenant_id: str, data_category: str) -> bool:
        if not tenant_id:
            raise ViewerRuleError("tenant_id is required")
        deleted = await self._repo.delete_for_tenant_where(
            tenant_id, "id", [_rule_id(tenant_id, data_category)])
        self.clear_cache(tenant_id)
        return deleted > 0

    async def view_for(self, tenant_id: str, data_category: str, viewer: Any) -> str:
        """The view ``viewer`` (a TenantContext, or None for background work) gets."""
        if viewer is None or not tenant_id:
            return "full"
        try:
            rules = await self._rules(tenant_id)
        except Exception:  # noqa: BLE001 - unreadable rules fail closed for a viewer
            return "none"
        rule = next((r for r in rules if r.get("data_category") == data_category), None)
        if rule is None:
            return "full"
        if viewer.has_permission(rule.get("full_permission") or ""):
            return "full"
        view = rule.get("others_see")
        return view if view in RESTRICTED_VIEWS else "none"


def current_viewer(tenant_id: str) -> Any:
    """The authenticated tenant context of the request being served, if it is this tenant's."""
    from governance.security.request_context import current_request

    request = current_request()
    tenant = getattr(getattr(request, "state", None), "tenant", None) if request is not None else None
    if tenant is None or getattr(tenant, "tenant_id", None) != tenant_id:
        return None
    return tenant


def _mask(value: Any, key: Optional[str] = None, *, depth: int = 0) -> Any:
    """Mask an item's values. Only the item's own fields keep their names.

    Below the item, a map's keys can be the data itself (protocol names,
    places), so a nested map or list is masked whole.
    """
    if key in _KEEP:
        return value
    if isinstance(value, dict) and depth == 0:
        return {k: _mask(v, k, depth=1) for k, v in value.items()}
    if isinstance(value, (dict, list)) and not value:
        return value
    return None if value is None else _MASK


async def withheld(tenant_id: str, data_category: str, viewer: Any) -> Optional[dict]:
    """Why a read path without a redacted form must withhold the category, or None.

    For endpoints outside the fenced Profile360 sections that return the same
    data: a raised fence withholds it, and so does any viewer rule that does
    not give this viewer the full view (they have no redacted shape).
    """
    from governance.policy.fences import fence_resolver

    verdict = await fence_resolver.raised_block(tenant_id=tenant_id, use="view", data_category=data_category)
    if verdict is not None:
        return {"withheld": True, "denied_reason": verdict.reason, "fence": verdict.fence,
                "data_category": data_category}
    view = await viewer_rules.view_for(tenant_id, data_category, viewer)
    if view != "full":
        return {"withheld": True, "denied_reason": "viewer_not_permitted", "view": view,
                "data_category": data_category}
    return None


def mask_items(items: list) -> list:
    """Items as the redacted view shows them."""
    return [_mask(item) for item in items]


def apply_view(envelope: dict, view: str, data_category: str) -> dict:
    """The section envelope as ``view`` shows it."""
    if view == "full":
        return envelope
    items = envelope.get("items") or []
    shown = dict(envelope)
    marker = {"view": view, "data_category": data_category}
    if view == "redacted":
        shown["items"] = mask_items(items)
        shown["summary"] = {**marker, "count": len(items)}
    elif view == "existence":
        shown["items"] = []
        shown["summary"] = {**marker, "present": bool(items)}
    else:
        shown["items"] = []
        shown["summary"] = {**marker, "withheld": True, "denied_reason": "viewer_not_permitted"}
    if "pagination" in shown:
        # Only a redacted view may reveal how many records there are.
        more = shown["pagination"].get("has_more") if view == "redacted" else False
        shown["pagination"] = {**shown["pagination"], "count": len(shown["items"]), "has_more": more}
    return shown


viewer_rules = ViewerRules()
