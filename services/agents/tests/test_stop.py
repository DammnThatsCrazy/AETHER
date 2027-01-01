"""A running step halts before its next outside call once the agent is stopped."""

from __future__ import annotations

import ast
from pathlib import Path

import httpx
import pytest

from agent_controller.runtime import backend_client, step_executor
from agent_controller.runtime.backend_client import BackendRunClient, StopUnconfirmed
from config.settings import AgentLayerSettings, TaskPriority, WorkerType
from guardrails.guardrails import Guardrails
from models.core import AgentTask, TaskResult
from task_queue import tasks
from workers import outbound
from workers.base import BaseWorker

ENVELOPE = {
    "run_id": "run_1", "tenant_id": "t1", "objective_id": "obj_1",
    "controller": "discovery", "queue": "discovery", "attempt": 1,
    "payload": {"entity_id": "ent-9"},
}


class Backend:
    """Stands in for the API: answers in turn, and records what is reported."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.statuses: list[tuple[str, str]] = []

    def post_run_status(self, run_id, status, error="", **kwargs):
        self.statuses.append((status, error))
        return True

    def stop_reason(self, run_id):
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


class ThreeCallWorker(BaseWorker):
    """Makes three calls, and like real workers shrugs off any one that fails."""

    worker_type = WorkerType.WEB_CRAWLER
    data_source = "general_web"

    def _execute(self, task):
        for n in range(3):
            try:
                outbound.get(f"https://source.example/{n}")
            except Exception:
                continue
        return TaskResult(task_id=task.task_id, worker_type=self.worker_type, success=True,
                          data={"title": "Acme"}, confidence=0.95)


@pytest.fixture()
def calls(monkeypatch):
    """Every outside call the step really makes."""
    made: list[str] = []
    monkeypatch.setattr(httpx, "get", lambda url, **kwargs: made.append(url))
    worker = ThreeCallWorker(Guardrails(AgentLayerSettings()))
    monkeypatch.setattr(step_executor, "_resolve_registry", lambda _: {WorkerType.WEB_CRAWLER: worker})
    return made


def _run(monkeypatch, *answers, will_retry=False):
    backend = Backend(*answers)
    monkeypatch.setattr(backend_client, "_client", backend)
    return backend, lambda: tasks.execute_objective_step_impl(ENVELOPE, will_retry=will_retry)


def test_a_step_that_is_not_stopped_runs_to_the_end(monkeypatch, calls):
    backend, run = _run(monkeypatch)
    assert run()["success"] is True
    assert len(calls) == 3
    assert [s for s, _ in backend.statuses] == ["running", "completed"]


def test_a_stop_before_the_step_means_no_call_is_made(monkeypatch, calls):
    backend, run = _run(monkeypatch, "kill switch engaged")
    assert run() == {"run_id": "run_1", "success": False, "stopped": True}
    assert calls == []
    assert backend.statuses[-1] == ("failed", "kill switch engaged")


def test_a_stop_part_way_halts_before_the_next_call_and_is_not_retried(monkeypatch, calls):
    backend, run = _run(monkeypatch, None, None, "kill switch engaged", will_retry=True)
    assert run()["stopped"] is True
    assert calls == ["https://source.example/0"]
    assert [s for s, _ in backend.statuses] == ["running", "failed"]


def test_a_step_that_cannot_confirm_it_may_run_halts_and_is_retried(monkeypatch, calls):
    backend, run = _run(monkeypatch, None, None, StopUnconfirmed("backend down"), will_retry=True)
    with pytest.raises(StopUnconfirmed):
        run()
    assert len(calls) == 1
    assert [s for s, _ in backend.statuses] == ["running", "retry"]


def test_one_steps_check_does_not_leak_into_other_work(monkeypatch, calls):
    _, run = _run(monkeypatch, "kill switch engaged")
    run()
    outbound.get("https://source.example/later")
    assert calls == ["https://source.example/later"]


def test_a_stop_also_blocks_calls_through_a_client(monkeypatch):
    sent = []
    transport = httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(200))
    with outbound.stop_check(lambda: "kill switch engaged"), outbound.Client(transport=transport) as client:
        for call in (lambda: client.get("https://a.example"), lambda: client.head("https://a.example"),
                     lambda: outbound.post("https://a.example")):
            with pytest.raises(outbound.StepStopped):
                call()
    assert sent == []


def test_every_worker_call_goes_through_the_checked_functions():
    direct = {"get", "post", "put", "patch", "delete", "head", "request", "stream", "Client", "AsyncClient"}
    found = []
    workers = Path(outbound.__file__).parent
    for path in workers.rglob("*.py"):
        if path.name == "outbound.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id in {"httpx", "requests"} and node.func.attr in direct:
                found.append(f"{path.relative_to(workers)}:{node.lineno}")
    assert found == []


@pytest.mark.parametrize("env, allowed", [("local", True), ("staging", False), ("production", False)])
def test_work_no_stop_can_reach_runs_only_in_local_development(monkeypatch, calls, env, allowed):
    """A job put straight on the queue never asks the API whether the agent is stopped."""
    monkeypatch.setenv("AETHER_ENV", env)
    worker = step_executor._resolve_registry(None)[WorkerType.WEB_CRAWLER]
    monkeypatch.setattr(tasks, "_worker_registry", {WorkerType.WEB_CRAWLER: worker})
    task = AgentTask(worker_type=WorkerType.WEB_CRAWLER, priority=TaskPriority.HIGH, payload={})
    result = tasks.execute_task_sync(task)
    assert (result.success, bool(calls)) == (allowed, allowed)
    if not allowed:
        assert "a stop could not reach" in result.error
        with pytest.raises(outbound.StepStopped):
            outbound.get("https://source.example/direct")
        assert calls == []


# ── Asking the backend ──────────────────────────────────────────────────────


def _client(monkeypatch, *responses):
    replies = list(responses)

    def get(url, **kwargs):
        assert url == "https://api.example/v1/agent/runs/run_1/stop-check"
        assert kwargs["headers"]["Authorization"] == "Bearer worker-token"
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(backend_client.time, "sleep", lambda _: None)
    return BackendRunClient(base_url="https://api.example", token="worker-token", max_retries=2)


def _answer(stop, reason=""):
    return httpx.Response(200, json={"data": {"stop": stop, "reason": reason}})


def test_the_backend_answer_is_used(monkeypatch):
    assert _client(monkeypatch, _answer(False)).stop_reason("run_1") is None
    assert _client(monkeypatch, _answer(True, "kill switch")).stop_reason("run_1") == "kill switch"


def test_a_brief_outage_is_retried(monkeypatch):
    assert _client(monkeypatch, httpx.ConnectError("down"), _answer(False)).stop_reason("run_1") is None


@pytest.mark.parametrize("replies", [
    [httpx.ConnectError("down")] * 2, [httpx.Response(503)] * 2, [httpx.Response(403)],
    [httpx.Response(404)], [httpx.Response(200, json={"data": {}})], [httpx.Response(200, text="<html>")],
])
def test_no_clear_answer_is_never_read_as_permission(monkeypatch, replies):
    with pytest.raises(StopUnconfirmed):
        _client(monkeypatch, *replies).stop_reason("run_1")


def test_only_local_development_may_run_without_a_backend(monkeypatch):
    client = BackendRunClient(base_url="", token="")
    monkeypatch.setenv("AETHER_ENV", "local")
    assert client.stop_reason("run_1") is None
    monkeypatch.setenv("AETHER_ENV", "production")
    with pytest.raises(StopUnconfirmed):
        client.stop_reason("run_1")


def test_each_job_speaks_with_its_own_pass(monkeypatch, calls):
    """One worker serves many tenants, so no job may use another job's credential."""
    used = []

    def answer(url, headers):
        used.append((url.split("/runs/")[1], headers["Authorization"]))
        return _answer(False)

    monkeypatch.setattr(httpx, "get", lambda url, headers=None, **kw: answer(url, headers) if "/runs/" in url else None)
    monkeypatch.setattr(httpx, "post", lambda url, headers=None, **kw: answer(url, headers))
    monkeypatch.setattr(backend_client, "_client", BackendRunClient(base_url="https://api.example", token="shared"))
    for run_id, run_pass in (("run_a", "pass-a"), ("run_b", "pass-b"), ("run_old", "")):
        tasks.execute_objective_step_impl({**ENVELOPE, "run_id": run_id, "run_pass": run_pass})
    expected = {"run_a": "Bearer pass-a", "run_b": "Bearer pass-b", "run_old": "Bearer shared"}
    assert {(path.split("/")[0], auth) for path, auth in used} == set(expected.items())
    assert {path.split("/")[1] for path, _ in used} == {"status", "stop-check"}
