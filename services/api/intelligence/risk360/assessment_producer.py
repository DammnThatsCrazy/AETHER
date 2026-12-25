"""Risk360 assessment producer: a subject's signals become a persisted assessment.

Risk360, Profile360, Agent360, Account360, Communications360 and Signals360
render risk only from a persisted exact-subject ``RiskAssessment``. Before this
producer, tenant subjects had signal adapters (behavioral scan, device risk,
geo, trust, fraud, agent behavior) but nothing that turned a subject's signals
into an assessment, except the agent behavior job and the fraud projection.

:func:`assess_subject_signals` is the one write path for everything else: it
merges the subject's persisted ``RiskSignal`` rows with newly produced ones
(deduplicated on the content-derived ``signal_id``), runs the deterministic
:func:`~intelligence.risk360.pipeline.compute_assessment`, and persists the run,
the assessment and the new signals through
:func:`~intelligence.risk360.pipeline.persist_assessment`. Nothing is
fabricated: a subject with no signals gets no assessment, and uncalibrated
signals keep ``score=None`` (the pipeline never promotes them to scores).
"""

from __future__ import annotations

from datetime import datetime, timezone
from shared.temporal.instant import assume_utc
from typing import Any, Mapping, Optional, Sequence

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.risk360.assessment_producer")

#: Persisted signals read per subject when re-assessing. A subject with more is
#: assessed on the newest page and the read is reported truncated.
MAX_SUBJECT_SIGNALS = 200


