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
  7. Data boundaries ("fences"): every data category in the signal-use matrix
     has a declared floor fence, and the fence derived from the matrix flags is
     at least as protective as that floor. Loosening a category (for example,
     allowing model training on wallet data) fails until the floor is changed
     on purpose.
  8. Compliance posture uses only the allowed posture states; "compliant" and
     "certified" can never appear.

Usage:
  python scripts/validate_governance_domains.py
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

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


FORBIDDEN_POSTURE_WORDS = ("compliant", "certified", "authorized", "assessed_pass")


def derive_fence(signal: dict[str, Any]) -> str:
    """Effective fence of one signal-use row, from its existing flags."""
    if not signal.get("allow_profile360", False):
        return "vault"
    if signal.get("allow_model_training", False):
        return "picket"
    if signal.get("allow_identity_linking", False) or signal.get("allow_graph_projection", False):
        return "wrought_iron"
    return "electric"


def _validate_boundaries(root: Path, reg: dict[str, Any], errors: list[str]) -> None:
    bounds = reg.get("data_boundaries") or {}
    fences = {f.get("id"): f.get("rank") for f in bounds.get("fences", [])}
    if set(fences) != {"vault", "electric", "wrought_iron", "picket"}:
        errors.append("data_boundaries.fences must be exactly vault, electric, wrought_iron, picket")
        return
    if not fences["vault"] > fences["electric"] > fences["wrought_iron"] > fences["picket"]:
        errors.append("fence ranks must order vault > electric > wrought_iron > picket")
    floors = bounds.get("category_floors") or {}
    for cat, fence in floors.items():
        if fence not in fences:
            errors.append(f"category floor {cat}: unknown fence {fence!r}")
    matrix_rel = bounds.get("signal_use_matrix", "")
    try:
        matrix = json.loads((root / matrix_rel).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"data_boundaries: cannot read {matrix_rel} ({exc})")
        return
    seen: set[str] = set()
    for sig in matrix.get("signals", []):
        cat = sig.get("data_category")
        seen.add(cat)
        floor = floors.get(cat)
        if floor is None:
            errors.append(f"data category {cat!r} ({sig.get('signal_type')}) has no fence floor")
            continue
        effective = derive_fence(sig)
        if floor in fences and fences[effective] < fences[floor]:
            errors.append(
                f"signal {sig.get('signal_type')} ({cat}) is behind a {effective} fence, "
                f"looser than its {floor} floor"
            )
    for cat in floors:
        if cat not in seen:
            errors.append(f"category floor {cat}: no such data category in {matrix_rel}")


def _validate_posture(reg: dict[str, Any], errors: list[str]) -> None:
    states = reg.get("posture_states") or []
    for state in states:
        if any(word in str(state) for word in FORBIDDEN_POSTURE_WORDS):
            errors.append(f"posture state {state!r} may not claim compliance or certification")
    for row in reg.get("compliance_posture") or []:
        if row.get("state") not in states:
            errors.append(f"posture {row.get('framework')}: unknown state {row.get('state')!r}")
        extra = set(row) - {"framework", "state", "note"}
        if extra:
            # A comma inside an unquoted flow-mapping note splits it into keys.
            errors.append(f"posture {row.get('framework')}: unexpected keys {sorted(extra)} (quote the note)")


def validate(root: Path = ROOT, *, now: Optional[datetime] = None) -> list[str]:
    errors: list[str] = []
    now = now or datetime.now(timezone.utc)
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

    catalog_controls = {c.get("control_id"): c for c in catalog.get("controls", []) or []}
    _validate_assurance(root, reg, catalog_controls, catalog_path, errors)
    _validate_freshness(root, reg, catalog_controls, catalog_path, now, errors)
    _validate_sensitive_operations(root, reg, errors)
    _validate_policies_and_records(root, reg, now, errors)

    for legacy in reg.get("legacy_inventories", []):
        rel = legacy.get("path", "")
        mapping = legacy.get("control_domains") or {}
        if legacy.get("status") == "folded":
            # Folded into the catalog: the controls must live there now, with the
            # same domains, and the legacy file must not hold its own copy again.
            for cid, domains in mapping.items():
                control = catalog_controls.get(cid)
                if control is None:
                    errors.append(f"legacy inventory {rel}: folded control {cid} is not in {catalog_path}")
                    continue
                if control.get("legacy_source") != rel:
                    errors.append(f"{catalog_path}:{cid}: legacy_source must be {rel}")
                if sorted(control.get("governance_domains") or []) != sorted(domains):
                    errors.append(f"{catalog_path}:{cid}: governance_domains differ from the folded mapping")
            try:
                if _legacy_controls(root, rel):
                    errors.append(f"legacy inventory {rel}: folded, but still defines CONTROLS")
            except Exception:  # noqa: BLE001 - a view that cannot be imported holds no copy
                pass
            continue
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

    _validate_boundaries(root, reg, errors)
    _validate_posture(reg, errors)
    return errors


