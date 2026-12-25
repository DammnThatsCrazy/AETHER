"""A test with a control group from its plan to its answer, over HTTP."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from journeys.measurement.routes.experiments import router
from repositories.repos import IncrementalityExperimentRepository, reset_in_memory_stores
from shared.common.common import AetherError

from .test_experiment_effect import IN, hits, people


@pytest.fixture()
def client():
    reset_in_memory_stores()
    app = FastAPI()

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = SimpleNamespace(tenant_id=request.headers.get("x-tenant", "t-1"))
        return await call_next(request)

    @app.exception_handler(AetherError)
    async def _error(_request, exc):
        return JSONResponse(status_code=exc.code, content={"error": str(exc)})

    app.include_router(router)
    yield TestClient(app)
    reset_in_memory_stores()


def stopped(client):
    made = client.post("/v1/experiments", json={"name": "Invite test", "experiment_type": "holdout", "primary_metric": "first_entry",
                                                "start_at": "2026-11-01T00:00:00Z", "end_at": "2026-11-15T00:00:00Z"}).json()["data"]
    path = f"/v1/experiments/{made['experiment_id']}"
    assert client.post(f"{path}/start").status_code == 200
    assert client.patch(path, json={"end_at": "2026-12-15T00:00:00Z"}).status_code == 400
    assert client.post(f"{path}/stop").status_code == 200
    return path


ROWS = {"assignments": people(), "outcomes": hits(60, 30)}


@pytest.mark.asyncio
async def test_the_answer_is_kept_and_the_people_are_not(client):
    path = stopped(client)
    answer = client.post(f"{path}/analyze", json=ROWS).json()["data"]
    assert answer["claim"] == "effect_in_this_test" and answer["difference"] == 0.3
    assert client.get(f"{path}/results").json()["data"] == answer
    [kept] = await IncrementalityExperimentRepository().find_many({"tenant_id": "t-1"})
    assert "control1" not in str(kept) and kept["status"] == "complete"
    assert [e["name"] for e in client.get("/v1/experiments", params={"status": "complete"}).json()["data"]] == ["Invite test"]


def test_an_exposed_control_group_is_an_association_only(client):
    found = client.post(f"{stopped(client)}/analyze", json={**ROWS, "exposures": [{"subject": "control3", "from": "treatment1", "at": IN}]})
    assert found.json()["data"]["claim"] == "association_only"
    assert found.json()["data"]["blocked_by"] == ["control_group_was_exposed"]


def test_nothing_is_analysed_before_the_end_and_nobody_sees_another_tenants_test(client):
    path = stopped(client)
    assert client.get(path, headers={"x-tenant": "t-2"}).status_code == 404
    assert client.get("/v1/experiments", headers={"x-tenant": "t-2"}).json()["data"] == []
    made = client.post("/v1/experiments", json={"name": "Open", "experiment_type": "holdout"}).json()["data"]
    assert client.post(f"/v1/experiments/{made['experiment_id']}/analyze", json=ROWS).status_code == 400
