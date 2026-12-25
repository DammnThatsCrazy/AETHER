"""Break each stage alone: its own alert opens, the others stay shut, and it closes after recovery (WO-36)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from actions.agent_correlation import repair
from config.settings import AgentAttributionPauseConfig, settings
from intelligence.agent_behavior import scheduler
from intelligence.model_governance.observed_models import refresh_hub
from journeys.measurement import attribution_jobs, attribution_repair
from journeys.measurement.repositories import attribution_run_repo, conversion_repo
from repositories.repos import reset_in_memory_stores
from shared.agents.pause import paused
from shared.logger.logger import metrics

RULES = {rule["alert"]: rule["expr"] for group in yaml.safe_load(
    (Path(__file__).resolve().parents[4] / "infra/observability/prometheus/alert_rules.yml").read_text())["groups"]
    if group["name"] == "aether_agent_attribution" for rule in group["rules"]}
NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        reset_in_memory_stores()
        conversion_repo._local_store.clear()
        attribution_run_repo._local_runs.clear()
        metrics._gauges.clear()
    wipe()
    yield
    wipe()


class Prometheus:
    """Reads our gauges after each pass and works out the rules that this group uses."""

    def __init__(self):
        self.samples: list[dict[str, float]] = []

    def scrape(self) -> set[str]:
        self.samples.append(dict(metrics._gauges))
        return {alert for alert, expr in RULES.items() if "increase(" not in expr and self._fires(expr)}

    def _fires(self, expr: str) -> bool:
        metric = re.search(r"\(([a-z_]+)(?:\[\w+\])?\)", expr).group(1)
        limit = float(expr.rsplit(">", 1)[1])
        series = [[v for name, v in sample.items() if name.split("{")[0] == metric] for sample in self.samples]
        if "min_over_time" not in expr:
            return any(v > limit for v in series[-1])
        # Three scrapes stand for the whole window; one good pass inside it closes the alert.
        return len(series) >= 3 and all(any(v > limit for v in each) for each in series[-3:])


async def _call(service, tenant_id, call_id="c1"):
    task = await service.register_task(tenant_id, agent_platform="xai_grok")
    return await service.ingest_record(tenant_id, "aether_mcp", "tool_call_reported", {
        "agent_platform": "xai_grok", "call_id": call_id, "correlation_token": task["correlation_token"],
        "occurred_at": datetime.now(timezone.utc).isoformat(), "output": "ok"})


@pytest.mark.asyncio
async def test_model_descriptions_that_cannot_be_read():
    async def down(_model):
        raise ConnectionError("hub")

    async def up(model):
        return {"id": model, "sha": "a" * 40}

    seen = Prometheus()
    opened = []
    for _ in range(3):
        await refresh_hub(["owner/name"], fetch=down)
        opened.append(seen.scrape())
    assert opened == [set(), set(), {"ObservedModelsNotRefreshed"}]
    await refresh_hub(["owner/name"], fetch=up)
    assert seen.scrape() == set()


@pytest.mark.asyncio
async def test_records_that_cannot_be_joined(service, tenant_id, monkeypatch):
    keyring, seen = service.keyring, Prometheus()
    finish = service.engine.finish

    async def stopped(*_args, **_kwargs):
        raise ConnectionError("stopped")

    monkeypatch.setattr(service.engine, "finish", stopped)
    with pytest.raises(ConnectionError):
        await _call(service, tenant_id)
    monkeypatch.setattr(service.engine, "finish", finish)
    monkeypatch.setattr(service, "keyring", None)
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    for _ in range(3):
        await repair.repair_once(service, now=later)
        opened = seen.scrape()
    assert opened == {"AgentCorrelationRecordsWaiting"}
    monkeypatch.setattr(service, "keyring", keyring)
    assert (await repair.repair_once(service, now=later))["records_joined"] == 1
    await repair.repair_once(service, now=later)
    assert seen.scrape() == set()


@pytest.mark.asyncio
async def test_a_graph_that_refuses_a_link(service, tenant_id):
    class Refuses:
        async def project(self, *_args):
            raise ConnectionError("graph")

    service.engine._projector = Refuses()
    assert (await _call(service, tenant_id))[0]["links"]
    now, seen, opened = datetime.now(timezone.utc), Prometheus(), set()
    for _ in range(repair.MAX_ATTEMPTS - 1):
        assert not opened
        now += repair.MAX_WAIT + timedelta(hours=1)
        await repair.repair_once(service, now=now)
        opened = seen.scrape()
    assert opened == {"AgentCorrelationLinkSetAside"}
    await repair.repair_once(service, now=now)
    assert seen.scrape() == set()


@pytest.mark.asyncio
async def test_a_queue_that_loses_attribution_runs(monkeypatch):
    class Down:
        async def enqueue(self, *_args, **_kwargs):
            raise ConnectionError("queue")

    monkeypatch.setattr(attribution_jobs, "_jobs_service", Down)
    row = {"tenant_id": "t", "conversion_id": "c", "deduplication_key": "k", "source_event_id": "e",
           "attribution_eligible": True, "conversion_status": "confirmed",
           "occurred_at": "2026-12-20T09:00:00Z", "created_at": "2026-12-20T09:00:00Z"}
    conversion_repo._local_store["t:k"] = row
    assert await attribution_jobs.queue_conversion_attribution(row) is False
    seen = Prometheus()
    for hour in range(3):
        await attribution_repair.repair_once(now=NOW + timedelta(hours=hour))
        opened = seen.scrape()
    assert opened == {"AttributionRunsMissing"}
    attribution_run_repo._local_runs["r"] = {"tenant_id": "t", "conversion_id": "c", "is_active": True}
    await attribution_repair.repair_once(now=NOW + timedelta(hours=3))
    assert seen.scrape() == set()


@pytest.mark.asyncio
async def test_days_that_are_not_filled_in(monkeypatch):
    left = {"days": 2}

    async def agent(_tenant, _agent, _window, report):
        report.missed_days_pending += left["days"]

    monkeypatch.setattr(scheduler, "run_agent", agent)
    seen = Prometheus()
    for _ in range(3):
        await scheduler.run_once(agents=[("t", "a")], now=NOW, tenants=[])
        opened = seen.scrape()
    assert opened == {"AgentBehaviorDaysPending"}
    left["days"] = 0
    await scheduler.run_once(agents=[("t", "a")], now=NOW, tenants=[])
    assert seen.scrape() == set()


def test_a_pause_that_somebody_forgot(monkeypatch):
    monkeypatch.setattr(settings, "agent_attribution_pause", AgentAttributionPauseConfig(parts=("reads",)))
    seen = Prometheus()
    for _ in range(3):
        assert paused("reads") and not paused("collection")
        opened = seen.scrape()
    assert opened == {"AgentAttributionPaused"}
    monkeypatch.setattr(settings, "agent_attribution_pause", AgentAttributionPauseConfig(parts=()))
    assert not paused("reads")
    assert seen.scrape() == set()


def test_each_alert_has_its_failure_here_or_beside_its_own_module():
    here = Path(__file__).read_text()
    beside = {"WorkerConsumerLagging": "tests/unit/test_alerts_can_fire.py",
              "AgentOriginReportsStopped": "services/api/tests/agent_correlation/origin/test_coverage.py"}
    root = Path(__file__).resolve().parents[4]
    for alert in RULES:
        assert f'"{alert}"' in here
        assert alert not in beside or (root / beside[alert]).is_file()
