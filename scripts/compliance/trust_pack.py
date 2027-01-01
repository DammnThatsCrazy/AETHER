#!/usr/bin/env python3
"""Generate the pre-compliance trust pack (PC-15) for procurement and sales.

Built only from the registries that govern runtime behavior:

- framework posture and policy precedence: config/governance_domains.yaml
- controls and derived assurance levels: config/control_catalog.yaml
- processing, purposes and subprocessors: config/privacy_processing.yaml and
  the consent registry

It states what is true today, including what is unconfirmed or unproven. It
is not a certification, an audit report or legal advice, and it says so on
its first line. Regenerate it after any change to those registries; do not
hand-edit the output.

Usage:
  python scripts/compliance/trust_pack.py                  # markdown to stdout
  python scripts/compliance/trust_pack.py --json
  python scripts/compliance/trust_pack.py --out dist/trust-pack.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts"))

from governance.policy.posture import static_posture  # noqa: E402
from readiness import build as controls_view  # noqa: E402

# Claims the pack may never make. Negated uses ("not SOC 2 compliant") pass.
CLAIM_PATTERNS = (
    re.compile(r"\b(soc ?2|gdpr|uk gdpr|iso ?27001|hipaa|pci(?: dss)?|fedramp|ccpa|cmmc)"
               r"[- ](compliant|certified|attested)\b", re.I),
    re.compile(r"\b(we are|aether is) (fully )?(compliant|certified)\b", re.I),
)


def _governance(root: Path) -> dict:
    import yaml

    return yaml.safe_load((root / "config/governance_domains.yaml").read_text(encoding="utf-8")) or {}


def build(root: Path = ROOT) -> dict:
    from validate_governance_domains import operational_record_state

    posture = static_posture(root)
    controls = controls_view(root)
    gov = _governance(root)
    now = datetime.now(timezone.utc)
    return {
        "policies": [{"id": p["id"], "status": p["status"], "path": p["path"]}
                     for p in gov.get("policies") or []],
        "operational_records": [
            {"id": r["id"], "activity": r["activity"], "cadence_days": r["cadence_days"],
             "state": operational_record_state(r, now), "last_performed": r.get("last_performed")}
            for r in gov.get("operational_records") or []
        ],
        "title": "Aether pre-compliance trust pack",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        **posture,
        "controls": {
            "disclaimer": controls["disclaimer"],
            "summary": controls["summary"],
            "items": [
                {k: c[k] for k in ("control_id", "description", "status", "assurance_level",
                                   "failure_severity", "governance_domains")}
                for c in controls["controls"]
            ],
        },
    }


def _yesno(value: object) -> str:
    return {True: "yes", False: "no"}.get(value, str(value))


def render_markdown(pack: dict) -> str:
    out: list[str] = []
    w = out.append
    w(f"# {pack['title']}\n")
    w(f"> {pack['disclaimer']}\n")
    w(f"Generated {pack['generated_at']} from the repository's governance registries.\n")

    w("## Where Aether stands\n")
    w("| Framework | State | Note |\n|---|---|---|")
    for f in pack["frameworks"]:
        w(f"| {f['framework']} | {f['label']} | {f.get('note') or ''} |")
    w("")

    w("## Roles\n")
    for scope, role in pack["roles"].items():
        w(f"- {scope.replace('_', ' ')}: **{role}**")
    w("")

    w("## Purposes and retention (tenant end-user data)\n")
    w("Every use of end-user data is bound to one of these purposes. Explicit "
      "opt-in purposes are off until the end user agrees.\n")
    w("| Purpose | Data categories | Explicit opt-in | Retention (days) | On revocation |\n|---|---|---|---|---|")
    for p in pack["purposes"]:
        w(f"| {p['label']} | {', '.join(p['data_categories'])} | {_yesno(p['explicit_opt_in'])} "
          f"| {p['retention_days']} | {p['on_revocation']} |")
    w("")

    w("## Policy precedence\n")
    w("Any step can deny; no later step can turn a denial back into an allow.\n")
    for i, step in enumerate(pack["policy_precedence"], 1):
        w(f"{i}. **{step['step']}**: {step['rule']}")
    w("")

    w("## Subprocessors\n")
    w(f"> {pack['processing_disclaimer']}\n")
    w("| Name | Service | Personal data | When used | Region | Transfer mechanism |\n|---|---|---|---|---|---|")
    for sp in pack["subprocessors"]:
        w(f"| {sp['name']} | {sp['service']} | {sp['personal_data']} | {sp['activation'].replace('_', ' ')} "
          f"| {sp['region']} | {sp['transfer_mechanism']} |")
    w("")

    c = pack["controls"]
    s = c["summary"]
    w("## Controls\n")
    w(f"> {c['disclaimer']}\n")
    w(f"{s['total']} controls: {s['implemented']} implemented, {s['designed_only']} designed only. "
      f"Assurance levels: {', '.join(f'{k}: {v}' for k, v in s['assurance_levels'].items())}. "
      f"{len(s['aggregate_blockers'])} P0 controls have no current evidence yet, so no aggregate "
      "readiness claim is made.\n")
    w("Levels: A1 designed; A2 implemented and integrated; A3 also enforced and verified in CI; "
      "A4 also reviewed with current evidence; A5 (external assessment) is never claimed here.\n")
    w("| Control | Status | Level | Severity |\n|---|---|---|---|")
    for item in c["items"]:
        w(f"| {item['control_id']}: {item['description']} | {item['status']} | {item['assurance_level']} "
          f"| {item['failure_severity']} |")
    w("")

    w("## Subprocessor changes\n")
    notice = pack["change_notice"]
    for c in pack["subprocessor_changes"]:
        w(f"- {c['date']}: {c['change']} {', '.join(c['ids'])}")
    w(f"\nProposed notice before a new subprocessor is used: {notice.get('proposed_notice_days')} days"
      + ("." if notice.get("owner_confirmed") else " (not yet adopted in the DPA)."))
    w("")

    w("## Automated decisions (GDPR Art. 22)\n")
    w("| Purpose | Output | Aether decides | Human review |\n|---|---|---|---|")
    for d in pack["automated_decisions"]:
        w(f"| {d['purpose']} | {d['output']} | {_yesno(d['aether_decides'])} | {d['human_review']} |")
    w("")

    w("## Impact assessments (GDPR Art. 35)\n")
    w("| Purpose | Status | Why high risk | Residual risk |\n|---|---|---|---|")
    for a in pack["impact_assessments"]:
        w(f"| {a['purpose']} | {a['status']} | {a['why_high_risk']} | {a['residual_risk']} |")
    w("")

    b = pack["breach_notification"]
    w("## Breach notification\n")
    w(f"- As processor: {b['processor_notice']}.")
    w(f"- As controller: the supervisory authority within {b['controller_deadline_hours']} hours where required.")
    w(f"- Report a vulnerability or incident: {pack['security_contact']}")
    w(f"- Privacy questions and data subject requests: {pack['privacy_contact']}")
    w("")

    w("## Policies\n")
    for p in pack["policies"]:
        w(f"- {p['id']}: {p['status']} ({p['path']})")
    w("")

    w("## Operational records\n")
    w("| Activity | Every | State |\n|---|---|---|")
    for r in pack["operational_records"]:
        w(f"| {r['activity']} | {r['cadence_days']} days | {r['state'].replace('never', 'not yet performed')} |")
    w("")

    w("## Open items\n")
    for item in pack["open_items"]:
        w(f"- {item}")
    w("")
    return "\n".join(out)


def _record(pack: dict, rid: str) -> str:
    r = next((r for r in pack["operational_records"] if r["id"] == rid), None)
    if r is None:
        return "Not tracked."
    if r["state"] == "never":
        return f"Not yet performed. Planned every {r['cadence_days']} days."
    return f"Last performed {r['last_performed']} ({r['state']}); every {r['cadence_days']} days."


def _policy(pack: dict, pid: str) -> str:
    p = next((p for p in pack["policies"] if p["id"] == pid), None)
    if p is None:
        return "No written policy."
    return f"Written policy ({p['path']}), {'adopted' if p['status'] == 'adopted' else 'draft, not yet adopted'}."


def _control(pack: dict, cid: str) -> str:
    c = next((c for c in pack["controls"]["items"] if c["control_id"] == cid), None)
    if c is None:
        return ""
    return f" Control {cid}: {c['status']}, assurance {c['assurance_level']}."


def questionnaire(pack: dict) -> list[dict]:
    """Answers to common security questionnaire topics (CAIQ / SIG Lite style),
    each derived from the registries. Not an official CAIQ or SIG response."""
    frameworks = {f["framework"]: f for f in pack["frameworks"]}
    soc2 = frameworks.get("SOC 2", {})
    subs = pack["subprocessors"]
    unconfirmed = [s["name"] for s in subs if s.get("region") == "unconfirmed"]
    opt_in = [p["purpose"] for p in pack["impact_assessments"]]
    b = pack["breach_notification"]
    rows = [
        ("GOV-01", "Governance", "Do you hold a SOC 2 report or other certification?",
         f"No. SOC 2: {soc2.get('state', 'not_started')}. {soc2.get('note', '')}".strip()),
        ("GOV-02", "Governance", "Do you have a written information security policy?",
         _policy(pack, "information-security")),
        ("GOV-03", "Governance", "Who can I contact about security?",
         f"{pack['security_contact']} (SECURITY.md, /.well-known/security.txt)."),
        ("IAM-01", "Access control", "Do you have an access control policy?", _policy(pack, "access-control")),
        ("IAM-02", "Access control", "Do you review user access periodically?", _record(pack, "access-review")),
        ("IAM-03", "Access control", "Is customer data isolated between tenants?",
         "Yes. Every query is scoped to one tenant and checked." + _control(pack, "AC-tenant-isolation")),
        ("HRS-01", "People", "Do staff receive security and privacy training?", _record(pack, "security-training")),
        ("HRS-02", "People", "Do you have an acceptable use policy for staff?", _policy(pack, "acceptable-use-internal")),
        ("CCC-01", "Change management", "Are changes reviewed and tested before release?",
         _policy(pack, "change-management") + " Every change passes the ci / verdict check; actions are pinned to commit SHAs."),
        ("STA-01", "Supply chain", "Do you list your subprocessors?",
         f"Yes, {len(subs)} subprocessors in the trust pack and at /trust/subprocessors."
         + (f" Regions not yet confirmed for: {', '.join(unconfirmed)}." if unconfirmed else "")),
        ("STA-02", "Supply chain", "Will you notify us before adding a subprocessor?",
         f"Proposed: {pack['change_notice'].get('proposed_notice_days')} days' notice"
         + ("." if pack["change_notice"].get("owner_confirmed") else " (not yet adopted in the DPA).")),
        ("STA-03", "Supply chain", "Do you manage vendor risk?",
         _policy(pack, "vendor-management") + " " + _record(pack, "vendor-review")),
        ("STA-04", "Supply chain", "How do you manage vulnerable dependencies?",
         "Dependabot proposes updates. On every pull request that changes dependencies, a critical production npm advisory fails unless accepted with an expiry, and a high one fails unless it is on the recorded list of known highs, each due for triage by a set date. A CycloneDX SBOM of the locked JavaScript packages is built on those pull requests and for releases, with a Python SBOM for releases."),
        ("SEF-01", "Incidents", "Do you have an incident response and breach notification process?",
         f"Yes (docs/operations/runbooks/BREACH-NOTIFICATION.md). As processor: {b['processor_notice']}. "
         f"As controller: the authority within {b['controller_deadline_hours']} hours where required. "
         + _record(pack, "breach-tabletop")),
        ("BCR-01", "Continuity", "Do you back up data and test restores?",
         _policy(pack, "business-continuity") + " " + _record(pack, "restore-drill")),
        ("DSP-01", "Privacy", "Are you a processor or controller of our end users' data?",
         f"{pack['roles'].get('tenant_end_user_data', 'processor').capitalize()} for tenant end-user data; "
         f"{pack['roles'].get('aether_customer_accounts', 'controller')} for Aether's own customer accounts."),
        ("DSP-02", "Privacy", "How do you handle data subject requests?",
         "Access, erasure and other requests through /v1/consent/dsr, with a legal deadline per jurisdiction (GDPR, UK GDPR, CCPA/CPRA, LGPD), an overdue view and erasure across every store with per-store evidence."),
        ("DSP-03", "Privacy", "Do you perform data protection impact assessments?",
         f"An assessment exists for every explicit opt-in purpose ({', '.join(opt_in)}); "
         f"{sum(a['status'] == 'reviewed' for a in pack['impact_assessments'])} of {len(opt_in)} reviewed."),
        ("DSP-04", "Privacy", "Do you make automated decisions about people?",
         "Aether returns scores (for example fraud) with reason codes; the customer decides and provides human review. Details per purpose in the trust pack."),
        ("DSP-05", "Privacy", "What is your GDPR status?",
         f"Not claimed. GDPR: {frameworks.get('GDPR', {}).get('state', 'not_started')}. Aether is preparing (records of processing, DSR deadlines, DPIAs, breach runbook); counsel review is pending."),
        ("DSP-06", "Privacy", "Who can I contact about privacy?",
         f"{pack['privacy_contact']}. No data protection officer is appointed; whether one is required is under review."),
    ]
    return [{"id": i, "category": c, "question": q, "answer": a} for i, c, q, a in rows]


def render_questionnaire(pack: dict) -> str:
    out = ["# Aether security questionnaire (pre-compliance)", "",
           "> Answers to common questionnaire topics (CAIQ / SIG Lite style), generated from",
           "> the repository's registries. This is not an official CAIQ or SIG submission,",
           "> not a certification and not legal advice.", "",
           "| ID | Category | Question | Answer |", "|---|---|---|---|"]
    for row in questionnaire(pack):
        out.append(f"| {row['id']} | {row['category']} | {row['question']} | {row['answer'].replace('|', '/')} |")
    return "\n".join(out) + "\n"


def check_honest(text: str) -> list[str]:
    claims = []
    for pattern in CLAIM_PATTERNS:
        for match in pattern.finditer(text):
            before = text[max(0, match.start() - 8):match.start()].lower()
            if "not " not in before and "no " not in before:
                claims.append(match.group(0))
    return claims


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    parser.add_argument("--questionnaire", action="store_true",
                        help="answer common security questionnaire topics instead")
    args = parser.parse_args()
    pack = build()
    if args.questionnaire:
        rows = questionnaire(pack)
        text = json.dumps(rows, indent=2) if args.json else render_questionnaire(pack)
    else:
        text = json.dumps(pack, indent=2) if args.json else render_markdown(pack)
    claims = check_honest(text)
    if claims:
        print(f"trust pack refused: it would claim {claims}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"trust pack written to {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
