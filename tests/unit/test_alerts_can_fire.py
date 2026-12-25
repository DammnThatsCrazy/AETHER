"""An alert can only fire on a series Prometheus really gets from us."""
from __future__ import annotations

import asyncio
import re
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services/api"))

from shared.logger.logger import MetricsCollector, metrics  # noqa: E402
from workers.runtime.supervisor import WorkerSpec, WorkerSupervisor, _WorkerRecord  # noqa: E402

FILES = [ROOT / "infra/observability/prometheus/alert_rules.yml", *(ROOT / "infra/observability/grafana").rglob("*.json")]


def _sent(method: str) -> set[str]:
    found = set()
    for path in (ROOT / "services/api").rglob("*.py"):
        if "tests" not in path.parts:
            found |= set(re.findall(rf"metrics\.{method}\(\s*\"([a-z][a-z0-9_]+)\"", path.read_text(encoding="utf-8")))
    return found


def test_a_gauge_is_exported_under_its_own_name_with_its_latest_value():
    collector = MetricsCollector()
    collector.gauge("links_set_aside", 3)
    collector.gauge("links_set_aside", 0)
    collector.gauge("waiting", 2, labels={"worker": "w"})
    text = collector.prometheus_export().decode()
    assert "\nlinks_set_aside 0.0" in text and 'waiting{worker="w"} 2.0' in text
    assert collector.get_gauge("waiting", {"worker": "w"}) == 2


def test_no_alert_or_dashboard_watches_a_counter_by_the_name_it_is_not_exported_under():
    # prometheus_client exports counter ``x`` as ``x_total``.
    counters = {name for name in _sent("increment") if not name.endswith("_total")} - _sent("gauge") - _sent("observe")
    wrong = {(path.name, name) for path in FILES for name in re.findall(r"[a-z][a-z0-9_]+", path.read_text())
             if name in counters and re.search(rf"\b{name}\s*(\[|\{{|\)|>|==)", path.read_text())}
    assert not wrong


@pytest.mark.asyncio
async def test_a_stopped_consumer_raises_its_own_lag_and_a_drained_one_clears_it():
    async def _idle():
        await asyncio.sleep(3600)

    work = {"in_flight": 4}
    supervisor = WorkerSupervisor(environment=None)
    record = _WorkerRecord(WorkerSpec(name="silver", factory=_idle, role="stream-worker", telemetry=lambda: work))
    labels = {"worker": "silver", "role": "stream-worker"}
    now = time.time()
    supervisor._sample_telemetry(record, now)
    supervisor._sample_telemetry(record, now + 700)
    assert metrics.get_gauge("worker_oldest_pending_seconds", labels) == 700
    work["in_flight"] = 0
    supervisor._sample_telemetry(record, now + 710)
    assert metrics.get_gauge("worker_oldest_pending_seconds", labels) == 0
    rules = [r for g in yaml.safe_load(FILES[0].read_text())["groups"] for r in g["rules"]]
    [rule] = [r for r in rules if r["alert"] == "WorkerConsumerLagging"]
    assert rule["expr"] == "max by (worker, role) (worker_oldest_pending_seconds) > 600"


@pytest.mark.asyncio
async def test_a_worker_process_can_be_scraped():
    from workers.runtime.run_role import _WorkerHealthServer

    metrics.gauge("agent_correlation_repair_links_set_aside", 1)
    server = _WorkerHealthServer(WorkerSupervisor(environment=None), "maintenance", "127.0.0.1", 0)
    await server.start()
    try:
        port = server._server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /metrics HTTP/1.1\r\n\r\n")
        said = (await reader.read()).decode()
        writer.close()
    finally:
        await server.stop()
    assert "200 OK" in said and "text/plain" in said and "\nagent_correlation_repair_links_set_aside 1.0" in said
