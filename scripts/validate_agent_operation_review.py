#!/usr/bin/env python3
"""Every MCP tool and Access Kit operation has a review entry (PC-08).

Compares the generated catalog (packages/shared/contracts/agent-operation-catalog.json)
with the review register (config/agent_operation_review.yaml) and fails when:

- a tool or operation in the catalog has no entry, or an entry names one that
  no longer exists;
- an entry's facts (can it write or delete, which caller classes get it, the
  server permission it needs, whether it is delegated) differ from the catalog;
- an entry marked ``baseline`` differs from the frozen baseline snapshot
  (config/agent_operation_review.baseline.json, pinned by digest below), so a
  new or changed entry can only pass as ``reviewed``;
- a ``reviewed`` entry lacks reviewed_by or a reviewed_at date;
- a tool that can write is offered to delegated OAuth callers.

It reports how many baseline entries still await a person's review.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "packages/shared/contracts/agent-operation-catalog.json"
REGISTER = ROOT / "config/agent_operation_review.yaml"
BASELINE = ROOT / "config/agent_operation_review.baseline.json"
# The baseline is frozen: changing the snapshot changes this digest, which a
# reviewer sees in the diff of this file.
BASELINE_SHA256 = "a8a53dcf47b35cf6b0e11836305e38516c4d108286691501714c080ec33d7058"

TOOL_FACTS = ("read_only", "destructive", "caller_classes")
OPERATION_FACTS = ("required_server_permission", "delegated")
DELEGATED_CLASS = "delegated_oauth"


def catalog_facts(catalog: dict) -> tuple[dict, dict]:
    classes: dict[str, list[str]] = {}
    for caller in catalog.get("caller_classes", []):
        for name in caller.get("tools", []):
            classes.setdefault(name, []).append(caller["id"])
    tools = {
        t["name"]: {"read_only": bool(t["read_only"]), "destructive": bool(t["destructive"]),
                    "caller_classes": sorted(classes.get(t["name"], []))}
        for t in catalog.get("tools", [])
    }
    operations = {
        o["id"]: {"required_server_permission": o["required_server_permission"],
                  "delegated": bool(o["delegated"])}
        for o in catalog.get("operations", [])
    }
    return tools, operations


def _check_kind(kind: str, live: dict, register: dict, baseline: dict, facts: tuple,
                errors: list[str]) -> int:
    awaiting = 0
    for name in sorted(set(live) - set(register)):
        errors.append(f"{kind} {name} is in the catalog but has no review entry in {REGISTER.name}")
    for name in sorted(set(register) - set(live)):
        errors.append(f"{kind} {name} has a review entry but is no longer in the catalog")
    for name in sorted(set(live) & set(register)):
        entry = register[name] or {}
        recorded = {f: (sorted(entry.get(f) or []) if f == "caller_classes" else entry.get(f)) for f in facts}
        if recorded != live[name]:
            errors.append(f"{kind} {name}: review entry says {recorded}, the catalog says {live[name]}; "
                          "review the change, update the entry and mark it reviewed")
        review = entry.get("review")
        if review == "baseline":
            if baseline.get(name) != recorded:
                errors.append(f"{kind} {name} is marked baseline but is not in the frozen baseline as recorded; "
                              "a new or changed entry must be marked reviewed")
            awaiting += 1
        elif review == "reviewed":
            if not entry.get("reviewed_by"):
                errors.append(f"{kind} {name} is marked reviewed without reviewed_by")
            try:
                dt.date.fromisoformat(str(entry.get("reviewed_at")))
            except ValueError:
                errors.append(f"{kind} {name} is marked reviewed without a reviewed_at date")
        else:
            errors.append(f"{kind} {name}: review must be baseline or reviewed, not {review!r}")
    return awaiting


def check(catalog: dict, register: dict, baseline_text: str) -> tuple[list[str], dict]:
    errors: list[str] = []
    if hashlib.sha256(baseline_text.encode("utf-8")).hexdigest() != BASELINE_SHA256:
        errors.append(f"{BASELINE.name} does not match its pinned digest; the baseline is frozen")
    baseline = json.loads(baseline_text)
    tools, operations = catalog_facts(catalog)
    for name, t in tools.items():
        if not t["read_only"] and DELEGATED_CLASS in t["caller_classes"]:
            errors.append(f"tool {name} can write and is offered to {DELEGATED_CLASS} callers")
    stats = {
        "tools": len(tools),
        "operations": len(operations),
        "tools_awaiting_review": _check_kind("tool", tools, register.get("tools") or {},
                                             baseline.get("tools", {}), TOOL_FACTS, errors),
        "operations_awaiting_review": _check_kind("operation", operations, register.get("operations") or {},
                                                  baseline.get("operations", {}), OPERATION_FACTS, errors),
        "write_tools_awaiting_review": sorted(
            n for n, t in tools.items()
            if not t["read_only"] and ((register.get("tools") or {}).get(n) or {}).get("review") != "reviewed"),
    }
    return errors, stats


def main() -> int:
    errors, stats = check(json.loads(CATALOG.read_text()), yaml.safe_load(REGISTER.read_text()) or {},
                          BASELINE.read_text())
    if errors:
        print("agent operation review: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"agent operation review: OK ({stats['tools']} tools, {stats['operations']} operations; "
          f"awaiting a person's review: {stats['tools_awaiting_review']} tools, "
          f"{stats['operations_awaiting_review']} operations, write tools: "
          f"{', '.join(stats['write_tools_awaiting_review']) or 'none'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
