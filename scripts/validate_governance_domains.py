#!/usr/bin/env python3
"""Fail-closed validator for the Universal Governance & Assurance registry.

Checks config/governance_domains.yaml against itself and against the control
registries it governs:

  1. Exactly the twenty domains GOV-01..GOV-20, eight layers L1..L8, and the
     assurance levels A0..A5, each unique.
  2. Every `existing_authorities` and `inventory_sources` path exists, so the
     map cannot silently point at moved code.
  3. Invariants, work packages, overlays, and legacy control maps reference only
     known domains.
  4. A5 is never repository-settable.
  5. Every control in config/control_catalog.yaml declares at least one known
     `governance_domains` entry, and no catalog status is outside the legacy
     status projection.
  6. Every control in a legacy inventory maps to a domain, and every legacy
     control's evidence path exists (INV-EVIDENCE-INTEGRITY: missing evidence
     cannot sit behind an "implemented" claim).

Usage:
  python scripts/validate_governance_domains.py
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = "config/governance_domains.yaml"

EXPECTED_DOMAINS = [f"GOV-{n:02d}" for n in range(1, 21)]
EXPECTED_LAYERS = [f"L{n}" for n in range(1, 9)]
EXPECTED_LEVELS = [f"A{n}" for n in range(0, 6)]
EXPECTED_DIMENSIONS = {
    "design", "implementation", "integration", "enforcement",
    "verification", "evidence", "assessment",
}


def _load_yaml(root: Path, rel: str) -> Any:
    with (root / rel).open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _ids(rows: list[dict[str, Any]], errors: list[str], label: str) -> list[str]:
    ids = [str(r.get("id")) for r in rows or []]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        errors.append(f"{label}: duplicate ids {dupes}")
    return ids


def _legacy_controls(root: Path, rel: str) -> dict[str, str]:
    """Return {control_id: evidence_path} from a legacy python inventory."""
    spec = importlib.util.spec_from_file_location("_legacy_inventory", root / rel)
    if spec is None or spec.loader is None:
        raise ImportError(rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {c[0]: c[2] for c in getattr(module, "CONTROLS", [])}


def validate(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    reg = _load_yaml(root, REGISTRY) or {}

    domains = _ids(reg.get("domains", []), errors, "domains")
    if domains != EXPECTED_DOMAINS:
        errors.append(f"domains must be exactly {EXPECTED_DOMAINS[0]}..{EXPECTED_DOMAINS[-1]} in order")
    known = set(domains)

    if _ids(reg.get("layers", []), errors, "layers") != EXPECTED_LAYERS:
        errors.append("layers must be exactly L1..L8 in order")

    levels = reg.get("assurance_levels", [])
    if _ids(levels, errors, "assurance_levels") != EXPECTED_LEVELS:
        errors.append("assurance_levels must be exactly A0..A5 in order")
    for lvl in levels:
        if lvl.get("id") == "A5" and lvl.get("repo_settable", True) is not False:
            errors.append("A5 must declare repo_settable: false")

    if set((reg.get("assurance_dimensions") or {}).keys()) != EXPECTED_DIMENSIONS:
        errors.append(f"assurance_dimensions must be exactly {sorted(EXPECTED_DIMENSIONS)}")

    for dom in reg.get("domains", []):
        if not dom.get("existing_authorities"):
            errors.append(f"{dom.get('id')}: no existing_authorities")
        for path in dom.get("existing_authorities") or []:
            if not (root / path).exists():
                errors.append(f"{dom.get('id')}: authority path missing: {path}")

    for src in reg.get("inventory_sources", []):
        for path in src.get("sources") or []:
            if not (root / path).exists():
                errors.append(f"inventory {src.get('inventory')}: source missing: {path}")

    def _check_refs(owner: str, refs: list[str] | None) -> None:
        if not refs:
            errors.append(f"{owner}: no domains")
        for ref in refs or []:
            if ref not in known:
                errors.append(f"{owner}: unknown domain {ref}")

    for inv in reg.get("invariants", []):
        _check_refs(f"invariant {inv.get('id')}", inv.get("domains"))
    for wp in reg.get("work_packages", []):
        _check_refs(f"work package {wp.get('id')}", wp.get("domains"))
    for ov in reg.get("assurance_overlays", []):
        _check_refs(f"overlay {ov.get('id')}", ov.get("domains"))
    _ids(reg.get("invariants", []), errors, "invariants")
    _ids(reg.get("work_packages", []), errors, "work_packages")

    # Catalog controls must be tagged with known domains.
    projection = set((reg.get("legacy_status_projection") or {}).keys())
    catalog_path = reg.get("control_registry", "config/control_catalog.yaml")
    catalog = _load_yaml(root, catalog_path) or {}
    for control in catalog.get("controls", []) or []:
        cid = control.get("control_id", "?")
        _check_refs(f"{catalog_path}:{cid}", control.get("governance_domains"))
        status = control.get("status")
        if status not in projection:
            errors.append(f"{catalog_path}:{cid}: status {status!r} has no legacy_status_projection")

    for legacy in reg.get("legacy_inventories", []):
        rel = legacy.get("path", "")
        mapping = legacy.get("control_domains") or {}
        try:
            controls = _legacy_controls(root, rel)
        except Exception as exc:  # noqa: BLE001 - report any import failure
            errors.append(f"legacy inventory {rel}: cannot load ({exc})")
            continue
        for cid, evidence in controls.items():
            if cid not in mapping:
                errors.append(f"legacy inventory {rel}: control {cid} has no domain mapping")
            else:
                _check_refs(f"legacy {cid}", mapping[cid])
            if not (root / evidence).exists():
                errors.append(f"legacy inventory {rel}: {cid} evidence path missing: {evidence}")
        for cid in mapping:
            if cid not in controls:
                errors.append(f"legacy inventory {rel}: mapped control {cid} no longer exists")

    return errors


def main() -> int:
    errors = validate()
    if errors:
        print("governance domains: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("governance domains: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
