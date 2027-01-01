"""Privacy posture: what Aether can honestly say, for one tenant or for a buyer (PC-15).

One builder serves two readers:

- ``GET /v1/policy/posture`` shows a tenant its own data boundaries, the
  purposes and retention that govern its data, whether any revocation has
  touched its exports, Aether's subprocessors and the framework posture;
- ``scripts/compliance/trust_pack.py`` renders the tenant-independent part as
  the pre-compliance trust pack for procurement and sales.

Everything comes from the registries that already govern runtime behavior
(``config/governance_domains.yaml``, ``config/privacy_processing.yaml``, the
consent registry and the signal-use matrix). Nothing here states a certification;
a framework's state is one of the registry's ``posture_states`` and an
unconfirmed subprocessor region stays ``unconfirmed``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import yaml

try:
    ROOT = Path(__file__).resolve().parents[4]
except IndexError:  # pragma: no cover
    ROOT = Path("/nonexistent")

GOVERNANCE = "config/governance_domains.yaml"
PROCESSING = "config/privacy_processing.yaml"

STATE_LABELS = {
    "not_pursued": "Not pursued",
    "pre_positioning": "Preparing; not ready for assessment",
    "mechanisms_in_place_not_assessed": "Mechanisms in place; not assessed",
}


def _yaml(root: Path, rel: str) -> dict[str, Any]:
    return yaml.safe_load((root / rel).read_text(encoding="utf-8")) or {}


def frameworks(root: Path = ROOT) -> list[dict[str, Any]]:
    reg = _yaml(root, GOVERNANCE)
    allowed = set(reg.get("posture_states") or [])
    rows = []
    for entry in reg.get("compliance_posture") or []:
        state = entry.get("state")
        if state not in allowed:
            raise ValueError(f"framework {entry.get('framework')}: unknown posture state {state!r}")
        rows.append({
            "framework": entry.get("framework"),
            "state": state,
            "label": STATE_LABELS.get(state, state),
            "note": entry.get("note"),
        })
    return rows


def subprocessors(root: Path = ROOT) -> list[dict[str, Any]]:
    reg = _yaml(root, PROCESSING)
    keys = ("id", "name", "service", "purpose", "personal_data", "activation",
            "region", "transfer_mechanism", "owner_confirmed")
    return [{k: sp.get(k) for k in keys} for sp in reg.get("subprocessors") or []]


def purposes(root: Path = ROOT) -> list[dict[str, Any]]:
    reg = _yaml(root, PROCESSING)
    data = json.loads((root / reg["processor_activities_source"]).read_text(encoding="utf-8"))
    return [
        {
            "purpose": p.get("key"),
            "label": p.get("label"),
            "data_categories": p.get("dataCategories") or [],
            "explicit_opt_in": bool(p.get("explicitOptInRequired")),
            "retention_days": p.get("retentionDays"),
            "erasure_scope": p.get("dsrDeleteScope") or [],
            "on_revocation": p.get("revocationBehavior"),
        }
        for p in data.get("purposes") or []
    ]


def static_posture(root: Path = ROOT) -> dict[str, Any]:
    """The tenant-independent posture: frameworks, processing, subprocessors."""
    gov = _yaml(root, GOVERNANCE)
    proc = _yaml(root, PROCESSING)
    return {
        "disclaimer": " ".join(str(gov.get("attestation_disclaimer") or "").split()),
        "processing_disclaimer": " ".join(str(proc.get("disclaimer") or "").split()),
        "roles": proc.get("roles") or {},
        "frameworks": frameworks(root),
        "purposes": purposes(root),
        "subprocessors": subprocessors(root),
        "policy_precedence": [
            {"step": s.get("id"), "rule": " ".join(str(s.get("rule", "")).split())}
            for s in (gov.get("policy_precedence") or {}).get("order") or []
        ],
        "subprocessor_changes": list(proc.get("subprocessor_changes") or []),
        "change_notice": proc.get("change_notice") or {},
        "security_contact": (proc.get("security_contact") or {}).get("email"),
        "privacy_contact": (proc.get("privacy_contact") or {}).get("email"),
        "automated_decisions": [
            {k: d.get(k) for k in ("purpose", "output", "aether_decides", "human_review",
                                   "explanation", "tenant_obligations")}
            for d in proc.get("automated_decisions") or []
        ],
        "impact_assessments": [
            {"purpose": a.get("purpose"), "status": a.get("status"),
             "why_high_risk": a.get("why_high_risk"),
             "mitigations": [m.get("measure") for m in a.get("mitigations") or []],
             "residual_risk": a.get("residual_risk")}
            for a in proc.get("impact_assessments") or []
        ],
        "breach_notification": {
            k: (proc.get("breach_notification") or {}).get(k)
            for k in ("controller_deadline_hours", "processor_notice")
        },
        "open_items": list(proc.get("open_items") or []),
    }


DEPLOYMENT_PROFILES = "config/deployment_profiles.yaml"


def deployment_posture(root: Path = ROOT, env: Optional[dict] = None) -> dict[str, Any]:
    """PC-10: compare the region a profile declares with the region this process uses.

    The declared side is config/deployment_profiles.yaml; the effective side is
    this process's own environment (AWS_REGION for data, EMAIL_AWS_REGION for
    SES email). A profile with no declared region (local development) reports
    ``declared: false`` and no drift.
    """
    import os

    env = os.environ if env is None else env
    profile = env.get("DEPLOYMENT_PROFILE", "local-live")
    declared_profile = (_yaml(root, DEPLOYMENT_PROFILES).get("profiles") or {}).get(profile) or {}
    declared_region = (declared_profile.get("budget") or {}).get("region")
    effective = {
        "data_region": env.get("AWS_REGION", "us-east-1"),
        "email_region": env.get("EMAIL_AWS_REGION", "us-east-1"),
    }
    drift = [
        {"setting": name, "declared": declared_region, "effective": value}
        for name, value in effective.items()
        if declared_region and value != declared_region
    ]
    return {
        "profile": profile,
        "declared": bool(declared_region),
        "declared_region": declared_region,
        "effective": effective,
        "drift": drift,
        "matches": not drift,
    }


def _erasure_journal_state() -> str:
    """Whether erasures are copied outside the database (PC-06)."""
    from governance.consent import erasure_journal

    return "configured" if erasure_journal.configured() else "not_configured"


def _audit_archive_state() -> str:
    """Whether the audit ledger has a write-once copy (PC-03)."""
    from governance.security import audit_archive

    return "configured" if audit_archive.configured() else "not_configured"


async def tenant_posture(tenant_id: str, *, root: Path = ROOT, fence_rows: Optional[list] = None) -> dict:
    """The tenant's view: its fences and revocation state beside the static posture."""
    from governance.policy.revocation_epoch import RevocationEpochError, revocation_epochs

    try:
        epoch = await revocation_epochs.current(tenant_id)
        revocation = {"readable": True, "any_revocation": epoch > 0}
    except RevocationEpochError:
        revocation = {"readable": False, "any_revocation": None}
    return {
        "tenant_id": tenant_id,
        "data_boundaries": fence_rows or [],
        "revocation": revocation,
        "deployment": deployment_posture(root),
        "erasure_journal": _erasure_journal_state(),
        "audit_archive": _audit_archive_state(),
        **static_posture(root),
    }
