"""Durable consent-erasure job (``consent.erasure`` on the jobs platform).

Replaces the fire-and-forget ``asyncio.create_task(handle_erasure_background(...))``
path in services/api/governance/consent/routes.py: the DSR route now opens a DSR propagation
record and durably enqueues a ``consent.erasure`` job, and this handler executes
the measurement erasure — so a process death between request and completion is
recovered by the jobs worker (lease sweep + retry) instead of silently lost.

Evidence contract: the handler marks a propagation step ONLY for a store it
actually erased, carrying that store's own receipt (row counts, the job id as the
audit pointer). ``MeasurementPrivacyHandler.handle_erasure`` decomposes into
per-store try blocks (touchpoint tombstones, conversion tombstones, journey
rebuild) that all live in the measurement/attribution store, so the
``attribution_records`` component is marked from that store's tombstone counts.

The handler then reaches the mobile plane, erasing three more stores — each in
its own isolated try/except and each marked with its OWN real erased-row count:
``continuation_records`` (continuations + selections), ``mobile_installations``
(installations + push_subscriptions), and ``client_sync_records``
(sync_change_log). A store is never marked with a fabricated count; a per-store
failure marks that component ``failed`` and keeps the whole job retryable.

The operator (kyber) device plane is erased the same way (M8-E1): three stores —
``kyber_trusted_devices``, ``kyber_webauthn_credentials``,
``kyber_device_proof_keys`` — each erased by the DSR subject as an operator id
and each marked with its own real erased-row count. The append-only
``kyber_device_approval_events`` audit ledger is NOT erased (preserve/legal hold).

Finally it reaches the semantic-intelligence plane, hard-deleting the subject's
semantic observations, sentiment, Gold aggregate state and review-queue rows and
marking the four semantic components (``semantic_observations``,
``sentiment_observations``, ``semantic_gold_state``, ``semantic_review_queue``)
with each store's own real erased-row receipt. These components were already
declared expected in ``dsr_propagation.models.DSR_COMPONENTS`` but were never
marked, so semantic data silently survived an erasure the DSR record reported as
``completed`` — a live compliance defect this handler closes.

The population-intelligence plane closes the same defect for cohort artifacts
(population360 P3.3): a subject's active memberships are erased as *governed
leaves* (``MEMBER_OF`` edge revoked, membership row -> ``left``, member_count
recomputed) and the three population components are marked with their own real
receipts — leaves for ``population_memberships``, and honest zero receipts for
the aggregate ``population_snapshots`` and tenant-owned ``populations`` rows.
These components are declared in ``DSR_COMPONENTS`` so every erasure request
seeds a pending step for each from birth.

The geographic-intelligence plane closes the same defect for the canonical
``location_facts`` store (geographic360 G4.5-C3): a subject's recorded location
facts are erased as *governed soft-revokes* (``lifecycle_state`` ``active`` ->
``revoked`` + ``revoked_at`` stamp — never a hard delete, so provenance stays
audit-visible while the fact becomes invisible to reads) and the
``location_facts`` component is marked with the store's own revoke count.
Declaring the component ensures every erasure request seeds a pending step for
it from birth.

The analytics event store closes the same defect for the ``events`` rows and
``sessions`` rollups the ``analytics_event_recorder`` stream projector writes:
the ``analytics_events`` component hard-deletes the subject's rows,
keyed on ``user_id`` and the request's ``anonymous_id`` when present, recomputes
other identities' session rollups that counted the subject's events, and drops
the tenant's cached analytics query results.

The ``web3_observations``, ``x402_commerce``, and
``risk_poisoning_evidence`` components also erase exact tenant-scoped
references from raw Web3 observations, x402 lifecycle records, and risk-owned
poisoning evidence, while honoring their storage-policy legal holds.

The entity-keyed stores add ``web3_observations``,
``x402_commerce``, ``risk_poisoning_evidence``,
``risk_intervention_records``, and ``social_relationship_evidence_events``: these planes delete
tenant rows with exact subject/source references, and x402 approval decisions
are also removed when their approval is erased. Each plane returns its own row
receipt.
"""

from __future__ import annotations

from typing import Any

from shared.common.common import utc_now
from shared.logger.logger import get_logger, metrics

from workers.jobs.handlers import (
    HANDLER_REGISTRY,
    JobContext,
    JobOutcome,
    register_handler,
)

logger = get_logger("aether.consent.erasure_jobs")

ERASURE_JOB_TYPE = "consent.erasure"

# The single dsr_propagation component the measurement erasure produces real
# evidence for (see module docstring).
MEASUREMENT_COMPONENT = "attribution_records"

# The mobile-plane dsr_propagation components this handler now erases and marks
# with each store's own real erased-row receipt:
#   continuation_records → continuations + selections
#   mobile_installations → installations + push_subscriptions
#   client_sync_records  → sync_change_log
MOBILE_CONTINUATION_COMPONENT = "continuation_records"
MOBILE_INSTALLATION_COMPONENT = "mobile_installations"
MOBILE_CLIENT_SYNC_COMPONENT = "client_sync_records"

# Cross-device journey handoff rows carry only anonymous IDs (source and
# destination), no user_id, so they are located through the request's
# ``anonymous_id``. A user-id-only request has nothing to look them up by; those
# rows are bounded by the 90-day retention sweep (journey_handoff_sweep).
JOURNEY_HANDOFF_COMPONENT = "journey_handoffs"

