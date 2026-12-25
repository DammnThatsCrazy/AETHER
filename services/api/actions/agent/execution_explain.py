"""``executions explain``: one action's runtime story, field by field (Workstream E).

The reader answers "what ran, where, on which model, for whom, at what cost"
for one action. It joins existing sources only:

- the server execution record (``agent_executions``),
- server model-call facts (``ai_execution_facts``, joined by ``action_id``),
- client reports of model calls (``ai_client_observations``),
- the installations those name (``installation_repo``),
- the agent's configuration and the delegation the execution ran under.

Every value carries a grade. ``observed`` means a server fact recorded it;
``declared`` means a client report or a configured reference claims it;
``unavailable`` means nothing recorded it or the source could not be read.
A client report never upgrades a server field and is never promoted to a
server fact. Nothing is guessed: an on-device model the OS does not disclose
stays ``unavailable``.

Attempts are ordered by the ``retry_of_invocation_id`` chain. A retry that
names a parent the reader cannot see is listed, and the missing parent is a
gap. Cost is totalled only when every attempt has an observed cost in one
currency, and nothing suggests an attempt is missing from the list; otherwise
``cost_total`` is ``null`` and ``total_state`` says why. A client report of a
call the server also recorded stays beside it in ``client_reported``.

``model_record`` says what the observed-model history knew about the model name on
the day of the call. It never fills ``model_version`` or any other field.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional, Protocol

from shared.temporal.clock import SystemClock
from shared.temporal.instant import coerce_utc_lenient

logger = logging.getLogger("aether.actions.execution_explain")

OBSERVED = "observed"
DECLARED = "declared"
UNAVAILABLE = "unavailable"

# Per-attempt fields copied from a server fact or a client report.
_ATTEMPT_FIELDS = (
    "requested_model",
    "provider",
    "model",
    "model_version",
    "compute_site",
    "routing_reason",
    "wire_protocol",
    "endpoint",
    "provider_response_id",
    "finish_reason",
    "artifact_digest",
    "artifact_format",
    "quantization",
    "adapter_digests",
    "artifact_loaded_at",
    "status",
)
_CLIENT_REPORTED_FIELDS = (
    *_ATTEMPT_FIELDS,
    "retry_of_invocation_id",
    "installation_id",
    "estimated_cost",
    "currency",
    "observed_at",
)

MAX_ATTEMPTS = 200

# Gaps that mean a model call may be missing from ``attempts``, so the costs
# that are listed cannot be called the action's total.
_INCOMPLETE_ATTEMPTS = frozenset(
    {"attempt_missing", "retry_cycle", "attempts_truncated", "attempts_without_run"}
)


class ExplainNotFound(LookupError):
    """No server record of this action exists for this tenant (and run)."""


class ExplainUnavailable(RuntimeError):
    """The sources that would prove or disprove the action could not be read."""


class ExplainSources(Protocol):
    async def execution(self, tenant_id: str, action_id: str) -> Optional[dict]: ...

    async def model_calls(self, tenant_id: str, action_id: str) -> list[dict]: ...

    async def client_reports(self, tenant_id: str, action_id: str) -> list[dict]: ...

    async def installation(self, tenant_id: str, installation_id: str) -> Optional[dict]: ...

    async def agent_config(self, tenant_id: str, agent_id: str) -> Optional[dict]: ...

    async def delegation(self, tenant_id: str, delegation_id: str) -> Optional[dict]: ...

    async def model_record(self, tenant_id: str, provider: str, model: str, at: datetime) -> dict: ...

    async def model_file(self, tenant_id: str, digest: str, at: datetime) -> dict: ...


class RepositoryExplainSources:
    """Production sources: existing repositories and Silver stores, read-only."""

    async def execution(self, tenant_id: str, action_id: str) -> Optional[dict]:
        from repositories.repos import AgentExecutionRepository

        row = await AgentExecutionRepository().find_by_id(action_id)
        if not row or row.get("tenant_id") != tenant_id or row.get("execution_id") != action_id:
            return None
        return row

    async def model_calls(self, tenant_id: str, action_id: str) -> list[dict]:
        from config.settings import settings
        from value.economic.ai_aggregation import list_facts

        if not settings.ai_economics.execution_facts_enabled:
            raise RuntimeError("ai_execution_facts_disabled")
        # Not capped here: the reader caps after it has picked the run, so other
        # runs of the action cannot crowd this run's attempts out.
        rows = await list_facts(tenant_id, action_id=action_id)
        return [r for r in rows if r.get("tenant_id") == tenant_id and r.get("action_id") == action_id]

    async def client_reports(self, tenant_id: str, action_id: str) -> list[dict]:
        from ingestion.silver.projectors.ai_client_observation_projector import (
            client_observations_for_action,
        )

        return await client_observations_for_action(tenant_id, action_id)

    async def installation(self, tenant_id: str, installation_id: str) -> Optional[dict]:
        from repositories.installation_repo import get_installation_repository

        row = await get_installation_repository().get(f"t:{tenant_id}", installation_id)
        if not row or row.get("tenant_scope") != f"t:{tenant_id}":
            return None
        return row

    async def agent_config(self, tenant_id: str, agent_id: str) -> Optional[dict]:
        from repositories.repos import AgentConfigRepository

        row = await AgentConfigRepository().find_by_id(agent_id)
        if not row or row.get("tenant_id") != tenant_id or row.get("agent_id") != agent_id:
            return None
        return row

    async def delegation(self, tenant_id: str, delegation_id: str) -> Optional[dict]:
        from repositories.repos import DelegationRepository

        row = await DelegationRepository().find_by_id(delegation_id)
        if not row or row.get("tenant_id") != tenant_id or row.get("delegation_id") != delegation_id:
            return None
        return row

    async def model_record(self, tenant_id: str, provider: str, model: str, at: datetime) -> dict:
        from intelligence.model_governance.observed_models import ObservedModelRepository

        return await ObservedModelRepository().lookup(provider, model, at=at, tenant_id=tenant_id)

    async def model_file(self, tenant_id: str, digest: str, at: datetime) -> dict:
        from intelligence.model_governance.observed_models import ObservedModelRepository

        return await ObservedModelRepository().find_file(digest, at=at, tenant_id=tenant_id)


def _graded(value: Any, grade: str) -> dict[str, Any]:
    return {"id": value, "grade": grade} if value else {"id": None, "grade": UNAVAILABLE}


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return out if out.is_finite() and out >= 0 else None


def _money(value: Decimal) -> str:
    return format(value.normalize(), "f")


class ExecutionExplainReader:
    def __init__(self, sources: Optional[ExplainSources] = None, *, clock: Any = None) -> None:
        self._sources: ExplainSources = sources or RepositoryExplainSources()
        self._clock = clock or SystemClock()

    async def _read(self, name: str, call, status: dict[str, str], default: Any) -> Any:
        try:
            result = await call
        except Exception as exc:  # noqa: BLE001 - one source failing grades its fields unavailable
            logger.warning("execution explain source %s unavailable: %s", name, type(exc).__name__)
            status[name] = UNAVAILABLE
            return default
        status.setdefault(name, "read")
        return result

    async def _add_model_records(self, tenant_id: str, attempts: list[dict[str, Any]]) -> None:
        """What was known about each call's model when it ran.

        Background only: an unreadable catalog says so on the call and leaves the
        run's state, gaps and costs as they were.
        """
        wanted, files = {}, {}
        for a in attempts:
            at = coerce_utc_lenient(a["observed_at"])
            if a["provider"] and a["model"] and at is not None:
                wanted[a["invocation_id"]] = (a["provider"], a["model"], at)
            if a["artifact_digest"] and at is not None:
                files[a["invocation_id"]] = (a["artifact_digest"], at)

        async def read(key: tuple) -> dict[str, Any]:
            source = self._sources.model_record if len(key) == 3 else self._sources.model_file
            try:
                return await source(tenant_id, *key)
            except Exception as exc:  # noqa: BLE001 - the catalog must never cost the run's story
                logger.warning("model catalog unavailable: %s", type(exc).__name__)
                return {"state": UNAVAILABLE}

        keys = list(dict.fromkeys([*wanted.values(), *files.values()]))
        found = dict(zip(keys, await asyncio.gather(*(read(k) for k in keys))))
        for a in attempts:
            a["model_record"] = found.get(wanted.get(a["invocation_id"]))
            a["model_file"] = found.get(files.get(a["invocation_id"]))

    async def explain(
        self, tenant_id: str, action_id: str, *, workflow_run_id: Optional[str] = None
    ) -> dict[str, Any]:
        if not tenant_id or not action_id:
            raise ExplainNotFound(action_id)
        status: dict[str, str] = {}
        src = self._sources
        execution, facts, reports = await asyncio.gather(
            self._read("execution", src.execution(tenant_id, action_id), status, None),
            self._read("model_calls", src.model_calls(tenant_id, action_id), status, []),
            self._read("client_reports", src.client_reports(tenant_id, action_id), status, []),
        )
        facts = [f for f in facts if f.get("tenant_id") == tenant_id and f.get("action_id") == action_id]
        reports = [r for r in reports if r.get("tenant_id") == tenant_id and r.get("action_id") == action_id]
        without_run: set[str] = set()
        if workflow_run_id is not None:
            unplaced = {r["invocation_id"] for r in (*facts, *reports)
                        if r.get("invocation_id") and not r.get("workflow_run_id")}
            if execution is not None and execution.get("workflow_run_id") != workflow_run_id:
                execution = None
            facts = [f for f in facts if f.get("workflow_run_id") == workflow_run_id]
            reports = [r for r in reports if r.get("workflow_run_id") == workflow_run_id]
            without_run = unplaced - {r.get("invocation_id") for r in (*facts, *reports)}
        if execution is None and not facts:
            # A client report alone does not prove an action exists, and a
            # source outage must not be mistaken for "no such action" either.
            if status.get("execution") == UNAVAILABLE or status.get("model_calls") == UNAVAILABLE:
                raise ExplainUnavailable(action_id)
            raise ExplainNotFound(action_id)

        gaps: list[dict[str, Any]] = []
        attempts = self._attempts(facts[:MAX_ATTEMPTS], reports[:MAX_ATTEMPTS], gaps)
        if status.get("model_calls") != UNAVAILABLE:
            # The execution lists the calls it made; one that neither source
            # returned is missing, so what was read is not the whole cost.
            seen = {r.get("invocation_id") for r in (*facts, *reports)}
            noted = {g.get("invocation_id") for g in gaps if g["code"] == "attempt_missing"}
            gaps.extend({"code": "attempt_missing", "invocation_id": inv} for inv in dict.fromkeys(
                (execution or {}).get("workflow_run_invocation_ids") or []) if inv not in seen | noted)
        if len(facts) > MAX_ATTEMPTS or len(reports) > MAX_ATTEMPTS:
            gaps.append({"code": "attempts_truncated", "limit": MAX_ATTEMPTS})
        if without_run:
            # Calls of this action that name no run: they may belong to this one.
            gaps.append({"code": "attempts_without_run", "count": len(without_run)})

        agent_id = (execution or {}).get("agent_id")
        fact_agents = sorted({f["agent_id"] for f in facts if f.get("agent_id")})
        if agent_id is None and len(fact_agents) == 1:
            agent_id = fact_agents[0]
        if any(a != agent_id for a in fact_agents):
            gaps.append({"code": "agent_conflict", "agent_ids": fact_agents})

        installation_ids = {
            i
            for a in attempts
            for i in (a["_executing_installation_id"], a["_request_installation_id"])
            if i
        }
        delegation_id = (execution or {}).get("delegation_id")
        inst_rows, config, delegation = await asyncio.gather(
            asyncio.gather(
                *(
                    self._read("installations", src.installation(tenant_id, i), status, None)
                    for i in sorted(installation_ids)
                )
            ),
            self._read("agent_config", src.agent_config(tenant_id, agent_id), status, None)
            if agent_id
            else _none(),
            self._read("delegation", src.delegation(tenant_id, delegation_id), status, None)
            if delegation_id
            else _none(),
        )
        installations = dict(zip(sorted(installation_ids), inst_rows))
        for a in attempts:
            a["executing_installation"] = self._installation(
                a.pop("_executing_installation_id"), installations, gaps, grade=a.pop("_executing_grade")
            )

        await self._add_model_records(tenant_id, attempts)
        cost_total, total_state, known = self._totals(attempts, status, gaps)
        first_request_installation = next(
            (a["_request_installation_id"] for a in attempts if a["_request_installation_id"]), None
        )
        for a in attempts:
            a.pop("_request_installation_id")
        # Resolved before `state` is decided: an unresolved device is a gap too.
        request_installation = self._installation(first_request_installation, installations, gaps)

        for name, state in status.items():
            if state == UNAVAILABLE:
                gaps.append({"code": "source_unavailable", "source": name})
        if execution is None:
            gaps.append({"code": "execution_record_missing"})

        execution = execution or {}
        config = config or {}
        operator = execution.get("initiating_principal_user_id")
        grant = self._grant(delegation, delegation_id)
        outcomes = sorted({f["outcome_id"] for f in facts if f.get("outcome_id")})
        state = "complete" if not gaps else "partial"
        return {
            "state": state,
            "reason": gaps[0]["code"] if gaps else None,
            "action": {
                "action_id": action_id,
                "workflow_run_id": execution.get("workflow_run_id") or workflow_run_id,
                "status": execution.get("status"),
                "started_at": execution.get("started_at"),
                "ended_at": execution.get("ended_at"),
                "grade": OBSERVED if execution else UNAVAILABLE,
            },
            "agent": {
                "agent_id": agent_id,
                "instances": sorted({f["deployment_id"] for f in facts if f.get("deployment_id")}),
                "creator": _graded(config.get("asserted_by_entity_id"), DECLARED),
                "owner": _graded(config.get("owner_entity_id"), DECLARED),
                "operator": _graded(operator, OBSERVED),
                "parent": _graded((delegation or {}).get("grantor_entity_id"), OBSERVED),
            },
            "request_origin": {
                "principal_id": operator,
                "triggered_by_event_id": execution.get("triggered_by_event_id"),
                "installation": request_installation,
                "grade": OBSERVED if operator else UNAVAILABLE,
            },
            "attempts": attempts,
            "cost_total": cost_total,
            "total_state": total_state,
            "known_cost_by_currency": known,
            "grant": grant,
            "outcome": {
                "outcome_ids": outcomes,
                "grade": OBSERVED if outcomes else UNAVAILABLE,
            },
            "gaps": gaps,
            "snapshot": {
                "read_at": self._clock.now().isoformat(),
                "sources": {
                    name: status.get(name, "not_needed")
                    for name in (
                        "execution",
                        "model_calls",
                        "client_reports",
                        "installations",
                        "agent_config",
                        "delegation",
                    )
                },
            },
        }

    @staticmethod
    def _attempts(
        facts: list[dict], reports: list[dict], gaps: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        by_fact = {f["invocation_id"]: f for f in facts if f.get("invocation_id")}
        by_report = {r["invocation_id"]: r for r in reports if r.get("invocation_id")}
        ids = list(dict.fromkeys([*by_fact, *by_report]))
        built: dict[str, dict[str, Any]] = {}
        for inv in ids:
            fact = by_fact.get(inv)
            report = by_report.get(inv)
            attempt: dict[str, Any] = {"invocation_id": inv}
            grades: dict[str, str] = {}
            for field in _ATTEMPT_FIELDS:
                value = (fact or report or {}).get(field)
                if field == "model" and (fact or report or {}).get("model_evidence") == "requested":
                    value = None  # the answer named no model; the one asked for is in requested_model
                attempt[field] = value
                grades[field] = UNAVAILABLE if value is None else OBSERVED if fact else DECLARED
            cost = None
            if fact is not None and fact.get("cost_basis") != "unknown":
                cost = _decimal(fact.get("selected_cost"))
            if cost is not None:
                attempt["cost"], attempt["currency"], grades["cost"] = _money(cost), fact.get("currency"), OBSERVED
            elif fact is None and report is not None and _decimal(report.get("estimated_cost")) is not None:
                attempt["cost"] = _money(_decimal(report["estimated_cost"]))
                attempt["currency"] = report.get("currency")
                grades["cost"] = DECLARED
            else:
                attempt["cost"], attempt["currency"], grades["cost"] = None, None, UNAVAILABLE
            attempt["observed_at"] = (fact or report or {}).get("observed_at")
            attempt["retry_of_invocation_id"] = (fact or report or {}).get("retry_of_invocation_id") or None
            grades["retry_of_invocation_id"] = (
                UNAVAILABLE if attempt["retry_of_invocation_id"] is None else OBSERVED if fact else DECLARED)
            attempt["client_report"] = (
                ("matched" if fact else "unmatched") if report else "none"
            )
            # Beside a server fact the client's own values stay in their own
            # object; they never fill, reorder or price the server's attempt.
            attempt["client_reported"] = None
            if fact and report:
                attempt["client_reported"] = {
                    **{name: report.get(name) for name in _CLIENT_REPORTED_FIELDS}, "grade": DECLARED}
                differing = [
                    name for name in (*_ATTEMPT_FIELDS, "retry_of_invocation_id")
                    if fact.get(name) is not None and report.get(name) is not None
                    and fact[name] != report[name]
                ]
                if differing:
                    gaps.append({"code": "client_report_conflict", "invocation_id": inv, "fields": differing})
            attempt["grades"] = grades
            # A reporting device ran the call only when it says so itself.
            ran_on_reporter = fact is None and (report or {}).get("compute_site") == "device"
            attempt["_executing_installation_id"] = (
                (report or {}).get("installation_id") if ran_on_reporter
                else (fact or {}).get("executing_installation_id")
            )
            attempt["_executing_grade"] = DECLARED if ran_on_reporter else OBSERVED
            attempt["_request_installation_id"] = (fact or {}).get("request_installation_id")
            built[inv] = attempt

        children: dict[Optional[str], list[str]] = {}
        for inv, attempt in built.items():
            parent = attempt["retry_of_invocation_id"]
            if parent is not None and parent not in built:
                gaps.append({"code": "attempt_missing", "invocation_id": parent})
                parent = None
            children.setdefault(parent, []).append(inv)

        def _key(inv: str) -> tuple[str, str]:
            return (built[inv]["observed_at"] or "", inv)

        ordered: list[str] = []
        seen: set[str] = set()
        stack = sorted(children.get(None, []), key=_key, reverse=True)
        while stack:
            inv = stack.pop()
            if inv in seen:
                continue
            seen.add(inv)
            ordered.append(inv)
            stack.extend(sorted(children.get(inv, []), key=_key, reverse=True))
        for inv in sorted(set(built) - seen, key=_key):  # retry cycles
            gaps.append({"code": "retry_cycle", "invocation_id": inv})
            ordered.append(inv)
        return [built[inv] for inv in ordered]

    @staticmethod
    def _installation(
        installation_id: Optional[str], rows: dict[str, Optional[dict]], gaps: list[dict[str, Any]],
        *, grade: str = OBSERVED,
    ) -> Optional[dict[str, Any]]:
        if not installation_id:
            return None
        row = rows.get(installation_id)
        if row is None:
            gap = {"code": "installation_unresolved", "installation_id": installation_id}
            if gap not in gaps:
                gaps.append(gap)
            return {"installation_id": installation_id, "state": "unresolved", "grade": UNAVAILABLE}
        return {
            "installation_id": installation_id,
            "platform": row.get("platform"),
            "app_kind": row.get("app_kind"),
            "environment": row.get("environment"),
            "state": "revoked" if row.get("revoked_at") else "registered",
            "grade": grade,
        }

    @staticmethod
    def _totals(
        attempts: list[dict[str, Any]], status: dict[str, str], gaps: list[dict[str, Any]]
    ) -> tuple[Optional[dict[str, str]], str, dict[str, str]]:
        known: dict[str, Decimal] = {}
        for a in attempts:
            if a["grades"]["cost"] == OBSERVED and a["currency"]:
                known[a["currency"]] = known.get(a["currency"], Decimal(0)) + Decimal(a["cost"])
        known_out = {c: _money(v) for c, v in sorted(known.items())}
        if status.get("model_calls") == UNAVAILABLE:
            return None, UNAVAILABLE, known_out
        if status.get("client_reports") == UNAVAILABLE or any(g["code"] in _INCOMPLETE_ATTEMPTS for g in gaps):
            return None, "partial", known_out
        if not attempts:
            return None, "no_attempts", known_out
        if any(a["grades"]["cost"] != OBSERVED for a in attempts):
            return None, "partial", known_out
        if len(known) != 1:
            return None, "mixed_currency", known_out
        (currency, amount), = known.items()
        return {"amount": _money(amount), "currency": currency}, "complete", known_out

    @staticmethod
    def _grant(delegation: Optional[dict], delegation_id: Optional[str]) -> dict[str, Any]:
        if not delegation:
            return {"delegation_id": delegation_id, "state": UNAVAILABLE, "grade": UNAVAILABLE}
        return {
            "delegation_id": delegation.get("delegation_id"),
            "grantor_entity_id": delegation.get("grantor_entity_id"),
            "grantee_entity_id": delegation.get("grantee_entity_id"),
            "scope": delegation.get("scope"),
            "starts_at": delegation.get("starts_at"),
            "ends_at": delegation.get("ends_at"),
            # Whether the grant was in force at action time is a delegation
            # authority question; the explain read reports the record only.
            "state": "revoked" if delegation.get("revoked_at") else "not_revoked",
            "grade": OBSERVED,
        }


async def _none() -> None:
    return None
