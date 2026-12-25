"""A new reader of agents' facts must say whose work it shows (WO-73)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("validate_agent_fact_readers", ROOT / "scripts/validate_agent_fact_readers.py")
readers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(readers)

READER = 'rows = await analytics.query_silver("silver_agent_execution_facts", {})\n'


def _errors(tmp_path, files, listed):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    registry = tmp_path / "readers.yaml"
    registry.write_text(yaml.safe_dump({"readers": listed}), encoding="utf-8")
    return readers.validate(tmp_path, registry)


GOOD = {"owner": "x", "answer": "one_person", "test": "services/api/tests/test_a.py"}


def test_every_reader_in_the_repository_is_answered():
    assert readers.validate() == []


def test_a_listed_reader_with_a_test_passes(tmp_path):
    files = {"services/api/a.py": READER, "services/api/tests/test_a.py": READER}
    assert _errors(tmp_path, files, {"services/api/a.py": GOOD}) == []


@pytest.mark.parametrize("text", [READER, "from actions.agent.behavior_read_model import x\n"])
def test_a_new_reader_fails_until_it_is_listed(tmp_path, text):
    [error] = _errors(tmp_path, {"services/api/new.py": text}, {})
    assert "services/api/new.py" in error and "whose work" in error


def test_a_retired_reader_must_be_removed(tmp_path):
    files = {"services/api/a.py": "x = 1\n", "services/api/tests/test_a.py": ""}
    [error] = _errors(tmp_path, files, {"services/api/a.py": GOOD})
    assert "no longer" in error


@pytest.mark.parametrize("change", [{"answer": "maybe"}, {"test": "missing.py"}, {"test": None}, {"owner": ""}])
def test_an_incomplete_row_fails(tmp_path, change):
    files = {"services/api/a.py": READER, "services/api/tests/test_a.py": ""}
    assert len(_errors(tmp_path, files, {"services/api/a.py": {**GOOD, **change}})) == 1
