"""A push may reuse a pull request's `ci` result only for an identical, passed tree."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import ci_verified_tree as cvt

ROOT = Path(__file__).resolve().parents[2]
REPO = "owner/repo"
NAME = cvt.key("a" * 40, ["x.py", "y.py"])
RUN = {
    "path": ".github/workflows/ci.yml", "event": "pull_request", "status": "completed",
    "conclusion": "success", "head_repository": {"full_name": REPO}, "html_url": "https://run",
}


def _api(run: dict, **artifact):
    found = {"name": NAME, "expired": False, "workflow_run": {"id": 7}, **artifact}

    def get(path: str):
        return {"artifacts": [found]} if "/artifacts?" in path else run

    return get


def test_key_covers_the_tree_and_the_file_list_but_not_its_order() -> None:
    assert cvt.key("a" * 40, ["y.py", "x.py"]) == NAME
    assert cvt.key("b" * 40, ["x.py", "y.py"]) != NAME
    assert cvt.key("a" * 40, ["x.py"]) != NAME


def test_a_successful_pull_request_run_is_reused() -> None:
    assert cvt.find(NAME, REPO, _api(RUN)) == "https://run"


@pytest.mark.parametrize("change", [
    {"conclusion": "failure"}, {"conclusion": "cancelled"}, {"conclusion": None, "status": "in_progress"},
    {"event": "workflow_dispatch"}, {"event": "push"}, {"path": ".github/workflows/other.yml"},
    {"head_repository": {"full_name": "fork/repo"}}, {"head_repository": None},
])
def test_any_other_run_is_not_evidence(change: dict) -> None:
    assert cvt.find(NAME, REPO, _api({**RUN, **change})) is None


@pytest.mark.parametrize("artifact", [{"expired": True}, {"name": NAME + "0"}])
def test_an_expired_or_differently_named_artifact_is_not_evidence(artifact: dict) -> None:
    assert cvt.find(NAME, REPO, _api(RUN, **artifact)) is None


def test_a_failed_lookup_verifies_in_full(tmp_path: Path, monkeypatch, capsys) -> None:
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"changed_files": ["x.py"]}))

    def broken(*_args):
        raise OSError("api down")

    monkeypatch.setattr(cvt, "find", broken)
    assert cvt.main(["find", "--selection", str(selection), "--repo", REPO]) == 0
    assert capsys.readouterr().out == "\n"


def _verdict(**env: str) -> int:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    script = ci["jobs"]["verdict"]["steps"][0]["run"]
    base = {"DRAFT": "false", "CLASSIFY": "success", "SUITES": "skipped", "CHECKS": "skipped",
            "HAS_CHECKS": "false", "HAS_WORKERS": "false", "MODE": "broad-safe", "VERIFIED_BY": ""}
    return subprocess.run(["bash", "-e", "-c", script], env={**base, **env}, capture_output=True).returncode


def test_verdict_passes_skipped_work_only_with_evidence() -> None:
    assert _verdict(VERIFIED_BY="https://run") == 0
    assert _verdict() != 0
    assert _verdict(VERIFIED_BY="https://run", CLASSIFY="failure") != 0
    assert _verdict(VERIFIED_BY="https://run", SUITES="failure") != 0


def test_only_development_pushes_look_for_evidence() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    step = next(s for s in ci["jobs"]["classify"]["steps"] if s.get("id") == "verified")
    assert step["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/development'"
