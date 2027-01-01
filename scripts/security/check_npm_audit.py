#!/usr/bin/env python3
"""Fail on new critical or high npm advisories in production dependencies (PC-11).

Runs ``npm audit --omit=dev --json`` and fails when

- a CRITICAL advisory is not covered by an unexpired entry in ``exceptions``;
- a HIGH advisory is covered neither by ``exceptions`` nor by ``known_high``,
  the ratchet of high advisories recorded when it started (so a new one fails);
- a ``known_high`` entry is past its review_by date.

Entries npm no longer reports are printed so they can be removed. All of it is
in config/dependency_audit_exceptions.yaml.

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


def _known_high(entries: list[dict], today: date, errors: list[str]) -> dict[str, set[str]]:
    known: dict[str, set[str]] = {}
    for entry in entries:
        review_by = date.fromisoformat(str(entry["review_by"]))
        if review_by < today:
            errors.append(f"{EXCEPTIONS}: known_high {entry['package']} was due for triage on {review_by}; "
                          "fix it or accept it in exceptions with a reason")
            continue
        known.setdefault(entry["package"], set()).update(entry.get("advisories") or [])
    return known


def evaluate(audit: dict, exceptions: list[dict], today: date,
             known_high: list[dict] | None = None) -> tuple[list[str], list[str]]:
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
    known = _known_high(known_high or [], today, errors)
    seen_high: dict[str, set[str]] = {}
    for name, vuln in sorted((audit.get("vulnerabilities") or {}).items()):
        severity = vuln.get("severity")
        if severity not in ("critical", "high"):
            continue
        advisories = {a for a in (_ghsa(v) for v in vuln.get("via") or []) if a}
        if severity == "high":
            notes.append(f"high: {name}")
        if not advisories:
            continue  # reached only through another package; that package is checked itself
        covered = live.get(name, set())
        if severity == "high":
            seen_high[name] = advisories
            covered = covered | known.get(name, set())
        uncovered = advisories - covered
        if uncovered:
            where = "exceptions" if severity == "critical" else "exceptions or known_high"
            errors.append(f"{severity}: {name} {sorted(uncovered)} is not covered by {where} in {EXCEPTIONS}")
    for name, advisories in sorted(known.items()):
        gone = advisories - seen_high.get(name, set())
        if gone:
            notes.append(f"no longer reported, remove from known_high: {name} {sorted(gone)}")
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
    config = yaml.safe_load((ROOT / EXCEPTIONS).read_text()) or {}
    errors, notes = evaluate(audit, config.get("exceptions") or [], date.today(),
                             config.get("known_high") or [])
    highs = [n for n in notes if n.startswith("high: ")]
    print(f"npm audit: {len(highs)} high-severity advisories, all recorded in known_high or exceptions"
          if not errors else f"npm audit: {len(highs)} high-severity advisories")
    for note in notes:
        if not note.startswith("high: "):
            print(f"  note: {note}")
    if errors:
        print("npm audit: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("npm audit: no uncovered critical or high advisories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
