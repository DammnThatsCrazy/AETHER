#!/usr/bin/env python3
"""Every switch in ``config/agent_switches.yaml`` is real, and no release profile sets a combination that cannot work."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("staging", "production")
PARTS = {"collection", "enrichment", "resolution", "reads", "accounting"}
REQUIRED = ("setting", "part", "owner", "where", "permission", "makes")


def switched_on(profile: dict[str, Any]) -> set[str]:
    return set(((profile.get("runtime") or {}).get("flags") or {}).get("on") or [])


def check(switches: dict[str, dict[str, Any]], settings: Any, profiles: dict[str, set[str]], root: Path = ROOT) -> list[str]:
    errors = []
    for name, row in switches.items():
        errors += [f"{name}: says no {key}" for key in REQUIRED if not row.get(key)]
        if row.get("part") not in PARTS or row.get("where") not in ("any", "development"):
            errors.append(f"{name}: unknown part or place")
        section, _, attribute = str(row.get("setting")).partition(".")
        owner = getattr(settings, section, None)
        field = getattr(type(owner), "__dataclass_fields__", {}).get(attribute)
        if field is None:
            errors.append(f"{name}: settings.{row.get('setting')} does not exist")
        errors += [f"{name}: needs unknown switch {need}" for need in row.get("needs") or [] if need not in switches]
        if "effect" in (row.get("makes") or {}) and not (row.get("test") and (root / row["test"]).is_file()):
            errors.append(f"{name}: an effect needs an existing test file")
    for profile, on in profiles.items():
        for name in sorted(on & set(switches)):
            if switches[name].get("where") == "development":
                errors.append(f"{profile}: {name} is for development only")
            errors += [f"{profile}: {name} is on but {need} is off, so it does nothing"
                       for need in switches[name].get("needs") or [] if need not in on]
    return errors


def load() -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    switches = yaml.safe_load((ROOT / "config/agent_switches.yaml").read_text(encoding="utf-8"))["switches"]
    profiles = {p: switched_on(yaml.safe_load((ROOT / f"config/release/feature_flags/{p}.yaml").read_text(encoding="utf-8")))
                for p in PROFILES}
    return switches, profiles


def main() -> int:
    sys.path.insert(0, str(ROOT / "services/api"))
    from config.settings import settings

    switches, profiles = load()
    errors = check(switches, settings, profiles)
    for error in errors:
        print(f"ERROR: {error}")
    if not errors:
        print(f"agent switches: {len(switches)}, all known and usable in {', '.join(profiles)}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
