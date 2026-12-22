"""Governed reads behind the shared agent timeline (see ``timeline.py``)."""

from __future__ import annotations

from typing import Any, Optional

from actions.agent_attribution.timeline import TASK_OBSERVATION_PREFIX, wallet_ref

BINDING_SCAN_LIMIT = 50
# ``DelegationRepository.history_for`` returns one page of this size. A full page
# may hide more grants, so who owns the agent's tasks is unknown.
GRANT_HISTORY_PAGE = 200
WALLET_METHOD = "wallet_proof"
# Anonymous ids recorded on a person's source identities that are checked as
# wallet-proof subjects. Beyond this, wallet control is unknown; it never guesses.
ANONYMOUS_SUBJECT_SCAN_LIMIT = 50
WALLET_EVIDENCE_TYPE = "wallet_ownership_verified"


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
        identity: Any = None,
        evidence: Any = None,
        grants: Any = None,
    ) -> None:
        self._lineage = lineage
        self._bindings = bindings
        self._tasks = tasks
        self._correlation = correlation
        self._links = links
        self._identity = identity
        self._evidence = evidence
        self._grants = grants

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

    def _identity_repo(self) -> Any:
        if self._identity is None:
            from identity.identity.repository import IdentityResolutionRepository

            self._identity = IdentityResolutionRepository()
        return self._identity

    def _evidence_repo(self) -> Any:
        if self._evidence is None:
            from identity.identity.verification_repository import VerificationEvidenceRepository

            self._evidence = VerificationEvidenceRepository()
        return self._evidence

    def _grant_repo(self) -> Any:
        if self._grants is None:
            from repositories.repos import DelegationRepository

            self._grants = DelegationRepository()
        return self._grants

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

    async def grants_for_agent(self, tenant_id: str, agent_refs: set[str]) -> Optional[list[dict[str, Any]]]:
        from actions.agent_lineage.service import with_grant_maker

        found: list[dict[str, Any]] = []
        try:
            for ref in sorted(agent_refs):
                rows = await self._grant_repo().history_for(ref, tenant_id)
                if len(rows) >= GRANT_HISTORY_PAGE:
                    return None
                found.extend(rows)
            return await with_grant_maker(tenant_id, found)
        except Exception:  # noqa: BLE001 - unreadable grants are unknown, not "no grants"
            return None

    async def chain_for_task(self, tenant_id: str, task_ref: str) -> Optional[dict[str, Any]]:
        try:
            return await self._correlation_service().chain_for_task(tenant_id, task_ref)
        except Exception:  # noqa: BLE001 - reported by the builder as an unavailable chain
            return None

    async def tasks_proving_record(self, tenant_id: str, observation_id: str) -> Optional[set[str]]:
        chain = await self._correlation_service().chain_for_observation(tenant_id, observation_id)
        if chain is None or chain.get("truncated"):
            return None
        return {str(n["observation_id"])[len(TASK_OBSERVATION_PREFIX):] for n in chain["observations"]
                if str(n["observation_id"]).startswith(TASK_OBSERVATION_PREFIX)}

    async def proven_wallets(self, tenant_id: str, principal_entity_id: str) -> Optional[set[str]]:
        """Wallets the person proved control of by signature.

        A proof is signed under the subject the SDK sent as ``anonymous_id``,
        which is the canonical id only when the app passes it. A proof under
        another subject counts only when that subject is an anonymous id that
        resolves exactly to this person: an active, deterministic
        ``anonymous_id`` alias (an SDK identify bound it to the person's user
        id) that no other entity holds, under the same identity namespace the
        proof was issued in. Probabilistic or ambiguous resolution is never
        control. Any read failure is unknown (``None``), never "no wallets".
        """
        try:
            anonymous = await self._anonymous_subjects(tenant_id, principal_entity_id)
            if anonymous is None:
                return None
            wallets = await self._verified_wallets(
                tenant_id, principal_entity_id,
                await self._link_service().list_links(
                    tenant_id, subject_id=principal_entity_id, active_only=True,
                ),
            )
            for subject, namespaces in sorted(anonymous.items()):
                links = await self._link_service().list_links(
                    tenant_id, subject_id=subject, active_only=True,
                )
                for link in links:
                    if not await self._verified_wallets(tenant_id, subject, [link]):
                        continue
                    if await self._proof_namespace(tenant_id, link.proof_evidence_id) in namespaces:
                        wallets.add(wallet_ref(link.account_ref))
        except Exception:  # noqa: BLE001 - unknown control is never shown as control
            return None
        return wallets

    async def _verified_wallets(self, tenant_id: str, subject_id: str, links: Any) -> set[str]:
        """Wallets whose link carries a live proof: the correlation binding's own rule.

        The evidence is re-checked on every read (still active, hashes to the
        address, bound to the link's subject), so a revoked or expired proof is
        never shown as control even while its link row stays active.
        """
        from actions.agent_correlation.bindings import verified_wallet_proof

        out: set[str] = set()
        for link in links:
            if getattr(link, "subject_id", None) != subject_id:
                continue
            if await verified_wallet_proof(self._evidence_repo(), tenant_id, link):
                out.add(wallet_ref(link.account_ref))
        return out

    async def _proof_namespace(self, tenant_id: str, evidence_id: str) -> Optional[str]:
        row = await self._evidence_repo().get_for_tenant(tenant_id, evidence_id)
        if not (
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("evidence_type") == WALLET_EVIDENCE_TYPE
            and row.get("status") == "active"
        ):
            return None
        return str(row.get("identity_namespace") or "").strip()

    async def _anonymous_subjects(
        self, tenant_id: str, principal_entity_id: str
    ) -> Optional[dict[str, set[str]]]:
        """Raw anonymous ids that resolve exactly to the person, with their namespaces.

        ``None`` when the person has more source identities than one scan
        reads: a proof under an unread anonymous id would be missed, so wallet
        control is unknown rather than silently incomplete.
        """
        from identity.identity.models import IdentitySignalType
        from identity.identity.resolver import _hash_signal

        repo = self._identity_repo()
        rows = await repo._source_identities.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": principal_entity_id},
            limit=ANONYMOUS_SUBJECT_SCAN_LIMIT + 1,
        )
        if len(rows or []) > ANONYMOUS_SUBJECT_SCAN_LIMIT:
            return None
        candidates: dict[str, set[str]] = {}
        for row in rows or []:
            if not (
                isinstance(row, dict)
                and row.get("tenant_id") == tenant_id
                and row.get("canonical_entity_id") == principal_entity_id
                and isinstance(row.get("anonymous_id"), str)
                and row["anonymous_id"].strip()
            ):
                continue
            anonymous_id = row["anonymous_id"].strip()
            if anonymous_id == principal_entity_id:
                continue
            namespace = row.get("source_namespace")
            scopes = candidates.setdefault(anonymous_id, set())
            if isinstance(namespace, str) and namespace.strip():
                scopes.add(namespace.strip())
            else:
                scopes.update({"", f"tenant:{tenant_id}"})
        verified: dict[str, set[str]] = {}
        for anonymous_id, scopes in candidates.items():
            for namespace in sorted(scopes):
                scoped = f"{namespace}:{anonymous_id}" if namespace else anonymous_id
                alias_hash = _hash_signal(IdentitySignalType.ANONYMOUS_ID, scoped, tenant_id)[0]
                if not alias_hash:
                    continue
                aliases = [
                    a for a in await repo.find_aliases_by_signal(
                        tenant_id, IdentitySignalType.ANONYMOUS_ID, alias_hash,
                    )
                    if isinstance(a, dict) and a.get("tenant_id", tenant_id) == tenant_id
                ]
                owners = {a.get("canonical_entity_id") for a in aliases}
                if owners == {principal_entity_id} and any(
                    str(a.get("confidence_tier") or "") == "deterministic" for a in aliases
                ):
                    verified.setdefault(anonymous_id, set()).add(namespace)
        return verified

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
