"""Per-store erasure executors for the ``consent.erasure`` job (DSR completeness).

Before this module, fifteen ``DSR_COMPONENTS`` were seeded ``pending`` on every
erasure request but nothing executed them, so a real DSR could never roll up to
``completed`` — and the subject data in those stores silently survived. Silver
fact tables and the hash-chained Bronze tier had no component at all.

Every executor here follows the erasure job's evidence contract
(``services/api/governance/consent/erasure_jobs.py``):

* it touches ONLY the store(s) its component names, every statement carries the
  request's ``tenant_id`` (``delete_for_tenant_where`` refuses an empty tenant),
  and a retry is idempotent (a second run erases nothing and reports 0);
* it returns a :class:`Receipt` per component — the store's OWN counts, never a
  fabricated total — and the job marks each component with it;
* where a store is retained by policy (legal retention) the receipt says so
  (``skipped_legal_hold`` + the policy pointer); where the erasure needs a human
  decision it says so (``requires_manual_review`` + ``requires_retrain``); where
  the component has no backing store in this codebase the zero receipt names the
  proof (``policy_decision_id``) and a test pins that no store exists.

Subject resolution (:func:`resolve_subject`) runs once per attempt, BEFORE any
identity store is touched: the DSR's ``user_id`` and ``anonymous_id`` are looked
up in ``identity_aliases`` (``user_id`` / ``anonymous_id`` signals are stored
un-hashed) to find the canonical entity ids that represent the subject, plus
merge tombstones folded into those entities. The identity planes that destroy
this mapping (``identity_aliases`` / ``identity_subjects`` / ``graph_edges``)
run LAST and only when every entity-keyed plane succeeded in the same attempt,
so a retry can always re-resolve the subject.

Component → store map (see ``docs/reference/privacy/dsr-erasure-coverage.md``):

  identity_aliases         identity_aliases + identity_signal_observations (hard delete)
  identity_subjects        identity_subjects + identity_clusters_v2 + identity_clusters
                           + entities + dsr_subject_index rows for the subject's refs
                           (hard delete)
  graph_edges              identity_edges rows (hard delete) + graph-store edges
                           incident to the subject's vertices (governed soft-revoke
                           through GraphMutationGateway; the append-only mutation
                           ledger is preserve)
  profile360_snapshots     profiles + behavior_profiles + journey_chains (hard delete)
  feature_rows             lake Gold ``gold_*`` per-entity rows + the ML feature cache
  training_datasets        no backend store (offline ``services/ml`` plane); evidence =
                           training-eligible Gold rows erased + dsr_artifact_index
  model_artifacts          no backend store (artifact root / registry are offline);
                           evidence = dsr_artifact_index
  prediction_drift_buffers per-subject prediction cache entries (the only
                           backend-resident prediction buffer; drift monitoring
                           consumes offline DataFrames)
  exports                  export_artifacts (non-audit) whose rows name the subject
                           → content purged (tombstone) + mirrored egress objects
  audit_exports            export_artifacts of type ``audit_log`` → same purge; the
                           audit ledger itself is preserve (not an export)
  cached_tenant_views      tenant graph query/facet/replay caches, analytics query
                           cache, per-subject profile and consent caches
  replay_bundles           event_envelopes rows (+ the process hot cache)
  reward_decisions         reward_eligibility_decisions — legal retention
                           (``preserve``) → ``skipped_legal_hold`` with the count
  connector_derived_records comms_provider_identities (tombstone) + source_identities
                           + identity_claims + identity_pending_reviews and
                           provider_identity_evidence_anchors on those source
                           identities + stablecoin_identity_links (hard delete)
  financial_value_snapshots derivatives_pnl_snapshots of the subject's trading
                           accounts (hard delete); the value_* / valuation snapshot
                           stores carry no subject key (asset-level)
  pattern_discovery        discovered_patterns redacted (subject removed from affected
                           entities and evidence; patterns left with <2 entities and the
                           run records listing them hard deleted); legal hold skips
  venue_account_links      venue_account_links rows of the subject (hard delete); the
                           venue's own public activity is not Aether-held data
  propagation_runs         saved propagation runs that name the subject (hard delete)
  semantic_facts           canonical facts the subject performed, was acted for, or that
                           were about it (hard delete); rebuildable from erased Bronze
  agentic_observability_records  an agent subject's inboxes, messages (also by exact
                           sender/recipient), attachments, extracted entities, external
                           and brokerage accounts with budgets and portfolio snapshots,
                           x402 interactions with every lifecycle record (hard delete)
  financial_holdings_records cd_accounts owned by the subject and their positions,
                           orders, executions, balances and cash movements;
                           financial_connections with their stored keys;
                           cd_business_events, cd_identity_links, rwa_holders
                           (hard delete); cd_compliance_actions are legal retention
  agent_correlation_records correlation observations naming the subject and their key
                           index rows (hard delete); verdicts are legal retention
  agent_communication_records agent communication observations naming the subject
                           anywhere (sender, recipients, resolution) and their
                           captured bodies (hard delete)
  agent_session_records    agent sessions the subject imported (hard delete)
  agent_case_files         who a sealed case file was about, and releases to the subject's address
  agent_world_recipes      saved what-ifs that name the subject (hard delete)
  ai_visibility_records    buyer questions mined from a source the subject is named by
                           (``source_ref`` is a subject ref), removed from every
                           question set; answers and scores hold no subject data
  activity_session_episodes the subject's person-session episodes (subject
                           ``user:<id>``, kind ``activity_session``), their
                           episode_session_index rows and the episode_source_event_index
                           rows pointing at them (hard delete); legal hold skips
  subject_computed_results computed results whose subject is ``entity:<id>``
                           (active and superseded) and their restatement rows
                           (hard delete); legal hold skips
  intelligence_subject_findings risk_assessments and risk_signals (every source),
                           recommendations with their feedback, outcome_observations,
                           and fraud / fleet hypotheses, exploration snapshots and
                           external outcome events naming the subject anywhere
                           (deleted whole)
  agent_lineage_projection principal_agent_lineage + summary, clusters, nodes,
                           restatements, tenant-declared bindings and delegations naming
                           the subject (hard delete); Delegation vertices projected from
                           those grants tombstoned;
                           owner cleared on agent_configs; legal holds checked per affected
                           row and per deleted table. The rest is derived and rebuildable
                           from already-erased evidence
  silver_facts             every Silver fact table via the writer's introspected
                           schemas (typed columns and lake JSONB) — hard delete
  bronze_events            bronze_sdk_events: chain-preserving tombstone (+ re-pack
                           of externalized objects) and event_outbox payload
                           redaction; the hash chains still verify
"""

from __future__ import annotations

import csv
import io
import itertools
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Optional

from shared.common.common import NotFoundError
from shared.common.all_rows import ALL_ROWS
from shared.logger.logger import get_logger
from shared.privacy.named_people import event_names_sql, named_in_properties, named_people, properties_name_sql

logger = get_logger("aether.consent.erasure_planes")

# ── Component names (must match dsr_propagation.models.DSR_COMPONENTS) ───────

IDENTITY_ALIASES_COMPONENT = "identity_aliases"
IDENTITY_SUBJECTS_COMPONENT = "identity_subjects"
GRAPH_EDGES_COMPONENT = "graph_edges"
PROFILE360_COMPONENT = "profile360_snapshots"
FEATURE_ROWS_COMPONENT = "feature_rows"
TRAINING_DATASETS_COMPONENT = "training_datasets"
MODEL_ARTIFACTS_COMPONENT = "model_artifacts"
PREDICTION_BUFFERS_COMPONENT = "prediction_drift_buffers"
EXPORTS_COMPONENT = "exports"
AUDIT_EXPORTS_COMPONENT = "audit_exports"
CACHED_VIEWS_COMPONENT = "cached_tenant_views"
REPLAY_BUNDLES_COMPONENT = "replay_bundles"
REWARD_DECISIONS_COMPONENT = "reward_decisions"
CONNECTOR_RECORDS_COMPONENT = "connector_derived_records"
FINANCIAL_SNAPSHOTS_COMPONENT = "financial_value_snapshots"
SILVER_FACTS_COMPONENT = "silver_facts"
BRONZE_EVENTS_COMPONENT = "bronze_events"
WEB3_OBSERVATIONS_COMPONENT = "web3_observations"
X402_COMMERCE_COMPONENT = "x402_commerce"
RISK_POISONING_EVIDENCE_COMPONENT = "risk_poisoning_evidence"
RISK_INTERVENTION_RECORDS_COMPONENT = "risk_intervention_records"
SOCIAL_RELATIONSHIP_EVIDENCE_COMPONENT = "social_relationship_evidence_events"
AGENT_LINEAGE_COMPONENT = "agent_lineage_projection"
PATTERN_DISCOVERY_COMPONENT = "pattern_discovery"
VENUE_ACCOUNT_LINKS_COMPONENT = "venue_account_links"
PROPAGATION_RUNS_COMPONENT = "propagation_runs"
SEMANTIC_FACTS_COMPONENT = "semantic_facts"
AGENTIC_OBSERVABILITY_COMPONENT = "agentic_observability_records"
FINANCIAL_HOLDINGS_COMPONENT = "financial_holdings_records"
AGENT_CORRELATION_COMPONENT = "agent_correlation_records"
AGENT_COMMUNICATION_COMPONENT = "agent_communication_records"
AGENT_SESSION_COMPONENT = "agent_session_records"
AGENT_CASE_FILE_COMPONENT = "agent_case_files"
AGENT_WORLD_RECIPE_COMPONENT = "agent_world_recipes"
AI_VISIBILITY_COMPONENT = "ai_visibility_records"
WORK_EVIDENCE_COMPONENT = "work_evidence_records"
INTELLIGENCE_FINDINGS_COMPONENT = "intelligence_subject_findings"
ACTIVITY_SESSION_EPISODES_COMPONENT = "activity_session_episodes"
SUBJECT_COMPUTED_RESULTS_COMPONENT = "subject_computed_results"
SUBJECT_APP_STATE_COMPONENT = "subject_app_state"
AUDIT_SUBJECT_PSEUDONYMS_COMPONENT = "audit_subject_pseudonyms"

ERASURE_ACTOR = "dsr_erasure_job"
ERASURE_REASON = "dsr_erasure"

# Export types whose artifacts are audit exports (the ``/v1/audit/exports``
# reader behind the canonical ``audit_log`` exporter).
AUDIT_EXPORT_TYPES = frozenset({"audit_log"})

# Policy pointers recorded as ``policy_decision_id`` evidence.
POLICY_REWARD_RETENTION = "storage_policy:reward_eligibility_decisions:legal/preserve"
POLICY_NO_TRAINING_STORE = "dsr_policy:training_datasets:offline_ml_plane"
POLICY_NO_MODEL_STORE = "dsr_policy:model_artifacts:offline_ml_plane"

# Artifact-index kinds that mark an offline ML artifact embedding the subject.
TRAINING_DATASET_KINDS = frozenset({"training_dataset", "training_datasets"})
MODEL_ARTIFACT_KINDS = frozenset({"model_artifact", "model_artifacts"})

_PAGE = 500


# ═══════════════════════════════════════════════════════════════════════════
# Receipts + subject
# ═══════════════════════════════════════════════════════════════════════════


@dataclass
class Receipt:
    """One component's evidence, marked verbatim by the erasure job."""

    status: str = "completed"
    records_impacted: int = 0
    artifacts_impacted: int = 0
    requires_retrain: bool = False
    requires_recompute: bool = False
    policy_decision_id: Optional[str] = None
    blocked_reason: Optional[str] = None
    detail: dict[str, int] = field(default_factory=dict)

    def evidence(self) -> dict[str, Any]:
        """The ``mark_step`` evidence kwargs (``detail`` is log-only)."""
        out: dict[str, Any] = {
            "records_impacted": int(self.records_impacted),
            "artifacts_impacted": int(self.artifacts_impacted),
            "requires_retrain": bool(self.requires_retrain),
            "requires_recompute": bool(self.requires_recompute),
        }
        if self.policy_decision_id:
            out["policy_decision_id"] = self.policy_decision_id
        if self.blocked_reason:
            out["blocked_reason"] = self.blocked_reason
        return out


@dataclass(frozen=True)
class ErasureSubject:
    """Every identifier that names one data subject within one tenant."""

    tenant_id: str
    user_id: str
    anonymous_id: Optional[str] = None
    entity_ids: frozenset[str] = frozenset()
    #: Source refs bound to an erased canonical agent. Facts hold these rather than the
    #: canonical id, so without them a rebuild would map the survivors back to the subject.
    source_refs: frozenset[str] = frozenset()

    @property
    def refs(self) -> frozenset[str]:
        """user_id + anonymous_id + resolved canonical entity ids + bound source refs."""
        refs = set(self.entity_ids) | set(self.source_refs) | {self.user_id}
        if self.anonymous_id:
            refs.add(self.anonymous_id)
        return frozenset(r for r in refs if r)

    @property
    def entity_refs(self) -> frozenset[str]:
        """Identifiers usable as an entity key (user_id + canonical ids)."""
        return frozenset(r for r in (set(self.entity_ids) | {self.user_id}) if r)


