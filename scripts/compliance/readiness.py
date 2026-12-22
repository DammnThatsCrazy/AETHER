#!/usr/bin/env python3
"""Compliance-readiness inventory generator (readiness-only; not certification).

Maps existing platform controls to a readiness status + evidence pointers and
prints a Markdown report. This is **pre-positioning / evidence mapping** — it
does NOT assert SOC 2 / GDPR / FedRAMP compliance and is not legal advice. Any
certification requires an external audit / authorized assessment.

Legacy inventory: governed by config/governance_domains.yaml (each control maps
to a GOV-xx domain) and scheduled to fold into config/control_catalog.yaml under
work package PC-02. scripts/validate_governance_domains.py fails if a control
here loses its domain mapping or its evidence path.

Usage:
  python scripts/compliance/readiness.py            # print report
  python scripts/compliance/readiness.py --json     # machine-readable
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Backend source lives under this subtree; evidence paths are repo-root-relative
# so (ROOT / evidence).exists() resolves correctly from `npm run compliance:*`.
_BK = "services/api"
_GOV = f"{_BK}/governance"

# control_id -> (description, evidence path/doc, readiness)
CONTROLS: list[tuple[str, str, str, str]] = [
    ("AC-tenant-isolation", "Tenant isolation enforced + verifier", f"{_GOV}/security/isolation_verifier.py", "implemented"),
    ("AC-rbac", "Role/permission access control", f"{_GOV}/security/access_control.py", "implemented"),
    ("AC-break-glass", "Time-boxed operator break-glass + approval", f"{_GOV}/security/break_glass.py", "implemented"),
    ("AU-audit-ledger", "Tamper-evident audit event ledger", f"{_GOV}/security/audit_ledger.py", "implemented"),
    ("AU-export-governance", "Governed, integrity-hashed audit exports", f"{_GOV}/security/export_governance.py", "implemented"),
    ("SC-secrets", "No secrets in logs/UI/exports; vault + sanitization", "docs/operations/SECRETS-MANAGEMENT.md", "implemented"),
    ("SC-webhook-signing", "HMAC-signed webhooks + verification", f"{_GOV}/security/integration_security.py", "implemented"),
    ("SC-rate-limit", "Per-plan rate limits + quota", f"{_BK}/shared/rate_limit", "implemented"),
    ("DM-retention", "Data retention policies + audit-preserving deletion", f"{_GOV}/security/retention.py", "implemented"),
    ("DM-data-requests", "DSR / data-request handling", f"{_GOV}/consent", "implemented"),
    ("RE-reliability", "Service/pipeline/queue health, incidents, SLOs", f"{_GOV}/reliability", "implemented"),
    ("DQ-data-quality", "Data quality + drift + contamination escalation", f"{_GOV}/data_quality", "implemented"),
    ("VM-dependency-audit", "Dependency audit tooling — npm run security:deps gated in CI (advisory — reports vulns, never blocks)", "docs/operations/DEPENDENCY-AUDIT.md", "implemented"),
    ("VM-secret-scan", "Secret scanning tooling — npm run security:secrets gated in CI (fail-closed — exits 1 on high-confidence secret)", "scripts/security/secret_scan.py", "implemented"),
    ("IR-incident-response", "Incident response + tabletop", "docs/operations/INCIDENT-RESPONSE-TABLETOP.md", "documented"),
    ("PR-privacy", "Privacy review + consent", "docs/operations/PRIVACY-REVIEW.md", "documented"),
    ("PT-pentest", "Penetration-test readiness", "docs/operations/PENETRATION-TEST-READINESS.md", "documented"),
    ("TM-threat-model", "Threat model review", "docs/architecture/THREAT-MODEL.md", "documented"),
]

DISCLAIMER = (
    "Readiness / pre-positioning only. Not certified, not legal advice. "
    "SOC 2 / GDPR / FedRAMP status requires external audit / legal review / "
    "authorized assessment."
)


def build() -> dict:
    items = [
        {"control_id": c, "description": d, "evidence": e, "readiness": r,
         "evidence_present": (ROOT / e).exists()}
        for (c, d, e, r) in CONTROLS
    ]
    return {
        "disclaimer": DISCLAIMER,
        "controls": items,
        "summary": {
            "total": len(items),
            "implemented": sum(1 for i in items if i["readiness"] == "implemented"),
            "evidence_present": sum(1 for i in items if i["evidence_present"]),
            # INV-EVIDENCE-INTEGRITY: a claim whose evidence path is gone must
            # surface, never hide inside the implemented count.
            "implemented_without_evidence": sum(
                1 for i in items
                if i["readiness"] == "implemented" and not i["evidence_present"]
            ),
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
        f"Controls: {s['total']} · implemented: {s['implemented']} · "
        f"evidence present: {s['evidence_present']} · "
        f"implemented without evidence: {s['implemented_without_evidence']}\n"
    )
    for i in report["controls"]:
        mark = "✓" if i["evidence_present"] else "·"
        print(f"- [{mark}] {i['control_id']} — {i['description']} ({i['readiness']}) → {i['evidence']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
