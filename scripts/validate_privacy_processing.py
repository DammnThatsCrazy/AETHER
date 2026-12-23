#!/usr/bin/env python3
"""Validate config/privacy_processing.yaml against the repository (fail closed).

Checks:
  1. Every evidence path exists, and an activation_setting appears in its evidence.
  2. Region and transfer mechanism are a value or `unconfirmed`; owner_confirmed
     true needs confirmed_at and confirmed_by.
  3. Every consent-registry purpose (the processor activities) has data
     categories, a retention period and an erasure scope.
  4. Every watched third-party SDK the backend imports (outside tests) is
     claimed by a subprocessor or a tenant-configured connector. A new vendor
     SDK cannot ship without a register entry.
  5. No text claims compliance or certification.

Usage: python scripts/validate_privacy_processing.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTER = "config/privacy_processing.yaml"
BACKEND = "services/api"
FORBIDDEN = re.compile(r"\b(gdpr[- ]compliant|soc ?2[- ]compliant|certified|we are compliant)\b", re.I)
ACTIVATIONS = {"always", "when_configured", "when_enabled"}
PERSONAL = {"yes", "no", "conditional"}
_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)


def backend_imports(root: Path) -> dict[str, set[str]]:
    """{top-level module: {files}} for backend production code."""
    found: dict[str, set[str]] = {}
    for path in (root / BACKEND).rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if "/tests/" in rel or path.name.startswith("test_") or "/__pycache__/" in rel:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for module in _IMPORT.findall(text):
            found.setdefault(module, set()).add(rel)
    return found


def validate(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    reg: dict[str, Any] = yaml.safe_load((root / REGISTER).read_text(encoding="utf-8")) or {}

    for key in ("disclaimer", "roles", "processor_activities_source", "subprocessors",
                "tenant_configured_connectors", "watched_sdk_modules"):
        if key not in reg:
            errors.append(f"{REGISTER}: missing {key}")
    if errors:
        return errors

    claimed: dict[str, str] = {}

    def _evidence(owner: str, entry: dict) -> list[str]:
        paths = entry.get("evidence") or []
        if not paths:
            errors.append(f"{owner}: no evidence")
        for rel in paths:
            if not (root / rel).exists():
                errors.append(f"{owner}: evidence path missing: {rel}")
        return paths

    def _claim(owner: str, entry: dict) -> None:
        for module in entry.get("sdk_modules") or []:
            if module in claimed:
                errors.append(f"{owner}: sdk module {module} already claimed by {claimed[module]}")
            claimed[module] = owner

    ids: set[str] = set()
    for sp in reg.get("subprocessors") or []:
        owner = f"subprocessor {sp.get('id')}"
        if sp.get("id") in ids:
            errors.append(f"{owner}: duplicate id")
        ids.add(sp.get("id"))
        for field in ("name", "service", "purpose"):
            if not sp.get(field):
                errors.append(f"{owner}: no {field}")
        if sp.get("personal_data") not in PERSONAL:
            errors.append(f"{owner}: personal_data must be one of {sorted(PERSONAL)}")
        if sp.get("activation") not in ACTIVATIONS:
            errors.append(f"{owner}: activation must be one of {sorted(ACTIVATIONS)}")
        for field in ("region", "transfer_mechanism"):
            if not sp.get(field):
                errors.append(f"{owner}: {field} must be a value or 'unconfirmed'")
        if sp.get("owner_confirmed") is True and not (sp.get("confirmed_at") and sp.get("confirmed_by")):
            errors.append(f"{owner}: owner_confirmed needs confirmed_at and confirmed_by")
        if sp.get("owner_confirmed") is not True and (
            sp.get("region") != "unconfirmed" or sp.get("transfer_mechanism") != "unconfirmed"
        ):
            errors.append(f"{owner}: region and transfer_mechanism stay 'unconfirmed' until owner_confirmed")
        paths = _evidence(owner, sp)
        setting = sp.get("activation_setting")
        if sp.get("activation") != "always":
            if not setting:
                errors.append(f"{owner}: a conditional activation needs activation_setting")
            elif not any(
                (root / p).is_file() and setting in (root / p).read_text(encoding="utf-8", errors="ignore")
                for p in paths
            ):
                errors.append(f"{owner}: activation_setting {setting} not found in its evidence")
        _claim(owner, sp)

    for conn in reg.get("tenant_configured_connectors") or []:
        owner = f"tenant connector {conn.get('id')}"
        _evidence(owner, conn)
        _claim(owner, conn)

    for act in reg.get("controller_activities") or []:
        owner = f"controller activity {act.get('id')}"
        for field in ("purpose", "data_subjects", "personal_data", "lawful_basis", "retention"):
            if not act.get(field):
                errors.append(f"{owner}: no {field}")
        _evidence(owner, act)

    source = reg["processor_activities_source"]
    try:
        purposes = json.loads((root / source).read_text(encoding="utf-8")).get("purposes") or []
    except (OSError, ValueError) as exc:
        errors.append(f"{source}: cannot read ({exc})")
        purposes = []
    if not purposes:
        errors.append(f"{source}: no purposes")
    for p in purposes:
        key = p.get("key", "?")
        if not p.get("dataCategories"):
            errors.append(f"processor activity {key}: no data categories")
        if not isinstance(p.get("retentionDays"), int):
            errors.append(f"processor activity {key}: no retention period")
        if not p.get("dsrDeleteScope"):
            errors.append(f"processor activity {key}: no erasure scope")

    for item in reg.get("open_items") or []:
        if not isinstance(item, str):
            errors.append(f"{REGISTER}: open item is not plain text (quote it): {item!r}")

    watched = set(reg.get("watched_sdk_modules") or [])
    for module, files in sorted(backend_imports(root).items()):
        if module in watched and module not in claimed:
            errors.append(
                f"backend imports {module} ({sorted(files)[0]}) but no subprocessor or tenant "
                f"connector claims it in {REGISTER}"
            )

    text = (root / REGISTER).read_text(encoding="utf-8")
    for match in FORBIDDEN.finditer(text):
        errors.append(f"{REGISTER}: claims '{match.group(0)}'")
    return errors


def main() -> int:
    errors = validate()
    if errors:
        print("privacy processing register: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("privacy processing register: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
