"""Seed, check and remove the agent city.

Events go through the real projector and fact writer, so every screen explains them
the way it explains anybody's. All five companies are checked before the first write:
a tenant, address or fact that this seed did not make stops it. Running it again
finishes a stopped run and adds nothing twice.
"""
from __future__ import annotations

import os
import uuid
from typing import Any

from actions.agent_lineage.fleet import LineageFleetStatusRepository, LineageInvestigationRepository
from actions.agent_lineage.repository import READ_MODEL_TABLES
from governance.consent.authority import ConsentReceiptRepository
from governance.demo_seed.agent_city import COMPANIES, DATA_ORIGIN, Company, city_events, city_grants, city_people
from governance.demo_seed.errors import SeedSafetyError
from governance.demo_seed.policy import assert_seed_allowed
from identity.population.registry import MembershipRepository, PopulationRepository
from ingestion.silver import writer as silver
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from ingestion.silver.projectors.base import ProjectionResult
from intelligence.agent_behavior.snapshot_store import BehaviorSnapshotRepository
from intelligence.agent_choice.case_files import CaseFileReleaseRepository, CaseFileRepository
from intelligence.agent_choice.people import PeopleRuleRepository
from intelligence.agent_choice.world_recipes import WorldRecipeRepository
from repositories.repos import APIKeyRepository, AdminRepository, DelegationRepository, UserRepository, _EventStore, get_pool
from shared.common.all_rows import ALL_ROWS
from shared.auth.password import hash_password, verify_password

CONFIRMATION = "RESET agent-city"
MIN_PASSWORD = 12
FACTS = "silver_agent_execution_facts"
#: Tables without a repository that holds rows by ID. The keys of ``job_events`` point to ``jobs``.
_WORKED_OUT = (*READ_MODEL_TABLES, "agent_lineage_principal_bindings", "agent_lineage_adjudications", "agent_lineage_fold_checkpoints",
               "job_events", "jobs", "job_schedules")
_NAMES = uuid.UUID("0f5b1c1e-3a53-4c55-9a86-5a1d7f1f6c10")
#: Enough to read this company's agents, and nothing that changes anything else.
_PERMISSIONS = ["read", "agent:manage"]


def visitor_id(key: str) -> str:
    return str(uuid.uuid5(_NAMES, f"visitor:{key}"))


def email_for(company: Company) -> str:
    """``.example`` is reserved, so no such address can receive mail."""
    return f"visitor@{company.key}.agent-city.example"


