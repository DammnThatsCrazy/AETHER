"""The PR test-file ownership check counts only files a PR-lane runner runs."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "validate_test_file_ownership", ROOT / "scripts" / "validate_test_file_ownership.py"
)
ownership = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ownership)


def test_a_file_is_owned_only_under_a_runner_root():
    roots = {"services/api/tests/unit", "tests/unit/test_a.py"}
    files = {
        "services/api/tests/unit/test_x.py",
        "services/api/tests/unitx/test_y.py",
        "tests/unit/test_a.py",
        "tests/unit/test_b.py",
    }
    assert ownership.unowned(files, roots) == {"services/api/tests/unitx/test_y.py", "tests/unit/test_b.py"}


def test_backend_unit_and_seeded_journeys_have_pr_lane_owners():
    roots = ownership.owned_roots()
    assert "services/api/tests/unit" in roots
    assert "tests/unit/experience360" in roots
    assert "services/api/tests/agent_correlation" in roots


def test_integration_and_chaos_roots_are_checked():
    assert {"tests/integration", "tests/chaos"} <= set(ownership.TEST_ROOTS)
    assert "tests/chaos/test_certification_readiness.py" in ownership.test_files()


def test_the_attribution_baseline_has_a_pr_lane_owner():
    assert {
        "tests/chaos/test_certification_readiness.py",
        "tests/integration/test_backend_e2e.py",
        "tests/unit/test_staging_identity_runtime_flags.py",
    } <= ownership.owned_roots()


def test_the_repository_matches_its_baseline():
    current = ownership.unowned(ownership.test_files(), ownership.owned_roots())
    assert current == ownership.read_baseline()
