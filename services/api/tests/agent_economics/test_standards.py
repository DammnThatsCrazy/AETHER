"""The standards catalog: complete, closed and honest about its limits."""
from __future__ import annotations

from intelligence.work_evidence.economics.contracts import KINDS
from intelligence.work_evidence.economics.standards import catalog

ENTRIES = {e["id"]: e for e in catalog()["entries"]}


def test_every_source_appears_exactly_once_with_a_public_link():
    sources = [s for e in catalog()["entries"] for s in e["sources"]]
    assert sorted(s["id"] for s in sources) == sorted(f"S{i}" for i in range(1, 61))
    assert all(s["url"].startswith("https://github.com/") for s in sources)
    assert len({s["url"] for s in sources}) == 60


def test_every_entry_uses_the_closed_lists_and_says_both_sides():
    assert len(ENTRIES) == len(catalog()["entries"])
    for e in ENTRIES.values():
        assert e["layer"] in catalog()["layers"] and e["status"] in catalog()["statuses"]
        assert e["record_kinds"] and set(e["record_kinds"]) <= set(KINDS)
        assert e["can_show"] and e["cannot_show"] and e["url"] == e["sources"][0]["url"]
    assert {e["layer"] for e in ENTRIES.values()} == set(catalog()["layers"])


def test_the_naming_and_status_code_traps_are_stated():
    traps = {t["id"]: t for t in catalog()["traps"]}
    assert set(traps["acp_names"]["entries"]) == {"virtuals-acp", "agentic-commerce-protocol"}
    assert "402" in traps["http_402"]["text"]
    assert all(set(t["entries"]) <= set(ENTRIES) for t in traps.values())


def test_a_registry_entry_can_never_feed_a_line_or_a_mandate():
    assert ENTRIES["erc-8004"]["record_kinds"] == ["account_link"]