# The operator (kyber) device-plane components (M8-E1). A data-subject erasure
# that names an operator physically erases the device personal data: trusted
# devices, WebAuthn credentials and device proof keys. The append-only
# ``kyber_device_approval_events`` audit ledger is deliberately NOT covered —
# storage policy is ``preserve``/legal hold, and a DSR must not destroy the
# evidence of who approved which machine.
KYBER_DEVICE_COMPONENT = "kyber_trusted_devices"
KYBER_WEBAUTHN_COMPONENT = "kyber_webauthn_credentials"
KYBER_PROOF_KEY_COMPONENT = "kyber_device_proof_keys"

# The population-plane dsr_propagation components (population360 P3.3). None of
# the pre-P3.3 26 components touched the population tables, so a data subject's
# cohort memberships silently survived an erasure the DSR record reported as
# ``completed``. The erasure handler now closes that gap:
#   population_memberships → governed leave for every active membership of the
#                            subject (edge revoked + row -> ``left``)
#   population_snapshots   → aggregate rows hold no subject identity; receipt 0
#   populations            → population objects + immutable definition contracts
#                            are tenant artifacts, not subject personal data;
#                            receipt 0
# Each affected population's materialised ``member_count`` is recomputed from
# active memberships so no read ever counts an erased member.
POPULATION_MEMBERSHIP_COMPONENT = "population_memberships"
POPULATION_SNAPSHOT_COMPONENT = "population_snapshots"
POPULATION_RECORDS_COMPONENT = "populations"

# The population-plane erasure executes a governed leave for each active
# membership. This actor stamps the membership-edge revocation and ledger rows.
POPULATION_ERASURE_ACTOR = "dsr_erasure_job"
POPULATION_ERASURE_LEAVE_REASON = "dsr_erasure"

# The geographic-plane dsr_propagation component (geographic360 G4.5-C3). The
# canonical ``location_facts`` store held subject location facts that no
# pre-G4.5 registry component touched, so they survived an erasure the DSR
# record reported as completed. This handler now erases the geographic plane:
#   location_facts → governed soft-revoke for every ACTIVE location fact of the
#                    subject (lifecycle_state -> ``revoked`` + stamp — never a
#                    hard delete), receipt = the store's own revoke count
LOCATION_FACTS_COMPONENT = "location_facts"

# The geographic-plane erasure executes a governed soft-revoke per active fact.
# This actor/reason stamp the revoke envelope (mirrors the population plane).
LOCATION_FACT_ERASURE_ACTOR = "dsr_erasure_job"
LOCATION_FACT_ERASURE_REASON = "dsr_erasure"

# The analytics event-store dsr_propagation component. The
# ``analytics_event_recorder`` stream projector writes one ``events`` row per
# validated SDK event (carrying ``user_id`` / ``anonymous_id``) plus a
# per-session ``sessions`` rollup; this component erases both for the subject:
#   analytics_events → hard-delete (the tenant-erasure semantics for these
#                      tables) of the subject's ``events`` rows and of the
#                      analytics session rollups attributed to the subject;
#                      rollups of OTHER identities that counted the subject's
#                      events are recomputed (reported as artifacts_impacted)
# Keyed on the DSR ``user_id`` and, when the request carries it, the
# ``anonymous_id``. records_impacted = events deleted + sessions deleted. The
# tenant's cached analytics query results are invalidated so no cached read
# serves an erased event.
ANALYTICS_EVENTS_COMPONENT = "analytics_events"


def _kyber_device_eraser(repo_cls: type) -> Any:
    """Build a mobile-eraser-shaped hook for one kyber device store.

    The mobile erasure loop calls ``erase(scope, user_id)``; kyber device stores
    are operator-keyed and NOT tenant-scoped, so the hook ignores ``scope`` and
    erases by the DSR subject. A subject who is not an operator (the normal
    tenant-DSR case) erases 0 rows and is marked ``completed`` with a real zero
    receipt — the hook is idempotent and never fabricates a count.
    """

    async def _erase(_scope: str, operator_id: str) -> int:
        return await repo_cls().delete_by_operator(operator_id)

    return _erase


# The semantic-intelligence-plane dsr_propagation components. These four are
# declared as expected components in dsr_propagation.models.DSR_COMPONENTS, so
# every erasure request opens a `pending` step for each — but nothing ever
# marked them, so a subject's semantic observations/sentiment/Gold-state/review
# rows silently survived a DSR erasure that reported "completed". This handler
# now erases the semantic plane and marks each component with its OWN real
# erased-row receipt, derived from the privacy handler's per-table counts:
#   semantic_observations → silver_semantic_observations + semantic memories
#                           + context cards + embedding metadata
#                           + workflow definitions + entity_mentions + subject_links + claims
#                           + shadow_divergences
#   sentiment_observations → silver_sentiment_observations
#   semantic_gold_state    → gold_entity_semantic_state + gold_entity_sentiment_state
#   semantic_review_queue  → semantic_review_queue
SEMANTIC_OBSERVATIONS_COMPONENT = "semantic_observations"
SEMANTIC_SENTIMENT_COMPONENT = "sentiment_observations"
SEMANTIC_GOLD_COMPONENT = "semantic_gold_state"
SEMANTIC_REVIEW_QUEUE_COMPONENT = "semantic_review_queue"


