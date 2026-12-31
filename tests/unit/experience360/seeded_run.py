"""Run each seeded journey once per test run, for its own test and the catalog's.

A journey's test reads what the journey printed; ``test_seeded_catalog_run.py``
reads the whole catalog from the same journey's tenant. ``catalog_probe.py``
yields both, so one run answers both. Test files run in separate processes: they
share a run through the directory ``scripts/run_pytest_files.py`` makes for each
invocation, and whoever comes second waits. Without that directory (a file run
on its own) the journey simply runs, so no result outlives a test run.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
RUN_DIR = "PYTEST_FILES_RUN_DIR"


def _run(journey: str) -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "catalog_probe.py"), str(HERE / journey)],
        capture_output=True, text=True, timeout=900, check=False,
    )
    probe = {"journey": journey, "status": f"no result (exit {completed.returncode}): {completed.stderr[-400:]}",
             "subjects": [], "catalog": {}, "stdout": completed.stdout}
    for line in completed.stdout.splitlines():
        if line.startswith("CATALOG_PROBE_RESULT "):
            probe = json.loads(line[len("CATALOG_PROBE_RESULT "):])
    return {**probe, "stderr": completed.stderr}


def probe(journey: str) -> dict:
    """The journey's output and the catalog read from its tenant."""
    directory = os.environ.get(RUN_DIR)
    if not directory:
        return _run(journey)
    saved = Path(directory) / f"{journey}.json"
    with open(f"{saved}.lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with contextlib.suppress(FileNotFoundError):
            return json.loads(saved.read_text(encoding="utf-8"))
        result = _run(journey)
        partial = saved.with_suffix(".partial")
        partial.write_text(json.dumps(result), encoding="utf-8")
        partial.replace(saved)
        return result


def journey_result(journey: str, marker: str) -> dict:
    """The JSON the journey printed after ``marker``."""
    result = probe(journey)
    for line in result["stdout"].splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"{journey} produced no result\nstatus={result['status']}\n"
                f"stdout tail:\n{result['stdout'][-3000:]}\nstderr tail:\n{result['stderr'][-3000:]}")
