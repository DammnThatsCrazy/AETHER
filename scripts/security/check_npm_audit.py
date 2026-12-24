#!/usr/bin/env python3
"""Fail on critical npm advisories in production dependencies (PC-11).

Runs ``npm audit --omit=dev --json`` and fails when a CRITICAL advisory is not
covered by an unexpired entry in config/dependency_audit_exceptions.yaml.
High-severity advisories are reported, not failed (the release gate's policy).

Usage: python scripts/security/check_npm_audit.py [--audit-json FILE]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
EXCEPTIONS = "config/dependency_audit_exceptions.yaml"


def _ghsa(via: Any) -> str | None:
    if isinstance(via, dict):
        return str(via.get("url", "")).rsplit("/", 1)[-1] or None
    return None


def evaluate(audit: dict, exceptions: list[dict], today: date) -> tuple[list[str], list[str]]:
    errors, notes = [], []
    # npm prints its own failures as JSON too (an "error" object, no report).
    # That is not an audit with nothing found: refuse it.
    if not isinstance(audit, dict) or audit.get("error") or not isinstance(audit.get("vulnerabilities"), dict):
        detail = audit.get("error") if isinstance(audit, dict) else None
        if isinstance(detail, dict):
            detail = detail.get("summary") or detail.get("code")
        return [f"npm audit returned no report{f': {detail}' if detail else ''}"], notes
    live = {}
    for exc in exceptions:
        expires = date.fromisoformat(str(exc["expires"]))
        if expires < today:
            errors.append(f"{EXCEPTIONS}: exception for {exc['package']} expired on {expires}")
            continue
        live[exc["package"]] = set(exc.get("advisories") or [])
    for name, vuln in sorted((audit.get("vulnerabilities") or {}).items()):
        severity = vuln.get("severity")
        if severity == "high":
            notes.append(f"high: {name}")
        if severity != "critical":
            continue
        advisories = {a for a in (_ghsa(v) for v in vuln.get("via") or []) if a}
        if not advisories:
            continue  # reached only through another package; that package is checked itself
        uncovered = advisories - live.get(name, set())
        if uncovered:
            errors.append(f"critical: {name} {sorted(uncovered)} is not covered by {EXCEPTIONS}")
    return errors, notes


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit-json", type=Path)
    args = parser.parse_args()
    if args.audit_json:
        audit = json.loads(args.audit_json.read_text())
    else:
        run = subprocess.run(["npm", "audit", "--omit=dev", "--json"], cwd=ROOT,
                             capture_output=True, text=True, check=False)
        try:
            audit = json.loads(run.stdout)
        except ValueError:
            print(f"npm audit did not return JSON: {run.stderr.strip()[:300]}", file=sys.stderr)
            return 1
    exceptions = (yaml.safe_load((ROOT / EXCEPTIONS).read_text()) or {}).get("exceptions") or []
    errors, notes = evaluate(audit, exceptions, date.today())
    if notes:
        print(f"npm audit: {len(notes)} high-severity advisories (advisory, tracked)")
    if errors:
        print("npm audit: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("npm audit: no uncovered critical advisories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
