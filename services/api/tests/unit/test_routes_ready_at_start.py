"""The first caller after a start must not wait for every route to be built."""
from __future__ import annotations

import inspect

import fastapi.dependencies.utils as dependency_utils
from fastapi import APIRouter, FastAPI
from middleware.middleware import _matched_route_template, prepare_routes


def test_preparing_the_routes_leaves_nothing_for_the_first_request(monkeypatch):
    app, router = FastAPI(), APIRouter(prefix="/v1/things")

    @router.get("/{thing_id}")
    async def read(thing_id: str) -> dict:
        return {}

    app.include_router(router)
    prepare_routes(app)

    def built(*args, **kwargs):
        raise AssertionError("a route was built during a request")

    monkeypatch.setattr(dependency_utils, "get_typed_signature", built)
    assert _matched_route_template(app, {
        "type": "http", "method": "GET", "path": "/v1/things/x", "root_path": "", "headers": [], "path_params": {},
    }) == "/v1/things/{thing_id}"


def test_startup_prepares_the_routes():
    import main

    source = inspect.getsource(main.lifespan)
    assert source.index("prepare_routes(app)") < source.index("yield  #")
