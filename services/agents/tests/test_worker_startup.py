"""The documented worker command must load, and know the jobs the API sends it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

AGENT_LAYER = Path(__file__).resolve().parents[1]


def test_nothing_here_hides_a_python_standard_library_module():
    names = {p.stem if p.suffix == ".py" else p.name for p in AGENT_LAYER.iterdir()
             if p.suffix == ".py" or (p / "__init__.py").is_file()}
    assert names & set(sys.stdlib_module_names) == set()


# Name fixed by WORKER_TASK_NAME in services/api/actions/agent/worker_bridge.py.
JOB = "aether.agent.execute_objective_step"

LOAD_AND_RUN_ONE_JOB = f"""
import json
from celery.bin.celery import find_app
app = find_app("task_queue.celery_app")
app.loader.import_default_modules()
envelope = {{"run_id": "run_1", "tenant_id": "t1", "controller": "verification", "payload": {{"entity_id": "e1", "entity_data": {{"name": "Acme"}}}}}}
job = app.tasks[{JOB!r}].apply(kwargs={{"envelope": envelope}}, retries=99)
print(json.dumps([job.state, repr(job.result)]))
"""


def test_the_worker_loads_and_runs_the_job_the_api_dispatches():
    pytest.importorskip("celery")
    # A separate process, started as the docs say: from this directory, which the
    # celery command does not leave on the import path (hence -P).
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "AETHER_BACKEND_URL"}}
    done = subprocess.run([sys.executable, "-P", "-c", LOAD_AND_RUN_ONE_JOB], cwd=AGENT_LAYER,
                          env={**env, "AETHER_ENV": "local"}, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    state, result = json.loads(done.stdout.splitlines()[-1])
    assert state == "SUCCESS", result
