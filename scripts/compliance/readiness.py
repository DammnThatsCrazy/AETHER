#!/usr/bin/env python3
"""Compliance-readiness view over the control catalog (readiness only; not certification).

Reads ``config/control_catalog.yaml``, the one control registry, and prints each
control's status, derived assurance level (A0..A4) and evidence pointers. This is
**pre-positioning / evidence mapping**: it does NOT assert SOC 2, GDPR or
FedRAMP compliance and is not legal advice. Any certification requires an
external audit or authorized assessment.

The 18 controls this script used to hold in Python were folded into the catalog
under work package PC-02 and keep their IDs (``legacy_source`` marks them).

Usage:
  python scripts/compliance/readiness.py            # print report
  python scripts/compliance/readiness.py --json     # machine-readable
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
CATALOG = ROOT / "config" / "control_catalog.yaml"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from assurance import assurance_level, blocks_aggregate  # noqa: E402

DISCLAIMER = (
    "Readiness / pre-positioning only. Not certified, not legal advice. "
    "SOC 2 / GDPR / FedRAMP status requires external audit / legal review / "
    "authorized assessment."
)


def load_controls(root: Path = ROOT) -> list[dict]:
    catalog = yaml.safe_load((root / "config" / "control_catalog.yaml").read_text(encoding="utf-8")) or {}
    return list(catalog.get("controls") or [])


def build(root: Path = ROOT) -> dict:
    items = []
    for c in load_controls(root):
        evidence = list(c.get("required_evidence") or [])
        items.append({
            "control_id": c["control_id"],
            "description": c.get("name", ""),
            "status": c.get("status"),
            # Kept for readers of the old JSON shape.
            "readiness": c.get("status"),
            "assurance_level": assurance_level(c),
            "assurance": c.get("assurance") or {},
            "failure_severity": c.get("failure_severity"),
            "governance_domains": c.get("governance_domains") or [],
            "evidence": evidence[0] if evidence else None,
            "required_evidence": evidence,
            "evidence_present": bool(evidence) and all((root / e).exists() for e in evidence),
            "blocks_aggregate": blocks_aggregate(c),
        })
    levels: dict[str, int] = {}
    for i in items:
        levels[i["assurance_level"]] = levels.get(i["assurance_level"], 0) + 1
    return {
        "disclaimer": DISCLAIMER,
        "source": "config/control_catalog.yaml",
        "controls": items,
        "summary": {
            "total": len(items),
            "implemented": sum(1 for i in items if i["status"] == "implemented"),
            "designed_only": sum(1 for i in items if i["status"] == "designed"),
            "evidence_present": sum(1 for i in items if i["evidence_present"]),
            # INV-EVIDENCE-INTEGRITY: a claim whose evidence path is gone must
            # surface, never hide inside the implemented count.
            "implemented_without_evidence": sum(
                1 for i in items if i["status"] == "implemented" and not i["evidence_present"]
            ),
            "assurance_levels": dict(sorted(levels.items())),
            # The aggregation rule: no aggregate may hide these.
            "aggregate_blockers": [i["control_id"] for i in items if i["blocks_aggregate"]],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = build()
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print("# Compliance Readiness Inventory\n")
    print(f"> {report['disclaimer']}\n")
    s = report["summary"]
    print(
        f"Controls: {s['total']} · implemented: {s['implemented']} · designed only: "
        f"{s['designed_only']} · evidence present: {s['evidence_present']} · "
        f"implemented without evidence: {s['implemented_without_evidence']}"
    )
    print(f"Assurance levels: {s['assurance_levels']}")
    print(f"P0 controls without current evidence (block any aggregate): {len(s['aggregate_blockers'])}\n")
    for i in report["controls"]:
        mark = "✓" if i["evidence_present"] else "·"
        print(
            f"- [{mark}] {i['control_id']} — {i['description']} "
            f"({i['status']}, {i['assurance_level']}) → {i['evidence']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
