"""The reporter makes the same records as its Node twin, and keeps what it could not send."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aether_agentic import OriginReporter

FIXTURE = Path(__file__).resolve().parents[4] / "tests/fixtures/origin/reporter-v1.json"
START = dict(issuer="https://idp.example", producer="shop-bot", trigger_kind="human", run_id="run-1")


def reporter(answers=(), **extra):
    sent, left = [], list(answers)

    def post(_url, _key, body, _timeout):
        sent.append(json.loads(body))
        return left.pop(0) if left else 201

    return OriginReporter("https://api.example/", "k", **{
        "namespace": "shop-bot/prod-1", "post": post, "now": lambda: datetime(2026, 12, 19, 12, tzinfo=timezone.utc), **extra}), sent


def instrumented_task(origins: OriginReporter, receipt: str = "aor1.x.y") -> None:
    run = origins.start(**START, external_subject="sub-1", agent="planner", root_task="task-1", surface="cli", session="s-1")
    child = run.child(run_id="run-2", agent="buyer")
    decided = child.model(action_id="a1", invocation_id="i1", requested_model="model-a", served_model="model-a-1", provider="example",
              retries=1, finish_reason="stop")
    shop = dict(destination="shop", protocol="https")

    def no_answer(_request_id):
        raise TimeoutError("no answer")

    with pytest.raises(TimeoutError):
        child.call(no_answer, request_id="req-1", **shop)
    answer = SimpleNamespace(status_code=201, headers={"X-Correlation-ID": "req-1", "X-Aether-Origin-Receipt": receipt})
    value, entry = child.call(lambda _request_id: answer, attempt=2, capability="orders.create", asked_by=decided, **shop)
    assert value is answer
    child.effect(entry, resource_namespace="shop:orders", object_id="o-1", result="created", operation_id="op-1")


def test_the_whole_chain_as_the_shared_fixture_has_it() -> None:
    origins, _ = reporter()
    instrumented_task(origins)
    assert origins.pending() == json.loads(FIXTURE.read_text())


def test_access_kit_answers_and_refusals_are_read() -> None:
    origins, _ = reporter()
    run = origins.start(**START)
    run.call(lambda _r: {"structuredContent": {"interaction": {"api_request_id": "req-9", "origin_receipt": "aor1.a.b"}}},
             destination="aether", protocol="mcp")
    run.call(lambda _r: {"isError": True}, destination="aether", protocol="mcp", request_id="req-10")

    class Refused(Exception):
        code = 403

    def refuse(_request_id):
        raise Refused

    with pytest.raises(Refused):
        run.call(refuse, destination="aether", protocol="mcp", request_id="req-11")
    first, second, third = origins.pending()[2:]
    assert (first["request_id"], first["receipt"], first["status"]) == ("req-9", "aor1.a.b", "accepted")
    assert [(r["request_id"], r["status"]) for r in (second, third)] == [("req-10", "rejected"), ("req-11", "rejected")]


def test_unsent_records_wait_and_refused_ones_are_counted() -> None:
    origins, sent = reporter([201, 0, 503, 422])
    origins.start(**START)
    assert origins.flush() == {"sent": 1, "waiting": 1, "refused": 0, "dropped": 0}
    assert origins.flush()["waiting"] == 1
    assert origins.flush() == {"sent": 1, "waiting": 0, "refused": 1, "dropped": 0}
    assert sent[1] == sent[2] == sent[3]


def test_a_restart_keeps_them_and_a_damaged_line_is_counted(tmp_path) -> None:
    path = str(tmp_path / "waiting.jsonl")
    first, _ = reporter(spool_file=path)
    first.start(**START)
    second, sent = reporter(spool_file=path)
    assert second.pending() == first.pending()
    second.flush()
    assert len(sent) == 2 and Path(path).read_text() == ""
    Path(path).write_text("{broken\n")
    assert reporter(spool_file=path)[0].health()["dropped"] == 1


def test_equal_local_ids_on_two_installations_and_two_siblings_stay_apart() -> None:
    ids = []
    for namespace in ("a", "b"):
        origins, _ = reporter(namespace=namespace)
        run = origins.start(**START)
        for run_id in ("c1", "c2"):
            run.child(run_id=run_id).entry(destination="d", protocol="https", request_id="1", status="accepted")
        ids += [record["record_id"] for record in origins.pending()]
    assert len(set(ids)) == len(ids)
