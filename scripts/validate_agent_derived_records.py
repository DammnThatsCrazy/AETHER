#!/usr/bin/env python3
"""Every table that holds agents' records says whether it is made from their events, and how it catches up.

``config/agent_derived_records.yaml`` is the list; ``config/storage_policies.yaml`` names every table there is. A table
on no list, on two, or gone, an entry without a way to catch up or a test, or a lookup that is not listed fails.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config/agent_derived_records.yaml"
LOOKUP = ROOT / "services/api/actions/agent/event_effects.py"
AGENT_TABLE = re.compile(r"(agent|principal_agent|silver_agent|gold_agent|risk|work_evidence)_")
RENEWED = {"on_arrival", "daily_job", "reconcile", "recheck", "on_change", "never"}


def validate(root: Path = ROOT, registry: Path = REGISTRY) -> list[str]:
    tables = {row["resource_type"] for row in yaml.safe_load((root / "config/storage_policies.yaml").read_text())["policies"]}
    document = yaml.safe_load(registry.read_text(encoding="utf-8"))
    made = document["made_from_events"]
    listed = Counter([*made, *document["inputs"], *document["neither"]])
    errors = [f"{t}: holds agents' records but is not in {registry.name}; say whether it is made from events"
              for t in tables if AGENT_TABLE.match(t) and t not in listed]
    errors += [f"{t}: listed, but no such table has a storage policy" for t in listed if t not in tables]
    errors += [f"{t}: listed {n} times" for t, n in listed.items() if n > 1]
    for table, row in made.items():
        if row.get("renewed") not in RENEWED:
            errors.append(f"{table}: unknown way to catch up {row.get('renewed')!r}")
        if not row.get("test") or not (root / row["test"]).is_file():
            errors.append(f"{table}: needs an existing test file, has {row.get('test')!r}")
    source = LOOKUP.read_text(encoding="utf-8")
    looked_up = set(re.findall(r'^    "(\w+)": _', source, re.M)) | {"silver_agent_execution_facts"}
    said = {table for table, row in made.items() if row.get("looked_up")}
    errors += [f"{t}: the list and event_effects.py disagree on whether it is looked up" for t in looked_up ^ said]
    return sorted(errors)


def main() -> int:
    errors = validate()
    for error in errors:
        print(f"ERROR: {error}")
    if not errors:
        print("agent derived records: every table is listed once")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
