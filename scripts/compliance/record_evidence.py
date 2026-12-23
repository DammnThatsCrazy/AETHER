#!/usr/bin/env python3
"""Record evidence for a control by running its validator (PC-13).

Runs the control's ``validator`` command from config/control_catalog.yaml and
writes one evidence record to config/release/evidence/controls/<control_id>.json:
the command, exit code, commit, where it ran (local or ci), when, and a digest
of its output. Then it updates the control in the catalog:

- on success: ``evidence_refs`` points at the record, ``last_evidence_at`` is
  set, and ``assurance.evidence`` becomes ``current``;
- on failure: ``assurance.evidence`` becomes ``invalid`` (the record is still
  written, so the failure is visible).

Evidence goes stale after the age set in config/governance_domains.yaml
(``evidence_freshness``), and the governance validator then fails until it is
recorded again. Recording evidence is a deliberate act: commit the record and
the catalog change through a reviewed PR. This is internal evidence, not an
audit or external assessment.

Usage:
  python scripts/compliance/record_evidence.py AC-rbac
  python scripts/compliance/record_evidence.py --all-with-validator
  python scripts/compliance/record_evidence.py AC-rbac --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
CATALOG = "config/control_catalog.yaml"
EVIDENCE_DIR = "config/release/evidence/controls"


def _commit(root: Path) -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _environment() -> str:
    return "ci" if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS") else "local"


def run_validator(root: Path, command: str, timeout: int = 1800) -> tuple[int, str]:
    argv = shlex.split(command)
    if argv and argv[0] == "pytest":
        argv = [sys.executable, "-m", "pytest", "-q", *argv[1:]]
    proc = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _set_control_fields(text: str, control_id: str, updates: dict[str, str]) -> str:
    """Rewrite single-line fields of one control in place, keeping comments."""
    start = re.search(rf"^  - control_id: {re.escape(control_id)}\n", text, re.M)
    if not start:
        raise SystemExit(f"{control_id}: not in {CATALOG}")
    nxt = re.search(r"^  - control_id: ", text[start.end():], re.M)
    end = start.end() + nxt.start() if nxt else len(text)
    block = text[start.start():end]
    for key, value in updates.items():
        pattern = rf"^(\s+){re.escape(key)}: .*$"
        if not re.search(pattern, block, re.M):
            raise SystemExit(f"{control_id}: field {key} not found")
        block = re.sub(pattern, lambda m: f"{m.group(1)}{key}: {value}", block, count=1, flags=re.M)
    return text[:start.start()] + block + text[end:]


def record(root: Path, control_id: str, *, dry_run: bool = False) -> dict:
    catalog = yaml.safe_load((root / CATALOG).read_text(encoding="utf-8")) or {}
    control = next((c for c in catalog.get("controls") or [] if c.get("control_id") == control_id), None)
    if control is None:
        raise SystemExit(f"{control_id}: not in {CATALOG}")
    command = control.get("validator")
    if not command:
        raise SystemExit(f"{control_id}: has no validator; its evidence must be recorded by hand")

    code, output = run_validator(root, str(command))
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    evidence = {
        "control_id": control_id,
        "validator": command,
        "exit_code": code,
        "passed": code == 0,
        "commit": _commit(root),
        "environment": _environment(),
        "recorded_at": now,
        "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest(),
        "output_tail": output.strip().splitlines()[-5:],
        "note": "Internal evidence from running the control's validator. Not an audit result.",
    }
    if dry_run:
        return evidence

    rel = f"{EVIDENCE_DIR}/{control_id}.json"
    (root / EVIDENCE_DIR).mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    text = (root / CATALOG).read_text(encoding="utf-8")
    if code == 0:
        updates = {"evidence": "current", "evidence_refs": f"[{rel}]",
                   "last_evidence_at": f'"{now}"', "last_executed_at": f'"{now}"'}
    else:
        updates = {"evidence": "invalid", "last_executed_at": f'"{now}"'}
    (root / CATALOG).write_text(_set_control_fields(text, control_id, updates), encoding="utf-8")
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("control_ids", nargs="*")
    parser.add_argument("--all-with-validator", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="run the validator; write nothing")
    args = parser.parse_args()
    ids = list(args.control_ids)
    if args.all_with_validator:
        catalog = yaml.safe_load((ROOT / CATALOG).read_text(encoding="utf-8")) or {}
        ids = [c["control_id"] for c in catalog.get("controls") or [] if c.get("validator")]
    if not ids:
        parser.error("name a control_id or pass --all-with-validator")
    failed = 0
    for cid in ids:
        ev = record(ROOT, cid, dry_run=args.dry_run)
        failed += 0 if ev["passed"] else 1
        print(f"{cid}: {'passed' if ev['passed'] else 'FAILED'} ({ev['environment']}, {ev['recorded_at']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