def _semantic_component_receipts(deleted: dict) -> dict[str, int]:
    """Fold the privacy handler's per-table erased-row counts onto the four
    semantic dsr_propagation components, so each component carries its OWN
    real receipt (never a fabricated or double-counted total)."""

    def _n(key: str) -> int:
        return int(deleted.get(key, 0) or 0)

    return {
        SEMANTIC_OBSERVATIONS_COMPONENT: (
            _n("silver_semantic_observations")
            + _n("semantic_memory_records")
            + _n("semantic_context_cards")
            + _n("semantic_embedding_metadata")
            + _n("workflow_definition_revisions")
            + _n("silver_semantic_entity_mentions")
            + _n("silver_semantic_subject_links")
            + _n("silver_semantic_claims")
            + _n("semantic_shadow_divergences")
        ),
        SEMANTIC_SENTIMENT_COMPONENT: _n("silver_sentiment_observations"),
        SEMANTIC_GOLD_COMPONENT: (
            _n("gold_entity_semantic_state") + _n("gold_entity_sentiment_state")
        ),
        SEMANTIC_REVIEW_QUEUE_COMPONENT: _n("semantic_review_queue"),
    }


async def _erase_population_plane(tenant_id: str, entity_id: str) -> dict[str, int]:
    """Governed population-plane erasure for one data subject (population360 P3.3).

    Erases every *active* cohort membership the subject holds, then recomputes
    each affected population's materialised ``member_count``. Each membership is
    a governed leave (``PopulationMembershipGovernor.remove_membership``) — the
    ``MEMBER_OF`` edge is soft-revoked and the membership row transitions to
    ``left``, never a hard delete, so the append-only membership/definition
    ledgers stay intact and the close-and-append honesty P3.1 guarantees holds
    under erasure too. A missing or foreign-tenant population row is skipped
    rather than erased across tenants (defence in depth).

    Receipts (one per dsr_propagation component, each the store's OWN count):
      population_memberships -> number of governed leaves executed
      population_snapshots   -> 0 (aggregate rows hold no subject identity)
      populations            -> 0 (population objects + immutable definition
                                contracts are tenant artifacts, not subject
                                personal data — the tenant, not the erased
                                subject, owns the cohort definition)

    The snapshots/objects zero receipts are honest: ``mark_step`` accepts a real
    zero. Only memberships carry subject identity.
    """
    from identity.population.governance import PopulationMembershipGovernor
    from identity.population.registry import membership_repo, population_repo

    memberships = await membership_repo.active_memberships_for_subject(
        tenant_id, entity_id
    )
    leaves = 0
    affected: set[str] = set()
    if memberships:
        # The governor's gateway resolves the process graph client lazily
        # (module singleton or provider registry) — zero cost when no active
        # membership exists.
        governor = PopulationMembershipGovernor(graph_client=None)
        for row in memberships:
            population = await population_repo.find_by_id(row["population_id"])
            if population is None or population.get("tenant_id") != tenant_id:
                continue
            await governor.remove_membership(
                population=population,
                entity_id=row["entity_id"],
                reason=POPULATION_ERASURE_LEAVE_REASON,
                tenant_id=tenant_id,
                actor_id=POPULATION_ERASURE_ACTOR,
            )
            leaves += 1
            affected.add(row["population_id"])
    # Recompute each affected population's materialised count from *active*
    # memberships (scheduler parity) so no read ever counts an erased member.
    for population_id in affected:
        active = await membership_repo.count_active_members(population_id)
        await population_repo.update(population_id, {"member_count": active})
    return {
        POPULATION_MEMBERSHIP_COMPONENT: leaves,
        POPULATION_SNAPSHOT_COMPONENT: 0,
        POPULATION_RECORDS_COMPONENT: 0,
    }


async def _erase_location_plane(tenant_id: str, entity_id: str) -> dict[str, int]:
    """Governed geographic-plane erasure for one data subject (G4.5-C3).

    Erases every active and superseded location fact the subject holds as a **governed
    soft-revoke** (``graph.geo.location_facts`` — ``lifecycle_state``
    ``active`` -> ``revoked`` + ``revoked_by``/``revoke_reason``/``revoked_at``
    stamp, never a hard delete). The soft-revoke keeps the fact audit-visible
    while making it invisible to every geographic360 read, which is exactly the
    honesty the projection relies on — the DSR receipt is the store's OWN count
    of governed revokes executed for this subject within this tenant.

    Subject-kind note: a DSR names a *data subject*, which the geographic store
    records as subject_type ``entity`` (the ``population``/``source`` kinds hold
    no subject personal data). ``revoke_facts_for_subject`` is tenant-scoped and
    fail-closed across tenants, so one tenant's erasure never touches another's.
    """
    from graph.geo.location_facts import location_fact_repo

    revoked = await location_fact_repo.revoke_facts_for_subject(
        tenant_id,
        "entity",
        entity_id,
        actor_id=LOCATION_FACT_ERASURE_ACTOR,
        reason=LOCATION_FACT_ERASURE_REASON,
    )
    return {LOCATION_FACTS_COMPONENT: revoked}