class AgentCitySeeder:
    def __init__(self, *, environment: str) -> None:
        self.environment = environment
        self.tenants, self.users, self.grants = AdminRepository(), UserRepository(), DelegationRepository()
        self.people = {"populations": PopulationRepository(), "memberships": MembershipRepository(),
                       "consents": ConsentReceiptRepository(), "events": _EventStore(), "rules": PeopleRuleRepository()}

    async def seed(self, password: str) -> dict[str, Any]:
        self._allowed()
        if len(password or "") < MIN_PASSWORD:
            raise SeedSafetyError(f"set AGENT_CITY_PASSWORD to at least {MIN_PASSWORD} characters")
        for company in COMPANIES:
            await self._refuse_what_is_not_ours(company)
        added = 0
        for company in COMPANIES:
            # The tenant comes first: its mark lets a stopped run be finished or removed.
            await self._tenant_and_visitor(company, password)
            await self._permissions(company)
            for store, row in await self._missing_people(company):
                await store.insert(row["id"], row)
            added += await self._facts(company)
        return {**await self.status(), "events_added": added}

    async def status(self) -> dict[str, Any]:
        self._allowed()
        rows = []
        for company in COMPANIES:
            stored = len(await self._stored(company, ours=True))
            visitor = await self.users.find_by_id(visitor_id(company.key))
            rows.append({
                "company": company.name, "tenant_id": company.tenant_id, "email": email_for(company), "events": stored,
                "complete": stored == len(city_events(company.key)) and visitor is not None
                            and not await self._missing_people(company)
                            and await self.tenants.find_by_id(company.tenant_id) is not None,
            })
        return {"data_origin": DATA_ORIGIN, "complete": all(row["complete"] for row in rows), "companies": rows}

    async def reset(self, confirmation: str) -> dict[str, Any]:
        self._allowed()
        if confirmation != CONFIRMATION:
            raise SeedSafetyError(f"reset needs exactly {CONFIRMATION!r}")
        for company in COMPANIES:
            await self._refuse_what_is_not_ours(company, addresses=False)
        removed = 0
        for company in COMPANIES:
            from tenancy.auth.sessions import session_service

            await session_service.revoke_all_for_tenant(company.tenant_id)
            removed += await self._remove_facts(company)
            for kind, people in city_people(company.key).items():
                for row in people:
                    stored = await self.people[kind].find_by_id(row["id"])
                    if stored is not None and stored.get("tenant_id") == company.tenant_id:
                        await self.people[kind].delete(row["id"])
            for grant in city_grants(company.key):
                await self.grants.delete(grant["delegation_id"])
            await self._remove_what_was_made_of_it(company)
            await self.users.delete(visitor_id(company.key))
            # Last, so that a stopped reset can be run again.
            await self.tenants.delete(company.tenant_id)
        return {"events_removed": removed}

    # --- checks ---

    def _allowed(self) -> None:
        for company in COMPANIES:
            assert_seed_allowed(environment=self.environment, tenant_id=company.tenant_id)
        if not os.getenv("DATABASE_URL", "").strip() and os.getenv("AETHER_ALLOW_INMEMORY_SEED") != "1":
            raise SeedSafetyError("set DATABASE_URL: without it the city would exist only inside this command")

    async def _refuse_what_is_not_ours(self, company: Company, *, addresses: bool = True) -> None:
        tenant = await self.tenants.find_by_id(company.tenant_id)
        if tenant is not None and tenant.get("data_origin") != DATA_ORIGIN:
            raise SeedSafetyError(f"tenant {company.tenant_id!r} exists and this seed did not make it")
        user = await self.users.find_by_email(email_for(company)) if addresses else None
        if user is not None and user.get("user_id") != visitor_id(company.key):
            raise SeedSafetyError(f"{email_for(company)!r} belongs to a user that this seed did not make")
        if await self._stored(company, ours=False):
            raise SeedSafetyError(f"tenant {company.tenant_id!r} holds agent facts that this seed did not make")

    # --- writes ---

    async def _tenant_and_visitor(self, company: Company, password: str) -> None:
        if await self.tenants.find_by_id(company.tenant_id) is None:
            await self.tenants.insert(company.tenant_id, {
                "tenant_id": company.tenant_id, "name": f"{company.name} (synthetic)", "contact_email": email_for(company),
                "plan": "alpha", "plan_tier": "alpha", "status": "active", "auth_method": "password", "settings": {},
                "data_origin": DATA_ORIGIN,
            })
        user_id = visitor_id(company.key)
        found = await self.users.find_by_id(user_id)
        if found is None:
            await self.users.insert(user_id, {
                "user_id": user_id, "tenant_id": company.tenant_id, "email": email_for(company),
                "name": f"{company.name} visitor", "password_hash": hash_password(password), "status": "active",
                "email_verified": True, "auth_method": "password", "role": "viewer", "permissions": list(_PERMISSIONS),
                "membership_status": "active", "data_origin": DATA_ORIGIN,
            })
        elif not verify_password(password, found.get("password_hash", "")):
            await self.users.update(user_id, {**found, "password_hash": hash_password(password)})

    async def _permissions(self, company: Company) -> None:
        for grant in city_grants(company.key):
            found = await self.grants.find_by_id(grant["delegation_id"])
            if found is None:
                await self.grants.grant(**{name: grant[name] for name in (
                    "delegation_id", "tenant_id", "grantor_entity_id", "grantee_entity_id", "scope", "starts_at", "ends_at", "metadata",
                    "asserted_by_entity_id")})
            if grant["revoked_at"] and (found is None or found.get("revoked_at") != grant["revoked_at"]):
                # ``revoke`` stamps the current time. This one ended at a fixed moment in the city's week.
                await self.grants.update(grant["delegation_id"], {
                    "revoked_at": grant["revoked_at"], "revoked_by_entity_id": grant["revoked_by_entity_id"]})

    async def _missing_people(self, company: Company) -> list[tuple[Any, dict[str, Any]]]:
        """What is not stored yet. A row that is there stays as it is, also when somebody changed it."""
        return [(self.people[kind], row) for kind, people in city_people(company.key).items() for row in people
                if await self.people[kind].find_by_id(row["id"]) is None]

    async def _facts(self, company: Company) -> int:
        have = await self._stored(company, ours=True)
        missing = [event for event in city_events(company.key) if event["messageId"] not in have]
        if not missing:
            return 0
        projector = AgentExecutionProjector()
        rows = [row for event in missing for row in projector.project(event).rows]
        await silver.SilverFactWriter().persist([ProjectionResult(FACTS, rows)])
        # The writer logs a failed write and carries on, so only what is stored counts.
        lost = {event["messageId"] for event in missing} - await self._stored(company, ours=True)
        if lost:
            raise SeedSafetyError(f"{len(lost)} of {len(missing)} events for {company.tenant_id!r} were not stored; run the seed again")
        return len(missing)

    async def _stored(self, company: Company, *, ours: bool) -> set[str]:
        """Event ids of this company's facts that the seed made, or those that it did not."""
        pool = await get_pool()
        if pool is None:
            return {row["source_event_id"] for row in silver._local_tables.get(FACTS, {}).values()
                    if row.get("tenant_id") == company.tenant_id
                    and ((row.get("payload") or {}).get("dataOrigin") == DATA_ORIGIN) is ours}
        rows = await pool.fetch(
            f"SELECT source_event_id FROM {FACTS} WHERE tenant_id = $1 "
            f"AND (payload->>'dataOrigin' IS NOT DISTINCT FROM $2) = $3", company.tenant_id, DATA_ORIGIN, ours)
        return {str(row["source_event_id"]) for row in rows}

    async def _remove_what_was_made_of_it(self, company: Company) -> None:
        """What visitors and background jobs stored in this company: keys, sealed files, what-ifs and worked-out lineage."""
        for repo in (APIKeyRepository(), CaseFileReleaseRepository(), CaseFileRepository(), WorldRecipeRepository(),
                     BehaviorSnapshotRepository(), LineageFleetStatusRepository(), LineageInvestigationRepository()):
            for row in await repo.find_many(filters={"tenant_id": company.tenant_id}, limit=ALL_ROWS):
                await repo.delete(row["id"])
        pool = await get_pool()
        for table in _WORKED_OUT if pool is not None else ():
            if await pool.fetchval("SELECT to_regclass($1)", table) is not None:
                await pool.execute(f"DELETE FROM {table} WHERE tenant_id = $1", company.tenant_id)

    async def _remove_facts(self, company: Company) -> int:
        pool = await get_pool()
        if pool is None:
            table = silver._local_tables.get(FACTS, {})
            doomed = [key for key, row in table.items() if row.get("tenant_id") == company.tenant_id
                      and (row.get("payload") or {}).get("dataOrigin") == DATA_ORIGIN]
            for key in doomed:
                del table[key]
            return len(doomed)
        rows = await pool.fetch(
            f"DELETE FROM {FACTS} WHERE tenant_id = $1 AND payload->>'dataOrigin' = $2 RETURNING 1",
            company.tenant_id, DATA_ORIGIN)
        return len(rows)