async def assess_subject_signals(
    *,
    tenant_id: str,
    subject_kind: str,
    subject_id: str,
    new_signals: Sequence[Any] = (),
    observed_at: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """Assess one subject from its persisted plus new signals; persist the result.

    Returns a small summary (assessment id, signal count, whether the persisted
    read was truncated) or ``None`` when the subject has no signals at all.
    """
    from intelligence.risk360.contracts import RiskSignal
    from intelligence.risk360.pipeline import compute_assessment, persist_assessment
    from intelligence.risk360.store import RiskSignalRepository

    if not tenant_id or not subject_kind or not subject_id:
        return None
    fresh: list[RiskSignal] = []
    for signal in new_signals:
        candidate = signal if isinstance(signal, RiskSignal) else RiskSignal.model_validate(signal)
        if (candidate.tenant_id, candidate.subject_kind, candidate.subject_id) != (
            tenant_id, subject_kind, subject_id,
        ):
            raise ValueError("a new signal names a different tenant or subject")
        fresh.append(candidate)

    rows = await RiskSignalRepository().list_by_subject(
        tenant_id, subject_kind, subject_id, limit=MAX_SUBJECT_SIGNALS + 1,
    )
    truncated = len(rows) > MAX_SUBJECT_SIGNALS
    merged: dict[str, RiskSignal] = {}
    for row in rows[:MAX_SUBJECT_SIGNALS]:
        try:
            stored = RiskSignal.model_validate({k: v for k, v in row.items() if not k.startswith("_")})
        except Exception:  # noqa: BLE001 - an unreadable stored row is skipped, never guessed
            metrics.increment("risk_assessment_producer_signal_unreadable")
            continue
        if (stored.tenant_id, stored.subject_kind, stored.subject_id) == (tenant_id, subject_kind, subject_id):
            merged[stored.signal_id] = stored
    for signal in fresh:
        merged[signal.signal_id] = signal
    if not merged:
        return None

    signals = sorted(merged.values(), key=lambda s: s.signal_id)
    result = compute_assessment(
        tenant_id=tenant_id, subject_kind=subject_kind, subject_id=subject_id,
        signals=signals, observed_at=observed_at or datetime.now(timezone.utc),
    )
    await persist_assessment(result, tenant_id=tenant_id, signals=fresh)
    metrics.increment("risk_assessment_producer_persisted", labels={"subject_kind": subject_kind})
    return {
        "assessment_id": result.assessment.assessment_id,
        "subject": {"kind": subject_kind, "id": subject_id},
        "signal_count": len(signals),
        "persisted_signal_read_truncated": truncated,
    }


async def assess_behavioral_scan(
    *, tenant_id: str, entity_id: str, scan: Any,
) -> Optional[dict[str, Any]]:
    """Feed one behavioral scan into the entity's Risk360 assessment.

    Each computed behavioral family becomes a derived, uncalibrated RiskSignal
    (``signal_from_behavioral_scan``); the entity is then re-assessed. Failures
    are logged and never fail the scan itself.
    """
    from intelligence.risk360.signals import signal_from_behavioral_scan

    try:
        signals = signal_from_behavioral_scan(
            scan, subject_kind="entity", subject_id=entity_id, tenant_id=tenant_id,
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="entity", subject_id=entity_id, new_signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails the scan
        metrics.increment("risk_assessment_producer_failed", labels={"source": "behavioral_scan"})
        logger.warning("behavioral scan risk assessment failed: %s", type(exc).__name__)
        return None


async def assess_agent_behavior(*, tenant_id: str, agent_ref: str) -> bool:
    """Run the agent behavior pass for one agent whose facts just landed.

    The supervised behavior job (``intelligence.agent_behavior.scheduler``)
    assesses deployment agents every few hours; this runs the same per-agent
    pass (snapshot, drift, behavior-model RiskSignals, persisted assessment)
    as soon as that agent's own execution facts persist, so its Risk360 state
    is current. Gated by the same ``AETHER_AGENT_BEHAVIOR_JOBS_ENABLED`` flag;
    an agent with no facts gets no assessment. Failures are logged and never
    fail projection.
    """
    from config.settings import settings

    if not tenant_id or not agent_ref:
        return False
    if not bool(getattr(settings.external_agent_telemetry, "behavior_jobs_enabled", False)):
        return False
    try:
        from intelligence.agent_behavior.scheduler import PassReport, last_complete_day, run_agent

        window = last_complete_day()
        report = PassReport(window=window)
        await run_agent(tenant_id, agent_ref, window, report)
        return report.assessments_persisted > 0
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails projection
        metrics.increment("risk_assessment_producer_failed", labels={"source": "agent_behavior"})
        logger.warning("agent behavior assessment failed: %s", type(exc).__name__)
        return False


async def assess_execution_delegation_denial(
    *, tenant_id: str, execution: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess a run-linked execution, and its agent, when delegation denied its request.

    Reads the decision the writer recorded (``policy_log.delegation_check``)
    and the requested action/resource (``input_snapshot``); an allowed or
    missing decision produces nothing. Failures are logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_delegation_denial

    try:
        policy_log = execution.get("policy_log") or {}
        snapshot = execution.get("input_snapshot") or {}
        decision = policy_log.get("delegation_check") if isinstance(policy_log, dict) else None
        if policy_log.get("delegation_check_tenant_id") != tenant_id or not isinstance(snapshot, dict):
            return None
        execution_id = str(execution.get("execution_id") or "")
        agent_id = str(execution.get("agent_id") or "")
        request = {
            "execution_id": execution_id, "agent_id": agent_id, "tenant_id": tenant_id,
            "action": str(snapshot.get("action") or ""), "resource": str(snapshot.get("resource") or ""),
        }
        signals = signal_from_delegation_denial(decision or {}, **request)
        if not signals:
            return None
        summary = await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="execution", subject_id=execution_id, new_signals=signals,
        )
        # The canonical Agent made the request, so its own assessment records it too.
        await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent", subject_id=agent_id,
            new_signals=signal_from_delegation_denial(decision or {}, subject_kind="agent", **request),
        )
        return summary
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails execution recording
        metrics.increment("risk_assessment_producer_failed", labels={"source": "delegation_denial"})
        logger.warning("delegation denial assessment failed: %s", type(exc).__name__)
        return None


async def assess_reported_agent_risk(
    *,
    tenant_id: str,
    record: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess the exact agent a tenant-reported agent risk signal names.

    The persisted ``obs_agent_risk_signals`` row becomes one observed,
    unscored ``agentic`` RiskSignal on ``agent:<agent_id>``. Failures are
    logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_reported_agent_risk

    try:
        signals = signal_from_reported_agent_risk(record, tenant_id=tenant_id)
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent", subject_id=signals[0].subject_id,
            new_signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 - risk production never fails ingestion
        metrics.increment("risk_assessment_producer_failed", labels={"source": "reported_agent_risk"})
        logger.warning("reported agent risk assessment failed: %s", type(exc).__name__)
        return None


async def assess_network_egress_risk(
    *,
    tenant_id: str,
    entity_id: str,
    payload: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess the person whose SDK event arrived from a datacenter network.

    The ingestion enricher stamps the coarse lookup on ``server_context``; a
    ready lookup with a datacenter likelihood above zero becomes one inferred
    geographic RiskSignal on ``entity:<entity_id>`` citing the exact event
    (``signal_from_geo_lookup``). Residential or unknown networks produce
    nothing. Failures are logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_geo_lookup

    try:
        context = payload.get("server_context") if isinstance(payload, Mapping) else None
        if not isinstance(context, Mapping) or context.get("enrichment_state") != "ready":
            return None
        observed = _parse_observed_at(payload.get("timestamp") or payload.get("received_at"))
        signals = signal_from_geo_lookup(
            {
                "state": "ready",
                "datacenter_likelihood": context.get("datacenter_likelihood") or 0.0,
                "asn_class": context.get("asn_class"),
                "provider_database_version": context.get("provider_database_version"),
            },
            subject_kind="entity", subject_id=entity_id, tenant_id=tenant_id,
            observed_at=observed, source_event_id=payload.get("event_id"),
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="entity", subject_id=entity_id,
            new_signals=signals, observed_at=observed,
        )
    except Exception as exc:  # noqa: BLE001 - risk production never fails ingestion
        metrics.increment("risk_assessment_producer_failed", labels={"source": "network_egress"})
        logger.warning("network egress risk assessment failed: %s", type(exc).__name__)
        return None


async def assess_agent_execution_territory(
    *,
    tenant_id: str,
    payload: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess an agent whose request arrived from outside its declared territory.

    Only a server-validated deployment marker counts (an SDK claim does not),
    and only a ready network lookup names the country. The territory is the
    deployment's ``authorized_execution_countries``, carried on the marker by
    ingestion validation from the registry record it already read: inside,
    or undeclared, nothing is recorded; outside, the agent gets an inferred
    geographic signal (``signal_from_agent_execution_territory``). Failures
    are logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_agent_execution_territory

    try:
        marker = payload.get("validated_agent_deployment") if isinstance(payload, Mapping) else None
        context = payload.get("server_context") if isinstance(payload, Mapping) else None
        if not isinstance(marker, Mapping) or not isinstance(context, Mapping):
            return None
        if context.get("enrichment_state") != "ready":
            return None
        deployment_id, agent_id = marker.get("deployment_id"), marker.get("agent_id")
        if not (isinstance(deployment_id, str) and isinstance(agent_id, str)):
            return None
        territory = marker.get("authorized_execution_countries")
        if not isinstance(territory, list) or not territory:
            return None
        agent_id = await canonical_agent_subject(tenant_id, marker)
        if agent_id is None:
            return None
        observed = _parse_observed_at(payload.get("timestamp") or payload.get("received_at"))
        signals = signal_from_agent_execution_territory(
            tenant_id=tenant_id, agent_id=agent_id, deployment_id=deployment_id,
            observed_country=context.get("country_code"), authorized_countries=territory,
            observed_at=observed, source_event_id=payload.get("event_id"),
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent", subject_id=agent_id,
            new_signals=signals, observed_at=observed,
        )
    except Exception as exc:  # noqa: BLE001 - risk production never fails ingestion
        metrics.increment("risk_assessment_producer_failed", labels={"source": "agent_execution_territory"})
        logger.warning("agent execution territory assessment failed: %s", type(exc).__name__)
        return None


async def canonical_agent_subject(tenant_id: str, marker: Mapping[str, Any]) -> Optional[str]:
    """The agent a validated deployment's risk belongs to.

    The deployment's ``agent_id`` is a source reference; an explicit, active
    tenant binding in the deployment's source namespace names its canonical
    Agent entity, and Agent360/Risk360 read risk under that id. Exactly one
    binding resolves it. With none, the source reference is the only
    identity there is and is kept. With two, or when the binding authority
    cannot be read, ``None``: attributing the risk to a guessed identity is
    worse than recording none.
    """
    agent_id = marker.get("agent_id")
    if not isinstance(agent_id, str) or not agent_id.strip():
        return None
    agent_id = agent_id.strip()
    namespace = marker.get("agent_source_namespace")
    try:
        if not isinstance(namespace, str) or not namespace.strip():
            from actions.agent.deployments import get_deployment_repository

            record = await get_deployment_repository().get_record(tenant_id, str(marker.get("deployment_id") or ""))
            namespace = (record or {}).get("agent_source_namespace")
        namespace = str(namespace or "").strip().lower()
        if not namespace:
            return agent_id
        from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

        bindings = await AgentDeploymentIdentityBindingRepository().find_for_source(tenant_id, namespace, agent_id)
    except Exception as exc:  # noqa: BLE001
        metrics.increment("risk_agent_identity_unresolved_total", labels={"reason": "binding_unavailable"})
        logger.warning("agent identity binding lookup failed: %s", type(exc).__name__)
        return None
    bindings = [b for b in bindings if b.get("tenant_id") == tenant_id and b.get("status") == "active"]
    if not bindings:
        return agent_id
    canonical = {str(b.get("canonical_agent_entity_id") or "").strip() for b in bindings}
    canonical.discard("")
    if len(canonical) != 1:
        metrics.increment("risk_agent_identity_unresolved_total", labels={"reason": "ambiguous_binding"})
        return None
    return canonical.pop()


async def assess_agent_operating_window(
    *,
    tenant_id: str,
    payload: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess an agent that acted outside its deployment's operating window.

    Only the server-validated marker counts, and the window rides on it from
    the registry record ingestion validation already read. The event's own
    time is judged. Failures are logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_agent_operating_window

    try:
        marker = payload.get("validated_agent_deployment") if isinstance(payload, Mapping) else None
        if not isinstance(marker, Mapping):
            return None
        deployment_id, agent_id = marker.get("deployment_id"), marker.get("agent_id")
        window = marker.get("authorized_operating_window")
        if not (isinstance(deployment_id, str) and isinstance(agent_id, str) and isinstance(window, Mapping)):
            return None
        agent_id = await canonical_agent_subject(tenant_id, marker)
        if agent_id is None:
            return None
        observed = _parse_observed_at(payload.get("timestamp") or payload.get("received_at"))
        signals = signal_from_agent_operating_window(
            tenant_id=tenant_id, agent_id=agent_id, deployment_id=deployment_id,
            window=dict(window), observed_at=observed, source_event_id=payload.get("event_id"),
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent", subject_id=agent_id,
            new_signals=signals, observed_at=observed,
        )
    except Exception as exc:  # noqa: BLE001 - risk production never fails ingestion
        metrics.increment("risk_assessment_producer_failed", labels={"source": "agent_operating_window"})
        logger.warning("agent operating window assessment failed: %s", type(exc).__name__)
        return None


#: Transfers read per cycle edge; more than one makes the edge ambiguous.
_MAX_ROUND_TRIP_EDGE_TRANSFERS = 2


async def assess_round_trip_flow_paths(
    *,
    tenant_id: str,
    paths: Sequence[Mapping[str, Any]],
) -> int:
    """Assess every entity on a completed flow trace's closed transfer cycles.

    A flow-trace path that ends by revisiting one of its nodes
    (``contains_cycle``) is cut to that closed cycle (a feeder prefix is not
    part of it) and read back by the transfer IDs the path keeps. A path stored
    before IDs were kept needs exactly one transfer for each pair, or it is
    skipped (ambiguous). The
    cycle's entities and the cycle path itself each get a derived
    ``transaction`` signal citing all its transfers
    (``signals_from_round_trip_transfers``) and a persisted assessment.
    Returns the number of subjects assessed; failures are logged,
    never raised.
    """
    from intelligence.risk360.signals import signals_from_round_trip_transfers
    from repositories.repos import TransferRepository
    from value.flow_trace.path_evidence import transfers_on

    assessed = 0
    transfers_repo = TransferRepository()
    for path in paths:
        try:
            nodes = path.get("path_nodes") if isinstance(path, Mapping) else None
            path_id = path.get("id") if isinstance(path, Mapping) else None
            if (
                not path.get("contains_cycle")
                or path.get("tenant_id") != tenant_id
                or not isinstance(path_id, str)
                or not isinstance(nodes, list)
            ):
                continue
            steps = _closed_cycle(path)
            if steps is None:
                continue
            cycle = [steps[0][0], *(dst for _, dst, _ in steps)]
            transfers, not_exact = await transfers_on(
                tenant_id, steps, repo=transfers_repo, limit=_MAX_ROUND_TRIP_EDGE_TRANSFERS)
            if not_exact:
                metrics.increment("risk_assessment_producer_skipped", labels={"source": "round_trip_edge_not_exact"})
                continue
            signals = signals_from_round_trip_transfers(
                cycle, transfers, tenant_id=tenant_id, path_id=path_id,
            )
            for signal in signals:
                if await assess_subject_signals(
                    tenant_id=tenant_id, subject_kind=signal.subject_kind,
                    subject_id=signal.subject_id, new_signals=[signal],
                ):
                    assessed += 1
        except Exception as exc:  # noqa: BLE001 - risk production never fails a trace
            metrics.increment("risk_assessment_producer_failed", labels={"source": "round_trip_transfers"})
            logger.warning("round trip transfer assessment failed: %s", type(exc).__name__)
    return assessed


def _closed_cycle(path: Mapping[str, Any]) -> Optional[list[tuple[str, str, Optional[str]]]]:
    """The steps of the cycle a path closes. A path into its anchor closes it at its start, any other at its end."""
    from value.flow_trace.path_evidence import edges_of

    nodes, steps = path["path_nodes"], edges_of(path)
    cycle = _closed_cycle_suffix(nodes)
    if cycle is not None:
        return steps[len(steps) - (len(cycle) - 1):]
    cycle = _closed_cycle_suffix(nodes[::-1])
    return steps[:len(cycle) - 1] if cycle is not None else None


def _closed_cycle_suffix(nodes: list[Any]) -> Optional[list[Any]]:
    """The closed cycle a cyclic trace path ends in, without its feeder prefix.

    A trace keeps the whole anchor-to-cycle path, so X→A→B→A is
    ``[X, A, B, A]``; the cycle is ``[A, B, A]``. Returns None when the path
    does not end by revisiting an earlier node or the cycle has fewer than two
    distinct entities.
    """
    if len(nodes) < 3:
        return None
    last = nodes[-1]
    for index, node in enumerate(nodes[:-1]):
        if node == last:
            cycle = list(nodes[index:])
            return cycle if len(cycle) >= 3 else None
    return None


def _parse_observed_at(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else assume_utc(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else assume_utc(parsed)
    return None


async def assess_reported_chargeback(
    *,
    tenant_id: str,
    adjustment: dict[str, Any],
    user_id: Optional[str] = None,
    entity_id: Optional[str] = None,
    reporter_user_id: Optional[str] = None,
    purchase_amount: Any = None,
) -> Optional[dict[str, Any]]:
    """Assess the buyer of a purchase the tenant reported a chargeback on.

    The buyer is the matched purchase's owner: its canonical ``entity_id``
    (provider-confirmed purchase) or the single canonical entity owning its
    SDK ``user_id``. When the report names a user, that user must resolve to
    the same entity, or no one is assessed. Failures are logged, never raised.
    """
    from identity.identity.profile_identity import canonical_entity_for_sdk_user
    from intelligence.risk360.signals import signal_from_reported_chargeback

    try:
        if bool(user_id) == bool(entity_id):
            return None
        buyer = entity_id or await canonical_entity_for_sdk_user(tenant_id, user_id)
        if not buyer:
            metrics.increment("risk_assessment_producer_skipped", labels={"source": "chargeback_no_entity"})
            return None
        if reporter_user_id and await canonical_entity_for_sdk_user(tenant_id, reporter_user_id) != buyer:
            metrics.increment("risk_assessment_producer_skipped", labels={"source": "chargeback_reporter_mismatch"})
            return None
        signals = signal_from_reported_chargeback(
            adjustment, tenant_id=tenant_id, subject_id=buyer, purchase_amount=purchase_amount,
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="entity", subject_id=buyer, new_signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails Silver
        metrics.increment("risk_assessment_producer_failed", labels={"source": "reported_chargeback"})
        logger.warning("chargeback assessment failed: %s", type(exc).__name__)
        return None

#: Most catalog products one disputed purchase may name before the rest are skipped.
MAX_DISPUTED_PRODUCTS = 20


async def assess_disputed_products(
    *,
    tenant_id: str,
    adjustment: Mapping[str, Any],
    product_ids: Sequence[Any],
    catalog: Any = None,
) -> int:
    """Assess each persisted catalog product a disputed purchase named.

    ``product_ids`` are the ids the canonical purchase recorded. Only ids that
    resolve to the tenant's persisted catalog product (same id) are assessed,
    each with one observed, unscored ``payment`` signal citing the chargeback
    row and the purchase. At most ``MAX_DISPUTED_PRODUCTS`` distinct ids are
    read. Returns how many products were assessed; never raises.
    """
    from intelligence.risk360.signals import signal_from_disputed_product_order

    assessed = 0
    try:
        if catalog is None:
            from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

            catalog = CommerceProductOfferCatalogRepository()
        if isinstance(product_ids, str):
            # A durable row stores the purchase's product ids as JSON text.
            import json

            product_ids = json.loads(product_ids)
            if not isinstance(product_ids, list):
                return 0
        seen: list[str] = []
        for raw in product_ids or ():
            pid = str(raw).strip() if isinstance(raw, (str, int)) and not isinstance(raw, bool) else ""
            if pid and pid not in seen:
                seen.append(pid)
        if len(seen) > MAX_DISPUTED_PRODUCTS:
            metrics.increment("disputed_product_assessment_truncated")
        for pid in seen[:MAX_DISPUTED_PRODUCTS]:
            product = await catalog.get_product(tenant_id, pid)
            if product is None or getattr(product, "product_id", None) != pid or getattr(
                product, "tenant_id", tenant_id
            ) != tenant_id:
                metrics.increment("disputed_product_assessment_skipped", labels={"reason": "not_in_catalog"})
                continue
            signals = signal_from_disputed_product_order(adjustment, tenant_id=tenant_id, product_id=pid)
            if signals and await assess_subject_signals(
                tenant_id=tenant_id, subject_kind="product", subject_id=pid, new_signals=signals,
            ):
                assessed += 1
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails the adjustment
        metrics.increment("risk_assessment_producer_failed", labels={"source": "disputed_product"})
        logger.warning("disputed product assessment failed: %s", type(exc).__name__)
    return assessed


#: Server-stamped device integrity verdicts that are risk evidence for the event.
_RISKY_INTEGRITY_VERDICTS = frozenset({"failed", "virtual", "invalid_token"})


async def assess_event_device_integrity(*, tenant_id: str, payloads: Sequence[Any]) -> int:
    """Assess each accepted SDK event whose device integrity check did not pass.

    Ingestion verifies ``context.device.integrity`` and stamps only the server
    verdict on ``server_context.device_integrity``. A ``failed`` or ``virtual``
    attestation, or a missing/forged token (``invalid_token``), is exact,
    server-evidenced risk on that one event: it becomes a derived, uncalibrated
    device-risk RiskSignal on subject ``event:<event_id>`` (through
    ``signal_from_device_risk``) and the event is assessed. Events with no
    integrity block or a passing verdict produce nothing. Never fails ingestion.
    """
    from intelligence.risk360.signals import signal_from_device_risk

    assessed = 0
    for payload in payloads or ():
        try:
            if not isinstance(payload, dict):
                continue
            verdict = ((payload.get("server_context") or {}).get("device_integrity") or {}).get("verdict")
            event_id = payload.get("event_id")
            if verdict not in _RISKY_INTEGRITY_VERDICTS or not isinstance(event_id, str) or not event_id:
                continue
            signals = signal_from_device_risk(
                {"risk_state": "suspect", "risk_signals": [f"device_integrity_{verdict}"],
                 "device_id": payload.get("anonymous_id") or event_id},
                subject_kind="event", subject_id=event_id, tenant_id=tenant_id,
            )
            if signals and await assess_subject_signals(
                tenant_id=tenant_id, subject_kind="event", subject_id=event_id, new_signals=signals,
            ):
                assessed += 1
        except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails ingestion
            metrics.increment("risk_assessment_producer_failed", labels={"source": "device_integrity"})
            logger.warning("device integrity assessment failed: %s", type(exc).__name__)
    return assessed


async def assess_recipients_for_persisted_comms_facts(facts: Sequence[Any]) -> int:
    """Assess each bound recipient a persisted hard bounce names.

    Takes only the canonical stored ``silver_comms_facts`` rows the Silver
    writer read back (``SilverFactWriter.persisted_comms_facts``), so a
    replayed bounce cites the fact already stored, never a fresh projector
    ``fact_id``, and a failed Silver write is never assessed; see
    ``signal_from_recipient_hard_bounce``. Never raises.
    """
    from intelligence.risk360.signals import signal_from_recipient_hard_bounce

    assessed = 0
    for row in facts or ():
        if not isinstance(row, dict) or not row.get("tenant_id"):
            continue
        try:
            tenant_id = str(row["tenant_id"])
            signals = signal_from_recipient_hard_bounce(row, tenant_id=tenant_id)
            if signals and await assess_subject_signals(
                tenant_id=tenant_id, subject_kind="entity",
                subject_id=signals[0].subject_id, new_signals=signals,
            ):
                assessed += 1
        except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails Silver
            metrics.increment("risk_assessment_producer_failed", labels={"source": "hard_bounce"})
            logger.warning("hard bounce assessment failed: %s", type(exc).__name__)
    return assessed


async def assess_agents_for_silver_results(results: Sequence[Any]) -> int:
    """Assess each agent named by freshly persisted agent execution facts."""
    agents: set[tuple[str, str]] = set()
    for result in results or ():
        if getattr(result, "table", None) != "silver_agent_execution_facts":
            continue
        for row in getattr(result, "rows", None) or ():
            if isinstance(row, dict) and row.get("tenant_id") and row.get("agent_id"):
                agents.add((str(row["tenant_id"]), str(row["agent_id"])))
    assessed = 0
    for tenant_id, agent_ref in sorted(agents):
        if await assess_agent_behavior(tenant_id=tenant_id, agent_ref=agent_ref):
            assessed += 1
    return assessed


__all__ = ["MAX_SUBJECT_SIGNALS", "assess_agent_behavior", "assess_agents_for_silver_results",
           "assess_agent_execution_territory",
    "assess_agent_operating_window", "assess_event_device_integrity", "assess_network_egress_risk",
           "assess_recipients_for_persisted_comms_facts",
           "assess_behavioral_scan", "assess_execution_delegation_denial",
           "assess_subject_signals"]


#: Transfers read per (agent, delegation) when checking delegated fan-out. A
#: larger set is not assessed from a partial page.
MAX_DELEGATED_FANOUT_TRANSFERS = 200


async def assess_delegated_transfer_fanout(
    *, tenant_id: str, transfer: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Assess the agent a delegated transfer is attributed to, on fan-out.

    Runs when a transfer names both ``attributed_agent_id`` and
    ``delegation_id``. The delegation must be this tenant's recorded grant to
    that agent; the agent's transfers under it are read (bounded, never from a
    truncated page) and ``signal_from_delegated_transfer_fanout`` decides
    whether they reach the fan-out threshold. Failures are logged, never raised.
    """
    from intelligence.risk360.signals import signal_from_delegated_transfer_fanout
    from repositories.repos import DelegationRepository, TransferRepository

    try:
        agent_id = transfer.get("attributed_agent_id")
        delegation_id = transfer.get("delegation_id")
        if (
            transfer.get("tenant_id") != tenant_id
            or not isinstance(agent_id, str) or not agent_id.strip()
            or not isinstance(delegation_id, str) or not delegation_id.strip()
        ):
            return None
        delegation = await DelegationRepository().find_by_id(delegation_id)
        if not isinstance(delegation, Mapping) or delegation.get("tenant_id") != tenant_id:
            return None
        rows = await TransferRepository().find_many(
            filters={"tenant_id": tenant_id, "attributed_agent_id": agent_id,
                     "delegation_id": delegation_id},
            limit=MAX_DELEGATED_FANOUT_TRANSFERS + 1,
        )
        if not isinstance(rows, list) or len(rows) > MAX_DELEGATED_FANOUT_TRANSFERS:
            metrics.increment("risk_assessment_producer_skipped",
                              labels={"source": "delegated_fanout_read_truncated"})
            return None
        signals = signal_from_delegated_transfer_fanout(
            delegation, rows, tenant_id=tenant_id, agent_id=agent_id,
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent", subject_id=agent_id, new_signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails transfer recording
        metrics.increment("risk_assessment_producer_failed", labels={"source": "delegated_fanout"})
        logger.warning("delegated fan-out assessment failed: %s", type(exc).__name__)
        return None
