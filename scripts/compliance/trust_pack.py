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

from governance.policy.posture import static_posture  # noqa: E402
from readiness import build as controls_view  # noqa: E402

# Claims the pack may never make. Negated uses ("not SOC 2 compliant") pass.
CLAIM_PATTERNS = (
    re.compile(r"\b(soc ?2|gdpr|uk gdpr|iso ?27001|hipaa|pci(?: dss)?|fedramp|ccpa|cmmc)"
               r"[- ](compliant|certified|attested)\b", re.I),
    re.compile(r"\b(we are|aether is) (fully )?(compliant|certified)\b", re.I),
)


def build(root: Path = ROOT) -> dict:
    posture = static_posture(root)
    controls = controls_view(root)
    return {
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
    w("")

    w("## Open items\n")
    for item in pack["open_items"]:
        w(f"- {item}")
    w("")
    return "\n".join(out)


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
    args = parser.parse_args()
    pack = build()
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
