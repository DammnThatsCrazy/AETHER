"""Correlation service: register tasks, ingest vendor records, explain chains."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional

from actions.agent_correlation.bindings import BindingResolver, ResolvedBindings
from actions.agent_correlation.engine import CorrelationEngine
from actions.agent_correlation.keys import CorrelationKeyring
from actions.agent_correlation.mappers import AccountBinding, MapperContext, MappingError, map_record
from actions.agent_correlation.repository import (
    _digest,
    CorrelationKeyIndexRepository,
    CorrelationObservationRepository,
    CorrelationTaskRepository,
    CorrelationVerdictRepository,
)
from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS
from shared.agents.pause import refuse_when_paused
from shared.integration_contracts.correlation import CorrelationObservation
from shared.integration_contracts.correlation_token import issue_correlation_token, verify_correlation_token
from shared.integration_contracts.handoff_token import accept_handoff_token, issue_handoff_token, receiving_task_ref
from shared.integration_contracts.source_roles import SOURCE_ROLES

MAX_CHAIN_NODES = 100
MAX_CHAIN_DEPTH = 6
MAX_DELEGATION_ID_LENGTH = 256
_REALMS = ("live", "test")

# Where an agent can carry its token so the downstream record joins exactly.
STAMPING_GUIDANCE: Mapping[str, str] = {
    "stripe": "metadata.aether_correlation on the PaymentIntent, Charge, or Refund",
    "shopify": "the order note or a note attribute, or a product tag",
    "ramp": "the transaction memo, or the limit display name",
    "cloudflare": "AI Gateway request metadata",
    "github": "the pull request or issue body",
    "any": "any free-text or metadata field the system stores and returns",
}

_ROLE_GAP_MESSAGES: Mapping[str, str] = {
    "agent_runtime": "no agent runtime record is linked: who asked and which agent acted is unknown",
    "tool_bridge": "no tool call is linked: how the agent reached the system is unknown",
    "system_of_record": "no system-of-record effect is linked: what changed in the business system is unknown",
    "authority_issuer": "no authority record is linked: what the agent was allowed to do is unknown",
    "network_observer": "no network observation is linked: the traffic is uncorroborated",
}


class CorrelationUnavailable(RuntimeError):
    """Token issuance needs configured keys."""


class AccountBindingRepository(BaseRepository):
    """Tenant-declared provider accounts used to scope agent-side object refs."""

    def __init__(self) -> None:
        super().__init__("agent_correlation_account_bindings")

    async def put(self, tenant_id: str, family: str, account_key: str, realm: str) -> dict[str, Any]:
        return await self.insert("acb_" + _digest(tenant_id, family), {
            "tenant_id": tenant_id, "provider_family": family,
            "source_account_key": account_key, "source_account_realm": realm,
        })

    async def all_for(self, tenant_id: str) -> dict[str, AccountBinding]:
        rows = await self.find_many({"tenant_id": tenant_id}, limit=ALL_ROWS)
        return {
            r["provider_family"]: AccountBinding(r["source_account_key"], r["source_account_realm"])
            for r in rows
            if r.get("tenant_id") == tenant_id
        }


class CorrelationService:
    def __init__(
        self,
        *,
        keyring: Optional[CorrelationKeyring],
        time_window: timedelta = timedelta(minutes=5),
        engine: Optional[CorrelationEngine] = None,
        tasks: Optional[CorrelationTaskRepository] = None,
        observations: Optional[CorrelationObservationRepository] = None,
        keys: Optional[CorrelationKeyIndexRepository] = None,
        verdicts: Optional[CorrelationVerdictRepository] = None,
        bindings: Optional[AccountBindingRepository] = None,
        resolver: Optional[BindingResolver] = None,
    ) -> None:
        self.keyring = keyring
        #: Where the next repair pass goes on, per queue (:mod:`actions.agent_correlation.repair`).
        self.repair_positions: dict[str, tuple[str, str]] = {}
        self.observations = observations or CorrelationObservationRepository()
        self.keys = keys or CorrelationKeyIndexRepository()
        self.verdicts = verdicts or CorrelationVerdictRepository()
        self.tasks = tasks or CorrelationTaskRepository()
        self.bindings = bindings or AccountBindingRepository()
        self.resolver = resolver or BindingResolver(declared=self.bindings)
        self.engine = engine or CorrelationEngine(
            token_verifier=keyring.verifier() if keyring else None,
            time_window=time_window,
            observations=self.observations,
            keys=self.keys,
            verdicts=self.verdicts,
        )

    # ── tasks ────────────────────────────────────────────────────────────

    async def register_task(
        self,
        tenant_id: str,
        *,
        agent_platform: str,
        agent_ref: Optional[str] = None,
        principal_ref: Optional[str] = None,
        delegation_id: Optional[str] = None,
        description: Optional[str] = None,
        handoff_token: Optional[str] = None,
        ttl: timedelta = timedelta(days=7),
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        if self.keyring is None:
            raise CorrelationUnavailable("correlation token keys are not configured (AGENT_CORRELATION_TOKEN_KEYS)")
        if delegation_id is not None and not (
                isinstance(delegation_id, str) and len(delegation_id) <= MAX_DELEGATION_ID_LENGTH):
            raise ValueError(f"delegation_id must be text of at most {MAX_DELEGATION_ID_LENGTH} characters")
        handed = None if handoff_token is None else accept_handoff_token(
            handoff_token, tenant_id=tenant_id, keys=self.keyring.keys, platform=agent_platform, agent_ref=agent_ref, now=now)
        issued = issue_correlation_token(
            tenant_id=tenant_id,
            task_ref=receiving_task_ref(handed.pop("nonce")) if handed else None,
            key_id=self.keyring.signing_key_id,
            secret=self.keyring.secret(self.keyring.signing_key_id),
            ttl=ttl,
            now=now,
        )
        task = {
            "task_ref": issued.task_ref,
            "agent_platform": agent_platform,
            "agent_ref": agent_ref,
            # A principal named by the agent is a declaration, never proof.
            "declared_principal_ref": principal_ref,
            # The grant the agent says it runs under. Stored as cited; readers
            # check it against the recorded grant, so a revocation still applies.
            "delegation_id": delegation_id,
            # The task that was passed on to this one. Its person and its grant stay its own.
            "handed_off_from": handed,
            "description": (description or "")[:2000],
            "key_id": issued.key_id,
            "issued_at": issued.issued_at.isoformat(),
            "expires_at": issued.expires_at.isoformat(),
        }
        if not handed:
            await self.tasks.save(tenant_id, task)
        elif not await self.tasks.save_new(tenant_id, task):
            raise ValueError("this hand-off token was already used")
        record = {
            "agent_platform": agent_platform,
            "task_ref": issued.task_ref,
            "correlation_token": issued.token,
            "registered_at": issued.issued_at.isoformat(),
        }
        if agent_ref:
            record["agent_ref"] = agent_ref
        ingest = await self.ingest_record(tenant_id, "aether_mcp", "task_registered", record)
        return {
            "task_ref": issued.task_ref,
            "correlation_token": issued.token,
            "expires_at": issued.expires_at.isoformat(),
            "stamp_token_in": dict(STAMPING_GUIDANCE),
            "observation": ingest[0] if ingest else None,
        }

    async def hand_off(
        self, tenant_id: str, *, correlation_token: str, to_platform: str, to_agent_ref: Optional[str] = None,
        kind: str = "continue", now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """A signed token with which one other client can register the task that goes on from this one."""
        if self.keyring is None:
            raise CorrelationUnavailable("correlation token keys are not configured (AGENT_CORRELATION_TOKEN_KEYS)")
        proof = verify_correlation_token(correlation_token, tenant_id=tenant_id, keys=self.keyring.keys, now=now)
        if not proof.valid or await self.tasks.get(tenant_id, str(proof.task_ref)) is None:
            raise ValueError("a hand-off needs the correlation_token of a task registered here")
        token, expires = issue_handoff_token(
            tenant_id=tenant_id, key_id=self.keyring.signing_key_id, secret=self.keyring.secret(self.keyring.signing_key_id),
            task_ref=str(proof.task_ref), to_platform=to_platform, to_agent_ref=to_agent_ref, kind=kind, now=now)
        return {"handoff_token": token, "expires_at": expires.isoformat(), "from_task_ref": proof.task_ref, "kind": kind}

    # ── ingestion ────────────────────────────────────────────────────────

    async def ingest_record(
        self,
        tenant_id: str,
        provider: str,
        kind: str,
        record: Mapping[str, Any],
        *,
        account_bindings: Optional[Mapping[str, Any]] = None,
        unscoped: Optional[set[str]] = None,
    ) -> list[dict[str, Any]]:
        """``unscoped`` collects the providers whose objects the record names but no account scopes."""
        refuse_when_paused("collection")
        resolved = await self.resolver.resolve(tenant_id, account_bindings)
        ctx = MapperContext(
            tenant_id=tenant_id, account_bindings=resolved.defaults, verified_accounts=resolved.verified,
            unscoped=unscoped if unscoped is not None else set(),
        )
        observations = map_record(provider, kind, ctx, record)
        # WO-15 step 2g: one registry read per record (None when the flag is off).
        from tenancy.surfaces.assignment import registry_for_ingestion

        surface_registry = await registry_for_ingestion(tenant_id)
        results = []
        for obs in observations:
            stamp = observation_tenant_surface(obs, resolved.defaults, surface_registry)
            result = await self.engine.ingest(obs, provider=provider, kind=kind, tenant_surface=stamp)
            results.append(result.summary())
        return results

    # ── account bindings ─────────────────────────────────────────────────

    async def declare_binding(self, tenant_id: str, family: str, account_key: str, realm: str) -> dict[str, Any]:
        """Record a tenant-declared account; refused when it contradicts verified scope."""
        from actions.agent_correlation.bindings import verified_in_other_realm

        verified = await self.resolver.verified_accounts(tenant_id)
        families = {f for f, _r, _k in verified}
        match = verified.get((family, realm, account_key))
        if match is None and verified_in_other_realm(verified, family, account_key, realm):
            raise MappingError(f"{family} account is verified for a different realm")
        if family in families and match is None:
            raise MappingError(f"{family} has verified accounts; declare one of them or connect this account")
        await self.bindings.put(tenant_id, family, account_key, realm)
        return {"provider_family": family, "source_account_realm": realm, "verified": match is not None}

    async def binding_status(self, tenant_id: str) -> list[dict[str, Any]]:
        resolved: ResolvedBindings = await self.resolver.resolve(tenant_id)
        return resolved.describe()

    # ── explanation ──────────────────────────────────────────────────────

    async def chain_for_task(self, tenant_id: str, task_ref: str) -> Optional[dict[str, Any]]:
        return (await self.chains_for_tasks(tenant_id, [task_ref]))[task_ref]

    async def chains_for_tasks(self, tenant_id: str, task_refs: Iterable[str]) -> dict[str, Optional[dict[str, Any]]]:
        """Each task's chain. The number of reads follows how deep the chains go, not how many tasks there are."""
        refuse_when_paused("reads")
        refs = list(dict.fromkeys(task_refs))
        tasks = {row["task_ref"]: row for row in await self.tasks.find_by_ids(self.tasks.row_id(tenant_id, ref) for ref in refs)
                 if row.get("tenant_id") == tenant_id}
        keyed = await self.keys.observations_for_many(tenant_id, "task", refs)
        chains = await self._chains(tenant_id, {ref: [f"aether_mcp:task:{ref}", *keyed[ref]] for ref in refs})
        out: dict[str, Optional[dict[str, Any]]] = {}
        for ref, chain in chains.items():
            task = tasks.get(ref)
            out[ref] = None if task is None and not chain["observations"] else {**chain, "task": {k: task.get(k) for k in (
                "task_ref", "agent_platform", "agent_ref", "declared_principal_ref", "delegation_id",
                "handed_off_from", "description", "issued_at", "expires_at",
            )} if task else None}
        return out

    async def chain_for_observation(self, tenant_id: str, observation_id: str) -> Optional[dict[str, Any]]:
        return (await self.chains_for_observations(tenant_id, [observation_id]))[observation_id]

    async def chains_for_observations(self, tenant_id: str, observation_ids: Iterable[str]) -> dict[str, Optional[dict[str, Any]]]:
        refuse_when_paused("reads")
        chains = await self._chains(tenant_id, {each: [each] for each in observation_ids})
        return {each: chain if chain["observations"] else None for each, chain in chains.items()}

    async def _chains(self, tenant_id: str, seeds: Mapping[str, list[str]]) -> dict[str, dict[str, Any]]:
        """Walk every chain one link further at a time, reading each record and its links once for all of them."""
        walks = {name: _Walk(start) for name, start in seeds.items()}
        rows: dict[str, Optional[dict[str, Any]]] = {}
        verdicts: dict[str, list[dict[str, Any]]] = {}
        while ahead := {each for walk in walks.values() for each in walk.ahead}:
            new = [each for each in sorted(ahead) if each not in rows]
            found = await self.observations.get_many(tenant_id, new)
            rows.update({each: found.get(each) for each in new})
            verdicts.update(await self.verdicts.for_observations(tenant_id, found))
            for walk in walks.values():
                walk.step(rows, verdicts)
        return {name: walk.chain() for name, walk in walks.items()}