_GDPR_ARTICLE = re.compile(r"Art\. \d{1,2}(\(\d\)(\([a-f]\))?)?")


def _validate_freshness(
    root: Path, reg: dict[str, Any], controls: dict[str, dict], catalog_path: str,
    now: datetime, errors: list[str],
) -> None:
    """PC-13: evidence marked current must be younger than its frequency allows."""
    rule = reg.get("evidence_freshness") or {}
    limits = rule.get("max_age_days") or {}
    if not limits:
        errors.append(f"{REGISTRY}: evidence_freshness.max_age_days is required")
        return
    recorder = rule.get("recorder")
    if not recorder or not (root / recorder).exists():
        errors.append(f"{REGISTRY}: evidence_freshness.recorder missing: {recorder}")
    for cid, control in controls.items():
        where = f"{catalog_path}:{cid}"
        frequency = control.get("frequency")
        if frequency not in limits:
            errors.append(f"{where}: frequency {frequency!r} has no evidence max age in {REGISTRY}")
            continue
        if (control.get("assurance") or {}).get("evidence") != "current":
            continue
        raw = control.get("last_evidence_at")
        try:
            at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if at.tzinfo is None:
                raise ValueError("no timezone")
        except ValueError:
            errors.append(f"{where}: last_evidence_at {raw!r} is not a timezone-qualified ISO time")
            continue
        if at > now:
            errors.append(f"{where}: last_evidence_at is in the future")
        elif (now - at).days > int(limits[frequency]):
            errors.append(
                f"{where}: evidence is {(now - at).days} days old (limit {limits[frequency]} for "
                f"{frequency}); record it again or set assurance.evidence to stale"
            )


def operational_record_state(record: dict[str, Any], now: datetime) -> str:
    """never | current | overdue, from last_performed and cadence_days."""
    raw = record.get("last_performed")
    if not raw:
        return "never"
    at = datetime.fromisoformat(str(raw)).replace(tzinfo=timezone.utc)
    return "overdue" if (now - at).days > int(record["cadence_days"]) else "current"


def _validate_policies_and_records(root: Path, reg: dict[str, Any], now: datetime, errors: list[str]) -> None:
    for policy in reg.get("policies") or []:
        where = f"{REGISTRY}: policy {policy.get('id')}"
        path = root / str(policy.get("path", ""))
        if not path.exists():
            errors.append(f"{where}: file missing: {policy.get('path')}")
            continue
        status = policy.get("status")
        if status not in ("draft", "adopted"):
            errors.append(f"{where}: status must be draft or adopted")
        draft_banner = "**DRAFT. Not adopted.**" in path.read_text(encoding="utf-8")
        if status == "draft" and not draft_banner:
            errors.append(f"{where}: a draft policy must keep its DRAFT banner")
        if status == "adopted":
            if not (policy.get("adopted_by") and policy.get("adopted_at")):
                errors.append(f"{where}: an adopted policy needs adopted_by and adopted_at")
            if draft_banner:
                errors.append(f"{where}: adopted, but the file still says DRAFT")
    for record in reg.get("operational_records") or []:
        where = f"{REGISTRY}: operational record {record.get('id')}"
        if not isinstance(record.get("cadence_days"), int) or record["cadence_days"] < 1:
            errors.append(f"{where}: cadence_days must be a positive number")
            continue
        raw = record.get("last_performed")
        if raw is None:
            if record.get("evidence"):
                errors.append(f"{where}: evidence without last_performed")
            continue
        try:
            at = datetime.fromisoformat(str(raw)).replace(tzinfo=timezone.utc)
        except ValueError:
            errors.append(f"{where}: last_performed must be YYYY-MM-DD")
            continue
        if at > now:
            errors.append(f"{where}: last_performed is in the future")
        if not record.get("evidence"):
            errors.append(f"{where}: performed, but no evidence location")


