#!/usr/bin/env python3
"""Every backend module that touches agents' recorded facts says whose work it shows.

``config/agent_fact_readers.yaml`` is the list. A module that reads the facts and is not on it,
a listed module that no longer does, an unknown answer, or an answer with no existing test file
fails validation.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config/agent_fact_readers.yaml"
SOURCE = "services/api"
TOUCHES = re.compile(r"silver_agent_execution_facts|\bagent\.behavior_read_model\b|\bload_(?:behavior_inputs|window_facts|own_history)\b")
ANSWERS = {"one_person", "whole_agent", "technical", "name_only", "writes"}
_SKIP = {"tests", "alembic", "__pycache__"}


def modules_touching_facts(root: Path) -> set[str]:
    found = set()
    for path in (root / SOURCE).rglob("*.py"):
        relative = path.relative_to(root)
        if not _SKIP & set(relative.parts) and TOUCHES.search(path.read_text(encoding="utf-8")):
            found.add(relative.as_posix())
    return found


def validate(root: Path = ROOT, registry: Path = REGISTRY) -> list[str]:
    document = yaml.safe_load(registry.read_text(encoding="utf-8"))
    listed = document.get("readers") or {}
    found = modules_touching_facts(root)
    errors = [f"{m}: reads agent facts but is not in {registry.name}; say whose work it shows" for m in found - set(listed)]
    errors += [f"{m}: listed, but it no longer touches agent facts; remove the row" for m in set(listed) - found]
    for module, row in listed.items():
        answer = row.get("answer")
        if not row.get("owner"):
            errors.append(f"{module}: names no owner")
        if answer not in ANSWERS:
            errors.append(f"{module}: unknown answer {answer!r}")
        elif answer != "name_only" and not (row.get("test") and (root / row["test"]).is_file()):
            errors.append(f"{module}: needs an existing test file, has {row.get('test')!r}")
    return sorted(errors)


def main() -> int:
    errors = validate()
    for error in errors:
        print(f"ERROR: {error}")
    if not errors:
        print(f"agent fact readers: {len(modules_touching_facts(ROOT))} modules, all answered")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
