#!/usr/bin/env python3
"""Validate config/privacy_processing.yaml against the repository (fail closed).

Checks:
  1. Every evidence path exists, and an activation_setting appears in its evidence.
  2. Region and transfer mechanism are a value or `unconfirmed`; owner_confirmed
     true needs confirmed_at and confirmed_by.
  3. Every consent-registry purpose (the processor activities) has data
     categories, a retention period and an erasure scope.
  4. Every watched third-party SDK the backend imports (outside tests) is
     claimed by a subprocessor or a tenant-configured connector. A new vendor
     SDK cannot ship without a register entry.
  5. No text claims compliance or certification.
  6. The security and privacy contacts are set, and every security, privacy or
     DPO mailbox named on a customer page, a policy or a notification template
     is one of them, so no page points at an address nobody reads.

Usage: python scripts/validate_privacy_processing.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTER = "config/privacy_processing.yaml"
# Where a security, privacy or DPO mailbox can be shown to someone outside.
CONTACT_SURFACES = (
    "apps/aether-web/src/pages/legal",
    "packages/ui/marketing/content",
    "services/compliance",
    "docs/operations",
    "SECURITY.md",
)
_ROLE_MAILBOX = re.compile(r"\b(?:privacy|dpo|security|data-?protection)@[a-z0-9.-]+\.[a-z]{2,}\b", re.I)
_SURFACE_SUFFIXES = {".md", ".tsx", ".ts", ".py", ".txt", ".yaml", ".yml", ".json"}
BACKEND = "services/api"
FORBIDDEN = re.compile(r"\b(gdpr[- ]compliant|soc ?2[- ]compliant|certified|we are compliant)\b", re.I)
ACTIVATIONS = {"always", "when_configured", "when_enabled"}
PERSONAL = {"yes", "no", "conditional"}
SECURITY_TXT = (
    "packages/ui/brand/src/identity/marks/.well-known/security.txt",
    "packages/ui/brand/src/identity/marks/security.txt",
)
_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)


def backend_imports(root: Path) -> dict[str, set[str]]:
    """{top-level module: {files}} for backend production code."""
    found: dict[str, set[str]] = {}
    for path in (root / BACKEND).rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if "/tests/" in rel or path.name.startswith("test_") or "/__pycache__/" in rel:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for module in _IMPORT.findall(text):
            found.setdefault(module, set()).add(rel)
    return found


def validate(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    reg: dict[str, Any] = yaml.safe_load((root / REGISTER).read_text(encoding="utf-8")) or {}

    for key in ("disclaimer", "roles", "processor_activities_source", "subprocessors",
                "tenant_configured_connectors", "watched_sdk_modules"):
        if key not in reg:
            errors.append(f"{REGISTER}: missing {key}")
    if errors:
        return errors

    claimed: dict[str, str] = {}

    def _evidence(owner: str, entry: dict) -> list[str]:
        paths = entry.get("evidence") or []
        if not paths:
            errors.append(f"{owner}: no evidence")
        for rel in paths:
            if not (root / rel).exists():
                errors.append(f"{owner}: evidence path missing: {rel}")
        return paths

    def _claim(owner: str, entry: dict) -> None:
        for module in entry.get("sdk_modules") or []:
            if module in claimed:
                errors.append(f"{owner}: sdk module {module} already claimed by {claimed[module]}")
            claimed[module] = owner

    ids: set[str] = set()
    for sp in reg.get("subprocessors") or []:
        owner = f"subprocessor {sp.get('id')}"
        if sp.get("id") in ids:
            errors.append(f"{owner}: duplicate id")
        ids.add(sp.get("id"))
        for field in ("name", "service", "purpose"):
            if not sp.get(field):
                errors.append(f"{owner}: no {field}")
        if sp.get("personal_data") not in PERSONAL:
            errors.append(f"{owner}: personal_data must be one of {sorted(PERSONAL)}")
        if sp.get("activation") not in ACTIVATIONS:
            errors.append(f"{owner}: activation must be one of {sorted(ACTIVATIONS)}")
        for field in ("region", "transfer_mechanism"):
            if not sp.get(field):
                errors.append(f"{owner}: {field} must be a value or 'unconfirmed'")
        if sp.get("owner_confirmed") is True and not (sp.get("confirmed_at") and sp.get("confirmed_by")):
            errors.append(f"{owner}: owner_confirmed needs confirmed_at and confirmed_by")
        if sp.get("owner_confirmed") is not True and (
            sp.get("region") != "unconfirmed" or sp.get("transfer_mechanism") != "unconfirmed"
        ):
            errors.append(f"{owner}: region and transfer_mechanism stay 'unconfirmed' until owner_confirmed")
        paths = _evidence(owner, sp)
        setting = sp.get("activation_setting")
        if sp.get("activation") != "always":
            if not setting:
                errors.append(f"{owner}: a conditional activation needs activation_setting")
            elif not any(
                (root / p).is_file() and setting in (root / p).read_text(encoding="utf-8", errors="ignore")
                for p in paths
            ):
                errors.append(f"{owner}: activation_setting {setting} not found in its evidence")
        _claim(owner, sp)

    for conn in reg.get("tenant_configured_connectors") or []:
        owner = f"tenant connector {conn.get('id')}"
        _evidence(owner, conn)
        _claim(owner, conn)

    for act in reg.get("controller_activities") or []:
        owner = f"controller activity {act.get('id')}"
        for field in ("purpose", "data_subjects", "personal_data", "lawful_basis", "retention"):
            if not act.get(field):
                errors.append(f"{owner}: no {field}")
        _evidence(owner, act)

    source = reg["processor_activities_source"]
    try:
        purposes = json.loads((root / source).read_text(encoding="utf-8")).get("purposes") or []
    except (OSError, ValueError) as exc:
        errors.append(f"{source}: cannot read ({exc})")
        purposes = []
    if not purposes:
        errors.append(f"{source}: no purposes")
    for p in purposes:
        key = p.get("key", "?")
        if not p.get("dataCategories"):
            errors.append(f"processor activity {key}: no data categories")
        if not isinstance(p.get("retentionDays"), int):
            errors.append(f"processor activity {key}: no retention period")
        if not p.get("dsrDeleteScope"):
            errors.append(f"processor activity {key}: no erasure scope")

    _validate_changes(reg, errors)
    _validate_contact(root, reg, errors)
    _validate_decisions_and_assessments(root, reg, purposes, errors)
    breach = reg.get("breach_notification") or {}
    if not breach.get("runbook") or not (root / str(breach.get("runbook"))).exists():
        errors.append(f"{REGISTER}: breach_notification.runbook missing: {breach.get('runbook')}")
    if breach.get("controller_deadline_hours") != 72:
        errors.append(f"{REGISTER}: breach_notification.controller_deadline_hours must be 72 (Art. 33(1))")
    import importlib.util

    spec = importlib.util.spec_from_file_location("_subprocessor_page", root / "scripts/compliance/subprocessor_page.py")
    if spec and spec.loader:
        page = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page)
        target = root / page.PAGE
        if not target.exists() or target.read_text(encoding="utf-8") != page.render(root):
            errors.append(f"{page.PAGE} is stale; run python scripts/compliance/subprocessor_page.py")

    for item in reg.get("open_items") or []:
        if not isinstance(item, str):
            errors.append(f"{REGISTER}: open item is not plain text (quote it): {item!r}")

    watched = set(reg.get("watched_sdk_modules") or [])
    for module, files in sorted(backend_imports(root).items()):
        if module in watched and module not in claimed:
            errors.append(
                f"backend imports {module} ({sorted(files)[0]}) but no subprocessor or tenant "
                f"connector claims it in {REGISTER}"
            )

    text = (root / REGISTER).read_text(encoding="utf-8")
    for match in FORBIDDEN.finditer(text):
        errors.append(f"{REGISTER}: claims '{match.group(0)}'")
    return errors


def _validate_changes(reg: dict[str, Any], errors: list[str]) -> None:
    """Replaying the change log must give the current subprocessor list."""
    current: set[str] = set()
    last = ""
    for i, c in enumerate(reg.get("subprocessor_changes") or []):
        where = f"{REGISTER}: subprocessor_changes[{i}]"
        date = str(c.get("date", ""))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            errors.append(f"{where}: date must be YYYY-MM-DD")
        elif date < last:
            errors.append(f"{where}: entries must be oldest first")
        last = max(last, date)
        ids = set(c.get("ids") or [])
        if c.get("change") == "added":
            current |= ids
        elif c.get("change") == "removed":
            missing = ids - current
            if missing:
                errors.append(f"{where}: removes {sorted(missing)}, never added")
            current -= ids
        else:
            errors.append(f"{where}: change must be added or removed")
    listed = {s.get("id") for s in reg.get("subprocessors") or []}
    for sid in sorted(listed - current):
        errors.append(f"{REGISTER}: subprocessor {sid} has no dated 'added' entry in subprocessor_changes")
    for sid in sorted(current - listed):
        errors.append(f"{REGISTER}: subprocessor {sid} was removed from the list without a 'removed' entry")
    notice = reg.get("change_notice") or {}
    if not isinstance(notice.get("proposed_notice_days"), int) or notice["proposed_notice_days"] < 1:
        errors.append(f"{REGISTER}: change_notice.proposed_notice_days must be a positive number")


def _validate_contact(root: Path, reg: dict[str, Any], errors: list[str]) -> None:
    from datetime import datetime, timezone

    email = (reg.get("security_contact") or {}).get("email")
    if not email or "@" not in str(email):
        errors.append(f"{REGISTER}: security_contact.email is required")
        return
    privacy = (reg.get("privacy_contact") or {}).get("email")
    if not privacy or "@" not in str(privacy):
        errors.append(f"{REGISTER}: privacy_contact.email is required")
    known = {str(email).lower(), str(privacy or "").lower()}
    for rel in CONTACT_SURFACES:
        base = root / rel
        files = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in files:
            if not path.is_file() or path.suffix not in _SURFACE_SUFFIXES:
                continue
            if {"node_modules", "dist", "__pycache__"} & set(path.parts):
                continue
            for found in set(_ROLE_MAILBOX.findall(path.read_text(encoding="utf-8", errors="ignore"))):
                if found.lower() not in known:
                    errors.append(f"{path.relative_to(root)}: names {found}, which is neither the security "
                                  f"nor the privacy contact in {REGISTER}")
    if email not in (root / "SECURITY.md").read_text(encoding="utf-8"):
        errors.append(f"SECURITY.md does not name the security contact {email}")
    for rel in SECURITY_TXT:
        path = root / rel
        if not path.exists():
            errors.append(f"{rel}: missing")
            continue
        fields = dict(
            line.split(":", 1) for line in path.read_text(encoding="utf-8").splitlines() if ":" in line
        )
        if fields.get("Contact", "").strip() != f"mailto:{email}":
            errors.append(f"{rel}: Contact must be mailto:{email}")
        try:
            expires = datetime.fromisoformat(fields.get("Expires", "").strip().replace("Z", "+00:00"))
        except ValueError:
            errors.append(f"{rel}: Expires is required (RFC 9116)")
            continue
        if expires <= datetime.now(timezone.utc):
            errors.append(f"{rel}: Expires has passed; renew it")


def _validate_decisions_and_assessments(
    root: Path, reg: dict[str, Any], purposes: list[dict], errors: list[str]
) -> None:
    keys = {p.get("key") for p in purposes}
    decision_cats = set(reg.get("automated_decision_categories") or [])
    decisions = {d.get("purpose"): d for d in reg.get("automated_decisions") or []}
    assessments = {a.get("purpose"): a for a in reg.get("impact_assessments") or []}
    for p in purposes:
        key = p.get("key")
        if decision_cats & set(p.get("dataCategories") or []) and key not in decisions:
            errors.append(f"purpose {key}: its data can feed an automated decision; add it to automated_decisions (Art. 22)")
        if p.get("explicitOptInRequired") and key not in assessments:
            errors.append(f"purpose {key}: explicit opt-in purpose without an impact assessment (Art. 35)")
    for key, d in decisions.items():
        where = f"{REGISTER}: automated_decisions.{key}"
        if key not in keys:
            errors.append(f"{where}: no such purpose")
        for field in ("output", "human_review", "explanation", "tenant_obligations", "evidence"):
            if not d.get(field):
                errors.append(f"{where}: no {field}")
        if d.get("aether_decides") not in (True, False):
            errors.append(f"{where}: aether_decides must be true or false")
        for rel in d.get("evidence") or []:
            if not (root / rel).exists():
                errors.append(f"{where}: evidence path missing: {rel}")
    for key, a in assessments.items():
        where = f"{REGISTER}: impact_assessments.{key}"
        if key not in keys:
            errors.append(f"{where}: no such purpose")
        if a.get("status") not in ("draft", "reviewed"):
            errors.append(f"{where}: status must be draft or reviewed")
        if a.get("status") == "reviewed" and not (a.get("reviewed_by") and a.get("reviewed_at")):
            errors.append(f"{where}: a reviewed assessment needs reviewed_by and reviewed_at")
        if not a.get("risks") or not a.get("mitigations"):
            errors.append(f"{where}: needs risks and mitigations")
        for m in a.get("mitigations") or []:
            if not (root / str(m.get("evidence", ""))).exists():
                errors.append(f"{where}: mitigation evidence missing: {m.get('evidence')}")


def main() -> int:
    errors = validate()
    if errors:
        print("privacy processing register: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("privacy processing register: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