class AnalyticsCacheInvalidationError(RuntimeError):
    """The analytics rows were erased but the tenant query cache was not dropped.

    Carries the store's receipt: the deletes have committed, so a retry erases
    nothing and would otherwise record a zero receipt for the component.
    """

    def __init__(self, receipt: dict[str, int], cause: BaseException) -> None:
        super().__init__(f"analytics query cache invalidation failed: {cause}")
        self.receipt = receipt


async def _prior_analytics_receipt(
    propagation_request_id: str, tenant_id: str
) -> dict[str, int]:
    """Counts an earlier, unfinished attempt already recorded on the component."""
    from governance.dsr_propagation.service import dsr_propagation_service

    status = await dsr_propagation_service.status(propagation_request_id, tenant_id=tenant_id)
    step = next(
        (c for c in status["components"] if c.get("component") == ANALYTICS_EVENTS_COMPONENT),
        None,
    )
    if not step or step.get("status") == "completed":
        return {"records_impacted": 0, "artifacts_impacted": 0}
    return {
        "records_impacted": int(step.get("records_impacted") or 0),
        "artifacts_impacted": int(step.get("artifacts_impacted") or 0),
    }


async def _erase_analytics_plane(
    tenant_id: str, user_id: str, anonymous_id: str | None = None
) -> dict[str, int]:
    """Analytics event-store erasure for one data subject.

    Delegates to ``AnalyticsRepository.erase_subject`` (tenant-scoped on every
    statement, idempotent, one transaction on PostgreSQL), then drops the
    tenant's cached ``/v1/analytics/events/query`` results and retires its
    query-cache generation. A cache failure
    raises ``AnalyticsCacheInvalidationError`` (carrying the committed receipt)
    so the plane is marked ``failed`` and the job retries, rather than
    completing while a cached read could still serve an erased event.

    Returns the component receipt: ``records_impacted`` (events + session
    rollups deleted) and ``artifacts_impacted`` (other identities' session
    rollups recomputed without the subject's events).
    """
    from dependencies.providers import get_registry
    from repositories.repos import AnalyticsRepository, analytics_query_cache_pattern

    cache = get_registry().cache
    repo = AnalyticsRepository(cache)
    erased = await repo.erase_subject(tenant_id, user_id, anonymous_id)
    receipt = {
        "records_impacted": erased["events_deleted"] + erased["sessions_deleted"],
        "artifacts_impacted": erased["sessions_recomputed"],
    }
    try:
        await cache.delete_pattern(analytics_query_cache_pattern(tenant_id))
        # Also retire the generation: a read that raced the deletes and wrote
        # its pre-erasure result back after the pattern delete is keyed under
        # the old generation, which no read uses again.
        await repo.invalidate_query_cache(tenant_id)
    except Exception as exc:
        raise AnalyticsCacheInvalidationError(receipt, exc) from exc
    return receipt


# Components executed by the completeness planes (services/api/governance/consent/erasure_planes.py).
# Listed here as literals so the DSR coverage gate
# (scripts/release/check_dsr_coverage.py) can prove every DSR_COMPONENTS entry
# is wired to an executor in this job.
COMPLETENESS_PLANE_COMPONENTS: tuple[str, ...] = (
    "identity_aliases",
    "identity_subjects",
    "graph_edges",
    "profile360_snapshots",
    "feature_rows",
    "training_datasets",
    "model_artifacts",
    "prediction_drift_buffers",
    "exports",
    "audit_exports",
    "cached_tenant_views",
    "replay_bundles",
    "reward_decisions",
    "connector_derived_records",
    "financial_value_snapshots",
    "silver_facts",
    "bronze_events",
)

# Receipt statuses that are assessments of retained/offline state (a count of
# what EXISTS), not erasures (a count of what was REMOVED): a retry reports the
# current assessment instead of adding it to a prior one.
_ASSESSMENT_STATUSES = frozenset({"skipped_legal_hold", "requires_manual_review"})