def _code_set(root: Path, rel: str, name: str) -> Optional[set[str]]:
    """The string members of a module-level frozenset/set literal, read with ast."""
    import ast

    try:
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        targets = [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        if name not in targets or node.value is None:
            continue
        value = node.value
        if isinstance(value, ast.Call) and value.args:
            value = value.args[0]
        if isinstance(value, (ast.Set, ast.List, ast.Tuple)):
            return {e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return None


def _validate_sensitive_operations(root: Path, reg: dict[str, Any], errors: list[str]) -> None:
    """PC-13: the enumerated sensitive operations match each engine's code set."""
    ops = reg.get("sensitive_operations") or {}
    for engine in ("data_use", "access"):
        entry = ops.get(engine) or {}
        where = f"{REGISTRY}: sensitive_operations.{engine}"
        found = _code_set(root, str(entry.get("source", "")), str(entry.get("code_set", "")))
        if found is None:
            errors.append(f"{where}: cannot read {entry.get('code_set')} from {entry.get('source')}")
            continue
        listed = set(entry.get("operations") or [])
        for op in sorted(found - listed):
            errors.append(f"{where}: {op} is sensitive in code but not listed")
        for op in sorted(listed - found):
            errors.append(f"{where}: {op} is listed but no longer sensitive in code")


def _validate_assurance(
    root: Path, reg: dict[str, Any], controls: dict[str, dict], catalog_path: str, errors: list[str]
) -> None:
    """Every control states its assurance honestly, consistent with its status."""
    dims = reg.get("assurance_dimensions") or {}
    for cid, control in controls.items():
        where = f"{catalog_path}:{cid}"
        a = control.get("assurance")
        if not isinstance(a, dict):
            errors.append(f"{where}: no assurance block")
            continue
        if set(a) != set(dims):
            errors.append(f"{where}: assurance must state exactly {sorted(dims)}")
            continue
        for dim, value in a.items():
            if value not in (dims.get(dim) or []):
                errors.append(f"{where}: assurance.{dim} {value!r} is not one of {dims.get(dim)}")
        if a.get("assessment") == "externally_assessed":
            errors.append(f"{where}: externally_assessed can never be set from inside the repository")
        status = control.get("status")
        for dim, value in ((reg.get("legacy_status_projection") or {}).get(status) or {}).items():
            if dim == "design":
                ok = (a.get(dim) == "missing") == (value == "missing")
            else:
                ok = a.get(dim) == value
            if not ok:
                errors.append(f"{where}: status {status} needs assurance.{dim} {value}")
        if status == "designed" and a.get("implementation") == "implemented":
            errors.append(f"{where}: status designed cannot claim implementation implemented")
        if a.get("verification") in ("ci", "live"):
            validator = control.get("validator")
            if not validator:
                errors.append(f"{where}: verification {a['verification']} needs a validator")
            else:
                for token in str(validator).split():
                    if "/" in token and not (root / token).exists():
                        errors.append(f"{where}: validator path missing: {token}")
        gdpr = control.get("gdpr_article_mapping")
        if not isinstance(gdpr, list):
            errors.append(f"{where}: gdpr_article_mapping must be a list (empty when none applies)")
        else:
            for article in gdpr:
                if not _GDPR_ARTICLE.fullmatch(str(article)):
                    errors.append(f"{where}: gdpr_article_mapping entry {article!r} is not 'Art. N' form")
        if a.get("evidence") == "current":
            refs = control.get("evidence_refs") or []
            if not refs or not control.get("last_evidence_at"):
                errors.append(f"{where}: evidence current needs evidence_refs and last_evidence_at")
            for ref in refs:
                if not (root / str(ref)).exists():
                    errors.append(f"{where}: evidence_ref missing: {ref}")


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
