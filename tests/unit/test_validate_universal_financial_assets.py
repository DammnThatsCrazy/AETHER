"""The seed check reads the rows that are written, not the text of the file."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import validate_universal_financial_assets as check  # noqa: E402


def test_the_repository_itself_is_clean(monkeypatch):
    monkeypatch.setattr(check, "ERRORS", [])
    assert check.main() == 0, check.ERRORS


def test_a_chain_that_is_no_longer_seeded_is_named(monkeypatch):
    assert check.missing_seeds() == []
    from graph.assets import seeds

    rows = [row for row in seeds.chain_rows() if row["chain_id"] != "solana:mainnet"]
    monkeypatch.setattr(seeds, "chain_rows", lambda: rows)
    assert "solana:mainnet" in check.missing_seeds()