async def _run_completeness_planes(
    propagation_request_id: str,
    ctx: JobContext,
    user_id: str,
    anonymous_id: str | None,
) -> list[str]:
    """Execute every completeness plane and mark its components.

    Evidence contract (mirrors the planes above): each plane is its own
    isolated try/except; a failure marks that plane's components ``failed``
    (the job then fails and the worker retries — every plane is idempotent).
    A retried erasure plane that already completed in an earlier attempt adds
    that attempt's committed counts, so rows erased before the retry are never
    reported as zero. The ML-artifact assessment reads the feature plane's
    training-eligible count; the identity planes (which destroy the
    user_id → entity mapping every other plane resolves through) run last and
    are deferred — marked ``failed`` — whenever another plane failed, so a
    retry can still resolve the subject.
    """
    from governance.consent import erasure_planes as planes
    from governance.dsr_propagation.service import dsr_propagation_service

    errors: list[str] = []
    tenant_id = ctx.tenant_id

    try:
        status = await dsr_propagation_service.status(
            propagation_request_id, tenant_id=tenant_id
        )
        prior = {c.get("component"): c for c in status["components"]}
    except Exception:  # noqa: BLE001 — prior receipts are an optimisation
        logger.warning("could not read prior DSR receipts", exc_info=True)
        prior = {}

    async def _fail(components: tuple[str, ...]) -> None:
        for component in components:
            try:
                await dsr_propagation_service.mark_step(
                    propagation_request_id,
                    component,
                    "failed",
                    tenant_id=tenant_id,
                    audit_event_id=ctx.job_id,
                )
            except Exception:  # noqa: BLE001 — never let marking abort
                logger.warning(
                    "failed to mark DSR component %s failed", component, exc_info=True
                )

    async def _mark(component: str, receipt: "planes.Receipt") -> None:
        evidence = receipt.evidence()
        previous = prior.get(component) or {}
        if (
            receipt.status not in _ASSESSMENT_STATUSES
            and previous.get("status") == "completed"
        ):
            for key in ("records_impacted", "artifacts_impacted"):
                evidence[key] += int(previous.get(key) or 0)
            for key in ("requires_retrain", "requires_recompute"):
                evidence[key] = evidence[key] or bool(previous.get(key))
        await dsr_propagation_service.mark_step(
            propagation_request_id,
            component,
            receipt.status,
            tenant_id=tenant_id,
            audit_event_id=ctx.job_id,
            **evidence,
        )
        if receipt.detail:
            logger.info(
                "DSR component %s receipt detail=%s", component, receipt.detail
            )

    all_components = tuple(dict.fromkeys(
        tuple(c for _, comps, _ in planes.ENTITY_PLANES for c in comps)
        + planes.ML_ARTIFACT_COMPONENTS
        + planes.IDENTITY_COMPONENTS
        # Keep explicit names here as well as in ENTITY_PLANES so static
        # coverage proves both newly connected stores are job-owned.
        + (
            "web3_observations",
            "x402_commerce",
            "risk_poisoning_evidence",
            "risk_intervention_records",
            "social_relationship_evidence_events",
            "agent_lineage_projection",
            "pattern_discovery",
            "venue_account_links",
            "propagation_runs",
            "semantic_facts",
            "agentic_observability_records",
            "financial_holdings_records",
            "agent_correlation_records",
            "agent_communication_records",
            "agent_session_records",
            "agent_case_files",
            "agent_world_recipes",
            "ai_visibility_records",
            "work_evidence_records",
            "intelligence_subject_findings",
            "activity_session_episodes",
            "subject_computed_results",
            "subject_app_state",
            "audit_subject_pseudonyms",
        )
    ))
    try:
        subject = await planes.resolve_subject(tenant_id, user_id, anonymous_id)
    except Exception as exc:  # noqa: BLE001 — nothing can run without the subject
        await _fail(all_components)
        return [f"subject_resolution: {exc}"]

    training_eligible: int | None = None
    for name, components, plane in planes.ENTITY_PLANES:
        try:
            receipts = await plane(subject)
            for component in components:
                await _mark(component, receipts[component])
            if name == "feature":
                training_eligible = int(
                    receipts[planes.FEATURE_ROWS_COMPONENT].detail.get(
                        "training_eligible", 0
                    )
                )
        except Exception as exc:  # noqa: BLE001 — isolate each plane
            errors.append(f"{name}: {exc}")
            await _fail(components)

    if training_eligible is None:
        errors.append("ml_artifacts: feature plane did not complete")
        await _fail(planes.ML_ARTIFACT_COMPONENTS)
    else:
        try:
            receipts = await planes.assess_ml_artifact_plane(subject, training_eligible)
            for component in planes.ML_ARTIFACT_COMPONENTS:
                await _mark(component, receipts[component])
        except Exception as exc:  # noqa: BLE001 — isolate the ML plane
            errors.append(f"ml_artifacts: {exc}")
            await _fail(planes.ML_ARTIFACT_COMPONENTS)

    if errors:
        # Defer the identity erasure: it removes the mapping a retry needs to
        # re-resolve the subject for the planes that just failed.
        errors.append("identity: deferred until every other plane completes")
        await _fail(planes.IDENTITY_COMPONENTS)
        return errors
    try:
        receipts = await planes.erase_identity_plane(subject)
        for component in planes.IDENTITY_COMPONENTS:
            await _mark(component, receipts[component])
    except Exception as exc:  # noqa: BLE001 — isolate the identity plane
        errors.append(f"identity: {exc}")
        await _fail(planes.IDENTITY_COMPONENTS)
    return errors


