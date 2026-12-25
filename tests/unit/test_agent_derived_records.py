"""Every table that holds agent records is listed as an input, as made from events, or as neither (WO-81)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("validate_agent_derived_records", ROOT / "scripts/validate_agent_derived_records.py")
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)


def _with(tmp_path, change):
    document = yaml.safe_load(validator.REGISTRY.read_text())
    change(document)
    path = tmp_path / "list.yaml"
    path.write_text(yaml.safe_dump(document))
    return validator.validate(registry=path)


def test_the_list_is_complete():
    assert validator.validate() == []


def test_an_unlisted_table_a_gone_table_and_a_double_listing_fail(tmp_path):
    assert any("agent_lineage_runs" in e for e in _with(tmp_path, lambda d: d["made_from_events"].pop("agent_lineage_runs")))
    assert any("agent_gone" in e for e in _with(tmp_path, lambda d: d["inputs"].append("agent_gone")))
    assert any("agent_configs" in e for e in _with(tmp_path, lambda d: d["neither"].append("agent_configs")))


def test_an_entry_must_say_how_it_catches_up_and_name_a_test(tmp_path):
    assert _with(tmp_path, lambda d: d["made_from_events"]["risk_signals"].pop("test"))
    assert _with(tmp_path, lambda d: d["made_from_events"]["risk_signals"].update(renewed="someday"))


def test_the_lookup_names_only_listed_tables(tmp_path):
    assert any("risk_signals" in e for e in _with(tmp_path, lambda d: d["made_from_events"]["risk_signals"].pop("looked_up")))
