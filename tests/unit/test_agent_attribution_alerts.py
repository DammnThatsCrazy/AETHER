"""Every agent attribution alert watches a metric the code really sends."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    "agent_correlation_repair_": "services/api/actions/agent_correlation/repair.py",
    "agent_behavior_job_": "services/api/intelligence/agent_behavior/scheduler.py",
    "agent_attribution_": "services/api/shared/agents/pause.py",
    "observed_models_refresh_": "services/api/intelligence/model_governance/observed_models.py",
    "attribution_runs_": "services/api/journeys/measurement/attribution_repair.py",
    "worker_oldest_": "services/api/workers/runtime/supervisor.py",
    "agent_origin_": "services/api/actions/origin/coverage.py",
}


def test_each_alert_names_a_metric_its_module_sends():
    groups = yaml.safe_load((ROOT / "infra/observability/prometheus/alert_rules.yml").read_text())["groups"]
    [group] = [g for g in groups if g["name"] == "aether_agent_attribution"]
    assert len(group["rules"]) == 8
    for rule in group["rules"]:
        [metric] = re.findall(r"(?:agent|attribution|worker|observed)_[a-z_]+", rule["expr"].replace("(worker, role)", ""))
        prefix, module = next((p, m) for p, m in SOURCES.items() if metric.startswith(p))
        source = (ROOT / module).read_text()
        # The repair module sends one gauge per counter, named from its own list.
        name = metric.removeprefix(prefix) if "{name}" in source else metric
        assert f'"{name}"' in source, metric
