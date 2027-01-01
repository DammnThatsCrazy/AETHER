"""One builder for the Agent360 behavior read model (WO-110).

The behavior read model is served two ways: the
``GET /v1/agent/agents/{agent_ref}/behavior`` route and the behavior sections
of the registered ``agent360`` projection provider. Both call
:func:`build_agent_behavior_read_model`, so the two can never disagree.

The model is a rebuildable projection over tenant-scoped Silver facts
(ADR-AB-002). Nothing here writes Bronze, Silver, identity or graph state
(ADR-AB-008). Agent refs are source-reported; this is not identity resolution.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Optional

from shared.common.all_rows import ALL_ROWS
from shared.logger.logger import get_logger

logger = get_logger("aether.service.agent.behavior")

BEHAVIOR_FACT_LIMIT = 1000
SILVER_TABLE = "silver_agent_execution_facts"


@dataclass(frozen=True)
class BehaviorInputs:
    """Bounded, tenant-scoped inputs for one agent's behavior model."""

    facts: list[Any]
    truncated: bool
    grants: list[dict[str, Any]]
    handoffs: list[dict[str, Any]] = field(default_factory=list)


async def load_behavior_facts(tenant_id: str, agent_ref: str, *, analytics: Any = None) -> tuple[list[Any], bool]:
    """Bounded tenant-scoped Silver facts for one agent plus the tenant's spawn edges."""
    from intelligence.agent_behavior.facts import normalize_rows

    if analytics is None:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        analytics = AnalyticsRepository(get_cache())
    # query_silver clamps its limit to 1,000, so asking it for LIMIT + 1 rows can
    # never reveal truncation; the paged read reports whether more rows exist.
    rows, _cursor, truncated = await analytics.query_silver_page(
        SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": agent_ref}, limit=BEHAVIOR_FACT_LIMIT,
    )
    # Descendant discovery uses only these edges, so an unread edge can hide a
    # whole subtree; edges still unread at the page cap mark the inputs truncated.
    spawns, spawns_truncated = await _load_spawn_edges(analytics, tenant_id)
    truncated = truncated or spawns_truncated
    # The journey traverses descendants, so their activity is loaded too (bounded);
    # an unread descendant or a capped descendant read marks the inputs truncated.
    descendant_rows: list[dict[str, Any]] = []
    descendants, capped = _descendants(normalize_rows(spawns, tenant_id), agent_ref, MAX_JOURNEY_DESCENDANTS)
    truncated = truncated or capped
    for child in descendants:
        child_rows, _child_cursor, child_more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": child}, limit=BEHAVIOR_FACT_LIMIT,
        )
        descendant_rows.extend(child_rows[:BEHAVIOR_FACT_LIMIT])
        truncated = truncated or child_more
    # A spawn alone can name the wrong parent when the work came by delegation.
    handed, handed_truncated = await _load_delegations_into(analytics, tenant_id, agent_ref, spawns)
    truncated = truncated or handed_truncated
    return normalize_rows(rows[:BEHAVIOR_FACT_LIMIT] + descendant_rows + spawns + handed, tenant_id), truncated


MAX_JOURNEY_DESCENDANTS = 25
SPAWN_EDGE_MAX_PAGES = 10
MAX_PARENT_AGENTS = 25


async def _load_spawn_edges(analytics: Any, tenant_id: str) -> tuple[list[dict[str, Any]], bool]:
    """The tenant's spawn edges, paged; ``truncated`` when edges remain unread."""
    edges: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    for _ in range(SPAWN_EDGE_MAX_PAGES):
        rows, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "source_event_type": "agent_subagent_spawned"},
            limit=BEHAVIOR_FACT_LIMIT, cursor=cursor,
        )
        edges.extend(rows)
        if not more or not cursor:
            return edges, False
    return edges, True