def register_consent_erasure_handler() -> None:
    """Register the internal-only erasure job handler exactly once at startup."""
    if ERASURE_JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(ERASURE_JOB_TYPE, tenant_invocable=False)
    async def _handle(payload: dict, ctx: JobContext) -> JobOutcome:
        # Local imports keep startup registration free of repository imports.
        from repositories.repos import ConsentRepository
        from governance.dsr_propagation.service import dsr_propagation_service
        from journeys.measurement.privacy import handle_erasure_background

        user_id = str(payload.get("user_id") or "")
        if not user_id:
            return JobOutcome(status="failed", result={}, error="user_id is required")
        propagation_request_id = payload.get("propagation_request_id")
        dsr_id = payload.get("dsr_id")

        if propagation_request_id:
            await dsr_propagation_service.mark_step(
                propagation_request_id,
                MEASUREMENT_COMPONENT,
                "running",
                tenant_id=ctx.tenant_id,
            )

        result = await handle_erasure_background(
            ctx.tenant_id, user_id, str(payload.get("anonymous_id") or "") or None
        )
        errors = [str(e) for e in (result.get("errors") or [])]
        records_impacted = sum(
            int(result.get(key) or 0)
            for key in ("touchpoints_tombstoned", "conversions_tombstoned", "activities_tombstoned")
        )

        if propagation_request_id:
            step_status = "failed" if errors else "completed"
            # Evidence is the store's OWN receipt: the rows it tombstoned and
            # the durable job id as the audit pointer for this execution.
            await dsr_propagation_service.mark_step(
                propagation_request_id,
                MEASUREMENT_COMPONENT,
                step_status,
                tenant_id=ctx.tenant_id,
                records_impacted=records_impacted,
                requires_recompute=not bool(result.get("journey_rebuild_triggered")),
                audit_event_id=ctx.job_id,
            )
            # Program 3 M2: attach the re-attribution correction as DSR
            # propagation evidence on the same attribution_records component —
            # additive to the tombstone receipt above, only when re-attribution
            # actually ran (a profile with affected conversions).
            reattribution_summary = result.get("reattribution")
            if reattribution_summary:
                await dsr_propagation_service.record_reattribution(
                    propagation_request_id,
                    reattribution_summary,
                    tenant_id=ctx.tenant_id,
                    component=MEASUREMENT_COMPONENT,
                )

        # ── Mobile continuation / installation / client-sync stores ──────────
        # Each store is erased in its OWN try/except so one store's failure never
        # blocks the others, and each component is marked with that store's REAL
        # erased-row count (never a fabricated receipt). Only marked when a
        # propagation record exists (mirrors the measurement guard above).
        if propagation_request_id:
            from ingestion.client_sync import service as client_sync_service
            from journeys.continuation import service as continuation_service
            from governance.kyber.devices.repository import (
                DeviceProofKeyRepository,
                TrustedDeviceRepository,
                WebAuthnCredentialRepository,
            )
            from ingestion.mobile import service as mobile_service

            # The three mobile stores isolate by ``t:{tenant_id}`` (installations +
            # push_subscriptions, continuations + selections, sync_change_log);
            # the kyber device stores are operator-keyed and ignore the scope,
            # erasing by the DSR subject as operator id (M8-E1).
            scope = mobile_service.tenant_scope(ctx.tenant_id)
            mobile_erasers = (
                (MOBILE_CONTINUATION_COMPONENT, continuation_service.erase_principal),
                (MOBILE_INSTALLATION_COMPONENT, mobile_service.erase_principal),
                (MOBILE_CLIENT_SYNC_COMPONENT, client_sync_service.erase_principal),
                (KYBER_DEVICE_COMPONENT, _kyber_device_eraser(TrustedDeviceRepository)),
                (KYBER_WEBAUTHN_COMPONENT, _kyber_device_eraser(WebAuthnCredentialRepository)),
                (KYBER_PROOF_KEY_COMPONENT, _kyber_device_eraser(DeviceProofKeyRepository)),
            )
            for component, erase in mobile_erasers:
                try:
                    erased = await erase(scope, user_id)
                except Exception as exc:  # noqa: BLE001 — isolate per-store failure
                    errors.append(f"{component}: {exc}")
                    try:
                        await dsr_propagation_service.mark_step(
                            propagation_request_id,
                            component,
                            "failed",
                            tenant_id=ctx.tenant_id,
                            audit_event_id=ctx.job_id,
                        )
                    except Exception:  # noqa: BLE001 — never let evidence-marking abort the loop
                        logger.warning(
                            "failed to mark DSR component %s failed", component, exc_info=True
                        )
                    continue
                # Evidence is the store's OWN receipt: the rows it erased + the
                # durable job id as the audit pointer for this execution.
                await dsr_propagation_service.mark_step(
                    propagation_request_id,
                    component,
                    "completed",
                    tenant_id=ctx.tenant_id,
                    records_impacted=int(erased),
                    audit_event_id=ctx.job_id,
                )

            # ── Semantic-intelligence plane ──────────────────────────────────
            # Erase the subject's semantic observations, sentiment, Gold state
            # and review-queue rows through the semantic privacy handler, then
            # mark each of the four semantic components with its own real
            # erased-row receipt. The whole plane is one isolated try/except:
            # any failure marks all four components ``failed`` and keeps the job
            # retryable (the underlying deletes are idempotent), mirroring the
            # measurement plane's all-or-nothing evidence contract.
            from intelligence.semantic_intelligence.service import (
                SemanticIntelligenceService,
            )

            semantic_components = (
                SEMANTIC_OBSERVATIONS_COMPONENT,
                SEMANTIC_SENTIMENT_COMPONENT,
                SEMANTIC_GOLD_COMPONENT,
                SEMANTIC_REVIEW_QUEUE_COMPONENT,
            )
            try:
                semantic_result = await SemanticIntelligenceService().erase_subject(
                    ctx.tenant_id, user_id
                )
                semantic_errors = [
                    str(e) for e in (semantic_result.get("errors") or [])
                ]
                receipts = _semantic_component_receipts(
                    semantic_result.get("deleted") or {}
                )
                if semantic_errors:
                    # A partial semantic failure fails the whole plane so the
                    # worker retries the idempotent erasure — never a "completed"
                    # step over data that may still survive.
                    errors.extend(f"semantic: {e}" for e in semantic_errors)
                    for component in semantic_components:
                        await dsr_propagation_service.mark_step(
                            propagation_request_id,
                            component,
                            "failed",
                            tenant_id=ctx.tenant_id,
                            audit_event_id=ctx.job_id,
                        )
                else:
                    for component in semantic_components:
                        await dsr_propagation_service.mark_step(
                            propagation_request_id,
                            component,
                            "completed",
                            tenant_id=ctx.tenant_id,
                            records_impacted=receipts[component],
                            audit_event_id=ctx.job_id,
                        )
            except Exception as exc:  # noqa: BLE001 — isolate the semantic plane
                errors.append(f"semantic: {exc}")
                for component in semantic_components:
                    try:
                        await dsr_propagation_service.mark_step(
                            propagation_request_id,
                            component,
                            "failed",
                            tenant_id=ctx.tenant_id,
                            audit_event_id=ctx.job_id,
                        )
                    except Exception:  # noqa: BLE001 — never let marking abort
                        logger.warning(
                            "failed to mark semantic DSR component %s failed",
                            component,
                            exc_info=True,
                        )

            # ── Population-intelligence plane (population360 P3.3) ───────────
            # None of the pre-P3.3 26 registry components touched the population
            # tables, so a subject's cohort memberships silently survived an
            # erasure the DSR record reported as completed. This handler now
            # performs a governed leave for every active membership the subject
            # holds (edge revoked + row -> ``left``), recomputes affected
            # member counts, and marks the three population components with
            # their OWN real receipts — the membership leaves for
            # ``population_memberships`` and honest zero receipts for the
            # aggregate/object artifacts. The whole plane is one isolated
            # try/except: any failure marks all three components ``failed`` and
            # keeps the job retryable (the governed leaves are idempotent).
            population_components = (
                POPULATION_MEMBERSHIP_COMPONENT,
                POPULATION_SNAPSHOT_COMPONENT,
                POPULATION_RECORDS_COMPONENT,
            )
            try:
                population_receipts = await _erase_population_plane(
                    ctx.tenant_id, user_id
                )
                for component in population_components:
                    await dsr_propagation_service.mark_step(
                        propagation_request_id,
                        component,
                        "completed",
                        tenant_id=ctx.tenant_id,
                        records_impacted=population_receipts[component],
                        audit_event_id=ctx.job_id,
                    )
            except Exception as exc:  # noqa: BLE001 — isolate the population plane
                errors.append(f"population: {exc}")
                for component in population_components:
                    try:
                        await dsr_propagation_service.mark_step(
                            propagation_request_id,
                            component,
                            "failed",
                            tenant_id=ctx.tenant_id,
                            audit_event_id=ctx.job_id,
                        )
                    except Exception:  # noqa: BLE001 — never let marking abort
                        logger.warning(
                            "failed to mark population DSR component %s failed",
                            component,
                            exc_info=True,
                        )

            # ── Geographic-intelligence plane (geographic360 G4.5-C3) ────────
            # The canonical ``location_facts`` store was not among the pre-G4.5
            # registry components, so a subject's recorded location facts
            # silently survived an erasure the DSR record reported as completed.
            # This handler now performs a governed soft-revoke for every active
            # fact the subject holds (``active`` -> ``revoked`` + stamp) and
            # marks the ``location_facts`` component with the store's OWN revoke
            # count. One isolated try/except mirrors the population plane: a
            # failure marks the component ``failed`` and keeps the job retryable
            # (the governed revokes are idempotent).
            try:
                location_receipt = await _erase_location_plane(
                    ctx.tenant_id, user_id
                )
                await dsr_propagation_service.mark_step(
                    propagation_request_id,
                    LOCATION_FACTS_COMPONENT,
                    "completed",
                    tenant_id=ctx.tenant_id,
                    records_impacted=location_receipt[LOCATION_FACTS_COMPONENT],
                    audit_event_id=ctx.job_id,
                )
            except Exception as exc:  # noqa: BLE001 — isolate the geographic plane
                errors.append(f"geographic: {exc}")
                try:
                    await dsr_propagation_service.mark_step(
                        propagation_request_id,
                        LOCATION_FACTS_COMPONENT,
                        "failed",
                        tenant_id=ctx.tenant_id,
                        audit_event_id=ctx.job_id,
                    )
                except Exception:  # noqa: BLE001 — never let marking abort
                    logger.warning(
                        "failed to mark geographic DSR component %s failed",
                        LOCATION_FACTS_COMPONENT,
                        exc_info=True,
                    )

            # ── Analytics event store ────────────────────────────────────────
            # The analytics_event_recorder projector persists the subject's
            # SDK events (events) and session rollups (sessions). Hard-delete
            # them, keyed on user_id and — when the DSR carries it — the
            # anonymous_id, and mark ``analytics_events`` with the store's OWN
            # counts. One isolated try/except mirrors the geographic plane: a
            # failure marks the component ``failed`` and keeps the job
            # retryable (the deletes are idempotent).
            # A retried attempt adds the counts an earlier attempt recorded
            # before failing, so committed deletes are never reported as zero.
            prior_analytics = {"records_impacted": 0, "artifacts_impacted": 0}
            try:
                prior_analytics = await _prior_analytics_receipt(
                    propagation_request_id, ctx.tenant_id
                )
                analytics_receipt = await _erase_analytics_plane(
                    ctx.tenant_id,
                    user_id,
                    str(payload.get("anonymous_id") or "") or None,
                )
                await dsr_propagation_service.mark_step(
                    propagation_request_id,
                    ANALYTICS_EVENTS_COMPONENT,
                    "completed",
                    tenant_id=ctx.tenant_id,
                    records_impacted=prior_analytics["records_impacted"]
                    + analytics_receipt["records_impacted"],
                    artifacts_impacted=prior_analytics["artifacts_impacted"]
                    + analytics_receipt["artifacts_impacted"],
                    audit_event_id=ctx.job_id,
                )
            except Exception as exc:  # noqa: BLE001 — isolate the analytics plane
                errors.append(f"analytics: {exc}")
                committed = (
                    {
                        key: prior_analytics[key] + exc.receipt[key]
                        for key in ("records_impacted", "artifacts_impacted")
                    }
                    if isinstance(exc, AnalyticsCacheInvalidationError)
                    else {}
                )
                try:
                    await dsr_propagation_service.mark_step(
                        propagation_request_id,
                        ANALYTICS_EVENTS_COMPONENT,
                        "failed",
                        tenant_id=ctx.tenant_id,
                        audit_event_id=ctx.job_id,
                        **committed,
                    )
                except Exception:  # noqa: BLE001 — never let marking abort
                    logger.warning(
                        "failed to mark analytics DSR component %s failed",
                        ANALYTICS_EVENTS_COMPONENT,
                        exc_info=True,
                    )

            # ── Journey handoff rows (anonymous-ID keyed) ────────────────────
            try:
                from repositories.journey_handoff_repo import get_journey_handoff_repository

                handoff_anonymous_id = str(payload.get("anonymous_id") or "")
                erased_handoffs = (
                    await get_journey_handoff_repository().delete_by_anonymous_id(
                        ctx.tenant_id, handoff_anonymous_id
                    )
                    if handoff_anonymous_id else 0
                )
                await dsr_propagation_service.mark_step(
                    propagation_request_id,
                    JOURNEY_HANDOFF_COMPONENT,
                    "completed",
                    tenant_id=ctx.tenant_id,
                    records_impacted=int(erased_handoffs),
                    audit_event_id=ctx.job_id,
                )
            except Exception as exc:  # noqa: BLE001 — isolate this store
                errors.append(f"{JOURNEY_HANDOFF_COMPONENT}: {exc}")
                try:
                    await dsr_propagation_service.mark_step(
                        propagation_request_id,
                        JOURNEY_HANDOFF_COMPONENT,
                        "failed",
                        tenant_id=ctx.tenant_id,
                        audit_event_id=ctx.job_id,
                    )
                except Exception:  # noqa: BLE001 — never let marking abort
                    logger.warning(
                        "failed to mark DSR component %s failed",
                        JOURNEY_HANDOFF_COMPONENT,
                        exc_info=True,
                    )

            # ── Completeness planes (services/api/governance/consent/erasure_planes.py) ─────
            # The fifteen registry components nothing executed before (identity,
            # graph, Profile 360, features, ML, exports, caches, replay, rewards,
            # connectors, financial snapshots) plus Silver facts and the
            # hash-chained Bronze tier. Each plane is isolated; the identity
            # planes run last and only when every entity-keyed plane succeeded.
            errors.extend(
                await _run_completeness_planes(
                    propagation_request_id,
                    ctx,
                    user_id,
                    str(payload.get("anonymous_id") or "") or None,
                )
            )

        if not errors:
            # An export that started after the request but before the data was
            # gone holds the newer epoch and the subject's data. Advance once
            # more now the erasure is done, so such exports are refused too
            # (PC-05). A failed advance fails the attempt, which is retried.
            from governance.policy.revocation_epoch import revocation_epochs

            try:
                await revocation_epochs.advance(
                    ctx.tenant_id, reason="erasure_completed", actor_id="consent.erasure",
                )
            except Exception as exc:  # noqa: BLE001 - any failure keeps the job retrying
                errors.append(f"revocation_epoch: {exc}")

        if dsr_id:
            repo = ConsentRepository()
            record_id = f"dsr_{dsr_id}"
            dsr_row = await repo.find_by_id(record_id)
            if dsr_row is not None and dsr_row.get("tenant_id") == ctx.tenant_id:
                update = {
                    "status": "failed" if errors else "completed",
                    "erasure_result": result,
                    "propagation_request_id": propagation_request_id,
                }
                if not errors:
                    # Only an erasure that finished answers the request; a
                    # failed attempt is retried and stays on the deadline clock.
                    update["completed_at"] = utc_now().isoformat()
                await repo.update(record_id, update)

        await ctx.emit_event(
            "consent.erasure.measurement",
            {
                "user_id": user_id,
                "dsr_id": dsr_id,
                "propagation_request_id": propagation_request_id,
                "records_impacted": records_impacted,
                "journey_rebuild_triggered": bool(result.get("journey_rebuild_triggered")),
                "errors": errors,
            },
        )
        metrics.increment(
            "consent_erasure_jobs",
            labels={"outcome": "failed" if errors else "succeeded"},
        )

        if errors:
            # Every operation above is idempotent, so a per-store failure is
            # retryable: fail the attempt and let the worker re-run the whole
            # erasure with backoff (dead-letter after max attempts).
            return JobOutcome(status="failed", result=result, error="; ".join(errors))
        return JobOutcome(status="succeeded", result=result)
