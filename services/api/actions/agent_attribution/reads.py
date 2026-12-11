"""Governed reads behind the shared agent timeline (see ``timeline.py``)."""

from __future__ import annotations

from typing import Any, Optional

from actions.agent_attribution.timeline import wallet_ref

BINDING_SCAN_LIMIT = 50
WALLET_METHOD = "wallet_proof"


class GovernedTimelineReads:
    """Production :class:`TimelineReads` over lineage, bindings, correlation and venue links.

    Each dependency is injectable for tests; defaults are the process services.
    Read failures surface as ``None`` (unknown) where the contract allows it,
    never as an empty answer that would read as "nothing happened".
    """

    def __init__(
        self,
        *,
        lineage: Any = None,
        bindings: Any = None,
        tasks: Any = None,
        correlation: Any = None,
        links: Any = None,
    ) -> None:
        self._lineage = lineage
        self._bindings = bindings
        self._tasks = tasks
        self._correlation = correlation
        self._links = links

    async def _lineage_repo(self) -> Any:
        if self._lineage is None:
            from actions.agent_lineage.service import get_service

            self._lineage = (await get_service()).repo
        return self._lineage

    def _binding_repo(self) -> Any:
        if self._bindings is None:
            from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

            self._bindings = AgentDeploymentIdentityBindingRepository()
        return self._bindings

    def _task_repo(self) -> Any:
        if self._tasks is None:
            from actions.agent_correlation.repository import CorrelationTaskRepository

            self._tasks = CorrelationTaskRepository()
        return self._tasks

    def _correlation_service(self) -> Any:
        if self._correlation is None:
            from actions.agent_correlation.routes import get_service

            self._correlation = get_service()
        return self._correlation

    def _link_service(self) -> Any:
        if self._links is None:
            from value.derivatives.account_links import VenueAccountLinkService

            self._links = VenueAccountLinkService()
        return self._links

    async def agents_for_principal(
        self, tenant_id: str, principal_entity_id: str, limit: int
    ) -> tuple[list[dict[str, Any]], bool]:
        repo = await self._lineage_repo()
        rows = await repo.list_rows(tenant_id, principal_entity_id, {}, None, limit + 1)
        return list(rows[:limit]), len(rows) > limit

    async def source_refs_for_agent(
        self, tenant_id: str, agent_entity_id: str
    ) -> Optional[set[tuple[str, str]]]:
        """``(namespace, ref)`` pairs bound by an active tenant-admin binding row."""
        try:
            rows = await self._binding_repo().find_many(
                filters={"tenant_id": tenant_id, "canonical_agent_entity_id": agent_entity_id,
                         "status": "active"},
                limit=BINDING_SCAN_LIMIT + 1,
            )
        except Exception:  # noqa: BLE001 - an unreadable binding store is unknown, not empty
            return None
        if len(rows or []) > BINDING_SCAN_LIMIT:
            return None
        return {
            (str(row["source_namespace"]).strip().lower(), str(row["source_agent_ref"]))
            for row in rows or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("canonical_agent_entity_id") == agent_entity_id
            and row.get("status") == "active"
            and row.get("binding_authority") == "tenant_admin_explicit"
            and isinstance(row.get("source_agent_ref"), str) and row["source_agent_ref"].strip()
            and isinstance(row.get("source_namespace"), str) and row["source_namespace"].strip()
        }

    async def tasks_for_agent_refs(
        self, tenant_id: str, agent_refs: set[str], limit: int
    ) -> tuple[list[dict[str, Any]], bool]:
        found: list[dict[str, Any]] = []
        truncated = False
        for ref in sorted(agent_refs):
            rows = await self._task_repo().find_many(
                filters={"tenant_id": tenant_id, "agent_ref": ref}, limit=limit + 1,
            )
            rows = [r for r in rows or [] if isinstance(r, dict) and r.get("tenant_id") == tenant_id]
            truncated |= len(rows) > limit
            found.extend(rows[:limit])
        if len(found) > limit:
            truncated = True
            found = sorted(found, key=lambda t: str(t.get("issued_at") or ""), reverse=True)[:limit]
        return found, truncated

    async def chain_for_task(self, tenant_id: str, task_ref: str) -> Optional[dict[str, Any]]:
        try:
            return await self._correlation_service().chain_for_task(tenant_id, task_ref)
        except Exception:  # noqa: BLE001 - reported by the builder as an unavailable chain
            return None

    async def proven_wallets(self, tenant_id: str, principal_entity_id: str) -> Optional[set[str]]:
        try:
            links = await self._link_service().list_links(
                tenant_id, subject_id=principal_entity_id, active_only=True,
            )
        except Exception:  # noqa: BLE001 - unknown control is never shown as control
            return None
        return {
            wallet_ref(link.account_ref) for link in links
            if getattr(link, "tenant_id", None) == tenant_id
            and getattr(link, "subject_id", None) == principal_entity_id
            and str(getattr(link.method, "value", link.method)) == WALLET_METHOD
            and link.proof_evidence_id
        }


__all__ = ["GovernedTimelineReads"]


async def read_attribution_timeline(
    tenant_id: str,
    *,
    principal_entity_id: Optional[str] = None,
    agent_entity_id: Optional[str] = None,
    reads: Any = None,
) -> dict[str, Any]:
    """Shared timeline content for the Profile 360 and Agent 360 sections.

    A failed read is ``unknown`` with its reason, never an empty timeline.
    """
    from actions.agent_attribution.timeline import build_agent_timeline, timeline_section_content

    try:
        timeline = await build_agent_timeline(
            tenant_id,
            reads if reads is not None else GovernedTimelineReads(),
            principal_entity_id=principal_entity_id,
            agent_entity_id=agent_entity_id,
        )
    except Exception as exc:  # noqa: BLE001 - this sub-read degrades alone
        return {"state": "unknown", "reason": f"agent timeline could not be read: {type(exc).__name__}"}
    return timeline_section_content(timeline)