class _Walk:
    """One chain: the records reached so far and those one link ahead."""

    def __init__(self, seeds: Iterable[str]) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.proven: dict[str, dict[str, Any]] = {}
        self.unproven: dict[str, dict[str, Any]] = {}
        self.ahead = list(dict.fromkeys(seeds))
        self.depth = 0

    def step(self, rows: Mapping[str, Optional[dict[str, Any]]], verdicts: Mapping[str, list[dict[str, Any]]]) -> None:
        now, self.ahead, further = self.ahead, [], {}
        for obs_id in now:
            row = rows[obs_id]
            if row is None or len(self.nodes) >= MAX_CHAIN_NODES:
                continue
            self.nodes[obs_id] = _chain_node(obs_id, row)
            for v in verdicts.get(obs_id, ()):
                link = {
                    "verdict_id": v["verdict_id"],
                    "from": v["left_observation_id"],
                    "to": v["right_observation_id"],
                    "status": v["status"],
                    "evidence_class": v["evidence_class"],
                    "key_kind": v.get("key_kind"),
                    "supporting_keys": v.get("supporting_keys") or [],
                    "reason": v["reason"],
                }
                if v["status"] == "linked":
                    self.proven[v["verdict_id"]] = link
                    further[v["right_observation_id"] if v["left_observation_id"] == obs_id else v["left_observation_id"]] = None
                else:
                    self.unproven[v["verdict_id"]] = link
        self.depth += 1
        if self.depth <= MAX_CHAIN_DEPTH and len(self.nodes) < MAX_CHAIN_NODES:
            self.ahead = [each for each in further if each not in self.nodes]

    def chain(self) -> dict[str, Any]:
        ordered = sorted(self.nodes.values(), key=lambda n: (n["occurred_at"], n["observation_id"]))
        roles_linked = {n["source_role"] for n in ordered}
        return {
            "observations": ordered,
            "proven_links": list(self.proven.values()),
            # Candidates and conflicts touching the chain: shown, never proof.
            "unproven_links": [l for l in self.unproven.values() if l["from"] in self.nodes or l["to"] in self.nodes],
            "gaps": [_ROLE_GAP_MESSAGES[r] for r in SOURCE_ROLES if r not in roles_linked],
            "truncated": len(self.nodes) >= MAX_CHAIN_NODES,
        }


