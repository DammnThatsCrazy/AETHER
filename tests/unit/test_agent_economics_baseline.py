"""The agent economics baseline reads committed objects from a small throwaway repository."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "agent_economics_baseline", ROOT / "scripts/release/agent_economics_baseline.py")
assert _SPEC and _SPEC.loader
baseline = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = baseline
_SPEC.loader.exec_module(baseline)

POLICY = """statements:
  - actions: [iam:CreateRole, iam:GetRole]
    resource:
      - arn:aws:iam::${account_id}:role/AETHER-staging-access-mcp-*
  - actions: [iam:PassRole]
    resource: arn:aws:iam::${account_id}:role/AETHER-staging-access-mcp-execution
"""
PASS_TASK = """  - actions: [iam:PassRole]
    resource: arn:aws:iam::${account_id}:role/AETHER-staging-access-mcp-task
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                   cwd=root, check=True, capture_output=True)


def _commit(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "x")


def _profile(on: str = "", off: str = "") -> str:
    return f"runtime:\n  flags:\n    unlisted_default: 'off'\n    'on': [{on}]\n    'off': [{off}]\n"


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _commit(tmp_path, {
        "config/release/feature_flags/staging.yaml": _profile("FEATURE_WORK_EVIDENCE, OTHER"),
        "config/staging_apply_iam_policy.yaml": POLICY,
        "services/api/alembic/versions/a.py": 'revision = "a"\ndown_revision = None\n',
    })
    _git(tmp_path, "checkout", "-q", "-b", "development")
    _commit(tmp_path, {
        "config/release/feature_flags/staging.yaml": _profile("FEATURE_WORK_EVIDENCE, FEATURE_WORK_EVIDENCE_ECONOMICS"),
        "config/release/feature_flags/production.yaml": _profile(off="FEATURE_WORK_EVIDENCE_ECONOMICS"),
        "config/staging_apply_iam_policy.yaml": POLICY + PASS_TASK,
        "services/api/alembic/versions/b.py": 'revision: str = "b"\ndown_revision: str = "a"\n',
        "services/api/alembic/versions/c.py": 'revision = "c"\ndown_revision = "a"\n',
        "services/api/alembic/versions/d.py": 'revision = "d"\ndown_revision = (\n    "b",\n    "c",\n)\n',
        "services/api/intelligence/work_evidence/economics/engine.py": "x = 1\n",
    })
    return tmp_path


def test_refs_differ_in_flags_migrations_and_policy(repo: Path) -> None:
    result = baseline.compare(("development", "main"), repo)
    new, old = result["refs"]
    assert new["profiles"]["staging"]["economics"] == "on"
    assert new["profiles"]["production"]["economics"] == "off"
    assert old["profiles"]["staging"] == {
        "on": ["FEATURE_WORK_EVIDENCE"], "off": [], "unlisted_default": "off", "economics": "unlisted (default off)"}
    assert old["profiles"]["production"] is None
    assert (new["migration_heads"], old["migration_heads"]) == (["d"], ["a"])
    assert (new["access_roles"]["state"], old["access_roles"]["state"]) == ("covered", "partly_covered")
    economics = "services/api/intelligence/work_evidence/economics"
    assert old["objects"][economics] is None and new["objects"][economics]
    pair = result["pairs"][0]
    assert (pair["only_left"], pair["only_right"]) == (1, 0) and economics in pair["different_paths"]


def test_two_migration_heads_are_both_reported(repo: Path) -> None:
    _commit(repo, {"services/api/alembic/versions/e.py": 'revision = "e"\ndown_revision = "a"\n'})
    assert baseline.compare(("development",), repo)["refs"][0]["migration_heads"] == ["d", "e"]


def test_a_ref_that_is_not_in_the_clone_is_reported(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert baseline.main(["--root", str(repo), "main", "origin/staging"]) == 0
    text = capsys.readouterr().out
    assert "- origin/staging is not in this clone" in text
    assert "## Still unknown" in text and "migration head in each running database" in text


def test_local_edits_are_not_read(repo: Path) -> None:
    (repo / "config/staging_apply_iam_policy.yaml").write_text("statements: []\n", encoding="utf-8")
    assert baseline.compare(("development",), repo)["refs"][0]["access_roles"]["state"] == "covered"


def test_json_output_holds_the_same_facts(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert baseline.main(["--root", str(repo), "--json", "main"]) == 0
    assert json.loads(capsys.readouterr().out) == baseline.compare(("main",), repo)
