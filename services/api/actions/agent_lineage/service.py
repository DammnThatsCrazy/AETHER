"""Reconciliation and read API over the principal <-> agent lineage projection.

``reconcile`` folds tenant evidence into a :class:`LineageEngine` and persists the
delta. Reads never touch the engine: every endpoint answers from the materialized
tables, so request cost is bounded by page size rather than by population.

Three query modes (work order §28): interactive pages stay inside the graph-window
budgets, the analytical summary/cluster/risk reads are pre-aggregated, and full
extraction goes through the platform export job. A budget limits what one request
returns, never what is known, and every response says what it left out.
"""
from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
import json
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from shared.common.all_rows import ALL_ROWS
from shared.agent_lineage import vocabulary as vocab
from shared.agent_lineage.models import Disclosure, LineageSummary, TreeNode
from shared.logger.logger import get_logger, metrics

from ._common import (
    PATH_SEP,
    UNATTRIBUTED,
    LineageQueryError,
    clamp_page_size,
    decode_cursor,
    encode_cursor,
    epoch,
    ref,
)
from .config import DEFAULT_CONFIG, PROJECTION_VERSION, LineageConfig
from .engine import LineageEngine, ResolveResult, compare_rows
from .evidence import AuthorityRecord, PrincipalBinding
from .trail import STRENGTHS, weakest
from .repository import (
    InMemoryLineageRepository,
    LineageRepository,
    PostgresLineageRepository,
    StaleLineageGeneration,
    validate_filters,
)

logger = get_logger("aether.agent_lineage.service")

SILVER_TABLE = "silver_agent_execution_facts"
SILVER_PAGE = 1000
DELEGATION_PAGE = 500
MAX_CACHED_ENGINES = 4
#: Erasures can race a reconcile; each retry rebuilds from evidence read after the last one.
RECONCILE_ATTEMPTS = 3
#: A projection this old is reported ``stale`` instead of ``complete``.
STALE_AFTER_SECONDS = 6 * 3600.0
#: Facts read per reconcile. Hitting it is disclosed on every affected summary.
MAX_FACTS_PER_RECONCILE = 20_000_000
#: Persist the fold after this many newly applied facts, or this long after the
#: last checkpoint when anything changed (C4). Rebuilds always checkpoint.
CHECKPOINT_EVERY_FACTS = 100_000
CHECKPOINT_EVERY_SECONDS = 15 * 60
#: Rows per export part, sized so a part of ``EXPORT_COLUMNS`` stays inside the artifact cap.
EXPORT_PART_ROWS = 50_000
EXPORT_COLUMNS = (
    "principal_entity_id", "agent_entity_id", "parent_agent_id", "root_agent_id", "depth",
    "relationship_type", "relationship_status", "direct_or_indirect", "attribution_class", "evidence_class",
    "authority_ref", "authority_resolution_status", "lineage_status", "active_state", "first_seen", "last_seen",
    "evidence_count", "evidence_digest", "agent_definition_id", "agent_deployment_id",
)
ALIAS_FIELDS = ("agent_id", "parent_agent_ref", "child_agent_ref", "delegated_to_ref", "root_agent_ref")

SilverPageReader = Callable[[str, Optional[str]], Awaitable[tuple[list[dict[str, Any]], Optional[str]]]]
Loader = Callable[[str], Awaitable[list[Any]]]
AliasLoader = Callable[[str], Awaitable[Any]]


async def _silver_pages(tenant_id: str, cursor: Optional[str]) -> tuple[list[dict[str, Any]], Optional[str]]:
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    rows, next_cursor, _ = await AnalyticsRepository(get_cache()).query_silver_page(
        SILVER_TABLE, {"tenant_id": tenant_id}, limit=SILVER_PAGE, cursor=cursor,
    )
    return rows, next_cursor


async def _delegation_authority(tenant_id: str) -> list[AuthorityRecord]:
    """Issued delegations, verified only when self-asserted; revocation bumps the version."""
    from repositories.repos import DelegationRepository

    repo = DelegationRepository()
    out: list[AuthorityRecord] = []
    identities = await _authenticated_user_identities(tenant_id)
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            record = authority_from_delegation(tenant_id, row, identities)
            if record is not None:
                out.append(record)
        if len(page) < DELEGATION_PAGE:
            return out
        offset += DELEGATION_PAGE


def _canonical_row(row: dict[str, Any]) -> dict[str, Any]:
    """A row as the store returns it (JSON round trip), for equality with persisted rows."""
    import json

    return json.loads(json.dumps(row, default=str))


async def _authenticated_user_identities(tenant_id: str) -> dict[str, frozenset[str]]:
    """Signed-in user id -> canonical entities it is bound to at proof strength.

    Only server-made ``aether_user`` claim bindings at a proof evidence class
    count (see ``POST /v1/agent-lineage/bindings/self``); the public binding
    route can only store ``TENANT_DECLARED`` and never upgrades a grant.
    """
    from shared.agent_lineage.vocabulary import PRINCIPAL_PROOF_EVIDENCE_CLASSES

    from .repository import PrincipalBindingRepository

    out: dict[str, set[str]] = {}
    offset = 0
    repo = PrincipalBindingRepository()
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id, "namespace": "aether_user"},
                                    limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            user, entity = ref(row.get("claim_ref")), ref(row.get("principal_entity_id"))
            if (row.get("tenant_id") == tenant_id and user and entity and row.get("kind") == "claim"
                    and row.get("evidence_class") in PRINCIPAL_PROOF_EVIDENCE_CLASSES):
                out.setdefault(user, set()).add(entity)
        if len(page) < DELEGATION_PAGE:
            return {k: frozenset(v) for k, v in out.items()}
        offset += DELEGATION_PAGE


