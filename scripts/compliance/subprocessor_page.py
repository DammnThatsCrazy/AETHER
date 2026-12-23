#!/usr/bin/env python3
"""Render the subprocessor page from config/privacy_processing.yaml (PC-12).

The page at packages/ui/marketing/content/shared/subprocessors.md is generated:
never edit it by hand. It stays a ``publication-draft`` while any subprocessor
is unconfirmed or the change notice is not adopted, because the register says
unconfirmed facts must not be published as fact. Customers already see the
same list through GET /v1/policy/posture and the trust pack.

Usage:
  python scripts/compliance/subprocessor_page.py          # write the page
  python scripts/compliance/subprocessor_page.py --check  # fail if it is stale
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
REGISTER = "config/privacy_processing.yaml"
PAGE = "packages/ui/marketing/content/shared/subprocessors.md"


def _cell(value: object) -> str:
    return str(value).replace("|", "/").replace("\n", " ").replace("_", " ")


def render(root: Path = ROOT) -> str:
    reg = yaml.safe_load((root / REGISTER).read_text(encoding="utf-8")) or {}
    subs = reg.get("subprocessors") or []
    notice = reg.get("change_notice") or {}
    contact = (reg.get("security_contact") or {}).get("email", "")
    confirmed = all(s.get("owner_confirmed") for s in subs) and notice.get("owner_confirmed")
    lines = [
        "---",
        "brand: Shared",
        "route: /trust/subprocessors",
        "page_type: trust",
        f"status: {'published' if confirmed else 'publication-draft'}",
        "seo_title: Subprocessors — Olympus Labs and Aether",
        "seo_description: The third parties Aether uses to run the service, and how customers learn of changes.",
        "primary_cta: Request the current list",
        "secondary_cta: Review security",
        "generated_by: scripts/compliance/subprocessor_page.py from config/privacy_processing.yaml (do not edit)",
        "---",
        "# Subprocessors.",
        "These are the third parties Aether uses to run the service. Providers a",
        "customer connects with its own credentials are the customer's vendors and are",
        "not listed. A region or transfer mechanism shown as unconfirmed has not yet",
        "been confirmed by the owner or counsel.",
        "",
        "| Name | Service | Personal data | When used | Region | Transfer mechanism |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s in subs:
        lines.append(
            f"| {_cell(s['name'])} | {_cell(s['service'])} | {_cell(s['personal_data'])} | "
            f"{_cell(s['activation'])} | {_cell(s['region'])} | {_cell(s['transfer_mechanism'])} |"
        )
    lines += ["", "## Changes", ""]
    for c in reg.get("subprocessor_changes") or []:
        lines.append(f"- {c['date']}: {c['change']} {', '.join(c['ids'])}. {c.get('note', '')}".rstrip())
    days = notice.get("proposed_notice_days")
    lines += [
        "",
        "## Notice of changes",
        "",
        (f"Customers are told of a new subprocessor at least {days} days before it is used"
         + ("." if notice.get("owner_confirmed") else " (proposed; not yet adopted in the DPA).")),
        "Every change appears in the customer's privacy posture in the product and in",
        f"this list. {notice.get('objection', '')}".rstrip(),
        "",
        f"Contact: {contact}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    path = ROOT / PAGE
    if args.check:
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            print(f"{PAGE} is stale; run python scripts/compliance/subprocessor_page.py", file=sys.stderr)
            return 1
        print("subprocessor page: current")
        return 0
    path.write_text(text, encoding="utf-8")
    print(f"wrote {PAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
