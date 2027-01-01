"""Every MCP tool and Access Kit operation has a review entry (PC-08)."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("validate_agent_operation_review",
                                               ROOT / "scripts/validate_agent_operation_review.py")
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)


def _inputs():
    return (json.loads(review.CATALOG.read_text()), yaml.safe_load(review.REGISTER.read_text()),
            review.BASELINE.read_text())


def test_the_committed_catalog_and_register_agree():
    errors, stats = review.check(*_inputs())
    assert errors == []
    assert stats["tools"] == len(json.loads(review.CATALOG.read_text())["tools"])


def test_a_new_tool_needs_an_entry():
    catalog, register, baseline = _inputs()
    catalog["tools"].append({"name": "brand_new_tool", "read_only": True, "destructive": False})
    catalog["caller_classes"][0]["tools"].append("brand_new_tool")
    errors, _ = review.check(catalog, register, baseline)
    assert any("brand_new_tool is in the catalog but has no review entry" in e for e in errors)


def test_a_new_entry_cannot_pass_as_baseline():
    catalog, register, baseline = _inputs()
    catalog["tools"].append({"name": "brand_new_tool", "read_only": True, "destructive": False})
    catalog["caller_classes"][0]["tools"].append("brand_new_tool")
    register["tools"]["brand_new_tool"] = {"read_only": True, "destructive": False,
                                           "caller_classes": [catalog["caller_classes"][0]["id"]],
                                           "review": "baseline"}
    errors, _ = review.check(catalog, register, baseline)
    assert any("not in the frozen baseline" in e for e in errors)

    register["tools"]["brand_new_tool"].update(review="reviewed", reviewed_by="owner",
                                               reviewed_at="2027-01-02")
    assert review.check(catalog, register, baseline)[0] == []


def test_a_tool_that_starts_writing_must_be_reviewed_again():
    catalog, register, baseline = _inputs()
    tool = next(t for t in catalog["tools"] if t["read_only"])
    tool["read_only"] = False
    errors, _ = review.check(catalog, register, baseline)
    assert any(f"tool {tool['name']}: review entry says" in e for e in errors)


def test_a_changed_permission_must_be_reviewed_again():
    catalog, register, baseline = _inputs()
    catalog["operations"][0]["required_server_permission"] = "admin"
    errors, _ = review.check(catalog, register, baseline)
    assert any(catalog["operations"][0]["id"] in e for e in errors)


def test_a_write_tool_is_never_offered_to_delegated_callers():
    catalog, register, baseline = _inputs()
    writer = next(t["name"] for t in catalog["tools"] if not t["read_only"])
    delegated = next(c for c in catalog["caller_classes"] if c["id"] == "delegated_oauth")
    delegated["tools"].append(writer)
    errors, _ = review.check(catalog, register, baseline)
    assert any(f"tool {writer} can write and is offered to delegated_oauth" in e for e in errors)


def test_a_reviewed_entry_names_who_and_when():
    catalog, register, baseline = _inputs()
    name = next(iter(register["tools"]))
    register["tools"][name]["review"] = "reviewed"
    errors, _ = review.check(catalog, register, baseline)
    assert any("without reviewed_by" in e for e in errors)
    assert any("without a reviewed_at date" in e for e in errors)


def test_the_baseline_snapshot_is_frozen():
    catalog, register, baseline = _inputs()
    altered = json.loads(baseline)
    altered["tools"]["new_one"] = {"read_only": True, "destructive": False, "caller_classes": []}
    errors, _ = review.check(catalog, copy.deepcopy(register), json.dumps(altered))
    assert any("does not match its pinned digest" in e for e in errors)