def authority_from_delegation(tenant_id: str, row: dict[str, Any],
                              identities: Optional[dict[str, frozenset[str]]] = None) -> Optional[AuthorityRecord]:
    if row.get("tenant_id") != tenant_id:
        return None
    delegation_id = ref(row.get("delegation_id")) or ref(row.get("id"))
    grantor = ref(row.get("grantor_entity_id"))
    grantee = ref(row.get("grantee_entity_id"))
    if not (delegation_id and grantor and grantee):
        return None
    scope = row.get("scope") if isinstance(row.get("scope"), dict) else {}
    max_depth = scope.get("maximum_delegation_depth")
    allowed = scope.get("delegation_allowed")
    return AuthorityRecord(
        tenant_id=tenant_id,
        authority_ref=delegation_id,
        grantor_entity_id=grantor,
        grantee_entity_id=grantee,
        authority_type="delegation",
        delegation_allowed=allowed if isinstance(allowed, bool) else None,
        maximum_delegation_depth=max_depth if isinstance(max_depth, int) and max_depth >= 0 else None,
        valid_from=epoch(row.get("starts_at")),
        valid_until=epoch(row.get("ends_at")),
        revoked_at=epoch(row.get("revoked_at")),
        # Any writer can name any grantor, so a row proves nothing unless the grantor
        # itself made it. Anything else is a declaration and resolves as inferred at most.
        # A signed-in user whose verified email resolves to the grantor entity
        # (a server-made aether_user binding) also counts as the grantor.
        verified=bool(grantor and (
            row.get("asserted_by_entity_id") == grantor
            or grantor in (identities or {}).get(ref(row.get("asserted_by_entity_id")) or "", frozenset()))),
        version=2 if row.get("revoked_at") else 1,
        evidence_refs=(f"delegation:{delegation_id}",),
    )


async def with_grant_maker(tenant_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Grant rows with ``made_by_grantor``: the rule that makes a lineage link ``verified``."""
    if not rows:
        return []
    identities = await _authenticated_user_identities(tenant_id)
    out = []
    for row in rows:
        record = authority_from_delegation(tenant_id, row, identities)
        out.append({**row, "made_by_grantor": record is not None and record.verified})
    return out


async def _stored_bindings(tenant_id: str) -> list[PrincipalBinding]:
    from .repository import PrincipalBindingRepository

    repo = PrincipalBindingRepository()
    out: list[PrincipalBinding] = []
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            if row.get("tenant_id") == tenant_id:
                out.append(PrincipalBinding.from_mapping(row))
        if len(page) < DELEGATION_PAGE:
            break
        offset += DELEGATION_PAGE
    out.extend(await _registered_owner_bindings(tenant_id))
    return out


async def _registered_owner_bindings(tenant_id: str) -> list[PrincipalBinding]:
    """A registered owner: deterministic if the owner registered it, otherwise declared."""
    from repositories.repos import AgentConfigRepository

    repo = AgentConfigRepository()
    out: list[PrincipalBinding] = []
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            agent = ref(row.get("agent_id"))
            owner = ref(row.get("owner_entity_id"))
            if row.get("tenant_id") == tenant_id and agent and owner:
                out.append(PrincipalBinding(
                    tenant_id=tenant_id, kind="agent", principal_entity_id=owner, agent_entity_id=agent,
                    evidence_class=(
                        "DETERMINISTIC_BINDING" if row.get("asserted_by_entity_id") == owner else "TENANT_DECLARED"
                    ),
                    source="registry", evidence_refs=(f"agent_config:{agent}",),
                ))
        if len(page) < DELEGATION_PAGE:
            return out
        offset += DELEGATION_PAGE


#: Risk360 subject kinds that can name something an agent touches. Wallets and accounts
#: are usually stored as ``entity`` subjects, so that kind is matched by id.
RISKY_RESOURCE_KINDS = ("entity", "wallet", "account", "tool", "provider", "resource")


async def _risky_resources(tenant_id: str) -> set[str]:
    from intelligence.risk360.store import RiskSignalRepository

    repo = RiskSignalRepository()
    found: set[str] = set()
    for kind in RISKY_RESOURCE_KINDS:
        offset = 0
        while True:
            page = await repo.list_scoped(tenant_id, {"subject_kind": kind}, limit=DELEGATION_PAGE, offset=offset)
            found.update(
                subject for row in page
                if (subject := ref(row.get("subject_id")))
                # A principal's own fan-out signal says nothing about a resource.
                and not str(row.get("source") or "").startswith("agent_lineage_fanout.")
            )
            if len(page) < DELEGATION_PAGE:
                break
            offset += DELEGATION_PAGE
    return found


async def _agent_risk_flags(tenant_id: str) -> dict[str, int]:
    """Stored Risk360 signals per agent subject. Risk owns these; lineage only counts them."""
    from intelligence.risk360.store import RiskSignalRepository

    repo = RiskSignalRepository()
    counts: dict[str, int] = {}
    offset = 0
    while True:
        page = await repo.list_scoped(tenant_id, {"subject_kind": "agent"}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            subject = ref(row.get("subject_id"))
            if subject:
                counts[subject] = counts.get(subject, 0) + 1
        if len(page) < DELEGATION_PAGE:
            return counts
        offset += DELEGATION_PAGE


async def _agent_adjudications(tenant_id: str) -> dict[str, str]:
    from .repository import AdjudicationRepository

    repo = AdjudicationRepository()
    verdicts: dict[str, str] = {}
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            agent = ref(row.get("agent_entity_id"))
            if row.get("tenant_id") == tenant_id and agent and row.get("verdict"):
                verdicts[agent] = row["verdict"]
        if len(page) < DELEGATION_PAGE:
            return verdicts
        offset += DELEGATION_PAGE


@dataclass(frozen=True)
class AgentAliases:
    """Source ref -> canonical agent. A ref bound in several namespaces needs the fact's."""

    unique: dict[str, str] = field(default_factory=dict)
    scoped: dict[tuple[str, str], str] = field(default_factory=dict)
    deployment_namespace: dict[str, str] = field(default_factory=dict)

    def key(self) -> str:
        material = [sorted(self.unique.items()), sorted(map(list, ((*k, v) for k, v in self.scoped.items()))),
                    sorted(self.deployment_namespace.items())]
        return hashlib.sha256(json.dumps(material).encode()).hexdigest()

    def __bool__(self) -> bool:
        return bool(self.unique or self.scoped)


async def _agent_aliases(tenant_id: str) -> AgentAliases:
    """Active tenant bindings. Only an explicit tenant binding ever names a canonical agent."""
    from actions.agent.deployments import get_deployment_repository
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    repo = AgentDeploymentIdentityBindingRepository()
    targets: dict[str, set[str]] = {}
    scoped: dict[tuple[str, str], str] = {}
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=DELEGATION_PAGE, offset=offset)
        for row in page:
            source = ref(row.get("source_agent_ref"))
            canonical = ref(row.get("canonical_agent_entity_id"))
            namespace = ref(row.get("source_namespace"))
            if row.get("tenant_id") == tenant_id and row.get("status") == "active" and source and canonical:
                targets.setdefault(source, set()).add(canonical)
                if namespace:
                    scoped[(namespace, source)] = canonical
        if len(page) < DELEGATION_PAGE:
            break
        offset += DELEGATION_PAGE
    if not targets:
        return AgentAliases()
    namespaces: dict[str, str] = {}
    cursor: Optional[str] = None
    deployments = get_deployment_repository()
    while True:
        rows, cursor, _ = await deployments.list_page(tenant_id, limit=DELEGATION_PAGE, cursor=cursor)
        for row in rows:
            namespace = ref(row.get("agent_source_namespace"))
            if ref(row.get("id")) and namespace:
                namespaces[row["id"]] = namespace.lower()
        if not cursor:
            break
    # Without the fact's namespace, a ref bound two ways stays a source ref: picking
    # one would merge agents the evidence does not say are the same.
    return AgentAliases(
        unique={source: next(iter(ids)) for source, ids in targets.items() if len(ids) == 1},
        scoped=scoped,
        deployment_namespace=namespaces,
    )