async def _load_delegations_into(
    analytics: Any, tenant_id: str, agent_ref: str, spawns: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Delegations into the agent and each parent above it, over at most
    ``MAX_PARENT_AGENTS`` agents; ``truncated`` when some remain unread."""
    from intelligence.agent_behavior.facts import normalize_rows

    spawned_by: dict[str, set[str]] = {}
    for f in normalize_rows(spawns, tenant_id):
        if f.child_agent_ref and (parent := f.parent_agent_ref or f.agent_ref):
            spawned_by.setdefault(f.child_agent_ref, set()).add(parent)
    found: list[dict[str, Any]] = []
    truncated, seen, queue = False, {agent_ref}, [agent_ref]
    for _ in range(MAX_PARENT_AGENTS):
        if not queue:
            return found, truncated
        ref = queue.pop(0)
        rows, _cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "source_event_type": "agent_delegated_task",
                           "delegated_to_ref": ref}, limit=BEHAVIOR_FACT_LIMIT,
        )
        found.extend(rows)
        truncated = truncated or more
        parents = spawned_by.get(ref, set()) | {
            f.agent_ref for f in normalize_rows(rows, tenant_id) if f.agent_ref}
        queue.extend(sorted(parents - seen))
        seen |= parents
    return found, truncated or bool(queue)


def _descendants(spawn_facts: list[Any], root: str, limit: int) -> tuple[list[str], bool]:
    """Agents spawned (transitively) by ``root``, breadth-first, at most ``limit``."""
    from intelligence.agent_behavior.facts import fact_order

    children: dict[str, list[str]] = {}
    for f in sorted(spawn_facts, key=fact_order):
        if f.event_type == "agent_subagent_spawned" and f.agent_ref and f.child_agent_ref:
            kids = children.setdefault(f.agent_ref, [])
            if f.child_agent_ref not in kids:
                kids.append(f.child_agent_ref)
    seen, order, queue = {root}, [], list(children.get(root, []))
    while queue:
        ref = queue.pop(0)
        if ref in seen:
            continue
        seen.add(ref)
        if len(order) == limit:
            return order, True
        order.append(ref)
        queue.extend(children.get(ref, []))
    return order, False


WINDOW_FACT_PAGE_LIMIT = 1000
WINDOW_FACT_MAX_PAGES = 20


async def load_window_facts(
    tenant_id: str, agent_ref: str, window: tuple[str, str], *, analytics: Any = None,
) -> tuple[list[Any], bool]:
    """Facts for one agent inside ``[start, end)``, paged newest-first from the
    window's end until the window is passed. ``truncated`` is true only when the
    page cap is reached while rows inside the window remain unread."""
    from intelligence.agent_behavior.facts import normalize_rows
    from shared.temporal.instant import coerce_utc_lenient

    if analytics is None:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        analytics = AnalyticsRepository(get_cache())
    start, end = coerce_utc_lenient(window[0]), coerce_utc_lenient(window[1])
    if start is None or end is None:
        raise ValueError(f"invalid behavior window: {window!r}")
    inside: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    for _ in range(WINDOW_FACT_MAX_PAGES):
        rows, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": agent_ref},
            limit=WINDOW_FACT_PAGE_LIMIT, cursor=cursor, before=end,
        )
        passed_window = False
        for row in rows:
            at = coerce_utc_lenient(row.get("occurred_at"))
            if at is None:
                continue
            if at < start:
                passed_window = True
            elif at < end:
                inside.append(row)
        if passed_window or not more or not cursor:
            break
    else:
        return normalize_rows(inside, tenant_id), True
    spawns = await analytics.query_silver(
        SILVER_TABLE, {"tenant_id": tenant_id, "source_event_type": "agent_subagent_spawned"},
        limit=BEHAVIOR_FACT_LIMIT,
    )
    return normalize_rows(inside + spawns, tenant_id), False


@dataclass(frozen=True)
class TenantFacts:
    facts: list[Any]
    start: Optional[str]
    end: Optional[str]
    truncated: bool
    #: Agent, run and reference (of a decision, or of a task without one) of work that has older facts than these.
    earlier: frozenset[tuple[Optional[str], Optional[str], str]] = frozenset()
    #: The same for every task with older facts, also where each names a decision. Looked up only on request.
    begun: frozenset[tuple[Optional[str], Optional[str], str]] = frozenset()


TENANT_WINDOW = timedelta(days=30)
#: Read this much before the window, so that a decision which began just before it is not taken for a new one.
_MARGIN = timedelta(days=1)


async def load_tenant_facts(
    tenant_id: str, start: Optional[str] = None, end: Optional[str] = None, *, analytics: Any = None, whole_tasks: bool = False,
) -> TenantFacts:
    """Facts of every agent of one tenant, newest first until the window is passed.

    Without ``end`` the window ends at the newest recorded fact, and without ``start`` it is 30 days long.
    Facts after ``end`` are kept: a decision that began inside may have finished later. ``truncated`` when
    the page cap was reached before the window was: the window then starts at the oldest moment read whole."""
    from intelligence.agent_behavior.facts import normalize_rows
    from repositories.repos import canonical_utc_timestamp
    from shared.temporal.instant import coerce_utc_lenient

    if analytics is None:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        analytics = AnalyticsRepository(get_cache())
    first, last = coerce_utc_lenient(start), coerce_utc_lenient(end)
    found: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    truncated = True
    for _ in range(WINDOW_FACT_MAX_PAGES):
        rows, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id}, limit=WINDOW_FACT_PAGE_LIMIT, cursor=cursor)
        for row in rows:
            at = coerce_utc_lenient(row.get("occurred_at"))
            if at is None:
                continue
            last = last or at
            first = first or last - TENANT_WINDOW
            if at >= first - _MARGIN:
                found.append(row)
            else:
                more = False
        if not more or not cursor:
            truncated = False
            break
    if first and last and end is None:
        last = max(first, last)         # a period that starts after the newest fact ends where it starts
    if not found:
        return TenantFacts([], canonical_utc_timestamp(first) if first else None, canonical_utc_timestamp(last) if last else None, truncated)
    edge = first - _MARGIN
    if truncated:
        # Other facts of the oldest moment may not have been read, so it is dropped unless it is all there is.
        edge = coerce_utc_lenient(found[-1]["occurred_at"])
        newer = [row for row in found if coerce_utc_lenient(row["occurred_at"]) > edge]
        edge = coerce_utc_lenient(newer[-1]["occurred_at"]) if newer else edge
        found, first = newer or found, max(first, edge)
    earlier = await analytics.agent_work_before(
        tenant_id, edge, decisions={row["decision_ref"] for row in found if row.get("decision_ref")},
        tasks={row["task_ref"] for row in found if row.get("task_ref") and not row.get("decision_ref")})
    begun = await analytics.agent_tasks_before(tenant_id, edge, {row["task_ref"] for row in found if row.get("task_ref")}) if whole_tasks else ()
    return TenantFacts(normalize_rows(found, tenant_id), canonical_utc_timestamp(first),
                       canonical_utc_timestamp(last) if last else None, truncated, frozenset(earlier), frozenset(begun))


async def agent_decision_began(tenant_id: str, agent_ref: str, decision_ref: str, run_id: Optional[str] = None) -> Optional[str]:
    """When the oldest recorded fact of a decision happened, at any age, or None when there is none."""
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository, canonical_utc_timestamp
    from shared.temporal.instant import coerce_utc_lenient

    rows, _, _ = await AnalyticsRepository(get_cache()).query_silver_page(
        SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": agent_ref, "decision_ref": decision_ref, "run_id": run_id}, limit=1000)
    at = [moment for row in rows if (moment := coerce_utc_lenient(row.get("occurred_at")))]
    return canonical_utc_timestamp(min(at)) if at else None


async def load_own_history(tenant_id: str, agent_ref: str) -> tuple[list[Any], bool]:
    """Every fact the agent itself reported, and whether all of them were read."""
    from dependencies.providers import get_cache
    from intelligence.agent_behavior.facts import normalize_rows
    from repositories.repos import AnalyticsRepository

    analytics = AnalyticsRepository(get_cache())
    found: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    for _ in range(WINDOW_FACT_MAX_PAGES):
        rows, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": agent_ref},
            limit=WINDOW_FACT_PAGE_LIMIT, cursor=cursor,
        )
        found.extend(rows)
        if not more:
            return normalize_rows(found, tenant_id), True
        if not cursor:
            break
    return normalize_rows(found, tenant_id), False


MAX_HANDOFF_JOURNEYS = 5


async def _recorded_handoffs(tenant_id: str, agent_ref: str, facts: list[Any]) -> list[dict[str, Any]]:
    """Redeemed handoffs for journeys this agent itself reported.

    Only the journey id (already on the agent's facts) and the link basis are
    kept; session references stay with the handoff's own read. An unreadable
    store leaves the agent's journey declared, as if no handoff matched."""
    from config.settings import settings
    from journeys.handoff import service

    if not settings.identity_continuity.journey_handoff_enabled:
        return []
    journeys: list[str] = []
    for f in reversed(facts):
        ref = f.attr("journeyId", "journey_id") if f.agent_ref == agent_ref else None
        if isinstance(ref, str) and ref not in journeys:
            journeys.append(ref)
    found: list[dict[str, Any]] = []
    for journey_id in journeys[:MAX_HANDOFF_JOURNEYS]:
        try:
            rows = await service.list_handoffs(tenant_id, journey_id)
        except Exception as exc:  # noqa: BLE001 - optional evidence; the claim stays declared
            logger.warning("journey handoffs unavailable for agent journey: %s", type(exc).__name__)
            return []
        if any(row.get("link_basis") == service.LINK_BASIS_EXPLICIT for row in rows):
            found.append({"journey_id": journey_id, "link_basis": service.LINK_BASIS_EXPLICIT})
    return found


def within_deployments(facts: list[Any], agent_ref: str, deployments: Optional[set[str]]) -> list[Any]:
    """Drop the agent's own facts from deployments a binding does not name.

    ``None`` means no binding limits the read. A spawned worker's facts are kept:
    a binding names where the agent runs, not where its workers do."""
    if deployments is None:
        return facts
    return [f for f in facts if f.agent_ref != agent_ref or f.deployment_id in deployments]


async def load_grant_history(tenant_id: str, agent_ref: str,
                             canonical_agent_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Every grant that can explain this agent's work, ended ones included.

    With ``canonical_agent_id``, a verified binding makes ``agent_ref`` that Agent's
    runtime reference, so grants made to the Agent count too. Their grantee is
    given as the reference the facts use; the stored grant is not changed."""
    from repositories.repos import DelegationRepository

    repo = DelegationRepository()
    grants = list(await repo.history_for(agent_ref, tenant_id) or [])
    if canonical_agent_id and canonical_agent_id != agent_ref:
        grants += [{**g, "grantee_entity_id": agent_ref}
                   for g in await repo.history_for(canonical_agent_id, tenant_id) or []]
    return await _with_shared_budgets(tenant_id, agent_ref, grants)


MAX_BUDGET_AGENTS = 25


async def _with_shared_budgets(tenant_id: str, agent_ref: str, grants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each grant that names a shared budget, with what the person's other agents spent under it.

    An agent whose spends cannot be read, or read whole, leaves the budget ``budget_unread``."""
    from actions.delegation.authority_boundary import budget_of, spent_under
    from intelligence.agent_behavior.facts import normalize_rows
    from intelligence.agent_behavior.read_models import spends_of
    from repositories.repos import AnalyticsRepository, DelegationRepository

    budgets = {budget for g in grants if (budget := budget_of(g))}
    if not budgets:
        return grants
    from dependencies.providers import get_cache

    repo, analytics = DelegationRepository(), AnalyticsRepository(get_cache())
    given: list[dict[str, Any]] = []
    for grantor in sorted({person for person, _ in budgets}):
        start = len(given)
        while True:
            page = await repo.find_many({"tenant_id": tenant_id, "grantor_entity_id": grantor},
                                        limit=GRANT_READ_PAGE, offset=len(given) - start)
            given += page
            if len(page) < GRANT_READ_PAGE:
                break
    own = {g.get("delegation_id") for g in grants}
    shared = [g for g in given if budget_of(g) in budgets and g.get("delegation_id") not in own]
    agents = sorted({str(g["grantee_entity_id"]) for g in shared if g.get("grantee_entity_id")})
    unread = {budget_of(g) for g in shared if g.get("grantee_entity_id") in agents[MAX_BUDGET_AGENTS:]}
    spends: dict[Any, list[Any]] = {}
    for grantee in agents[:MAX_BUDGET_AGENTS]:
        theirs = [g for g in shared if g.get("grantee_entity_id") == grantee]
        runtime_ref, _, deployments = await resolve_runtime_ref(tenant_id, grantee)
        rows, more = [], True
        if runtime_ref is not None:
            rows, _, more = await analytics.query_silver_page(
                SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": runtime_ref}, limit=BEHAVIOR_FACT_LIMIT)
        if more:
            unread |= {budget_of(g) for g in theirs}
        if runtime_ref in (None, agent_ref):
            continue
        facts = within_deployments(normalize_rows(rows, tenant_id), runtime_ref, deployments)
        known = await repo.history_for(grantee, tenant_id) or []
        for budget in {budget_of(g) for g in theirs}:
            wanted = {g.get("delegation_id") for g in theirs if budget_of(g) == budget}
            spends.setdefault(budget, []).extend((s, spent_under(s, wanted, known)) for s in spends_of(facts, runtime_ref))
    return [{**g, "budget_spends": spends.get(budget, []), "budget_unread": budget in unread}
            if (budget := budget_of(g)) else g for g in grants]


async def bound_agents(tenant_id: str, agent_ref: str) -> dict[str, set[str]]:
    """The canonical Agents that a tenant administrator bound a runtime reference to, each with its deployments.

    A deployment bound to two Agents is ambiguous and names neither. Raises when bindings cannot be read."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    rows = await AgentDeploymentIdentityBindingRepository().find_many(
        filters={"tenant_id": tenant_id, "source_agent_ref": agent_ref, "status": "active"}, limit=ALL_ROWS)
    named: dict[str, set[str]] = {}
    for row in rows:
        if row.get("binding_authority") == "tenant_admin_explicit" and row.get("source_deployment_id") and row.get("canonical_agent_entity_id"):
            named.setdefault(str(row["source_deployment_id"]), set()).add(row["canonical_agent_entity_id"])
    found: dict[str, set[str]] = {}
    for deployment, agents in named.items():
        if len(agents) == 1:
            found.setdefault(next(iter(agents)), set()).add(deployment)
    return found


async def load_behavior_inputs(tenant_id: str, agent_ref: str, *, include_handoffs: bool = True,
                               deployments: Optional[set[str]] = None,
                               canonical_agent_id: Optional[str] = None) -> BehaviorInputs:
    facts, truncated = await load_behavior_facts(tenant_id, agent_ref)
    facts = within_deployments(facts, agent_ref, deployments)
    # Historical facts are judged against the grant that applied when each action
    # happened, so expired and revoked grants are loaded too; check_action and
    # decompose evaluate every grant's start, end and revocation per action.
    grants = await load_grant_history(tenant_id, agent_ref, canonical_agent_id)
    handoffs = await _recorded_handoffs(tenant_id, agent_ref, facts) if include_handoffs else []
    return BehaviorInputs(facts=facts, truncated=truncated, grants=grants, handoffs=handoffs)


async def resolve_runtime_ref(tenant_id: str, agent_id: str) -> tuple[Optional[str], str, Optional[set[str]]]:
    """``(runtime ref, basis, bound deployments)`` for an id that may be a canonical Agent.

    Uses the Agent 360 frame's own binding read, so the page panel and the frame
    agree. Several bound references are ambiguous: none is picked or merged. A
    canonical Agent's behavior is limited to the deployments its bindings name;
    a runtime reference asked for directly has no such limit (``None``)."""
    from actions.agent.agent360_provider import RepositoryAgent360Source

    source = RepositoryAgent360Source()
    bound = await source.bound_runtime_refs(tenant_id, agent_id)
    if bound is None:
        return None, "runtime_binding_unreadable", None
    if len(bound) > 1:
        return None, "ambiguous_runtime_binding", None
    if not bound:
        return agent_id, "source_reported", None
    runtime_ref = next(iter(bound))
    deployments = await source.bound_deployments(tenant_id, agent_id, runtime_ref)
    if not deployments:
        return None, "runtime_binding_unreadable", None
    return runtime_ref, "tenant_admin_explicit_binding", deployments


async def load_decision_detail(
    tenant_id: str, agent_ref: str, decision_id: str, *,
    run_id: Optional[str] = None, deployment_id: Optional[str] = None,
) -> tuple[Optional[dict[str, Any]], bool]:
    """``(decision detail, source truncated)`` for one decision of a tracked agent.

    None only when every fact was read and none belongs to the decision. When an
    unread part may hold it, or the runtime binding cannot settle which agent is
    meant, the detail says ``unknown`` and why."""
    from actions.agent.agent360_provider import REASON_BEHAVIOR_TRUNCATED
    from actions.agent_lineage.service import with_grant_maker
    from intelligence.agent_behavior.read_models import decision_detail

    def unknown(reason: str) -> dict[str, Any]:
        return {"state": "unknown", "reason": reason, "decision_id": decision_id, "envelope": None}

    # The id the behavior read was asked with works here too.
    runtime_ref, basis, bound_deployments = await resolve_runtime_ref(tenant_id, agent_ref)
    if runtime_ref is None:
        return unknown(basis), False
    facts, truncated = await load_behavior_facts(tenant_id, runtime_ref)
    facts = within_deployments(facts, runtime_ref, bound_deployments)
    # A historical decision is judged against the grant that applied at the time.
    grants = await with_grant_maker(
        tenant_id, await load_grant_history(tenant_id, runtime_ref, agent_ref if bound_deployments else None))
    detail = decision_detail(facts, decision_id, grants=grants, agent_ref=runtime_ref,
                             run_id=run_id, deployment_id=deployment_id)
    if detail is None and truncated:
        detail = unknown(REASON_BEHAVIOR_TRUNCATED)
    return detail, truncated


async def _review_binding(tenant_id: str, deployment_id: str, agent_ref: str) -> dict:
    from actions.agent.deployments import get_deployment_repository
    from actions.agent_marketplace.identity_binding import deployment_binding
    from repositories.repos import EntityRepository

    try:
        record = await get_deployment_repository().get_record(tenant_id, deployment_id)
        if (not record or record.get("tenant_id") != tenant_id or record.get("id") != deployment_id
                or record.get("agent_id") != agent_ref):
            return {"status": "unresolved"}
        return await deployment_binding(tenant_id, deployment_id, record, EntityRepository())
    except Exception:
        return {"status": "unavailable"}


def _binding_resolution(status: str, source: dict, candidates: list[dict]) -> str:
    """A reviewer verdict may agree with, or contradict, existing authoritative bindings."""
    records = [source, *candidates]
    if any(r["status"] == "unavailable" for r in records):
        return "unavailable"
    if any(r["status"] == "ambiguous" for r in records):
        return "conflict"
    if not candidates or any(r["status"] != "matched" for r in records):
        return "binding_required"
    canonical = source["canonical_agent_entity_id"]
    matches = [r["canonical_agent_entity_id"] == canonical for r in candidates]
    consistent = all(matches) if status == "confirmed" else not any(matches)
    return "resolved" if consistent else "conflict"


async def agent_continuity_reviews(tenant_id: str, agent_ref: str) -> list[dict[str, Any]]:
    """Open and reviewer-decided continuity items touching this agent's source identities."""
    from identity.identity.pending_review import PendingIdentityReviewRepository
    from identity.identity.routes import get_identity_resolver

    repo = getattr(get_identity_resolver(), "_repo", None)
    if repo is None:
        return []
    prefix = f"tenant:{tenant_id}:agent:deployment:"
    sources = await repo.list_source_identities_by_identifier(tenant_id, "agent_id", agent_ref, limit=100)
    deployments = {
        str(row["id"]): row["source_namespace"][len(prefix):]
        for row in sources if row.get("tenant_id") == tenant_id and row.get("source_kind") == "agent"
        and row.get("agent_id") == agent_ref and row.get("source_system_id") == "aether-agent-telemetry"
        and str(row.get("source_namespace")).startswith(prefix)
    }
    items = await PendingIdentityReviewRepository().list_agent_continuity(tenant_id)
    reviews = []
    bindings = {}
    for item in items:
        ids = {item.get("identify_source_identity_id"), *(item.get("candidate_source_identity_ids") or [])}
        if not ids.intersection(deployments):
            continue
        view = {k: item.get(k) for k in ("id", "status", "reason_codes", "candidate_source_identity_ids",
                                         "identify_source_identity_id", "created_at", "seen_count", "decision")}
        view["deployment_ids"] = sorted({deployments[i] for i in ids if deployments.get(i)})
        view["scope_complete"] = len(view["deployment_ids"]) == len(ids)
        if view["status"] in {"confirmed", "rejected"}:
            view["binding_resolution"] = "incomplete"
            if view["scope_complete"]:
                for source_id in ids:
                    if source_id not in bindings:
                        bindings[source_id] = await _review_binding(tenant_id, deployments[source_id], agent_ref)
                source = item["identify_source_identity_id"]
                view["binding_resolution"] = _binding_resolution(
                    view["status"], bindings[source], [bindings[i] for i in ids if i != source])
        reviews.append(view)
    return reviews


def compose_behavior_read_model(inputs: BehaviorInputs, agent_ref: str, *,
                                queued_reviews: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    from intelligence.agent_behavior.read_models import agent360_behavior

    return agent360_behavior(inputs.facts, agent_ref, truncated=inputs.truncated, grants=inputs.grants,
                             handoffs=inputs.handoffs, queued_reviews=queued_reviews)


async def build_agent_behavior_read_model(tenant_id: str, agent_ref: str, *,
                                          include_reviews: bool = True,
                                          include_handoffs: bool = True,
                                          deployments: Optional[set[str]] = None,
                                          canonical_agent_id: Optional[str] = None) -> dict[str, Any]:
    """The Agent360 behavior read model for one tenant-scoped, source-reported agent ref.

    ``deployments`` and ``canonical_agent_id`` come from a verified binding of
    ``agent_ref``: which facts are the Agent's, and whose grants also apply."""
    inputs = await load_behavior_inputs(tenant_id, agent_ref, include_handoffs=include_handoffs,
                                        deployments=deployments, canonical_agent_id=canonical_agent_id)
    reviews = await agent_continuity_reviews(tenant_id, agent_ref) if include_reviews else None
    return compose_behavior_read_model(inputs, agent_ref, queued_reviews=reviews)


PRINCIPAL_AGENTS_CAP = 25       # agents whose activity is read
PRINCIPAL_AGENTS_LISTED = 100   # agents returned
GRANT_READ_PAGE = 100
PERSON_WORK_PAGES = 20          # of 1,000 facts, for one person across all their agents
_REFS_AT_ONCE = 500


class _PagesSpent(Exception):
    """The person's work is longer than what one answer reads."""


def _reached(facts: list[Any], agent_ref: str) -> list[Any]:
    """The facts of one agent, and of the agents that its runs started or handed work to."""
    agents, runs, grew = {agent_ref}, set(), True
    while grew:
        own = [f for f in facts if f.agent_ref in agents or f.parent_run_id in runs]
        reached = agents | {name for f in own for name in (f.agent_ref, f.child_agent_ref, f.delegated_to_ref) if name}
        started = {f.run_id for f in own if f.run_id}
        grew = not (reached <= agents and started <= runs)
        agents, runs = reached, runs | started
    return [f for f in facts if f.agent_ref in agents or f.parent_run_id in runs or f.agent_ref is None]


async def load_person_work(tenant_id: str, entity_id: str, delegation_ids: list[str]) -> tuple[list[Any], bool]:
    """The facts of the runs in which agents worked for one person, and whether all of them were read.

    It starts from the facts that name the person or one of their grants, and goes on to the whole of those runs,
    to the runs that these started and to the tasks that they handed over. What an agent does for others is not read,
    however much of it there is."""
    from dependencies.providers import get_cache
    from intelligence.agent_behavior.facts import normalize_rows
    from intelligence.agent_behavior.taxonomy import DELEGATION_EVENTS
    from repositories.repos import AnalyticsRepository

    analytics, left = AnalyticsRepository(get_cache()), PERSON_WORK_PAGES
    found: dict[str, Any] = {}

    async def read(column: str, values: list[str], **more: Any) -> list[Any]:
        nonlocal left
        new = []
        for begin in range(0, len(values), _REFS_AT_ONCE):
            cursor, unread = None, True
            while unread:
                if left == 0:
                    raise _PagesSpent
                left -= 1
                rows, cursor, unread = await analytics.query_silver_page(
                    SILVER_TABLE, {"tenant_id": tenant_id, column: values[begin:begin + _REFS_AT_ONCE], **more},
                    limit=WINDOW_FACT_PAGE_LIMIT, cursor=cursor)
                new += [f for f in normalize_rows(rows, tenant_id) if f.event_id not in found]
                found.update({f.event_id: f for f in new})
        return new

    try:
        new = await read("principal_id", [entity_id]) + await read("delegation_id", sorted(delegation_ids))
        runs: set[str] = set()
        handed: set[tuple[str, str]] = set()
        while new:
            more_runs = sorted({f.run_id for f in new if f.run_id} - runs)
            tasks = {(to, f.task_ref) for f in new if f.event_type in DELEGATION_EVENTS and f.task_ref
                     and (to := f.delegated_to_ref or f.child_agent_ref)} - handed
            runs.update(more_runs)
            handed |= tasks
            new = await read("run_id", more_runs) + await read("parent_run_id", more_runs)
            for to in sorted({to for to, _ in tasks}):
                new += await read("task_ref", sorted(ref for name, ref in tasks if name == to), agent_id=to)
    except _PagesSpent:
        return list(found.values()), False
    return list(found.values()), True


async def read_agent_behavior(tenant_id: str, agent_id: str, *, include_handoffs: bool = True) -> dict[str, Any]:
    """The behavior read model for a runtime reference or a canonical Agent id.

    What ``GET /v1/agent/agents/{agent_ref}/behavior`` and Noesis both return. A
    binding that is ambiguous or unreadable is stated in ``source_status`` with
    no sections; behavior is never guessed or merged across references."""
    runtime_ref, basis, deployments = await resolve_runtime_ref(tenant_id, agent_id)
    if runtime_ref is None:
        return {"agent_ref": agent_id, "source_status": basis, "sections": None}
    model = await build_agent_behavior_read_model(tenant_id, runtime_ref, include_handoffs=include_handoffs,
                                                  deployments=deployments,
                                                  canonical_agent_id=agent_id if deployments else None)
    return {**model, "requested_agent_ref": agent_id, "agent_ref_basis": basis}


async def _roster_sources(tenant_id: str, grantee: str) -> Optional[list[tuple[str, Optional[str]]]]:
    """``[(runtime ref, deployment)]`` a grantee reports under; ``None`` if unreadable.

    A canonical Agent is read only through its admin-made bindings, each limited
    to the exact deployment it names. An unbound grantee is itself the
    source-reported reference."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    try:
        rows = await AgentDeploymentIdentityBindingRepository().find_many(
            filters={"tenant_id": tenant_id, "canonical_agent_entity_id": grantee, "status": "active"},
            limit=PRINCIPAL_AGENTS_CAP,
        )
    except Exception as exc:  # noqa: BLE001 - unreadable is unknown, never "unbound"
        logger.warning("agent identity bindings unavailable: %s", type(exc).__name__)
        return None
    bound = sorted({(str(r["source_agent_ref"]), str(r["source_deployment_id"])) for r in rows or []
                    if r.get("tenant_id") == tenant_id and r.get("binding_authority") == "tenant_admin_explicit"
                    and r.get("source_agent_ref") and r.get("source_deployment_id")})
    return list(bound) or [(grantee, None)]


async def build_principal_agents(tenant_id: str, entity_id: str, *, grants_repo: Any = None) -> dict[str, Any]:
    """Agents acting for one person, by recorded grant or declared beneficiary.

    Shared by ``GET /v1/agent/agents/principals/{entity_id}/agents`` and the
    Profile 360 ``agent_delegations`` section. A reconciliation view, never an
    identity merge: the person and each agent stay separate subjects, agent
    refs stay source-reported, and capped fact reads are flagged. Being on the
    roster claims no work: counts cover only work under this person's grants.
    """
    from intelligence.agent_behavior.read_models import profile360_agents

    if grants_repo is None:
        from repositories.repos import DelegationRepository

        grants_repo = DelegationRepository()
    # Ended grants do not list an agent, but they still explain work done under them.
    filters = {"tenant_id": tenant_id, "grantor_entity_id": entity_id}
    batch = recorded = await grants_repo.find_many(filters=filters, limit=GRANT_READ_PAGE)
    while len(batch) == GRANT_READ_PAGE:
        batch = await grants_repo.find_many(filters=filters, limit=GRANT_READ_PAGE, offset=len(recorded))
        recorded = recorded + batch
    history = [g for g in recorded if g.get("tenant_id") == tenant_id]
    grants = [g for g in history if not g.get("revoked_at")]
    facts: list[Any] = []
    seen: set[tuple[Any, ...]] = set()
    runtime_refs: dict[str, list[str]] = {}
    refs = sorted({g["grantee_entity_id"] for g in grants if g.get("grantee_entity_id")})
    truncated, own_work = len(refs) > PRINCIPAL_AGENTS_CAP, None
    for ref in refs[:PRINCIPAL_AGENTS_CAP]:
        sources = await _roster_sources(tenant_id, ref)
        if sources is None:
            truncated = True
            continue
        runtime_refs[ref] = sorted({source for source, _ in sources})
        for source_ref, deployment_id in sources:
            agent_facts, was_truncated = await load_behavior_facts(tenant_id, source_ref)
            if was_truncated:
                # The newest facts of a busy agent can all be somebody else's, so this person's are read by themselves.
                if own_work is None:
                    own_work = await load_person_work(tenant_id, entity_id, [str(g["delegation_id"]) for g in history if g.get("delegation_id")])
                agent_facts, was_truncated = [*agent_facts, *_reached(own_work[0], source_ref)], not own_work[1]
            # Each load includes spawned descendants' activity and the tenant's spawn
            # edges, so a child granted alongside its parent would repeat; keep one.
            for fact in agent_facts:
                if fact.agent_ref == source_ref and deployment_id and fact.deployment_id != deployment_id:
                    continue
                if fact.agent_ref == source_ref and source_ref != ref:
                    fact = replace(fact, agent_ref=ref)
                key = (fact.event_id, fact.event_type, fact.agent_ref, fact.child_agent_ref)
                if key not in seen:
                    seen.add(key)
                    facts.append(fact)
            truncated = truncated or was_truncated
    data = profile360_agents(entity_id, facts, history)
    for agent in data["agents"]:
        agent["runtime_refs"] = runtime_refs.get(agent["agent_ref"], [])
        # An agent whose activity was not read did an unknown amount of work, not none.
        agent["activity_loaded"] = agent["agent_ref"] in runtime_refs or agent["agent_ref"] not in refs
        if not agent["activity_loaded"]:
            agent["decisions"] = agent["usual_disposition"] = None
    data["agents_total"] = len(data["agents"])
    if data["agents_total"] > PRINCIPAL_AGENTS_LISTED:
        truncated = True
        # Agents whose activity was read by grant stay; the rest fill up in name order.
        kept = sorted(data["agents"], key=lambda a: (a["agent_ref"] not in runtime_refs, a["agent_ref"]))
        data["agents"] = sorted(kept[:PRINCIPAL_AGENTS_LISTED], key=lambda a: a["agent_ref"])
    data["source_truncated"] = truncated
    data["agents_capped_at"] = PRINCIPAL_AGENTS_LISTED
    data["activity_capped_at"] = PRINCIPAL_AGENTS_CAP
    return data