async def _bound_agent_source_refs(tenant_id: str, entity_ids: Iterable[str]) -> frozenset[str]:
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    repo = AgentDeploymentIdentityBindingRepository()
    found: set[str] = set()
    for entity_id in sorted(entity_ids):
        offset = 0
        while True:
            page = await repo.find_many(
                filters={"tenant_id": tenant_id, "canonical_agent_entity_id": entity_id}, limit=500, offset=offset,
            )
            found.update(
                str(row["source_agent_ref"]) for row in page
                if row.get("tenant_id") == tenant_id and row.get("source_agent_ref")
            )
            if len(page) < 500:
                break
            offset += 500
    return frozenset(found)


async def subject_alias_keys(
    tenant_id: str, user_id: str, anonymous_id: Optional[str] = None, *, repository: Any = None,
) -> dict[str, frozenset[str]]:
    """Every ``alias_value_hash`` the resolver may have stored for these ids.

    The resolver keys a ``user_id`` alias by a tenant-scoped hash of
    ``<namespace>:<user_id>`` (``tenant:<tenant>``, each ``site:<site>`` the
    id was seen under, or the bare id), and an ``anonymous_id`` alias by the
    namespaced raw value. Older rows hold the raw value. Erasure has to match
    all of them: matching only the raw value finds nothing for current rows.
    """
    from identity.identity.profile_identity import (
        _namespaces_for_sdk_user,
        _repository,
        _scoped_user_id,
        _user_id_hash,
    )

    repo = _repository(repository)
    namespaces = await _namespaces_for_sdk_user(repo, tenant_id, user_id) if user_id else set()
    namespaces |= {f"tenant:{tenant_id}", ""}
    user_keys = {user_id} if user_id else set()
    if user_id:
        user_keys |= {_user_id_hash(tenant_id, _scoped_user_id(ns, user_id)) for ns in namespaces}
    anon_keys = set()
    if anonymous_id:
        anon_keys = {anonymous_id} | {_scoped_user_id(ns, anonymous_id) for ns in namespaces}
    return {"user_id": frozenset(k for k in user_keys if k),
            "anonymous_id": frozenset(k for k in anon_keys if k)}


async def resolve_subject(
    tenant_id: str, user_id: str, anonymous_id: Optional[str] = None,
) -> ErasureSubject:
    """Resolve the subject's canonical entity ids from the identity plane.

    * owners of the ``user_id`` alias (under every key the resolver stores it
      by: see :func:`subject_alias_keys`) are the subject;
    * owners of the ``anonymous_id`` alias are included ONLY when that entity
      carries no ``user_id`` alias for a DIFFERENT user — a shared device that
      resolved to another identified person is never erased as this subject;
    * merge tombstones (``identity_subjects.merged_into_entity_id``) folded into
      any resolved entity are the subject's pre-merge fragments (bounded walk).

    Read-only and tenant-scoped; revoked aliases still count (erasure must reach
    them too).
    """
    from identity.identity.repository import IdentityResolutionRepository

    repo = IdentityResolutionRepository()
    entities: set[str] = set()

    async def _owners(alias_type: str, value: str) -> set[str]:
        rows = await repo._aliases.find_many(  # noqa: SLF001 — erasure reads raw rows
            filters={
                "tenant_id": tenant_id,
                "alias_type": alias_type,
                "alias_value_hash": value,
            },
            limit=_PAGE,
        )
        return {r["canonical_entity_id"] for r in rows if r.get("canonical_entity_id")}

    keys = await subject_alias_keys(tenant_id, user_id, anonymous_id, repository=repo)
    for key in sorted(keys["user_id"]):
        entities |= await _owners("user_id", key)
    if anonymous_id:
        anon_owners: set[str] = set()
        for key in sorted(keys["anonymous_id"]):
            anon_owners |= await _owners("anonymous_id", key)
        for entity in sorted(anon_owners):
            user_aliases = await repo._aliases.find_many(  # noqa: SLF001
                filters={
                    "tenant_id": tenant_id,
                    "canonical_entity_id": entity,
                    "alias_type": "user_id",
                },
                limit=_PAGE,
            )
            if any(a.get("alias_value_hash") not in ({None, ""} | set(keys["user_id"]))
                   for a in user_aliases):
                continue  # another identified person's entity — not this subject
            entities.add(entity)

    frontier = set(entities)
    for _ in range(10):  # merge tombstones folded into the subject's entities
        found: set[str] = set()
        for entity in frontier:
            rows = await repo._subjects.find_many(  # noqa: SLF001
                filters={"tenant_id": tenant_id, "merged_into_entity_id": entity},
                limit=_PAGE,
            )
            found |= {r["canonical_entity_id"] for r in rows if r.get("canonical_entity_id")}
        found -= entities
        if not found:
            break
        entities |= found
        frontier = found
    return ErasureSubject(
        tenant_id=tenant_id,
        user_id=user_id,
        anonymous_id=anonymous_id or None,
        entity_ids=frozenset(entities),
        source_refs=await _bound_agent_source_refs(tenant_id, entities),
    )


async def _delete_where(repo: Any, tenant_id: str, fields: Iterable[str], values: Iterable[str]) -> int:
    """Tenant-scoped hard delete of ``repo`` rows whose any ``field`` ∈ ``values``."""
    values = list(values)
    total = 0
    for name in fields:
        total += await repo.delete_for_tenant_where(tenant_id, name, values)
    return total


# ═══════════════════════════════════════════════════════════════════════════
# Identity plane — identity_aliases / identity_subjects / graph_edges
# ═══════════════════════════════════════════════════════════════════════════


class ErasureTombstoneNotRecorded(RuntimeError):
    """The ledger did not durably record an erasure tombstone; the plane must retry."""


async def _tombstone_subject_vertices(tenant_id: str, vertex_ids: Iterable[str]) -> int:
    """Tombstone the subject's own graph vertices and verify the ledger recorded it.

    The ledger tombstone (``node_tombstoned``, reason ``dsr_erasure``) is what
    ``graph_history_replay`` reads to serve history as structure only: earlier
    versions stay in the preserved ledger, but their personal payload is hidden
    from every reconstruction. Ledgered history can exist even while the global
    gateway mode is ``off`` (some writers force ``shadow``), so the tombstone is
    written with ``mode_override="shadow"`` in every rollout mode and its ledger
    row is verified; a tombstone the ledger did not record raises
    :class:`ErasureTombstoneNotRecorded` so the erasure job retries.

    A graph upsert merges properties, so each personal property is blanked by
    name; structural properties (ids, type, times) stay. Only vertices whose
    tenant property equals ``tenant_id`` are touched. A vertex that already has
    a recorded tombstone is skipped; one that was blanked by an earlier run but
    never recorded is tombstoned again, so a retry repairs it.
    """
    from graph.temporal360.history_replay import ERASURE_REASON as HISTORY_ERASURE_REASON
    from graph.temporal360.history_replay import STRUCTURAL_PROPERTIES, ErasureIndex
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
    from shared.graph.graph import Vertex, get_graph_client, tenant_of
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import vertex_intent

    client = get_graph_client()
    ledger = GraphMutationLedgerRepository()
    gateway = GraphMutationGateway(graph_client=client, ledger=ledger)
    recorded = ErasureIndex.from_rows(
        await ledger.list_erasure_records(tenant_id, HISTORY_ERASURE_REASON)
    ).vertices
    tombstoned = 0
    for vertex_id in sorted(vertex_ids):
        if vertex_id in recorded:
            continue
        vertex = await client.get_vertex(vertex_id)
        if vertex is None or str(tenant_of(vertex.properties) or "") != tenant_id:
            continue
        blanked = {
            key: (value if key in STRUCTURAL_PROPERTIES else None)
            for key, value in vertex.properties.items()
        }
        blanked["erased"] = True
        outcome = await gateway.apply(vertex_intent(
            Vertex(vertex_type=vertex.vertex_type, vertex_id=vertex_id, properties=blanked),
            operation="node_tombstoned",
            tenant_id=tenant_id,
            actor_id=ERASURE_ACTOR,
            reason_code=ERASURE_REASON,
            idempotency_key=f"dsr_erasure:{tenant_id}:{vertex_id}",
        ), mode_override="shadow")
        if not (outcome.ledger_recorded or outcome.deduplicated):
            raise ErasureTombstoneNotRecorded(
                f"erasure tombstone for a subject vertex was not recorded (tenant {tenant_id})"
            )
        tombstoned += 1
    return tombstoned


async def _delete_unlinked_aliases(repo: Any, tenant_id: str, alias_type: str,
                                   values: Iterable[str]) -> int:
    """Delete alias rows of ``alias_type`` with one of ``values`` that no entity owns."""
    deleted = 0
    for value in sorted(set(values)):
        rows = await repo._aliases.find_many(  # noqa: SLF001
            filters={"tenant_id": tenant_id, "alias_type": alias_type, "alias_value_hash": value},
            limit=_PAGE,
        )
        for row in rows:
            if row.get("tenant_id") == tenant_id and not row.get("canonical_entity_id") and row.get("id"):
                await repo._aliases.delete(row["id"])  # noqa: SLF001
                deleted += 1
    return deleted