def _unavailable_disclosure(reason: str, completeness: str = "unavailable") -> dict[str, Any]:
    return Disclosure(
        projection_version=PROJECTION_VERSION, completeness=completeness, truncated=False,
        truncation_reasons=[reason],
    ).model_dump(mode="json")


def _page(
    items: list[dict[str, Any]], page_size: int, disclosure: dict[str, Any],
    next_cursor: Optional[str], total_estimate: Optional[int] = None,
) -> dict[str, Any]:
    # More rows than this page returned is pagination, not loss: ``next_cursor``
    # names it, and ``total_estimate`` stays None where it is not known.
    return {
        "items": items, "next_cursor": next_cursor, "page_size": page_size,
        "total_estimate": total_estimate, "disclosure": disclosure,
    }


class AgentLineageService:
    def __init__(
        self,
        repo: LineageRepository,
        *,
        silver_reader: SilverPageReader = _silver_pages,
        authority_loader: Loader = _delegation_authority,
        binding_loader: Loader = _stored_bindings,
        alias_loader: AliasLoader = _agent_aliases,
        risk_loader: Callable[[str], Awaitable[dict[str, int]]] = _agent_risk_flags,
        resource_loader: Callable[[str], Awaitable[set[str]]] = _risky_resources,
        signal_store: Any = None,
        adjudication_loader: Callable[[str], Awaitable[dict[str, str]]] = _agent_adjudications,
        config: LineageConfig = DEFAULT_CONFIG,
        stale_after_seconds: float = STALE_AFTER_SECONDS,
        checkpoint_store: Any = None,
    ) -> None:
        self.repo = repo
        self._silver_reader = silver_reader
        self._authority_loader = authority_loader
        self._binding_loader = binding_loader
        self._alias_loader = alias_loader
        self._risk_loader = risk_loader
        self._resource_loader = resource_loader
        self._signal_store = signal_store
        self._adjudication_loader = adjudication_loader
        self._config = config
        self._stale_after = stale_after_seconds
        self._engines: OrderedDict[str, tuple[LineageEngine, str, int]] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        # Persisted fold (C4): load on a cold start, save after rebuilds and
        # every CHECKPOINT_EVERY_FACTS applied facts or CHECKPOINT_EVERY_SECONDS.
        self._checkpoints = checkpoint_store
        self._since_checkpoint: dict[str, tuple[int, float]] = {}

    # ── reconciliation ────────────────────────────────────────────────────

    async def reconcile(self, tenant_id: str, *, full: bool = False) -> dict[str, Any]:
        """Fold new evidence and persist the delta. ``full`` rebuilds from scratch.

        Incremental passes stop at the first page holding nothing new, so a fact
        arriving with an old timestamp is picked up by the next full rebuild; run
        one periodically. Rebuilds diff against the stored projection and log what
        was restated.
        """
        if not ref(tenant_id):
            raise LineageQueryError("reconcile requires a tenant")
        lock = self._locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            for attempt in range(RECONCILE_ATTEMPTS):
                try:
                    result = await self._reconcile_locked(tenant_id, full)
                except StaleLineageGeneration:
                    self._engines.pop(tenant_id, None)
                    if attempt == RECONCILE_ATTEMPTS - 1:
                        await _record_fleet(tenant_id, None, "stale_generation")
                        raise
                    continue
                except Exception as exc:
                    await _record_fleet(tenant_id, None, type(exc).__name__)
                    raise
                await _record_fleet(tenant_id, result, None)
                return result
        raise AssertionError("unreachable")

    async def erase_subject(self, tenant_id: str, refs: Any) -> dict[str, int]:
        """Erase from the read model under the tenant lock and invalidate every worker's fold.

        The persisted fold checkpoint holds subject refs, so it is deleted too.
        """
        lock = self._locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            counts = await self.repo.erase_subject(tenant_id, refs)
            self._engines.pop(tenant_id, None)
            self._since_checkpoint.pop(tenant_id, None)
            if self._checkpoints is not None:
                counts = {**counts, "fold_checkpoints": await self._checkpoints.delete_tenant(tenant_id)}
        from actions.agent_lineage.fleet import erase_investigations

        counts = {**counts, "investigations": await erase_investigations(tenant_id, refs)}
        from actions.agent_attribution.finding import erase_findings

        counts = {**counts, "suspicious_activity_findings": await erase_findings(tenant_id, refs)}
        return counts

    async def _maybe_checkpoint(self, tenant_id: str, engine: LineageEngine, *, generation: int,
                                alias_key: str, applied: int, force: bool) -> bool:
        if self._checkpoints is None:
            return False
        import time as _time

        facts, since = self._since_checkpoint.get(tenant_id, (0, _time.monotonic()))
        facts += applied
        due = force or facts >= CHECKPOINT_EVERY_FACTS or (
            facts and _time.monotonic() - since >= CHECKPOINT_EVERY_SECONDS)
        if not due:
            self._since_checkpoint[tenant_id] = (facts, since)
            return False
        try:
            # An erasure after this read would otherwise persist a stale fold.
            if await self.repo.erasure_generation(tenant_id) != generation:
                return False
            saved = await self._checkpoints.save(
                engine, generation=generation, alias_key=alias_key,
                facts_seen=len(engine._seen))  # noqa: SLF001 - same package
        except Exception as exc:  # noqa: BLE001 - a missed checkpoint only costs a rebuild
            logger.warning("agent_lineage_checkpoint_failed", extra={"error": type(exc).__name__})
            return False
        self._since_checkpoint[tenant_id] = (0, _time.monotonic())
        return saved is not None

    async def _reconcile_locked(self, tenant_id: str, full: bool) -> dict[str, Any]:
        # Read before any evidence: an erasure after this point fails the write below.
        generation = await self.repo.erasure_generation(tenant_id)
        aliases = await self._alias_loader(tenant_id)
        if isinstance(aliases, dict):
            aliases = AgentAliases(unique=aliases)
        alias_key = aliases.key()
        cached = self._engines.get(tenant_id)
        rebuild = full or cached is None or cached[1] != alias_key or cached[2] != generation
        engine = LineageEngine(tenant_id, self._config) if rebuild else cached[0]
        restored = False
        if rebuild and not full and self._checkpoints is not None:
            loaded = await self._checkpoints.load(
                LineageEngine(tenant_id, self._config), generation=generation, alias_key=alias_key)
            if loaded is not None:
                engine, rebuild, restored = loaded, False, True

        for record in await self._authority_loader(tenant_id):
            engine.upsert_authority(record)
        for binding in await self._binding_loader(tenant_id):
            engine.upsert_binding(binding)
        try:
            engine.set_risk_flags(await self._risk_loader(tenant_id))
            engine.set_risky_resources(await self._resource_loader(tenant_id))
            engine.set_adjudications(await self._adjudication_loader(tenant_id))
            engine.set_pass_disclosures([])
        except Exception as exc:  # noqa: BLE001 - disclosed; lineage itself is unaffected
            logger.warning("agent_lineage_risk_flags_unavailable", extra={"error": type(exc).__name__})
            engine.set_pass_disclosures(["risk_signals_unavailable"])
        facts_read = applied = 0
        cursor: Optional[str] = None
        while True:
            rows, cursor = await self._silver_reader(tenant_id, cursor)
            facts_read += len(rows)
            if aliases:
                rows = [_apply_aliases(row, aliases) for row in rows]
            page_applied = engine.ingest(rows)
            applied += page_applied
            if not cursor or (not rebuild and page_applied == 0):
                break
            if facts_read >= MAX_FACTS_PER_RECONCILE:
                engine.disclose_source_truncation(f"fact_budget:{MAX_FACTS_PER_RECONCILE}")
                break
        result = engine.resolve()
        if rebuild:
            await self._diff_rebuild(tenant_id, engine, result)
        try:
            await self.repo.apply(result, expected_generation=generation)
        except BaseException:
            # The engine already advanced past this delta. Forget it so the next
            # reconcile rebuilds and diffs against what was actually persisted:
            # rows a partial correction already wrote drop out, the rest is
            # written (resumable corrections, C4).
            self._engines.pop(tenant_id, None)
            raise
        self._engines[tenant_id] = (engine, alias_key, generation)
        checkpointed = await self._maybe_checkpoint(
            tenant_id, engine, generation=generation, alias_key=alias_key,
            applied=applied, force=rebuild)
        published = await self._publish_fanout_signals(tenant_id, result, generation)
        auto_labels = await self._auto_label(tenant_id, result)
        self._engines.move_to_end(tenant_id)
        while len(self._engines) > MAX_CACHED_ENGINES:
            self._engines.popitem(last=False)
        metrics.increment("agent_lineage_reconciled", labels={"mode": "full" if rebuild else "incremental"})
        return {
            "tenant_id": tenant_id,
            "mode": "full" if rebuild else ("restored" if restored else "incremental"),
            "checkpointed": checkpointed,
            "automated_labels": auto_labels,
            "facts_read": facts_read,
            "facts_applied": applied,
            "as_of": result.as_of,
            "restatements": len(result.restatements) + result.restatements_dropped,
            "fanout_signals_published": published,
            **result.stats,
        }

    def _signals(self) -> Any:
        if self._signal_store is None:
            from intelligence.risk360.store import RiskSignalRepository

            self._signal_store = RiskSignalRepository()
        return self._signal_store

    async def _publish_fanout_signals(self, tenant_id: str, result: ResolveResult, generation: int) -> Optional[int]:
        """Store each principal's behavioral signals so Risk360 assessments read them.

        A signal that no longer holds is removed: assessments read what is stored, so a
        principal whose violations were corrected must not stay elevated. Failure leaves
        the projection correct and is reported as ``None``, not as zero signals.
        """
        from intelligence.risk360.fanout import SOURCE
        from intelligence.risk360.signals import adapt_producer_signal

        try:
            # An erasure after this read would otherwise be undone by the writes below.
            if await self.repo.erasure_generation(tenant_id) != generation:
                return None
            store = self._signals()
            published = 0
            # A principal with no agents left must not stay elevated on old signals.
            for principal in result.summaries_removed:
                for row in await store.list_by_subject(tenant_id, "entity", principal):
                    if str(row.get("source") or "").startswith(f"{SOURCE}."):
                        await store.delete_scoped(tenant_id, row["signal_id"])
            for summary in result.summaries:
                principal = summary["principal_entity_id"]
                if principal == UNATTRIBUTED:
                    continue
                signals = adapt_producer_signal(
                    "agent_lineage_fanout",
                    {"summary": summary, "clusters": result.clusters.get(principal, [])},
                    subject_kind="entity", subject_id=principal, tenant_id=tenant_id,
                )
                current = {signal.signal_id for signal in signals}
                for row in await store.list_by_subject(tenant_id, "entity", principal):
                    source = str(row.get("source") or "")
                    if source.startswith(f"{SOURCE}.") and row.get("signal_id") not in current:
                        await store.delete_scoped(tenant_id, row["signal_id"])
                for signal in signals:
                    await store.upsert_scoped(tenant_id, signal.signal_id, signal.model_dump(mode="json"))
                    published += 1
            return published
        except Exception as exc:  # noqa: BLE001 - the read model is already consistent
            logger.warning("agent_lineage_signal_publish_failed", extra={"error": type(exc).__name__})
            return None

    async def _auto_label(self, tenant_id: str, result: ResolveResult) -> Optional[dict[str, int]]:
        """Re-evaluate automated calibration labels for principals that changed.

        Best effort: calibration labels never affect lineage, so a failure here
        is disclosed in the reconcile stats and changes nothing else.
        """
        if not result.summaries:
            return None
        from .calibration import generate_automated_labels

        try:
            return await generate_automated_labels(tenant_id, result.summaries)
        except Exception as exc:  # noqa: BLE001 - calibration is advisory
            logger.warning("agent_lineage_auto_label_failed", extra={"error": type(exc).__name__})
            return None

    async def correction_status(self, tenant_id: str) -> Optional[dict[str, Any]]:
        """Progress of a large, resumable correction (None when none was chunked)."""
        return await self.repo.correction_status(tenant_id)

    async def _diff_rebuild(self, tenant_id: str, engine: LineageEngine, result: ResolveResult) -> None:
        prior = await self.repo.prior_rows(tenant_id)
        if not prior:
            return
        removed, restatements, dropped = compare_rows(
            prior, engine.rows(), cap=self._config.restatement_row_log_cap,
        )
        result.rows_removed = sorted(set(result.rows_removed) | set(removed))
        # Rows already persisted with identical content need no write. After a
        # crash mid-correction this is what makes the rebuild resume: the
        # chunks that landed match and drop out.
        result.rows_upserted = [
            row for row in result.rows_upserted
            if prior.get((row["principal_entity_id"], row["agent_entity_id"])) != _canonical_row(row)
        ]
        result.restatements = restatements
        result.restatements_dropped = dropped
        current = {key[1] for key in engine.rows()}
        result.nodes_removed = sorted({key[1] for key in removed if key[1] not in current})
        live = {key[0] for key in engine.rows()}
        result.summaries_removed = sorted({key[0] for key in prior if key[0] not in live})

    # ── analytical reads ──────────────────────────────────────────────────

    def _overlay(self, summary: dict[str, Any]) -> dict[str, Any]:
        """Add wall-clock freshness to the evidence-derived disclosure."""
        reconciled_at = summary.pop("reconciled_at", None)
        disclosure = dict(summary["disclosure"])
        if reconciled_at:
            disclosure["computed_at"] = reconciled_at
            age = datetime.now(timezone.utc).timestamp() - (epoch(reconciled_at) or 0.0)
            if age > self._stale_after and disclosure["completeness"] == "complete":
                disclosure["completeness"] = "stale"
                disclosure["truncation_reasons"] = [
                    *disclosure["truncation_reasons"], f"not_reconciled_for_seconds:{int(age)}",
                ]
        summary["disclosure"] = disclosure
        return summary

    async def summary(self, tenant_id: str, principal: str) -> dict[str, Any]:
        found = await self.repo.summary(tenant_id, principal)
        if found is None:
            # Not materialized is unknown, never "this principal has no agents".
            return LineageSummary(
                tenant_id=tenant_id, principal_entity_id=principal,
                disclosure=Disclosure(**_unavailable_disclosure("lineage_summary_not_materialized", "unknown")),
            ).model_dump(mode="json")
        return self._overlay(found)

    async def summary_model(self, tenant_id: str, principal: str) -> Optional[LineageSummary]:
        """``LineageSummaryReader`` for Profile360: ``None`` when not materialized."""
        found = await self.repo.summary(tenant_id, principal)
        return LineageSummary(**self._overlay(found)) if found is not None else None

    async def _disclosure(self, tenant_id: str, principal: str) -> dict[str, Any]:
        return (await self.summary(tenant_id, principal))["disclosure"]

    async def agents(
        self, tenant_id: str, principal: str, *, filters: Optional[dict[str, Any]] = None,
        cursor: Optional[str] = None, page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        clean = validate_filters(filters)
        size = clamp_page_size(page_size)
        scope = f"agents|{tenant_id}|{principal}|{json.dumps(clean, sort_keys=True, default=str)}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.list_rows(tenant_id, principal, clean, key[0] if key else None, size + 1)
        next_cursor = encode_cursor(scope, [rows[size - 1]["agent_entity_id"]]) if len(rows) > size else None
        return _page(rows[:size], size, await self._disclosure(tenant_id, principal), next_cursor)

    async def clusters(
        self, tenant_id: str, principal: str, *, cursor: Optional[str] = None, page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        size = clamp_page_size(page_size)
        scope = f"clusters|{tenant_id}|{principal}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.list_clusters(tenant_id, principal, tuple(key) if key else None, size + 1)
        next_cursor = None
        if len(rows) > size:
            last = rows[size - 1]
            next_cursor = encode_cursor(scope, [last["member_count"], last["cluster_id"]])
        items = [
            {k: v for k, v in cluster.items() if k not in ("tenant_id", "principal_entity_id")}
            for cluster in rows[:size]
        ]
        for item in items:
            item["next_cursor"] = encode_cursor(
                f"agents|{tenant_id}|{principal}|" + json.dumps({"cluster_id": item["cluster_id"]}, sort_keys=True),
                [""],
            )
        return _page(items, size, await self._disclosure(tenant_id, principal), next_cursor)

    async def tree(
        self, tenant_id: str, principal: str, *, parent: Optional[str] = None, cursor: Optional[str] = None,
        page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        """One level of the delegation tree; each branch collapses to its descendant count."""
        size = min(clamp_page_size(page_size), vocab.INTERACTIVE_MAX_NODES)
        filters: dict[str, Any] = {"parent_agent_id": parent} if parent else {"relationship": "direct"}
        scope = f"tree|{tenant_id}|{principal}|{parent or ''}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.list_rows(tenant_id, principal, filters, key[0] if key else None, size + 1)
        page_rows = rows[:size]
        nodes = await self.repo.nodes(tenant_id, [row["agent_entity_id"] for row in page_rows])
        items = []
        for row in page_rows:
            node = nodes.get(row["agent_entity_id"]) or {}
            descendants = node.get("recursive_descendant_count")
            items.append(TreeNode(
                agent_entity_id=row["agent_entity_id"],
                depth=row["depth"],
                descendant_count=descendants,
                collapsed=bool(descendants),
                lineage_status=row["lineage_status"],
                relationship_type=row["relationship_type"],
                attribution_class=row["attribution_class"],
            ).model_dump(mode="json"))
        next_cursor = encode_cursor(scope, [page_rows[-1]["agent_entity_id"]]) if len(rows) > size else None
        return _page(items, size, await self._disclosure(tenant_id, principal), next_cursor)

    async def risk(self, tenant_id: str, principal: str) -> dict[str, Any]:
        from intelligence.risk360.fanout import assess_principal

        summary = await self.summary(tenant_id, principal)
        clusters = await self.repo.list_clusters(tenant_id, principal, None, vocab.MAX_PAGE_SIZE)
        return assess_principal(summary, clusters=clusters)

    async def calibration(self, tenant_id: str) -> dict[str, Any]:
        """Candidate thresholds by label source (human, automated, seeded). Changes nothing."""
        from intelligence.risk360.fanout import fanout_signals

        from .calibration import CalibrationLabelRepository, calibration_report, seed_corpus_cached

        verdicts = await self._adjudication_loader(tenant_id)
        labels: dict[str, bool] = {}
        for agent, verdict in verdicts.items():
            for row in await self.repo.rows_for_agent(tenant_id, agent):
                if row["attribution_class"] not in ("verified", "inferred"):
                    continue
                principal = row["principal_entity_id"]
                labels[principal] = labels.get(principal, False) or verdict == "confirmed_malicious"
        points = []
        for principal, confirmed in labels.items():
            summary = await self.repo.summary(tenant_id, principal)
            if summary is not None:
                points.append({"signals": fanout_signals(summary), "confirmed": confirmed})
        automated = []
        for row in await CalibrationLabelRepository().find_many(
                filters={"tenant_id": tenant_id, "source": "automated"}, limit=ALL_ROWS):
            if row.get("principal_entity_id") in labels:
                continue  # a human verdict outranks an automated label
            automated.append({"signals": row.get("signals") or {}, "confirmed": row.get("label") == "malicious"})
        return calibration_report(human=points, automated=automated, seeded=seed_corpus_cached()["points"])

    async def generate_automated_labels(self, tenant_id: str) -> dict[str, Any]:
        """Label principals whose own evidence is unambiguous (calibration only)."""
        from .calibration import generate_automated_labels

        totals = {"written": 0, "skipped_ambiguous": 0}
        after = None
        while True:
            page = await self.repo.list_summaries(tenant_id, after, 500)
            if not page:
                return totals
            counts = await generate_automated_labels(tenant_id, page)
            for key in totals:
                totals[key] += counts[key]
            after = page[-1]["principal_entity_id"]

    async def investigation(self, tenant_id: str, principal: str) -> dict[str, Any]:
        """Everything the operator's first screen needs, in bounded reads."""
        summary = await self.summary(tenant_id, principal)
        clusters = await self.clusters(tenant_id, principal, page_size=25)
        risk = await self.risk(tenant_id, principal)
        crossed = await self.agents(tenant_id, principal, filters={"authority_status": "out_of_scope"}, page_size=25)
        revoked = await self.agents(tenant_id, principal, filters={"authority_status": "revoked"}, page_size=25)
        active = await self.agents(tenant_id, principal, filters={"active_state": "active"}, page_size=25)
        unresolved = await self.agents(tenant_id, principal, filters={"attribution_class": "unresolved"}, page_size=25)
        activity = summary.get("activity") or {}
        return {
            "principal_entity_id": principal,
            "suspected_root_principal": principal != UNATTRIBUTED,
            "summary": {k: v for k, v in summary.items() if k != "activity"},
            "linkage": {
                "verified_links": summary.get("verified_links"),
                "inferred_links": summary.get("inferred_links"),
                "probabilistic_links": summary.get("probabilistic_agents"),
                "unresolved_links": summary.get("unresolved_agents"),
            },
            "clusters": clusters,
            "spawn_acceleration": risk["temporal"],
            "common_tools": activity.get("tool_sample"),
            "common_providers": activity.get("provider_sample"),
            "wallets": activity.get("wallet_sample"),
            "authority_boundary_crossings": crossed,
            "revoked_agents": revoked,
            "active_agents": active,
            "unresolved_agents": unresolved,
            "verified_external_effects": activity.get("verified_effect_count"),
            "reported_external_effects": activity.get("reported_effect_count"),
            "risk": risk,
        }

    # ── agent-centred reads ───────────────────────────────────────────────

    async def agent_counts(self, tenant_id: str, agent: str) -> dict[str, Any]:
        node = await self.repo.node(tenant_id, agent)
        if node is None:
            return {
                "direct_child_count": None, "recursive_descendant_count": None, "active_descendant_count": None,
                "risk_descendant_count": None, "max_descendant_depth": None,
                "disclosure": _unavailable_disclosure("agent_not_in_lineage_projection", "unknown"),
            }
        return {
            "direct_child_count": node["direct_child_count"],
            "recursive_descendant_count": node["recursive_descendant_count"],
            "active_descendant_count": node["active_descendant_count"],
            "risk_descendant_count": node["risk_descendant_count"],
            "max_descendant_depth": node["max_descendant_depth"],
            "disclosure": _node_disclosure(node),
        }

    async def agent_detail(self, tenant_id: str, agent: str) -> dict[str, Any]:
        """Agent360's lineage block: execution hierarchy, parent, chain, principals."""
        node = await self.repo.node(tenant_id, agent)
        counts = await self.agent_counts(tenant_id, agent)
        if node is None:
            return {"agent_entity_id": agent, "node": None, "principals": [], "ancestors": [], "counts": counts,
                    "disclosure": counts["disclosure"]}
        ancestors = await self.ancestors(tenant_id, agent)
        recent_runs = await self.repo.runs_for_agent(tenant_id, agent, None, AGENT_DETAIL_RUNS)
        return {
            "agent_entity_id": agent,
            "node": {k: v for k, v in node.items() if k != "path"},
            "principals": await self.repo.rows_for_agent(tenant_id, agent),
            "ancestors": ancestors["items"],
            "counts": counts,
            "runs": {"run_count": node.get("agent_run_count"),
                     "recent": [_public_run(run) for run in recent_runs]},
            "disclosure": _node_disclosure(node),
        }

    async def ancestors(self, tenant_id: str, agent: str) -> dict[str, Any]:
        node = await self.repo.node(tenant_id, agent)
        if node is None:
            return _page([], 0, _unavailable_disclosure("agent_not_in_lineage_projection", "unknown"), None)
        chain = node["path"].split(PATH_SEP)[:-1] if PATH_SEP in node["path"] else []
        chain = [member for member in chain if member != agent]
        found = await self.repo.nodes(tenant_id, chain)
        items = [_public_node(found[member]) for member in reversed(chain) if member in found]
        return _page(items, len(items), _node_disclosure(node), None)

    async def descendants(
        self, tenant_id: str, agent: str, *, cursor: Optional[str] = None, page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        size = clamp_page_size(page_size)
        node = await self.repo.node(tenant_id, agent)
        if node is None:
            return _page([], size, _unavailable_disclosure("agent_not_in_lineage_projection", "unknown"), None)
        scope = f"descendants|{tenant_id}|{agent}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.descendants(tenant_id, node, key[0] if key else None, size + 1)
        next_cursor = encode_cursor(scope, [rows[size - 1]["path"]]) if len(rows) > size else None
        return _page(
            [_public_node(row) for row in rows[:size]], size, _node_disclosure(node), next_cursor,
            total_estimate=node.get("recursive_descendant_count"),
        )

    # ── action trail ──────────────────────────────────────────────────────

    async def trail(
        self, tenant_id: str, agent: str, *, depth: Optional[int] = None, runs: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        """Agent → runs → actions → spawned children → their runs, with hop strength.

        Each child run carries the strength of its link to the parent run
        (``verified`` / ``inferred`` / ``unresolved``); ``path_strength`` is the
        weakest hop from the requested agent's run down to that run.
        """
        depth = _bounded(depth, TRAIL_DEFAULT_DEPTH, TRAIL_MAX_DEPTH, "depth")
        size = _bounded(runs, TRAIL_DEFAULT_RUNS, TRAIL_MAX_RUNS, "runs")
        scope = f"trail|{tenant_id}|{agent}"
        key = decode_cursor(cursor, scope)
        page = await self.repo.runs_for_agent(tenant_id, agent, tuple(key) if key else None, size + 1)
        budget = _TrailBudget(TRAIL_NODE_BUDGET)
        items = await self._trail_tree(tenant_id, page[:size], depth, budget)
        next_cursor = (encode_cursor(scope, [page[size - 1].get("last_seen") or "", page[size - 1]["run_id"]])
                       if len(page) > size else None)
        node = await self.repo.node(tenant_id, agent)
        disclosure = _node_disclosure(node) if node else _unavailable_disclosure(
            "agent_not_in_lineage_projection", "unknown")
        if budget.exhausted:
            disclosure = {**disclosure, "truncated": True, "truncation_reasons": [
                *disclosure.get("truncation_reasons", []), f"trail_node_budget:{TRAIL_NODE_BUDGET}"]}
        out = _page(items, size, disclosure, next_cursor,
                    total_estimate=node.get("agent_run_count") if node else None)
        return {**out, "agent_entity_id": agent, "depth": depth, "strengths": list(STRENGTHS)}

    async def principal_trail(
        self, tenant_id: str, principal: str, *, depth: Optional[int] = None, runs: Optional[int] = None,
        cursor: Optional[str] = None, page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        """The trail of each agent the principal directly owns, one page of agents at a time."""
        size = min(clamp_page_size(page_size), TRAIL_MAX_AGENTS)
        scope = f"principal_trail|{tenant_id}|{principal}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.list_rows(tenant_id, principal, {"relationship": "direct"},
                                         key[0] if key else None, size + 1)
        items = []
        for row in rows[:size]:
            agent_trail = await self.trail(tenant_id, row["agent_entity_id"], depth=depth, runs=runs)
            items.append({"agent_entity_id": row["agent_entity_id"],
                          "attribution_class": row.get("attribution_class"),
                          "runs": agent_trail["items"], "runs_next_cursor": agent_trail["next_cursor"],
                          "run_count": agent_trail["total_estimate"]})
        next_cursor = encode_cursor(scope, [rows[size - 1]["agent_entity_id"]]) if len(rows) > size else None
        return _page(items, size, await self._disclosure(tenant_id, principal), next_cursor)

    async def _trail_tree(
        self, tenant_id: str, roots: list[dict[str, Any]], depth: int, budget: "_TrailBudget",
    ) -> list[dict[str, Any]]:
        """Build the trail one level at a time: one child query per level, not per run."""

        def make(run: dict[str, Any], hop: Optional[str], path: Optional[str],
                 ancestors: frozenset[str]) -> dict[str, Any]:
            budget.take()
            return {"run": _public_run(run), "hop_strength": hop, "path_strength": path,
                    "children": [], "children_truncated": False,
                    "_raw": run, "_ancestors": ancestors | {run["run_id"]}}

        top = [make(run, None, None, frozenset()) for run in roots]
        frontier = list(top)
        for _ in range(depth):
            if not frontier:
                break
            by_parent = await self.repo.child_runs_many(
                tenant_id, [node["_raw"]["run_id"] for node in frontier], TRAIL_CHILDREN_PER_RUN + 1)
            next_frontier: list[dict[str, Any]] = []
            for node in frontier:
                children = by_parent.get(node["_raw"]["run_id"], [])
                node["children_truncated"] = len(children) > TRAIL_CHILDREN_PER_RUN
                linked_agents: set[str] = set()
                for child in children[:TRAIL_CHILDREN_PER_RUN]:
                    if child["run_id"] in node["_ancestors"]:
                        continue
                    if budget.exhausted:
                        node["children_truncated"] = True
                        break
                    linked_agents.add(child["agent_entity_id"])
                    hop = child.get("parent_link_strength") or "unresolved"
                    built = make(child, hop, weakest(node["path_strength"], hop), node["_ancestors"])
                    node["children"].append(built)
                    next_frontier.append(built)
                # A spawned agent with no run linked to this one is shown, but unlinked.
                node["unlinked_spawned_agents"] = [
                    item for item in node["_raw"].get("spawned_agents") or []
                    if item.get("agent_entity_id") not in linked_agents
                ]
                node["_expanded"] = True
            frontier = next_frontier

        def finish(node: dict[str, Any]) -> dict[str, Any]:
            if not node.pop("_expanded", False):
                # Not expanded (depth reached or budget spent): say whether more lies below.
                node["children_truncated"] = node["children_truncated"] or bool(node["_raw"].get("spawned_agents"))
            node.pop("_raw")
            node.pop("_ancestors")
            node["children"] = [finish(child) for child in node["children"]]
            return node

        return [finish(node) for node in top]

    async def restatements(
        self, tenant_id: str, principal: str, *, cursor: Optional[str] = None, page_size: Optional[int] = None,
    ) -> dict[str, Any]:
        size = clamp_page_size(page_size)
        scope = f"restatements|{tenant_id}|{principal}"
        key = decode_cursor(cursor, scope)
        rows = await self.repo.restatements(tenant_id, principal, key[0] if key else None, size + 1)
        next_cursor = encode_cursor(scope, [rows[size - 1]["id"]]) if len(rows) > size else None
        return _page(rows[:size], size, await self._disclosure(tenant_id, principal), next_cursor)

    async def export_part(
        self, tenant_id: str, principal: str, *, filters: Optional[dict[str, Any]] = None,
        after: Optional[str] = None, part_rows: int = EXPORT_PART_ROWS,
    ) -> dict[str, Any]:
        """One part of a full extraction, for the asynchronous export job.

        An artifact has a size cap, so a large principal exports in parts: rows carry
        the evidence fields rather than the whole read-model record, and a part that
        stops early names where the next one starts. Not reachable from a read route.
        """
        clean = validate_filters(filters)
        rows: list[dict[str, Any]] = []
        cursor = after
        complete = False
        while len(rows) < part_rows:
            page = await self.repo.list_rows(
                tenant_id, principal, clean, cursor, min(vocab.MAX_PAGE_SIZE, part_rows - len(rows)),
            )
            rows.extend({column: row.get(column) for column in EXPORT_COLUMNS} for row in page)
            if len(page) < min(vocab.MAX_PAGE_SIZE, part_rows - len(rows) + len(page)):
                complete = True
                break
            cursor = page[-1]["agent_entity_id"]
        if not complete:
            # Exactly part_rows read: only one more row says whether another part exists.
            complete = not await self.repo.list_rows(tenant_id, principal, clean, cursor, 1)
        return {"rows": rows, "next_after": None if complete else cursor, "complete": complete}


TRAIL_DEFAULT_DEPTH = 2
TRAIL_MAX_DEPTH = 6
TRAIL_DEFAULT_RUNS = 5
TRAIL_MAX_RUNS = 25
TRAIL_CHILDREN_PER_RUN = 20
TRAIL_MAX_AGENTS = 25
TRAIL_NODE_BUDGET = 500
AGENT_DETAIL_RUNS = 5


class _TrailBudget:
    """Bounds one trail response; what is cut is disclosed, never silently dropped."""

    def __init__(self, limit: int) -> None:
        self.left = limit

    def take(self) -> None:
        self.left -= 1

    @property
    def exhausted(self) -> bool:
        return self.left <= 0


def _bounded(value: Optional[int], default: int, maximum: int, name: str) -> int:
    if value is None:
        return default
    if value < (0 if name == "depth" else 1):
        raise LineageQueryError(f"{name} out of range")
    return min(int(value), maximum)


def _public_run(run: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in run.items() if k != "tenant_id"}


def _apply_aliases(row: dict[str, Any], aliases: AgentAliases) -> dict[str, Any]:
    namespace = aliases.deployment_namespace.get(row.get("deployment_id") or "")
    mapped = None
    for column in ALIAS_FIELDS:
        value = row.get(column)
        if not isinstance(value, str):
            continue
        scope = namespace
        if column == "delegated_to_ref":
            # A delegation target is namespaced independently from the actor.
            scope = ref(row.get("delegated_to_namespace")) or namespace
        canonical = aliases.scoped.get((scope, value)) if scope else None
        canonical = canonical or aliases.unique.get(value)
        if canonical:
            if mapped is None:
                mapped = dict(row)
            mapped[column] = canonical
    return mapped if mapped is not None else row


def _public_node(node: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in node.items() if k != "path"}


def _node_disclosure(node: dict[str, Any]) -> dict[str, Any]:
    status = node.get("lineage_status")
    completeness = {
        "complete": "complete", "depth_limited": "truncated",
        "cyclic": "partial", "partial": "partial", "unresolved_parent": "partial",
    }.get(status, "unknown")
    return Disclosure(
        as_of=node.get("last_seen"), projection_version=node.get("projection_version") or PROJECTION_VERSION,
        completeness=completeness, truncated=status == "depth_limited",
        truncation_reasons=[] if status == "complete" else [f"lineage_status:{status}"],
    ).model_dump(mode="json")


async def _record_fleet(tenant_id: str, result: Optional[dict[str, Any]], error: Optional[str]) -> None:
    """Kyber fleet status (WO-10); a write failure never changes the reconcile."""
    try:
        from actions.agent_lineage.fleet import record_reconcile

        await record_reconcile(tenant_id, result, error=error)
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_lineage_fleet_status_not_written", extra={"error": type(exc).__name__})


_service: Optional[AgentLineageService] = None


async def get_service() -> AgentLineageService:
    """Process-wide service over Postgres, or in-memory where no database is configured."""
    global _service
    if _service is None:
        from repositories.repos import get_pool

        pool = await get_pool()
        repo: LineageRepository = PostgresLineageRepository(pool) if pool is not None else InMemoryLineageRepository()
        from .checkpoint import FoldCheckpointStore

        _service = AgentLineageService(repo, checkpoint_store=FoldCheckpointStore())
    return _service


def set_service(service: Optional[AgentLineageService]) -> None:
    """Install a service (tests, alternate wiring)."""
    global _service
    _service = service


class ServiceSummaryReader:
    """Profile360 ``LineageSummaryReader`` backed by the process-wide service."""

    async def summary(self, tenant_id: str, principal_entity_id: str) -> Optional[LineageSummary]:
        return await (await get_service()).summary_model(tenant_id, principal_entity_id)
