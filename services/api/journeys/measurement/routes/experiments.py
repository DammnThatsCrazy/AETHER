"""Incrementality experiment endpoints.

Provides create/read/control and results endpoints for holdout experiments,
geo holdouts, and pre/post analysis. A difference is called an effect only when the
design supports it; ``experiment_effect`` says what stands in the way otherwise.

Routes:
  GET    /v1/experiments
  POST   /v1/experiments
  GET    /v1/experiments/{id}
  PATCH  /v1/experiments/{id}
  POST   /v1/experiments/{id}/start
  POST   /v1/experiments/{id}/stop
  GET    /v1/experiments/{id}/results
  POST   /v1/experiments/{id}/analyze
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from journeys.measurement.experiment_effect import effect_of
from repositories.repos import IncrementalityExperimentRepository
from shared.common.common import APIResponse, BadRequestError, NotFoundError
from shared.logger.logger import get_logger

logger = get_logger("aether.measurement.routes.experiments")
router = APIRouter(prefix="/v1/experiments", tags=["Incrementality Experiments"])

MAX_ROWS = 50_000

_VALID_TYPES = {"holdout", "geo_holdout", "pre_post", "campaign_ab"}
_VALID_TRANSITIONS = {
    "draft": {"running"},
    "running": {"paused", "stopped"},
    "paused": {"running", "stopped"},
    "stopped": {"analyzing"},
    "analyzing": {"complete"},
    "complete": set(),
}


def _require_tenant(request: Request):
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        from shared.common.common import UnauthorizedError
        raise UnauthorizedError("Authentication required")
    return tenant


class ExperimentCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    experiment_type: str
    description: Optional[str] = None
    hypothesis: Optional[str] = None
    holdout_pct: Optional[float] = Field(None, ge=0.01, le=0.5)
    campaign_ids: list[str] = Field(default_factory=list)
    geo_regions: list[str] = Field(default_factory=list)
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    pre_period_start: Optional[str] = None
    pre_period_end: Optional[str] = None
    post_period_start: Optional[str] = None
    post_period_end: Optional[str] = None
    primary_metric: str = "conversion_rate"
    assignment_unit: Literal["person", "group"] = "person"
    secondary_metrics: list[str] = Field(default_factory=list)
    minimum_detectable_effect: Optional[float] = Field(None, ge=0.001, le=1.0)
    statistical_significance_threshold: float = Field(0.05, ge=0.001, le=0.5)


class ExperimentPatchRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    hypothesis: Optional[str] = None
    holdout_pct: Optional[float] = Field(None, ge=0.01, le=0.5)
    end_at: Optional[str] = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _own(tenant_id: str, experiment_id: str) -> dict:
    exp = await IncrementalityExperimentRepository().find_by_id(experiment_id)
    if exp is None or exp.get("tenant_id") != tenant_id:
        raise NotFoundError("Experiment")
    return exp


async def _save(exp: dict) -> dict:
    return await IncrementalityExperimentRepository().update(exp["experiment_id"], {**exp, "updated_at": _now()})


@router.get("")
async def list_experiments(
    request: Request,
    status: Optional[str] = Query(None),
    experiment_type: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    tenant = _require_tenant(request)
    wanted = {"tenant_id": tenant.tenant_id, "status": status, "experiment_type": experiment_type}
    results = await IncrementalityExperimentRepository().find_many({k: v for k, v in wanted.items() if v is not None}, limit=limit)
    return APIResponse(data=results, meta={"count": len(results)}).to_dict()


@router.post("")
async def create_experiment(request: Request, body: ExperimentCreateRequest):
    tenant = _require_tenant(request)
    if body.experiment_type not in _VALID_TYPES:
        raise BadRequestError(f"Invalid experiment_type '{body.experiment_type}'. Valid: {sorted(_VALID_TYPES)}")

    experiment_id = str(uuid4())
    exp = {
        "experiment_id": experiment_id,
        "tenant_id": tenant.tenant_id,
        "name": body.name,
        "description": body.description,
        "hypothesis": body.hypothesis,
        "experiment_type": body.experiment_type,
        "status": "draft",
        "holdout_pct": body.holdout_pct,
        "campaign_ids": body.campaign_ids,
        "geo_regions": body.geo_regions,
        "start_at": body.start_at,
        "end_at": body.end_at,
        "pre_period_start": body.pre_period_start,
        "pre_period_end": body.pre_period_end,
        "post_period_start": body.post_period_start,
        "post_period_end": body.post_period_end,
        "primary_metric": body.primary_metric,
        "assignment_unit": body.assignment_unit,
        "secondary_metrics": body.secondary_metrics,
        "minimum_detectable_effect": body.minimum_detectable_effect,
        "statistical_significance_threshold": body.statistical_significance_threshold,
        "created_at": _now(),
        "updated_at": _now(),
    }
    exp = await IncrementalityExperimentRepository().insert(experiment_id, exp)
    logger.info("Experiment created: tenant=%s id=%s type=%s", tenant.tenant_id, experiment_id, body.experiment_type)
    return APIResponse(data=exp, meta={"created": True}).to_dict()


@router.get("/{experiment_id}")
async def get_experiment(experiment_id: str, request: Request):
    tenant = _require_tenant(request)
    exp = await _own(tenant.tenant_id, experiment_id)
    return APIResponse(data=exp).to_dict()


@router.patch("/{experiment_id}")
async def patch_experiment(experiment_id: str, request: Request, body: ExperimentPatchRequest):
    tenant = _require_tenant(request)
    exp = await _own(tenant.tenant_id, experiment_id)
    if exp.get("status") not in ("draft", "paused"):
        raise BadRequestError("Only draft or paused experiments can be patched")

    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if exp["status"] != "draft" and changes.keys() & {"hypothesis", "holdout_pct", "end_at"}:
        raise BadRequestError("The design is fixed once an experiment has started")
    return APIResponse(data=await _save({**exp, **changes})).to_dict()


@router.post("/{experiment_id}/start")
async def start_experiment(experiment_id: str, request: Request):
    tenant = _require_tenant(request)
    exp = await _own(tenant.tenant_id, experiment_id)
    current = exp.get("status", "draft")
    if "running" not in _VALID_TRANSITIONS.get(current, set()):
        raise BadRequestError(f"Cannot start experiment in status '{current}'")

    exp = await _save({**exp, "status": "running", "started_at": exp.get("started_at") or _now()})
    logger.info("Experiment started: tenant=%s id=%s", tenant.tenant_id, experiment_id)
    return APIResponse(data=exp).to_dict()


@router.post("/{experiment_id}/stop")
async def stop_experiment(experiment_id: str, request: Request):
    tenant = _require_tenant(request)
    exp = await _own(tenant.tenant_id, experiment_id)
    current = exp.get("status", "draft")
    if "stopped" not in _VALID_TRANSITIONS.get(current, set()):
        raise BadRequestError(f"Cannot stop experiment in status '{current}'")

    exp = await _save({**exp, "status": "stopped", "stopped_at": exp.get("stopped_at") or _now()})
    logger.info("Experiment stopped: tenant=%s id=%s", tenant.tenant_id, experiment_id)
    return APIResponse(data=exp).to_dict()


class Assignment(BaseModel):
    subject: str = Field(min_length=1, max_length=256)
    cell: Literal["treatment", "control"]
    group: Optional[str] = Field(None, max_length=256)


class Observation(BaseModel):
    model_config = {"populate_by_name": True}

    subject: str = Field(min_length=1, max_length=256)
    at: Optional[str] = None
    source: Optional[str] = Field(None, alias="from", max_length=256)


class AnalyzeRequest(BaseModel):
    """Who was in which group, who met the thing under test, and who did what was measured."""

    assignments: list[Assignment] = Field(default_factory=list, max_length=MAX_ROWS)
    exposures: list[Observation] = Field(default_factory=list, max_length=MAX_ROWS)
    outcomes: list[Observation] = Field(default_factory=list, max_length=MAX_ROWS)


@router.post("/{experiment_id}/analyze")
async def analyze_experiment(experiment_id: str, request: Request, body: AnalyzeRequest):
    """Compare the two groups. The people named here are read once and not kept: only the counts are.

    The answer says whether the difference may be called an effect of this test, and if not, why."""
    tenant = _require_tenant(request)
    exp = await _own(tenant.tenant_id, experiment_id)
    if exp.get("status") not in ("stopped", "analyzing", "complete"):
        raise BadRequestError("Experiment must be stopped before analysis")
    analysis = {
        "experiment_id": experiment_id,
        **effect_of(exp, assignments=[a.model_dump() for a in body.assignments],
                    exposures=[o.model_dump(by_alias=True) for o in body.exposures],
                    outcomes=[o.model_dump(by_alias=True) for o in body.outcomes]),
        "analyzed_at": _now(),
    }
    await _save({**exp, "status": "complete", "analysis": analysis})
    return APIResponse(data=analysis, meta={"claim": analysis["claim"]}).to_dict()


@router.get("/{experiment_id}/results")
async def get_experiment_results(experiment_id: str, request: Request):
    tenant = _require_tenant(request)
    analysis = (await _own(tenant.tenant_id, experiment_id)).get("analysis")
    if analysis is None:
        raise BadRequestError("No analysis results yet. Run POST /analyze first.")
    return APIResponse(data=analysis).to_dict()
