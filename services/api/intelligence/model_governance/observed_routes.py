"""A workspace's own list of models, kept private to it.

    PUT /v1/observed-models/{namespace}         save what the workspace's own registry lists
    GET /v1/observed-models/{namespace}?id=     what was known about one name, now or on a day

The list only describes. It makes no model usable, downloads nothing, and no name in it is ever sent
to a public source. Another workspace that asks gets the same answer as for a name nobody saved.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from intelligence.model_governance.observed_models import ObservedModel, ObservedModelRepository
from shared.common.common import APIResponse
from shared.temporal.instant import coerce_utc_lenient

router = APIRouter(prefix="/v1/observed-models", tags=["Runtime"])

Name = Annotated[str, Field(min_length=1, max_length=256)]
Namespace = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]


class ModelFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class PrivateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Name
    revision: Optional[Name] = None
    author: Optional[Name] = None
    license: Optional[Name] = None
    task: Optional[Name] = None
    parents: Optional[list[Name]] = Field(default=None, max_length=20)
    parent_relation: Optional[Name] = None
    files: Optional[list[ModelFile]] = Field(default=None, max_length=200)


class PrivateList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: list[PrivateModel] = Field(max_length=500)
    #: This is the whole list: a model it leaves out is closed, and what was known of it stays.
    complete: bool = False


@router.put("/{namespace}")
async def save_private_list(request: Request, namespace: Namespace, body: PrivateList) -> dict[str, Any]:
    require_permission(request, "write")
    if body.complete and not body.models:
        raise HTTPException(status_code=422, detail="An empty list cannot be complete: it would close every model.")
    models = [ObservedModel(external_id=m.id, files=[[f.name, "sha256:" + f.sha256] for f in m.files] if m.files else None,
                            **m.model_dump(exclude={"id", "files"})) for m in body.models]
    result = await ObservedModelRepository().record(models, namespace=namespace, at=datetime.now(timezone.utc),
                                                    tenant_id=active_tenant_id(request), complete=body.complete)
    return APIResponse(data=result).to_dict()


@router.get("/{namespace}")
async def read_model(request: Request, namespace: Namespace,
                     id: Annotated[str, Query(min_length=1, max_length=256)],  # noqa: A002 - the name in the address
                     at: Annotated[Optional[str], Query(max_length=64)] = None) -> dict[str, Any]:
    require_permission(request, "read")
    moment = datetime.now(timezone.utc) if at is None else coerce_utc_lenient(at)
    if moment is None:
        raise HTTPException(status_code=400, detail="at is not a date and time.")
    return APIResponse(data=await ObservedModelRepository().lookup(
        namespace, id, at=moment, tenant_id=active_tenant_id(request))).to_dict()