def _chain_node(obs_id: str, row: Mapping[str, Any]) -> dict[str, Any]:
    node = {
        "observation_id": obs_id,
        "source_role": row["source_role"],
        "provider": row["provider"],
        "kind": row["kind"],
        "provider_family": row["observation"]["provider_family"],
        "occurred_at": row["occurred_at"],
        # Provider-reported actors (e.g. ``wallet:<address>``): who the
        # provider says acted, never proof of who controls the account.
        "actor_refs": list(row["observation"].get("actor_refs") or []),
    }
    surface = row.get("tenant_surface")
    if isinstance(surface, dict):
        # WO-15: the surface assigned when the observation was stored.
        node["tenant_surface_id"] = surface.get("id")
        node["tenant_surface_status"] = surface.get("status")
    return node


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def observation_tenant_surface(
    obs: CorrelationObservation, defaults: Mapping[str, Any], registry: Any
) -> Optional[dict[str, Any]]:
    """The tenant surface for a correlation observation's source account (WO-15 step 2g).

    The account is the one the mapper scoped the observation to: its first
    object ref of the observation's own provider family (a Stripe Connect event
    naming account B is B's, whatever the family default). An observation that
    names no account of its own falls back to the account bound for its family
    (a verified connection or a tenant declaration). The account's realm is the
    surface environment. A family with no account at all (Aether MCP tasks, for
    example) observes no identifier and is ``unknown``. None when not stamped.
    """
    if registry is None:
        return None
    from tenancy.surfaces.assignment import assign_observed

    scope: Any = next((ref for ref in obs.object_refs
                       if ref.provider_family == obs.provider_family and ref.source_account_key), None)
    if scope is None:
        scope = defaults.get(obs.provider_family)
    account = str(getattr(scope, "source_account_key", "") or "").strip() if scope is not None else ""
    realm = getattr(scope, "source_account_realm", None) if scope is not None else None
    return assign_observed(
        registry, {"provider_source_account": account} if account else {},
        at=obs.occurred_at, environment=realm, path="correlation",
    )
