"""The ingestion meter-name gate stays green and names the semantic fact meter."""

from __future__ import annotations

from scripts import validate_meter_names as gate


def test_every_checked_meter_name_is_canonical(capsys):
    assert gate.main() == 0
    assert "OK" in capsys.readouterr().out


def test_semantic_fact_write_failures_use_the_ingestion_prefix():
    assert "ingestion_semantic_fact_write_failed_total" in gate.CANONICAL_NAMES
    assert "semantic_fact_write_failed_total" not in gate.CANONICAL_NAMES