async def erase_identity_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's identity-resolution rows + revoke graph edges.

    Append-only identity audit (``identity_merge_events``,
    ``identity_split_events``, ``identity_resolution_audit``) and the graph
    mutation ledger / fact versions are storage-policy ``preserve`` and are NOT
    erased here — they are the lawful audit trail of what the resolver did.
    """
    from repositories.repos import EntityRepository, IdentityClusterRepository
    from identity.identity.repository import IdentityResolutionRepository

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)
    repo = IdentityResolutionRepository()
    keys = await subject_alias_keys(tenant, subject.user_id, subject.anonymous_id, repository=repo)
    # The raw ids (older rows and un-hashed signal observations) plus every
    # stored alias key, so a row never linked to a resolved entity is reached too.
    direct = sorted({subject.user_id} | set(keys["user_id"])) if subject.user_id else []

    # Aliases/observations owned by the subject's entities, plus the
    # user_id / anonymous_id alias and signal rows themselves (by every stored
    # key) even when an alias was never linked to a resolved entity.
    alias_count = await _delete_where(
        repo._aliases, tenant, ["canonical_entity_id"], ids  # noqa: SLF001
    )
    alias_count += await _delete_where(
        repo._aliases, tenant, ["alias_value_hash"], direct  # noqa: SLF001
    )
    # An anonymous id may be a shared device another identified person also
    # resolved through: only its unlinked alias rows go here (the subject's own
    # were removed with its entities above).
    alias_count += await _delete_unlinked_aliases(repo, tenant, "anonymous_id", keys["anonymous_id"])
    observations = await _delete_where(
        repo._observations, tenant, ["canonical_entity_id"], ids  # noqa: SLF001
    )
    observations += await _delete_where(
        repo._observations, tenant, ["signal_value_hash"],  # noqa: SLF001
        sorted(set(direct) | ({subject.anonymous_id} if subject.anonymous_id else set())),
    )

    subjects = await _delete_where(repo._subjects, tenant, ["canonical_entity_id"], ids)  # noqa: SLF001
    clusters_v2 = await _delete_where(repo._clusters, tenant, ["canonical_entity_id"], ids)  # noqa: SLF001
    legacy_clusters = await _delete_where(IdentityClusterRepository(), tenant, ["entity_id"], ids)
    entities = await _delete_where(EntityRepository(), tenant, ["entity_id"], ids)
    # WO-15: which tenant surfaces each erased entity spanned.
    from tenancy.surfaces.identity_gate import EntitySurfaceRepository

    entity_surfaces = await _delete_where(EntitySurfaceRepository(), tenant, ["canonical_entity_id"], ids)

    identity_edges = await _delete_where(
        repo._edges, tenant, ["source_entity_id", "target_entity_id"], ids  # noqa: SLF001
    )
    from shared.graph.graph import user_vertex_id

    subject_vertices = set(subject.refs) | {user_vertex_id(tenant, subject.user_id)}
    # Reported-party vertices (trading observability, derivatives accounts) name a
    # person ``entity:human:<ref>`` and an agent ``agent:<ref>``. Those ids are not
    # tenant-scoped, so only their incident edges are revoked here (the revocation
    # binds the tenant); the shared vertices themselves are not tombstoned.
    party_vertices = {f"{prefix}{ref}" for ref in subject.refs
                      for prefix in ("entity:human:", "agent:")}
    graph_revoked = await _revoke_graph_edges(tenant, subject_vertices | party_vertices)
    graph_tombstoned = await _tombstone_subject_vertices(tenant, subject_vertices)
    history_checkpoints = await _purge_history_checkpoints(tenant)
    # The DSR subject index maps the subject's refs to record ids; once every
    # plane has run it only says the subject existed.
    from governance.dsr_propagation.indexes import DSRSubjectIndexRepository

    subject_index = await _delete_where(
        DSRSubjectIndexRepository(), tenant, ["subject_ref"], sorted(subject.refs))

    return {
        IDENTITY_ALIASES_COMPONENT: Receipt(
            records_impacted=alias_count + observations,
            detail={"identity_aliases": alias_count,
                    "identity_signal_observations": observations},
        ),
        IDENTITY_SUBJECTS_COMPONENT: Receipt(
            records_impacted=(subjects + clusters_v2 + legacy_clusters + entities
                              + subject_index + entity_surfaces),
            detail={"identity_subjects": subjects, "identity_clusters_v2": clusters_v2,
                    "identity_clusters": legacy_clusters, "entities": entities,
                    "identity_entity_surfaces": entity_surfaces,
                    "dsr_subject_index": subject_index},
        ),
        GRAPH_EDGES_COMPONENT: Receipt(
            records_impacted=identity_edges + graph_revoked,
            detail={"identity_edges": identity_edges, "graph_edges_revoked": graph_revoked,
                    "graph_vertices_tombstoned": graph_tombstoned,
                    "graph_history_checkpoints_deleted": history_checkpoints},
        ),
    }


async def _purge_history_checkpoints(tenant_id: str) -> int:
    """Delete the tenant's graph history checkpoints (C2).

    A checkpoint is a raw replay snapshot, so after an erasure it could still
    hold the subject's payload. Deleting every checkpoint for the tenant is
    cheap (they are rebuilt from the ledger) and guarantees none outlives it.
    """
    from graph.temporal360.history_checkpoints import HistoryCheckpointStore

    return await HistoryCheckpointStore().delete_tenant(tenant_id)


async def _revoke_graph_edges(tenant_id: str, vertex_ids: Iterable[str]) -> int:
    """Soft-revoke every active graph edge incident to the subject's vertices.

    Goes through ``GraphMutationGateway`` (``edge_tombstoned``) so the ledger
    records the erasure; only edges whose tenant property equals ``tenant_id``
    are touched. Idempotent: revoked edges are excluded from ``get_edges``.
    """
    from shared.graph.graph import get_graph_client, tenant_of
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import revocation_intent

    client = get_graph_client()
    gateway = GraphMutationGateway(graph_client=client)
    revoked = 0
    seen: set[tuple[str, str, str]] = set()
    for vertex_id in sorted(vertex_ids):
        edges = await client.get_edges(vertex_id, direction="both")
        for edge in edges:
            if str(tenant_of(edge.properties) or "") != tenant_id:
                continue
            key = (edge.from_vertex_id, edge.to_vertex_id, edge.edge_type)
            if key in seen:
                continue
            seen.add(key)
            await gateway.apply(revocation_intent(
                from_vertex_id=edge.from_vertex_id,
                to_vertex_id=edge.to_vertex_id,
                edge_type=edge.edge_type,
                reason=ERASURE_REASON,
                tenant_id=tenant_id,
                operation="edge_tombstoned",
                actor_id=ERASURE_ACTOR,
                subject_kind="entity",
                subject_id=vertex_id,
                reason_code=ERASURE_REASON,
            # Ledgered in every rollout mode: history redaction reads this row.
            ), mode_override="shadow")
            revoked += 1
    return revoked


# ═══════════════════════════════════════════════════════════════════════════
# Profile 360 snapshots
# ═══════════════════════════════════════════════════════════════════════════


async def erase_profile360_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the Profile 360 snapshot and prediction stores for the subject.

    ``profiles`` (the identity profile row, keyed ``{tenant}:{user id}``), the derived
    ``behavior_profiles`` snapshot (keyed by entity id) and the cross-journey
    ``journey_chains`` memory, and governed ``profile_prediction_outputs`` are
    exact tenant/entity stores. Prediction output deletion honors its storage
    legal holds; provenance remains append-only unless a DSR requires erasure.
    """
    from repositories.repos import (
        BehaviorProfileRepository,
        JourneyChainRepository,
        _ProfileStore,
        tenant_record_id,
    )

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)
    profiles = await _delete_where(
        _ProfileStore(), tenant, ["id"], [tenant_record_id(tenant, i) for i in ids],
    )
    behavior = await _delete_where(BehaviorProfileRepository(), tenant, ["entity_id"], ids)
    chains = await _delete_where(JourneyChainRepository(), tenant, ["entity_id"], ids)
    from shared.storage.lifecycle import StorageLifecycle
    from identity.profile.prediction_authority import ProfilePredictionOutputRepository

    lifecycle = StorageLifecycle()
    held = None
    for entity_id in ids:
        held = await lifecycle.active_hold(
            tenant, "profile_prediction_outputs", entity_id
        )
        if held is not None:
            break
    prediction_outputs = 0
    if held is None:
        prediction_outputs = await ProfilePredictionOutputRepository().delete_for_tenant_where(
            tenant, "entity_id", ids
        )

    status = "skipped_legal_hold" if held is not None else "completed"
    detail = {
        "profiles": profiles,
        "behavior_profiles": behavior,
        "journey_chains": chains,
    }
    if held is not None:
        detail["profile_prediction_outputs_skipped_legal_hold"] = 1
    else:
        detail["profile_prediction_outputs"] = prediction_outputs
    return {
        PROFILE360_COMPONENT: Receipt(
            status=status,
            records_impacted=profiles + behavior + chains + prediction_outputs,
            policy_decision_id=(
                f"storage_legal_hold:{held.get('hold_id')}" if held is not None else None
            ),
            blocked_reason=(
                str(held.get("reason") or "legal hold") if held is not None else None
            ),
            detail=detail,
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Feature rows (lake Gold) + ML planes
# ═══════════════════════════════════════════════════════════════════════════

# Gold tables owned by the semantic plane (erased by SemanticIntelligenceService
# under the semantic components) — never a lake feature row.
_SEMANTIC_GOLD_PREFIXES = (
    "gold_entity_semantic", "gold_entity_sentiment", "gold_relationship_",
    "gold_campaign_semantic", "gold_campaign_sentiment", "gold_narrative",
    "gold_semantic", "gold_agent_alignment",
)


async def _jsonb_lake_tables(prefix: str) -> list[str]:
    """JSONB-mode lake tables named ``<prefix>*`` (``id``/``data``/``tenant_id``).

    Local: the shared in-memory BaseRepository stores; PostgreSQL: the
    information_schema (tables that carry a ``data`` jsonb column).
    """
    from repositories.repos import _IN_MEMORY_STORES, get_pool

    pool = await get_pool()
    if pool is None:
        return sorted(t for t in _IN_MEMORY_STORES if t.startswith(prefix))
    rows = await pool.fetch(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name LIKE $1 "
        "AND column_name = 'data' AND data_type = 'jsonb'",
        prefix.replace("_", "\\_") + "%",
    )
    tables = {r["table_name"] for r in rows}
    with_tenant = await pool.fetch(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = ANY($1::text[]) "
        "AND column_name = 'tenant_id'",
        sorted(tables),
    )
    return sorted(r["table_name"] for r in with_tenant)


def _lake_table(table: str) -> Any:
    """A JSONB ``BaseRepository`` bound to one discovered lake table."""
    from repositories.repos import BaseRepository

    class _LakeTableRepository(BaseRepository):
        pass

    return _LakeTableRepository(table)


async def erase_feature_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's per-entity Gold feature rows + feature cache.

    Lake Gold (``repositories.lake.GoldRepository`` → ``gold_<domain>``) is the
    backend's ML-ready feature store: one row per (tenant, metric, entity). Rows
    whose ``entity_id`` names the subject are deleted in every discovered Gold
    table (semantic-owned Gold tables excluded — the semantic plane owns them).
    ``detail['training_eligible']`` counts deleted rows flagged
    ``model_training_eligible`` — the evidence the ML planes read.
    The ML serving feature cache (``features:{tenant}:{entity}``) is dropped
    and reported as ``artifacts_impacted``.
    """
    from repositories.repos import get_pool

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)
    deleted = 0
    eligible = 0
    detail: dict[str, int] = {}
    pool = await get_pool()
    for table in await _jsonb_lake_tables("gold_"):
        if table.startswith(_SEMANTIC_GOLD_PREFIXES):
            continue
        repo = _lake_table(table)
        if pool is None:
            eligible += sum(
                1 for row in repo._store.values()  # noqa: SLF001
                if row.get("tenant_id") == tenant
                and str(row.get("entity_id")) in ids
                and row.get("model_training_eligible")
            )
        else:
            eligible += int(await pool.fetchval(
                f"SELECT COUNT(*) FROM {table} WHERE tenant_id = $1 "
                "AND data->>'entity_id' = ANY($2::text[]) "
                "AND COALESCE(data->>'model_training_eligible', 'false') = 'true'",
                tenant, ids,
            ) or 0)
        n = await repo.delete_for_tenant_where(tenant, "entity_id", ids)
        if n:
            detail[table] = n
        deleted += n

    cache_keys = 0
    from dependencies.providers import get_registry
    from shared.cache.cache import CacheKey

    cache = get_registry().cache
    for ref in ids:
        key = CacheKey.custom(f"features:{tenant}:{ref}")
        if await cache.exists(key):
            await cache.delete(key)
            cache_keys += 1
    detail["training_eligible"] = eligible
    return {
        FEATURE_ROWS_COMPONENT: Receipt(
            records_impacted=deleted, artifacts_impacted=cache_keys, detail=detail,
        ),
    }


async def assess_ml_artifact_plane(
    subject: ErasureSubject, training_eligible_erased: int,
) -> dict[str, Receipt]:
    """Account for training datasets and model artifacts (no backend store).

    The backend holds neither training dataset bytes nor model artifacts: the
    offline ``services/ml`` pipeline trains from parquet at ``data_path`` / S3
    and writes artifacts under ``AETHER_MODEL_ARTIFACT_DIR``. The backend's
    register of derived artifacts embedding a subject is ``dsr_artifact_index``
    (``ArtifactIndex``). Evidence:

    * indexed training-dataset / model artifacts naming the subject →
      ``requires_manual_review`` + ``requires_retrain`` + ``artifacts_impacted``
      (the offline bytes cannot be purged from here — an operator rebuilds);
    * otherwise ``completed`` with a zero receipt; ``requires_retrain`` is set
      when the subject had training-eligible Gold rows (erased by
      ``feature_rows``), because a dataset built from them must be rebuilt.
    """
    from governance.dsr_propagation.indexes import ArtifactIndex

    index = ArtifactIndex()
    artifacts: dict[str, str] = {}
    for ref in sorted(subject.refs):
        for row in await index.artifacts_for_subject(subject.tenant_id, ref):
            artifacts[row["artifact_id"]] = row.get("kind", "")
    datasets = sorted(a for a, k in artifacts.items() if k in TRAINING_DATASET_KINDS)
    models = sorted(a for a, k in artifacts.items() if k in MODEL_ARTIFACT_KINDS)
    retrain = training_eligible_erased > 0

    def _receipt(hits: list[str], policy: str, records: int) -> Receipt:
        if hits:
            return Receipt(
                status="requires_manual_review",
                records_impacted=records,
                artifacts_impacted=len(hits),
                requires_retrain=True,
                policy_decision_id=policy,
            )
        return Receipt(
            records_impacted=records,
            requires_retrain=retrain,
            policy_decision_id=policy,
        )

    return {
        TRAINING_DATASETS_COMPONENT: _receipt(
            datasets, POLICY_NO_TRAINING_STORE, training_eligible_erased,
        ),
        MODEL_ARTIFACTS_COMPONENT: _receipt(models, POLICY_NO_MODEL_STORE, 0),
    }


def _model_ids() -> list[str]:
    """Canonical model ids from the ML model registry (``common.model_registry``).

    The image puts ``services/ml/common`` on the path as ``common``; a checkout
    without it loads the same file by path. Raises when neither is available —
    the prediction cache cannot be enumerated, so the plane must fail (retry)
    rather than report a zero it cannot prove.
    """
    try:
        from common.model_registry import list_models  # type: ignore[import-not-found]
    except ImportError:
        import importlib.util
        import sys
        from pathlib import Path

        name = "_dsr_ml_model_registry"
        module = sys.modules.get(name)
        if module is None:
            path = Path(__file__).resolve().parents[3] / "ml" / "common" / "model_registry.py"
            if not path.exists():
                raise RuntimeError(
                    "ML model registry unavailable; cannot enumerate the prediction cache"
                )
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
            sys.modules[name] = module  # dataclasses resolve their module by name
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        list_models = module.list_models
    return sorted({m.model_id for m in list_models()})


async def erase_prediction_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Drop every cached prediction for the subject's entities.

    ``/v1/ml/predict`` caches ``aether:ml:prediction:{model}:{entity}[:{ver}:{hash}]``
    (TTL 15 min). These are the only backend-resident per-subject prediction
    buffers; drift monitoring (``services/ml/monitoring``) consumes offline
    DataFrames and keeps no backend buffer. Both key shapes are removed per
    (model, entity) — the exact key and the ``:``-delimited versioned prefix,
    never a bare prefix that could match another entity id.
    """
    from dependencies.providers import get_registry
    from shared.cache.cache import CacheKey

    cache = get_registry().cache
    removed = 0
    for model_id in _model_ids():
        for ref in sorted(subject.entity_refs):
            key = CacheKey.prediction(model_id, ref)
            if await cache.exists(key):
                await cache.delete(key)
                removed += 1
            removed += int(await cache.delete_pattern(f"{key}:*") or 0)
    return {PREDICTION_BUFFERS_COMPONENT: Receipt(records_impacted=removed)}


# ═══════════════════════════════════════════════════════════════════════════
# Exports / audit exports
# ═══════════════════════════════════════════════════════════════════════════


def _scalar_values(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _scalar_values(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _scalar_values(v)
    elif value is not None:
        yield str(value)


def _artifact_values(content: bytes, content_type: str) -> Optional[set[str]]:
    """Every scalar cell/value in an export artifact, or ``None`` if unreadable."""
    ctype = (content_type or "").lower()
    try:
        if "parquet" in ctype:
            import pyarrow.parquet as pq  # optional extra

            rows = pq.read_table(io.BytesIO(content)).to_pylist()
            return set(_scalar_values(rows))
        text = content.decode("utf-8")
        if "csv" in ctype:
            return {cell for row in csv.reader(io.StringIO(text)) for cell in row}
        if "ndjson" in ctype:
            return {
                v for line in text.splitlines() if line.strip()
                for v in _scalar_values(json.loads(line))
            }
        return set(_scalar_values(json.loads(text)))
    except Exception:  # noqa: BLE001 — undecodable → caller treats conservatively
        return None


async def erase_export_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Purge every live export artifact whose rows name the subject.

    Each non-deleted artifact of the tenant is decoded (json / ndjson / csv /
    parquet) and purged when any value EQUALS a subject identifier (exact
    match — never a substring, so a short id cannot match another subject's
    value). An artifact that cannot be decoded is purged conservatively (it is
    a regenerable, 7-day derived copy), and so is an expired one. Purge = ``soft_delete`` (content NULLed,
    checksummed tombstone kept); a Data Exchange egress mirror of a purged
    artifact has its object deleted and its envelope row tombstoned.
    ``audit_log`` artifacts are receipted under ``audit_exports``; the audit
    ledger they were read from is storage-policy ``preserve`` and untouched.
    """
    from repositories.artifacts import get_artifact_repository

    tenant = subject.tenant_id
    refs = set(subject.refs)
    repo = get_artifact_repository()
    candidates: list[dict] = []
    offset = 0
    while True:
        page = await repo.list_for_tenant(tenant, limit=200, offset=offset)
        candidates.extend(page)
        if len(page) < 200:
            break
        offset += 200

    purged: dict[str, list[str]] = {EXPORTS_COMPONENT: [], AUDIT_EXPORTS_COMPONENT: []}
    for meta in candidates:
        if meta.get("deleted_at"):
            continue
        try:
            meta, content = await repo.get_content(tenant, meta["id"])
            values = _artifact_values(content, meta.get("content_type", ""))
        except NotFoundError:
            # Expired: no longer readable, but its bytes stay until the sweep.
            values = None
        if values is not None and not (values & refs):
            continue
        await repo.soft_delete(tenant, meta["id"])
        component = (
            AUDIT_EXPORTS_COMPONENT
            if meta.get("export_type") in AUDIT_EXPORT_TYPES
            else EXPORTS_COMPONENT
        )
        purged[component].append(meta["id"])

    mirrors = await _purge_egress_mirrors(
        tenant, set(purged[EXPORTS_COMPONENT]) | set(purged[AUDIT_EXPORTS_COMPONENT])
    )
    return {
        EXPORTS_COMPONENT: Receipt(
            artifacts_impacted=len(purged[EXPORTS_COMPONENT]),
            records_impacted=mirrors.get(EXPORTS_COMPONENT, 0),
        ),
        AUDIT_EXPORTS_COMPONENT: Receipt(
            artifacts_impacted=len(purged[AUDIT_EXPORTS_COMPONENT]),
            records_impacted=mirrors.get(AUDIT_EXPORTS_COMPONENT, 0),
        ),
    }


async def _purge_egress_mirrors(tenant_id: str, artifact_ids: set[str]) -> dict[str, int]:
    """Delete Data Exchange egress mirrors of purged canonical artifacts."""
    if not artifact_ids:
        return {}
    from repositories.data_artifacts import get_data_artifact_repository
    from shared.storage.object_store import get_object_store

    repo = get_data_artifact_repository()
    rows: list[dict] = []
    offset = 0
    while True:
        page = await repo.list_for_tenant(
            tenant_id, limit=200, offset=offset, direction="egress", status="available",
        )
        rows.extend(page)
        if len(page) < 200:
            break
        offset += 200
    store = None
    removed = 0
    for row in rows:
        meta = row.get("source_or_destination") or {}
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except ValueError:
                meta = {}
        if meta.get("canonical_artifact_id") not in artifact_ids:
            continue
        store = store or get_object_store()
        if row.get("object_key"):
            store.delete(row["object_key"])
        await repo.mark_deleted(tenant_id, row["artifact_id"])
        removed += 1
    return {EXPORTS_COMPONENT: removed} if removed else {}


# ═══════════════════════════════════════════════════════════════════════════
# Cached tenant views
# ═══════════════════════════════════════════════════════════════════════════


async def erase_cached_views_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Drop every cache that can serve a view built over the subject's data.

    Tenant-wide read caches (graph query / facet / replay results, analytics
    query results) are dropped by ``:``-delimited tenant prefix — they aggregate
    many subjects and cannot be filtered, so the whole tenant scope is rebuilt
    on the next read. Subject-keyed caches (identity profile, consent state)
    are deleted by exact key. Every count is the cache backend's own.
    """
    from dependencies.providers import get_registry
    from repositories.repos import analytics_query_cache_pattern
    from shared.cache.cache import CacheKey

    cache = get_registry().cache
    tenant = subject.tenant_id
    removed = 0
    for pattern in (
        f"aether:graph:query:{tenant}:*",
        f"aether:graph:facets:{tenant}:*",
        f"aether:graph:replay:{tenant}:*",
        analytics_query_cache_pattern(tenant),
    ):
        removed += int(await cache.delete_pattern(pattern) or 0)
    for ref in sorted(subject.refs):
        for key in (CacheKey.profile(tenant, ref), CacheKey.consent(tenant, ref)):
            if await cache.exists(key):
                await cache.delete(key)
                removed += 1
    return {CACHED_VIEWS_COMPONENT: Receipt(records_impacted=removed)}


# ═══════════════════════════════════════════════════════════════════════════
# Replay bundles (event envelopes)
# ═══════════════════════════════════════════════════════════════════════════


def _envelope_names_subject(envelope: dict, refs: set[str]) -> bool:
    subject = envelope.get("subject") or {}
    if isinstance(subject, dict) and str(subject.get("id") or "") in refs:
        return True
    payload = envelope.get("payload") or {}
    if isinstance(payload, dict):
        for key in ("user_id", "userId", "anonymous_id", "anonymousId",
                    "entity_id", "profile_id"):
            if str(payload.get(key) or "") in refs:
                return True
    return False


async def erase_replay_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's replayable event envelopes.

    ``event_envelopes`` (storage policy ``hard_delete``) is the replay source:
    each envelope names its tenant in ``tenantId`` and the subject in
    ``subject.id`` and/or payload identifiers. Matching envelopes are deleted
    and evicted from the replay router's process-local hot cache.
    """
    from repositories.repos import EventEnvelopeRepository

    tenant = subject.tenant_id
    refs = set(subject.refs)
    repo = EventEnvelopeRepository()
    doomed: list[str] = []
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenantId": tenant}, limit=_PAGE, offset=offset)
        doomed.extend(
            str(e["id"]) for e in page
            if e.get("tenantId") == tenant and _envelope_names_subject(e, refs)
        )
        if len(page) < _PAGE:
            break
        offset += _PAGE
    deleted = 0
    for envelope_id in doomed:
        if await repo.delete(envelope_id):
            deleted += 1
    try:
        from ingestion.events import routes as event_routes

        for envelope_id in doomed:
            event_routes._EVENTS.pop(envelope_id, None)  # noqa: SLF001
    except Exception:  # noqa: BLE001 — the hot cache is best-effort, process-local
        pass
    return {REPLAY_BUNDLES_COMPONENT: Receipt(records_impacted=deleted)}


# ═══════════════════════════════════════════════════════════════════════════
# Reward decisions (legal retention)
# ═══════════════════════════════════════════════════════════════════════════


async def assess_reward_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Account for the subject's reward eligibility decisions.

    ``reward_eligibility_decisions`` is storage policy ``retention_class: legal``
    / ``delete_behavior: preserve`` (financial decision record + fraud-control
    evidence), so the lawful resolution is retention, not erasure: the step is
    ``skipped_legal_hold`` with the number of retained decisions naming the
    subject (``user_id`` / ``wallet_address``) and the policy pointer.
    """
    from value.rewards.repositories import RewardDecisionRepository

    repo = RewardDecisionRepository()
    refs = set(subject.refs)
    retained = 0
    offset = 0
    while True:
        page = await repo.find_many(
            filters={"tenant_id": subject.tenant_id}, limit=_PAGE, offset=offset,
        )
        retained += sum(
            1 for r in page
            if str(r.get("user_id") or "") in refs
            or str(r.get("wallet_address") or "") in refs
        )
        if len(page) < _PAGE:
            break
        offset += _PAGE
    return {
        REWARD_DECISIONS_COMPONENT: Receipt(
            status="skipped_legal_hold",
            records_impacted=retained,
            policy_decision_id=POLICY_REWARD_RETENTION,
            blocked_reason=(
                "reward_eligibility_decisions is legal-retention (preserve); "
                f"{retained} decision(s) retained"
            ),
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Connector-derived records
# ═══════════════════════════════════════════════════════════════════════════

_PROVIDER_IDENTITY_TOMBSTONE = {
    "provider_profile_id": None,
    "provider_recipient_id": None,
    "email_alias_hash": None,
    "canonical_entity_id": None,
    "canonical_profile_id": None,
    "identity_cluster_id": None,
    "source_evidence": None,
    "resolution_status": "erased",
}


async def erase_connector_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Erase identities derived from customer connectors.

    * ``comms_provider_identities`` (policy ``tombstone``): the provider →
      canonical mapping row is kept as a structural stub with every subject
      identifier cleared and ``resolution_status='erased'``;
    * ``source_identities`` (source-scoped identities, blueprint §5.2) and their
      ``identity_claims``: hard-deleted.
    """
    from journeys.comms.identity_bridge import ProviderIdentityRepository
    from identity.identity.repository import IdentityResolutionRepository

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)

    bridge = ProviderIdentityRepository()
    tombstoned = 0
    for field_name in ("canonical_entity_id", "canonical_profile_id"):
        while True:
            rows = []
            for ref in ids:
                rows.extend(await bridge.find_many(
                    {"tenant_id": tenant, field_name: ref}, limit=_PAGE,
                ))
            rows = [r for r in rows if r.get("tenant_id") == tenant]
            if not rows:
                break
            for row in rows:
                await bridge.update(row["id"], dict(_PROVIDER_IDENTITY_TOMBSTONE))
                tombstoned += 1

    identity = IdentityResolutionRepository()
    sources: list[dict] = []
    for field_name, values in (
        ("user_id", [subject.user_id]),
        ("anonymous_id", [subject.anonymous_id] if subject.anonymous_id else []),
        ("canonical_entity_id", ids),
    ):
        for value in values:
            sources.extend(await identity._source_identities.find_many(  # noqa: SLF001
                filters={"tenant_id": tenant, field_name: value}, limit=_PAGE,
            ))
    source_ids = sorted({s["id"] for s in sources if s.get("tenant_id") == tenant})
    # Identity review records hang off these source identities (and the
    # subject's entities); erase them while the ids are still known.
    from governance.consent import domain_erasure as domain

    review_counts = await domain.erase_component(
        (domain.PENDING_REVIEW_SPEC, domain.EVIDENCE_ANCHOR_SPEC),
        tenant, set(source_ids) | set(ids),
    )
    review_counts = await domain.erase_component(
        (domain.STABLECOIN_LINK_SPEC,), tenant, ids, review_counts)
    claims = await identity._claims.delete_for_tenant_where(  # noqa: SLF001
        tenant, "source_identity_id", source_ids,
    )
    source_count = await identity._source_identities.delete_for_tenant_where(  # noqa: SLF001
        tenant, "id", source_ids,
    )
    return {
        CONNECTOR_RECORDS_COMPONENT: Receipt(
            records_impacted=tombstoned + source_count + claims + sum(review_counts.values()),
            detail={"comms_provider_identities": tombstoned,
                    "source_identities": source_count, "identity_claims": claims,
                    **review_counts},
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Financial value snapshots
# ═══════════════════════════════════════════════════════════════════════════


async def erase_financial_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete materialized P&L snapshots of the subject's trading accounts.

    ``derivatives_pnl_snapshots`` (policy ``hard_delete``) is keyed by
    ``trading_account_id``; accounts owned by the subject are found through
    ``derivatives_trading_accounts.owner_entity_id``. The value-semantics
    snapshot stores (``value_valuation_snapshots``, ``value_rollup_snapshots``,
    ``value_price_snapshots``, ``valuation_snapshots``) record asset / metric
    valuations with no subject key (see their writers), so they hold no subject
    data — pinned by ``test_value_snapshot_stores_carry_no_subject_key``.
    """
    from repositories.derivatives_repos import PnlSnapshotRepo, TradingAccountRepo

    tenant = subject.tenant_id
    accounts: set[str] = set()
    for ref in sorted(subject.entity_refs):
        offset = 0
        while True:
            page = await TradingAccountRepo().find_many(
                {"tenant_id": tenant, "owner_entity_id": ref}, limit=_PAGE, offset=offset,
            )
            accounts |= {a["trading_account_id"] for a in page if a.get("trading_account_id")}
            if len(page) < _PAGE:
                break
            offset += _PAGE
    deleted = await PnlSnapshotRepo().delete_for_tenant_where(
        tenant, "trading_account_id", sorted(accounts),
    )
    return {
        FINANCIAL_SNAPSHOTS_COMPONENT: Receipt(
            records_impacted=deleted, artifacts_impacted=len(accounts),
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Silver facts
# ═══════════════════════════════════════════════════════════════════════════

# Identifier columns (typed) / JSONB keys (lake) that name a data subject in a
# Silver fact row. A row is the subject's when ANY of them equals a subject ref.
SILVER_SUBJECT_COLUMNS: tuple[str, ...] = (
    "user_id", "anonymous_id", "actor_id", "profile_id", "entity_id",
    "canonical_entity_id", "canonical_entity_ref", "canonical_profile_id",
    "sender_entity_id", "recipient_entity_id", "subject_ref", "owner_entity_id",
    # Agent execution facts name subjects in these too; a survivor rebuilds lineage.
    "agent_id", "parent_agent_ref", "child_agent_ref", "root_agent_ref", "delegated_to_ref",
    "principal_id", "reported_principal_ref", "canonical_principal_entity_id",
    "initiator_entity_id", "executor_entity_id", "operator_entity_id", "beneficiary_entity_id",
)

# Silver tables erased by ANOTHER component (never double-owned):
#   attribution_records → touchpoints + canonical conversions (tombstoned by the
#                         measurement privacy handler, which rebuilds journeys);
#   semantic_*          → the semantic privacy handler's tables.
SILVER_EXCLUDED_TABLES = frozenset({
    "silver_campaign_touchpoint_facts",
    "canonical_conversions",
    "silver_semantic_observations",
    "semantic_memory_records",
    "semantic_context_cards",
    "semantic_embedding_metadata",
    "workflow_definition_revisions",
    "silver_semantic_entity_mentions",
    "silver_semantic_subject_links",
    "silver_semantic_claims",
    "silver_sentiment_observations",
})


def _silver_projector_tables() -> list[str]:
    from ingestion.silver.generated_ownership import PROJECTOR_TABLES

    return sorted(set(PROJECTOR_TABLES.values()) - SILVER_EXCLUDED_TABLES)


def _row_is_subject(row: dict, refs: set[str]) -> bool:
    for col in SILVER_SUBJECT_COLUMNS:
        value = row.get(col)
        if value not in (None, "") and str(value) in refs:
            return True
    # A fact keeps its event's properties, which can name somebody else: a signer, an approver.
    return not refs.isdisjoint(named_in_properties(row.get("payload")))


def _purge_local(store: dict, tenant: str, refs: set[str]) -> int:
    doomed = [
        k for k, row in store.items()
        if row.get("tenant_id") == tenant and _row_is_subject(row, refs)
    ]
    for k in doomed:
        del store[k]
    return len(doomed)


async def erase_silver_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's rows across every Silver fact table.

    Tables: every projector table (``generated_ownership.PROJECTOR_TABLES``) and
    every other ``silver_*`` table, minus the ones another component owns
    (:data:`SILVER_EXCLUDED_TABLES`). Schemas are introspected through the
    Silver writer (``SilverFactWriter._table_columns`` — the same cached
    information_schema read the durable write path uses): the subject columns
    present in a table (:data:`SILVER_SUBJECT_COLUMNS`) and, for lake Silver
    (JSONB ``data``), the same keys inside ``data``. One tenant-scoped DELETE per
    table; a table without ``tenant_id`` is skipped (cannot be tenant-scoped)
    and reported in the log. Storage policy for ``silver_*`` is ``hard_delete``.
    """
    from repositories.repos import get_pool

    tenant = subject.tenant_id
    refs = set(subject.refs)
    detail: dict[str, int] = {}
    pool = await get_pool()

    if pool is None:
        from repositories.repos import _IN_MEMORY_STORES
        from journeys.comms import repository as comms_repo
        from ingestion.silver import writer as silver_writer
        from ingestion.silver.repositories import social_facts

        stores: dict[str, dict] = {}
        for table, store in silver_writer._local_tables.items():  # noqa: SLF001
            stores[table] = store
        for table, store in social_facts._local_rows.items():  # noqa: SLF001
            stores[table] = store
        stores["silver_comms_facts"] = comms_repo._local_facts  # noqa: SLF001
        for table, store in _IN_MEMORY_STORES.items():
            if table.startswith("silver_"):
                stores.setdefault(table, store)
        for table, store in stores.items():
            if table in SILVER_EXCLUDED_TABLES:
                continue
            n = _purge_local(store, tenant, refs)
            if n:
                detail[table] = n
    else:
        from ingestion.silver.writer import SilverFactWriter

        writer = SilverFactWriter()
        rows = await pool.fetch(
            "SELECT DISTINCT table_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name LIKE 'silver\\_%'"
        )
        tables = sorted(
            ({r["table_name"] for r in rows} | set(_silver_projector_tables()))
            - SILVER_EXCLUDED_TABLES
        )
        wanted = sorted(refs)
        for table in tables:
            columns = dict(await writer._table_columns(pool, table))  # noqa: SLF001
            if not columns:
                continue
            if "tenant_id" not in columns:
                logger.warning("silver_dsr_skip_untenanted table=%s", table)
                continue
            predicates = [f"{c}::text = ANY($2::text[])"
                          for c in SILVER_SUBJECT_COLUMNS if c in columns]
            if columns.get("data") == "jsonb":
                predicates += [f"data->>'{c}' = ANY($2::text[])"
                               for c in SILVER_SUBJECT_COLUMNS if c not in columns]
            if columns.get("payload") == "jsonb":
                predicates.append(properties_name_sql("payload", "$2::text[]"))
            if not predicates:
                continue  # no subject identity in this table's schema
            status = await pool.execute(
                f"DELETE FROM {table} WHERE tenant_id = $1 AND ({' OR '.join(predicates)})",
                tenant, wanted,
            )
            try:
                n = int(str(status).split()[-1])
            except (ValueError, IndexError):
                n = 0
            if n:
                detail[table] = n
    return {
        SILVER_FACTS_COMPONENT: Receipt(
            records_impacted=sum(detail.values()), detail=detail,
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Bronze (hash-chained) + event outbox
# ═══════════════════════════════════════════════════════════════════════════

_OUTBOX_CLAIMABLE = ("pending", "retry", "claimed")


async def erase_bronze_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Chain-preserving erasure of the subject's Bronze events.

    ``bronze_sdk_events`` rows are hash-chained per tenant (LEDGER M2): each
    ``integrity_hash`` folds ``(tenant_id, event_id, schema_version,
    event_type, event_timestamp, payload_hash)`` with the previous row's hash.
    None of the hashed fields identifies the subject, and the payload enters
    the chain only through its ``payload_hash`` digest — so the erasure
    TOMBSTONES chained rows (payload ``{}``, ``user_id`` / ``anonymous_id`` /
    ``entity_id`` / ``session_id`` cleared, ``tombstoned`` stamp) and keeps the
    hashed fields + backlinks: ``chain_verifier.verify_tenant_chain`` still
    passes and the row count never regresses. Externalized (object-backed)
    payloads are re-packed without the subject by
    ``StorageLifecycle.dsr_erase_subject``, which applies this rule. An active
    legal hold covering the subject blocks the whole plane with no mutation →
    ``skipped_legal_hold`` carrying the hold id.

    ``event_outbox`` rows for the subject's events keep their chain the same
    way: ``payload`` is redacted to ``{}`` (``payload_hash`` retained) and a row
    not yet published is moved to ``dead_letter`` (``last_error='dsr_erased'``)
    so the relay never publishes it. The outbox chain's ``partition_key``
    (hashed; = user_id or anonymous_id for SDK events) cannot be rewritten
    without breaking the chain — see the DSR coverage doc's open decision.
    """
    from shared.storage.compaction import BRONZE_RESOURCE_TYPE
    from shared.storage.lifecycle import StorageLifecycle

    tenant = subject.tenant_id
    lifecycle = StorageLifecycle()
    # A hold on ANY of the subject's identifiers holds the whole subject: check
    # them all before mutating anything (an erasure keyed on the anonymous id
    # must not proceed while the user id is under hold — the rows overlap).
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(tenant, BRONZE_RESOURCE_TYPE, ref)
        if hold is not None:
            return {
                BRONZE_EVENTS_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                ),
            }
    rows = packed = 0
    for ref in sorted(subject.refs):
        report = await lifecycle.dsr_erase_subject(tenant, ref)
        if report.get("status") == "blocked_legal_hold":
            # A hold placed between the pre-check and this ref: fail (retry
            # re-evaluates) rather than report a partial erasure as lawful.
            raise RuntimeError(f"legal hold {report.get('hold_id')!r} placed mid-erasure")
        if report.get("status") != "completed":
            raise RuntimeError(f"bronze erasure incomplete for a subject ref: {report.get('status')}")
        rows += int(report.get("rows_removed", 0))
        packed += int(report.get("packed_records_removed", 0))
    outbox = await _redact_outbox(tenant, sorted(subject.refs))
    return {
        BRONZE_EVENTS_COMPONENT: Receipt(
            records_impacted=rows + packed + outbox,
            detail={"bronze_rows": rows, "packed_records": packed, "outbox_rows": outbox},
        ),
    }


async def _redact_outbox(tenant_id: str, refs: list[str]) -> int:
    from repositories.repos import _IN_MEMORY_STORES, get_pool
    from shared.common.common import utc_now

    pool = await get_pool()
    if pool is None:
        store = _IN_MEMORY_STORES.setdefault("event_outbox", {})
        wanted = set(refs)
        redacted = 0
        now = utc_now().isoformat()
        for row in store.values():
            if row.get("tenant_id") != tenant_id or row.get("dsr_erased"):
                continue
            payload = row.get("payload") or {}
            if not (
                str(row.get("partition_key") or "") in wanted
                or str(payload.get("user_id") or "") in wanted
                or str(payload.get("anonymous_id") or "") in wanted
                or not wanted.isdisjoint(named_people(payload))
            ):
                continue
            row["payload"] = {}
            row["dsr_erased"] = True
            if row.get("status") in _OUTBOX_CLAIMABLE:
                row["status"] = "dead_letter"
                row["last_error"] = "dsr_erased"
            row["updated_at"] = now
            redacted += 1
        return redacted
    status = await pool.execute(
        f"""
        UPDATE event_outbox
        SET payload = '{{}}'::jsonb,
            status = CASE WHEN status = ANY($3::text[]) THEN 'dead_letter' ELSE status END,
            last_error = CASE WHEN status = ANY($3::text[]) THEN 'dsr_erased' ELSE last_error END,
            data = data || jsonb_build_object(
                'payload', '{{}}'::jsonb,
                'dsr_erased', true,
                'status', CASE WHEN status = ANY($3::text[]) THEN 'dead_letter' ELSE status END),
            updated_at = now()
        WHERE tenant_id = $1
          AND COALESCE(data->>'dsr_erased', 'false') <> 'true'
          AND (partition_key = ANY($2::text[])
               OR payload->>'user_id' = ANY($2::text[])
               OR payload->>'anonymous_id' = ANY($2::text[])
               OR {event_names_sql('payload', '$2::text[]')})
        """,
        tenant_id, refs, list(_OUTBOX_CLAIMABLE),
    )
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


async def erase_web3_observations_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Erase tenant-owned raw Web3 observations containing exact subject refs."""
    from graph.web3.registries import Web3ObservationRepository

    repo = Web3ObservationRepository()
    scoped = repo.for_tenant(subject.tenant_id)
    refs = set(subject.refs)
    from shared.storage.lifecycle import StorageLifecycle
    lifecycle = StorageLifecycle()
    for ref in sorted(refs):
        hold = await lifecycle.active_hold(subject.tenant_id, "web3_observations", ref)
        if hold is not None:
            return {WEB3_OBSERVATIONS_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}

    def contains_ref(value: Any) -> bool:
        if isinstance(value, dict):
            return any(contains_ref(v) for v in value.values())
        if isinstance(value, (list, tuple, set)):
            return any(contains_ref(v) for v in value)
        return value is not None and str(value) in refs

    def row_is_subject(row: dict[str, Any]) -> bool:
        fields = (
            "user_id", "anonymous_id", "entity_id", "canonical_entity_id",
            "canonical_entity_ref", "owner_entity_id", "actor_id", "subject_id",
            "wallet_owner", "payload", "observation", "data",
        )
        return any(contains_ref(row.get(field)) for field in fields)

    deleted = offset = 0
    while True:
        rows = await scoped.find_many(limit=_PAGE, offset=offset, sort_by="observed_at")
        if not rows:
            break
        removed_page = 0
        for row in rows:
            if row_is_subject(row):
                count = await repo.delete_for_tenant_where(
                    subject.tenant_id, "observation_id", [row.get("observation_id")]
                )
                deleted += count
                removed_page += count
        if len(rows) < _PAGE:
            break
        if not removed_page:
            offset += _PAGE
    return {WEB3_OBSERVATIONS_COMPONENT: Receipt(records_impacted=deleted)}


async def erase_x402_commerce_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Erase x402 lifecycle rows directly identifying a subject in this tenant."""
    from value.x402.commerce_store import get_commerce_store

    from shared.storage.lifecycle import StorageLifecycle
    lifecycle = StorageLifecycle()
    for resource_type in (
        "commerce_challenges", "commerce_approvals", "commerce_approval_decisions",
        "commerce_entitlements",
        "commerce_authorizations", "commerce_receipts", "commerce_settlements",
        "commerce_grants", "commerce_fulfillments", "commerce_budget_policies",
    ):
        for ref in sorted(subject.refs):
            hold = await lifecycle.active_hold(subject.tenant_id, resource_type, ref)
            if hold is not None:
                return {X402_COMMERCE_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                )}

    counts = await get_commerce_store().erase_subject_refs(subject.tenant_id, set(subject.refs))
    return {X402_COMMERCE_COMPONENT: Receipt(
        records_impacted=sum(counts.values()),
        detail={f"x402_{name}": count for name, count in counts.items()},
    )}


async def erase_risk_poisoning_evidence_plane(
    subject: ErasureSubject,
) -> dict[str, Receipt]:
    """Erase exact tenant subject/source poisoning evidence, honoring holds."""
    from shared.storage.lifecycle import StorageLifecycle
    from intelligence.risk360.store import RiskPoisoningEvidenceRepository

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(
            subject.tenant_id, "risk_poisoning_evidence", ref
        )
        if hold is not None:
            return {
                RISK_POISONING_EVIDENCE_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                )
            }

    deleted = await RiskPoisoningEvidenceRepository().erase_subject_refs(
        subject.tenant_id, set(subject.refs)
    )
    return {
        RISK_POISONING_EVIDENCE_COMPONENT: Receipt(records_impacted=deleted)
    }


async def erase_risk_intervention_records_plane(
    subject: ErasureSubject,
) -> dict[str, Receipt]:
    """Erase exact tenant subject/actor intervention records, honoring holds."""
    from shared.storage.lifecycle import StorageLifecycle
    from intelligence.risk360.store import RiskInterventionRepository

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(
            subject.tenant_id, "risk_intervention_records", ref
        )
        if hold is not None:
            return {
                RISK_INTERVENTION_RECORDS_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                )
            }

    deleted = await RiskInterventionRepository().erase_subject_refs(
        subject.tenant_id, set(subject.refs)
    )
    return {
        RISK_INTERVENTION_RECORDS_COMPONENT: Receipt(records_impacted=deleted)
    }


async def erase_social_relationship_evidence_plane(
    subject: ErasureSubject,
) -> dict[str, Receipt]:
    """Erase exact tenant social assertions naming a subject in any role."""
    from shared.storage.lifecycle import StorageLifecycle
    from services.social360.evidence_authority import RepositorySocialEvidenceStore

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(
            subject.tenant_id, SOCIAL_RELATIONSHIP_EVIDENCE_COMPONENT, ref
        )
        if hold is not None:
            return {
                SOCIAL_RELATIONSHIP_EVIDENCE_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                )
            }

    deleted = await RepositorySocialEvidenceStore().erase_subject_refs(
        subject.tenant_id, set(subject.refs)
    )
    return {
        SOCIAL_RELATIONSHIP_EVIDENCE_COMPONENT: Receipt(records_impacted=deleted)
    }


async def _rows_naming(repo: Any, tenant_id: str, field: str, refs: Iterable[str]) -> list[dict]:
    """Every tenant row whose ``field`` is one of ``refs``, read before anything is changed."""
    rows: list[dict] = []
    for ref in sorted(refs):
        offset = 0
        while True:
            page = await repo.find_many(filters={"tenant_id": tenant_id, field: ref}, limit=500, offset=offset)
            rows.extend(row for row in page if row.get("tenant_id") == tenant_id)
            if len(page) < 500:
                break
            offset += 500
    return rows


async def _erase_fanout_signals(tenant_id: str, refs: Iterable[str]) -> int:
    from intelligence.risk360.fanout import SOURCE
    from intelligence.risk360.store import RiskSignalRepository

    store = RiskSignalRepository()
    deleted = 0
    for ref in sorted(refs):
        for row in await store.list_by_subject(tenant_id, "entity", ref, limit=ALL_ROWS):
            if str(row.get("source") or "").startswith(f"{SOURCE}.") and await store.delete_scoped(
                tenant_id, row["signal_id"],
            ):
                deleted += 1
    return deleted


async def _erase_delegation_projection(tenant_id: str, grants: dict[str, dict]) -> int:
    """Tombstone the Delegation vertices projected from these grants, and their edges.

    Edges on the subject's own vertex belong to the identity plane. These vertices also
    name the counterparty, through a property and a GRANTED_TO or GRANTED_BY edge. Runs
    before the rows go, because a retry finds the affected grants by reading those rows.
    """
    from actions.agent_marketplace.authority import delegation_vertex
    from shared.graph.graph import Vertex, VertexType, get_graph_client
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import vertex_intent

    vertex_ids = {delegation_vertex(row).vertex_id for row in grants.values()}
    if not vertex_ids:
        return 0
    revoked = await _revoke_graph_edges(tenant_id, vertex_ids)
    gateway = GraphMutationGateway(graph_client=get_graph_client())
    for vertex_id in sorted(vertex_ids):
        # A graph upsert merges properties, so each one is blanked by name.
        outcome = await gateway.apply(vertex_intent(
            Vertex(vertex_type=VertexType.DELEGATION, vertex_id=vertex_id, properties={
                "tenant_id": tenant_id, "delegation_id": "", "grantor_entity_id": "",
                "grantee_entity_id": "", "starts_at": None, "ends_at": None, "revoked_at": None,
                "erased": True,
            }),
            operation="node_tombstoned",
            tenant_id=tenant_id,
            actor_id=ERASURE_ACTOR,
            reason_code=ERASURE_REASON,
        # Ledgered in every rollout mode: history redaction reads this row.
        ), mode_override="shadow")
        # Verified before the grant rows go: they are how a retry finds these
        # vertices, so an unrecorded tombstone must fail the plane now.
        if not (outcome.ledger_recorded or outcome.deduplicated):
            raise ErasureTombstoneNotRecorded(
                f"erasure tombstone for a delegation vertex was not recorded (tenant {tenant_id})"
            )
    return revoked


async def erase_agent_lineage_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Erase the lineage read model and the inputs that would rebuild it for this subject.

    Every affected row is listed first and checked for a legal hold, on its counterparty
    and its own id as well as the subject, and only checked rows change. A hold skips the
    whole plane. The read-model erase bumps a generation so any worker holding an older
    fold discards it and any in-flight write fails. A full rebuild then runs from the
    evidence that remains, which removes every derived copy of the subject's id.
    """
    from actions.agent_lineage.repository import (
        READ_MODEL_TABLES,
        AdjudicationRepository,
        PrincipalBindingRepository,
    )
    from actions.agent_lineage.service import get_service
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from dependencies.providers import get_registry
    from repositories.repos import AgentConfigRepository, DelegationRepository
    from shared.storage.lifecycle import StorageLifecycle

    tenant = subject.tenant_id
    refs = subject.refs
    delegations = DelegationRepository()
    configs = AgentConfigRepository()
    bindings = PrincipalBindingRepository()
    adjudications = AdjudicationRepository()

    async def rows_by_id(repo: Any, *fields: str) -> dict[str, dict]:
        found: dict[str, dict] = {}
        for field_name in fields:
            for row in await _rows_naming(repo, tenant, field_name, refs):
                found[str(row.get("id") or row.get("delegation_id") or row.get("agent_id"))] = row
        return found

    grants = await rows_by_id(delegations, "grantor_entity_id", "grantee_entity_id")
    grants_asserted = await rows_by_id(delegations, "asserted_by_entity_id", "revoked_by_entity_id")
    agents_owned = await rows_by_id(configs, "owner_entity_id", "asserted_by_entity_id")
    agents_subject = await rows_by_id(configs, "agent_id")
    # claim_ref holds a signed-in user id for aether_user identity bindings.
    declared = await rows_by_id(bindings, "principal_entity_id", "agent_entity_id", "claim_ref")
    from actions.agent_lineage.calibration import CalibrationLabelRepository

    label_repo = CalibrationLabelRepository()
    labels = await rows_by_id(label_repo, "principal_entity_id")
    verdicts = await rows_by_id(adjudications, "agent_entity_id")
    verdicts_by = await rows_by_id(adjudications, "adjudicated_by")
    identity_bindings = AgentDeploymentIdentityBindingRepository()
    bound = await rows_by_id(identity_bindings, "canonical_agent_entity_id", "source_agent_ref")

    checks: set[tuple[str, str]] = {
        (store, ref) for ref in refs
        for store in (AGENT_LINEAGE_COMPONENT, *READ_MODEL_TABLES, "delegations", "agent_configs",
                      "risk_signals", "agent_lineage_principal_bindings", "agent_lineage_adjudications",
                      "agent_deployment_identity_bindings", "agent_lineage_calibration_labels")
    }
    for grant_id, row in {**grants, **grants_asserted}.items():
        checks.add(("delegations", grant_id))
        checks.update(
            ("delegations", str(row[field]))
            for field in ("grantor_entity_id", "grantee_entity_id") if row.get(field)
        )
    # A hold on either party of a row covers it, so its counterparty is checked too.
    for store, rows, fields in (
        ("agent_configs", {**agents_owned, **agents_subject}, ("agent_id", "owner_entity_id")),
        ("agent_lineage_principal_bindings", declared, ("principal_entity_id", "agent_entity_id")),
        ("agent_lineage_adjudications", {**verdicts, **verdicts_by}, ("agent_entity_id", "adjudicated_by")),
        ("agent_deployment_identity_bindings", bound, ("canonical_agent_entity_id", "source_agent_ref")),
    ):
        for row_id, row in rows.items():
            checks.add((store, row_id))
            checks.update((store, str(row[field])) for field in fields if row.get(field))
    lifecycle = StorageLifecycle()
    for store, ref in sorted(checks):
        hold = await lifecycle.active_hold(tenant, store, ref)
        if hold is not None:
            return {
                AGENT_LINEAGE_COMPONENT: Receipt(
                    status="skipped_legal_hold",
                    policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                    blocked_reason=str(hold.get("reason") or "legal hold"),
                )
            }

    changed = await _erase_delegation_projection(tenant, grants)
    for repo, rows in (
        (delegations, grants), (configs, agents_subject), (bindings, declared), (adjudications, verdicts),
        (identity_bindings, bound), (label_repo, labels),
    ):
        for row_id in rows:
            if await repo.delete(row_id):
                changed += 1
    # These survive with the subject's name removed. A grant its asserter no longer
    # backs stops being proof, and a registered agent stays but loses its owner.
    for grant_id, row in grants_asserted.items():
        if grant_id not in grants:
            scrubbed = {
                field: None for field in ("asserted_by_entity_id", "revoked_by_entity_id")
                if row.get(field) in refs
            }
            await delegations.update(grant_id, {**row, **scrubbed})
            changed += 1
    for config_id, row in agents_owned.items():
        if config_id not in agents_subject:
            cleared = {"asserted_by_entity_id": None} if row.get("asserted_by_entity_id") in refs else {}
            if row.get("owner_entity_id") in refs:
                cleared.update(owner_entity_id=None, owner_erased=True)
            await configs.update(config_id, {**row, **cleared})
            changed += 1
    # A verdict stands when only its author is erased: other people's safety relies on it.
    for verdict_id, row in verdicts_by.items():
        if verdict_id not in verdicts:
            await adjudications.update(verdict_id, {**row, "adjudicated_by": None, "adjudicator_erased": True})
            changed += 1
    service = await get_service()
    counts = await service.erase_subject(tenant, refs)
    # Published after the generation bump, so no in-flight reconcile can restore these.
    changed += await _erase_fanout_signals(tenant, refs)
    await service.reconcile(tenant, full=True)
    return {
        AGENT_LINEAGE_COMPONENT: Receipt(records_impacted=sum(counts.values()) + changed)
    }


# ═══════════════════════════════════════════════════════════════════════════
# Plane registry (execution order)
# ═══════════════════════════════════════════════════════════════════════════

PlaneFn = Callable[[ErasureSubject], Awaitable[dict[str, Receipt]]]

async def erase_pattern_discovery_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Redact the subject from discovered patterns; drop patterns left with <2 entities.

    See ``intelligence/pattern_discovery/erasure.py``. A legal hold on
    ``discovered_patterns`` for any subject ref skips the whole plane.
    """
    from intelligence.pattern_discovery.erasure import erase_pattern_discovery

    result = await erase_pattern_discovery(subject.tenant_id, subject.refs)
    hold = result.get("hold")
    if hold is not None:
        return {PATTERN_DISCOVERY_COMPONENT: Receipt(
            status="skipped_legal_hold",
            policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
            blocked_reason=str(hold.get("reason") or "legal hold"),
        )}
    return {PATTERN_DISCOVERY_COMPONENT: Receipt(
        records_impacted=int(result["records_impacted"]),
        requires_recompute=bool(result["records_impacted"]),
        detail={k: int(v) for k, v in result["detail"].items()},
    )}


async def erase_venue_account_links_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's tenant venue account links, revoking their grants and credentials.

    Links are keyed by the tenant's subject id, so every subject ref is tried;
    deletion is tenant-exact and idempotent. An active legal hold on
    ``venue_account_links`` for any subject ref skips the plane.
    """
    from repositories.repos import VenueAccountLinkRepository
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(subject.tenant_id, "venue_account_links", ref)
        if hold is not None:
            return {VENUE_ACCOUNT_LINKS_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}

    from value.derivatives.account_links import VenueAccountLinkService

    # The service revokes each link's grant (no further raw admission) and
    # deletes its stored credential before the rows go.
    service = VenueAccountLinkService(repo=VenueAccountLinkRepository())
    deleted = 0
    for ref in sorted(subject.refs):
        deleted += int(await service.erase_subject(subject.tenant_id, ref))
    return {VENUE_ACCOUNT_LINKS_COMPONENT: Receipt(
        records_impacted=deleted,
        requires_recompute=bool(deleted),
        detail={"venue_account_links": deleted},
    )}


async def erase_semantic_facts_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete semantic facts naming the subject as actor, principal or object.

    Facts are derived from Bronze, so the Bronze plane's erasure removes their
    source; this removes the derived copy. An active legal hold on
    ``semantic_facts`` for any subject ref skips the plane.
    """
    from shared.semantic.store import SemanticFactStore
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(subject.tenant_id, "semantic_facts", ref)
        if hold is not None:
            return {SEMANTIC_FACTS_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    deleted = await SemanticFactStore().erase_subject(subject.tenant_id, subject.refs)
    return {SEMANTIC_FACTS_COMPONENT: Receipt(
        records_impacted=int(deleted), requires_recompute=bool(deleted),
        detail={"semantic_facts": int(deleted)},
    )}


async def erase_propagation_runs_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete saved propagation runs that name the subject.

    A run is derived intelligence over many subjects; one naming the erased
    subject is deleted whole rather than redacted, because its metrics and
    classification were computed with that subject. An active legal hold on
    ``propagation_runs`` for any subject ref skips the plane.
    """
    from intelligence.propagation.runs import PropagationRunStore
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(subject.tenant_id, "propagation_runs", ref)
        if hold is not None:
            return {PROPAGATION_RUNS_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    store = PropagationRunStore()
    deleted = 0
    for ref in sorted(subject.refs):
        deleted += int(await store.erase_subject(subject.tenant_id, ref))
    return {PROPAGATION_RUNS_COMPONENT: Receipt(
        records_impacted=deleted,
        requires_recompute=False,
        detail={"propagation_runs": deleted},
    )}


async def _erase_domain_component(subject: ErasureSubject, component: str,
                                  specs: tuple, *, recompute: bool = False) -> dict[str, Receipt]:
    """Erase one domain-module component (``governance/consent/domain_erasure.py``).

    Exact subject refs only; an active legal hold on any of the component's
    tables for any subject ref skips the component.
    """
    from governance.consent import domain_erasure as domain

    hold = await domain.held_by(subject.tenant_id, domain.tables_of(specs), subject.refs)
    if hold is not None:
        return {component: Receipt(
            status="skipped_legal_hold",
            policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
            blocked_reason=str(hold.get("reason") or "legal hold"),
        )}
    counts = await domain.erase_component(specs, subject.tenant_id, subject.refs)
    total = sum(counts.values())
    return {component: Receipt(records_impacted=total, requires_recompute=recompute and bool(total),
                               detail=dict(counts))}


async def erase_agentic_observability_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """An agent subject's inboxes, messages, accounts, brokerages and x402 records."""
    from governance.consent.domain_erasure import AGENTIC_OBSERVABILITY_SPECS

    return await _erase_domain_component(
        subject, AGENTIC_OBSERVABILITY_COMPONENT, AGENTIC_OBSERVABILITY_SPECS)


async def erase_financial_holdings_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """The subject's cross-domain accounts and their records, business events,
    identity links, RWA holdings, and connected accounts with their stored keys."""
    from actions.agentic_observability.financial_accounts import forget_keys, subject_connections
    from governance.consent.domain_erasure import FINANCIAL_HOLDINGS_SPECS, held_by, tables_of

    if await held_by(subject.tenant_id, tables_of(FINANCIAL_HOLDINGS_SPECS), subject.refs) is not None:
        connections = []
    else:
        connections = await subject_connections(subject.tenant_id, subject.refs)
    await forget_keys(subject.tenant_id, connections)
    receipt = await _erase_domain_component(
        subject, FINANCIAL_HOLDINGS_COMPONENT, FINANCIAL_HOLDINGS_SPECS, recompute=True)
    # Once more after the rows are gone, in case a key was replaced in between.
    await forget_keys(subject.tenant_id, connections)
    return receipt


async def erase_agent_correlation_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Correlation observations naming the subject and their key index rows."""
    from governance.consent.domain_erasure import AGENT_CORRELATION_SPECS

    return await _erase_domain_component(
        subject, AGENT_CORRELATION_COMPONENT, AGENT_CORRELATION_SPECS)


async def erase_agent_communication_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Agent communication observations naming the subject and their captured bodies."""
    from governance.consent.domain_erasure import AGENT_COMMUNICATION_SPECS

    return await _erase_domain_component(
        subject, AGENT_COMMUNICATION_COMPONENT, AGENT_COMMUNICATION_SPECS)


async def erase_agent_session_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Agent sessions the subject imported.

    The hashed ID of each stays in ``agent_session_erasures``, with no person or
    content, so the same file cannot bring the session back. It is written first:
    an import that overlaps the erasure then meets the block.
    """
    from actions.agent_sessions.store import AgentSessionStore
    from governance.consent.domain_erasure import AGENT_SESSION_SPECS, held_by, tables_of

    if await held_by(subject.tenant_id, tables_of(AGENT_SESSION_SPECS), subject.refs) is None:
        for ref in sorted(subject.refs):
            await AgentSessionStore().block_reimport(subject.tenant_id, ref)
    return await _erase_domain_component(subject, AGENT_SESSION_COMPONENT, AGENT_SESSION_SPECS)


async def erase_agent_case_file_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Remove the subject from sealed case files and end the releases of those files.

    The sealed text never names them. A release to an erased address is deleted. An active
    legal hold for any subject ref on either table skips the plane.
    """
    from intelligence.agent_choice.case_files import RELEASES, TABLE, erase_subject
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for resource_type, ref in itertools.product((TABLE, RELEASES), sorted(subject.refs)):
        hold = await lifecycle.active_hold(subject.tenant_id, resource_type, ref)
        if hold is not None:
            return {AGENT_CASE_FILE_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    changed = await erase_subject(subject.tenant_id, subject.refs)
    return {AGENT_CASE_FILE_COMPONENT: Receipt(records_impacted=changed, policy_decision_id="agent_case_file_subject_refs")}


async def erase_agent_world_recipe_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Delete saved what-ifs that name the subject. An active legal hold for any subject ref, or for
    another ID in one of those what-ifs, skips the plane."""
    from intelligence.agent_choice.world_recipes import TABLE, erase_subject, names_beside
    from shared.storage.lifecycle import StorageLifecycle

    for ref in sorted({*subject.refs, *await names_beside(subject.tenant_id, subject.refs)}):
        hold = await StorageLifecycle().active_hold(subject.tenant_id, TABLE, ref)
        if hold is not None:
            return {AGENT_WORLD_RECIPE_COMPONENT: Receipt(
                status="skipped_legal_hold", policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"))}
    deleted = await erase_subject(subject.tenant_id, subject.refs)
    return {AGENT_WORLD_RECIPE_COMPONENT: Receipt(records_impacted=deleted, policy_decision_id="agent_world_recipe_subject_refs")}


async def erase_ai_visibility_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Remove mined buyer questions whose source (a call, a ticket) names the subject.

    Mined questions are already redacted and keep only an opaque ``source_ref``;
    a tenant that mines with subject ids as refs gets those questions removed
    from every question set. An active legal hold on
    ``ai_visibility_question_sets`` for any subject ref skips the plane.
    """
    from intelligence.ai_visibility.store import erase_source_refs
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for ref in sorted(subject.refs):
        hold = await lifecycle.active_hold(subject.tenant_id, "ai_visibility_question_sets", ref)
        if hold is not None:
            return {AI_VISIBILITY_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    removed = await erase_source_refs(subject.tenant_id, sorted(subject.refs))
    return {AI_VISIBILITY_COMPONENT: Receipt(records_impacted=removed, policy_decision_id="ai_visibility_source_refs")}


async def erase_work_evidence_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Replace the subject as reviewer, requester, sponsor, actor or grantor in work evidence.

    Cases, verdicts, events and grants stay countable for the tenant's
    scorecard; who made them does not survive, and a verdict's note goes with
    its reviewer. Economic records naming the subject are rewritten too, and a
    kept result that used one is emptied. An active legal hold for any subject ref on any table the
    plane rewrites skips the whole plane.
    """
    from intelligence.work_evidence.store import erase_subject_refs, held_tables
    from shared.storage.lifecycle import StorageLifecycle

    # Work-evidence writers name a signed-in person as ``user:<id>`` (an annotating reviewer,
    # a disclosure's authorizer), so the subject's user id is matched in that form as well.
    refs = sorted(set(subject.refs) | {f"user:{subject.user_id}"} if subject.user_id else set(subject.refs))
    lifecycle = StorageLifecycle()
    for resource_type, ref in itertools.product(held_tables(), refs):
        hold = await lifecycle.active_hold(subject.tenant_id, resource_type, ref)
        if hold is not None:
            return {WORK_EVIDENCE_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    changed = await erase_subject_refs(subject.tenant_id, refs)
    return {WORK_EVIDENCE_COMPONENT: Receipt(records_impacted=changed, policy_decision_id="work_evidence_subject_refs")}


async def erase_intelligence_findings_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Risk assessments and signals (every source), recommendations with their
    feedback, outcomes, fraud and fleet hypotheses, exploration snapshots and
    external outcome events naming the subject."""
    from governance.consent.domain_erasure import INTELLIGENCE_FINDINGS_SPECS

    return await _erase_domain_component(
        subject, INTELLIGENCE_FINDINGS_COMPONENT, INTELLIGENCE_FINDINGS_SPECS, recompute=True)


async def erase_subject_app_state_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Noesis conversations the subject had or that name them (by principal, an
    exact reference anywhere, or a whole-token mention in a message), reward
    rows naming them, and their display preferences: hard delete."""
    from governance.consent.domain_erasure import SUBJECT_APP_STATE_SPECS

    return await _erase_domain_component(subject, SUBJECT_APP_STATE_COMPONENT, SUBJECT_APP_STATE_SPECS)


async def pseudonymize_audit_subject_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Legal-retention audit rows (the recommendation-execution log and identity
    decision evidence) are kept; the subject's references in their person
    fields are replaced with a keyed, tenant-scoped pseudonym. A legal hold on
    either table for any subject ref skips the plane, keeping the rows as they
    were recorded."""
    from governance.consent import domain_erasure as domain

    tables = [spec.table for spec in domain.AUDIT_PSEUDONYM_SPECS]
    hold = await domain.held_by(subject.tenant_id, tables, subject.refs)
    if hold is not None:
        return {AUDIT_SUBJECT_PSEUDONYMS_COMPONENT: Receipt(
            status="skipped_legal_hold",
            policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
            blocked_reason=str(hold.get("reason") or "legal hold"),
        )}
    counts = await domain.pseudonymize_component(domain.AUDIT_PSEUDONYM_SPECS, subject.tenant_id, subject.refs)
    return {AUDIT_SUBJECT_PSEUDONYMS_COMPONENT: Receipt(
        records_impacted=sum(counts.values()), detail=dict(counts),
        policy_decision_id="storage_policy:audit_tables:legal/pseudonymize_subject")}


#: Every store the session-episode plane deletes from; a hold on any keeps all.
_SESSION_EPISODE_HOLD_RESOURCES = (
    "episode_session_index",
    "episode_source_event_index",
    "episode_conversion_outcome_index",
)


async def erase_activity_session_episodes_plane(subject: ErasureSubject) -> dict[str, Receipt]:
    """Hard-delete the subject's person-session episodes and the indexes naming them.

    The session producer records one ``activity_session`` episode per identified
    person per session (subject ``user:<profile id>``) and two indexes: the
    ``(person, session) -> episode`` map and the ``source event -> episode`` map.
    All three name the person or their activity, so all three go, as does every
    ``conversion -> [(episode, outcome)]`` index row that links one of the
    erased episodes (the conversion linker's exact episode links). Episodes are
    found both through the index and by subject, so an episode whose index row
    was never written is still erased. An active legal hold on any of the
    stores this plane deletes from (``episode_session_index``,
    ``episode_source_event_index`` or ``episode_conversion_outcome_index``)
    covering any subject ref, or resource-wide, skips the whole plane.
    """
    from journeys.measurement.episodes.reference_linker import EpisodeSourceEventIndex
    from journeys.measurement.episodes.session_producer import (
        SESSION_EPISODE_KIND,
        EpisodeSessionIndex,
    )
    from shared.backend_interpretation.stores import EpisodeStore
    from shared.storage.lifecycle import StorageLifecycle

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)
    lifecycle = StorageLifecycle()
    for resource_type, ref in itertools.product(_SESSION_EPISODE_HOLD_RESOURCES, ids):
        hold = await lifecycle.active_hold(tenant, resource_type, ref)
        if hold is not None:
            return {ACTIVITY_SESSION_EPISODES_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}

    session_index = EpisodeSessionIndex()
    episode_ids: set[str] = set()
    for profile_id in ids:
        offset = 0
        while True:
            page = await session_index.find_many(
                filters={"tenant_id": tenant, "profile_id": profile_id}, limit=500, offset=offset,
            )
            episode_ids.update(
                r["episode_id"] for r in page
                if r.get("tenant_id") == tenant and isinstance(r.get("episode_id"), str)
            )
            if len(page) < 500:
                break
            offset += 500

    store = EpisodeStore()
    for profile_id in ids:
        for record in await store.list_for_subject(tenant, "user", profile_id):
            if record.kind == SESSION_EPISODE_KIND:
                episode_ids.add(record.episode_id)

    episodes = 0
    for episode_id in sorted(episode_ids):
        record = await store.get(tenant, episode_id)
        # Only this person's session episodes, never another subject's or kind's.
        if (record is None or record.kind != SESSION_EPISODE_KIND
                or record.subject.kind != "user" or record.subject.id not in ids):
            continue
        if await store.delete(tenant, episode_id):
            episodes += 1
    index_rows = await session_index.delete_for_tenant_where(tenant, "profile_id", ids)
    event_index_rows = (
        await EpisodeSourceEventIndex().delete_for_tenant_where(tenant, "episode_id", sorted(episode_ids))
        if episode_ids else 0
    )
    conversion_index_rows = (
        await _erase_conversion_episode_links(tenant, episode_ids) if episode_ids else 0
    )
    return {ACTIVITY_SESSION_EPISODES_COMPONENT: Receipt(
        records_impacted=episodes + index_rows + event_index_rows + conversion_index_rows,
        requires_recompute=False,
        detail={
            "activity_session_episodes": episodes,
            "episode_session_index": index_rows,
            "episode_source_event_index": event_index_rows,
            "episode_conversion_outcome_index": conversion_index_rows,
        },
    )}


async def _erase_conversion_episode_links(tenant: str, episode_ids: set[str]) -> int:
    """Delete every conversion index row that links one of ``episode_ids``.

    A row is keyed by conversion and lists its episodes, so the tenant's rows
    are scanned (paged) and a row naming any erased episode is deleted whole.
    """
    from journeys.measurement.episodes.conversion_linker import EpisodeConversionOutcomeIndex

    index = EpisodeConversionOutcomeIndex()
    doomed: list[str] = []
    offset = 0
    while True:
        page = await index.find_many(filters={"tenant_id": tenant}, limit=500, offset=offset)
        for row in page:
            links = row.get("links") if isinstance(row, dict) else None
            if (
                row.get("tenant_id") == tenant
                and isinstance(row.get("conversion_id"), str)
                and isinstance(links, list)
                and any(isinstance(link, dict) and link.get("episode_id") in episode_ids
                        for link in links)
            ):
                doomed.append(index._key(tenant, row["conversion_id"]))
        if len(page) < 500:
            break
        offset += 500
    deleted = 0
    for key in doomed:
        if await index.delete(key):
            deleted += 1
    return deleted


async def erase_subject_computed_results_plane(subject: Any) -> dict[str, Receipt]:
    """Hard-delete computed results whose subject is the erased person.

    Producers such as the commerce value producer persist a person's own
    totals as computed results with subject dimensions ``entity:<id>``. Active
    and superseded results, and the restatement rows naming them, are deleted
    for each of the subject's entity refs, within the tenant. An active legal
    hold on ``computed_results`` for any subject ref skips the plane.
    """
    from intelligence.computation.repositories import get_computation_repository
    from shared.storage.lifecycle import StorageLifecycle

    tenant = subject.tenant_id
    ids = sorted(subject.entity_refs)
    lifecycle = StorageLifecycle()
    for ref in ids:
        hold = await lifecycle.active_hold(tenant, "computed_results", ref)
        if hold is not None:
            return {SUBJECT_COMPUTED_RESULTS_COMPONENT: Receipt(
                status="skipped_legal_hold",
                policy_decision_id=f"storage_legal_hold:{hold.get('hold_id')}",
                blocked_reason=str(hold.get("reason") or "legal hold"),
            )}
    repo = get_computation_repository()
    results = restatements = 0
    for ref in ids:
        deleted = await repo.delete_for_subject(tenant, "entity", ref)
        results += deleted["computed_results"]
        restatements += deleted["computation_restatements"]
    return {SUBJECT_COMPUTED_RESULTS_COMPONENT: Receipt(
        records_impacted=results + restatements,
        requires_recompute=False,
        detail={"computed_results": results, "computation_restatements": restatements},
    )}


# Entity-keyed planes, run in this order before the identity plane. The ML
# artifact assessment is sequenced by the job right after ``feature_rows``
# (it reads the feature plane's training-eligible count).
ENTITY_PLANES: tuple[tuple[str, tuple[str, ...], PlaneFn], ...] = (
    ("profile360", (PROFILE360_COMPONENT,), erase_profile360_plane),
    ("feature", (FEATURE_ROWS_COMPONENT,), erase_feature_plane),
    ("prediction", (PREDICTION_BUFFERS_COMPONENT,), erase_prediction_plane),
    ("export", (EXPORTS_COMPONENT, AUDIT_EXPORTS_COMPONENT), erase_export_plane),
    ("replay", (REPLAY_BUNDLES_COMPONENT,), erase_replay_plane),
    ("reward", (REWARD_DECISIONS_COMPONENT,), assess_reward_plane),
    ("connector", (CONNECTOR_RECORDS_COMPONENT,), erase_connector_plane),
    ("financial", (FINANCIAL_SNAPSHOTS_COMPONENT,), erase_financial_plane),
    ("silver", (SILVER_FACTS_COMPONENT,), erase_silver_plane),
    ("bronze", (BRONZE_EVENTS_COMPONENT,), erase_bronze_plane),
    ("web3_observations", (WEB3_OBSERVATIONS_COMPONENT,), erase_web3_observations_plane),
    ("x402_commerce", (X402_COMMERCE_COMPONENT,), erase_x402_commerce_plane),
    (
        "risk_poisoning_evidence",
        (RISK_POISONING_EVIDENCE_COMPONENT,),
        erase_risk_poisoning_evidence_plane,
    ),
    (
        "risk_intervention_records",
        (RISK_INTERVENTION_RECORDS_COMPONENT,),
        erase_risk_intervention_records_plane,
    ),
    (
        "social_relationship_evidence_events",
        (SOCIAL_RELATIONSHIP_EVIDENCE_COMPONENT,),
        erase_social_relationship_evidence_plane,
    ),
    ("agent_lineage", (AGENT_LINEAGE_COMPONENT,), erase_agent_lineage_plane),
    ("pattern_discovery", (PATTERN_DISCOVERY_COMPONENT,), erase_pattern_discovery_plane),
    ("venue_account_links", (VENUE_ACCOUNT_LINKS_COMPONENT,), erase_venue_account_links_plane),
    ("propagation_runs", (PROPAGATION_RUNS_COMPONENT,), erase_propagation_runs_plane),
    ("semantic_facts", (SEMANTIC_FACTS_COMPONENT,), erase_semantic_facts_plane),
    ("agentic_observability", (AGENTIC_OBSERVABILITY_COMPONENT,), erase_agentic_observability_plane),
    ("financial_holdings", (FINANCIAL_HOLDINGS_COMPONENT,), erase_financial_holdings_plane),
    ("agent_correlation", (AGENT_CORRELATION_COMPONENT,), erase_agent_correlation_plane),
    ("agent_communication", (AGENT_COMMUNICATION_COMPONENT,), erase_agent_communication_plane),
    ("agent_sessions", (AGENT_SESSION_COMPONENT,), erase_agent_session_plane),
    ("agent_case_files", (AGENT_CASE_FILE_COMPONENT,), erase_agent_case_file_plane),
    ("agent_world_recipes", (AGENT_WORLD_RECIPE_COMPONENT,), erase_agent_world_recipe_plane),
    ("ai_visibility", (AI_VISIBILITY_COMPONENT,), erase_ai_visibility_plane),
    ("work_evidence", (WORK_EVIDENCE_COMPONENT,), erase_work_evidence_plane),
    ("intelligence_findings", (INTELLIGENCE_FINDINGS_COMPONENT,), erase_intelligence_findings_plane),
    ("subject_app_state", (SUBJECT_APP_STATE_COMPONENT,), erase_subject_app_state_plane),
    ("audit_subject_pseudonyms", (AUDIT_SUBJECT_PSEUDONYMS_COMPONENT,), pseudonymize_audit_subject_plane),
    (
        "activity_session_episodes",
        (ACTIVITY_SESSION_EPISODES_COMPONENT,),
        erase_activity_session_episodes_plane,
    ),
    (
        "subject_computed_results",
        (SUBJECT_COMPUTED_RESULTS_COMPONENT,),
        erase_subject_computed_results_plane,
    ),
    ("cached_views", (CACHED_VIEWS_COMPONENT,), erase_cached_views_plane),
)
ML_ARTIFACT_COMPONENTS = (TRAINING_DATASETS_COMPONENT, MODEL_ARTIFACTS_COMPONENT)
IDENTITY_COMPONENTS = (
    IDENTITY_ALIASES_COMPONENT, IDENTITY_SUBJECTS_COMPONENT, GRAPH_EDGES_COMPONENT,
)
